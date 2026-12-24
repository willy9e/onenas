import XCTest
@testable import OneNAS

/// What Music says and how it's measured out. No server needed, and nothing is played.
final class MusicTests: XCTestCase {
    func testASongThatWontPlaySaysWhoseFaultItIs() {
        // A NAS that isn't there: the song is fine, and Play may work the next time
        for code in [URLError.Code.cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet, .timedOut, .cannotFindHost] {
            XCTAssertEqual(MusicPlayer.words(for: URLError(code)), "Your OneNAS isn't answering.")
        }
        // As the player hands it over
        XCTAssertEqual(MusicPlayer.words(for: NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost)), "Your OneNAS isn't answering.")
        // A kind of file this iPhone doesn't know, with iOS's own reason
        let kind = NSError(domain: "AVFoundationErrorDomain", code: -11828, userInfo: [NSLocalizedDescriptionKey: "Cannot Open"])
        XCTAssertEqual(MusicPlayer.words(for: kind), "This iPhone can't play this file. (Cannot Open)")
        XCTAssertEqual(MusicPlayer.words(for: nil), "This iPhone can't play this file.")
    }

    func testHowManySongsAnAlbumHas() {
        // Before the songs are here, and once they are: they know better than the list did
        XCTAssertEqual(MusicWords.songs(nil, of: 12, most: 2000), "12 songs")
        XCTAssertEqual(MusicWords.songs(11, of: 12, most: 2000), "11 songs")
        XCTAssertEqual(MusicWords.songs(1, of: 0, most: 2000), "1 song")
        // More than the NAS gives at once: how many there are, and how many of them these are
        XCTAssertEqual(MusicWords.songs(2000, of: 3210, most: 2000), "\(3210.formatted()) songs (first \(2000.formatted()))")
        XCTAssertEqual(MusicWords.songs(2000, of: 2000, most: 2000), "\(2000.formatted()) songs")
    }

    /// An audiobook's parts are given their length as a song's tags write it, and it's read back from that.
    @MainActor func testALengthIsReadBackAsItWasWritten() {
        for seconds in [0.0, 59, 60, 225, 3599, 3600, 36_061] {
            XCTAssertEqual(MusicPlayer.seconds(MusicPlayer.clock(seconds)), seconds)
        }
        XCTAssertNil(MusicPlayer.seconds("about an hour"))
    }

    /// Not music, but opened from the same place as an audiobook: a book, for an account kept to some folders.
    func testWhichBooksAreReadHere() {
        func book(_ ext: String) -> LibFile { LibFile(id: 1, title: "T", name: "f\(ext)", path: "x/f\(ext)", ext: ext, position: 0, done: false) }
        XCTAssertTrue(LibraryOneView.reads(book(".pdf"), limited: false))
        XCTAssertFalse(LibraryOneView.reads(book(".pdf"), limited: true))
        XCTAssertTrue(LibraryOneView.reads(book(".epub"), limited: true))
        XCTAssertFalse(LibraryOneView.reads(book(".mobi"), limited: false))
    }
}
