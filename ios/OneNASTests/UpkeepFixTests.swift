import SwiftUI
import XCTest
@testable import OneNAS

/// What Status, Analytics and History say in words of their own about what they count and name.
final class UpkeepFixTests: XCTestCase {
    func testTheSystemCheckCountsOneAsOne() {
        func title(_ states: [String]) -> String {
            StatusView.summary(states.enumerated().map { CheckRow(key: "\($0.offset)", name: "", icon: "", state: $0.element, said: "", fix: "") },
                               running: nil).title
        }
        XCTAssertEqual(title(["fail", "warn", "ok"]), "1 thing doesn't work")
        XCTAssertEqual(title(["fail", "fail", "ok"]), "2 things don't work")
        XCTAssertEqual(title(["warn", "ok"]), "Everything works, 1 thing to look at")
        XCTAssertEqual(title(["warn", "warn"]), "Everything works, 2 things to look at")
        XCTAssertEqual(title(["ok", "off"]), "Everything works")
    }

    func testWhatCouldGoCountsOneAsOne() throws {
        func notes(_ n: Int) throws -> [String] {
            let found = try OneNASClient.decoder.decode(Insight.Analytics.self, from: Data(#"""
            {"index": {"cleanup": {"duplicates": {"files": \#(n), "bytes": 4000}, "installers": {"files": \#(n), "bytes": 3000},
                                   "big_videos": {"files": \#(n), "bytes": 2000}, "old": {"files": \#(n), "bytes": 1000}}}}
            """#.utf8))
            return AnalyticsView.ideas(found).map(\.note)
        }
        XCTAssertEqual(try notes(1), ["1 extra copy of files you already have", "1 .dmg, .exe, .iso or similar file", "1 video",
                                      "1 file: a good candidate for an archive drive"])
        XCTAssertEqual(try notes(1204), ["1,204 extra copies of files you already have", "1,204 .dmg, .exe, .iso and similar files", "1,204 videos",
                                         "1,204 files: good candidates for an archive drive"].map { $0.replacingOccurrences(of: "1,204", with: 1204.formatted()) })
    }

    func testAMoveToOrFromTheTopOfTheNASNamesIt() {
        func told(_ from: String, _ to: String) -> Filing.Told { Filing.told(Filing.Move(id: 1, fromPath: from, toPath: to, movedAt: .now)) }
        XCTAssertEqual(told("Bills/2026/gas.pdf", "gas.pdf"), Filing.Told(name: "gas.pdf", from: "Bills/2026", to: "Top folder"))
        XCTAssertEqual(told("gas.pdf", "Bills/gas.pdf"), Filing.Told(name: "gas.pdf", from: "Top folder", to: "Bills"))
        XCTAssertEqual(told("gas.pdf", "_to_delete/gas.pdf"), Filing.Told(name: "gas.pdf", from: "Top folder", to: "Trash"))
    }

    // MARK: What a page asks again by itself

    private static let nas = OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc")

    private static func saysSo(_ path: String, method: String = "GET") -> Bool {
        nas.request(path, method: method).value(forHTTPHeaderField: "X-OneNAS-By-Itself") == "1"
    }

    /// The NAS makes its thumbnails and finds faces while nobody uses it, and can't tell a page that's
    /// only open from somebody who presses something: the app has to say so.
    func testWhatAPageAsksByItselfSaysSo() async {
        XCTAssertFalse(Self.saysSo("/api/settings"))
        await OneNASClient.byItself {
            XCTAssertTrue(Self.saysSo("/api/settings"))
            // What's asked side by side, as most pages do, is asked by itself too
            async let one = Self.saysSo("/api/connections")
            let other = await Task { Self.saysSo("/api/drives/sda") }.value
            let both = await (one, other)
            XCTAssertTrue(both.0 && both.1)
            // A change is somebody's
            XCTAssertFalse(Self.saysSo("/api/locked/lock", method: "POST"))
        }
        XCTAssertFalse(Self.saysSo("/api/settings"))
    }

    @MainActor
    func testAPageThatKeepsItselfCurrentAsksByItself() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let asked = expectation(description: "asked again by itself, twice")
        asked.expectedFulfillmentCount = 2
        asked.assertForOverFulfill = false
        var said: [Bool] = []
        let page = Text(verbatim: "Status")
            .keepsCurrent(every: 0.05) {
                said.append(Self.saysSo("/api/selfcheck"))
                asked.fulfill()
            }
            .environment(\.scenePhase, .active)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: page)
        window.isHidden = false
        await fulfillment(of: [asked], timeout: 10)
        window.isHidden = true
        window.rootViewController = nil
        XCTAssertFalse(said.contains(false))
    }
}
