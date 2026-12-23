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

/// The NAS's own settings, and the pages around them: security, accounts, add-ons, links.
/// All of it is the owner's, except changing your own password.
extension OneNASClient {
    func nasSettings() async throws -> NasSettings { try await get("/api/settings") }

    /// Saves only what's given. A secret left out is kept; "__clear__" empties one.
    func save(settings: [String: J]) async throws -> NasSettings {
        try await ask("/api/settings", method: "PUT", .o(settings))
    }

    /// The owner's password. The NAS signs every other device out and gives this one a new session.
    func changeOwnerPassword(current: String, new: String) async throws {
        var req = request("/api/settings/password", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(["current_password": current, "password": new])
        let (data, http) = try await send(req)
        try Self.check(http, data)
        if let t = Self.sessionToken(in: http) { token = t }
    }

    func changeMyPassword(current: String, new: String) async throws {
        try await act("/api/me/password", ["current_password": .s(current), "password": .s(new)])
    }

    /// A file's details: title, summary, category, tags, doc_type, correspondent, amount, doc_date, expires.
    /// Dates go as YYYY-MM-DD; null or "" empties a detail. The NAS then leaves the file's details alone.
    func edit(item id: Int, _ changes: [String: J]) async throws -> Item {
        try await ask("/api/items/\(id)", method: "PATCH", .o(changes))
    }

    // Security
    func security() async throws -> Security { try await get("/api/security") }
    func endSession(_ id: String) async throws { try await act("/api/security/sessions/\(id)/end") }
    func endOtherSessions() async throws { try await act("/api/security/sessions/others/end") }
    func twoStepStart(password: String) async throws -> TwoStepSetup {
        try await ask("/api/security/2fa/start", ["password": .s(password)])
    }
    func twoStepConfirm(code: String) async throws -> RecoveryCodes {
        try await ask("/api/security/2fa/confirm", ["code": .s(code)])
    }
    func twoStepNewCodes(password: String) async throws -> RecoveryCodes {
        try await ask("/api/security/2fa/recovery", ["password": .s(password)])
    }
    func twoStepOff(password: String) async throws { try await act("/api/security/2fa/disable", ["password": .s(password)]) }

    // Accounts
    func accounts() async throws -> [Account] { try await get("/api/accounts") }
    func addAccount(name: String, password: String, role: String, folders: [String]) async throws {
        try await act("/api/accounts", ["name": .s(name), "password": .s(password), "role": .s(role), "folders": .strings(folders)])
    }
    func editAccount(_ id: Int, _ changes: [String: J]) async throws { try await act("/api/accounts/\(id)", method: "PUT", .o(changes)) }
    func deleteAccount(_ id: Int) async throws { try await act("/api/accounts/\(id)", method: "DELETE") }

    // Add-ons
    func addons() async throws -> Addons { try await get("/api/addons") }
    func addAddon(_ id: String) async throws { try await act("/api/addons/\(id)") }
    func removeAddon(_ id: String, deleteData: Bool) async throws {
        try await act("/api/addons/\(id)", method: "DELETE", ["delete_data": .b(deleteData)])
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
    }
    var twofa: Bool
    var recoveryLeft: Int
    var sessions: [Row]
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
}

struct SharedLink: Decodable, Sendable, Identifiable {
    var id: Int
    var path: String
    var isDir: Bool?
    var createdBy: String?
    var expiresAt: Date?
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
    var live: Bool
    var url: String?
}

struct MadeLink: Decodable, Sendable {
    var url: String?
}
