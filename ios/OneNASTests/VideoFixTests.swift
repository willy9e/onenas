import Network
import XCTest
@testable import OneNAS

/// A NAS that answers whatever it's asked with a file that was last changed long ago, and has in it
/// what it was last given to say.
private final class OldFile: Sendable {
    let words = Locked("")
    private let listener: NWListener

    init() async throws {
        listener = try NWListener(using: .tcp, on: .any)
        listener.newConnectionHandler = { [words] line in
            line.start(queue: .global())
            line.receive(minimumIncompleteLength: 1, maximumLength: 1 << 14) { _, _, _, _ in
                let text = words.value
                let head = ["HTTP/1.1 200 OK", "Content-Type: application/pdf", "Content-Length: \(text.utf8.count)",
                            "Last-Modified: Thu, 01 Jan 2026 00:00:00 GMT", "ETag: \"\(text)\"", "Connection: close"]
                line.send(content: Data((head.joined(separator: "\r\n") + "\r\n\r\n" + text).utf8), completion: .contentProcessed { _ in line.cancel() })
            }
        }
        await withCheckedContinuation { (ready: CheckedContinuation<Void, Never>) in
            listener.stateUpdateHandler = { if case .ready = $0 { ready.resume() } }
            listener.start(queue: .global())
        }
    }

    var address: URL { URL(string: "http://127.0.0.1:\(listener.port?.rawValue ?? 9)")! }
    func close() { listener.cancel() }
}

/// What the player gives to the iPhone as it is, and the files kept on this iPhone: whose they are,
/// and which of them is still the file. No server needed.
final class VideoFixTests: XCTestCase {
    private let saved = Date(timeIntervalSince1970: 1_790_000_000)
    private var base = FileManager.default.temporaryDirectory
    private var shelf: URL { base.appendingPathComponent("nas", isDirectory: true) }

    override func setUpWithError() throws {
        base = FileManager.default.temporaryDirectory.appendingPathComponent("VideoFixTests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws { try FileManager.default.removeItem(at: base) }

    private func file(_ id: Int, _ name: String = "Contract.pdf") -> Item {
        Item(id: id, path: "Papers/\(name)", name: name, ext: ".pdf", kind: "pdf", size: 3, mtime: saved)
    }

    /// Puts copies on the shelf, each in the folder that's written down for it.
    private func lay(_ copies: [Offline.Kept]) throws {
        for one in copies {
            let folder = shelf.appendingPathComponent(one.place, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try Data("old".utf8).write(to: folder.appendingPathComponent(one.name))
        }
    }

    private func write(_ copies: [Offline.Kept]) throws {
        try lay(copies)
        try JSONEncoder().encode(Offline.Shelf(files: copies)).write(to: shelf.appendingPathComponent("index.json"))
    }

    private func copy(of item: Item, for keeper: String?) -> Offline.Kept {
        Offline.Kept(item: item, name: item.name, size: item.size, mtime: item.mtime, fetched: saved, keeper: keeper, place: "copy \(item.id)")
    }

    @MainActor
    private func open() -> Offline {
        let offline = Offline(base: base)
        offline.use(shelf: "nas", oldName: "")
        return offline
    }

    /// The NAS doesn't say how long a file stays as it is. iOS then takes one that hasn't been changed
    /// for a while to be good for some time yet, and would give it from memory the next time.
    func testAFileThatHasJustChangedComesAsItIsNow() async throws {
        let nas = try await OldFile()
        defer { nas.close() }
        let client = OneNASClient(base: nas.address)
        for words in ["before", "after"] {
            nas.words.value = words
            let came = try await client.download(client.fileURL(1))
            defer { try? FileManager.default.removeItem(at: came) }
            XCTAssertEqual(try String(contentsOf: came, encoding: .utf8), words)
        }
    }

    private let anna = Me(name: "Anna", role: "editor", owner: false)
    private let ben = Me(name: "Ben", role: "viewer", owner: false)

    /// The list as earlier versions of the app wrote it: only the files, each copy in a folder with
    /// the file's number.
    @MainActor
    func testFilesKeptByAnEarlierVersionAreStillThere() throws {
        try lay([Offline.Kept(item: file(7), name: "Contract.pdf", place: "7")])
        try JSONEncoder().encode([file(7)]).write(to: shelf.appendingPathComponent("index.json"))
        let offline = open()
        XCTAssertEqual(offline.items, [file(7)])
        XCTAssertEqual(offline.file(for: file(7))?.lastPathComponent, "Contract.pdf")
        XCTAssertNil(offline.kept(7)?.note)

        // Whoever is signed in finds them, as before, until the NAS shows the file to one of them
        offline.belong(to: ben, by: "b")
        XCTAssertTrue(offline.has(7))
        offline.belong(to: anna, by: "a")
        offline.heard(file(7))
        offline.belong(to: ben, by: "b2")
        XCTAssertFalse(offline.has(7))
        XCTAssertEqual(open().items, [])
        offline.belong(to: anna, by: "a2")
        XCTAssertTrue(open().has(7))
    }

    @MainActor
    func testACopyIsOneAccounts() throws {
        try write([copy(of: file(1), for: "account Anna"), copy(of: file(2), for: "owner")])
        let offline = open()
        XCTAssertEqual(offline.items, [])
        offline.belong(to: anna, by: "a")
        XCTAssertEqual(offline.items.map(\.id), [1])
        XCTAssertNil(offline.file(for: file(2)))
        XCTAssertEqual(offline.bytes, 3)

        // Not Ben's to be told of, to lose or to remove
        offline.belong(to: nil, by: nil)
        offline.belong(to: ben, by: "b")
        XCTAssertEqual(offline.items, [])
        offline.missed(1)
        offline.remove(file(1))
        offline.belong(to: anna, by: "a2")
        XCTAssertNotNil(offline.file(for: file(1)))
        XCTAssertEqual(offline.kept(1)?.gone, false)

        // The same sign-in under another name: the owner has renamed the account
        offline.belong(to: Me(name: "Anne", role: "editor", owner: false), by: "a2")
        XCTAssertEqual(offline.items.map(\.id), [1])
        XCTAssertEqual(open().items.map(\.id), [1])
    }

    @MainActor
    func testAnOlderCopyIsNotTheFile() throws {
        try write([copy(of: file(1), for: nil)])
        let offline = open()
        var now = file(1)
        XCTAssertNotNil(offline.file(for: now))
        // A list that doesn't say when a file changed has nothing against the copy
        (now.size, now.mtime) = (nil, nil)
        XCTAssertNotNil(offline.file(for: now))

        now = file(1)
        now.mtime = saved.addingTimeInterval(60)
        XCTAssertNil(offline.file(for: now))
        XCTAssertNil(offline.kept(1)?.note)
        offline.heard(now)
        // The page that asks may not have heard yet
        XCTAssertNil(offline.file(for: file(1)))
        XCTAssertNotNil(offline.copy(of: 1))
        XCTAssertEqual(offline.kept(1)?.note?.hasPrefix("Changed on the NAS since this copy was fetched ("), true)
        XCTAssertEqual(open().kept(1)?.isOlder, true)
    }

    @MainActor
    func testACopyStaysWhenItsFileIsNoLongerFound() throws {
        try write([copy(of: file(1), for: nil)])
        let offline = open()
        offline.missed(1)
        XCTAssertEqual(offline.kept(1)?.note, "No longer found on the NAS")
        XCTAssertNotNil(offline.file(for: file(1)))
        XCTAssertEqual(open().kept(1)?.gone, true)
        offline.heard(file(1))
        XCTAssertNil(offline.kept(1)?.note)
        offline.remove(file(1))
        XCTAssertNil(offline.copy(of: 1))
        XCTAssertEqual(open().items, [])
    }

    @MainActor
    func testAFileThatWasPutBackIsFoundAgain() throws {
        try write([copy(of: file(1), for: nil)])
        let offline = open()
        offline.missed(1)
        // Another file under the same name: what may be the last copy of the lost one stays as it is
        var other = file(8)
        other.size = 4
        offline.back(other, for: 1)
        XCTAssertNil(offline.kept(8))
        XCTAssertEqual(offline.kept(1)?.gone, true)
        // The same file, which has a new number since it was put back
        offline.back(file(9), for: 1)
        XCTAssertNil(offline.kept(1))
        XCTAssertNil(offline.kept(9)?.note)
        XCTAssertEqual(try Data(contentsOf: XCTUnwrap(offline.file(for: file(9)))), Data("old".utf8))
        XCTAssertEqual(open().list.map(\.id), [9])
        XCTAssertNil(open().kept(9)?.note)
    }

    /// The NAS's database was made anew, and the number a copy goes by is another file's now. That
    /// file was once fetched in the copy's place.
    @MainActor
    func testANumberThatIsAnotherFilesNow() throws {
        try write([copy(of: file(1), for: nil), copy(of: file(2, "Lease.pdf"), for: nil)])
        let offline = open()
        var photo = file(1, "IMG_2231.jpg")
        (photo.path, photo.size) = ("Photos/IMG_2231.jpg", 900)
        offline.heard(photo)
        XCTAssertNil(offline.kept(1), "it isn't a copy of that")
        let apart = try XCTUnwrap(offline.list.first { $0.id < 0 })
        XCTAssertEqual(apart.item.name, file(1).name)
        XCTAssertTrue(apart.gone)
        XCTAssertNotNil(offline.copy(of: apart.id))
        XCTAssertEqual(open().list.map(\.id), [apart.id, 2])
        // Found where it was, under the number it has now
        offline.back(file(5), for: apart.id)
        XCTAssertNil(offline.kept(5)?.note)
        XCTAssertNotNil(offline.file(for: file(5)))
        XCTAssertEqual(open().list.map(\.id), [5, 2])
    }

    /// Moved to another folder and edited there: still the file.
    @MainActor
    func testAFileThatWasMovedAndEditedIsStillTheFile() throws {
        try write([copy(of: file(1), for: nil)])
        let offline = open()
        var now = file(1)
        (now.path, now.size) = ("Elsewhere/" + now.name, 44)
        offline.heard(now)
        XCTAssertEqual(offline.kept(1)?.isOlder, true)
        XCTAssertEqual(offline.kept(1)?.gone, false)
    }

    @MainActor
    func testTheRoomOthersFilesTakeCanBeHadBack() throws {
        try write([copy(of: file(1), for: "account Anna"), copy(of: file(2), for: "account Ben"), copy(of: file(3), for: nil)])
        let offline = open()
        XCTAssertEqual(offline.others.count, 0, "nobody is signed in yet")
        offline.belong(to: ben, by: "b")
        XCTAssertEqual(offline.others.map(\.id), [1])
        offline.removeOthers()
        XCTAssertEqual(offline.others.count, 0)
        XCTAssertEqual(offline.list.map(\.id), [2, 3])
        XCTAssertNotNil(offline.file(for: file(2)))
        offline.belong(to: nil, by: nil)
        offline.belong(to: anna, by: "a")
        XCTAssertFalse(offline.has(1))
    }

    @MainActor
    func testARenamedFileKeepsItsCopy() throws {
        try write([copy(of: file(1), for: nil)])
        let offline = open()
        offline.heard(file(1, "Lease.pdf"))
        let here = try XCTUnwrap(offline.file(for: file(1, "Lease.pdf")))
        XCTAssertEqual(here.lastPathComponent, "Lease.pdf")
        XCTAssertEqual(try Data(contentsOf: here), Data("old".utf8))
        XCTAssertEqual(open().file(for: file(1))?.lastPathComponent, "Lease.pdf")
    }

    func testWhatThisIPhonePlaysAsItIs() throws {
        func plays(_ codec: String, deep: String, ext: String = ".mp4") throws -> Bool {
            let info: PlayInfo = try OneNASClient.decoder.decode(PlayInfo.self, from: Data("""
            {"id": 1, "name": "clip\(ext)", "ext": "\(ext)", "kind": "video", "duration": 60.0,
             "video": {"codec": "\(codec)", "width": 1920, "height": 1080, "profile": "High 10"\(deep)},
             "audio": [{"id": 1, "codec": "aac", "channels": 2, "lang": "eng", "label": "eng", "first": true}],
             "subs": [], "copyable": false, "most": 1080, "chapters": []}
            """.utf8))
            return VideoScreen.playsAsItIs(info)
        }
        XCTAssertTrue(try plays("h264", deep: ", \"deep\": false"))
        XCTAssertTrue(try plays("h264", deep: ""))
        XCTAssertFalse(try plays("h264", deep: ", \"deep\": true"))
        XCTAssertTrue(try plays("hevc", deep: ", \"deep\": true"))
        XCTAssertFalse(try plays("h264", deep: ", \"deep\": false", ext: ".mkv"))
    }
}
