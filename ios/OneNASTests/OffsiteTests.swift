import SwiftUI
import XCTest
@testable import OneNAS

/// The copies kept off-site and the settings file: what each call sends to the NAS, and what the pages
/// say of what comes back. No server needed: the replies are made here.
final class OffsiteTests: XCTestCase {
    /// Answers each request as it's told to, or not at all, and keeps what was asked and what came with it.
    private final class Told: URLProtocol {
        struct Reply: Sendable {
            var status = 200
            var body: String
            var headers: [String: String] = [:]
        }

        /// By what's asked, as it's kept: "POST /api/offsite/send".
        static let answer = Locked<@Sendable (String) -> Reply?>({ _ in nil })
        static let got = Locked<[(what: String, body: String)]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let what = (request.httpMethod ?? "GET") + " " + url.path
            Self.got.value.append((what, Self.body(of: request)))
            guard let reply = Self.answer.value(what),
                  let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1",
                                             headerFields: reply.headers.merging(["Content-Type": "application/json"]) { given, _ in given }) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        /// iOS hands a request's body on as a stream.
        private static func body(of request: URLRequest) -> String {
            guard let stream = request.httpBodyStream else { return request.httpBody.map { String(decoding: $0, as: UTF8.self) } ?? "" }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return String(decoding: all, as: UTF8.self)
        }
    }

    private func nas(_ answer: @escaping @Sendable (String) -> Told.Reply?) -> OneNASClient {
        Told.answer.value = answer
        Told.got.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://offsite.test:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private static let ok = Told.Reply(body: #"{"ok": true}"#)
    private static let health = Told.Reply(body: #"{"ok": true, "version": "0.24.0"}"#)
    /// What a OneNAS from before these pages says at their addresses.
    private static let unknown = Told.Reply(status: 404, body: #"{"detail": "Not Found"}"#)

    private static func refusal(_ status: Int, _ words: String) -> Told.Reply {
        Told.Reply(status: status, body: #"{"detail": "\#(words)"}"#)
    }

    /// What the NAS was asked, in order, but for whether it's there.
    private var asked: [String] { Told.got.value.map(\.what).filter { $0 != "GET /api/health" } }

    /// What went with the last request of a kind, read back: in whatever order its parts were written.
    private func sent(with what: String, _ line: UInt = #line) throws -> NSDictionary {
        let request = try XCTUnwrap(Told.got.value.last { $0.what == what }, "Never asked: \(what)", line: line)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(request.body.utf8)) as? NSDictionary, line: line)
    }

    /// The NAS turns it down, and what's thrown says why in its words: that's what the page then shows.
    private func refused(_ words: String, _ line: UInt = #line, _ work: () async throws -> Void) async {
        do {
            try await work()
            XCTFail("It went through", line: line)
        } catch {
            XCTAssertEqual(error.localizedDescription, words, line: line)
        }
    }

    private func decoded<T: Decodable>(_ json: String) throws -> T {
        try OneNASClient.decoder.decode(T.self, from: Data(json.utf8))
    }

    /// A page's state, where a test can hand it to what loads it.
    @MainActor private final class Kept<Value> {
        var value: Value

        init(_ value: Value) { self.value = value }

        var binding: Binding<Value> { Binding(get: { self.value }, set: { self.value = $0 }) }
    }

    // ---------------------------------------------------------------- off-site backup

    private static let backupSent = #"""
        {"configured": true, "kind": "s3", "status": {"state": "done", "message": "Sent onenas-2026-12-23.dump in 12 s",
         "at": "2026-12-23T03:01:10+00:00", "file": "onenas-2026-12-23.dump", "bytes": 1048576, "kept": 14}, "last": "2026-12-23",
         "kinds": {"s3": "S3-compatible storage (Backblaze B2, Wasabi, Amazon S3, Cloudflare R2, MinIO)", "sftp": "Another computer or NAS over SFTP"},
         "newest_local": "onenas-2026-12-23.dump"}
        """#

    func testHowLastNightsBackupWentIsAskedOnceAndSaid() async throws {
        let client = nas { $0 == "GET /api/offsite" ? Told.Reply(body: Self.backupSent) : nil }
        let got = try await client.offsite()
        let off = try XCTUnwrap(got)
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/offsite"])
        XCTAssertEqual(off.configured, true)
        XCTAssertEqual(off.newestLocal, "onenas-2026-12-23.dump")
        XCTAssertEqual(OffsiteBackupView.place(off), "S3-compatible storage (Backblaze B2, Wasabi, Amazon S3, Cloudflare R2, MinIO)")
        let status = try XCTUnwrap(off.status)
        XCTAssertEqual(Offsite.Stage(status.state), .done)
        XCTAssertEqual(Offsite.Stage(status.state).standing, .good)
        XCTAssertEqual(status.message, "Sent onenas-2026-12-23.dump in 12 s")
        let when = try XCTUnwrap(Offsite.when(status.at))
        XCTAssertEqual(OffsiteBackupView.details(status), "\(when) · 14 kept there")
        // VoiceOver has no tick to go by
        XCTAssertEqual(Offsite.spoken(.done, "Sent onenas-2026-12-23.dump in 12 s", "\(when) · 14 kept there"),
                       "Done. Sent onenas-2026-12-23.dump in 12 s. \(when) · 14 kept there")
    }

    func testABackupThatFailedOrIsOnItsWayOrNeverWentIsToldApart() throws {
        let failed: OffsiteState = try decoded(#"""
            {"configured": true, "kind": "sftp", "status": {"state": "failed", "message": "Couldn't reach that address", "at": "2026-12-23T03:01:10+00:00",
             "file": "onenas-2026-12-23.dump"}, "last": "2026-12-22", "newest_local": "onenas-2026-12-23.dump"}
            """#)
        let status = try XCTUnwrap(failed.status)
        XCTAssertEqual(Offsite.Stage(status.state), .failed)
        XCTAssertEqual(Offsite.Stage(status.state).standing, .critical)
        // Nothing is kept there that it knows of, and nothing is said of that
        XCTAssertEqual(OffsiteBackupView.details(status), Offsite.when("2026-12-23T03:01:10+00:00"))
        XCTAssertEqual(Offsite.spoken(.failed, "Couldn't reach that address", ""), "Failed. Couldn't reach that address")
        // A NAS that doesn't name the kinds of place still says which it is
        XCTAssertEqual(OffsiteBackupView.place(failed), "sftp")

        let running: OffsiteState = try decoded(#"{"configured": true, "kind": "s3", "status": {"state": "running", "message": "Sending onenas-2026-12-24.dump", "at": "2026-12-24T03:01:00+00:00"}}"#)
        XCTAssertEqual(Offsite.Stage(running.status?.state), .running)
        XCTAssertEqual(Offsite.spoken(.running, "Sending onenas-2026-12-24.dump", ""), "Under way. Sending onenas-2026-12-24.dump")

        // Set up, and nothing sent yet: no backup to send either
        let fresh: OffsiteState = try decoded(#"{"configured": true, "kind": "s3", "status": null, "last": null, "kinds": {"s3": "S3"}, "newest_local": null}"#)
        XCTAssertNil(fresh.status)
        XCTAssertNil(fresh.newestLocal)
        XCTAssertEqual(OffsiteBackupView.place(fresh), "S3")

        // Not set up, and an answer with nothing in it: the page says what to set up, and has no buttons
        let off: OffsiteState = try decoded(#"{"configured": false, "kind": "", "status": null, "kinds": {"s3": "S3", "sftp": "SFTP"}, "newest_local": null}"#)
        XCTAssertNotEqual(off.configured, true)
        XCTAssertNil(OffsiteBackupView.place(off))
        let empty: OffsiteState = try decoded("{}")
        XCTAssertNotEqual(empty.configured, true)
        XCTAssertNil(empty.status)
        XCTAssertEqual(OffsiteBackupView.unready.title, "Off-site backup isn't set up")
        XCTAssertEqual(OffsiteBackupView.unready.text, "Fill in where to send backups, and a passphrase of at least 10 characters.")
        // A word for how it stands that only a newer NAS has
        XCTAssertEqual(Offsite.Stage("paused"), .other)
        XCTAssertEqual(Offsite.spoken(.other, "Paused for now", ""), "Paused for now")
    }

    @MainActor func testAnOlderNASAndAnotherAccountGetPlainWordsAndNoErrorPage() async throws {
        let old = nas { _ in Self.unknown }
        let backup = try await Offsite.found { try await old.offsite() }
        let files = try await Offsite.found { try await old.filesOffsite() }
        XCTAssertEqual(backup, .shut(.tooOld))
        XCTAssertEqual(files, .shut(.tooOld))
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/offsite", "GET /api/offsite/files"])
        XCTAssertEqual(Offsite.Shut.tooOld.title, "Your OneNAS doesn't have this yet")
        XCTAssertEqual(Offsite.Shut.tooOld.text, "It comes with an update.")

        let other = nas { _ in Self.refusal(403, "Your account can't do that. Ask the owner.") }
        let turnedAway = try await Offsite.found { try await other.offsite() }
        XCTAssertEqual(turnedAway, .shut(.notOwner))
        XCTAssertEqual(Offsite.Shut.notOwner.title, "For the owner")
        XCTAssertEqual(Offsite.Shut.notOwner.text, "Your account can't open this page. Ask the owner.")

        // Once the NAS has said who this is, it isn't even asked
        XCTAssertEqual(Offsite.Shut.before(asking: Me(name: "ann", role: "editor", owner: false)), .notOwner)
        XCTAssertNil(Offsite.Shut.before(asking: Me(name: "", role: "owner", owner: true)))
        XCTAssertNil(Offsite.Shut.before(asking: nil))

        // Anything else is a fault like any other, with a way to try again
        let broken = nas { _ in Told.Reply(status: 500, body: "") }
        do {
            _ = try await Offsite.found { try await broken.offsite() }
            XCTFail("A NAS in trouble isn't a page that's shut")
        } catch {
            XCTAssertEqual(error as? APIError, .server(status: 500, message: "OneNAS had a problem (500)."))
        }
    }

    @MainActor func testWhatThePageLoadsLandsInItsState() async {
        let session = Session(signedInTo: nas { what in
            switch what {
            case "GET /api/health": Self.health
            case "GET /api/offsite": Told.Reply(body: Self.backupSent)
            case "GET /api/offsite/files": Self.unknown
            default: Told.Reply(status: 500, body: "")
            }
        })
        let backup = Kept<Loaded<Offsite.Found<OffsiteState>>>(.waiting), files = Kept<Loaded<Offsite.Found<FilesOffsite>>>(.waiting)
        let round = Kept(Round())
        await session.loadOwners(backup.binding, round: round.binding) { try await $0.offsite() }
        await session.loadOwners(files.binding, round: round.binding) { try await $0.filesOffsite() }
        XCTAssertEqual(backup.value.value?.value?.status?.kept, 14)
        XCTAssertEqual(files.value.value, .shut(.tooOld))
    }

    func testTryingTheStorageAndSendingNowAskTheNAS() async throws {
        let client = nas { _ in Self.ok }
        try await client.testOffsite()
        try await client.sendBackupOffsite()
        XCTAssertEqual(asked, ["POST /api/offsite/test", "POST /api/offsite/send"])
        XCTAssertEqual(Told.got.value.map(\.body), ["{}", "{}"])
        XCTAssertEqual(OffsiteBackupView.works, "It works: OneNAS wrote, read back and deleted a test file there, encrypted.")
        XCTAssertEqual(OffsiteBackupView.sendingNow, "Sending. This page shows how it went when it's done.")
    }

    func testWhyTheStorageDidntWorkIsSaidInTheNASsWords() async {
        let client = nas { what in
            switch what {
            case "POST /api/offsite/test": Self.refusal(400, "That bucket doesn't exist")
            case "POST /api/offsite/send": Self.refusal(400, "There's no backup to send yet")
            default: nil
            }
        }
        await refused("That bucket doesn't exist") { try await client.testOffsite() }
        await refused("There's no backup to send yet") { try await client.sendBackupOffsite() }
    }

    /// After "send now" and "copy now" the NAS answers before it has begun.
    func testThePageLooksAgainOnlyUntilTheNASHasNewsOrPlainlyHasNone() {
        let before = OffsiteState.Status(state: "done", message: "Sent a.dump in 3 s", at: "2026-12-23T03:01:10+00:00", kept: 3)
        let waiting = Offsite.Expecting(before: before)
        XCTAssertNil(waiting.after(OffsiteState.Status(state: "running", message: "Sending b.dump", at: "2026-12-24T09:00:00+00:00")))
        XCTAssertNil(waiting.after(nil))
        var still: Offsite.Expecting<OffsiteState.Status>? = waiting
        var looks = 0
        while let now = still, looks < 100 {
            still = now.after(before)
            looks += 1
        }
        XCTAssertEqual(looks, Offsite.Expecting<OffsiteState.Status>.most)
        // Nothing was ever sent, and still nothing is: that's no news either
        XCTAssertNotNil(Offsite.Expecting<OffsiteState.Status>(before: nil).after(nil))
    }

    /// A OneNAS that has the page, and not yet what a button on it asks for.
    func testWhatAnOlderNASCantDoYetIsSaidInWordsAPersonCanUse() async {
        let old = nas { _ in Self.unknown }
        var why: String?
        do {
            try await old.sendBackupOffsite()
        } catch {
            why = error.localizedDescription
        }
        XCTAssertEqual(why, "Not Found")
        XCTAssertEqual(Offsite.plain(why), "Your OneNAS doesn't have this yet. It comes with an update.")
        XCTAssertEqual(Offsite.plain("That bucket doesn't exist"), "That bucket doesn't exist")
        XCTAssertNil(Offsite.plain(nil))
    }

    /// The app opens each of the three pages by itself, with nothing to hand to it.
    @MainActor func testEachPageIsMadeWithNothingHandedToIt() {
        _ = OffsiteBackupView()
        _ = OffsiteFilesView()
        _ = SettingsFileView()
    }

    // ---------------------------------------------------------------- your files off-site

    private static let copied = #"""
        {"configured": true, "destination_ready": true, "folders": ["Documents", "Photos/Family", "Taxes"], "missing": ["Taxes"], "days": 30,
         "status": {"state": "done", "message": "Copied 2 folders in 41 s", "at": "2026-12-24T03:12:40+00:00", "folders": ["Documents", "Photos/Family"],
                    "versions_removed": 1, "check": {"ok": true, "checked": 3, "bad": []},
                    "restored": {"folder": "Documents", "night": "current", "to": "_restored/2026-12-23 2114 current/Documents", "ok": true}}}
        """#

    func testHowTheFoldersWereCopiedIsAskedOnceAndSaid() async throws {
        let client = nas { $0 == "GET /api/offsite/files" ? Told.Reply(body: Self.copied) : nil }
        let got = try await client.filesOffsite()
        let off = try XCTUnwrap(got)
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/offsite/files"])
        XCTAssertEqual(off.configured, true)
        XCTAssertEqual(off.destinationReady, true)
        XCTAssertEqual(off.folders, ["Documents", "Photos/Family", "Taxes"])
        XCTAssertEqual(OffsiteFilesView.missing(off.missing ?? []), "Not on the NAS: Taxes")
        XCTAssertEqual(OffsiteFilesView.missing(["a", "b"]), "Not on the NAS: a, b")
        XCTAssertNil(OffsiteFilesView.missing([]))
        XCTAssertEqual(off.days, 30)
        let status = try XCTUnwrap(off.status)
        XCTAssertEqual(Offsite.Stage(status.state), .done)
        let when = try XCTUnwrap(Offsite.when(status.at))
        XCTAssertEqual(OffsiteFilesView.details(status), "\(when) · 3 files read back and matched")
        XCTAssertEqual(OffsiteFilesView.words(for: try XCTUnwrap(status.restored)), "Put back Documents into _restored/2026-12-23 2114 current/Documents")
    }

    func testEveryWayACopyCanStandHasItsWords() throws {
        // One file was read back, and it wasn't the same
        let bad: FilesOffsite.Status = try decoded(#"""
            {"state": "failed", "message": "Copied 1 folder in 9 s, but 1 file(s) read back differently: Documents/a.pdf", "at": "2026-12-24T03:12:40+00:00",
             "folders": ["Documents"], "check": {"ok": false, "checked": 1, "bad": ["Documents/a.pdf"]}}
            """#)
        XCTAssertEqual(Offsite.Stage(bad.state), .failed)
        XCTAssertEqual(OffsiteFilesView.checked(try XCTUnwrap(bad.check)), "1 file read back and didn't match")
        XCTAssertEqual(OffsiteFilesView.checked(FilesOffsite.Check(ok: true, checked: 0)), "0 files read back and matched")

        // Still at it: nothing was read back yet
        let running: FilesOffsite.Status = try decoded(#"{"state": "running", "message": "Copying Photos/Family (2 of 2)", "at": "2026-12-24T03:12:40+00:00", "folders": ["Documents", "Photos/Family"]}"#)
        XCTAssertEqual(Offsite.Stage(running.state), .running)
        XCTAssertEqual(OffsiteFilesView.details(running), Offsite.when(running.at))

        // Waiting for the owner's word, in the NAS's own: VoiceOver doesn't say "on hold" twice
        let words = "On hold: a lot of files changed at once. Say it's fine on What changed, and it carries on."
        let held: FilesOffsite.Status = try decoded(#"{"state": "held", "message": "\#(words)", "at": "2026-12-24T03:12:40+00:00", "folders": ["Documents"]}"#)
        XCTAssertEqual(Offsite.Stage(held.state), .held)
        XCTAssertEqual(Offsite.Stage(held.state).standing, .caution)
        XCTAssertEqual(Offsite.spoken(.held, held.message ?? "", ""), words)

        // A folder that couldn't be put back
        let lost: FilesOffsite.Status = try decoded(#"""
            {"state": "done", "message": "Copied 2 folders in 41 s", "at": "2026-12-24T09:40:00+00:00",
             "restored": {"folder": "Taxes", "night": "2026-12-20", "ok": false, "error": "directory not found"}}
            """#)
        XCTAssertEqual(OffsiteFilesView.words(for: try XCTUnwrap(lost.restored)), "Putting back Taxes failed: directory not found")
        XCTAssertEqual(OffsiteFilesView.words(for: FilesOffsite.Restored(folder: "Taxes", night: "current", ok: false)), "Putting back Taxes failed")

        // One put back before anything was ever copied: the NAS has no more to tell than that
        let only: FilesOffsite.Status = try decoded(#"{"at": "2026-12-24T09:40:00+00:00", "restored": {"folder": "Documents", "night": "current", "to": "_restored/x/Documents", "ok": true}}"#)
        XCTAssertEqual(Offsite.Stage(only.state), .other)
        XCTAssertNil(only.message)
        XCTAssertEqual(OffsiteFilesView.words(for: try XCTUnwrap(only.restored)), "Put back Documents into _restored/x/Documents")
    }

    func testWhatIsntSetUpYetSaysWhatToSetUpFirst() throws {
        // Nowhere to send anything: Off-site copy comes first
        let nowhere: FilesOffsite = try decoded(#"{"configured": false, "destination_ready": false, "folders": [], "missing": [], "days": 30, "status": null}"#)
        XCTAssertEqual(nowhere.destinationReady, false)
        XCTAssertEqual(OffsiteFilesView.unready, "Set up Off-site copy first (where copies go, and a passphrase). Then choose folders to send there too.")
        // Somewhere to send them, and no folders chosen: no buttons that the NAS would refuse
        let none: FilesOffsite = try decoded(#"{"configured": false, "destination_ready": true, "folders": [], "missing": [], "days": 30, "status": null}"#)
        XCTAssertNotEqual(none.configured, true)
        XCTAssertEqual(none.folders, [])
        // An answer with nothing in it is taken as nothing set up, and not as a fault
        let empty: FilesOffsite = try decoded("{}")
        XCTAssertNotEqual(empty.configured, true)
        XCTAssertNil(empty.status)
    }

    func testTheNightsToGoBackToAreAskedForAndNamed() async throws {
        let client = nas { $0 == "GET /api/offsite/files/versions" ? Told.Reply(body: #"{"nights": ["2026-12-23", "2026-12-20"]}"#) : nil }
        let nights = try await client.offsiteNights()
        XCTAssertEqual(nights, ["2026-12-23", "2026-12-20"])
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/offsite/files/versions"])
        XCTAssertEqual(OffsiteFilesView.night("current"), "Last night (the latest copy)")
        let day = try XCTUnwrap(Dates.day("2026-12-20")).asDay
        XCTAssertEqual(OffsiteFilesView.night("2026-12-20"), "Changed or deleted on \(day)")
        XCTAssertEqual(OffsiteFilesView.night("someday"), "Changed or deleted on someday")

        // None are kept, or the storage didn't tell the NAS: the latest copy is still there to choose
        let none = nas { _ in Told.Reply(body: #"{"nights": []}"#) }
        let kept = try await none.offsiteNights()
        XCTAssertEqual(kept, [])
        let silent = nas { _ in Told.Reply(body: "{}") }
        let unsaid = try await silent.offsiteNights()
        XCTAssertEqual(unsaid, [])

        let unready = nas { _ in Self.refusal(400, "Off-site copies of your files aren't set up") }
        await refused("Off-site copies of your files aren't set up") { _ = try await unready.offsiteNights() }
    }

    func testCopyingNowAndPuttingAFolderBackAskTheNAS() async throws {
        let client = nas { what in
            switch what {
            case "POST /api/offsite/files/run": Self.ok
            case "POST /api/offsite/files/restore": Told.Reply(body: #"{"ok": true, "to": "_restored/2026-12-24 0915 2026-12-20/Photos/Family"}"#)
            default: nil
            }
        }
        try await client.copyFilesOffsite()
        XCTAssertEqual(Told.got.value.map(\.body), ["{}"])
        let to = try await client.putBack(folder: "Photos/Family", night: "2026-12-20")
        XCTAssertEqual(asked, ["POST /api/offsite/files/run", "POST /api/offsite/files/restore"])
        XCTAssertEqual(try sent(with: "POST /api/offsite/files/restore"), ["folder": "Photos/Family", "night": "2026-12-20"])
        XCTAssertEqual(to, "_restored/2026-12-24 0915 2026-12-20/Photos/Family")
        XCTAssertEqual(OffsiteFilesView.words(began: to), "Putting it back into _restored/2026-12-24 0915 2026-12-20/Photos/Family. Big folders take a while.")
        XCTAssertEqual(OffsiteFilesView.words(began: ""), "Putting it back. Big folders take a while.")
        XCTAssertEqual(OffsiteFilesView.copying, "Copying in the background. It's on this page when it's done.")
        XCTAssertEqual(OffsiteFilesView.intoRestored, "It's copied into _restored on the NAS; nothing of yours is overwritten. Take what you need from there.")
    }

    /// A volume that may be another disk under the same name: only the owner knows whether what was
    /// copied of it before may go.
    func testTheOldFilesOfAVolumeMayGoWhenTheOwnerSaysSo() async throws {
        let one: FilesOffsite = try decoded(#"{"configured": true, "days": 30, "other_disk": ["volume2"], "status": {"state": "failed", "message": "It didn't answer"}}"#)
        XCTAssertEqual(one.otherDisk, ["volume2"])
        XCTAssertEqual(OffsiteFilesView.otherDisk(["volume2"], in: one.status),
                       "volume2 may be another disk now: when OneNAS looked, not all of what was copied of it before was on it. "
                       + "So nothing is cleared out of its copy, and what's there now is added to it.")
        XCTAssertTrue(OffsiteFilesView.otherDisk(["volume2", "volume3"], in: nil).hasPrefix("volume2, volume3 may be other disks now"))
        // After a copy that went well the NAS has said all that in its own words
        XCTAssertEqual(OffsiteFilesView.otherDisk(["volume2"], in: .init(state: "done", message: "Copied. volume2 may be another disk now")),
                       "Is volume2 another disk now, and is what was copied of it before not needed any more?")
        XCTAssertEqual(OffsiteFilesView.lettingGo(["volume2"]), "Let what isn't on volume2 any more go from the copy there?")
        XCTAssertTrue(OffsiteFilesView.whatGoes(keptFor: 30).contains("deleted files for 30 days, and is gone after that"))
        XCTAssertTrue(OffsiteFilesView.whatGoes(keptFor: 1).contains("deleted files for 1 day, and"))
        // A NAS that doesn't keep an eye on it says nothing
        let older: FilesOffsite = try decoded(#"{"configured": true, "status": null}"#)
        XCTAssertNil(older.otherDisk)

        let client = nas { what in what == "POST /api/offsite/files/follow" ? Self.ok : nil }
        try await client.letOldFilesGo(of: ["volume2"])
        XCTAssertEqual(asked, ["POST /api/offsite/files/follow"])
        XCTAssertEqual(Told.got.value.map(\.body), [#"{"volumes":["volume2"]}"#])
    }

    func testWhatTheNASWontCopyOrPutBackIsSaidInItsWords() async {
        let client = nas { what in
            switch what {
            case "POST /api/offsite/files/run": Self.refusal(400, "Choose folders and set up where off-site copies go first")
            case "POST /api/offsite/files/restore": Self.refusal(400, "Choose one of the folders copied off-site")
            default: nil
            }
        }
        await refused("Choose folders and set up where off-site copies go first") { try await client.copyFilesOffsite() }
        await refused("Choose one of the folders copied off-site") { _ = try await client.putBack(folder: "Elsewhere", night: "current") }
        let other = nas { _ in Self.refusal(403, "Only the owner can do that") }
        await refused("Only the owner can do that") { _ = try await other.putBack(folder: "Documents", night: "current") }
    }

    func testTheFolderToPutBackIsOneThatIsCopied() {
        XCTAssertEqual(OffsiteFilesView.folder("", among: ["Documents", "Photos"]), "Documents")
        XCTAssertEqual(OffsiteFilesView.folder("Photos", among: ["Documents", "Photos"]), "Photos")
        // Taken off the list in Settings while the choice was open
        XCTAssertEqual(OffsiteFilesView.folder("Gone", among: ["Documents"]), "Documents")
        XCTAssertEqual(OffsiteFilesView.folder("Gone", among: []), "")
    }

    @MainActor func testAFolderBeingPutBackIsKeptInMindUntilTheNASSaysHowItWent() {
        let me = nas { _ in nil }, book = Offsite.PutBacks()
        let earlier = FilesOffsite.Restored(folder: "Documents", night: "current", ok: true, to: "_restored/2026-12-23 2114 current/Documents")
        let one = Offsite.PutBack(folder: "Documents", night: "current", to: "_restored/2026-12-24 0915 current/Documents",
                                  before: earlier, beforeAt: "2026-12-23T21:20:00+00:00")
        book.began(one, for: me)
        XCTAssertEqual(book.underWay(for: me).map(\.to), ["_restored/2026-12-24 0915 current/Documents"])
        XCTAssertEqual(OffsiteFilesView.words(underWay: one), "Putting Documents back into _restored/2026-12-24 0915 current/Documents. Big folders take a while.")

        // What it said before, of the time before
        var status = FilesOffsite.Status(state: "done", message: "Copied 2 folders in 41 s", at: "2026-12-23T21:20:00+00:00", restored: earlier)
        XCTAssertEqual(book.heard(status, from: me), [])
        // That time's again, written down anew by something else
        status.at = "2026-12-24T09:16:00+00:00"
        XCTAssertEqual(book.heard(status, from: me), [])
        // A copy began meanwhile, which says nothing of folders put back
        status = FilesOffsite.Status(state: "running", message: "Copying Documents (1 of 2)", at: "2026-12-24T09:20:00+00:00")
        XCTAssertEqual(book.heard(status, from: me), [])
        // Another folder's
        status.restored = FilesOffsite.Restored(folder: "Photos", night: "current", ok: true, to: "_restored/2026-12-24 0916 current/Photos")
        XCTAssertEqual(book.heard(status, from: me), [])
        XCTAssertEqual(book.underWay(for: me).count, 1)

        // Somebody else signed in meanwhile: it isn't theirs to see, nor theirs to end
        let done = FilesOffsite.Restored(folder: "Documents", night: "current", ok: true, to: "_restored/2026-12-24 0915 current/Documents")
        status = FilesOffsite.Status(state: "done", message: "Copied 2 folders in 41 s", at: "2026-12-24T09:40:00+00:00", restored: done)
        let other = OneNASClient(base: URL(string: "http://offsite.test:8484")!, token: "xyz")
        XCTAssertEqual(book.underWay(for: other).count, 0)
        XCTAssertEqual(book.underWay(for: nil).count, 0)
        XCTAssertEqual(book.heard(status, from: other), [])
        XCTAssertEqual(book.underWay(for: me).count, 1)

        // This one's
        XCTAssertEqual(book.heard(status, from: me), [done])
        XCTAssertEqual(book.underWay(for: me).count, 0)
        XCTAssertEqual(OffsiteFilesView.words(for: done), "Put back Documents into _restored/2026-12-24 0915 current/Documents")
    }

    @MainActor func testOneThatFailedAndOneTheNASGaveUpOnAreLetGo() {
        let me = nas { _ in nil }, book = Offsite.PutBacks()
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        // The same folder had failed before, in the same words: that isn't word of this try
        let failed = FilesOffsite.Restored(folder: "Taxes", night: "2026-12-20", ok: false, error: "directory not found")
        let again = Offsite.PutBack(folder: "Taxes", night: "2026-12-20", to: "_restored/2026-12-24 0915 2026-12-20/Taxes",
                                    before: failed, beforeAt: "2026-12-24T09:00:00+00:00", since: start)
        book.began(again, for: me)
        XCTAssertEqual(book.heard(FilesOffsite.Status(at: "2026-12-24T09:00:00+00:00", restored: failed), from: me, now: start), [])
        // Written down again later: now it is
        XCTAssertEqual(book.heard(FilesOffsite.Status(at: "2026-12-24T09:16:00+00:00", restored: failed), from: me, now: start), [failed])
        XCTAssertEqual(book.underWay(for: me).count, 0)

        // Never heard of again: once the day the NAS gives it is over, it isn't waited for
        book.began(again, for: me)
        XCTAssertEqual(book.heard(nil, from: me, now: start + 3600), [])
        XCTAssertEqual(book.underWay(for: me).count, 1)
        XCTAssertEqual(book.heard(nil, from: me, now: start + Offsite.PutBack.longest + 1), [])
        XCTAssertEqual(book.underWay(for: me).count, 0)

        // A NAS that didn't say where it would put it: word of that folder and night is taken for it
        let somewhere = Offsite.PutBack(folder: "Documents", night: "current", to: "")
        let there = FilesOffsite.Restored(folder: "Documents", night: "current", ok: true, to: "_restored/x/Documents")
        XCTAssertEqual(somewhere.outcome(in: FilesOffsite.Status(at: "2026-12-24T09:16:00+00:00", restored: there)), there)
        XCTAssertNil(somewhere.outcome(in: FilesOffsite.Status(state: "done", message: "Copied 2 folders in 41 s")))
        XCTAssertEqual(OffsiteFilesView.words(underWay: somewhere), "Putting Documents back. Big folders take a while.")
    }

    /// The NAS says which folders it's putting back: also those asked for in a browser, or before the app
    /// was started again.
    @MainActor func testTheNASsOwnListOfFoldersBeingPutBackIsTheOneThatCounts() throws {
        let me = nas { _ in nil }, book = Offsite.PutBacks()
        let off = try OneNASClient.decoder.decode(FilesOffsite.self, from: Data(#"""
            {"status": {"state": "done", "message": "Copied 2 folders in 41 s", "at": "2026-12-24T03:12:00+00:00"},
             "putting_back": [{"folder": "Documents", "night": "current", "to": "_restored/1/Documents", "at": "2026-12-24T09:15:00+00:00"},
                              {"folder": "Photos", "night": "current", "to": "_restored/2/Photos", "at": "2026-12-24T09:16:00+00:00"}]}
            """#.utf8))
        let going = try XCTUnwrap(off.puttingBack)
        book.began(Offsite.PutBack(folder: "Photos", night: "current", to: "_restored/2/Photos"), for: me)
        XCTAssertEqual(book.heard(off.status, going: going, from: me), [])
        XCTAssertEqual(book.underWay(for: me).map(\.to), ["_restored/1/Documents", "_restored/2/Photos"])
        XCTAssertEqual(book.underWay(for: me).first?.since, Dates.parse("2026-12-24T09:15:00+00:00"))
        // Asked again, it stays what it was: the page doesn't draw it anew
        let before = book.underWay(for: me).map(\.id)
        XCTAssertEqual(book.heard(off.status, going: going, from: me), [])
        XCTAssertEqual(book.underWay(for: me).map(\.id), before)
        // Pressed twice, the NAS names the place of the one it's at
        book.began(Offsite.PutBack(folder: "Documents", night: "current", to: "_restored/1/Documents"), for: me)
        XCTAssertEqual(book.underWay(for: me).count, 2)

        // Both ended between two looks: word is only of the last, and neither stays
        let last = FilesOffsite.Restored(folder: "Photos", night: "current", ok: true, to: "_restored/2/Photos", at: "2026-12-24T09:40:00+00:00")
        var status = off.status
        status?.restored = last
        XCTAssertEqual(book.heard(status, going: [], from: me), [last])
        XCTAssertEqual(book.underWay(for: me).count, 0)
        XCTAssertEqual(book.heard(status, going: [], from: me), [], "it's said once")

        // Another sign-in sees what the NAS is at, and hears nothing of what it didn't know of
        let other = OneNASClient(base: URL(string: "http://offsite.test:8484")!, token: "xyz")
        XCTAssertEqual(book.heard(status, going: going, from: other), [])
        XCTAssertEqual(book.underWay(for: other).count, 2)
        XCTAssertEqual(book.underWay(for: me).count, 0)
    }

    // ---------------------------------------------------------------- the settings file

    private static let file = #"{"format": "onenas-settings", "version": 1, "onenas": "0.24.0", "made": "2026-12-24T09:15:00+00:00", "settings": {"trash_days": 30}, "rules": []}"#

    func testTheSettingsFileIsFetchedUnderTheNameTheNASGivesIt() async throws {
        let client = nas { what in
            what == "POST /api/config-backup/export"
                ? Told.Reply(body: Self.file, headers: ["Content-Disposition": #"attachment; filename="onenas-settings-2026-12-24.json""#]) : nil
        }
        let got = try await client.settingsFile()
        XCTAssertEqual(got.name, "onenas-settings-2026-12-24.json")
        XCTAssertEqual(String(decoding: got.data, as: UTF8.self), Self.file)
        // A file without passwords and keys needs no password, and none goes
        XCTAssertEqual(Told.got.value.map(\.what), ["POST /api/config-backup/export"])
        XCTAssertEqual(try sent(with: "POST /api/config-backup/export"), [:])
    }

    func testPasswordsAndKeysGoIntoTheFileOnlyWithThePasswordAndFromAOneNAS() async throws {
        let client = nas { what in
            switch what {
            case "GET /api/health": Self.health
            case "POST /api/config-backup/export": Told.Reply(body: Self.file)
            default: nil
            }
        }
        let got = try await client.settingsFile(passphrase: "correct horse", password: "hunter22")
        // No name came with it: the web's own for it then
        XCTAssertEqual(got.name, "onenas-settings.json")
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/health", "POST /api/config-backup/export"])
        XCTAssertEqual(try sent(with: "POST /api/config-backup/export"), ["passphrase": "correct horse", "password": "hunter22"])
    }

    func testThePasswordIsntSentToWhatIsntAOneNAS() async {
        let client = nas { what in
            what == "GET /api/health" ? Told.Reply(body: "<html>Sign in to the hotel's Wi-Fi</html>") : Told.Reply(body: Self.file)
        }
        do {
            _ = try await client.settingsFile(passphrase: "correct horse", password: "hunter22")
            XCTFail("It went to somebody else's device")
        } catch {
            XCTAssertEqual(error as? APIError, .notOneNAS)
        }
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/health"])
    }

    func testWhatComesInAFilesPlaceIsntKeptAsOne() async {
        let client = nas { _ in Self.ok }
        do {
            _ = try await client.settingsFile()
            XCTFail("That's no settings file")
        } catch {
            XCTAssertEqual(error as? APIError, .notOneNAS)
        }
    }

    func testWhyNoFileWasMadeIsSaidInTheNASsWords() async {
        let wrong = nas { $0 == "GET /api/health" ? Self.health : Self.refusal(403, "Your OneNAS password isn't right") }
        await refused("Your OneNAS password isn't right") { _ = try await wrong.settingsFile(passphrase: "correct horse", password: "nope") }
        let locked = nas { $0 == "GET /api/health" ? Self.health : Self.refusal(429, "Too many wrong passwords. Try again in 5 minute(s).") }
        await refused("Too many wrong passwords. Try again in 5 minute(s).") { _ = try await locked.settingsFile(passphrase: "correct horse", password: "nope") }
        let other = nas { _ in Self.refusal(403, "Your account can't do that. Ask the owner.") }
        await refused("Your account can't do that. Ask the owner.") { _ = try await other.settingsFile() }
        // A OneNAS from before settings files: the page then says that it comes with an update
        let old = nas { _ in Self.unknown }
        do {
            _ = try await old.settingsFile()
            XCTFail("It has none")
        } catch {
            XCTAssertEqual(error as? APIError, .notFound("Not Found"))
        }
    }

    func testAFileIsNamedAsTheReplySaysWhenThatIsAName() {
        XCTAssertEqual(OneNASClient.fileName(in: #"attachment; filename="onenas-settings-2026-12-24.json""#), "onenas-settings-2026-12-24.json")
        XCTAssertEqual(OneNASClient.fileName(in: nil), "onenas-settings.json")
        XCTAssertEqual(OneNASClient.fileName(in: "attachment"), "onenas-settings.json")
        XCTAssertEqual(OneNASClient.fileName(in: #"attachment; filename="""#), "onenas-settings.json")
        XCTAssertEqual(OneNASClient.fileName(in: #"attachment; filename="  ""#), "onenas-settings.json")
        // Nothing that would lead out of the folder it's kept in
        XCTAssertEqual(OneNASClient.fileName(in: #"attachment; filename="..""#), "onenas-settings.json")
        XCTAssertEqual(OneNASClient.fileName(in: #"attachment; filename="../../etc/passwd""#), ".. .. etc passwd")
    }

    func testAPassphraseForTheFileIsCheckedAsTheWebChecksIt() {
        let short = SettingsFileView.trouble(with: "short", again: "short")
        XCTAssertEqual(short?.words, "Use a passphrase of at least 8 characters")
        XCTAssertEqual(short?.field, .phrase)
        let other = SettingsFileView.trouble(with: "long enough", again: "long enoug")
        XCTAssertEqual(other?.words, "The passphrases don't match")
        XCTAssertEqual(other?.field, .again)
        XCTAssertNil(SettingsFileView.trouble(with: "long enough", again: "long enough")?.words)
        // Eight of anything, as the NAS counts them
        XCTAssertNil(SettingsFileView.trouble(with: "pässwörd", again: "pässwörd")?.words)
        XCTAssertEqual(SettingsFileView.trouble(with: "", again: "")?.field, .phrase)
        // No more than the NAS takes
        XCTAssertEqual(SettingsFileView.fitting(String(repeating: "a", count: 300)).count, 256)
        XCTAssertEqual(SettingsFileView.fitting("as typed"), "as typed")
    }

    func testWhatIsSaidOfAFileThatWasFetched() {
        XCTAssertEqual(SettingsFileView.note(handed: false), "Not saved yet. It goes when you leave this page.")
        XCTAssertEqual(SettingsFileView.note(handed: true), "Shared. The copy on this iPhone goes when you leave this page.")
        XCTAssertEqual(SettingsFileView.kept("Saved", hasSecrets: false), "Saved")
        XCTAssertEqual(SettingsFileView.kept("Saved", hasSecrets: true), "Saved. Keep the passphrase with it, somewhere else.")
        XCTAssertEqual(SettingsFileView.kept("Shared", hasSecrets: true), "Shared. Keep the passphrase with it, somewhere else.")
        // One that's nowhere else yet isn't let go of without a question
        XCTAssertEqual(SettingsFileView.unkept("a.json").question, "Remove a.json from this iPhone?")
        XCTAssertEqual(SettingsFileView.unkept("a.json").detail, "It hasn't been saved anywhere yet.")
    }

    func testAPickedFileIsReadUnlessItsTooBigOrCantBe() async throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }

        let file = folder.appendingPathComponent("onenas-settings.json")
        try Data(Self.file.utf8).write(to: file)
        let read = await SettingsFileView.text(of: file)
        XCTAssertEqual(read, .text(Self.file))

        let film = folder.appendingPathComponent("film.json")
        try Data(count: SettingsFileView.most + 1).write(to: film)
        let tooBig = await SettingsFileView.text(of: film)
        XCTAssertEqual(tooBig, .tooBig)
        XCTAssertEqual(SettingsFileView.tooBig, "That file is too big to be a OneNAS settings file")

        let gone = await SettingsFileView.text(of: folder.appendingPathComponent("nothing.json"))
        XCTAssertEqual(gone, .unreadable)

        // What isn't text still goes to the NAS, which says in its own words that it's no settings file
        let odd = folder.appendingPathComponent("odd.json")
        try Data([0xFF, 0xFE, 0x00, 0x7B]).write(to: odd)
        let handedOn = await SettingsFileView.text(of: odd)
        guard case .text = handedOn else { return XCTFail("It was held back") }
    }

    /// Some editors put a mark before a file's first letter when they save it. The web app's browser reads
    /// it away; sent along, it has the NAS say of a good settings file that it isn't JSON.
    func testAMarkBeforeAFilesFirstLetterIsntSentToTheNAS() async throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }

        let marked = folder.appendingPathComponent("onenas-settings.json")
        try (Data([0xEF, 0xBB, 0xBF]) + Data(Self.file.utf8)).write(to: marked)
        let read = await SettingsFileView.text(of: marked)
        XCTAssertEqual(read, .text(Self.file))

        // Only there: the same three bytes further on are a part of what the file says
        let within = folder.appendingPathComponent("within.json")
        try (Data(#"{"note": ""#.utf8) + Data([0xEF, 0xBB, 0xBF]) + Data(#""}"#.utf8)).write(to: within)
        let kept = await SettingsFileView.text(of: within)
        XCTAssertEqual(kept, .text("{\"note\": \"\u{FEFF}\"}"))
    }

    private static let plan = #"""
        {"made": "2026-12-20T09:15:00+00:00", "onenas": "0.24.0", "replace": false, "has_secrets": true, "secrets_opened": false,
         "settings": {"in_file": 34, "change": ["inbox_folder", "music_menu", "trash_days"], "skipped": ["old_setting"]},
         "rules": {"in_file": 12, "add": 3}, "saved_searches": {"in_file": 4, "add": 0}, "properties": {"in_file": 0, "add": 0},
         "playlists": {"in_file": 2, "add": 2}, "review_views": {"in_file": 1}, "play_positions": {"in_file": 0},
         "files_found": {"of": 40, "found": 12}, "browser": true}
        """#

    func testWhatLoadingAFileWouldChangeIsAskedAndSaidLineByLine() async throws {
        let client = nas { what in
            switch what {
            case "GET /api/health": Self.health
            case "POST /api/config-backup/preview": Told.Reply(body: Self.plan)
            default: nil
            }
        }
        let plan = try await client.settingsFilePlan(Self.file, replace: false)
        XCTAssertEqual(asked, ["POST /api/config-backup/preview"])
        XCTAssertEqual(try sent(with: "POST /api/config-backup/preview"), ["file": Self.file, "replace": false])
        XCTAssertEqual(SettingsFileView.rows(of: plan, replace: false), [
            .init(label: "Settings", inFile: "34", note: "3 will change, 1 not used here"),
            .init(label: "Filing rules", inFile: "12", note: "3 new"),
            .init(label: "Saved searches", inFile: "4", note: "already here"),
            .init(label: "Playlists", inFile: "2", note: "2 new"),
            .init(label: "Review views", inFile: "1", note: "added if missing"),
            .init(label: "Look and feel", inFile: "", note: "a browser's: not loaded here"),
        ])
        XCTAssertEqual(SettingsFileView.found(plan), "12 of 40 songs in playlists and audiobooks are on this NAS; the rest are skipped.")
        let made = try XCTUnwrap(Upkeep.dayTime(Upkeep.moment("2026-12-20T09:15:00+00:00"), inLine: true))
        XCTAssertEqual(SettingsFileView.summary(of: "onenas-settings.json", plan), "onenas-settings.json · made \(made) by OneNAS 0.24.0")
        // Locked, and not opened: the page asks for the file's passphrase, which may be left out
        XCTAssertEqual(plan.hasSecrets, true)
        XCTAssertEqual(plan.secretsOpened, false)
        XCTAssertEqual(SettingsFileView.lockedLabel, "This file has passwords and keys. Its passphrase, to load them too (optional):")
    }

    func testTheFilesPassphraseAndTheOtherWayToLoadItGoAlong() async throws {
        let opened = Self.plan.replacingOccurrences(of: #""secrets_opened": false"#, with: #""secrets_opened": true"#)
        let client = nas { what in
            switch what {
            case "GET /api/health": Self.health
            case "POST /api/config-backup/preview": Told.Reply(body: opened)
            default: nil
            }
        }
        let plan = try await client.settingsFilePlan(Self.file, replace: true, passphrase: "correct horse")
        // As private as a password: asked first that it's a OneNAS there
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/health", "POST /api/config-backup/preview"])
        XCTAssertEqual(try sent(with: "POST /api/config-backup/preview"), ["file": Self.file, "replace": true, "passphrase": "correct horse"])
        XCTAssertEqual(plan.secretsOpened, true)
        XCTAssertEqual(SettingsFileView.rows(of: plan, replace: true).map(\.note), [
            "3 will change, 1 not used here", "3 replace what's here", "already here", "2 replace what's here", "replace what's here", "a browser's: not loaded here",
        ])
        XCTAssertEqual(SettingsFileView.merges, "Add the file's rules, searches, properties and playlists to the ones here")
        XCTAssertEqual(SettingsFileView.replaces, "Replace rules, searches, properties and playlists with the file's")
    }

    func testAFileWithLittleInItSaysSo() throws {
        let bare: SettingsFilePlan = try decoded(#"""
            {"made": null, "onenas": null, "replace": false, "has_secrets": false, "secrets_opened": false,
             "settings": {"in_file": 0, "change": [], "skipped": []}, "rules": {"in_file": 0, "add": 0}, "saved_searches": {"in_file": 0, "add": 0},
             "properties": {"in_file": 0, "add": 0}, "playlists": {"in_file": 0, "add": 0}, "review_views": {"in_file": 0},
             "play_positions": {"in_file": 0}, "files_found": {"of": 0, "found": 0}, "browser": false}
            """#)
        XCTAssertEqual(SettingsFileView.rows(of: bare, replace: false), [.init(label: "Settings", inFile: "0", note: "none chosen (defaults)")])
        XCTAssertNil(SettingsFileView.found(bare))
        XCTAssertEqual(SettingsFileView.summary(of: "a.json", bare), "a.json · made ?")

        // Settings that are all as they are here, places in long audio, and a file that says odd things of itself
        let same: SettingsFilePlan = try decoded(#"""
            {"made": 5, "onenas": 24, "settings": {"in_file": 7, "change": [], "skipped": []}, "play_positions": {"in_file": 1200},
             "files_found": {"of": 1200, "found": 0}}
            """#)
        XCTAssertEqual(SettingsFileView.rows(of: same, replace: false), [
            .init(label: "Settings", inFile: "7", note: "same as now"),
            .init(label: "Places in audiobooks and podcasts", inFile: 1200.formatted(), note: "added if missing"),
        ])
        XCTAssertEqual(SettingsFileView.found(same), "0 of \(1200.formatted()) songs in playlists and audiobooks are on this NAS; the rest are skipped.")
        XCTAssertEqual(SettingsFileView.summary(of: "a.json", same), "a.json · made ? by OneNAS 24")

        // An answer with nothing in it: nothing to list, and no fault
        let empty: SettingsFilePlan = try decoded("{}")
        XCTAssertEqual(SettingsFileView.rows(of: empty, replace: true), [])
        XCTAssertNil(SettingsFileView.found(empty))
    }

    func testWhyAFileCantBeLoadedIsSaidInTheNASsWords() async {
        for words in ["That isn't a OneNAS settings file (it isn't JSON)", "That isn't a OneNAS settings file",
                      "This file is from a newer OneNAS. Update this one first.", "That passphrase doesn't open the passwords and keys in this file"] {
            let client = nas { $0 == "GET /api/health" ? Self.health : Self.refusal(400, words) }
            await refused(words) { _ = try await client.settingsFilePlan("x", replace: false, passphrase: "correct horse") }
        }
    }

    func testLoadingAFileGoesWithThePasswordAndWhatWasChosen() async throws {
        let client = nas { what in
            switch what {
            case "GET /api/health": Self.health
            case "POST /api/config-backup/restore": Told.Reply(body: #"{"done": {"settings": 34, "rules": 3}, "browser": null}"#)
            default: nil
            }
        }
        let left = try await client.loadSettingsFile(Self.file, replace: false, password: "hunter22")
        XCTAssertEqual(left, [:], "An older NAS says nothing of what it left out")
        let without = nas { what in
            what == "POST /api/config-backup/restore"
                ? Told.Reply(body: #"{"done": {"settings": 3}, "not_loaded": {"saved_searches": "Finder", "properties": "Rentals"}, "browser": null}"#)
                : what == "GET /api/health" ? Self.health : nil
        }
        let out = try await without.loadSettingsFile(Self.file, replace: false, password: "hunter22")
        XCTAssertEqual(out, ["saved_searches": "Finder", "properties": "Rentals"], "The NAS's own names for them")
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/health", "POST /api/config-backup/restore"])
        XCTAssertEqual(try sent(with: "POST /api/config-backup/restore"), ["file": Self.file, "replace": false, "password": "hunter22"])
        _ = try await client.loadSettingsFile(Self.file, replace: true, passphrase: "correct horse", password: "hunter22")
        XCTAssertEqual(try sent(with: "POST /api/config-backup/restore"),
                       ["file": Self.file, "replace": true, "passphrase": "correct horse", "password": "hunter22"])
    }

    func testAFileIsntLoadedWithTheWrongPassword() async {
        let wrong = nas { $0 == "GET /api/health" ? Self.health : Self.refusal(403, "Your OneNAS password isn't right") }
        await refused("Your OneNAS password isn't right") { _ = try await wrong.loadSettingsFile(Self.file, replace: false, password: "nope") }
        let locked = nas { $0 == "GET /api/health" ? Self.health : Self.refusal(429, "Too many wrong passwords. Try again in 1 minute(s).") }
        await refused("Too many wrong passwords. Try again in 1 minute(s).") { _ = try await locked.loadSettingsFile(Self.file, replace: false, password: "nope") }
        // Nor does the password go to whatever else answers at the address
        let elsewhere = nas { _ in nil }
        await refused("OneNAS didn't answer at that address.") { _ = try await elsewhere.loadSettingsFile(Self.file, replace: false, password: "hunter22") }
        XCTAssertEqual(Told.got.value.map(\.what), ["GET /api/health"])
    }

    /// The web asks before it replaces anything, and then for the password. Here both are one question.
    func testNothingIsLoadedOrHandedOutWithoutThePasswordAndItsWarning() {
        typealias Question = SettingsFileView.Question
        XCTAssertEqual(Question.make.title, "Include passwords and keys in the file")
        XCTAssertEqual(Question.make.text, "Type your OneNAS password to go on.")
        XCTAssertEqual(Question.make.yes, "Download")
        XCTAssertFalse(Question.make.replaces)

        let adds = Question.load(replace: false)
        XCTAssertEqual(adds.title, "Load this settings file")
        XCTAssertEqual(adds.text, "Type your OneNAS password to go on.")
        XCTAssertEqual(adds.yes, "Load it")
        XCTAssertFalse(adds.replaces)

        let swaps = Question.load(replace: true)
        XCTAssertEqual(swaps.title, "Load this settings file")
        XCTAssertEqual(swaps.text, "Replace your filing rules, saved searches, properties, playlists and Review views with the ones in this file?\n\nType your OneNAS password to go on.")
        XCTAssertEqual(swaps.yes, "Replace and load")
        XCTAssertTrue(swaps.replaces)
    }
}
