import Foundation

// Two of the web app's Settings pages that are pages of this app as well: where the code for a forgotten
// password goes (app/onenas/reset.py), and a key for a phone that sends files in without this app
// (app/onenas/phone.py).

/// How password reset by email stands on the NAS. The owner's only. What the web app's page shows
/// besides, the email account that sends, is a page of its own here: Settings, Security, Password
/// reset by email.
struct ResetSetup: Sendable, Equatable {
    /// The address the codes go to, once it's confirmed. Empty while it's off.
    var email = ""
    /// An address a confirmation code went to that hasn't been typed in yet. The NAS names it for as long
    /// as that code works, a quarter of an hour.
    var pending: String?
    /// The NAS has an email account to send with.
    var canSend = false
    /// Two-step sign-in is on: a reset takes its code as well.
    var twofa = false

    var isOn: Bool { !email.isEmpty }
}

extension ResetSetup: Decodable {
    private enum CodingKeys: String, CodingKey { case email, pending, canSend, twofa }

    /// What the NAS leaves out counts as not there: an answer with nothing in it is a NAS that can't send yet.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        email = try c.decodeIfPresent(String.self, forKey: .email) ?? ""
        let waiting = try c.decodeIfPresent(String.self, forKey: .pending) ?? ""
        pending = waiting.isEmpty ? nil : waiting
        canSend = try c.decodeIfPresent(Bool.self, forKey: .canSend) ?? false
        twofa = try c.decodeIfPresent(Bool.self, forKey: .twofa) ?? false
    }
}

/// What adding a phone starts from: where its files go unless another folder is chosen, and how many
/// keys this account has made already.
struct PhoneSetup: Sendable, Equatable {
    /// The Inbox, or the account's own folder when it can send nowhere else.
    var folder = "Inbox"
    var phones = 0

    /// The most keys the NAS makes for one account.
    static let most = 20
    var isFull: Bool { phones >= Self.most }
}

extension PhoneSetup: Decodable {
    private enum CodingKeys: String, CodingKey { case folder, devices }
    /// A phone in the list. Only how many there are counts here.
    private struct Phone: Decodable {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let named = try c.decodeIfPresent(String.self, forKey: .folder) ?? ""
        folder = named.isEmpty ? "Inbox" : named
        phones = try c.decodeIfPresent([Phone].self, forKey: .devices)?.count ?? 0
    }
}

extension OneNASClient {
    // ---------------------------------------------------------------- password reset by email

    /// How password reset by email stands. Nil from a OneNAS that doesn't have it yet.
    func resetSetup() async throws -> ResetSetup? {
        do {
            let setup: ResetSetup = try await get("/api/reset/setup")
            return setup
        } catch APIError.notFound {
            return nil
        }
    }

    // Whatever takes the password asks first whether it's a OneNAS that's there (`knock`): on another
    // network the same address can be somebody else's device

    /// Emails a confirmation code to `address` and says where it went. Typed in (`confirmRecoveryEmail`),
    /// the code makes that the address reset codes go to. Asked again, the NAS sends another code, and the
    /// one before stops working. The email goes out before the NAS answers, and a mail server may take
    /// its time over it.
    func sendRecoveryCode(to address: String, password: String) async throws -> String {
        try await knock(again: true)
        struct Sent: Decodable { var sentTo: String }
        let sent: Sent = try await ask("/api/reset/email", ["email": .s(address), "password": .s(password)], within: 90)
        return sent.sentTo
    }

    /// Hands in the code from that email, and says which address reset codes go to from now on. A code
    /// works for a quarter of an hour, and five wrong ones are the end of it.
    func confirmRecoveryEmail(code: String) async throws -> String {
        struct Confirmed: Decodable { var email: String }
        let now: Confirmed = try await ask("/api/reset/email/confirm", ["code": .s(code)])
        return now.email
    }

    /// Turns password reset by email off: the NAS forgets the address.
    func removeRecoveryEmail(password: String) async throws {
        try await knock(again: true)
        try await act("/api/reset/email/remove", ["password": .s(password)])
    }

    // ---------------------------------------------------------------- a phone without the app

    /// What adding a phone starts from. Nil from a OneNAS that doesn't take files from a phone yet.
    func phoneSetup() async throws -> PhoneSetup? {
        do {
            let setup: PhoneSetup = try await get("/api/phone")
            return setup
        } catch APIError.notFound {
            return nil
        }
    }

    /// Makes a key for a phone that sends files into `folder` from its share menu. The key is in the
    /// answer and nowhere else: the NAS keeps what it needs to know it by, and not the key.
    func addPhone(named name: String, into folder: String) async throws -> DeviceKey {
        do {
            return try await makeDeviceKey(name: name, folder: folder)
        } catch APIError.notFound(let said) {
            // "not found" is what it says of a folder this account isn't shown. A OneNAS without the page
            // says "Not Found", as it does of any address it doesn't have.
            throw APIError.notFound(said == "Not Found" ? Self.noPhonesYet : "Your account can't use that folder.")
        }
    }

    /// What a OneNAS from before phones could send says in the page's place.
    static let noPhonesYet = "This OneNAS can't take files from a phone's share menu yet. It comes with an update."
}
