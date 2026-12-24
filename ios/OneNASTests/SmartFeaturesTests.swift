import XCTest
@testable import OneNAS

/// Settings, Smart features: what the NAS is asked about search by meaning and about photo search and
/// tags, what's sent to turn one on or off, and what the page says for each way they can stand. No
/// server needed: the replies are made here.
final class SmartFeaturesTests: XCTestCase {
    /// Answers each request as it's told to, or not at all, and keeps what was asked and what was sent with it.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (String) -> (status: Int, body: String)?>({ _ in nil })
        static let asked = Locked<[String]>([])
        static let sent = Locked<[String]>([])
        /// Two requests can start at the same moment: each writes down what it is by itself.
        private static let writing = NSLock()

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let body = Self.body(of: request)
            Self.writing.withLock {
                Self.asked.value.append((request.httpMethod ?? "") + " " + [url.path, url.query].compactMap { $0 }.joined(separator: "?"))
                if let body { Self.sent.value.append(body) }
            }
            guard let reply = Self.answer.value(url.path),
                  let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func body(of request: URLRequest) -> String? {
            guard let stream = request.httpBodyStream else { return request.httpBody.map { String(decoding: $0, as: UTF8.self) } }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return String(decoding: all, as: UTF8.self)
        }
    }

    /// A NAS that answers each address as it's told to. Nil is one that says nothing there.
    private func nas(_ answer: @escaping @Sendable (String) -> (status: Int, body: String)?) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        Told.sent.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// The model for search by meaning, and the two for photos, as the NAS counts them.
    private static let meaningBytes: Int64 = 137_527_800
    private static let picturesBytes: Int64 = 153_621_508

    /// What the NAS says of one of them, as app/onenas/meaning.py and pictures.py write it.
    private static func reply(on: Bool = false, ready: Bool = false, downloading: Bool = false, percent: Int? = nil,
                              error: String? = nil, left: Int? = nil, bytes: Int64 = meaningBytes) -> String {
        """
        {"on": \(on), "ready": \(ready), "downloading": \(downloading), "percent": \(percent.map { "\($0)" } ?? "null"), \
        "error": \(error.map { "\"\($0)\"" } ?? "null"), "left": \(left.map { "\($0)" } ?? "null"), "bytes": \(bytes)}
        """
    }

    private func state(on: Bool = false, ready: Bool = false, downloading: Bool = false, percent: Int? = nil,
                       error: String? = nil, left: Int? = nil, bytes: Int64? = SmartFeaturesTests.meaningBytes) -> SmartState {
        SmartState(on: on, ready: ready, downloading: downloading, percent: percent, error: error, left: left, bytes: bytes)
    }

    /// What the page has once both were asked of this NAS.
    private func both(of client: OneNASClient, over before: SmartFeaturesView.Both? = nil) async throws -> SmartFeaturesView.Both {
        let heard = await SmartFeaturesView.ask(client)
        return try SmartFeaturesView.take(meaning: heard.meaning, pictures: heard.pictures, over: before)
    }

    private typealias Reply = (status: Int, body: String)

    private static func said(_ body: String) -> Reply { (200, body) }
    /// What FastAPI says at an address it doesn't know: an older OneNAS, which hasn't got the route.
    private static let notFound: Reply = (404, #"{"detail": "Not Found"}"#)
    /// What the NAS says to an account that isn't the owner's (the Guard in app/onenas/api.py).
    private static let notTheOwner: Reply = (403, #"{"detail": "Your account can't do that. Ask the owner."}"#)
    private static let busy: Reply = (500, #"{"detail": "The database is busy"}"#)

    // ---------------------------------------------------------------- what's asked and sent

    func testEachIsAskedAboutAtItsOwnAddress() async throws {
        let client = nas { path in
            switch path {
            case "/api/meaning": (200, Self.reply(on: true, ready: true, left: 1204))
            case "/api/pictures": (200, Self.reply(downloading: true, percent: 42, bytes: Self.picturesBytes))
            default: nil
            }
        }
        let meaning = try await client.state(of: .meaning)
        XCTAssertEqual(Told.asked.value, ["GET /api/meaning"])
        XCTAssertEqual(meaning, state(on: true, ready: true, left: 1204))
        XCTAssertTrue(meaning.works)

        let pictures = try await client.state(of: .pictures)
        XCTAssertEqual(Told.asked.value, ["GET /api/meaning", "GET /api/pictures"])
        XCTAssertEqual(pictures, state(downloading: true, percent: 42, bytes: Self.picturesBytes))
        XCTAssertEqual(Told.sent.value, [], "Asking sends nothing along")
    }

    func testTurningOnIsAskedForAtTheFeaturesOwnAddress() async throws {
        let client = nas { _ in (200, #"{"ok": true}"#) }
        try await client.turnOn(.meaning)
        try await client.turnOn(.pictures)
        XCTAssertEqual(Told.asked.value, ["POST /api/meaning/setup", "POST /api/pictures/setup"])
        XCTAssertEqual(Told.sent.value, ["{}", "{}"])
    }

    /// The web turns one off by its setting, and sends that setting alone: the others stay as they are.
    func testTurningOffSendsTheOneSetting() async throws {
        let client = nas { _ in (200, #"{"values": {"meaning_search": false}, "version": "0.24.0"}"#) }
        try await client.turnOff(.meaning)
        try await client.turnOff(.pictures)
        XCTAssertEqual(Told.asked.value, ["PUT /api/settings", "PUT /api/settings"])
        XCTAssertEqual(Told.sent.value, [#"{"meaning_search":false}"#, #"{"picture_search":false}"#])
        XCTAssertEqual(SmartFeature.allCases.map(\.setting), ["meaning_search", "picture_search"])
    }

    /// Turning off counts as done whatever the NAS says about its settings afterwards.
    func testTurningOffNeedsNoAnswerItCanRead() async throws {
        let client = nas { _ in (200, "") }
        try await client.turnOff(.pictures)
        XCTAssertEqual(Told.asked.value, ["PUT /api/settings"])
    }

    func testTheNASsNoIsPassedOnInItsOwnWords() async {
        let client = nas { path in
            switch path {
            case "/api/settings": (400, #"{"detail": "unknown setting meaning_search"}"#)
            default: (403, #"{"detail": "Only the owner can turn this on"}"#)
            }
        }
        for feature in SmartFeature.allCases {
            do {
                try await client.turnOn(feature)
                XCTFail("It was refused")
            } catch {
                XCTAssertEqual(error as? APIError, .notAllowed("Only the owner can turn this on"))
            }
        }
        do {
            try await client.turnOff(.meaning)
            XCTFail("It was refused")
        } catch {
            XCTAssertEqual(error as? APIError, .server(status: 400, message: "unknown setting meaning_search"))
        }
    }

    /// What the page's alert would say when a button was tapped that the NAS says no to, or when the
    /// NAS isn't there to hear of it.
    @MainActor
    func testAButtonThatFailsSaysWhy() async {
        let session = Session(signedInTo: nas { path in
            switch path {
            case "/api/health": (200, #"{"ok": true, "version": "0.24.0"}"#)
            case "/api/meaning/setup": (403, #"{"detail": "Only the owner can turn this on"}"#)
            case "/api/pictures/setup": nil
            case "/api/settings": (200, #"{"values": {}, "version": "0.24.0"}"#)
            default: (500, "")
            }
        })
        let refused = await session.attempt { try await $0.turnOn(.meaning) }
        XCTAssertEqual(refused, "Only the owner can turn this on")
        let lost = await session.attempt { try await $0.turnOn(.pictures) }
        XCTAssertEqual(lost, "OneNAS didn't answer at that address.")
        let done = await session.attempt { try await $0.turnOff(.pictures) }
        XCTAssertNil(done)
        XCTAssertTrue(Told.asked.value.contains("PUT /api/settings"))
    }

    // ---------------------------------------------------------------- the page, from what the NAS says

    func testBothAreAskedAndPutOnThePage() async throws {
        let client = nas { path in
            switch path {
            case "/api/meaning": (200, Self.reply(on: true, ready: false))
            case "/api/pictures": (200, Self.reply(on: true, ready: true, left: 0, bytes: Self.picturesBytes))
            case "/api/pictures/chip": Self.notFound
            default: nil
            }
        }
        let page = try await both(of: client)
        // Photo search works, so it's asked about the graphics chip too. This NAS hasn't got that yet
        XCTAssertEqual(Told.asked.value.sorted(), ["GET /api/meaning", "GET /api/pictures", "GET /api/pictures/chip"])
        XCTAssertNil(page.chip)
        XCTAssertEqual(page.meaning, .said(state(on: true, ready: false)))
        XCTAssertEqual(page.pictures, .said(state(on: true, ready: true, left: 0, bytes: Self.picturesBytes)))
        XCTAssertEqual(page.behind, [])
        // Search by meaning is on from the start, and does nothing before its model is there: the web offers it
        let meaning = try XCTUnwrap(page.meaning.state), pictures = try XCTUnwrap(page.pictures.state)
        XCTAssertNil(SmartFeaturesView.chip(for: meaning))
        XCTAssertEqual(SmartFeaturesView.turnOn(meaning), "Turn on (131.2\u{00A0}MB)")
        XCTAssertEqual(SmartFeaturesView.chip(for: pictures), "On")
        XCTAssertNil(SmartFeaturesView.pace(page), "Nothing is on its way")
    }

    /// An older OneNAS has photo search and not yet search by meaning, or neither: that's said on
    /// the card, and isn't a page that failed.
    func testAnOlderNASSaysWhatItHasntGot() async throws {
        let half = nas { $0 == "/api/pictures" ? Self.said(Self.reply(bytes: Self.picturesBytes)) : Self.notFound }
        var page = try await both(of: half)
        XCTAssertEqual(page.meaning, .missing)
        XCTAssertEqual(page.pictures, .said(state(bytes: Self.picturesBytes)))
        XCTAssertTrue(SmartFeaturesView.isOwners(nil, page), "A NAS that hasn't got it says nothing of whose account this is")

        let neither = nas { _ in Self.notFound }
        page = try await both(of: neither)
        XCTAssertEqual(page, SmartFeaturesView.Both(meaning: .missing, pictures: .missing))
        XCTAssertNil(SmartFeaturesView.pace(page))
        XCTAssertEqual(SmartFeaturesView.note(for: page.meaning, owner: true), "Your OneNAS doesn't have this yet. It comes with an update.")
    }

    /// The NAS tells only the owner about search by meaning, and an account kept to some folders
    /// about neither. Such an account gets no buttons, whatever the app knows of it so far.
    func testAnotherAccountIsToldItIsTheOwners() async throws {
        let family = nas { $0 == "/api/pictures" ? Self.said(Self.reply(on: true, ready: true, left: 12)) : Self.notTheOwner }
        var page = try await both(of: family)
        XCTAssertEqual(page.meaning, .refused)
        XCTAssertEqual(page.pictures.state?.works, true)
        XCTAssertFalse(SmartFeaturesView.isOwners(nil, page))
        XCTAssertFalse(SmartFeaturesView.isOwners(false, page))

        let limited = nas { _ in Self.notTheOwner }
        page = try await both(of: limited)
        XCTAssertEqual(page, SmartFeaturesView.Both(meaning: .refused, pictures: .refused))
        XCTAssertFalse(SmartFeaturesView.isOwners(nil, page))

        let owners = SmartFeaturesView.Both(meaning: .said(state()), pictures: .said(state()))
        XCTAssertTrue(SmartFeaturesView.isOwners(nil, owners))
        XCTAssertTrue(SmartFeaturesView.isOwners(true, owners))
        XCTAssertFalse(SmartFeaturesView.isOwners(false, owners), "What the NAS said of the account counts")
    }

    /// One of the two can't be read for once, while its download is being followed: it stays as it
    /// was, and its card says that it's from before.
    func testOneThatCannotBeReadStaysAsItWas() async throws {
        let before = SmartFeaturesView.Both(meaning: .said(state(downloading: true, percent: 40)), pictures: .said(state(on: true, ready: true)))
        let client = nas { $0 == "/api/meaning" ? Self.busy : Self.said(Self.reply(on: true, ready: true, left: 3)) }
        let page = try await both(of: client, over: before)
        XCTAssertEqual(page.meaning, before.meaning)
        XCTAssertEqual(page.behind, [.meaning])
        XCTAssertEqual(page.pictures, .said(state(on: true, ready: true, left: 3)))
        XCTAssertEqual(SmartFeaturesView.pace(page), 2, "It's still asked how far the download is")

        // With nothing from before there's nothing to keep: the card says it couldn't be read
        let first = try await both(of: client)
        XCTAssertEqual(first.meaning, .unread)
        XCTAssertEqual(first.behind, [])
        XCTAssertEqual(first.pictures.state?.left, 3)
    }

    /// An answer with nothing in it isn't taken for "off": the card says it couldn't be read.
    func testAnEmptyAnswerIsNotTakenForOff() async throws {
        let client = nas { Self.said($0 == "/api/meaning" ? "{}" : Self.reply()) }
        let page = try await both(of: client)
        XCTAssertEqual(page.meaning, .unread)
        XCTAssertEqual(page.pictures, .said(state()))
    }

    func testWithNoWordOfEitherThereIsNoPage() async {
        // The NAS says nothing at all: that's what the app is told, so that it waits for it to come back
        let quiet = nas { _ in nil }
        do {
            _ = try await both(of: quiet)
            XCTFail("There's nothing to show")
        } catch {
            XCTAssertEqual(error as? APIError, .unreachable("OneNAS didn't answer at that address."))
        }
        // The same with a page from before, which then stays as it is
        let before = SmartFeaturesView.Both(meaning: .said(state(on: true, ready: true)), pictures: .missing)
        do {
            _ = try await both(of: quiet, over: before)
            XCTFail("The app should hear that the NAS is quiet")
        } catch {
            XCTAssertEqual(error as? APIError, .unreachable("OneNAS didn't answer at that address."))
        }
        // It's there, and something is wrong with it
        let broken = nas { _ in Self.busy }
        do {
            _ = try await both(of: broken)
            XCTFail("There's nothing to show")
        } catch {
            XCTAssertEqual(error as? APIError, .server(status: 500, message: "The database is busy"))
        }
        // With a page from before, that one stays, marked as old
        let kept = try? await both(of: broken, over: before)
        XCTAssertEqual(kept?.meaning, before.meaning)
        XCTAssertEqual(kept?.pictures, .missing)
        XCTAssertEqual(kept?.behind, Set(SmartFeature.allCases))
    }

    func testASessionThatEndedIsNotAPageThatFailed() async {
        let client = nas { path in
            switch path {
            case "/api/meaning": (401, #"{"detail": "Please sign in", "needs_password": false}"#)
            default: Self.said(Self.reply())
            }
        }
        do {
            _ = try await both(of: client)
            XCTFail("The session ended")
        } catch {
            XCTAssertEqual(error as? APIError, .notSignedIn)
        }
    }

    func testAQuestionThatWasCalledOffChangesNothing() {
        let before = SmartFeaturesView.Both(meaning: .said(state(on: true, ready: true)), pictures: .said(state()))
        XCTAssertThrowsError(try SmartFeaturesView.take(meaning: .failure(CancellationError()), pictures: .success(state()), over: before)) {
            XCTAssertTrue($0 is CancellationError)
        }
    }

    // ---------------------------------------------------------------- what the page says

    /// The size is on the button before anything is downloaded, as on the web, and only while there
    /// is something to download.
    func testTheButtonSaysHowMuchThereIsToDownload() {
        XCTAssertEqual(SmartFeaturesView.turnOn(state()), "Turn on (131.2\u{00A0}MB)")
        XCTAssertEqual(SmartFeaturesView.turnOn(state(bytes: Self.picturesBytes)), "Turn on (146.5\u{00A0}MB)")
        // It was on before: the model is on the NAS already
        XCTAssertEqual(SmartFeaturesView.turnOn(state(ready: true)), "Turn on")
        XCTAssertNil(SmartFeaturesView.toDownload(state(ready: true)))
        // The NAS didn't say how much
        XCTAssertEqual(SmartFeaturesView.turnOn(state(bytes: nil)), "Turn on")
        XCTAssertEqual(SmartFeaturesView.turnOn(state(bytes: 0)), "Turn on")
        // VoiceOver reads the button by itself: it says which of the two
        XCTAssertEqual(SmartFeaturesView.turnOnSpoken(.meaning, state()), "Turn on search by meaning, 131.2\u{00A0}MB to download")
        XCTAssertEqual(SmartFeaturesView.turnOnSpoken(.pictures, state(ready: true)), "Turn on photo search and tags")
    }

    func testADownloadSaysHowFarItIs() {
        let going = state(downloading: true, percent: 42)
        XCTAssertEqual(SmartFeaturesView.progress(going), "Downloading… 42%")
        XCTAssertEqual(SmartFeaturesView.share(going), 0.42, accuracy: 0.0001)
        XCTAssertNil(SmartFeaturesView.chip(for: going))
        // Just started: the NAS hasn't counted yet. The web says 0% then
        XCTAssertEqual(SmartFeaturesView.progress(state(downloading: true)), "Downloading… 0%")
        XCTAssertEqual(SmartFeaturesView.share(state(downloading: true)), 0)
        // The bar never runs past its end
        XCTAssertEqual(SmartFeaturesView.share(state(downloading: true, percent: 130)), 1)
        XCTAssertEqual(SmartFeaturesView.percent(state(downloading: true, percent: -3)), 0)
        // One that works and is fetched again all the same is shown as on its way, as on the web
        XCTAssertNil(SmartFeaturesView.chip(for: state(on: true, ready: true, downloading: true, percent: 100)))
        XCTAssertTrue(SmartFeaturesView.goesOn.contains("leave this page"))
    }

    func testOneThatWorksSaysHowManyAreLeft() {
        XCTAssertEqual(SmartFeaturesView.chip(for: state(on: true, ready: true, left: 1204)), "On, \(1204.formatted()) to go")
        XCTAssertEqual(SmartFeaturesView.chip(for: state(on: true, ready: true, left: 1)), "On, \(1.formatted()) to go")
        XCTAssertEqual(SmartFeaturesView.chip(for: state(on: true, ready: true, left: 0)), "On")
        XCTAssertEqual(SmartFeaturesView.chip(for: state(on: true, ready: true)), "On")
        // Off with its model still there, and on without it: neither works, and the NAS's count says nothing
        XCTAssertNil(SmartFeaturesView.chip(for: state(ready: true, left: 9)))
        XCTAssertNil(SmartFeaturesView.chip(for: state(on: true, left: 9)))
    }

    /// A download that went wrong leaves the NAS's own words on the card, and the button to try again.
    func testAfterAnErrorTheButtonIsThereAgain() async throws {
        let why = "Couldn't download it: HTTPSConnectionPool(host='huggingface.co', port=443): Max retries exceeded"
        let client = nas { _ in (200, Self.reply(on: true, error: why)) }
        let page = try await both(of: client)
        let meaning = try XCTUnwrap(page.meaning.state)
        XCTAssertEqual(SmartFeaturesView.trouble(meaning), why)
        XCTAssertEqual(SmartFeaturesView.step(for: meaning, owner: true), .turnOn)
        XCTAssertEqual(SmartFeaturesView.turnOn(meaning), "Turn on (131.2\u{00A0}MB)")
        XCTAssertNil(SmartFeaturesView.chip(for: meaning))
        XCTAssertNil(SmartFeaturesView.pace(page), "Nothing is on its way any more")
        // Another account reads the same words, and that it's off
        XCTAssertEqual(SmartFeaturesView.note(for: page.meaning, owner: false), "Off. The owner can turn it on.")
        // The NAS sends no words when nothing went wrong, and none count once it works after all
        XCTAssertNil(SmartFeaturesView.trouble(state()))
        XCTAssertNil(SmartFeaturesView.trouble(state(error: "")))
        XCTAssertNil(SmartFeaturesView.trouble(state(on: true, ready: true, error: why)))
    }

    /// What a card offers and says for each way one of them can stand, to the owner and to another account.
    func testEachWayItCanStandHasItsButtonOrItsWords() {
        let off = state(), there = state(ready: true), halfOn = state(on: true)
        let going = state(downloading: true, percent: 10), on = state(on: true, ready: true, left: 7)
        // The owner: a button, but none to call a download off, which the NAS can't do
        XCTAssertEqual(SmartFeaturesView.step(for: off, owner: true), .turnOn)
        XCTAssertEqual(SmartFeaturesView.step(for: there, owner: true), .turnOn)
        XCTAssertEqual(SmartFeaturesView.step(for: halfOn, owner: true), .turnOn, "On in the settings, and its model isn't there: the web offers it too")
        XCTAssertEqual(SmartFeaturesView.step(for: on, owner: true), .turnOff)
        XCTAssertNil(SmartFeaturesView.step(for: going, owner: true))
        for one in [off, there, halfOn, going, on] {
            // Another account gets no button, which the NAS would refuse
            XCTAssertNil(SmartFeaturesView.step(for: one, owner: false))
            // The owner's card says it with the button, the chip or the bar
            XCTAssertNil(SmartFeaturesView.note(for: .said(one), owner: true))
        }
        // In the button's place, for another account, when nothing else says how it stands
        XCTAssertEqual(SmartFeaturesView.note(for: .said(off), owner: false), "Off. The owner can turn it on.")
        XCTAssertEqual(SmartFeaturesView.note(for: .said(there), owner: false), "Off. The owner can turn it on.")
        XCTAssertEqual(SmartFeaturesView.note(for: .said(halfOn), owner: false), "Off. The owner can turn it on.")
        XCTAssertNil(SmartFeaturesView.note(for: .said(on), owner: false), "The chip says it's on")
        XCTAssertNil(SmartFeaturesView.note(for: .said(going), owner: false), "The bar says it's on its way")
        // When the NAS said nothing of it, whoever asks
        for owner in [true, false] {
            XCTAssertEqual(SmartFeaturesView.note(for: .missing, owner: owner), "Your OneNAS doesn't have this yet. It comes with an update.")
            XCTAssertEqual(SmartFeaturesView.note(for: .refused, owner: owner), "This account can't see whether it's on. The owner can.")
            XCTAssertEqual(SmartFeaturesView.note(for: .unread, owner: owner), "Couldn't be read just now. Pull down to try again.")
        }
        XCTAssertEqual(SmartFeaturesView.ownersWords, "Smart features are the owner's to turn on and off.")
        XCTAssertTrue(SmartFeaturesView.behindWords.hasPrefix("Couldn't be read just now: this is from before."))
    }

    /// Often while a model is on its way. Seldom while the NAS goes through files or photos: it does
    /// that while nobody's using it, and being asked counts as being used for 20 seconds.
    func testThePageAsksAgainOnlyWhileSomethingIsToCome() {
        func pace(_ meaning: SmartFeaturesView.Heard, _ pictures: SmartFeaturesView.Heard) -> Double? {
            SmartFeaturesView.pace(SmartFeaturesView.Both(meaning: meaning, pictures: pictures))
        }
        let off = SmartFeaturesView.Heard.said(state()), done = SmartFeaturesView.Heard.said(state(on: true, ready: true, left: 0))
        let going = SmartFeaturesView.Heard.said(state(downloading: true, percent: 5)), learning = SmartFeaturesView.Heard.said(state(on: true, ready: true, left: 80))
        XCTAssertNil(pace(off, off))
        XCTAssertNil(pace(done, off))
        XCTAssertNil(pace(.missing, .refused))
        XCTAssertNil(pace(.unread, done))
        XCTAssertEqual(pace(going, off), 2)
        XCTAssertEqual(pace(.missing, going), 2)
        XCTAssertEqual(pace(learning, going), 2, "The download is what's waited for")
        XCTAssertEqual(pace(learning, done), 30)
        XCTAssertEqual(pace(off, learning), 30)
        XCTAssertGreaterThan(pace(off, learning) ?? 0, 20, "Or the NAS would never get to them")
        // Left over from before it was turned off: nothing is being gone through
        XCTAssertNil(pace(.said(state(ready: true, left: 80)), off))
    }

    func testWhatIsSaidAfterAChange() {
        // Turned on: the model is fetched first, or it was there and it works at once
        XCTAssertEqual(SmartFeaturesView.done(.meaning, on: true, state(on: true, downloading: true, percent: 0)), "Download started")
        XCTAssertEqual(SmartFeaturesView.done(.pictures, on: true, state(on: true, ready: true)), "Photo search and tags is on")
        // The model was there, and the NAS is still looking it over: that's no download
        XCTAssertNil(SmartFeaturesView.done(.meaning, on: true, state(ready: true, downloading: true, percent: 100)))
        // It went wrong before the page could look: that's said, and the NAS's own words are on the card
        XCTAssertEqual(SmartFeaturesView.done(.meaning, on: true, state(on: true, error: "Couldn't download it: no network")),
                       "Search by meaning: the download didn't finish")
        // Nothing came of it, and the NAS says nothing about why: nothing is claimed
        XCTAssertNil(SmartFeaturesView.done(.meaning, on: true, state()))
        // Turned off, and the NAS says so
        XCTAssertEqual(SmartFeaturesView.done(.meaning, on: false, state(ready: true)), "Search by meaning is off")
        XCTAssertNil(SmartFeaturesView.done(.meaning, on: false, state(on: true, ready: true)), "The NAS still has it on")
        // A download that was watched to its end
        XCTAssertEqual(SmartFeaturesView.ended(.meaning, state(on: true, ready: true, left: 300)), "Search by meaning is on")
        XCTAssertEqual(SmartFeaturesView.ended(.pictures, state(error: "Couldn't download it: no network")), "Photo search and tags: the download didn't finish")
    }

    /// The page can be out of sight for days with a download it saw begin, in a tab nobody went back
    /// to. The web app can turn the feature off again meanwhile: that's no download that failed.
    func testOneTurnedOffElsewhereIsNotADownloadThatFailed() {
        // The model is on the NAS and nothing went wrong: it's off, and that's all there is to say
        XCTAssertEqual(SmartFeaturesView.ended(.pictures, state(ready: true, bytes: Self.picturesBytes)), "Photo search and tags is off")
        XCTAssertEqual(SmartFeaturesView.ended(.meaning, state(ready: true, error: "", left: 80)), "Search by meaning is off")
        // Not all of the model is there, whether or not the NAS says why
        XCTAssertEqual(SmartFeaturesView.ended(.meaning, state()), "Search by meaning: the download didn't finish")
        XCTAssertEqual(SmartFeaturesView.ended(.pictures, state(on: true)), "Photo search and tags: the download didn't finish")
        // All of it came and it couldn't be turned on: the NAS's words on the card call that a download too
        XCTAssertEqual(SmartFeaturesView.ended(.meaning, state(ready: true, error: "Couldn't download it: the settings couldn't be saved")),
                       "Search by meaning: the download didn't finish")
        // A button that was tapped says the same as before: nothing when nothing is known to be wrong
        XCTAssertNil(SmartFeaturesView.done(.meaning, on: true, state(ready: true)))
    }

    func testTheWordsAreTheWebs() {
        XCTAssertEqual(SmartFeature.allCases.map(\.name), ["Search by meaning", "Photo search and tags"])
        XCTAssertEqual(SmartFeature.meaning.what, "Finds “what I paid the roofer” even if the file never says roofer, and suggests folders from where files like it already are.")
        XCTAssertEqual(SmartFeature.pictures.what, "Search photos by what's in them, like “dog on the beach”, and tag the clear ones: beach, dog, birthday, food.")
        XCTAssertEqual(SmartFeaturesView.intro, "These run on the NAS itself, on any processor, while nobody's using OneNAS. Nothing leaves your network.")
        XCTAssertEqual(SmartFeaturesView.aiWords(added: true), "The AI add-on writes summaries, reads hard scans and answers questions in Ask.")
        XCTAssertTrue(SmartFeaturesView.aiWords(added: false).hasSuffix("add the AI add-on: it runs on this NAS or on another computer."))
        XCTAssertEqual(SmartFeaturesView.question(.pictures), "Turn off photo search and tags?")
        XCTAssertEqual(SmartFeaturesView.id("smartOn", .meaning), "smartOnMeaning")
        XCTAssertEqual(SmartFeaturesView.id("smartOff", .pictures), "smartOffPictures")
    }
}
