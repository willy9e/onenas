import XCTest
@testable import OneNAS

/// The passwords made at the door, moving in, the system check's report, and what the Library shows
/// first. No server needed: the replies are made here.
final class DoorMoreTests: XCTestCase {
    /// Answers every request with the one reply it's given, and keeps what was asked.
    private final class Answering: URLProtocol {
        static let reply = Locked<(status: Int, body: String, cookie: String?)>((200, "", nil))
        static let asked = Locked<[URLRequest]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            Self.asked.value.append(request)
            let reply = Self.reply.value
            var fields = ["Content-Type": "application/json"]
            if let cookie = reply.cookie { fields["Set-Cookie"] = cookie }
            guard let url = request.url,
                  let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: fields) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func client(_ status: Int, _ body: String, cookie: String? = nil) -> OneNASClient {
        Answering.reply.value = (status, body, cookie)
        Answering.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Answering.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: nil, session: URLSession(configuration: setup))
    }

    private func problem(_ work: () async throws -> Void) async -> APIError? {
        do {
            try await work()
            return nil
        } catch {
            return error as? APIError
        }
    }

    private func decode<T: Decodable>(_ json: String) throws -> T {
        try OneNASClient.decoder.decode(T.self, from: Data(json.utf8))
    }

    // ---------------------------------------------------------------- the door

    /// The web page's rules for a new password, one after another.
    func testWhatIsWrongWithANewPassword() {
        XCTAssertEqual(NewPassword.weak("Harbor-7"), "4 more characters")
        XCTAssertEqual(NewPassword.weak("Harbor-7Low"), "1 more character")
        XCTAssertEqual(NewPassword.weak("aaaabbbbcccc"), "Use more different characters")
        XCTAssertEqual(NewPassword.weak("harborlantern"), "Mix upper and lower case, numbers and symbols, or use 16+ characters")
        XCTAssertNil(NewPassword.weak("Harbor-lantern"))            // three kinds
        XCTAssertNil(NewPassword.weak("harbor lantern low"))        // long enough for one kind
        XCTAssertEqual(NewPassword.trouble("harbor lantern low", again: "harbor lantern lo"), "The passwords don't match")
        XCTAssertNil(NewPassword.trouble("harbor lantern low", again: "harbor lantern low"))
    }

    func testWhatTheForgottenPasswordsDoorSays() throws {
        XCTAssertFalse(ForgotPasswordDoor.about(accounts: false).contains("owner"))
        XCTAssertTrue(ForgotPasswordDoor.about(accounts: true).contains("The owner can set a new one for anyone else."))
        let sent: ResetAsked = try decode(#"{"sent_to": "k•••@example.com", "needs_twofa": true}"#)
        XCTAssertEqual(sent.words, "A code is on its way to k•••@example.com. It works for 15 minutes; check spam if it isn't there in a minute.")
        XCTAssertEqual(sent.needsTwofa, true)
        // Nothing went anywhere, or it isn't said: the NAS's own words
        let quiet: ResetAsked = try decode(#"{"message": "If a recovery email is set up, a code is on its way."}"#)
        XCTAssertEqual(quiet.words, "If a recovery email is set up, a code is on its way.")
        // Somebody who has a code already asked for nothing
        XCTAssertNil(ResetAsked().words)
    }

    /// The session comes with the new password. A "no" at the door is about what was typed: nobody is
    /// signed in there, so it ends no session.
    func testAPasswordMadeAtTheDoorSignsIn() async throws {
        let new = client(200, #"{"ok": true}"#, cookie: "onenas_session=fresh; HttpOnly; Path=/; SameSite=strict")
        let session = try await new.createPassword("harbor lantern low")
        XCTAssertEqual(session, "fresh")
        XCTAssertEqual(Answering.asked.value.first?.url?.path, "/api/setup/password")
        let reset = try await new.resetPassword(code: "1234 5678", to: "harbor lantern low")
        XCTAssertEqual(reset, "fresh")
        XCTAssertEqual(Answering.asked.value.last?.url?.path, "/api/reset/finish")

        let second = client(401, #"{"detail": "Type the code from your authenticator app", "needs_twofa": true}"#)
        var why = await problem { _ = try await second.resetPassword(code: "1234 5678", to: "harbor lantern low") }
        XCTAssertEqual(why, .needsCode("Type the code from your authenticator app"))
        let wrong = client(401, #"{"detail": "That code isn't right"}"#)
        why = await problem { _ = try await wrong.resetPassword(code: "1", to: "harbor lantern low") }
        XCTAssertEqual(why, .wrongPassword("That code isn't right"))
        let made = client(409, #"{"detail": "A password is already set. Sign in instead."}"#)
        why = await problem { _ = try await made.createPassword("harbor lantern low") }
        XCTAssertEqual(why, .server(status: 409, message: "A password is already set. Sign in instead."))
        // Whatever says yes without a session isn't a OneNAS
        let other = client(200, "{}")
        why = await problem { _ = try await other.createPassword("harbor lantern low") }
        XCTAssertEqual(why, .notOneNAS)
    }

    // ---------------------------------------------------------------- moving in

    private func moving(_ status: String) throws -> MoveState {
        try decode(#"""
        {"online": true, "backups": [{"file": "onenas-2026-03-14-0300.dump", "day": "2026-03-14", "time": "03:00", "bytes": 1048576}],
         "status": \#(status), "waiting": true, "folders": [{"folder": "Photos", "files": 120, "found": 40}, {"folder": "", "files": 1, "found": 100},
         {"folder": "Old", "files": 7, "found": 0}], "found": 41, "here": ["Documents", "Pictures"], "uploaded": false, "data_root": "/data"}
        """#)
    }

    func testHowAMoveStands() throws {
        let done = try moving(#"{"state": "done", "message": "Restored", "items": 128, "at": "2026-03-14T03:05:00+00:00"}"#)
        XCTAssertFalse(done.isBusy)
        XCTAssertEqual(done.folders.map(MoveInView.words(for:)), ["120 files · about 40% here", "1 file · here", "7 files · not found"])
        XCTAssertEqual(MoveInView.startWords(found: done.found), "Start scanning anyway")
        XCTAssertEqual(MoveInView.startWords(found: 95), "They're here: start scanning")
        // In place, and still being looked over
        XCTAssertTrue(try moving(#"{"state": "swapped", "message": "Restored"}"#).isBusy)
        XCTAssertTrue(try moving(#"{"state": "running", "message": "Changing places", "items": 0}"#).isBusy)
        XCTAssertFalse(try moving("null").isBusy)
    }

    func testWhatABackupIsAskedForBy() {
        XCTAssertNil(MoveInView.Question.fetch.asked)
        XCTAssertEqual(MoveInView.Question.putBack("onenas-2026-03-14-0300.dump").asked, "onenas-2026-03-14-0300.dump")
        XCTAssertEqual(MoveInView.Question.restoreSent(name: "mine.dump").asked, "upload")
        XCTAssertTrue(MoveInView.Question.restoreSent(name: "mine.dump").text.contains("replaced by what's in mine.dump."))
        XCTAssertEqual(MoveInView.Question.undo.asked, "undo")
    }

    /// Any file can be picked. One that isn't a backup doesn't leave the iPhone.
    func testKnowsABackupByItsStart() async throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        for (name, text, expected) in [("a.dump", "PGDMP\u{1}\u{10}and so on", true), ("film.mp4", "ftypisom", false), ("nothing", "", false)] {
            let file = folder.appendingPathComponent(name)
            try Data(text.utf8).write(to: file)
            let isIt = await MoveInView.isBackup(file)
            XCTAssertEqual(isIt, expected, name)
        }
        let gone = await MoveInView.isBackup(folder.appendingPathComponent("gone"))
        XCTAssertNil(gone)
    }

    /// The backup holds every account, so it doesn't stay on the iPhone once nobody has a use for it.
    func testAFetchedBackupGoesWithItsHolder() throws {
        var copy: BackupCopy? = try BackupCopy(named: "onenas-2026-03-14-0300.dump")
        let file = try XCTUnwrap(copy?.file)
        XCTAssertEqual(file.lastPathComponent, "onenas-2026-03-14-0300.dump")
        try Data("PGDMP".utf8).write(to: file)
        copy = nil
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.deletingLastPathComponent().path))
    }

    func testWhereABackupIsFetched() async throws {
        let nas = client(200, #"{"url": "/api/move/file?ticket=a-b_c", "file": "onenas-2026-03-14-0300.dump"}"#)
        let backup = try await nas.backupToFetch(password: "harbor lantern low")
        XCTAssertEqual(backup.url.absoluteString, "http://nas:8484/api/move/file?ticket=a-b_c")
        XCTAssertEqual(backup.name, "onenas-2026-03-14-0300.dump")
        // The password isn't in any address
        XCTAssertNil(Answering.asked.value.first?.url?.query)
        XCTAssertEqual(Answering.asked.value.first?.httpMethod, "POST")
    }

    func testOnlyTheOwnerOfANewOneNASSetsItUp() throws {
        func config(owner: Bool, _ more: String) throws -> ServerConfig {
            try decode(#"{"version": "0.23.9", "me": {"name": "Kim", "role": "editor", "owner": \#(owner)}, "immich": false, "inbox": "Scans", "categories": [], "thumb_exts": []\#(more)}"#)
        }
        XCTAssertTrue(SetUpCard.isNew(try config(owner: true, #", "setup_done": false"#)))
        XCTAssertFalse(SetUpCard.isNew(try config(owner: true, #", "setup_done": true"#)))
        XCTAssertFalse(SetUpCard.isNew(try config(owner: false, #", "setup_done": false"#)))
        // One that doesn't say, and one that hasn't been heard of yet
        XCTAssertFalse(SetUpCard.isNew(try config(owner: true, "")))
        XCTAssertFalse(SetUpCard.isNew(nil))
    }

    // ---------------------------------------------------------------- the system check

    private let checks = #"""
    {"version": "0.23.9", "checks": [
     {"key": "db", "name": "Database", "icon": "folder", "state": "ok", "said": "Answers.", "fix": "", "link": null, "at": "2026-03-14T03:00:00+00:00", "seconds": 0.2},
     {"key": "ai", "name": "The AI", "icon": "ask", "state": "fail", "said": "No answer.", "fix": "Start it.", "link": "#/settings/ai", "at": "2026-03-14T03:00:01+00:00", "seconds": 12},
     {"key": "copy", "name": "Off-site copy", "icon": "cloud", "state": null, "said": "", "fix": "", "link": null, "at": null}]}
    """#

    func testTheReportOfTheCheck() throws {
        let checks: TimedChecks = try decode(checks)
        XCTAssertEqual(checks.took, ["db": 0.2, "ai": 12])
        XCTAssertEqual(CheckView.report(checks, found: [:], from: "An iPhone"), """
        OneNAS 0.23.9 system check
        An iPhone
        Works         Database: Answers. (0.2s)
        Doesn't work  The AI: No answer. (12s)
        Not checked   Off-site copy:\(" ")
        """)
        // Made again since: that one's time isn't known here
        var again = checks.all.checks[1]
        (again.state, again.said, again.at) = ("ok", "Answers now.", "2026-03-14T03:10:00+00:00")
        XCTAssertTrue(CheckView.report(checks, found: ["ai": again], from: "An iPhone").contains("\nWorks         The AI: Answers now.\n"))
    }

    /// What Status has a card for is a page away from here.
    func testWhereACheckIsPutRight() {
        func check(_ state: String?, _ link: String?) -> CheckRow {
            CheckRow(key: "x", name: "Backups", icon: "cloud", state: state, said: "", fix: "", link: link, at: nil)
        }
        XCTAssertEqual(CheckView.way(from: check("warn", "#/settings/backups")), Page.status.route)
        XCTAssertNil(CheckView.way(from: check("ok", "#/settings/backups")))
        XCTAssertNil(CheckView.way(from: check(nil, "#/settings/backups")))
        XCTAssertNil(CheckView.way(from: check("fail", nil)))
    }

    // ---------------------------------------------------------------- the Library

    /// "Author" and "Rating" are only on some shelves, and the NAS doesn't keep them.
    func testTheOrderOfAShelf() {
        XCTAssertEqual(LibraryListView.order(picked: nil, saved: "added", on: "movies"), "added")
        XCTAssertEqual(LibraryListView.order(picked: "rating", saved: "added", on: "movies"), "rating")
        XCTAssertEqual(LibraryListView.order(picked: "author", saved: "year", on: "movies"), "year")
        XCTAssertEqual(LibraryListView.order(picked: nil, saved: "rating", on: "books"), "title")
        for tab in LibraryTab.shelves {
            XCTAssertEqual(LibraryListView.sorts(for: tab.rawValue).map(\.key).filter(LibraryListView.isKept), ["title", "added", "year"], tab.rawValue)
        }
    }

    func testTheLibrarysFirstPage() throws {
        let shelves = #""counts": {"movies": 0, "shows": 0, "books": 2, "audiobooks": 0}, "recent": {}, "waiting": 3, "going": []"#
        let front: LibraryFront = try decode("{\(shelves), \"tmdb\": true}")
        XCTAssertTrue(front.tmdb)
        XCTAssertEqual(front.library.waiting, 3)
        XCTAssertFalse(front.library.counts.isEmpty)
        let older: LibraryFront = try decode("{\(shelves)}")
        XCTAssertFalse(older.tmdb)
        XCTAssertEqual(LibraryView.waiting(1), "1 more file is being sorted. They show up here as they're done.")
        XCTAssertEqual(LibraryView.waiting(12), "12 more files are being sorted. They show up here as they're done.")
        XCTAssertEqual(LibraryTab(option: .text("shows")), .shows)
        XCTAssertNil(LibraryTab(option: .text("comics")))
    }

    func testCarryingOn() async throws {
        let next = LibGoing(id: 2, kind: "episode", grp: "t", title: "Low Water", series: "Tidewater", season: 1, episode: 2, author: nil, position: 0, duration: 20)
        XCTAssertEqual(next.startWords, "Play the next episode of Tidewater")
        let begun = LibGoing(id: 3, kind: "movie", grp: "m", title: "Harbor Story", series: nil, season: nil, episode: nil, author: nil, position: 4740, duration: 6000)
        XCTAssertEqual(begun.startWords, "Carry on with Harbor Story")
        let nas = client(200, #"{"ok": true}"#)
        try await nas.forgetPlace(3)
        XCTAssertEqual(Answering.asked.value.first?.url?.path, "/api/library/progress/3")
        XCTAssertEqual(Answering.asked.value.first?.httpMethod, "PUT")
    }
}
