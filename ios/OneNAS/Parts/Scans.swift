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
        /// The sign-in that account had last (`Offline.mark`): by that it's known while there's no name, and
        /// when the owner has given the account another one.
        var signIn: String?
        var made = Date.now
        /// How many pages it has, where that's known.
        var pages: Int?
        /// It's still being looked over: there's no PDF yet, and `folder` is where it was started.
        var draft: ScanDraft?

        /// What has the same sign-in is the account's as well, whatever its name was.
        func isOf(_ who: String?, signIn: String?) -> Bool {
            (who != nil && self.who == who) || (signIn != nil && self.signIn == signIn)
        }
    }

    /// A folder for each scan, so that two of the same minute aren't in each other's way.
    var root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Scans", isDirectory: true)

    private func place(_ id: UUID) -> URL { root.appendingPathComponent(id.uuidString, isDirectory: true) }
    private func note(_ id: UUID) -> URL { place(id).appendingPathComponent("scan.json") }

    func file(_ scan: Scan) -> URL { place(scan.id).appendingPathComponent(scan.name) }

    /// The picture of one of the pages of a scan that's being looked over.
    func picture(_ page: UUID, of scan: UUID) -> URL { place(scan).appendingPathComponent("\(page.uuidString).jpg") }

    /// Takes a new scan's PDF from where the scanner put it.
    func keep(_ pdf: URL, as scan: Scan) throws {
        try keep(scan)
        try FileManager.default.moveItem(at: pdf, to: file(scan))
    }

    /// Writes a scan down as it is now.
    func keep(_ scan: Scan) throws {
        try FileManager.default.createDirectory(at: place(scan.id), withIntermediateDirectories: true)
        try JSONEncoder().encode(scan).write(to: note(scan.id), options: .atomic)
    }

    /// The NAS has it, or whoever made it doesn't want it any more.
    func remove(_ scan: Scan) { try? FileManager.default.removeItem(at: place(scan.id)) }

    /// What this account has made and the NAS doesn't have, the oldest first.
    func all(of who: String, signIn: String?) -> [Scan] {
        notes(of: who, signIn: signIn).filter { $0.draft == nil && FileManager.default.fileExists(atPath: file($0).path) }
    }

    /// What this account began to scan and has neither saved nor thrown away.
    func drafts(of who: String, signIn: String?) -> [Scan] {
        notes(of: who, signIn: signIn).filter { $0.draft?.pages.isEmpty == false }
    }

    /// Everything of this account's. Its name and its sign-in are written down as they are now.
    private func notes(of who: String, signIn: String?) -> [Scan] {
        ((try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []).compactMap(UUID.init).compactMap { id -> Scan? in
            guard var scan = (try? Data(contentsOf: note(id))).flatMap({ try? JSONDecoder().decode(Scan.self, from: $0) }),
                  scan.isOf(who, signIn: signIn) else { return nil }
            let latest = signIn ?? scan.signIn
            if scan.who != who || scan.signIn != latest {
                (scan.who, scan.signIn) = (who, latest)
                try? keep(scan)
            }
            return scan
        }
        .sorted { $0.made < $1.made }
    }
}

/// A scan that's still being looked over: its pages, and what was chosen for this one. What wasn't goes by
/// the account's options.
struct ScanDraft: Codable, Equatable, Sendable {
    /// One page. Its picture stays as it was taken: what's done to it is only written down here, and can be
    /// done otherwise until the scan is saved.
    struct Page: Codable, Equatable, Identifiable, Sendable {
        var id = UUID()
        /// The paper's, see `ScanPicture`.
        var corners = ScanPicture.whole
        /// Its edges were looked for, and not found.
        var isLost = false
        /// The camera has cut it out already: there's nothing around it.
        var isCutOut = false
        /// Clockwise, in degrees: 0, 90, 180 or 270.
        var turned = 0
    }

    enum Place: Codable, Hashable, Sendable {
        case inbox
        case folder(String)
    }

    var pages: [Page] = []
    var look: ScanLook?
    /// As it was typed.
    var name: String?
    var place: Place?

    /// Where a scan goes when nobody says where, as on the web: to the folder this account keeps its scans
    /// in, else to the inbox, where OneNAS suggests where it goes from there, or to Scans to be left alone.
    static func place(folder: String, isFiled: Bool) -> Place {
        if let folder = FilesExtra.folder(typed: folder) { return .folder(folder) }
        return isFiled ? .inbox : .folder("Scans")
    }

    /// What the PDF is called, less its ending: what was typed, else as this account names its scans, else
    /// after when it was made. The NAS's rules for the web's scans.
    static func name(_ typed: String?, pattern: String, made: Date) -> String {
        var name = typed ?? pattern
        if typed == nil, let date = name.range(of: "{date}") { name.replaceSubrange(date, with: Dates.dayText(made)) }
        name = name.replacing(#/[\\/:*?"<>|\x00-\x1f]+/#, with: " ")
        if name.lowercased().hasSuffix(".pdf") { name.removeLast(4) }
        name = String(name.trimmingCharacters(in: CharacterSet(charactersIn: " .")).prefix(120))
        // Its disks count a name in bytes, and take 255 with the ending: one that's longer could never be sent
        while name.utf8.count > 240 { name.removeLast() }
        return name.isEmpty ? "Scan \(stamp(made))" : name
    }

    /// "2026-12-23 14.05"
    static func stamp(_ date: Date) -> String {
        let stamp = DateFormatter()
        stamp.locale = Locale(identifier: "en_US_POSIX")
        stamp.dateFormat = "yyyy-MM-dd HH.mm"
        return stamp.string(from: date)
    }
}
