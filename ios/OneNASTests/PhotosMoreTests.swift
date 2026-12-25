import XCTest
@testable import OneNAS

/// Pictures picked many at once and what can be done with them, what a smart album goes by, Live Photos
/// from the NAS's own folders, and copies handed to other apps. No server needed: the replies are made here.
final class PhotosMoreTests: XCTestCase {
    /// Answers each request as it's told to, and keeps what was asked and what was sent with it.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (URLRequest) -> (status: Int, body: String)>({ _ in (404, "") })
        static let asked = Locked<[String]>([])
        static let sent = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append((request.httpMethod ?? "") + " " + [url.path, url.query].compactMap { $0 }.joined(separator: "?"))
            if let body = Self.body(of: request) { Self.sent.value.append(body) }
            let reply = Self.answer.value(request)
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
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

    private func nas(_ answer: @escaping @Sendable (URLRequest) -> (status: Int, body: String) = { _ in (200, #"{"ok": true}"#) }) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        Told.sent.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// Somebody signed in to a NAS that's there, and takes what it's told.
    @MainActor private func session() -> Session {
        Session(signedInTo: nas { request in
            (200, request.url?.path == "/api/health" ? #"{"ok": true, "version": "0.24.0"}"# : #"{"ok": true}"#)
        })
    }

    @MainActor private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    /// What was sent, read back: in whatever order its parts were written.
    private func sent(_ i: Int = 0) throws -> NSDictionary {
        let body = try XCTUnwrap(Told.sent.value.indices.contains(i) ? Told.sent.value[i] : nil)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(body.utf8)) as? NSDictionary)
    }

    private let url = URL(string: "http://nas:8484/x")!

    /// A photo that Immich holds.
    private func immich(_ id: String, name: String = "", video: Bool = false) -> Shot {
        Shot(id: "i\(id)", home: .immich(id), name: name, isVideo: video, thumb: url, big: url)
    }

    /// A file on the NAS.
    private func file(_ id: Int, _ path: String = "Pictures/a.jpg", kind: String? = "image") -> Shot {
        let item = Item(id: id, path: path, name: (path as NSString).lastPathComponent, kind: kind)
        var shot = Shot(id: "n\(id)", home: .nas(id), name: item.name, isVideo: kind == "video", thumb: url, big: url)
        shot.file = item
        return shot
    }

    // ---------------------------------------------------------------- picking

    func testAHeadingPicksAllOfItsPicturesOrNone() {
        var picks = Picks()
        XCTAssertFalse(picks.on)
        picks.start(with: "a")
        XCTAssertTrue(picks.on)
        XCTAssertEqual(picks.ids, ["a"])
        let month = ["a", "b", "c"]
        XCTAssertEqual(picks.mark(month), .some)
        picks.tap(month)                                    // some were picked: now all are
        XCTAssertEqual(picks.mark(month), .yes)
        picks.tap("d")
        picks.tap(month)                                    // and then none of them, but what was picked elsewhere
        XCTAssertEqual(picks.mark(month), .no)
        XCTAssertEqual(picks.ids, ["d"])
        picks.tap("d")
        XCTAssertTrue(picks.on)                             // nothing picked is still picking
        picks.stop()
        XCTAssertFalse(picks.on)
    }

    func testWhatHasGoneIsPickedNoMore() {
        var picks = Picks()
        picks.keep(only: ["a"])
        XCTAssertFalse(picks.on)
        picks.start()
        picks.tap(["a", "b", "c"])
        picks.keep(only: ["b", "c", "z"])
        XCTAssertEqual(picks.ids, ["b", "c"])
        picks.letGo(["b"])                                  // picked since the NAS was asked: it stays
        XCTAssertEqual(picks.ids, ["c"])
        XCTAssertTrue(picks.on)
        picks.letGo(["c"])
        XCTAssertFalse(picks.on)                            // done with the last of them, it's over
    }

    func testWhatCanBeDoneIsUpToWhoseTheyAre() {
        let all = ShotPowers([file(1), file(2)], canEdit: true)
        XCTAssertTrue(all.files && all.changes && all.marks)
        XCTAssertFalse(all.takesOut)
        let looks = ShotPowers([file(1)], canEdit: false)   // an account that only looks: albums are every account's
        XCTAssertTrue(looks.files)
        XCTAssertFalse(looks.changes || looks.marks)
        let mixed = ShotPowers([file(1), immich("a")], canEdit: true)
        XCTAssertTrue(mixed.marks)
        XCTAssertFalse(mixed.files || mixed.changes)        // Immich's own aren't files of the NAS's
        let none = ShotPowers([], canEdit: true)
        XCTAssertFalse(none.files || none.changes || none.marks || none.takesOut)
        XCTAssertFalse(ShotPowers([file(1, "a.pdf", kind: "pdf")], canEdit: true).marks)
        // A page offers what can be done with any one on it
        let page = ShotPowers.anywhere(in: [immich("a"), file(1)], canEdit: true)
        XCTAssertTrue(page.files && page.changes && page.marks)
    }

    func testInSomebodyElsesAlbumOnlyTheAlbumCounts() {
        var shot = file(1)
        shot.inAlbum = AlbumFile(album: 7, item: shot.file!)
        let shut = AlbumPage.Info(id: 7, name: "Trip", mine: false), open = AlbumPage.Info(id: 7, name: "Trip", mine: false, othersAdd: true)
        let looks = ShotPowers([shot], canEdit: true, album: shut)
        XCTAssertFalse(looks.files || looks.changes || looks.marks || looks.takesOut)
        XCTAssertTrue(ShotPowers([shot], canEdit: false, album: open).takesOut)
        XCTAssertFalse(ShotPowers([file(1)], canEdit: true, album: AlbumPage.Info(id: 8, name: "Receipts", mine: true, smart: ["q": "receipt"])).takesOut)
        XCTAssertTrue(ShotPowers([file(1)], canEdit: true, album: AlbumPage.Info(id: 9, name: "Mine", mine: true)).takesOut)
    }

    // ---------------------------------------------------------------- what became of them

    func testMarkedMeansGoneOnlyWhereTheyreHidden() {
        let marked = ShotDeeds.News(what: .marked(true), ids: ["n1"]), back = ShotDeeds.News(what: .marked(false), ids: ["n1"])
        XCTAssertTrue(marked.isGone(.hide))
        XCTAssertFalse(marked.isGone(.blur))
        XCTAssertFalse(back.isGone(.hide))
        XCTAssertTrue(ShotDeeds.News(what: .gone, ids: ["n1"]).isGone(.show))
        XCTAssertFalse(ShotDeeds.News(what: .moved("Trips"), ids: ["n1"]).isGone(.hide))
        XCTAssertEqual(ShotDeeds.words(marked: 1, true, mode: .blur), "Marked as sensitive: it's blurred now")
        XCTAssertEqual(ShotDeeds.words(marked: 3, true, mode: .hide), "Marked 3 as sensitive: they're hidden now")
        XCTAssertEqual(ShotDeeds.words(marked: 3, false, mode: .hide), "Marked 3 as not sensitive")
    }

    func testAMovedPictureIsInItsNewFolder() {
        var shots = [file(1), file(2, "Pictures/b.jpg")]
        shots.change(["n2"]) { $0.move(to: "Trips/2026") }
        XCTAssertEqual(shots.compactMap(\.file?.path), ["Pictures/a.jpg", "Trips/2026/b.jpg"])
        shots.change(["n2"]) { $0.move(to: "") }
        XCTAssertEqual(shots[1].file?.path, "b.jpg")
        var video = file(3, "Pictures/c.mov", kind: "video")
        video.play = .file(video.file!)
        video.move(to: "Films")
        guard case .file(let item)? = video.play else { return XCTFail("It plays from where it was") }
        XCTAssertEqual(item.path, "Films/c.mov")
    }

    func testTheMapKeepsUpWithWhatWasDoneAtAPlace() {
        let pins = [MapPin(home: .file(1), lat: 1, lon: 1, name: "a.jpg", folder: "Pictures", kind: "image"), MapPin(home: .immich("x"), lat: 1, lon: 1)]
        XCTAssertEqual(pins.after(.init(what: .gone, ids: ["n1"]), .blur).map(\.id), ["ix"])
        XCTAssertEqual(pins.after(.init(what: .moved("Trips"), ids: ["n1"]), .blur).map(\.folder), ["Trips", ""])
        XCTAssertEqual(pins.after(.init(what: .marked(true), ids: ["ix"]), .blur).map(\.sensitive), [false, true])
        XCTAssertEqual(pins.after(.init(what: .marked(true), ids: ["ix"]), .hide).map(\.id), ["n1"])
        XCTAssertEqual(pins.after(.init(what: .changed, ids: ["n1"]), .hide), pins)
    }

    /// The NAS sends the map's files as they were for up to five minutes, and never says of Immich's pictures
    /// that they're marked.
    func testAnOldAnswerDoesNotPutBackOnTheMapWhatHasGone() {
        let now = Date.now, pins = [MapPin(home: .file(1), lat: 1, lon: 1), MapPin(home: .file(2), lat: 1, lon: 1), MapPin(home: .immich("x"), lat: 1, lon: 1)]
        var lately = MapNews()
        XCTAssertEqual(lately.puttingRight(pins, .blur, now: now), pins)
        lately.hear(.init(what: .gone, ids: ["n1"]), at: now)
        lately.hear(.init(what: .marked(true), ids: ["n2", "ix"]), at: now)
        let soon = lately.puttingRight(pins, .blur, now: now + 300)
        XCTAssertEqual(soon.map(\.id), ["n2", "ix"])
        XCTAssertEqual(soon.map(\.sensitive), [true, true])
        // An hour on, what the NAS says of its own files counts again: one may be back from the Trash
        let later = lately.puttingRight(pins, .blur, now: now + 3600)
        XCTAssertEqual(later.map(\.id), ["n1", "n2", "ix"])
        XCTAssertEqual(later.map(\.sensitive), [false, false, true])
        XCTAssertEqual(lately.puttingRight(pins, .hide, now: now + 3600).map(\.id), ["n1", "n2"])
    }

    /// Something goes to the Trash while the NAS is still putting together what's on the page.
    @MainActor func testAnAnswerFromBeforeAChangeIsAskedForAgain() async throws {
        let deeds = ShotDeeds()
        var asked = 0
        let got = try await deeds.latest {
            asked += 1
            if asked == 1 { deeds.noted() }
            return asked
        }
        XCTAssertEqual(got, 2)
        let next = try await deeds.latest {
            asked += 1
            return asked
        }
        XCTAssertEqual(next, 3)                             // nothing was done meanwhile: once will do
    }

    /// The viewer has a `ShotDeeds` of its own, which goes with it.
    @MainActor func testAPictureIsMarkedThoughTheViewerWasClosedAtOnce() async {
        let session = session()
        var heard: [ShotDeeds.News] = [], deeds: ShotDeeds? = ShotDeeds()
        weak let gone = deeds
        deeds?.mark([file(1), immich("a")], true, with: session) { heard.append($0) }
        deeds = nil
        await until { !heard.isEmpty }
        XCTAssertEqual(heard.first?.what, .marked(true))
        XCTAssertEqual(heard.first?.ids, ["n1", "ia"])
        XCTAssertEqual(Told.asked.value.filter { $0.hasSuffix("/sensitive") }, ["POST /api/items/1/sensitive", "POST /api/immich/asset/a/sensitive"])
        await until { gone == nil }
    }

    /// What was so already isn't sent again, and doesn't stay picked: there's nothing left to do about it.
    @MainActor func testWhatWasMarkedAlreadyIsDoneWithToo() async {
        let session = session(), deeds = ShotDeeds()
        var heard: [ShotDeeds.News] = [], was = file(2)
        was.sensitive = true
        deeds.mark([file(1), was], true, with: session) { heard.append($0) }
        await until { !heard.isEmpty }
        XCTAssertEqual(heard.first?.ids, ["n1", "n2"])
        XCTAssertEqual(Told.asked.value.filter { $0.hasSuffix("/sensitive") }, ["POST /api/items/1/sensitive"])
    }

    /// The viewer goes on when the picture that's open has gone.
    func testWhichPictureTheViewerGoesOnTo() {
        let all = ["a", "b", "c", "d"]
        XCTAssertEqual(PhotoViewer.next(after: "b", in: all, without: ["b"]), "c")
        XCTAssertEqual(PhotoViewer.next(after: "b", in: all, without: ["b", "c"]), "d")
        XCTAssertEqual(PhotoViewer.next(after: "d", in: all, without: ["d"]), "c")
        XCTAssertEqual(PhotoViewer.next(after: "d", in: all, without: ["c", "d"]), "b")
        XCTAssertNil(PhotoViewer.next(after: "b", in: all, without: Set(all)))
        XCTAssertNil(PhotoViewer.next(after: "z", in: all, without: ["z"]))
    }

    /// As many as went move up from the pages after, which come 120 at a time.
    func testNoPictureIsSkippedOnceOthersAreGone() {
        XCTAssertEqual(PhotosView.next(4, without: 0), 4)
        XCTAssertEqual(PhotosView.next(4, without: 1), 3)
        XCTAssertEqual(PhotosView.next(4, without: 120), 3)
        XCTAssertEqual(PhotosView.next(4, without: 121), 2)
        XCTAssertEqual(PhotosView.next(2, without: 900), 1)
    }

    // ---------------------------------------------------------------- what a smart album goes by

    func testASmartAlbumsRuleIsReadAndSentAsTheNASHasIt() {
        // The app reads "date_from" as "dateFrom"
        let rule = AlbumRule(["q": "beach", "kind": "image, video", "tag": "trip,2026", "dateFrom": "2026-06-01", "dateTo": "2026-08-31",
                              "docType": "invoice", "person": "3,5", "sort": "oldest", "ext": ".jpg", "folder": "Pictures/Trips"])
        XCTAssertEqual(rule.kinds, ["image", "video"])
        XCTAssertEqual(rule.people, [3, 5])
        XCTAssertEqual(rule.order, .oldest)
        XCTAssertEqual(rule.sent, ["q": "beach", "kind": "image,video", "tag": "trip,2026", "date_from": "2026-06-01", "date_to": "2026-08-31",
                                   "doc_type": "invoice", "person": "3,5", "sort": "oldest", "ext": ".jpg", "folder": "Pictures/Trips"])
        XCTAssertEqual(AlbumRule(rule.sent), rule)
        XCTAssertEqual(AlbumRule([:]).order, .newest)       // the NAS's own, for an album that doesn't say
    }

    func testARuleIsTakenOnlyWhenItLooksForSomething() {
        var rule = AlbumRule()
        rule.order = .largest
        XCTAssertTrue(rule.isEmpty)                         // an order alone would hold every file
        rule.words = "  "
        XCTAssertTrue(rule.isEmpty)
        rule.words = "receipt"
        XCTAssertTrue(rule.isFit)
        rule.tags = (0..<60).map { "tag\($0)" }             // the NAS would cut the list off in the middle of a tag
        XCTAssertTrue(rule.isTooLong)
        XCTAssertFalse(rule.isFit)
        rule.tags = []
        rule.from = Dates.day("2026-05-02")
        rule.to = Dates.day("2026-05-02")
        XCTAssertTrue(rule.isFit)                           // one day
        rule.to = Dates.day("2026-05-01")
        XCTAssertTrue(rule.isBackwards)
        XCTAssertFalse(rule.isFit)
    }

    /// "." and ".." are no folders to the NAS. It would leave them out, and the album hold every file there is.
    func testAFolderThatIsNoneIsNothingToLookFor() {
        var rule = AlbumRule()
        for none in [".", "..", "/", " ./ ", "/./.", "Bills/..", "../Bills", "Bills/../../Scans", "..old"] {
            rule.folder = none
            XCTAssertTrue(rule.isEmpty, none)
        }
        for (typed, read) in ["/Bills//2026/./": "Bills/2026", "Bills/../Scans": "Scans", "Bills/...and more": "Bills/...and more"] {
            rule.folder = typed
            XCTAssertEqual(rule.sent["folder"], read)
        }
    }

    /// An album that the web made for large files keeps its sizes when only its name is changed here.
    func testAnAlbumsSizesAreKept() {
        let rule = AlbumRule(["kind": "video", "sizeMin": "500", "sizeMax": "2000.5", "sort": "largest"])
        XCTAssertEqual(rule.sent, ["kind": "video", "size_min": "500", "size_max": "2000.5", "sort": "largest"])
        XCTAssertEqual(AlbumRule(rule.sent), rule)
        XCTAssertTrue(rule.isFit)
        // A size alone is something to look for. A smallest size of nothing isn't: that's every file there is
        XCTAssertTrue(AlbumRule(["size_min": "500"]).isFit)
        XCTAssertTrue(AlbumRule(["size_max": "5"]).isFit)
        XCTAssertFalse(AlbumRule(["size_min": "0"]).isFit)
        // Nothing can match, or the NAS couldn't read it
        XCTAssertFalse(AlbumRule(["size_min": "10", "size_max": "5"]).isFit)
        XCTAssertFalse(AlbumRule(["size_min": "big"]).isFit)
    }

    /// A NAS from before albums went by size drops it without a word: the app has to say what the album holds.
    func testASizeThatTheNASDidntKeepIsNoticed() {
        let rule = AlbumRule(["kind": "video", "size_min": "500"])
        XCTAssertFalse(rule.lostSize(in: ["kind": "video", "sizeMin": "500"]))
        XCTAssertTrue(rule.lostSize(in: ["kind": "video"]))
        XCTAssertFalse(AlbumRule(["kind": "video"]).lostSize(in: ["kind": "video"]))
    }

    func testASearchBecomesAnAlbum() {
        var search = FullSearch(SearchQuery(text: "beach", kind: "image", tag: "trip,2026", person: 3))
        XCTAssertEqual(AlbumRule(search).sent, ["q": "beach", "kind": "image", "tag": "trip,2026", "person": "3", "sort": "newest"])
        (search.ext, search.from, search.least) = ("jpg", "2026-06-01", "5")
        let rule = AlbumRule(search)
        XCTAssertEqual(rule.sent, ["q": "beach", "kind": "image", "tag": "trip,2026", "person": "3", "ext": "jpg", "date_from": "2026-06-01",
                                   "size_min": "5", "sort": "newest"])
        XCTAssertEqual(AlbumRule(FullSearch(SearchQuery(text: "beach", sort: .largest))).order, .largest)
        XCTAssertTrue(AlbumRule(FullSearch()).isEmpty)
    }

    func testARulesSizesAreSaidInMegabytes() {
        XCTAssertEqual(PhotoAlbumView.rules(["kind": "video", "sizeMin": "500", "size_max": "2000"]),
                       ["kind: video", "at least: 500 MB", "at most: 2000 MB"])
    }

    func testARuleIsSaidInWords() {
        let rule = ["person": "3,9", "category": "Bills,__none__", "sort": "name", "q": "beach, sand"]
        XCTAssertEqual(PhotoAlbumView.rules(rule, people: [3: "Anna"]), ["words: beach, sand", "category: Bills, uncategorized", "person: Anna, someone", "order: name"])
        XCTAssertEqual(PhotoAlbumView.rules(["q": "beach", "sort": "newest"]), ["words: beach"])
    }

    func testThereIsMoreToChooseThanWhatTheNASHasCounted() {
        let counted = [FacetRow(v: "Bills", n: 12), FacetRow(v: "A, B", n: 3), FacetRow(v: "__none__", n: 2)]
        let all = AlbumRuleLists.choices(counted: counted, all: ["Bills", "Travel", "__none__"]) { $0 == "__none__" ? "Uncategorized" : $0 }
        // One with a comma in it would reach the NAS as two
        XCTAssertEqual(all.map(\.value), ["Bills", "__none__", "Travel"])
        XCTAssertEqual(all.map(\.words), ["Bills", "Uncategorized", "Travel"])
        XCTAssertEqual(all.map(\.count), [12, 2, nil])
        XCTAssertEqual(AlbumRuleLists.choices(counted: nil, all: ["Travel"]) { $0 }.map(\.value), ["Travel"])
        // Among senders and tags the NAS takes "Acme, Inc." for one name, and only "Smith,John" for two
        let senders = [FacetRow(v: "Acme, Inc.", n: 9), FacetRow(v: "Smith,John", n: 4), FacetRow(v: "", n: 1)]
        XCTAssertEqual(AlbumRuleLists.choices(counted: senders, all: [], canHoldCommas: true) { $0 }.map(\.value), ["Acme, Inc."])
        let rule = AlbumRule(["tag": "bank, joint,2026", "correspondent": "Acme, Inc."])
        XCTAssertEqual(rule.tags, ["bank, joint", "2026"])
        XCTAssertEqual(rule.senders, ["Acme, Inc."])
        XCTAssertEqual(rule.sent["tag"], "bank, joint,2026")
        XCTAssertEqual(PhotoAlbumView.rules(["correspondent": "Acme, Inc.,Roofers"]), ["from: Acme, Inc., Roofers"])
    }

    /// From 0.23.18 on, what others put into an album that isn't one's own stays there, and the NAS doesn't say so.
    func testWhatOthersPutInAnAlbumStaysInIt() throws {
        func nas(_ version: String, owner: Bool) throws -> ServerConfig {
            try OneNASClient.decode(Data(#"{"version": "\#(version)", "me": {"name": "Sam", "role": "\#(owner ? "owner" : "editor")", "owner": \#(owner)}, "immich": false, "inbox": "", "categories": [], "thumb_exts": []}"#.utf8))
        }
        let theirs = AlbumPage.Info(id: 12, name: "Trip", mine: false, othersAdd: true), own = AlbumPage.Info(id: 13, name: "Trip", mine: true)
        XCTAssertFalse(theirs.mayTakeOutAll(on: try nas("0.23.18", owner: false)))
        XCTAssertTrue(theirs.mayTakeOutAll(on: try nas("0.23.17", owner: false)))
        XCTAssertTrue(theirs.mayTakeOutAll(on: try nas("0.23.18", owner: true)))
        XCTAssertTrue(own.mayTakeOutAll(on: try nas("0.23.18", owner: false)))
        XCTAssertEqual(FilesExtra.othersMay(on: try nas("0.23.18", owner: true)), "add files, and take out their own")
        XCTAssertEqual(FilesExtra.othersMay(on: try nas("0.23.17", owner: true)), "add and take out files")

        XCTAssertEqual(FilesExtra.takenOut(3, before: nil, after: nil), .init(words: "Took out 3"))
        XCTAssertEqual(FilesExtra.takenOut(3, before: 10, after: 7), .init(words: "Took out 3"))
        let some = FilesExtra.takenOut(3, before: 10, after: 8), none = FilesExtra.takenOut(1, before: 10, after: 10)
        XCTAssertEqual(some.words, "Took out 2")
        XCTAssertEqual(some.why, "1 file stays in the album: only the album's owner, or whoever put it there, can take a file out.")
        XCTAssertEqual(none.words, "Nothing was taken out")
        XCTAssertNotNil(none.why)
        // Somebody put more in meanwhile
        XCTAssertEqual(FilesExtra.takenOut(1, before: 10, after: 12).words, "Nothing was taken out")
    }

    func testAnAlbumIsMadeChangedAndSharedAsTheNASTakesIt() async throws {
        let c = nas { request in request.httpMethod == "POST" ? (200, #"{"ok": true, "id": 12}"#) : (200, #"{"ok": true, "added": 0}"#) }
        var rule = AlbumRule()
        rule.words = "receipt"
        let made = try await c.makeAlbum("Receipts", rule: rule)
        XCTAssertEqual(made, 12)
        XCTAssertEqual(try sent(0), ["name": "Receipts", "smart": ["q": "receipt", "sort": "newest"]])
        try await c.shareAlbum(12, with: [3, 4])
        XCTAssertEqual(try sent(1), ["users": [3, 4]])
        try await c.letOthersAdd(true, to: 12)
        XCTAssertEqual(try sent(2), ["others_add": true])
        // The picture on its front goes from there with it, and any other one doesn't
        try await c.takeOut([5, 6], of: 12, cover: 6)
        XCTAssertEqual(try sent(3), ["remove": [5, 6], "cover": NSNull()])
        try await c.takeOut([5], of: 12, cover: 6)
        XCTAssertEqual(try sent(4), ["remove": [5]])
        try await c.setCover(of: 12, to: nil)
        XCTAssertEqual(try sent(5), ["cover": NSNull()])
        XCTAssertEqual(Told.asked.value, ["POST /api/albums", "PUT /api/albums/12/share", "PUT /api/albums/12", "PUT /api/albums/12", "PUT /api/albums/12", "PUT /api/albums/12"])
    }

    func testARuleIsTriedAsTheAlbumWouldAsk() async throws {
        let c = nas { _ in (200, #"{"results": [{"id": 4, "path": "Pictures/a.jpg", "name": "a.jpg"}], "total": 31, "note": null}"#) }
        var rule = AlbumRule()
        rule.kinds = ["image", "video"]
        let found = try await c.matches(rule)
        XCTAssertEqual(found, Filing.Matches(matched: 31, sample: [.init(id: 4, path: "Pictures/a.jpg")]))
        let asked = try XCTUnwrap(Told.asked.value.first)
        XCTAssertTrue(asked.hasPrefix("GET /api/search?"))
        XCTAssertTrue(asked.contains("mode=keyword"))       // by words, not by meaning
        XCTAssertTrue(asked.contains("sort=newest"))
    }

    // ---------------------------------------------------------------- Live Photos and copies

    func testALivePhotoOnTheNASIsKnownByTheClipBesideIt() throws {
        let live: PhotoFacts = try OneNASClient.decode(Data(#"{"id": 4, "sensitive": false, "meta": {}, "live_id": 9}"#.utf8))
        XCTAssertEqual(live.liveId, 9)
        let still: PhotoFacts = try OneNASClient.decode(Data(#"{"id": 4, "meta": null}"#.utf8))
        XCTAssertNil(still.liveId)
        XCTAssertEqual(PhotoDetails.facts(for: file(4), extra: live).first?.detail, "Live Photo")
        XCTAssertTrue(LivePlayer.canMove(file(4, "Pictures/IMG_1.HEIC")))
        XCTAssertFalse(LivePlayer.canMove(file(4, "Pictures/scan.png")))
        XCTAssertFalse(LivePlayer.canMove(file(4, "Pictures/IMG_1.jpg", kind: "video")))
    }

    /// The timeline and the pictures a search finds say it themselves, so the mark is there before the
    /// photo is opened, and nothing more is asked. A page can be short, or empty, with more after it.
    @MainActor func testALivePhotoOnTheNASIsMarkedInTheTimeline() async throws {
        let c = nas { asked in
            asked.url?.path == "/api/photos/nas" ? (200, #"""
                {"items": [{"id": 4, "path": "Pictures/a.heic", "name": "a.heic", "kind": "image", "size": 1, "taken": null, "sensitive": null, "live_id": 9},
                           {"id": 5, "path": "Pictures/b.heic", "name": "b.heic", "kind": "image", "size": 1, "taken": null, "sensitive": null}], "next": 7}
                """#) : (200, #"{"id": 5, "meta": {}, "live_id": 12}"#)
        }
        var feed = PhotoFeed(nil)
        feed.nas = true
        let page = try await c.shots(feed)
        XCTAssertEqual(page.next, 7)
        XCTAssertEqual(page.shots.map(\.isLive), [true, false])
        let live = LivePlayer()
        XCTAssertEqual(live.clip(of: page.shots[0], on: c), c.fileURL(9))
        await live.learn(page.shots[0], from: c)
        XCTAssertEqual(Told.asked.value.count, 1, "it's known already")
        // An older NAS says so only on the photo's own page
        XCTAssertNil(live.clip(of: page.shots[1], on: c))
        await live.learn(page.shots[1], from: c)
        XCTAssertEqual(live.clip(of: page.shots[1], on: c), c.fileURL(12))
        let found = c.shot(Item(id: 6, path: "Pictures/c.heic", name: "c.heic", kind: "image", liveId: 13))
        XCTAssertEqual(found.liveFile, 13)
        XCTAssertNil(live.taken[page.shots[1].id], "the timeline goes by the day itself")
        XCTAssertNil(c.shot(Item(id: 7, path: "Pictures/c.mov", name: "c.mov", kind: "video", liveId: 13)).liveFile)
    }

    /// A photo that a phone sent to the NAS has a file from that day. One that a search found, or that's in an
    /// album, comes with that day: the one over the picture is asked for.
    @MainActor func testTheDayOverAPhotoIsTheOneItWasTaken() async throws {
        let c = nas { _ in (200, #"{"id": 5, "meta": {"exif:DateTimeOriginal": "2019-05-03T18:20:00"}, "live_id": 12}"#) }
        let sent = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-12-24T10:00:00Z"))
        let live = LivePlayer(), shot = c.shot(Item(id: 5, path: "Pictures/b.heic", name: "b.heic", kind: "image", mtime: sent))
        XCTAssertEqual(shot.taken, sent)
        await live.learn(shot, from: c)
        XCTAssertEqual(live.taken[shot.id], Dates.parse("2019-05-03T18:20:00"))
        XCTAssertEqual(live.clip(of: shot, on: c), c.fileURL(12))
        await live.learn(shot, from: c)
        XCTAssertEqual(Told.asked.value.count, 1)
        // A Live Photo and a video have a day to ask for as well, and nothing else
        let moving = c.shot(Item(id: 6, path: "a.heic", name: "a.heic", kind: "image", mtime: sent, liveId: 9)), film = c.shot(Item(id: 7, path: "a.mov", name: "a.mov", kind: "video", mtime: sent))
        await live.learn(moving, from: c)
        await live.learn(film, from: c)
        XCTAssertEqual([moving, film].compactMap { live.taken[$0.id] }.count, 2)
        XCTAssertEqual(live.clip(of: moving, on: c), c.fileURL(9))
    }

    func testAHeldVideoIsPlayedFromWhereItCanBeHad() {
        let c = nas()
        XCTAssertEqual(LivePlayer.video(immich("a1", video: true), on: c).path, "/api/immich/video/a1")
        var shot = file(3, "Pictures/c.mov", kind: "video")
        XCTAssertEqual(LivePlayer.video(shot, on: c).path, "/api/file/3")
        shot.inAlbum = AlbumFile(album: 7, item: shot.file!)        // the file itself may not be this account's
        XCTAssertEqual(LivePlayer.video(shot, on: c).path, "/api/albums/7/file/3")
    }

    /// SwiftUI may count a finger lifted off a picture as a tap, before the app has heard of it or just after.
    @MainActor func testTheEndOfAHoldIsNoTap() {
        let live = LivePlayer()
        XCTAssertFalse(live.isEndOfHold())
        live.finger(true)
        XCTAssertTrue(live.isEndOfHold())
        XCTAssertFalse(live.isEndOfHold())                  // it was never heard to be lifted: one tap is lost, and no more
        live.finger(true)
        live.finger(false)
        XCTAssertTrue(live.isEndOfHold())
    }

    func testACopyFromImmichIsNamedForWhatCame() {
        XCTAssertEqual(ShotCopy.name(immich("a", name: "IMG_0068.HEIC"), ending: "jpg"), "IMG_0068.jpg")
        XCTAssertEqual(ShotCopy.name(immich("a"), ending: "webp"), "Photo.webp")
        XCTAssertEqual(ShotCopy.name(immich("a", video: true), ending: "mov"), "Video.mov")
        XCTAssertEqual(ShotCopy.ending(of: Data([0xFF, 0xD8, 0xFF, 0xE0])), "jpg")
        XCTAssertEqual(ShotCopy.ending(of: Data("RIFF....WEBPVP8 ".utf8)), "webp")
        XCTAssertEqual(ShotCopy.ending(of: Data([0, 0, 0, 0x14]) + Data("ftypqt  ".utf8)), "mov")
        XCTAssertEqual(ShotCopy.ending(of: Data([0, 0, 0, 0x18]) + Data("ftypheic".utf8)), "heic")
        XCTAssertEqual(ShotCopy.ending(of: Data([0, 0, 0, 0x18]) + Data("ftypisom".utf8)), "mp4")
        XCTAssertNil(ShotCopy.ending(of: Data("<html>".utf8)))
        XCTAssertNil(ShotCopy.ending(of: Data()))
    }

    /// The share sheet draws at its top what it's given.
    @MainActor func testTheShareSheetDoesNotDrawABlurredPicture() async throws {
        let session = session(), deeds = ShotDeeds()
        var blurred = immich("a", name: "IMG_0068.HEIC")
        blurred.sensitive = true
        deeds.share([blurred, immich("b", name: "IMG_0069.HEIC")], with: session)
        await until { deeds.handing != nil }
        let copies = try XCTUnwrap(deeds.handing).copies
        XCTAssertEqual(copies.map(\.isVeiled), [true, false])
        let copy = VeiledCopy(copies[0].file), sheet = UIActivityViewController(activityItems: [copy], applicationActivities: nil)
        let about = try XCTUnwrap(copy.activityViewControllerLinkMetadata(sheet))
        XCTAssertEqual(about.title, "IMG_0068.jpg")
        XCTAssertNotNil(about.iconProvider)
        XCTAssertNil(about.imageProvider)
        XCTAssertNil(about.originalURL ?? about.url)        // from a file's address iOS draws the file
        // And it's the picture that's shared
        XCTAssertEqual(copy.activityViewControllerPlaceholderItem(sheet) as? URL, copies[0].file)
        XCTAssertEqual(copy.activityViewController(sheet, itemForActivityType: .airDrop) as? URL, copies[0].file)
    }

    // ---------------------------------------------------------------- searching by what's in them

    func testTheOwnerIsToldHowPictureSearchStands() {
        func state(on: Bool = true, ready: Bool = true, downloading: Bool = false, percent: Int? = nil, left: Int? = nil) -> PictureSearchState {
            PictureSearchState(on: on, ready: ready, downloading: downloading, percent: percent, error: nil, left: left, bytes: 300_000_000)
        }
        XCTAssertNil(PictureSearchNote.words(for: state(left: 0), notNow: false))
        XCTAssertEqual(PictureSearchNote.words(for: state(left: 1), notNow: true), "Learning what's in your photos: 1 to go. Search finds the ones done so far.")
        XCTAssertNotNil(PictureSearchNote.words(for: state(on: false, ready: false), notNow: false))
        XCTAssertNil(PictureSearchNote.words(for: state(on: false, ready: false), notNow: true))
        // It was turned on: "Not now" was about before
        XCTAssertEqual(PictureSearchNote.words(for: state(ready: false, downloading: true, percent: 40), notNow: true), "Downloading the part that recognizes pictures… 40%")
    }

    func testAnAlbumSaysWhatThoseItIsSharedWithSee() {
        XCTAssertTrue(AlbumShareSheet.words(smart: false).hasSuffix("even ones outside their own folders."))
        XCTAssertTrue(AlbumShareSheet.words(smart: true).hasSuffix("only what they can open themselves."))
    }

    // ---------------------------------------------------------------- a picture that never comes

    func testAPictureThatCannotBeShownSaysWhy() {
        // The web app's own line for a photo Immich hasn't drawn yet
        XCTAssertEqual(NoPicture.words(immich: true, reachable: true), "Immich hasn't made a preview for this yet.")
        XCTAssertEqual(NoPicture.words(immich: false, reachable: true), "The NAS has no picture of this to show.")
        // A NAS that's away isn't Immich's doing
        XCTAssertFalse(NoPicture.words(immich: true, reachable: false).contains("Immich"))
    }
}
