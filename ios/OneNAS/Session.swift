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
        case signedIn
    }

    private(set) var phase: Phase = .starting
    private(set) var client: OneNASClient?
    private(set) var config: ServerConfig?
    private(set) var auth: AuthState?
    /// Shown on the sign-in screen after the session ends on its own.
    var notice: String?

    private let keychain = Keychain()
    private let defaults = UserDefaults.standard
    static let addressKey = "server"
    static let tokenKey = "session"

    var address: String { client?.base.absoluteString ?? defaults.string(forKey: Self.addressKey) ?? "" }
    var host: String { client?.base.host ?? "" }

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
        guard c.token != nil else {
            phase = .signIn
            auth = try? await c.authState()
            return
        }
        do {
            config = try await c.config()
            phase = .signedIn
            shareSignIn()
            await setUpSending()
        } catch APIError.notSignedIn {
            ended("You were signed out. Sign in again.")
        } catch {
            // The NAS can't be reached just now. Stay signed in: screens say so and can try again.
            phase = .signedIn
            shareSignIn()
        }
    }

    /// Looks for a OneNAS at what was typed. Throws what to show when there isn't one.
    func connect(to text: String) async throws {
        guard let url = OneNASClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        let c = OneNASClient(base: url)
        _ = try await c.health()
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
        phase = .signIn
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
        Offline.shared.use(host: host)
        SharedStore().account = .init(address: client.base, token: token)
        FilesApp.show(name: host)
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

    private func forgetSending(tellNAS: Bool) async {
        let store = SharedStore()
        if tellNAS, let have = store.sending, let client, have.address == client.base {
            try? await client.removeDeviceKey(have.keyID)
        }
        store.sending = nil
    }

    func signOut() async {
        await forgetSending(tellNAS: true)
        await client?.logout()
        MusicPlayer.shared.stop()
        Pictures.shared.clear()
        keychain.set(nil, for: Self.tokenKey)
        unshareSignIn()
        config = nil
        phase = .signIn
    }

    /// Back to the address screen.
    func changeServer() {
        SharedStore().sending = nil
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

    func refreshConfig() async {
        guard let client, let c = try? await client.config() else { return }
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
