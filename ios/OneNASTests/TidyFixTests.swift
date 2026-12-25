import XCTest
@testable import OneNAS

/// Setting files aside without losing the last copy, and what Files and the locked folder say when
/// the NAS wouldn't, couldn't or isn't there. No server needed: the replies are made here.
final class TidyFixTests: XCTestCase {
    /// Answers each request as it's told to, and keeps what was asked. Told 0, it hangs up without a
    /// word.
    private final class Told: URLProtocol {
        static let answer = Locked<@Sendable (URLRequest) -> (status: Int, body: String)>({ _ in (404, "") })
        static let asked = Locked<[String]>([])
        /// What was sent along, by the place it was sent to: the last of it.
        static let sent = Locked<[String: String]>([:])
        /// The files on the drives and how big each is, by number. What the NAS lists is another matter.
        static let files = Locked<[Int: Int64]>([:])
        /// When a file was last changed, where that's part of the test.
        static let dates = Locked<[Int: String]>([:])
        /// The files its bit-rot check found.
        static let damaged = Locked<Set<Int>>([])
        /// Files that have gone, and until when the NAS goes on saying they're there. It can't open them.
        static let lingering = Locked<[Int: Date]>([:])
        /// Several are asked for at once, and an answer can change what's kept here.
        private static let turn = NSLock()

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let (reply, headers) = Self.turn.withLock { Self.reply(to: request, at: url) }
            guard reply.status != 0 else {
                client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
                return
            }
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: headers) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            if reply.status == 206, reply.body.isEmpty {
                // It has said yes by the time it tries to open the file: all it can do then is hang up
                client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
                return
            }
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func reply(to request: URLRequest, at url: URL) -> ((status: Int, body: String), [String: String]) {
            asked.value.append([url.path, url.query].compactMap { $0 }.joined(separator: "?"))
            if let body = body(of: request) { sent.value[url.path] = body }
            var headers = ["Content-Type": "application/json"]
            let id = Int(url.lastPathComponent) ?? 0
            if url.path.hasPrefix("/api/file/") {
                if let until = lingering.value[id], until > .now { return ((206, ""), headers) }
                guard let size = files.value[id] else { return ((404, #"{"detail": "Not Found"}"#), headers) }
                headers["Last-Modified"] = dates.value[id]
                // As the NAS does it: the second byte is asked for, and in some there's none
                guard size > 1 else { return ((416, ""), headers) }
                headers["Content-Range"] = "bytes 1-1/\(size)"
                return ((206, "x"), headers)
            }
            if url.path.hasPrefix("/api/items/") {
                return ((200, #"{"id": \#(id), "path": "\#(id).jpg", "name": "\#(id).jpg", "damaged": \#(damaged.value.contains(id))}"#), headers)
            }
            return (answer.value(request), headers)
        }

        private static func body(of request: URLRequest) -> String? {
            guard let stream = request.httpBodyStream else { return request.httpBody.map { String(decoding: $0, as: UTF8.self) } }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return String(decoding: all, as: UTF8.self)
        }
    }

    private func nas(files: [Int: Int64] = [:], dates: [Int: String] = [:], damaged: Set<Int> = [],
                     _ answer: @escaping @Sendable (URLRequest) -> (status: Int, body: String)) -> OneNASClient {
        Told.answer.value = answer
        Told.asked.value = []
        Told.sent.value = [:]
        Told.files.value = files
        Told.dates.value = dates
        Told.damaged.value = damaged
        Told.lingering.value = [:]
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    /// What was asked for of the NAS, less the looks at the files.
    private var changes: [String] { Told.asked.value.filter { !$0.hasPrefix("/api/file/") && !$0.hasPrefix("/api/items/") } }

    private func problem(_ work: () async throws -> Void) async -> String? {
        do {
            try await work()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    // ---------------------------------------------------------------- one file

    /// What the NAS says of the file is held against what it listed.
    func testAFileIsHeldAgainstWhatWasListed() throws {
        let day = try XCTUnwrap(Dates.parse("2026-05-01T14:34:56.789012+02:00"))
        let file = Tidy.Listed(id: 1, path: "Photos/a.jpg", size: 10, changed: day)
        func changed(_ size: Int64, _ date: String?) -> Bool {
            var headers = ["Content-Range": "bytes 1-1/\(size)"]
            headers["Last-Modified"] = date
            return Tidy.hasChanged(file, by: HTTPURLResponse(url: URL(string: "http://nas/1")!, statusCode: 206, httpVersion: nil, headerFields: headers))
        }
        XCTAssertFalse(changed(10, "Fri, 01 May 2026 12:34:56 GMT"))
        XCTAssertTrue(changed(11, "Fri, 01 May 2026 12:34:56 GMT"))
        XCTAssertTrue(changed(10, "Fri, 01 May 2026 12:35:56 GMT"), "Edited, and as big as before")
        XCTAssertFalse(changed(10, nil), "What isn't said isn't held against it")
        // No second byte in it: right for an empty file, and for no other
        XCTAssertTrue(Tidy.hasChanged(file, by: nil))
        XCTAssertFalse(Tidy.hasChanged(Tidy.Listed(id: 1, path: "a", size: 0), by: nil))
        XCTAssertTrue(Tidy.hasChanged(Tidy.Listed(id: 1, path: "a"), by: nil))
        XCTAssertEqual(file.name, "a.jpg")
        XCTAssertEqual(file.folder, "Photos")
        XCTAssertEqual(Tidy.Listed(id: 1, path: "a.jpg").folder, "")
    }

    // ---------------------------------------------------------------- Clean-up

    private func plan(_ groups: [String: [Int]]) -> CleanupPlan {
        CleanupPlan(groups: groups.map { key, ids in
            CleanupGroup(key: key, label: key, why: "", files: ids.count, bytes: 0, items: ids.map { Item(id: $0, path: "\($0).jpg", name: "\($0).jpg") })
        }, bytes: 0, trash: .init(files: 0, bytes: 0), trashDays: 30)
    }

    /// Each of these ticked in every section that lists it.
    private func all(_ plan: CleanupPlan, _ ids: Int...) -> [Int: Set<String>] { plan.reasons.filter { ids.contains($0.key) } }

    /// 1 and 2 are the same file, and 3 is a shot like them. The extra copies keep 1; the similar
    /// photos keep 2. Between them the two sections list all three.
    func testCleanupKeepsOneWhenTwoSectionsKeepDifferentOnes() {
        let shown = plan(["duplicates": [2], "similar": [1, 3]]), ticked = all(shown, 1, 2, 3)
        let first = Tidy.lots(of: [2, 1, 3], ticked: ticked, now: shown)
        XCTAssertEqual(first.next, [2])
        XCTAssertEqual(first.later, [1, 3])
        // With 2 gone the NAS keeps 1 of the two that are left
        let then = Tidy.lots(of: first.later, ticked: ticked, now: plan(["similar": [3]]))
        XCTAssertEqual(then.next, [3])
        XCTAssertEqual(then.later, [])
    }

    func testCleanupSendsWhatIsInBothSectionsWithTheCopies() {
        let shown = plan(["duplicates": [2], "similar": [2, 3], "junk": [9]])
        let lots = Tidy.lots(of: [2, 3, 9], ticked: all(shown, 2, 3, 9), now: shown)
        XCTAssertEqual(lots.next, [2, 9])
        XCTAssertEqual(lots.later, [3])
    }

    func testCleanupSendsOneSectionAtOnce() {
        let shown = plan(["duplicates": [2], "similar": [1, 3]])
        let similar = Tidy.lots(of: [1, 3], ticked: all(shown, 1, 3), now: shown)
        XCTAssertEqual(similar.next, [1, 3])
        XCTAssertEqual(similar.later, [])
        // A video can be ticked as big and old whatever copies there are of it: that's meant
        let videos = plan(["duplicates": [2], "old_videos": [1, 2]])
        XCTAssertEqual(Tidy.lots(of: [1, 2], ticked: all(videos, 1, 2), now: videos).next, [1, 2])
    }

    /// The page can be older than what's on the NAS: the copy that was to stay went on another device.
    func testCleanupLeavesWhatIsNoLongerListedForTheSameReason() {
        let ticked = all(plan(["duplicates": [2], "similar": [3]]), 2, 3)
        let gone = Tidy.lots(of: [2, 3], ticked: ticked, now: plan([:]))
        XCTAssertEqual(gone.next, [])
        XCTAssertEqual(gone.later, [])
        XCTAssertEqual(Tidy.lots(of: [3], ticked: ticked, now: plan(["duplicates": [3]])).next, [])
        // Ticked as a copy, it doesn't go for being an old video as well
        XCTAssertEqual(Tidy.lots(of: [2], ticked: ticked, now: plan(["old_videos": [1, 2]])).next, [])
    }

    /// One set of copies tells whether the NAS takes one file for two. After that it's many at a time.
    func testCleanupTriesOneSetBeforeTheRest() {
        func set(_ ids: ClosedRange<Int>, _ staying: [Tidy.Listed]?) -> Tidy.Parting {
            Tidy.Parting(going: ids.map { Tidy.Listed(id: $0, path: "a") }, staying: staying)
        }
        let lots = Tidy.inTurn([set(1...300, nil), set(301...302, []), set(303...600, []), set(601...602, [])])
        XCTAssertEqual(lots.map { $0.map { $0.going[0].id } }, [[301], [1], [303, 601]])
        XCTAssertTrue(Tidy.inTurn([]).isEmpty)
    }

    /// 1, 2 and 3 are the same file, 4 and 5 too, and 6 to 8 are one shot.
    private static let copies = #"{"groups": [{"hash": "a", "copies": 3, "size": 10, "wasted": 20, "files": [{"id": 1, "path": "a"}, {"id": 2, "path": "b"}, {"id": 3, "path": "c"}]}, "#
        + #"{"hash": "b", "copies": 2, "size": 20, "wasted": 20, "files": [{"id": 4, "path": "d"}, {"id": 5, "path": "e"}]}], "total_groups": 2, "total_wasted": 40}"#
    private static let shots = #"{"groups": [{"best": 6, "photos": [{"id": 6, "path": "f", "name": "f"}, {"id": 7, "path": "g", "name": "g"}, {"id": 8, "path": "h", "name": "h"}], "bytes_saved": 10}], "total": 1, "still_checking": 0}"#

    /// What Clean-up last sent to the Trash, and which of it a better shot stays for.
    private struct Going: Decodable, Equatable {
        var ids: [Int]
        var similar: [Int]

        static var sent: Going? {
            Told.sent.value["/api/cleanup/trash"].flatMap { try? JSONDecoder().decode(Going.self, from: Data($0.utf8)) }
        }
    }

    /// A NAS that lists those, and what the plan says. What's sent to the Trash goes from its drives
    /// and its plan, and is in its History.
    private func cleanupNAS(_ files: [Int: Int64], _ groups: [String: [Int]], copies: String = copies, similar: String = shots, damaged: Set<Int> = [],
                            twins: [Int: Int] = [:], full: Int? = nil, pulled: Bool = false, unheard: Bool = false, byOptions: Bool = false) -> OneNASClient {
        let gone = Locked<[Int]>([])
        return nas(files: files, damaged: damaged) { request in
            switch request.url?.path {
            case "/api/cleanup":
                let all = groups.map { key, ids in
                    #"{"key": "\#(key)", "label": "", "why": "", "files": 1, "bytes": 0, "items": ["#
                        + ids.filter { !gone.value.contains($0) }.map { #"{"id": \#($0), "path": "\#($0)", "name": "\#($0)", "size": \#(files[$0] ?? 1)}"# }.joined(separator: ", ") + "]}"
                }
                return (200, #"{"groups": [\#(all.joined(separator: ", "))], "bytes": 0, "trash": {"files": 0, "bytes": 0}, "trash_days": 30\#(byOptions ? #", "by_options": true"# : "")}"#)
            case "/api/cleanup/trash":
                let ids = Going.sent?.ids ?? []
                if pulled {
                    // The drive they're all on was pulled out just now
                    Told.files.value = [:]
                    return (200, #"{"trashed": 0, "bytes": 0, "errors": ["source no longer exists"]}"#)
                }
                for id in ids {
                    // No room for this one: it stops there, and says no more than that
                    if id == full { return (500, #"{"detail": "No space left on device"}"#) }
                    gone.value.append(id)
                    Told.files.value[id] = nil
                    if let twin = twins[id] { Told.files.value[twin] = nil }
                }
                return unheard ? (0, "") : (200, #"{"trashed": \#(ids.count), "bytes": 5, "errors": []}"#)
            case "/api/moves":
                return (200, "[" + gone.value.map { #"{"id": \#($0), "item_id": \#($0), "from_path": "\#($0)", "to_path": "_to_delete/\#($0)", "moved_at": "2026-05-01T12:00:00+00:00"}"# }
                    .joined(separator: ", ") + "]")
            case "/api/duplicates": return (200, copies)
            case "/api/similar": return (200, similar)
            default: return (200, #"{"ok": true}"#)
            }
        }
    }

    /// The plan would keep 1, 4 and 6, but 4 and 6 have been deleted from another computer since the
    /// NAS last looked.
    func testCleanupKeepsTheLastOneWhenTheOneToStayIsGone() async {
        let groups = ["duplicates": [2, 3, 5], "similar": [7, 8]], ticked = all(plan(groups), 2, 3, 5, 7, 8)
        let (done, trouble) = await cleanupNAS([1: 10, 2: 10, 3: 10, 5: 20, 7: 5, 8: 5], groups).cleanUp([2, 3, 5, 7, 8], ticked: ticked, loose: false, leavesOut: false)
        XCTAssertNil(trouble)
        XCTAssertEqual(done.held, [.gone: [5, 7, 8]])
        XCTAssertEqual(done.asked, 2)
        XCTAssertEqual(done.waiting, [])
        XCTAssertTrue(Told.asked.value.contains("/api/scan"), "The NAS is sent to look")
        // One of a shot staying is enough
        let one = await cleanupNAS([7: 5, 8: 5], groups).cleanUp([7], ticked: [7: ["similar"]], loose: false, leavesOut: false)
        XCTAssertEqual(one.outcome.result.trashed, 1)
        // Not where the account has more photos count as alike than the plan does: 6 may be what it's kept for
        let loose = await cleanupNAS([7: 5, 8: 5], groups).cleanUp([7], ticked: [7: ["similar"]], loose: true, leavesOut: false)
        XCTAssertEqual(loose.outcome.held, [.unsure: [7]])
    }

    /// Ticked as an old installer it goes, whatever other copies there are. Nothing is asked for it.
    func testCleanupLetsGoWhatIsListedForItself() async {
        let groups = ["duplicates": [2], "installers": [2], "junk": [9]]
        let (done, _) = await cleanupNAS([:], groups).cleanUp([2, 9], ticked: all(plan(groups), 2, 9), loose: false, leavesOut: false)
        XCTAssertEqual(done.result.trashed, 2)
        XCTAssertEqual(Told.asked.value, ["/api/cleanup", "/api/cleanup/trash"])
        // Ticked as an extra copy only, it's one: the other has to be there
        let copy = await cleanupNAS([2: 10], groups).cleanUp([2], ticked: [2: ["duplicates"]], loose: false, leavesOut: false)
        XCTAssertEqual(copy.outcome.held, [.gone: [2]])
        XCTAssertFalse(changes.contains("/api/cleanup/trash"))
    }

    /// With other options than the plan's the NAS may not show what a photo is like: then it stays.
    func testCleanupLeavesAPhotoItFindsNoOtherFor() async {
        let none = #"{"groups": [], "total": 0, "still_checking": 0}"#
        let (done, trouble) = await cleanupNAS([6: 5, 7: 5], ["similar": [7]], similar: none).cleanUp([7], ticked: [7: ["similar"]], loose: false, leavesOut: false)
        XCTAssertNil(trouble)
        XCTAssertEqual(done.held, [.unsure: [7]])
        XCTAssertFalse(changes.contains("/api/cleanup/trash"))
        // The one the plan keeps is in a folder this account leaves out: all it shows of them were ticked
        let groups = ["similar": [6, 7, 8]]
        let three = await cleanupNAS([6: 5, 7: 5, 8: 5], groups).cleanUp([6, 7, 8], ticked: all(plan(groups), 6, 7, 8), loose: false, leavesOut: false)
        XCTAssertEqual(three.outcome.held, [.unsure: [6, 7, 8]])
        // Where more photos count as alike too, others stand in for it that may be hardly like it
        let two = await cleanupNAS([6: 5, 7: 5, 8: 5], groups).cleanUp([7], ticked: [7: ["similar"]], loose: true, leavesOut: true)
        XCTAssertEqual(two.outcome.held, [.unsure: [7]])
        // A newer NAS's plan goes by the account's options as well: nothing is in doubt then
        let sure = await cleanupNAS([6: 5, 7: 5, 8: 5], groups, byOptions: true).cleanUp([7], ticked: [7: ["similar"]], loose: true, leavesOut: true)
        XCTAssertEqual(sure.outcome.held, [:])
        XCTAssertEqual(sure.outcome.result.trashed, 1)
        Told.asked.value = []
        XCTAssertFalse(changes.contains("/api/cleanup/trash"))
        let seen = await cleanupNAS([6: 5, 7: 5, 8: 5], groups).cleanUp([7], ticked: [7: ["similar"]], loose: true, leavesOut: false)
        XCTAssertEqual(seen.outcome.result.trashed, 1, "With no folder left out they're all looked at")
        XCTAssertEqual(Going.sent, Going(ids: [7], similar: [7]), "The NAS is told that a better shot is what stays for it")
        var options = Tidy.Choices()
        XCTAssertFalse(CleanupView.words(for: .unsure, many: false, options: options).contains("Options"))
        options.strict = "strict"
        XCTAssertTrue(CleanupView.words(for: .unsure, many: false, options: options).contains("Options"))
    }

    /// The only other copy of 5 is damaged, and 2 was edited since the NAS last looked.
    func testCleanupLooksAtWhatGoesAndWhatStays() async {
        let groups = ["duplicates": [2, 3, 5]]
        let (done, _) = await cleanupNAS([1: 10, 2: 11, 3: 10, 4: 20, 5: 20], groups, damaged: [4]).cleanUp([2, 3, 5], ticked: all(plan(groups), 2, 3, 5), loose: false, leavesOut: false)
        XCTAssertEqual(done.held, [.changed: [2], .damaged: [5]])
        XCTAssertEqual(done.result.trashed, 1)
        XCTAssertEqual(Going.sent, Going(ids: [3], similar: []))
    }

    /// 1 and 2 are one file in a drive that's in the share twice: with 2 moved, 1 is gone.
    func testCleanupPutsBackWhatWasOneFile() async {
        let groups = ["duplicates": [2, 5]]
        let (done, trouble) = await cleanupNAS([1: 10, 2: 10, 4: 20, 5: 20], groups, twins: [2: 1]).cleanUp([2, 5], ticked: all(plan(groups), 2, 5), loose: false, leavesOut: false)
        XCTAssertEqual(trouble?.localizedDescription, "“a” turned out to be one file that OneNAS lists twice, not two copies. It's back where it was.")
        XCTAssertEqual(Told.sent.value["/api/trash/restore"], #"{"paths":["_to_delete\/2"]}"#)
        XCTAssertEqual(done.result.trashed, 0)
        XCTAssertEqual(done.stuck, 0)
        XCTAssertEqual(done.waiting, [5], "Nothing after it was sent off")
    }

    /// 5 has changed, so nothing of its set goes. When 4 has gone after that, it wasn't along with 5.
    func testCleanupAnswersOnlyForWhatItMoved() async {
        let sets = [([1, 2], 10), ([4, 5], 20), ([9, 10], 30)].map { (ids: [Int], size: Int) -> String in
            let files = ids.map { #"{"id": \#($0), "path": "\#($0)"}"# }.joined(separator: ", ")
            return #"{"hash": "\#(size)", "copies": 2, "size": \#(size), "wasted": \#(size), "files": [\#(files)]}"#
        }
        let groups = ["duplicates": [2, 5, 10]]
        let client = cleanupNAS([1: 10, 2: 10, 4: 20, 5: 21, 9: 30, 10: 30], groups,
                                copies: #"{"groups": [\#(sets.joined(separator: ", "))], "total_groups": 3, "total_wasted": 60}"#, twins: [10: 4])
        let (done, trouble) = await client.cleanUp([2, 5, 10], ticked: all(plan(groups), 2, 5, 10), loose: false, leavesOut: false)
        XCTAssertNil(trouble)
        XCTAssertEqual(done.held, [.changed: [5]])
        XCTAssertEqual(done.result.trashed, 2)
    }

    /// Nothing was moved, so nothing is said to be in the Trash.
    func testCleanupKnowsADriveThatIsGoneFromAFileListedTwice() async {
        let groups = ["duplicates": [2, 5]]
        let (done, trouble) = await cleanupNAS([1: 10, 2: 10, 4: 20, 5: 20], groups, pulled: true).cleanUp([2, 5], ticked: all(plan(groups), 2, 5), loose: false, leavesOut: false)
        XCTAssertNil(trouble)
        XCTAssertEqual(done.stuck, 1)
        XCTAssertEqual(done.held, [.gone: [5]])
        XCTAssertFalse(changes.contains("/api/trash/restore"))
    }

    /// The Trash is on a drive that's full after the first: that one has gone, and the rest wait.
    func testCleanupSaysWhatWentBeforeItFailed() async {
        let groups = ["junk": [7, 8, 9]]
        let (done, trouble) = await cleanupNAS([:], groups, full: 8).cleanUp([7, 8, 9], ticked: all(plan(groups), 7, 8, 9), loose: false, leavesOut: false)
        XCTAssertEqual(trouble?.localizedDescription, "No space left on device")
        XCTAssertEqual(done.result.trashed, 1)
        XCTAssertEqual(done.stuck, 0)
        XCTAssertEqual(done.waiting, [8, 9])
    }

    /// The connection broke, and the NAS went on with it. Its History has what became of them.
    func testCleanupCountsWhatWentWithoutAnAnswer() async {
        let groups = ["junk": [7, 8]]
        let (done, trouble) = await cleanupNAS([:], groups, unheard: true).cleanUp([7, 8], ticked: all(plan(groups), 7, 8), loose: false, leavesOut: false)
        XCTAssertEqual(trouble as? APIError, .unreachable("OneNAS took too long to answer. It may still be working on it, so look again in a while."))
        XCTAssertEqual(done.result.trashed, 2)
        XCTAssertEqual(done.waiting, [])
        // And the one that was to stay is looked at as ever
        let twin = await cleanupNAS([1: 10, 2: 10], ["duplicates": [2]], twins: [2: 1], unheard: true)
            .cleanUp([2], ticked: [2: ["duplicates"]], loose: false, leavesOut: false)
        XCTAssertEqual(twin.trouble as? Tidy.ListedTwice, Tidy.ListedTwice(name: "a", isBack: true))
        XCTAssertEqual(twin.outcome.result.trashed, 0)
    }

    /// History has the newest first. 1 went, came back and went again, 2 was put back, 3 undone, and
    /// 4 only has another name.
    func testHistoryTellsWhatIsInTheTrash() {
        func move(_ id: Int?, _ from: String, _ to: String, undone: Bool = false) -> Filing.Move {
            Filing.Move(id: 0, itemId: id, fromPath: from, toPath: to, movedAt: .now, undoneAt: undone ? .now : nil)
        }
        let moves = [move(1, "a", "_to_delete/a (2)"), move(nil, "_to_delete/a", "a"), move(1, "a", "_to_delete/a"),
                     move(nil, "_to_delete/b", "b"), move(2, "b", "_to_delete/b"),
                     move(3, "c", "_to_delete/c", undone: true), move(4, "d", "e"), move(5, "f", "_to_delete/f")]
        XCTAssertEqual(Tidy.whereabouts(of: [1, 2, 3, 4], in: moves), [1: "_to_delete/a (2)"])
    }

    /// A put-back that was undone took the file to the Trash again. An older NAS only marks the
    /// put-back as undone; a newer one also writes down that the file went there.
    func testAnUndonePutBackLeavesTheFileInTheTrash() {
        func move(_ id: Int?, _ from: String, _ to: String, undone: Bool = false) -> Filing.Move {
            Filing.Move(id: 0, itemId: id, fromPath: from, toPath: to, movedAt: .now, undoneAt: undone ? .now : nil)
        }
        let went = move(1, "a", "_to_delete/a"), back = move(nil, "_to_delete/a", "a"), undone = move(nil, "_to_delete/a", "a", undone: true)
        XCTAssertEqual(Tidy.whereabouts(of: [1], in: [undone, went]), [1: "_to_delete/a"])
        XCTAssertEqual(Tidy.whereabouts(of: [1], in: [move(1, "a", "_to_delete/a (2)"), undone, went]), [1: "_to_delete/a (2)"])
        // Put back once more after that, it's out again. And a put-back that stands is one
        XCTAssertEqual(Tidy.whereabouts(of: [1], in: [back, undone, went]), [:])
        XCTAssertEqual(Tidy.whereabouts(of: [1], in: [back, went]), [:])
        // A move that names its file and was undone left it where it came from
        XCTAssertEqual(Tidy.whereabouts(of: [6, 7], in: [move(6, "_to_delete/g", "g", undone: true), move(7, "h", "_to_delete/h", undone: true)]), [6: "_to_delete/g"])
    }

    // ---------------------------------------------------------------- Similar photos

    private func shot(_ ids: [Int]) -> SimilarSet {
        SimilarSet(best: ids[0], photos: ids.map { SimilarPhoto(id: $0, path: "Trip/\($0).jpg", name: "\($0).jpg", size: 5) }, bytesSaved: 0)
    }

    /// The NAS still lists it: it's the file that's asked for.
    func testNothingGoesWhenThePhotoToKeepIsGone() async {
        let client = nas(files: [8: 5, 9: 5]) { _ in (200, #"{"trashed": 2}"#) }
        let (trashed, _, trouble) = await client.keepSimilar(7, of: shot([7, 8, 9]))
        XCTAssertEqual(trouble?.localizedDescription, "“7.jpg” isn't there any more. It's the one to keep, so the others stay where they are.")
        XCTAssertEqual(trashed, 0)
        XCTAssertEqual(changes, ["/api/scan"])
    }

    func testTheNASSaysWhyAPhotoCouldNotGo() async {
        let client = nas(files: [7: 5, 8: 5, 9: 5]) { _ in (200, #"{"trashed": 1, "failed": [{"id": 9, "error": "Read-only file system"}]}"#) }
        let (trashed, left, trouble) = await client.keepSimilar(7, of: shot([7, 8, 9]))
        XCTAssertNil(trouble)
        XCTAssertEqual(trashed, 1)
        XCTAssertEqual(left, ["“9.jpg”: Read-only file system"])
        XCTAssertFalse(changes.contains("/api/scan"), "it's as the list says, only stuck")
    }

    func testThePhotoToKeepIsLookedAtBeforeAndAfterEachLot() async {
        let ids = Array(100..<350)
        let client = nas(files: Dictionary(uniqueKeysWithValues: ([7] + ids).map { ($0, 5) })) { _ in (200, #"{"trashed": 125}"#) }
        let (trashed, left, trouble) = await client.keepSimilar(7, of: shot([7] + ids))
        XCTAssertNil(trouble)
        XCTAssertEqual(trashed, 250)
        XCTAssertEqual(left, [])
        XCTAssertEqual(Told.asked.value.filter { $0 == "/api/file/7" || $0 == "/api/similar/keep" },
                       ["/api/file/7", "/api/similar/keep", "/api/file/7", "/api/file/7",
                        "/api/file/7", "/api/similar/keep", "/api/file/7", "/api/file/7"], "Once before, and after it looked for and opened")
    }

    private static func history(_ paths: [Int: String]) -> String {
        "[" + paths.map { #"{"id": \#($0), "item_id": \#($0), "from_path": "\#($1)", "to_path": "_to_delete/\#($1)", "moved_at": "2026-05-01T12:00:00+00:00"}"# }
            .joined(separator: ", ") + "]"
    }

    func testPhotosThatWentWithoutAnAnswerAreCounted() async {
        let client = nas(files: [7: 5, 8: 5, 9: 5]) { request in
            request.url?.path == "/api/similar/keep" ? (0, "") : (200, Self.history([8: "Trip/8.jpg", 9: "Trip/9.jpg"]))
        }
        let (trashed, _, trouble) = await client.keepSimilar(7, of: shot([7, 8, 9]))
        XCTAssertEqual(trashed, 2)
        XCTAssertEqual(trouble as? APIError, .unreachable("OneNAS took too long to answer. It may still be working on it, so look again in a while."))
        XCTAssertFalse(changes.contains("/api/trash/restore"))
    }

    // ---------------------------------------------------------------- Duplicates

    private func same(_ paths: String..., size: Int64 = 10, on day: Date? = nil) -> DuplicateSet {
        DuplicateSet(hash: "h", copies: paths.count, size: size, wasted: 0,
                     files: paths.enumerated().map { DuplicateFile(id: $0 + 1, path: $1, mtime: day) })
    }

    func testNoCopyGoesWhenTheOneToKeepIsGoneOrChanged() async throws {
        let done = #"{"moved": ["_to_delete/b"], "failed": []}"#
        for (files, why) in [([2: Int64(10)], "“a” isn't there any more."), ([1: 11, 2: 10], "“a” has changed since OneNAS last read it.")] {
            let client = nas(files: files) { _ in (200, done) }
            let problem = await problem { _ = try await client.resolveDuplicates(same("a", "b"), keep: 1) }
            XCTAssertEqual(problem, why + " It's the one to keep, so the others stay where they are.")
            XCTAssertEqual(Told.asked.value.first, "/api/file/1")
            XCTAssertEqual(changes, ["/api/scan"])
        }
        let result = try await nas(files: [1: 10, 2: 10]) { _ in (200, done) }.resolveDuplicates(same("a", "b"), keep: 1)
        XCTAssertEqual(result.moved.count, 1)
        XCTAssertEqual(Told.asked.value, ["/api/file/1", "/api/items/1", "/api/file/2", "/api/duplicates/resolve", "/api/file/1", "/api/file/1"])
    }

    /// Damaged, it's still as big and as old as it was.
    func testADamagedCopyIsNotTheOneToKeep() async {
        let client = nas(files: [1: 10, 2: 10], damaged: [1]) { _ in (200, #"{"moved": [], "failed": []}"#) }
        let why = await problem { _ = try await client.resolveDuplicates(same("a", "b"), keep: 1) }
        XCTAssertEqual(why, "The bit-rot check found “a” changed without being saved, a sign of damage. It's the one to keep, so the others stay where they are.")
        XCTAssertFalse(changes.contains("/api/duplicates/resolve"))
    }

    /// 2 was edited over the network, and is as big as before. 4 was deleted.
    func testACopyThatHasChangedIsNotSetAside() async throws {
        let was = "Fri, 01 May 2026 12:00:00 GMT", client = nas(files: [1: 10, 2: 10, 3: 10], dates: [1: was, 2: "Fri, 01 May 2026 12:30:00 GMT", 3: was]) { _ in
            (200, #"{"moved": ["_to_delete/c"], "failed": []}"#)
        }
        let result = try await client.resolveDuplicates(same("a", "b", "c", "d", on: Dates.parse("2026-05-01T12:00:00.5+00:00")), keep: 1)
        XCTAssertEqual(Told.sent.value["/api/duplicates/resolve"]?.contains(#""remove_ids":[3]"#), true)
        XCTAssertEqual(result.failed.map(\.id), [2, 4])
        XCTAssertEqual(result.failed.first?.error, "“b” has changed since OneNAS last read it.")
    }

    func testCopiesThatWereOneFileArePutBack() async {
        let client = nas(files: [1: 10, 2: 10]) { request in
            guard request.url?.path == "/api/duplicates/resolve" else { return (200, #"{"restored": 1, "paths": ["b"]}"#) }
            Told.files.value = [:]
            return (200, #"{"moved": ["_to_delete/b"], "failed": []}"#)
        }
        let why = await problem { _ = try await client.resolveDuplicates(same("a", "b"), keep: 1) }
        XCTAssertEqual(why, "“a” turned out to be one file that OneNAS lists twice, not two copies. It's back where it was.")
        XCTAssertEqual(Told.sent.value["/api/trash/restore"], #"{"paths":["_to_delete\/b"]}"#)
    }

    /// The answer never came, and the NAS did it all the same. When a went along with b, that shows.
    func testCopiesThatWentWithoutAnAnswerAreLookedAfter() async {
        for isOne in [true, false] {
            let client = nas(files: [1: 10, 2: 10]) { request in
                switch request.url?.path {
                case "/api/duplicates/resolve":
                    Told.files.value = isOne ? [:] : [1: 10]
                    return (0, "")
                case "/api/moves": return (200, Self.history([2: "b"]))
                default: return (200, #"{"restored": 1, "paths": ["b"]}"#)
                }
            }
            let why = await problem { _ = try await client.resolveDuplicates(same("a", "b"), keep: 1) }
            XCTAssertEqual(why, isOne ? "“a” turned out to be one file that OneNAS lists twice, not two copies. It's back where it was."
                : "OneNAS took too long to answer. It may still be working on it, so look again in a while.")
            XCTAssertEqual(changes.contains("/api/trash/restore"), isOne)
        }
    }

    /// For a second the NAS says of a file that has just gone that it's there. It can't open it.
    func testAFileThatOnlySeemsToBeThereHasGone() async {
        let client = nas(files: [1: 10, 2: 10]) { request in
            guard request.url?.path == "/api/duplicates/resolve" else { return (200, #"{"restored": 1, "paths": ["b"]}"#) }
            Told.files.value = [:]
            Told.lingering.value = [1: .now.addingTimeInterval(1)]
            return (200, #"{"moved": ["_to_delete/b"], "failed": []}"#)
        }
        let why = await problem { _ = try await client.resolveDuplicates(same("a", "b"), keep: 1) }
        XCTAssertEqual(why, "“a” turned out to be one file that OneNAS lists twice, not two copies. It's back where it was.")
        XCTAssertEqual(Told.sent.value["/api/trash/restore"], #"{"paths":["_to_delete\/b"]}"#)
    }

    /// Two folders that were found with three files in both. By now the NAS lists two of those.
    private let pair = DuplicatePair(a: "New", b: "Old", files: 3, bytes: 30, aFiles: 3, bFiles: 3, aInsideB: false, bInsideA: false)
    private static let shared = #"{"groups": [{"hash": "a", "copies": 2, "size": 10, "wasted": 10, "files": [{"id": 1, "path": "New/1"}, {"id": 11, "path": "Old/1"}]}, "#
        + #"{"hash": "b", "copies": 2, "size": 20, "wasted": 20, "files": [{"id": 2, "path": "New/2"}, {"id": 12, "path": "Old/2"}]}, "#
        + #"{"hash": "c", "copies": 2, "size": 30, "wasted": 30, "files": [{"id": 4, "path": "Old/4"}, {"id": 5, "path": "Old/Deep/4"}]}], "total_groups": 3, "total_wasted": 60}"#

    /// Set by set, each looked at by itself: 11 goes, 12's other copy is gone, and 4 is in one folder only.
    func testAFolderIsClearedOfWhatTheOtherStillHas() async {
        let client = nas(files: [1: 10, 11: 10, 12: 20, 4: 30, 5: 30]) { request in
            request.url?.path == "/api/duplicates" ? (200, Self.shared) : (200, #"{"moved": ["_to_delete/Old/1"], "failed": []}"#)
        }
        let (result, unlisted, trouble) = await client.resolveDuplicateFolders(pair, keep: "New", remove: "Old")
        XCTAssertNil(trouble)
        XCTAssertEqual(result.moved.count, 1)
        XCTAssertEqual(result.failed.map(\.id), [12])
        XCTAssertEqual(unlisted, 1, "The page had three")
        XCTAssertEqual(changes.filter { $0.hasPrefix("/api/duplicates/") }, ["/api/duplicates/resolve"])
        XCTAssertFalse(Told.asked.value.contains("/api/file/4"))
    }

    /// One folder that's in the share under two names. The first set shows it, and no other is touched.
    func testAFolderListedTwiceIsLeftAlone() async {
        let client = nas(files: [1: 10, 11: 10, 2: 20, 12: 20]) { request in
            switch request.url?.path {
            case "/api/duplicates": return (200, Self.shared)
            case "/api/duplicates/resolve":
                Told.files.value[1] = nil
                return (200, #"{"moved": ["_to_delete/Old/1"], "failed": []}"#)
            default: return (200, #"{"restored": 1, "paths": ["Old/1"]}"#)
            }
        }
        let (result, _, trouble) = await client.resolveDuplicateFolders(pair, keep: "New", remove: "Old")
        XCTAssertEqual(trouble as? Tidy.ListedTwice, Tidy.ListedTwice(name: "1", isBack: true))
        XCTAssertTrue(result.moved.isEmpty)
        XCTAssertEqual(changes, ["/api/duplicates?limit=500", "/api/duplicates/resolve", "/api/trash/restore"])
    }

    /// Two sets at once turn out to be one file each, and one of those can't be put back. That's the one
    /// to hear about.
    func testWhatIsStillInTheTrashIsSaidFirst() async {
        let sets = (1...3).map { n -> String in
            #"{"hash": "\#(n)", "copies": 2, "size": 10, "wasted": 10, "files": [{"id": \#(n), "path": "New/\#(n)"}, {"id": 1\#(n), "path": "Old/\#(n)"}]}"#
        }
        let list = #"{"groups": [\#(sets.joined(separator: ", "))], "total_groups": 3, "total_wasted": 30}"#
        let client = nas(files: [1: 10, 2: 10, 3: 10, 11: 10, 12: 10, 13: 10]) { request in
            switch request.url?.path {
            case "/api/duplicates": return (200, list)
            case "/api/duplicates/resolve":
                // 1 has a copy. 2 and 3 go along with theirs
                let sent = Told.sent.value["/api/duplicates/resolve"] ?? "", kept = (1...3).first { sent.contains(#""keep_id":\#($0)"#) } ?? 0
                if kept > 1 { Told.files.value[kept] = nil }
                return (200, #"{"moved": ["_to_delete/Old/\#(kept)"], "failed": []}"#)
            default:
                let isThree = Told.sent.value["/api/trash/restore"]?.contains("3") == true
                return isThree ? (500, #"{"detail": "No space left on device"}"#) : (200, #"{"restored": 1}"#)
            }
        }
        let (result, _, trouble) = await client.resolveDuplicateFolders(pair, keep: "New", remove: "Old")
        XCTAssertEqual(trouble as? Tidy.ListedTwice, Tidy.ListedTwice(name: "3", isBack: false))
        XCTAssertEqual(result.moved, ["_to_delete/Old/1"])
    }

    /// An ü can be written as one letter or as two. To Swift that's the same, and to the NAS they're
    /// two folders.
    func testFoldersWhoseNamesLookTheSameAreToldApart() async {
        let one = "M\u{fc}ller", two = "Mu\u{308}ller"
        let list = #"{"groups": [{"hash": "a", "copies": 2, "size": 10, "wasted": 10, "files": [{"id": 1, "path": "\#(one)/1"}, {"id": 2, "path": "\#(two)/1"}]}], "#
            + #""total_groups": 1, "total_wasted": 10}"#
        for (keep, remove, goes) in [(one, two, 2), (two, one, 1)] {
            let client = nas(files: [1: 10, 2: 10]) { request in
                request.url?.path == "/api/duplicates" ? (200, list) : (200, #"{"moved": ["_to_delete/1"], "failed": []}"#)
            }
            let both = DuplicatePair(a: one, b: two, files: 1, bytes: 10, aFiles: 1, bFiles: 1, aInsideB: true, bInsideA: true)
            let (result, _, _) = await client.resolveDuplicateFolders(both, keep: keep, remove: remove)
            XCTAssertEqual(result.moved.count, 1)
            XCTAssertEqual(Told.sent.value["/api/duplicates/resolve"]?.contains(#""remove_ids":[\#(goes)]"#), true)
        }
    }

    /// Copied in one go they all have one date, and none is the oldest.
    func testOnlyOneCopyIsTheOldest() {
        let day = Date(timeIntervalSince1970: 1_700_000_000)
        func why(_ keep: Tidy.Keep, _ ages: TimeInterval..., in folder: String = "Photos") -> String? {
            Tidy.pick(from: ages.enumerated().map { DuplicateFile(id: $0, path: "\(folder)/\($0).jpg", mtime: day.addingTimeInterval($1)) }, keep: keep)?.why
        }
        XCTAssertEqual(why(.oldest, 0, 100, 200), "The oldest")
        XCTAssertEqual(why(.oldest, 0, 0.6, 200), "One of the oldest")
        XCTAssertEqual(why(.oldest, 0, 0, 0), "As old as the others")
        XCTAssertEqual(why(.newest, 0, 200, 200), "One of the newest")
        XCTAssertEqual(why(.organized, 0, 100), "The oldest")
        XCTAssertEqual(why(.organized, 0, 0), "As old as the others")
    }

    /// Copies are all one size, so "The largest" always kept the oldest. It isn't offered, as on the
    /// web, and where an older NAS still has it kept it's the oldest that's meant.
    func testTheLargestCopyIsNotOfferedAndReadsAsTheOldest() throws {
        let field = try XCTUnwrap(Options.section("dupes")?.fields.first { $0.key == "dupes.keep" })
        guard case .pick(let choices) = field.kind else { return XCTFail("One of a few") }
        XCTAssertEqual(choices.map(\.value), ["organized", "oldest", "newest"])
        XCTAssertEqual(choices.map(\.words), ["The copy in a tidy folder", "The oldest", "The newest"])
        XCTAssertEqual(Tidy.Keep.allCases.map(\.title), choices.map(\.words))

        func config(_ ui: String) throws -> ServerConfig {
            try OneNASClient.decode(Data(#"""
            {"version": "0.23.4", "me": {"name": "Sam", "role": "owner", "owner": true}, "immich": false, "inbox": "Inbox",
             "categories": [], "thumb_exts": [], "ui": {\#(ui)}}
            """#.utf8))
        }
        // An older NAS still has it kept: Duplicates keeps the oldest, and the options say so
        let old = Tidy.Choices(try config(#""dupes.keep": "largest""#))
        XCTAssertEqual(old.keep, .oldest)
        XCTAssertEqual(old.keep.label, "the oldest copy")
        XCTAssertEqual(Options.chosen("largest", for: "dupes.keep"), "oldest")
        XCTAssertTrue(choices.contains { $0.value == Options.chosen("largest", for: "dupes.keep") })
        // The others are as they were, and so is a search's "Largest" first
        XCTAssertEqual(Tidy.Choices(try config(#""dupes.keep": "newest""#)).keep, .newest)
        XCTAssertEqual(Tidy.Choices(try config("")).keep, .organized)
        XCTAssertEqual(Tidy.Choices(try config(#""dupes.keep": "something new""#)).keep, .organized)
        XCTAssertEqual(Options.chosen("newest", for: "dupes.keep"), "newest")
        XCTAssertEqual(Options.chosen("largest", for: "search.sort"), "largest")
    }

    func testEmptyFilesAreNoCopies() {
        XCTAssertTrue(Tidy.counted([same("a", "b", size: 0)], without: []).isEmpty)
        XCTAssertEqual(Tidy.counted([same("a", "b")], without: []).count, 1)
    }

    // ---------------------------------------------------------------- one page at a time

    /// What one page is at, the others wait for, on the same NAS. Nobody waits for one thing in the
    /// Trash. What went wrong is there for whichever page is in sight.
    @MainActor
    func testWhatOnePageIsAtTheOthersWaitFor() async {
        let client = nas { _ in (200, "{}") }, other = nas { _ in (200, "{}") }
        let underway = Tidy.Underway(), mine = UUID(), yours = UUID()
        await underway.during("Moving…", by: mine, on: client) {
            XCTAssertEqual(underway.works(besides: yours, on: client).map(\.words), ["Moving…"])
            XCTAssertTrue(underway.works(besides: mine, on: client).isEmpty)
            XCTAssertTrue(underway.works(besides: yours, on: other).isEmpty)
            XCTAssertEqual(underway.works(on: client).count, 1)
            return "Full"
        }
        XCTAssertTrue(underway.works(on: client).isEmpty)
        XCTAssertEqual(underway.done(besides: yours), 1)
        XCTAssertEqual(underway.done(besides: mine), 0)
        XCTAssertEqual(underway.takeTrouble(on: client), "Full")
        XCTAssertNil(underway.takeTrouble(on: client))

        await underway.during("Putting back…", with: "_to_delete/a", by: mine, on: client) {
            XCTAssertTrue(underway.works(on: client).isEmpty)
            XCTAssertNotNil(underway.work(with: "_to_delete/a", on: client))
            XCTAssertFalse(underway.isIdle(on: client))
            return nil
        }
        XCTAssertTrue(underway.isIdle(on: client))
        XCTAssertFalse(underway.hasTrouble)
    }

    // ---------------------------------------------------------------- the Trash

    func testTheTrashShowsWhatAFileIs() {
        func icon(_ from: String, folder: Bool = false) -> String { TrashView.icon(TrashEntry(path: "_to_delete/\(from)", from: from, folder: folder, bytes: 0)) }
        XCTAssertEqual(icon("Trip/a.jpg"), "photo")
        XCTAssertEqual(icon("a.pdf"), "doc.richtext")
        XCTAssertEqual(icon("README"), "doc.text")
        XCTAssertEqual(icon("Site.old", folder: true), "folder")
    }

    func testPuttingBackSaysWhere() async throws {
        let client = nas { _ in (200, #"{"restored": 1, "paths": ["Tax/bill (2).pdf"]}"#) }
        let back = try await client.restore(["_to_delete/Tax/bill.pdf"])
        XCTAssertEqual(back, ["Tax/bill (2).pdf"])
    }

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
