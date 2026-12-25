import XCTest
@testable import OneNAS

/// What the pages about the NAS itself work out on their own: Status, an app's page, and Import when
/// there are more exports than go at a time.
final class InsightFixTests: XCTestCase {
    private func check(_ state: String?, said: String = "", link: String? = nil, at: String? = nil, key: String = "ai") -> CheckRow {
        CheckRow(key: key, name: "The AI", icon: "ask", state: state, said: said, fix: "", link: link, at: at)
    }

    // ---------------------------------------------------------------- Status

    func testACheckLeadsToWhereItsAdviceCanBeFollowed() {
        XCTAssertEqual(StatusView.way(from: check("warn", link: "#/settings/updates")), .setting("updates"))
        XCTAssertEqual(StatusView.way(from: check("off", link: "#/photos")), .web(route: "settings/ai", title: "Smart features"))
        XCTAssertEqual(StatusView.way(from: check("fail", link: "#/settings/drives")), Page.pools.route)
        XCTAssertEqual(StatusView.way(from: check("fail", link: "#/cleanup")), Page.cleanup.route)
        // What these say to do is done on Status itself
        XCTAssertNil(StatusView.way(from: check("off", link: "#/settings/backups")))
        XCTAssertNil(StatusView.way(from: check("fail", link: "#/status")))
        // Nothing to do about one that works or hasn't run, and no way there without a link
        XCTAssertNil(StatusView.way(from: check("ok", link: "#/settings/updates")))
        XCTAssertNil(StatusView.way(from: check(nil, link: "#/settings/updates")))
        XCTAssertNil(StatusView.way(from: check("fail", link: "")))
    }

    func testTheNewerWordOnACheckIsTheOneShown() {
        let ten = "2026-12-24T10:00:00+00:00", eleven = "2026-12-24T11:00:00+00:00"
        func shown(_ listed: CheckRow, _ found: CheckRow) -> String { StatusView.latest([listed], found: [found.key: found])[0].said }
        XCTAssertEqual(shown(check("ok", said: "listed", at: ten), check("fail", said: "found", at: eleven)), "found")
        XCTAssertEqual(shown(check("ok", said: "listed", at: eleven), check("fail", said: "found", at: ten)), "listed")
        // One the NAS couldn't do keeps the time it had, if any, and stands until the NAS has a newer
        XCTAssertEqual(shown(check("ok", said: "listed", at: ten), check("fail", said: "found", at: ten)), "found")
        XCTAssertEqual(shown(check(nil, said: "listed"), check("fail", said: "found")), "found")
        XCTAssertEqual(shown(check("ok", said: "listed", at: ten), check("fail", said: "found")), "listed")
        // What was found of one check says nothing about another
        XCTAssertEqual(shown(check("ok", said: "listed", at: ten, key: "mail"), check("fail", said: "found", at: eleven)), "listed")
    }

    func testWhatCouldntBeReadIsNamed() {
        XCTAssertNil(StatusView.unread([]))
        XCTAssertEqual(StatusView.unread(["the drives", "the backups"]), "Couldn't be read just now: the drives, the backups. Pull down to try again.")
    }

    /// The number tiles: as many across as fit, and never a hole beside the last.
    func testTilesFillTheirRows() {
        func rows(_ n: Int, _ width: CGFloat, least: CGFloat = 150) -> [Int] { Upkeep.Tiles.rows(of: n, in: width, least: least, gap: 10) }
        XCTAssertEqual(rows(4, 360), [2, 2])
        XCTAssertEqual(rows(3, 360), [2, 1])
        XCTAssertEqual(rows(3, 760), [3])
        XCTAssertEqual(rows(5, 760), [3, 2])
        XCTAssertEqual(rows(7, 760), [4, 3])
        // The largest text sizes, and no room at all: one under another
        XCTAssertEqual(rows(3, 360, least: .infinity), [1, 1, 1])
        XCTAssertEqual(rows(2, 0), [1, 1])
        XCTAssertEqual(rows(2, .infinity), [1, 1])
        XCTAssertEqual(rows(0, 360), [])
    }

    // ---------------------------------------------------------------- an app's page

    func testAnAppHasRestartedWhenItHasBeenUpForLessThanTheWait() {
        func app(_ state: String, up: Int?) -> NasApp { NasApp(name: "immich", image: "", state: state, upSeconds: up) }
        let asked = Date(timeIntervalSince1970: 1_000_000), read = asked.addingTimeInterval(20)
        XCTAssertTrue(AppDetailView.hasRestarted(app("running", up: 8), read: read, since: asked))
        XCTAssertFalse(AppDetailView.hasRestarted(app("running", up: 86_400), read: read, since: asked))
        // Started a little before it was asked to
        XCTAssertFalse(AppDetailView.hasRestarted(app("running", up: 25), read: read, since: asked))
        XCTAssertFalse(AppDetailView.hasRestarted(app("exited", up: nil), read: read, since: asked))
        XCTAssertTrue(AppDetailView.notYet(app("running", up: 25)).hasPrefix("It hasn't restarted yet"))
        XCTAssertTrue(AppDetailView.notYet(app("exited", up: nil)).hasPrefix("It hasn't started again yet"))
    }

    // ---------------------------------------------------------------- Import

    func testTheButtonSaysHowMuchOfTheListGoes() {
        XCTAssertEqual(ImportView.starting(0, of: 3), "Import")
        XCTAssertEqual(ImportView.starting(1, of: 1), "Import")
        XCTAssertEqual(ImportView.starting(2, of: 3), "Import the 2 ticked")
        XCTAssertEqual(ImportView.starting(3, of: 3), "Import all 3")
        XCTAssertEqual(ImportView.starting(50, of: 50), "Import all 50")
        XCTAssertEqual(ImportView.starting(60, of: 60), "Import all 60")
    }

    func testALongListOfExportsGoesInRounds() {
        let all = (0..<120).map { "Downloads/takeout-\($0).zip" }
        XCTAssertEqual(ImportView.gone(from: all, last: Array(all[..<50])), Set(all[..<50]))
        XCTAssertEqual(ImportView.gone(from: all, last: Array(all[50..<100])), Set(all[..<100]))
        // The last of them, and any import that fits in one round, leave nothing to pick up
        XCTAssertEqual(ImportView.gone(from: all, last: Array(all[100...])), [])
        XCTAssertEqual(ImportView.gone(from: Array(all[..<50]), last: Array(all[..<50])), [])
        XCTAssertEqual(ImportView.gone(from: Array(all[..<3]), last: Array(all[..<3])), [])
        // The ones that went were deleted since: what's there is all still to go
        XCTAssertEqual(ImportView.gone(from: Array(all[50...]), last: Array(all[..<50])), [])
        // A newer NAS takes the whole list at once: only what it was given has gone, not what stands before it
        XCTAssertEqual(ImportView.gone(from: all, last: Array(all[10..<90])), Set(all[10..<90]))
        XCTAssertEqual(ImportView.gone(from: all, last: all), [])
    }

    func testReadsWhichExportsTheLastImportWasGiven() throws {
        func read(_ json: String) throws -> ImportView.Answer { try OneNASClient.decoder.decode(ImportView.Answer.self, from: Data(json.utf8)) }
        let done = try read(#"{"candidates": [{"path": "a.zip", "size": 5, "folder": false}], "status": {"state": "done", "sources": ["a.zip"], "done": 3}}"#)
        XCTAssertEqual(done.sources, ["a.zip"])
        XCTAssertEqual(done.state.status?.state, "done")
        XCTAssertEqual(done.state.candidates.map(\.path), ["a.zip"])
        // Before the first import, and a NAS that doesn't say
        XCTAssertEqual(try read(#"{"candidates": [], "status": null}"#).sources, [])
        XCTAssertEqual(try read(#"{"candidates": [], "status": {"state": "done"}}"#).sources, [])
    }

    /// The NAS lists the first fifty files it couldn't import, and a newer one says how many there
    /// were: the page says that number, in the web's words (app/web/src/import.ts).
    func testAnImportSaysHowManyFilesItCouldntTake() throws {
        func status(_ more: String, listed: Int = 50) throws -> Insight.ImportState.Status {
            let errors = (0..<listed).map { #""Photos/IMG_\#($0).heic: unreadable""# }.joined(separator: ", ")
            return try OneNASClient.decoder.decode(Insight.ImportState.Status.self, from: Data(#"{"state": "done", "done": 900, "total": 900, "errors": [\#(errors)]\#(more)}"#.utf8))
        }
        func words(_ status: Insight.ImportState.Status) -> String { ImportView.failed(status.failed, listed: status.errors?.count ?? 0) }
        let many = try status(#", "failed": 137"#)
        XCTAssertEqual(many.failed, 137)
        XCTAssertEqual(words(many), "137 files couldn't be imported (the first 50 are listed)")
        XCTAssertEqual(words(try status(#", "failed": 1200"#)), "\(1200.formatted()) files couldn't be imported (the first 50 are listed)")
        // All of them are listed
        XCTAssertEqual(words(try status(#", "failed": 50"#)), "50 files couldn't be imported")
        XCTAssertEqual(words(try status(#", "failed": 1"#, listed: 1)), "1 file couldn't be imported")
        // An older NAS doesn't say how many there were: the listed ones are counted, as before
        let old = try status("")
        XCTAssertNil(old.failed)
        XCTAssertEqual(words(old), "50 files couldn't be imported")
        XCTAssertEqual(words(try status("", listed: 1)), "1 file couldn't be imported")
    }

    /// The web's words for what the NAS looks for, with the folders an iCloud export is unpacked into.
    func testNoExportFoundSaysWhatTheNASLooksFor() {
        XCTAssertEqual(ImportView.noneFound, "None found yet. OneNAS looks for files named takeout-….zip or iCloud ….zip, and the folders they were unpacked into (Takeout, iCloud Photos Part 1 of 3). They show up here after the next scan.")
    }

    /// A folder that's only called iCloud Photos isn't on the list, though the NAS finds others an iCloud
    /// export was unpacked into. Over the path the page says why, and that this one goes by its path too,
    /// in the web's words (app/web/src/import.ts). It's the same with an older NAS, which lists none of them.
    func testAFolderOnlyCalledICloudPhotosGoesByItsPath() {
        let web = "For an unpacked folder that's only called iCloud Photos or iCloud Drive, too: those aren't listed, since a computer that keeps up with iCloud has folders of the same names."
        XCTAssertEqual(ImportView.byItsPath, "Or name another: a .zip, .tgz or .tar file, or a folder one was unpacked into, by its path from the top of the NAS. " + web)
    }
}
