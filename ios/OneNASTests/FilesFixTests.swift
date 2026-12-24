import XCTest
@testable import OneNAS

/// Sending files and scans, and what the Files extension goes by.
@MainActor
final class FilesFixTests: XCTestCase {
    /// A NAS that says what it's told to at each address, and isn't there for any other.
    private final class Scripted: URLProtocol {
        static let says = Locked<[String: (status: Int, text: String)]>([:])
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append(url.path)
            guard let said = Self.says.value[url.path],
                  let http = HTTPURLResponse(url: url, statusCode: said.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(said.text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private static let there: [String: (status: Int, text: String)] = [
        "/api/health": (200, #"{"ok": true, "version": "0.24.0"}"#),
        "/api/config": (200, #"{"version": "0.24.0", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Scans", "categories": [], "thumb_exts": []}"#),
        "/api/fs/upload": (200, #"{"path": "Documents/Scan.pdf", "bytes": 4}"#),
    ]

    /// One with a "Scan.pdf" in Documents already, four bytes long. This is what's in it.
    private static func thereWithScan(_ text: String) -> [String: (status: Int, text: String)] {
        there.merging([
            "/api/browse": (200, #"{"path": "Documents", "folders": [], "files": [{"id": 7, "path": "Documents/Scan.pdf", "name": "Scan.pdf", "size": 4}]}"#),
            "/api/file/7": (200, text),
        ]) { $1 }
    }

    /// One at an address of its own, so that what's remembered of one isn't of the next.
    private func nas(_ says: [String: (status: Int, text: String)]) -> OneNASClient {
        Scripted.says.value = says
        Scripted.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Scripted.self]
        return OneNASClient(base: URL(string: "http://\(UUID().uuidString.lowercased()).test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func folder() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder
    }

    /// As the scanner leaves one. Four bytes long.
    private func pdf(_ name: String = "Scan 2026-12-23 14.05.pdf") throws -> URL {
        let file = try folder().appendingPathComponent(name)
        try Data("scan".utf8).write(to: file)
        return file
    }

    private func isThere(_ file: URL) -> Bool { FileManager.default.fileExists(atPath: file.path) }

    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    // ------------------------------------------------------------ sending

    func testAScanIsKeptUntilTheNASHasIt() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        var says = Self.there
        says["/api/fs/upload"] = (507, #"{"detail": "The disk is full"}"#)
        let session = Session(signedInTo: nas(says)), taken = try pdf()
        uploads.send(scan: taken, to: "Documents", with: session)
        XCTAssertFalse(isThere(taken), "It has gone to where scans are kept")
        await until { !uploads.busy }
        let scan = try XCTUnwrap(uploads.failed.first?.job.scan)
        XCTAssertEqual(uploads.summary, "Couldn't send Scan 2026-12-23 14.05.pdf: The disk is full")
        XCTAssertTrue(isThere(scans.file(scan)))

        Scripted.says.value = Self.there
        uploads.tryAgain(with: session)
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertEqual(uploads.landed["Documents"], 1)
        XCTAssertFalse(isThere(scans.file(scan)))
    }

    func testWhatIsSentWaitsForTheNAS() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), session = Session(signedInTo: nas([:]))
        uploads.send(files: [try pdf("a.pdf")], to: "Documents", with: session)
        await until { uploads.waits }
        XCTAssertEqual(uploads.summary, "1 file will be sent when your OneNAS answers again. Keep the app open until then.")
        XCTAssertTrue(uploads.failed.isEmpty)

        Scripted.says.value = Self.there
        let isBack = await session.isBack()
        XCTAssertTrue(isBack)
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertEqual(uploads.landed["Documents"], 1)
    }

    func testStoppingToWaitListsWhatIsLeft() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), session = Session(signedInTo: nas([:]))
        uploads.send(files: [try pdf("a.pdf"), try pdf("b.pdf")], to: "Documents", with: session)
        await until { uploads.waits }
        uploads.stopWaiting()
        XCTAssertFalse(uploads.busy)
        XCTAssertEqual(uploads.summary, "Couldn't send a.pdf, b.pdf: Your OneNAS isn't answering.")
        uploads.dismissFailures()
        XCTAssertNil(uploads.summary)
    }

    /// The app was closed after the NAS had all of it and before it could say so.
    func testAScanThatArrivedIsNotSentTwice() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        let scan = Scans.Scan(name: "Scan.pdf", folder: "Documents", who: "nas owner")
        try scans.keep(try pdf(), as: scan)
        uploads.belong(to: "nas owner", by: "abc", with: Session(signedInTo: nas(Self.thereWithScan("scan"))))
        await until { !uploads.busy }
        XCTAssertFalse(isThere(scans.file(scan)))
        XCTAssertFalse(Scripted.asked.value.contains("/api/fs/upload"))
    }

    /// What's there has the scan's name and size, and isn't the scan: that would be gone for good.
    func testAScanIsSentThoughAnotherFileLooksLikeIt() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        try scans.keep(try pdf(), as: .init(name: "Scan.pdf", folder: "Documents", who: "nas owner"))
        uploads.belong(to: "nas owner", by: "abc", with: Session(signedInTo: nas(Self.thereWithScan("else"))))
        await until { !uploads.busy }
        XCTAssertNil(uploads.summary)
        XCTAssertTrue(Scripted.asked.value.contains("/api/fs/upload"))
    }

    func testAScanThatDidNotArriveWholeIsKept() async throws {
        let scans = Scans(root: try folder()), uploads = Uploads(scans: scans)
        var says = Self.there
        says["/api/fs/upload"] = (200, #"{"path": "Documents/Scan.pdf", "bytes": 3}"#)
        uploads.send(scan: try pdf("Scan.pdf"), to: "Documents", with: Session(signedInTo: nas(says)))
        await until { !uploads.busy }
        XCTAssertEqual(uploads.summary, "Couldn't send Scan.pdf: It didn't arrive whole.")
        XCTAssertTrue(isThere(scans.file(try XCTUnwrap(uploads.failed.first?.job.scan))))
    }

    /// Deleted between the picking and its turn: that's no reason to wait for the NAS.
    func testAPickedFileThatHasGone() async throws {
        let uploads = Uploads(scans: Scans(root: try folder())), session = Session(signedInTo: nas(Self.there)), file = try pdf("a.pdf")
        try FileManager.default.removeItem(at: file)
        uploads.send(files: [file], to: "Documents", with: session)
        await until { !uploads.busy }
        XCTAssertEqual(uploads.failed.map(\.job.name), ["a.pdf"])
        XCTAssertFalse(session.away)
        XCTAssertFalse(Scripted.asked.value.contains("/api/fs/upload"))
    }

    func testScansAreForWhoeverMadeThem() throws {
        let scans = Scans(root: try folder())
        let mine = Scans.Scan(name: "Scan.pdf", who: "nas owner"), theirs = Scans.Scan(name: "Scan.pdf", who: "nas account Sam")
        // Made before the NAS had said who was signed in
        let unsaid = Scans.Scan(name: "Scan.pdf", signIn: "mark", made: .now.addingTimeInterval(5))
        for scan in [mine, theirs, unsaid] { try scans.keep(try pdf(), as: scan) }
        XCTAssertEqual(scans.all(of: "nas owner", signIn: "another").map(\.id), [mine.id])
        XCTAssertEqual(scans.all(of: "nas owner", signIn: "mark").map(\.id), [mine.id, unsaid.id])
        // Once it's known whose it is, it stays theirs with any sign-in
        XCTAssertEqual(scans.all(of: "nas owner", signIn: nil).map(\.id), [mine.id, unsaid.id])
        XCTAssertEqual(scans.all(of: "nas account Sam", signIn: "theirs").map(\.id), [theirs.id])
        // The owner has given the account another name: its sign-in is still the same
        XCTAssertEqual(scans.all(of: "nas account Samuel", signIn: "theirs").map(\.id), [theirs.id])
        XCTAssertEqual(scans.all(of: "nas account Sam", signIn: "another").map(\.id), [])
    }

    func testTwoScansInOneMinute() throws {
        let page = UIGraphicsImageRenderer(size: CGSize(width: 20, height: 30)).image { _ in }, now = Date.now
        let one = try DocumentScanner.Coordinator.pdf(of: 1, at: now) { _ in page }
        let two = try DocumentScanner.Coordinator.pdf(of: 3, at: now) { _ in page }
        XCTAssertEqual(one.lastPathComponent, two.lastPathComponent)
        XCTAssertEqual(CGPDFDocument(one as CFURL)?.numberOfPages, 1)
        XCTAssertEqual(CGPDFDocument(two as CFURL)?.numberOfPages, 3)
    }

    func testUploadsWords() {
        let many = 1204.formatted()
        XCTAssertEqual(Uploads.sending(1, of: 1), "Sending 1 file…")
        XCTAssertEqual(Uploads.sending(1205, of: 1204), "Sending \(many) of \(many)…")
        XCTAssertEqual(Uploads.waiting(1204, isKept: true), "\(many) files will be sent when your OneNAS answers again.")
        XCTAssertEqual(Uploads.waiting(1, isKept: false), "1 file will be sent when your OneNAS answers again. Keep the app open until then.")
        XCTAssertEqual(Uploads.unsent(["a.pdf", "a photo"], "No."), "Couldn't send a.pdf and a photo: No.")
        XCTAssertEqual(Uploads.unsent(["a photo", "a photo"], "No."), "Couldn't send 2 files: No.")
        XCTAssertEqual(Uploads.unsent(["a", "b", "c", "d"], "No."), "Couldn't send 4 files: No.")
    }

    // ------------------------------------------------------------ whether it's a OneNAS that answers

    func testKnockingRemembersAYesForAWhile() async throws {
        let client = nas(Self.there)
        try await client.knock()
        try await client.knock()
        XCTAssertEqual(Scripted.asked.value, ["/api/health"])
        Scripted.says.value = [:]
        try await client.knock()
        do {
            try await client.knock(again: true)
            XCTFail("It isn't there")
        } catch {}
        do {
            try await client.knock()
            XCTFail("The yes from before doesn't count any more")
        } catch {}
    }

    func testKnockingAtSomebodyElses() async {
        let client = nas(["/api/health": (200, "<html>Sign in to the hotel's Wi-Fi</html>")])
        do {
            try await client.knock()
            XCTFail("That isn't a OneNAS")
        } catch {
            XCTAssertEqual(error as? APIError, .notOneNAS)
        }
    }

    func testWhatIsRefused() {
        XCTAssertTrue(APIError.notAllowed("").isRefusal)
        XCTAssertTrue(APIError.server(status: 400, message: "").isRefusal)
        XCTAssertFalse(APIError.server(status: 408, message: "").isRefusal)
        XCTAssertFalse(APIError.server(status: 503, message: "").isRefusal)
        XCTAssertFalse(APIError.unreachable("").isRefusal)
        XCTAssertFalse(APIError.notSignedIn.isRefusal)
    }

    // ------------------------------------------------------------ what Files has been shown

    func testWhatFilesWasShownOfAFolder() throws {
        let seen = FilesSeen(shelf: try folder()), end = String(repeating: "/a folder with a long name", count: 10)
        seen.remember(["f/1", "d/x"], in: "2024" + end)
        seen.remember(["f/2"], in: "2025" + end)
        XCTAssertEqual(seen.ids(in: "2024" + end), ["f/1", "d/x"])
        XCTAssertEqual(seen.ids(in: "2025" + end), ["f/2"])
        XCTAssertEqual(seen.ids(in: "2026" + end), [])
        XCTAssertEqual(Set(seen.folders()), ["2024" + end, "2025" + end])
        seen.forget("2024" + end)
        XCTAssertEqual(seen.folders(), ["2025" + end])
    }

    /// Earlier versions named a folder's file by the end of its path.
    func testWhatAnEarlierVersionWroteDown() throws {
        let shelf = try folder(), seen = FilesSeen(shelf: shelf)
        try Data("Documents\nf/1\nf/2".utf8).write(to: shelf.appendingPathComponent("RG9jdW1lbnRz"))
        XCTAssertEqual(seen.folders(), ["Documents"])
        XCTAssertEqual(seen.ids(in: "Documents"), ["f/1", "f/2"])
    }

    func testWhatIsMissingFromAFolder() {
        let whole = FilesSeen.missing(["f/1", "f/2", "d/x"], from: ["f/2"], isCut: false)
        XCTAssertEqual(whole.gone, ["f/1", "d/x"])
        XCTAssertEqual(whole.unsure, [])
        let cut = FilesSeen.missing(["f/1", "f/2", "d/x"], from: ["f/2"], isCut: true)
        XCTAssertEqual(cut.gone, ["d/x"])
        XCTAssertEqual(cut.unsure, ["f/1"])
    }

    func testWhatHasBeenSentFromFiles() throws {
        let sent = FilesSent(shelf: try folder()), now = Date.now, changed = now.addingTimeInterval(-500)
        let note = FilesSent.Note(path: "Documents/a.pdf", size: 4, changed: changed, at: now)
        sent.keep(note, for: "new/1")
        XCTAssertEqual(sent.note(for: "new/1", size: 4, changed: changed), note)
        XCTAssertNil(sent.note(for: "new/2", size: 4, changed: changed))
        XCTAssertNil(sent.note(for: "new/1", size: 5, changed: changed), "Changed since")
        XCTAssertNil(sent.note(for: "new/1", size: 4, changed: now), "Changed since")
        // A week on, the old ones are swept out
        sent.keep(.init(path: "Documents/b.pdf", size: 4, changed: changed, at: now.addingTimeInterval(8 * 86_400)), for: "new/2")
        XCTAssertNil(sent.note(for: "new/1", size: 4, changed: changed))
        XCTAssertNotNil(sent.note(for: "new/2", size: 4, changed: changed))
    }

    func testTheSameFileInAFolder() throws {
        let there: BrowseResult = try OneNASClient.decode(Data(#"{"path": "", "folders": [], "files": [{"id": 1, "path": "a.pdf", "name": "a.pdf", "size": 4}]}"#.utf8))
        XCTAssertEqual(there.twin(of: "a.pdf", size: 4)?.id, 1)
        XCTAssertEqual(there.twin(of: "a.pdf", size: nil)?.id, 1)
        XCTAssertNil(there.twin(of: "a.pdf", size: 5))
        XCTAssertNil(there.twin(of: "b.pdf", size: 4))
        XCTAssertFalse(there.mayBeCut)
    }
}
