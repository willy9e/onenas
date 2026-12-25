import XCTest
@testable import OneNAS

/// How an account has its menu, by the web app's own rule for it, and another account's options in the
/// owner's hands.
@MainActor
final class MenuOptionsTests: XCTestCase {
    private static let owner = #""role": "owner", "owner": true"#
    private static let withAddons = #", "addons": [{"id": "ai", "name": "AI"}, {"id": "rentals", "name": "Rentals"}]"#

    private func config(_ me: String, _ more: String = "") throws -> ServerConfig {
        try OneNASClient.decode(Data(#"{"version": "1", "me": {"name": "Sam", \#(me)}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(more)}"#.utf8))
    }

    private func items(_ config: ServerConfig) -> [MenuItem] { MenuItem.all(for: config, added: WebPages.entries(on: config)) }
    private func names(_ parts: [MenuPlan.Part]) -> [[String]] { parts.map { $0.items.map(\.name) } }

    /// A menu of a few pages, for moving them about: Browse; Photos, Map; Coming up, Review; Analytics, Status.
    private let few = [Page.files, .photos, .map, .due, .review, .analytics, .status].map(MenuItem.page)

    // ---------------------------------------------------------------- the order and the headings

    func testTheMenuAsItComes() throws {
        let parts = MenuPlan().parts(items(try config(Self.owner, Self.withAddons)))
        XCTAssertEqual(parts.map(\.group), [.main, .library, .organize, .system])
        XCTAssertEqual(names(parts), [
            ["ask", "browse"],
            ["photos", "map", "people", "albums", "shared", "offline", "music", "library"],
            ["deadlines", "ai", "properties", "bank", "review", "dupes", "similar", "cleanup", "rules", "automations", "history", "trash"],
            ["analytics", "status", "pools", "tasks", "apps", "changes", "import", "addons"],
        ])
    }

    /// The web app lets the other accounts in to an add-on's page from the release after 0.23.19 on.
    func testWhoGetsAnAddonsPages() throws {
        func pages(_ version: String, _ me: String) throws -> [String] {
            let nas: ServerConfig = try OneNASClient.decode(Data(#"{"version": "\#(version)", "me": {"name": "Ann", \#(me)}, "immich": false, "inbox": "", "categories": [], "thumb_exts": [], "addons": [{"id": "recipes", "name": "Recipes"}, {"id": "ai", "name": "AI"}]}"#.utf8))
            return items(nas).filter(\.isAddon).map(\.name)
        }
        let editor = #""role": "editor", "owner": false"#
        XCTAssertEqual(try pages("0.23.19", editor), [])
        let mine = try pages("0.23.20", editor)
        XCTAssertTrue(mine.contains("recipes"))
        XCTAssertFalse(mine.contains("ai"), "the AI's page is the owner's")
        XCTAssertEqual(try pages("0.23.20", #""role": "editor", "owner": false, "folders": ["Bills"]"#), [], "kept to folders")
        XCTAssertTrue(try pages("0.23.19", Self.owner).contains("ai"))
    }

    /// Those that were placed first, then the rest as they usually come. A page that only this app has
    /// stays behind its neighbor, wherever that went.
    func testTheOrderIsTheAccounts() throws {
        let all = items(try config(Self.owner, Self.withAddons))
        var plan = MenuPlan(order: ["trash", "gone", "status", "bank", "photos", "trash"], headings: false)
        XCTAssertEqual(names(plan.parts(all)), [["trash", "status", "pools", "bank", "photos", "ask", "browse", "map", "people", "albums", "shared", "offline",
                                                 "music", "library", "deadlines", "ai", "properties", "review", "dupes", "similar", "cleanup", "rules",
                                                 "automations", "history", "analytics", "tasks", "apps", "changes", "import", "addons"]])
        // Under headings it's the order under each
        plan.headings = true
        XCTAssertEqual(names(plan.parts(all)).last, ["status", "pools", "analytics", "tasks", "apps", "changes", "import", "addons"])
        // And one that was placed itself isn't behind its neighbor any more
        plan.order = ["pools", "status"]
        XCTAssertEqual(names(plan.parts(all)).last?.prefix(3), ["pools", "status", "analytics"])
    }

    func testAPageIsUnderTheHeadingItWasPutUnder() throws {
        let all = items(try config(Self.owner, Self.withAddons))
        // A heading nobody knows is as if it hadn't been moved
        var plan = MenuPlan(groupOf: ["map": "Main", "photos": "Attic", "bank": "System"])
        XCTAssertEqual(names(plan.parts(all))[0], ["ask", "browse", "map"])
        XCTAssertEqual(names(plan.parts(all))[1].first, "photos")
        XCTAssertEqual(names(plan.parts(all))[3].first, "bank")
        // The add-ons' pages together: those that weren't put anywhere
        plan.addonsApart = true
        XCTAssertEqual(plan.parts(all).last?.group, .addons)
        XCTAssertEqual(names(plan.parts(all)).last, ["ai", "properties"])
        // Without the others' headings they still have their own, all of them, at the end
        plan.headings = false
        XCTAssertEqual(plan.parts(all).map(\.group), [nil, .addons])
        XCTAssertEqual(names(plan.parts(all)).last, ["ai", "properties", "bank"])
        XCTAssertEqual(plan.parts(few).map(\.group), [nil], "No add-ons, no heading")
    }

    // ---------------------------------------------------------------- moving a page

    /// The rows of `few`: 0 Main, 1 Browse, 2 Library, 3 Photos, 4 Map, 5 Organize, 6 Coming up, 7 Review,
    /// 8 System, 9 Analytics, 10 Status, 11 Add-ons, with nothing under it.
    func testMovingAPageUnderItsHeading() {
        let plan = MenuPlan(), rows = plan.rows(few)
        XCTAssertEqual(rows.count, 12)
        XCTAssertEqual(rows.last, .heading(.addons))
        let moved = plan.moving(4, to: 3, in: rows)
        XCTAssertEqual(names(moved.parts(few))[1], ["map", "photos"])
        XCTAssertEqual(moved.groupOf, [:])
        XCTAssertEqual(Array(moved.changes(from: plan).keys), ["menu.order"])
        // Back where it was, the order is the usual one again
        XCTAssertEqual(moved.moving(3, to: 5, in: moved.rows(few)), plan)
    }

    func testMovingAPageUnderAnotherHeading() {
        let plan = MenuPlan(), rows = plan.rows(few)
        // Review, between Photos and Map
        let moved = plan.moving(7, to: 4, in: rows)
        XCTAssertEqual(names(moved.parts(few))[1], ["photos", "review", "map"])
        XCTAssertEqual(moved.groupOf, ["review": "Library"])
        XCTAssertEqual(Set(moved.changes(from: plan).keys), ["menu.order", "menu.group_of"])
        XCTAssertEqual(moved.changes(from: plan)["menu.group_of"], .named(["review": .text("Library")]))
        XCTAssertEqual(moved.place(of: .page(.review), among: few), "under Library, 2 of 3")
        // Under one that has nothing yet
        let apart = plan.moving(10, to: 12, in: rows)
        XCTAssertEqual(apart.groupOf, ["status": "Add-ons"])
        XCTAssertEqual(apart.order, [])
        XCTAssertEqual(apart.parts(few).last, MenuPlan.Part(group: .addons, items: [.page(.status)]))
        // And home again
        XCTAssertEqual(apart.moving(apart.rows(few).count - 1, to: 10, in: apart.rows(few)), plan)
    }

    func testAPageLetGoWhereItWasIsNoChange() {
        let plan = MenuPlan(order: ["status"], groupOf: ["map": "Library"]), rows = plan.rows(few)
        // Above the first heading is under it all the same, and that one doesn't move
        for (from, to) in [(1, 0), (1, 1), (1, 2), (4, 4), (4, 5), (0, 5), (2, 2), (2, 3), (12, 1), (99, 0)] {
            XCTAssertEqual(plan.moving(from, to: to, in: rows), plan, "\(from) to \(to)")
        }
        XCTAssertEqual(plan.changes(from: plan), [:])
    }

    /// What's below a heading is under it: dragged itself, it takes pages in, or leaves them.
    func testMovingAHeading() {
        let plan = MenuPlan(), rows = plan.rows(few)
        // Organize, above Photos. Further up is no different: it can't pass Library's heading
        for to in [3, 2, 0] {
            let up = plan.moving(5, to: to, in: rows)
            XCTAssertEqual(names(up.parts(few)), [["browse"], ["photos", "map", "deadlines", "review"], ["analytics", "status"]], "to \(to)")
            XCTAssertEqual(up.groupOf, ["photos": "Organize", "map": "Organize"])
            // Back between them, Library has both again
            XCTAssertEqual(up.moving(3, to: 6, in: up.rows(few)), plan)
        }
        // Below Coming up, that page is Library's
        XCTAssertEqual(names(plan.moving(5, to: 7, in: rows).parts(few)), [["browse"], ["photos", "map", "deadlines"], ["review"], ["analytics", "status"]])
        // As far down as it goes, it has nothing, and is still there to drag back
        let empty = plan.moving(5, to: 12, in: rows)
        XCTAssertEqual(names(empty.parts(few)), [["browse"], ["photos", "map", "deadlines", "review"], ["analytics", "status"]])
        XCTAssertEqual(empty.rows(few)[7], .heading(.organize))
        XCTAssertEqual(empty.moving(7, to: 5, in: empty.rows(few)), plan)
        // The last one takes in what's above it
        XCTAssertEqual(plan.moving(11, to: 9, in: rows).parts(few).last, MenuPlan.Part(group: .addons, items: [.page(.analytics), .page(.status)]))
        // A page can be the last under its heading, and the first under one that's empty
        XCTAssertEqual(names(plan.moving(6, to: 2, in: rows).parts(few))[0], ["browse", "deadlines"])
        XCTAssertEqual(names(empty.moving(1, to: 8, in: empty.rows(few)).parts(few)), [["photos", "map", "deadlines", "review"], ["browse"], ["analytics", "status"]])
    }

    /// The pages an account hasn't got, or that are off for now, keep the places they were given.
    func testMovingLeavesWhatIsntListedWhereItIs() {
        let plan = MenuPlan(order: ["map", "trips", "photos", "trash"], headings: false)
        let moved = plan.moving(1, to: 0, in: plan.rows(few))
        XCTAssertEqual(Array(moved.order.prefix(4)), ["photos", "map", "trips", "trash"])
    }

    func testTheAddonsPagesStayTogetherInAPlainList() throws {
        let all = few + WebPages.entries(on: try config(Self.owner, Self.withAddons)).map(MenuItem.addon)
        let plan = MenuPlan(headings: false, addonsApart: true), rows = plan.rows(all)
        XCTAssertEqual(rows.firstIndex(of: .heading(.addons)), few.count)
        // Dragged past the heading, a page stops before it, and an add-on's page behind it
        XCTAssertEqual(names(plan.moving(0, to: rows.count, in: rows).parts(all)), [["photos", "map", "deadlines", "review", "analytics", "status", "browse"], ["ai", "properties", "bank"]])
        XCTAssertEqual(names(plan.moving(rows.count - 1, to: 0, in: rows).parts(all)).last, ["bank", "ai", "properties"])
    }

    func testBackToTheUsualMenu() {
        // The web app's own list: what's hidden, moved and merged, and neither the counts nor the tabs
        XCTAssertEqual(MenuPlan.usualMenu, [
            "menu.order": .list([]), "menu.hidden": .list([]), "menu.group_of": .named([:]), "menu.groups": .flag(true), "menu.collapsed": .list([]),
            "menu.merge_files": .flag(true), "menu.merge_photos": .flag(true), "menu.merge_cleanup": .flag(true), "menu.merge_history": .flag(true),
            "menu.merge_system": .flag(true), "menu.merge_review": .flag(true), "addons.group": .flag(false),
        ])
        XCTAssertEqual(MenuPlan().showing("map", false), ["map"])
        XCTAssertEqual(MenuPlan(hidden: ["map", "photos"]).showing("map", true), ["photos"])
    }

    // ---------------------------------------------------------------- the web app's own menu

    func testWhatTheWebAppsMenuHasForEachKindOfAccount() throws {
        func there(_ me: String, _ more: String = Self.withAddons) throws -> [String] {
            let config = try config(me, more)
            return WebMenu.items(for: config, added: WebPages.entries(on: config)).map(\.value)
        }
        XCTAssertEqual(try there(Self.owner), ["home", "search", "ask", "browse", "scan", "photos", "videos", "map", "people", "albums", "shared", "offline", "music", "library",
                                               "deadlines", "ai", "properties", "bank", "review", "dupes", "similar", "rules", "automations", "history", "trash",
                                               "analytics", "status", "tasks", "apps", "addons"])
        let viewer = ["home", "search", "ask", "browse", "photos", "videos", "map", "people", "albums", "shared", "offline", "music", "library", "deadlines"]
        // The rentals' Properties are for them too, its Bank isn't
        XCTAssertEqual(try there(#""role": "viewer", "owner": false"#), viewer + ["properties"])
        XCTAssertEqual(Set(try there(#""role": "editor", "owner": false"#)), Set(viewer + ["properties", "scan", "review", "dupes", "similar", "history", "trash"]))
        XCTAssertEqual(try there(#""role": "editor", "owner": false, "folders": ["Kids"]"#), ["search", "browse", "albums", "shared", "offline", "library"])
        // Videos are in with the photos, Ask needs its add-on, and Music can be taken out
        let less = try there(Self.owner, #", "addons": [], "media_tabs": "together", "music_menu": false"#)
        for gone in ["videos", "ask", "music"] { XCTAssertFalse(less.contains(gone), gone) }
        for merge in WebMenu.merges { XCTAssertNotNil(Options.usual[merge.key], merge.key) }
    }

    /// The NAS wants four different ones.
    func testATabOfTheWebAppsThatsThereAlreadyChangesPlaces() {
        let now = ["search", "ask", "browse", "review"]
        XCTAssertEqual(WebMenu.tabs(now, with: "photos", at: 1), ["search", "photos", "browse", "review"])
        XCTAssertEqual(WebMenu.tabs(now, with: "review", at: 0), ["review", "ask", "browse", "search"])
        XCTAssertEqual(WebMenu.tabs(now, with: "ask", at: 1), now)
        XCTAssertEqual(WebMenu.tabs(now, with: "ask", at: 9), now)
        XCTAssertEqual(WebMenu.title(named: "browse"), "Browse")
        XCTAssertEqual(WebMenu.title(named: "deadlines"), "Coming up")
        XCTAssertEqual(WebMenu.title(named: "home"), "Home")
    }

    // ---------------------------------------------------------------- what the owner locked off

    func testAPageTheOwnerLockedOffIsNowhere() throws {
        let mine = try config(#""role": "editor", "owner": false"#, #", "ui": {"menu.hidden": ["map", "trash"]}, "ui_locked": {"menu.hidden": ["trash"]}"#)
        XCTAssertTrue(mine.isLockedOff("trash"))
        XCTAssertFalse(mine.isLockedOff("map"), "That one the account hid itself")
        XCTAssertFalse(Page.trash.isOffered(by: mine))
        XCTAssertTrue(Page.map.isOffered(by: mine))
        XCTAssertEqual(ShortcutsView.missing(.trash, mine), "Off, set by the owner")
        XCTAssertNil(ShortcutsView.missing(.map, mine))
        XCTAssertTrue(items(mine).contains(.page(.trash)), "The menu's options still say so")
        XCTAssertTrue(Page.trash.isOffered(by: mine.unlocked))
        guard case .options("menu") = Route.link("#/settings/menu", title: "") else { return XCTFail("The menu's options are a page of this app") }
    }

    // ---------------------------------------------------------------- the counts and the saved searches

    func testTheCountsAreAsTheAccountWantsThem() throws {
        let stats: Stats = try OneNASClient.decode(Data(#"{"totals": {"n": 1, "bytes": 1}, "kinds": [], "pending": 4, "due_counts": {"week": 1, "month": 3, "overdue": 0}, "errors": []}"#.utf8))
        XCTAssertEqual(MenuView.count(.review, stats, nil), 4)
        XCTAssertEqual(MenuView.count(.review, stats, ["menu.badge_review": .flag(false)]), 0)
        XCTAssertEqual(MenuView.count(.review, stats, ["menu.badge_review_min": .number(5)]), 0)
        XCTAssertEqual(MenuView.count(.review, stats, ["menu.badge_review_min": .number(4)]), 4)
        XCTAssertEqual(MenuView.count(.due, stats, nil), 3)
        XCTAssertEqual(MenuView.count(.due, stats, ["menu.badge_due": .text("week")]), 1)
        XCTAssertEqual(MenuView.count(.due, stats, ["menu.badge_due": .text("off")]), 0)
        XCTAssertEqual(MenuView.count(.trash, stats, nil), 0)
        XCTAssertEqual(MenuView.count(.review, nil, nil), 0)
    }

    /// The Menu's saved searches are the Search page's, and so is a link of the NAS's to a search.
    func testALinkToASearchOpensHere() {
        guard case .asking(let search, nil) = Route.link("#/search?q=R%26D+50%25&date_from=2020-01-01&kind=pdf,image", title: "") else { return XCTFail("It's a page here") }
        XCTAssertEqual(search.text, "R&D 50%")
        XCTAssertEqual(search.from, "2020-01-01")
        XCTAssertEqual(SearchFilter.kind.values(in: search.base), ["pdf", "image"])
        // With nothing to look for it's the web app's page still, and so is the one that opens a file
        for link in ["#/search?sort=newest", "#/search?q=a&open=7", "#/search"] {
            guard case .web = Route.link(link, title: "") else { XCTFail(link); continue }
        }
    }

    // ---------------------------------------------------------------- another account's options

    /// A NAS that keeps Ann's options for the owner, can be told to refuse one, and can go quiet.
    private struct Desk: Sendable {
        var prefs: [String: PrefValue] = ["photos.group": .text("month"), "menu.hidden": .list([.text("map")]), "photos.sensitive": .text("show")]
        var locked: [String: PrefValue] = [:]
        var refuses: Set<String> = []
        var isThere = true
        /// A newer NAS: it takes pages to be locked off or let go of one by one, beside what's locked by then.
        var takesTurns = false
        /// The pages another device locks off in the very moment that a change of this one's comes in.
        var meanwhile: [String] = []
        /// What each change held, in the order they came.
        var changes: [[String: [String: PrefValue]]] = []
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
                return (200, #"{"version": "0.23.4", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "ui": {"photos.group": "day"}}"#)
            case ("PUT", "/api/accounts/7/prefs"):
                struct Turn: Decodable { var lock_pages: [String]?, unlock_pages: [String]? }
                let data = sentData(), sent = (try? JSONDecoder().decode([String: [String: PrefValue]].self, from: data)) ?? [:]
                if !sent.isEmpty { Self.desk.value.changes.append(sent) }
                if Self.desk.value.takesTurns {
                    let turn = try? JSONDecoder().decode(Turn.self, from: data)
                    let there = (Self.desk.value.locked["menu.hidden"]?.words ?? []) + Self.desk.value.meanwhile
                    let left = there.filter { turn?.unlock_pages?.contains($0) != true }
                    let all = left + (turn?.lock_pages ?? []).filter { !left.contains($0) }
                    Self.desk.value.meanwhile = []
                    Self.desk.value.locked["menu.hidden"] = all.isEmpty ? nil : .list(all.map { .text($0) })
                }
                if let bad = (sent["prefs"] ?? [:]).keys.sorted().first(where: Self.desk.value.refuses.contains) { return (400, #"{"detail": "\#(bad): something else"}"#) }
                Self.desk.value.prefs.merge(sent["prefs"] ?? [:]) { $1 }
                // As the NAS does it: all that's fixed is what came, less what's empty
                if let locked = sent["locked"] { Self.desk.value.locked = locked.filter { $0.value != .nothing && $0.value != .list([]) } }
            default: break
            }
            return (200, #"{"prefs": \#(text(Self.desk.value.prefs)), "defaults": \#(text(Options.usual)), "locked": \#(text(Self.desk.value.locked)), "name": "Ann"}"#)
        }

        private func sentData() -> Data {
            if let body = request.httpBody { return body }
            guard let stream = request.httpBodyStream else { return Data() }
            stream.open()
            var data = Data(), room = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&room, maxLength: room.count), n > 0 { data.append(room, count: n) }
            return data
        }
    }

    /// The owner, with Ann's options before them.
    private func ann() async throws -> (AccountOptions, Session) {
        Told.desk.value = Desk()
        let store = try XCTUnwrap(UserDefaults(suiteName: "menu-options-tests"))
        store.removePersistentDomain(forName: "menu-options-tests")
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        let client = OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
        let session = Session(signedInTo: client, defaults: store)
        await session.refreshConfig()
        let account = Account(id: 7, name: "Ann", role: "viewer")
        return (AccountOptions(try await client.options(of: 7), of: account, session: session, client: client), session)
    }

    private func until(_ what: String, _ isSo: () -> Bool) async {
        for _ in 0..<100 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), what)
    }

    func testTheOwnerChangesAnothersOptions() async throws {
        let (ann, session) = try await ann()
        XCTAssertEqual(ann.option("photos.group"), "month")
        ann.choose("photos.group", "year")
        ann.choose("search.limit", 100)
        XCTAssertEqual(ann.option("photos.group"), "year", "At once")
        XCTAssertEqual(ann.config?.option("photos.group")?.text, "year")
        await until("it's on the NAS") { !Told.desk.value.changes.isEmpty }
        XCTAssertEqual(Told.desk.value.changes, [["prefs": ["photos.group": .text("year"), "search.limit": .number(100)]]], "Two taps in a row go together")
        XCTAssertEqual(session.option("photos.group"), "day", "The owner's own are the owner's own")
        // The pages are those Ann gets
        let theirs = try XCTUnwrap(ann.config)
        XCTAssertFalse(Page.review.isOffered(by: theirs))
        XCTAssertTrue(Page.photos.isOffered(by: theirs))
        ann.reset(try XCTUnwrap(Options.section("photos")).fields)
        await until("that's on the NAS too") { Told.desk.value.prefs["photos.group"] == Options.usual["photos.group"] }
        XCTAssertEqual(ann.option("photos.group"), Options.usual["photos.group"]?.text)
        XCTAssertEqual(ann.option("search.limit"), 100, "Another page's")
    }

    /// The NAS lets go of what it isn't sent, so all that's fixed goes each time.
    func testWhatsLockedIsSentWhole() async throws {
        let (ann, session) = try await ann()
        ann.lock("music", true)
        XCTAssertEqual(ann.lockedOff, ["music"])
        XCTAssertFalse(Page.music.isOffered(by: ann.config))
        XCTAssertEqual(ann.option("menu.hidden"), ["map"], "Ann's own choice is as it was")
        await until("it's on the NAS") { Told.desk.value.locked["menu.hidden"]?.words == ["music"] }
        ann.sensitive = "hide"
        XCTAssertTrue(ann.isFixed("photos.sensitive"))
        XCTAssertEqual(ann.option("photos.sensitive"), "hide")
        await until("both are fixed") { Told.desk.value.locked == ["menu.hidden": .list([.text("music")]), "photos.sensitive": .text("hide")] }
        ann.lock("music", false)
        await until("one is") { Told.desk.value.locked == ["photos.sensitive": .text("hide")] }
        ann.sensitive = ""
        await until("none is") { Told.desk.value.locked.isEmpty }
        XCTAssertEqual(ann.option("photos.sensitive"), "show", "What Ann chose")
        XCTAssertNil(session.optionTrouble)
    }

    /// The page can be open for days, and what was fixed on the web since isn't to be let go of.
    func testWhatWasLockedOnTheWebMeanwhileStaysLocked() async throws {
        let (ann, session) = try await ann()
        Told.desk.value.locked = ["menu.hidden": .list([.text("trash")]), "photos.sensitive": .text("hide")]
        ann.lock("music", true)
        await until("it's on the NAS") { Told.desk.value.locked["menu.hidden"]?.words.contains("music") == true }
        XCTAssertEqual(Told.desk.value.locked, ["menu.hidden": .list([.text("trash"), .text("music")]), "photos.sensitive": .text("hide")])
        await until("and here") { ann.sensitive == "hide" }
        XCTAssertEqual(ann.lockedOff, ["trash", "music"])
        // Let go of one, the other way round
        Told.desk.value.locked["menu.hidden"] = .list([.text("music")])
        ann.sensitive = ""
        await until("it's let go of") { Told.desk.value.locked["photos.sensitive"] == nil }
        XCTAssertEqual(Told.desk.value.locked, ["menu.hidden": .list([.text("music")])])
        XCTAssertNil(session.optionTrouble)
    }

    /// The whole list, sent back a moment after it was read, took off again what another device had
    /// locked off in between. A newer NAS is told of the one page.
    func testAPageLockedOffElsewhereInTheSameMomentStaysLocked() async throws {
        let (ann, session) = try await ann()
        Told.desk.value.takesTurns = true
        Told.desk.value.meanwhile = ["trash"]
        ann.lock("music", true)
        await until("both are on the NAS") { Set(Told.desk.value.locked["menu.hidden"]?.words ?? []) == ["trash", "music"] }
        await until("and here") { Set(ann.lockedOff) == ["trash", "music"] }
        Told.desk.value.meanwhile = ["map"]
        ann.lock("music", false)
        await until("only that one is let go of") { Set(Told.desk.value.locked["menu.hidden"]?.words ?? []) == ["trash", "map"] }
        XCTAssertEqual(Told.desk.value.changes, [], "No list was sent whole")
        XCTAssertNil(session.optionTrouble)
    }

    func testAPageLeftForAWhileCatchesUp() async throws {
        let (ann, session) = try await ann()
        let client = try XCTUnwrap(session.client)
        Told.desk.value.prefs["photos.group"] = .text("day")
        Told.desk.value.locked = ["photos.sensitive": .text("blur")]
        try await ann.catchUp(with: client)
        XCTAssertEqual(ann.option("photos.group"), "day")
        XCTAssertEqual(ann.sensitive, "blur")
        // Not over what was chosen here a moment ago
        ann.choose("photos.group", "year")
        try await ann.catchUp(with: client)
        XCTAssertEqual(ann.option("photos.group"), "year")
        await until("it's on the NAS") { Told.desk.value.prefs["photos.group"] == .text("year") }
    }

    func testWhatTheNASWontHaveIsPutBackAndSaid() async throws {
        let (ann, session) = try await ann()
        Told.desk.value.refuses = ["menu.start"]
        ann.choose("menu.start", "attic")
        await until("it's said") { session.optionTrouble != nil }
        XCTAssertEqual(session.optionTrouble, "Ann's options weren't changed. “Open OneNAS on” has to be something else")
        XCTAssertEqual(ann.option("menu.start"), "home")
        // Nor does a change wait here for a NAS that isn't there
        session.optionTrouble = nil
        Told.desk.value.isThere = false
        ann.lock("music", true)
        await until("it's said") { session.optionTrouble != nil }
        XCTAssertEqual(ann.lockedOff, [])
        XCTAssertFalse(session.hasUnsentOptions)
    }

    func testARefusalIsSaidByTheOptionsName() {
        XCTAssertEqual(AccountOptions.named("menu.start: one of home, search", among: ["home.recent", "menu.start"]), "“Open OneNAS on” has to be one of home, search")
        XCTAssertEqual(AccountOptions.named("Choose 4 tabs for the phone's tab bar", among: ["menu.tabs"]), "Choose 4 tabs for the phone's tab bar")
    }
}
