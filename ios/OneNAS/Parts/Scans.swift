import Foundation

/// The scans the NAS doesn't have yet. A scan is nowhere else: it stays on this iPhone until the NAS has
/// it, also when the app is closed or the session ends, for the account that made it.
struct Scans: Sendable {
    struct Scan: Codable, Identifiable, Equatable, Sendable {
        var id = UUID()
        /// What it's called on the NAS: "Scan 2026-12-23 14.05.pdf".
        var name: String
        /// Where it goes. Nil is the NAS's inbox.
        var folder: String?
        /// Whose it is (`PhotoBackup.who`), nil while the NAS hasn't said who is signed in.
        var who: String?
        /// The sign-in it was made with (`Offline.mark`): by that it's known then.
        var signIn: String?
        var made = Date.now
    }

    /// A folder for each scan, so that two of the same minute aren't in each other's way.
    var root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Scans", isDirectory: true)

    private func place(_ id: UUID) -> URL { root.appendingPathComponent(id.uuidString, isDirectory: true) }
    private func note(_ id: UUID) -> URL { place(id).appendingPathComponent("scan.json") }

    func file(_ scan: Scan) -> URL { place(scan.id).appendingPathComponent(scan.name) }

    /// Takes a new scan's PDF from where the scanner put it.
    func keep(_ pdf: URL, as scan: Scan) throws {
        try FileManager.default.createDirectory(at: place(scan.id), withIntermediateDirectories: true)
        try write(scan)
        try FileManager.default.moveItem(at: pdf, to: file(scan))
    }

    private func write(_ scan: Scan) throws { try JSONEncoder().encode(scan).write(to: note(scan.id), options: .atomic) }

    /// The NAS has it, or whoever made it doesn't want it any more.
    func remove(_ scan: Scan) { try? FileManager.default.removeItem(at: place(scan.id)) }

    /// What this account has made and the NAS doesn't have, the oldest first. What the same sign-in made
    /// before the NAS had said whose it is belongs to it as well, from now on by name.
    func all(of who: String, signIn: String?) -> [Scan] {
        ((try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []).compactMap(UUID.init).compactMap { id -> Scan? in
            guard var scan = (try? Data(contentsOf: note(id))).flatMap({ try? JSONDecoder().decode(Scan.self, from: $0) }),
                  scan.who == who || (scan.who == nil && signIn != nil && scan.signIn == signIn),
                  FileManager.default.fileExists(atPath: file(scan).path) else { return nil }
            if scan.who == nil {
                scan.who = who
                try? write(scan)
            }
            return scan
        }
        .sorted { $0.made < $1.made }
    }
}
