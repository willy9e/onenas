import XCTest
@testable import OneNAS

/// What the web app has gained since OneNAS 0.23.4, and the app with it: PDFs that need a password, photo
/// search on the graphics chip, the diagnostics file, compacting the database, and leaving out the
/// set-up steps. And what its replies say more of: what couldn't be put back or changed, how full the
/// Trash is and how long it keeps things. What each call sends, what the pages say for each answer, and
/// that an older OneNAS, which knows none of it, is no trouble. No server needed: the replies are made here.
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

    private func nas(_ replies: [String: (status: Int, body: String, headers: [String: String])], token: String = "abc") -> OneNASClient {
        Told.replies.value = replies
        Told.sent.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Told.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: token, session: URLSession(configuration: setup))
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

    // ---------------------------------------------------------------- a PDF that changes while it's open

    /// The NAS says what a PDF was when it read it, and refuses a save that says another one than it is by
    /// then. An older one has no word for it, and is sent none.
    func testASaveSaysWhatThePDFWasWhenItWasOpened() async throws {
        func info(_ id: Int, _ state: String?) throws -> PdfTools.Info {
            let state = state.map { #", "state": "\#($0)""# } ?? ""
            return try OneNASClient.decoder.decode(PdfTools.Info.self, from: Data(#"{"id": \#(id), "name": "a.pdf", "path": "a.pdf", "pages": [[612, 792]]\#(state)}"#.utf8))
        }
        let one = try info(7, "17-a"), two = try info(8, "18-b"), old = try info(9, nil)
        let saved = said(#"{"id": 3, "path": "b.pdf", "name": "b.pdf", "bytes": 1}"#)
        let client = nas(["POST /api/pdf/save": saved, "POST /api/pdf/fill": saved])
        _ = try await client.pdfSave([], from: [one, two, old], name: "b")
        _ = try await client.pdfReplace(7, with: [], from: [one])
        _ = try await client.pdfReplace(9, with: [], from: [old])
        _ = try await client.pdfFill(7, asRead: "17-a", values: [:], stamps: [:], lock: false, name: nil)
        _ = try await client.pdfFill(9, values: [:], stamps: [:], lock: false, name: nil)
        let sent = try Told.sent.value.map { try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0.body.utf8)) as? [String: Any]) }
        XCTAssertEqual(sent.map { $0["seen"] as? [String: String] }, [["7": "17-a", "8": "18-b"], ["7": "17-a"], nil, nil, nil])
        XCTAssertEqual(sent.map { $0["state"] as? String }, [nil, nil, nil, "17-a", nil])

        // Refused, it's in the NAS's words, and nothing was saved
        let changed = nas(["POST /api/pdf/save": (409, #"{"detail": "a.pdf has changed on the NAS since you opened it, so nothing was saved. Open it again to see it as it is now"}"#, [:])])
        do {
            _ = try await changed.pdfReplace(7, with: [], from: [one])
            XCTFail("saved over what somebody else had saved")
        } catch {
            XCTAssertTrue(error.localizedDescription.hasPrefix("a.pdf has changed on the NAS since you opened it"), error.localizedDescription)
        }

        let form = try OneNASClient.decoder.decode(PdfTools.Form.self, from: Data(#"{"id": 7, "name": "a.pdf", "path": "a.pdf", "sums": false, "state": "17-a", "pages": [], "fields": []}"#.utf8))
        XCTAssertEqual(form.asRead, "17-a")
        XCTAssertEqual(form.state, "", "that's what this app looks up itself")
    }

    /// A form with thousands of boxes is listed up to a limit, and the NAS says there are more. The page says so
    /// in the web's words; an older NAS, which doesn't say, shows the form as before.
    func testAFormWithMoreBoxesThanAreListedSaysSo() throws {
        func form(_ more: String) throws -> PdfTools.Form {
            try OneNASClient.decoder.decode(PdfTools.Form.self, from: Data(#"{"id": 7, "name": "a.pdf", "path": "a.pdf", "sums": false, \#(more)"pages": [], "fields": []}"#.utf8))
        }
        XCTAssertEqual(try form(#""more": true, "#).more, true)
        XCTAssertEqual(try form(#""more": false, "#).more, false)
        XCTAssertNil(try form("").more)
        XCTAssertEqual(PdfFormView.moreNote(2000), "This form has more boxes than can be shown here: only the first \(2000.formatted()) are. Fill in the others in Adobe Reader.")
    }

    // ---------------------------------------------------------------- pictures marked sensitive, in lists that don't say so

    private static let marked = #"{"results": [{"id": 5, "path": "a.jpg", "name": "a.jpg", "kind": "image", "sensitive": true}], "total": 1}"#

    func testWhichPicturesAreMarkedIsAskedOnce() async {
        let marks = Marks(), client = nas(["GET /api/search": said(Self.marked)])
        XCTAssertNil(marks.veil, "nothing is known yet: such a picture waits")
        async let one: Void = marks.look(with: client)
        async let two: Void = marks.look(with: client)
        _ = await (one, two)
        await marks.look(with: client)
        XCTAssertEqual(Told.sent.value.map(\.what), ["GET /api/search"], "once, for every row that asks")
        XCTAssertEqual(marks.veil?.covers(5, kind: "image"), true)
        XCTAssertEqual(marks.veil?.covers(6, kind: "image"), false)

        // Marked here, it's so at once
        marks.mark([6], true)
        marks.mark([5], false)
        XCTAssertEqual(marks.veil?.marked, [6])

        // Another account's are its own
        await marks.look(with: nas(["GET /api/search": said(Self.marked)], token: "xyz"))
        XCTAssertEqual(marks.veil?.marked, [5])
        XCTAssertEqual(Told.sent.value.count, 1)
    }

    /// Not told which are marked, any picture may be one: they're blurred, and the NAS is asked again.
    func testNotHeardFromIsNotNoneMarked() async {
        let marks = Marks()
        await marks.look(with: nas(["GET /api/search": (500, #"{"detail": "no"}"#, [:])]))
        XCTAssertEqual(marks.veil?.covers(6, kind: "image"), true)
        XCTAssertEqual(marks.veil?.covers(6, kind: "video"), true)
        XCTAssertEqual(marks.veil?.covers(6, kind: "pdf"), false)
        await marks.look(with: nas(["GET /api/search": said(Self.marked)]))
        XCTAssertEqual(marks.veil?.marked, [5])
        // One from before there were marks takes the question for a search without it: none are marked
        let old = Marks()
        await old.look(with: nas(["GET /api/search": said(#"{"results": [{"id": 9, "path": "b.jpg", "name": "b.jpg", "kind": "image"}], "total": 1}"#)]))
        XCTAssertEqual(old.veil?.marked, [])
    }

    func testRowsSayItOnceTheNASDoes() throws {
        let read = OneNASClient.decoder
        let due = try read.decode(DueEntry.self, from: Data(#"{"id": 5, "name": "a.jpg", "path": "a.jpg", "expires": "2027-01-01", "source": "document", "kind": "image", "sensitive": true}"#.utf8))
        XCTAssertEqual(due.file?.sensitive, true)
        let plain = try read.decode(DueEntry.self, from: Data(#"{"id": 5, "name": "a.jpg", "path": "a.jpg", "expires": "2027-01-01", "source": "document", "kind": "image"}"#.utf8))
        XCTAssertNil(plain.file?.sensitive)
        let row = try read.decode(QueueRow.self, from: Data(#"{"id": 1, "item_id": 5, "from_path": "a.jpg", "to_path": "b/a.jpg", "confidence": 1, "status": "pending", "sensitive": false}"#.utf8))
        XCTAssertEqual(row.sensitive, false)
    }

    /// The Library's covers, an episode's still and the rows to carry on with: the NAS says which
    /// pictures are marked, and those are blurred as a file's square is. An older NAS doesn't say.
    func testTheLibrarySaysWhichCoversAreSensitive() throws {
        let read = OneNASClient.decoder
        func card(_ more: String) throws -> LibCard {
            try read.decode(LibCard.self, from: Data(#"{"title": "Tide", "grp": "tide", "id": 1, "year": null, "author": null, "rating": null, "added": "2026-12-24T22:45:39-05:00", "n": 1, "seen": 0, "duration": null, "cover": 1, "kind": "show"\#(more)}"#.utf8))
        }
        func going(_ more: String) throws -> LibGoing {
            try read.decode(LibGoing.self, from: Data(#"{"id": 2, "kind": "audiobook", "grp": "g", "title": "The Shore", "series": null, "season": null, "episode": null, "author": "Ada Marsh", "position": 40, "duration": 900\#(more)}"#.utf8))
        }
        func one(_ more: String, file: String) throws -> LibOne {
            try read.decode(LibOne.self, from: Data(#"""
            {"title": "Tide", "grp": "tide", "id": 1, "n": 1, "seen": 0, "cover": 1, "kind": "show", "genres": [], "overview": null, "next": 1\#(more),
             "files": [{"id": 1, "title": "Ebb", "season": 1, "episode": 1, "duration": 60, "name": "e1.mkv", "path": "Shows/Tide/e1.mkv", "ext": ".mkv",
                        "size": 5, "position": 0, "done": false, "place": ""\#(file)}]}
            """#.utf8))
        }
        XCTAssertEqual(try card(#", "sensitive": true"#).sensitive, true)
        XCTAssertEqual(try card(#", "sensitive": false"#).sensitive, false)
        XCTAssertEqual(try going(#", "sensitive": true"#).sensitive, true)
        // A show's poster and an episode's still are two pictures, each with a mark of its own
        let show = try one(#", "sensitive": false"#, file: #", "sensitive": true"#)
        XCTAssertEqual(show.sensitive, false)
        XCTAssertEqual(show.files.map(\.sensitive), [true])

        // An older NAS marks none: every cover is drawn as it comes, as it was
        XCTAssertNil(try card("").sensitive)
        XCTAssertNil(try going("").sensitive)
        let old = try one("", file: "")
        XCTAssertNil(old.sensitive)
        XCTAssertEqual(old.files.map(\.sensitive), [nil])
        for mode in SensitiveMode.allCases {
            XCTAssertFalse(LibCover.hides(nil, mode: mode, missed: false))
            XCTAssertFalse(LibCover.hides(false, mode: mode, missed: false))
        }

        // Blurred unless the account shows them, as a file's square is. Not where there's no picture
        XCTAssertTrue(LibCover.hides(true, mode: .blur, missed: false))
        XCTAssertFalse(LibCover.hides(true, mode: .show, missed: false))
        XCTAssertTrue(LibCover.hides(true, mode: .hide, missed: false))
        XCTAssertFalse(LibCover.hides(true, mode: .blur, missed: true))
        // A tap on the title's own page shows it, but not to an account that hides such pictures
        XCTAssertFalse(LibCover.hides(true, mode: .blur, missed: false, tapped: true))
        XCTAssertTrue(LibCover.hides(true, mode: .hide, missed: false, tapped: true))
        XCTAssertFalse(LibCover.hides(true, mode: .hide, missed: true))
    }

    /// An episode's Details open the file's own page with the file as the Library listed it. Its mark
    /// goes along, so that page knows a sensitive one before it has read the file itself: what it says
    /// in its menu, and that iOS's picture of the app is covered when the app is put away.
    func testAFileFromTheLibraryKeepsItsMark() throws {
        func file(_ more: String) throws -> LibFile {
            try OneNASClient.decoder.decode(LibFile.self, from: Data(#"""
            {"id": 1, "title": "Ebb", "season": 1, "episode": 1, "duration": 60, "name": "e1.mkv", "path": "Shows/Tide/e1.mkv", "ext": ".mkv",
             "size": 5, "position": 0, "done": false, "place": ""\#(more)}
            """#.utf8))
        }
        let marked = try file(#", "sensitive": true"#).item
        XCTAssertEqual(marked.sensitive, true)
        XCTAssertTrue(SensitiveMode.blur.veils(marked.sensitive))
        XCTAssertEqual(try file(#", "sensitive": false"#).item.sensitive, false)
        // An older NAS doesn't say, and nothing is taken for said: the page learns it when it reads the file, as before
        XCTAssertNil(try file("").item.sensitive)
        XCTAssertNil(try file(#", "sensitive": null"#).item.sensitive)
        // The rest of it is as it was
        XCTAssertEqual([marked.name, marked.path, marked.ext, marked.title], ["e1.mkv", "Shows/Tide/e1.mkv", ".mkv", "Ebb"])
        XCTAssertEqual(marked.size, 5)
        XCTAssertNil(marked.kind)
    }

    // ---------------------------------------------------------------- a folder that's gone

    func testAFolderThatIsNotThereIsNotAnEmptyOne() async throws {
        let client = nas(["GET /api/browse": said(#"{"path": "Bills/2019", "folders": [], "files": [], "missing": true}"#)])
        let gone = try await client.browse("Bills/2019")
        XCTAssertEqual(gone.missing, true)
        let empty = try await nas(["GET /api/browse": said(#"{"path": "Bills/2019", "folders": [], "files": []}"#)]).browse("Bills/2019")
        XCTAssertNil(empty.missing, "that's what an older NAS says of both")
    }

    // ---------------------------------------------------------------- the Trash

    /// One that can't be put back doesn't stop the others any more: they're counted, and the first say why.
    func testWhatCouldntBePutBackIsSaid() async throws {
        let list = ["a", "b", "c"].map { #"{"path": "_to_delete/\#($0).pdf", "from": "\#($0).pdf", "folder": false, "bytes": 1}"# }.joined(separator: ",")
        let client = nas(["GET /api/trash": said(#"{"items": [\#(list)], "bytes": 3, "days": 30, "total": 3, "more": 0}"#),
                          "POST /api/trash/restore": said(#"{"restored": 2, "paths": ["a.pdf", "c.pdf"], "errors": ["_to_delete/b.pdf: That drive isn't connected"]}"#)])
        let back = try await client.putBack(["_to_delete/a.pdf", "_to_delete/b.pdf", "_to_delete/c.pdf"])
        XCTAssertEqual(back, .init(done: 2, left: 1, errors: ["_to_delete/b.pdf: That drive isn't connected"]))
        XCTAssertEqual(TrashView.returned(back), .init(words: "Put back 2; 1 couldn't be put back", why: "_to_delete/b.pdf: That drive isn't connected"))
        XCTAssertEqual(TrashView.returned(.init(done: 3)), .init(words: "Put back 3"))
        XCTAssertEqual(TrashView.returned(.init(done: 1, left: 2)).why, "They're still in the Trash.")

        // Somebody else was there first
        let one = nas(["GET /api/trash": said(#"{"items": [{"path": "_to_delete/a.pdf", "from": "a.pdf", "folder": false, "bytes": 1}], "bytes": 1, "days": 30}"#),
                       "POST /api/trash/restore": said(#"{"restored": 1, "paths": ["a.pdf"]}"#)])
        let rest = try await one.putBack(["_to_delete/a.pdf", "_to_delete/b.pdf"])
        XCTAssertEqual(rest, .init(done: 1, gone: 1))
        XCTAssertEqual(TrashView.returned(rest), .init(words: "Put back 1; 1 wasn't in the Trash any more"))
        XCTAssertEqual(TrashView.returned(.init(done: 5, left: 1, gone: 2)).words, "Put back 5; 2 weren't in the Trash any more; 1 couldn't be put back")
    }

    /// The NAS lists the newest five thousand, and says how many there are.
    func testATrashThatIsntListedToItsEnd() async throws {
        func trash(_ total: Int?, _ more: Int?) -> TrashList {
            TrashList(items: [TrashEntry(path: "_to_delete/a.pdf", from: "a.pdf", folder: false, bytes: 1)], bytes: 1, days: 30, total: total, more: more)
        }
        XCTAssertEqual(trash(5012, 5011).count, 5012)
        XCTAssertEqual(TrashView.items(trash(5012, 5011)), "items")
        XCTAssertEqual(TrashView.unlisted(trash(5012, 5011)), "Showing the newest 1; \(5011.formatted()) more are in the Trash too.")
        XCTAssertEqual(TrashView.unlisted(trash(2, 1)), "Showing the newest 1; 1 more is in the Trash too.")
        XCTAssertNil(TrashView.unlisted(trash(1, 0)))
        XCTAssertNil(TrashView.unlisted(trash(nil, nil)), "an older NAS doesn't say")
        // Emptying it is about what's listed, and only when that isn't all is it left to the NAS to look
        let client = nas(["POST /api/trash/delete": said(#"{"deleted": 1, "bytes": 1}"#)])
        _ = try await client.empty(trash(1, 0))
        _ = try await client.empty(trash(5012, 5011))
        XCTAssertEqual(Told.sent.value.map(\.body), [#"{"paths":["_to_delete\/a.pdf"]}"#, #"{"all":true}"#])
    }

    // ---------------------------------------------------------------- Duplicates, Analytics, Search

    func testHowLongTheTrashKeepsACopy() async throws {
        let client = nas(["GET /api/duplicates": said(#"{"groups": [], "total_groups": 0, "total_wasted": 0, "trash_days": 14}"#)])
        let days = try await client.duplicates().trashDays
        XCTAssertEqual(days, 14)
        let back = "Extra copies go to the Trash, a _to_delete folder in your share. Put them back from there, or undo from History."
        XCTAssertEqual(DuplicatesView.note(trashDays: 14, owner: false), back + " Each is deleted for good 14 days after it went in.")
        XCTAssertEqual(DuplicatesView.note(trashDays: 1, owner: true),
                       back + " Each is deleted for good 1 day after it went in (change it in Settings, NAS settings, Rules, Organizing).")
        XCTAssertEqual(DuplicatesView.note(trashDays: 0, owner: true), back + " Nothing is deleted until you empty the Trash.")
        XCTAssertEqual(DuplicatesView.note(trashDays: 0, owner: false), back + " Nothing is deleted until the owner empties the Trash.")
        XCTAssertEqual(DuplicatesView.note(trashDays: nil, owner: true), back + " How long they stay there is on the Trash's page.")
    }

    /// The link is there once the NAS looks for several endings at a time.
    func testInstallersAreASearchOfTheirOwn() async throws {
        func found(_ n: Int) -> OneNASClient { nas(["GET /api/search": said(#"{"total": \#(n), "results": []}"#)]) }
        let new = try await found(3).findsInstallers(), old = try await found(0).findsInstallers()
        XCTAssertTrue(new)
        XCTAssertFalse(old)

        let a = try OneNASClient.decoder.decode(Insight.Analytics.self, from: Data(#"{"index": {"cleanup": {"installers": {"files": 3, "bytes": 3000}}}}"#.utf8))
        let without = try XCTUnwrap(AnalyticsView.ideas(a).first), with = try XCTUnwrap(AnalyticsView.ideas(a, finds: true).first)
        XCTAssertNil(without.search)
        XCTAssertEqual(without.page?.title, "Show the old ones")
        XCTAssertNil(with.page)
        let search = try XCTUnwrap(with.search), ways = SearchWays(sort: .relevance, limit: 50, exact: false, withoutKinds: ["archive"], withoutCategories: ["Mail"])
        // Archives are left out otherwise, and .dmg files are archives
        XCTAssertEqual(search.params(by: ways), ["ext": "dmg,.pkg,.exe,.msi,.iso,.appimage,.deb,.rpm", "sort": "largest", "limit": "50", "not_category": "Mail"])
        XCTAssertEqual(Narrowing.ending.words(in: search), ".dmg, .pkg and 6 more")
        XCTAssertEqual(Narrowing.ending.words(in: FullSearch(saved: ["ext": ".pdf"])), ".pdf")
        XCTAssertEqual(Narrowing.said(["pdf", "docx"]), ".pdf, .docx")
        XCTAssertEqual(Narrowing.said(["pdf", "docx", "odt"]), ".pdf, .docx, .odt")
    }

    /// Home's bars: the sorts of file the web puts together, and everything else.
    func testWhatTakesTheSpaceOnHome() throws {
        func shares(_ kinds: String) throws -> [Insight.Analytics.Share] {
            try OneNASClient.decoder.decode(Insight.Analytics.self, from: Data(#"{"index": {"kinds": [\#(kinds)]}}"#.utf8)).shares
        }
        let all = try shares(#"""
        {"kind":"image","files":3,"bytes":300},{"kind":"video","files":1,"bytes":"9000000000000"},{"kind":"audio","files":2,"bytes":20},
        {"kind":"pdf","files":1,"bytes":1},{"kind":"document","files":1,"bytes":2},{"kind":"spreadsheet","files":1,"bytes":4},
        {"kind":"presentation","files":1,"bytes":8},{"kind":"email","files":1,"bytes":16},{"kind":"ebook","files":1,"bytes":32},
        {"kind":"archive","files":1,"bytes":100},{"kind":"other","files":1,"bytes":11},{"kind":null,"files":1,"bytes":5},{"kind":"code","files":1,"bytes":null}
        """#)
        XCTAssertEqual(all.map(\.label), ["Photos", "Videos", "Music", "Papers", "Other"])
        XCTAssertEqual(all.map(\.bytes), [300, 9_000_000_000_000, 20, 63, 116])
        XCTAssertEqual(try shares(""), [])
        XCTAssertEqual(try shares(#"{"kind":"image","files":0,"bytes":0}"#), [])
    }

    // ---------------------------------------------------------------- Ask, albums

    func testHowManyAChangeCouldntBeMadeTo() throws {
        let plan = Asking.Plan(kind: "tag", what: "bills", target: "tax", count: 320, tooMany: false, ids: [], items: [])
        func applied(_ failed: String) throws -> Asking.Applied {
            let errors = Array(repeating: #""a.pdf: no""#, count: 20).joined(separator: ",")
            return try OneNASClient.decoder.decode(Asking.Applied.self, from: Data(#"{"done": 280, "errors": [\#(errors)], "action_id": 7, "message": ""\#(failed)}"#.utf8))
        }
        XCTAssertEqual(Asking.failed(try applied(#", "failed": 31"#), of: plan), 31, "the rest were as asked already")
        XCTAssertEqual(Asking.failed(try applied(""), of: plan), 40, "an older NAS doesn't count them")
    }

    // ---------------------------------------------------------------- the days a total is of

    /// "How much did I spend last month": the card says of which days the sum is, beside the years that were named.
    func testAnAskTotalSaysWhichDaysItIsOf() throws {
        func totals(_ more: String) throws -> Asking.Totals {
            try OneNASClient.decoder.decode(Asking.Totals.self, from: Data(#"{"words": ["hvac"], \#(more), "sum": 812.5, "by_year": {}, "items": []}"#.utf8))
        }
        let month = try totals(#""years": [], "days": [["2026-11-01", "2026-11-30"]], "n": 3"#)
        let first = try XCTUnwrap(Dates.day("2026-11-01")).asDay, last = try XCTUnwrap(Dates.day("2026-11-30")).asDay
        XCTAssertEqual(Asking.across(month), "across 3 documents mentioning hvac from \(first) to \(last)")
        XCTAssertEqual(Asking.nothing(month), "No documents with an amount mention hvac from \(first) to \(last).")
        let both = try totals(#""years": [2024, 2025], "days": [["2026-11-01", "2026-11-30"]], "n": 1"#)
        XCTAssertEqual(Asking.across(both), "across 1 document mentioning hvac in 2024, 2025 and from \(first) to \(last)")
        // An older NAS names the years only
        XCTAssertEqual(Asking.across(try totals(#""years": [2024], "n": 2"#)), "across 2 documents mentioning hvac in 2024")
        XCTAssertEqual(Asking.across(try totals(#""years": [], "n": 2"#)), "across 2 documents mentioning hvac")
    }

    // ---------------------------------------------------------------- files that can't be read

    /// The check for damage also finds files that the disk doesn't give back. Those didn't change.
    func testAFileThatCantBeReadIsntSaidToHaveChanged() throws {
        let check = try OneNASClient.decoder.decode(Integrity.self, from: Data(#"""
            {"on": true, "days": 30, "files": 9, "checked": 9, "last": null, "issues": [
              {"id": 1, "item_id": 4, "path": "a.jpg", "size": 5, "found_at": "2026-12-21T04:00:00+00:00", "has_good_copy": true, "unreadable": true},
              {"id": 2, "item_id": 5, "path": "b.jpg", "size": 5, "found_at": "2026-12-21T04:00:00+00:00", "has_good_copy": false}]}
            """#.utf8))
        XCTAssertEqual(check.issues.map(\.isUnreadable), [true, false])
        XCTAssertEqual(Integrity.found(check.issues), "2 files changed by themselves or can't be read")
        XCTAssertEqual(Integrity.found([check.issues[0]]), "1 file can't be read")
        XCTAssertEqual(Integrity.found([check.issues[0], check.issues[0]]), "2 files can't be read")
        XCTAssertEqual(Integrity.found([check.issues[1]]), "1 file changed by itself")
        XCTAssertEqual(Integrity.found([check.issues[1], check.issues[1]]), "2 files changed by themselves")
        XCTAssertTrue(StatusView.about(check.issues[0]).hasSuffix("can't be read · OneNAS has a good copy"))
        XCTAssertFalse(StatusView.about(check.issues[1]).contains("can't be read"))
        var fresh = check.issues[0]
        fresh.foundAt = .now
        XCTAssertTrue(StatusView.about(fresh).hasPrefix("Found today · "), "the day stands within the line")
    }

    // ---------------------------------------------------------------- a test of the alerts

    /// "Sent to one place, not sent to the other" gets no tick: the tick is all that many would read.
    func testAnAlertThatOnlySomePlacesGotHasNoTick() throws {
        func tested(_ body: String) throws -> Tested { try OneNASClient.decoder.decode(Tested.self, from: Data(body.utf8)) }
        XCTAssertFalse(try tested(#"{"ok": true, "message": "Sent by mail. ntfy didn't answer", "failed": ["ntfy"]}"#).went)
        XCTAssertTrue(try tested(#"{"ok": true, "message": "Sent", "failed": []}"#).went)
        XCTAssertTrue(try tested(#"{"ok": true, "message": "Sent"}"#).went)
        XCTAssertFalse(try tested(#"{"ok": false, "message": "No"}"#).went)
    }

    // ---------------------------------------------------------------- a settings file that replaces what's here

    /// The file's properties have no place on a NAS without the add-on that keeps them.
    func testWhatNeedsAnAddonIsSaidNotToBeLoaded() throws {
        let plan = try OneNASClient.decoder.decode(SettingsFilePlan.self, from: Data(#"""
            {"rules": {"in_file": 2, "add": 2}, "properties": {"in_file": 1, "add": 1, "here": 0, "needs": "Rentals"}}
            """#.utf8))
        for replace in [false, true] {
            XCTAssertEqual(SettingsFileView.rows(of: plan, replace: replace).last,
                           .init(label: "Properties", inFile: "1", note: "needs the Rentals add-on: not loaded"))
        }
        XCTAssertEqual(SettingsFileView.left(out: ["properties": "Rentals"]),
                       "Settings loaded. The file's properties weren't loaded: they need the Rentals add-on. Add it in Add-ons, then load the file again.")
        XCTAssertNil(SettingsFileView.left(out: [:]))
    }

    /// Replacing takes away what's here of a kind also when the file has none of it: a NAS that counts them is told of.
    func testReplacingSaysWhatGoesOfEachKind() throws {
        let plan = try OneNASClient.decoder.decode(SettingsFilePlan.self, from: Data(#"""
            {"replace": true, "settings": {"in_file": 3, "change": [], "skipped": []},
             "rules": {"in_file": 12, "add": 12, "here": 5}, "saved_searches": {"in_file": 1, "add": 1, "here": 1},
             "properties": {"in_file": 0, "add": 0, "here": 2}, "playlists": {"in_file": 2, "add": 2, "here": 0},
             "review_views": {"in_file": 4, "here": 3}, "play_positions": {"in_file": 9}, "files_found": {"of": 0, "found": 0}}
            """#.utf8))
        XCTAssertEqual(plan.properties?.here, 2)
        XCTAssertEqual(SettingsFileView.rows(of: plan, replace: true).dropFirst(), [
            .init(label: "Filing rules", inFile: "12", note: "12 replace the 5 here"),
            .init(label: "Saved searches", inFile: "1", note: "1 replaces the one here"),
            .init(label: "Properties", inFile: "0", note: "the 2 here are removed"),
            .init(label: "Playlists", inFile: "2", note: "2 new"),
            .init(label: "Review views", inFile: "4", note: "replace the 3 here"),
            .init(label: "Places in audiobooks and podcasts", inFile: "9", note: "added if missing"),
        ])
        // One of a kind that the file has none of
        var one = plan
        one.playlists = .init(inFile: 0, add: 0, here: 1)
        XCTAssertEqual(SettingsFileView.rows(of: one, replace: true).first { $0.label == "Playlists" }?.note, "the one here is removed")
        // Added to what's here, nothing goes, whatever the answer says
        XCTAssertNil(SettingsFileView.rows(of: plan, replace: false).first { $0.label == "Properties" })
        XCTAssertEqual(SettingsFileView.rows(of: plan, replace: false).first { $0.label == "Filing rules" }?.note, "12 new")

        // An older NAS doesn't count what's here: as before
        let older = try OneNASClient.decoder.decode(SettingsFilePlan.self, from: Data(#"""
            {"rules": {"in_file": 12, "add": 3}, "properties": {"in_file": 0, "add": 0}, "review_views": {"in_file": 1}}
            """#.utf8))
        XCTAssertEqual(SettingsFileView.rows(of: older, replace: true), [
            .init(label: "Filing rules", inFile: "12", note: "3 replace what's here"),
            .init(label: "Review views", inFile: "1", note: "replace what's here"),
        ])
    }

    /// Units and tenants aren't in a settings file, so a property that goes takes them along: said before it's done.
    func testReplacingPropertiesSaysThatTheirTenantsGoToo() {
        typealias Question = SettingsFileView.Question
        let sure = "Type your OneNAS password to go on."
        let swaps = "Replace your filing rules, saved searches, properties, playlists and Review views with the ones in this file?"
        XCTAssertEqual(Question.load(replace: true, properties: true).text, "\(swaps) A property that isn't in the file goes, with its units and tenants.\n\n\(sure)")
        XCTAssertEqual(Question.load(replace: true).text, "\(swaps)\n\n\(sure)")
        XCTAssertEqual(Question.load(replace: false, properties: true).text, sure, "nothing goes when the file's are added")
        XCTAssertTrue(Question.load(replace: true, properties: true).replaces)
        XCTAssertEqual(Question.load(replace: true, properties: true).yes, "Replace and load")
        XCTAssertFalse(Question.load(replace: false).replaces)
    }

    func testTheListOfAlbumsSaysWhichCoversAreSensitive() throws {
        func album(_ more: String) throws -> FileAlbum {
            try OneNASClient.decoder.decode(FileAlbum.self, from: Data(#"{"id": 1, "name": "Beach", "smart": false, "cover": 7, "files": 3, "mine": true\#(more)}"#.utf8))
        }
        XCTAssertEqual(try album(#", "cover_sensitive": true"#).coverSensitive, true)
        XCTAssertNil(try album("").coverSensitive)
    }
}
