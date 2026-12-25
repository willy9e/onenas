import XCTest
@testable import OneNAS

/// What a search asks the NAS for: its words and filters, this account's options where nothing was
/// picked, what's kept of it under a name, and the pages its words lead to. No server needed.
final class SearchMoreTests: XCTestCase {
    /// The options as they come.
    private let usual = SearchWays(sort: .relevance, limit: 50, exact: false)
    private let german = Locale(identifier: "de_DE"), english = Locale(identifier: "en_US")

    // ---------------------------------------------------------------- the account's options

    func testASearchGoesByTheAccountsOptions() {
        let roof = FullSearch(SearchQuery(text: "roof"))
        XCTAssertEqual(roof.params(by: usual), ["q": "roof", "sort": "relevance", "limit": "50", "mode": "hybrid"])

        let strict = SearchWays(sort: .newest, limit: 100, exact: true, withoutKinds: ["image", "video"], withoutCategories: ["Mail"])
        XCTAssertEqual(roof.params(by: strict, offset: 100),
                       ["q": "roof", "sort": "newest", "limit": "100", "offset": "100", "mode": "keyword", "exact": "1",
                        "not_kind": "image,video", "not_category": "Mail"])
        // The numbers beside the filters are of the same files
        XCTAssertEqual(roof.facetParams(by: strict), ["q": "roof", "exact": "1", "not_kind": "image,video", "not_category": "Mail"])

        // What's picked on the page comes before the options, and a kind that's filtered for isn't kept out
        var picked = roof
        picked.mode = .hybrid
        picked.sort = .relevance
        picked.kind = "image"
        picked.category = "Mail"
        XCTAssertEqual(picked.params(by: strict),
                       ["q": "roof", "kind": "image", "category": "Mail", "sort": "relevance", "limit": "100", "mode": "hybrid"])

        // Without words there's no way to look for them
        XCTAssertEqual(FullSearch(SearchQuery(kind: "pdf")).params(by: strict),
                       ["kind": "pdf", "sort": "newest", "limit": "100", "not_category": "Mail"])
    }

    func testAListStartsInTheOrderTheAccountChose() {
        let byName = SearchWays(sort: .name, limit: 50, exact: false)
        let home = FullSearch(SearchQuery(category: "Home", sort: .newest))
        XCTAssertEqual(home.sorted(by: byName), .name)
        XCTAssertEqual(home.sorted(by: usual), .newest)             // there are no words to match best
        // The files that came last are that whatever the option is, and so are the largest videos
        XCTAssertEqual(FullSearch(SearchQuery(sort: .newest)).sorted(by: byName), .newest)
        XCTAssertEqual(FullSearch(SearchQuery(kind: "video", sort: .largest)).sorted(by: byName), .largest)

        // Other words stay among the same files, in the account's own order, and are put right again
        var sorted = home
        sorted.sort = .oldest
        sorted.exact = true
        sorted.mode = .keyword
        let next = sorted.looking(for: "roof")
        XCTAssertEqual(next.sorted(by: usual), .relevance)
        XCTAssertEqual([next.text, next.category], ["roof", "Home"])
        XCTAssertFalse(next.exact)
        XCTAssertEqual(next.mode, .keyword)
        XCTAssertTrue(next.asTyped.exact)
    }

    // ---------------------------------------------------------------- the filters

    func testAskingForAYearASizeAndAnEnding() {
        var search = FullSearch(SearchQuery(text: "roof", person: 3, personName: "Mira"))
        search.year = 2024
        search.ext = "pdf"
        search.least = "0.5"
        search.most = "20"
        let bounds = ["date_from": "2024-01-01", "date_to": "2024-12-31", "ext": "pdf", "size_min": "0.5", "size_max": "20"]
        // Not every NAS minds who's in a photo when it counts
        XCTAssertEqual(search.facetParams(by: usual), bounds.merging(["q": "roof"]) { $1 })
        XCTAssertEqual(search.params(by: usual),
                       bounds.merging(["q": "roof", "person": "3", "sort": "relevance", "limit": "50", "mode": "hybrid"]) { $1 })

        XCTAssertEqual(search.year, 2024)
        search.to = "2024-06-30"
        XCTAssertNil(search.year)
        search.year = nil
        XCTAssertEqual([search.from, search.to], ["", ""])
    }

    func testATagOrASenderWithACommaOfItsOwnStaysInOnePiece() {
        for (line, names) in [("Acme, Inc.,Roofers", ["Acme, Inc.", "Roofers"]), ("bill,water", ["bill", "water"]), ("", []),
                              // Cut to fit when the NAS kept it, right after the comma or the space
                              ("A very long name,", ["A very long name,"]), ("A very long name, ", ["A very long name, "]),
                              ("a,,b", ["a,", "b"]), (",, ,", [])] {
            XCTAssertEqual(SearchQuery.names(in: line), names, line)
        }
        var search = FullSearch(SearchQuery(tag: "bank, joint,2026"))
        XCTAssertEqual(SearchFilter.tag.values(in: search.base), ["bank, joint", "2026"])
        Narrowing.value(.tag, "2026").takeOff(&search)
        XCTAssertEqual(search.tag, "bank, joint")
        // Kinds and categories are parted at every comma, as on the NAS
        XCTAssertEqual(SearchFilter.category.values(in: SearchQuery(category: "Bills, Home")), ["Bills", "Home"])
    }

    func testEachFilterInForceIsAChipOfItsOwn() {
        var search = FullSearch(SearchQuery(text: "roof", kind: "pdf,image", tag: "bill,water", correspondent: "Acme, Inc.,Roofers", folder: "Home/Bills"))
        search.year = 2024
        search.least = "5"
        search.ext = ".pdf"
        search.exact = true
        let all = Narrowing.all(in: search)
        XCTAssertEqual(all.map { $0.words(in: search) },
                       ["PDFs", "Images", "From Acme, Inc.", "From Roofers", "#bill", "#water", "In Home/Bills", ".pdf", "2024", "≥ 5 MB", "Exact words"])
        XCTAssertEqual(Narrowing.value(.tag, "bill").spoken(in: search), "Tag bill")

        Narrowing.value(.correspondent, "Acme, Inc.").takeOff(&search)
        XCTAssertEqual(search.correspondent, "Roofers")
        Narrowing.year(2024).takeOff(&search)
        XCTAssertEqual([search.from, search.to], ["", ""])
        for one in Narrowing.all(in: search) { one.takeOff(&search) }
        XCTAssertEqual(search, FullSearch(SearchQuery(text: "roof")))

        // "Clear all" leaves the words
        search.year = 2023
        search.sort = .name
        XCTAssertEqual(Narrowing.cleared(search), FullSearch(SearchQuery(text: "roof")))
        // One date by itself is no year
        search.to = ""
        XCTAssertEqual(Narrowing.all(in: search), [.from])
    }

    func testSeveralKindsAtOnce() {
        var query = SearchQuery()
        SearchFilter.kind.toggle("pdf", in: &query)
        SearchFilter.kind.toggle("image", in: &query)
        XCTAssertEqual(query.kind, "pdf,image")
        SearchFilter.kind.toggle("pdf", in: &query)
        XCTAssertEqual(query.kind, "image")
        SearchFilter.kind.toggle("image", in: &query)
        XCTAssertEqual(query, SearchQuery())
    }

    /// The NAS gives up on a size or a day it can't read, so what's typed is read here first.
    func testReadsWhatIsTypedInTheFilters() {
        XCTAssertEqual(Narrowing.size(typed: "0,5", locale: german), "0.5")
        XCTAssertEqual(Narrowing.size(typed: " 1.5 ", locale: english), "1.5")
        XCTAssertEqual(Narrowing.size(typed: "", locale: english), "")
        XCTAssertNil(Narrowing.size(typed: "big", locale: english))
        XCTAssertNil(Narrowing.size(typed: "-3", locale: english))
        XCTAssertEqual(Narrowing.size("0.5", locale: german), "0,5")
        XCTAssertEqual(Narrowing.size("2048", locale: english), "2048")

        XCTAssertNil(SearchFiltersSheet.trouble("", "20", locale: english))
        XCTAssertNil(SearchFiltersSheet.trouble("5", "20", locale: english))
        XCTAssertEqual(SearchFiltersSheet.trouble("20", "5", locale: english), "No file is over 20 MB and under 5 MB.")
        XCTAssertEqual(SearchFiltersSheet.trouble("big", "", locale: german), "Type a number of megabytes, like 5 or 0,5.")

        XCTAssertEqual(["pdf", ".PDF", "*.pdf", "tar.gz", "", "."].map(Narrowing.ending(typed:)), ["pdf", "pdf", "pdf", "gz", "", ""])
        XCTAssertNil(Narrowing.ending(typed: "pdf, docx"))
    }

    func testOffersTheFoldersThatHaveWhatIsTyped() {
        let folders = ["Bills", "Bills/2024", "Documents", "Documents/Bills", "Home"]
        XCTAssertEqual(SearchFiltersSheet.offered("bil", among: folders), ["Bills", "Bills/2024", "Documents/Bills"])
        XCTAssertEqual(SearchFiltersSheet.offered("Bills", among: folders, most: 1), ["Bills/2024"])
        XCTAssertEqual(SearchFiltersSheet.offered("", among: folders), [])
        // The NAS minds capitals, and people don't
        XCTAssertEqual(Narrowing.folder(typed: "/documents/bills/", among: folders), "Documents/Bills")
        XCTAssertEqual(Narrowing.folder(typed: "Elsewhere", among: folders), "Elsewhere")
        XCTAssertEqual(Narrowing.folder(typed: " ", among: folders), "")
    }

    /// A folder that came from a Mac can have its "ü" in two parts, where a keyboard has one. The NAS finds
    /// it only as it's written there.
    func testAFolderIsAskedForAsTheNASSpellsIt() {
        let typed = "B\u{FC}cher", there = "Bu\u{308}cher"
        XCTAssertEqual(typed, there, "To Swift they're equal")
        func bytes(_ typed: String, _ folders: [String]) -> [UInt8] { Array(Narrowing.folder(typed: typed, among: folders).utf8) }
        XCTAssertEqual(bytes(typed, ["Home", there]), Array(there.utf8))
        XCTAssertEqual(bytes(typed.lowercased(), ["Home", there]), Array(there.utf8))
        // With both there it's the one that was typed, or picked
        XCTAssertEqual(bytes(typed, [there, typed]), Array(typed.utf8))
        XCTAssertEqual(bytes(there, [typed, there]), Array(there.utf8))
    }

    /// Picking one value after another mustn't move the next one away from under the finger.
    func testNewCountsKeepTheOldOrder() {
        func facets(_ kinds: [(String, Int)]) -> Facets {
            Facets(kind: kinds.map { FacetRow(v: $0.0, n: $0.1) }, category: [], docType: [], correspondent: [], tag: [], year: [])
        }
        let now = SearchFiltersSheet.settled(facets([("video", 9), ("image", 5), ("pdf", 2)]), after: facets([("pdf", 90), ("image", 80)]))
        XCTAssertEqual(now.kind.map(\.v), ["pdf", "image", "video"])
        XCTAssertEqual(now.kind.map(\.n), [2, 5, 9])
    }

    // ---------------------------------------------------------------- searches that were kept

    func testASavedSearchAsksWhatItWasKeptFor() throws {
        let saved: [SavedSearch] = try OneNASClient.decode(Data(#"""
        [{"id": 4, "name": "Large invoices", "watch": true, "watch_last_id": 90,
          "params": {"q": "roof", "doc_type": "invoice,receipt", "date_from": "2024-01-01", "size_min": "5", "sort": "largest", "mode": "keyword"}},
         {"id": 5, "name": "Both of them", "watch": false, "params": {"person": "3,8", "exact": "1", "limit": "20"}}]
        """#.utf8))
        let large = saved[0].search
        XCTAssertEqual(SearchFilter.docType.values(in: large.base), ["invoice", "receipt"])
        XCTAssertEqual([large.text, large.from, large.least], ["roof", "2024-01-01", "5"])
        XCTAssertEqual(large.sorted(by: usual), .largest)
        XCTAssertEqual(large.mode(by: usual), .keyword)
        XCTAssertTrue(saved[0].watch)
        // Kept again it's the same, under the web's names
        XCTAssertEqual(large.saved, ["q": "roof", "doc_type": "invoice,receipt", "date_from": "2024-01-01", "size_min": "5", "sort": "largest", "mode": "keyword"])

        // Two people at once is nothing the app can pick, and is asked for all the same
        var both = saved[1].search
        XCTAssertTrue(both.isAboutPeople)
        XCTAssertEqual(both.params(by: usual), ["person": "3,8", "sort": "newest", "limit": "50"])
        XCTAssertNil(both.facetParams(by: usual)["person"])
        XCTAssertEqual(Narrowing.all(in: both), [.people])
        Narrowing.people.takeOff(&both)
        XCTAssertNil(both.params(by: usual)["person"])
    }

    func testASavedSearchIsStillThatInAnotherOrder() {
        let kept = FullSearch(saved: ["q": "roof", "kind": "pdf"])
        var now = kept
        now.sort = .oldest
        now.mode = .keyword
        XCTAssertTrue(now.finds(theSameAs: kept))
        now.kind = ""
        XCTAssertFalse(now.finds(theSameAs: kept))
    }

    func testWhatASmartAlbumGoesBy() {
        var search = FullSearch(SearchQuery(text: "beach", kind: "image"))
        search.mode = .keyword
        XCTAssertEqual(search.smart, ["q": "beach", "kind": "image"])
        search.least = "5"
        XCTAssertEqual(search.smart, ["q": "beach", "kind": "image", "size_min": "5"])
        // An album of every file there is isn't one. Of nothing but large ones, it is
        XCTAssertNil(FullSearch(SearchQuery(sort: .newest)).smart)
        XCTAssertNil(FullSearch(saved: ["size_min": "0"]).smart)
        XCTAssertEqual(FullSearch(saved: ["size_min": "5"]).smart, ["size_min": "5"])
        XCTAssertFalse(FullSearch(SearchQuery(sort: .newest)).isAsking)
        XCTAssertTrue(FullSearch(saved: ["size_min": "5"]).isAsking)
    }

    func testAnAlertSaysWhatItNeeds() {
        XCTAssertEqual(SavedSearchesCard.said(on: false, name: "Bills", sends: nil, owner: true).words, "Alerts off for this search")
        let sent = "You'll get an alert when something new matches “Bills”"
        XCTAssertEqual(SavedSearchesCard.said(on: true, name: "Bills", sends: true, owner: true).words, sent)
        XCTAssertEqual(SavedSearchesCard.said(on: true, name: "Bills", sends: nil, owner: true).words, sent)
        let owner = SavedSearchesCard.said(on: true, name: "Bills", sends: false, owner: true)
        XCTAssertEqual(owner.words, "\(sent). Turn on Alerts in Settings → Connections to get it")
        XCTAssertEqual(owner.to, .setting("alerts"))
        XCTAssertNil(SavedSearchesCard.said(on: true, name: "Bills", sends: false, owner: false).to)
    }

    // ---------------------------------------------------------------- the list, and where words lead

    func testTheNextPageComesAfterTheLast() throws {
        func page(_ ids: ClosedRange<Int>, of total: Int) throws -> SearchResult {
            let files = ids.map { #"{"id": \#($0), "path": "Bills/\#($0).pdf", "name": "\#($0).pdf"}"# }.joined(separator: ",")
            return try OneNASClient.decode(Data(#"{"results": [\#(files)], "total": \#(total), "note": null}"#.utf8))
        }
        let first = try page(1...3, of: 5)
        let two = try XCTUnwrap(SearchView.joined(first, with: try page(3...5, of: 8)))
        XCTAssertEqual(two.results.map(\.id), [1, 2, 3, 4, 5])
        XCTAssertEqual(two.total, 8)                                // it learned of more as it went
        XCTAssertNil(SearchView.joined(two, with: try page(4...5, of: 8)))
    }

    @MainActor func testWordsLeadToThePagesOfThisAccount() throws {
        func config(_ me: String) throws -> ServerConfig {
            try OneNASClient.decode(Data(#"{"version": "1", "me": {"name": "Sam", \#(me)}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []}"#.utf8))
        }
        let owner = try config(#""role": "owner", "owner": true"#), viewer = try config(#""role": "viewer", "owner": false"#)
        func found(_ typed: String, _ config: ServerConfig) -> [String] { GoTo.find(typed, for: config).map(\.words) }
        XCTAssertEqual(found("dupl", owner), ["Duplicates"])
        XCTAssertEqual(found("dupl", viewer), [])
        XCTAssertEqual(found("undo", owner), ["History"])           // the web's "Review history (undo)"
        XCTAssertEqual(found("invoice", owner), [])
        XCTAssertEqual(found("d", owner), [])                       // one letter is too little to go by
        let alerts = try XCTUnwrap(GoTo.find("alerts", for: owner).first)
        XCTAssertEqual(alerts.words, "Alerts")
        XCTAssertEqual(alerts.path, "Settings › Connections")
        XCTAssertFalse(found("alerts", viewer).contains("Alerts"))
        XCTAssertEqual(GoTo.find("se", for: owner, most: 2).count, 2)
    }
}
