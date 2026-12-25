import XCTest
@testable import OneNAS

/// What the lists, the film player and Coming up go by where a rule can be told without a screen.
final class LayoutFixTests: XCTestCase {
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

    /// A list's rows stand in the middle of the room between iOS's bars, whichever side those are at.
    func testAListsRowsStandInTheMiddle() {
        XCTAssertNil(ReadableRoom.margin(in: 390, most: 720, inset: 0))
        XCTAssertNil(ReadableRoom.margin(in: 750, most: 720, inset: 59))
        XCTAssertEqual(ReadableRoom.margin(in: 860, most: 720, inset: 0), 70)
        XCTAssertEqual(ReadableRoom.margin(in: 860, most: 720, inset: 84), 154)
    }
}
