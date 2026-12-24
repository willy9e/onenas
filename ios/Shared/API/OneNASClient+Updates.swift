import Foundation

// OneNAS's own updates, its restart, and the programs it works with (app/onenas/updates.py). A small
// updater on the NAS does the work: the app asks for it, and reads how it's going.

extension OneNASClient {
    /// Which version is installed and which is out, and how an update is going.
    func updates() async throws -> Updates { try await get("/api/updates") }
    /// Has the NAS ask GitHub for new versions, which it gives up on after a minute.
    @discardableResult
    func checkForUpdates() async throws -> Updates { try await ask("/api/updates/check", within: 90) }
    /// Installs the newest version it knows of. That's asked for, not waited for: `updates()` says how it goes.
    func installUpdate() async throws { try await act("/api/updates/apply") }
    /// Restarts OneNAS's own pages, worker and inbox. It answers first, and is gone a moment later.
    func restartOneNAS() async throws { try await act("/api/updates/restart") }
    /// Fetches the programs OneNAS works with afresh, now.
    func refreshTools() async throws -> Updates.Tools { try await ask("/api/updates/system", ["now": .b(true)]) }
    /// Whether they're fetched afresh about once a month, or only when asked for.
    func refreshTools(monthly: Bool) async throws -> Updates.Tools { try await ask("/api/updates/system", ["auto": .b(monthly)]) }
}

struct Updates: Codable, Sendable {
    /// How an update that was asked for is going, in the updater's words. It stays once it's done.
    struct Status: Codable, Sendable {
        /// "queued", "running", "done" or "failed".
        var state: String?
        var message: String?
        var tag: String?
    }
    /// The programs OneNAS works with inside its containers: ffmpeg, LibreOffice and the rest.
    struct Tools: Codable, Sendable {
        /// Fetched afresh about once a month by itself.
        var auto: Bool
        /// When that last worked.
        var done: String?
        var state: String?
        var message: String?

        var isBusy: Bool { state == "queued" || state == "running" }
    }
    /// How asking GitHub went.
    struct Check: Codable, Sendable {
        var ok: Bool
        var message: String?
    }

    var current: String
    /// "v0.24.0", or nothing before it was ever asked for.
    var latest: String
    var available: Bool
    /// What's new in the versions after this one, as the change log has it.
    var notes: String
    var error: String
    /// The updater is running on the NAS. Without it nothing here can be installed or restarted.
    var updaterOnline: Bool
    /// When OneNAS last looked for a newer version.
    var checked: String?
    var status: Status?
    /// What building the new version prints.
    var log: String?
    /// Where new versions come from.
    var repo: String?
    var branch: String?
    var system: Tools?
    /// Only in the answer to asking GitHub.
    var check: Check?

    var isBusy: Bool { status?.state == "queued" || status?.state == "running" }
}

extension Updates {
    /// How far an update has come. The updater only says what it's at, so the rest is read from what
    /// the build prints, as the web app reads it (updates.ts).
    struct Progress: Equatable, Sendable {
        enum Stage: Int, CaseIterable, Sendable { case download, build, restart, done }
        var percent: Int
        var stage: Stage
        var words: String
    }

    /// `offline` is while OneNAS doesn't answer in the middle of an update: that's it restarting.
    func progress(offline: Bool = false) -> Progress {
        let said = status?.message ?? ""
        if offline { return Progress(percent: 95, stage: .restart, words: "Restarting OneNAS…") }
        switch status?.state {
        case "done": return Progress(percent: 100, stage: .done, words: said)
        case "queued": return Progress(percent: 3, stage: .download, words: "Waiting for the updater to start…")
        case "running", "failed":
            let build = Build(log ?? "")
            if build.started > 0 || build.recreating {
                return Progress(percent: 88 + min(3, build.started) * 3, stage: .restart, words: "Restarting OneNAS…")
            }
            if build.steps > 0 || said.contains("Rebuilding") {
                let share = min(1, Double(build.finished) / Double(max(18, build.steps)))
                let percent = 12 + Int((70 * share).rounded())
                return Progress(percent: build.exporting ? max(percent, 84) : percent, stage: .build, words: "Building the new version")
            }
            return Progress(percent: 8, stage: .download, words: said.isEmpty ? "Downloading" : said)
        default: return Progress(percent: 2, stage: .download, words: said.isEmpty ? "Waiting for the updater…" : said)
        }
    }

    /// What the build's own lines tell: "#12 [web 4/9] RUN …", "#12 DONE 3.1s", "Container onenas-web-1  Started".
    private struct Build {
        /// The highest step it has named so far.
        var steps = 0
        var finished = 0
        var started = 0
        var recreating = false
        var exporting = false

        init(_ log: String) {
            var over: Set<Int> = []
            for line in log.split(whereSeparator: \.isNewline) {
                let words = line.split(separator: " ")
                if line.hasPrefix("#"), let first = words.first, let step = Int(first.dropFirst()) {
                    steps = max(steps, step)
                    if words.count > 1, words[1].hasPrefix("DONE") || words[1].hasPrefix("CACHED") { over.insert(step) }
                }
                if let at = words.firstIndex(of: "Container"), words.count > at + 2 {
                    if words[at + 2].hasPrefix("Started") { started += 1 }
                    if words[at + 2].hasPrefix("Recreate") || words[at + 2].hasPrefix("Starting") { recreating = true }
                }
                if line.contains("exporting to image") { exporting = true }
            }
            finished = over.count
        }
    }

    /// The change log's lines, to be drawn one by one.
    struct Note: Equatable, Identifiable, Sendable {
        enum Kind: Sendable { case version, heading, bullet, text }
        var id: Int
        var kind: Kind
        var text: String
    }

    /// What's new, a paragraph or bullet at a time: lines the change log breaks for its own width are
    /// put together again.
    var news: [Note] {
        var out: [Note] = []
        func add(_ kind: Note.Kind, _ text: Substring) { out.append(Note(id: out.count, kind: kind, text: String(text).trimmingCharacters(in: .whitespaces))) }
        /// The line before was blank: what follows isn't part of it.
        var apart = true
        for line in notes.split(separator: "\n", omittingEmptySubsequences: false) {
            if line.allSatisfy(\.isWhitespace) { apart = true; continue }
            if line.hasPrefix("## ") { add(.version, line.dropFirst(3)) }
            else if line.hasPrefix("### ") { add(.heading, line.dropFirst(4)) }
            else if line.hasPrefix("- ") { add(.bullet, line.dropFirst(2)) }
            else if !apart, let last = out.last, last.kind == .bullet || last.kind == .text {
                out[out.count - 1].text += " " + line.trimmingCharacters(in: .whitespaces)
            } else { add(.text, line) }
            apart = false
        }
        return out
    }
}
