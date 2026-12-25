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
    func change(options: [String: PrefValue]) async throws -> OptionsReply { try await change("/api/prefs", options) }

    /// An older NAS doesn't have all the options there are here. It turns one down by its own name for it,
    /// which is on no page: "Unknown option library.subs".
    private func change(_ path: String, _ json: some Encodable) async throws -> OptionsReply {
        do {
            return try await call(path, method: "PUT", json: json)
        } catch APIError.server(status: 400, message: let words) where words.hasPrefix("Unknown option ") {
            throw APIError.server(status: 400, message: "Your OneNAS doesn't have this option yet. It comes with an update.")
        }
    }

    // The owner sees to the other accounts' as well.

    func options(of account: Int) async throws -> OptionsReply { try await get("/api/accounts/\(account)/prefs") }

    func change(options: [String: PrefValue], of account: Int) async throws -> OptionsReply {
        try await change("/api/accounts/\(account)/prefs", ["prefs": options])
    }

    /// Locks pages off for another account, or lets go of them (with a no), and leaves the others as
    /// they are by then. Nil from an older NAS: it takes no notice, and wants the whole list (`fix`).
    func lock(pages: [String: Bool], for account: Int) async throws -> OptionsReply? {
        let on = pages.filter(\.value).keys.sorted(), off = pages.filter { !$0.value }.keys.sorted()
        let reply: OptionsReply = try await call("/api/accounts/\(account)/prefs", method: "PUT", json: ["lock_pages": on, "unlock_pages": off])
        let now = Set(reply.locked?["menu.hidden"]?.words ?? [])
        return now.isSuperset(of: on) && now.isDisjoint(with: off) ? reply : nil
    }

    /// Fixes options for another account, which then can't change them: `menu.hidden` and
    /// `photos.sensitive` are the two the NAS lets the owner fix. All that stays fixed is to be named: an older
    /// NAS lets go of what isn't.
    func fix(options: [String: PrefValue], for account: Int) async throws -> OptionsReply {
        try await call("/api/accounts/\(account)/prefs", method: "PUT", json: ["locked": options])
    }
}
