import XCTest
@testable import Nasby

/// A big file goes to the NAS in pieces, with how far it is and a way to stop.
@MainActor
final class UploadPiecesTests: XCTestCase {
    /// A NAS that answers each request as the test says: nil and it never does.
    private final class Fake: URLProtocol {
        typealias Says = @Sendable (String) -> (Int, String)?
        static let says = Locked<Says?>(nil)
        static let asked = Locked<[String]>([])
        static let bodies = Locked<[Data]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let what = "\(request.httpMethod ?? "GET") \(url.path)"
            Self.asked.value.append(what)
            if request.httpMethod == "PUT", let stream = request.httpBodyStream {
                var body = Data(), some = [UInt8](repeating: 0, count: 1 << 16)
                stream.open()
                while case let n = stream.read(&some, maxLength: some.count), n > 0 { body.append(contentsOf: some[0..<n]) }
                stream.close()
                Self.bodies.value.append(body)
            }
            guard let (status, text) = Self.says.value?(what),
                  let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ says: @escaping Fake.Says) -> NasbyClient {
        Fake.says.value = says
        Fake.asked.value = []
        Fake.bodies.value = []
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Fake.self]
        return NasbyClient(base: URL(string: "http://\(UUID().uuidString.lowercased()).test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func file(_ text: String, name: String = "film.mp4") throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        let file = folder.appendingPathComponent(name)
        try Data(text.utf8).write(to: file)
        return file
    }

    private nonisolated static let start = "POST /api/fs/upload/pieces"
    private nonisolated static func put(_ n: Int) -> String { "PUT /api/fs/upload/pieces/abc/\(n)" }
    private nonisolated static func wants(_ left: [Int]) -> (Int, String) { (200, #"{"id": "abc", "piece": 4, "left": \#(left)}"#) }
    private nonisolated static let more = (200, #"{"done": false, "left": 1}"#)
    private nonisolated static let there = (200, #"{"done": true, "path": "Films/film.mp4", "bytes": 10, "id": null}"#)

    /// Ten bytes in pieces of four.
    private func send(by client: NasbyClient, stop: UploadStop = UploadStop(), told: (@Sendable (UploadNews) -> Void)? = nil) async throws -> PathReply {
        try await client.uploadInPieces(file: try file("0123456789"), name: "film.mp4", to: "Films", size: 10, modified: 1000,
                                        stop: stop, retryAfter: .milliseconds(1), told: told)
    }

    private func refusal(_ work: () async throws -> PathReply) async -> String {
        do {
            _ = try await work()
            return "nothing"
        } catch { return error.localizedDescription }
    }

    // ------------------------------------------------------------ arithmetic

    func testPieces() {
        XCTAssertEqual(UploadPieces.count(size: 10, piece: 4), 3)
        XCTAssertEqual(UploadPieces.count(size: 8, piece: 4), 2)
        XCTAssertEqual((0..<3).map { UploadPieces.length($0, size: 10, piece: 4) }, [4, 4, 2])
        XCTAssertEqual(UploadPieces.had(size: 10, piece: 4, left: [0, 1, 2]), 0)
        XCTAssertEqual(UploadPieces.had(size: 10, piece: 4, left: [2]), 8)
        XCTAssertEqual(UploadPieces.had(size: 10, piece: 4, left: [0]), 6)
    }

    func testOnlyABigFileAndANewEnoughNAS() {
        let big = UploadPieces.over + 1
        XCTAssertTrue(UploadPieces.takes(size: big, version: UploadPieces.since))
        XCTAssertTrue(UploadPieces.takes(size: big, version: "1.0.0"))
        XCTAssertFalse(UploadPieces.takes(size: big, version: "0.58.3"))
        XCTAssertFalse(UploadPieces.takes(size: UploadPieces.over, version: UploadPieces.since))
    }

    func testAPieceIsItsPartOfTheFile() throws {
        let source = try file("0123456789")
        let last = try UploadPieces.cut(2, of: source, size: 10, piece: 4)
        defer { try? FileManager.default.removeItem(at: last.deletingLastPathComponent()) }
        XCTAssertEqual(try Data(contentsOf: last), Data("89".utf8))
        // Shorter than it was when it was picked
        XCTAssertThrowsError(try UploadPieces.cut(1, of: try file("01234"), size: 10, piece: 4))
    }

    // ------------------------------------------------------------ what's tried again, and what's said

    func testWhatIsTriedAgain() {
        XCTAssertTrue(UploadPieces.isTriedAgain(APIError.unreachable("No answer")))
        XCTAssertTrue(UploadPieces.isTriedAgain(APIError.server(status: 502, message: "")))
        XCTAssertTrue(UploadPieces.isTriedAgain(APIError.server(status: 409, message: "That piece is being sent a second time. Try again")))
        XCTAssertFalse(UploadPieces.isTriedAgain(APIError.server(status: 507, message: "No room")))
        XCTAssertFalse(UploadPieces.isTriedAgain(APIError.server(status: 409, message: "All of it has arrived")))
        XCTAssertFalse(UploadPieces.isTriedAgain(APIError.server(status: 413, message: "Too big")))
        XCTAssertFalse(UploadPieces.isTriedAgain(APIError.notAllowed("No")))
        XCTAssertTrue(UploadPieces.isLost(APIError.server(status: 409, message: "What had arrived of that file isn't there any more. Send it again")))
        XCTAssertFalse(UploadPieces.isLost(APIError.server(status: 409, message: "Something else")))
    }

    func testEveryPieceGoes() async throws {
        let news = Locked<[UploadNews]>([])
        let client = nas { $0 == Self.start ? Self.wants([0, 1, 2]) : $0 == Self.put(2) ? Self.there : Self.more }
        let sent = try await send(by: client) { news.value.append($0) }
        XCTAssertEqual(sent.path, "Films/film.mp4")
        XCTAssertEqual(sent.bytes, 10)
        XCTAssertEqual(Fake.asked.value, [Self.start, Self.put(0), Self.put(1), Self.put(2)])
        XCTAssertEqual(Fake.bodies.value.map { String(decoding: $0, as: UTF8.self) }, ["0123", "4567", "89"])
        XCTAssertEqual(news.value.first?.sent, 0)
    }

    func testItGoesOnWhereItStopped() async throws {
        let news = Locked<[UploadNews]>([])
        let client = nas { $0 == Self.start ? Self.wants([2]) : Self.there }
        _ = try await send(by: client) { news.value.append($0) }
        XCTAssertEqual(Fake.asked.value, [Self.start, Self.put(2)])
        // What was there from before counts as sent, and not as speed
        XCTAssertEqual(news.value.first, UploadNews(sent: 8))
    }

    func testAPieceThatFailsIsTriedThreeTimesMore() async throws {
        let turns = Locked(0), news = Locked<[UploadNews]>([])
        let client = nas { what in
            if what == Self.start { return Self.wants([2]) }
            turns.value += 1
            return turns.value < 3 ? (503, #"{"detail": "Restarting"}"#) : Self.there
        }
        _ = try await send(by: client) { news.value.append($0) }
        XCTAssertEqual(turns.value, 3)
        XCTAssertEqual(news.value.filter(\.waiting).map(\.sent), [8, 8])

        turns.value = 0
        let broken = nas { what in
            if what == Self.start { return Self.wants([2]) }
            turns.value += 1
            return (503, #"{"detail": "Restarting"}"#)
        }
        let why = await refusal { try await send(by: broken) }
        XCTAssertEqual(why, "Restarting")
        XCTAssertEqual(turns.value, 1 + UploadPieces.tries)
    }

    func testARefusalIsSaidAsItComes() async throws {
        for (status, words) in [(400, "Upload into an existing folder"), (507, "There isn't room for it on the NAS")] {
            let client = nas { _ in (status, #"{"detail": "\#(words)"}"#) }
            let why = await refusal { try await send(by: client) }
            XCTAssertEqual(why, words)
            XCTAssertEqual(Fake.asked.value, [Self.start])
        }
    }

    func testWhatWasLostIsSentAgain() async throws {
        let turns = Locked(0)
        let client = nas { what in
            if what == Self.start { return Self.wants([2]) }
            turns.value += 1
            return turns.value == 1 ? (409, #"{"detail": "What had arrived of that file isn't there any more. Send it again"}"#) : Self.there
        }
        _ = try await send(by: client)
        XCTAssertEqual(Fake.asked.value, [Self.start, Self.put(2), Self.start, Self.put(2)])
    }

    func testStillMissingIsNeverSaidAsUploaded() async throws {
        let client = nas { $0 == Self.start ? Self.wants([2]) : Self.more }
        let why = await refusal { try await send(by: client) }
        XCTAssertEqual(why, UploadPieces.stillMissing)
    }

    func testStoppingTakesAwayTheHalf() async throws {
        let stop = UploadStop()
        /// What the NAS says to the DELETE, and what's thrown then.
        for (answer, expected) in [((200, #"{"ok": true}"#), UploadStopped()), ((404, #"{"detail": "There's no upload like that. Send the file again"}"#), UploadStopped()),
                                   ((500, #"{"detail": "No"}"#), UploadStopped(half: true))] {
            let stop = UploadStop()
            let client = nas { what in
                if what == Self.start { return Self.wants([0, 1, 2]) }
                if what.hasPrefix("DELETE") { return answer }
                stop.stop()
                return nil              // the piece is on its way
            }
            do {
                _ = try await send(by: client, stop: stop)
                XCTFail("It was stopped")
            } catch {
                XCTAssertEqual(error as? UploadStopped, expected)
            }
            XCTAssertEqual(Fake.asked.value.last, "DELETE /api/fs/upload/pieces/abc")
        }
        // All of it had arrived by then
        let client = nas { what in
            if what == Self.start { return Self.wants([2]) }
            if what.hasPrefix("DELETE") { return (409, #"{"detail": "All of it has arrived, and it's in its place"}"#) }
            stop.stop()
            return nil
        }
        let sent = try await send(by: client, stop: stop)
        XCTAssertEqual(sent.path, "Films/film.mp4")
    }

    /// Only the wish to stop takes the half away: a sign-in that ends leaves it to go on with.
    func testBeingCalledOffLeavesTheHalf() async throws {
        let client = nas { $0 == Self.start ? Self.wants([0, 1, 2]) : nil }
        let source = try file("0123456789")
        let going = Task { try await client.uploadInPieces(file: source, name: "film.mp4", to: "Films", size: 10, modified: 1000) }
        for _ in 0..<200 where Fake.asked.value.count < 2 { try await Task.sleep(for: .milliseconds(20)) }
        going.cancel()
        _ = await going.result
        XCTAssertEqual(Fake.asked.value, [Self.start, Self.put(0)])
    }

    // ------------------------------------------------------------ which way a file goes

    func testWhichWayAFileGoes() async throws {
        func way(_ size: Int64, _ version: String) async throws -> [String] {
            let big = try file("", name: "big.bin")
            let handle = try FileHandle(forWritingTo: big)
            try handle.truncate(atOffset: UInt64(size))         // holes, which take no room
            try handle.close()
            let client = nas { what in
                if what == "GET /api/health" { return (200, #"{"ok": true, "version": "\#(version)"}"#) }
                if what == Self.start { return (200, #"{"id": "abc", "piece": \#(UploadPieces.over), "left": [1]}"#) }
                return (200, #"{"done": true, "path": "Films/big.bin", "bytes": \#(size)}"#)
            }
            _ = try await client.upload(file: big, name: "big.bin", to: "Films")
            return Fake.asked.value
        }
        let small = try await way(10, UploadPieces.since)
        XCTAssertEqual(small, ["POST /api/fs/upload"])
        let big = try await way(UploadPieces.over + 1, UploadPieces.since)
        XCTAssertEqual(big, ["GET /api/health", Self.start, Self.put(1)])
        let older = try await way(UploadPieces.over + 1, "0.58.3")
        XCTAssertEqual(older, ["GET /api/health", "POST /api/fs/upload"])
    }

    // ------------------------------------------------------------ how far, how fast

    func testHowFarAndHowFast() {
        var pace = UploadPace()
        let mb: Int64 = 1 << 20, gb: Int64 = 1 << 30, start = Date(timeIntervalSince1970: 1000)
        pace.total = 14 * gb
        XCTAssertEqual(pace.words(at: start), "")
        pace.heard(sent: 5 * gb, at: start)          // from before: no speed
        pace.heard(sent: 5 * gb + 42 * mb, moved: 42 * mb, at: start + 1)
        XCTAssertNil(pace.speed(at: start + 2), "not enough to go by")
        pace.heard(sent: 5 * gb + 168 * mb, moved: 126 * mb, at: start + 4)
        XCTAssertEqual(pace.speed(at: start + 4), Double(42 * mb))
        XCTAssertEqual(Words.unbroken(pace.words(at: start + 4)), Words.unbroken("42.0 MB/s · about 4 min left"))
        XCTAssertEqual(Words.unbroken(pace.amounts), Words.unbroken("5.2 of 14.0 GB"))
        pace.heard(sent: 5 * gb, waiting: true, at: start + 5)
        XCTAssertEqual(pace.words(at: start + 5), "Waiting for the connection…")
        pace.isStopping = true
        XCTAssertEqual(pace.words(at: start + 5), "Stopping…")
    }

    func testAmountsAndTimeLeft() {
        var pace = UploadPace()
        pace.total = 2 << 30
        pace.heard(sent: 512 << 20)
        XCTAssertEqual(Words.unbroken(pace.amounts), Words.unbroken("512.0 MB of 2.0 GB"))
        XCTAssertEqual(pace.share, 0.25)
        XCTAssertEqual(UploadPace.left(59), "under a minute left")
        XCTAssertEqual(UploadPace.left(90), "about 2 min left")
        XCTAssertEqual(UploadPace.left(3900), "about 1 h 5 min left")
    }

    func testStoppedWords() {
        XCTAssertEqual(Uploads.stopped(2, of: 5, half: nil), "Upload stopped: 2 of 5 files uploaded.")
        XCTAssertEqual(Uploads.stopped(0, of: 1, half: "a.mp4"),
                       "Upload stopped: 0 of 1 file uploaded. What had arrived of a.mp4 couldn't be taken away just now; the NAS clears it within a week.")
    }

    // ------------------------------------------------------------ stopping what the app sends

    func testStoppingLeavesWhatArrivedAndSendsNoMore() async throws {
        let session = Session(signedInTo: nas { what in
            if what == "GET /api/health" { return (200, #"{"ok": true, "version": "0.62.0"}"#) }
            if what == "GET /api/config" { return (200, #"{"version": "0.62.0", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Scans", "categories": [], "thumb_exts": []}"#) }
            return nil                  // the file is on its way
        })
        let root = try file("").deletingLastPathComponent()
        let uploads = Uploads(scans: Scans(root: root))
        uploads.send(files: [try file("one", name: "a.txt"), try file("two", name: "b.txt")], to: "Documents", with: session)
        for _ in 0..<200 where !Fake.asked.value.contains("POST /api/fs/upload") { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(uploads.pace?.total, 6)
        uploads.stopSending()
        XCTAssertEqual(uploads.pace?.isStopping, true)
        for _ in 0..<200 where uploads.busy { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(uploads.summary, "Upload stopped: 0 of 2 files uploaded.")
        XCTAssertTrue(uploads.failed.isEmpty)
        XCTAssertNil(uploads.pace)
        XCTAssertEqual(Fake.asked.value.filter { $0 == "POST /api/fs/upload" }.count, 1)
    }
}
