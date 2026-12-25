import Foundation

/// How a move to a new NAS stands, or a backup being put back (app/onenas/movein.py). The owner's only.
struct MoveState: Decodable, Sendable {
    struct Status: Decodable, Sendable, Equatable {
        /// "running", "swapped" (it's in place, and OneNAS is still looking it over), "done" or "failed".
        var state: String
        var message: String?
        /// "failed" only now: the backup is in place, OneNAS can't bring it up to its version, and what was
        /// here before it is kept. A newer NAS says it.
        var stuck: Bool?
    }

    /// One of the folders at the top of the restored list of files, or "" for the files in none.
    struct Folder: Decodable, Sendable, Identifiable, Hashable {
        var folder: String
        var files: Int
        /// How much of it is on this NAS, in percent.
        var found: Int

        var id: String { folder }
        /// So little of it is where it was that it may have another name here.
        var isLost: Bool { found < 50 && !folder.isEmpty }
    }

    /// The backup service is running. It does the restoring.
    var online: Bool
    /// The newest first.
    var backups: [Backups.File]
    var status: Status?
    /// A backup was put back, and OneNAS doesn't scan until it hears that the files are here too.
    var waiting: Bool
    var folders: [Folder]
    /// How much of all the files is here, in percent.
    var found: Int
    /// The folders there are at the top of this NAS now.
    var here: [String]
    /// Where on the NAS its files are kept.
    var dataRoot: String
    /// What was here before a restore is still kept, to go back to: also after OneNAS has restarted, and
    /// when a later restore stopped halfway. A newer NAS says it.
    var kept: Bool?
    /// Somebody has gone back to that since, so what's kept is the backup that was restored. A NAS that says
    /// whether it was offers the way back also while it's looking the backup over.
    var wentBack: Bool?

    /// A backup is taking its place. The NAS may not answer for a moment meanwhile.
    var isBusy: Bool { status?.state == "running" || isSettling }
    /// It's in place, and OneNAS is bringing it up to this version: for a few seconds, or for good when it can't.
    var isSettling: Bool { status?.state == "swapped" }
}

extension OneNASClient {
    /// While it waits for the files, the NAS looks for some of each folder's on its drives, which may
    /// have to spin up for it.
    func moveState() async throws -> MoveState { try await get("/api/move", within: 90) }

    /// Where the newest backup can be fetched, and what it's called. The address is good for once, and
    /// for ten minutes: a backup holds every account and key, so it's asked for with the password. That,
    /// like a backup itself, is for a OneNAS, and not for what else may be at the address on another network.
    func backupToFetch(password: String) async throws -> (url: URL, name: String) {
        try await knock(again: true)
        let ticket: Ticket = try await ask("/api/move/ticket", ["password": .s(password)])
        guard let url = URL(string: ticket.url, relativeTo: base)?.absoluteURL else { throw APIError.notOneNAS }
        return (url, (ticket.file as NSString).lastPathComponent)
    }

    /// Gives the NAS a backup from another one. It's only kept there: `restore` puts it in place.
    func sendBackup(_ file: URL, progress: @escaping @MainActor @Sendable (Double) -> Void) async throws {
        try await knock(again: true)
        var req = request("/api/move/upload", method: "PUT")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        // Between one piece and the next, and for the answer after the last of them
        req.timeoutInterval = 120
        // A line of its own: how much has gone is only told to one that listens for it
        let line = URLSession(configuration: Self.configuration())
        defer { line.finishTasksAndInvalidate() }
        do {
            let (data, reply) = try await line.upload(for: req, fromFile: file, delegate: Going { share in Task { await progress(share) } })
            guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
            try Self.check(http, data)
        } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw APIError.unreachable("It didn't go through. Check the connection and try again.")
        }
    }

    /// Puts a backup in place of what's here: one of this NAS's own by its name, the one that was sent
    /// ("upload"), or what the last one took the place of ("undo"). It goes on after the answer.
    func restore(_ what: String, password: String) async throws {
        try await knock(again: true)
        try await act("/api/move/restore", ["file": .s(what), "password": .s(password)])
    }

    /// A folder of the old NAS's has another name here: its files, and all that's known about them,
    /// are looked for there from now on.
    func movedFolder(_ old: String, isNow new: String) async throws {
        try await act("/api/move/folder", ["from": .s(old), "to": .s(new)], within: Self.movingFiles)
    }

    /// The same for several folders, all told at once and by the names the backup had: the only way to tell
    /// of two that have taken each other's names. No from an older NAS, that hears of one at a time,
    /// which has changed nothing then.
    func movedFolders(_ moved: [(old: String, new: String)]) async throws -> Bool {
        let pairs = moved.map { J.o(["from": .s($0.old), "to": .s($0.new)]) }
        do {
            try await act("/api/move/folder", ["pairs": .a(pairs)], within: Self.movingFiles)
            return true
        } catch APIError.server(status: 400, message: let words) where words.hasPrefix("Say which folder it was") {
            return false
        }
    }

    /// The files are here: OneNAS scans again. It turns that down while many of them are missing,
    /// unless it's told `anyway`, since it forgets the ones it doesn't find.
    func filesAreHere(anyway: Bool) async throws { try await act("/api/move/ready", ["anyway": .b(anyway)], within: 90) }
}

private struct Ticket: Decodable {
    var url: String
    var file: String
}

/// Hears how much of a file has gone, from 0 to 1.
private final class Going: NSObject, URLSessionTaskDelegate {
    private let told: @Sendable (Double) -> Void

    init(_ told: @escaping @Sendable (Double) -> Void) { self.told = told }

    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64, totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        if totalBytesExpectedToSend > 0 { told(min(1, Double(totalBytesSent) / Double(totalBytesExpectedToSend))) }
    }
}
