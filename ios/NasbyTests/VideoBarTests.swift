import SwiftUI
import XCTest
@testable import Nasby

/// A video that goes on while the app is used: who holds the player while it's in the video bar, what ends it, and
/// that the bar stands where Music's does. No server needed: nothing is played.
@MainActor
final class VideoBarTests: XCTestCase {
    private var now: Watching.Now { Watching.Now.shared }
    private let film = Playable.file(Item(id: 7, path: "Movies/a.mp4", name: "a.mp4", kind: "video"))
    private let other = Playable.file(Item(id: 8, path: "Movies/b.mp4", name: "b.mp4", kind: "video"))

    override func setUp() async throws { reset() }
    override func tearDown() async throws { reset() }

    private func reset() {
        now.close()
        now.trouble = nil
        MusicPlayer.shared.stop()
        MusicPlayer.shared.standAside(false)
    }

    /// A NAS that refuses everything, so nothing goes out.
    private final class Refuses: URLProtocol {
        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}
        override func startLoading() {
            guard let url = request.url, let reply = HTTPURLResponse(url: url, statusCode: 404, httpVersion: "HTTP/1.1", headerFields: nil) else { return }
            client?.urlProtocol(self, didReceive: reply, cacheStoragePolicy: .notAllowed)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas() -> NasbyClient {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Refuses.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func song() -> Item { Item(id: 9201, path: "Music/9201.mp3", name: "9201.mp3", kind: "audio") }

    func testShrunkTheVideoGoesOnAndGrownItIsBack() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        XCTAssertTrue(now.isFull)
        XCTAssertFalse(now.inBar)
        now.shrink()
        XCTAssertFalse(deck.closed)
        XCTAssertTrue(now.inBar)
        XCTAssertNil(now.grown)
        now.grow()
        XCTAssertTrue(now.isFull)
        XCTAssertIdentical(now.grown?.deck, deck)
        XCTAssertEqual(now.grown?.what, film)
    }

    func testAScreenThatGoesEndsTheVideoUnlessItShrank() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        now.left(deck, shrunk: true)
        XCTAssertFalse(deck.closed)
        // Grown again before the screen that shrank had gone: it still ends nothing
        now.grow()
        now.left(deck, shrunk: true)
        XCTAssertFalse(deck.closed)
        now.left(deck, shrunk: false)
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
    }

    func testCloseEndsItAndLeavesNothing() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        now.close()
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
        XCTAssertNil(now.what)
        XCTAssertNil(now.grown)
        XCTAssertFalse(now.inBar)
        now.close()
    }

    func testAnotherVideoEndsTheFirst() {
        let first = Watching.Deck(), second = Watching.Deck()
        now.take(first, for: film)
        now.shrink()
        now.take(second, for: other)
        XCTAssertTrue(first.closed)
        XCTAssertFalse(second.closed)
        XCTAssertIdentical(now.deck, second)
        // The first one's screen going away is nothing to the second
        now.left(first, shrunk: false)
        XCTAssertFalse(second.closed)
    }

    func testTheSameVideoIsNotBegunTwice() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        XCTAssertIdentical(now.playing(film), deck)
        XCTAssertNil(now.playing(other))
    }

    func testStartingMusicEndsIt() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        MusicPlayer.shared.play([song()], at: 0, from: nas())
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
    }

    func testSigningOutEndsIt() async throws {
        let store = try XCTUnwrap(UserDefaults(suiteName: "videobar-tests"))
        store.removePersistentDomain(forName: "videobar-tests")
        let session = Session(signedInTo: nas(), defaults: store)
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        await session.signOut()
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
    }

    /// The NAS goes away, or the video is over: in the bar nothing would say so, so it ends and the app does.
    func testWhatStopsItInTheBarEndsItAndSaysWhy() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        deck.whenDone?("Your Nasby isn't answering.")
        XCTAssertFalse(deck.closed, "At full size the player says it itself")
        now.shrink()
        deck.whenDone?("Your Nasby isn't answering.")
        XCTAssertTrue(deck.closed)
        XCTAssertEqual(now.trouble, "Your Nasby isn't answering.")
    }

    func testTheBarIsWideFromFiveHundredPoints() {
        XCTAssertFalse(VideoBar.isWide(430))
        XCTAssertTrue(VideoBar.isWide(500))
        XCTAssertTrue(VideoBar.isWide(744))
    }

    #if os(iOS)
    /// A video opened over another cover has no bar to shrink into: it would be behind that cover.
    func testACoverKnowsHowManyLieUnderIt() async throws {
        let seen = Locked<[Int]>([])
        struct Depth: View {
            @Environment(\.coverDepth) private var depth
            var seen: Locked<[Int]>
            var body: some View { Color.clear.onAppear { seen.value.append(depth) } }
        }
        let page = Depth(seen: seen)
            .bareCover(isPresented: .constant(true)) { Depth(seen: seen).bareSheet(isPresented: .constant(true)) { Depth(seen: seen) } }
        let window = try show(UIHostingController(rootView: page))
        defer { window.rootViewController?.dismiss(animated: false); window.isHidden = true }
        for _ in 0..<500 where seen.value.count < 3 { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(seen.value.sorted(), [0, 1, 2])
    }

    /// How tall the strips at a page's foot are.
    private func strips() async throws -> CGFloat {
        let session = FakeApp(for: self).closed(at: nil, with: nil)
        let host = UIHostingController(rootView: Strips(foot: .infinity, takes: .constant(0)).environment(session))
        let window = try show(host)
        defer { window.isHidden = true }
        try await Task.sleep(for: .milliseconds(200))
        return host.sizeThatFits(in: CGSize(width: 440, height: 956)).height
    }

    /// One bar and one sound: the video's stands where Music's does, and Music's is back when it's closed.
    func testTheVideoBarStandsInMusicsPlace() async throws {
        let none = try await strips()
        now.take(Watching.Deck(), for: film)
        now.shrink()
        let video = try await strips()
        XCTAssertEqual(video - none, 56, accuracy: 1, "50 tall, and the gap under it")
        now.close()
        MusicPlayer.shared.play([song()], at: 0, from: nas())
        let music = try await strips()
        XCTAssertEqual(music - none, 56, accuracy: 1)
        now.take(Watching.Deck(), for: film)
        now.shrink()
        let both = try await strips()
        XCTAssertEqual(both - none, 56, accuracy: 1, "not one over the other")
        now.close()
        XCTAssertNotNil(MusicPlayer.shared.current)
    }
    #endif
}
