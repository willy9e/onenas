import XCTest
import UIKit
@testable import OneNAS

/// The client against a real OneNAS: ios/dev/test_server.py, which the simulator reaches at
/// localhost:8484. Each test is skipped when that server isn't running.
final class ServerTests: XCTestCase {
    static let base = URL(string: ProcessInfo.processInfo.environment["ONENAS_TEST_URL"] ?? "http://localhost:8484")!
    static let password = "Correct-Horse-42-Battery"       // the test server's, from test_server.py
    static let signedIn = Locked<String?>(nil)

    /// A client that's signed in. One sign-in serves every test: wrong passwords and many sign-ins lock an address out.
    func client() async throws -> OneNASClient {
        let c = OneNASClient(base: Self.base, token: Self.signedIn.value)
        do {
            _ = try await c.health()
        } catch {
            throw XCTSkip("The test server isn't running at \(Self.base): python ios/dev/test_server.py")
        }
        if c.token == nil {
            try await c.login(password: Self.password)
            Self.signedIn.value = c.token
        }
        return c
    }

    /// The one sign-in is given back, so runs don't pile up among the browsers signed in.
    override class func tearDown() {
        if let token = signedIn.value {
            let c = OneNASClient(base: base, token: token), done = DispatchSemaphore(value: 0)
            Task.detached { await c.logout(); done.signal() }
            _ = done.wait(timeout: .now() + 5)
            signedIn.value = nil
        }
        super.tearDown()
    }

    func testHealthAndSignInState() async throws {
        let c = try await client()
        let h = try await c.health()
        XCTAssertTrue(h.ok)
        XCTAssertFalse(h.version.isEmpty)
        let s = try await OneNASClient(base: Self.base).authState()
        XCTAssertFalse(s.needsPassword)
        XCTAssertEqual(s.signedIn, false)
    }

    func testWithoutASessionItSaysSo() async throws {
        _ = try await client()
        do {
            _ = try await OneNASClient(base: Self.base).config()
            XCTFail("config came back without signing in")
        } catch {
            XCTAssertEqual(error as? APIError, .notSignedIn)
        }
    }

    func testNothingThere() async {
        do {
            _ = try await OneNASClient(base: URL(string: "http://localhost:9")!).health()
            XCTFail("something answered on port 9")
        } catch {
            guard case .unreachable = error as? APIError else { return XCTFail("\(error)") }
        }
    }

    func testConfigAndHome() async throws {
        let c = try await client()
        let cfg = try await c.config()
        XCTAssertTrue(cfg.me.owner)
        XCTAssertFalse(cfg.categories.isEmpty)
        XCTAssertTrue(cfg.thumbExts.contains(".pdf"))
        let side = try await c.sidebar()
        XCTAssertEqual(side.version, cfg.version)
        XCTAssertEqual(side.disk?.total, 16_000_000_000_000)
        let due = try await c.deadlines()
        XCTAssertTrue(due.contains { $0.name.contains("Northwind") || ($0.title ?? "").contains("Northwind") }, "\(due)")
        XCTAssertEqual(due.map(\.daysLeft), due.map(\.daysLeft).sorted())
        let groups = try await c.suggestionGroups()
        // The dentist's scan. An older NAS also offers to file the two audiobooks' four files under Music by their tags.
        XCTAssertTrue([1, 5].contains(groups.total), "\(groups.total)")
        let recent = try await c.recent(limit: 5)
        XCTAssertEqual(recent.count, 5)
    }

    func testBrowse() async throws {
        let c = try await client()
        let top = try await c.browse()
        XCTAssertTrue(top.folders.map(\.name).contains("Documents"))
        XCTAssertTrue(top.folders.map(\.name).contains("Empty folder"))
        let home = try await c.browse("Documents/Home")
        XCTAssertEqual(Set(home.files.map(\.name)), ["Home insurance policy.pdf", "Paint colors.txt", "Measurements & notes #1.csv"])
        let it = try await c.item(home.files[0].id)
        XCTAssertEqual(it.id, home.files[0].id)
        XCTAssertNotNil(it.mtime)
    }

    func testSearch() async throws {
        let c = try await client()
        let r = try await c.search(SearchQuery(text: "electric"))
        XCTAssertTrue(r.results.contains { $0.name.contains("Northwind") }, "\(r.results.map(\.name))")
        let pdfs = try await c.search(SearchQuery(folder: "Bills", sort: .name))
        XCTAssertEqual(pdfs.total, 2)
        let f = try await c.facets(SearchQuery())
        XCTAssertFalse(f.kind.isEmpty)
        let s = try await c.suggest("sour")
        XCTAssertTrue(s.files.contains { $0.name == "Sourdough.md" }, "\(s.files.map(\.name))")
    }

    /// Tags add up on the NAS too: what it counts beside a tag, with one already picked, is how
    /// many files picking that one as well leaves. And its smallest-first order.
    func testTagsNarrowTogether() async throws {
        let c = try await client()
        var q = SearchQuery(tag: "bill", sort: .smallest)
        let bills = try await c.search(q)
        XCTAssertGreaterThan(bills.total, 1)
        let sizes = bills.results.map { $0.size ?? 0 }
        XCTAssertEqual(sizes, sizes.sorted())
        let water = try await c.facets(q).tag.first { $0.v == "water" }
        q.tags = ["bill", "water"]
        let both = try await c.search(q)
        XCTAssertEqual(both.total, try XCTUnwrap(water).n)
        XCTAssertLessThan(both.total, bills.total)
        XCTAssertTrue(both.results.allSatisfy { Set(["bill", "water"]).isSubset(of: Set($0.tags ?? [])) })
    }

    func testAFilesBytesAndThumbnail() async throws {
        let c = try await client()
        let home = try await c.browse("Documents/Home")
        let txt = try XCTUnwrap(home.files.first { $0.name == "Paint colors.txt" })
        let text = String(decoding: try await c.data(c.fileURL(txt.id)), as: UTF8.self)
        let table = String(decoding: try await c.data(c.fileURL(try XCTUnwrap(home.files.first { $0.type == "csv" }).id)), as: UTF8.self)
        let photos = try await c.browse("Photos/2026").files
        XCTAssertTrue(text.contains("Hale Navy"))
        // a name with & and # in it
        XCTAssertTrue(table.hasPrefix("room,"))
        let photo = try XCTUnwrap(photos.first)
        let thumb = try await c.data(c.thumbURL(photo.id, large: true))
        XCTAssertNotNil(UIImage(data: thumb), "iOS should read the thumbnail (WebP)")
        // a piece of a file, as the video player asks
        var part = c.authorized(c.fileURL(txt.id))
        part.setValue("bytes=0-6", forHTTPHeaderField: "Range")
        let (data, reply) = try await URLSession(configuration: OneNASClient.configuration()).data(for: part)
        XCTAssertEqual((reply as? HTTPURLResponse)?.statusCode, 206)
        XCTAssertEqual(String(decoding: data, as: UTF8.self), "Kitchen")
    }

    func testChangingFiles() async throws {
        let c = try await client()
        let name = "Test \(UUID().uuidString.prefix(8))"
        let made = try await c.newFolder(in: "Empty folder", name: name)
        XCTAssertEqual(made.path, "Empty folder/\(name)")
        do {
            try await c.newFolder(in: "Empty folder", name: name)
            XCTFail("made the same folder twice")
        } catch {
            guard case .server(status: 409, _) = error as? APIError else { return XCTFail("\(error)") }
        }
        let first = try await c.upload(Data("one".utf8), name: "note & more #1.txt", to: made.path)
        XCTAssertEqual(first.path, "\(made.path)/note & more #1.txt")
        let second = try await c.upload(Data("two".utf8), name: "note & more #1.txt", to: made.path)
        XCTAssertNotEqual(second.path, first.path, "a taken name gets (2)")
        XCTAssertTrue(second.path.contains("(2)"))

        // Browse shows them after the next scan
        var files: [Item] = []
        for _ in 0..<30 where files.count < 2 {
            try await Task.sleep(for: .seconds(1))
            files = try await c.browse(made.path).files
        }
        XCTAssertEqual(files.count, 2)
        let one = try XCTUnwrap(files.first { $0.name == "note & more #1.txt" })
        let renamed = try await c.rename(item: one.id, to: "renamed \(name).txt")
        XCTAssertEqual(renamed.path, "\(made.path)/renamed \(name).txt")
        let moved = try await c.move(items: [one.id], to: "Empty folder")
        XCTAssertEqual(moved.moved, 1)
        let gone = try await c.trash(items: [one.id], folders: [made.path])
        XCTAssertEqual(gone.trashed, 2, "\(gone.errors)")
        await Self.forget(name, on: c)
    }

    /// Takes what a test made out of the Trash for good, so a run leaves the NAS as it found it.
    static func forget(_ tag: String, on c: OneNASClient) async {
        guard let trash = try? await c.trashList() else { return }
        let mine = trash.items.filter { $0.from.contains(tag) || $0.path.contains(tag) }.map(\.path)
        if !mine.isEmpty { try? await c.deleteForever(mine) }
    }

    /// The same for a file still in its folder: into the Trash once the NAS has listed it, then out of that.
    static func remove(_ tag: String, from folder: String, on c: OneNASClient) async {
        for _ in 0..<20 {
            if let files = try? await c.browse(folder).files.filter({ $0.name.contains(tag) }), !files.isEmpty {
                _ = try? await c.trash(items: files.map(\.id))
                break
            }
            try? await Task.sleep(for: .milliseconds(500))
        }
        await Self.forget(tag, on: c)
    }

    func testSendingWithADeviceKey() async throws {
        let c = try await client()
        let key = try await c.makeDeviceKey(name: "Test iPhone", folder: "Inbox")
        // The NAS keeps twenty keys an account: one left behind by every run would fill it
        addTeardownBlock { try? await c.removeDeviceKey(key.id) }
        XCTAssertTrue(key.key.hasPrefix("on_"))
        XCTAssertEqual(key.folder, "Inbox")
        // with the key alone, no session
        let tag = String(UUID().uuidString.prefix(6))
        let sent = try await OneNASClient(base: Self.base).send(Data("from the share sheet".utf8), name: "shared \(tag).txt", key: key.key)
        XCTAssertTrue(sent.ok)
        addTeardownBlock { await Self.remove("shared \(tag)", from: "Inbox", on: c) }
        do {
            try await OneNASClient(base: Self.base).send(Data("x".utf8), name: "x.txt", key: "on_wrong")
            XCTFail("a wrong key was taken")
        } catch {
            XCTAssertEqual(error as? APIError, .notSignedIn)
        }
    }

    func testPhotos() async throws {
        let c = try await client()
        let nas = try await c.nasPhotos()
        // 24 photographs, and a show's poster and an audiobook's cover, which are pictures too
        XCTAssertEqual(nas.items.filter { $0.kind == "image" }.count, 26)
        // Two films and five episodes
        XCTAssertEqual(nas.items.filter { $0.kind == "video" }.count, 7)
        XCTAssertNotNil(nas.items[0].taken)
        guard try await c.config().immich else { return }
        let page = try await c.photoTimeline()
        XCTAssertTrue(page.enabled)
        XCTAssertFalse(page.items.isEmpty)
        XCTAssertNotNil(page.next)
        let preview = try await c.data(c.immichThumbURL(page.items[0].id, preview: true))
        XCTAssertNotNil(UIImage(data: preview))
        let found = try await c.photoSearch("hills")
        XCTAssertFalse(found.results.isEmpty)
    }

    func testMusic() async throws {
        let c = try await client()
        let all = try await c.albums()
        // Two records of four songs, and the two audiobooks, which are audio with an artist and an album as well
        XCTAssertEqual(all.albums.count, 4)
        XCTAssertEqual(all.tracks, 12)
        let album = try XCTUnwrap(all.albums.first { $0.artist == "Mira Vale" })
        let tracks = try await c.tracks(artist: album.artist, album: album.album)
        XCTAssertEqual(tracks.count, 4)
        XCTAssertNotNil(tracks[0].title)
        let recent = try await c.recentAlbums()
        XCTAssertFalse(recent.isEmpty)
        _ = try await c.playlists()
    }

    func testVideo() async throws {
        let c = try await client()
        let movies = try await c.browse("Movies").files
        let mp4 = try XCTUnwrap(movies.first { $0.type == "mp4" })
        let mkv = try XCTUnwrap(movies.first { $0.type == "mkv" })
        let plain = try await c.playInfo(mp4.id)
        XCTAssertEqual(plain.video?.height, 720)
        let info = try await c.playInfo(mkv.id)
        XCTAssertEqual(info.kind, "video")
        let s = try await c.startPlay(mkv.id)
        let list = String(decoding: try await c.data(c.playlistURL(s)), as: UTF8.self)
        XCTAssertTrue(list.hasPrefix("#EXTM3U"), list)
        try await c.keepPlaying(s.session, paused: true)
        try await c.keepPlaying(s.session, stop: true)
    }

    /// The NAS's settings pages: read, change one and put it back, an account, a link, the sessions.
    func testNASSettings() async throws {
        let c = try await client()
        let before = try await c.nasSettings()
        XCTAssertGreaterThan(before.values.count, 50)
        let days = Int(before.values["trash_days"]?.number ?? 30)
        let after = try await c.save(settings: ["trash_days": .i(days + 1), "categories": .strings((before.values["categories"]?.list ?? []) + ["iOS test"])])
        XCTAssertEqual(after.values["trash_days"], .i(days + 1))
        XCTAssertTrue(after.values["categories"]?.list.contains("iOS test") == true)
        XCTAssertEqual(after.values["immich_api_key"]?.isSet, before.values["immich_api_key"]?.isSet)
        _ = try await c.save(settings: ["trash_days": .i(days), "categories": .strings(before.values["categories"]?.list ?? [])])

        let docs = try await c.browse("Bills/Utilities")
        let file = try XCTUnwrap(docs.files.first)
        let was = try await c.item(file.id)
        let edited1 = try await c.edit(item: file.id, ["title": "An iOS title", "tags": ["ios", "Test"], "expires": "2027-03-04", "amount": "12.50"])
        XCTAssertEqual(edited1.title, "An iOS title")
        XCTAssertEqual(edited1.tags, ["ios", "test"])
        XCTAssertEqual(edited1.amount, 12.5)
        XCTAssertNotNil(edited1.expires)
        XCTAssertEqual(edited1.locked, true)
        _ = try await c.edit(item: file.id, ["title": .s(was.title ?? ""), "tags": .strings(was.tags ?? []), "expires": was.expires.map { .s(ISO8601DateFormatter.string(from: $0, timeZone: .current, formatOptions: [.withFullDate])) } ?? .null,
                                          "amount": was.amount.map(J.d) ?? .null])
        let back = try await c.item(file.id)
        XCTAssertEqual(back.amount, was.amount)
        XCTAssertEqual(back.expires, was.expires)

        let s = try await c.security()
        XCTAssertFalse(s.twofa)
        XCTAssertTrue(s.sessions.contains { $0.current })

        let name = "ios-\(Int.random(in: 1000...9999))"
        try await c.addAccount(name: name, password: "Violet-Kettle-91-Lantern", role: "viewer", folders: ["Documents"])
        let made = try await c.accounts().first { $0.name == name }
        let account = try XCTUnwrap(made)
        try await c.editAccount(account.id, ["role": "editor", "disabled": true])
        let edited = try await c.accounts().first { $0.id == account.id }
        XCTAssertEqual(edited?.role, "editor")
        XCTAssertEqual(edited?.disabled, true)
        try await c.deleteAccount(account.id)

        let addons = try await c.addons()
        XCTAssertFalse(addons.addons.isEmpty)

        let link = try await c.share(path: "Documents", days: 1)
        XCTAssertNotNil(link.url)
        let shares = try await c.shares()
        let mine = try XCTUnwrap(shares.first { $0.path == "Documents" && $0.live })
        try await c.endShare(mine.id)
        let up = try await c.makeUploadLink(folder: "Inbox", title: "Send files", days: 1)
        XCTAssertNotNil(up.url)
        for l in try await c.uploadLinks() where l.live { try await c.endUploadLink(l.id) }
    }

    /// The pages beyond files: each reply has to decode, and a round trip through albums and the Trash.
    func testMorePages() async throws {
        let c = try await client()
        _ = try await c.suggestions()
        let tasks = try await c.tasks()
        XCTAssertFalse(tasks.tasks.isEmpty)
        let lib = try await c.library()
        XCTAssertEqual(lib.counts.movies, 2)
        let movies = try await c.libraryList("movies")
        XCTAssertEqual(movies.items.count, 2)
        let one = try await c.libraryOne("movies", id: movies.items[0].id)
        XCTAssertEqual(one.files.count, 1)
        XCTAssertEqual(one.n, 1)
        XCTAssertEqual([lib.counts.shows, lib.counts.books, lib.counts.audiobooks], [1, 4, 2])
        // A show: its seasons' episodes in order, and what the files beside it say about it
        let shows = try await c.libraryList("shows", genre: "Mystery")
        XCTAssertEqual(shows.genres, ["Drama", "Mystery"])
        let show = try await c.libraryOne("shows", id: try XCTUnwrap(shows.items.first).id)
        XCTAssertEqual(show.title, "Tidewater")
        XCTAssertEqual(show.rating, 8.1)
        XCTAssertEqual(show.n, 5)
        XCTAssertEqual(LibraryOneView.seasons(show.files).map { $0.files.count }, [3, 2])
        XCTAssertEqual(show.files.first?.overview?.isEmpty, false)
        let none = try await c.libraryList("shows", genre: "Western")
        XCTAssertTrue(none.items.isEmpty)
        // An audiobook that's one long file has its chapters inside it
        let heard = try await c.libraryList("audiobooks", sort: "author")
        XCTAssertEqual(heard.items.map(\.n), [3, 1])
        let chapters = try await c.playInfo(heard.items[1].id).chapters ?? []
        XCTAssertEqual(chapters.map(\.label), ["Casting Off", "The Middle Watch", "Landfall"])
        XCTAssertEqual(chapters.map(\.at), [0, 60, 120])
        let books = try await c.libraryList("books")
        XCTAssertEqual(Set(books.items.compactMap(\.title)), ["Field Guide to Tides", "Lantern Boy 01", "Lantern Boy 02", "The Quiet Shore"])
        let comic = try await c.comic(try XCTUnwrap(books.items.first { $0.title == "Lantern Boy 02" }).id)
        XCTAssertEqual(comic.pages, 6)
        // A book to read: its chapters in order with their sizes and its contents, a chapter as
        // the NAS dresses it, and the place kept in the web reader's words
        let novel = try XCTUnwrap(books.items.first { $0.title == "The Quiet Shore" })
        let epub = try await c.epub(novel.id)
        XCTAssertEqual(epub.chapters.count, epub.sizes.count)
        XCTAssertGreaterThan(epub.chapters.count, 1)
        XCTAssertFalse(epub.toc.isEmpty)
        XCTAssertTrue(epub.chapters[0].hasPrefix("/api/library/epub/\(novel.id)/part/"))
        let chapter = try await c.data(try XCTUnwrap(URL(string: c.base.absoluteString + epub.chapters[0])))
        XCTAssertTrue(String(decoding: chapter, as: UTF8.self).contains("</head>"))
        try await c.reading(novel.id, position: 0.25, place: Reading.words(chapter: 1, part: 0.5))
        var read = try await c.libraryOne("books", id: novel.id)
        var kept = try XCTUnwrap(read.files.first)
        XCTAssertEqual(kept.place, "1:0.5000")
        XCTAssertEqual(kept.position, 0.25, accuracy: 0.0001)
        XCTAssertFalse(kept.done)
        try await c.reading(novel.id, position: 1, place: "2:0.9000")          // the foot of the last chapter
        read = try await c.libraryOne("books", id: novel.id)
        kept = try XCTUnwrap(read.files.first)
        XCTAssertTrue(kept.done)
        try await c.act("/api/library/progress/\(novel.id)", method: "PUT", ["forget": .b(true)])
        // A PDF's pages, and a picture of one
        let guide = try XCTUnwrap(books.items.first { $0.title == "Field Guide to Tides" })
        let leaves = try await c.pdfPages(guide.id)
        XCTAssertGreaterThan(leaves.pages.count, 0)
        let drawn = try await c.data(c.pdfPageURL(guide.id, page: 0, width: 300))
        XCTAssertEqual(UIImage(data: drawn)?.size.width, 300)
        let stats = try await c.stats()
        XCTAssertGreaterThan(stats.totals.n, 0)
        _ = try await c.backups()
        _ = try await c.drives()
        let rot = try await c.integrity()
        XCTAssertGreaterThanOrEqual(rot.files, rot.checked)
        _ = try await c.nasApps()
        let checks = try await c.selfCheck()
        XCTAssertFalse(checks.checks.isEmpty)
        _ = try await c.updates()
        let activity = try await c.activity(limit: 5)
        XCTAssertFalse(activity.rows.isEmpty)

        let name = "Test album \(UUID().uuidString.prefix(6))"
        let pdf = try await c.browse("Bills/Utilities").files[0]
        try await c.newAlbum(name, items: [pdf.id])
        let albums = try await c.photoAlbums()
        let album = try XCTUnwrap(albums.first { $0.name == name })
        XCTAssertEqual(album.files, 1)
        let page = try await c.photoAlbum(album.id)
        XCTAssertEqual(page.items.map(\.id), [pdf.id])
        try await c.deleteAlbum(album.id)

        let file = "trash-test \(UUID().uuidString.prefix(6)).txt"
        let up = try await c.upload(Data("x".utf8), name: file, to: "Empty folder")
        var item: Item?
        for _ in 0..<10 where item == nil {         // the NAS lists it once it has looked at the folder again
            item = try await c.browse("Empty folder").files.first { $0.path == up.path }
            if item == nil { try await Task.sleep(for: .milliseconds(500)) }
        }
        _ = try await c.trash(items: [try XCTUnwrap(item).id])
        let trash = try await c.trashList()
        let entry = try XCTUnwrap(trash.items.first { $0.from == up.path })
        try await c.restore([entry.path])
        var back = false
        for _ in 0..<10 where !back {
            back = try await c.browse("Empty folder").files.contains { $0.name == file }
            if !back { try await Task.sleep(for: .milliseconds(500)) }
        }
        XCTAssertTrue(back)
        await Self.remove(file, from: "Empty folder", on: c)
    }

    /// What the pages laid out after the web app's ask the NAS for the first time: each reply has
    /// to decode, a decision goes through Review's History and back, and a playlist is made,
    /// changed and deleted.
    func testWhatTheNewPagesAskFor() async throws {
        let c = try await client()

        // Review: one folder's worth, as Home's Review card opens it
        let groups = try await c.suggestionGroups()
        let waiting = try await c.suggestions().filter { $0.status == "pending" }
        if let group = groups.groups.first {
            let rows = try await c.suggestions(limit: 500, group: group.key ?? "")
            XCTAssertEqual(rows.filter { $0.status == "pending" }.count, group.n, "\(group)")
        }
        // A decision shows in History, and taking it back puts the suggestion in Review again
        if let one = waiting.first {
            try await c.reject(one.id)
            let rejected = try await c.decisions(status: "rejected")
            let decided = try XCTUnwrap(rejected.rows.first { $0.id == one.id })
            XCTAssertEqual(decided.status, "rejected")
            XCTAssertEqual(decided.fromPath, one.fromPath)
            XCTAssertEqual(decided.itemId, one.itemId)
            XCTAssertNotNil(decided.decidedAt)
            XCTAssertEqual(decided.canUndo, true)
            XCTAssertGreaterThan(rejected.counts["rejected"] ?? 0, 0)
            XCTAssertGreaterThan(rejected.total, 0)
            try await c.undoDecision(one.id)
            let again = try await c.suggestions()
            XCTAssertTrue(again.contains { $0.id == one.id && $0.status == "pending" })
        }
        let every = try await c.decisions()
        XCTAssertEqual(every.total, every.counts.values.reduce(0, +))

        // What changed, by day and by folder, and kept to one kind or one folder
        let changed = try await c.changes(days: 30)
        XCTAssertGreaterThan(changed.total, 0)
        XCTAssertFalse(changed.days.isEmpty)
        XCTAssertFalse(changed.folders.isEmpty)
        XCTAssertFalse(changed.events.isEmpty)
        XCTAssertNotNil(changed.events.first?.at)
        let added = try await c.changes(days: 30, kind: "added")
        XCTAssertFalse(added.events.isEmpty)
        XCTAssertTrue(added.events.allSatisfy { $0.kind == "added" })
        XCTAssertEqual(added.total, changed.total)              // the total counts every kind
        let bills = try await c.changes(days: 30, folder: "Bills")
        XCTAssertTrue(bills.events.allSatisfy { $0.path.hasPrefix("Bills/") || ($0.toPath ?? "").hasPrefix("Bills/") })

        // The log, kept to a kind, to words, and a page further on
        let signIns = try await c.activity(limit: 3, kind: "signin")
        XCTAssertFalse(signIns.rows.isEmpty)
        XCTAssertTrue(signIns.rows.allSatisfy { $0.kind == "signin" })
        XCTAssertNotNil(signIns.failed7D)
        let worded = try await c.activity(limit: 3, q: "Signed in")
        XCTAssertTrue(worded.rows.allSatisfy { $0.detail.localizedCaseInsensitiveContains("signed in") })
        let older = try await c.activity(limit: 3, kind: "signin", offset: 1)
        XCTAssertEqual(older.rows.first?.id, signIns.rows.dropFirst().first?.id)

        // Music: artists, every song, its search, and a playlist from making to deleting
        let artists = try await c.artists()
        XCTAssertTrue(artists.contains { $0.artist == "Mira Vale" && $0.n == 4 && $0.albums == 1 })
        let found = try await c.artists(matching: "mira")
        XCTAssertEqual(found.map(\.artist), ["Mira Vale"])
        let songs = try await c.songs()
        XCTAssertEqual(songs.count, 12)
        let hers = try await c.albums(matching: "", artist: "Mira Vale")
        XCTAssertEqual(hers.albums.count, 1)
        let two = Array(songs.prefix(2).map(\.id))
        let name = "Test list \(UUID().uuidString.prefix(6))"
        let made = try await c.newPlaylist(name, songs: [two[0]])
        addTeardownBlock { try? await c.deletePlaylist(made) }
        let firstTime = try await c.addToPlaylist(made, songs: two)
        XCTAssertEqual(firstTime, 1)                            // the one already on it isn't added twice
        var list = try await c.playlist(made)
        XCTAssertEqual(list.name, name)
        XCTAssertEqual(list.tracks.map(\.id), two)
        try await c.arrangePlaylist(made, songs: two.reversed())
        try await c.renamePlaylist(made, to: name + " 2")
        list = try await c.playlist(made)
        XCTAssertEqual(list.tracks.map(\.id), two.reversed())
        XCTAssertEqual(list.name, name + " 2")
        let lists = try await c.playlists()
        XCTAssertTrue(lists.contains { $0.id == made })
        try await c.deletePlaylist(made)
        let after = try await c.playlists()
        XCTAssertFalse(after.contains { $0.id == made })

        // A file's own page: the file, and what only that page is told
        let electric = try await c.search(SearchQuery(text: "electric"))
        let bill = try XCTUnwrap(electric.results.first { $0.name.contains("Northwind") })
        let page = try await c.itemPage(bill.id)
        XCTAssertEqual(page.item.id, bill.id)
        XCTAssertEqual(page.item.path, bill.path)
        XCTAssertGreaterThan(page.extras.textLen ?? 0, 0)
        XCTAssertGreaterThanOrEqual(page.extras.versions, 0)

        // Settings: this account's phones, the private links, and the weekly email as it would read
        let phones = try await c.phones()
        XCTAssertTrue(phones.devices.allSatisfy { !$0.name.isEmpty })
        let links = try await c.connections()
        XCTAssertEqual(links.calendarUrl?.hasSuffix(".ics"), true)
        XCTAssertEqual(links.haYaml?.isEmpty, false)
        let weekly = try await c.weeklyEmail()
        XCTAssertFalse(weekly.text.isEmpty)
    }

    /// What the NAS gives an account that isn't the owner's. The app shows each account the pages
    /// the web app would (Page.isOpen), and Home asks only for what it will be given.
    func testWhatOtherAccountsAreGiven() async throws {
        let owner = try await client()
        let tag = Int.random(in: 1000...9999)
        let secret = "Aa1-\(UUID().uuidString)"                 // made up, for two made-up accounts
        try await owner.addAccount(name: "guest-\(tag)", password: secret, role: "editor", folders: ["Documents"])
        try await owner.addAccount(name: "viewer-\(tag)", password: secret, role: "viewer", folders: [])
        let made = try await owner.accounts().filter { $0.name.hasSuffix("-\(tag)") }
        addTeardownBlock { for account in made { try? await owner.deleteAccount(account.id) } }
        XCTAssertEqual(made.count, 2)

        func refused(_ what: String, _ ask: () async throws -> Void) async {
            do {
                try await ask()
                XCTFail("\(what) answered")
            } catch {
                guard case .notAllowed = error as? APIError else { return XCTFail("\(what): \(error)") }
            }
        }

        // Kept to a folder, though an editor: its files, albums and the library, and nothing else
        let guest = OneNASClient(base: Self.base)
        try await guest.login(password: secret, name: "guest-\(tag)")
        let kept = try await guest.config().me
        XCTAssertTrue(kept.isLimited)
        XCTAssertFalse(kept.canEdit)
        XCTAssertEqual(Set(Page.allCases.filter { $0.isOpen(to: kept) }), [.files, .library, .albums, .shared, .offline, .settings, .menu])
        _ = try await guest.recent(limit: 3)                    // all Home has to have
        _ = try await guest.browse("")
        _ = try await guest.library()
        _ = try await guest.photoAlbums()
        await refused("Coming up") { _ = try await guest.deadlines() }
        await refused("the sidebar") { _ = try await guest.sidebar() }
        await refused("Review") { _ = try await guest.suggestionGroups() }
        await refused("Photos") { _ = try await guest.nasPhotos() }
        await refused("Music") { _ = try await guest.albums() }
        await guest.logout()

        // A viewer: everything to look at, none of the upkeep
        let viewer = OneNASClient(base: Self.base)
        try await viewer.login(password: secret, name: "viewer-\(tag)")
        let looks = try await viewer.config().me
        XCTAssertFalse(looks.isLimited)
        XCTAssertFalse(looks.canEdit)
        XCTAssertFalse(Page.review.isOpen(to: looks))
        XCTAssertTrue(Page.due.isOpen(to: looks))
        _ = try await viewer.deadlines()
        _ = try await viewer.sidebar()
        _ = try await viewer.nasPhotos()
        _ = try await viewer.albums()
        await refused("drive health") { _ = try await viewer.drives() }
        await refused("the bit-rot check") { _ = try await viewer.integrity() }
        await refused("Tasks") { _ = try await viewer.tasks() }
        await refused("Activity") { _ = try await viewer.activity() }
        await viewer.logout()
    }
}
