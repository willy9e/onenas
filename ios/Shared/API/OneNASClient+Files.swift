import Foundation

/// What the Files pages ask the NAS beyond one folder's listing: a change to many files at once,
/// a folder shared with the other accounts on the NAS or by a link, and the owner's locked
/// folders. The shapes are the NAS's own (app/onenas/routes/items.py, albums.py, shares.py,
/// uploads.py and locked.py).
enum FilesExtra {
    /// Whether a folder is one of these, or inside one.
    static func isWithin(_ path: String, _ folders: [String]) -> Bool {
        folders.contains { path == $0 || path.hasPrefix($0 + "/") }
    }

    // ---------------------------------------------------------------- many files at once

    /// One change made to every selected file. The web app's bulk bar sends one of these at a time.
    enum BulkChange: Sendable, Equatable {
        case addTag(String)
        case removeTag(String)
        /// "" takes the category off.
        case category(String)

        /// What `/api/items/bulk` is sent, under its own names.
        func body(ids: [Int]) -> J {
            switch self {
            case .addTag(let tag): return ["ids": .ints(ids), "add_tags": .strings([tag])]
            case .removeTag(let tag): return ["ids": .ints(ids), "remove_tags": .strings([tag])]
            case .category(let name): return ["ids": .ints(ids), "category": .s(name)]
            }
        }
    }

    /// The NAS's answer to a bulk change: how many files it was asked about.
    struct BulkUpdated: Decodable, Sendable {
        var updated: Int
    }

    /// Its answer to files added to an album: how many went in. A file the account can't see is left out.
    struct BulkAdded: Decodable, Sendable {
        var added: Int?
    }

    // ---------------------------------------------------------------- sharing between accounts

    /// A folder another account shares with this one.
    struct SharedFolder: Decodable, Sendable, Identifiable, Hashable {
        var id: Int
        var path: String
        /// A name, or "the owner".
        var sharedBy: String?
    }

    /// A folder this account shares with one other. The NAS keeps one of these for each account
    /// the folder is shared with, and stops them one at a time.
    struct SharedOut: Decodable, Sendable, Identifiable, Hashable {
        var id: Int
        var path: String
        var userId: Int?
        var userName: String?
    }

    /// Another account on this NAS, to share with.
    struct SharedAccount: Decodable, Sendable, Identifiable, Hashable {
        var id: Int
        var name: String
    }

    /// The web's Shared page: what's shared with this account, what it shares, and who there is
    /// to share with. A list the NAS leaves out is an empty one.
    struct SharedPage: Decodable, Sendable {
        var folders: [SharedFolder]
        var mine: [SharedOut]
        var albums: [FileAlbum]
        var users: [SharedAccount]

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            folders = try c.decodeIfPresent([SharedFolder].self, forKey: .folders) ?? []
            mine = try c.decodeIfPresent([SharedOut].self, forKey: .mine) ?? []
            albums = try c.decodeIfPresent([FileAlbum].self, forKey: .albums) ?? []
            users = try c.decodeIfPresent([SharedAccount].self, forKey: .users) ?? []
        }

        enum CodingKeys: String, CodingKey { case folders, mine, albums, users }

        /// What this account shares, a folder at a time, as the web lists it: the NAS sends the
        /// shares by folder and then by name, and that order is kept.
        var groups: [SharedGroup] {
            var all: [SharedGroup] = []
            for share in mine {
                if let i = all.firstIndex(where: { $0.path == share.path }) {
                    all[i].shares.append(share)
                } else {
                    all.append(SharedGroup(path: share.path, shares: [share]))
                }
            }
            return all
        }

        /// Who this account already shares a folder with.
        func shares(of path: String) -> [SharedOut] { mine.filter { $0.path == path } }
    }

    /// One folder this account shares, with everyone it's shared with.
    struct SharedGroup: Sendable, Identifiable, Hashable {
        var path: String
        var shares: [SharedOut]

        var id: String { path }
        /// "Anna, Ben"
        var names: String { shares.compactMap(\.userName).joined(separator: ", ") }
    }

    // ---------------------------------------------------------------- links for people without an account

    /// What a link opens: a folder and all that's in it, or one file.
    enum SharedLinkTarget: Sendable, Hashable {
        case folder(String), file(id: Int, name: String)

        var name: String {
            switch self {
            case .folder(let path): path.split(separator: "/").last.map(String.init) ?? "Files"
            case .file(_, let name): name
            }
        }

        /// What whoever has the link can see.
        var words: String {
            switch self {
            case .folder: "the files in this folder (and its folders)"
            case .file: "this file"
            }
        }
    }

    /// What a link may do, as the web's Share asks it.
    struct SharedLinkTerms: Sendable, Equatable {
        /// How many days it works. Nil has no end, which the web offers only to the owner.
        var days: Int? = 7
        /// The files can be downloaded, not only looked at.
        var downloads = true
        /// Shown to whoever opens the link.
        var note = ""
    }

    /// What a link for sending files into a folder may do, as the web's Get files asks it.
    struct SharedDropTerms: Sendable, Equatable {
        /// What it's for. Whoever opens the link sees it, so it can't be left out.
        var title = ""
        var note = ""
        var days = 14
        /// How much may come in through it, in MB.
        var most = 5120
        /// Each person says who they are, and gets a folder of their own.
        var asksName = true
    }

    /// The link the NAS made.
    struct SharedLinkMade: Decodable, Sendable, Equatable {
        var url: String
        var expiresAt: Date?
    }

    // ---------------------------------------------------------------- locked folders

    /// Every locked folder, by its path.
    struct LockedFolders: Decodable, Sendable {
        var folders: [String]?
    }

    /// A folder inside a locked folder. Its name is all there is: nothing in there is indexed.
    struct LockedFolder: Decodable, Sendable, Identifiable, Hashable {
        var name: String

        var id: String { name }
    }

    /// A file inside a locked folder, as the NAS reads it off the disk. It isn't one of OneNAS's
    /// files (it has no number, no picture, no details), so it's known by its path.
    struct LockedFile: Decodable, Sendable, Identifiable, Hashable {
        var name: String
        var path: String
        var size: Int64?
        /// When it last changed, in seconds since 1970, as the disk has it.
        var mtime: Double?
        /// With its dot, in small letters: ".pdf"
        var ext: String?

        var id: String { path }
        var changed: Date? { mtime.map { Date(timeIntervalSince1970: $0) } }
        /// The ending without its dot, in capitals, cut to what fits a small tile: "PDF"
        var badge: String {
            let ending = (ext ?? "").trimmingCharacters(in: CharacterSet(charactersIn: "."))
            return String((ending.isEmpty ? "file" : ending).prefix(5)).uppercased()
        }
    }

    /// What's inside a locked folder that's open.
    struct LockedListing: Decodable, Sendable {
        var folders: [LockedFolder]
        var files: [LockedFile]

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            folders = try c.decodeIfPresent([LockedFolder].self, forKey: .folders) ?? []
            files = try c.decodeIfPresent([LockedFile].self, forKey: .files) ?? []
        }

        enum CodingKeys: String, CodingKey { case folders, files }

        /// The web's line over the listing.
        var summary: String {
            let f = folders.count, n = files.count
            return "\(f.formatted()) \(f == 1 ? "folder" : "folders") · \(n.formatted()) \(n == 1 ? "file" : "files") · open for 10 minutes"
        }
    }

    /// A locked folder as its page finds it: shut, or open with what's inside. The NAS decides
    /// which, each time it's asked: it keeps locked folders open for ten minutes for this sign-in.
    enum LockedState: Sendable {
        case shut
        case open(LockedListing)
    }

    /// The NAS's answer to the right password.
    struct LockedOpened: Decodable, Sendable {
        /// How long it keeps locked folders open for this sign-in, in seconds.
        var openFor: Double?
    }

    /// The NAS's answer to locking a folder.
    struct LockedReply: Decodable, Sendable {
        /// Every locked folder there is now.
        var folders: [String]?
        /// How many indexed files OneNAS forgot. Left out when the folder was locked already.
        var forgot: Int?

        /// The web's words for it.
        var words: String {
            guard let forgot else { return "Locked." }
            return "Locked. OneNAS forgot \(forgot.formatted()) indexed \(forgot == 1 ? "file" : "files") inside."
        }
    }

    /// The NAS says a locked folder is shut with a status of its own.
    static func isShut(_ error: Error) -> Bool {
        if case APIError.server(status: 423, message: _) = error { return true }
        return false
    }
}

extension OneNASClient {
    /// One folder, as `browse(_:sort:)` reads it. With `hidden`, the folders whose names start
    /// with a dot are listed too: the web's "Hidden folders".
    func browse(_ path: String, sort: BrowseSort, hidden: Bool) async throws -> BrowseResult {
        var params = ["path": path, "sort": sort.rawValue]
        if hidden { params["hidden"] = "1" }
        return try await get("/api/browse", params)
    }

    // Many files at once

    /// Adds a tag to, takes a tag off, or sets the category of many files. Answers how many.
    /// For accounts that may change files.
    @discardableResult
    func bulkEdit(_ ids: [Int], _ change: FilesExtra.BulkChange) async throws -> Int {
        let reply: FilesExtra.BulkUpdated = try await ask("/api/items/bulk", change.body(ids: ids))
        return reply.updated
    }

    /// Puts files in an album. Answers how many went in. For every account, in an album it may add to.
    func bulkAdd(_ items: [Int], toAlbum id: Int) async throws -> Int {
        let reply: FilesExtra.BulkAdded = try await ask("/api/albums/\(id)", method: "PUT", ["add": .ints(items)])
        return reply.added ?? items.count
    }

    // Sharing a folder with other accounts on this NAS. Every account may, one kept to some folders too.

    func sharedPage() async throws -> FilesExtra.SharedPage { try await get("/api/shared") }

    /// Shares a folder with these accounts as well as whoever has it already. The top folder can't be shared.
    func shareFolder(_ path: String, with accounts: [Int]) async throws {
        try await act("/api/shared/folders", ["path": .s(path), "users": .ints(accounts)])
    }

    /// Stops one share: one folder, one account. For whoever shared it, the owner, or the account it's shared with.
    func stopSharingFolder(_ share: Int) async throws {
        try await act("/api/shared/folders/\(share)", method: "DELETE")
    }

    // Links to a folder, for people without an account. For the owner and editors.

    /// A link anyone can open, to a file, or to a folder and what's inside it.
    func shareLink(to target: FilesExtra.SharedLinkTarget, _ terms: FilesExtra.SharedLinkTerms) async throws -> FilesExtra.SharedLinkMade {
        var body: [String: J] = ["days": terms.days.map(J.i) ?? .null, "download": .b(terms.downloads), "note": .s(terms.note)]
        switch target {
        case .folder(let path): body["path"] = .s(path)
        case .file(let id, _): body["item_id"] = .i(id)
        }
        return try await ask("/api/shares", .o(body))
    }

    /// A link anyone can send files into a folder with. They see nothing of what's in it.
    func dropLink(into folder: String, _ terms: FilesExtra.SharedDropTerms) async throws -> FilesExtra.SharedLinkMade {
        try await ask("/api/upload-links", ["folder": .s(folder), "title": .s(terms.title), "note": .s(terms.note),
                                            "days": .i(terms.days), "max_mb": .i(terms.most), "ask_name": .b(terms.asksName)])
    }

    // Locked folders. The owner's: the NAS answers anyone else "not found".

    /// Every locked folder there is.
    func lockedFolders() async throws -> [String] {
        let reply: FilesExtra.LockedFolders = try await get("/api/locked")
        return reply.folders ?? []
    }

    /// Locks a folder: OneNAS forgets what it indexed inside it and asks for the password to open it.
    func lockFolder(_ path: String) async throws -> FilesExtra.LockedReply {
        try await ask("/api/locked", ["path": .s(path)], within: 600)
    }

    /// Stops locking a folder, for good: OneNAS indexes it again. Takes the owner's password.
    func stopLocking(_ path: String, password: String) async throws {
        try await knock(again: true)
        try await act("/api/locked/remove", ["path": .s(path), "password": .s(password)])
    }

    /// Opens the locked folders for this sign-in. The NAS keeps the time, and says how long it is in
    /// seconds: ten minutes.
    func openLocked(password: String) async throws -> Double {
        try await knock(again: true)
        let reply: FilesExtra.LockedOpened = try await ask("/api/locked/open", ["password": .s(password)])
        return reply.openFor ?? 600
    }

    /// Shuts them again now.
    func closeLocked() async throws { try await act("/api/locked/close") }

    /// What's inside a locked folder, or one inside it. Throws a 423 while they're shut: see `FilesExtra.isShut`.
    func lockedList(_ path: String) async throws -> FilesExtra.LockedListing {
        try await get("/api/locked/list", ["path": path])
    }

    /// A locked folder's file, as bytes. Asked for with the session, like any other file.
    func lockedFileURL(_ path: String) -> URL { url("/api/locked/file", ["path": path]) }
}
