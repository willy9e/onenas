import XCTest
@testable import OneNAS

/// The volumes OneNAS indexes and the cloud drives it copies onto the NAS: what each call sends, what
/// the two pages say for each of the NAS's answers, and the wait for OneNAS to come back with another
/// choice of volumes. No server needed: the replies are made here.
@MainActor
final class VolumesTests: XCTestCase {
    /// What was sent to the NAS.
    private struct Sent: Sendable {
        /// "POST /api/cloud"
        var what: String
        /// The address as it went, with what's escaped in it.
        var address: String
        var body: Data
    }

    private struct Reply: Sendable {
        var body: String
        var status: Int

        init(_ body: String, status: Int = 200) { (self.body, self.status) = (body, status) }
    }

    /// What the NAS is to say and what it was asked, behind one lock: a page asks for two things at once.
    private final class Desk: @unchecked Sendable {
        private let lock = NSLock()
        private var script: [String: [Reply?]] = [:]
        private var sent: [Sent] = []

        func begin(_ script: [String: [Reply?]]) {
            lock.withLock { (self.script, sent) = (script, []) }
        }

        /// Notes what was asked, and gives the next answer to it; the last one stays. Nil when the
        /// NAS was told nothing about it.
        func take(_ asked: Sent) -> Reply?? {
            lock.withLock {
                sent.append(asked)
                guard var lines = script[asked.what], let first = lines.first else { return nil }
                if lines.count > 1 {
                    lines.removeFirst()
                    script[asked.what] = lines
                }
                return .some(first)
            }
        }

        var all: [Sent] { lock.withLock { sent } }
    }

    /// Answers each request as the desk says: one answer after another for each address, nil for a
    /// NAS that isn't there. An address it knows nothing of gets what FastAPI says to one nobody made.
    private final class Told: URLProtocol {
        static let desk = Desk()

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let asked = Sent(what: "\(request.httpMethod ?? "GET") \(url.path)", address: url.absoluteString, body: Self.body(of: request))
            switch Self.desk.take(asked) {
            case .some(.some(let reply)): answer(url, reply)
            case .some(.none): client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            case .none: answer(url, Reply(#"{"detail": "Not Found"}"#, status: 404))
            }
        }

        private func answer(_ url: URL, _ reply: Reply) {
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func body(of request: URLRequest) -> Data {
            guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return all
        }
    }

    private func nas(_ script: [String: [Reply?]] = [:]) -> OneNASClient {
        Told.desk.begin(script)
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://volumes.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func signedIn(_ script: [String: [Reply?]]) throws -> Session {
        let store = try XCTUnwrap(UserDefaults(suiteName: "volumes-tests"))
        store.removePersistentDomain(forName: "volumes-tests")
        return Session(signedInTo: nas(script), defaults: store)
    }

    /// What was asked for, in order: "GET /api/storage".
    private var asked: [String] { Told.desk.all.map(\.what) }

    /// What went along with the last request to an address, as the NAS reads it.
    private func sent(_ what: String) throws -> J {
        let body = try XCTUnwrap(Told.desk.all.last { $0.what == what }?.body, "\(what) wasn't asked for")
        return try JSONDecoder().decode(J.self, from: body)
    }

    private func until(_ what: String, _ isSo: () -> Bool) async {
        for _ in 0..<200 where !isSo() { try? await Task.sleep(for: .milliseconds(25)) }
        XCTAssertTrue(isSo(), what)
    }

    /// The NAS has refused, or isn't there: `check` looks at what it threw.
    private func refused(_ what: String, _ work: () async throws -> Void, _ check: (any Error) -> Void) async {
        do {
            try await work()
            XCTFail("\(what) went through")
        } catch {
            check(error)
        }
    }

    // ---------------------------------------------------------------- a NAS to read

    /// A NAS with its main folder on /volume1, a volume mounted inside that, a USB drive that's added,
    /// a volume that isn't, a boot partition, and an added drive that's unplugged.
    private static let storage = #"""
        {"checked": "2026-12-24T09:15:00+00:00", "available": true, "main": "/volume1/onenas",
         "volumes": [
           {"path": "/volume1", "fstype": "btrfs", "label": "", "total": 4000000000000, "free": 1000000000000, "disks": ["sda", "sdb"], "removable": false, "also": [], "system": "", "indexed": "main", "how": "The main folder is on this volume", "name": "volume1", "rel": ""},
           {"path": "/volume1/onenas/Media", "fstype": "ext4", "label": "media", "total": 2000000000000, "free": 500000000000, "disks": ["sdd"], "removable": false, "also": [], "system": "", "indexed": "inside", "how": "Inside the main folder", "name": "Media", "rel": "Media"},
           {"path": "/mnt/usb", "fstype": "exfat", "label": "T7", "total": 1000000000000, "free": 250000000000, "disks": ["sdc"], "removable": true, "also": ["/media/usb", "/run/usb", "/a", "/b"], "system": "", "indexed": "added", "how": "Indexed as the folder “USB”", "name": "USB", "rel": ""},
           {"path": "/mnt/films", "fstype": "ext4", "label": "", "total": 8000000000000, "free": 7900000000000, "disks": ["sde", "sdf"], "removable": false, "also": [], "system": "", "indexed": "no", "how": "Not indexed", "name": "films", "rel": ""},
           {"path": "/boot", "fstype": "vfat", "label": "", "total": 500000000, "free": 400000000, "disks": ["sda"], "removable": false, "also": [], "system": "A boot partition", "indexed": "no", "how": "Not indexed", "name": "boot", "rel": ""}
         ],
         "drives": [{"path": "/mnt/usb", "name": "USB"}, {"path": "/mnt/gone", "name": "Old"}],
         "pending": false, "offline": ["Old"], "exclude_folders": ["Backups/Old laptop"], "updater": true,
         "disks": [], "arrays": [], "pools": []}
        """#

    /// The same NAS with every added drive plugged in.
    private static let calm = storage.replacingOccurrences(of: #", {"path": "/mnt/gone", "name": "Old"}"#, with: "")
        .replacingOccurrences(of: #""offline": ["Old"]"#, with: #""offline": []"#)

    private func layout(_ json: String) throws -> Volumes.Layout { try OneNASClient.decode(Data(json.utf8)) }

    private let usb = Volumes.Choice(path: "/mnt/usb", name: "USB")
    private let films = Volumes.Choice(path: "/mnt/films", name: "Films")

    private static let connections = #"""
        {"cloud": [
           {"name": "Photos", "type": "drive", "folder": "Pictures/2026", "dest": "Cloud/Photos", "label": "Google Drive", "status": {"at": "2026-12-24T06:00:00.123456+00:00", "ok": true, "copied": 12, "seconds": 41}},
           {"name": "Work box", "type": "dropbox", "folder": "", "dest": "Cloud/Work box", "label": "Dropbox", "status": {"at": "2026-12-24T06:01:00+00:00", "ok": false, "copied": 0, "seconds": 3, "error": "couldn't list the drive"}},
           {"name": "One", "type": "onedrive", "folder": "", "dest": "Cloud/One", "label": "OneDrive", "status": null}
         ],
         "cloud_running": true, "has_rclone": true, "calendar_url": "http://nas/cal?key=secret", "transcripts": {"done": 1}}
        """#

    // ---------------------------------------------------------------- the calls: volumes

    func testTheVolumesAreAskedForAndRead() async throws {
        let client = nas(["GET /api/storage": [Reply(Self.storage)]])
        let s = try await client.volumesLayout()
        XCTAssertEqual(asked, ["GET /api/storage"])
        XCTAssertEqual(s.checked, "2026-12-24T09:15:00+00:00")
        XCTAssertTrue(s.available)
        XCTAssertEqual(s.main, "/volume1/onenas")
        XCTAssertEqual(s.volumes.map(\.path), ["/volume1", "/volume1/onenas/Media", "/mnt/usb", "/mnt/films", "/boot"])
        XCTAssertEqual(s.drives, [usb, Volumes.Choice(path: "/mnt/gone", name: "Old")])
        XCTAssertFalse(s.pending)
        XCTAssertEqual(s.offline, ["Old"])
        XCTAssertEqual(s.excludeFolders, ["Backups/Old laptop"])
        XCTAssertTrue(s.updater)

        let stick = s.volumes[2]
        XCTAssertEqual(stick.fstype, "exfat")
        XCTAssertEqual(stick.label, "T7")
        XCTAssertEqual(stick.total?.whole, 1_000_000_000_000)
        XCTAssertEqual(stick.free?.whole, 250_000_000_000)
        XCTAssertEqual(stick.disks, ["sdc"])
        XCTAssertEqual(stick.removable, true)
        XCTAssertEqual(stick.also, ["/media/usb", "/run/usb", "/a", "/b"])
        XCTAssertEqual(stick.indexed, "added")
        XCTAssertEqual(stick.how, "Indexed as the folder “USB”")
        XCTAssertEqual(stick.name, "USB")
        XCTAssertEqual(s.volumes[1].rel, "Media")
        XCTAssertEqual(s.volumes[4].system, "A boot partition")

        // The main folder's own volume and what's mounted inside it are indexed anyway
        XCTAssertEqual(s.volumes.map(\.canBeChosen), [false, false, true, true, true])
        XCTAssertEqual(s.volumes.map(\.isSystem), [false, false, false, false, true])
    }

    func testAnAnswerWithLittleInItIsStillRead() throws {
        let nothing = try layout("{}")
        XCTAssertFalse(nothing.available)
        XCTAssertTrue(nothing.volumes.isEmpty)
        XCTAssertTrue(nothing.drives.isEmpty)
        XCTAssertFalse(nothing.pending)
        XCTAssertEqual(nothing.main, "")
        XCTAssertNil(nothing.checked)
        XCTAssertTrue(nothing.updater, "A NAS that says nothing of its updater isn't one whose updater is missing")

        let bare = try layout(#"{"available": true, "volumes": [{"path": "/mnt/x"}]}"#)
        XCTAssertEqual(bare.volumes.map(\.path), ["/mnt/x"])
        XCTAssertFalse(bare.volumes[0].canBeChosen)
        XCTAssertFalse(bare.volumes[0].isSystem)
        XCTAssertNil(IndexedVolumesView.space(bare.volumes[0]))
        XCTAssertEqual(IndexedVolumesView.line(bare.volumes[0]), "")
        XCTAssertTrue(IndexedVolumesView.wanted(in: bare, ticks: ["/mnt/x": true], names: [:]).isEmpty)
    }

    func testTheWholeListGoesToTheNAS() async throws {
        let client = nas(["POST /api/storage/drives": [Reply(#"{"ok": true, "pending": true}"#)]])
        try await client.index(volumes: [usb, films])
        XCTAssertEqual(asked, ["POST /api/storage/drives"])
        XCTAssertEqual(try sent("POST /api/storage/drives"), ["drives": [["path": "/mnt/usb", "name": "USB"], ["path": "/mnt/films", "name": "Films"]]])
        // None at all is a list too: only the main folder
        try await client.index(volumes: [])
        XCTAssertEqual(try sent("POST /api/storage/drives"), ["drives": []])
    }

    func testWhatTheNASSaysToAVolumeItCantAdd() async throws {
        for words in ["/mnt/gone isn't a volume OneNAS can add", "“Photos” can't be used as a folder name: letters, numbers, spaces, dots and dashes",
                      "Two volumes are both called “USB”", "The main folder already has a folder called “Films”. Choose another name"] {
            let client = nas(["POST /api/storage/drives": [Reply(#"{"detail": "\#(words)"}"#, status: 400)]])
            await refused(words) { try await client.index(volumes: [usb]) } _: { error in
                XCTAssertEqual(error.localizedDescription, words)
                XCTAssertFalse(Volumes.isLacking(error))
                XCTAssertFalse(OneNASClient.mayHaveDone(error), "Nothing was changed, and nothing says it may have been")
            }
        }
        // Somebody who isn't the owner
        let client = nas(["POST /api/storage/drives": [Reply(#"{"detail": "Only the owner can change drives"}"#, status: 403)]])
        await refused("another account's") { try await client.index(volumes: [usb]) } _: { error in
            XCTAssertEqual(error as? APIError, .notAllowed("Only the owner can change drives"))
        }
    }

    func testTheFoldersAtTheTop() async throws {
        var client = nas(["GET /api/settings": [Reply(#"{"values": {"exclude_folders": []}, "top_folders": ["Documents", "Photos"], "version": "0.23.4"}"#)]])
        var folders = try await client.topFolders()
        XCTAssertEqual(folders, ["Documents", "Photos"])
        XCTAssertEqual(asked, ["GET /api/settings"])
        // A NAS that doesn't list them
        client = nas(["GET /api/settings": [Reply(#"{"values": {}}"#)]])
        folders = try await client.topFolders()
        XCTAssertEqual(folders, [])
    }

    func testAFolderIsLeftOutBesideTheOnesTheNASHasNow() async throws {
        let settings = Reply(#"{"values": {"exclude_folders": ["Backups/Old laptop", " ", "Scans "]}}"#)
        var client = nas(["GET /api/settings": [settings], "PUT /api/settings": [settings]])
        var went = try await client.leaveOut(folder: "Media")
        XCTAssertTrue(went)
        XCTAssertEqual(asked, ["GET /api/settings", "PUT /api/settings"])
        XCTAssertEqual(try sent("PUT /api/settings"), ["exclude_folders": ["Backups/Old laptop", "Scans ", "Media"]],
                       "The ones it had go back as it has them")

        // Left out already, on the web meanwhile: nothing to save
        client = nas(["GET /api/settings": [settings], "PUT /api/settings": [settings]])
        went = try await client.leaveOut(folder: "Backups/Old laptop")
        XCTAssertFalse(went)
        XCTAssertEqual(asked, ["GET /api/settings"])

        XCTAssertEqual(Volumes.leavingOut("Media", from: []), ["Media"])
        XCTAssertEqual(Volumes.leavingOut("Media", from: ["A", "", "  ", "Old "]), ["A", "Old ", "Media"])
        XCTAssertNil(Volumes.leavingOut("Media", from: ["A", "Media"]))
        XCTAssertEqual(Volumes.leavingOut("Media", from: ["A", "Media "]), ["A", "Media ", "Media"], "two folders")
    }

    /// An "é" that's one letter and one that's an e with its accent after it read alike, and are two
    /// folders to the NAS: with one of them on its list it goes on indexing the other. Taken for the
    /// same, the page said "Left out" of that one and offered no way to leave it out.
    func testAFolderWrittenAnotherWayIsntTakenForOneThatsLeftOut() async throws {
        let one = "Caf\u{E9}", two = "Cafe\u{301}"
        XCTAssertEqual(one, two, "To Swift they're one word")
        func letters(_ list: [String]?) -> [[Unicode.Scalar]]? { list?.map { Array($0.unicodeScalars) } }

        XCTAssertTrue(Volumes.isLeftOut(one, in: ["Backups", one]))
        XCTAssertFalse(Volumes.isLeftOut(two, in: ["Backups", one]))
        XCTAssertFalse(Volumes.isLeftOut(one, in: []))
        XCTAssertEqual(letters(Volumes.leavingOut(two, from: [one])), letters([one, two]))
        XCTAssertNil(Volumes.leavingOut(two, from: [one, two]))

        // It goes to the NAS as it's written, beside the other one
        let settings = Reply(#"{"values": {"exclude_folders": ["\#(one)"]}}"#)
        let client = nas(["GET /api/settings": [settings], "PUT /api/settings": [settings]])
        let went = try await client.leaveOut(folder: two)
        XCTAssertTrue(went)
        guard case .o(let saved) = try sent("PUT /api/settings") else { return XCTFail("Not a list of settings") }
        XCTAssertEqual(letters(saved["exclude_folders"]?.list), letters([one, two]))
    }

    // ---------------------------------------------------------------- the calls: cloud drives

    func testTheCloudDrivesAreAskedForAndRead() async throws {
        var client = nas(["GET /api/connections": [Reply(Self.connections)]])
        var standing = try await client.cloudDrives()
        XCTAssertEqual(asked, ["GET /api/connections"])
        XCTAssertEqual(standing.cloudRunning, true)
        XCTAssertEqual(standing.hasRclone, true)
        let drives = try XCTUnwrap(standing.cloud)
        XCTAssertEqual(drives.map(\.name), ["Photos", "Work box", "One"])
        XCTAssertEqual(drives.map(\.type), ["drive", "dropbox", "onedrive"])
        XCTAssertEqual(drives.map(\.label), ["Google Drive", "Dropbox", "OneDrive"])
        XCTAssertEqual(drives[0].folder, "Pictures/2026")
        XCTAssertEqual(drives[0].dest, "Cloud/Photos")
        XCTAssertEqual(drives[0].status, CloudDrives.Status(ok: true, at: "2026-12-24T06:00:00.123456+00:00", copied: 12))
        XCTAssertEqual(drives[1].status, CloudDrives.Status(ok: false, at: "2026-12-24T06:01:00+00:00", copied: 0, error: "couldn't list the drive"))
        XCTAssertNil(drives[2].status)

        // A OneNAS from before cloud drives has connections, and none of this among them
        client = nas(["GET /api/connections": [Reply(#"{"calendar_url": "http://nas/cal"}"#)]])
        standing = try await client.cloudDrives()
        XCTAssertNil(standing.cloud)
        XCTAssertNil(standing.hasRclone)

        // A copy's state with little in it
        let slim: CloudDrives.Status = try OneNASClient.decode(Data(#"{"error": "took longer than 6 hours"}"#.utf8))
        XCTAssertEqual(slim, CloudDrives.Status(ok: false, error: "took longer than 6 hours"))
        let fine: CloudDrives.Status = try OneNASClient.decode(Data("{}".utf8))
        XCTAssertEqual(fine, CloudDrives.Status(ok: true))
    }

    func testAddingACloudDriveSendsTheForm() async throws {
        var new = CloudDrives.New()
        XCTAssertEqual(new.type, "drive", "The web app's form starts on Google Drive")
        new.name = "  My Drive "
        new.type = "onedrive"
        new.folder = "Pictures"
        // Sent on through a note, its quotes came out curly
        new.token = "Paste this:\n{“access_token”:“abc”,“token_type”:“Bearer”}"
        XCTAssertEqual(new.called, "My Drive")

        let client = nas(["POST /api/cloud": [Reply(#"{"name": "My Drive", "type": "onedrive", "folder": "Pictures", "dest": "Cloud/My Drive", "label": "OneDrive", "status": null}"#)]])
        try await client.addCloudDrive(new)
        XCTAssertEqual(asked, ["POST /api/cloud"])
        XCTAssertEqual(try sent("POST /api/cloud"), ["name": "My Drive", "type": "onedrive", "folder": "Pictures", "dest": "",
                                                      "token": "Paste this:\n{\"access_token\":\"abc\",\"token_type\":\"Bearer\"}"])
    }

    func testWhatTheNASSaysToADriveItCantAdd() async throws {
        for words in ["Name: letters, numbers, spaces, - and _ (up to 31)", "That doesn't look like an rclone token (no access_token in it)",
                      "The NAS folder must be inside your OneNAS folder"] {
            let client = nas(["POST /api/cloud": [Reply(#"{"detail": "\#(words)"}"#, status: 400)]])
            await refused(words) { try await client.addCloudDrive(CloudDrives.New()) } _: { error in
                XCTAssertEqual(error.localizedDescription, words)
                XCTAssertFalse(OneNASClient.mayHaveDone(error))
            }
        }
    }

    func testRemovingTestingAndCopying() async throws {
        let client = nas(["DELETE /api/cloud/My Drive": [Reply(#"{"ok": true}"#)],
                          "POST /api/cloud/My Drive/test": [Reply(#"{"ok": true, "message": "Connected: 12 items in the top folder"}"#),
                                                            Reply(#"{"ok": false, "message": "No such cloud drive"}"#)],
                          "POST /api/cloud/sync": [Reply(#"{"ok": true}"#)]])
        var tested = try await client.testCloudDrive("My Drive")
        XCTAssertTrue(tested.ok)
        XCTAssertEqual(tested.message, "Connected: 12 items in the top folder")
        try await client.removeCloudDrive("My Drive")
        tested = try await client.testCloudDrive("My Drive")
        XCTAssertFalse(tested.ok)
        XCTAssertEqual(tested.message, "No such cloud drive")
        try await client.copyCloudDrivesNow()
        XCTAssertEqual(asked, ["POST /api/cloud/My Drive/test", "DELETE /api/cloud/My Drive", "POST /api/cloud/My Drive/test", "POST /api/cloud/sync"])
        // A name with a space in it stays one piece of the address
        XCTAssertEqual(Array(Told.desk.all.map(\.address).prefix(2)), ["http://volumes.test:8484/api/cloud/My%20Drive/test", "http://volumes.test:8484/api/cloud/My%20Drive"])
    }

    func testTheHoursBetweenCopiesAreSaved() async throws {
        let client = nas(["PUT /api/settings": [Reply(#"{"values": {"cloud_interval_hours": 12}}"#)]])
        try await client.copyCloudDrives(everyHours: 12)
        XCTAssertEqual(asked, ["PUT /api/settings"])
        XCTAssertEqual(try sent("PUT /api/settings"), ["cloud_interval_hours": 12])
    }

    // ---------------------------------------------------------------- an older NAS

    func testAnOlderNASIsSaidNotToHaveItYet() async throws {
        func lacks(_ what: String, _ work: () async throws -> Void) async {
            await refused(what, work) { XCTAssertEqual($0 as? APIError, .notFound(Volumes.notYet), what) }
        }
        // Every address answers as one nobody has made
        var client = nas()
        await lacks("the volumes") { _ = try await client.volumesLayout() }
        await lacks("choosing them") { try await client.index(volumes: []) }
        await lacks("leaving a folder out") { _ = try await client.leaveOut(folder: "Media") }
        await lacks("the cloud drives") { _ = try await client.cloudDrives() }
        await lacks("adding one") { try await client.addCloudDrive(CloudDrives.New()) }
        await lacks("removing one") { try await client.removeCloudDrive("Photos") }
        await lacks("testing one") { _ = try await client.testCloudDrive("Photos") }
        await lacks("copying now") { try await client.copyCloudDrivesNow() }
        await lacks("the hours") { try await client.copyCloudDrives(everyHours: 6) }

        // An address that's there, for something else
        client = nas(["DELETE /api/cloud/Photos": [Reply(#"{"detail": "Method Not Allowed"}"#, status: 405)]])
        await lacks("removing one") { try await client.removeCloudDrive("Photos") }
        // Settings it has, without this one among them
        client = nas(["PUT /api/settings": [Reply(#"{"detail": "unknown setting cloud_interval_hours"}"#, status: 400)]])
        await lacks("the hours") { try await client.copyCloudDrives(everyHours: 6) }

        // What's missing behind an address that's there keeps the NAS's words for it
        client = nas(["POST /api/cloud/Photos/test": [Reply(#"{"detail": "No such cloud drive"}"#, status: 404)],
                      "PUT /api/settings": [Reply(#"{"detail": "bad value for cloud_interval_hours"}"#, status: 400)]])
        await refused("a drive that's gone") { _ = try await client.testCloudDrive("Photos") } _: {
            XCTAssertEqual($0 as? APIError, .notFound("No such cloud drive"))
        }
        await refused("a number it won't take") { try await client.copyCloudDrives(everyHours: 6) } _: {
            XCTAssertEqual($0 as? APIError, .server(status: 400, message: "bad value for cloud_interval_hours"))
        }
    }

    /// A OneNAS can list its volumes and be from before it wrote them up for a bug report (that came
    /// with 0.23.1): the page is there, and "Copy details" said the NAS's bare "Not Found".
    func testTheDetailsForABugReportOnANASFromBeforeThem() async throws {
        var client = nas(["GET /api/storage/details": [Reply(#"{"text": "OneNAS 0.23.4, main folder /volume1/onenas"}"#)]])
        let text = try await client.volumesDetails()
        XCTAssertEqual(text, "OneNAS 0.23.4, main folder /volume1/onenas")
        XCTAssertEqual(asked, ["GET /api/storage/details"])

        client = nas(["GET /api/storage": [Reply(Self.storage)]])
        await refused("the details") { _ = try await client.volumesDetails() } _: {
            XCTAssertEqual($0 as? APIError, .notFound(Volumes.notYet))
        }
        // Another account's refusal keeps the NAS's words
        client = nas(["GET /api/storage/details": [Reply(#"{"detail": "Only the owner can change drives"}"#, status: 403)]])
        await refused("another account's") { _ = try await client.volumesDetails() } _: {
            XCTAssertEqual($0 as? APIError, .notAllowed("Only the owner can change drives"))
        }
    }

    func testWhatCountsAsNotHavingIt() {
        XCTAssertTrue(Volumes.isLacking(APIError.notFound("Not Found")))
        XCTAssertTrue(Volumes.isLacking(APIError.notFound(Volumes.notYet)))
        XCTAssertTrue(Volumes.isLacking(APIError.server(status: 405, message: "Method Not Allowed")))
        XCTAssertTrue(Volumes.isLacking(APIError.server(status: 400, message: "unknown setting cloud_interval_hours")))
        XCTAssertFalse(Volumes.isLacking(APIError.notFound("No such cloud drive")))
        XCTAssertFalse(Volumes.isLacking(APIError.server(status: 400, message: "bad value for cloud_interval_hours")))
        XCTAssertFalse(Volumes.isLacking(APIError.server(status: 500, message: "OneNAS had a problem (500).")))
        XCTAssertFalse(Volumes.isLacking(APIError.notAllowed("Your account can't do that. Ask the owner.")))
        XCTAssertFalse(Volumes.isLacking(APIError.unreachable("Your OneNAS isn't answering.")))
        XCTAssertFalse(Volumes.isLacking(APIError.notSignedIn))
        XCTAssertFalse(Volumes.isLacking(CancellationError()))
        XCTAssertEqual(Volumes.notYet, "Your OneNAS doesn't have this yet. It comes with an update.")
    }

    // ---------------------------------------------------------------- Drives and volumes: what the page reads

    func testThePageOfVolumesForEachAnswer() async throws {
        let folders = Reply(#"{"values": {}, "top_folders": ["Documents", "Photos"]}"#)
        var client = nas(["GET /api/storage": [Reply(Self.storage)], "GET /api/settings": [folders]])
        let whole = try layout(Self.storage)
        var answer = try await IndexedVolumesView.read(from: client)
        XCTAssertEqual(answer, .here(whole, folders: ["Documents", "Photos"]))
        XCTAssertEqual(Set(asked), ["GET /api/storage", "GET /api/settings"])

        // The folders are an extra: without them the volumes are still there
        client = nas(["GET /api/storage": [Reply(Self.storage)], "GET /api/settings": [Reply(#"{"detail": "It broke"}"#, status: 500)]])
        answer = try await IndexedVolumesView.read(from: client)
        XCTAssertEqual(answer, .here(whole, folders: []))

        // Another account: the NAS's words, and no page of errors
        client = nas(["GET /api/storage": [Reply(#"{"detail": "Your account can't do that. Ask the owner."}"#, status: 403)], "GET /api/settings": [folders]])
        answer = try await IndexedVolumesView.read(from: client)
        XCTAssertEqual(answer, .refused("Your account can't do that. Ask the owner."))
        XCTAssertEqual(IndexedVolumesView.ownersOnly, "Your account can't do that. Ask the owner.")

        // A OneNAS from before it listed its volumes
        client = nas(["GET /api/settings": [folders]])
        answer = try await IndexedVolumesView.read(from: client)
        XCTAssertEqual(answer, .missing)

        // No NAS at all is for the page to say and to try again
        client = nas(["GET /api/storage": [nil], "GET /api/settings": [nil]])
        await refused("a NAS that isn't there") { _ = try await IndexedVolumesView.read(from: client) } _: { error in
            guard case APIError.unreachable = error else { return XCTFail("\(error)") }
        }
    }

    // ---------------------------------------------------------------- Drives and volumes: what a row says

    func testWhatAVolumeSaysAboutItself() throws {
        let s = try layout(Self.storage)
        XCTAssertEqual(IndexedVolumesView.line(s.volumes[0]), "The main folder is on this volume · on sda, sdb · btrfs")
        XCTAssertEqual(IndexedVolumesView.line(s.volumes[1]), "Inside the main folder · on sdd · ext4")
        // No more than three of the other places it's mounted
        XCTAssertEqual(IndexedVolumesView.line(s.volumes[2]), "Indexed as the folder “USB” · also at /media/usb, /run/usb, /a · on sdc · exfat")
        XCTAssertEqual(IndexedVolumesView.line(s.volumes[4]), "System volume. A boot partition · Not indexed · on sda · vfat")

        let space = try XCTUnwrap(IndexedVolumesView.space(s.volumes[2]))
        XCTAssertEqual(space.used, Words.size(750_000_000_000))
        XCTAssertEqual(space.total, Words.size(1_000_000_000_000))
        XCTAssertEqual(space.share, 0.75, accuracy: 0.0001)
        // More free than there is room, as a NAS in a muddle may say: not less than nothing used
        XCTAssertEqual(IndexedVolumesView.space(Volumes.Volume(path: "/x", total: 100, free: 400))?.share, 0)
        XCTAssertNil(IndexedVolumesView.space(Volumes.Volume(path: "/x", total: 0, free: 0)))
        XCTAssertNil(IndexedVolumesView.space(Volumes.Volume(path: "/x", total: 100)))

        let spoken = IndexedVolumesView.spoken(s.volumes[2], away: true)
        XCTAssertTrue(spoken.hasPrefix("T7, USB, not connected, Indexed as the folder “USB”"), spoken)
        XCTAssertTrue(spoken.hasSuffix("\(space.used) of \(space.total)"), spoken)
        XCTAssertEqual(IndexedVolumesView.spoken(Volumes.Volume(path: "/x", how: "Not indexed"), away: false), "Not indexed")
    }

    func testTheWarningAboutSystemVolumes() {
        XCTAssertEqual(IndexedVolumesView.systemWarning(["/boot", "/efi"]),
                       "These hold the NAS's own system, not your files: /boot, /efi. Indexing one fills search with thousands of system files, and moving, renaming or deleting them from OneNAS can stop the NAS from starting. Leave them alone unless you know you need one.")
        let many = IndexedVolumesView.systemWarning((1...8).map { "/sys\($0)" })
        XCTAssertTrue(many.hasPrefix("These hold the NAS's own system, not your files: /sys1, /sys2, /sys3, /sys4, /sys5, /sys6…. Indexing one"), many)
    }

    func testWhatIsApplyingSays() {
        let start = "OneNAS restarts once to mount them. "
        XCTAssertEqual(IndexedVolumesView.applying(updater: true, looking: true), start + "This page looks again by itself.")
        XCTAssertEqual(IndexedVolumesView.applying(updater: false, looking: true), start + "This needs OneNAS's updater service, which isn't running: run install.sh on the NAS once.")
        XCTAssertEqual(IndexedVolumesView.applying(updater: false, looking: false), start + "This needs OneNAS's updater service, which isn't running: run install.sh on the NAS once.")
        // The wait ran out: the page no longer says it's looking
        XCTAssertFalse(IndexedVolumesView.applying(updater: true, looking: false).contains("looks again by itself"))
    }

    // ---------------------------------------------------------------- Drives and volumes: what's ticked, and what's sent

    func testWhatIsTickedIsWhatIsSent() throws {
        let s = try layout(Self.storage)
        // Untouched, it's what the NAS has, as far as it can see it
        XCTAssertEqual(IndexedVolumesView.wanted(in: s, ticks: [:], names: [:]), [usb])
        XCTAssertFalse(IndexedVolumesView.isChanged([usb], from: s), "The drive that's unplugged isn't a change somebody made")
        XCTAssertEqual(IndexedVolumesView.unplugged(s), [Volumes.Choice(path: "/mnt/gone", name: "Old")])
        XCTAssertEqual(IndexedVolumesView.connected(s), [usb])

        // One more, under the name the NAS suggests, or the one typed
        XCTAssertEqual(IndexedVolumesView.wanted(in: s, ticks: ["/mnt/films": true], names: [:]), [usb, Volumes.Choice(path: "/mnt/films", name: "films")])
        let both = IndexedVolumesView.wanted(in: s, ticks: ["/mnt/films": true], names: ["/mnt/films": "  Films "])
        XCTAssertEqual(both, [usb, films])
        XCTAssertTrue(IndexedVolumesView.isChanged(both, from: s))

        // Unticked, renamed
        XCTAssertEqual(IndexedVolumesView.wanted(in: s, ticks: ["/mnt/usb": false], names: [:]), [])
        XCTAssertTrue(IndexedVolumesView.isChanged([], from: s))
        let renamed = IndexedVolumesView.wanted(in: s, ticks: [:], names: ["/mnt/usb": "Stick"])
        XCTAssertEqual(renamed, [Volumes.Choice(path: "/mnt/usb", name: "Stick")])
        XCTAssertTrue(IndexedVolumesView.isChanged(renamed, from: s))

        // A tick for what can't be chosen, or isn't in the list any more, sends nothing
        XCTAssertEqual(IndexedVolumesView.wanted(in: s, ticks: ["/volume1": true, "/volume1/onenas/Media": true, "/mnt/nowhere": true], names: [:]), [usb])

        XCTAssertTrue(IndexedVolumesView.isTicked(s.volumes[2], [:]))
        XCTAssertFalse(IndexedVolumesView.isTicked(s.volumes[3], [:]))
        XCTAssertFalse(IndexedVolumesView.isTicked(s.volumes[2], ["/mnt/usb": false]))
    }

    func testWhatCantBeSentAtAll() throws {
        let s = try layout(Self.storage)
        let nameless = IndexedVolumesView.wanted(in: s, ticks: ["/mnt/films": true], names: ["/mnt/films": "   "])
        XCTAssertEqual(IndexedVolumesView.refusal(of: nameless), "Give /mnt/films a folder name")
        XCTAssertNil(IndexedVolumesView.refusal(of: [usb, films]))
        XCTAssertNil(IndexedVolumesView.refusal(of: []))
        let many = (1...17).map { Volumes.Choice(path: "/mnt/\($0)", name: "V\($0)") }
        XCTAssertEqual(IndexedVolumesView.refusal(of: many), "OneNAS indexes up to 16 volumes besides the main folder. Untick 1 volume.")
        XCTAssertNil(IndexedVolumesView.refusal(of: Array(many.prefix(16))))
    }

    func testAddingVolumesThatHoldFilesAsksNothing() throws {
        let s = try layout(Self.calm)
        let change = IndexedVolumesView.change(to: [usb, films], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb, films], added: ["/mnt/films"]))
        XCTAssertNil(IndexedVolumesView.question(for: change))
        XCTAssertNil(IndexedVolumesView.question(for: IndexedVolumesView.change(to: [usb], from: s)), "The same list again")
    }

    func testASystemVolumeIsAskedAboutInTheWebsWords() throws {
        let s = try layout(Self.calm)
        let boot = Volumes.Choice(path: "/boot", name: "boot")
        var change = IndexedVolumesView.change(to: [usb, boot], from: s)
        XCTAssertEqual(change.risky, ["/boot"])
        XCTAssertEqual(IndexedVolumesView.question(for: change), IndexedVolumesView.Question(
            title: "/boot looks like a system volume",
            detail: "Indexing system files can't help you find anything, and changing them from OneNAS can stop the NAS from starting. Index anyway?",
            yes: "Index anyway", forgets: false))

        // Two of them
        let two = try layout(Self.calm.replacingOccurrences(of: #""system": "", "indexed": "no", "how": "Not indexed", "name": "films""#,
                                                            with: #""system": "Where the NAS keeps its own system", "indexed": "no", "how": "Not indexed", "name": "films""#))
        XCTAssertTrue(two.volumes[3].isSystem)
        change = IndexedVolumesView.change(to: [usb, films, boot], from: two)
        XCTAssertEqual(IndexedVolumesView.question(for: change)?.title, "/mnt/films, /boot look like system volumes")
    }

    func testWhatMakesOneNASForgetFilesIsAskedAbout() throws {
        let s = try layout(Self.calm)
        let forgets = "OneNAS forgets the files on it at once: they leave search and Browse, with their tags and what else OneNAS knows about them. Nothing on the drive itself changes."
        XCTAssertEqual(IndexedVolumesView.forgetting(1), forgets)
        XCTAssertEqual(IndexedVolumesView.forgetting(2), "OneNAS forgets the files on them at once: they leave search and Browse, with their tags and what else OneNAS knows about them. Nothing on the drives themselves changes.")

        // Unticked
        var change = IndexedVolumesView.change(to: [], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [], removed: ["USB"]))
        XCTAssertEqual(IndexedVolumesView.question(for: change), IndexedVolumesView.Question(title: "Stop indexing USB?", detail: forgets, yes: "Stop indexing", forgets: true))

        // Unticked, and another one ticked
        change = IndexedVolumesView.change(to: [films], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [films], added: ["/mnt/films"], removed: ["USB"]))
        XCTAssertEqual(IndexedVolumesView.question(for: change), IndexedVolumesView.Question(title: "Stop indexing USB?", detail: forgets, yes: "Index only the ticked volumes", forgets: true))

        // Another name for the same volume is another folder to the NAS
        let stick = Volumes.Choice(path: "/mnt/usb", name: "Stick")
        change = IndexedVolumesView.change(to: [stick], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [stick], renamed: [IndexedVolumesView.Renamed(from: "USB", to: "Stick")]))
        XCTAssertEqual(IndexedVolumesView.question(for: change), IndexedVolumesView.Question(
            title: "Rename USB to Stick?",
            detail: "The files on USB are read in again as Stick, and their tags and what else OneNAS knew about them under the old name are lost.",
            yes: "Rename", forgets: true))

        // With a system volume on top, the web app's warning is among what's said
        let boot = Volumes.Choice(path: "/boot", name: "boot")
        let question = try XCTUnwrap(IndexedVolumesView.question(for: IndexedVolumesView.change(to: [boot], from: s)))
        XCTAssertEqual(question.title, "Stop indexing USB?")
        XCTAssertEqual(question.detail, forgets + "\n\n/boot looks like a system volume. Indexing system files can't help you find anything, and changing them from OneNAS can stop the NAS from starting.")
        XCTAssertEqual(question.yes, "Index only the ticked volumes")
    }

    /// The main folder was moved (NAS_ROOT), and a volume added before that is inside it now. It isn't
    /// unplugged, and sent along with a change the NAS would refuse the whole list for it.
    func testAVolumeInsideTheMainFolderSinceItMovedIsntTakenForUnplugged() throws {
        let media = Volumes.Choice(path: "/volume1/onenas/Media", name: "Shows"), old = Volumes.Choice(path: "/mnt/gone", name: "Old")
        var s = try layout(Self.storage)
        s.drives.insert(media, at: 0)
        XCTAssertEqual(IndexedVolumesView.unplugged(s), [old])
        XCTAssertEqual(IndexedVolumesView.stuck(s), [media])
        XCTAssertEqual(IndexedVolumesView.connected(s), [usb])
        XCTAssertFalse(IndexedVolumesView.isChanged([usb], from: s), "That's not a change somebody made either")
        XCTAssertEqual(IndexedVolumesView.staying(beside: [usb, films], from: s), [old])
        // Whatever else is changed, it goes off the list, and that's asked about
        let change = IndexedVolumesView.change(to: [usb, films], staying: [old], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb, films], staying: [old], added: ["/mnt/films"], removed: ["Shows"]))
        XCTAssertEqual(IndexedVolumesView.question(for: change)?.title, "Stop indexing Shows?")
        XCTAssertEqual(IndexedVolumesView.about(stuck: [media]),
                       "Shows is on the list since before the main folder was moved, and can't be indexed as a folder of its own any more.")
        // The one that's unplugged is taken off by itself, and this one goes with it: both are named
        XCTAssertEqual(IndexedVolumesView.leaving(with: [old], from: s), ["Old", "Shows"])
        XCTAssertEqual(IndexedVolumesView.leaving(with: [old], from: try layout(Self.storage)), ["Old"])
    }

    /// Another stick is where the one that was added was. A newer NAS leaves it alone until it hears that it's the new one.
    func testTheNewDiskInAnOldOnesPlace() async throws {
        var s = try layout(Self.storage)
        XCTAssertNil(s.volumes[2].other, "An older NAS takes any disk there for the same one, and says nothing")
        let row = #"{"path": "/mnt/usb", "fstype": "exfat", "indexed": "added", "how": "another disk is in its place now", "name": "USB", "rel": "", "other": true}"#
        s.volumes[2] = try OneNASClient.decode(Data(row.utf8))
        XCTAssertEqual(s.volumes[2].other, true)
        XCTAssertEqual(IndexedVolumesView.unplugged(s), [Volumes.Choice(path: "/mnt/gone", name: "Old")])

        // The list as it is, the one that's unplugged too, whatever else was ticked meanwhile
        let change = IndexedVolumesView.goingOn(withTheDiskAt: "/mnt/usb", in: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb], staying: [Volumes.Choice(path: "/mnt/gone", name: "Old")], newDisk: "/mnt/usb"))
        let client = nas(["POST /api/storage/drives": [Reply(#"{"ok": true}"#)]])
        let took = try await client.index(volumes: change.want, keeping: change.staying, newDisk: change.newDisk)
        XCTAssertTrue(took)
        struct Asked: Decodable, Equatable { struct Drive: Decodable, Equatable { var path: String; var name: String; var other: Bool? }; var drives: [Drive] }
        let sent = try XCTUnwrap(Told.desk.all.last { $0.what == "POST /api/storage/drives" })
        XCTAssertEqual(try OneNASClient.decode(sent.body) as Asked, Asked(drives: [.init(path: "/mnt/usb", name: "USB", other: true), .init(path: "/mnt/gone", name: "Old")]))
    }

    func testADriveThatsUnpluggedStaysOnTheList() throws {
        let s = try layout(Self.storage), old = Volumes.Choice(path: "/mnt/gone", name: "Old")
        // One more volume is ticked: the drive that isn't there goes along, and nothing is forgotten, so nothing is asked
        XCTAssertEqual(IndexedVolumesView.staying(beside: [usb, films], from: s), [old])
        var change = IndexedVolumesView.change(to: [usb, films], staying: [old], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb, films], staying: [old], added: ["/mnt/films"]))
        XCTAssertNil(IndexedVolumesView.question(for: change))

        // The other one is unticked: only that one is asked about
        change = IndexedVolumesView.change(to: [], staying: IndexedVolumesView.staying(beside: [], from: s), from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [], staying: [old], removed: ["USB"]))
        XCTAssertEqual(IndexedVolumesView.question(for: change)?.title, "Stop indexing USB?")
        XCTAssertEqual(IndexedVolumesView.question(for: change)?.detail, IndexedVolumesView.forgetting(1))

        // It counts among the sixteen
        let many = (1...16).map { Volumes.Choice(path: "/mnt/\($0)", name: "V\($0)") }
        XCTAssertEqual(IndexedVolumesView.refusal(of: many + IndexedVolumesView.staying(beside: many, from: s)),
                       "OneNAS indexes up to 16 volumes besides the main folder. Untick 1 volume.")

        // Plugged in again somewhere else and ticked under its old name: two of that name can't go
        XCTAssertEqual(IndexedVolumesView.staying(beside: [Volumes.Choice(path: "/mnt/films", name: "Old")], from: s), [])
        XCTAssertEqual(IndexedVolumesView.staying(beside: [usb], from: try layout(Self.calm)), [], "Nothing is away")
    }

    func testAnOlderNASDoesntTakeADriveThatsUnplugged() async throws {
        let old = Volumes.Choice(path: "/mnt/gone", name: "Old")
        var client = nas(["POST /api/storage/drives": [Reply(#"{"ok": true, "pending": true}"#)]])
        var took = try await client.index(volumes: [usb], keeping: [old])
        XCTAssertTrue(took)
        XCTAssertEqual(try sent("POST /api/storage/drives"), ["drives": [["path": "/mnt/usb", "name": "USB"], ["path": "/mnt/gone", "name": "Old"]]])

        client = nas(["POST /api/storage/drives": [Reply(#"{"detail": "/mnt/gone isn't a volume OneNAS can add"}"#, status: 400)]])
        took = try await client.index(volumes: [usb], keeping: [old])
        XCTAssertFalse(took)

        // Refused for another volume, or for another reason: that's for the person to read
        for words in ["/mnt/usb isn't a volume OneNAS can add", "Two volumes are both called “USB”"] {
            let other = nas(["POST /api/storage/drives": [Reply(#"{"detail": "\#(words)"}"#, status: 400)]])
            await refused(words) { _ = try await other.index(volumes: [usb], keeping: [old]) } _: { XCTAssertEqual($0.localizedDescription, words) }
        }
        let plain = nas(["POST /api/storage/drives": [Reply(#"{"detail": "/mnt/gone isn't a volume OneNAS can add"}"#, status: 400)]])
        await refused("with none away") { _ = try await plain.index(volumes: [old], keeping: []) } _: { _ in }
    }

    func testWithAnOlderNASItGoesWithAnyChangeAndThatIsSaid() throws {
        let s = try layout(Self.storage)
        // Only one more volume is ticked: such a NAS takes the new list whole, without the one it can't see
        var change = IndexedVolumesView.change(to: [usb, films], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb, films], added: ["/mnt/films"], unplugged: ["Old"]))
        var question = try XCTUnwrap(IndexedVolumesView.question(for: change))
        XCTAssertEqual(question.title, "Stop indexing Old?")
        XCTAssertEqual(question.detail, "Old isn't connected right now, and this version of OneNAS only takes a list of volumes it can see: with this change it goes off the list too. To keep it, connect it and look again first, or update OneNAS.\n\n" + IndexedVolumesView.forgetting(1))
        XCTAssertEqual(question.yes, "Index only the ticked volumes")
        XCTAssertTrue(question.forgets)

        // Unticking the other one as well
        change = IndexedVolumesView.change(to: [], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [], removed: ["USB"], unplugged: ["Old"]))
        question = try XCTUnwrap(IndexedVolumesView.question(for: change))
        XCTAssertEqual(question.title, "Stop indexing USB and Old?")
        XCTAssertTrue(question.detail.hasSuffix(IndexedVolumesView.forgetting(2)), question.detail)
        XCTAssertEqual(question.yes, "Stop indexing")

        // The button on the notice sends what the NAS has, without what it can't see
        change = IndexedVolumesView.change(to: IndexedVolumesView.connected(s), from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb], unplugged: ["Old"]))

    }

    func testAFolderThatGoesOnWithAnotherVolumeIsAskedAbout() throws {
        // Plugged in again somewhere else and ticked under its old name: the NAS goes by the names and
        // forgets nothing at once. But another drive can have the same name on it, and only a person can tell
        let s = try layout(Self.storage), back = Volumes.Choice(path: "/mnt/films", name: "Old")
        XCTAssertEqual(IndexedVolumesView.staying(beside: [usb, back], from: s), [])
        var change = IndexedVolumesView.change(to: [usb, back], from: s)
        XCTAssertEqual(change, IndexedVolumesView.Change(want: [usb, back], added: ["/mnt/films"],
                                                         moved: [IndexedVolumesView.Moved(name: "Old", from: "/mnt/gone", to: "/mnt/films")]))
        let same = "Is /mnt/films the drive that was at /mnt/gone? Then it goes on as Old, and its files keep their tags.\n\n"
            + "If it's another one, cancel and give its folder another name: OneNAS would forget the files it knows as Old, with their tags."
        XCTAssertEqual(IndexedVolumesView.question(for: change), IndexedVolumesView.Question(
            title: "Go on with Old on another volume?", detail: same, yes: "It's the same drive", forgets: false))

        // The other one is unticked as well
        change = IndexedVolumesView.change(to: [back], from: s)
        XCTAssertEqual(change.removed, ["USB"])
        let question = try XCTUnwrap(IndexedVolumesView.question(for: change))
        XCTAssertEqual(question.title, "Stop indexing USB?")
        XCTAssertEqual(question.detail, IndexedVolumesView.forgetting(1) + "\n\n" + same)
        XCTAssertTrue(question.forgets)

        // Two volumes that change names with each other: both folders are on the list as before, with the other one's files
        let two = try layout(Self.calm.replacingOccurrences(of: #""drives": [{"path": "/mnt/usb", "name": "USB"}]"#,
                                                            with: #""drives": [{"path": "/mnt/usb", "name": "USB"}, {"path": "/mnt/films", "name": "Films"}]"#))
        XCTAssertEqual(two.drives.count, 2)
        change = IndexedVolumesView.change(to: [Volumes.Choice(path: "/mnt/usb", name: "Films"), Volumes.Choice(path: "/mnt/films", name: "USB")], from: two)
        XCTAssertEqual(change.renamed, [IndexedVolumesView.Renamed(from: "USB", to: "Films"), IndexedVolumesView.Renamed(from: "Films", to: "USB")])
        XCTAssertEqual(IndexedVolumesView.question(for: change)?.title, "Rename 2 folders?")
    }

    func testAListThatWasChangedSomewhereElseIsNoticed() async throws {
        let client = nas(["GET /api/storage": [Reply(Self.storage)]]), old = Volumes.Choice(path: "/mnt/gone", name: "Old")
        var same = try await client.lists([old, usb], or: [usb, films])
        XCTAssertTrue(same, "In whatever order")
        // Somebody else has chosen the same meanwhile
        same = try await client.lists([usb], or: [usb, old])
        XCTAssertTrue(same)
        // One was added there, or taken off, or has another name now
        for shown in [[usb], [usb, old, films], [usb, Volumes.Choice(path: "/mnt/gone", name: "Older")]] {
            same = try await client.lists(shown, or: [films])
            XCTAssertFalse(same)
        }
        XCTAssertEqual(Set(asked), ["GET /api/storage"], "Only looked at")
    }

    func testNamesInALine() {
        XCTAssertEqual(IndexedVolumesView.listed([]), "")
        XCTAssertEqual(IndexedVolumesView.listed(["Media"]), "Media")
        XCTAssertEqual(IndexedVolumesView.listed(["Media", "Films"]), "Media and Films")
        XCTAssertEqual(IndexedVolumesView.listed(["Media", "Films", "T7"]), "Media, Films and T7")
    }

    // ---------------------------------------------------------------- Drives and volumes: the wait for OneNAS to restart

    func testTheWaitEndsWithAScanOnceTheVolumesAreMounted() async throws {
        let pending = Reply(#"{"available": true, "pending": true}"#), ready = Reply(#"{"available": true, "pending": false}"#)
        // OneNAS restarts in the middle of it, and says nothing for a while
        let session = try signedIn(["GET /api/storage": [pending, nil, pending, ready], "POST /api/scan": [Reply(#"{"ok": true}"#)]])
        let wait = VolumesWait(pace: 0.002, looks: 20)
        XCTAssertFalse(wait.isOn(for: session.client))
        wait.start(in: session)
        XCTAssertTrue(wait.isOn(for: session.client))
        XCTAssertNil(wait.end(for: session.client))
        await until("it has ended") { wait.end(for: session.client) != nil }

        XCTAssertEqual(wait.end(for: session.client), .ready)
        XCTAssertFalse(wait.isOn(for: session.client))
        XCTAssertFalse(wait.gaveUp(for: session.client))
        XCTAssertEqual(asked, ["GET /api/storage", "GET /api/storage", "GET /api/storage", "GET /api/storage", "POST /api/scan"])
        XCTAssertEqual(wait.news, 4, "Each answer is news for the page, and so is the end; a look that got no answer isn't")

        // It's another NAS's to nobody, and old news after a while
        let other = OneNASClient(base: URL(string: "http://other.test:8484")!)
        XCTAssertNil(wait.end(for: other))
        XCTAssertNil(wait.end(for: nil))
        XCTAssertNil(wait.end(for: session.client, now: Date().addingTimeInterval(601)))
        // Said once
        wait.wasHeard()
        XCTAssertNil(wait.end(for: session.client))

        XCTAssertEqual(VolumesWait.End.ready.words, "Drives are ready. They'll be scanned now.")
        XCTAssertEqual(VolumesWait.End.stillWaiting.words, "Still waiting for the drives. Check again in a minute.")
    }

    func testAWaitThatComesToNothingSaysSoAndIsntBegunAgain() async throws {
        let session = try signedIn(["GET /api/storage": [Reply(#"{"available": true, "pending": true}"#)]])
        let wait = VolumesWait(pace: 0.002, looks: 3)
        // The page has read a list with a choice still being applied, whoever made it: that's waited for
        wait.follow(pending: true, in: session)
        XCTAssertTrue(wait.isOn(for: session.client))
        await until("it has given up") { wait.end(for: session.client) != nil }

        XCTAssertEqual(wait.end(for: session.client), .stillWaiting)
        XCTAssertTrue(wait.gaveUp(for: session.client))
        XCTAssertFalse(wait.isOn(for: session.client))
        XCTAssertEqual(asked, ["GET /api/storage", "GET /api/storage", "GET /api/storage"], "Three looks, and no scan of volumes that aren't there")

        // The page reads the list again and it's as before: that isn't waited for all over again
        wait.follow(pending: true, in: session)
        XCTAssertFalse(wait.isOn(for: session.client))
        // Once the NAS is through with it, the next choice is waited for like the first
        wait.follow(pending: false, in: session)
        XCTAssertFalse(wait.gaveUp(for: session.client))
        wait.follow(pending: true, in: session)
        XCTAssertTrue(wait.isOn(for: session.client))
        // A list with nothing to apply starts nothing, and stops nothing either
        wait.follow(pending: false, in: session)
        XCTAssertTrue(wait.isOn(for: session.client))

        wait.stop()
        XCTAssertFalse(wait.isOn(for: session.client))
        XCTAssertNil(wait.end(for: session.client))
        XCTAssertEqual(asked.count, 3, "Stopped before it looked again")
    }

    /// The updater couldn't start OneNAS with the choice: that's said at once, and not after five minutes.
    func testAChoiceOneNASCantStartWithEndsTheWait() async throws {
        let failed = #"{"available": true, "pending": true, "updater": true, "error": "Error response from daemon: invalid mount path\nCouldn't start"}"#
        let session = try signedIn(["GET /api/storage": [Reply(#"{"available": true, "pending": true, "error": null}"#), Reply(failed)]])
        let wait = VolumesWait(pace: 0.002, looks: 20)
        wait.start(in: session)
        await until("it has given up") { wait.end(for: session.client) != nil }
        XCTAssertEqual(wait.end(for: session.client), .failed)
        XCTAssertEqual(VolumesWait.End.failed.words, "OneNAS couldn't restart with the drives.")
        XCTAssertFalse(wait.isOn(for: session.client))
        XCTAssertTrue(wait.gaveUp(for: session.client))
        XCTAssertEqual(asked, ["GET /api/storage", "GET /api/storage"], "and no scan")

        let layout: Volumes.Layout = try OneNASClient.decode(Data(failed.utf8))
        XCTAssertEqual(layout.error, "Error response from daemon: invalid mount path\nCouldn't start")
        let storage: Insight.Storage = try OneNASClient.decode(Data(failed.utf8))
        XCTAssertEqual(storage.error, layout.error)
        let quiet: Volumes.Layout = try OneNASClient.decode(Data(#"{"pending": true, "error": ""}"#.utf8))
        XCTAssertNil(quiet.error)
    }

    // ---------------------------------------------------------------- Cloud drives: what the page reads

    func testThePageOfCloudDrivesForEachAnswer() async throws {
        let settings = Reply(#"{"values": {"cloud_interval_hours": 12}}"#)
        var client = nas(["GET /api/connections": [Reply(Self.connections)], "GET /api/settings": [settings]])
        var answer = try await CloudDrivesView.read(from: client)
        let standing: CloudDrives.Standing = try OneNASClient.decode(Data(Self.connections.utf8))
        XCTAssertEqual(answer, .here(CloudDrivesView.Shown(standing: standing, hours: 12)))
        XCTAssertEqual(Set(asked), ["GET /api/connections", "GET /api/settings"])

        // How often they're copied is an extra: without it the drives are still there
        client = nas(["GET /api/connections": [Reply(Self.connections)], "GET /api/settings": [Reply(#"{"detail": "It broke"}"#, status: 500)]])
        answer = try await CloudDrivesView.read(from: client)
        XCTAssertEqual(answer, .here(CloudDrivesView.Shown(standing: standing, hours: nil)))

        // None yet
        client = nas(["GET /api/connections": [Reply(#"{"cloud": [], "cloud_running": false, "has_rclone": false}"#)], "GET /api/settings": [settings]])
        answer = try await CloudDrivesView.read(from: client)
        XCTAssertEqual(answer, .here(CloudDrivesView.Shown(standing: CloudDrives.Standing(cloud: [], cloudRunning: false, hasRclone: false), hours: 12)))

        // A OneNAS from before cloud drives: one that has connections without them, and one without those
        client = nas(["GET /api/connections": [Reply(#"{"calendar_url": "http://nas/cal"}"#)], "GET /api/settings": [settings]])
        answer = try await CloudDrivesView.read(from: client)
        XCTAssertEqual(answer, .missing)
        client = nas(["GET /api/settings": [settings]])
        answer = try await CloudDrivesView.read(from: client)
        XCTAssertEqual(answer, .missing)

        // Another account
        client = nas(["GET /api/connections": [Reply(#"{"detail": "Your account can't do that. Ask the owner."}"#, status: 403)]])
        answer = try await CloudDrivesView.read(from: client)
        XCTAssertEqual(answer, .refused("Your account can't do that. Ask the owner."))
        XCTAssertEqual(CloudDrivesView.ownersOnly, "Your account can't do that. Ask the owner.")

        client = nas(["GET /api/connections": [nil], "GET /api/settings": [nil]])
        await refused("a NAS that isn't there") { _ = try await CloudDrivesView.read(from: client) } _: { error in
            guard case APIError.unreachable = error else { return XCTFail("\(error)") }
        }
    }

    func testTheHoursTheNASHas() {
        XCTAssertEqual(CloudDrivesView.hours(in: ["cloud_interval_hours": 12]), 12)
        XCTAssertEqual(CloudDrivesView.hours(in: ["cloud_interval_hours": .d(6)]), 6)
        XCTAssertEqual(CloudDrivesView.hours(in: ["cloud_interval_hours": 1]), 1)
        XCTAssertEqual(CloudDrivesView.hours(in: ["cloud_interval_hours": 168]), 168)
        XCTAssertNil(CloudDrivesView.hours(in: [:]))
        XCTAssertNil(CloudDrivesView.hours(in: ["cloud_interval_hours": 0]))
        XCTAssertNil(CloudDrivesView.hours(in: ["cloud_interval_hours": 169]))
        XCTAssertNil(CloudDrivesView.hours(in: ["cloud_interval_hours": .d(1e30)]))
        XCTAssertNil(CloudDrivesView.hours(in: ["cloud_interval_hours": "soon"]))
    }

    // ---------------------------------------------------------------- Cloud drives: what the page says

    func testWhatACloudDriveSaysAboutItself() throws {
        let standing: CloudDrives.Standing = try OneNASClient.decode(Data(Self.connections.utf8))
        let drives = try XCTUnwrap(standing.cloud)
        XCTAssertEqual(CloudDrivesView.line(drives[0]), "Google Drive · /Pictures/2026 → Cloud/Photos")
        XCTAssertEqual(CloudDrivesView.line(drives[1]), "Dropbox → Cloud/Work box")
        // A NAS that doesn't put the service into words
        XCTAssertEqual(CloudDrivesView.line(CloudDrives.Drive(name: "X", type: "onedrive", dest: "Cloud/X")), "OneDrive → Cloud/X")
        XCTAssertEqual(CloudDrivesView.line(CloudDrives.Drive(name: "X")), "")

        let nine = try XCTUnwrap(Dates.parse("2026-12-24T09:00:00+00:00"))
        var said = CloudDrivesView.status(drives[0].status, now: nine)
        XCTAssertEqual(said.words, "Last copy 3 h ago: 12 new or changed files")
        XCTAssertFalse(said.failed)
        said = CloudDrivesView.status(drives[1].status, now: nine)
        XCTAssertEqual(said.words, "Last copy failed: couldn't list the drive")
        XCTAssertTrue(said.failed)
        said = CloudDrivesView.status(drives[2].status, now: nine)
        XCTAssertEqual(said.words, "Not copied yet")
        XCTAssertFalse(said.failed)
        said = CloudDrivesView.status(CloudDrives.Status(ok: true, at: "2026-12-24T08:58:00+00:00", copied: 1), now: nine)
        XCTAssertEqual(said.words, "Last copy 2 min ago: 1 new or changed file")
        said = CloudDrivesView.status(CloudDrives.Status(ok: true, at: "2026-12-21T09:00:00+00:00", copied: 0), now: nine)
        XCTAssertEqual(said.words, "Last copy 3 days ago: 0 new or changed files")
        // Six hours weren't enough for all of it
        let part: CloudDrives.Status = try OneNASClient.decode(Data(#"{"ok": true, "at": "2026-12-24T08:58:00+00:00", "copied": 9000, "more": true}"#.utf8))
        said = CloudDrivesView.status(part, now: nine)
        XCTAssertEqual(said.words, "Last copy 2 min ago: \(9000.formatted()) new or changed files. That isn't all of it yet: the next copy goes on with the rest")
        XCTAssertFalse(said.failed)
        // It was ended in the middle of a file: the next copy puts that right
        let cut: CloudDrives.Status = try OneNASClient.decode(Data(#"{"ok": true, "at": "2026-12-24T08:58:00+00:00", "copied": 3, "more": true, "part": ["film.mkv", "a.zip"]}"#.utf8))
        said = CloudDrivesView.status(cut, now: nine)
        XCTAssertTrue(said.words.hasSuffix("the next copy goes on with the rest. Only a part of film.mkv, a.zip is here until then"), said.words)
        // And by a restart: nothing went wrong, and it begins again by itself
        let restarted: CloudDrives.Status = try OneNASClient.decode(Data(#"{"ok": false, "at": "2026-12-24T08:58:00+00:00", "copied": 0, "error": "OneNAS was restarted in the middle of it", "cut": true}"#.utf8))
        said = CloudDrivesView.status(restarted, now: nine)
        XCTAssertTrue(said.words.hasPrefix("The last copy was cut short when OneNAS was restarted, and begins again by itself."), said.words)
        XCTAssertFalse(said.failed)
        // The NAS didn't say when: not "never", for it did copy
        said = CloudDrivesView.status(CloudDrives.Status(ok: true, copied: 4), now: nine)
        XCTAssertEqual(said.words, "Last copy: 4 new or changed files")
    }

    /// The question before Remove says what becomes of a file that's on its way, where the NAS puts it away.
    func testWhatStaysOfADriveThatsRemoved() throws {
        func nas(_ version: String) throws -> ServerConfig {
            try OneNASClient.decode(Data(#"{"version": "\#(version)", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "", "categories": [], "thumb_exts": []}"#.utf8))
        }
        let plain = "Files already copied stay on the NAS."
        XCTAssertEqual(CloudDrivesView.staying(copying: false, on: try nas("0.23.20")), plain)
        XCTAssertEqual(CloudDrivesView.staying(copying: true, on: try nas("0.23.19")), plain, "an older one leaves it where it is")
        XCTAssertEqual(CloudDrivesView.staying(copying: true, on: nil), plain)
        let told = CloudDrivesView.staying(copying: true, on: try nas("0.23.20"))
        XCTAssertTrue(told.hasPrefix(plain) && told.contains("goes to the Trash as far as it has come"), told)
    }

    func testWhatATestSays() {
        XCTAssertEqual(CloudDrivesView.words(for: Tested(ok: true, message: "Connected: 12 items in the top folder")), "Connected: 12 items in the top folder")
        XCTAssertEqual(CloudDrivesView.words(for: Tested(ok: false, message: "No such cloud drive")), "Failed: No such cloud drive")
        XCTAssertEqual(CloudDrivesView.words(for: Tested(ok: true, message: nil)), "Connected")
        XCTAssertEqual(CloudDrivesView.words(for: Tested(ok: false, message: "")), "Failed")
    }

    func testWhatIsSaidOnceADriveIsAdded() {
        var said = CloudDrivesView.added(Tested(ok: true, message: "Connected: 12 items in the top folder"))
        XCTAssertEqual(said.words, "Added. Connected: 12 items in the top folder. Starting the first copy.")
        XCTAssertTrue(said.ok)
        said = CloudDrivesView.added(Tested(ok: false, message: "couldn't list the drive: token expired"))
        XCTAssertEqual(said.words, "Added, but the test failed: couldn't list the drive: token expired")
        XCTAssertFalse(said.ok)
        // The NAS had no answer to the test at all
        said = CloudDrivesView.added(nil, error: "OneNAS had a problem (500).")
        XCTAssertEqual(said.words, "Added, but the test failed: OneNAS had a problem (500).")
        XCTAssertFalse(said.ok)
        said = CloudDrivesView.added(nil)
        XCTAssertEqual(said.words, "Added, but the test failed.")
        XCTAssertFalse(said.ok)
        said = CloudDrivesView.added(Tested(ok: true, message: nil))
        XCTAssertEqual(said.words, "Added. Starting the first copy.")
        // It answers, and then the NAS couldn't be asked for the first copy: that isn't said to have started
        XCTAssertEqual(CloudDrivesView.added(butNotCopied: "OneNAS didn't answer at that address."),
                       "Added, but the first copy didn't start: OneNAS didn't answer at that address. Tap Copy now to start it.")
    }

    func testTheFormToAddOne() {
        var new = CloudDrives.New()
        XCTAssertFalse(CloudDrivesView.canAdd(new))
        XCTAssertEqual(CloudDrivesView.landing(new), "Cloud/<name>")
        new.name = " Photos "
        XCTAssertFalse(CloudDrivesView.canAdd(new), "Nothing to add it with yet")
        XCTAssertEqual(CloudDrivesView.landing(new), "Cloud/Photos")
        new.token = " \n"
        XCTAssertFalse(CloudDrivesView.canAdd(new))
        new.token = #"{"access_token":"abc"}"#
        XCTAssertTrue(CloudDrivesView.canAdd(new))
        new.name = "  "
        XCTAssertFalse(CloudDrivesView.canAdd(new))
        XCTAssertEqual(CloudDrives.kinds.map(\.id), ["drive", "dropbox", "onedrive"])
        XCTAssertEqual(CloudDrives.kinds.map(\.name), ["Google Drive", "Dropbox", "OneDrive"])
        XCTAssertEqual(CloudDrivesView.intro, "Copy Google Drive, Dropbox or OneDrive onto the NAS so it's searched, filed and backed up with everything else. It's one-way: files are added and updated on the NAS, and nothing is ever deleted (on the NAS or in the cloud). Google Drive is connected read-only.")
    }

    func testTheHoursThatAreTyped() {
        XCTAssertFalse(CloudDrivesView.isUnfinished(nil), "Nothing was typed: the field shows what the NAS has")
        XCTAssertFalse(CloudDrivesView.isUnfinished("12"))
        XCTAssertFalse(CloudDrivesView.isUnfinished("168"))
        for typed in ["", " ", "0", "169", "1.5", "six"] { XCTAssertTrue(CloudDrivesView.isUnfinished(typed), typed) }

        XCTAssertNil(CloudDrivesView.hoursToSave(nil, now: 6))
        XCTAssertNil(CloudDrivesView.hoursToSave("6", now: 6), "What the NAS has already")
        XCTAssertNil(CloudDrivesView.hoursToSave("", now: 6))
        XCTAssertNil(CloudDrivesView.hoursToSave("0", now: 6))
        XCTAssertNil(CloudDrivesView.hoursToSave("200", now: 6))
        XCTAssertEqual(CloudDrivesView.hoursToSave("12", now: 6), 12)
        XCTAssertEqual(CloudDrivesView.hoursToSave(" 24 ", now: 6), 24)
        XCTAssertEqual(CloudDrivesView.hoursToSave("1", now: 6), 1)
        XCTAssertEqual(CloudDrivesView.hoursToSave("168", now: 6), 168)
    }
}
