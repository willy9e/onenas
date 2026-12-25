import Foundation

/// A small JSON value, for request bodies whose shape varies.
enum J: Encodable, Equatable, Sendable, ExpressibleByStringLiteral, ExpressibleByIntegerLiteral, ExpressibleByBooleanLiteral,
         ExpressibleByArrayLiteral, ExpressibleByDictionaryLiteral {
    case s(String), i(Int), d(Double), b(Bool), a([J]), o([String: J]), null

    init(stringLiteral v: String) { self = .s(v) }
    init(integerLiteral v: Int) { self = .i(v) }
    init(booleanLiteral v: Bool) { self = .b(v) }
    init(arrayLiteral v: J...) { self = .a(v) }
    init(dictionaryLiteral v: (String, J)...) { self = .o(Dictionary(v, uniquingKeysWith: { _, b in b })) }

    static func ints(_ v: [Int]) -> J { .a(v.map(J.i)) }
    static func strings(_ v: [String]) -> J { .a(v.map(J.s)) }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .s(let v): try c.encode(v)
        case .i(let v): try c.encode(v)
        case .d(let v): try c.encode(v)
        case .b(let v): try c.encode(v)
        case .a(let v): try c.encode(v)
        case .o(let v): try c.encode(v)
        case .null: try c.encodeNil()
        }
    }
}

/// The pages beyond files, photos and music: Review, Trash, Tasks, Library, Albums, Status.
extension OneNASClient {
    /// A change whose reply doesn't matter beyond "it worked".
    ///
    /// `within` is for work the NAS only answers for once all of it is done: how long it may take,
    /// see `sendAndWait`. Everything else is given half a minute.
    func act(_ path: String, method: String = "POST", _ body: J = [:], within seconds: TimeInterval? = nil) async throws {
        _ = try await reply(to: path, method, body, seconds)
    }

    /// `act`, for a change that has something to say.
    func ask<T: Decodable>(_ path: String, method: String = "POST", _ body: J = [:], within seconds: TimeInterval? = nil) async throws -> T {
        try Self.decode(try await reply(to: path, method, body, seconds))
    }

    private func reply(to path: String, _ method: String, _ body: J, _ seconds: TimeInterval?) async throws -> Data {
        var req = request(path, method: method)
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        let (data, http) = if let seconds { try await sendAndWait(req, atMost: seconds) } else { try await send(req) }
        try Self.check(http, data)
        return data
    }

    /// How long the NAS may take over files it moves. A big one going to another drive is copied, and
    /// so is every one of a thousand.
    static let movingFiles: TimeInterval = 1800

    func fetch<T: Decodable>(_ path: String, _ params: [String: String] = [:]) async throws -> T { try await get(path, params) }

    // Review
    /// What's waiting, most confident first. With `group`, only what would go to that folder ("" is
    /// the top folder): the web's Home opens Review on one group this way.
    func suggestions(limit: Int = 200, group: String? = nil) async throws -> [QueueRow] {
        var params = ["limit": String(limit)]
        if let group {
            params["by"] = "to"
            params["key"] = group
        }
        return try await get("/api/suggestions", params)
    }
    func approve(_ id: Int, to path: String) async throws { try await act("/api/suggestions/\(id)/approve", ["to_path": .s(path)], within: Self.movingFiles) }
    func reject(_ id: Int) async throws { try await act("/api/suggestions/\(id)/reject") }
    func bulk(_ action: String, ids: [Int]) async throws -> BulkResult {
        try await ask("/api/suggestions/bulk", ["action": .s(action), "ids": .ints(ids)], within: Self.movingFiles)
    }
    /// Approves or rejects everything waiting to go to one folder ("" is the top folder).
    func bulk(_ action: String, group: String) async throws -> BulkResult {
        try await ask("/api/suggestions/bulk", ["action": .s(action), "group": ["by": "to", "key": .s(group)]], within: Self.movingFiles)
    }
    /// Approves or rejects everything that's waiting. The NAS does up to 5,000 at a time.
    func bulkAll(_ action: String) async throws -> BulkResult {
        try await ask("/api/suggestions/bulk", ["action": .s(action), "group": ["all": true]], within: Self.movingFiles)
    }
    /// What was decided in Review, newest first, a hundred at a time. `status` is "approved",
    /// "rejected" or "failed"; "" is every decision.
    func decisions(status: String = "", offset: Int = 0) async throws -> ReviewHistory {
        try await get("/api/suggestions/history", ["status": status, "limit": "100", "offset": String(offset)])
    }
    /// Takes a decision back: an approved file moves back where it was, and its suggestion waits in Review again.
    func undoDecision(_ id: Int) async throws { try await act("/api/suggestions/\(id)/undo", within: Self.movingFiles) }

    // Trash
    func trashList() async throws -> TrashList { try await get("/api/trash") }
    /// Puts things back, and says where each is now: where a name was taken meanwhile it gets a "(2)".
    @discardableResult
    func restore(_ paths: [String]) async throws -> [String] { try await bringBack(paths).paths ?? [] }
    /// The same, with why some couldn't be put back. When that's all of them it's thrown.
    func bringBack(_ paths: [String]) async throws -> PutBack {
        try await ask("/api/trash/restore", ["paths": .strings(paths)], within: Self.movingFiles)
    }
    func deleteForever(_ paths: [String]) async throws { try await act("/api/trash/delete", ["paths": .strings(paths)], within: Self.movingFiles) }

    // Tasks
    func tasks() async throws -> Tasks { try await get("/api/tasks") }
    func taskControl(_ body: J) async throws { try await act("/api/tasks/control", method: "PUT", body) }
    func scanNow() async throws { try await act("/api/scan") }

    // Library
    func library() async throws -> Library { try await get("/api/library") }
    func libraryList(_ tab: String, q: String = "", sort: String = "title", genre: String = "") async throws -> LibList {
        try await get("/api/library/\(tab)/list", ["q": q, "sort": sort, "genre": genre])
    }
    func libraryOne(_ tab: String, id: Int) async throws -> LibOne { try await get("/api/library/\(tab)/one", ["id": String(id)]) }
    func libraryCoverURL(_ id: Int) -> URL { url("/api/library/cover/\(id)") }
    func comic(_ id: Int) async throws -> ComicBook { try await get("/api/library/comic/\(id)") }
    func comicPageURL(_ id: Int, page: Int) -> URL { url("/api/library/comic/\(id)/\(page)") }
    func progress(_ id: Int, position: Double, duration: Double?) async throws {
        try await act("/api/library/progress/\(id)", method: "PUT", ["position": .d(position), "duration": .d(duration ?? 0)])
    }
    func markSeen(_ ids: [Int], done: Bool) async throws { try await act("/api/library/seen", ["ids": .ints(ids), "done": .b(done)]) }

    // Albums of photos and files
    func photoAlbums() async throws -> [FileAlbum] { try await get("/api/albums") }
    func photoAlbum(_ id: Int, offset: Int = 0) async throws -> AlbumPage {
        try await get("/api/albums/\(id)", ["offset": String(offset), "limit": "200"])
    }
    func newAlbum(_ name: String, items: [Int] = []) async throws { try await act("/api/albums", ["name": .s(name), "items": .ints(items)]) }
    func removeFromAlbum(_ id: Int, items: [Int]) async throws { try await act("/api/albums/\(id)", method: "PUT", ["remove": .ints(items)]) }
    func renameAlbum(_ id: Int, to name: String) async throws { try await act("/api/albums/\(id)", method: "PUT", ["name": .s(name)]) }
    func deleteAlbum(_ id: Int) async throws { try await act("/api/albums/\(id)", method: "DELETE") }

    // Status
    func stats() async throws -> Stats { try await get("/api/stats") }
    func backups() async throws -> Backups { try await get("/api/backups") }
    func drives() async throws -> DriveHealth { try await get("/api/drives") }
    /// The bit-rot check: how far it has got and what it found. The owner's.
    func integrity() async throws -> Integrity { try await get("/api/integrity") }
    /// Puts back the copy OneNAS kept of a file the check found changed.
    func restoreGoodCopy(_ issue: Int) async throws { try await act("/api/integrity/\(issue)/restore") }
    /// "It's fine": the file was changed on purpose, by something that kept its date.
    func acceptChange(_ issue: Int) async throws { try await act("/api/integrity/\(issue)/accept") }
    func nasApps() async throws -> NasApps { try await get("/api/apps") }
    func selfCheck() async throws -> SelfCheck { try await get("/api/selfcheck") }
    /// One check of the whole. The document reader may have to be woken first, the AI to load its
    /// model, and the off-site copy to be looked for three times over: minutes, all told.
    func runCheck(_ key: String) async throws -> CheckRow { try await ask("/api/selfcheck/\(key)", within: 400) }

    // Activity
    /// The log of who did what, newest first. `kind` is one of the NAS's kinds, or several with
    /// commas between them ("" is everything); `q` keeps it to rows with those words in what was
    /// done, who did it, or the address and browser it came from; `offset` is how many newer ones
    /// to skip.
    func activity(limit: Int = 100, kind: String = "", q: String = "", offset: Int = 0) async throws -> Activity {
        var params = ["limit": String(limit)]
        if !kind.isEmpty { params["kind"] = kind }
        if !q.isEmpty { params["q"] = q }
        if offset > 0 { params["offset"] = String(offset) }
        return try await get("/api/activity", params)
    }
    /// Files added, changed, gone and moved in the last `days` days (1 to 90), by day and by folder.
    /// `kind` is "added", "changed", "deleted" or "moved"; `folder` keeps it to one folder.
    func changes(days: Int = 7, kind: String = "", folder: String = "") async throws -> Changes {
        var params = ["days": String(days)]
        if !kind.isEmpty { params["kind"] = kind }
        if !folder.isEmpty { params["folder"] = folder }
        return try await get("/api/changes", params)
    }
    /// Puts off-site copies and clean-ups on hold, or lets them carry on. The owner's.
    func holdChanges(_ on: Bool) async throws { try await act("/api/changes/hold", ["on": .b(on)]) }
}

// ------------------------------------------------------------------ what those pages get back

struct QueueRow: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var itemId: Int
    var fromPath: String
    var toPath: String
    var reason: String?
    var confidence: Double
    var status: String
    var summary: String?
    var size: Int64?
    var ext: String?
    var kind: String?
    /// The file's, not the one it would get.
    var category: String?
    /// Who the document is from and what kind it is, when OneNAS read them in it.
    var correspondent: String?
    var docType: String?
    /// The NAS marked it sensitive. Nil from one that doesn't say so here.
    var sensitive: Bool?
}

struct BulkResult: Codable, Sendable {
    struct Failure: Codable, Sendable { var id: Int; var error: String }
    var done: [Int]
    var failed: [Failure]
}

/// A decision made in Review, for its History.
struct ReviewDecision: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var itemId: Int?
    var fromPath: String
    var toPath: String
    /// "approved", "rejected" or "failed"
    var status: String
    var error: String?
    var decidedAt: Date?
    /// When an approved file was moved back.
    var undoneAt: Date?
    var ext: String?
    var kind: String?
    /// The file has a newer suggestion waiting, so this decision can't be taken back.
    var hasPending: Bool?
    var canUndo: Bool?
    /// The NAS marked the file sensitive. Nil from one that doesn't say so here.
    var sensitive: Bool?
}

struct ReviewHistory: Codable, Sendable {
    var rows: [ReviewDecision]
    /// How many decisions there are of each status, whatever is being shown.
    var counts: [String: Int]
    var total: Int
}

struct TrashEntry: Codable, Sendable, Identifiable, Hashable {
    var path: String
    var from: String
    var folder: Bool
    var files: Int?
    var bytes: Int64
    var at: Date?
    var empties: Date?
    var id: String { path }
}

/// What the NAS says once it put things back from the Trash.
struct PutBack: Decodable, Sendable {
    /// Where each is now.
    var paths: [String]?
    /// The first twenty that couldn't be, each as "path: why". An older NAS stops at the first
    /// one instead, and says only why.
    var errors: [String]?
}

struct TrashList: Codable, Sendable {
    var items: [TrashEntry]
    var bytes: Int64
    var days: Int
    /// How many things are in it, and how many of those aren't listed: the NAS stops at the newest five
    /// thousand. An older one says neither.
    var total: Int?
    var more: Int?
}

struct TaskRow: Codable, Sendable, Identifiable, Hashable {
    var key: String
    var name: String
    var icon: String
    var what: String
    var state: String
    var why: String
    var detail: String
    var left: Int?
    var last: String?
    var eta: Int?
    var progress: [Int]?
    /// How many it finished in the last hour, and in the last day.
    var hour: Int?
    var day: Int?
    /// When it may run: "auto", "night" or "off". Nil: it can't be made to wait.
    var mode: String?
    var id: String { key }
}

struct TaskControl: Codable, Sendable, Hashable {
    var paused: Bool
    var pausedUntil: Double?
    var nightAll: Bool
    var night: [Int]
    var isNight: Bool
    var cpu: Int
}

/// One of OneNAS's own parts (its pages, the background work, the database) and what it's using.
struct TaskPart: Codable, Sendable, Identifiable, Hashable {
    var name: String
    /// Percent of one core.
    var cpu: Double?
    var mem: Int64?
    var id: String { name }
}

struct Tasks: Codable, Sendable {
    var tasks: [TaskRow]
    var errors: Int
    var aiOk: Bool
    var workerOk: Bool
    var control: TaskControl
    var cpu: Double?
    var mem: Int64?
    var memTotal: Int64?
    var cores: Int
    var containers: [TaskPart]?
}

struct LibCard: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var grp: String
    var kind: String
    var title: String?
    var year: Int?
    var author: String?
    var rating: Double?
    var n: Int
    var seen: Int
    var duration: Double?
    var cover: Int
    /// The cover is marked sensitive: it's blurred for an account that blurs those. Nil from an
    /// older NAS, which doesn't say: the cover is drawn as it comes.
    var sensitive: Bool?
}

struct LibGoing: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var kind: String
    var grp: String
    var title: String
    var series: String?
    var season: Int?
    var episode: Double?
    var author: String?
    var position: Double
    var duration: Double?
    /// Its picture is marked sensitive, as a `LibCard`'s is.
    var sensitive: Bool?
}

struct Library: Codable, Sendable {
    struct Counts: Codable, Sendable { var movies: Int; var shows: Int; var books: Int; var audiobooks: Int }
    var counts: Counts
    var recent: [String: [LibCard]]
    var waiting: Int
    var going: [LibGoing]
}

struct LibList: Codable, Sendable {
    var items: [LibCard]
    var genres: [String]
}

struct LibFile: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var title: String
    var season: Int?
    var episode: Double?
    var duration: Double?
    var overview: String?
    var name: String
    var path: String
    var ext: String?
    var size: Int64?
    var resolution: String?
    var position: Double
    var done: Bool
    /// Where a book was left, in the reader's own words: a chapter and how far down it, or a page.
    var place: String? = nil
    /// The file itself is marked sensitive: an episode's still is a picture from it. Nil from an older NAS.
    var sensitive: Bool? = nil

    /// The file as its own page takes it: with its mark, so that page knows a sensitive one before it
    /// has read the file.
    var item: Item { Item(id: id, path: path, name: name, ext: ext, kind: nil, size: size, title: title, sensitive: sensitive) }
}

extension LibOne {
    /// One of its files as the players take it. What they show of it is the title's cover, so it's marked
    /// sensitive when the cover is, too.
    func plays(_ file: LibFile) -> Item {
        var item = file.item
        if sensitive == true { item.sensitive = true }
        return item
    }
}

struct LibOne: Codable, Sendable {
    var id: Int
    var kind: String
    var title: String?
    var year: Int?
    var author: String?
    var cover: Int
    var genres: [String]
    var overview: String?
    var files: [LibFile]
    var next: Int?
    /// Out of ten.
    var rating: Double?
    /// How many files it has, and how many of them this person has finished.
    var n: Int?
    var seen: Int?
    /// All of it, in seconds.
    var duration: Double?
    /// The cover is marked sensitive, as a `LibCard`'s is.
    var sensitive: Bool?
}

struct ComicBook: Codable, Sendable {
    var id: Int
    var title: String
    var pages: Int
}

struct FileAlbum: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    var smart: Bool
    var cover: Int?
    /// The cover is marked sensitive. Nil from an older NAS, which has to be asked about the picture.
    var coverSensitive: Bool?
    var files: Int
    var mine: Bool
    var sharedBy: String?
    var sharedWith: [String]?
    /// The people it's shared with may put files in and take them out, not only look.
    var othersAdd: Bool?

    /// Whether this account may add to it by hand: never a smart album, which fills itself.
    var takesFiles: Bool { !smart && (mine || othersAdd == true) }
}

struct AlbumPage: Codable, Sendable {
    struct Info: Codable, Sendable {
        var id: Int
        var name: String
        var mine: Bool
        var smart: [String: String]?
        var othersAdd: Bool?
        var sharedBy: String?
        var cover: Int?

        /// Whether this account may take files out and put them in: its own album, or one shared
        /// with it that lets others add. Never a smart album.
        var takesFiles: Bool { smart == nil && (mine || othersAdd == true) }

        /// Whether it may take out what others put in as well. From 0.23.18 on that's for the album's owner and
        /// the NAS's.
        func mayTakeOutAll(on nas: ServerConfig?) -> Bool { mine || nas?.me.owner == true || nas?.isAtLeast("0.23.18") == false }
    }
    struct Person: Codable, Sendable, Hashable { var id: Int; var name: String }
    var album: Info
    var items: [Item]
    var total: Int
    var sharedWith: [Person]?
}

struct Stats: Codable, Sendable {
    struct Totals: Codable, Sendable { var n: Int; var bytes: Int64 }
    struct KindCount: Codable, Sendable, Hashable { var kind: String?; var n: Int; var bytes: Int64 }
    struct ErrorRow: Codable, Sendable, Hashable { var path: String; var error: String? }
    /// How many files are at each step: "new" (to extract), "extracted" (to tag), "done", "error".
    struct StepCount: Codable, Sendable, Hashable { var status: String?; var n: Int }
    /// The worker's own notes, each as OneNAS keeps it: a moment, or "1" and "0" for yes and no.
    struct Notes: Codable, Sendable, Hashable { var lastScan: String?; var scanRunning: String?; var aiOk: String? }
    var totals: Totals
    var kinds: [KindCount]
    var pending: Int
    /// What's coming up, counted the ways the menu can: "week", "month", "overdue".
    var dueCounts: [String: Int]?
    var errors: [ErrorRow]
    var status: [StepCount]?
    var state: Notes?
    var immich: Bool?
}

struct Backups: Codable, Sendable {
    struct Status: Codable, Sendable { var state: String?; var message: String?; var at: String? }
    struct File: Codable, Sendable, Hashable { var file: String; var day: String; var time: String; var bytes: Int64 }
    struct Verify: Codable, Sendable {
        var ok: Bool?
        var at: String?
        var message: String?
        /// The backup that was test-restored, and how many file records came back.
        var file: String?
        var items: Int?
    }
    var online: Bool
    var status: Status?
    var files: [File]
    var count: Int
    var totalBytes: Int64
    var keep: Int
    var verify: Verify?
    /// The hour of the night it runs at, the folder it writes to, and how often it tests a restore.
    var hour: String?
    var dir: String?
    var verifyDays: Int?
}

struct Drive: Codable, Sendable, Identifiable, Hashable {
    var name: String
    var key: String
    var type: String
    var size: Int64?
    var temp: Int?
    var hours: Int?
    var wear: Int?
    var status: String
    var notes: [String]
    var device: String?
    /// The end of its serial number.
    var serial: String?
    /// Connected by USB. Nil when the NAS can't tell, and from one before 0.23.16.
    var usb: Bool?
    var id: String { key }

    /// Drives as the web app's card tells them apart: under headings, once one of them is on USB.
    static func parts(_ drives: [Drive]) -> [(title: String?, drives: [Drive])] {
        let cable = drives.filter { $0.usb == true }, rest = drives.filter { $0.usb != true }
        guard !cable.isEmpty else { return [(nil, drives)] }
        return [(rest.allSatisfy { $0.usb == false } ? "Inside the NAS" : "Other drives", rest), ("Connected by USB", cable)].filter { !$0.1.isEmpty }
    }
}

struct DriveHealth: Codable, Sendable {
    var online: Bool
    var drives: [Drive]
    var checked: String?
    var note: String?
}

/// The bit-rot check. A file whose contents changed while its size and date stayed the same was
/// damaged, not edited.
struct Integrity: Codable, Sendable {
    var on: Bool
    var days: Int
    var files: Int
    /// Re-read and matched in the last `days` days.
    var checked: Int
    var last: String?
    var issues: [IntegrityIssue]

    /// "2 files changed by themselves or can't be read": what the check found, in the web's words.
    static func found(_ issues: [IntegrityIssue]) -> String {
        let n = issues.count, unread = issues.filter(\.isUnreadable).count
        let changed = n == 1 ? "changed by itself" : "changed by themselves"
        return "\(n.formatted()) file\(n == 1 ? "" : "s") " + (unread == 0 ? changed : unread == n ? "can't be read" : "\(changed) or can't be read")
    }
}

struct IntegrityIssue: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var itemId: Int?
    var path: String
    var size: Int64?
    var foundAt: Date?
    /// OneNAS kept an earlier version with the contents the file should have.
    var hasGoodCopy: Bool
    /// It's there, and the disk doesn't give it back. Nil from an older NAS, which looks only for changes.
    var unreadable: Bool?

    var isUnreadable: Bool { unreadable == true }
}

struct NasApp: Codable, Sendable, Identifiable, Hashable {
    var name: String
    var image: String
    var state: String
    var health: String?
    var upSeconds: Int?
    var update: Bool?
    /// Its name in the compose file it came from, shorter than the container's.
    var service: String?
    var restarts: Int?
    var exitCode: Int?
    var id: String { name }
}

struct NasApps: Codable, Sendable {
    var online: Bool
    var apps: [NasApp]
    var problems: [String]
}

struct CheckRow: Codable, Sendable, Identifiable, Hashable {
    var key: String
    var name: String
    var icon: String
    var state: String?
    var said: String
    var fix: String
    /// Where what to do about it is done, as the web app's address: "#/settings/backups".
    var link: String?
    var at: String?
    var id: String { key }
}

struct SelfCheck: Codable, Sendable {
    var version: String
    var checks: [CheckRow]
}

struct Activity: Codable, Sendable {
    struct Row: Codable, Sendable, Identifiable, Hashable {
        var id: Int
        var at: Date?
        var kind: String
        var detail: String
        var who: String?
        var agent: String?
        var ip: String?
    }
    var rows: [Row]
    /// How many there are of what was asked for, sent here or not.
    var total: Int
    /// Failed sign-ins in the last 7 days. (The NAS's "failed_7d".)
    var failed7D: Int?
}

/// What changed on the NAS as OneNAS saw it on its scans: by day, by folder, and the latest changes.
struct Changes: Codable, Sendable {
    struct Day: Codable, Sendable, Identifiable, Hashable {
        /// "2026-03-14"
        var day: String
        var added: Int
        var changed: Int
        var deleted: Int
        var moved: Int
        var id: String { day }
    }
    struct Folder: Codable, Sendable, Identifiable, Hashable {
        /// "(top level)" for files in no folder.
        var folder: String
        var added: Int
        var changed: Int
        var deleted: Int
        var moved: Int
        var id: String { folder }
    }
    struct Event: Codable, Sendable, Hashable {
        var at: Date?
        /// "added", "changed", "deleted" or "moved"
        var kind: String
        var path: String
        var toPath: String?
        var size: Int64?
    }
    /// Off-site copies and clean-ups are on hold, and why. `by` is "changes", "owner" or "move".
    struct Hold: Codable, Sendable, Hashable {
        var text: String?
        var by: String?
    }
    var days: [Day]
    var folders: [Folder]
    var events: [Event]
    /// Every change in the period, of any kind.
    var total: Int
    /// What the alert said, when lots changed at once in this period.
    var alert: String?
    var hold: Hold?
}
