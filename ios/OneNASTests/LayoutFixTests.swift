import XCTest
@testable import OneNAS

/// What the lists, the film player and Coming up go by where a rule can be told without a screen.
final class LayoutFixTests: XCTestCase {
    /// How somebody looks at Coming up is their own choice. The same person signing in again finds the
    /// page as they left it; for another it goes by that one's options on the NAS.
    func testComingUpsChoicesBelongToOneAccount() throws {
        let name = "due-\(UUID().uuidString)"
        let kept = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { kept.removePersistentDomain(forName: name) }
        let choices = ["due.days", "due.view", "due.hidden_sources"]
        kept.set(365, forKey: "due.days")
        kept.set("calendar", forKey: "due.view")
        kept.set("upkeep", forKey: "due.hidden_sources")
        // The app was updated while someone was signed in: what they had chosen stays theirs
        DuePieces.belong(to: "nas-1 owner", in: kept)
        XCTAssertEqual(choices.filter { kept.object(forKey: $0) == nil }, [])
        // The session ended, and the same person came back
        DuePieces.belong(to: "nas-1 owner", in: kept)
        XCTAssertEqual(kept.integer(forKey: "due.days"), 365)
        XCTAssertEqual(kept.string(forKey: "due.view"), "calendar")
        XCTAssertEqual(kept.string(forKey: "due.hidden_sources"), "upkeep")
        DuePieces.belong(to: "nas-1 account sam", in: kept)
        XCTAssertEqual(choices.filter { kept.object(forKey: $0) != nil }, [])
        // The same name on another NAS is somebody else
        kept.set(30, forKey: "due.days")
        DuePieces.belong(to: "nas-2 account sam", in: kept)
        XCTAssertNil(kept.object(forKey: "due.days"))
    }

    /// VoiceOver says of an episode what the bar across its picture and the dimming show.
    func testAnEpisodeSaysHowFarItWasWatched() {
        func episode(at place: Double, of length: Double? = 100, done: Bool = false) -> LibFile {
            LibFile(id: 1, title: "Pilot", season: 1, episode: 1, duration: length, name: "a.mkv", path: "x/a.mkv", ext: ".mkv", position: place, done: done)
        }
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 0)), "")
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 42)), "42% watched")
        // Just begun isn't "0% watched"
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 0.2)), "1% watched")
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 0, done: true)), "Watched")
        // Seen to the end and begun again: the tick is what the row shows
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 42, done: true)), "Watched")
        XCTAssertNil(LibraryOneView.share(of: episode(at: 42, done: true)))
        // The NAS couldn't tell how long it is
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 42, of: nil)), "")
        XCTAssertEqual(LibraryOneView.seenWords(episode(at: 42, of: 0)), "")
    }

    /// Two quick taps skip only where they land near each other: one at either side of the picture is
    /// one and one.
    func testADoubleTapLandsInOnePlace() {
        let first = CGPoint(x: 120, y: 180)
        XCTAssertTrue(Watching.isDouble(first, first))
        XCTAssertTrue(Watching.isDouble(first, CGPoint(x: 150, y: 205)))
        XCTAssertFalse(Watching.isDouble(first, CGPoint(x: 700, y: 180)))
        XCTAssertFalse(Watching.isDouble(first, CGPoint(x: 120, y: 260)))
    }

    /// Large counts are written as everywhere else in the app: "1,100 episodes".
    func testLargeCountsAreWrittenOneWay() {
        XCTAssertEqual(LibraryOneView.seasonNote(count: 1100, left: 1050), "\(1100.formatted()) episodes · \(1050.formatted()) left")
        XCTAssertEqual(LibraryOneView.seasonNote(count: 1100, left: 0), "\(1100.formatted()) episodes · watched")
        XCTAssertEqual(FilesExtra.files(1), "1 file")
        XCTAssertEqual(FilesExtra.files(1204), "\(1204.formatted()) files")
    }
}
