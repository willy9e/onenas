import XCTest
@testable import OneNAS

/// Review kept to some of what waits, places that were changed on a card, rules made from a
/// suggestion, and several things decided, undone, put back or deleted at once. No server needed:
/// the replies are made here.
final class ReviewMoreTests: XCTestCase {
    /// Answers each request as it's told to, and keeps what was asked. Told 0, it hangs up without a word.
    private final class Told: URLProtocol {
        struct Asked: Sendable {
            /// "PUT /api/review/views"
            var what: String
            /// What stood after the question mark: "limit=50".
            var query: [String]
            var body: Data
        }

        static let answer = Locked<@Sendable (String) -> (status: Int, body: String)>({ _ in (404, "") })
        static let asked = Locked<[Asked]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let what = "\(request.httpMethod ?? "GET") \(url.path)"
            let query = (URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []).map { "\($0.name)=\($0.value ?? "")" }
            Self.asked.value.append(Asked(what: what, query: query.sorted(), body: Self.body(of: request)))
            let reply = Self.answer.value(what)
            guard reply.status != 0, let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1",
                                                                headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func body(of request: URLRequest) -> Data {
            guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return all
        }
    }

    private func nas(_ answer: @escaping @Sendable (String) -> (status: Int, body: String)) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private var asked: [String] { Told.asked.value.map(\.what) }

    /// What was sent along with one of the requests, as the NAS reads it.
    private func sent(_ n: Int) throws -> PrefValue {
        let all = Told.asked.value
        return try JSONDecoder().decode(PrefValue.self, from: try XCTUnwrap(all.indices.contains(n) ? all[n].body : nil))
    }

    private func waiting(_ id: Int, from old: String = "Inbox/a.pdf", to new: String = "Bills/a.pdf", sure: Double = 0.9, _ category: String? = nil) -> QueueRow {
        QueueRow(id: id, itemId: id, fromPath: old, toPath: new, confidence: sure, status: "pending", category: category)
    }

    // ---------------------------------------------------------------- what the page is kept to

    func testAFilterThatsOffIsntMentioned() {
        XCTAssertFalse(Filing.Filter(by: .category).isFiltered, "how they're grouped leaves none out")
        XCTAssertEqual(Filing.Filter(by: .category).params, [:])
        let filter = Filing.Filter(by: .from, sure: .init(least: 0.7), kind: "document", folder: "Inbox", words: "tax & co")
        XCTAssertTrue(filter.isFiltered)
        XCTAssertEqual(filter.params, ["min_conf": "0.7", "kind": "document", "src": "Inbox", "q": "tax & co"])
        XCTAssertEqual(Filing.Filter(sure: .init(most: 0.5)).params, ["max_conf": "0.5"])

        XCTAssertEqual(Filing.Lot(filter: filter, group: "Inbox").body,
                       .o(["min_conf": "0.7", "kind": "document", "src": "Inbox", "q": "tax & co", "by": "from", "key": "Inbox"]))
        XCTAssertEqual(Filing.Lot(filter: .init(by: .from), group: "").body, .o(["by": "from", "key": ""]), "those in the top folder")
        XCTAssertEqual(Filing.Lot(filter: .init(words: "tax")).body, .o(["q": "tax", "all": true]))
    }

    /// The top folder has no name, and it's a group all the same.
    func testAGroupsPageIsKeptToTheFiltersToo() async throws {
        let nas = nas { _ in (200, "[]") }
        _ = try await nas.waiting(.init(by: .from, words: "tax & co"), in: "", limit: 500)
        _ = try await nas.waiting(.init(by: .from), limit: 50)
        XCTAssertEqual(Told.asked.value.map(\.query), [["by=from", "key=", "limit=500", "q=tax & co"], ["limit=50"]])
    }

    func testAChoiceAViewWasSavedWithIsAmongTheChoices() {
        func last(_ sure: Filing.Filter.Sure) -> String? { Filing.sures(with: sure).last?.label }
        XCTAssertEqual(Filing.sures(with: .init(least: 0.8)).count, 6)
        XCTAssertEqual(Filing.sures(with: .init(least: 0.6)).count, 7)
        XCTAssertEqual(last(.init(least: 0.6)), "60%+ sure")
        XCTAssertEqual(last(.init(most: 0.4)), "Under 40% sure")
        XCTAssertEqual(last(.init(least: 0.5, most: 0.8)), "50% to 80% sure")
    }

    func testAViewIsOfferedANameThatSaysWhatItShows() {
        XCTAssertEqual(Filing.name(for: .init()), "My view")
        XCTAssertEqual(Filing.name(for: .init(sure: .init(most: 0.7), kind: "document", folder: "Inbox")), "Documents in Inbox under 70%")
        XCTAssertEqual(Filing.name(for: .init(sure: .init(least: 0.9), words: "tax")), "90%+ “tax”")
    }

    /// The views are one list that goes back whole: what a newer NAS keeps with one isn't lost by it.
    func testViewsGoBackAsTheyCame() async throws {
        let nas = nas { what in
            what.hasPrefix("GET") ? (200, #"[{"name": "Unsure", "by": "from", "max": 0.7, "newer_thing": {"a_b": 1}}, {"name": "All of it"}]"#) : (200, "[]")
        }
        let views = try await nas.savedViews()
        XCTAssertEqual(views.map(\.name), ["Unsure", "All of it"])
        XCTAssertEqual(views.map(\.filter), [.init(by: .from, sure: .init(most: 0.7)), .init()])

        let filter = Filing.Filter(by: .category, sure: .init(least: 0.8), kind: "image", folder: "Inbox", words: "trip")
        let new = Filing.SavedView(name: "Trips", filter: filter)
        XCTAssertEqual(new.filter, filter)
        _ = try await nas.keepViews(views + [new])
        XCTAssertEqual(asked, ["GET /api/review/views", "PUT /api/review/views"])
        XCTAssertEqual(try sent(1), .list([
            .named(["name": .text("Unsure"), "by": .text("from"), "max": .number(0.7), "newer_thing": .named(["a_b": .number(1)])]),
            .named(["name": .text("All of it")]),
            .named(["name": .text("Trips"), "by": .text("category"), "min": .number(0.8), "max": .number(1), "kind": .text("image"),
                    "src": .text("Inbox"), "q": .text("trip")]),
        ]))
    }

    /// The NAS took it and the answer got lost, so it's saved once more.
    func testAViewThatWasSavedAlreadyIsntAddedAgain() throws {
        let filter = Filing.Filter(sure: .init(most: 0.7), folder: "Inbox")
        let new = Filing.SavedView(name: "Unsure", filter: filter)
        // As the NAS keeps it: without what isn't filtered by
        let kept = Filing.SavedView(["name": .text("Unsure"), "by": .text("to"), "min": .number(0), "max": .number(0.7), "src": .text("Inbox")])
        XCTAssertEqual(try Filing.SavedView.adding(new, to: [kept]), [kept])
        XCTAssertEqual(try Filing.SavedView.adding(new, to: []), [new])
        let other = Filing.SavedView(name: "Unsure", filter: .init())
        XCTAssertEqual(try Filing.SavedView.adding(new, to: [other]), [other, new], "another one of that name")
        XCTAssertThrowsError(try Filing.SavedView.adding(new, to: Array(repeating: other, count: 30)))
    }

    // ---------------------------------------------------------------- deciding on many

    /// The NAS counts apart from listing, so one can come in between. And it counts files in other
    /// people's own folders, which an account that isn't the owner's never sees listed.
    func testOnceAPageListsThemAllItGoesByItsList() {
        let rows = [waiting(1, "Finance"), waiting(2, to: "Taxes/b.pdf"), waiting(3, "Finance")]
        func review(_ total: Int, _ groups: KeyValuePairs<String, Int>, limit: Int = 50) -> ReviewScreen.Review {
            .init(rows: rows, groups: .init(total: total, groups: groups.map { .init(key: $0.key, n: $0.value, avgConf: 0.9, examples: []) }),
                  limit: limit, asOf: 0)
        }
        let usual = Filing.Filter(), some = Filing.Filter(words: "pdf"), category = Filing.Filter(by: .category)

        // Twelve wait, and three of them are this account's to see
        let few = review(12, ["Bills": 7, "People/ann": 4, "Taxes": 1])
        XCTAssertTrue(few.isWhole(in: nil, of: usual) && few.isWhole(in: nil, of: some) && few.isWhole(in: "Bills", of: usual))
        XCTAssertEqual(few.groups(of: usual).map(\.key), ["Bills", "Taxes"])
        XCTAssertEqual(few.groups(of: usual).map(\.n), [2, 1])
        XCTAssertEqual(review(12, ["Finance": 9, "(no category)": 3]).groups(of: category).map(\.n), [2, 1])

        // More than the page lists: there it's the NAS that knows
        let many = review(312, ["Bills": 300, "Taxes": 12])
        XCTAssertFalse(many.isWhole(in: nil, of: usual) || many.isWhole(in: nil, of: some) || many.isWhole(in: "Bills", of: usual))
        XCTAssertTrue(many.isWhole(in: "Taxes", of: usual), "on that group's own page")
        XCTAssertEqual(many.groups(of: usual).map(\.n), [300, 12])

        // As many as were asked for, and no more: there's nothing to show more of
        XCTAssertTrue(review(3, ["Bills": 2, "Taxes": 1], limit: 3).isWhole(in: nil, of: usual))
        XCTAssertFalse(review(4, ["Bills": 3, "Taxes": 1], limit: 3).isWhole(in: nil, of: usual))

        // The NAS didn't say how many
        XCTAssertTrue(ReviewScreen.Review(rows: rows, limit: 50, asOf: 0).isWhole(in: nil, of: usual))
        XCTAssertFalse(ReviewScreen.Review(rows: rows, limit: 3, asOf: 0).isWhole(in: nil, of: usual))
        // Nor when it stopped at the biggest 200 groups
        let most = ReviewScreen.Review(rows: rows, groups: .init(total: 900, groups: (0..<200).map { .init(key: "\($0)", n: 1, examples: []) }), limit: 3, asOf: 0)
        XCTAssertNil(most.counted(in: nil, of: some))
        XCTAssertFalse(most.isWhole(in: nil, of: some))
        XCTAssertNil(most.counted(in: "Bills", of: usual))
    }

    /// "ü" as one sign, and as a "u" with its dots after it: to Swift they're the same.
    func testFoldersThatLookAlikeAreTwoOnTheNAS() {
        let one = "Bills/M\u{FC}ller", other = "Bills/Mu\u{308}ller"
        XCTAssertEqual(one, other)
        let rows = [waiting(1, to: one + "/a.pdf"), waiting(2, to: other + "/b.pdf"), waiting(3, to: one + "/c.pdf")]
        XCTAssertEqual(ReviewScreen.asked(about: 2, to: one, in: rows), .these([1, 3]))
        XCTAssertEqual(ReviewScreen.asked(about: 1, to: other, in: rows), .these([2]))
        XCTAssertFalse(Filing.Underway.Many.folder(one).has(rows[1]))
        XCTAssertFalse(Filing.Underway.Many.lot(.init(filter: .init(words: "pdf"), group: one)).has(rows[1]))
        XCTAssertTrue(Filing.Underway.Many.lot(.init(filter: .init(words: "pdf"), group: other)).has(rows[1]))
        let review = ReviewScreen.Review(rows: rows, groups: .init(total: 3, groups: [.init(key: one, n: 2, examples: []), .init(key: other, n: 1, examples: [])]),
                                         limit: 50, asOf: 0)
        XCTAssertEqual(review.counted(in: other, of: .init()), 1)
        XCTAssertEqual(review.groups(of: .init()).map(\.n), [2, 1])
    }

    func testAQuestionIsAboutWhatThePageListsOrWhatItsKeptTo() {
        let rows = [waiting(1, "Finance"), waiting(2, to: "Taxes/b.pdf"), waiting(3, from: "Scans/c.pdf", "Finance")]
        func asked(_ n: Int, _ group: String?, _ filter: Filing.Filter) -> Filing.Underway.Many {
            ReviewScreen.asked(about: n, to: group, in: rows, of: filter)
        }
        let from = Filing.Filter(by: .from), category = Filing.Filter(by: .category), some = Filing.Filter(words: "pdf")
        XCTAssertEqual(asked(2, "Inbox", from), .these([1, 2]))
        XCTAssertEqual(asked(5, "Inbox", from), .lot(.init(filter: from, group: "Inbox")))
        XCTAssertEqual(asked(3, nil, some), .these([1, 2, 3]))
        XCTAssertEqual(asked(9, nil, some), .lot(.init(filter: some)))
        XCTAssertEqual(asked(9, "Bills", some), .lot(.init(filter: some, group: "Bills")))
        XCTAssertEqual(asked(2, "Finance", category), .these([1, 3]))
        XCTAssertEqual(asked(3, "Finance", category), .lot(.init(filter: category, group: "Finance")))
        XCTAssertEqual(asked(1, "(no category)", category), .these([2]))
    }

    /// A group's own page lists files that the page it was opened from has no room for. What was typed for one
    /// there counts when the group, or everything, is approved from here.
    func testAPlaceGivenOnAGroupsPageCountsOnTheMainOneToo() {
        let here = [waiting(1), waiting(2, to: "Taxes/b.pdf")], there = waiting(80, to: "Bills/z.pdf"), other = waiting(70, to: "Autos/y.pdf")
        let places: Filing.Places = [80: .init(row: there, to: "Taxes/2024/z.pdf"), 2: .init(row: here[1], to: "Bills/b.pdf"), 70: .init(row: other, to: "Autos/VW/y.pdf")]
        XCTAssertEqual(ReviewScreen.listed(here, and: places).map(\.id), [1, 2, 70, 80])
        XCTAssertEqual(ReviewScreen.listed(here, and: places).filter(Filing.Underway.Many.folder("Bills").has).map(\.id), [1, 80])
        XCTAssertEqual(ReviewScreen.listed(here, and: [:]), here)
        // A picture that was given a place isn't one of "all documents"
        var photo = waiting(90, to: "Photos/beach.jpg"), paper = waiting(91, to: "Bills/x.pdf")
        (photo.kind, paper.kind) = ("image", "pdf")
        let both: Filing.Places = [90: .init(row: photo, to: "Trips/beach.jpg"), 91: .init(row: paper, to: "Taxes/x.pdf")]
        XCTAssertEqual(ReviewScreen.listed([], and: both, of: .init(kind: "document")).map(\.id), [91])
        XCTAssertEqual(ReviewScreen.listed([], and: both, of: .init(kind: "image")).map(\.id), [90])
        XCTAssertEqual(ReviewScreen.listed([], and: both).map(\.id), [90, 91])
        for (kind, type) in [("email", "document"), ("design", "image"), ("video", "video"), ("audio", "other"), ("", "other")] {
            XCTAssertTrue(Filing.Filter(kind: type).takes(kind: kind), kind)
            XCTAssertFalse(Filing.Filter(kind: type == "video" ? "image" : "video").takes(kind: kind), kind)
        }
        XCTAssertTrue(Filing.Filter(kind: "other").takes(kind: nil))
    }

    /// One that somebody else decided while the page was open is no reason to ask for the rest by number.
    @MainActor
    func testAFileDecidedMeanwhileHoldsNothingUp() async throws {
        let nas = nas { what in
            what.hasSuffix("/2/approve") ? (400, #"{"detail": "suggestion not pending"}"#) : (200, #"{"done": [1], "failed": []}"#)
        }
        let came = try await Filing.decide(.everything, approve: true, sendingTo: [2: "Taxes/b.pdf"], on: nas)
        XCTAssertEqual(asked, ["POST /api/suggestions/2/approve", "POST /api/suggestions/bulk"])
        XCTAssertEqual(came.result.done, [1])
    }

    /// The NAS says which was the newest it counted, and gets it back: what has come in since then isn't
    /// decided with the rest, as nobody has seen it.
    func testManyAreDecidedAsTheyWereCounted() throws {
        let rows = [waiting(1, "Finance"), waiting(2, to: "Taxes/b.pdf"), waiting(3, from: "Scans/c.pdf", "Finance")]
        func asked(_ n: Int, _ group: String?, _ filter: Filing.Filter = .init()) -> Filing.Underway.Many {
            ReviewScreen.asked(about: n, to: group, in: rows, of: filter, upto: 812)
        }
        XCTAssertEqual(asked(3, nil), .these([1, 2, 3]), "all of them are on the page")
        XCTAssertEqual(asked(9, nil), .lot(.init(filter: .init(), upto: 812)))
        XCTAssertEqual(asked(9, "Bills"), .lot(.init(filter: .init(), group: "Bills", upto: 812)))
        XCTAssertEqual(Filing.Lot(filter: .init(), upto: 812).body, .o(["all": true, "upto": 812]))
        XCTAssertEqual(Filing.Lot(filter: .init(words: "tax"), group: "Bills", upto: 812).body, .o(["by": "to", "key": "Bills", "q": "tax", "upto": 812]))
        let many = asked(9, nil)
        XCTAssertTrue(many.has(waiting(812)))
        XCTAssertFalse(many.has(waiting(813)), "it came in later")

        // How many a filter leaves is known past the biggest 200 groups as well, once the NAS counts them all
        let said = try OneNASClient.decoder.decode(SuggestionGroups.self, from: Data(#"{"total": 12345, "matching": 900, "newest": 812, "groups": []}"#.utf8))
        XCTAssertEqual([said.matching, said.newest], [900, 812])
        var groups = SuggestionGroups(total: 12345, groups: (0..<200).map { .init(key: "\($0)", n: 1, examples: []) })
        let some = Filing.Filter(words: "pdf")
        XCTAssertNil(ReviewScreen.Review(rows: rows, groups: groups, limit: 3, asOf: 0).counted(in: nil, of: some))
        groups.matching = 900
        XCTAssertEqual(ReviewScreen.Review(rows: rows, groups: groups, limit: 3, asOf: 0).counted(in: nil, of: some), 900)
    }

    /// The NAS takes five thousand at a press, the surest first. The button and its question say so.
    func testMoreThanAPressTakes() {
        XCTAssertEqual(Filing.allOf(40), "all 40")
        XCTAssertEqual(Filing.allOf(5000), "all \(5000.formatted())")
        XCTAssertEqual(Filing.allOf(12345), "the \(5000.formatted()) surest of \(12345.formatted())")
        XCTAssertEqual(Filing.question(approve: true, 12345, all: true),
                       "Move the \(5000.formatted()) surest of \(12345.formatted()) files to their suggested locations? You can undo each move in History.")
        XCTAssertEqual(Filing.question(approve: false, 12345, in: "Bills"),
                       "Reject the suggestions for the \(5000.formatted()) surest of \(12345.formatted()) files in “Bills”?")
    }

    func testOnlyWhatALotCanHaveWaits() {
        let many = Filing.Underway.Many.lot(.init(filter: .init(by: .from, sure: .init(least: 0.9), words: "tax"), group: "Inbox"))
        XCTAssertTrue(many.has(waiting(1, from: "Inbox/Tax 2025.pdf")))
        XCTAssertTrue(many.has(waiting(1, from: "Inbox/Tax 2025.pdf", sure: 0.8999999762)), "how the NAS keeps 0.9")
        XCTAssertFalse(many.has(waiting(1, from: "Inbox/Tax 2025.pdf", sure: 0.8)))
        XCTAssertFalse(many.has(waiting(1, from: "Inbox/Old/Tax 2025.pdf")), "another group")
        XCTAssertFalse(many.has(waiting(1, from: "Inbox/Bill.pdf")))
        XCTAssertTrue(Filing.Underway.Many.lot(.init(filter: .init(by: .category), group: "Finance")).has(waiting(1, "Finance")))
        XCTAssertFalse(Filing.Underway.Many.lot(.init(filter: .init(by: .category), group: "Finance")).has(waiting(1)))
        XCTAssertFalse(Filing.Underway.Many.decided.has(waiting(1)), "taking decisions back is about nothing that waits")
    }

    /// Up to 0.23.17 the NAS counts the files in other people's own folders too, and its list leaves them out: Home
    /// said that files wait which Review then didn't have.
    func testHomeCountsWhatThisAccountIsShown() async throws {
        func row(_ id: Int, _ to: String) -> String {
            #"{"id": \#(id), "item_id": \#(id), "from_path": "Inbox/\#(id).pdf", "to_path": "\#(to)/\#(id).pdf", "confidence": 0.9, "status": "pending"}"#
        }
        let groups = #""groups": ["# + [("Clinic", 3), ("Bills", 2), ("Autos", 2)].map { #"{"key": "\#($0)", "n": \#($1), "avg_conf": 0.9, "examples": []}"# }
            .joined(separator: ", ") + "]"
        func counted(_ total: Int, _ rows: [String], on version: String = "0.23.17", owner: Bool = false) async throws -> SuggestionGroups {
            let list = "[\(rows.joined(separator: ", "))]"
            let config: ServerConfig = try OneNASClient.decode(Data(#"{"version": "\#(version)", "me": {"name": "Ben", "role": "\#(owner ? "owner" : "editor")", "owner": \#(owner)}, "immich": false, "inbox": "", "categories": [], "thumb_exts": []}"#.utf8))
            return try await HomeView.waiting(from: nas { $0.contains("/groups") ? (200, #"{"total": \#(total), \#(groups)}"#) : (200, list) }, config)
        }
        let mine = try await counted(7, [row(1, "Bills"), row(2, "Autos"), row(3, "Autos")])
        XCTAssertEqual(mine.total, 3)
        XCTAssertEqual(mine.groups.map(\.key), ["Autos", "Bills"])
        XCTAssertEqual(mine.groups.map(\.n), [2, 1])
        let none = try await counted(7, [])
        XCTAssertEqual(none.total, 0)
        // The NAS cuts the list to its length and then leaves theirs out: with more waiting than that it's its count
        let many = try await counted(900, (1...160).map { row($0, "Bills") })
        XCTAssertEqual(many.total, 900)
        XCTAssertEqual(many.groups.count, 3)
        // A newer one counts what this account is shown, and the owner is shown all: the list isn't asked for
        let newer = try await counted(7, [], on: "0.23.18"), all = try await counted(7, [], owner: true)
        XCTAssertEqual([newer.total, all.total], [7, 7])
        XCTAssertEqual(asked.count, 1)
    }

    /// On such a NAS "all of them" moved files out of somebody else's own folder. What's listed is asked for one
    /// by one there.
    @MainActor
    func testAllMeansWhatThisAccountIsShown() async throws {
        let nas = nas { what in
            what.hasPrefix("GET") ? (200, #"[{"id": 4, "item_id": 4, "from_path": "Inbox/a.pdf", "to_path": "Bills/a.pdf", "confidence": 0.9, "status": "pending"}]"#)
                : (200, #"{"done": [4], "failed": []}"#)
        }
        let came = try await Filing.decide(.everything, approve: true, sendingTo: [:], byNumber: true, on: nas)
        XCTAssertEqual(came.result.done, [4])
        XCTAssertEqual(asked.count, 2)
        XCTAssertEqual(try sent(1), .named(["action": .text("approve"), "ids": .list([.number(4)])]))
        _ = try await Filing.decide(.these([1, 2]), approve: true, sendingTo: [:], byNumber: true, on: nas)
        XCTAssertEqual(asked.count, 3, "those are numbers already")
    }

    func testQuestionsSayHowManyAndWhich() {
        XCTAssertEqual(Filing.question(approve: true, 1), "Move 1 file to its suggested location? You can undo the move in History.")
        XCTAssertEqual(Filing.question(approve: true, 40, all: true), "Move all 40 files to their suggested locations? You can undo each move in History.")
        XCTAssertEqual(Filing.question(approve: true, 12, in: "Bills", filtered: true),
                       "Move 12 files in “Bills” (matching your filters) to their suggested locations? You can undo each move in History.")
        XCTAssertEqual(Filing.question(approve: true, 900, all: true, orMore: true, filtered: true),
                       "Move all files (matching your filters) to their suggested locations? You can undo each move in History.", "the NAS stopped counting")
        XCTAssertEqual(Filing.question(approve: false, 12, in: "Bills"), "Reject the suggestions for 12 files in “Bills”?")
        XCTAssertEqual(Filing.question(approve: false, 1), "Reject the suggestion for 1 file?")
    }

    /// The NAS sends what it's asked for together where it suggested. So what was given another place
    /// here goes there first, each by itself, and isn't among the rest.
    @MainActor
    func testFilesWithAPlaceOfTheirOwnGoThereFirst() async throws {
        let nas = nas { what in
            switch what {
            case "POST /api/suggestions/2/approve": (200, #"{"to_path": "Bills/b.pdf"}"#)
            case "POST /api/suggestions/3/approve": (409, #"{"detail": "source no longer exists: c.pdf"}"#)
            case "POST /api/suggestions/bulk": (200, #"{"done": [1, 4], "failed": []}"#)
            default: (404, "")
            }
        }
        let came = try await Filing.decide(.these([1, 2, 3, 4]), approve: true, sendingTo: [3: "Taxes/c.pdf", 2: "Bills/b.pdf"], on: nas)
        XCTAssertEqual(asked, ["POST /api/suggestions/2/approve", "POST /api/suggestions/3/approve", "POST /api/suggestions/bulk"])
        XCTAssertEqual(try sent(0), .named(["to_path": .text("Bills/b.pdf")]))
        XCTAssertEqual(try sent(2), .named(["action": .text("approve"), "ids": .list([.number(1), .number(4)])]))
        XCTAssertEqual(came.result.done, [2, 1, 4])
        XCTAssertEqual(came.result.failed.map(\.error), ["source no longer exists: c.pdf"])
        XCTAssertNil(came.stopped)

        // Rejected, they go nowhere
        _ = try await Filing.decide(.these([1, 2]), approve: false, sendingTo: [2: "Bills/b.pdf"], on: nas)
        XCTAssertEqual(asked.count, 4)
        XCTAssertEqual(try sent(3), .named(["action": .text("reject"), "ids": .list([.number(1), .number(2)])]))
    }

    /// It still waits when the NAS wouldn't put it where it was to go. Asked for all of them after that,
    /// the NAS would send it where it was suggested, and it would be counted twice.
    @MainActor
    func testAFileThatCantGoToItsOwnPlaceIsntSentToTheSuggestedOne() async throws {
        let list = [(1, "Bills"), (2, "Bills"), (3, "Bills/Water"), (4, "Bills")].map { id, folder in
            #"{"id": \#(id), "item_id": \#(id), "from_path": "Inbox/\#(id).pdf", "to_path": "\#(folder)/\#(id).pdf", "confidence": 0.9, "status": "pending"}"#
        }.joined(separator: ",")
        let nas = nas { what in
            switch what {
            case "POST /api/suggestions/2/approve": (409, #"{"detail": "that's part of an app library"}"#)
            case "GET /api/suggestions": (200, "[\(list)]")
            case "POST /api/suggestions/bulk": (200, #"{"done": [1], "failed": []}"#)
            default: (404, "")
            }
        }
        let some = Filing.Lot(filter: .init(words: "pdf"), group: "Bills")
        let all: [(Filing.Underway.Many, query: [String], ids: [Double])] = [
            (.everything, ["limit=1000"], [1, 3, 4]),
            (.folder("Bills"), ["by=to", "key=Bills", "limit=1000"], [1, 4]),
            (.lot(some), ["by=to", "key=Bills", "limit=1000", "q=pdf"], [1, 4]),
        ]
        for (which, query, ids) in all {
            Told.asked.value = []
            let came = try await Filing.decide(which, approve: true, sendingTo: [2: "Lightroom/2.pdf"], on: nas)
            XCTAssertEqual(asked, ["POST /api/suggestions/2/approve", "GET /api/suggestions", "POST /api/suggestions/bulk"])
            XCTAssertEqual(Told.asked.value[1].query, query)
            XCTAssertEqual(try sent(2), .named(["action": .text("approve"), "ids": .list(ids.map(PrefValue.number))]))
            XCTAssertEqual(came.result.failed.map(\.id), [2])
        }
    }

    /// The NAS finds the name taken, by the file itself, and would call it "a (2).pdf".
    @MainActor
    func testAFileIsntSentWhereItIsAlready() async throws {
        let nas = nas { $0 == "POST /api/suggestions/2/approve" ? (200, "{}") : (404, "") }
        let came = try await Filing.decide(.these([1, 2]), approve: true, sendingTo: [1: "Taxes/a.pdf", 2: "Taxes/b.pdf"],
                                           from: [1: "Taxes/a.pdf", 2: "Inbox/b.pdf"], on: nas)
        XCTAssertEqual(asked, ["POST /api/suggestions/2/approve"])
        XCTAssertEqual(came.result.done, [2])
        XCTAssertEqual(ReviewScreen.trouble(came.result, approve: true), "Moved 1. 1 couldn't be moved: It's in this folder already")
    }

    /// Decided on the web since the list was read, or by a first go whose answer got lost.
    func testOneThatWasDecidedAlreadyIsToldInPlainWords() async throws {
        let nas = nas { $0.contains("/1/") ? (409, #"{"detail": "suggestion not pending"}"#) : (409, #"{"detail": "no room"}"#) }
        for (id, words) in [(1, "That one was decided already."), (2, "no room")] {
            do {
                try await nas.approveOne(id, to: "Bills/a.pdf")
                XCTFail("It wasn't approved")
            } catch {
                XCTAssertEqual(error.localizedDescription, words)
            }
        }
    }

    /// A NAS that's gone isn't asked a thousand times over, and what it did until then is known.
    @MainActor
    func testItEndsWhenTheNASIsGone() async throws {
        let nas = nas { $0 == "POST /api/suggestions/1/approve" ? (200, "{}") : (0, "") }
        let came = try await Filing.decide(.everything, approve: true, sendingTo: [1: "a.pdf", 2: "b.pdf", 3: "c.pdf"], on: nas)
        XCTAssertEqual(came.result.done, [1])
        XCTAssertTrue(came.result.failed.isEmpty)
        XCTAssertNotNil(came.stopped)
        XCTAssertFalse(asked.contains("POST /api/suggestions/3/approve"))
        XCTAssertFalse(asked.contains("POST /api/suggestions/bulk"))
    }

    func testWhatWentWrongIsSaidWithWhatWentWell() {
        func result(done: [Int], _ why: [String]) -> BulkResult { .init(done: done, failed: why.map { .init(id: 9, error: $0) }) }
        XCTAssertEqual(ReviewScreen.trouble(result(done: [1, 2], ["no room"]), approve: true), "Moved 2. 1 couldn't be moved: no room")
        XCTAssertEqual(ReviewScreen.trouble(result(done: [], ["no room", "a.pdf is gone", "no room"]), approve: true),
                       "3 couldn't be moved:\nno room\na.pdf is gone")
        XCTAssertEqual(ReviewScreen.trouble(result(done: [1], []), approve: false, stopped: "The NAS didn't answer."), "Rejected 1. The NAS didn't answer.")
        XCTAssertEqual(Filing.reasons((1...8).map { "\($0)" }), "\n1\n2\n3\n4\n5\nand 3 more")
    }

    // ---------------------------------------------------------------- another place, and a rule

    func testAPlaceTypedOnACardStaysAFilesPlace() {
        func path(_ typed: String, _ suggested: String = "Bills/Acme/invoice 12.pdf") -> String { Filing.path(typed, insteadOf: suggested) }
        XCTAssertEqual(path("  "), "Bills/Acme/invoice 12.pdf", "emptied, the suggestion holds")
        XCTAssertEqual(path("Taxes/acme.pdf"), "Taxes/acme.pdf")
        XCTAssertEqual(path("acme.pdf"), "acme.pdf", "the top folder")
        // A folder: the file keeps its name in it
        XCTAssertEqual(path("Taxes/2025/"), "Taxes/2025/invoice 12.pdf")
        XCTAssertEqual(path("Bills"), "Bills/invoice 12.pdf")
        XCTAssertEqual(path("Bills/Acme"), "Bills/Acme/invoice 12.pdf")
        // The ending that says what's in it
        XCTAssertEqual(path("Taxes/acme"), "Taxes/acme.pdf")
        XCTAssertEqual(path("Taxes/Acme v1.2"), "Taxes/Acme v1.2.pdf")
        XCTAssertEqual(path("Taxes/acme.PDF"), "Taxes/acme.PDF")
        XCTAssertEqual(path("Taxes/acme.docx"), "Taxes/acme.docx")
        XCTAssertEqual(path("Docs/READ ME", "Docs/README"), "Docs/READ ME")
        // What the NAS wouldn't take
        XCTAssertEqual(path("/Taxes// ../acme.pdf "), "Taxes/acme.pdf")
    }

    func testAnOfferStandsWhereTheCardStood() {
        let offer = Filing.RuleOffer(describe: "files from Acme Energy", folder: "Bills", waiting: 3)
        let rows = [waiting(1), waiting(2), waiting(3)]
        func ids(_ offers: [Filing.Offered]) -> [String] {
            Filing.entries(rows, offers: offers).map { if case .offer = $0 { "offer \($0.id)" } else { "\($0.id)" } }
        }
        XCTAssertEqual(ids([]), ["1", "2", "3"])
        XCTAssertEqual(ids([.init(id: 2, offer: offer, place: 1)]), ["1", "offer 2", "3"])
        // The file of this one has gone where it was sent, and it's off the NAS's list
        XCTAssertEqual(ids([.init(id: 9, offer: offer, moved: true, place: 1)]), ["1", "offer 9", "2", "3"])
        XCTAssertEqual(ids([.init(id: 9, offer: offer, moved: true, place: 40)]), ["1", "2", "3", "offer 9"])
        // Before the list has been read again it still has the file
        XCTAssertEqual(ids([.init(id: 3, offer: offer, moved: true, place: 2)]), ["1", "2", "offer 3"])
        XCTAssertEqual(ids([.init(id: 9, offer: offer, place: 1)]), ["1", "2", "3"], "decided some other way")
    }

    func testARuleIsOfferedInTheWebsWords() {
        let offer = Filing.RuleOffer(describe: "files from Acme Energy", folder: "Bills", waiting: 3)
        XCTAssertEqual(Filing.question(offer, moved: true).map(\.text).joined(), "Moved. Always file files from Acme Energy in Bills?")
        XCTAssertEqual(Filing.question(offer, moved: false).map(\.text).joined(), "Always file files from Acme Energy in Bills?")
        XCTAssertEqual(Filing.consequence(offer), "3 more waiting in Review would go there too. You can change or delete it in Rules.")
        XCTAssertEqual(Filing.made(.init(id: 1, name: "Acme Energy", retargeted: 0)), "Rule made: Acme Energy.")
        XCTAssertEqual(Filing.made(.init(id: 1, name: "Acme Energy", retargeted: 1)), "Rule made: Acme Energy. 1 waiting now goes there too.")
    }

    // ---------------------------------------------------------------- History

    func testTakingDecisionsBackIsAskedAboutAndSaidInTheWebsWords() {
        XCTAssertEqual(Filing.undoQuestion(decisions: 12, moves: 3),
                       "Undo 12 decisions? 3 files will move back where they were, and everything goes back in Review.")
        XCTAssertEqual(Filing.undoQuestion(decisions: 1, moves: 0), "Put 1 decision back in Review?")
        XCTAssertEqual(Filing.undoQuestion(decisions: 240, moves: nil),
                       "Undo 240 decisions? Approved files move back where they were, and everything goes back in Review.")
        // One press takes the newest 5,000 and no more: "Undo all 7,412" left 2,412 as they were
        let most = 5000.formatted(), all = 7412.formatted()
        XCTAssertEqual(Filing.undoQuestion(decisions: 7412, moves: nil),
                       "Undo the newest \(most) of \(all) decisions? Approved files move back where they were, and those \(most) go back in Review.")
        XCTAssertEqual(Filing.undoQuestion(decisions: 7412, moves: 0), "Put the newest \(most) of \(all) decisions back in Review?")
        XCTAssertEqual([12, 5000, 7412].map(Filing.undoesAll), ["Undo all 12", "Undo all \(most)", "Undo newest \(most)"])
        XCTAssertEqual(Filing.reopened(.init(done: 12, movedBack: 3, skipped: 1, why: [.init(id: 4, reason: "it has a newer suggestion")])),
                       "12 back in Review, 3 moved back. 1 skipped (it has a newer suggestion).")
        XCTAssertEqual(Filing.reopened(.init(done: 2, movedBack: 0, skipped: 0, why: [])), "2 back in Review.")
    }

    func testMovesAreFoundByTheWordsThePageSays() {
        func move(_ id: Int, _ from: String, _ to: String) -> Filing.Move { .init(id: id, fromPath: from, toPath: to, movedAt: .now) }
        let one = Filing.Moved(move: move(1, "Inbox/scan.pdf", "Bills/Électricité 2025.pdf"))
        XCTAssertTrue(Filing.has("", in: one))
        XCTAssertTrue(Filing.has("inbox", in: one))
        XCTAssertTrue(Filing.has("electricite", in: one))
        XCTAssertFalse(Filing.has("photos", in: one))
        let deleted = Filing.Moved(move: move(2, "Docs/a.pdf", "_to_delete/Docs/a.pdf"))
        XCTAssertTrue(Filing.has("trash", in: deleted))
        XCTAssertFalse(Filing.has("_to_delete", in: deleted))
        // A bulk rename is one row, found by any of its files
        let all = [move(3, "Trip/IMG_1.jpg", "Trip/Rome 1.jpg"), move(4, "Trip/IMG_2.jpg", "Trip/Rome 2.jpg")]
        let batch = Filing.Moved(move: all[0], all: all)
        XCTAssertTrue(Filing.has("rome 2", in: batch))

        XCTAssertEqual(Filing.undoQuestion([one]), "Undo 1 move?")
        XCTAssertEqual(Filing.undoQuestion([one, batch]), "Undo 3 moves?")
        XCTAssertEqual(Filing.undoQuestion([one, .init(move: all[0], all: all, isCut: true)]), "Undo 3 moves or more?")
        XCTAssertEqual(Filing.undone(3, skipped: []), "3 undone")
        XCTAssertEqual(Filing.undone(1, skipped: ["the file isn't there any more", "no room"]), "1 undone, 2 skipped (the file isn't there any more)")
    }

    // ---------------------------------------------------------------- several at once

    func testOnlyWhatsOnThePageStaysTicked() {
        var picks = Upkeep.Picks<Int>()
        picks.start()
        picks.tap(1)
        picks.tap(2)
        picks.tap(1)
        XCTAssertEqual(picks.ids, [2])
        picks.tapAll([1, 2, 3])
        XCTAssertTrue(picks.hasAll([1, 2, 3]))
        picks.keep([2, 3, 4])
        XCTAssertEqual(picks.ids, [2, 3])
        picks.tapAll([2, 3])
        XCTAssertTrue(picks.isOn && picks.isEmpty, "all of them again is none")
        XCTAssertFalse(picks.hasAll([]), "an empty page has nothing to deselect")
        picks.tap(3)
        picks.stop()
        XCTAssertFalse(picks.isOn || picks.has(3))
    }

    @MainActor
    func testAPageThatClosesLeavesWordOnce() {
        let underway = Filing.Underway(Session())
        XCTAssertNil(underway.takeNews())
        underway.tell(Said("Moved 12"))
        XCTAssertEqual(underway.takeNews()?.words, "Moved 12")
        XCTAssertNil(underway.takeNews())
    }

    /// An older NAS stops at the first thing that isn't in the Trash any more, with those before
    /// it put back and nothing said of them. So it's asked only for what's there.
    func testOnlyWhatsStillInTheTrashIsPutBack() async throws {
        let nas = nas { what in
            switch what {
            case "GET /api/trash":
                let items = ["a", "c"].map { #"{"path": "_to_delete/\#($0).pdf", "from": "Docs/\#($0).pdf", "folder": false, "bytes": 1}"# }
                return (200, #"{"items": [\#(items.joined(separator: ","))], "bytes": 2, "days": 30}"#)
            case "POST /api/trash/restore": return (200, #"{"restored": 2, "paths": ["Docs/a.pdf", "Docs/c (2).pdf"]}"#)
            default: return (404, "")
            }
        }
        let back = try await nas.putBack(["_to_delete/a.pdf", "_to_delete/b.pdf", "_to_delete/c.pdf"])
        XCTAssertEqual(back, .init(done: 2, gone: 1))
        XCTAssertEqual(asked, ["GET /api/trash", "POST /api/trash/restore"])
        XCTAssertEqual(try sent(1), .named(["paths": .list([.text("_to_delete/a.pdf"), .text("_to_delete/c.pdf")])]))
        do {
            _ = try await nas.putBack(["_to_delete/b.pdf"])
            XCTFail("There was nothing to put back")
        } catch {
            XCTAssertEqual(error.localizedDescription, "It's not in the Trash any more.")
        }
        XCTAssertEqual(asked.count, 3, "it isn't asked for nothing")
    }

    /// Only one of the two is in the Trash, and it isn't the one that was asked for.
    func testThingsThatLookAlikeInTheTrashAreTwo() async throws {
        let one = "_to_delete/M\u{FC}ller.pdf", other = "_to_delete/Mu\u{308}ller.pdf"
        var picks = Upkeep.Picks<[UInt8]>()
        picks.tap(one.onDisk)
        XCTAssertFalse(picks.has(other.onDisk), "ticked with it, it would be deleted for good with it")

        let nas = nas { what in
            what == "GET /api/trash" ? (200, #"{"items": [{"path": "\#(other)", "from": "Docs/a.pdf", "folder": false, "bytes": 1}], "bytes": 1, "days": 30}"#)
                : (404, #"{"detail": "It's not in the Trash any more"}"#)
        }
        do {
            _ = try await nas.putBack([one])
            XCTFail("It isn't there")
        } catch {
            XCTAssertEqual(error.localizedDescription, "It's not in the Trash any more.")
        }
        XCTAssertEqual(asked, ["GET /api/trash"])
    }

    private func trash(_ n: Int) -> TrashList {
        TrashList(items: (0..<n).map { TrashEntry(path: "_to_delete/\($0).pdf", from: "\($0).pdf", folder: false, bytes: 1) }, bytes: Int64(n), days: 30)
    }

    func testAVeryFullTrashMayHoldMore() {
        XCTAssertEqual([1, 2, 4999, 5000, 5012].map { TrashView.items(trash($0)) }, ["item", "items", "items", "items or more", "items or more"])
    }

    /// Something may have come in since the list was read. Nobody has seen it there, and it would be gone for good.
    func testEmptyingTheTrashIsAboutWhatsListed() async throws {
        let nas = nas { _ in (200, #"{"deleted": 2, "bytes": 2}"#) }
        _ = try await nas.empty(trash(2))
        XCTAssertEqual(try sent(0), .named(["paths": .list([.text("_to_delete/0.pdf"), .text("_to_delete/1.pdf")])]))
        _ = try await nas.empty(trash(5000))
        XCTAssertEqual(try sent(1), .named(["all": .flag(true)]), "there may be more than the NAS listed")
    }

    /// The NAS's own undo looks for a file. Of a folder that's in the Trash it says that it no longer exists.
    func testAFolderThatWentToTheTrashComesBackFromHistory() async throws {
        let nas = nas { what in what == "POST /api/trash/restore" ? (200, #"{"restored": 1, "paths": ["Docs/Tax (2)"]}"#) : (200, "{}") }
        let said = try await Filing.undo(.init(id: 1, fromPath: "Docs/Tax", toPath: "_to_delete/Docs/Tax", movedAt: .now), on: nas)
        XCTAssertEqual(said, "Put back in Docs/Tax (2)", "its name was taken meanwhile")
        XCTAssertEqual(try sent(0), .named(["paths": .list([.text("_to_delete/Docs/Tax")])]))
        // A file that went there, and something that came back
        _ = try await Filing.undo(.init(id: 2, itemId: 7, fromPath: "a.pdf", toPath: "_to_delete/a.pdf", movedAt: .now), on: nas)
        _ = try await Filing.undo(.init(id: 3, fromPath: "_to_delete/a.pdf", toPath: "a.pdf", movedAt: .now), on: nas)
        XCTAssertEqual(asked, ["POST /api/trash/restore", "POST /api/moves/2/undo", "POST /api/moves/3/undo"])
    }

    /// The NAS leaves out what's over the most it takes without a word.
    func testMoreThanTheNASTakesGoesInLots() async throws {
        XCTAssertEqual(OneNASClient.lots(of: [1, 2, 3, 4, 5], most: 2), [[1, 2], [3, 4], [5]])
        XCTAssertEqual(OneNASClient.lots(of: [Int](), most: 2), [])
        let nas = nas { _ in (200, #"{"deleted": 5000, "bytes": 10}"#) }
        let gone = try await nas.deleteTrash((1...7000).map { "_to_delete/\($0).pdf" })
        XCTAssertEqual(asked.count, 2)
        XCTAssertEqual(gone, .init(deleted: 10000, bytes: 20))
    }

    @MainActor
    func testTheRestOfTheTrashDoesntWaitForAFew() async {
        let underway = Tidy.Underway()
        await underway.during("Putting 2 items back…", with: ["_to_delete/a", "_to_delete/b"], by: UUID(), on: nil) {
            XCTAssertNotNil(underway.work(with: "_to_delete/a", on: nil))
            XCTAssertNotNil(underway.work(with: "_to_delete/b", on: nil))
            XCTAssertNil(underway.work(with: "_to_delete/c", on: nil))
            XCTAssertTrue(underway.works(on: nil).isEmpty)
            XCTAssertFalse(underway.isIdle(on: nil), "but it can't be emptied now")
            return nil
        }
        XCTAssertTrue(underway.isIdle(on: nil))
    }
}
