import XCTest
import PDFKit
@testable import OneNAS

/// The web app's remaining pages against the test server: the PDF tools, many names at once,
/// earlier versions, forms, tidying up, sharing between accounts, locked folders, rules,
/// automations and reminders. A test takes away again whatever it made. They belong to
/// ServerTests so that its one sign-in does for them too.
extension ServerTests {
    /// Files made in a folder by a test, out of the Trash for good once it's over.
    private func clearing(_ tag: String, from folder: String, on c: OneNASClient) {
        addTeardownBlock { await Self.remove(tag, from: folder, on: c) }
    }

    func testAPDFIsPutTogetherCutAndPutBack() async throws {
        let c = try await client()
        let folder = "Bills/Utilities", tag = "test \(UUID().uuidString.prefix(6))"
        clearing(tag, from: folder, on: c)
        let bills = Array(try await c.browse(folder).files.filter { $0.ext == ".pdf" && !$0.name.contains("test ") }.prefix(2))
        var files: [PdfTools.Info] = []
        for bill in bills { files.append(try await c.pdfInfo(bill.id)) }
        XCTAssertEqual(files.count, 2)
        XCTAssertTrue(files.allSatisfy(\.pdf))

        // Two put together, the first page turned and a part of it blacked out
        var stack = PdfTools.Stack(files, read: 1)
        let pages = files.reduce(0) { $0 + $1.pages.count }
        XCTAssertEqual(stack.pages.count, pages)
        stack.choose(stack.pages[0].id)
        stack.turn()
        var first = stack.pages[0]
        first.marks = [PdfTools.PageMark(kind: .black, x: 0.1, y: 0.1, w: 0.3, h: 0.1)]
        stack.put(first)
        let made = try await c.pdfSave(stack.pages, name: "\(tag) together")
        let id = try XCTUnwrap(made.id)
        XCTAssertEqual(made.path, "\(folder)/\(tag) together.pdf")
        let info = try await c.pdfInfo(id)
        XCTAssertEqual(info.pages.count, pages)
        XCTAssertEqual(info.pages[0][0], files[0].pages[0][1], accuracy: 1)            // it lies on its side now
        XCTAssertEqual(info.pages[0][1], files[0].pages[0][0], accuracy: 1)

        // Cut into single pages, which are renamed in one go and get their names back in one go
        let parts = try await c.pdfSplit(id, every: 1).made
        XCTAssertEqual(parts.count, pages)
        let ids = parts.compactMap(\.id)
        XCTAssertEqual(ids.count, pages)
        let pattern = "\(tag) page {n:2}"
        let plan = try await c.renamePreview(ids: ids, pattern: pattern)
        XCTAssertEqual(plan.changes, pages)
        XCTAssertEqual(plan.rows.map(\.to), (1...pages).map { "\(folder)/\(tag) page 0\($0).pdf" })
        XCTAssertFalse(RenamePlan.list(plan.tokens ?? [:]).isEmpty)
        let done = try await c.renameApply(ids: ids, pattern: pattern)
        XCTAssertEqual(done.done, pages, "\(done.skipped)")
        let batch = try XCTUnwrap(done.batch)
        let records = try await c.moveRecords(days: 1)
        XCTAssertEqual(records.filter { $0.batch == batch && $0.undoneAt == nil }.count, pages)
        let undone = try await c.renameUndo(batch)
        XCTAssertEqual(undone.done, pages)
        let back = try await c.item(ids[0])
        XCTAssertEqual(back.path, parts[0].path)

        // Saved over itself with one page left, and then put back as it was
        let none = try await c.versions(of: id)
        XCTAssertTrue(none.isEmpty)
        let last = try XCTUnwrap(PdfTools.Stack([info], read: 2).pages.last)
        _ = try await c.pdfReplace(id, with: [last])
        let short = try await c.pdfInfo(id)
        XCTAssertEqual(short.pages.count, 1)
        let kept = try await c.versions(of: id)
        let version = try XCTUnwrap(kept.first)
        XCTAssertEqual(kept.count, 1)
        XCTAssertFalse(version.current)
        let before = try await c.data(c.versionURL(version.id, of: id))
        XCTAssertEqual(PDFDocument(data: before)?.pageCount, pages)
        try await c.putBack(version: version.id, of: id)
        let again = try await c.pdfInfo(id)
        XCTAssertEqual(again.pages.count, pages)
        // The one-page PDF is kept as well, but only when the NAS had read it by then
        let after = try await c.versions(of: id)
        XCTAssertTrue(after.contains { $0.id == version.id })
        XCTAssertFalse(after.contains { $0.current && $0.id != version.id })
    }

    /// A form's boxes are found, and what's typed in them is in the copy that's made of it.
    func testAFormIsFilledIn() async throws {
        let c = try await client()
        let folder = "Empty folder", tag = "form \(UUID().uuidString.prefix(6))"
        clearing(tag, from: folder, on: c)
        _ = try await c.upload(Self.form, name: "\(tag).pdf", to: folder)
        var item: Item?
        for _ in 0..<30 where item == nil {                     // the NAS lists it once it has looked at the folder again
            item = try await c.browse(folder).files.first { $0.name == "\(tag).pdf" }
            if item == nil { try await Task.sleep(for: .milliseconds(500)) }
        }
        let id = try XCTUnwrap(item).id
        let info = try await c.pdfInfo(id)
        XCTAssertEqual(info.form, 2)
        XCTAssertFalse(info.signed)
        let form = try await c.pdfForm(id)
        XCTAssertEqual(Set(form.open.map(\.kind)), ["text", "check"])
        let name = try XCTUnwrap(form.fields.first { $0.kind == "text" }), tick = try XCTUnwrap(form.fields.first { $0.kind == "check" })
        XCTAssertEqual(name.label, "Your name")
        let on = try XCTUnwrap(tick.boxes.first?.on)
        let filled = try await c.pdfFill(id, values: [name.name: "Mira Vale", tick.name: on], stamps: [:], lock: false, name: "\(tag) (filled in)")
        XCTAssertEqual(filled.path, "\(folder)/\(tag) (filled in).pdf")
        let copy = try await c.pdfForm(try XCTUnwrap(filled.id))
        XCTAssertEqual(copy.fields.first { $0.name == name.name }?.value, "Mira Vale")
        XCTAssertEqual(copy.fields.first { $0.name == tick.name }?.value, on)
        // Locked, the answers are part of the page and there's nothing left to fill in
        let locked = try await c.pdfFill(id, values: [name.name: "Mira Vale"], stamps: [:], lock: true, name: "\(tag) (locked)")
        let flat = try await c.pdfInfo(try XCTUnwrap(locked.id))
        XCTAssertEqual(flat.form, 0)
    }

    /// One page with a line to write on and a box to tick, written out by hand.
    private static let form: Data = {
        let objects = [
            "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [4 0 R 5 0 R] /DR << /Font << /Helv 6 0 R >> >> /DA (/Helv 12 Tf 0 g) >> >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /Helv 6 0 R >> >> /Annots [4 0 R 5 0 R] >>",
            "<< /Type /Annot /Subtype /Widget /FT /Tx /T (name) /TU (Your name) /Rect [72 700 300 720] /P 3 0 R /F 4 /DA (/Helv 12 Tf 0 g) >>",
            "<< /Type /Annot /Subtype /Widget /FT /Btn /T (agree) /TU (I agree) /Rect [72 660 86 674] /P 3 0 R /F 4 /AS /Off /V /Off /AP << /N << /Yes 7 0 R /Off 7 0 R >> >> >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            "<< /Type /XObject /Subtype /Form /BBox [0 0 14 14] /Length 0 >>\nstream\n\nendstream",
        ]
        var text = "%PDF-1.7\n", places: [Int] = []
        for (n, object) in objects.enumerated() {
            places.append(text.utf8.count)
            text += "\(n + 1) 0 obj\n\(object)\nendobj\n"
        }
        let table = text.utf8.count
        text += "xref\n0 \(objects.count + 1)\n0000000000 65535 f \n"
        for place in places { text += String(format: "%010d 00000 n \n", place) }
        text += "trailer\n<< /Size \(objects.count + 1) /Root 1 0 R >>\nstartxref\n\(table)\n%%EOF\n"
        return Data(text.utf8)
    }()

    /// Duplicates, Similar photos and Free up space: whatever there is, it adds up.
    func testWhatTakesUpRoom() async throws {
        let c = try await client()
        let same = try await c.duplicates(limit: 3)
        XCTAssertLessThanOrEqual(same.groups.count, 3)
        XCTAssertGreaterThanOrEqual(same.totalGroups, same.groups.count)
        for set in same.groups {
            XCTAssertGreaterThan(set.copies, 1)
            XCTAssertEqual(set.wasted, set.size * Int64(set.copies - 1))
            XCTAssertLessThanOrEqual(set.files.count, set.copies)
        }
        let pairs = try await c.duplicateFolders().pairs
        for pair in pairs {
            XCTAssertNotEqual(pair.a, pair.b)
            XCTAssertLessThanOrEqual(pair.files, max(pair.aFiles, pair.bFiles))
        }
        let alike = try await c.similarPhotos()
        XCTAssertGreaterThanOrEqual(alike.total, alike.groups.count)
        for set in alike.groups {
            XCTAssertGreaterThan(set.photos.count, 1)
            XCTAssertTrue(set.photos.contains { $0.id == set.best })
        }
        let plan = try await c.cleanupPlan()
        XCTAssertEqual(plan.bytes, plan.groups.reduce(0) { $0 + $1.bytes })
        for group in plan.groups { XCTAssertLessThanOrEqual(group.items.count, group.files) }
    }

    /// A folder shared with another account: it's on the owner's Shared page and on theirs, until it isn't.
    func testAFolderIsSharedWithAnAccount() async throws {
        let owner = try await client()
        let name = "guest-\(Int.random(in: 1000...9999))", secret = "Aa1-\(UUID().uuidString)"
        try await owner.addAccount(name: name, password: secret, role: "viewer", folders: ["Documents"])
        let accounts = try await owner.accounts()
        let account = try XCTUnwrap(accounts.first { $0.name == name })
        addTeardownBlock { try? await owner.deleteAccount(account.id) }

        try await owner.shareFolder("Recipes", with: [account.id])
        let mine = try await owner.sharedPage()
        XCTAssertTrue(mine.users.contains { $0.id == account.id })
        let share = try XCTUnwrap(mine.shares(of: "Recipes").first { $0.userId == account.id })
        XCTAssertEqual(mine.groups.first { $0.path == "Recipes" }?.names.contains(name), true)

        let guest = OneNASClient(base: Self.base)
        try await guest.login(password: secret, name: name)
        let theirs = try await guest.sharedPage()
        XCTAssertEqual(theirs.folders.map(\.path), ["Recipes"])
        let recipes = try await guest.browse("Recipes")
        XCTAssertFalse(recipes.files.isEmpty)
        try await owner.stopSharingFolder(share.id)
        let after = try await guest.sharedPage()
        XCTAssertTrue(after.folders.isEmpty)
        await guest.logout()
    }

    /// A folder is locked: OneNAS forgets what's inside, and shows it only once the password is given.
    func testALockedFolderOpensWithThePassword() async throws {
        let c = try await client()
        let tag = "locked \(UUID().uuidString.prefix(6))", path = "Empty folder/\(tag)"
        try await c.newFolder(in: "Empty folder", name: tag)
        _ = try await c.upload(Data("kept from sight".utf8), name: "letter.txt", to: path)
        _ = try await c.lockFolder(path)
        addTeardownBlock {
            try? await c.stopLocking(path, password: Self.password)
            _ = try? await c.trash(items: [], folders: [path])
            await Self.forget(tag, on: c)
        }
        let folders = try await c.lockedFolders()
        XCTAssertTrue(folders.contains(path))
        try await c.closeLocked()
        do {
            _ = try await c.lockedList(path)
            XCTFail("a locked folder was read without the password")
        } catch {
            XCTAssertTrue(FilesExtra.isShut(error), "\(error)")
        }
        _ = try await c.openLocked(password: Self.password)
        let inside = try await c.lockedList(path)
        XCTAssertEqual(inside.files.map(\.name), ["letter.txt"])
        let letter = try await c.data(c.lockedFileURL(try XCTUnwrap(inside.files.first).path))
        XCTAssertEqual(String(decoding: letter, as: UTF8.self), "kept from sight")
        try await c.closeLocked()
    }

    /// A rule and an automation, from making to deleting. Both are off, so neither files anything.
    func testRulesAndAutomations() async throws {
        let c = try await client()
        let name = "Test rule \(UUID().uuidString.prefix(6))"
        var rule = Filing.Rule.blank
        rule.name = name
        rule.enabled = false
        rule.field = "name"
        rule.pattern = "northwind"
        rule.addTags = ["power"]
        rule.targetFolder = "Bills/Power"
        let saved = try await c.makeRule(rule)
        addTeardownBlock { try? await c.deleteRule(saved.id) }
        XCTAssertFalse(saved.isNew)
        XCTAssertEqual(saved.body, rule.body)
        var made = saved
        made.priority = 7
        let changed = try await c.changeRule(made)
        XCTAssertEqual(changed.priority, 7)
        let hits = try await c.testRule(changed)
        XCTAssertGreaterThan(hits.matched, 0)
        XCTAssertTrue(hits.sample.allSatisfy { $0.path.localizedCaseInsensitiveContains("northwind") })
        let rules = try await c.filingRules()
        XCTAssertEqual(rules.first { $0.id == made.id }, changed)
        try await c.deleteRule(made.id)
        let left = try await c.filingRules()
        XCTAssertFalse(left.contains { $0.id == made.id })

        var auto = Filing.Automation(id: 0, name: name, enabled: false)
        auto.match.field = "name"
        auto.match.pattern = "northwind"
        auto.actions.folder = "Bills/{year}"
        auto.actions.review = true
        auto.actions.remindAfter = 3
        auto.actions.note = "Pay it"
        try await c.makeAutomation(auto)
        let all = try await c.automations()
        let mine = try XCTUnwrap(all.first { $0.name == name })
        addTeardownBlock { try? await c.deleteAutomation(mine.id) }
        XCTAssertFalse(mine.enabled)
        XCTAssertEqual(mine.match, auto.match)
        XCTAssertEqual(mine.actions.folder, "Bills/{year}")
        XCTAssertEqual(mine.actions.remindAfter, 3)
        XCTAssertEqual(mine.times, 0)
        let same = try await c.testAutomation(mine)
        XCTAssertEqual(same.matched, hits.matched)
        try await c.deleteAutomation(mine.id)
        let rest = try await c.automations()
        XCTAssertFalse(rest.contains { $0.id == mine.id })
    }

    func testAFilesReminders() async throws {
        let c = try await client()
        let bills = try await c.browse("Bills/Utilities").files
        let bill = try XCTUnwrap(bills.first)
        let words = "Test \(UUID().uuidString.prefix(6))"
        let day = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: 40, to: Calendar.current.startOfDay(for: .now)))
        let with = try await c.addReminder(item: bill.id, text: words, on: day, before: nil)
        let mine = try XCTUnwrap(with.first { $0.text == words })
        addTeardownBlock { try? await c.removeReminder(mine.id) }
        XCTAssertEqual(mine.onDate.map { Dates.dayText($0) }, Dates.dayText(day))
        XCTAssertEqual(mine.due.map { Dates.dayText($0) }, Dates.dayText(day))
        XCTAssertNil(mine.sentAt)
        let listed = try await c.reminders(item: bill.id)
        XCTAssertTrue(listed.contains(mine))
        try await c.removeReminder(mine.id)
        let after = try await c.reminders(item: bill.id)
        XCTAssertFalse(after.contains { $0.id == mine.id })
    }

    /// The add-ons that are on, and their pages. The test server has none on unless somebody added one.
    func testTheAddonsThatAreOn() async throws {
        let c = try await client()
        let on = try await c.addonPages()
        XCTAssertEqual(Set(on.map(\.id)).count, on.count)
        XCTAssertTrue(on.allSatisfy { !$0.name.isEmpty })
    }
}

/// What the same pages work out for themselves. No server needed.
extension ModelTests {
    private func info(_ id: Int, _ name: String, pages: Int, pdf: Bool = true) throws -> PdfTools.Info {
        let sizes = Array(repeating: "[612,792]", count: pages).joined(separator: ",")
        return try decode(#"{"id":\#(id),"name":"\#(name)","path":"Forms/\#(name)","pdf":\#(pdf),"pages":[\#(sizes)],"signed":false,"form":0}"#)
    }

    func testAPDFBeingPutTogetherSaysWhatItIs() throws {
        let manual = try info(1, "Boiler manual.pdf", pages: 3), club = try info(2, "Swim club.pdf", pages: 1), photo = try info(3, "Stub.jpg", pages: 1, pdf: false)
        var one = PdfTools.Stack([manual], read: 1)
        XCTAssertEqual(one.names, "Boiler manual.pdf")
        XCTAssertEqual(one.newName, "Boiler manual (edited)")
        XCTAssertFalse(one.changed)
        XCTAssertTrue(one.canReplace)
        XCTAssertTrue(one.canSplit)
        XCTAssertEqual(one.pages.map { one.number(of: $0.id) }, [1, 2, 3])
        // Moved about, it can still replace the PDF, but it isn't that PDF's own pages any more
        one.move(one.pages[2].id, to: one.pages[0].id)
        XCTAssertEqual(one.pages.map(\.page), [2, 0, 1])
        XCTAssertTrue(one.touched)
        XCTAssertTrue(one.canReplace)
        XCTAssertFalse(one.canSplit)
        one.chooseAll(true)
        one.remove()                                            // a PDF keeps at least one page
        XCTAssertEqual(one.pages.count, 3)
        one.choose(one.pages[0].id)
        XCTAssertFalse(one.allChosen)
        one.remove()
        XCTAssertEqual(one.pages.map(\.page), [2])
        one.saved()
        XCTAssertFalse(one.changed)

        var some = PdfTools.Stack([manual, club], read: 1)
        XCTAssertEqual(some.names, "Boiler manual.pdf and Swim club.pdf")
        XCTAssertEqual(some.newName, "Boiler manual (combined)")
        XCTAssertTrue(some.changed)
        XCTAssertFalse(some.touched)
        XCTAssertFalse(some.canReplace)
        some.add(photo, read: 1)
        XCTAssertEqual(some.names, "Boiler manual.pdf and 2 more")
        XCTAssertEqual(some.pages.count, 5)

        // Only a PDF can be replaced, and one page can't be cut up
        XCTAssertFalse(PdfTools.Stack([photo], read: 1).canReplace)
        XCTAssertTrue(PdfTools.Stack([club], read: 1).canReplace)
        XCTAssertFalse(PdfTools.Stack([club], read: 1).canSplit)
    }

    func testAChangedFilesPictureHasAnAddressOfItsOwn() {
        let c = OneNASClient(base: URL(string: "http://nas:8484")!)
        let then = Date(timeIntervalSince1970: 1_700_000_000.4)
        XCTAssertEqual(c.thumbURL(7, changed: then).absoluteString, "http://nas:8484/api/thumb/7?v=1700000000")
        XCTAssertEqual(c.thumbURL(7, large: true, changed: then).absoluteString, "http://nas:8484/api/thumb/7?size=large&v=1700000000")
        XCTAssertNotEqual(c.thumbURL(7, changed: then), c.thumbURL(7, changed: then.addingTimeInterval(60)))
        XCTAssertEqual(c.thumbURL(7).absoluteString, "http://nas:8484/api/thumb/7")
    }

    /// "Find a setting" finds what the web app's does, and every hit leads somewhere.
    func testSettingsAreFoundByTheWordsPeopleUse() throws {
        XCTAssertTrue(SettingHit.find("  ").isEmpty)
        XCTAssertTrue(SettingHit.find("zebra").isEmpty)
        XCTAssertEqual(Set(SettingHit.all.map(\.id)).count, SettingHit.all.count)
        XCTAssertEqual(SettingHit.find("password").first?.label, "Password")
        XCTAssertEqual(SettingHit.find("2fa").first?.label, "Two-step sign-in")
        XCTAssertEqual(SettingHit.find("backblaze").isEmpty, false)
        XCTAssertTrue(SettingHit.find("google drive").contains { $0.label == "Cloud drives" })
        XCTAssertTrue(SettingHit.find("immich key").contains { $0.field != nil }, "a setting by a word of its page and one of its own")
        // Every word has to be there, in any order
        XCTAssertEqual(SettingHit.find("key immich").map(\.id).sorted(), SettingHit.find("immich key").map(\.id).sorted())
        XCTAssertTrue(SettingHit.find("immich zebra").isEmpty)
        XCTAssertLessThanOrEqual(SettingHit.find("a").count, 25)
    }
}
