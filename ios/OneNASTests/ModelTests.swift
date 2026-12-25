import XCTest
@testable import OneNAS

/// Reading OneNAS's replies and building its addresses. No server needed.
final class ModelTests: XCTestCase {
    func decode<T: Decodable>(_ json: String) throws -> T {
        try OneNASClient.decoder.decode(T.self, from: Data(json.utf8))
    }

    func testAddressFromWhatPeopleType() {
        XCTAssertEqual(OneNASClient.address(from: "192.168.1.10:8484")?.absoluteString, "http://192.168.1.10:8484")
        XCTAssertEqual(OneNASClient.address(from: "  nas.local ")?.absoluteString, "http://nas.local")
        XCTAssertEqual(OneNASClient.address(from: "https://nas.example.com/login?x=1")?.absoluteString, "https://nas.example.com")
        XCTAssertEqual(OneNASClient.address(from: "HTTP://nas:8484/")?.host, "nas")
        XCTAssertNil(OneNASClient.address(from: ""))
        XCTAssertNil(OneNASClient.address(from: "my nas"))
        XCTAssertNil(OneNASClient.address(from: "ftp://nas"))
    }

    func testAddressesEscapeNames() {
        let c = OneNASClient(base: URL(string: "http://nas:8484")!)
        XCTAssertEqual(c.url("/api/browse", ["path": "Documents/Home & garden #1", "sort": "name"]).absoluteString,
                       "http://nas:8484/api/browse?path=Documents%2FHome%20%26%20garden%20%231&sort=name")
        XCTAssertEqual(c.url("/api/fs/upload", ["name": "a+b.txt"]).query, "name=a%2Bb.txt")
        XCTAssertEqual(c.thumbURL(7, large: true).absoluteString, "http://nas:8484/api/thumb/7?size=large")
        XCTAssertEqual(c.fileURL(7).absoluteString, "http://nas:8484/api/file/7")
    }

    func testTheSessionGoesAsACookieAndNothingElse() {
        let c = OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc")
        let req = c.authorized(c.fileURL(1))
        XCTAssertEqual(req.value(forHTTPHeaderField: "Cookie"), "onenas_session=abc")
        XCTAssertNil(req.value(forHTTPHeaderField: "Origin"))
        XCTAssertEqual(c.sessionCookie?.value, "abc")
    }

    func testReadsTheTokenFromSignIn() {
        let http = HTTPURLResponse(url: URL(string: "http://nas:8484/api/login")!, statusCode: 200, httpVersion: nil,
                                   headerFields: ["Set-Cookie": "onenas_session=tok123; HttpOnly; Max-Age=2592000; Path=/; SameSite=strict"])!
        XCTAssertEqual(OneNASClient.sessionToken(in: http), "tok123")
    }

    func testDates() {
        XCTAssertNotNil(Dates.parse("2026-03-28"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00+00:00"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00.123456+00:00"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00Z"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00"))
        XCTAssertNil(Dates.parse("soon"))
        XCTAssertEqual(Dates.parse("2026-06-20T09:00:00+02:00"), Dates.parse("2026-06-20T07:00:00Z"))
        XCTAssertNil(Dates.parse("2026-02-30"))
        XCTAssertNil(Dates.parse("2026/02/03"))
        XCTAssertNil(Dates.parse("+026-02-03"))
    }

    /// Clocks go forward at midnight in some places, so some days have no 00:00. One such date in a
    /// reply once cost the whole reply.
    func testADayWithNoMidnightIsStillADay() throws {
        let santiago = try XCTUnwrap(TimeZone(identifier: "America/Santiago")), cairo = try XCTUnwrap(TimeZone(identifier: "Africa/Cairo"))
        for (text, zone) in [("2026-09-06", santiago), ("2025-09-07", santiago), ("2026-04-24", cairo), ("2026-12-24", cairo)] {
            let day = try XCTUnwrap(Dates.day(text, in: zone), "\(text) in \(zone.identifier)")
            XCTAssertEqual(Dates.dayText(day, in: zone), text)
        }
        XCTAssertEqual(Dates.day("2026-09-06", in: santiago), Dates.parse("2026-09-06T04:00:00Z"))
    }

    /// When clocks go forward an hour is skipped. A photo dated in it once cost the whole page of
    /// photos, so nothing older than it could be seen.
    func testAMomentInTheHourThatClocksSkipIsStillAMoment() throws {
        let newYork = try XCTUnwrap(TimeZone(identifier: "America/New_York")), berlin = try XCTUnwrap(TimeZone(identifier: "Europe/Berlin"))
        XCTAssertEqual(Dates.clock("2026-03-08T02:30:00", in: newYork), Dates.parse("2026-03-08T07:30:00Z"), "half past three, by the new clock")
        XCTAssertNotNil(Dates.clock("2026-03-29T02:15:00.250000", in: berlin))
        XCTAssertEqual(Dates.clock("2026-06-20 09:00:00", in: berlin), Dates.parse("2026-06-20T07:00:00Z"))
        XCTAssertEqual(Dates.clock("2026-06-20T09:00:00.5", in: berlin), Dates.parse("2026-06-20T07:00:00.500Z"))
        // And one that can't be read at all is a photo without a date
        let page = try OneNASClient.decode(Data(#"{"items": [{"id": 1, "name": "a.jpg", "kind": "image", "path": "a.jpg", "size": 5, "taken": "0000-00-00"}, {"id": 2, "name": "b.jpg", "kind": "image", "path": "b.jpg", "taken": "2026-06-20T09:00:00"}], "next": 2}"#.utf8)) as NasPhotos
        XCTAssertEqual(page.items.map(\.id), [1, 2])
        XCTAssertNil(page.items[0].taken)
        XCTAssertNotNil(page.items[1].taken)
        for text in ["2026-02-30T10:00:00", "2026-02-03T25:00:00", "2026-02-03T10:61:00", "2026-02-03T10:00", "2026-02-03T10:00:00.", "2026-02-03T10:00:00.5x", "2026/02/03T10:00:00"] {
            XCTAssertNil(Dates.clock(text), text)
        }
    }

    /// What's typed for an amount, read the way it's written where the iPhone is.
    func testAmountsAreReadAsTheyAreTyped() {
        let us = Locale(identifier: "en_US"), germany = Locale(identifier: "de_DE"), india = Locale(identifier: "en_IN")
        for (typed, want) in [("128.40", "128.40"), ("128", "128"), ("1,234.56", "1234.56"), ("$1,234", "1234"), ("12,5", "12.5"), (".5", "0.5"),
                              ("1 234,56", "1234.56"), ("1.234.567", "1234567"), ("0.125", "0.125"), ("-20", "-20"), ("€ 9", "9"), ("7.", "7")] {
            XCTAssertEqual(DetailsEditor.amount(typed, locale: us), want, typed)
        }
        XCTAssertEqual(DetailsEditor.amount("1.234", locale: us), "1.234")
        XCTAssertEqual(DetailsEditor.amount("1.234", locale: germany), "1234")
        XCTAssertEqual(DetailsEditor.amount("1.234,56", locale: germany), "1234.56")
        XCTAssertEqual(DetailsEditor.amount("1,234", locale: germany), "1.234")
        XCTAssertEqual(DetailsEditor.amount("1,00,000.50", locale: india), "100000.50")
        // Arabic and Persian digits, with their own decimal mark and thousands mark
        XCTAssertEqual(DetailsEditor.amount("١٢٨٫٤٠", locale: Locale(identifier: "ar_EG")), "128.40")
        XCTAssertEqual(DetailsEditor.amount("۱٬۲۳۴", locale: Locale(identifier: "fa_IR")), "1234")
        for typed in ["12.50.", "twelve", "1,2,3", "5 USD", "", ".", "-", "1-2", "1.2.3,4,5", "200000000000"] {
            XCTAssertNil(DetailsEditor.amount(typed, locale: us), typed)
        }
        // What the field shows reads back as the same amount, wherever the iPhone is
        for id in ["en_US", "de_DE", "fr_FR", "ar_EG", "fa_IR", "en_IN", "de_CH"] {
            let here = Locale(identifier: id)
            for amount in [128.4, 1234.56, 20, 0.5, 1_000_000] {
                let shown = DetailsEditor.shown(amount, locale: here)
                XCTAssertEqual(DetailsEditor.amount(shown, locale: here).flatMap(Double.init), amount, "\(shown) in \(id)")
            }
        }
        XCTAssertEqual(DetailsEditor.shown(nil), "")
    }

    /// The NAS counts days by one calendar, whatever calendar the iPhone shows.
    func testDaysAreWrittenByTheNASsCalendar() throws {
        let day = try XCTUnwrap(Dates.day("2026-12-24"))
        XCTAssertEqual(Dates.dayText(day), "2026-12-24")
        XCTAssertEqual(DetailsEditor.day(day), .s("2026-12-24"))
        XCTAssertEqual(DetailsEditor.day(nil), .null)
    }

    /// Tags add up: a file has to carry every one. The other filters are one value at a time.
    func testTagsAddUpAndComeOffOneByOne() {
        var q = SearchQuery(text: "roof")
        q.tags = ["bill", "water"]
        XCTAssertEqual(q.filterParams["tag"], "bill,water")
        XCTAssertEqual(SearchFilter.tag.values(in: q), ["bill", "water"])
        SearchFilter.tag.remove("bill", from: &q)
        XCTAssertEqual(q.tags, ["water"])
        SearchFilter.tag.remove("water", from: &q)
        XCTAssertNil(q.filterParams["tag"])
        XCTAssertEqual(SearchFilter.tag.values(in: q), [])
        q.category = "Home"
        XCTAssertEqual(SearchFilter.category.values(in: q), ["Home"])
        SearchFilter.category.remove("Home", from: &q)
        XCTAssertEqual(q.category, "")
        XCTAssertEqual(SearchView.sorts(for: q).map(SearchWords.sort), ["Best match", "Newest", "Oldest", "Largest", "Smallest", "Name"])
    }

    /// The searches kept on this iPhone are one account's. The same person signing in again finds
    /// them; another doesn't.
    func testRecentSearchesBelongToOneAccount() throws {
        let name = "recent-\(UUID().uuidString)"
        let kept = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { kept.removePersistentDomain(forName: name) }
        // The app was updated while someone was signed in: what they had looked for stays theirs
        _ = RecentSearches.keep("electric", in: kept)
        RecentSearches.belong(to: "nas-1 owner", in: kept)
        XCTAssertEqual(RecentSearches.kept(in: kept), ["electric"])
        RecentSearches.belong(to: "nas-1 owner", in: kept)
        XCTAssertEqual(RecentSearches.kept(in: kept), ["electric"])
        RecentSearches.belong(to: "nas-1 account sam", in: kept)
        XCTAssertEqual(RecentSearches.kept(in: kept), [])
    }

    /// A move or a trash the NAS wouldn't do comes back as an answer with the reason in it.
    func testARefusedMoveOrTrashSaysWhy() throws {
        let done: TrashReply = try decode(#"{"trashed": 1, "errors": []}"#)
        XCTAssertNoThrow(try done.checked())
        let refused: TrashReply = try decode(#"{"trashed": 0, "errors": ["a.lrcat: That's part of an app library"]}"#)
        XCTAssertThrowsError(try refused.checked()) { XCTAssertEqual($0.localizedDescription, "a.lrcat: That's part of an app library") }
        let stuck: MoveReply = try decode(#"{"moved": 0, "errors": ["Locked"]}"#)
        XCTAssertThrowsError(try stuck.checked()) { XCTAssertEqual($0.localizedDescription, "Locked") }
    }

    /// Fetching a file: what came of it is handed over once, stopping it leaves nothing to show,
    /// and a page that's closed takes its fetch with it.
    @MainActor
    func testAFetchedFileIsHandedOverOnce() async throws {
        let nowhere = OneNASClient(base: try XCTUnwrap(URL(string: "http://localhost:9")))
        let file = Item(id: 1, path: "a.txt", name: "a.txt")
        let fetch = FileFetch()
        XCTAssertNil(fetch.take())
        fetch.start(file, toShare: true, from: nowhere)
        XCTAssertTrue(fetch.on)
        for _ in 0..<200 where fetch.on { try await Task.sleep(for: .milliseconds(25)) }
        XCTAssertFalse(fetch.on)
        let came = try XCTUnwrap(fetch.take())
        XCTAssertTrue(came.toShare)
        guard case .failure(APIError.unreachable) = came.result else { return XCTFail("\(came.result)") }
        XCTAssertNil(fetch.take())

        fetch.start(file, toShare: false, from: nowhere)
        fetch.stop()
        for _ in 0..<200 where fetch.on { try await Task.sleep(for: .milliseconds(25)) }
        XCTAssertFalse(fetch.on)
        XCTAssertNil(fetch.take())

        weak var closed: FileFetch?
        do {
            let page = FileFetch()
            page.start(file, toShare: false, from: nowhere)
            closed = page
        }
        XCTAssertNil(closed)
    }

    func testItem() throws {
        let it: Item = try decode("""
        {"id": 4, "path": "Bills/Utilities/Northwind Electric March 2026.pdf", "name": "Northwind Electric March 2026.pdf",
         "ext": ".pdf", "kind": "pdf", "size": 1893, "mtime": "2026-12-23T10:11:12.345678+00:00", "title": "Northwind Electric bill",
         "tags": ["bill", "electric"], "amount": 128.4, "expires": "2026-12-27", "doc_type": "bill", "has_thumb": true,
         "year": 2024, "something_new": {"a": 1}}
        """)
        XCTAssertEqual(it.folder, "Bills/Utilities")
        XCTAssertEqual(it.displayName, "Northwind Electric bill")
        XCTAssertEqual(it.docType, "bill")
        XCTAssertEqual(it.type, "pdf")
        XCTAssertEqual(it.hasThumb, true)
        XCTAssertEqual(it.year?.description, "2024")
        XCTAssertNotNil(it.mtime)
        XCTAssertNotNil(it.expires)
        let song: Item = try decode(#"{"id": 1, "path": "a.m4a", "name": "a.m4a", "year": "2024", "title": ""}"#)
        XCTAssertEqual(song.year?.description, "2024")
        XCTAssertEqual(song.folder, "")
        XCTAssertEqual(song.displayName, "a.m4a")
    }

    func testBrowseAndDue() throws {
        let b: BrowseResult = try decode("""
        {"path": "", "folders": [{"name": "Bills", "files": 2, "bytes": 3786, "mtime": null}, {"name": "Private", "files": 0, "bytes": 0, "mtime": null, "locked": true}], "files": []}
        """)
        XCTAssertEqual(b.folders.map(\.name), ["Bills", "Private"])
        XCTAssertEqual(b.folders[1].locked, true)
        let due: [Due] = try decode("""
        [{"id": null, "name": "Dishwasher warranty", "path": "", "expires": "2027-01-10", "source": "inventory", "what": "warranty",
          "label": "Warranty ends", "warn_days": 30, "days_left": 18, "link": "/inventory/3"}]
        """)
        XCTAssertNil(due[0].id)
        XCTAssertEqual(due[0].daysLeft, 18)
    }

    /// The numbers are what the web app's own tameAccent (app/web/src/appearance.ts) gives, run as it is.
    @MainActor
    func testAccentsAreTamedAsTheWebAppTamesThem() {
        let web: [(UInt32, light: UInt32, dark: UInt32)] = [
            (0x4f5bd5, 0x4f5ca7, 0xa2b2fd), (0x3f7d6b, 0x32705f, 0x88c7b3), (0x2f7fa8, 0x146b93, 0x74c2ee),
            (0x8a5a9e, 0x7c4d90, 0xd4a1ea), (0xb86a4b, 0x964b2d, 0xf3a07f), (0xb23a6b, 0x984262, 0xf696b6),
            (0x8a6a1f, 0x7d5e0c, 0xd5b26b), (0x5e81ac, 0x43658f, 0x95bbe8), (0x3a3a40, 0x626269, 0xb6b6be),
            // the loudest picks, and ones with no hue at all
            (0xff0000, 0x9c4439, 0xfb998a), (0x00ff00, 0x347430, 0x89cb83), (0x0000ff, 0x3f60a7, 0x94b7fd),
            (0xffff00, 0x686803, 0xbcbe5e), (0xffffff, 0x636363, 0xb7b7b7), (0x000000, 0x636363, 0xb7b7b7),
        ]
        for (pick, light, dark) in web {
            XCTAssertEqual(Theme.tame(pick, dark: false), light, "\(Theme.hex(pick)) in light")
            XCTAssertEqual(Theme.tame(pick, dark: true), dark, "\(Theme.hex(pick)) in dark")
        }
        XCTAssertEqual(Theme.accents.map(\.hex), web.prefix(9).map(\.0), "the web app's presets, in its order")
        XCTAssertEqual(Theme.mix(0xffffff, into: 0x000000, share: 0.5), 0x808080)
        // the squid's arms: the fixed icons' green in light, the first accent in dark, and a gray one
        XCTAssertEqual(Theme.arms(on: 0x2f5d50, deep: false), [0xc9dc7f, 0x71ebca, 0x92ddff])
        XCTAssertEqual(Theme.arms(on: 0xa2b2fd, deep: true), [0x01758e, 0x4f5ac8, 0x9b3b97])
        XCTAssertEqual(Theme.arms(on: 0x626269, deep: false), [0xb5d7e9, 0xcecded, 0xe6c6da])
        XCTAssertEqual(Theme.mix(0xa2b2fd, into: Theme.cardDark, share: 0), Theme.cardDark)
        XCTAssertEqual(Theme.hex(0x0d0d0f), "#0D0D0F")
    }

    /// A color of the person's own is used as it is, and words get the nearest shade that can be read. The
    /// numbers are what the web app's accentColors (app/web/src/appearance.ts, OneNAS 0.23.18) gives, run as it is.
    @MainActor
    func testAnOwnColorIsUsedExactly() {
        let web: [(UInt32, light: Theme.Paint, dark: Theme.Paint)] = [
            (0xffffff, .init(fill: 0x6b6b6b, ink: 0xffffff, text: 0x6b6b6b), .init(fill: 0xffffff, ink: 0x0d0d0f, text: 0xffffff)),
            (0x000000, .init(fill: 0x000000, ink: 0xffffff, text: 0x000000), .init(fill: 0x8f8f8f, ink: 0x0d0d0f, text: 0x8f8f8f)),
            (0x0d0d0f, .init(fill: 0x0d0d0f, ink: 0xffffff, text: 0x0d0d0f), .init(fill: 0x909091, ink: 0x0d0d0f, text: 0x909091)),
            (0x19181d, .init(fill: 0x19181d, ink: 0xffffff, text: 0x19181d), .init(fill: 0x919093, ink: 0x0d0d0f, text: 0x919093)),
            (0xff0000, .init(fill: 0xff0000, ink: 0x0d0d0f, text: 0xd10000), .init(fill: 0xff0000, ink: 0x0d0d0f, text: 0xff4242)),
            (0x00ff00, .init(fill: 0x00ff00, ink: 0x0d0d0f, text: 0x007a00), .init(fill: 0x00ff00, ink: 0x0d0d0f, text: 0x00ff00)),
            (0x0000ff, .init(fill: 0x0000ff, ink: 0xffffff, text: 0x0000ff), .init(fill: 0x0000ff, ink: 0xffffff, text: 0x8080ff)),
            (0xffff00, .init(fill: 0x6b6b00, ink: 0xffffff, text: 0x6b6b00), .init(fill: 0xffff00, ink: 0x0d0d0f, text: 0xffff00)),
            (0xffd400, .init(fill: 0xffd400, ink: 0x0d0d0f, text: 0x7f6a00), .init(fill: 0xffd400, ink: 0x0d0d0f, text: 0xffd400)),
            (0x123456, .init(fill: 0x123456, ink: 0xffffff, text: 0x123456), .init(fill: 0x123456, ink: 0xffffff, text: 0x7f91a4)),
            (0x8b7cf6, .init(fill: 0x8b7cf6, ink: 0x0d0d0f, text: 0x6a5ebb), .init(fill: 0x8b7cf6, ink: 0x0d0d0f, text: 0x8b7cf6)),
            (0x808080, .init(fill: 0x808080, ink: 0x0d0d0f, text: 0x696969), .init(fill: 0x808080, ink: 0x0d0d0f, text: 0x8d8d8d)),
            (0x2a2930, .init(fill: 0x2a2930, ink: 0xffffff, text: 0x2a2930), .init(fill: 0x2a2930, ink: 0xffffff, text: 0x909093)),
            (0x26252b, .init(fill: 0x26252b, ink: 0xffffff, text: 0x26252b), .init(fill: 0x8e8e91, ink: 0x0d0d0f, text: 0x8e8e91)),
        ]
        for (pick, light, dark) in web {
            XCTAssertEqual(Theme.Paint(pick, dark: false), light, "\(Theme.hex(pick)) in light")
            XCTAssertEqual(Theme.Paint(pick, dark: true), dark, "\(Theme.hex(pick)) in dark")
        }
        // The ready-made ones are tamed, one shade for all
        for (_, pick) in Theme.accents {
            let light = Theme.tame(pick, dark: false), dark = Theme.tame(pick, dark: true)
            XCTAssertEqual(Theme.Paint(pick, dark: false), .init(fill: light, ink: Theme.Paint.white, text: light))
            XCTAssertEqual(Theme.Paint(pick, dark: true), .init(fill: dark, ink: Theme.Paint.black, text: dark))
        }
        // A NAS before 0.23.18 tames all of them in its web pages
        XCTAssertEqual(Theme.Paints(tamed: 0xff0000).light, .init(fill: 0x9c4439, ink: 0xffffff, text: 0x9c4439))
        XCTAssertEqual(Theme.Paints(tamed: 0xff0000).dark, .init(fill: 0xfb998a, ink: 0x0d0d0f, text: 0xfb998a))
    }

    /// iOS draws the knob of a switch in white. On a white that somebody picked, one that was on was a plain
    /// white pill, and nothing said whether it was on.
    func testASwitchThatsOnShowsItsKnob() {
        for dark in [false, true] {
            for (name, pick) in Theme.accents {
                let paint = Theme.Paint(pick, dark: dark)
                XCTAssertEqual(paint.track, paint.fill, "\(name) shows its knob as it is")
            }
        }
        XCTAssertEqual(Theme.Paint(0xffffff, dark: true).track, 0xb8b8b8)
        XCTAssertEqual(Theme.Paint(0xffd60a, dark: true).track, 0xdbb809, "a light yellow, a little darker")
        XCTAssertEqual(Theme.Paint(0x34c759, dark: true).track, 0x34c759, "a green like iOS's own stays as it is")
        XCTAssertEqual(Theme.Paint(0x000000, dark: true).track, Theme.Paint(0x000000, dark: true).fill)
    }

    /// The colors are worked out once, when one is picked.
    @MainActor
    func testAPickChangesWhatThePagesArePaintedWith() {
        let name = "look-test-\(UUID().uuidString)"
        let store = UserDefaults(suiteName: name)!
        defer { store.removePersistentDomain(forName: name) }
        let look = Theme(defaults: store)
        XCTAssertEqual(look.paints, Theme.Paints(Theme.accents[0].hex))
        look.pick = 0xffd400
        XCTAssertEqual(look.paints.dark.fill, 0xffd400)
        XCTAssertEqual(Theme(defaults: store).paints, look.paints)
        // An extension reads them again: the app may have been painted anew since
        let other = Theme(defaults: store)
        look.pick = 0x123456
        other.readAgain()
        XCTAssertEqual(other.paints, Theme.Paints(0x123456))
    }

    func testWhichOneNASItIs() throws {
        func config(_ version: String) throws -> ServerConfig {
            try decode(#"{"version":"\#(version)","me":{"name":"owner","role":"owner","owner":true,"folders":[]},"immich":false,"inbox":"Inbox","categories":[],"thumb_exts":[]}"#)
        }
        for (version, isNew) in [("0.23.18", true), ("0.23.19", true), ("0.24", true), ("1.0", true), ("v0.23.18", true), ("0.23.18-2", true),
                                 ("0.23.17", false), ("0.23.4", false), ("0.23", false), ("0.9.99", false), ("dev", true), ("", true)] {
            XCTAssertEqual(try config(version).isAtLeast("0.23.18"), isNew, version)
        }
    }

    @MainActor
    func testTheLookIsKeptAndStartsDark() {
        let name = "look-test-\(UUID().uuidString)"
        let store = UserDefaults(suiteName: name)!
        defer { store.removePersistentDomain(forName: name) }
        let fresh = Theme(defaults: store)
        XCTAssertEqual(fresh.mode, .dark)
        XCTAssertEqual(fresh.pick, 0x4f5bd5)
        fresh.mode = .system
        fresh.pick = 0x123456
        let again = Theme(defaults: store)
        XCTAssertEqual(again.mode, .system)
        XCTAssertEqual(again.pick, 0x123456)
        XCTAssertNil(again.mode.scheme)
    }

    /// A film picked for the NAS lay in the temporary folder for good once iOS had ended the app over it.
    func testWhatAnEndedAppLeftBehindGoes() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "leftovers-\(UUID().uuidString)", directoryHint: .isDirectory)
        defer { try? FileManager.default.removeItem(at: folder) }
        let names = [UUID().uuidString, "WebPage-\(UUID().uuidString)", "backup", "com.apple.WebKit.GPU", "LockedLooks"]
        for name in names {
            try FileManager.default.createDirectory(at: folder.appending(path: name), withIntermediateDirectories: true)
            try Data("x".utf8).write(to: folder.appending(path: name).appending(path: "film.mov"))
        }
        func left() throws -> Set<String> { Set(try FileManager.default.contentsOfDirectory(atPath: folder.path)) }
        // What was made since the app started is still wanted
        Leftovers.sweep(folder, before: .now.addingTimeInterval(-60))
        XCTAssertEqual(try left(), Set(names))
        // The photo backup's copies may still be going, with iOS carrying them; the rest is iOS's own
        Leftovers.sweep(folder, before: .now.addingTimeInterval(60))
        XCTAssertEqual(try left(), ["backup", "com.apple.WebKit.GPU", "LockedLooks"])
    }

    /// The share sheet's page is another program, which iOS may keep running between two uses.
    @MainActor func testTheShareSheetFollowsTheAppsLook() throws {
        let store = try XCTUnwrap(UserDefaults(suiteName: "look.\(UUID().uuidString)"))
        let sheet = Theme(defaults: store)
        XCTAssertEqual(sheet.mode, .dark, "dark until something else is picked")
        // The app says how it looks where both can read it
        store.set("light", forKey: "look.mode")
        store.set(0x2f7d5b, forKey: "look.accent")
        XCTAssertEqual(sheet.mode, .dark)
        sheet.readAgain()
        XCTAssertEqual(sheet.mode, .light)
        XCTAssertEqual(sheet.pick, 0x2f7d5b)
    }

    @MainActor
    func testHomeAndTabsAreKeptAsArranged() throws {
        let name = "prefs-test-\(UUID().uuidString)"
        let store = UserDefaults(suiteName: name)!
        defer { store.removePersistentDomain(forName: name) }
        let fresh = Prefs(defaults: store)
        XCTAssertEqual(fresh.tabs, [.files, .photos, .library])
        XCTAssertEqual(fresh.cards, HomeCard.allCases)
        XCTAssertEqual(fresh.shown, HomeCard.allCases)
        XCTAssertEqual(fresh.recent, 12)
        XCTAssertEqual(fresh.opensOn, "home")
        XCTAssertFalse(fresh.grid)
        XCTAssertTrue(fresh.tabsAreFull)
        XCTAssertEqual(fresh.shortcuts, [.music, .review, .due, .albums, .offline])

        // A fourth tab doesn't fit; one has to go first
        fresh.setTab(.music, true)
        XCTAssertEqual(fresh.tabs, [.files, .photos, .library])
        fresh.setTab(.photos, false)
        fresh.setTab(.music, true)
        XCTAssertEqual(fresh.tabs, [.files, .library, .music])
        fresh.setTab(.settings, true)                // not a section: never a tab
        XCTAssertEqual(fresh.tabs, [.files, .library, .music])

        fresh.start = "photos"                       // a tab that's gone: back to Home
        XCTAssertEqual(fresh.opensOn, "home")
        fresh.start = "music"
        XCTAssertEqual(fresh.opensOn, "music")

        fresh.cards = [.storage, .review, .due, .going, .photos, .shortcuts, .recent]
        fresh.hidden = [.photos]
        // What the web app has too is the account's: it comes with the NAS's answer, and is kept for
        // when there's none
        fresh.follow(try decode(#"{"version": "1", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "ui": {"home.greeting": false, "home.recent": 6, "browse.layout": "grid", "ui.density": "compact"}}"#))
        fresh.follow(nil)
        XCTAssertEqual(store.string(forKey: "browse.layout"), "grid")
        XCTAssertEqual(store.string(forKey: "ui.density"), "compact")
        XCTAssertEqual(store.stringArray(forKey: "home.hidden"), ["photos"])
        let again = Prefs(defaults: store)
        XCTAssertTrue(again.compact)
        XCTAssertEqual(again.tabs, [.files, .library, .music])
        XCTAssertEqual(again.cards.first, .storage)
        XCTAssertEqual(again.shown, [.storage, .addons, .review, .due, .going, .shortcuts, .recent])
        XCTAssertFalse(again.greeting)
        XCTAssertEqual(again.recent, 6)
        XCTAssertTrue(again.grid)
        XCTAssertEqual(again.opensOn, "music")

        // Every card can be hidden: the menu at the top of Home has every page
        again.hidden = [.shortcuts, .recent]
        XCTAssertFalse(again.shown.contains(.shortcuts))
        XCTAssertFalse(again.shown.contains(.recent))
        store.set(["shortcuts", "review"], forKey: "home.hidden")
        XCTAssertEqual(Prefs(defaults: store).hidden, [.shortcuts, .review])

        // The shortcuts are chosen too. One that's a tab, or has a card, steps aside and keeps its place
        again.hidden = [.due]
        again.chosen = [.status, .music, .review, .due, .trash]
        XCTAssertEqual(again.shortcuts, [.status, .review, .due, .trash])            // Music is a tab
        XCTAssertEqual(again.chosen.map { ShortcutsView.aside($0, again, nil) }, [nil, "In the tab bar", "Has a card", nil, nil])
        XCTAssertEqual(Prefs(defaults: store).chosen, [.status, .music, .review, .due, .trash])
        store.set(["gone", "settings", "trash", "trash"], forKey: "phone.shortcuts")
        XCTAssertEqual(Prefs(defaults: store).chosen, [.trash])
        store.set([String](), forKey: "phone.shortcuts")
        XCTAssertEqual(Prefs(defaults: store).chosen, [])                            // none is a choice too

        // What an older version saved: unknown names drop out, and Settings (never a tab), cards it
        // didn't have join in, repeats go
        store.set(["recent", "nope", "review", "review"], forKey: "home.cards")
        store.set(["files", "files", "settings", "nope", "photos", "library", "music"], forKey: "phone.tabs")
        store.set(99, forKey: "home.recent")
        let old = Prefs(defaults: store)
        XCTAssertEqual(Set(old.cards), Set(HomeCard.allCases))
        XCTAssertEqual(old.cards.count, HomeCard.allCases.count)
        XCTAssertLessThan(old.cards.firstIndex(of: .recent)!, old.cards.firstIndex(of: .review)!)
        XCTAssertEqual(old.tabs, [.files, .photos, .library])
        XCTAssertEqual(old.recent, 30)

        old.reset()
        XCTAssertEqual(old.chosen, Prefs.startingShortcuts)
        XCTAssertEqual(old.cards, HomeCard.allCases)
        XCTAssertEqual(old.recent, 30, "That's the account's to choose")
    }

    /// The web app's menu, by role (app/web/src/router.ts, ROLE_NAV).
    func testEachAccountGetsThePagesTheWebAppGivesIt() {
        let owner = Me(name: "Sam", role: "owner", owner: true, home: nil, folders: [])
        let editor = Me(name: "Ana", role: "editor", owner: false, home: "Users/Ana", folders: [])
        let viewer = Me(name: "Kit", role: "viewer", owner: false, home: "Users/Kit", folders: nil)
        let limited = Me(name: "Guest", role: "editor", owner: false, home: nil, folders: ["Photos/Trips"])
        func pages(_ me: Me?) -> Set<Page> { Set(Page.allCases.filter { $0.isOpen(to: me) }) }

        XCTAssertEqual(pages(nil), Set(Page.allCases))              // before the NAS has said who this is
        XCTAssertEqual(pages(owner), Set(Page.allCases))
        XCTAssertEqual(pages(editor), [.ask, .files, .photos, .map, .people, .library, .music, .review, .due, .albums, .shared, .offline, .dupes, .similar, .moves, .trash, .settings, .menu])
        XCTAssertEqual(pages(viewer), [.ask, .files, .photos, .map, .people, .library, .music, .due, .albums, .shared, .offline, .settings, .menu])
        XCTAssertEqual(pages(limited), [.files, .library, .albums, .shared, .offline, .settings, .menu])   // an editor, but kept to a folder

        // The menu has every page once: all but itself and Settings are in one of the web's groups
        let grouped = Page.Group.allCases.flatMap(\.pages)
        XCTAssertEqual(grouped.count, Set(grouped).count)
        XCTAssertEqual(Set(grouped), Set(Page.allCases).subtracting([.menu, .settings]))

        XCTAssertTrue(limited.isLimited)
        XCTAssertFalse(limited.canEdit)
        XCTAssertTrue(editor.canEdit)
        XCTAssertFalse(viewer.canEdit)
        XCTAssertFalse(owner.isLimited)
        XCTAssertTrue(owner.canEdit)
    }

    @MainActor
    func testStatusSaysWhatTheWebAppSays() throws {
        XCTAssertEqual(StatusView.health("ok").words, "Healthy")
        XCTAssertNil(StatusView.health("ok").tone)
        XCTAssertEqual(StatusView.health("warn").words, "Needs attention")
        XCTAssertEqual(StatusView.health("warn").tone, .soon)
        XCTAssertEqual(StatusView.health("fail").words, "Failing")
        XCTAssertEqual(StatusView.health("fail").tone, .over)
        XCTAssertEqual(StatusView.health("unknown").words, "No health data")

        let check = try OneNASClient.decoder.decode(Integrity.self, from: Data(#"""
            {"on": true, "days": 30, "files": 300, "checked": 204, "due": 96, "last": "2026-12-23T03:10:00+00:00", "resolved": 2,
             "issues": [{"id": 7, "item_id": 41, "path": "Documents/Taxes/2024.pdf", "size": 48211, "found_at": "2026-12-20T04:00:00+00:00", "has_good_copy": true},
                        {"id": 8, "item_id": null, "path": "Photos/a.jpg", "size": null, "found_at": "2026-12-21T04:00:00+00:00", "has_good_copy": false}]}
            """#.utf8))
        XCTAssertEqual(check.issues.map(\.id), [7, 8])
        XCTAssertEqual(check.issues[0].itemId, 41)
        XCTAssertTrue(check.issues[0].hasGoodCopy)
        XCTAssertNotNil(check.issues[0].foundAt)
        XCTAssertNil(check.issues[1].size)
        XCTAssertEqual(StatusView.reRead(check), "204 of 300 files (68%) re-read and matched in the last 30 days.")
        let none = Integrity(on: true, days: 30, files: 0, checked: 0, last: nil, issues: [])
        XCTAssertEqual(StatusView.reRead(none), "0 of 0 files (100%) re-read and matched in the last 30 days.")

        XCTAssertEqual(DueChip.tone(daysLeft: -1), .over)
        XCTAssertEqual(DueChip.tone(daysLeft: 0), .soon)
        XCTAssertEqual(DueChip.tone(daysLeft: 30), .soon)
        XCTAssertEqual(DueChip.tone(daysLeft: 31), .quiet)
    }

    /// app/web/src/dom.ts, fmtBytes: the same file has to read the same size in both.
    func testSizesReadAsTheWebAppWritesThem() {
        // A size that falls on a half goes up, as the web's toFixed sends it
        XCTAssertEqual(Words.size(1280), "1.3\u{00A0}KB")      // the space doesn't break, so a wrapped line keeps the number with its unit
        XCTAssertEqual(Words.size(68_419_584), Words.unbroken("65.3 MB"))
        XCTAssertEqual(Words.size(1023), Words.unbroken("1023 B"))
        XCTAssertEqual(Words.size(1_048_575), Words.unbroken("1024.0 KB"))
        XCTAssertNil(Words.size(nil))
        XCTAssertEqual(Words.size(0), Words.unbroken("0 B"))
        XCTAssertEqual(Words.size(119), Words.unbroken("119 B"))
        XCTAssertEqual(Words.size(1023), Words.unbroken("1023 B"))
        XCTAssertEqual(Words.size(1024), Words.unbroken("1.0 KB"))
        XCTAssertEqual(Words.size(1536), Words.unbroken("1.5 KB"))
        XCTAssertEqual(Words.size(68_366_336), Words.unbroken("65.2 MB"))
        XCTAssertEqual(Words.size(8_000_000_000_000), Words.unbroken("7.3 TB"))
        XCTAssertEqual(Words.size(16_000_000_000_000_000), Words.unbroken("14551.9 TB"))      // nothing above TB, as on the web
        XCTAssertEqual(Words.size(-5), Words.unbroken("0 B"))
    }

    /// Home's cards: one column on a phone held upright, two on its side or unfolded, as the web's grid.
    func testHomeCardsTakeTheColumnsThatFit() {
        // Tiles share a row's width evenly, less the gaps between them
        XCTAssertEqual(TileGrid.tile(in: 330, per: 2, spacing: 10), 160)
        XCTAssertEqual(TileGrid.tile(in: 330, per: 1, spacing: 10), 330)
        XCTAssertEqual(CardColumns.count(in: 330, least: 150, spacing: 10), 2)
        XCTAssertEqual(CardColumns.count(in: .infinity, least: 150, spacing: 10), 1)
        XCTAssertEqual(CardColumns.count(in: 288, least: 158, spacing: 10), 1)      // a narrow screen: folders one to a row
        XCTAssertEqual(CardColumns.count(in: 370, least: 158, spacing: 10), 2)
        XCTAssertEqual(CardColumns.count(in: 370, least: 221, spacing: 10), 1)      // large type: one to a row
        func columns(_ width: CGFloat) -> Int { CardColumns.count(in: width, least: 300, spacing: 14) }
        XCTAssertEqual(columns(0), 1)
        XCTAssertEqual(columns(370), 1)         // an iPhone, upright
        XCTAssertEqual(columns(434), 1)         // a foldable's outer screen
        XCTAssertEqual(columns(613), 1)
        XCTAssertEqual(columns(614), 2)
        XCTAssertEqual(columns(637), 2)         // its inner screen, upright
        XCTAssertEqual(columns(919), 2)         // and on its side
        XCTAssertEqual(columns(928), 3)
    }

    /// app/web/src/items.ts, money: the account's own currency (Options, "Currency"), written this
    /// iPhone's way as the web writes it the browser's way. US dollars until the NAS says.
    @MainActor
    func testMoneyIsInTheAccountsCurrency() throws {
        XCTAssertEqual(Formats.currency(from: nil), "USD")
        XCTAssertEqual(Formats.currency(from: ""), "USD")
        XCTAssertEqual(Formats.currency(from: "eur"), "EUR")
        XCTAssertEqual(Formats.currency(from: " GBP "), "GBP")
        XCTAssertEqual(Formats.currency(from: "US$"), "USD")        // never something a code isn't
        XCTAssertEqual(Formats.currency(from: "EURO"), "USD")
        XCTAssertNil(Words.money(nil, in: "USD"))
        XCTAssertEqual(Words.money(1234.5, in: "USD"), 1234.5.formatted(.currency(code: "USD")))
        XCTAssertNotEqual(Words.money(84.12, in: "EUR"), Words.money(84.12, in: "USD"))
        XCTAssertTrue(try XCTUnwrap(Words.money(84.12, in: "USD")).contains("84"))
        XCTAssertFalse(try XCTUnwrap(Words.money(84.12, in: "JPY")).contains("84.12"))      // yen have no cents

        // What the NAS sends about an account is what money is written in from then on
        func config(_ ui: String) throws -> ServerConfig {
            try decode(#"{"version": "1", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(ui)}"#)
        }
        let formats = Formats()
        XCTAssertEqual(formats.currency, "USD")
        formats.follow(try config(#", "ui": {"ui.currency": "EUR", "photos.sensitive": "show", "ui.toast": 2600, "nav.hide": ["scan"], "something.new": {"a": [1, null]}}"#))
        XCTAssertEqual(formats.currency, "EUR")
        formats.follow(try config(""))                               // an older NAS, which sends no options
        XCTAssertEqual(formats.currency, "USD")
        formats.follow(nil)
        XCTAssertEqual(formats.currency, "USD")
    }

    /// prefs.py, photos.sensitive: blurred unless the account says otherwise, as the web has it.
    func testSensitivePicturesGoByTheAccountsChoice() throws {
        func config(_ ui: String) throws -> ServerConfig {
            try decode(#"{"version": "1", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": []\#(ui)}"#)
        }
        XCTAssertEqual(try config("").sensitiveMode, .blur)
        XCTAssertEqual(try config(#", "ui": {"photos.sensitive": "show"}"#).sensitiveMode, .show)
        XCTAssertEqual(try config(#", "ui": {"photos.sensitive": "hide"}"#).sensitiveMode, .hide)
        XCTAssertEqual(try config(#", "ui": {"photos.sensitive": "something new"}"#).sensitiveMode, .blur)
        XCTAssertEqual(try config(#", "ui": {"photos.sensitive": 3}"#).sensitiveMode, .blur)
        XCTAssertFalse(try config(#", "ui": {"photos.sensitive": "hide"}"#).sensitiveIsLocked)
        XCTAssertTrue(try config(#", "ui": {"photos.sensitive": "hide"}, "ui_locked": {"photos.sensitive": "hide"}"#).sensitiveIsLocked)
    }

    /// app/web/src/dom.ts, KIND_LABEL: one list of names for kinds of file, wherever they're counted or picked.
    func testKindsOfFileAreNamedAsTheWebAppNamesThem() {
        XCTAssertEqual(Kind.name("image"), "Images")
        XCTAssertEqual(Kind.name("code"), "Code & config")
        XCTAssertEqual(Kind.name("ebook"), "E-books")
        XCTAssertEqual(Kind.name("model3d"), "3D & CAD")
        XCTAssertEqual(Kind.name("font"), "font")                   // a kind the web has no name for, as it came
        XCTAssertEqual(SearchWords.kind("pdf"), "PDFs")
        XCTAssertEqual(Upkeep.kind("presentation"), "Presentations")
        XCTAssertEqual(Upkeep.kind(nil), "(none)")
        XCTAssertEqual(Upkeep.kind(""), "(none)")
    }

    /// albums.py: an album takes files from its owner, and from the people it's shared with once the
    /// owner lets them add. A smart album fills itself.
    func testWhoMayAddToAnAlbum() throws {
        let albums: [FileAlbum] = try decode("""
        [{"id": 1, "name": "Mine", "smart": false, "cover": 4, "files": 3, "mine": true, "shared_by": null, "shared_with": ["Ana"], "others_add": false},
         {"id": 2, "name": "Smart", "smart": true, "cover": null, "files": 0, "mine": true, "shared_with": []},
         {"id": 3, "name": "Theirs", "smart": false, "files": 1, "mine": false, "shared_by": "the owner", "shared_with": [], "others_add": false},
         {"id": 4, "name": "Ours", "smart": false, "files": 1, "mine": false, "shared_by": "Ana", "shared_with": [], "others_add": true}]
        """)
        XCTAssertEqual(albums.filter(\.takesFiles).map(\.id), [1, 4])
        let page: AlbumPage = try decode("""
        {"album": {"id": 4, "name": "Ours", "smart": null, "mine": false, "others_add": true, "shared_by": "Ana", "cover": 9},
         "items": [], "total": 0, "shared_with": [{"id": 2, "name": "Kit"}]}
        """)
        XCTAssertTrue(page.album.takesFiles)
        XCTAssertEqual(page.album.sharedBy, "Ana")
        XCTAssertEqual(page.sharedWith?.map(\.name), ["Kit"])
        let smart: AlbumPage = try decode(#"{"album": {"id": 2, "name": "Smart", "smart": {"q": "beach"}, "mine": true}, "items": [], "total": 0}"#)
        XCTAssertFalse(smart.album.takesFiles)
        let old: AlbumPage = try decode(#"{"album": {"id": 3, "name": "Theirs", "mine": false}, "items": [], "total": 0}"#)
        XCTAssertFalse(old.album.takesFiles)
        XCTAssertNil(old.sharedWith)
    }

    func testAFileWithNoPictureWearsItsEnding() {
        func item(_ ext: String?, _ kind: String?) -> Item { Item(id: 1, path: "a", name: "a", ext: ext, kind: kind) }
        XCTAssertEqual(ItemThumb.badge(for: item(".pdf", "pdf")), "PDF")
        XCTAssertEqual(ItemThumb.badge(for: item(".Numbers", "spreadsheet")), "NUMBE")
        XCTAssertEqual(ItemThumb.badge(for: item(nil, "archive")), "ARCHI")
        XCTAssertEqual(ItemThumb.badge(for: item("", nil)), "FILE")
    }

    func testHomeSaysWhatTheWebAppSays() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        func at(_ hour: Int) -> Date { calendar.date(from: DateComponents(year: 2026, month: 12, day: 23, hour: hour, minute: 30))! }
        XCTAssertEqual(HomeView.greeting(at: at(2), calendar: calendar), "Good evening")      // the small hours
        XCTAssertEqual(HomeView.greeting(at: at(5), calendar: calendar), "Good morning")
        XCTAssertEqual(HomeView.greeting(at: at(11), calendar: calendar), "Good morning")
        XCTAssertEqual(HomeView.greeting(at: at(12), calendar: calendar), "Good afternoon")
        XCTAssertEqual(HomeView.greeting(at: at(17), calendar: calendar), "Good afternoon")
        XCTAssertEqual(HomeView.greeting(at: at(18), calendar: calendar), "Good evening")

        XCTAssertEqual(HomeView.sure(SuggestionGroup(key: "Bills", n: 12, avgConf: 0.856, examples: [])), "12 · 86% sure")
        XCTAssertEqual(HomeView.sure(SuggestionGroup(key: "", n: 3, avgConf: nil, examples: [])), "3")
    }

    @MainActor
    func testDatesComingUp() throws {
        let day = Date(timeIntervalSince1970: 1_798_000_000)
        XCTAssertEqual(DueChip.words(expires: day, daysLeft: 0), "due today")
        XCTAssertEqual(DueChip.words(expires: day, daysLeft: 4), "due in 4d")
        XCTAssertEqual(DueChip.words(expires: day, daysLeft: 60), "due in 60d")
        XCTAssertTrue(DueChip.words(expires: day, daysLeft: 61).hasPrefix("ends "))
        XCTAssertTrue(DueChip.words(expires: day, daysLeft: -1).hasPrefix("ended "))
        // A date that has passed is named, never "ended Yesterday"
        let yesterday = Calendar.current.date(byAdding: .day, value: -1, to: .now)!
        XCTAssertFalse(DueChip.words(expires: yesterday, daysLeft: -1).contains("Yesterday"))
        XCTAssertEqual(DueChip.words(expires: yesterday, daysLeft: -1), "ended " + yesterday.formatted(.dateTime.month(.abbreviated).day().year()))
        // What VoiceOver says: the days in full, and the date the chip leaves out
        XCTAssertEqual(DueChip.spoken(expires: day, daysLeft: 0), "due today")
        XCTAssertTrue(DueChip.spoken(expires: day, daysLeft: 1).hasPrefix("due tomorrow, "))
        XCTAssertTrue(DueChip.spoken(expires: day, daysLeft: 4).hasPrefix("due in 4 days, "))
        XCTAssertTrue(DueChip.spoken(expires: day, daysLeft: 4).hasSuffix(day.formatted(.dateTime.month(.wide).day().year())))
        XCTAssertTrue(DueChip.spoken(expires: day, daysLeft: -3).hasPrefix("ended "))
        // A date counts from this iPhone's day, whatever the NAS's clock made of it
        let inFour = Calendar.current.date(byAdding: .day, value: 4, to: Calendar.current.startOfDay(for: .now))!
        let due = Due(id: 1, name: "bill.pdf", path: "Bills/bill.pdf", title: nil, expires: inFour, source: "doc", what: "due", label: "Due", daysLeft: 3)
        XCTAssertEqual(due.left, 4)

        XCTAssertEqual(DueView.Stretch.of(daysLeft: -1), .over)
        XCTAssertEqual(DueView.Stretch.of(daysLeft: 0), .month)
        XCTAssertEqual(DueView.Stretch.of(daysLeft: 30), .month)
        XCTAssertEqual(DueView.Stretch.of(daysLeft: 31), .quarter)
        XCTAssertEqual(DueView.Stretch.of(daysLeft: 90), .quarter)
        XCTAssertEqual(DueView.Stretch.of(daysLeft: 91), .later)

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "America/New_York")!
        let now = calendar.date(from: DateComponents(year: 2026, month: 12, day: 23, hour: 21, minute: 40))!
        let soon = calendar.date(from: DateComponents(year: 2026, month: 12, day: 27))!
        XCTAssertEqual(Words.daysUntil(soon, from: now, calendar: calendar), 4)
        XCTAssertEqual(Words.daysUntil(now, from: now, calendar: calendar), 0)
        XCTAssertEqual(Words.daysUntil(calendar.date(from: DateComponents(year: 2026, month: 12, day: 22, hour: 23))!, from: now, calendar: calendar), -1)

        // What the NAS sends for its bottom card and for Review's groups
        let side = try OneNASClient.decoder.decode(Sidebar.self, from: Data(#"""
            {"ai_ok": true, "version": "0.23.4", "disk": {"used": 5, "total": 10},
             "backup": {"state": "ok", "label": "Backed up", "day": "2026-12-22", "time": "03:10", "verified": {"ok": false, "at": null}}}
            """#.utf8))
        XCTAssertFalse(side.backup.isBad)
        XCTAssertEqual(side.backup.verified, BackupCheck(ok: false, at: nil))
        let off = try OneNASClient.decoder.decode(SidebarBackup.self, from: Data(#"{"state": "off", "label": "Not backed up"}"#.utf8))
        XCTAssertTrue(off.isBad)
        XCTAssertNil(off.verified)
        let groups = try OneNASClient.decoder.decode(SuggestionGroups.self, from: Data(#"""
            {"total": 4, "groups": [{"key": "Documents/Health", "n": 3, "avg_conf": 0.93, "examples": ["a.pdf"]}, {"key": "", "n": 1, "avg_conf": 0.5, "examples": []}]}
            """#.utf8))
        XCTAssertEqual(groups.groups.first?.avgConf, 0.93)
        XCTAssertEqual(FolderTile.icon(for: "Movies"), "film.fill")
        XCTAssertEqual(FolderTile.icon(for: "Something else"), "folder.fill")
    }

    func testLengthsReadAsTheWebAppWritesThem() {
        XCTAssertEqual(Words.length(6359), "1 h 45 min")            // cut to the minute, as the web cuts it, not rounded up to 46
        XCTAssertEqual(Words.length(2820), "47 min")
        XCTAssertEqual(Words.length(3600), "1 h 0 min")
        XCTAssertEqual(Words.length(40), "1 min")                   // the one place it parts from the web, which says "0 min"
        XCTAssertNil(Words.length(0))
        XCTAssertNil(Words.length(nil))
        XCTAssertNil(Words.length(.infinity))
    }

    func testALibraryShelfSaysWhatTheWebAppSays() {
        let show = LibCard(id: 1, grp: "g", kind: "show", title: "S", year: 2022, author: nil, rating: nil, n: 5, seen: 1, duration: 100, cover: 1)
        XCTAssertEqual(show.detail, "5 episodes")
        XCTAssertEqual(show.left, 4)
        XCTAssertFalse(show.isFinished)
        let film = LibCard(id: 2, grp: "g", kind: "movie", title: "M", year: 2019, author: nil, rating: nil, n: 1, seen: 1, duration: 6359, cover: 2)
        XCTAssertEqual(film.detail, "2019 · 1 h 45 min")
        XCTAssertTrue(film.isFinished)
        XCTAssertNil(film.left)
        let heard = LibCard(id: 3, grp: "g", kind: "audiobook", title: "B", year: 2023, author: "Ada Marsh", rating: nil, n: 3, seen: 0, duration: 270, cover: 3)
        XCTAssertEqual(heard.detail, "Ada Marsh")
        XCTAssertTrue(heard.isSquare)
        XCTAssertFalse(film.isSquare)

        // What was left part-way: a book's place is a share already, a film's needs its length
        let comic = LibGoing(id: 1, kind: "book", grp: "1", title: "Lantern Boy 01", series: "Lantern Boy", season: nil, episode: 1, author: nil, position: 0.334, duration: nil)
        XCTAssertEqual(comic.timeLeft, "33% read")
        XCTAssertEqual(comic.share ?? 0, 0.334, accuracy: 0.001)
        let next = LibGoing(id: 2, kind: "episode", grp: "t", title: "Low Water", series: "Tidewater", season: 1, episode: 2, author: nil, position: 0, duration: 20)
        XCTAssertEqual(next.timeLeft, "Next up")
        XCTAssertEqual(next.detail, "S1 E2 · Low Water")
        let begun = LibGoing(id: 3, kind: "movie", grp: "m", title: "Harbor Story", series: nil, season: nil, episode: nil, author: nil, position: 4740, duration: 6000)
        XCTAssertEqual(begun.timeLeft, "21 min left")
        XCTAssertEqual(begun.share ?? 0, 0.79, accuracy: 0.001)
        XCTAssertNil(begun.detail)

        XCTAssertEqual(LibraryListView.sorts(for: "books").map(\.key), ["title", "added", "year", "author"])
        XCTAssertEqual(LibraryListView.sorts(for: "movies").map(\.key), ["title", "added", "year", "rating"])
        XCTAssertEqual(LibraryListView.folder(for: "shows"), "TV Shows")
    }

    func testABookIsKeptAtThePlaceTheWebReaderKeepsItAt() {
        // An EPUB: the chapter and how far down it, in the web reader's words
        XCTAssertEqual(Reading.words(chapter: 3, part: 0.42101), "3:0.4210")
        XCTAssertEqual(Reading.words(chapter: 0, part: 0), "0:0.0000")
        var spot = Reading.spot("3:0.4210", chapters: 10)
        XCTAssertEqual(spot.chapter, 3)
        XCTAssertEqual(spot.part, 0.421, accuracy: 0.0001)
        spot = Reading.spot("", chapters: 10)                  // never opened
        XCTAssertEqual(spot.chapter, 0)
        XCTAssertEqual(spot.part, 0)
        spot = Reading.spot("12:7", chapters: 5)               // a book that has lost chapters since
        XCTAssertEqual(spot.chapter, 4)
        XCTAssertEqual(spot.part, 1)
        spot = Reading.spot("7", chapters: 9)                  // a page, from when it was a comic
        XCTAssertEqual(spot.chapter, 7)
        XCTAssertEqual(spot.part, 0)
        XCTAssertEqual(Reading.spot("x:y", chapters: 3).chapter, 0)
        XCTAssertEqual(Reading.spot("1:nan", chapters: 3).part, 0)
        // How far through the whole book that is: chapters count by their size
        XCTAssertEqual(Reading.share(sizes: [100, 300, 600], chapter: 1, part: 0.5, atEnd: false), 0.25, accuracy: 0.0001)
        XCTAssertEqual(Reading.share(sizes: [100, 300, 600], chapter: 2, part: 0.2, atEnd: false), 0.52, accuracy: 0.0001)
        XCTAssertEqual(Reading.share(sizes: [100, 300, 600], chapter: 2, part: 0.2, atEnd: true), 1)     // the foot of the last chapter
        XCTAssertEqual(Reading.share(sizes: [100, 300, 600], chapter: 1, part: 0.9, atEnd: true), 0.37, accuracy: 0.0001)
        XCTAssertEqual(Reading.share(sizes: [0, 0], chapter: 0, part: 0.5, atEnd: false), 0)
        XCTAssertEqual(Reading.share(sizes: [], chapter: 0, part: 0, atEnd: true), 0)
        // A comic or a PDF: the page, counted from nought, and the last page is the end
        XCTAssertEqual(Reading.page(place: "4", position: 0.9, done: false, of: 6), 4)
        XCTAssertEqual(Reading.page(place: "40", position: 0, done: false, of: 6), 5)
        XCTAssertEqual(Reading.page(place: nil, position: 0.5, done: false, of: 6), 3)       // told by an app that kept no page
        XCTAssertEqual(Reading.page(place: "", position: 0.5, done: false, of: 6), 3)
        XCTAssertEqual(Reading.page(place: "4", position: 0.9, done: true, of: 6), 0)        // read: it starts over
        XCTAssertEqual(Reading.page(place: "4", position: 0.9, done: false, of: 0), 0)
        XCTAssertEqual(Reading.share(page: 0, of: 6), 0)
        XCTAssertEqual(Reading.share(page: 2, of: 6), 1.0 / 3, accuracy: 0.0001)
        XCTAssertEqual(Reading.share(page: 5, of: 6), 1)
        XCTAssertEqual(Reading.share(page: 0, of: 1), 1)
        // The chapter as the NAS sends it, dressed for a phone
        let dressed = String(decoding: BookFetcher.dressed(Data("<!doctype html><html><head><style>x</style></head><body>Hi</body></html>".utf8), style: PageLook.sepia.style(size: 20)), as: UTF8.self)
        XCTAssertTrue(dressed.contains("width=device-width"))
        XCTAssertTrue(dressed.contains("<style>:root{--bg:#f6efdf;--fg:#3b3226;--fs:20px}html{background:#f6efdf}</style></head>"))
        XCTAssertEqual(PageLook.chosen("", dark: true), .dark)
        XCTAssertEqual(PageLook.chosen("", dark: false), .light)
        XCTAssertEqual(PageLook.chosen("sepia", dark: true), .sepia)
        XCTAssertEqual(BookFetcher.address("/api/library/epub/7/part/OEBPS/ch%201.xhtml")?.absoluteString, "onenas-book://book/api/library/epub/7/part/OEBPS/ch%201.xhtml")
    }

    func testATitlesPageSaysWhatTheWebAppSays() {
        func file(_ id: Int, season: Int? = nil, episode: Double? = nil, duration: Double? = nil, ext: String = ".mp4", position: Double = 0, done: Bool = false) -> LibFile {
            LibFile(id: id, title: "T\(id)", season: season, episode: episode, duration: duration, overview: nil, name: "f\(id)\(ext)", path: "x/f\(id)\(ext)", ext: ext,
                    size: 10, resolution: "1920×1080 (Full HD)", position: position, done: done)
        }
        func one(_ files: [LibFile], next: Int? = nil, year: Int? = 2021, rating: Double? = nil, n: Int? = nil, duration: Double? = nil) -> LibOne {
            LibOne(id: 1, kind: "movie", title: "X", year: year, author: nil, cover: 1, genres: [], overview: nil, files: files, next: next, rating: rating, n: n, seen: nil, duration: duration)
        }
        // A film: play, then resume with what's left, and a way back to the start
        let fresh = file(1, duration: 6000)
        XCTAssertEqual(LibraryOneView.verb(for: fresh, in: one([fresh]), tab: "movies"), "Play")
        XCTAssertNil(LibraryOneView.restart(in: one([fresh]), tab: "movies"))
        let begun = file(1, duration: 6000, position: 4740)
        XCTAssertEqual(LibraryOneView.verb(for: begun, in: one([begun]), tab: "movies"), "Resume · 21 min left")
        XCTAssertEqual(LibraryOneView.restart(in: one([begun]), tab: "movies")?.id, 1)
        // An episode: its season and number
        let second = file(7, season: 1, episode: 2, position: 30)
        XCTAssertEqual(LibraryOneView.verb(for: second, in: one([second]), tab: "shows"), "Resume S1 E2")
        XCTAssertNil(LibraryOneView.restart(in: one([second]), tab: "shows"))
        XCTAssertEqual(LibraryOneView.code(file(8, season: 0, episode: 3)), "Special 3")
        XCTAssertNil(LibraryOneView.code(file(9)))
        // An audiobook that's been begun, by this part or an earlier one
        let heard = file(1, done: true), part = file(2)
        XCTAssertEqual(LibraryOneView.verb(for: part, in: one([heard, part], next: 2), tab: "audiobooks"), "Carry on")
        XCTAssertEqual(LibraryOneView.restart(in: one([heard, part], next: 2), tab: "audiobooks")?.id, 1)
        XCTAssertEqual(LibraryOneView.verb(for: part, in: one([part]), tab: "audiobooks"), "Listen")
        XCTAssertEqual(LibraryOneView.next(in: one([heard, part], next: 2))?.id, 2)
        XCTAssertEqual(LibraryOneView.next(in: one([heard, part], next: 99))?.id, 1)
        // The books the NAS hands over to be read are read here; any other opens on its file's page
        let comic = file(3, ext: ".cbz", position: 0.34)
        XCTAssertEqual(LibraryOneView.verb(for: comic, in: one([comic]), tab: "books"), "Carry on · 34%")
        XCTAssertEqual(LibraryOneView.verb(for: file(4, ext: ".epub"), in: one([]), tab: "books"), "Read")
        XCTAssertEqual(LibraryOneView.verb(for: file(4, ext: ".pdf", position: 0.5), in: one([]), tab: "books"), "Carry on · 50%")
        XCTAssertEqual(LibraryOneView.verb(for: file(4, ext: ".mobi"), in: one([]), tab: "books"), "Open")
        XCTAssertFalse(Reading.reads(file(5, ext: ".cbr")))        // the NAS opens .cbz and no other comic
        XCTAssertTrue(Reading.reads(file(5, ext: ".EPUB")))
        XCTAssertEqual(file(4, ext: ".EPUB").type, "epub")
        // The facts under the name, in the web's order
        XCTAssertEqual(LibraryOneView.facts(one([fresh], rating: 7.44, duration: 6359), tab: "movies"), ["2021", "1 h 45 min", "★ 7.4", "1920×1080 (Full HD)"])
        XCTAssertEqual(LibraryOneView.facts(one([second, file(8, season: 1, episode: 3)], n: 2, duration: 100), tab: "shows"), ["2021", "2 episodes"])
        XCTAssertEqual(LibraryOneView.facts(one([heard, part], year: nil, n: 2, duration: 7200), tab: "audiobooks"), ["2 parts", "2 h 0 min"])
        XCTAssertEqual(LibraryOneView.spoken(["2021", "★ 7.4"]), "2021, rated 7.4 out of 10")
        XCTAssertEqual(LibraryOneView.markWords(all: false, tab: "shows"), "Mark as watched")
        XCTAssertEqual(LibraryOneView.markWords(all: false, tab: "books"), "Mark as finished")
        XCTAssertEqual(LibraryOneView.markWords(all: true, tab: "movies"), "Mark as not finished")
        // Seasons keep the NAS's order, specials and all
        let seasons = LibraryOneView.seasons([file(1, season: 0, episode: 1), file(2, season: 1, episode: 1), file(3, season: 1, episode: 2), file(4, season: 2, episode: 1)])
        XCTAssertEqual(seasons.map(\.number), [0, 1, 2])
        XCTAssertEqual(seasons[1].files.map(\.id), [2, 3])
        XCTAssertEqual(LibraryOneView.seasonNote(count: 3, left: 2), "3 episodes · 2 left")
        XCTAssertEqual(LibraryOneView.seasonNote(count: 3, left: 0), "3 episodes · watched")
        XCTAssertEqual(LibraryOneView.seasonNote(count: 1, left: 1), "1 episode")
    }

    func testHowFarTheNASIsWithAFileIsSaidInPlainWords() {
        XCTAssertEqual(FormatFacts.status("extracted"), "Read, waiting for its tags")
        XCTAssertEqual(FormatFacts.status("done", byVision: true), "Fully processed · text read by AI vision")
        XCTAssertEqual(FormatFacts.status(nil), "")
        XCTAssertEqual(FormatFacts.status("paused"), "paused")   // A word a newer NAS may send
    }
}
