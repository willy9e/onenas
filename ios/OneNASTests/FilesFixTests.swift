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
        XCTAssertEqual(uploads.summary, "Couldn't send a.pdf and b.pdf: Your OneNAS isn't answering.")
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

    // ------------------------------------------------------------ folders in the Files app

    func testARenamedFolderStaysTheSameToFiles() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        XCTAssertEqual(marks.mark(of: "Bills/untitled folder/2026"), "Bills/untitled folder/2026")
        XCTAssertEqual(marks.mark(of: ""), "")
        marks.moved("Bills/untitled folder", to: "Bills/Water")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder/2026"), "Bills/Water/2026")
        XCTAssertEqual(marks.mark(of: "Bills/Water/2026"), "Bills/untitled folder/2026")
        XCTAssertEqual(marks.mark(of: "Bills/Waterworks"), "Bills/Waterworks")
        XCTAssertEqual(marks.path(of: "Bills/untitled folders"), "Bills/untitled folders")
        XCTAssertEqual(marks.path(of: ""), "")

        // The next one has the name that one had
        let next = marks.mark(of: "Bills/untitled folder")
        XCTAssertNotEqual(next, "Bills/untitled folder")
        XCTAssertEqual(marks.mark(of: "Bills/untitled folder"), next)
        XCTAssertEqual(marks.mark(of: "Bills/untitled folder/a/b"), next + "/a/b")
        XCTAssertEqual(marks.path(of: next + "/a/b"), "Bills/untitled folder/a/b")
        marks.moved(next, to: "Bills/Power")
        XCTAssertEqual(marks.path(of: next), "Bills/Power")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder"), "Bills/Water")

        // One inside it, and then a new one there with that one's old name
        marks.moved("Bills/untitled folder/2026", to: "Bills/Water/Last year")
        marks.moved("Bills/untitled folder", to: "Bills/City water")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder/2026/May"), "Bills/City water/Last year/May")
        let new = marks.mark(of: "Bills/City water/2026")
        XCTAssertNotEqual(new, "Bills/untitled folder/2026")
        XCTAssertEqual(marks.path(of: new), "Bills/City water/2026")

        // Gone: nothing is said of it or of what was in it any more
        marks.forget("Bills/untitled folder")
        XCTAssertEqual(marks.path(of: "Bills/untitled folder/2026"), "Bills/untitled folder/2026")
        XCTAssertEqual(marks.mark(of: "Bills/City water/2026"), "Bills/City water/2026")
        XCTAssertEqual(marks.path(of: next), "Bills/Power")
    }

    func testTwoFoldersWhoseNamesReadTheSame() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let one = "Docs/Mu\u{308}ller", other = "Docs/M\u{fc}ller"
        // Renamed from the one to the other
        marks.moved(one, to: other)
        XCTAssertEqual(marks.path(of: one).map { Array($0.utf8) }, Array(other.utf8))
        XCTAssertEqual(Array(marks.mark(of: other).utf8), Array(one.utf8))
        marks.moved(one, to: "Docs/Paul")
        XCTAssertEqual(marks.path(of: one).map { Array($0.utf8) }, Array("Docs/Paul".utf8))
        XCTAssertEqual(marks.path(of: other).map { Array($0.utf8) }, Array(other.utf8))
        XCTAssertEqual(Array(marks.mark(of: other).utf8), Array(other.utf8))
    }

    /// What's to be done to a folder that isn't where it was is done where it is by now, but never to another one that
    /// has got the first name of one that's gone.
    func testWhereAFolderIsByNow() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        XCTAssertNil(marks.path(of: "2025/May", after: "2025/May"))
        marks.moved("2025", to: "2025 old")
        XCTAssertEqual(marks.path(of: "2025/May", after: "2025/May"), "2025 old/May")
        XCTAssertNil(marks.path(of: "2025/May", after: "2025 old/May"))
        marks.moved("2025/May", to: "2025 old/Spring")
        XCTAssertEqual(marks.path(of: "2025/May", after: "2025 old/May"), "2025 old/Spring")
        marks.forget("2025/May")
        XCTAssertNil(marks.path(of: "2025/May", after: "2025 old/Spring"))
        marks.moved("2025", to: "2025")
        XCTAssertEqual(marks.path(of: "2025/June", after: "2025 old/June"), "2025/June")
        marks.moved("2025", to: "2024")
        marks.forget("2025")
        XCTAssertNil(marks.path(of: "2025", after: "2024"))
    }

    /// A folder is deleted in Files, and another put in its place. iOS can ask for the first to be deleted once more.
    func testAFolderMadeWhereOneWas() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        marks.moved("Docs/untitled folder", to: "Docs/A")
        for old in ["Docs/untitled folder", "Docs/B"] {
            let path = try XCTUnwrap(marks.path(of: old))
            marks.made(path)
            let new = marks.mark(of: path)
            XCTAssertNotEqual(new, old)
            XCTAssertNotEqual(marks.path(of: old), path)
            XCTAssertNotEqual(marks.path(of: old + "/c"), path + "/c")
            marks.forget(old)
            XCTAssertEqual(marks.path(of: new), path)
            XCTAssertEqual(marks.path(of: new + "/c"), path + "/c")
        }
    }

    /// Folders made, renamed and deleted as it comes: each keeps the mark it got first, and no two have the same.
    /// Some go on the web, and Files hears of it later. The mark of one that's gone never stands for another.
    func testFoldersKeepTheirMarksWhateverHappens() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        var seed: UInt64 = 7
        func roll(_ n: Int) -> Int {
            seed = seed &* 6364136223846793005 &+ 1442695040888963407
            return Int(seed >> 33) % n
        }
        var folders: [(path: String, mark: String)] = []           // as the NAS has them, and as Files knows them
        var gone: Set<String> = []                                 // the marks of those that Files still has
        for step in 0..<1200 {
            let names = ["a", "b", "c", "untitled folder"], above = folders.isEmpty || roll(3) == 0 ? "" : folders[roll(folders.count)].path + "/"
            switch roll(7) {
            case 0, 1, 2:
                let path = above + names[roll(names.count)]
                guard above.split(separator: "/").count < 4, !folders.contains(where: { $0.path == path }) else { continue }
                // Made in Files, or on the web, where nobody notices that it's another one
                if gone.contains(marks.mark(of: path)), roll(2) == 0 { marks.made(path) }
                folders.append((path, marks.mark(of: path)))
                gone.remove(marks.mark(of: path))
            case 3, 4:
                guard !folders.isEmpty else { continue }
                let it = folders[roll(folders.count)], up = (it.path as NSString).deletingLastPathComponent
                let path = (up.isEmpty ? "" : up + "/") + names[roll(names.count)]
                guard !folders.contains(where: { $0.path == path }) else { continue }
                marks.moved(it.mark, to: path)
                for i in folders.indices where folders[i].path == it.path || folders[i].path.hasPrefix(it.path + "/") {
                    folders[i].path = path + folders[i].path.dropFirst(it.path.count)
                }
            case 5:
                guard !folders.isEmpty, roll(3) == 0 else { continue }
                let it = folders[roll(folders.count)], those = folders.filter { $0.path == it.path || $0.path.hasPrefix(it.path + "/") }
                folders.removeAll { $0.path == it.path || $0.path.hasPrefix(it.path + "/") }
                if roll(2) == 0 { marks.forget(it.mark) } else { gone.formUnion(those.map(\.mark)) }
            default:
                guard !gone.isEmpty else { continue }
                let one = gone.sorted()[roll(gone.count)]
                marks.forget(one)
                gone = gone.filter { $0 != one && !$0.hasPrefix(one + "/") }
            }
            XCTAssertEqual(Set(folders.map(\.mark)).count, folders.count, "step \(step)")
            XCTAssertTrue(gone.isDisjoint(with: folders.map(\.mark)), "step \(step)")
            for one in folders {
                XCTAssertEqual(marks.path(of: one.mark), one.path, "step \(step)")
                XCTAssertEqual(marks.mark(of: one.path), one.mark, "step \(step)")
            }
            for one in gone {
                guard let path = marks.path(of: one) else { continue }
                XCTAssertFalse(folders.contains { $0.path == path }, "\(one) stands for \(path), step \(step)")
            }
        }
        XCTAssertGreaterThan(folders.count, 5)
    }

    func testWhatWasSentIsFoundInARenamedFolder() throws {
        let sent = FilesSent(shelf: try folder()), at = Date(timeIntervalSince1970: 1_790_000_000)
        sent.keep(.init(path: "Bills/untitled folder/may.pdf", size: 5, changed: at), for: "one")
        sent.keep(.init(path: "Bills/untitled folders/may.pdf", size: 5, changed: at), for: "two")
        sent.moved("Bills/untitled folder", to: "Bills/Water")
        XCTAssertEqual(sent.note(for: "one", size: 5, changed: at)?.path, "Bills/Water/may.pdf")
        XCTAssertEqual(sent.note(for: "two", size: 5, changed: at)?.path, "Bills/untitled folders/may.pdf")
    }

    /// What's asked while a folder gets another name is asked again, and one waits for the other.
    func testAskingWhileAFolderIsRenamed() async throws {
        let turns = Turns(), asked = Locked(0), order = Locked<[String]>([])
        async let found = turns.between {
            asked.value += 1
            if asked.value == 1 {
                try await Task.sleep(for: .milliseconds(200))
                throw APIError.notFound("")
            }
            return asked.value
        }
        try await Task.sleep(for: .milliseconds(50))
        async let first: Void = turns.alone {
            order.value.append("in")
            try await Task.sleep(for: .milliseconds(300))
            order.value.append("out")
        }
        try await Task.sleep(for: .milliseconds(20))
        async let second: Void = turns.alone { order.value.append("next") }
        let (number, _, _) = try await (found, first, second)
        XCTAssertGreaterThan(number, 1)
        XCTAssertEqual(order.value, ["in", "out", "next"])
        do {
            _ = try await turns.between { () async throws -> Int in throw APIError.notFound("") }
            XCTFail("Nothing happened meanwhile, so it's gone")
        } catch APIError.notFound {}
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
        seen.forget(["2024" + end])
        XCTAssertEqual(seen.folders(), ["2025" + end])
    }

    /// Earlier versions named a folder's file by the end of its path.
    func testWhatAnEarlierVersionWroteDown() throws {
        let shelf = try folder(), seen = FilesSeen(shelf: shelf)
        try Data("Documents\nf/1\nf/2".utf8).write(to: shelf.appendingPathComponent("RG9jdW1lbnRz"))
        XCTAssertEqual(seen.folders(), ["Documents"])
        XCTAssertEqual(seen.ids(in: "Documents"), ["f/1", "f/2"])
    }

    func testAFolderMadeInFilesIsLookedAt() throws {
        let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json")), seen = FilesSeen(shelf: try folder())
        seen.remember(["f/1"], in: "Bills", stamp: "abc")
        XCTAssertEqual(seen.stamp(of: "Bills"), "abc")
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1"])
        seen.start("Bills")
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1"], "It was known already")
        seen.start("Bills/New")
        XCTAssertNil(seen.stamp(of: "Bills/New"))
        seen.start("Bills/New/Inside")
        seen.start("Bills/Newer")
        XCTAssertEqual(Set(seen.folders()), ["Bills", "Bills/New", "Bills/New/Inside", "Bills/Newer"])
        // What's added to a folder leaves the rest of what's known of it as it is
        seen.remember(["f/1"], beyond: ["f/7"], in: "Bills", stamp: "abc")
        seen.add("f/8", in: "Bills")
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1", "f/7", "f/8"])
        XCTAssertEqual(seen.beyond(in: "Bills"), ["f/7"])
        XCTAssertEqual(seen.stamp(of: "Bills"), "abc")
        // Known by its first name, wherever it is by now
        marks.moved("Bills/New", to: "Bills/Old")
        seen.forget(["Bills/New"], marks)
        XCTAssertEqual(Set(seen.folders()), ["Bills", "Bills/Newer"])
    }

    func testWhatIOSAsksAbout() {
        let open = FoldersOpen(), now = Date.now
        XCTAssertNil(open.take(), "All of them")
        open.hasChanged("Bills", at: now)
        open.hasChanged("Books", at: now)
        XCTAssertEqual(open.take(at: now.addingTimeInterval(1)), ["Bills", "Books"])
        XCTAssertNil(open.take(at: now.addingTimeInterval(2)), "It has been told about those")
        open.hasChanged("Bills", at: now)
        XCTAssertNil(open.take(at: now.addingTimeInterval(60)), "Too long ago")
    }

    func testFilesStillBeingAddedAreLeftOut() throws {
        let sent = FilesSent(shelf: try folder()), now = Date.now
        sent.keep(.init(path: "Documents/a.pdf", size: 4, changed: nil, at: now), for: "new/1")
        sent.keep(.init(path: "Documents/b.pdf", size: 4, changed: nil, at: now), for: "new/2")
        XCTAssertEqual(sent.waiting(at: now), ["Documents/a.pdf", "Documents/b.pdf"])
        sent.told("new/1")
        XCTAssertEqual(sent.waiting(at: now), ["Documents/b.pdf"])
        XCTAssertNotNil(sent.note(for: "new/1", size: 4, changed: nil), "iOS may ask once more")
        XCTAssertEqual(sent.waiting(at: now.addingTimeInterval(900)), [], "iOS may have given it up")
        // Written down by an earlier version
        let old = try JSONDecoder().decode(FilesSent.Note.self, from: Data(#"{"path": "a", "size": 1, "at": 0}"#.utf8))
        XCTAssertNil(old.isTold)
    }

    // ------------------------------------------------------------ a look round

    private struct Thing: FilesEntry, Equatable {
        var key: String, place: String, looks: String
    }

    /// A NAS that others change too, with a list that's cut short after eight files.
    private struct Drive: Sendable {
        var folders: Set<String> = [""], files: [Int: (folder: String, name: String)] = [:]
        static let most = 8

        func thing(_ n: Int) -> Thing? { files[n].map { Thing(key: "f/\(n)", place: $0.folder, looks: $0.name) } }

        func find(_ key: String) -> Thing? {
            if key.hasPrefix("f/") { return thing(Int(key.dropFirst(2))!) }
            let folder = String(key.dropFirst(2))
            return folders.contains(folder) ? Thing(key: key, place: (folder as NSString).deletingLastPathComponent, looks: folder) : nil
        }

        func list(_ folder: String) -> (items: [Thing], isCut: Bool) {
            let within = folders.filter { !$0.isEmpty && ($0 as NSString).deletingLastPathComponent == folder }.sorted()
            let here = files.filter { $0.value.folder == folder }.sorted { ($0.value.name, $0.key) < ($1.value.name, $1.key) }
            return (within.map { Thing(key: "d/" + $0, place: folder, looks: $0) } + here.prefix(Self.most).compactMap { thing($0.key) }, here.count > Self.most)
        }

        mutating func remove(_ folder: String) {
            folders = folders.filter { $0 != folder && !$0.hasPrefix(folder + "/") }
            files = files.filter { $0.value.folder != folder && !$0.value.folder.hasPrefix(folder + "/") }
        }
    }

    private struct Dice: RandomNumberGenerator {
        var state: UInt64
        mutating func next() -> UInt64 {
            state &+= 0x9E37_79B9_7F4A_7C15
            var z = state
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return z ^ (z >> 31)
        }
    }

    /// Whatever happens on the NAS and in Files, in whatever order it's looked at, and though some answers never get
    /// to iOS: it ends up with what's on the NAS, and is never told that a file is gone which is still in a folder
    /// it knows, unless the one it was shown in is gone. It takes nothing away by itself, not even with a folder.
    func testFilesEndsUpWithWhatTheNASHas() async throws {
        for seed in [2, 5, 31] as [UInt64] {
            var dice = Dice(state: seed), number = 0
            let marks = FolderMarks(file: try folder().appendingPathComponent("marks.json")), seen = FilesSeen(shelf: try folder())
            let told = FilesTold(file: try folder().appendingPathComponent("told.json"))
            let drive = Locked(Drive()), trouble = Locked<String?>(nil), sudden = Locked<String?>(nil)
            var phone: [String: Thing] = [:], point = 0

            func tell(_ round: FilesRound<Thing>) {
                for one in round.changed { phone[one.key] = one }
                for key in round.gone {
                    if let n = Int(key.dropFirst(2)), key.hasPrefix("f/"), let there = drive.value.files[n], !round.gone.contains("d/" + (phone[key]?.place ?? "")) {
                        XCTAssertFalse(seen.folders(atMost: .max).contains(there.folder), "\(key) is in \(there.folder), seed \(seed)")
                    }
                    phone[key] = nil
                }
            }
            func look(at some: [String]? = nil) async throws {
                for turn in 0... {
                    let from = Data("\(point)".utf8), some = told.isAskedAgain(from: from, seen) ? nil : some
                    let round = try await FilesRound<Thing>.look(at: some ?? seen.folders(atMost: .max), isAll: some == nil, seen: seen, places: marks, most: 12, asks: 3) { mark in
                        if trouble.value == mark { throw APIError.server(status: 500, message: "") }
                        // On the web, one can go right after it was listed
                        defer { if sudden.value == mark, !mark.isEmpty { drive.value.remove(mark) } }
                        return drive.value.list(mark)
                    } find: { drive.value.find($0) }
                    round.writeDown(in: seen, marks, told, from: from)
                    if Int.random(in: 0..<8, using: &dice) == 0 { continue }          // it never gets there
                    point += 1
                    tell(round)
                    guard round.isMore else { return }
                    XCTAssertLessThan(turn, 200, "It never comes to an end")
                    if turn > 200 { return }
                }
            }
            func open(_ mark: String) {
                let now = drive.value.list(mark)
                for one in now.items { phone[one.key] = one }
                seen.opened(mark, now.items, isCut: now.isCut)
            }

            open("")
            for step in 0..<400 {
                let all = drive.value.folders.sorted(), known = seen.folders(atMost: .max).sorted()
                let file = drive.value.files.keys.sorted().randomElement(using: &dice), any = all.randomElement(using: &dice)!
                switch Int.random(in: 0..<20, using: &dice) {
                case 0...5:
                    number += 1
                    drive.value.files[number] = (any, "n\(Int.random(in: 0..<50, using: &dice))")
                case 6: if let file { drive.value.files[file] = nil }
                case 7: if let file { drive.value.files[file]!.name = "r\(step)" }
                case 8, 9: if let file { drive.value.files[file]!.folder = any }
                case 10, 11: if any.split(separator: "/").count < 3 { drive.value.folders.insert(any.isEmpty ? "d\(step % 7)" : "\(any)/d\(step % 7)") }
                case 12 where step % 3 == 0: if !any.isEmpty { drive.value.remove(any) }
                case 13, 14:
                    // Opened in Files, where it's shown in one that's open
                    if phone["d/" + any] != nil, seen.stamp(of: any) == nil { open(any) }
                case 15:
                    // Moved in Files, from one folder it knows to another
                    let to = known.randomElement(using: &dice)!
                    if let file, let there = phone["f/\(file)"], there.place == drive.value.files[file]!.folder, drive.value.folders.contains(to) {
                        drive.value.files[file]!.folder = to
                        phone[there.key]!.place = to
                        seen.add(there.key, in: to)
                        seen.touched(there.key)
                    }
                case 16:
                    // Made in Files
                    let above = known.randomElement(using: &dice)!, new = above.isEmpty ? "p\(step)" : "\(above)/p\(step)"
                    if drive.value.folders.contains(above), above.split(separator: "/").count < 3 {
                        drive.value.folders.insert(new)
                        phone["d/" + new] = Thing(key: "d/" + new, place: above, looks: new)
                        seen.add("d/" + new, in: above)
                        seen.start(new)
                    }
                case 17, 18: try await look(at: Array(known.shuffled(using: &dice).prefix(2)))
                default:
                    trouble.value = known.randomElement(using: &dice)
                    sudden.value = step % 3 == 0 ? known.randomElement(using: &dice) : nil
                    try await look()
                    (trouble.value, sudden.value) = (nil, nil)
                }
            }

            for _ in 0..<40 { try await look() }            // three files at a time are asked for
            let known = seen.folders(atMost: .max)
            XCTAssertGreaterThan(known.count, 5)
            for one in phone.values { XCTAssertTrue(drive.value.folders.contains(one.place), "\(one.key) is left of \(one.place), seed \(seed)") }
            for mark in known {
                XCTAssertTrue(drive.value.folders.contains(mark), "\(mark) isn't there any more, seed \(seed)")
                let there = drive.value.list(mark), here = phone.values.filter { $0.place == mark }
                for one in there.items { XCTAssertEqual(phone[one.key], one, "in \(mark), seed \(seed)") }
                if !there.isCut { XCTAssertEqual(Set(here.map(\.key)), Set(there.items.map(\.key)), "in \(mark), seed \(seed)") }
                for one in here where one.key.hasPrefix("f/") { XCTAssertEqual(drive.value.files[Int(one.key.dropFirst(2))!]?.folder, mark, "\(one.key), seed \(seed)") }
            }
            // Nothing has changed since: there's nothing to tell
            let quiet = try await FilesRound<Thing>.look(at: known.filter { !drive.value.list($0).isCut }, isAll: true, seen: seen, places: marks) { drive.value.list($0) } find: { drive.value.find($0) }
            XCTAssertEqual(quiet.changed, [])
            XCTAssertEqual(quiet.gone, [])
        }
    }

    func testOneFolderInTroubleDoesNotKeepBackTheOthers() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["f/1"], in: "a")
        seen.remember(["f/2"], in: "b")
        seen.remember(["f/3"], in: "c")
        let round = try await FilesRound<Thing>.look(at: ["a", "b", "c"], isAll: true, seen: seen, places: marks) { mark in
            if mark == "a" { throw APIError.server(status: 500, message: "") }
            if mark == "b" { throw APIError.notFound("") }          // another account's
            return ([Thing(key: "f/4", place: "c", looks: "")], false)
        } find: { $0 == "f/3" ? Thing(key: "f/3", place: "e", looks: "") : nil }
        XCTAssertEqual(round.changed.map(\.key), ["f/4", "f/3"])
        XCTAssertEqual(round.gone, ["d/b", "f/2"], "With a folder goes what was in it")
        round.writeDown(in: seen, marks)
        XCTAssertEqual(seen.ids(in: "a"), ["f/1"], "Nothing is known of it, so nothing is said")
        XCTAssertEqual(seen.ids(in: "c"), ["f/4"])
        XCTAssertEqual(seen.ids(in: "e"), ["f/3"])
        XCTAssertFalse(seen.folders().contains("b"))
        // The NAS itself, or who's asking, is something else
        for error in [APIError.unreachable(""), .notSignedIn] {
            do {
                _ = try await FilesRound<Thing>.look(at: ["a", "c"], isAll: true, seen: seen) { _ in throw error } find: { _ in nil }
                XCTFail("\(error)")
            } catch { XCTAssertNotNil(error as? APIError) }
        }
    }

    /// iOS adds several files at once, and a look round can be under way meanwhile.
    func testFilesAddedSideBySide() async throws {
        let seen = FilesSeen(shelf: try folder())
        await withTaskGroup(of: Void.self) { group in
            for n in 1...100 {
                group.addTask { seen.add("f/\(n)", in: "Bills") }
                group.addTask { n % 2 == 0 ? seen.remember([], in: "Bills", stamp: "abc", known: []) : seen.untold("Bills") }
            }
        }
        XCTAssertEqual(seen.ids(in: "Bills").count, 100)
    }

    /// The NAS lists a folder that's gone as an empty one. For as long as it stays open in Files, iOS isn't to be told so
    /// again every time it's looked at.
    func testAFolderThatIsGoneIsNoNewsForLong() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let one = Thing(key: "f/1", place: "Bills", looks: "")
        seen.opened("Bills", [one], isCut: false)
        XCTAssertFalse(seen.isNews([one], in: "Bills"))
        XCTAssertTrue(seen.isNews([Thing](), in: "Bills"))
        let round = try await FilesRound<Thing>.look(at: ["Bills"], isAll: false, seen: seen, places: marks) { _ in ([], false) } find: { _ in nil }
        XCTAssertEqual(round.gone, ["d/Bills", "f/1"])
        round.writeDown(in: seen, marks)
        XCTAssertFalse(seen.isNews([Thing](), in: "Bills"))
        XCTAssertTrue(seen.isNews([one], in: "Bills"), "It's back")
    }

    /// An empty folder that's deleted on the NAS lists just as it did before. That alone is no news, so it's
    /// asked for by itself: gone when the NAS doesn't have it, and nothing to tell when it does.
    func testAnEmptyFolderThatIsGone() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.opened("Bills/Empty", [Thing](), isCut: false)
        XCTAssertFalse(seen.isNews([Thing](), in: "Bills/Empty"))
        let there = try await FilesRound<Thing>.look(at: ["Bills/Empty"], isAll: false, seen: seen, places: marks) { _ in ([], false) } find: {
            Thing(key: $0, place: "Bills", looks: "")
        }
        XCTAssertEqual(there.gone, [])
        XCTAssertEqual(there.changed, [])
        let round = try await FilesRound<Thing>.look(at: ["Bills/Empty"], isAll: false, seen: seen, places: marks) { _ in ([], false) } find: { _ in nil }
        XCTAssertEqual(round.gone, ["d/Bills/Empty"])
        XCTAssertEqual(round.changed, [])
    }

    /// A file that's added in Files while its folder is being listed isn't on that list yet, and isn't gone either.
    func testAFileAddedWhileItsFolderIsListed() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["f/1"], in: "Bills")
        let one = Thing(key: "f/1", place: "Bills", looks: ""), two = Thing(key: "f/2", place: "Bills", looks: "")
        let round = try await FilesRound<Thing>.look(at: ["Bills"], isAll: true, seen: seen, places: marks) { _ in
            seen.add("f/2", in: "Bills")
            return ([one], false)
        } find: { $0 == "f/2" ? two : nil }
        XCTAssertEqual(round.gone, [])
        round.writeDown(in: seen, marks)
        XCTAssertEqual(seen.ids(in: "Bills"), ["f/1", "f/2"])
    }

    /// iOS keeps a folder that's gone until it has been told the same of all that was in it.
    func testWithAFolderGoesAllThatWasInIt() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["d/Old", "d/New"], in: "")
        seen.remember(["f/1", "f/2", "d/Old/a"], in: "Old")
        seen.remember(["f/3"], in: "Old/a")
        seen.add("f/4", in: "Old/b/c")                             // found there, and never opened in Files
        seen.remember(["f/2"], in: "New")                          // moved there in Files
        var drive = Drive(folders: ["", "New"], files: [2: ("New", "two")])
        let round = try await FilesRound<Thing>.look(at: [""], isAll: false, seen: seen, places: marks) { [drive] in drive.list($0) } find: { [drive] in drive.find($0) }
        XCTAssertEqual(round.gone, ["d/Old", "d/Old/a", "d/Old/b", "d/Old/b/c", "f/1", "f/3", "f/4"])
        round.writeDown(in: seen, marks)
        XCTAssertEqual(Set(seen.folders()), ["", "New"])

        // One that goes on the web just after it was listed, and one deep in it, and before the one it's in is
        seen.add("f/5", in: "New/a/b")
        let old = Drive(folders: ["", "New", "New/a", "New/a/b"], files: [2: ("New", "two"), 5: ("New/a/b", "five")])
        drive = Drive()
        let next = try await FilesRound<Thing>.look(at: ["New/a/b", "New", ""], isAll: true, seen: seen, places: marks) { [drive] in ($0.isEmpty ? drive : old).list($0) } find: { [drive] in drive.find($0) }
        XCTAssertEqual(next.changed, [])
        XCTAssertEqual(next.gone, ["d/New", "d/New/a", "d/New/a/b", "f/2", "f/5"])
    }

    /// On the web a folder was deleted, and in Files another one got its name. Only the first is gone.
    func testAFolderWithTheNameOfOneThatIsGone() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        seen.remember(["d/Bills", "d/Bills new"], in: "")
        seen.remember(["f/1"], in: "Bills")
        seen.remember(["f/2"], in: "Bills new")
        marks.moved("Bills new", to: "Bills")
        XCTAssertNil(marks.path(of: "Bills"), "What's done to it mustn't be done to the other")
        let new = Thing(key: "d/Bills new", place: "", looks: "Bills"), two = Thing(key: "f/2", place: "Bills new", looks: "")
        let round = try await FilesRound<Thing>.look(at: ["", "Bills", "Bills new"], isAll: true, seen: seen, places: marks) { mark in
            guard marks.path(of: mark) != nil else { throw APIError.notFound("") }
            return ([mark.isEmpty ? new : two], false)
        } find: { _ in nil }
        XCTAssertEqual(round.gone, ["d/Bills", "f/1"])
        round.writeDown(in: seen, marks)
        // iOS can ask for it to be deleted, or hear that it's gone, once more
        marks.forget("Bills")
        XCTAssertEqual(Set(seen.folders()), ["", "Bills new"])
        XCTAssertEqual(marks.path(of: "Bills new"), "Bills")
        XCTAssertEqual(marks.mark(of: "Bills"), "Bills new")
    }

    /// iOS may end the extension before it has the answer. It asks from the same point again then.
    func testAnAnswerThatGotLostIsGivenAgain() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let told = FilesTold(file: try folder().appendingPathComponent("told.json")), point = Data("1".utf8)
        seen.remember(["d/Bills", "d/Old"], in: "")
        seen.remember(["f/1", "f/2"], in: "Bills")
        seen.remember(["f/3"], in: "Old")
        let drive = Drive(folders: ["", "Bills"], files: [2: ("Bills", "two"), 4: ("Bills", "four")])
        func look() async throws -> FilesRound<Thing> {
            try await FilesRound.look(at: seen.folders(), isAll: true, seen: seen, places: marks) { drive.list($0) } find: { drive.find($0) }
        }
        XCTAssertFalse(told.isAskedAgain(from: point, seen))
        let first = try await look()
        XCTAssertEqual(first.gone, ["d/Old", "f/1", "f/3"])
        XCTAssertEqual(Set(first.changed.map(\.key)), ["d/Bills", "f/2", "f/4"])
        first.writeDown(in: seen, marks, told, from: point)

        XCTAssertTrue(told.isAskedAgain(from: point, seen))
        let again = try await look()
        XCTAssertEqual(again.gone, first.gone)
        XCTAssertEqual(Set(again.changed.map(\.key)), Set(first.changed.map(\.key)))
        again.writeDown(in: seen, marks, told, from: point)

        XCTAssertFalse(told.isAskedAgain(from: Data("2".utf8), seen), "It has got there")
        let quiet = try await look()
        XCTAssertEqual(quiet.changed, [])
        XCTAssertEqual(quiet.gone, [])
    }

    /// What's done in Files can be undone on the web before anybody looks. The folder is then as iOS was last told,
    /// and only iOS has it otherwise.
    func testWhatWasDoneInFilesAndUndoneOnTheWeb() async throws {
        let seen = FilesSeen(shelf: try folder()), marks = FolderMarks(file: try folder().appendingPathComponent("marks.json"))
        let drive = Drive(folders: ["", "Bills", "Bills/Old", "Books"], files: [1: ("Bills", "one"), 2: ("Books", "two")])
        for mark in ["", "Bills", "Books"] { seen.opened(mark, drive.list(mark).items, isCut: false) }
        func look() async throws -> Set<String> {
            let round = try await FilesRound<Thing>.look(at: seen.folders(), isAll: true, seen: seen, places: marks) { drive.list($0) } find: { drive.find($0) }
            round.writeDown(in: seen, marks)
            return Set(round.changed.map(\.key))
        }
        let before = try await look()
        XCTAssertEqual(before, [])
        seen.touched("d/Bills/Old")             // deleted, and put back from the Trash
        let folder = try await look()
        XCTAssertEqual(folder, ["d/Bills/Old", "f/1"])
        seen.add("f/1", in: "Books")            // moved there, and back again
        seen.touched("f/1")
        let file = try await look()
        XCTAssertEqual(file, ["d/Bills/Old", "f/1", "f/2"])
        let after = try await look()
        XCTAssertEqual(after, [])
        XCTAssertEqual(seen.ids(in: "Books"), ["f/2"])
    }

    func testAFolderIsListedAgainWhenAFileWasMovedMeanwhile() async throws {
        let turns = Turns(), asked = Locked(0)
        let found = try await turns.between {
            asked.value += 1
            if asked.value == 1 { await turns.passed() }
            return asked.value
        }
        XCTAssertEqual(found, 2)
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
