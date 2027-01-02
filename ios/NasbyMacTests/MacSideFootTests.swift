import Foundation
import Testing
@testable import Nasby

/// The card at the foot of the menu says only what the NAS told: an older one gets no blank lines.
struct MacSideFootTests {
    private func side(_ json: String) throws -> Sidebar {
        try NasbyClient.decoder.decode(Sidebar.self, from: Data(json.utf8))
    }

    @Test func anOlderServerHasNoLineForWhatItDoesNotTell() throws {
        let older = try side(#"{"ai_ok": true, "version": "0.40.0", "backup": {"state": "ok", "label": "Backed up"}}"#)
        let lines = SideFootLines.of(side: older, now: nil, version: "0.40.0", isAway: false)
        #expect(lines.disk == nil)
        #expect(lines.busy == nil)
        #expect(lines.backup == SideFootLines.Backup(words: "Backed up", ago: "", isWarn: false, needsSetUp: false))
        #expect(lines.status == "Online")
        #expect(lines.version == "0.40.0")
    }

    @Test func withoutAnAnswerOnlyOnlineAndTheVersionStand() {
        let lines = SideFootLines.of(side: nil, now: nil, version: "0.40.0", isAway: false)
        #expect(lines == SideFootLines(status: "Online", dot: .online, version: "0.40.0"))
    }

    @Test func whatTheNASIsBusyWithAndWhetherItAnswers() throws {
        let now = TasksNow(jobs: [.init(name: "Reading", left: 12)], cpu: nil, mem: nil)
        let off = try side(#"{"ai_ok": false, "version": "0.42.0", "disk": {"used": 5, "total": 10}, "backup": {"state": "off", "label": "Not backed up"}}"#)
        let lines = SideFootLines.of(side: off, now: now, version: nil, isAway: false)
        #expect(lines.disk?.share == 0.5)
        #expect(lines.busy?.words == "Reading · 12 left")
        #expect(lines.backup?.needsSetUp == true)
        #expect(lines.dot == .aiOff)
        #expect(SideFootLines.of(side: off, now: now, version: "0.42.0", isAway: true) == SideFootLines(status: "Can't reach Nasby", dot: .away))
        let hidden = SideFootLines.of(side: off, now: nil, version: nil, isAway: false, showsCard: false)
        #expect(hidden.disk == nil && hidden.backup == nil)
    }

    /// A task's own note, a file's name with a long id in it, is for the Tasks page. The sidebar says what the web says.
    @Test func aRunningTaskIsSaidByItsNameAndNeverByItsNote() throws {
        let json = #"{"jobs": [{"key": "meaning", "since": 1, "detail": "Music/AlbumArt_{5f1c2a9e-0b44-4c1d-9a7e-33a0cd6d093}", "active": true, "name": "Learning what files are about", "icon": "sparkles", "left": null}], "cpu": 12.4, "mem": 1200000000}"#
        let now = try NasbyClient.decoder.decode(TasksNow.self, from: Data(json.utf8))
        let lines = SideFootLines.of(side: try side(#"{"ai_ok": true, "version": "0.42.0", "backup": {"state": "ok", "label": "Backed up"}}"#), now: now, version: nil, isAway: false)
        #expect(lines.busy?.words == "Learning what files are about")
        #expect(lines.busy?.use.hasPrefix("CPU 12%") == true)
        #expect(lines.busy?.use.contains("{") == false)
    }

    @Test func withNothingRunningItSaysSoAsTheWebDoes() throws {
        let idle = SideFootLines.of(side: try side(#"{"ai_ok": true, "version": "0.42.0", "backup": {"state": "ok", "label": "Backed up"}}"#),
                                    now: TasksNow(jobs: [], cpu: 0.3, mem: nil), version: nil, isAway: false)
        #expect(idle.busy?.words == "Nothing running")
        #expect(idle.busy?.isWorking == false)
    }

    /// The web's rule: on Browse the card, elsewhere the sidebar's line, and the card where that line can't be seen.
    @Test func whereAnUploadIsShown() {
        #expect(MacUploadPlace.isInSidebar(onBrowse: false, hasRow: true, isSidebarShown: true))
        #expect(!MacUploadPlace.isInSidebar(onBrowse: true, hasRow: true, isSidebarShown: true))
        #expect(!MacUploadPlace.isInSidebar(onBrowse: false, hasRow: false, isSidebarShown: true))
        #expect(!MacUploadPlace.isInSidebar(onBrowse: false, hasRow: true, isSidebarShown: false))
        #expect(MacSideFoot.uploading(0, of: 3) == "Uploading 1 of 3")
    }
}
