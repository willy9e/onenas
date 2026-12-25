import MediaPlayer
import XCTest
@testable import OneNAS

/// What's done with a sensitive picture, what Photos and Home ask for, how the timeline is caught up,
/// and what's opened through an album. No server needed: the replies are made here.
final class PhotosFixTests: XCTestCase {
    /// Answers each request as it's told to, and keeps what was asked.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (URLRequest) -> (status: Int, body: Data)>({ _ in (404, Data()) })
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append([url.path, url.query].compactMap { $0 }.joined(separator: "?"))
            let reply = Self.answer.value(request)
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: reply.body)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ answer: @escaping @Sendable (URLRequest) -> (status: Int, body: String)) -> OneNASClient {
        nas(sending: { request in
            let reply = answer(request)
            return (reply.status, Data(reply.body.utf8))
        })
    }

    private func nas(sending answer: @escaping @Sendable (URLRequest) -> (status: Int, body: Data)) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func config(immich: Bool, _ ui: String = "") throws -> ServerConfig {
        try OneNASClient.decode(Data(#"""
        {"version": "1", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": \#(immich), "inbox": "Inbox",
         "categories": [], "thumb_exts": [], "ui": {\#(ui)}}
        """#.utf8))
    }

    private func shot(_ id: String, sensitive: Bool = false, checksum: String? = nil) -> Shot {
        let url = URL(string: "http://nas:8484/\(id)")!
        var shot = Shot(id: id, home: .immich(id), name: id, isVideo: false, thumb: url, big: url)
        shot.sensitive = sensitive
        shot.checksum = checksum
        return shot
    }

    // ---------------------------------------------------------------- sensitive pictures

    /// The lock screen shows the cover of what plays to whoever picks the phone up. In the player a marked
    /// one is blurred until it's tapped, and stays to be seen for the other parts of the same book.
    @MainActor func testAMarkedCoverStaysOffTheLockScreen() async throws {
        let png = UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8)).pngData { $0.fill(CGRect(x: 0, y: 0, width: 8, height: 8)) }
        let nas = nas(sending: { _ in (200, png) })
        let music = MusicPlayer.shared
        defer {
            music.stop()
            music.sensitives = .blur
        }
        func track(_ id: Int, marked: Bool?) -> Item { Item(id: id, path: "Music/\(id).mp3", name: "\(id).mp3", kind: "audio", sensitive: marked) }
        func cover() async throws {
            for _ in 0..<250 where music.artwork == nil { try await Task.sleep(for: .milliseconds(20)) }
            XCTAssertNotNil(music.artwork)
        }
        func isOnTheLockScreen() -> Bool { MPNowPlayingInfoCenter.default().nowPlayingInfo?[MPMediaItemPropertyArtwork] != nil }

        music.sensitives = .blur
        music.play([track(9001, marked: true), track(9002, marked: true)], at: 0, from: nas, asBook: true)
        try await cover()
        XCTAssertTrue(music.veilsPicture)
        XCTAssertFalse(isOnTheLockScreen())
        music.showCover()
        XCTAssertFalse(music.veilsPicture)
        XCTAssertFalse(isOnTheLockScreen())         // one person asked to see it, on this screen
        music.next()
        try await cover()
        XCTAssertFalse(music.veilsPicture)

        // The choice is made anew while it plays: here, or in a browser
        music.sensitives = .show
        XCTAssertTrue(isOnTheLockScreen())
        music.sensitives = .hide
        XCTAssertFalse(isOnTheLockScreen())
        XCTAssertNil(music.picture)
        XCTAssertFalse(music.veilsPicture)          // there's none to blur, and no tap that would show it

        music.sensitives = .blur
        music.play([track(9003, marked: true)], at: 0, from: nas)
        try await cover()
        XCTAssertTrue(music.veilsPicture)           // what was tapped was another one
        for plain in [track(9004, marked: false), track(9005, marked: nil)] {
            music.play([plain], at: 0, from: nas)
            try await cover()
            XCTAssertFalse(music.veilsPicture)
            XCTAssertTrue(isOnTheLockScreen())
        }
    }

    /// Never sharp, unless the account shows them or somebody has just tapped this one. And one that
    /// hides them doesn't get to see it by tapping, for as long as it's still on the screen.
    func testASensitivePictureIsSharpOnlyWhenShownOrTapped() {
        for tapped in [false, true] {
            XCTAssertFalse(SensitiveMode.show.veils(true, tapped: tapped))
            XCTAssertEqual(SensitiveMode.blur.veils(true, tapped: tapped), !tapped)
            XCTAssertTrue(SensitiveMode.hide.veils(true, tapped: tapped))
            for mode in SensitiveMode.allCases {
                XCTAssertFalse(mode.veils(false, tapped: tapped))
                XCTAssertFalse(mode.veils(nil, tapped: tapped))         // not looked at yet: the NAS counts it as not sensitive
            }
        }
        XCTAssertTrue(SensitiveMode.hide.leavesOut(true))
        XCTAssertFalse(SensitiveMode.hide.leavesOut(false))
        XCTAssertFalse(SensitiveMode.hide.leavesOut(nil))
        XCTAssertFalse(SensitiveMode.blur.leavesOut(true))
        XCTAssertFalse(SensitiveMode.show.leavesOut(true))
    }

    /// The list of albums names a cover without saying what it is, also to an account that hides them.
    func testACoverIsDrawnOnlyOnceTheNASHasSaidWhatItIs() {
        XCTAssertEqual(AlbumCover.look(.show, asked: false, sensitive: nil), .picture)
        for mode in [SensitiveMode.blur, .hide] {
            XCTAssertEqual(AlbumCover.look(mode, asked: false, sensitive: nil), .waiting)
            // What was said is about the cover before this one
            XCTAssertEqual(AlbumCover.look(mode, asked: false, sensitive: false), .waiting)
            XCTAssertEqual(AlbumCover.look(mode, asked: true, sensitive: nil), .mark)
            XCTAssertEqual(AlbumCover.look(mode, asked: true, sensitive: false), .picture)
        }
        XCTAssertEqual(AlbumCover.look(.blur, asked: true, sensitive: true), .blurred)
        XCTAssertEqual(AlbumCover.look(.hide, asked: true, sensitive: true), .mark)
    }

    /// Not every page is told which of its pictures are sensitive. Once an account hides them, none that
    /// came before is drawn from memory: the NAS is asked, which doesn't send them any more.
    @MainActor func testNoPictureFromBeforeIsKeptOnceTheyreHidden() async {
        let square = UIGraphicsImageRenderer(size: CGSize(width: 2, height: 2)).pngData { $0.fill(CGRect(x: 0, y: 0, width: 2, height: 2)) }
        let c = nas(sending: { _ in (200, square) }), pictures = Pictures(), url = c.thumbURL(4)
        pictures.follow(hiding: false)
        _ = await pictures.image(url, from: c)
        XCTAssertNotNil(pictures.cached(url))
        pictures.follow(hiding: true)
        XCTAssertNil(pictures.cached(url))
        // What has come since is what the NAS gives this account
        _ = await pictures.image(url, from: c)
        pictures.follow(hiding: true)
        XCTAssertNotNil(pictures.cached(url))
        pictures.follow(hiding: false)
        XCTAssertNotNil(pictures.cached(url))
    }

    // ---------------------------------------------------------------- what's asked for

    /// The web's rule for where Photos has its pictures from, and the account's options with it.
    func testPhotosAreAskedForAsTheAccountChose() throws {
        let both = try config(immich: true), without = try config(immich: false)
        XCTAssertFalse(PhotoFeed(both).nas)
        XCTAssertTrue(PhotoFeed(without).nas)               // no Immich: the NAS's own folders
        XCTAssertTrue(PhotoFeed(try config(immich: true, #""photos.source": "nas""#)).nas)
        XCTAssertFalse(PhotoFeed(try config(immich: false, #""photos.source": "immich""#)).nas)        // chosen, and it isn't there: nothing
        let account = try config(immich: true, #""photos.source": "nas", "photos.sensitive": "hide", "photos.screenshots": false, "photos.exclude": ["Scans", "Work/Site"]"#)
        XCTAssertTrue(PhotoFeed(account).nas)
        let feed = PhotoFeed(account, kind: "videos")
        XCTAssertEqual([feed.kind] + feed.exclude, ["videos", "Scans", "Work/Site"])
        XCTAssertFalse(feed.screenshots)
        XCTAssertTrue(feed.hide)
        XCTAssertTrue(PhotoFeed(nil).screenshots)
        XCTAssertFalse(PhotoFeed(nil).hide)
    }

    func testTheNASLeavesOutWhatTheAccountDoes() async throws {
        let c = nas { _ in (200, #"{"items": [{"id": 4, "name": "a.jpg", "kind": "image", "path": "Pictures/a.jpg", "sensitive": true}], "next": 2}"#) }
        let feed = PhotoFeed(try config(immich: false, #""photos.screenshots": false, "photos.exclude": ["Scans"]"#))
        let page = try await c.shots(feed)
        XCTAssertEqual(page.shots.map(\.id), ["n4"])
        XCTAssertEqual(page.shots.first?.sensitive, true)
        XCTAssertEqual(page.next, 2)
        XCTAssertEqual(Told.asked.value, ["/api/photos/nas?exclude=Scans&page=1&screenshots=0"])
    }

    /// Immich doesn't know which are screenshots: they're told by their names, and left out here.
    func testScreenshotsFromImmichAreLeftOutWhenTheAccountDoes() async throws {
        let c = nas { _ in (200, #"{"enabled": true, "items": [{"id": "a", "name": "Screenshot_1.png"}, {"id": "b", "name": "IMG_1.jpg"}], "next": null}"#) }
        let all = try await c.shots(PhotoFeed(try config(immich: true))).shots
        XCTAssertEqual(all.map(\.id), ["ia", "ib"])
        let without = try await c.shots(PhotoFeed(try config(immich: true, #""photos.screenshots": false"#))).shots
        XCTAssertEqual(without.map(\.id), ["ib"])
        // Immich was chosen, and the NAS has none: nothing is asked
        Told.asked.value = []
        let none = try await c.shots(PhotoFeed(try config(immich: false, #""photos.source": "immich""#)))
        XCTAssertTrue(none.shots.isEmpty)
        XCTAssertNil(none.next)
        XCTAssertEqual(Told.asked.value, [])
    }

    /// Home shows the NAS's own pictures when Immich doesn't answer, unless Immich is what was chosen.
    func testHomeHasPicturesWithoutImmichOnlyWhenThatsLeftToIt() async throws {
        let c = nas { request in
            request.url?.path == "/api/photos/nas"
                ? (200, #"{"items": [{"id": 4, "name": "a.jpg", "kind": "image", "path": "a.jpg"}], "next": null}"#)
                : (200, #"{"enabled": true, "items": [], "next": null, "error": "Immich refused the key"}"#)
        }
        let feed = PhotoFeed(try config(immich: true))
        let either = await HomeView.photos(from: c, feed, orItsOwn: true)
        XCTAssertEqual(either.map(\.id), ["n4"])
        let immich = await HomeView.photos(from: c, feed, orItsOwn: false)
        XCTAssertEqual(immich, [])
    }

    /// Right after a big copy from a phone the newest files can all be the short videos of Live Photos,
    /// which are no pictures of their own: the NAS's first page then has nothing on it and names the
    /// next. Home asks on for the page it names, as Photos does, and takes the first that has any.
    func testHomeAsksOnPastAPageWithNothingOnIt() async throws {
        let page: @Sendable (URLRequest) -> Int = { request in
            let asked = request.url.flatMap { URLComponents(url: $0, resolvingAgainstBaseURL: false) }?.queryItems?.first { $0.name == "page" }?.value
            return asked.flatMap(Int.init) ?? 0
        }
        let feed = PhotoFeed(try config(immich: false))
        var c = nas { request in
            switch page(request) {
            case 1: (200, #"{"items": [], "next": 21}"#)
            case 21: (200, #"{"items": [], "next": 41}"#)
            case 41: (200, #"{"items": [{"id": 4, "name": "a.heic", "kind": "image", "path": "a.heic", "live_id": 5}, {"id": 6, "name": "b.jpg", "kind": "image", "path": "b.jpg"}], "next": 42}"#)
            default: (500, #"{"detail": "not this one"}"#)
            }
        }
        var shots = await HomeView.photos(from: c, feed, orItsOwn: false)
        XCTAssertEqual(shots.map(\.id), ["n4", "n6"], "each once, and no video of a Live Photo as a picture of its own")
        XCTAssertEqual(shots.first?.liveFile, 5)
        XCTAssertEqual(Told.asked.value, [1, 21, 41].map { "/api/photos/nas?page=\($0)&screenshots=1" })

        // An older NAS, and any with photos on its first page: that page, and nothing more is asked
        c = nas { _ in (200, #"{"items": [{"id": 4, "name": "a.jpg", "kind": "image", "path": "a.jpg"}], "next": 2}"#) }
        shots = await HomeView.photos(from: c, feed, orItsOwn: false)
        XCTAssertEqual(shots.map(\.id), ["n4"])
        XCTAssertEqual(Told.asked.value, ["/api/photos/nas?page=1&screenshots=1"])

        // A next page that isn't further on would go round for ever, and so would pages without end
        c = nas { _ in (200, #"{"items": [], "next": 1}"#) }
        shots = await HomeView.photos(from: c, feed, orItsOwn: false)
        XCTAssertEqual(shots, [])
        XCTAssertEqual(Told.asked.value.count, 1)
        c = nas { request in (200, #"{"items": [], "next": \#(page(request) + 20)}"#) }
        shots = await HomeView.photos(from: c, feed, orItsOwn: false)
        XCTAssertEqual(shots, [])
        XCTAssertEqual(Told.asked.value.count, HomeView.pagesTried)

        // Immich's page can be all screenshots, which this account leaves out
        c = nas { request in
            page(request) == 1 ? (200, #"{"enabled": true, "items": [{"id": "a", "name": "Screenshot_1.png"}], "next": 2}"#)
                               : (200, #"{"enabled": true, "items": [{"id": "b", "name": "IMG_1.jpg"}], "next": null}"#)
        }
        shots = await HomeView.photos(from: c, PhotoFeed(try config(immich: true, #""photos.screenshots": false"#)), orItsOwn: false)
        XCTAssertEqual(shots.map(\.id), ["ib"])
    }

    // ---------------------------------------------------------------- the timeline

    func testAPictureShowsOnceAndAHiddenOneNotAtAll() {
        var seen: Set<String> = []
        let page = [shot("a", checksum: "1"), shot("b", checksum: "1"), shot("c", sensitive: true), shot("a", checksum: "1")]
        XCTAssertEqual(PhotosView.fresh(page, seen: &seen, mode: .blur).map(\.id), ["a", "c"])
        XCTAssertEqual(PhotosView.fresh([shot("b", checksum: "1"), shot("d")], seen: &seen, mode: .blur).map(\.id), ["d"])
        var hiding: Set<String> = []
        XCTAssertEqual(PhotosView.fresh(page, seen: &hiding, mode: .hide).map(\.id), ["a"])
    }

    /// Read again, the first page takes the place of the top, and what was loaded under it stays.
    func testTheTimelineIsCaughtUpFromItsTop() {
        func now(_ page: [String], over old: [String]) -> [String] {
            let page = page.map { shot($0) }
            return (page + PhotosView.rest(of: old.map { shot($0) }, under: page)).map(\.id)
        }
        let old = ["a", "b", "c", "d", "e", "f"]
        XCTAssertEqual(now(["a", "b", "c"], over: old), old)                                    // nothing new
        XCTAssertEqual(now(["y", "z", "a"], over: old), ["y", "z", "a", "b", "c", "d", "e", "f"])
        XCTAssertEqual(now(["a", "c", "d"], over: old), ["a", "c", "d", "e", "f"])              // one is gone
        XCTAssertEqual(now(["a", "x", "b"], over: old), ["a", "x", "b", "c", "d", "e", "f"])    // an older one was added
        // Too little in common to say where the one goes on in the other: it starts over from the page
        XCTAssertEqual(now(["x", "y", "z"], over: old), ["x", "y", "z"])
        XCTAssertEqual(now(["c", "b", "a"], over: old), ["c", "b", "a"])
        XCTAssertEqual(now(["f"], over: old), ["f"])
        XCTAssertEqual(now([], over: old), [])
        XCTAssertEqual(now(["a"], over: []), ["a"])
    }

    // ---------------------------------------------------------------- albums

    private func album(_ ids: [Int], of total: Int) -> AlbumPage {
        AlbumPage(album: .init(id: 7, name: "Trip", mine: true), items: ids.map { Item(id: $0, path: "\($0).jpg", name: "\($0).jpg") }, total: total)
    }

    func testAnAlbumsNextLotIsPutOntoIt() {
        let more = PhotoAlbumView.joined(album([1, 2], of: 5), with: album([2, 3], of: 4))
        XCTAssertEqual(more.items.map(\.id), [1, 2, 3])
        XCTAssertEqual(more.total, 4)
        // Nothing new came: there's no more to ask for, whatever the count says
        let done = PhotoAlbumView.joined(album([1, 2], of: 5), with: album([], of: 5))
        XCTAssertEqual(done.items.map(\.id), [1, 2])
        XCTAssertEqual(done.total, 2)
    }

    /// albums.ts, lightbox: a file in an album that somebody else shared has the album's address.
    func testAFileInASharedAlbumIsAskedForThroughTheAlbum() async throws {
        let there = nas { _ in (206, "x") }
        XCTAssertEqual(there.albumFileURL(7, item: 12).absoluteString, "http://nas:8484/api/albums/7/file/12")
        try await there.checkAlbumFile(7, item: 12)
        XCTAssertEqual(Told.asked.value, ["/api/albums/7/file/12"])
        try await nas { _ in (416, "") }.checkAlbumFile(7, item: 12)            // an empty one
        do {
            try await nas { _ in (404, #"{"detail": "not found"}"#) }.checkAlbumFile(7, item: 12)
            XCTFail("a file that isn't there can't be played")
        } catch {
            XCTAssertEqual(error as? APIError, .notFound("That file isn't there any more."))
        }
    }

    // ---------------------------------------------------------------- said aloud

    func testATileSaysWhatIsDrawnOnIt() {
        func length(_ seconds: Int) -> String { Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .wide)) }
        XCTAssertEqual(PhotoTile.inWords("1:05"), length(65))
        XCTAssertEqual(PhotoTile.inWords("1:02:03"), length(3723))
        for nothing in [nil, "", "0:00", "65", "1:x", "1:2:3:4"] { XCTAssertNil(PhotoTile.inWords(nothing), nothing ?? "nil") }

        XCTAssertEqual(PhotoTile.spoken(video: false, veiled: false, "today"), "Photo, today")
        XCTAssertEqual(PhotoTile.spoken(video: false, live: true, veiled: false, "today"), "Live Photo, today")
        XCTAssertEqual(PhotoTile.spoken(video: true, length: "0:40", veiled: false, nil), "Video, \(length(40))")
        // A blurred tile doesn't carry the Live Photo's mark
        XCTAssertEqual(PhotoTile.spoken(video: false, live: true, veiled: true, "today"), "Sensitive, blurred, Photo, today")
        XCTAssertEqual(PhotoTile.spoken(video: true, veiled: true, "a.mov"), "Sensitive, blurred, Video, a.mov")
    }
}
