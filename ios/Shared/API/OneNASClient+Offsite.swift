import Foundation

// Copies kept somewhere that isn't the NAS, as the web app's Settings has them under Backups:
// OneNAS's own backups sent off-site (app/onenas/offsite.py), the folders of files that go there too
// (offsite_files.py), and the one file of settings to keep or to load (configbackup.py). All of it is
// the owner's: the NAS turns every other account away.

/// How sending OneNAS's backups off-site stands.
struct OffsiteState: Decodable, Sendable, Equatable {
    /// How the last backup went there, or how the one on its way is doing.
    struct Status: Decodable, Sendable, Equatable {
        /// "running", "done" or "failed".
        var state: String?
        /// Which backup, and how long it took or why it didn't go.
        var message: String?
        /// When the NAS wrote this down, as it writes a moment.
        var at: String?
        /// How many backups are kept there now.
        var kept: Int?
    }

    /// Where to send them is filled in, with a passphrase.
    var configured: Bool?
    /// "s3", "sftp", or "" for nowhere.
    var kind: String?
    var status: Status?
    /// The NAS's names for the kinds of place, by "s3" and "sftp".
    var kinds: [String: String]?
    /// The newest backup on the NAS, by its file's name: the one "send now" sends. None while there's no backup.
    var newestLocal: String?
}

/// How copying the chosen folders off-site stands.
struct FilesOffsite: Decodable, Sendable, Equatable {
    /// A few files read back from there after a copy, and compared with the ones here.
    struct Check: Decodable, Sendable, Equatable {
        var ok: Bool?
        var checked: Int?
    }

    /// The folder that was put back last, or why it couldn't be.
    struct Restored: Decodable, Sendable, Equatable {
        var folder: String?
        /// "current" for the latest copy, or the night whose earlier versions it was: "2026-12-20".
        var night: String?
        var ok: Bool?
        /// Where it is now, from the top of the NAS: "_restored/2026-12-24 0312 current/Documents".
        var to: String?
        var error: String?
        /// When it ended. An older NAS doesn't say.
        var at: String?
    }

    /// A folder that's being put back at this moment.
    struct PuttingBack: Decodable, Sendable, Equatable {
        var folder: String?
        var night: String?
        var to: String?
        /// Since when.
        var at: String?
    }

    struct Status: Decodable, Sendable, Equatable {
        /// "running", "done", "failed", or "held" while off-site copies wait for the owner's word. None when
        /// all the NAS has to tell is of a folder put back before anything was copied.
        var state: String?
        var message: String?
        /// When the NAS wrote this down. Putting a folder back writes it anew.
        var at: String?
        var check: Check?
        var restored: Restored?
    }

    /// Folders are chosen, and there's somewhere to send them.
    var configured: Bool?
    /// Off-site copy itself is set up: where copies go, and a passphrase.
    var destinationReady: Bool?
    /// The folders chosen, whether or not they're on the NAS.
    var folders: [String]?
    /// The chosen ones that aren't on the NAS.
    var missing: [String]?
    /// For how many days changed and deleted files are kept there as they were.
    var days: Int?
    var status: Status?
    /// The folders being put back, whoever asked for them. Nil from an older NAS, which says nothing of one
    /// until it's done with it.
    var puttingBack: [PuttingBack]?
    /// The volumes that may be another disk now under the same name. Nothing is cleared out of their
    /// copies until the owner says so. Nil from an older NAS.
    var otherDisk: [String]?
}

/// A settings file as the NAS made it, and the name it gave it.
struct SettingsFile: Sendable, Equatable {
    var name: String
    var data: Data
}

/// What loading a settings file would change, part by part: the NAS's answer before anything is changed.
struct SettingsFilePlan: Decodable, Sendable, Equatable {
    /// One kind of thing in the file: how many of it, and how many of those would come in. The NAS
    /// doesn't count ahead for Review views and for places in long audio.
    struct Count: Decodable, Sendable, Equatable {
        var inFile: Int?
        var add: Int?
        /// How many of the kind are on this NAS and make way when the file's replace them: also where the
        /// file has none to put in their place. A newer NAS says it, and only when asked about replacing.
        var here: Int?
        /// The add-on that keeps this kind, by its name, when the NAS hasn't got it: none of them are loaded.
        var needs: String?
    }

    struct Settings: Decodable, Sendable, Equatable {
        var inFile: Int?
        /// The settings that aren't as the file has them, by their keys.
        var change: [String]?
        /// The ones this OneNAS has no use for.
        var skipped: [String]?
    }

    /// The songs and audiobooks that the file's playlists and places name, and how many of them are on this NAS.
    struct Found: Decodable, Sendable, Equatable {
        var of: Int?
        var found: Int?
    }

    /// When the file was made and by which OneNAS, as the file itself says: anything may stand there.
    var made: J?
    var onenas: J?
    /// It has passwords and keys in it, locked with a passphrase.
    var hasSecrets: Bool?
    /// The passphrase that was sent along opens them.
    var secretsOpened: Bool?
    var settings: Settings?
    var rules: Count?
    var savedSearches: Count?
    var properties: Count?
    var playlists: Count?
    var reviewViews: Count?
    var playPositions: Count?
    var filesFound: Found?
    /// It carries how the web app looked in the browser it was made in.
    var browser: Bool?
}

extension OneNASClient {
    /// The NAS writes a small file there, reads it back and deletes it, and gives the storage two
    /// minutes for each of the three before it answers.
    private static let testTakes: TimeInterval = 400
    /// It asks the storage which nights it keeps, and gives it ten minutes to say.
    private static let nightsTake: TimeInterval = 620
    /// A file with thousands of songs in its playlists is put in place row by row before the answer.
    private static let loadTakes: TimeInterval = 300

    // Off-site backup

    /// How sending the backups off-site stands. Nil from a OneNAS from before it sent any.
    func offsite() async throws -> OffsiteState? {
        do {
            let state: OffsiteState = try await get("/api/offsite")
            return state
        } catch APIError.notFound {
            return nil
        }
    }

    /// Has the NAS write a test file there, read it back and delete it, through the encryption. It
    /// answers once that's done, and what's thrown says in the NAS's words why it didn't work.
    func testOffsite() async throws { try await act("/api/offsite/test", within: Self.testTakes) }

    /// Sends the newest backup there now. The NAS answers at once and goes on by itself: `offsite`
    /// says how it went.
    func sendBackupOffsite() async throws { try await act("/api/offsite/send") }

    // Your files off-site

    /// How copying the chosen folders off-site stands. Nil from a OneNAS from before it copied any.
    func filesOffsite() async throws -> FilesOffsite? {
        do {
            let state: FilesOffsite = try await get("/api/offsite/files")
            return state
        } catch APIError.notFound {
            return nil
        }
    }

    /// The nights whose changed and deleted files are still kept there, the newest first: "2026-12-20".
    func offsiteNights() async throws -> [String] {
        let (data, http) = try await sendAndWait(request("/api/offsite/files/versions"), atMost: Self.nightsTake)
        try Self.check(http, data)
        let kept: Nights = try Self.decode(data)
        return kept.nights ?? []
    }

    /// Copies the chosen folders there now. The NAS answers at once and goes on by itself, for as long
    /// as it takes: `filesOffsite` says how far it is.
    func copyFilesOffsite() async throws { try await act("/api/offsite/files/run") }

    /// The owner says that what's there of these volumes and isn't on them any more may go. From the
    /// next copy on theirs is as the disk under that name is now.
    func letOldFilesGo(of volumes: [String]) async throws { try await act("/api/offsite/files/follow", ["volumes": .strings(volumes)]) }

    /// Has the NAS copy a folder back from there as it was on `night` ("current" is the latest copy),
    /// into a folder of its own under _restored: nothing on the NAS is written over. Returns where that
    /// is. The NAS goes on after the answer, and says nothing of it until it's done.
    func putBack(folder: String, night: String) async throws -> String {
        let begun: PutBackBegun = try await ask("/api/offsite/files/restore", ["folder": .s(folder), "night": .s(night)])
        return begun.to ?? ""
    }

    // The settings file

    /// The settings file, to keep somewhere. With a `passphrase` it has the passwords and keys in it too,
    /// locked with that, and the NAS wants the account's `password` before it hands them out.
    func settingsFile(passphrase: String? = nil, password: String = "") async throws -> SettingsFile {
        var body: [String: J] = [:]
        if let passphrase {
            // The password is for a OneNAS, and not for what else may be at the address on another network
            try await knock(again: true)
            body = ["passphrase": .s(passphrase), "password": .s(password)]
        }
        var req = request("/api/config-backup/export", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(J.o(body))
        let (data, http) = try await send(req)
        try Self.check(http, data)
        // It's kept for the day the NAS is gone: what isn't a settings file is better not kept as one
        guard (try? Self.decoder.decode(Marked.self, from: data))?.format == "onenas-settings" else { throw APIError.notOneNAS }
        return SettingsFile(name: Self.fileName(in: http.value(forHTTPHeaderField: "Content-Disposition")), data: data)
    }

    /// The name a reply wants its file kept under (`attachment; filename="onenas-settings-2026-12-24.json"`),
    /// without what a file's name can't have. A reply that names none gets the web app's name for it.
    static func fileName(in disposition: String?, orElse unnamed: String = "onenas-settings.json") -> String {
        guard let disposition, let start = disposition.range(of: "filename=\""),
              let end = disposition[start.upperBound...].firstIndex(of: "\"") else { return unnamed }
        let given = disposition[start.upperBound..<end].trimmingCharacters(in: .whitespaces)
        // Dots alone are a folder to iOS, and no name at all is none
        return given.contains { $0 != "." } ? Handed.name(given) : unnamed
    }

    /// What loading this settings file would change. Nothing is changed by asking. `replace` is for
    /// swapping the rules, searches, properties and playlists here for the file's; `passphrase` opens
    /// the file's passwords and keys, when it has some.
    func settingsFilePlan(_ file: String, replace: Bool, passphrase: String = "") async throws -> SettingsFilePlan {
        // The file is private, and its passphrase more so: neither is for somebody else's device
        try await knock(again: !passphrase.isEmpty)
        return try await ask("/api/config-backup/preview", .o(Self.settingsFileBody(file, replace: replace, passphrase: passphrase)))
    }

    /// Loads a settings file into this OneNAS, as `settingsFilePlan` said it would. The NAS wants the
    /// account's password for it, and answers once everything is in place. Returns the kinds that stayed out,
    /// by the NAS's names for them, each with the add-on it needs.
    func loadSettingsFile(_ file: String, replace: Bool, passphrase: String = "", password: String) async throws -> [String: String] {
        struct Loaded: Decodable { var notLoaded: [String: String]? }
        try await knock(again: true)
        var body = Self.settingsFileBody(file, replace: replace, passphrase: passphrase)
        body["password"] = .s(password)
        let loaded: Loaded = try await ask("/api/config-backup/restore", .o(body), within: Self.loadTakes)
        return loaded.notLoaded ?? [:]
    }

    /// A passphrase goes along only when one was typed: the NAS takes an empty one for none, as the web sends none.
    private static func settingsFileBody(_ file: String, replace: Bool, passphrase: String) -> [String: J] {
        var body: [String: J] = ["file": .s(file), "replace": .b(replace)]
        if !passphrase.isEmpty { body["passphrase"] = .s(passphrase) }
        return body
    }
}

private struct Nights: Decodable {
    var nights: [String]?
}

private struct PutBackBegun: Decodable {
    var to: String?
}

/// Every settings file says that it is one.
private struct Marked: Decodable {
    var format: String?
}
