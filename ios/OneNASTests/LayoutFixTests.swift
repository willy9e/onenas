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

    /// Buttons over a photo keep off the top edge only where iOS has nothing there itself.
    func testButtonsOverAPhotoKeepOffTheTopEdge() {
        XCTAssertEqual(ReadableRoom.gap(under: 59), 0)
        XCTAssertEqual(ReadableRoom.gap(under: 20), 0)
        XCTAssertEqual(ReadableRoom.gap(under: 0), 14)
    }

    /// A strip in a column that stands in the middle runs on through the room beside the column.
    func testAStripRunsOutToThePagesEdges() {
        XCTAssertEqual(ReadableRoom.bleed(in: 390, most: 720, edge: 16), 16)
        XCTAssertEqual(ReadableRoom.bleed(in: 720, most: 720, edge: 16), 16)
        XCTAssertEqual(ReadableRoom.bleed(in: 860, most: 720, edge: 16), 86)
        XCTAssertEqual(ReadableRoom.bleed(in: 0, most: 720, edge: 16), 16)
    }

    /// Two folders to a row on a phone, with names that break where they have to. On a wide screen
    /// there's room for whole words, so tiles are wider before there are more of them.
    func testTilesOnAWideScreenHaveRoomForTheirWords() {
        func across(_ width: CGFloat, _ least: CGFloat = 158) -> Int { TileGrid.count(in: width, least: least, spacing: 10) }
        XCTAssertEqual(across(288), 1)
        XCTAssertEqual(across(370), 2)
        XCTAssertEqual(across(370, 221), 1)
        XCTAssertEqual(across(506), 2)          // three would fit, each with a word cut in two
        XCTAssertEqual(across(720), 3)
        XCTAssertEqual(across(832), 4)
        XCTAssertEqual(across(.infinity), 1)
    }

    /// Cards read across, but one doesn't go under a long card while there's nothing beside that.
    func testACardGoesWhereThereIsRoom() {
        // In turn while the columns are about as long
        XCTAssertEqual(CardColumns.column(inTurn: 0, tops: [0, 0]), 0)
        XCTAssertEqual(CardColumns.column(inTurn: 0, tops: [266, 239]), 0)
        XCTAssertEqual(CardColumns.column(inTurn: 1, tops: [430, 239]), 1)
        // A picture on the left and two lines on the right: what's next goes under the two lines
        XCTAssertEqual(CardColumns.column(inTurn: 0, tops: [487, 120]), 1)
        XCTAssertEqual(CardColumns.column(inTurn: 2, tops: [100, 90, 400]), 1)
        XCTAssertEqual(CardColumns.column(inTurn: 0, tops: [500]), 0)
    }

    /// Two columns stand either side of the fold of a half-open iPhone, when both keep a card's width.
    func testTwoColumnsKeepClearOfTheFold() {
        func lanes(_ width: CGFloat, _ fold: ClosedRange<CGFloat>?) -> [ClosedRange<CGFloat>] {
            CardColumns.lanes(in: width, least: 300, spacing: 14, fold: fold)
        }
        XCTAssertEqual(lanes(832, nil), [0...409, 423...832])
        XCTAssertEqual(lanes(832, 440...470), [0...440, 470...832])
        XCTAssertEqual(lanes(832, 455...455), [0...448, 462...832])     // never closer than cards are
        XCTAssertEqual(lanes(832, 600...620), [0...409, 423...832])     // too little left beside it
        XCTAssertEqual(lanes(400, 200...210), [0...400])
        XCTAssertEqual(lanes(928, 460...470).count, 3)
    }

    /// The fold runs down the screen, or across it once the iPhone is turned: never both.
    func testTheFoldRunsOneWay() {
        let wide = CGSize(width: 930, height: 650), tall = CGSize(width: 650, height: 930)
        let down = CGRect(x: 455, y: 0, width: 20, height: 650), across = CGRect(x: 0, y: 455, width: 650, height: 20)
        XCTAssertEqual(Fold.down(down, in: wide), 455...475)
        XCTAssertNil(Fold.across(down, in: wide))
        XCTAssertEqual(Fold.across(across, in: tall), 455...475)
        XCTAssertNil(Fold.down(across, in: tall))
        // A view that's all on one side of it has no use for it
        XCTAssertNil(Fold.down(CGRect(x: -20, y: 0, width: 20, height: 650), in: wide))
        XCTAssertNil(Fold.across(CGRect(x: 0, y: 930, width: 650, height: 20), in: tall))
    }

    /// The strips over the tab bar make way for a keyboard that's on the screen, not for one that's put
    /// away and only turned along with the iPhone.
    func testAKeyboardBelowTheScreenIsNotTypedOn() {
        func typing(_ top: CGFloat, _ height: CGFloat, foot: CGFloat = 650) -> Bool {
            Strips.isTyping(keyboard: CGRect(x: 0, y: top, width: 930, height: height), foot: foot)
        }
        XCTAssertTrue(typing(400, 250))
        XCTAssertFalse(typing(670, 260))
        XCTAssertFalse(typing(650, 0))
        XCTAssertFalse(Strips.isTyping(keyboard: nil, foot: 650))
        // Unfolded or folded, while the page still has the other screen's height
        XCTAssertFalse(typing(670, 260, foot: 675))
        XCTAssertFalse(typing(670, 0, foot: 675))
        XCTAssertTrue(typing(375, 300, foot: 650))
    }

    /// A film's page has its buttons beside the cover where there's room, and under it on a phone.
    func testATitlesButtonsStandBesideItsCoverOnAWideScreen() {
        XCTAssertFalse(LibraryOneView.isWide(0))
        XCTAssertFalse(LibraryOneView.isWide(408))
        XCTAssertTrue(LibraryOneView.isWide(688))
    }

    /// A list's rows stand in the middle of the room between iOS's bars, whichever side those are at.
    func testAListsRowsStandInTheMiddle() {
        XCTAssertNil(ReadableRoom.margin(in: 390, most: 720, inset: 0))
        XCTAssertNil(ReadableRoom.margin(in: 750, most: 720, inset: 59))
        XCTAssertEqual(ReadableRoom.margin(in: 860, most: 720, inset: 0), 70)
        XCTAssertEqual(ReadableRoom.margin(in: 860, most: 720, inset: 84), 154)
    }
}
