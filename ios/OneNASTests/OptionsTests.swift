import XCTest
@testable import OneNAS

/// The account's options: the list held against the NAS's own, and what becomes of a change.
@MainActor
final class OptionsTests: XCTestCase {
    /// A NAS that keeps options, can be told to refuse one, and can go quiet.
    private struct Desk: Sendable {
        var prefs: [String: PrefValue] = ["photos.group": .text("month"), "search.limit": .number(50), "browse.sizes": .flag(true), "ui.currency": .text("USD")]
        /// What the owner fixed for this account.
        var locked: [String: PrefValue] = [:]
        var me = "Ann"
        var refuses: Set<String> = []
        /// The options it's too old for.
        var lacks: Set<String> = []
        var leavesAfterRefusing = false
        var isThere = true
        /// What each change held, in the order they came.
        var changes: [[String: PrefValue]] = []
        /// What was asked for, in the order it came.
        var asked: [String] = []
    }

    private final class Told: URLProtocol {
        static let desk = Locked(Desk())

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url, Self.desk.value.isThere else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            Self.desk.value.asked.append(url.path)
            let (status, body) = answer(url)
            let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private func answer(_ url: URL) -> (Int, String) {
            func text(_ v: some Encodable) -> String { String(decoding: (try? JSONEncoder().encode(v)) ?? Data(), as: UTF8.self) }
            switch (request.httpMethod ?? "GET", url.path) {
            case (_, "/api/health"): return (200, #"{"ok": true, "version": "0.23.4"}"#)
            case ("GET", "/api/config"):
                let desk = Self.desk.value
                return (200, #"{"version": "0.23.4", "me": {"name": "\#(desk.me)", "role": "editor", "owner": false}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "ui": \#(text(desk.prefs)), "ui_locked": \#(text(desk.locked))}"#)
            case ("PUT", "/api/prefs"):
                let stream = request.httpBodyStream
                stream?.open()
                var data = Data(), room = [UInt8](repeating: 0, count: 4096)
                while let n = stream?.read(&room, maxLength: room.count), n > 0 { data.append(room, count: n) }
                let sent = (try? JSONDecoder().decode([String: PrefValue].self, from: request.httpBody ?? data)) ?? [:]
                Self.desk.value.changes.append(sent)
                if let new = sent.keys.sorted().first(where: Self.desk.value.lacks.contains) {
                    if Self.desk.value.leavesAfterRefusing { Self.desk.value.isThere = false }
                    return (400, #"{"detail": "Unknown option \#(new)"}"#)
                }
                if let bad = sent.keys.sorted().first(where: Self.desk.value.refuses.contains) { return (400, #"{"detail": "\#(bad): something else"}"#) }
                Self.desk.value.prefs.merge(sent) { $1 }
            default: break
            }
            return (200, #"{"prefs": \#(text(Self.desk.value.prefs)), "locked": \#(text(Self.desk.value.locked))}"#)
        }
    }

    private var store: UserDefaults!

    override func setUp() async throws {
        Told.desk.value = Desk()
        store = try XCTUnwrap(UserDefaults(suiteName: "options-tests"))
        store.removePersistentDomain(forName: "options-tests")
    }

    /// Signed in, and told who that is.
    private func session() async -> Session {
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        let session = Session(signedInTo: OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup)), defaults: store)
        await session.refreshConfig()
        return session
    }

    /// Waits until something is so, for a few seconds.
    private func until(_ what: String, _ isSo: () -> Bool) async {
        for _ in 0..<100 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), what)
    }

    // ---------------------------------------------------------------- the list

    func testEveryOptionIsOnAPageOrNamedElsewhere() {
        let fields = Options.sections.flatMap(\.fields), shown = Set(fields.map(\.key))
        XCTAssertEqual(shown.count, fields.count, "None is there twice")
        for key in Options.usual.keys where !shown.contains(key) && !key.hasPrefix("menu.") {
            XCTAssertNotNil(Options.elsewhere[key], "\(key) is on no page")
        }
        for section in Options.sections { XCTAssertEqual(Options.section(section.id)?.id, section.id) }
        XCTAssertEqual(Options.section("trash")?.id, "history")
    }

    /// A row for what the option holds: anything else would stop the app when the page opens.
    func testEachRowFitsWhatItsOptionHolds() throws {
        for field in Options.sections.flatMap(\.fields) {
            let usual = try XCTUnwrap(Options.usual[field.key], field.key)
            switch field.kind {
            case .flag: XCTAssertNotNil(Bool(option: usual), field.key)
            case .number: XCTAssertTrue(try XCTUnwrap(Options.ranges[field.key], field.key).contains(try XCTUnwrap(Int(option: usual))), field.key)
            case .pick(let choices):
                let now = try XCTUnwrap(String(option: usual), field.key)
                XCTAssertTrue(choices.contains { $0.value == now }, field.key)
            case .words, .folder: XCTAssertNotNil(String(option: usual), field.key)
            case .folders, .names, .some: XCTAssertNotNil([String](option: usual), field.key)
            }
        }
    }

    func testWhatAnOptionHoldsIsReadOrTheUsualOneHolds() async {
        Told.desk.value.prefs = ["browse.sort": .text("oldest"), "browse.layout": .text("mosaic"), "search.limit": .text("many"),
                                 "due.leads": .named(["passport": .number(90)]), "photos.exclude": .list([.text("Old"), .number(3)])]
        let session = await session()
        XCTAssertEqual(session.option("browse.sort"), BrowseSort.oldest)
        XCTAssertEqual(session.option("browse.layout"), BrowseLayout.list, "One this app doesn't know")
        XCTAssertEqual(session.option("search.limit"), 50)
        XCTAssertEqual(session.option("due.leads"), ["passport": 90])
        XCTAssertEqual(session.option("photos.exclude"), ["Old"])
        XCTAssertEqual(session.option("music.tab"), "albums", "One the NAS didn't send")
    }

    // ---------------------------------------------------------------- choosing

    func testAChangeHoldsAtOnceAndIsSent() async {
        let session = await session()
        session.choose("photos.group", "year")
        session.choose("search.limit", 100)
        XCTAssertEqual(session.option("photos.group"), "year")
        XCTAssertEqual(session.config?.option("photos.group")?.text, "year", "Whoever reads it off the account's facts sees it too")
        await until("both are on the NAS") { !session.hasUnsentOptions }
        XCTAssertEqual(Told.desk.value.changes, [["photos.group": .text("year"), "search.limit": .number(100)]], "Two taps in a row go together")
        XCTAssertEqual(session.option("search.limit"), 100)
        session.choose("search.limit", 100)
        XCTAssertFalse(session.hasUnsentOptions, "The same again is no change")
    }

    func testHidingPicturesAsksAgainForWhatsOnTheScreen() async {
        let session = await session(), before = session.freshness
        session.choose("photos.sensitive", "show")
        XCTAssertEqual(session.freshness, before, "The same pictures are listed, blurred or not")
        session.choose("photos.sensitive", "hide")
        XCTAssertEqual(session.freshness, before + 1)
        await until("it's on the NAS") { !session.hasUnsentOptions }
        XCTAssertEqual(session.freshness, before + 1, "The NAS agreeing changes nothing")
        // Changed in a browser meanwhile
        Told.desk.value.prefs["photos.sensitive"] = .text("blur")
        await session.refreshConfig()
        XCTAssertEqual(session.option("photos.sensitive"), "blur")
        XCTAssertEqual(session.freshness, before + 2)
    }

    func testWhatTheNASSaidBeforeTheChangeDoesntBringTheOldBack() async {
        let session = await session()
        session.choose("photos.group", "day")
        await session.refreshConfig()               // the NAS still has "month" in this one
        XCTAssertEqual(session.option("photos.group"), "day")
        await until("it's on the NAS") { !session.hasUnsentOptions }
        XCTAssertEqual(session.option("photos.group"), "day")
    }

    /// The page asks again at once, and the NAS goes by some options itself: it has to have them by then.
    func testWhatsReadAfterAChangeIsAskedOnceTheNASHasIt() async throws {
        let session = await session()
        let client = try XCTUnwrap(session.client)
        session.choose("photos.sensitive", "hide")
        let _: SearchResult? = try? await client.get("/api/search")
        XCTAssertEqual(Told.desk.value.asked.suffix(2), ["/api/prefs", "/api/search"])
        // Nor does it wait for one that can't be sent
        Told.desk.value.isThere = false
        session.choose("photos.sensitive", "show")
        await until("nobody answered") { session.away }
        XCTAssertFalse(client.sendsOptions.value)
    }

    func testARefusedOneIsPutBackAndTheRestIsTaken() async {
        Told.desk.value.refuses = ["ui.currency"]
        let session = await session()
        session.choose(["ui.currency": .text("EURO"), "photos.group": .text("day")])
        await until("the NAS has answered") { !session.hasUnsentOptions }
        await until("it's said") { session.optionTrouble != nil }
        XCTAssertEqual(session.optionTrouble, "“Currency (3 letters)” has to be something else")
        XCTAssertEqual(session.option("ui.currency"), "USD")
        XCTAssertEqual(session.option("photos.group"), "day")
        XCTAssertEqual(Told.desk.value.prefs["photos.group"], .text("day"))
    }

    /// It's put back, and not said by a name that's on no page. What else was changed is taken.
    func testAnOlderNASDoesntHaveEveryOption() async {
        Told.desk.value.lacks = ["library.subs"]
        let session = await session()
        session.choose(["library.subs": .flag(true), "photos.group": .text("day")])
        await until("the NAS has answered") { !session.hasUnsentOptions }
        await until("it's said") { session.optionTrouble != nil }
        XCTAssertEqual(session.optionTrouble, "Your OneNAS doesn't have this option yet. It comes with an update.")
        await until("it's put back") { session.option("library.subs") == false }
        XCTAssertEqual(Told.desk.value.prefs["photos.group"], .text("day"))
    }

    func testAChangeMadeWithoutTheNASGoesWhenItsBack() async {
        let session = await session()
        Told.desk.value.isThere = false
        session.choose("browse.sizes", false)
        await until("nobody answered") { session.away }
        XCTAssertEqual(session.option("browse.sizes"), false)
        XCTAssertTrue(session.hasUnsentOptions)
        XCTAssertNil(session.optionTrouble, "It isn't lost, so there's nothing to say")
        Told.desk.value.isThere = true
        await session.refreshConfig()
        await until("it went") { !session.hasUnsentOptions }
        XCTAssertEqual(Told.desk.value.prefs["browse.sizes"], .flag(false))
    }

    /// The app was closed meanwhile.
    func testAChangeOutlivesTheAppButStaysItsAccounts() async {
        let first = await session()
        Told.desk.value.isThere = false
        first.choose("photos.group", "year")
        await until("nobody answered") { first.away }

        let again = Session(defaults: store)
        XCTAssertEqual(again.option("photos.group"), "year", "Before the NAS has said anything")

        // Somebody else signs in: it's not their choice, and not theirs to send
        Told.desk.value.isThere = true
        Told.desk.value.me = "Ben"
        let ben = await session()
        XCTAssertEqual(ben.option("photos.group"), "month")
        XCTAssertFalse(ben.hasUnsentOptions)
        XCTAssertEqual(Told.desk.value.changes, [])
    }

    /// The options that are on a page go back, whatever they're called, and none that are chosen elsewhere.
    func testAPageGoesBackToHowItComes() async throws {
        Told.desk.value.prefs = ["history.days": .number(30), "trash.confirm": .flag(false), "due.days": .number(14),
                                 "due.leads": .named(["passport": .number(200)]), "search.limit": .number(100)]
        let session = await session()
        session.reset(try XCTUnwrap(Options.section("history")).fields)
        session.reset(try XCTUnwrap(Options.section("due")).fields)
        XCTAssertEqual(session.option("trash.confirm"), true, "It's on the page of History")
        await until("they're on the NAS") { !session.hasUnsentOptions }
        XCTAssertEqual(Told.desk.value.prefs, ["history.days": .number(90), "trash.confirm": .flag(true), "due.days": .number(60),
                                               "due.leads": .named(["passport": .number(200)]), "search.limit": .number(100)])
    }

    /// "Show them" was chosen without the NAS, and the owner has said "Always hidden" since.
    func testWhatTheOwnerFixedGoesOverAnOlderChoice() async throws {
        let session = await session()
        Told.desk.value.isThere = false
        session.choose("photos.sensitive", "show")
        session.choose("photos.group", "year")
        await until("nobody answered") { session.away }
        XCTAssertEqual(session.option("photos.sensitive"), "show")
        Told.desk.value.prefs["photos.sensitive"] = .text("hide")
        Told.desk.value.locked = ["photos.sensitive": .text("hide")]
        Told.desk.value.isThere = true
        await session.refreshConfig()
        XCTAssertEqual(session.option("photos.sensitive"), "hide", "Not even for a moment")
        await until("the rest went") { !session.hasUnsentOptions }
        XCTAssertEqual(Told.desk.value.changes, [["photos.group": .text("year")]])
        XCTAssertNil(session.optionTrouble)
    }

    /// Opened without the NAS, the app still knows which pages the owner took out of the menu, and doesn't
    /// send them as this account's own choice.
    func testWhatTheOwnerLockedOffIsKnownWithoutTheNAS() async throws {
        Told.desk.value.prefs["menu.hidden"] = .list([.text("map")])
        Told.desk.value.locked = ["menu.hidden": .list([.text("map")])]
        _ = await session()
        let again = Session(defaults: store)
        XCTAssertNil(again.config)
        XCTAssertTrue(again.isLockedOff("map"))
        XCTAssertFalse(again.isLockedOff("people"))
        XCTAssertTrue(again.isFixed("menu.hidden"))
        // As an older version of the app kept them
        store.set(Data(#"{"who": "x", "said": {}, "unsent": {}}"#.utf8), forKey: OptionsKept.key)
        XCTAssertEqual(Session(defaults: store).optionsKept?.who, "x")
        XCTAssertFalse(Session(defaults: store).isLockedOff("map"))
    }

    /// Turned down, and then the NAS falls silent: what it doesn't have isn't shown as chosen.
    func testARefusedOneIsPutBackWithoutTheNASToo() async {
        Told.desk.value.lacks = ["library.subs"]
        Told.desk.value.leavesAfterRefusing = true
        let session = await session()
        session.choose("library.subs", true)
        await until("it's said") { session.optionTrouble != nil }
        await until("it's put back") { session.kept("library.subs") == Options.usual["library.subs"] }
    }

    /// The NAS would turn it down, and that would be said of an option nobody can change here.
    func testWhatTheOwnerFixedIsntPutBack() async throws {
        Told.desk.value.prefs = ["photos.group": .text("year"), "photos.sensitive": .text("hide")]
        Told.desk.value.locked = ["photos.sensitive": .text("hide")]
        Told.desk.value.refuses = ["photos.sensitive"]
        let session = await session()
        session.reset(try XCTUnwrap(Options.section("photos")).fields)
        await until("the rest is on the NAS") { !session.hasUnsentOptions }
        XCTAssertEqual(Told.desk.value.changes, [["photos.group": .text("month")]])
        XCTAssertNil(session.optionTrouble)
        XCTAssertEqual(session.option("photos.sensitive"), "hide")
    }

    // ---------------------------------------------------------------- how things are written

    func testDatesAndTimesAreWrittenAsChosen() throws {
        defer { Formats.shared.follow(nil) }
        func follow(_ ui: String) throws {
            Formats.shared.follow(try OneNASClient.decode(Data(#"{"version": "1", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "ui": {\#(ui)}}"#.utf8)))
        }
        let day = try XCTUnwrap(Calendar(identifier: .gregorian).date(from: DateComponents(year: 2024, month: 3, day: 9, hour: 15, minute: 5)))
        try follow(#""ui.date": "auto", "ui.clock": "auto""#)
        XCTAssertEqual(day.asDay, day.formatted(date: .abbreviated, time: .omitted))
        XCTAssertEqual(day.asMoment, day.formatted(date: .abbreviated, time: .shortened))
        try follow(#""ui.date": "iso", "ui.clock": "24", "ui.week": "mon""#)
        XCTAssertEqual(day.asDay, "2024-03-09")
        XCTAssertEqual(day.asTime, "15:05")
        XCTAssertEqual(day.asMoment, "2024-03-09 15:05")
        XCTAssertEqual(day.asHour, "15:05")
        XCTAssertEqual(Words.day(day), Words.unbroken("2024-03-09"))
        XCTAssertEqual(Words.day(.now), "Today")
        XCTAssertEqual(Formats.shared.choice.calendar.firstWeekday, 2)
        try follow(#""ui.date": "us", "ui.clock": "12""#)
        XCTAssertEqual(day.asDay, "03/09/2024")
        XCTAssertTrue(day.asTime.contains("3:05"), day.asTime)
        try follow(#""ui.date": "eu""#)
        XCTAssertEqual(day.asDay, "09/03/2024")
    }
}

extension ServerTests {
    /// The list in the app is the NAS's own (prefs.py, SPEC): every option, and what each is at first.
    func testOptionsAreTheNASs() async throws {
        let reply = try await client().options()
        let theirs = try XCTUnwrap(reply.defaults), ours = Options.usual
        XCTAssertEqual(Set(theirs.keys).subtracting(ours.keys), [], "New on the NAS")
        XCTAssertEqual(Set(ours.keys).subtracting(theirs.keys), [], "Not on the NAS")
        for (key, value) in ours { XCTAssertEqual(theirs[key], value, key) }
    }
}
