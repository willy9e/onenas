import Foundation

/// The volumes OneNAS indexes besides its main folder: what the web app's Settings, Drives & folders
/// reads and sends (app/onenas/storage.py). The owner's only.
enum Volumes {
    /// A volume to index, and the folder it shows as at the top of Browse.
    struct Choice: Decodable, Sendable, Hashable {
        /// Where the NAS has it mounted: "/mnt/@usb/sdc1".
        var path: String
        var name: String
    }

    /// The NAS's volumes with what the page that chooses among them needs: GET /api/storage. The
    /// drives and pools in the same answer are Storage pools' to read (`Insight.Storage`).
    struct Layout: Decodable, Sendable, Equatable {
        /// When the NAS last looked at its drives.
        var checked: String?
        /// The drive health service has reported at all.
        var available: Bool
        var volumes: [Volume]
        /// The main folder, as the NAS names the place.
        var main: String
        /// The volumes indexed besides the main folder, as the NAS keeps the list. It takes a new one whole.
        var drives: [Choice]
        /// A new choice is waiting for OneNAS to restart.
        var pending: Bool
        /// Why OneNAS couldn't be started with it: the last lines of the updater's log. Nil while that hasn't
        /// been tried, and from an older NAS.
        var error: String?
        /// Added volumes that aren't there right now, by their folder's name.
        var offline: [String]
        /// The folders OneNAS leaves out, from the top of the main folder.
        var excludeFolders: [String]
        /// OneNAS's updater, which does that restart, is there.
        var updater: Bool

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            checked = try c.decodeIfPresent(String.self, forKey: .checked)
            available = try c.decodeIfPresent(Bool.self, forKey: .available) ?? false
            volumes = try c.decodeIfPresent([Volume].self, forKey: .volumes) ?? []
            main = try c.decodeIfPresent(String.self, forKey: .main) ?? ""
            drives = try c.decodeIfPresent([Choice].self, forKey: .drives) ?? []
            pending = try c.decodeIfPresent(Bool.self, forKey: .pending) ?? false
            error = try c.decodeIfPresent(String.self, forKey: .error).flatMap { $0.isEmpty ? nil : $0 }
            offline = try c.decodeIfPresent([String].self, forKey: .offline) ?? []
            excludeFolders = try c.decodeIfPresent([String].self, forKey: .excludeFolders) ?? []
            updater = try c.decodeIfPresent(Bool.self, forKey: .updater) ?? true
        }

        private enum Keys: String, CodingKey {
            case checked, available, volumes, main, drives, pending, error, offline, excludeFolders, updater
        }
    }

    /// Somewhere files are kept: a filesystem mounted on the NAS.
    struct Volume: Decodable, Sendable, Hashable, Identifiable {
        var path: String
        var fstype: String?
        var label: String?
        var total: Insight.Amount?
        var free: Insight.Amount?
        var disks: [String]?
        var removable: Bool?
        /// The other places it's mounted.
        var also: [String]?
        /// Why it looks like the NAS's own system; "" when it doesn't.
        var system: String?
        /// "main", "inside" (a volume mounted inside the main folder), "added" or "no".
        var indexed: String?
        /// That, in words.
        var how: String?
        /// The folder it's indexed as, or would be.
        var name: String?
        /// Where it is from the top of the main folder: for one inside it, the folder to leave out.
        var rel: String?
        /// It's on the list, and another disk than the one that was added is in its place. The NAS leaves that one
        /// alone until it hears that it's the new one. A newer NAS says it.
        var other: Bool?

        var id: String { path }
        /// One of the two the owner chooses about. The main folder's own volume and what's mounted
        /// inside it are indexed anyway.
        var canBeChosen: Bool { indexed == "no" || indexed == "added" }
        var isSystem: Bool { system?.isEmpty == false }
    }

    /// Whether a folder is among those the NAS leaves out. Letter for letter, as the NAS and the web
    /// app go by it: an "ü" written as one letter and one written as two are the same word to
    /// Swift and two folders to the NAS, which goes on indexing the one that isn't on its list.
    static func isLeftOut(_ folder: String, in list: [String]) -> Bool {
        list.contains { $0.unicodeScalars.elementsEqual(folder.unicodeScalars) }
    }

    /// The folders to leave out with one more among them, as the web app adds one to its list. Nil
    /// when it's there already. The others go back as the NAS has them: a folder's name can end with a space,
    /// and without it the NAS would leave out another one, and forget the files in that.
    static func leavingOut(_ folder: String, from now: [String]) -> [String]? {
        let list = now.filter { !$0.allSatisfy(\.isWhitespace) }
        return isLeftOut(folder, in: list) ? nil : list + [folder]
    }

    /// What's said in place of what a OneNAS from before all this answers with.
    static let notYet = "Your OneNAS doesn't have this yet. It comes with an update."

    /// The NAS doesn't have what was asked of it: it's a OneNAS from before that. Its bare "Not
    /// Found" is the answer to an address nobody made (what's missing behind an address that's there
    /// has words of its own), and a setting it has never heard of it turns down by the name the
    /// setting has inside, which is on no page.
    static func isLacking(_ error: any Error) -> Bool {
        switch error as? APIError {
        case .notFound("Not Found"), .notFound(notYet), .server(405, _): true
        case .server(400, let words): words.hasPrefix("unknown setting ")
        default: false
        }
    }
}

/// The cloud drives OneNAS copies onto the NAS: the web app's Settings, Connections, Cloud drives
/// (app/onenas/cloud.py). The owner's only.
enum CloudDrives {
    /// The services a drive can be on, by the NAS's names for them, in the web app's order.
    static let kinds: [(id: String, name: String)] = [("drive", "Google Drive"), ("dropbox", "Dropbox"), ("onedrive", "OneDrive")]

    /// The cloud's part of GET /api/connections.
    struct Standing: Decodable, Sendable, Equatable {
        /// Nil from a OneNAS that's older than cloud drives.
        var cloud: [Drive]?
        /// A copy is under way.
        var cloudRunning: Bool?
        /// rclone, which does the copying, is in this OneNAS.
        var hasRclone: Bool?
    }

    struct Drive: Decodable, Sendable, Hashable, Identifiable {
        var name: String
        /// "drive", "dropbox" or "onedrive".
        var type: String?
        /// The one folder in the cloud that's copied; none is all of it.
        var folder: String?
        /// The folder on the NAS it's copied into.
        var dest: String?
        /// The service in words: "Google Drive".
        var label: String?
        /// How the last copy went. Nil before the first.
        var status: Status?

        var id: String { name }
    }

    struct Status: Decodable, Sendable, Hashable {
        var ok: Bool
        /// When it ended, as the NAS writes a moment.
        var at: String?
        /// How many files were new or had changed.
        var copied: Int
        var error: String?
        /// Its time was up before it was through: the next copy goes on with the rest. A newer NAS says it.
        var more: Bool?
        /// The files of which only a part has come so far, when there's more.
        var part: [String]?
        /// OneNAS was restarted in the middle of it: the copy begins again by itself.
        var cut: Bool?

        init(ok: Bool, at: String? = nil, copied: Int = 0, error: String? = nil, more: Bool? = nil, part: [String]? = nil, cut: Bool? = nil) {
            (self.ok, self.at, self.copied, self.error, self.more, self.part, self.cut) = (ok, at, copied, error, more, part, cut)
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            error = try c.decodeIfPresent(String.self, forKey: .error)
            ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? (error == nil)
            at = try c.decodeIfPresent(String.self, forKey: .at)
            copied = try c.decodeIfPresent(Int.self, forKey: .copied) ?? 0
            more = try c.decodeIfPresent(Bool.self, forKey: .more)
            part = try c.decodeIfPresent([String].self, forKey: .part)
            cut = try c.decodeIfPresent(Bool.self, forKey: .cut)
        }

        private enum Keys: String, CodingKey {
            case ok, at, copied, error, more, part, cut
        }
    }

    /// A drive to add, as the web app's form has it.
    struct New: Sendable, Equatable {
        var name = ""
        var type = CloudDrives.kinds[0].id
        /// Only this folder in the cloud; empty is everything.
        var folder = ""
        /// The NAS folder it lands in; empty is "Cloud/" and its name.
        var dest = ""
        /// What `rclone authorize` printed on a computer.
        var token = ""

        /// The name as the NAS will know it: by this the new drive is tested next.
        var called: String { name.trimmingCharacters(in: .whitespaces) }

        /// What goes to the NAS. The token's quotes are made straight again: sent on by way of a
        /// note or a message they may have come out curly, and then it's no token any more.
        var body: J {
            let straight = token.replacingOccurrences(of: "\u{201C}", with: "\"").replacingOccurrences(of: "\u{201D}", with: "\"")
            return ["name": .s(called), "type": .s(type), "folder": .s(folder), "dest": .s(dest), "token": .s(straight)]
        }
    }
}

extension OneNASClient {
    // Drives and volumes

    /// Every volume on the NAS, and which of them OneNAS indexes.
    func volumesLayout() async throws -> Volumes.Layout {
        try await ifThere { try await self.get("/api/storage") }
    }

    /// Whether the NAS's list at this moment is the one that was `shown`, or is what's `wanted` already.
    func lists(_ shown: [Volumes.Choice], or wanted: [Volumes.Choice]) async throws -> Bool {
        let now = Set(try await volumesLayout().drives)
        return now == Set(shown) || now == Set(wanted)
    }

    /// Tells the NAS which volumes to index besides the main folder: the whole list, each with the
    /// folder it shows as. What's no longer on it leaves the index at once, which can take the NAS a
    /// while for a big drive; then OneNAS restarts to mount the rest. `newDisk` is where one of them is
    /// mounted whose place holds another disk now, which is the one to go on with.
    func index(volumes: [Volumes.Choice], newDisk: String? = nil) async throws {
        let list = J.a(volumes.map { .o(["path": .s($0.path), "name": .s($0.name)].merging($0.path == newDisk ? ["other": .b(true)] : [:]) { $1 }) })
        try await ifThere { try await self.act("/api/storage/drives", ["drives": list], within: 120) }
    }

    /// The same, with volumes that are on the NAS's list already and that it can't see right now (a drive
    /// that's unplugged), so that they stay on it. False from a NAS too old for that: it refuses such a
    /// list whole, before it changes anything, and has to be given one without them.
    func index(volumes: [Volumes.Choice], keeping away: [Volumes.Choice], newDisk: String? = nil) async throws -> Bool {
        do {
            try await index(volumes: volumes + away, newDisk: newDisk)
            return true
        } catch APIError.server(status: 400, message: let words) where away.contains(where: { words == "\($0.path) isn't a volume OneNAS can add" }) {
            return false
        }
    }

    /// What the NAS sees of its volumes and drives, as text for a bug report. A OneNAS can list its
    /// volumes and still be from before it wrote this: that's said in words, not as "Not Found".
    func volumesDetails() async throws -> String {
        try await ifThere { try await self.storageDetails() }
    }

    /// The folders at the top of the main folder, which the web app offers to leave out with a tap.
    func topFolders() async throws -> [String] {
        struct Reply: Decodable { var topFolders: [String]? }
        let reply: Reply = try await get("/api/settings")
        return reply.topFolders ?? []
    }

    /// Leaves a folder out of the index: it joins the folders OneNAS doesn't index as the NAS has
    /// them at this moment, which may be more than the page knew of. False when it was among them already.
    @discardableResult
    func leaveOut(folder: String) async throws -> Bool {
        try await ifThere {
            let now = try await self.nasSettings().values["exclude_folders"]?.list ?? []
            guard let next = Volumes.leavingOut(folder, from: now) else { return false }
            _ = try await self.save(settings: ["exclude_folders": .strings(next)])
            return true
        }
    }

    // Cloud drives

    /// The cloud drives with how each one's last copy went, and whether one is under way.
    func cloudDrives() async throws -> CloudDrives.Standing {
        try await ifThere { try await self.get("/api/connections") }
    }

    /// Adds one. For OneDrive the NAS asks Microsoft about the token first.
    func addCloudDrive(_ new: CloudDrives.New) async throws {
        try await ifThere { try await self.act("/api/cloud", new.body, within: 60) }
    }

    /// Stops copying one. What it copied stays on the NAS.
    func removeCloudDrive(_ name: String) async throws {
        try await ifThere { try await self.act("/api/cloud/\(name)", method: "DELETE") }
    }

    /// Has the NAS look into the drive, which it gives a minute. The reply says in words how it went.
    func testCloudDrive(_ name: String) async throws -> Tested {
        try await ifThere { try await self.ask("/api/cloud/\(name)/test", within: 90) }
    }

    /// Has every cloud drive copied now, not at its next turn. The NAS starts within the minute.
    func copyCloudDrivesNow() async throws {
        try await ifThere { try await self.act("/api/cloud/sync") }
    }

    /// How many hours pass between one copy and the next, from 1 to 168.
    func copyCloudDrives(everyHours hours: Int) async throws {
        try await ifThere { _ = try await self.save(settings: ["cloud_interval_hours": .i(hours)]) }
    }

    /// An older OneNAS answers for what it doesn't have yet with words that tell nobody anything.
    private func ifThere<T: Sendable>(_ work: () async throws -> T) async throws -> T {
        do {
            return try await work()
        } catch where Volumes.isLacking(error) {
            throw APIError.notFound(Volumes.notYet)
        }
    }
}
