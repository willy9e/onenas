import SwiftUI
import XCTest
@testable import OneNAS

/// Review, History, Rules and Automations: what the NAS is sent, and what isn't offered while it's
/// still at it. No server needed.
final class RulesFixTests: XCTestCase {
    private func waiting(_ id: Int, to path: String) -> QueueRow {
        QueueRow(id: id, itemId: id, fromPath: "Inbox/\(id).pdf", toPath: path, confidence: 0.9, status: "pending")
    }

    func testOnlyTheFilesTheQuestionWasAboutAreDecided() {
        let rows = [waiting(1, to: "Bills/a.pdf"), waiting(2, to: "Bills/Water/b.pdf"), waiting(3, to: "c.pdf"), waiting(4, to: "Bills/d.pdf")]
        func asked(_ n: Int, to folder: String?) -> Filing.Underway.Many { ReviewScreen.asked(about: n, to: folder, in: rows) }
        XCTAssertEqual(asked(4, to: nil), .these([1, 2, 3, 4]))
        XCTAssertEqual(asked(2, to: "Bills"), .these([1, 4]))
        XCTAssertEqual(asked(1, to: ""), .these([3]), "the top folder")
        // More are waiting than the page lists: there the NAS goes by what it has
        XCTAssertEqual(asked(312, to: nil), .everything)
        XCTAssertEqual(asked(5, to: "Bills"), .folder("Bills"))
        // One came in between the count and the list: it's on the page to be seen
        XCTAssertEqual(asked(3, to: nil), .these([1, 2, 3, 4]))
    }

    /// While the NAS is at many, the others can still be decided one by one.
    func testOnlyWhatItsAtWaits() {
        XCTAssertTrue(Filing.Underway.Many.everything.has(1, to: "Bills"))
        XCTAssertTrue(Filing.Underway.Many.folder("Bills").has(1, to: "Bills"))
        XCTAssertFalse(Filing.Underway.Many.folder("Bills").has(1, to: "Bills/Water"))
        XCTAssertFalse(Filing.Underway.Many.folder("").has(1, to: "Bills"))
        XCTAssertTrue(Filing.Underway.Many.these([1, 4]).has(4, to: "Bills"))
        XCTAssertFalse(Filing.Underway.Many.these([1, 4]).has(2, to: "Bills"))
    }

    func testWhatWasDecidedAlreadyIsntAFailure() {
        func failure(_ id: Int, _ why: String) -> BulkResult.Failure { .init(id: id, error: why) }
        XCTAssertNil(ReviewScreen.trouble(BulkResult(done: [1, 2], failed: []), approve: true))
        XCTAssertNil(ReviewScreen.trouble(BulkResult(done: [1], failed: [failure(2, "suggestion not pending")]), approve: true))
        XCTAssertEqual(ReviewScreen.trouble(BulkResult(done: [], failed: [failure(1, "suggestion not pending"), failure(2, "source no longer exists: a.pdf")]),
                                            approve: true), "1 couldn't be moved: source no longer exists: a.pdf")
    }

    /// Whatever page asked for it, and however old the list is that still names the file.
    @MainActor
    func testAFileTheNASHasDoneIsntOfferedByAnOlderList() {
        let session = Session()
        XCTAssertTrue(Filing.Underway.of(.review, session) === Filing.Underway.of(.review, session), "a page that's opened again finds what was under way")
        XCTAssertFalse(Filing.Underway.of(.review, session) === Filing.Underway.of(.moves, session))

        let underway = Filing.Underway(session)
        XCTAssertFalse(underway.holds(7, asOf: 0))
        underway.answered(for: [7])
        XCTAssertTrue(underway.holds(7, asOf: 0), "a list from before the answer")
        XCTAssertFalse(underway.holds(7, asOf: underway.answers), "one from after it knows better")
        XCTAssertFalse(underway.holds(8, asOf: 0))

        // What went wrong is said once, all of it, and the file can be tried again
        underway.answered(for: [], trouble: "No room")
        underway.answered(for: [], trouble: "Locked")
        underway.answered(for: [], trouble: "No room")
        XCTAssertFalse(underway.holds(8, asOf: 0))
        XCTAssertEqual(underway.takeTrouble(), "No room\nLocked")
        XCTAssertNil(underway.takeTrouble())
        XCTAssertFalse(underway.isBusy)
    }

    func testAnIPhonesCalendarTakesWebcalOnly() {
        XCTAssertEqual(SettingsForm.subscription("https://nas.example.com/cal/abc.ics")?.absoluteString, "webcal://nas.example.com/cal/abc.ics")
        XCTAssertEqual(SettingsForm.subscription("http://192.168.1.10:8484/cal/abc.ics")?.absoluteString, "webcal://192.168.1.10:8484/cal/abc.ics")
        XCTAssertNil(SettingsForm.subscription(nil))
        XCTAssertNil(SettingsForm.subscription("nas.example.com/cal/abc.ics"))
    }

    /// The NAS reads the number 0 as "none given" and keeps 100; the text "0" it takes at its word.
    func testARuleThatRunsFirstStaysFirst() {
        var rule = Filing.Rule.blank
        rule.priority = 0
        guard case .o(let body) = rule.body else { return XCTFail("\(rule.body)") }
        XCTAssertEqual(body["priority"], .s("0"))
    }

    /// The app sees to this as it opens, for each field as it begins to be typed in.
    @MainActor
    func testQuotesAndDashesAreLeftAsTyped() {
        let line = UITextField(), search = UISearchTextField(), lines = UITextView()
        for field in [line, search] { NotificationCenter.default.post(name: UITextField.textDidBeginEditingNotification, object: field) }
        NotificationCenter.default.post(name: UITextView.textDidBeginEditingNotification, object: lines)
        XCTAssertEqual([line.smartQuotesType, search.smartQuotesType, lines.smartQuotesType], [.no, .no, .no])
        XCTAssertEqual([line.smartDashesType, search.smartDashesType, lines.smartDashesType], [.no, .no, .no])
    }

    /// The NAS undoes all of a bulk rename, and sends 2,000 moves at most: where the list ends in the
    /// middle of one, how many there are isn't known.
    func testABulkRenameTheListCutsOffIsAskedAboutWithoutANumber() {
        func move(_ id: Int, _ batch: String?) -> Filing.Move {
            Filing.Move(id: id, itemId: id, fromPath: "a/\(id).jpg", toPath: "a/Trip \(id).jpg", movedAt: Date(timeIntervalSince1970: Double(id)), batch: batch)
        }
        let moves = [move(6, nil), move(5, "new"), move(4, "new"), move(3, "old"), move(2, "old")]
        let whole = Filing.rows(of: moves)
        XCTAssertEqual(whole.map(\.isCut), [false, false, false])
        XCTAssertEqual(Filing.undoQuestion(whole[2]), "Put the 2 renamed files back to their old names?")
        let cut = Filing.rows(of: moves, isFull: true)
        XCTAssertEqual(cut.map(\.isCut), [false, false, true])
        XCTAssertEqual(Filing.undoQuestion(cut[2]), "Put all the renamed files back to their old names?")
        XCTAssertEqual(Filing.title(cut[2]), "Renamed 2 files or more")
        XCTAssertEqual(Filing.undoQuestion(cut[1]), "Put the 2 renamed files back to their old names?")
        // Full, and it ends with a move made by itself: nothing is cut in two
        XCTAssertEqual(Filing.rows(of: [move(2, "old"), move(1, nil)], isFull: true).map(\.isCut), [false, false])
    }
}
