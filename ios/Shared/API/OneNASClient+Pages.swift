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
    func act(_ path: String, method: String = "POST", _ body: J = [:]) async throws {
        var req = request(path, method: method)
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        let (data, http) = try await send(req)
        try Self.check(http, data)
    }

    func ask<T: Decodable>(_ path: String, method: String = "POST", _ body: J = [:]) async throws -> T {
        var req = request(path, method: method)
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        let (data, http) = try await send(req)
        try Self.check(http, data)
        return try Self.decode(data)
    }

    func fetch<T: Decodable>(_ path: String, _ params: [String: String] = [:]) async throws -> T { try await get(path, params) }

    // Review
    func suggestions(limit: Int = 200) async throws -> [QueueRow] { try await get("/api/suggestions", ["limit": String(limit)]) }
    func approve(_ id: Int, to path: String) async throws { try await act("/api/suggestions/\(id)/approve", ["to_path": .s(path)]) }
    func reject(_ id: Int) async throws { try await act("/api/suggestions/\(id)/reject") }
    func bulk(_ action: String, ids: [Int]) async throws -> BulkResult {
        try await ask("/api/suggestions/bulk", ["action": .s(action), "ids": .ints(ids)])
    }

    // Trash
    func trashList() async throws -> TrashList { try await get("/api/trash") }
    func restore(_ paths: [String]) async throws { try await act("/api/trash/restore", ["paths": .strings(paths)]) }
    func deleteForever(_ paths: [String]) async throws { try await act("/api/trash/delete", ["paths": .strings(paths)]) }
    func emptyTrash() async throws { try await act("/api/trash/delete", ["all": true]) }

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
    func addToAlbum(_ id: Int, items: [Int]) async throws { try await act("/api/albums/\(id)", method: "PUT", ["add": .ints(items)]) }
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
    func runCheck(_ key: String) async throws -> CheckRow { try await ask("/api/selfcheck/\(key)") }
    func updates() async throws -> Updates { try await get("/api/updates") }
    func activity(limit: Int = 100) async throws -> Activity { try await get("/api/activity", ["limit": String(limit)]) }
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
}

struct BulkResult: Codable, Sendable {
    struct Failure: Codable, Sendable { var id: Int; var error: String }
    var done: [Int]
    var failed: [Failure]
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

struct TrashList: Codable, Sendable {
    var items: [TrashEntry]
    var bytes: Int64
    var days: Int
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

    var item: Item { Item(id: id, path: path, name: name, ext: ext, kind: nil, size: size, title: title) }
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
    var files: Int
    var mine: Bool
    var sharedBy: String?
    var sharedWith: [String]?
}

struct AlbumPage: Codable, Sendable {
    struct Info: Codable, Sendable { var id: Int; var name: String; var mine: Bool; var smart: [String: String]? }
    var album: Info
    var items: [Item]
    var total: Int
}

struct Stats: Codable, Sendable {
    struct Totals: Codable, Sendable { var n: Int; var bytes: Int64 }
    struct KindCount: Codable, Sendable, Hashable { var kind: String?; var n: Int; var bytes: Int64 }
    struct ErrorRow: Codable, Sendable, Hashable { var path: String; var error: String? }
    var totals: Totals
    var kinds: [KindCount]
    var pending: Int
    var errors: [ErrorRow]
}

struct Backups: Codable, Sendable {
    struct Status: Codable, Sendable { var state: String?; var message: String?; var at: String? }
    struct File: Codable, Sendable, Hashable { var file: String; var day: String; var time: String; var bytes: Int64 }
    struct Verify: Codable, Sendable { var ok: Bool?; var at: String?; var message: String? }
    var online: Bool
    var status: Status?
    var files: [File]
    var count: Int
    var totalBytes: Int64
    var keep: Int
    var verify: Verify?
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
    var id: String { key }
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
}

struct IntegrityIssue: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var itemId: Int?
    var path: String
    var size: Int64?
    var foundAt: Date?
    /// OneNAS kept an earlier version with the contents the file should have.
    var hasGoodCopy: Bool
}

struct NasApp: Codable, Sendable, Identifiable, Hashable {
    var name: String
    var image: String
    var state: String
    var health: String?
    var upSeconds: Int?
    var update: Bool?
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
    var at: String?
    var id: String { key }
}

struct SelfCheck: Codable, Sendable {
    var version: String
    var checks: [CheckRow]
}

struct Updates: Codable, Sendable {
    var current: String
    var latest: String
    var available: Bool
    var notes: String
    var error: String
    var updaterOnline: Bool
}

struct Activity: Codable, Sendable {
    struct Row: Codable, Sendable, Identifiable, Hashable {
        var id: Int
        var at: Date?
        var kind: String
        var detail: String
        var who: String?
        var agent: String?
    }
    var rows: [Row]
    var total: Int
}
