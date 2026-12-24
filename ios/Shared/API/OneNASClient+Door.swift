import Foundation

// The NAS's door, besides signing in: the first password of a OneNAS that has none yet, and a new
// one for an owner who forgot theirs. Both end signed in, with a session the NAS opens by itself.

/// What OneNAS says when it's asked to email a code for a new password.
struct ResetAsked: Decodable, Equatable, Sendable {
    /// The recovery address, most of it left out. The NAS names it only when a code really went there.
    var sentTo: String?
    /// What it says otherwise, whether or not there is an address to send one to.
    var message: String?
    /// Two-step sign-in is on: a new password takes its code as well.
    var needsTwofa: Bool?
}

extension OneNASClient {
    /// Has a code emailed to the owner's recovery address. The NAS does so once a minute at most, and
    /// a few times a day.
    func askForResetCode() async throws -> ResetAsked {
        try Self.decode(try await knock("/api/reset/request").reply)
    }

    /// Sets a new password with the emailed code, which signs every other device out. The session comes
    /// back: signing in with the new password would take another two-step code, for each works once.
    /// `.needsCode` when the two-step code (`second`) is wanted, or wasn't right.
    func resetPassword(code: String, second: String = "", to password: String) async throws -> String {
        var body: [String: J] = ["code": .s(code), "password": .s(password), "confirm": .s(password)]
        if !second.isEmpty { body["second"] = .s(second) }
        return try Self.session(in: try await knock("/api/reset/finish", .o(body)))
    }

    /// The first password of a OneNAS that has none, and the session that comes with it.
    func createPassword(_ password: String) async throws -> String {
        try Self.session(in: try await knock("/api/setup/password", ["password": .s(password), "confirm": .s(password)]))
    }

    /// Asks something at the door. Nobody is signed in there, so a "no" is about what was typed, and
    /// not about a session that has ended, which is what `check` would take it for.
    private func knock(_ path: String, _ body: J = [:]) async throws -> (reply: Data, session: String?) {
        var req = request(path, method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        // An email goes out before the NAS answers, and a mail server may take its time over it
        let (data, http) = try await sendAndWait(req, atMost: 90)
        if http.statusCode == 401, let said = try? Self.decoder.decode(TurnedDown.self, from: data) {
            throw said.needsTwofa == true ? APIError.needsCode(said.detail) : .wrongPassword(said.detail)
        }
        try Self.check(http, data)
        return (data, Self.sessionToken(in: http))
    }

    private static func session(in answer: (reply: Data, session: String?)) throws -> String {
        guard let session = answer.session else { throw APIError.notOneNAS }
        return session
    }
}

private struct TurnedDown: Decodable {
    var detail: String
    var needsTwofa: Bool?
}
