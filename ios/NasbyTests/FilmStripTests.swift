import CoreGraphics
import ImageIO
import XCTest
@testable import Nasby

/// The row of frames over the player's time bar: which frame is where in the NAS's sheet, how many are shown, where
/// the row stands, and when the NAS is asked for the sheet. No server needed: the replies are made here.
final class FilmStripTests: XCTestCase {
    func testAPlaceHasItsFrame() {
        XCTAssertEqual(Watching.Strip.index(at: 454, step: 10, count: 72), 45)
        XCTAssertEqual(Watching.Strip.index(at: 9999, step: 10, count: 72), 71)
        XCTAssertEqual(Watching.Strip.index(at: -1, step: 10, count: 72), 0)
        // A note that says nothing of the step or the number points at no frame past the sheet
        XCTAssertEqual(Watching.Strip.index(at: 454, step: 0, count: 0), 0)
    }

    func testTheRowShowsWhatIsBeforeAndAfter() {
        XCTAssertEqual(Watching.Strip.times(around: 100, step: 10, length: 720, each: 1), [90, 100, 110])
        // Nothing before the start, and nothing at or past the end
        XCTAssertEqual(Watching.Strip.times(around: 5, step: 10, length: 720, each: 2), [5, 15, 25])
        XCTAssertEqual(Watching.Strip.times(around: 715, step: 10, length: 720, each: 2), [695, 705, 715])
    }

    func testAWideBarHasFiveFramesAndAPhoneThree() {
        XCTAssertEqual(Watching.Strip.each(forWidth: 430), 1)
        XCTAssertEqual(Watching.Strip.each(forWidth: 744), 2)
    }

    func testAPlaceIsInTheLastChapterBegun() {
        let chapters = [PlayChapter(at: 0, label: "Leaving"), PlayChapter(at: 60, label: "Open water"), PlayChapter(at: 120, label: "The far shore")]
        XCTAssertEqual(Watching.Strip.chapter(at: 61, in: chapters), "Open water")
        XCTAssertEqual(Watching.Strip.chapter(at: 120, in: chapters), "The far shore")
        XCTAssertNil(Watching.Strip.chapter(at: 5, in: []))
    }

    func testANasTooOldToMakeFramesSaysNothingOfThem() throws {
        let old: PlayInfo = try NasbyClient.decode(Data(#"{"id": 1, "name": "a.mp4", "kind": "video", "audio": [], "subs": [], "copyable": true}"#.utf8))
        XCTAssertNil(old.strip)
        let new: PlayInfo = try NasbyClient.decode(Data(#"{"id": 1, "name": "a.mp4", "kind": "video", "audio": [], "subs": [], "copyable": true, "strip": true}"#.utf8))
        XCTAssertEqual(new.strip, true)
    }

    func testTheNotesWordsAreRead() throws {
        let note: PlayStrip = try NasbyClient.decode(Data(#"{"state": "ready", "step": 10, "count": 18, "cols": 16, "w": 160, "h": 90}"#.utf8))
        XCTAssertEqual(note.state, "ready")
        XCTAssertEqual(note.step, 10)
        XCTAssertEqual([note.count, note.cols, note.w, note.h], [18, 16, 160, 90])
    }

    func testAFrameIsCutFromItsPlaceInTheSheet() throws {
        let strip = Watching.Strip(about: PlayStrip(state: "ready", step: 10, count: 4, cols: 2, w: 160, h: 90), sheet: try Self.sheet())
        // Red, green in the first row; blue, white in the second
        for (time, colour) in [(0.0, [255, 0, 0]), (10, [0, 255, 0]), (20, [0, 0, 255]), (35, [255, 255, 255])] {
            let cell = try XCTUnwrap(strip.frame(at: time))
            XCTAssertEqual([cell.width, cell.height], [160, 90])
            XCTAssertEqual(try Self.colour(of: cell), colour, "at \(time)")
        }
    }

    func testTheRowStandsUnderTheThumbAndInsideTheBar() {
        XCTAssertEqual(Watching.FilmStripRow.left(centre: 400, row: 200, width: 800, fold: nil), 300)
        XCTAssertEqual(Watching.FilmStripRow.left(centre: 10, row: 200, width: 800, fold: nil), 0)
        XCTAssertEqual(Watching.FilmStripRow.left(centre: 790, row: 200, width: 800, fold: nil), 600)
    }

    /// On the half-open iPhone Duo nothing of the row is on the fold: it stays on the thumb's side of it.
    func testTheRowKeepsClearOfTheFold() {
        XCTAssertEqual(Watching.FilmStripRow.left(centre: 390, row: 200, width: 800, fold: 390...410), 190)
        XCTAssertEqual(Watching.FilmStripRow.left(centre: 405, row: 200, width: 800, fold: 390...410), 410)
        XCTAssertEqual(Watching.FilmStripRow.room(centre: 100, width: 800, fold: 390...410), 0...390)
        XCTAssertEqual(Watching.FilmStripRow.room(centre: 700, width: 800, fold: 390...410), 410...800)
        XCTAssertEqual(Watching.FilmStripRow.room(centre: 700, width: 800, fold: nil), 0...800)
    }

    // ---------------------------------------------------------------- asking the NAS

    func testTheNasIsAskedAgainWhileItMakesTheFrames() async throws {
        let png = try Self.png(Self.sheet())
        let nas = nas { request in
            if request.url?.path.hasSuffix("strip.webp") == true { return (200, png) }
            let first = Told.asked.value.count == 1
            return (200, Data((first ? #"{"state": "making", "step": 0, "count": 0, "cols": 0, "w": 0, "h": 0}"#
                                     : #"{"state": "ready", "step": 10, "count": 4, "cols": 2, "w": 160, "h": 90}"#).utf8))
        }
        let strip = await Watching.Strip.find(of: 7, from: nas, every: .milliseconds(10), atMost: .seconds(5))
        XCTAssertEqual(strip?.about.count, 4)
        XCTAssertEqual(strip?.sheet.width, 320)
        XCTAssertEqual(Told.asked.value, ["/api/play/7/strip", "/api/play/7/strip", "/api/play/7/strip.webp"])
    }

    func testAVideoWithoutFramesIsAskedAboutOnce() async {
        let nas = nas { _ in (200, Data(#"{"state": "none", "step": 0, "count": 0, "cols": 0, "w": 0, "h": 0}"#.utf8)) }
        let strip = await Watching.Strip.find(of: 7, from: nas, every: .milliseconds(10), atMost: .seconds(5))
        XCTAssertNil(strip)
        XCTAssertEqual(Told.asked.value, ["/api/play/7/strip"])
    }

    func testTheWaitForFramesEnds() async {
        let nas = nas { _ in (200, Data(#"{"state": "making", "step": 0, "count": 0, "cols": 0, "w": 0, "h": 0}"#.utf8)) }
        let strip = await Watching.Strip.find(of: 7, from: nas, every: .milliseconds(10), atMost: .milliseconds(60))
        XCTAssertNil(strip)
        XCTAssertGreaterThan(Told.asked.value.count, 1)
    }

    // ---------------------------------------------------------------- made here

    /// Answers each request as it's told to, and keeps what was asked.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (URLRequest) -> (status: Int, body: Data)>({ _ in (404, Data()) })
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append(url.path)
            let reply = Self.answer.value(request)
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: nil) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: reply.body)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ answer: @escaping @Sendable (URLRequest) -> (status: Int, body: Data)) -> NasbyClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Told.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private static func context(_ width: Int, _ height: Int) throws -> CGContext {
        try XCTUnwrap(CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
    }

    /// Two frames by two, each of one colour. A context counts from the foot, a picture from the top.
    private static func sheet() throws -> CGImage {
        let c = try context(320, 180)
        let cells: [(Int, Int, [CGFloat])] = [(0, 90, [1, 0, 0]), (160, 90, [0, 1, 0]), (0, 0, [0, 0, 1]), (160, 0, [1, 1, 1])]
        for (x, y, rgb) in cells {
            c.setFillColor(CGColor(srgbRed: rgb[0], green: rgb[1], blue: rgb[2], alpha: 1))
            c.fill(CGRect(x: x, y: y, width: 160, height: 90))
        }
        return try XCTUnwrap(c.makeImage())
    }

    private static func colour(of image: CGImage) throws -> [Int] {
        let c = try context(1, 1)
        c.draw(image, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        let pixel = try XCTUnwrap(c.data).assumingMemoryBound(to: UInt8.self)
        return (0..<3).map { Int(pixel[$0]) }
    }

    private static func png(_ image: CGImage) throws -> Data {
        let data = NSMutableData()
        let to = try XCTUnwrap(CGImageDestinationCreateWithData(data, "public.png" as CFString, 1, nil))
        CGImageDestinationAddImage(to, image, nil)
        XCTAssertTrue(CGImageDestinationFinalize(to))
        return data as Data
    }
}
