import XCTest
@testable import OneNAS

/// Password reset by email, and adding a phone that doesn't have the app: what each call sends, what it
/// makes of the NAS's reply, and what the two pages say. No server needed: the replies are made here.
final class RecoveryTests: XCTestCase {
    /// What was asked of the NAS: how, where, and what was sent along.
    private struct Asked: Sendable, Hashable {
        var method: String
        var path: String
        var body = ""

        /// What was sent along, when it's names with words to them.
        var fields: [String: String]? { try? JSONDecoder().decode([String: String].self, from: Data(body.utf8)) }
    }

    /// Answers each request as it's told to, or not at all, and keeps what was asked.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (Asked) -> (status: Int, body: String)?>({ _ in nil })
        static let asked = Locked<[Asked]>([])
        /// Two requests can come at once: one at a time is added to what was asked.
        private static let turn = NSLock()

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let asked = Asked(method: request.httpMethod ?? "GET", path: url.path, body: Self.body(of: request))
            Self.turn.withLock { Self.asked.value.append(asked) }
            guard let reply = Self.answer.value(asked),
                  let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        /// What a request carries gets here as a stream, and not as the data it was given.
        private static func body(of request: URLRequest) -> String {
            guard let stream = request.httpBodyStream else { return request.httpBody.map { String(decoding: $0, as: UTF8.self) } ?? "" }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return String(decoding: all, as: UTF8.self)
        }
    }

    private func nas(_ answer: @escaping @Sendable (Asked) -> (status: Int, body: String)?) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// A OneNAS that's there, and answers `path` with this. Nothing else gets an answer.
    private func nas(_ path: String, _ status: Int, _ body: String) -> OneNASClient {
        nas { asked in
            if asked.path == "/api/health" { return (200, #"{"ok": true, "version": "0.24.0"}"#) }
            return asked.path == path ? (status, body) : nil
        }
    }

    private func nas(_ path: String, _ body: String) -> OneNASClient { nas(path, 200, body) }

    /// The NAS's "no", as it sends it.
    private func no(_ why: String) -> String { #"{"detail": "\#(why)"}"# }

    private func problem(_ work: () async throws -> Void) async -> APIError? {
        do {
            try await work()
            return nil
        } catch {
            return error as? APIError
        }
    }

    /// What the page says of a change that didn't work: the words `Session.attempt(inDoubt:)` hands it.
    private func said(inDoubt doubt: String, _ work: () async throws -> Void) async -> String? {
        do {
            try await work()
            return nil
        } catch {
            return OneNASClient.mayHaveDone(error) ? "\(error.localizedDescription) \(doubt)" : error.localizedDescription
        }
    }

    // ---------------------------------------------------------------- password reset by email: how it stands

    private static let resetOn = #"""
        {"email": "ann@example.com", "pending": null, "can_send": true,
         "smtp": {"host": "smtp.gmail.com", "port": "587", "user": "ann@gmail.com", "from": "ann@gmail.com"}, "twofa": true}
        """#

    func testHowResetStandsIsAskedForAndRead() async throws {
        let on = try await nas("/api/reset/setup", Self.resetOn).resetSetup()
        XCTAssertEqual(on, ResetSetup(email: "ann@example.com", pending: nil, canSend: true, twofa: true))
        XCTAssertEqual(on?.isOn, true)
        XCTAssertEqual(Told.asked.value, [Asked(method: "GET", path: "/api/reset/setup")])

        // A code has gone to an address, and hasn't been typed in yet
        let waiting = try await nas("/api/reset/setup", #"{"email": "", "pending": "new@example.com", "can_send": true, "smtp": {}, "twofa": false}"#).resetSetup()
        XCTAssertEqual(waiting, ResetSetup(pending: "new@example.com", canSend: true))
        XCTAssertEqual(waiting?.isOn, false)

        // Nothing in the answer, or nothing in what's in it: it's off, and the NAS can't send
        for empty in ["{}", #"{"email": "", "pending": "", "can_send": false, "twofa": false}"#, #"{"email": null, "pending": null}"#] {
            let off = try await nas("/api/reset/setup", empty).resetSetup()
            XCTAssertEqual(off, ResetSetup(), empty)
        }
    }

    func testAnOlderOneNASHasNoResetByEmail() async throws {
        let none = try await nas("/api/reset/setup", 404, no("Not Found")).resetSetup()
        XCTAssertNil(none)
        // An answer that isn't OneNAS's is a failure, to try again: it says nothing about what this one has
        let empty = await problem { _ = try await nas("/api/reset/setup", "").resetSetup() }
        XCTAssertEqual(empty, .notOneNAS)
        let other = await problem { _ = try await nas("/api/reset/setup", 404, "<html>Not here</html>").resetSetup() }
        XCTAssertEqual(other, .unreachable("Something else answered at your OneNAS's address."))
    }

    /// What the page shows in the form's place, or that it shows the form.
    func testHowThePageStands() async throws {
        let on = Self.resetOn
        let ready = try await RecoveryEmailView.standing(at: nas { asked in
            if asked.path == "/api/config" { return (200, #"{"alerts": true}"#) }
            return asked.path == "/api/reset/setup" ? (200, on) : nil
        })
        XCTAssertEqual(ready, .ready(ResetSetup(email: "ann@example.com", canSend: true, twofa: true), alerts: true))
        XCTAssertNil(RecoveryEmailView.note(for: ready))
        XCTAssertEqual(Set(Told.asked.value), [Asked(method: "GET", path: "/api/config"), Asked(method: "GET", path: "/api/reset/setup")])

        // Whether alerts go to a phone isn't said: the page stands without those words
        let quiet = try await RecoveryEmailView.standing(at: nas("/api/reset/setup", on))
        XCTAssertEqual(quiet, .ready(ResetSetup(email: "ann@example.com", canSend: true, twofa: true), alerts: false))

        let missing = try await RecoveryEmailView.standing(at: nas("/api/reset/setup", 404, no("Not Found")))
        XCTAssertEqual(missing, .missing)
        XCTAssertEqual(RecoveryEmailView.note(for: missing)?.title, "Not on this OneNAS yet")
        XCTAssertEqual(RecoveryEmailView.note(for: missing)?.text, "This OneNAS can't reset a password by email yet. It comes with an update.")

        let notOwner = try await RecoveryEmailView.standing(at: nas("/api/reset/setup", 403, no("Your account can't do that. Ask the owner.")))
        XCTAssertEqual(notOwner, .notOwner)
        XCTAssertEqual(RecoveryEmailView.note(for: notOwner)?.title, "For the owner")
        XCTAssertEqual(RecoveryEmailView.note(for: notOwner)?.text,
                       "Only the owner's password is reset by email, and only the owner sets that up. If you forget yours, the owner can give you a new one.")
    }

    /// These are failures: the page says them where the form would be, with a way to try again.
    func testWhatThePageCantStandOn() async {
        let fault = await problem { _ = try await RecoveryEmailView.standing(at: nas("/api/reset/setup", 500, "")) }
        XCTAssertEqual(fault?.localizedDescription, "OneNAS had a problem (500).")
        let silent = await problem { _ = try await RecoveryEmailView.standing(at: nas { _ in nil }) }
        XCTAssertEqual(silent, .unreachable("OneNAS didn't answer at that address."))
        // The session has ended: that's for the app to say, at its door
        let ended = await problem { _ = try await RecoveryEmailView.standing(at: nas("/api/reset/setup", 401, no("Not signed in"))) }
        XCTAssertEqual(ended, .notSignedIn)
    }

    // ---------------------------------------------------------------- password reset by email: the changes

    func testACodeIsAskedForWithThePassword() async throws {
        let client = nas("/api/reset/email", #"{"sent_to": "ann@example.com"}"#)
        let went = try await client.sendRecoveryCode(to: "ann@example.com", password: "harbor-lantern-7")
        XCTAssertEqual(went, "ann@example.com")
        XCTAssertEqual(RecoveryEmailView.sent(to: went), "Code sent to ann@example.com. Check spam if it isn't there in a minute.")
        // First whether it's a OneNAS that's there, then the password
        XCTAssertEqual(Told.asked.value.map(\.path), ["/api/health", "/api/reset/email"])
        let sent = try XCTUnwrap(Told.asked.value.last)
        XCTAssertEqual(sent.method, "POST")
        XCTAssertEqual(sent.fields, ["email": "ann@example.com", "password": "harbor-lantern-7"])
    }

    func testThePasswordDoesntGoToWhatIsntOneNAS() async {
        // Nothing answers
        let silent = await problem { _ = try await nas { _ in nil }.sendRecoveryCode(to: "ann@example.com", password: "harbor-lantern-7") }
        XCTAssertEqual(silent, .unreachable("OneNAS didn't answer at that address."))
        XCTAssertEqual(Told.asked.value.map(\.path), ["/api/health"])
        // Something else answers at its address
        let other = await problem {
            let hotel = nas { asked in
                asked.path == "/api/health" ? (200, "<html>Sign in to the hotel's Wi-Fi</html>") : (200, #"{"ok": true}"#)
            }
            try await hotel.removeRecoveryEmail(password: "harbor-lantern-7")
        }
        XCTAssertEqual(other, .notOneNAS)
        XCTAssertEqual(Told.asked.value.map(\.path), ["/api/health"])
    }

    func testWhatThePageSaysWhenACodeCantBeSent() async {
        let refusals: [(status: Int, reply: String, words: String)] = [
            (403, no("Your password isn't right"), "Your password isn't right"),
            (429, no("Too many wrong passwords. Try again later."), "Too many wrong passwords. Try again later."),
            (400, no("That doesn't look like an email address"), "That doesn't look like an email address"),
            // The NAS points at the web's page, "above": here it's another page, and the way there is on this one
            (400, no("Set up sending email first (the server, user name and password above)"),
             "Set up sending email first. OneNAS has no email account to send a code with yet."),
            (400, no("The email server didn't accept the user name or password (Gmail and iCloud need an app password)"),
             "The email server didn't accept the user name or password (Gmail and iCloud need an app password)"),
            // Its answer got lost: the email may be on its way all the same
            (500, "", "OneNAS had a problem (500). If a code arrives all the same, pull down here and type it in."),
        ]
        for refusal in refusals {
            let client = nas("/api/reset/email", refusal.status, refusal.reply)
            let words = await said(inDoubt: RecoveryEmailView.maySend) { _ = try await client.sendRecoveryCode(to: "ann@example.com", password: "x") }
            XCTAssertEqual(words.map(RecoveryEmailView.words(forRefusal:)), refusal.words, "\(refusal.status)")
        }
    }

    func testTheCodeIsHandedIn() async throws {
        let client = nas("/api/reset/email/confirm", #"{"email": "ann@example.com"}"#)
        let now = try await client.confirmRecoveryEmail(code: "12345678")
        XCTAssertEqual(now, "ann@example.com")
        XCTAssertEqual(RecoveryEmailView.turnedOn(to: now), "Password reset by email is on, to ann@example.com")
        XCTAssertEqual(Told.asked.value.map(\.path), ["/api/reset/email/confirm"])
        XCTAssertEqual(Told.asked.value.first?.method, "POST")
        XCTAssertEqual(Told.asked.value.first?.fields, ["code": "12345678"])
    }

    /// The words for a wrong code, and for one that ran out, are the NAS's: the page shows them as they are.
    func testWhatThePageSaysOfACodeThatIsntTaken() async {
        let refusals: [(status: Int, reply: String, words: String)] = [
            (400, no("That code isn't right, or it ran out. Send a new one."), "That code isn't right, or it ran out. Send a new one."),
            (400, no("Send a code first"), "Send a code first"),
            (502, "", "OneNAS had a problem (502). It may be on all the same: pull down to look again."),
        ]
        for refusal in refusals {
            let client = nas("/api/reset/email/confirm", refusal.status, refusal.reply)
            let words = await said(inDoubt: RecoveryEmailView.mayBeOn) { _ = try await client.confirmRecoveryEmail(code: "12345678") }
            XCTAssertEqual(words, refusal.words, "\(refusal.status)")
        }
    }

    func testItIsTurnedOffWithThePassword() async throws {
        let client = nas("/api/reset/email/remove", #"{"ok": true}"#)
        try await client.removeRecoveryEmail(password: "harbor-lantern-7")
        XCTAssertEqual(Told.asked.value.map(\.path), ["/api/health", "/api/reset/email/remove"])
        XCTAssertEqual(Told.asked.value.last?.method, "POST")
        XCTAssertEqual(Told.asked.value.last?.fields, ["password": "harbor-lantern-7"])
        XCTAssertEqual(RecoveryEmailView.turnedOff, "Password reset by email is off")

        let wrong = await said(inDoubt: RecoveryEmailView.mayBeOff) {
            try await nas("/api/reset/email/remove", 403, no("Your password isn't right")).removeRecoveryEmail(password: "x")
        }
        XCTAssertEqual(wrong, "Your password isn't right")
        let lost = await said(inDoubt: RecoveryEmailView.mayBeOff) {
            try await nas("/api/reset/email/remove", 500, "").removeRecoveryEmail(password: "x")
        }
        XCTAssertEqual(lost, "OneNAS had a problem (500). It may be off all the same: pull down to look again.")
    }

    // ---------------------------------------------------------------- password reset by email: the page's words

    func testTheLineOverThePageIsTheWebs() {
        let start = "If you forget your password, “Forgot password?” on the sign-in page emails a one-time code to the address below. "
        let with = "Because two-step sign-in is on, a reset also needs your authenticator app or a recovery code."
        let without = "Turn on two-step sign-in too: then someone who gets into your email still can't reset it."
        XCTAssertEqual(RecoveryEmailView.intro(twofa: true, alerts: false), start + with + " Every browser is signed out after a reset, and you're told by email.")
        XCTAssertEqual(RecoveryEmailView.intro(twofa: false, alerts: false), start + without + " Every browser is signed out after a reset, and you're told by email.")
        XCTAssertEqual(RecoveryEmailView.intro(twofa: true, alerts: true), start + with + " Every browser is signed out after a reset, and you're told by email and on your phone.")
        XCTAssertEqual(RecoveryEmailView.intro(twofa: false, alerts: true), start + without + " Every browser is signed out after a reset, and you're told by email and on your phone.")
    }

    func testWhatIsOnAndWhatIsWaitedFor() {
        XCTAssertEqual(RecoveryEmailView.fieldTitle(isOn: false), "Recovery email address")
        XCTAssertEqual(RecoveryEmailView.fieldTitle(isOn: true), "Use a different address")
        let goes = RecoveryEmailView.goesTo("ann@example.com")
        XCTAssertEqual(String(goes.characters), "Reset codes go to ann@example.com.")
        // The address stands out, as on the web
        let strong = goes.runs.filter { $0.inlinePresentationIntent == .stronglyEmphasized }.map { String(goes[$0.range].characters) }
        XCTAssertEqual(strong, ["ann@example.com"])

        let waiting = "A code of 8 digits went to new@example.com. It works for 15 minutes. Check spam if it isn't there in a minute."
        XCTAssertEqual(RecoveryEmailView.waitingWords(for: "new@example.com"), waiting)
        // With another address on, it says whose place the new one takes before anything is confirmed
        XCTAssertEqual(RecoveryEmailView.waitingWords(for: "new@example.com", inPlaceOf: "ann@example.com"),
                       waiting + " Once it's confirmed, reset codes go there and no longer to ann@example.com.")
        XCTAssertEqual(RecoveryEmailView.waitingWords(for: "new@example.com", inPlaceOf: "new@example.com"), waiting)
    }

    func testWhenACodeCanBeAskedFor() {
        let can = ResetSetup(canSend: true), cant = ResetSetup()
        XCTAssertTrue(RecoveryEmailView.canSend("ann@example.com", can))
        XCTAssertTrue(RecoveryEmailView.canSend("  ann@example.com \n", can))
        XCTAssertEqual(RecoveryEmailView.address("  ann@example.com \n"), "ann@example.com")
        // Whether it's an address is for the NAS to say. Nothing at all is nothing to send
        XCTAssertTrue(RecoveryEmailView.canSend("ann", can))
        XCTAssertFalse(RecoveryEmailView.canSend("", can))
        XCTAssertFalse(RecoveryEmailView.canSend("  \n", can))
        // The NAS has no email account to send with: the page says so, over the way to where one is set
        XCTAssertFalse(RecoveryEmailView.canSend("ann@example.com", cant))
        XCTAssertEqual(RecoveryEmailView.cantSend, "Set up sending email first. OneNAS has no email account to send a code with yet.")
    }

    /// Anything else the NAS would count as a wrong try, of which a code has five.
    func testACodeIsEightDigits() {
        for typed in ["12345678", "1234 5678", " 1234-5678 ", "١٢٣٤ ٥٦٧٨", "１２３４５６７８"] {
            XCTAssertEqual(RecoveryEmailView.digits(in: typed), "12345678", typed)
            XCTAssertTrue(RecoveryEmailView.canConfirm(typed), typed)
        }
        for typed in ["", "1234", "1234 567", "1234 5678 9", "abcd efgh", "½¼¾ 12345", "十二"] {
            XCTAssertFalse(RecoveryEmailView.canConfirm(typed), typed)
        }
        // As the web's field: a code with room for spaces
        XCTAssertEqual(RecoveryEmailView.longest, 12)
    }

    func testWhatThePasswordIsAskedFor() {
        typealias Question = RecoveryEmailView.Question
        let sure = "\n\nType your OneNAS password, to be sure it's you."
        let first = Question.send("ann@example.com", replacing: false), next = Question.send("ann@example.com", replacing: true)
        XCTAssertEqual(first.title, "Set the recovery email")
        XCTAssertEqual(first.text, "A confirmation code goes to ann@example.com." + sure)
        XCTAssertEqual(first.yes, "Send the code")
        // A code that went out before stops working: said before it's asked for
        XCTAssertEqual(next.text, "A confirmation code goes to ann@example.com. The code sent before stops working." + sure)
        XCTAssertEqual(Question.again("ann@example.com").title, "Set the recovery email")
        XCTAssertEqual(Question.again("ann@example.com").text, "A new code goes to ann@example.com. The one before stops working." + sure)
        XCTAssertEqual(Question.again("ann@example.com").yes, "Send the code")
        XCTAssertEqual(Question.turnOff.title, "Turn off password reset by email")
        XCTAssertEqual(Question.turnOff.text, "A forgotten password can then only be reset on the NAS itself." + sure)
        XCTAssertEqual(Question.turnOff.yes, "Turn off")
    }

    func testWhatVoiceOverHearsWhileTheNASIsAtIt() {
        XCTAssertEqual(RecoveryEmailView.Doing.sending.words, "Sending the code")
        XCTAssertEqual(RecoveryEmailView.Doing.sendingAgain.words, "Sending the code")
        XCTAssertEqual(RecoveryEmailView.Doing.confirming.words, "Checking the code")
        XCTAssertEqual(RecoveryEmailView.Doing.turningOff.words, "Turning it off")
    }

    // ---------------------------------------------------------------- a phone without the app: the calls

    func testWhatAddingAPhoneStartsFrom() async throws {
        let reply = #"""
            {"devices": [{"id": 1, "name": "iPhone", "folder": "Inbox", "created_at": "2026-12-01T10:00:00+00:00", "last_used": null, "files": 0},
                         {"id": 2, "name": "Kit's Pixel", "folder": "Inbox/Phone", "created_at": "2026-12-02T10:00:00+00:00", "last_used": "2026-12-03T14:10:00+00:00", "files": 12}],
             "url": "http://nas:8484/api/send", "folder": "Inbox"}
            """#
        let two = try await nas("/api/phone", reply).phoneSetup()
        XCTAssertEqual(two, PhoneSetup(folder: "Inbox", phones: 2))
        XCTAssertEqual(Told.asked.value, [Asked(method: "GET", path: "/api/phone")])
        XCTAssertNil(AddPhoneView.note(for: .ready(PhoneSetup(folder: "Inbox", phones: 2))), "There's room: the page shows its form")

        // An account that can send nowhere else is told its own folder
        let own = try await nas("/api/phone", #"{"devices": [], "url": "http://nas:8484/api/send", "folder": "Homes/Kit"}"#).phoneSetup()
        XCTAssertEqual(own, PhoneSetup(folder: "Homes/Kit", phones: 0))

        // Nothing in the answer, or nothing in what's in it: the Inbox, and no phone yet
        for empty in ["{}", #"{"devices": [], "folder": ""}"#, #"{"devices": null, "folder": null}"#] {
            let none = try await nas("/api/phone", empty).phoneSetup()
            XCTAssertEqual(none, PhoneSetup(), empty)
        }
    }

    func testAnAccountHasRoomForTwentyPhones() async throws {
        let twenty = (1...20).map { #"{"id": \#($0), "name": "Phone \#($0)"}"# }.joined(separator: ", ")
        let full = try await nas("/api/phone", #"{"devices": [\#(twenty)], "folder": "Inbox"}"#).phoneSetup()
        XCTAssertEqual(full?.phones, 20)
        XCTAssertEqual(full?.isFull, true)
        // The page says so where its form would be: the NAS would only refuse the key
        let start = try await AddPhoneView.start(at: nas("/api/phone", #"{"devices": [\#(twenty)], "folder": "Inbox"}"#))
        XCTAssertEqual(start, .ready(PhoneSetup(phones: 20)))
        XCTAssertEqual(AddPhoneView.note(for: start)?.title, "No room for another phone")
        XCTAssertEqual(AddPhoneView.note(for: start)?.text,
                       "This account has 20 phones, as many as it can have. Remove a device you don't use first: swipe it in the list of phones.")
        XCTAssertNil(AddPhoneView.note(for: .ready(PhoneSetup(phones: 19))))
    }

    func testAnOlderOneNASTakesNothingFromAPhone() async throws {
        let none = try await nas("/api/phone", 404, no("Not Found")).phoneSetup()
        XCTAssertNil(none)
        let missing = try await AddPhoneView.start(at: nas("/api/phone", 404, no("Not Found")))
        XCTAssertEqual(missing, .missing)
        XCTAssertEqual(AddPhoneView.note(for: missing)?.title, "Not on this OneNAS yet")
        XCTAssertEqual(AddPhoneView.note(for: missing)?.text, "This OneNAS can't take files from a phone's share menu yet. It comes with an update.")
    }

    /// What the page shows in the form's place, or that it shows the form.
    func testHowAddingAPhoneStarts() async throws {
        let ready = try await AddPhoneView.start(at: nas("/api/phone", #"{"devices": [{"id": 1, "name": "iPhone"}], "folder": "Homes/Kit"}"#))
        XCTAssertEqual(ready, .ready(PhoneSetup(folder: "Homes/Kit", phones: 1)))
        XCTAssertNil(AddPhoneView.note(for: ready))
        XCTAssertEqual(Told.asked.value, [Asked(method: "GET", path: "/api/phone")])

        // An account the NAS won't have add a phone is told so in the NAS's words, with nothing to tap that would fail
        let refused = try await AddPhoneView.start(at: nas("/api/phone", 403, no("Your account can't do that. Ask the owner.")))
        XCTAssertEqual(refused, .refused("Your account can't do that. Ask the owner."))
        XCTAssertEqual(AddPhoneView.note(for: refused)?.title, "Not for this account")
        XCTAssertEqual(AddPhoneView.note(for: refused)?.text, "Your account can't do that. Ask the owner.")

        // These are failures: the page says them where the form would be, with a way to try again
        let fault = await problem { _ = try await AddPhoneView.start(at: nas("/api/phone", 500, "")) }
        XCTAssertEqual(fault?.localizedDescription, "OneNAS had a problem (500).")
        let silent = await problem { _ = try await AddPhoneView.start(at: nas { _ in nil }) }
        XCTAssertEqual(silent, .unreachable("OneNAS didn't answer at that address."))
        let ended = await problem { _ = try await AddPhoneView.start(at: nas("/api/phone", 401, no("Not signed in"))) }
        XCTAssertEqual(ended, .notSignedIn)
    }

    func testAPhoneIsAddedByItsNameAndFolder() async throws {
        let client = nas("/api/phone", #"{"id": 7, "key": "on_abc-DEF_123", "url": "http://nas:8484/api/send", "folder": "Inbox/Phone"}"#)
        let made = try await client.addPhone(named: "Kit's Pixel", into: "Inbox/Phone")
        XCTAssertEqual(made.id, 7)
        XCTAssertEqual(made.key, "on_abc-DEF_123")
        XCTAssertEqual(made.url, "http://nas:8484/api/send")
        XCTAssertEqual(made.folder, "Inbox/Phone")
        XCTAssertEqual(Told.asked.value.map(\.path), ["/api/phone"])
        XCTAssertEqual(Told.asked.value.first?.method, "POST")
        XCTAssertEqual(Told.asked.value.first?.fields, ["name": "Kit's Pixel", "folder": "Inbox/Phone"])
    }

    func testWhatThePageSaysWhenAPhoneCantBeAdded() async {
        let refusals: [(status: Int, reply: String, words: String)] = [
            (400, no("Remove a device you don't use first"), "Remove a device you don't use first"),
            (403, no("Your account can send into your own folder"), "Your account can send into your own folder"),
            (400, no("That's in a locked folder"), "That's in a locked folder"),
            // What the NAS says of a folder this account isn't shown
            (404, no("not found"), "Your account can't use that folder."),
            // And what a OneNAS from before phones could send says of any address it doesn't have
            (404, no("Not Found"), "This OneNAS can't take files from a phone's share menu yet. It comes with an update."),
            // Its answer got lost: there may be a key now that nobody has
            (500, "", "OneNAS had a problem (500). It may have made a key all the same, one that nobody has: if Kit's Pixel is in the list of phones now, turn it off there."),
        ]
        for refusal in refusals {
            let client = nas("/api/phone", refusal.status, refusal.reply)
            let words = await said(inDoubt: AddPhoneView.mayHaveMade("Kit's Pixel")) { _ = try await client.addPhone(named: "Kit's Pixel", into: "Inbox/Phone") }
            XCTAssertEqual(words, refusal.words, "\(refusal.status) \(refusal.reply)")
        }
    }

    // ---------------------------------------------------------------- a phone without the app: the page's words

    func testANameAsTheNASTakesIt() {
        XCTAssertEqual(AddPhoneView.named("  Kit's Pixel \n"), "Kit's Pixel")
        XCTAssertEqual(AddPhoneView.named(String(repeating: "a", count: 80)), String(repeating: "a", count: 60))
        XCTAssertEqual(AddPhoneView.longest, 60)
        XCTAssertTrue(AddPhoneView.canAdd(name: "iPhone", folder: "Inbox"))
        XCTAssertFalse(AddPhoneView.canAdd(name: "  ", folder: "Inbox"))
        XCTAssertFalse(AddPhoneView.canAdd(name: "iPhone", folder: ""))
    }

    func testWhichFoldersAnAccountsPhonesCanSendInto() {
        let owner = Me(name: "Sam", role: "owner", owner: true, home: nil, folders: [])
        let editor = Me(name: "Ana", role: "editor", owner: false, home: "Homes/Ana", folders: [])
        let viewer = Me(name: "Kit", role: "viewer", owner: false, home: "Homes/Kit", folders: nil)
        let limited = Me(name: "Guest", role: "editor", owner: false, home: "Homes/Guest", folders: ["Photos/Trips"])
        // The owner, and an account that files everywhere, choose. So does one the NAS hasn't said anything about yet
        for me in [owner, editor, nil] as [Me?] {
            XCTAssertNil(AddPhoneView.ownFolder(me))
            XCTAssertNil(AddPhoneView.ownOnly(me))
            XCTAssertTrue(AddPhoneView.mayUse("Inbox", me: me))
            XCTAssertTrue(AddPhoneView.mayUse("Photos/Trips", me: me))
        }
        // One that only looks: its own folder, and what's in it
        XCTAssertEqual(AddPhoneView.ownFolder(viewer), "Homes/Kit")
        XCTAssertEqual(AddPhoneView.ownOnly(viewer), "Your account can send into your own folder, Homes/Kit, or a folder inside it.")
        XCTAssertTrue(AddPhoneView.mayUse("Homes/Kit", me: viewer))
        XCTAssertTrue(AddPhoneView.mayUse("Homes/Kit/From my phone", me: viewer))
        XCTAssertFalse(AddPhoneView.mayUse("Inbox", me: viewer))
        XCTAssertFalse(AddPhoneView.mayUse("Homes", me: viewer))
        XCTAssertFalse(AddPhoneView.mayUse("Homes/Kitty", me: viewer))
        // One that's kept to some folders: not those, its own
        XCTAssertEqual(AddPhoneView.ownFolder(limited), "Homes/Guest")
        XCTAssertFalse(AddPhoneView.mayUse("Photos/Trips", me: limited))
        XCTAssertTrue(AddPhoneView.mayUse("Homes/Guest/Phone", me: limited))
        // As the NAS compares: by how the name is written, and not by how it reads
        let zoe = Me(name: "Zoë", role: "viewer", owner: false, home: "Homes/Zo\u{EB}", folders: nil)
        XCTAssertTrue(AddPhoneView.mayUse("Homes/Zo\u{EB}/Phone", me: zoe))
        XCTAssertFalse(AddPhoneView.mayUse("Homes/Zoe\u{308}", me: zoe))
        // An older OneNAS doesn't say which folder is an account's own: then it's the NAS that says no
        let unknown = Me(name: "Kit", role: "viewer", owner: false, home: nil, folders: nil)
        XCTAssertNil(AddPhoneView.ownFolder(unknown))
        XCTAssertTrue(AddPhoneView.mayUse("Inbox", me: unknown))
    }

    func testTheStepsAreTheWebs() {
        let steps = AddPhoneView.steps(url: "http://nas:8484/api/send", key: "on_abc")
        XCTAssertEqual(steps.count, 7)
        // What has to be pasted in on the phone, each with a button of its own that copies it
        let pasted = steps.joined().compactMap { piece -> String? in
            if case .paste(let value, _, _) = piece { return value }
            return nil
        }
        XCTAssertEqual(pasted, ["http://nas:8484/api/send", "Authorization", "Bearer on_abc"])
        let buttons = steps.joined().compactMap { piece -> String? in
            if case .paste(_, let name, let id) = piece { return "Copy \(name) (\(id))" }
            return nil
        }
        XCTAssertEqual(buttons, ["Copy the address (copyAddress)", "Copy the header's name (copyHeader)", "Copy the header's value, with the key (copyValue)"])
        let words = steps.map { step in
            step.compactMap { piece -> String? in
                if case .words(let said) = piece { return AddPhoneView.plain(said) }
                return nil
            }.joined(separator: " … ")
        }
        XCTAssertEqual(words, [
            "Open the Shortcuts app and tap +. Name it Send to OneNAS.",
            "Tap the ⓘ and turn on Show in Share Sheet.",
            "Add the action Repeat with Each. It fills in Shortcut Input.",
            "Inside the repeat, add Get Contents of URL, and paste this as the URL:",
            "Tap the arrow to show more. Set Method to POST.",
            "Under Headers, add one named … with the value",
            "Set Request Body to Form. Tap Add new field, choose File, type “file” as its key, and pick Repeat Item as its value.",
        ])
        // What the web has in bold is bold here
        let first = AddPhoneView.marked("Open the **Shortcuts** app and tap **+**. Name it **Send to OneNAS**.")
        let bold = first.runs.filter { $0.inlinePresentationIntent == .stronglyEmphasized }.map { String(first[$0.range].characters) }
        XCTAssertEqual(bold, ["Shortcuts", "+", "Send to OneNAS"])
        XCTAssertEqual(AddPhoneView.header, "Authorization")
        XCTAssertEqual(AddPhoneView.value(with: "on_abc"), "Bearer on_abc")
    }

    /// The whole of it as it's sent to the phone: every value on a line of its own, to be picked up there.
    func testWhatIsSentToThePhone() {
        XCTAssertEqual(AddPhoneView.instructions(name: "Kit's Pixel", folder: "Inbox/Phone", url: "http://nas:8484/api/send", key: "on_abc"), """
            Send to OneNAS from the share menu: setting up Kit's Pixel

            The key in step 6 can only add files to Inbox/Phone. Whoever has it can do that, so keep these steps to yourself.

            On an iPhone:
            1. Open the Shortcuts app and tap +. Name it Send to OneNAS.
            2. Tap the ⓘ and turn on Show in Share Sheet.
            3. Add the action Repeat with Each. It fills in Shortcut Input.
            4. Inside the repeat, add Get Contents of URL, and paste this as the URL:
            http://nas:8484/api/send
            5. Tap the arrow to show more. Set Method to POST.
            6. Under Headers, add one named
            Authorization
            with the value
            Bearer on_abc
            7. Set Request Body to Form. Tap Add new field, choose File, type “file” as its key, and pick Repeat Item as its value.

            Then in Photos or Files: Share → Send to OneNAS. iPhone asks once whether it may connect. Away from home, the phone needs a way in, like Tailscale (the Remote access add-on).

            On Android:
            Android has no Shortcuts app. An app that can send what's shared with it as a web request does the same there: a POST to the address in step 4, with the header and its value from step 6, and the file as a form's field named “file”.
            """)
        // An address the phone can't use is said there too, before anybody starts on the steps
        let local = AddPhoneView.instructions(name: "iPhone", folder: "Inbox", url: "http://localhost:8484/api/send", key: "on_abc")
        XCTAssertTrue(local.contains("\n\nThe phone can't reach http://localhost:8484/api/send. Open OneNAS by the address the phone uses, then add the phone again.\n\nOn an iPhone:\n"))
    }

    func testAnAddressOnlyTheNASItselfCanUse() {
        for url in ["http://localhost:8484/api/send", "https://localhost/api/send", "http://127.0.0.1:8484/api/send"] {
            XCTAssertTrue(AddPhoneView.cantReach(url), url)
        }
        for url in ["http://192.168.1.20:8484/api/send", "https://nas.example.com/api/send", "http://nas.local:8484/api/send", "localhost:8484/api/send", "ftp://localhost/api/send", ""] {
            XCTAssertFalse(AddPhoneView.cantReach(url), url)
        }
        XCTAssertEqual(AddPhoneView.unreachable("http://localhost:8484/api/send"),
                       "The phone can't reach http://localhost:8484/api/send. Open OneNAS by the address the phone uses, then add the phone again.")
    }

    func testWhatTheKeyIsGoodForAndWhatDoneAsks() {
        XCTAssertEqual(AddPhoneView.limits(name: "Kit's Pixel", folder: "Inbox/Phone"),
                       "It can add files to Inbox/Phone and nothing else. To take it back, turn Kit's Pixel off in the list of phones: its shortcut stops working.")
        XCTAssertEqual(AddPhoneView.unkept("Kit's Pixel"),
                       "It's shown only now, and it hasn't been copied or sent on. To get another one, turn Kit's Pixel off in the list of phones and add it again.")
        XCTAssertEqual(AddPhoneView.easiest, "Easiest is to send these steps to the phone itself, so you can copy and paste there. The key is shown only now.")
        XCTAssertEqual(AddPhoneView.about,
                       "For a phone that doesn't have this app. It sends a photo, video or file to OneNAS from its share menu, without opening OneNAS. Each phone gets its own key, which can only add files to one folder.")
    }
}
