import XCTest
@testable import OneNAS

/// The book readers: that the NAS hears where a book was left, and how a page lies on the screen.
/// No server needed.
final class ReaderTests: XCTestCase {
    /// A NAS that does nothing but take places in a book, by how far through it they are.
    @MainActor
    private final class Shelf {
        var heard: [Double] = []
        /// How many it was told, whether or not it took them.
        var asked = 0
        var isAway = false
        /// How long it takes to answer, in seconds.
        var wait = 0.0

        func take(_ place: Bookmark.Place) async throws {
            asked += 1
            if wait > 0 { try await Task.sleep(for: .seconds(wait)) }
            if isAway { throw APIError.unreachable("Your OneNAS isn't answering.") }
            heard.append(place.share)
        }
    }

    /// Gives something a few seconds to come true.
    @MainActor
    private func until(_ done: () -> Bool) async throws {
        for _ in 0..<500 where !done() { try await Task.sleep(for: .milliseconds(10)) }
    }

    private func place(_ share: Double) -> Bookmark.Place { .init(share: share, words: Reading.words(chapter: 1, part: share)) }

    @MainActor
    func testTheNASHearsWhereThePageHeldStill() async throws {
        let nas = Shelf()
        let bookmark = Bookmark(pause: 0.1, send: nas.take)
        for share in [0.1, 0.2, 0.3] { bookmark.mark(place(share)) }
        try await until { !nas.heard.isEmpty }
        XCTAssertEqual(nas.heard, [0.3])
        bookmark.mark(place(0.4))                                   // a screen on and straight back
        bookmark.mark(place(0.3))
        try await Task.sleep(for: .seconds(0.3))
        XCTAssertEqual(nas.heard, [0.3])
    }

    @MainActor
    func testClosingABookTellsTheNASWhereItWasLeft() async throws {
        let nas = Shelf()
        nas.wait = 0.2
        let bookmark = Bookmark(pause: 0, send: nas.take)
        bookmark.mark(place(0.1))
        try await until { nas.asked == 1 }                          // on its way
        bookmark.mark(place(0.2))
        let left = await bookmark.close()
        XCTAssertEqual(nas.heard, [0.1, 0.2])
        XCTAssertEqual(left?.place, place(0.2))
        XCTAssertEqual(left?.kept, true)
        // Closed before anything of it showed: there's no place to tell
        let unread = await Bookmark(pause: 0, send: nas.take).close()
        XCTAssertNil(unread)
    }

    @MainActor
    func testAPlaceTheNASMissedIsStillOwed() async throws {
        let nas = Shelf()
        nas.isAway = true
        let bookmark = Bookmark(pause: 0, send: nas.take)
        bookmark.mark(place(0.5))
        try await until { nas.asked == 1 }
        XCTAssertEqual(nas.heard, [])
        nas.isAway = false
        let left = await bookmark.close()
        XCTAssertEqual(nas.heard, [0.5])
        XCTAssertEqual(left?.kept, true)
    }

    @MainActor
    func testANASThatSaysNothingDoesntHoldABookOpen() async {
        let nas = Shelf()
        nas.wait = 5
        let bookmark = Bookmark(pause: 0, send: nas.take)
        bookmark.mark(place(0.5))
        let began = Date()
        let left = await bookmark.close(waiting: 0.1)
        XCTAssertLessThan(Date().timeIntervalSince(began), 3)
        XCTAssertEqual(left?.place, place(0.5))                     // the page behind the book has it all the same
        XCTAssertEqual(left?.kept, false)
    }

    func testATitlesPageTakesABooksPlaceFromTheReader() {
        func file(_ id: Int) -> LibFile {
            LibFile(id: id, title: "Book \(id)", name: "b\(id).epub", path: "Books/b\(id).epub", ext: ".epub", position: 0.34, done: false, place: "2:0.1000")
        }
        let one = LibOne(id: 1, kind: "book", title: "X", cover: 1, genres: [], files: [file(1), file(2)])
        var read = LibraryOneView.read(2, to: .init(share: 0.6, words: "3:0.4210"), in: one)
        XCTAssertEqual(read.files[1].position, 0.6)
        XCTAssertEqual(read.files[1].place, "3:0.4210")
        XCTAssertEqual(read.files[0], one.files[0])
        XCTAssertEqual(LibraryOneView.verb(for: read.files[1], in: read, tab: "books"), "Carry on · 60%")
        // A hair from the end it's read, as the NAS counts it, and starts over next time
        read = LibraryOneView.read(2, to: .init(share: 0.996, words: "9:0.9800"), in: one)
        XCTAssertTrue(read.files[1].done)
        XCTAssertEqual(LibraryOneView.verb(for: read.files[1], in: read, tab: "books"), "Read")
    }

    func testAPageIsShownWholeOrAsWideAsTheScreen() throws {
        let sizes = try OneNASClient.decoder.decode(PdfPages.self, from: Data(#"{"id": 8, "pages": [[595.3, 841.9], [960, 540], [], [0, 12]]}"#.utf8)).sizes
        XCTAssertEqual(sizes, [CGSize(width: 595.3, height: 841.9), CGSize(width: 960, height: 540), nil, nil])
        // The NAS measures a book's first 3,000 pages, says how many it has, and shows them all
        let long = try OneNASClient.decoder.decode(PdfPages.self, from: Data(#"{"id": 8, "pages": [[960, 540], [960, 540]], "total": 5}"#.utf8)).sizes
        XCTAssertEqual(long, [CGSize(width: 960, height: 540), CGSize(width: 960, height: 540), nil, nil, nil])
        XCTAssertEqual(try OneNASClient.decoder.decode(PdfPages.self, from: Data(#"{"id": 8, "pages": [[960, 540]], "total": 1}"#.utf8)).sizes.count, 1)
        let paper = CGSize(width: 600, height: 840), slide = CGSize(width: 960, height: 540), strip = CGSize(width: 800, height: 12000)
        let upright = CGSize(width: 400, height: 700), onItsSide = CGSize(width: 750, height: 330)
        XCTAssertEqual(Reading.fitted(paper, in: upright), CGSize(width: 400, height: 560))
        XCTAssertEqual(Reading.fitted(slide, in: upright), CGSize(width: 400, height: 225))
        // Whole, a page would be a third as wide as an iPhone on its side: it fills the width instead
        XCTAssertEqual(Reading.fitted(paper, in: onItsSide), CGSize(width: 750, height: 1050))
        XCTAssertEqual(Reading.fitted(slide, in: onItsSide).height, 330, accuracy: 0.001)
        XCTAssertEqual(Reading.fitted(strip, in: upright), CGSize(width: 400, height: 6000))
        XCTAssertEqual(Reading.fitted(.zero, in: upright), upright)
    }
}
