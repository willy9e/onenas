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
            Prefs.shared.follow(config)
            Pictures.shared.follow(hiding: config?.sensitiveMode == .hide)
            Offline.shared.belong(to: config?.me, by: client?.token)
            MusicPlayer.shared.picksUp = config?.option("music.resume")?.flag ?? true
            MusicPlayer.shared.sensitives = config?.sensitiveMode ?? .blur
            // The searches kept on this iPhone are one account's, and so is what Coming up shows:
            // another that signs in here (the session ran out, or was ended from the web) doesn't
            // find them. Nor do its photos go where the other's backup went.
            if let account {
                RecentSearches.belong(to: account)
                PhotoBackup.shared.belong(to: account, by: client?.token)
            }
            // The NAS leaves hidden pictures out of all it lists, so a list on the screen that was
            // asked for before is missing some now, or shows some it shouldn't
            if let before = oldValue, let config, (before.sensitiveMode == .hide) != (config.sensitiveMode == .hide) { lookAfresh() }
        }
    }
    private(set) var auth: AuthState?
    /// Shown on the sign-in screen after the session ends on its own.
    var notice: String?
    /// The NAS didn't answer the last time it was asked. Until it does, a screen asks first whether
    /// it's there at all and gives that a few seconds: a request waits half a minute on a NAS that
    /// says nothing, and one screen after another doing that is an app that feels stuck.
    private(set) var away = false {
        didSet {
            guard oldValue, !away else { return }
            returns += 1
            if isBehind { lookAfresh() }
            PhotoBackup.shared.run()
            sendOptions()
        }
    }
    /// How often the NAS has come back: pictures that couldn't be had meanwhile are asked for again.
    private(set) var returns = 0
    /// A screen asked again for what it shows and got no answer, so it still shows what was.
    private(set) var isBehind = false
    /// Goes up when what's on the screen is to be asked for again.
    private(set) var freshness = 0
    /// How many screens say themselves, right now, that the NAS isn't answering.
    var saying = 0
    /// Somebody has just signed in, and the NAS couldn't be asked yet who that is: the options kept here may
    /// be another's.
    @ObservationIgnored private var isUnknown = false
    /// This account's options as last heard, with what was changed here since: see `OptionsKeeper`.
    private(set) var optionsKept: OptionsKept? {
        didSet { if optionsKept != oldValue { keep(options: optionsKept) } }
    }
    /// Why the NAS wouldn't take an option that was chosen.
    var optionTrouble: String?
    @ObservationIgnored private var sendingOptions: Task<Void, Never>?
    /// Every asking for `config` has a number, so an answer that comes late doesn't replace a newer one.
    @ObservationIgnored private var asked = 0
    @ObservationIgnored private var answered = 0

    private let keychain = Keychain()
    @ObservationIgnored private let defaults: UserDefaults
    static let addressKey = "server"
    static let tokenKey = "session"
    static let idsKey = "nasIDs"

    /// Whether this account may add, rename, move and trash, as the web app's canManage: the owner and
    /// editors who aren't kept to a folder. Until the NAS has said who this is, assume so.
    var canEdit: Bool { config?.me.canEdit ?? true }

    /// Who is signed in and on which NAS, once the NAS has said. What this iPhone keeps for one
    /// account (its searches, the share sheet's key) is marked with it.
    private var account: String? { config.flatMap { account(of: $0.me) } }

    private func account(of me: Me) -> String? {
        guard let base = client?.base else { return nil }
        return "\(nasID(for: base)) \(me.owner ? "owner" : "account " + me.name)"
    }

    var address: String { client?.base.absoluteString ?? defaults.string(forKey: Self.addressKey) ?? "" }
    var host: String { client?.base.host ?? "" }
    /// The address as a person types it: no "http://" in front.
    var shortAddress: String {
        let a = address
        return a.hasPrefix("http://") ? String(a.dropFirst(7)) : a
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        optionsKept = OptionsKept.load(from: defaults)
    }

    /// Signed in to a NAS already: for the tests, whose NAS says what it's told to.
    convenience init(signedInTo client: OneNASClient, defaults: UserDefaults = .standard) {
        self.init(defaults: defaults)
        self.client = client
        phase = .signedIn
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
            phase = .signIn         // that screen asks the NAS what it wants at its door
            return
        }
        await check()
    }

    /// Asks the NAS whether the saved sign-in still stands. Gives up after a few seconds, so the
    /// app never sits waiting on a NAS that isn't there.
    func check() async {
        guard let c = client, c.token != nil, phase == .starting || phase == .unreachable else { return }
        phase = .starting
        let answer: Result<ServerConfig, Error>
        do {
            answer = .success(try await Self.within(8) {
                // First whether it's a OneNAS that answers, which is asked without the sign-in: on
                // another network the same address can be somebody else's
                _ = try await c.health()
                return try await c.config()
            })
        } catch { answer = .failure(error) }
        // Meanwhile the person may have signed out or changed the address.
        guard client === c else { return }
        switch answer {
        case .success(let got):
            // Whoever didn't wait and opened the app anyway is in it already. Who that is, and what
            // they may do there, is what this says.
            take(got)
            away = false
            phase = .signedIn
            sendOptions()
            shareSignIn()
            await setUpSending()
        case .failure(APIError.notSignedIn):
            away = false
            ended("You were signed out. Sign in again.")
        case .failure:
            guard phase == .starting else { return }
            away = true
            phase = .unreachable
        }
    }

    /// A request got no answer from the NAS.
    func wentQuiet() { away = true }

    /// A screen couldn't get anew what it shows.
    func fellBehind() { isBehind = true }

    /// What's on the screen is asked for again: the NAS is back after it was missed, or the app was
    /// put away for a good while.
    func lookAfresh() {
        isBehind = false
        freshness += 1
    }

    /// Whether the NAS can be asked for something. True at once, unless it wasn't answering, or the
    /// app was opened without it and doesn't know yet who is using it: which pages there are and what
    /// may be changed go by that. Then it's looked for first, quietly and briefly.
    func isBack() async -> Bool {
        guard away || (phase == .signedIn && config == nil) else { return true }
        return await look(again: false)
    }

    /// Looks for the NAS for a few seconds, and asks it who is signed in, when that isn't known or
    /// is wanted `again`. The screens hear that it's back (`away`) only once both are in.
    private func look(again: Bool) async -> Bool {
        guard let c = client else { return false }
        // Asked without the sign-in: on another network the same address can be somebody else's
        var there = (try? await Self.within(4) { try await c.health() }) != nil
        if there, phase == .signedIn, client === c, again || config == nil { there = await askConfig(c) }
        // Called off half way, or the person went to another NAS: that says nothing about this one
        guard client === c, !Task.isCancelled else { return false }
        away = !there
        return there
    }

    /// Asks for `config`. False when nothing came back; a NAS that answers with a problem is there.
    private func askConfig(_ c: OneNASClient) async -> Bool {
        asked += 1
        let mine = asked
        do {
            let got = try await Self.within(8) { try await c.config() }
            // Meanwhile the person may have signed out, or gone to another NAS: that answer is nobody's now
            guard phase == .signedIn, client === c, mine > answered else { return true }
            answered = mine
            take(got)
            sendOptions()
            Task { await setUpSending() }
            return true
        } catch APIError.unreachable {
            return false
        } catch {
            return true
        }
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

    /// The address is on the open internet without https: a sign-in sent there could be read on the way.
    struct InTheClear: Error {}

    /// Moves to another address. The same NAS somewhere else (home Wi-Fi, then Tailscale) keeps the
    /// sign-in; another OneNAS asks for its password. Throws what to show when there's no telling
    /// which it is, and then nothing has changed.
    ///
    /// The sign-in is only shown to something that has answered as a OneNAS does. Where it could be
    /// read on the way this throws `InTheClear` instead, unless the person has said to go on.
    func changeAddress(to text: String, inTheClear: Bool = false) async throws {
        guard let url = OneNASClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        guard let old = client, let token = old.token else { return try await connect(to: text) }
        let c = OneNASClient(base: url, token: token)
        _ = try await Self.within(10) { try await c.health() }
        if Self.isExposed(url), !inTheClear { throw InTheClear() }
        let got: ServerConfig
        do {
            got = try await Self.within(10) { try await c.config() }
        } catch APIError.notSignedIn {
            // A OneNAS that doesn't know this sign-in. Any other answer isn't one to go by: this NAS
            // may only be starting, and its sign-in is not to be thrown away for that.
            return try await connect(to: text)
        }
        // Signed out while it was being asked
        guard client === old else { return }
        // The NAS took this iPhone's sign-in, so it's the same NAS: same ID, same saved files.
        remember(nasID(for: old.base), for: url)
        defaults.set(url.absoluteString, forKey: Self.addressKey)
        let store = SharedStore()
        if var sending = store.sending, sending.address == old.base { sending.address = url; store.sending = sending }
        client = c
        MusicPlayer.shared.use(c)
        take(got)
        PhotoBackup.shared.moved()
        away = false
        phase = .signedIn
        shareSignIn()
        Task { await setUpSending() }       // nothing the address sheet has to stay open for
    }

    /// Looks for a OneNAS at what was typed. Throws what to show when there isn't one.
    func connect(to text: String) async throws {
        guard let url = OneNASClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        let c = OneNASClient(base: url)
        _ = try await Self.within(10) { try await c.health() }
        let state = try await c.authState()
        defaults.set(url.absoluteString, forKey: Self.addressKey)
        leave()
        client = c
        auth = state
        notice = nil
        away = false
        phase = .signIn
    }

    /// What the NAS wants at its door, asked afresh each time the sign-in screen shows: an account
    /// added since the app last asked means there's a name to type as well. False when it couldn't
    /// be had.
    @discardableResult
    func refreshAuth() async -> Bool {
        guard let c = client, let state = try? await Self.within(8, { try await c.authState() }), client === c else { return false }
        auth = state
        return true
    }

    func signIn(password: String, name: String?, code: String?) async throws {
        guard let client else { return }
        // A password is for a OneNAS, and not for whatever else may be at the address on this network
        _ = try await Self.within(8) { try await client.health() }
        try await client.login(password: password, name: name, code: code)
        // Without this the app opens all the same, and asks again before its first page
        let got = try? await Self.within(8) { try await client.config() }
        // While the NAS took its time the person may have gone to type another address: the session
        // it made is for nobody then
        guard self.client === client, phase == .signIn else {
            Task.detached { await client.logout() }
            return
        }
        keychain.set(client.token, for: Self.tokenKey)
        shareSignIn()
        if let got { take(got) } else { config = nil }
        isUnknown = got == nil
        away = false
        notice = nil
        phase = .signedIn
        sendOptions()
        await setUpSending()
    }

    /// The NAS gave this iPhone a new session (the owner's password changed): keep it, for the Files app too.
    func sessionRenewed() async {
        guard let client else { return }
        keychain.set(client.token, for: Self.tokenKey)
        shareSignIn()
    }

    /// Leaves the sign-in where the Files app's extension can read it, puts the NAS in Files, and goes
    /// on sending what had to wait.
    private func shareSignIn() {
        guard let client, let token = client.token else { return }
        Offline.shared.use(shelf: nasID(for: client.base), oldName: host)
        // Not before it's known who that is: what somebody else had left to be sent, there or here,
        // doesn't go with this sign-in. Opened without the NAS, it's still who it was.
        guard let who = account ?? PhotoBackup.shared.who else {
            return withObservationTracking { _ = config } onChange: { [weak self] in Task { @MainActor in self?.shareSignIn() } }
        }
        let mayEdit = config?.me.canEdit ?? SharedStore().account?.canEdit ?? true
        FilesApp.show(name: host, for: who, with: .init(address: client.base, token: token, canEdit: mayEdit))
        Uploads.shared.belong(to: who, by: token, with: self)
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

    /// One key at a time: two askings at once would leave one behind on the NAS that nobody has.
    @ObservationIgnored private var makingKey = false

    /// The share sheet's "OneNAS" sends with a key of its own, which can only add files to one folder.
    /// Made once for each account that signs in here and removed at sign-out; on the NAS it's listed
    /// under Send from your phone.
    func setUpSending() async {
        guard !makingKey, phase == .signedIn, let client, let account else { return }
        let store = SharedStore()
        let had = store.sending
        if let had, had.address == client.base, had.whose == account { return }
        makingKey = true
        defer { makingKey = false }
        // What's shared with the key of whoever was signed in before would be filed as theirs
        store.sending = nil
        // The NAS lets an account turn off its own keys, and the owner any. A key made on another
        // NAS is left alone: here its number would be some other phone's.
        if let had, had.address == client.base { try? await client.removeDeviceKey(had.keyID) }
        guard let made = try? await client.makeDeviceKey(name: UIDevice.current.name) else { return }
        // Signed out, or gone to another NAS, while it was being made
        guard self.client === client, self.account == account else {
            try? await client.removeDeviceKey(made.id)
            return
        }
        store.sending = .init(address: client.base, key: made.key, keyID: made.id, folder: made.folder, whose: account)
    }

    /// Signs out here at once, whether or not the NAS can be reached.
    func signOut() async {
        leave()
        phase = .signIn
    }

    /// Back to the address screen.
    func changeServer() {
        leave()
        phase = .connect
    }

    /// The NAS turned down the sign-in `asked` was made with. Nothing comes of it when that isn't the
    /// one the app has now: an answer can arrive long after somebody has signed in again.
    func ended(for asked: OneNASClient) { if client === asked { ended() } }

    /// A screen got "not signed in" from the NAS: the session ran out or was ended from elsewhere.
    /// The share sheet's key isn't the session's and still sends, until somebody else signs in.
    func ended(_ why: String = "Your session ended. Sign in again.") {
        guard phase != .signIn, phase != .connect else { return }
        letGo()
        notice = why
        phase = .signIn
    }

    /// Leaves this NAS for good. It's told in the background, so one that doesn't answer can't hold
    /// the app up.
    private func leave() {
        let old = client
        let store = SharedStore()
        let sending = store.sending
        store.sending = nil
        RecentSearches.forget()         // whoever signs in next on this iPhone doesn't see what was looked for
        Asking.Made.forget()            // nor what was changed by asking
        optionsKept = nil               // nor how they had the app
        letGo()
        guard let old, old.token != nil else { return }
        FilesApp.hide()
        Uploads.shared.forget()
        Task.detached {
            // Only the NAS is told: on another network something else may be at its address
            guard (try? await old.health()) != nil else { return }
            if let sending, sending.address == old.base { try? await old.removeDeviceKey(sending.keyID) }
            await old.logout()
        }
    }

    /// Lets go of a session and of what was fetched with it: the next to sign in on this iPhone may
    /// be somebody else. The files kept on this iPhone stay, each for the account that kept it
    /// (`Offline.belong`).
    private func letGo() {
        keychain.set(nil, for: Self.tokenKey)
        FilesApp.lock()
        MusicPlayer.shared.stop()
        Uploads.shared.stop()
        PhotoBackup.shared.belong(to: nil, by: nil)
        Pictures.shared.clear()
        Tidy.Shrunk.shared.clear()
        Tidy.Underway.shared.forget()
        FilesExtra.forgetLockedCopies()
        Asking.Talk.shared.startOver()
        Upkeep.Checkup.shared.stop()
        Task { await Opened.shared.clear() }
        config = nil
        // Another client, not the same one without its token: that's how an answer that's still on
        // its way to the old one is known for what it is
        client = client.map { OneNASClient(base: $0.base) }
    }

    /// Asks again for what the NAS knows about this account: its options, its role, what's turned on.
    func refreshConfig() async {
        guard phase == .signedIn else { return }
        _ = await look(again: true)
    }

    /// Whether an add-on is on this NAS. Yes as well for what comes with none, and until the NAS has said.
    func has(addon id: String?) -> Bool { id.flatMap { config?.has(addon: $0) } ?? true }

    /// True for plain http to an address on the open internet, where the password could be read on the way.
    var warnsAboutHTTP: Bool { client.map { Self.isExposed($0.base) } ?? false }

    /// Plain http, to an address that isn't at home or on a network of one's own.
    nonisolated static func isExposed(_ url: URL) -> Bool {
        guard url.scheme?.lowercased() == "http", let h = url.host?.lowercased() else { return false }
        return !isPrivate(h.trimmingCharacters(in: CharacterSet(charactersIn: "[]")))
    }

    nonisolated static func isPrivate(_ h: String) -> Bool {
        // An IPv6 address first: it has no dots either, and isn't a name on the home network for that
        if h.contains(":") { return h.hasPrefix("fe80") || h.hasPrefix("fd") || h.hasPrefix("fc") || h == "::1" }
        if h == "localhost" || !h.contains(".") { return true }
        if [".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".ts.net"].contains(where: h.hasSuffix) { return true }
        let p = h.split(separator: ".").compactMap { Int($0) }
        if p.count == 4, h.split(separator: ".").count == 4 {
            return p[0] == 10 || p[0] == 127 || (p[0] == 192 && p[1] == 168) || (p[0] == 172 && (16...31).contains(p[1]))
                || (p[0] == 100 && (64...127).contains(p[1])) || (p[0] == 169 && p[1] == 254)      // 100.64/10 is Tailscale
        }
        return false
    }
}

// ---------------------------------------------------------------- this account's options

/// This account's own options. A change holds at once and goes to the NAS behind it; one that couldn't
/// go, because the NAS wasn't there, goes when it's back. What the NAS won't have is put back as it was.
extension Session: OptionsKeeper {
    /// The options as last heard, to go by until the NAS has said more.
    private var lastHeard: OptionsKept? { config == nil && !isUnknown ? optionsKept : nil }

    func kept(_ key: String) -> PrefValue {
        (config?.ui ?? lastHeard?.held)?[key] ?? Options.usual[key] ?? .nothing
    }

    /// The owner took this page out of the account's menu for good.
    func isLockedOff(_ name: String) -> Bool { (config?.isLockedOff(name) ?? lastHeard?.isLockedOff(name)) == true }

    func isFixed(_ key: String) -> Bool {
        switch (config?.uiLocked ?? lastHeard?.fixed)?[key] {
        case .text(let words): !words.isEmpty
        case .list(let list): !list.isEmpty
        default: false
        }
    }

    /// Something was chosen here that the NAS hasn't got yet.
    var hasUnsentOptions: Bool { optionsKept?.unsent.isEmpty == false }

    func choose(_ changes: [String: PrefValue]) {
        let news = changes.filter { kept($0.key) != $0.value }
        guard !news.isEmpty else { return }
        var now = optionsKept ?? OptionsKept(who: account ?? "")
        now.unsent.merge(news) { $1 }
        optionsKept = now
        hold(news)
        sendOptions()
    }

    /// What the NAS said about this account, with what was changed here and isn't there yet.
    private func take(_ got: ServerConfig) {
        // The NAS may have been new when the app came to it. Somebody is in now, so it has a password: when this
        // session ends, the door asks for that and not for a first one again
        if auth?.needsPassword == true { auth?.needsPassword = false }
        guard let who = account(of: got.me) else { return config = got }
        var now = optionsKept.flatMap { $0.who == who ? $0 : nil } ?? OptionsKept(who: who)
        var next = got
        if let ui = got.ui {
            now.said = ui
            now.fixed = got.uiLocked
            // Chosen here while the NAS was away, and the owner has fixed it since: it's not to hold even for
            // the moment until the NAS turns it down
            if got.sensitiveIsLocked { now.unsent["photos.sensitive"] = nil }
            next.ui = now.held
        }
        optionsKept = now
        config = next
        isUnknown = false
    }

    /// Shows options as they hold from now on, on every page.
    private func hold(_ options: [String: PrefValue]) {
        // A copy: the property can't be read while a part of it is being set
        guard var next = config else { return }
        next.ui = (next.ui ?? [:]).merging(options) { $1 }
        config = next
    }

    /// The NAS changed some, and says how all of them hold now.
    private func adopt(_ reply: OptionsReply) {
        // An answer that set out before the change would bring back what was
        asked += 1
        answered = asked
        optionsKept?.said = reply.prefs
        if let locked = reply.locked { optionsKept?.fixed = locked }
        guard var next = config else { return }
        next.ui = optionsKept?.held ?? reply.prefs
        next.uiLocked = reply.locked ?? next.uiLocked
        config = next
    }

    private func sendOptions() {
        guard sendingOptions == nil, hasUnsentOptions, phase == .signedIn, let c = client else { return }
        // What somebody else had left to be sent when their session ended isn't for this account. Until the
        // NAS has said whose this one is there's no telling, so it waits: `take` drops it or lets it go on
        guard let kept = optionsKept, kept.who.isEmpty || kept.who == account else { return }
        c.sendsOptions.value = true
        sendingOptions = Task {
            // A moment, as on the web: a few taps in a row go together
            try? await Task.sleep(for: .milliseconds(200))
            await deliverOptions(to: c)
            sendingOptions = nil
            c.sendsOptions.value = false
        }
    }

    private func deliverOptions(to c: OneNASClient) async {
        let hold = Hold()
        defer { hold.end() }
        /// The NAS takes all of them or none, so after a refusal they go one by one.
        var singly = false
        while client === c, let unsent = optionsKept?.unsent, let first = unsent.first {
            let going = singly ? [first.key: first.value] : unsent
            do {
                let reply = try await c.change(options: going)
                guard client === c else { return }
                // One that was changed again meanwhile is still to go
                optionsKept?.unsent = unsentOptions(without: going)
                adopt(reply)
            } catch APIError.notSignedIn {
                return ended(for: c)
            } catch APIError.unreachable {
                if client === c { wentQuiet() }
                return
            } catch is CancellationError {
                return
            } catch {
                guard client === c else { return }
                if going.count > 1 {
                    singly = true
                    continue
                }
                optionsKept?.unsent = unsentOptions(without: going)
                // "ui.currency: a 3-letter currency code, like USD": by the name it has on the page
                optionTrouble = error.localizedDescription.replacingOccurrences(of: "\(first.key): ", with: "“\(Options.label(first.key))” has to be ")
                // It may have been taken all the same, if it was the answer that got lost: the NAS knows
                if let truth = try? await c.options(), client === c {
                    adopt(truth)
                } else if var next = config, let held = optionsKept?.held {
                    next.ui = held          // as the NAS last had them, without the one it won't have
                    config = next
                }
            }
        }
    }

    private func unsentOptions(without gone: [String: PrefValue]) -> [String: PrefValue] {
        (optionsKept?.unsent ?? [:]).filter { gone[$0.key] != $0.value }
    }

    private func keep(options: OptionsKept?) {
        if let options { options.save(to: defaults) } else { defaults.removeObject(forKey: OptionsKept.key) }
    }
}
