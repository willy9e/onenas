import XCTest
@testable import OneNAS

/// What Home, Coming up and the System pages work out on their own: the add-ons' cards, the notice
/// that moves are on hold, a number of days that's typed, the calendar's link, and what Status says of
/// the inbox, the key details and the pools.
final class InsightMoreTests: XCTestCase {
    private func decode<T: Decodable>(_ json: String) throws -> T { try OneNASClient.decode(Data(json.utf8)) }

    // ---------------------------------------------------------------- Home

    private func config(addons: String, me: String = #"{"name":"Sam","role":"owner","owner":true}"#) throws -> ServerConfig {
        try decode(#"{"version": "1", "me": \#(me), "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "addons": \#(addons)}"#)
    }

    func testAddonsWithACardAreAskedForOne() throws {
        let all = #"[{"id": "ai"}, {"id": "vehicles"}, {"id": "business"}, {"id": "rentals"}, {"id": "subscriptions"}, {"id": "recipes"}]"#
        let owner = try config(addons: all)
        XCTAssertEqual(AddonCard.wanted(on: owner, hiding: []), ["vehicles", "business", "rentals", "subscriptions"])
        XCTAssertEqual(AddonCard.wanted(on: owner, hiding: ["business", "rentals"]), ["vehicles", "subscriptions"])
        XCTAssertEqual(AddonCard.wanted(on: try config(addons: "[]"), hiding: []), [])
        // Until the NAS has said what's on, nothing is
        XCTAssertEqual(AddonCard.wanted(on: nil, hiding: []), [])
        // What's owed and spent is the owner's to know, and an account kept to folders gets none of it
        let viewer = try config(addons: all, me: #"{"name":"Alex","role":"viewer","owner":false,"folders":[]}"#)
        XCTAssertEqual(AddonCard.wanted(on: viewer, hiding: []), ["vehicles", "rentals"])
        let guest = try config(addons: all, me: #"{"name":"Kim","role":"viewer","owner":false,"folders":["Shared"]}"#)
        XCTAssertEqual(AddonCard.wanted(on: guest, hiding: []), [])
    }

    func testAnAddonsCardIsReadFromItsPagesAnswer() throws {
        let business: AddonCard.Business = try decode(#"""
        {"year": 2026, "income": 1200.5, "expenses": 80, "invoices": [{"id": 1, "amount": 240}], "unpaid": [], "owed": 240, "overdue": "90.25",
         "clients": [], "settings": {"name": "Oak Studio", "address": ""}}
        """#)
        XCTAssertEqual(business, AddonCard.Business(name: "Oak Studio", owed: 240, overdue: 90.25, income: 1200.5, year: 2026, hasInvoices: true))
        let quiet: AddonCard.Business = try decode(#"{"year": 2026, "income": 0, "invoices": [], "unpaid": [], "owed": 0, "overdue": 0, "settings": {"name": null}}"#)
        XCTAssertFalse(quiet.hasInvoices)
        XCTAssertEqual(quiet.name, "")

        let subscriptions: AddonCard.Subscriptions = try decode(#"""
        {"subscriptions": [{"name": "One", "active": false}, {"name": "Two", "active": true}], "per_month": 21.98, "per_year": 263.76, "trials": [{"name": "Three"}]}
        """#)
        XCTAssertEqual(subscriptions, AddonCard.Subscriptions(perMonth: 21.98, perYear: 263.76, trials: 1, isAny: true))
        let ended: AddonCard.Subscriptions = try decode(#"{"subscriptions": [{"active": false}], "per_month": 0, "per_year": 0, "trials": []}"#)
        XCTAssertFalse(ended.isAny)

        let properties: [AddonCard.Property] = try decode(#"[{"id": 4, "name": "Duplex", "address": "", "n": 12, "year_total": 1830.0, "next_date": null, "year": 2026}]"#)
        XCTAssertEqual(properties, [AddonCard.Property(id: 4, name: "Duplex", documents: 12, total: 1830, year: 2026)])

        let vehicles: [AddonCard.Vehicle] = try decode(#"""
        [{"id": 1, "name": "Van", "overdue": 2, "next": {"what": "Oil change", "due_on": "2027-01-12"}, "miles_now": 41200.0},
         {"id": 2, "name": "Bike", "overdue": 0, "next": null, "miles_now": null}]
        """#)
        XCTAssertEqual(vehicles.map(\.overdue), [2, 0])
        XCTAssertEqual(vehicles[0].next?.what, "Oil change")
        XCTAssertNotNil(vehicles[0].next?.dueOn)
        XCTAssertNil(vehicles[1].next)
        XCTAssertNil(vehicles[1].miles)
    }

    func testAnAddonsCardSpeaksInTheWebAppsWords() throws {
        var business = AddonCard.Business(name: "", owed: 240, overdue: 0, income: 0, year: 2026, hasInvoices: true)
        XCTAssertEqual(AddonHomeCard.owed(business), "owed to you")
        business.overdue = 90
        XCTAssertEqual(AddonHomeCard.owed(business), "owed to you, \(try XCTUnwrap(Words.money(90))) overdue")

        var property = AddonCard.Property(id: 1, name: "Duplex", documents: 12, total: 1830, year: 2026)
        XCTAssertEqual(AddonHomeCard.says(property), "12 docs · \(try XCTUnwrap(Words.money(1830))) in 2026")
        (property.documents, property.total) = (1, 0)
        XCTAssertEqual(AddonHomeCard.says(property), "1 doc")

        let day = try XCTUnwrap(Dates.parse("2027-01-12"))
        var car = AddonCard.Vehicle(id: 1, name: "Van", overdue: 0, next: .init(what: "Oil change", dueOn: day), miles: 41200)
        XCTAssertEqual(AddonHomeCard.says(car), "Oil change \(day.asDay)")
        car.next?.dueOn = nil
        XCTAssertEqual(AddonHomeCard.says(car), "Oil change")
        car.next = nil
        XCTAssertEqual(AddonHomeCard.says(car), "\(41200.formatted()) mi")
        car.miles = nil
        XCTAssertEqual(AddonHomeCard.says(car), "")
    }

    func testTheHoldNoticeSaysWhyAndWhatToDo() {
        let many = Changes.Hold(text: "412 files changed in an hour.", by: "changes")
        XCTAssertFalse(many.isMove)
        XCTAssertTrue(many.words.hasPrefix("412 files changed in an hour. So good copies aren't replaced by damaged ones."))
        // A move that isn't finished has a way on of its own: nobody is to say the changes were theirs
        let move = Changes.Hold(text: "This NAS took over from another one.", by: "move")
        XCTAssertTrue(move.isMove)
        XCTAssertEqual(move.words, "This NAS took over from another one.")
        XCTAssertTrue(Changes.Hold(text: nil, by: "owner").words.hasPrefix("So good copies"))
        // The main folder came up empty: that's nobody's computer, and there's none to turn off
        let main = Changes.Hold(text: "The main folder came up empty.", by: "main")
        XCTAssertEqual(main.words, "The main folder came up empty. So good copies aren't cleared out for an empty folder.")
        XCTAssertEqual([main, many].map(\.goingOn), ["I took them out: carry on", "These changes were mine: carry on"])
    }

    // ---------------------------------------------------------------- Coming up

    func testAnyNumberOfDaysTheNASTakesCanBeTyped() {
        for (typed, days) in [("45", 45), (" 7 ", 7), ("3650", 3650), ("1", 1), ("٣٠", 30)] {
            XCTAssertEqual(DuePieces.days(typed: typed), days, typed)
        }
        for typed in ["", " ", "0", "3651", "99999999999999999999", "-5", "4.5", "ten"] {
            XCTAssertNil(DuePieces.days(typed: typed), typed)
        }
        XCTAssertEqual(DueView.range(30), "Next 30 days")
        XCTAssertEqual(DueView.range(365), "Next year")
        XCTAssertEqual(DueView.range(1), "Next day")
    }

    func testTheCalendarsLinkGoesToGoogleWhole() {
        XCTAssertEqual(DuePieces.google("https://nas.example.com:8484/calendar/a-B_9.ics")?.absoluteString,
                       "https://calendar.google.com/calendar/r?cid=webcal%3A%2F%2Fnas.example.com%3A8484%2Fcalendar%2Fa-B_9.ics")
        // Nothing in it is taken for a part of Google's own address
        XCTAssertEqual(DuePieces.google("http://nas.example.com/c.ics?a=1&b=2")?.query(percentEncoded: true),
                       "cid=webcal%3A%2F%2Fnas.example.com%2Fc.ics%3Fa%3D1%26b%3D2")
        XCTAssertNil(DuePieces.google(nil))
        XCTAssertNil(DuePieces.google("ftp://nas.example.com/c.ics"))
    }

    func testALinkOnlyTheHomeNetworkReachesIsNoUseToGoogle() {
        for link in ["http://192.168.1.10:8484/calendar/a.ics", "http://nas.local:8484/calendar/a.ics", "http://100.101.102.103/calendar/a.ics",
                     "http://NAS:8484/calendar/a.ics", "http://localhost:8484/calendar/a.ics", "http://[fd00::1]:8484/calendar/a.ics"] {
            XCTAssertTrue(DuePieces.isPrivate(link), link)
        }
        for link in ["https://nas.example.com/calendar/a.ics", "https://203.0.113.9:8484/calendar/a.ics"] {
            XCTAssertFalse(DuePieces.isPrivate(link), link)
        }
        XCTAssertFalse(DuePieces.isPrivate(nil))
    }

    // ---------------------------------------------------------------- Status

    private let stats = #""totals": {"n": 10, "bytes": 2048}, "kinds": [{"kind": "pdf", "n": 10, "bytes": 2048}], "pending": 2, "errors": [], "status": [{"status": "done", "n": 7}, {"status": "error", "n": 3}], "state": {"ai_ok": "1", "last_scan": null, "scan_running": "0"}, "immich": false"#

    func testStatusReadsTheRestOfTheNumbers() throws {
        let counts: Insight.Counts = try decode(#"{\#(stats), "due_30": 4, "missing_details": 1204, "categories": [{"category": "Taxes", "n": 6}, {"category": "(untagged)", "n": 4}]}"#)
        XCTAssertEqual(counts.stats.totals.n, 10)
        XCTAssertEqual(counts.stats.unreadable, 3)
        XCTAssertEqual(counts.dueSoon, 4)
        XCTAssertEqual(counts.missingDetails, 1204)
        XCTAssertEqual(counts.categories.map(\.name), ["Taxes", ""])
        XCTAssertEqual(StatusCategoriesCard.search(counts.categories[0]).category, "Taxes")
        XCTAssertEqual(StatusCategoriesCard.search(counts.categories[1]).category, "__none__")
        // A NAS that doesn't count them still has its other numbers
        let old: Insight.Counts = try decode("{\(stats)}")
        XCTAssertEqual(old.stats.pending, 2)
        XCTAssertEqual(old.missingDetails, 0)
        XCTAssertEqual(old.categories, [])
    }

    func testTheKeyDetailsCardCounts() {
        XCTAssertEqual(StatusDetailsCard.soon(1), "1 thing due or ending in the next 30 days")
        XCTAssertEqual(StatusDetailsCard.soon(12), "12 things due or ending in the next 30 days")
        XCTAssertEqual(StatusDetailsCard.missing(0), "All documents have key details.")
        XCTAssertEqual(StatusDetailsCard.missing(1), "1 document was read before key details existed.")
        XCTAssertEqual(StatusDetailsCard.missing(20), "20 documents were read before key details existed.")
        XCTAssertEqual(StatusDetailsCard.queued(20), "Queued 20 files.")
    }

    func testTheInboxCardSaysWhatComesIn() throws {
        let intake: Insight.Intake = try decode(#"""
        {"online": true, "inbox": "Inbox", "in_inbox": 3, "auto_file": true, "mail_enabled": true, "mail_last": "2026-12-24T10:00:00+00:00", "mail_error": "",
         "mail_recent": [{"sender": "a@example.com", "subject": "Bill", "files": ["a.pdf"], "at": "2026-12-24T10:00:00+00:00"}], "mail_emails": 12, "mail_files": 41,
         "ocr": {"done": 1204, "queued": 2}, "pdf_unchecked": 45}
        """#)
        XCTAssertEqual(StatusInboxCard.waiting(intake), "3 files waiting · auto-filing on")
        XCTAssertEqual(StatusInboxCard.mail(intake), "41 attachments from 12 emails")
        XCTAssertNil(intake.mailError)          // an empty one is none
        XCTAssertEqual(intake.ocr["done"], 1204)
        XCTAssertEqual(intake.pdfUnchecked, 45)
        // No inbox folder, no email
        let off: Insight.Intake = try decode(#"{"online": false, "inbox": null, "in_inbox": 1, "auto_file": false, "mail_enabled": false, "mail_last": null, "mail_error": null, "ocr": {}}"#)
        XCTAssertEqual(off.inbox, "")
        XCTAssertFalse(off.mailEnabled)
        XCTAssertEqual(StatusInboxCard.waiting(off), "1 file waiting")
        // Why the last check of the mailbox failed is told after email was switched off, too: that's no trouble
        func troubled(online: Bool = true, mail: Bool, error: String) throws -> Bool {
            let one: Insight.Intake = try decode(#"{"online": \#(online), "inbox": "Inbox", "in_inbox": 0, "auto_file": false, "mail_enabled": \#(mail), "mail_error": "\#(error)", "ocr": {}}"#)
            return one.isTroubled
        }
        XCTAssertTrue(try troubled(mail: true, error: "The mail server said no"))
        XCTAssertFalse(try troubled(mail: false, error: "The mail server said no"))
        XCTAssertFalse(try troubled(mail: true, error: ""))
        XCTAssertTrue(try troubled(online: false, mail: false, error: ""))
        XCTAssertThrowsError(try decode(#"{"detail": "Not found"}"#) as Insight.Intake)
    }

    /// Most of the PDFs that couldn't be made searchable only need a password, and one that was read with it since
    /// isn't among them any more. The NAS's own count goes on having them all.
    func testTheInboxCardSaysWhichPDFsCouldNotBeMadeSearchable() throws {
        func intake(_ more: String) throws -> Insight.Intake {
            try decode(#"{"online": true, "inbox": "Inbox", "in_inbox": 0, "auto_file": false, "mail_enabled": false, "ocr": {"done": 4, "failed": 7}\#(more)}"#)
        }
        let some = try intake(#"""
        , "ocr_failed": [{"id": 5, "name": "a.pdf", "path": "Bank/a.pdf", "lock": "ask", "why": "it's locked"}, {"id": 6, "name": "b.pdf", "path": "b.pdf", "lock": "skip", "why": ""},
                         {"id": 7, "name": "c.pdf", "path": "c.pdf", "lock": null, "why": "a page is broken"}, {"id": 8, "name": "d.pdf", "path": "d.pdf", "lock": null, "why": ""}]
        """#)
        let those = try XCTUnwrap(some.unmade)
        XCTAssertEqual(those.map(\.id), [5, 6, 7, 8])
        XCTAssertEqual(those.map(\.reason), [nil, "You skipped its password", "Couldn't be converted: a page is broken", "Couldn't be converted: no reason given"])
        XCTAssertEqual(StatusInboxCard.unmade(those).locked, "2 need a password.")
        XCTAssertEqual(StatusInboxCard.unmade(those).broken, "2 couldn't be converted.")
        XCTAssertEqual(StatusInboxCard.unmade([those[0]]).locked, "1 needs a password.")
        XCTAssertNil(StatusInboxCard.unmade([those[0]]).broken)
        XCTAssertEqual(try intake(#", "ocr_failed": []"#).unmade, [])
        XCTAssertNil(try intake("").unmade, "an older NAS says only how many")
    }

    func testDrivesOnACableAreToldApart() {
        func drive(_ name: String, usb: Bool?) -> Drive { Drive(name: name, key: name, type: "HDD", status: "ok", notes: [], usb: usb) }
        func parts(_ drives: [Drive]) -> [String] { Drive.parts(drives).map { "\($0.title ?? "-"): \($0.drives.map(\.name).joined(separator: ","))" } }
        XCTAssertEqual(parts([drive("a", usb: false), drive("b", usb: true), drive("c", usb: false)]), ["Inside the NAS: a,c", "Connected by USB: b"])
        XCTAssertEqual(parts([drive("a", usb: nil), drive("b", usb: true)]), ["Other drives: a", "Connected by USB: b"])
        XCTAssertEqual(parts([drive("b", usb: true)]), ["Connected by USB: b"])
        XCTAssertEqual(parts([drive("a", usb: false), drive("c", usb: nil)]), ["-: a,c"])
    }

    func testPoolsThatNeedALookComeFirst() throws {
        let storage: Insight.Storage = try decode(#"""
        {"available": true, "disks": [], "volumes": [], "main": "/data", "pools": [{"name": "md1", "state": "healthy"}, {"name": "md2", "state": "degraded"}, {"name": "md3", "state": "checking"}]}
        """#)
        XCTAssertEqual(StatusPoolsCard.ordered(storage.pools).map(\.name), ["md2", "md1", "md3"])
    }

    // ---------------------------------------------------------------- Apps

    func testAppsSaysWhetherAnAlertIsSent() {
        XCTAssertEqual(NasAppsView.news(alerts: true, canSend: true), "An alert is sent when a newer image is published.")
        // Until the NAS has said, the choice stands as it was made
        XCTAssertEqual(NasAppsView.news(alerts: true, canSend: nil), NasAppsView.news(alerts: true, canSend: true))
        XCTAssertEqual(NasAppsView.news(alerts: true, canSend: false), "A newer image only shows here: alerts aren't set up yet.")
        // Nobody who has them off is told to set them up
        XCTAssertEqual(NasAppsView.news(alerts: false, canSend: false), NasAppsView.news(alerts: false, canSend: true))
    }
}
