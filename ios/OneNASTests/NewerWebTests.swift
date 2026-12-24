import XCTest
@testable import OneNAS

/// What the web app has gained since OneNAS 0.23.4, and the app with it: PDFs that need a password, photo
/// search on the graphics chip, the diagnostics file, compacting the database, and leaving out the
/// set-up steps. What each call sends, what the pages say for each answer, and that an older OneNAS,
/// which knows none of it, is no trouble. No server needed: the replies are made here.
@MainActor
final class NewerWebTests: XCTestCase {
    private struct Sent: Sendable, Equatable {
        var what: String
        var body: String
    }

    /// Answers each address as it's told to, and keeps what was asked. One it knows nothing of gets what
    /// FastAPI says to one nobody made: that's an older OneNAS.
    private final class Told: URLProtocol {
        static let replies = Locked<[String: (status: Int, body: String, headers: [String: String])]>([:])
        static let sent = Locked<[Sent]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let what = "\(request.httpMethod ?? "GET") \(url.path)"
            if url.path != "/api/health" { Self.sent.value.append(Sent(what: what, body: Self.body(of: request))) }
            let reply = Self.replies.value[what] ?? (404, #"{"detail": "Not Found"}"#, [:])
            let headers = reply.headers.isEmpty ? ["Content-Type": "application/json"] : reply.headers
            guard let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: headers) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private static func body(of request: URLRequest) -> String {
            guard let stream = request.httpBodyStream else { return request.httpBody.map { String(decoding: $0, as: UTF8.self) } ?? "" }
            stream.open()
            defer { stream.close() }
            var all = Data(), some = [UInt8](repeating: 0, count: 4096)
            while case let n = stream.read(&some, maxLength: some.count), n > 0 { all.append(contentsOf: some[..<n]) }
            return String(decoding: all, as: UTF8.self)
        }
    }

    private func nas(_ replies: [String: (status: Int, body: String, headers: [String: String])]) -> OneNASClient {
        Told.replies.value = replies
        Told.sent.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func said(_ body: String) -> (status: Int, body: String, headers: [String: String]) { (200, body, [:]) }

    // ---------------------------------------------------------------- PDFs that need a password

    func testTheListOfLockedPdfs() async throws {
        let client = nas(["GET /api/locked-pdfs": said(#"{"files": [{"id": 7, "name": "return.pdf", "path": "Docs/return.pdf"}]}"#)])
        let files = try await client.lockedPdfs()
        XCTAssertEqual(files, [LockedPdf(id: 7, name: "return.pdf", path: "Docs/return.pdf")])
        let item = LockedPdfs.item(for: files[0])
        XCTAssertEqual([item.id.description, item.name, item.folder, item.type, item.kind], ["7", "return.pdf", "Docs", "pdf", "pdf"])

        do {
            _ = try await nas([:]).lockedPdfs()
            XCTFail("An older OneNAS has no such list")
        } catch {
            XCTAssertEqual(error as? APIError, .notFound("Not Found"))
        }
    }

    /// The password goes to the file's own address and nowhere else, just as it was typed.
    func testReadingOneWithItsPassword() async throws {
        let client = nas(["POST /api/items/7/pdf-password": said(#"{"ok": true, "words": 212, "copies": 1}"#)])
        let read = try await client.readLockedPdf(item: 7, password: " Zebra-crossing-é \"77\" ")
        XCTAssertEqual(read, PdfRead(words: 212, copies: 1))
        XCTAssertEqual(Told.sent.value.map(\.what), ["POST /api/items/7/pdf-password"])
        let body = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(Told.sent.value[0].body.utf8)) as? [String: String])
        XCTAssertEqual(body, ["password": " Zebra-crossing-é \"77\" "])

        let wrong = nas(["POST /api/items/7/pdf-password": (400, #"{"detail": "That password doesn't open it"}"#, [:])])
        do {
            _ = try await wrong.readLockedPdf(item: 7, password: "x")
            XCTFail("It's the wrong one")
        } catch {
            XCTAssertEqual(error.localizedDescription, "That password doesn't open it")
        }
    }

    func testSkippingOneAndAllOfThem() async throws {
        // The NAS says nothing of copies when one is skipped
        let client = nas(["POST /api/items/7/pdf-password": said(#"{"ok": true, "words": 0}"#), "POST /api/locked-pdfs/skip": said(#"{"skipped": 12}"#)])
        try await client.skipLockedPdf(item: 7)
        let all = try await client.skipLockedPdfs()
        XCTAssertEqual(all, 12)
        XCTAssertEqual(Told.sent.value, [Sent(what: "POST /api/items/7/pdf-password", body: #"{"skip":true}"#), Sent(what: "POST /api/locked-pdfs/skip", body: "{}")])
    }

    /// The file's page hears how its password stands. A file without one, one from an older OneNAS, and
    /// a word this app doesn't know are all a file like any other.
    func testAFilesPageHearsOfItsLock() async throws {
        func lock(_ field: String) async throws -> PdfLock? {
            let client = nas(["GET /api/items/7": said(#"{"id": 7, "path": "Docs/a.pdf", "name": "a.pdf", "kind": "pdf"\#(field)}"#)])
            return try await client.itemPage(7).extras.pdfLock
        }
        for (field, expected) in [(#", "pdf_lock": "ask""#, PdfLock.ask), (#", "pdf_lock": "skip""#, .skip), (#", "pdf_lock": "open""#, .open)] {
            let heard = try await lock(field)
            XCTAssertEqual(heard, expected)
        }
        for field in [#", "pdf_lock": null"#, "", #", "pdf_lock": "sealed""#] {
            let heard = try await lock(field)
            XCTAssertNil(heard, field)
        }
    }

    func testTheWordsAboutLockedPdfs() {
        XCTAssertEqual(LockedPdfs.title(1), "1 PDF needs a password")
        XCTAssertEqual(LockedPdfs.title(12), "12 PDFs need a password")
        // The NAS lists no more than these: there may be others
        XCTAssertEqual(LockedPdfs.title(200), "200 or more PDFs need a password")
        XCTAssertEqual(LockedPdfs.question(12), "Skip all 12?")
        XCTAssertEqual(LockedPdfs.question(200), "Skip all of them?")
        XCTAssertEqual(LockedPdfs.skipped(1), "Skipped: it stays filed by its name")
        XCTAssertEqual(LockedPdfs.skipped(1204), "Skipped 1,204: they stay filed by their names")
        XCTAssertEqual(LockedPdfs.read(PdfRead(words: 5, copies: 0)), "Read. It's filed again in a moment.")
        XCTAssertEqual(LockedPdfs.read(PdfRead(words: 5, copies: 1)), "Read. It's filed again in a moment. Its identical copy was read too.")
        XCTAssertEqual(LockedPdfs.read(PdfRead(words: 0, copies: 3)), "It opened, but there are no words in it to read. Its 3 identical copies were read too.")
    }

    /// The NAS turns down a longer password with words that don't say so, and counts as Python does.
    func testAPasswordIsNoLongerThanTheNASTakes() {
        XCTAssertEqual(LockedPdfs.fitting("Zebra"), "Zebra")
        XCTAssertEqual(LockedPdfs.fitting(String(repeating: "é", count: 1024)).unicodeScalars.count, 1024)
        XCTAssertEqual(LockedPdfs.fitting(String(repeating: "🦓", count: 1030)).unicodeScalars.count, 1024)
    }

    // ---------------------------------------------------------------- the graphics chip

    private static let works = #"{"on": true, "ready": true, "downloading": false, "percent": null, "error": null, "left": 0, "bytes": 1}"#
    private static let off = #"{"on": false, "ready": true, "downloading": false, "percent": null, "error": null, "left": 0, "bytes": 1}"#

    private func chip(there: Bool = true, on: Bool = false, building: Bool = false, failed: Bool = false, test: PictureChip.Test? = nil) -> PictureChip {
        PictureChip(there: there, on: on, building: building, failed: failed, test: test)
    }

    private func page(of client: OneNASClient, over before: SmartFeaturesView.Both? = nil) async throws -> SmartFeaturesView.Both {
        let heard = await SmartFeaturesView.ask(client)
        return try SmartFeaturesView.take(meaning: heard.meaning, pictures: heard.pictures, chip: heard.chip, over: before)
    }

    func testTheChipIsAskedAboutOncePhotoSearchWorks() async throws {
        let answer = #"{"there": true, "on": false, "building": false, "failed": false, "test": null}"#
        let on = nas(["GET /api/meaning": said(Self.works), "GET /api/pictures": said(Self.works), "GET /api/pictures/chip": said(answer)])
        let both = try await page(of: on)
        XCTAssertEqual(both.chip, chip())
        XCTAssertNil(SmartFeaturesView.pace(both), "Nothing is on its way")

        let off = nas(["GET /api/meaning": said(Self.works), "GET /api/pictures": said(Self.off), "GET /api/pictures/chip": said(answer)])
        let without = try await page(of: off)
        XCTAssertNil(without.chip)
        XCTAssertFalse(Told.sent.value.contains { $0.what == "GET /api/pictures/chip" })
    }

    /// No row on a NAS without such a chip, on an older OneNAS, and for an account it isn't told to.
    func testNoChipIsNothingToSay() async throws {
        let base = ["GET /api/meaning": said(Self.works), "GET /api/pictures": said(Self.works)]
        for reply in [said(#"{"there": false, "on": false, "building": false, "failed": false, "test": null}"#),
                      (404, #"{"detail": "Not Found"}"#, [:]), (403, #"{"detail": "Only the owner can see this"}"#, [:])] {
            let both = try await page(of: nas(base.merging(["GET /api/pictures/chip": reply]) { $1 }))
            XCTAssertNil(both.chip)
            XCTAssertEqual(both.pictures.state?.works, true)
        }
    }

    /// One that couldn't be read for once stays as it was, and the page goes on asking.
    func testAChipThatCannotBeReadStaysAsItWas() async throws {
        let before = SmartFeaturesView.Both(chip: chip(on: true))
        let busy = nas(["GET /api/meaning": said(Self.works), "GET /api/pictures": said(Self.works), "GET /api/pictures/chip": (500, #"{"detail": "Busy"}"#, [:])])
        let both = try await page(of: busy, over: before)
        XCTAssertEqual(both.chip, before.chip)
        XCTAssertEqual(SmartFeaturesView.pace(both), 5, "It's being measured")
        XCTAssertThrowsError(try SmartFeaturesView.take(meaning: .failure(APIError.notFound("")), pictures: .failure(APIError.notFound("")),
                                                        chip: .failure(APIError.notSignedIn), over: before))
    }

    func testTryingTheChipAndDoingWithoutIt() async throws {
        let client = nas(["POST /api/pictures/chip": said(#"{"ok": true}"#)])
        try await client.usePictureChip(true)
        try await client.usePictureChip(false)
        XCTAssertEqual(Told.sent.value.map(\.body), [#"{"on":true}"#, #"{"on":false}"#])
    }

    func testWhatIsSaidOfTheChip() {
        func words(_ chip: PictureChip) -> String { SmartFeaturesView.words(for: chip) }
        XCTAssertTrue(words(chip()).hasPrefix("Makes photos searchable faster on a big library."))
        XCTAssertTrue(words(chip(building: true)).hasPrefix("Rebuilding the worker for it."))
        XCTAssertTrue(words(chip(failed: true)).hasPrefix("The worker couldn't be built for it, so nothing changed."))
        XCTAssertTrue(SmartFeaturesView.isTrouble(chip(failed: true)))
        XCTAssertFalse(SmartFeaturesView.isTrouble(chip(building: true, failed: true)), "It's being tried again")
        XCTAssertEqual(words(chip(on: true)), "On. Measuring it against the processor…")
        XCTAssertEqual(words(chip(on: true, test: .init(use: false, why: "Downloading the model the chip uses (350 MB): 12%", waiting: true))),
                       "On. Downloading the model the chip uses (350 MB): 12%. Photos are learned on the processor meanwhile.")
        XCTAssertEqual(words(chip(on: true, test: .init(use: true, cpuMs: 812.4, chipMs: 203.1, why: ""))),
                       "In use: about 4.0× as fast as the processor here (8 photos: 812.4 ms on the processor, 203.1 ms on the chip).")
        XCTAssertEqual(words(chip(on: true, test: .init(use: false, cpuMs: 300, chipMs: 290, why: "The processor is about as fast on this NAS, so the chip isn't used."))),
                       "Built, but not used. The processor is about as fast on this NAS, so the chip isn't used (8 photos: 300 ms on the processor, 290 ms on the chip).")
        XCTAssertEqual(words(chip(on: true, test: .init(use: false, why: "No Intel graphics chip that OneNAS can use was found."))),
                       "Built, but not used. No Intel graphics chip that OneNAS can use was found.")
        XCTAssertTrue(chip(on: true).isMoving)
        XCTAssertTrue(chip(on: true, test: .init(use: false, waiting: true)).isMoving)
        XCTAssertFalse(chip(on: true, test: .init(use: true)).isMoving)
        XCTAssertFalse(chip().isMoving)
    }

    // ---------------------------------------------------------------- the system check

    func testTheDiagnosticsFile() async throws {
        let headers = ["Content-Type": "text/plain; charset=utf-8", "Content-Disposition": #"attachment; filename="onenas-diagnostics-2026-12-24-1605.txt""#]
        let client = nas(["GET /api/diagnostics": (200, "OneNAS 0.23.13\n", headers)])
        let file = try await client.diagnostics()
        XCTAssertEqual(file, Diagnostics(name: "onenas-diagnostics-2026-12-24-1605.txt", data: Data("OneNAS 0.23.13\n".utf8)))

        let unnamed = nas(["GET /api/diagnostics": (200, "x", ["Content-Type": "text/plain"])])
        let plain = try await unnamed.diagnostics()
        XCTAssertEqual(plain.name, "onenas-diagnostics.txt")

        // A sign-in page of a guest network, say
        let other = nas(["GET /api/diagnostics": (200, "<html>", ["Content-Type": "text/html"])])
        do {
            _ = try await other.diagnostics()
            XCTFail("That isn't the file")
        } catch {
            XCTAssertEqual(error as? APIError, .notOneNAS)
        }
        do {
            _ = try await nas([:]).diagnostics()
            XCTFail("An older OneNAS hasn't got it")
        } catch {
            XCTAssertEqual(error as? APIError, .notFound("Not Found"))
        }
    }

    func testCompactingTheDatabase() async throws {
        let client = nas(["POST /api/database/compact": said(#"{"ok": true}"#),
                          "GET /api/database": said(#"{"size": 1100000000, "tables": [], "free": 0, "worth": false, "running": false, "last": {"at": "2026-12-24T16:05:00+00:00", "before": 4200000000, "after": 1100000000, "seconds": 90}}"#)])
        try await client.compactDatabase()
        let now = try await client.databaseState()
        XCTAssertEqual(now, DatabaseState(running: false, last: .init(before: 4_200_000_000, after: 1_100_000_000)))
        // In the check's own gigabytes: "The database takes 4.2 GB" stands just above it
        XCTAssertEqual(CheckView.compacted(try XCTUnwrap(now.last)), "Done: 4.2 GB is now 1.1 GB")

        let never = nas(["GET /api/database": said(#"{"size": 1, "tables": [], "free": 0, "worth": false, "running": true, "last": null}"#)])
        let first = try await never.databaseState()
        XCTAssertEqual(first, DatabaseState(running: true, last: nil))
    }

    /// The check that's put right by a button leads from Status to the page that has the button, and
    /// nowhere from there.
    func testACheckThatIsPutRightByAButton() {
        func check(_ state: String?, _ link: String) -> CheckRow {
            CheckRow(key: "database", name: "Database", icon: "db", state: state, said: "", fix: "", link: link, at: nil)
        }
        XCTAssertEqual(StatusView.way(from: check("warn", "act:dbCompact")), .web(route: "check", title: "System check"))
        XCTAssertNil(CheckView.way(from: check("warn", "act:dbCompact")))
        XCTAssertNil(StatusView.way(from: check("ok", "act:dbCompact")))
        // One this app doesn't know yet is no button here, and no way to nowhere
        XCTAssertNil(CheckView.way(from: check("warn", "act:somethingNew")))
        XCTAssertEqual(CheckView.way(from: check("warn", "#/settings/backups")), Page.status.route)
    }

    // ---------------------------------------------------------------- the set-up steps

    func testLeavingOutTheSetUpSteps() async throws {
        let client = nas(["POST /api/setup/complete": said(#"{"ok": true}"#)])
        try await client.finishSetUp()
        XCTAssertEqual(Told.sent.value, [Sent(what: "POST /api/setup/complete", body: "{}")])
    }
}
