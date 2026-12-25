import Foundation

extension J: Decodable {
    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .b(v) }
        else if let v = try? c.decode(Int.self) { self = .i(v) }
        else if let v = try? c.decode(Double.self) { self = .d(v) }
        else if let v = try? c.decode(String.self) { self = .s(v) }
        else if let v = try? c.decode([J].self) { self = .a(v) }
        else { self = .o(try c.decode([String: J].self)) }
    }
}

extension J {
    var text: String {
        switch self {
        case .s(let v): v
        case .i(let v): String(v)
        case .d(let v): String(v)
        case .b(let v): v ? "true" : "false"
        default: ""
        }
    }
    var flag: Bool { if case .b(let v) = self { v } else { false } }
    var number: Double { switch self { case .i(let v): Double(v); case .d(let v): v; default: 0 } }
    var list: [String] { if case .a(let v) = self { v.map(\.text) } else { [] } }
    /// A secret setting says only whether it's filled in.
    var isSet: Bool { if case .o(let v) = self { v["set"]?.flag ?? false } else { false } }
}

/// The NAS's own settings, and the pages around them: security, accounts, add-ons, links, phones.
/// All of it is the owner's, except changing your own password and listing your own phones' keys.
extension OneNASClient {
    func nasSettings() async throws -> NasSettings { try await get("/api/settings") }

    /// Saves only what's given. A secret left out is kept; "__clear__" empties one.
    func save(settings: [String: J]) async throws -> NasSettings {
        try await ask("/api/settings", method: "PUT", .o(settings))
    }

    // Whatever holds a password asks first whether it's a OneNAS that's there (`knock`): on another network the
    // same address can be somebody else's device

    /// The owner's password. The NAS signs every other device out and gives this one a new session.
    func changeOwnerPassword(current: String, new: String) async throws {
        try await knock(again: true)
        var req = request("/api/settings/password", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(["current_password": current, "password": new])
        let (data, http) = try await send(req)
        try Self.check(http, data)
        if let t = Self.sessionToken(in: http) { token = t }
    }

    func changeMyPassword(current: String, new: String) async throws {
        try await knock(again: true)
        try await act("/api/me/password", ["current_password": .s(current), "password": .s(new)])
    }

    /// A file's details: title, summary, category, tags, doc_type, correspondent, amount, doc_date, expires.
    /// Dates go as YYYY-MM-DD; null or "" empties a detail. The NAS then leaves the file's details alone.
    func edit(item id: Int, _ changes: [String: J]) async throws -> Item {
        try await ask("/api/items/\(id)", method: "PATCH", .o(changes))
    }

    // Security
    func security() async throws -> Security { try await get("/api/security") }
    /// Signs one browser or phone out, and says how many that was: none if it was out already.
    @discardableResult
    func endSession(_ id: String) async throws -> Int {
        struct Reply: Decodable { var ended: Int }
        let reply: Reply = try await ask("/api/security/sessions/\(id)/end")
        return reply.ended
    }
    /// Signs out every browser and phone but this one, each by itself: the NAS has a call for all the
    /// others at once, but takes its "others" for the name of one of them, and refuses it.
    func endOtherSessions() async throws -> SignedOut {
        let others = try await security().sessions.filter { !$0.current }
        var out = SignedOut(left: others.count)
        for row in others {
            do {
                out.ended += try await endSession(row.id)
                out.left -= 1
            } catch let error as APIError {
                if case .notSignedIn = error { throw error }
                out.why = error.localizedDescription
                // Every one after it would only wait as long for nothing
                if case .unreachable = error { break }
            }
        }
        return out
    }
    func twoStepStart(password: String) async throws -> TwoStepSetup {
        try await knock(again: true)
        return try await ask("/api/security/2fa/start", ["password": .s(password)])
    }
    func twoStepConfirm(code: String) async throws -> RecoveryCodes {
        try await ask("/api/security/2fa/confirm", ["code": .s(code)])
    }
    func twoStepNewCodes(password: String) async throws -> RecoveryCodes {
        try await knock(again: true)
        return try await ask("/api/security/2fa/recovery", ["password": .s(password)])
    }
    func twoStepOff(password: String) async throws {
        try await knock(again: true)
        try await act("/api/security/2fa/disable", ["password": .s(password)])
    }

    // Accounts
    func accounts() async throws -> [Account] { try await get("/api/accounts") }
    func addAccount(name: String, password: String, role: String, folders: [String]) async throws {
        try await knock(again: true)
        try await act("/api/accounts", ["name": .s(name), "password": .s(password), "role": .s(role), "folders": .strings(folders)])
    }
    func editAccount(_ id: Int, _ changes: [String: J]) async throws {
        if changes["password"] != nil { try await knock(again: true) }
        try await act("/api/accounts/\(id)", method: "PUT", .o(changes))
    }
    func deleteAccount(_ id: Int) async throws { try await act("/api/accounts/\(id)", method: "DELETE") }

    // Add-ons
    func addons() async throws -> Addons { try await get("/api/addons") }
    /// The NAS downloads an add-on before it answers, and sees to one at a time: the next waits for it.
    private static let addonWork: TimeInterval = 300
    func addAddon(_ id: String) async throws { try await act("/api/addons/\(id)", within: Self.addonWork) }
    func removeAddon(_ id: String, deleteData: Bool) async throws {
        try await act("/api/addons/\(id)", method: "DELETE", ["delete_data": .b(deleteData)], within: Self.addonWork)
    }

    // Links
    func shares() async throws -> [SharedLink] { try await get("/api/shares") }
    /// A link anyone can open, to one file or folder. `days` nil never ends.
    func share(item: Int? = nil, path: String? = nil, days: Int?) async throws -> MadeLink {
        var body: [String: J] = [:]
        if let item { body["item_id"] = .i(item) } else { body["path"] = .s(path ?? "") }
        body["days"] = days.map(J.i) ?? .null
        return try await ask("/api/shares", .o(body))
    }
    func endShare(_ id: Int) async throws { try await act("/api/shares/\(id)/end") }
    func uploadLinks() async throws -> [UploadLink] { try await get("/api/upload-links") }
    func makeUploadLink(folder: String, title: String, days: Int) async throws -> MadeLink {
        try await ask("/api/upload-links", ["folder": .s(folder), "title": .s(title), "days": .i(days)])
    }
    func endUploadLink(_ id: Int) async throws { try await act("/api/upload-links/\(id)/end") }

    // Phones
    /// The keys this account's phones send files with (`makeDeviceKey` makes one), and where each one's files land.
    func phones() async throws -> PhoneKeys { try await get("/api/phone") }

    // Connections
    /// The private links other apps read OneNAS through, and how far transcripts and photo descriptions have got.
    func connections() async throws -> Connections { try await get("/api/connections") }

    /// Sends a test alert with the settings that are saved. The reply says in words how it went.
    func testAlerts() async throws -> Tested { try await ask("/api/notify/test") }

    /// Tries a connection with what's typed, saved or not. The reply says in words how it went.
    func test(_ what: ConnectionTest) async throws -> Tested { try await ask(what.path, what.body, within: what.patience) }

    /// Has the NAS look for Immich on itself, on the ports it usually has. Nil when it isn't there.
    func findImmich() async throws -> FoundService? {
        let found: [String: FoundService] = try await ask("/api/setup/detect")
        return found["immich"]
    }

    /// How much room the earlier versions of documents take on the NAS.
    func versionsRoom() async throws -> VersionsRoom { try await get("/api/versions") }

    /// The weekly email as it would read now.
    func weeklyEmail() async throws -> WeeklyEmail { try await get("/api/weekly/preview") }
    /// Sends the weekly email now, without waiting for Monday.
    func sendWeeklyEmail() async throws { try await act("/api/weekly/send") }
}

struct NasSettings: Decodable, Sendable {
    var values: [String: J]
    var version: String?
    var dataRoot: String?
}

struct Security: Decodable, Sendable {
    struct Row: Decodable, Sendable, Identifiable {
        var id: String
        var created: Date?
        var lastSeen: Date?
        var ip: String?
        var agent: String?
        var current: Bool
        /// Whose sign-in it is: "" for the owner's own. Nil from an older NAS, which lists everybody's without saying.
        var who: String?
    }
    var twofa: Bool
    var recoveryLeft: Int
    var sessions: [Row]

    /// Somebody else is signed in with an account of their own: what signs everyone out signs them out too.
    var hasOthers: Bool { sessions.contains { $0.who?.isEmpty == false } }
}

/// How signing out everywhere else went.
struct SignedOut: Equatable, Sendable {
    /// How many browsers and phones were signed out.
    var ended = 0
    /// How many are still signed in, and why.
    var left = 0
    var why: String?
}

struct TwoStepSetup: Decodable, Sendable {
    var secret: String
    var uri: String
}

struct RecoveryCodes: Decodable, Sendable {
    var recoveryCodes: [String]
}

struct Account: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    var role: String
    var folders: [String]?
    var disabled: Bool?
    var lastLogin: Date?
    var signedIn: Int?
}

struct Addon: Decodable, Sendable, Identifiable {
    var id: String
    var name: String
    var summary: String?
    var description: String?
    var installed: Bool
    var running: Bool?
    var problem: String?
}

struct Addons: Decodable, Sendable {
    var addons: [Addon]
    var error: String?
    /// Add-ons this NAS has data for but couldn't download.
    var pending: [String]?
}

struct SharedLink: Decodable, Sendable, Identifiable {
    var id: Int
    var path: String
    var isDir: Bool?
    /// A few words the person who made it wrote beside it.
    var note: String?
    /// False for a link that shows the file without letting it be saved.
    var download: Bool?
    var createdBy: String?
    var expiresAt: Date?
    /// When it was turned off, if it was before its time.
    var revokedAt: Date?
    var views: Int?
    var live: Bool
    var url: String?
}

struct UploadLink: Decodable, Sendable, Identifiable {
    var id: Int
    var folder: String
    var title: String?
    var expiresAt: Date?
    var files: Int?
    var bytes: Int64?
    var lastUsed: Date?
    var live: Bool
    var url: String?
}

struct MadeLink: Decodable, Sendable {
    var url: String?
}

/// The keys an account's phones send files with. A key can only add files to its one folder.
struct PhoneKeys: Decodable, Sendable {
    /// One phone's key: its name, where its files land, and how much it has sent.
    struct Row: Decodable, Sendable, Identifiable {
        var id: Int
        var name: String
        var folder: String?
        var createdAt: Date?
        var lastUsed: Date?
        var files: Int?
    }
    var devices: [Row]
}

/// What Settings, Connections shows besides its settings: the private links, and the counts so far.
struct Connections: Decodable, Sendable {
    var calendarUrl: String?
    var haUrl: String?
    var haYaml: String?
    /// How many recordings are "done", "waiting" or "failed".
    var transcripts: [String: Int]?
    var captions: Int?
    /// Why the last alert couldn't be sent, if it couldn't.
    var notifyError: String?
}

/// How a test went, in words.
struct Tested: Decodable, Equatable, Sendable {
    var ok: Bool
    var message: String?
    /// Of a test of the alerts: the places that didn't get it, while another did.
    var failed: [String]?

    /// It went well, and everywhere.
    var went: Bool { ok && failed?.isEmpty != false }
}

/// Something the NAS connects to that can be tried before it's saved: the web app's "Test connection".
enum ConnectionTest: Equatable, Sendable {
    case immich(url: String, key: String)
    case mail(host: String, port: Int, user: String, password: String, folder: String)
    case speech(url: String, model: String, key: String)

    var path: String { if case .speech = self { "/api/transcribe/test" } else { "/api/setup/test" } }

    /// What's sent: the fields as they stand. A key or password that wasn't typed goes as nothing, and the
    /// NAS then uses the one it has saved, and only for the address or account it was saved with.
    var body: J {
        switch self {
        case .immich(let url, let key): ["service": "immich", "url": .s(Self.trimmed(url)), "token": .s(Self.trimmed(key))]
        case .mail(let host, let port, let user, let password, let folder):
            ["service": "mail", "host": .s(Self.trimmed(host)), "port": .i(port > 0 ? port : 993), "user": .s(Self.trimmed(user)),
             "token": .s(password), "folder": .s(Self.trimmed(folder))]
        case .speech(let url, let model, let key): ["url": .s(Self.trimmed(url)), "model": .s(Self.trimmed(model)), "key": .s(key)]
        }
    }

    /// How long the NAS may take over it. It gives a mail server half a minute for each address its name has and
    /// again for each step after that, and says why only once it has given up; a speech server may have to load
    /// its model before it answers the first time. A NAS that's gone is given up on within the minute all the same.
    var patience: TimeInterval? {
        switch self {
        case .immich: nil
        case .mail, .speech: 300
        }
    }

    /// What stands there while it's tried, in the web app's words.
    var waiting: String {
        if case .speech = self { "Testing… (a first run can take a minute while the server loads its model)" } else { "Testing…" }
    }

    /// How it went, in the NAS's words where it gave any.
    static func words(_ tested: Tested) -> String {
        if let said = tested.message, !said.isEmpty { return said }
        return tested.ok ? "Connected." : "It didn't connect."
    }

    private static func trimmed(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
}

/// The weekly email, as the text it would be sent as.
struct WeeklyEmail: Decodable, Sendable {
    var text: String
}

/// A program the NAS found on itself: where it answers.
struct FoundService: Decodable, Sendable, Equatable {
    var url: String
    var port: Int

    /// The address to open it at from outside the NAS: the NAS's own, as this iPhone reaches it,
    /// with the program's port. The web app takes the browser's address the same way.
    func forLinks(reaching nas: URL?) -> String? {
        guard let nas, var parts = URLComponents(url: nas, resolvingAgainstBaseURL: false), parts.host?.isEmpty == false else { return nil }
        parts.port = port
        parts.path = ""
        parts.query = nil
        parts.fragment = nil
        parts.user = nil
        parts.password = nil
        return parts.string
    }

    /// What the web app says under its "Find it on this NAS".
    static func words(_ hit: FoundService?) -> String {
        guard let hit else { return "Not found on the usual ports. Enter the address yourself." }
        return "Found on port \(hit.port). Save to use it."
    }
}

/// How much room the earlier versions of documents take: each content is counted once.
struct VersionsRoom: Decodable, Sendable, Equatable {
    var versions: Int
    var files: Int
    var bytes: Int64

    /// The web app's line, and nothing while no version is kept.
    var words: String? {
        guard versions > 0 else { return nil }
        return "\(versions.formatted()) version\(versions == 1 ? "" : "s") of \(files.formatted()) file\(files == 1 ? "" : "s") take \(Words.size(bytes) ?? "0 B"), in .onenas-versions in your NAS folder."
    }
}
