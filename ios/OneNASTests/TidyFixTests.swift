import XCTest
@testable import OneNAS

/// Setting files aside without losing the last copy, and what Files and the locked folder say when
/// the NAS wouldn't, couldn't or isn't there. No server needed: the replies are made here.
final class TidyFixTests: XCTestCase {
    /// Answers each request as it's told to, and keeps what was asked.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (URLRequest) -> (status: Int, body: String)>({ _ in (404, "") })
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            Self.asked.value.append([url.path, url.query].compactMap { $0 }.joined(separator: "?"))
            let reply = Self.answer.value(request)
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas(_ answer: @escaping @Sendable (URLRequest) -> (status: Int, body: String)) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func problem(_ work: () async throws -> Void) async -> String? {
        do {
            try await work()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    // ---------------------------------------------------------------- Clean-up

    private func plan(_ groups: [String: [Int]]) -> CleanupPlan {
        CleanupPlan(groups: groups.map { key, ids in
            CleanupGroup(key: key, label: key, why: "", files: ids.count, bytes: 0, items: ids.map { Item(id: $0, path: "\($0).jpg", name: "\($0).jpg") })
        }, bytes: 0, trash: .init(files: 0, bytes: 0), trashDays: 30)
    }

    /// 1 and 2 are the same file, and 3 is a shot like them. The extra copies keep 1; the similar
    /// photos keep 2. Between them the two sections list all three.
    func testCleanupKeepsOneWhenTwoSectionsKeepDifferentOnes() {
        let shown = plan(["duplicates": [2], "similar": [1, 3]])
        let first = Tidy.lots(of: [2, 1, 3], shown: shown, now: shown)
        XCTAssertEqual(first.next, [2])
        XCTAssertEqual(first.later, [1, 3])
        // With 2 gone the NAS keeps 1 of the two that are left
        let then = Tidy.lots(of: first.later, shown: shown, now: plan(["similar": [3]]))
        XCTAssertEqual(then.next, [3])
        XCTAssertEqual(then.later, [])
    }

    func testCleanupSendsWhatIsInBothSectionsWithTheCopies() {
        let shown = plan(["duplicates": [2], "similar": [2, 3], "junk": [9]])
        let lots = Tidy.lots(of: [2, 3, 9], shown: shown, now: shown)
        XCTAssertEqual(lots.next, [2, 9])
        XCTAssertEqual(lots.later, [3])
    }

    func testCleanupSendsOneSectionAtOnce() {
        let shown = plan(["duplicates": [2], "similar": [1, 3]])
        let similar = Tidy.lots(of: [1, 3], shown: shown, now: shown)
        XCTAssertEqual(similar.next, [1, 3])
        XCTAssertEqual(similar.later, [])
        // A video can be ticked as big and old whatever copies there are of it: that's meant
        let videos = plan(["duplicates": [2], "old_videos": [1, 2]])
        XCTAssertEqual(Tidy.lots(of: [1, 2], shown: videos, now: videos).next, [1, 2])
    }

    /// The page can be older than what's on the NAS: the copy that was to stay went on another device.
    func testCleanupLeavesWhatIsNoLongerListedForTheSameReason() {
        let shown = plan(["duplicates": [2], "similar": [3]])
        let gone = Tidy.lots(of: [2, 3], shown: shown, now: plan([:]))
        XCTAssertEqual(gone.next, [])
        XCTAssertEqual(gone.later, [])
        XCTAssertEqual(Tidy.lots(of: [3], shown: shown, now: plan(["duplicates": [3]])).next, [])
    }

    // ---------------------------------------------------------------- Similar photos

    func testNothingGoesWhenThePhotoToKeepIsGone() async {
        let client = nas { $0.url?.path == "/api/items/7" ? (404, #"{"detail": "Not Found"}"#) : (200, #"{"trashed": 2}"#) }
        let why = await problem { _ = try await client.keepSimilar(7, remove: [8, 9]) }
        XCTAssertEqual(why, "The photo to keep isn't there any more, so the others stay where they are.")
        XCTAssertEqual(Told.asked.value, ["/api/items/7"])
    }

    func testThePhotoToKeepIsAskedForBeforeEachLot() async throws {
        let client = nas { $0.url?.path == "/api/items/7" ? (200, #"{"id": 7, "path": "a.jpg", "name": "a.jpg"}"#) : (200, #"{"trashed": 125}"#) }
        let trashed = try await client.keepSimilar(7, remove: Array(100..<350))
        XCTAssertEqual(trashed, 250)
        XCTAssertEqual(Told.asked.value, ["/api/items/7", "/api/similar/keep", "/api/items/7", "/api/similar/keep"])
    }

    // ---------------------------------------------------------------- Duplicates

    private static func sets(_ folder: String, total: Int) -> String {
        #"{"groups": [{"hash": "h", "copies": 2, "size": 10, "wasted": 10, "files": [{"id": 1, "path": "Photos/a.jpg"}, {"id": 2, "path": ""#
            + folder + #"/a.jpg"}]}], "total_groups": \#(total), "total_wasted": 10}"#
    }

    /// The sets that waste the most can all be copies in a backup that doesn't count: the ones that
    /// do come after.
    func testDuplicatesLooksOnForSetsThatCount() async throws {
        let client = nas { request in
            let late = request.url?.query?.contains("offset=600") == true
            return (200, Self.sets(late ? "Inbox" : "Backups", total: 2400))
        }
        let (reply, from, to) = try await client.duplicates(from: 0, without: ["Backups"])
        XCTAssertEqual(from, 600)
        XCTAssertEqual(to, 1100)
        XCTAssertEqual(Told.asked.value.count, 3)

        var options = Tidy.Choices()
        options.exclude = ["Backups"]
        let found = DuplicatesView.Found(reply, from: from, to: to, veil: .init(), options: options)
        XCTAssertEqual(found.sets.count, 1)
        XCTAssertEqual(found.beyond, 1300)
        XCTAssertEqual(found.before, 600)       // once these are sorted out, it's read on from here
        XCTAssertFalse(found.noneCounts)
    }

    func testDuplicatesSaysHowManyMoreThereAre() throws {
        let reply = try OneNASClient.decoder.decode(DuplicateSets.self, from: Data(Self.sets("Backups", total: 9000).utf8))
        var options = Tidy.Choices()
        options.exclude = ["Backups"]
        let some = DuplicatesView.Found(reply, from: 4600, to: 5100, veil: .init(), options: options)
        XCTAssertTrue(some.sets.isEmpty && some.noneCounts)
        XCTAssertEqual(some.beyond, 3900)
        XCTAssertEqual(some.before, 5100)       // looked through: the next reading goes on after them
        let all = DuplicatesView.Found(reply, from: 8600, to: 9100, veil: .init(), options: options)
        XCTAssertEqual(all.beyond, 0)
        XCTAssertEqual(all.before, 0)
    }

    // ---------------------------------------------------------------- Files

    func testWhatIsNotThereIsNotSaidToHaveMoved() async throws {
        XCTAssertEqual(try FilesExtra.moved(MoveReply(moved: 3, errors: [])).words, "Moved 3")
        XCTAssertEqual(try FilesExtra.trashed(TrashReply(trashed: 1, errors: [])).words, "1 in the Trash")
        var why = await problem { _ = try FilesExtra.moved(MoveReply(moved: 0, errors: [])) }
        XCTAssertEqual(why, "That isn't there any more.")
        why = await problem { _ = try FilesExtra.trashed(TrashReply(trashed: 0, errors: [])) }
        XCTAssertEqual(why, "That isn't there any more.")
        why = await problem { _ = try FilesExtra.moved(MoveReply(moved: 0, errors: ["Locked"])) }
        XCTAssertEqual(why, "Locked")
    }

    /// A move that takes the NAS a while is known in the folder it's from and the one it's to, for
    /// as long as it takes, whichever page asks.
    @MainActor
    func testAChangeIsKnownWhileItGoesOn() async throws {
        let client = nas { _ in (200, "{}") }, other = nas { _ in (200, "{}") }
        let underway = FilesExtra.Underway()
        await underway.during(.init(words: "Moving 2 files…", places: ["Inbox", "Media/Films"], files: [1, 2], client: client)) {
            XCTAssertEqual(underway.changes(in: "Inbox", on: client).map(\.files), [[1, 2]])
            XCTAssertEqual(underway.changes(in: "Media/Films", on: client).count, 1)
            XCTAssertTrue(underway.changes(in: "Media", on: client).isEmpty)
            XCTAssertTrue(underway.changes(in: "Inbox", on: other).isEmpty)
            XCTAssertFalse(underway.changes(in: "Inbox", on: client).contains { $0.shows })
            try? await Task.sleep(for: .seconds(2))
            XCTAssertTrue(underway.changes(in: "Inbox", on: client).contains { $0.shows })
        }
        XCTAssertTrue(underway.changes(in: "Inbox", on: client).isEmpty)
    }

    // ---------------------------------------------------------------- a locked folder

    /// Without a list from the NAS there's none on the page: the door is there, or why not.
    func testALockedFolderShowsNoListItCouldNotRead() {
        guard case .here(.shut) = LockedFolderView.instead(of: APIError.server(status: 423, message: "Locked"), name: "Taxes") else { return XCTFail("not the door") }
        guard case .failed(let gone) = LockedFolderView.instead(of: APIError.notFound("not found"), name: "Taxes") else { return XCTFail("not gone") }
        XCTAssertEqual(gone, "Taxes isn't there, or isn't locked any more.")
        guard case .failed(let quiet) = LockedFolderView.instead(of: APIError.unreachable("Your OneNAS isn't answering."), name: "Taxes") else { return XCTFail("not quiet") }
        XCTAssertEqual(quiet, "Your OneNAS isn't answering.")
    }

    @MainActor
    func testTheTimeALockedFolderIsOpenRunsOut() async throws {
        let time = FilesExtra.LockedTime()
        XCTAssertTrue(time.isUp)
        time.start(0.2)
        XCTAssertFalse(time.isUp)
        time.wasOpen()                          // the NAS said how long: that stands
        XCTAssertTrue(time.isSure)
        try await Task.sleep(for: .seconds(1))
        XCTAssertNil(time.ends)
        XCTAssertTrue(time.isUp && time.isSure)
        // Found open when the app was started: nobody here knows for how long
        time.wasOpen()
        XCTAssertFalse(time.isUp || time.isSure)
        time.stop()
        XCTAssertTrue(time.isUp && time.isSure)
    }
}
