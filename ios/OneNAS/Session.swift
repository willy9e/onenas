import SwiftUI

/// Which OneNAS the app is using and whether it's signed in. One for the whole app.
@MainActor @Observable
final class Session {
    enum Phase: Equatable {
        case starting
        /// No address yet, or the person chose to change it.
        case connect
        /// A OneNAS answered at the address; waiting for the password.
        case signIn
        /// Signed in before, but the NAS isn't answering: offer what can be done about it.
        case unreachable
        case signedIn
    }

    private(set) var phase: Phase = .starting
    private(set) var client: OneNASClient?
    private(set) var config: ServerConfig? {
        didSet {
            Formats.shared.follow(config)
            // The searches kept on this iPhone are one account's: another that signs in here
            // (the session ran out, or was ended from the web) doesn't find them
            if let me = config?.me, let base = client?.base {
                RecentSearches.belong(to: "\(nasID(for: base)) \(me.owner ? "owner" : "account " + me.name)")
            }
        }
    }
    private(set) var auth: AuthState?
    /// Shown on the sign-in screen after the session ends on its own.
    var notice: String?
    /// The NAS didn't answer the last time it was asked. Until it does, a screen asks first whether
    /// it's there at all and gives that a few seconds: a request waits half a minute on a NAS that
    /// says nothing, and one screen after another doing that is an app that feels stuck.
    private(set) var away = false

    private let keychain = Keychain()
    private let defaults = UserDefaults.standard
    static let addressKey = "server"
    static let tokenKey = "session"
    static let idsKey = "nasIDs"

    /// Whether this account may add, rename, move and trash, as the web app's canManage: the owner and
    /// editors who aren't kept to a folder. Until the NAS has said who this is, assume so.
    var canEdit: Bool { config?.me.canEdit ?? true }

    var address: String { client?.base.absoluteString ?? defaults.string(forKey: Self.addressKey) ?? "" }
    var host: String { client?.base.host ?? "" }
    /// The address as a person types it: no "http://" in front.
    var shortAddress: String {
        let a = address
        return a.hasPrefix("http://") ? String(a.dropFirst(7)) : a
    }

    /// At launch: pick up where the app left off.
    func start() async {
        guard phase == .starting else { return }
        if ProcessInfo.processInfo.arguments.contains("-reset") {      // the UI tests start at the first screen
            phase = .connect
            return
        }
        guard let text = defaults.string(forKey: Self.addressKey), let url = URL(string: text) else {
            phase = .connect
            return
        }
        let c = OneNASClient(base: url, token: keychain.get(Self.tokenKey))
        client = c
        // The files kept on this iPhone are known before the NAS answers, so the screen for a NAS
        // that doesn't can offer them by name
        if c.token != nil { Offline.shared.use(shelf: nasID(for: url), oldName: url.host ?? "") }
        guard c.token != nil else {
            phase = .signIn
            auth = try? await c.authState()
            return
        }
        await check()
    }

    /// Asks the NAS whether the saved sign-in still stands. Gives up after a few seconds, so the
    /// app never sits waiting on a NAS that isn't there.
    func check() async {
        guard let c = client, c.token != nil else { return }
        phase = .starting
        let answer: Result<ServerConfig, Error>
        do { answer = .success(try await Self.within(8) { try await c.config() }) } catch { answer = .failure(error) }
        // Meanwhile the person may have signed out or changed the address.
        guard phase == .starting, client === c else { return }
        switch answer {
        case .success(let got):
            config = got
            away = false
            phase = .signedIn
            shareSignIn()
            await setUpSending()
        case .failure(APIError.notSignedIn):
            away = false
            ended("You were signed out. Sign in again.")
        case .failure:
            away = true
            phase = .unreachable
        }
    }

    /// A request got no answer from the NAS.
    func wentQuiet() { away = true }

    /// Whether a NAS that wasn't answering is there again, asked quietly and briefly. True at once
    /// when nothing has gone unanswered.
    func isBack() async -> Bool {
        guard away else { return true }
        guard let c = client, (try? await Self.within(4) { try await c.health() }) != nil, client === c else { return false }
        away = false
        return true
    }

    /// Into the app without the NAS: files kept on this iPhone still open, and screens can try again.
    func carryOn() {
        guard client?.token != nil else { return }
        away = true
        startsOffline = true
        phase = .signedIn
        shareSignIn()
    }

    /// The app was entered without the NAS: it opens on the files kept on this iPhone, not on a
    /// tab that can only say it couldn't load. Asked once, by the tabs as they appear.
    @ObservationIgnored private var startsOffline = false

    func takeOfflineStart() -> Bool {
        defer { startsOffline = false }
        return startsOffline
    }

    /// Runs `work`, but no longer than `seconds`.
    static func within<T: Sendable>(_ seconds: Double, _ work: @escaping @Sendable () async throws -> T) async throws -> T {
        try await withThrowingTaskGroup(of: T.self) { group in
            group.addTask { try await work() }
            group.addTask {
                try await Task.sleep(for: .seconds(seconds))
                throw APIError.unreachable("Your OneNAS didn't answer.")
            }
            defer { group.cancelAll() }
            return try await group.next()!
        }
    }

    /// Moves to another address. The same NAS somewhere else (home Wi-Fi, then Tailscale) keeps the
    /// sign-in; anything else asks for the password. Throws what to show when nothing answers there.
    func changeAddress(to text: String) async throws {
        guard let url = OneNASClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        if let token = client?.token {
            let c = OneNASClient(base: url, token: token)
            _ = try await Self.within(10) { try await c.health() }
            if let got = try? await c.config() {
                // The NAS took this iPhone's sign-in, so it's the same NAS: same ID, same saved files.
                if let was = client?.base { remember(nasID(for: was), for: url) }
                defaults.set(url.absoluteString, forKey: Self.addressKey)
                let store = SharedStore()
                if var sending = store.sending { sending.address = url; store.sending = sending }
                client = c
                config = got
                away = false
                phase = .signedIn
                shareSignIn()
                await setUpSending()
                return
            }
        }
        try await connect(to: text)
    }

    /// Looks for a OneNAS at what was typed. Throws what to show when there isn't one.
    func connect(to text: String) async throws {
        guard let url = OneNASClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        let c = OneNASClient(base: url)
        _ = try await Self.within(10) { try await c.health() }
        let state = try await c.authState()
        if state.needsPassword {
            throw APIError.unreachable("This OneNAS is new. Open it in a browser to create its password, then come back.")
        }
        defaults.set(url.absoluteString, forKey: Self.addressKey)
        keychain.set(nil, for: Self.tokenKey)
        unshareSignIn()
        client = c
        auth = state
        notice = nil
        away = false
        phase = .signIn
    }

    /// What the NAS wants at its door, asked afresh each time the sign-in screen shows: an account
    /// added since the app last asked means there's a name to type as well.
    func refreshAuth() async {
        guard let c = client, let state = try? await Self.within(8, { try await c.authState() }), client === c else { return }
        auth = state
    }

    func signIn(password: String, name: String?, code: String?) async throws {
        guard let client else { return }
        try await client.login(password: password, name: name, code: code)
        keychain.set(client.token, for: Self.tokenKey)
        shareSignIn()
        config = try? await client.config()
        notice = nil
        phase = .signedIn
        PhotoBackup.shared.run()
        await setUpSending()
    }

    /// Leaves the sign-in where the Files app's extension can read it, and puts the NAS in Files.
    /// The NAS gave this iPhone a new session (the owner's password changed): keep it, for the Files app too.
    func sessionRenewed() async {
        guard let client else { return }
        keychain.set(client.token, for: Self.tokenKey)
        shareSignIn()
    }

    private func shareSignIn() {
        guard let client, let token = client.token else { return }
        Offline.shared.use(shelf: nasID(for: client.base), oldName: host)
        SharedStore().account = .init(address: client.base, token: token)
        FilesApp.show(name: host)
    }

    /// The app's own ID for the NAS at an address. A NAS has no serial number it tells the app, so
    /// the app gives it one the first time, and carries it to each new address that NAS is found at.
    func nasID(for address: URL) -> String {
        let known = defaults.dictionary(forKey: Self.idsKey) as? [String: String] ?? [:]
        if let id = known[address.absoluteString] { return id }
        let id = UUID().uuidString
        remember(id, for: address)
        return id
    }

    private func remember(_ id: String, for address: URL) {
        var known = defaults.dictionary(forKey: Self.idsKey) as? [String: String] ?? [:]
        known[address.absoluteString] = id
        defaults.set(known, forKey: Self.idsKey)
    }

    private func unshareSignIn() {
        SharedStore().account = nil
        FilesApp.hide()
    }

    /// The share sheet's "OneNAS" sends with a key of its own, which can only add files to one folder.
    /// Made once per sign-in and removed at sign-out; on the NAS it's listed under Send from your phone.
    func setUpSending() async {
        guard let client, client.token != nil else { return }
        let store = SharedStore()
        if let have = store.sending, have.address == client.base { return }
        guard let made = try? await client.makeDeviceKey(name: UIDevice.current.name) else { return }
        store.sending = .init(address: client.base, key: made.key, keyID: made.id, folder: made.folder)
    }

    /// Signs out here at once, whether or not the NAS can be reached; the NAS is told in the
    /// background, so an unreachable one can't hold the app up.
    func signOut() async {
        let old = client
        let sending = SharedStore().sending
        SharedStore().sending = nil
        MusicPlayer.shared.stop()
        Pictures.shared.clear()
        RecentSearches.forget()         // whoever signs in next on this iPhone doesn't see what was looked for
        keychain.set(nil, for: Self.tokenKey)
        unshareSignIn()
        config = nil
        if let old { client = OneNASClient(base: old.base) }
        phase = .signIn
        guard let old, old.token != nil else { return }
        Task.detached {
            if let sending, sending.address == old.base { try? await old.removeDeviceKey(sending.keyID) }
            await old.logout()
        }
    }

    /// Back to the address screen.
    func changeServer() {
        SharedStore().sending = nil
        RecentSearches.forget()
        keychain.set(nil, for: Self.tokenKey)
        unshareSignIn()
        client?.token = nil
        config = nil
        phase = .connect
    }

    /// A screen got "not signed in" from the NAS: the session ran out or was ended from elsewhere.
    func ended(_ why: String = "Your session ended. Sign in again.") {
        guard phase != .signIn else { return }
        keychain.set(nil, for: Self.tokenKey)
        unshareSignIn()
        client?.token = nil
        config = nil
        notice = why
        phase = .signIn
    }

    /// Asks again for what the NAS knows about this account: its options, its role, what's turned on.
    func refreshConfig() async {
        guard phase == .signedIn, let client, let c = try? await client.config() else { return }
        // Meanwhile the person may have signed out, or gone to another NAS: that answer is nobody's now
        guard phase == .signedIn, self.client === client else { return }
        config = c
    }

    /// True for plain http to an address on the open internet, where the password could be read on the way.
    var warnsAboutHTTP: Bool {
        guard let url = client?.base, url.scheme == "http", let h = url.host?.lowercased() else { return false }
        return !Self.isPrivate(h)
    }

    static func isPrivate(_ h: String) -> Bool {
        if h == "localhost" || !h.contains(".") { return true }
        if [".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".ts.net"].contains(where: h.hasSuffix) { return true }
        let p = h.split(separator: ".").compactMap { Int($0) }
        if p.count == 4, h.split(separator: ".").count == 4 {
            return p[0] == 10 || p[0] == 127 || (p[0] == 192 && p[1] == 168) || (p[0] == 172 && (16...31).contains(p[1]))
                || (p[0] == 100 && (64...127).contains(p[1])) || (p[0] == 169 && p[1] == 254)      // 100.64/10 is Tailscale
        }
        if h.contains(":") { return h.hasPrefix("fe80") || h.hasPrefix("fd") || h.hasPrefix("fc") || h == "::1" }
        return false
    }
}
