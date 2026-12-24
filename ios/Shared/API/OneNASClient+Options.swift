import Foundation

// An account's options: how it wants the menu and each page (app/onenas/prefs.py). They're kept on
// the NAS, so what's chosen in the web app holds here, and the other way round.

/// What the NAS answers when options are asked for or changed.
struct OptionsReply: Codable, Sendable {
    /// Every option as it holds now: the usual ones filled in, and what the owner fixed on top.
    var prefs: [String: PrefValue]
    var defaults: [String: PrefValue]?
    /// What the owner fixed for this account.
    var locked: [String: PrefValue]?
    /// Whose they are, when the owner asks for somebody else's.
    var name: String?
}

extension OneNASClient {
    /// This account's options as they hold now.
    func options() async throws -> OptionsReply { try await get("/api/prefs") }

    /// Changes some of this account's options, and says how all of them hold now. The NAS takes all of
    /// them or none.
    func change(options: [String: PrefValue]) async throws -> OptionsReply {
        try await call("/api/prefs", method: "PUT", json: options)
    }

    /// One section's options ("photos") back to how they come.
    func resetOptions(section: String) async throws -> OptionsReply {
        let (data, http) = try await send(request("/api/prefs", ["section": section], method: "DELETE"))
        try Self.check(http, data)
        return try Self.decode(data)
    }

    // The owner sees to the other accounts' as well.

    func options(of account: Int) async throws -> OptionsReply { try await get("/api/accounts/\(account)/prefs") }

    func change(options: [String: PrefValue], of account: Int) async throws -> OptionsReply {
        try await call("/api/accounts/\(account)/prefs", method: "PUT", json: ["prefs": options])
    }

    /// Fixes options for another account, which then can't change them: `menu.hidden` and
    /// `photos.sensitive` are the two the NAS lets the owner fix. What isn't named here is let go of.
    func fix(options: [String: PrefValue], for account: Int) async throws -> OptionsReply {
        try await call("/api/accounts/\(account)/prefs", method: "PUT", json: ["locked": options])
    }
}
