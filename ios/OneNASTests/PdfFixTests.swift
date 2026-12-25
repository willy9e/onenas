import XCTest
@testable import OneNAS

/// The rules that keep Edit pages, Fill in form and Rename from doing something to a file that isn't
/// what was seen on the screen. No server needed.
final class PdfFixTests: XCTestCase {
    private func decode<T: Decodable>(_ json: String) throws -> T { try OneNASClient.decoder.decode(T.self, from: Data(json.utf8)) }

    private func pdf(pages: Int) throws -> PdfTools.Info {
        let sizes = Array(repeating: "[612, 792]", count: pages).joined(separator: ",")
        return try decode(#"{"id": 7, "name": "Archive.pdf", "path": "Bills/Archive.pdf", "pdf": true, "pages": [\#(sizes)]}"#)
    }

    /// The NAS lists 3,000 pages and doesn't say that there are more: saved in place of the original,
    /// they'd be all that's left of it.
    func testAPDFThatMayHaveMorePagesIsNotReplaced() throws {
        let whole = PdfTools.Stack([try pdf(pages: 2999)], read: 1)
        XCTAssertTrue(whole.canReplace)
        XCTAssertTrue(whole.canSplit)
        let cut = PdfTools.Stack([try pdf(pages: 3000)], read: 1)
        XCTAssertFalse(cut.canReplace)
        // The NAS splits the file it has, all of it
        XCTAssertTrue(cut.canSplit)
        XCTAssertEqual(cut.files[0].cutNote(alone: true),
                       "Only the first \(3000.formatted()) pages of a PDF can be shown here. If Archive.pdf has more, they won't be in what you save, so it can't replace the original.")
    }

    /// A newer NAS says how many there are.
    func testAPDFWithMorePagesThanTheNASLists() throws {
        func info(_ total: Int) throws -> PdfTools.Info {
            try decode(#"{"id": 7, "name": "Archive.pdf", "path": "Archive.pdf", "pdf": true, "pages": [[612, 792], [612, 792]], "total": \#(total), "state": "17-a"}"#)
        }
        let whole = try info(2), cut = try info(3412)
        XCTAssertFalse(whole.isCut)
        XCTAssertTrue(PdfTools.Stack([whole], read: 1).canReplace)
        XCTAssertTrue(cut.isCut)
        XCTAssertFalse(PdfTools.Stack([cut], read: 1).canReplace)
        XCTAssertEqual(cut.cutNote(alone: true), "Only the first 2 of its \(3412.formatted()) pages are shown here. The rest won't be in what you save, so it can't replace the original.")
        XCTAssertEqual(cut.cutNote(alone: false), "Only the first 2 of Archive.pdf's \(3412.formatted()) pages are shown here. The rest won't be in what you save.")
        XCTAssertEqual(cut.asRead, "17-a")
        XCTAssertEqual(try pdf(pages: 1).asRead, "")
    }

    func testHowManyPagesEachFileOfASplitGets() {
        XCTAssertEqual(PdfTools.each(""), 1)            // what the empty field shows
        XCTAssertEqual(PdfTools.each(" 50 "), 50)
        XCTAssertEqual(PdfTools.each("٥٠"), 50)
        XCTAssertEqual(PdfTools.each("۱۲"), 12)
        XCTAssertEqual(PdfTools.each("३"), 3)
        for no in ["0", "٠", "-2", "1.5", "½", "two", "1 0", "99999999999999999999999"] {
            XCTAssertNil(PdfTools.each(no), no)
        }
    }

    // ---------------------------------------------------------------- a form's answers

    private func form(name: String, state: String) throws -> PdfTools.Form {
        var form: PdfTools.Form = try decode("""
        {"id": 7, "name": "Lease.pdf", "path": "Lease.pdf", "pages": [[612, 792], [612, 792]], "fields": [
            {"name": "name", "kind": "text", "label": "Name", "value": "\(name)", "options": [], "multiline": false, "required": false, "readonly": false, "edit": false, "boxes": []}
        ]}
        """)
        form.state = state
        return form
    }

    /// Locking closes the boxes that aren't listed as well, so the NAS refuses it, and it isn't offered.
    @MainActor func testAFormWithMoreBoxesThanAreListedIsntLocked() throws {
        var form = try form(name: "", state: "a")
        XCTAssertTrue(PdfTools.FormSaveSheet.canLock(form))         // an older NAS doesn't say
        form.more = false
        XCTAssertTrue(PdfTools.FormSaveSheet.canLock(form))
        form.more = true
        XCTAssertFalse(PdfTools.FormSaveSheet.canLock(form))
    }

    /// What the PDF holds by now is no change to it, and a signature stays on the PDF it was put on.
    func testAnswersGoOnWithTheFormAsItIsNow() throws {
        let empty = try form(name: "", state: "a")
        var answers = PdfTools.Answers()
        answers[empty.fields[0]] = "Ann Lee"
        answers.sign(1, [PdfTools.PageMark(kind: .stamp, x: 0.1, y: 0.1, w: 0.2, h: 0.1)], on: empty)
        XCTAssertFalse(answers.follow(empty))
        XCTAssertEqual(answers.values, ["name": "Ann Lee"])
        XCTAssertTrue(answers.isSigned)
        // Changed some other way: the answer is still one, and the page may have another number
        var other = answers
        XCTAssertTrue(other.follow(try form(name: "Bob", state: "b")))
        XCTAssertEqual(other.values, ["name": "Ann Lee"])
        XCTAssertFalse(other.isSigned)
        XCTAssertFalse(other.follow(try form(name: "Bob", state: "c")))
        // Filled in after all, by a save that wasn't heard of
        XCTAssertTrue(answers.follow(try form(name: "Ann Lee", state: "b")))
        XCTAssertTrue(answers.isEmpty)
    }

    /// The NAS calls its owner "Owner", and an account can be called that as well.
    func testTheOwnerAndAnAccountOfThatNameAreTwo() {
        XCTAssertNotEqual(PdfTools.whose(Me(name: "Owner", role: "owner", owner: true)), PdfTools.whose(Me(name: "Owner", role: "editor", owner: false)))
    }

    // ---------------------------------------------------------------- what's laid on a page

    private let paper = CGSize(width: 326, height: 422)

    /// A line of print is about 7 points high on a phone, thinner than a finger: a tap finds the box
    /// that's nearest to it, and a finger that slid a little hasn't drawn one.
    func testATapFindsTheMarkItIsFor() {
        let first = PdfTools.PageMark(kind: .black, x: 0.1, y: 0.10, w: 0.8, h: 7 / 422)
        let second = PdfTools.PageMark(kind: .black, x: 0.1, y: 0.20, w: 0.8, h: 7 / 422)
        let marks = [first, second]
        func at(_ x: Double, _ y: Double) -> PdfTools.PageMark.ID? { PdfTools.mark(at: CGPoint(x: x, y: y), on: paper, of: marks) }
        XCTAssertEqual(at(100, 45), first.id)
        XCTAssertEqual(at(100, 60), first.id)           // 11 points under it, 24 over the other
        XCTAssertEqual(at(100, 72), second.id)
        XCTAssertNil(at(100, 200))
        func drew(_ w: Double, _ h: Double) -> PdfTools.PageMark { PdfTools.PageMark(kind: .black, x: 0.5, y: 0.5, w: w / 326, h: h / 422) }
        XCTAssertTrue(PdfTools.isTap(drew(0, 0), on: paper))
        XCTAssertTrue(PdfTools.isTap(drew(4, 3), on: paper))
        XCTAssertFalse(PdfTools.isTap(drew(60, 3), on: paper))
    }

    /// The NAS blacks out first and stamps after, so a signature on a black box is on top of it.
    func testStampsLieOverWhatIsBlackedOut() {
        let stamp = PdfTools.PageMark(kind: .stamp, x: 0.2, y: 0.2, w: 0.2, h: 0.1)
        let black = PdfTools.PageMark(kind: .black, x: 0.1, y: 0.1, w: 0.5, h: 0.5)
        XCTAssertEqual(PdfTools.laid([stamp, black]).map(\.id), [black.id, stamp.id])
        XCTAssertEqual(PdfTools.mark(at: CGPoint(x: 0.3 * 326, y: 0.25 * 422), on: paper, of: [stamp, black]), stamp.id)
    }

    func testASignatureIsWhatIsOnItsPad() {
        let pad = CGSize(width: 100, height: 50)
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x, y: y) }
        // All on it, and a dot
        XCTAssertEqual(PdfTools.onPad([[p(1, 1), p(2, 3), p(100, 50)], [p(5, 5)]], pad), [[p(1, 1), p(2, 3), p(100, 50)], [p(5, 5)]])
        // Off the lower edge and back on it: what's between isn't there
        XCTAssertEqual(PdfTools.onPad([[p(10, 40), p(10, 60), p(30, 60), p(30, 40)]], pad), [[p(10, 40), p(10, 50)], [p(30, 50), p(30, 40)]])
        // Across a corner without a point on the pad itself
        XCTAssertEqual(PdfTools.onPad([[p(-10, 20), p(20, -10)]], pad), [[p(0, 10), p(10, 0)]])
        XCTAssertEqual(PdfTools.onPad([[p(10, 60), p(90, 70)], [p(-1, 5)], []], pad), [])
    }

    // ---------------------------------------------------------------- a rename that wasn't heard of

    private func plan(_ rows: String, changes: Int) throws -> RenamePlan { try decode(#"{"rows": [\#(rows)], "changes": \#(changes)}"#) }

    func testARenameIsKnownByTheNamesTheFilesHaveNow() throws {
        let sent = try plan("""
        {"id": 1, "from": "Bills/gas.pdf", "to": "Bills/2026-12 gas.pdf"}, {"id": 2, "from": "Bills/water.pdf", "to": "Bills/2026-12 water.pdf"},
        {"id": 3, "from": "Bills/odd.pdf", "error": "no date"}, {"id": 4, "from": "Bills/2026-12 rent.pdf", "to": "Bills/2026-12 rent.pdf", "same": true}
        """, changes: 2)
        XCTAssertNil(sent.outcome(now: sent))
        // One so far. What the pattern would make of the new names is no matter.
        var now = try plan("""
        {"id": 1, "from": "Bills/2026-12 gas.pdf", "to": "Bills/2026-12 2026-12 gas.pdf"}, {"id": 2, "from": "Bills/water.pdf", "to": "Bills/2026-12 water.pdf"},
        {"id": 3, "from": "Bills/odd.pdf", "error": "no date"}, {"id": 4, "from": "Bills/2026-12 rent.pdf", "to": "Bills/2026-12 2026-12 rent.pdf"}
        """, changes: 3)
        var did = try XCTUnwrap(sent.outcome(now: now))
        XCTAssertEqual(did.done, 1)
        XCTAssertEqual(did.skipped.map(\.id), [2, 3])
        now.rows[1].from = "Bills/2026-12 water.pdf"
        did = try XCTUnwrap(sent.outcome(now: now))
        XCTAssertEqual(did.done, 2)
        XCTAssertEqual(did.skipped, [RenameDone.Skip(id: 3, reason: "no date")])
        // Moved by something else meanwhile isn't renamed
        now = sent
        now.rows[0].from = "Taxes/gas.pdf"
        XCTAssertNil(sent.outcome(now: now))
    }

    func testARenameIsFoundAmongTheMoves() throws {
        let sent = try plan(#"{"id": 1, "from": "Bills/gas.pdf", "to": "Bills/2026-12 gas.pdf"}"#, changes: 1)
        func move(_ id: Int, item: Int, to: String, batch: String?, undone: Date? = nil) -> Filing.Move {
            Filing.Move(id: id, itemId: item, fromPath: "Bills/gas.pdf", toPath: to, movedAt: .now, undoneAt: undone, batch: batch)
        }
        XCTAssertEqual(sent.batch(in: [move(9, item: 1, to: "Taxes/gas.pdf", batch: "rename-c"), move(8, item: 2, to: "Bills/2026-12 gas.pdf", batch: "rename-b"),
                                       move(7, item: 1, to: "Bills/2026-12 gas.pdf", batch: "rename-a")]), "rename-a")
        XCTAssertNil(sent.batch(in: [move(7, item: 1, to: "Bills/2026-12 gas.pdf", batch: "rename-a", undone: .now), move(6, item: 1, to: "Bills/2026-12 gas.pdf", batch: nil)]))
    }

    func testWhichFailuresTheNASMayHaveDoneItAfter() {
        for maybe in [APIError.unreachable("OneNAS took too long to answer."), .notOneNAS, .server(status: 502, message: "")] {
            XCTAssertTrue(OneNASClient.mayHaveDone(maybe), "\(maybe)")
        }
        for no in [APIError.notSignedIn, .notAllowed(""), .notFound(""), .server(status: 400, message: ""), .server(status: 409, message: "")] {
            XCTAssertFalse(OneNASClient.mayHaveDone(no), "\(no)")
        }
        XCTAssertFalse(OneNASClient.mayHaveDone(CancellationError()))
    }

    // ---------------------------------------------------------------- what a file is now

    /// Says what each file is, or that it's gone, and keeps what was asked.
    private final class Files: URLProtocol {
        static let tags = Locked<[String: String]>([:])
        static let asked = Locked<[URLRequest]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            Self.asked.value.append(request)
            guard let url = request.url else { return }
            let tag = Self.tags.value[url.lastPathComponent]
            guard let http = HTTPURLResponse(url: url, statusCode: tag == nil ? 404 : 206, httpVersion: "HTTP/1.1", headerFields: tag.map { ["ETag": $0] } ?? [:]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data((tag == nil ? #"{"detail": "Not Found"}"# : "P").utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    func testAFileThatChangedOrWentIsFound() async throws {
        Files.tags.value = ["7": "\"a\"", "8": "\"b\""]
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Files.self]
        let nas = OneNASClient(base: try XCTUnwrap(URL(string: "http://nas:8484")), token: "abc", session: URLSession(configuration: setup))
        var one = try pdf(pages: 1), two = one
        two.id = 8
        (one.state, two.state) = ("\"a\"", "\"b\"")
        var changed = try await nas.pdfChanged([one, two])
        XCTAssertNil(changed)
        // From the file's first byte the NAS takes it for the file being opened, and writes that down
        XCTAssertEqual(Files.asked.value.map { $0.value(forHTTPHeaderField: "Range") }, ["bytes=1-1", "bytes=1-1"])
        Files.tags.value["8"] = "\"c\""
        changed = try await nas.pdfChanged([one, two])
        XCTAssertEqual(changed?.id, 8)
        Files.tags.value["7"] = nil
        changed = try await nas.pdfChanged([one, two])
        XCTAssertEqual(changed?.id, 7)
    }
}
