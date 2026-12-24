import XCTest
@testable import OneNAS

/// What a page of the NAS's settings sends and what it keeps, and signing everyone else out. No
/// server needed: the replies are made here.
final class SettingsFixTests: XCTestCase {
    /// Answers each request as it's told to, or not at all, and keeps what was asked.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (String) -> (status: Int, body: String)?>({ _ in nil })
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append(url.path)
            guard let reply = Self.answer.value(url.path),
                  let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ answer: @escaping @Sendable (String) -> (status: Int, body: String)?) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    // ---------------------------------------------------------------- numbers

    func testATypedNumberCountsOnceItsWhole() {
        for (typed, want) in [("30", 30), ("0", 0), ("3650", 3650), (" 45 ", 45), ("007", 7), ("٣٠", 30), ("۴۵", 45)] {
            XCTAssertEqual(UnsavedSettings.number(typed, in: 0...3650), want, typed)
        }
        for typed in ["", " ", "3651", "-1", "+5", "1.5", "1,000", "30 days", "3 0", "½", "十", String(repeating: "9", count: 40)] {
            XCTAssertNil(UnsavedSettings.number(typed, in: 0...3650), typed)
        }
        // Too little isn't made the least there is: it may be the first digit of more
        XCTAssertNil(UnsavedSettings.number("4", in: 5...1440))
        XCTAssertEqual(UnsavedSettings.number("45", in: 5...1440), 45)
        // Where the NAS has no most, as for how often it looks for new files, the app has none either
        let open = 5...SettingField.anyMore
        XCTAssertEqual(UnsavedSettings.number("10080", in: open), 10080)
        XCTAssertNil(UnsavedSettings.number("4", in: open))
        XCTAssertNil(UnsavedSettings.number(String(repeating: "9", count: 40), in: open), "And still doesn't trip over a number no field holds")
        XCTAssertEqual(UnsavedSettings.span(open), "5 or more")
        XCTAssertEqual(UnsavedSettings.wanted(open), "Type a number of 5 or more.")
        XCTAssertEqual(UnsavedSettings.span(0...23), "0 to 23")
        XCTAssertEqual(UnsavedSettings.wanted(0...23), "Type a number from 0 to 23.")
    }

    /// Both digits of 30 deleted: the 3 on the way there is nothing to empty the Trash by.
    func testAClearedNumberIsNoChangeToSend() {
        let now = J.i(30)
        var page = UnsavedSettings()
        page.type("3", for: "trash_days", in: 0...3650, from: now)
        XCTAssertEqual(page.edits, ["trash_days": 3])
        page.type("", for: "trash_days", in: 0...3650, from: now)
        XCTAssertEqual(page.edits, [:])
        XCTAssertEqual(page.typed, ["trash_days": ""], "The field stays empty")
        XCTAssertEqual(page.unfinished, ["trash_days"])
        page.type("0", for: "trash_days", in: 0...3650, from: now)
        XCTAssertEqual(page.send(), ["trash_days": 0])
        XCTAssertEqual(page.unfinished, [])
    }

    func testTheNASsOwnNumberTypedAgainIsNoChange() {
        var page = UnsavedSettings()
        page.type("6", for: "trash_days", in: 0...3650, from: 30)
        page.type("30", for: "trash_days", in: 0...3650, from: 30)
        XCTAssertEqual(page.edits, [:])
        XCTAssertEqual(page.typed, [:])
        page.type("030", for: "trash_days", in: 0...3650, from: 30)
        XCTAssertEqual(page.edits, [:])
        XCTAssertEqual(page.unfinished, [])
        // One that was set in the web app, to more than is offered here
        page.type("288", for: "scan_interval_min", in: 5...1440, from: 2880)
        XCTAssertEqual(page.edits, ["scan_interval_min": 288])
        page.type("2880", for: "scan_interval_min", in: 5...1440, from: 2880)
        XCTAssertEqual(page.edits, [:])
        XCTAssertEqual(page.unfinished, [])
    }

    /// The least and the most there is to type are what the NAS takes, so no other number is stored.
    func testTheRangesAreTheNASs() {
        var ranges: [String: ClosedRange<Int>] = [:], percents: [String: ClosedRange<Int>] = [:]
        for field in (SettingGroup.all.flatMap(\.parts) + [.reset, .homes]).flatMap(\.blocks).flatMap(\.fields) {
            if case .number(let range) = field.kind { ranges[field.key] = range }
            if case .percent(let range) = field.kind { percents[field.key] = range }
        }
        // These two have a least and no most on the NAS (config.py: max(5, int(v)), max(2, int(v))), as on the web
        XCTAssertEqual(ranges["scan_interval_min"], 5...SettingField.anyMore)
        XCTAssertEqual(ranges["mail_interval_min"], 2...SettingField.anyMore)
        XCTAssertEqual(ranges["files_offsite_days"], 1...3650)
        XCTAssertEqual(ranges["trash_days"], 0...3650)
        XCTAssertEqual(percents, ["suggest_min_confidence": 50...98, "auto_file_min": 75...99])
    }

    func testAPercentageIsShownAsItIs() {
        XCTAssertEqual(SettingsForm.percent(.d(0.73)), 73)
        XCTAssertEqual(SettingsForm.percent(.d(0.57)), 57)
        XCTAssertEqual(SettingsForm.percent(.d(0.98)), 98)
        XCTAssertEqual(SettingsForm.percent(.i(1)), 100)
        // The slider stops at every percent, as the web app's does, and is at its end for what's past it
        XCTAssertEqual(SettingsForm.slid(73, in: 50...98), 73)
        XCTAssertEqual(SettingsForm.slid(42, in: 50...98), 50)
        XCTAssertEqual(SettingsForm.slid(100, in: 75...99), 99)
        XCTAssertEqual(SettingsForm.sure(81, own: .d(0.73)), .d(0.81))
        XCTAssertEqual(SettingsForm.sure(80.6, own: .d(0.73)), .d(0.81))
        // Back where the NAS has it, it's the NAS's own value again, and nothing to save
        XCTAssertEqual(SettingsForm.sure(73, own: .d(0.7300000001)), .d(0.7300000001))
        XCTAssertEqual(SettingsForm.sure(1, own: .i(1)), .d(0.01))
        XCTAssertEqual(SettingsForm.sure(100, own: .i(1)), .i(1))
    }

    /// "Find a setting" finds the account's own options too, as the web app's search does.
    @MainActor func testAnAccountsOwnOptionsAreFoundToo() {
        let own = SettingHit.own(for: nil)
        let blur = SettingHit.find("blur", in: SettingHit.all + own)
        // The NAS's check that marks such photos, and the account's own choice of what's done with them
        XCTAssertEqual(blur.map(\.label), ["Check photos and videos for nudity", "Photos with nudity or sexual content"])
        XCTAssertEqual(blur.last?.path, "Your options › Photos & videos")
        XCTAssertTrue(blur.last.map { if case .options("photos") = $0.place { true } else { false } } ?? false)
        // A page of options is found by its name, after the NAS's own settings of that name
        let menu = SettingHit.find("menu options", in: SettingHit.all + own)
        XCTAssertEqual(menu.first?.label, "Menu options")
        // What can be chosen finds its option
        XCTAssertTrue(SettingHit.find("overdue only", in: own).contains { $0.id == "options|menu|menu.badge_due" })
        // The web's six "share one menu item" switches are named for a page each: one row for them, as in the
        // web's search, and none that reads as the page itself
        XCTAssertEqual(own.filter { $0.id.contains("merge") }.map(\.label), ["Pages that share one menu item in the web app"])
        XCTAssertFalse(own.contains { ["Browse", "Photos", "Clean up", "History", "System", "Review"].contains($0.label) })
        XCTAssertEqual(SettingHit.find("share one menu item", in: own).first?.id, "options|menu|merges")
        // From how many Review's count shows isn't on the Menu's page while the count is off: not found then either
        XCTAssertTrue(SettingHit.find("review's count from", in: own).contains { $0.id == "options|menu|menu.badge_review_min" })
        XCTAssertFalse(SettingHit.own(for: nil, reviewCount: false).contains { $0.id == "options|menu|menu.badge_review_min" })
        // Every hit has an id of its own, or the list would mix two rows up
        let all = SettingHit.all + own
        XCTAssertEqual(Set(all.map(\.id)).count, all.count)
        // And nothing of the NAS's own settings is lost among them
        XCTAssertEqual(SettingHit.find("trash", in: all).first?.label, SettingHit.find("trash", in: SettingHit.all).first?.label)
        // The sliders say "70% sure" under their line, which is the end of that line on the web: found by it too
        XCTAssertEqual(Set(SettingHit.find("how sure", in: SettingHit.all).map(\.label)), ["Only suggest moves when it's at least", "…when it's at least"])
    }

    // ---------------------------------------------------------------- trying a connection

    /// The mail server's port is tried as its field stands: emptied, it's the usual one (as on the web), and
    /// what's no port isn't tried with the saved one in its place.
    func testThePortThatIsTriedIsTheOneInTheField() {
        XCTAssertNil(SettingsForm.port(typed: nil), "Nothing typed: the saved one")
        XCTAssertEqual(SettingsForm.port(typed: ""), 0)
        XCTAssertEqual(SettingsForm.port(typed: "  "), 0)
        XCTAssertEqual(SettingsForm.port(typed: "143"), 143)
        XCTAssertEqual(SettingsForm.port(typed: " 993 "), 993)
        XCTAssertNil(SettingsForm.port(typed: "99300"))
        XCTAssertNil(SettingsForm.port(typed: "0"))
        XCTAssertNil(SettingsForm.port(typed: "imap"))
        // An emptied field is in the form's books as unfinished, and goes to the NAS as 993
        var unsaved = UnsavedSettings()
        unsaved.type("", for: "mail_port", in: 1...65535, from: .i(143))
        XCTAssertTrue(unsaved.unfinished.contains("mail_port"))
        XCTAssertEqual(SettingsForm.port(typed: unsaved.typed["mail_port"]), 0)
        XCTAssertEqual(ConnectionTest.mail(host: "h", port: 0, user: "u", password: "", folder: "").body,
                       ["service": "mail", "host": "h", "port": 993, "user": "u", "token": "", "folder": ""])
        // Two tries are the same only while every field is
        XCTAssertNotEqual(ConnectionTest.immich(url: "http://a:2283", key: ""), ConnectionTest.immich(url: "http://b:2283", key: ""))
    }

    /// "Test connection" sends the fields as they stand, to the route the web app uses for each.
    func testAConnectionIsTriedWithWhatIsTyped() async throws {
        let client = nas { path in
            switch path {
            case "/api/setup/test": (200, #"{"ok": true, "message": "Connected to Immich"}"#)
            case "/api/transcribe/test": (200, #"{"ok": false, "message": "The server answered 401"}"#)
            default: nil
            }
        }
        let immich = ConnectionTest.immich(url: " http://host.docker.internal:2283 ", key: "")
        XCTAssertEqual(immich.path, "/api/setup/test")
        XCTAssertEqual(immich.body, ["service": "immich", "url": "http://host.docker.internal:2283", "token": ""])
        XCTAssertNil(immich.patience)
        let went = try await client.test(immich)
        XCTAssertEqual(went, Tested(ok: true, message: "Connected to Immich"))
        XCTAssertEqual(ConnectionTest.words(went), "Connected to Immich")

        let mail = ConnectionTest.mail(host: "imap.example.com ", port: 0, user: " me@example.com", password: " app password ", folder: "")
        XCTAssertEqual(mail.path, "/api/setup/test")
        // No port typed is the usual one, as on the web; a password goes exactly as it was typed
        XCTAssertEqual(mail.body, ["service": "mail", "host": "imap.example.com", "port": 993, "user": "me@example.com", "token": " app password ", "folder": ""])
        XCTAssertEqual(ConnectionTest.mail(host: "h", port: 143, user: "u", password: "", folder: "Bills").body,
                       ["service": "mail", "host": "h", "port": 143, "user": "u", "token": "", "folder": "Bills"])
        // The NAS tries each of a mail server's addresses for half a minute before it says why it couldn't:
        // the iPhone doesn't give up before the answer is there
        XCTAssertGreaterThanOrEqual(mail.patience ?? 0, 300)

        let speech = ConnectionTest.speech(url: "http://192.168.1.20:8000/v1", model: "whisper-1", key: "")
        XCTAssertEqual(speech.path, "/api/transcribe/test")
        XCTAssertEqual(speech.body, ["url": "http://192.168.1.20:8000/v1", "model": "whisper-1", "key": ""])
        XCTAssertEqual(speech.waiting, "Testing… (a first run can take a minute while the server loads its model)")
        XCTAssertEqual(immich.waiting, "Testing…")
        let failed = try await client.test(speech)
        XCTAssertFalse(failed.ok)
        XCTAssertEqual(ConnectionTest.words(failed), "The server answered 401")
        XCTAssertEqual(Told.asked.value, ["/api/setup/test", "/api/transcribe/test"])
        // A NAS that says nothing still gets a word
        XCTAssertEqual(ConnectionTest.words(Tested(ok: true)), "Connected.")
        XCTAssertEqual(ConnectionTest.words(Tested(ok: false, message: "")), "It didn't connect.")
    }

    // ---------------------------------------------------------------- saving

    func testWhatIsTypedWhileSavingIsStillToBeSaved() {
        var page = UnsavedSettings()
        page.set("music_menu", false, from: true)
        page.set("inbox_folder", "In", from: "Inbox")
        page.type("60", for: "trash_days", in: 0...3650, from: 30)
        XCTAssertEqual(page.send(), ["music_menu": false, "inbox_folder": "In", "trash_days": 60])
        page.set("inbox_folder", "In tray", from: "Inbox")
        page.type("", for: "backup_warn_days", in: 1...90, from: 3)
        page.settle(with: ["music_menu": false, "inbox_folder": "In", "trash_days": 60, "backup_warn_days": 3], saved: true)
        XCTAssertEqual(page.edits, ["inbox_folder": "In tray"])
        XCTAssertEqual(page.typed, ["backup_warn_days": ""])
        XCTAssertEqual(page.unfinished, ["backup_warn_days"])
    }

    /// Put back while the change is on its way: the NAS has the change by then, so it's one again.
    func testGoingBackWhileSavingIsAChange() {
        var page = UnsavedSettings()
        page.type("60", for: "trash_days", in: 0...3650, from: 30)
        page.set("music_menu", false, from: true)
        _ = page.send()
        page.type("30", for: "trash_days", in: 0...3650, from: 30)
        page.set("music_menu", true, from: true)
        page.settle(with: ["trash_days": 60, "music_menu": false], saved: true)
        XCTAssertEqual(page.edits, ["trash_days": 30, "music_menu": true])
        // It wasn't saved after all: then there's nothing left to change
        _ = page.send()
        page.settle(with: ["trash_days": 30, "music_menu": true], saved: false)
        XCTAssertEqual(page.edits, [:])
    }

    /// The Trash's 3 days were sent and the answer got lost: the NAS may have them. The old 30 typed
    /// again is a change to send then, or the Trash would be emptied by the 3.
    func testGoingBackAfterALostAnswerIsAChange() {
        var page = UnsavedSettings()
        page.type("3", for: "trash_days", in: 0...3650, from: 30)
        _ = page.send()
        page.lose(went: true)
        XCTAssertEqual(page.edits, ["trash_days": 3], "It's still to be saved")
        page.type("30", for: "trash_days", in: 0...3650, from: 30)
        XCTAssertEqual(page.send(), ["trash_days": 30])
        XCTAssertTrue(page.settle(with: ["trash_days": 30], saved: true))
        // The NAS has said what it has, so its own number is no change any more
        page.type("3", for: "trash_days", in: 0...3650, from: 30)
        page.type("30", for: "trash_days", in: 0...3650, from: 30)
        XCTAssertEqual(page.edits, [:])
        // Nor is it when nothing ever left this iPhone
        page.type("3", for: "trash_days", in: 0...3650, from: 30)
        _ = page.send()
        page.lose(went: false)
        page.type("30", for: "trash_days", in: 0...3650, from: 30)
        XCTAssertEqual(page.edits, [:])
    }

    /// The answer got lost, and the NAS was asked what it has: all of it is there, or some.
    func testWhatIsThereAfterALostAnswerIsSaved() {
        var page = UnsavedSettings()
        page.type("60", for: "trash_days", in: 0...3650, from: 30)
        page.set("photo_folders", ["Photos", " Camera ", ""], from: ["Photos"])
        _ = page.send()
        XCTAssertTrue(page.settle(with: ["trash_days": 60, "photo_folders": ["Photos", "Camera"]], saved: false))
        XCTAssertEqual(page.edits, [:])
        XCTAssertEqual(page.typed, [:])
        page.set("music_menu", false, from: true)
        page.set("inbox_folder", "In", from: "Inbox")
        _ = page.send()
        XCTAssertFalse(page.settle(with: ["music_menu": false, "inbox_folder": "Inbox"], saved: false))
        XCTAssertEqual(page.edits, ["inbox_folder": "In"])
    }

    /// The NAS stores one after another until it comes to one it can't use.
    func testAfterARefusalOnlyWhatIsntStoredIsLeft() {
        var page = UnsavedSettings()
        page.set("notify_email", "ann@example.com", from: "")
        page.set("ntfy_url", "ntfy.sh/my-nas", from: "")
        page.set("ntfy_token", "secret", from: ["set": false])
        page.set("categories", ["Bills", " Tax ", ""], from: ["Bills"])
        XCTAssertEqual(page.send()["categories"], ["Bills", "Tax"], "Lists go without their empty lines")
        page.settle(with: ["notify_email": "ann@example.com", "ntfy_url": "", "ntfy_token": ["set": true], "categories": ["Bills", "Tax"]], saved: false)
        // Whether a secret was stored the NAS doesn't say, so it's sent once more
        XCTAssertEqual(page.edits, ["ntfy_url": "ntfy.sh/my-nas", "ntfy_token": "secret"])
    }

    func testAListKeepsTheLineThatIsBeingTyped() {
        var page = UnsavedSettings()
        page.set("categories", ["Bills", "Tax"], from: ["Bills"])
        _ = page.send()
        page.set("categories", ["Bills", "Tax", ""], from: ["Bills"])
        page.settle(with: ["categories": ["Bills", "Tax"]], saved: true)
        XCTAssertEqual(page.edits, ["categories": ["Bills", "Tax", ""]])
    }

    /// "Old " and "Old" can be two folders beside each other. The NAS knows which of them is there; with the
    /// space taken off here it would leave out the other one, and forget the files in it.
    func testAFolderIsSentTheWayItWasTyped() {
        for key in ["exclude_folders", "photo_folders", "files_offsite"] {
            var page = UnsavedSettings()
            page.set(key, ["Old ", "", "  ", "Media"], from: [])
            XCTAssertEqual(page.send()[key], ["Old ", "Media"], "\(key) goes without its empty lines, and with the space")
            XCTAssertTrue(page.settle(with: [key: ["Old ", "Media"]], saved: false))
            XCTAssertEqual(page.edits, [:])

            // One that takes the spaces off has it as well
            page.set(key, ["Old ", "Media", "Camera "], from: ["Old", "Media"])
            _ = page.send()
            XCTAssertTrue(page.settle(with: [key: ["Old", "Media", "Camera"]], saved: false))
            XCTAssertEqual(page.edits, [:])

            page.set(key, ["Old ", "Media"], from: ["Old", "Media"])
            _ = page.send()
            XCTAssertFalse(page.settle(with: [key: ["Backups"]], saved: false), "and one that has something else doesn't")
        }
    }

    func testASettingTheNASRefusesGoesByTheNameItHasOnThePage() {
        let alerts = SettingPart.alerts.blocks.flatMap(\.fields)
        XCTAssertEqual(SettingsForm.refusal("bad value for ntfy_url", of: alerts),
                       "OneNAS can't use what's in “ntfy topic URL”. Change it, then save again.")
        // The first with that key is a line of small print
        let filing = SettingPart.organize.blocks.flatMap(\.fields).reversed()
        XCTAssertEqual(SettingsForm.refusal("bad value for exclude_patterns", of: Array(filing)),
                       "OneNAS can't use what's in “Skip files and folders with these names, wherever they are (* wildcards ok)”. Change it, then save again.")
        XCTAssertEqual(SettingsForm.refusal("OneNAS had a problem (500).", of: alerts), "OneNAS had a problem (500).")
        XCTAssertEqual(SettingsForm.refusal("bad value for something_new", of: alerts), "bad value for something_new")
    }

    /// A new password or new recovery codes that may be in force although nothing was heard of it. A
    /// refusal is only that, and what never left this iPhone didn't happen.
    @MainActor
    func testAnAnswerThatGotLostLeavesADoubtThatIsSaid() async {
        let session = Session(signedInTo: nas { path in
            switch path {
            case "/api/health": (200, #"{"ok": true, "version": "0.23.4"}"#)
            case "/api/security/2fa/recovery": nil
            case "/api/security/2fa/disable": (403, #"{"detail": "Your password isn't right"}"#)
            default: (500, "")
            }
        })
        let refused = await session.attempt(inDoubt: "It may be done.") { try await $0.twoStepOff(password: "x") }
        XCTAssertEqual(refused, "Your password isn't right")
        let lost = await session.attempt(inDoubt: "It may be done.") { _ = try await $0.twoStepNewCodes(password: "x") }
        XCTAssertEqual(lost, "OneNAS didn't answer at that address. It may be done.")

        let gone = Session(signedInTo: nas { _ in nil })
        let unsent = await gone.attempt(inDoubt: "It may be done.") { _ = try await $0.twoStepNewCodes(password: "x") }
        XCTAssertEqual(unsent, "Your OneNAS isn't answering.")
        XCTAssertFalse(Told.asked.value.contains("/api/security/2fa/recovery"))
    }

    // ---------------------------------------------------------------- signing everyone else out

    /// This iPhone and three others.
    private static let signedIn = #"{"twofa": false, "recovery_left": 0, "sessions": ["#
        + ["a", "b", "c", "d"].map { #"{"id": "\#(String(repeating: $0, count: 16))", "current": \#($0 == "b")}"# }.joined(separator: ", ") + "]}"

    private static func end(_ letter: Character) -> String { "/api/security/sessions/\(String(repeating: letter, count: 16))/end" }

    func testEveryOtherBrowserIsSignedOutByItself() async throws {
        let client = nas { $0 == "/api/security" ? (200, Self.signedIn) : (200, #"{"ended": 1}"#) }
        let out = try await client.endOtherSessions()
        XCTAssertEqual(out, SignedOut(ended: 3, left: 0))
        // Not the NAS's call for all of them, which it refuses, and not this iPhone
        XCTAssertEqual(Told.asked.value, ["/api/security", Self.end("a"), Self.end("c"), Self.end("d")])
    }

    func testOneThatCantBeSignedOutDoesntKeepTheRestIn() async throws {
        let client = nas { path in
            switch path {
            case "/api/security": (200, Self.signedIn)
            case Self.end("a"): (500, "")
            case Self.end("c"): (200, #"{"ended": 0}"#)         // out already
            default: (200, #"{"ended": 1}"#)
            }
        }
        let out = try await client.endOtherSessions()
        XCTAssertEqual(out, SignedOut(ended: 1, left: 1, why: "OneNAS had a problem (500)."))
        XCTAssertEqual(SecurityView.stillIn(out), "Signed out 1 of 2 other browsers and phones. The rest couldn't be: OneNAS had a problem (500).")
    }

    func testANASThatGoesAwayIsntAskedForEveryOne() async throws {
        let client = nas { path in
            switch path {
            case "/api/security": (200, Self.signedIn)
            case Self.end("a"): (200, #"{"ended": 1}"#)
            default: nil
            }
        }
        let out = try await client.endOtherSessions()
        XCTAssertEqual([out.ended, out.left], [1, 2])
        XCTAssertNotNil(out.why)
        XCTAssertEqual(Told.asked.value.last, Self.end("c"))
    }

    /// This iPhone's own sign-in is over: that's for the sign-in page, and not a reason to give here.
    func testASignInThatHasEndedIsSaidAsSuch() async {
        let client = nas { $0 == "/api/security" ? (200, Self.signedIn) : (401, #"{"detail": "Not signed in"}"#) }
        do {
            let out = try await client.endOtherSessions()
            XCTFail("\(out)")
        } catch {
            guard case APIError.notSignedIn = error else { return XCTFail("\(error)") }
        }
        XCTAssertEqual(Told.asked.value.count, 2, "Nobody else is asked for after that")
    }

    func testHowSigningOutWentInWords() {
        XCTAssertEqual(SecurityView.signedOut(1), "Signed out 1 other browser or phone")
        XCTAssertEqual(SecurityView.signedOut(3), "Signed out 3 other browsers and phones")
        XCTAssertEqual(SecurityView.signedOut(0), "No other browser or phone was signed in")
        XCTAssertNil(SecurityView.stillIn(SignedOut(ended: 3, left: 0)))
        // None of them could: why is all there is to say
        XCTAssertEqual(SecurityView.stillIn(SignedOut(ended: 0, left: 2, why: "OneNAS had a problem (500).")), "OneNAS had a problem (500).")
    }

    func testWhoseSignInsTheseAreAndWhoElseGoesOut() throws {
        // The owner's own have no name, as in the activity log
        let family: Security = try OneNASClient.decode(Data(#"""
            {"twofa": false, "recovery_left": 0, "sessions": [
              {"id": "aaaaaaaaaaaaaaaa", "created": null, "last_seen": null, "ip": "192.168.1.20", "agent": "OneNAS-iOS/1.0", "current": true, "who": ""},
              {"id": "bbbbbbbbbbbbbbbb", "created": null, "last_seen": null, "ip": "192.168.1.31", "agent": "Mozilla/5.0 (Windows NT 10.0)", "current": false, "who": "Robin"}]}
            """#.utf8))
        XCTAssertEqual(family.sessions.map(SecurityView.detail), ["192.168.1.20", "Robin · 192.168.1.31"])
        XCTAssertTrue(family.hasOthers)
        XCTAssertEqual(SecurityView.passwordLine(family), "A password protects OneNAS. Changing it signs out every other browser, the other accounts' too.")
        XCTAssertEqual(SecurityView.endingOthersMeans(family), "That signs out the other accounts too. They'll need the password again.")

        // Only the owner's, or a NAS that doesn't say whose they are
        var alone = family
        alone.sessions.removeLast()
        XCTAssertFalse(alone.hasOthers)
        XCTAssertEqual(SecurityView.passwordLine(alone), "A password protects OneNAS. Changing it signs out every other browser.")
        XCTAssertEqual(SecurityView.endingOthersMeans(alone), "They'll need the password again.")
        let older: Security = try OneNASClient.decode(Data(Self.signedIn.utf8))
        XCTAssertFalse(older.hasOthers)
    }

    // ---------------------------------------------------------------- counts

    func testCountsOnLinksAreWrittenAsEverywhereElse() {
        let link = SharedLink(id: 1, path: "Documents/Lease.pdf", views: 1204, live: true)
        XCTAssertEqual(LinksView.detail(link), "opened \(1204.formatted()) times · Documents/Lease.pdf")
        let upload = UploadLink(id: 1, folder: "Inbox", files: 1, live: true)
        XCTAssertEqual(UploadLinksView.detail(upload), "into Inbox · 1 file")
        XCTAssertEqual(PhonesView.detail(PhoneKeys.Row(id: 1, name: "Ann's", folder: "Inbox/Phone", files: 12483)), "into Inbox/Phone · \(12483.formatted()) sent")
        XCTAssertEqual(AccountWords.day(.now), "today")
    }

    // ---------------------------------------------------------------- what a page finds out by itself

    /// The web's "Find it on this NAS": the address the NAS finds, or word that it found none.
    func testImmichIsLookedForOnTheNASItself() async throws {
        var client = nas { $0 == "/api/setup/detect" ? (200, #"{"immich": {"url": "http://host.docker.internal:2283", "port": 2283}}"#) : nil }
        let hit = try await client.findImmich()
        XCTAssertEqual(hit, FoundService(url: "http://host.docker.internal:2283", port: 2283))
        XCTAssertEqual(FoundService.words(hit), "Found on port 2283. Save to use it.")
        // The address for links is this NAS's own with Immich's port, however the NAS is reached
        XCTAssertEqual(hit?.forLinks(reaching: URL(string: "http://nas.local:8484")), "http://nas.local:2283")
        XCTAssertEqual(hit?.forLinks(reaching: URL(string: "https://nas.tailnet.ts.net/onenas/")), "https://nas.tailnet.ts.net:2283")
        XCTAssertEqual(hit?.forLinks(reaching: URL(string: "http://[fd7a::1]:8484")), "http://[fd7a::1]:2283")
        XCTAssertNil(hit?.forLinks(reaching: nil))
        XCTAssertEqual(Told.asked.value, ["/api/setup/detect"])

        client = nas { _ in (200, "{}") }
        let none = try await client.findImmich()
        XCTAssertNil(none)
        XCTAssertEqual(FoundService.words(none), "Not found on the usual ports. Enter the address yourself.")
    }

    /// The web's line under "Earlier versions of documents", and nothing while none is kept.
    func testTheRoomKeptVersionsTakeIsSaidAsOnTheWeb() async throws {
        let client = nas { $0 == "/api/versions" ? (200, #"{"versions": 1204, "files": 310, "bytes": 52428800, "on": true, "keep": 10, "max_mb": 25}"#) : nil }
        let room = try await client.versionsRoom()
        XCTAssertEqual(room.words, "\(1204.formatted()) versions of 310 files take \(Words.size(52_428_800)!), in .onenas-versions in your NAS folder.")
        XCTAssertEqual(VersionsRoom(versions: 1, files: 1, bytes: 2048).words, "1 version of 1 file take \(Words.size(2048)!), in .onenas-versions in your NAS folder.")
        XCTAssertNil(VersionsRoom(versions: 0, files: 0, bytes: 0).words)
        XCTAssertEqual(Words.size(52_428_800)?.replacingOccurrences(of: "\u{00A0}", with: " "), "50.0 MB")
    }
}
