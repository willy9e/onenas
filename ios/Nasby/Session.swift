import SwiftUI

/// Which Nasby the app is using and whether it's signed in. One for the whole app.
@MainActor @Observable
final class Session {
    enum Phase: Equatable {
        case starting
        /// No address yet, or the person chose to change it.
        case connect
        /// A Nasby answered at the address; waiting for the password.
        case signIn
        /// Signed in before, but the NAS isn't answering: offer what can be done about it.
        case unreachable
        case signedIn
    }

    private(set) var phase: Phase = .starting {
        // Somebody comes in. Whoever is in already may have begun something
        didSet { if phase == .signedIn, oldValue != .signedIn { askProfile() } }
    }
    private(set) var client: NasbyClient?
    private(set) var config: ServerConfig? {
        didSet {
            Formats.shared.follow(config)
            Prefs.shared.follow(config)
            Pictures.shared.follow(hiding: config?.sensitiveMode == .hide)
            Offline.shared.belong(to: config?.me, by: client?.token)
            MusicPlayer.shared.picksUp = config?.option("music.resume")?.flag ?? true
            MusicPlayer.shared.sensitives = config?.sensitiveMode ?? .blur
            keepPictures(before: oldValue)
            // The searches kept on this iPhone are one account's, and so is what Coming up shows:
            // another that signs in here (the session ran out, or was ended from the web) doesn't
            // find them. Nor do its photos go where the other's backup went.
            if let account {
                // The same sign-in under another name: whoever runs Nasby has renamed the account. What's kept by the name alone goes along
                if let was = PhotoBackup.Choices().former(account, by: client?.token) {
                    PdfTools.handOnSignature(from: was, to: account)
                    RecentSearches.handOn(from: was, to: account)
                    Asking.Made.handOn(from: was, to: account)
                    if store.sending?.whose == was { store.sending?.whose = account }       // the NAS has it down for the account, whatever that's called
                }
                RecentSearches.belong(to: account)
                PhotoBackup.shared.belong(to: account, by: client?.token, as: config?.me)
            }
            // The NAS leaves hidden pictures out of all it lists, so a list on the screen that was
            // asked for before is missing some now, or shows some it shouldn't
            if let before = oldValue, let config, (before.sensitiveMode == .hide) != (config.sensitiveMode == .hide) { lookAfresh() }
            // Answered: here, or in a browser meanwhile, and then what's typed here isn't to take the place of that
            if isAskingProfile, config?.me.needsProfile != true { isAskingProfile = false }
            // What somebody signs in with can be changed while they're in, on the web as well: the next time it's the new one
            if atDoor != nil, let login = config?.me.login { atDoor = login.isEmpty ? nil : login }
        }
    }
    private(set) var auth: AuthState?
    /// The NAS answered, and runs a Nasby that's older than the app works with.
    private(set) var isTooOld = false

    /// The pictures kept between starts are one account's on one NAS. When that account may see other things than
    /// before, none of them stays.
    private func keepPictures(before: ServerConfig?) {
        let kept = Pictures.shared.kept
        if let before, let me = config?.me, before.me.key == me.key, before.me.powers != me.powers || before.me.folders != me.folders { kept.removeAll() }
        kept.belong(to: account)
    }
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
    /// The one that last brought who this is by itself.
    @ObservationIgnored private var heardMe = 0

    private let keychain: Keychain
    private let defaults: UserDefaults
    /// What the extensions go by, and the place in the Files app.
    private let store: SharedStore
    private let files: FilesApp
    private let scans: Scans
    let pushes: Pushes
    /// How the NAS at an address is reached, with a sign-in or without.
    let reach: @Sendable (URL, String?) -> NasbyClient
    static let addressKey = "server"
    /// The address somebody was signed in at last. One that was only typed is where nothing is kept.
    static let lastKey = "signedInAt"
    static let tokenKey = "session"
    static let idsKey = "nasIDs"
    static let othersKey = "otherNASes"
    private static let doorsKey = "door.names", putOffKey = "profile.later"

    // `Me`'s questions (Rights.swift), of whoever is signed in. Until the NAS has said who that is, yes.
    func may(_ right: Right, at paths: [String] = []) -> Bool { config?.me.may(right, at: paths) ?? true }
    func mayEverywhere(_ right: Right) -> Bool { config?.me.mayEverywhere(right) ?? true }
    var runsIt: Bool { config?.me.runsIt ?? true }
    /// The owner alone: for what an Admin can't do either.
    var isOwners: Bool { config?.me.owner ?? true }
    var whoRuns: String { Me.whoRuns(for: config?.me) }
    func mayTakeFolder(_ path: String, _ right: Right) -> Bool { config?.me.mayTakeFolder(path, right) ?? true }
    func mayLink(to path: String) -> Bool { config?.me.mayLink(to: path) ?? true }
    func mayGetFiles(in folder: String) -> Bool { config?.me.mayGetFiles(in: folder) ?? true }
    func mayGive(_ paths: [String]) -> Bool { config?.me.mayGive(paths) ?? true }
    func mayGiveAlbum(of paths: [String]?) -> Bool { config?.me.mayGiveAlbum(of: paths) ?? true }
    func mayChangeByAsking(in folder: String) -> Bool { config?.me.mayChangeByAsking(in: folder) ?? true }
    func placeToAdd(_ usual: String) -> String? { config.map { $0.me.placeToAdd(usual) } ?? usual }
    /// Where what this account adds goes when that isn't the inbox: its private folder. Nil for the inbox, and for nowhere.
    var ownPlaceToAdd: String? { config.flatMap { now in now.me.placeToAdd(now.inbox).flatMap { $0.onDisk == now.inbox.onDisk ? nil : $0 } } }

    /// Who is signed in and on which NAS, once the NAS has said. What this iPhone keeps for one
    /// account (its searches, the share sheet's key) is marked with it.
    private var account: String? { config.flatMap { account(of: $0.me) } }

    private func account(of me: Me) -> String? { client.map { "\(nasID(for: $0.base)) \(me.key)" } }

    /// By the name that was signed in with, and without one it's the owner's.
    private func account(_ name: String?) -> String? { account(of: Me(name: name ?? "", role: "", owner: name == nil)) }

    var address: String { client?.base.absoluteString ?? defaults.string(forKey: Self.addressKey) ?? "" }
    var host: String { client?.base.host ?? "" }
    /// The address as a person types it: no "http://" in front.
    var shortAddress: String { Self.short(address) }
    private static func short(_ address: String) -> String { address.hasPrefix("http://") ? String(address.dropFirst(7)) : address }

    /// All of it is given only by the tests, who leave alone what the app they run in has.
    init(defaults: UserDefaults = .standard, keychain: Keychain = Keychain(), store: SharedStore = SharedStore(), files: FilesApp = .shared,
         scans: Scans = Scans(), pushes: Pushes = .shared, reach: @escaping @Sendable (URL, String?) -> NasbyClient = { NasbyClient(base: $0, token: $1) }) {
        (self.defaults, self.keychain, self.store, self.files, self.scans, self.pushes, self.reach) = (defaults, keychain, store, files, scans, pushes, reach)
        isPutOff = defaults.bool(forKey: Self.putOffKey)
        optionsKept = OptionsKept.load(from: defaults)
    }

    /// Signed in to a NAS already: for the tests, whose NAS says what it's told to.
    convenience init(signedInTo client: NasbyClient, defaults: UserDefaults = .standard, pushes: Pushes = .shared) {
        self.init(defaults: defaults, pushes: pushes)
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
            Pictures.shared.kept.removeAll()
            phase = .connect
            return
        }
        let c = reach(url, keychain.get(Self.tokenKey))
        client = c
        // The files kept on this iPhone are known before the NAS answers, so the screen for a NAS
        // that doesn't can offer them by name
        if c.token != nil { Offline.shared.use(shelf: nasID(for: url), oldName: url.host ?? "") }
        guard c.token != nil else {
            // Nobody is signed in: nothing is left of anybody's pictures
            Pictures.shared.kept.removeAll()
            // That screen warns of an address without https. One that the NAS sends on to https gets no such warning,
            // so it's asked first, for a moment
            if Self.isExposed(url) { try? await find(c, within: 4) }
            if phase == .starting { phase = .signIn }       // that screen asks the NAS what it wants at its door
            return
        }
        await check()
    }

    /// Throws unless it's a Nasby the app works with that answers at the app's address. It's asked without the sign-in: on another
    /// network the same address can be somebody else's. When it sends on to https, the app goes on there from now
    /// on. `c`, the app's client, stays that, for a page may be about to ask it something.
    func find(_ c: NasbyClient, within seconds: Double) async throws {
        let old = c.base, new: URL
        do { new = try await Self.within(seconds) { try await c.usableAddress() } } catch {
            if client === c { isTooOld = error as? APIError == .tooOld }
            throw error
        }
        if client === c { isTooOld = false }
        // Two pages can look at the same time: the first has moved it for both
        guard new != old, c.base == old, client === c else { return }
        carry(from: old, to: new)
        withMutation(keyPath: \.client) { c.goOn(at: new) }
        if phase == .signedIn { shareSignIn() }
    }

    /// The NAS is at another address from now on, and what the app keeps by the address goes along.
    private func carry(from old: URL, to new: URL) {
        remember(nasID(for: old), for: new)
        defaults.set(new.absoluteString, forKey: Self.addressKey)
        if var sending = store.sending, sending.address == old { sending.address = new; store.sending = sending }
        PhotoBackup.shared.moved()
    }

    /// Asks the NAS whether the saved sign-in still stands. Gives up after a few seconds, so the
    /// app never sits waiting on a NAS that isn't there.
    func check(within seconds: Double = 8) async {
        guard let c = client, c.token != nil, phase == .starting || phase == .unreachable else { return }
        phase = .starting
        let answer: Result<ServerConfig, Error>
        do {
            answer = .success(try await Self.within(seconds) { [self] in
                try await find(c, within: seconds)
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
        var there = (try? await find(c, within: 4)) != nil
        if there, phase == .signedIn, client === c, again || config == nil { there = await askConfig(c) }
        // Called off half way, or the person went to another NAS: that says nothing about this one
        guard client === c, !Task.isCancelled else { return false }
        away = !there
        return there
    }

    /// Asks for `config`. False when nothing came back; a NAS that answers with a problem is there.
    private func askConfig(_ c: NasbyClient) async -> Bool {
        asked += 1
        let mine = asked
        do {
            var got = try await Self.within(8) { try await c.config() }
            // Meanwhile the person may have signed out, or gone to another NAS: that answer is nobody's now
            guard phase == .signedIn, client === c, mine > answered else { return true }
            answered = mine
            if heardMe > mine, let me = config?.me { got.me = me }
            take(got)
            sendOptions()
            followPowers(of: got.me, on: c)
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
                throw APIError.unreachable("Your Nasby didn't answer.")
            }
            defer { group.cancelAll() }
            return try await group.next()!
        }
    }

    /// What a person is asked before the app goes to another address.
    struct Doubt: Error {
        /// What's said to it holds when the words are others by then.
        enum About {
            /// It's on the open internet without https: a sign-in sent there could be read on the way.
            case inTheClear
            /// The Nasby there doesn't know this sign-in, and something that hasn't been sent goes with it.
            case signingOut
            /// Whether it's the Nasby the app was at, for which something is kept here. The app can't tell.
            case sameNAS
            /// The no to that: it's another one.
            case otherNAS
        }

        let about: About
        var title = "Use this address?"
        let words: String

        static let inTheClear = Doubt(about: .inTheClear, words: "It isn't on your home network and doesn't use https, so your sign-in could be read on the way. Tailscale or https keeps it private.")
        static func signingOut(losing what: [String]) -> Doubt {
            Doubt(about: .signingOut, words: (["The Nasby there doesn't know your sign-in, so this \(ThisDevice.name) would be signed out."] + what).joined(separator: " "))
        }

        /// `lost` is what a no lets go of, for somebody who is still signed in. So there's no second question about that.
        static func sameNAS(as address: String, with kept: [String], losing lost: [String]? = nil) -> Doubt {
            let kept = kept.formatted(.list(type: .and))
            let words = lost.map {
                ["It doesn't know your sign-in. If it's the same one, sign in there again, and the app carries on with \(kept). "
                    + "If it's another one, nothing is taken along, and this \(ThisDevice.name) is signed out."] + $0
            } ?? ["If it is, the app carries on with \(kept). If it's another one, nothing is taken along."]
            return Doubt(about: .sameNAS, title: "Is this the same Nasby as at \(address)?", words: words.joined(separator: " "))
        }

        /// Signed in, at an address the app knows as another NAS's, for which something is kept.
        static func sameNAS(at address: String, with kept: [String]) -> Doubt {
            Doubt(about: .sameNAS, title: "Is this the Nasby you used at \(address) before?",
                  words: "For a Nasby at that address the app keeps \(kept.formatted(.list(type: .and))). If it's this one, the app carries on with that. "
                    + "If it was another one, nothing is taken along.")
        }

        /// At an address the app knows, of a Nasby that doesn't know the key this iPhone has from the one it knows there.
        static func sameNAS(with kept: [String]) -> Doubt {
            Doubt(about: .sameNAS, title: "Is this the same Nasby as before?",
                  words: "This one doesn't know this \(ThisDevice.name). If it's the same one, the app carries on with \(kept.formatted(.list(type: .and))). "
                    + "If it's another one, nothing is taken along, and all of that waits on this \(ThisDevice.name) for the first one.")
        }
    }

    /// Moves to another address. The same NAS somewhere else (home Wi-Fi, then Tailscale) keeps the
    /// sign-in; another Nasby asks for its password. Throws what to show when there's no telling
    /// which it is, and then nothing has changed.
    ///
    /// The sign-in is only shown to something that has answered as a Nasby does. Where there's something to
    /// ask first this throws a `Doubt` instead, unless the person has `agreed` to it.
    func changeAddress(to text: String, despite agreed: Set<Doubt.About> = []) async throws {
        guard let url = NasbyClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        guard let old = client, let token = old.token else { return try await connect(to: text, despite: agreed) }
        let c = reach(url, token)
        c.goOn(at: try await Self.within(10) { try await c.usableAddress() })
        if Self.isExposed(c.base), !agreed.contains(.inTheClear) { throw Doubt.inTheClear }
        let got: ServerConfig
        do {
            got = try await Self.within(10) { try await c.config() }
        } catch APIError.notSignedIn {
            // A Nasby that doesn't know this sign-in. Any other answer isn't one to go by: this NAS
            // may only be starting, and its sign-in is not to be thrown away for that.
            func goes() async -> [String] { [Uploads.shared.parting(of: PhotoBackup.shared.who), await files.unsent()].compactMap(\.self) }
            if try await isSame(at: c.base, typed: url, as: old.base, despite: agreed, losing: goes) {
                // The session has ended, and nobody has signed out: what waits, in the Files app too, goes on waiting
                guard client === old else { return }
                carry(from: old.base, to: c.base)
                client = c
                ended("You were signed out. Sign in again.")
                away = false
                return
            }
            if !agreed.contains(.signingOut) {
                let lost = await goes()
                if !lost.isEmpty { throw Doubt.signingOut(losing: lost) }
            }
            return try await connect(to: text, despite: agreed)
        }
        // Signed out while it was being asked
        guard client === old else { return }
        // The app may know this address as another NAS's, and keep something for that one
        try join(at: c.base, typed: url, to: nasID(for: old.base), despite: agreed)
        // The NAS took this iPhone's sign-in, so it's the same NAS: same ID, same saved files.
        carry(from: old.base, to: c.base)
        client = c
        MusicPlayer.shared.use(c)
        take(got)
        away = false
        phase = .signedIn
        shareSignIn()
        Task { await setUpSending() }       // nothing the address sheet has to stay open for
    }

    /// Looks for a Nasby at what was typed. Throws what to show when there isn't one, or a `Doubt` when there's
    /// something to ask first.
    func connect(to text: String, despite agreed: Set<Doubt.About> = []) async throws {
        guard let url = NasbyClient.address(from: text) else {
            throw APIError.unreachable("That doesn't look like an address. Try something like 192.168.1.10:8484")
        }
        let c = reach(url, nil)
        c.goOn(at: try await Self.within(10) { try await c.usableAddress() })
        let state = try await c.authState()
        let last = (defaults.string(forKey: Self.lastKey) ?? defaults.string(forKey: Self.addressKey)).flatMap(URL.init(string:))
        if let last, try await isSame(at: c.base, typed: url, as: last, despite: agreed) { remember(nasID(for: last), for: c.base) }
        // What was typed and where it sends on to are one NAS, whichever the app knows
        if c.base != url, let id = ids[c.base.absoluteString] ?? ids[url.absoluteString] { [c.base, url].forEach { remember(id, for: $0) } }
        defaults.set(c.base.absoluteString, forKey: Self.addressKey)
        leave()
        client = c
        auth = state
        notice = nil
        away = false
        phase = .signIn
    }

    /// Whether the NAS that answers at an address is the one the app was at (`last`), so that what's kept for that one is
    /// found again. The app can't tell, and asks. At an address it knows, too, as long as nothing is kept for the NAS there:
    /// it may have taken one NAS for two. Not where there's nothing to find again, and only once: a no is written down.
    private func isSame(at address: URL, typed: URL, as last: URL, despite agreed: Set<Doubt.About>, losing lost: @MainActor () async -> [String]? = { nil }) async throws -> Bool {
        guard let mine = ids[last.absoluteString] else { return false }
        let known = ids[address.absoluteString] ?? ids[typed.absoluteString]
        if known == mine { return true }
        if let known, others.contains(known) || others.contains(mine) || !kept(for: known).isEmpty { return false }
        if agreed.contains(.sameNAS) { return true }
        guard !agreed.contains(.otherNAS) else {
            // Written down once somebody is in. Until then it may be taken back by typing the address again
            saidNo = nasID(for: address)
            return false
        }
        var kept = kept(for: mine)
        // What was added in the Files app waits for that NAS as well, and it's nowhere else
        if kept.isEmpty, await files.mayWaitForSomebody() { kept = [Self.unsent] }
        if kept.isEmpty { return false }
        throw Doubt.sameNAS(as: Self.short(last.absoluteString), with: kept, losing: await lost())
    }

    /// The NAS of which somebody at the door has just said that it's another one.
    @ObservationIgnored private var saidNo: String?

    /// The app's IDs for those of which somebody has said that they're another NAS than the one before.
    private var others: [String] {
        get { defaults.stringArray(forKey: Self.othersKey) ?? [] }
        set { defaults.set(newValue, forKey: Self.othersKey) }
    }

    /// What this iPhone has for a NAS, whoever's it is.
    private func kept(for nas: String) -> [String] {
        [PhotoBackup.Choices().isOn(on: nas) ? "photo backup" : nil,
         Offline.shared.hasFiles(on: nas) ? "the files kept on this \(ThisDevice.name)" : nil,
         scans.wait(on: nas) || Uploads.shared.hasNotes(on: nas) ? Self.unsent : nil].compactMap(\.self)
    }
    private static let unsent = "what hasn't been sent yet"

    // ------------------------------------------------------------ two Nasbys at one address

    private static let leftKey = "leftNASes"

    /// A NAS that the app has left for another one at its address, with what goes with the key this iPhone has from it. The key
    /// itself is in the Keychain.
    private struct Left: Codable {
        var address: URL
        var keyID: Int
        var folder: String
        var whose: String?
    }

    /// Those, by the app's ID for each.
    private var left: [String: Left] {
        get { defaults.data(forKey: Self.leftKey).flatMap { try? JSONDecoder().decode([String: Left].self, from: $0) } ?? [:] }
        set { defaults.set(newValue.isEmpty ? nil : try? JSONEncoder().encode(newValue), forKey: Self.leftKey) }
    }

    /// The door at which `tellApart` has been through, so that nobody is asked twice on the way in.
    @ObservationIgnored private var toldApart: NasbyClient?

    /// Two homes can have a Nasby at the same address, and a Nasby doesn't say which one it is. The key this iPhone sends with
    /// does: only the NAS that made it knows it. So where the app has such a key for the NAS it knows at an address, whatever
    /// answers there is asked about it before anybody signs in. One that doesn't know it is another Nasby, or the same one where
    /// the key was turned off. The person says which, because what's kept for the first would go on at the second. Where nothing
    /// is kept there's nothing to ask, and the address is another NAS's from then on.
    ///
    /// The first one keeps its ID, its key and what's kept for it, and is known again by that key when it answers there.
    /// Without a key there's no telling, and the app goes by the address as it always did.
    private func tellApart(at door: NasbyClient, despite agreed: Set<Doubt.About> = []) async throws {
        let address = door.base, id = nasID(for: address)
        for (other, _) in left where kept(for: other).isEmpty { setAside(nil, of: other) }       // nothing waits for that one any more
        var held = store.sending.flatMap { $0.address == address && ($0.whose.map(PhotoBackup.nas) ?? id) == id ? $0 : nil }
        // Set aside when somebody went to the address page, and came back to this NAS from there, or to another one at its address
        if held == nil, let was = left[id], let key = keychain.get(Self.leftKey + id) {
            held = .init(address: address, key: key, keyID: was.keyID, folder: was.folder, whose: was.whose)
        }
        if let held, case let knows = await door.knows(key: held.key), knows != false {
            guard knows == true, left[id] != nil, client === door else { return }
            store.sending = held
            setAside(nil, of: id)
            return
        }
        for (other, was) in left where was.address == address && other != id {
            guard let key = keychain.get(Self.leftKey + other), await door.knows(key: key) == true else { continue }
            guard client === door else { return }
            // One that was left at this address answers again. What's kept for the one in between waits with its key, as this one's did
            if let held, !kept(for: id).isEmpty { setAside(held, of: id) }
            put(other, at: address)
            store.sending = .init(address: address, key: key, keyID: was.keyID, folder: was.folder, whose: was.whose)
            setAside(nil, of: other)
            return
        }
        guard let held, client === door else { return }
        var kept = kept(for: id)
        // What was added in the Files app waits for that NAS as well, and it's nowhere else
        if kept.isEmpty, await files.mayWaitForSomebody() { kept = [Self.unsent] }
        guard client === door else { return }
        if !kept.isEmpty, !agreed.contains(.otherNAS) {
            guard agreed.contains(.sameNAS) else { throw Doubt.sameNAS(with: kept) }
            // The same one, where the key was turned off: another is made once somebody is in
            store.sending = nil
            setAside(nil, of: id)
            return
        }
        if !kept.isEmpty { setAside(held, of: id) }
        store.sending = nil
        put(UUID().uuidString, at: address)
    }

    /// Keeps the key of a NAS that the app leaves at its address, or forgets the one that was kept.
    private func setAside(_ held: SharedStore.Sending?, of id: String) {
        keychain.set(held?.key, for: Self.leftKey + id)
        left[id] = held.map { Left(address: $0.address, keyID: $0.keyID, folder: $0.folder, whose: $0.whose) }
    }

    /// The address is another NAS's now. Unlike `remember`, nothing goes along: what's kept for the one the app knew there waits
    /// for that one.
    private func put(_ id: String, at address: URL) {
        var known = ids
        known[address.absoluteString] = id
        defaults.set(known, forKey: Self.idsKey)
    }

    // ------------------------------------------------------------ one NAS under two IDs

    private static let apartKey = "twoNASes"

    /// Pairs of the app's IDs of which somebody who was signed in at the one has said that the other is another NAS.
    private var apart: [String] {
        get { defaults.stringArray(forKey: Self.apartKey) ?? [] }
        set { defaults.set(newValue, forKey: Self.apartKey) }
    }

    /// The NAS that's signed in to (`mine`) has answered at an address the app knows as another NAS's, and something is kept
    /// for that one. It can be this NAS, which the app took for two: then all of that is this one's. Or another Nasby was at the
    /// address before, as in two homes, and none of it is. The app can't tell, and asks, once for the two of them.
    private func join(at address: URL, typed: URL, to mine: String, despite agreed: Set<Doubt.About>) throws {
        guard let other = ids[address.absoluteString] ?? ids[typed.absoluteString], other != mine else { return }
        let kept = kept(for: other), pair = [other, mine].sorted().joined(separator: " ")
        if kept.isEmpty || apart.contains(pair) { return }
        if agreed.contains(.sameNAS) { return handOn(from: other, to: mine) }
        guard agreed.contains(.otherNAS) else { throw Doubt.sameNAS(at: Self.short(address.absoluteString), with: kept) }
        apart.append(pair)
    }

    /// Two of the app's IDs are one NAS's, as somebody has said: what's kept under `other` is kept under `id` from now on, for
    /// every account, and every address that led to the one leads to the other.
    private func handOn(from other: String, to id: String) {
        var known = ids
        for (address, was) in known where was == other { known[address] = id }
        defaults.set(known, forKey: Self.idsKey)
        scans.handOn(from: other, to: id, asking: false)
        PhotoBackup.shared.handOn(from: other, to: id)
        Offline.shared.handOn(from: other, to: id)
        Uploads.shared.handOn(from: other, to: id)
        // A no that was said of either doesn't hold any more
        others.removeAll { $0 == other || $0 == id }
        apart.removeAll { $0.split(separator: " ").contains { $0 == other } }
        setAside(nil, of: other)
    }

    /// Another of the NASes the app knows than the one that's signed in to, with what's kept for it.
    struct Another: Identifiable, Equatable {
        let id: String
        /// As a person types it. Nil when no address leads there any more.
        let address: String?
        let kept: String

        var words: String { "For \(address.map { "the Nasby at \($0)" } ?? "another Nasby") the app keeps \(kept)." }
        var question: String { address.map { "Is this the same Nasby as at \($0)?" } ?? "Is this the same Nasby as that one?" }
    }

    /// A no may have been said by mistake, and then this is where to find what was kept, and to take it back.
    var keptForAnother: [Another] {
        guard phase == .signedIn, let client, let mine = ids[client.base.absoluteString] else { return [] }
        let known = ids
        let all = Set(known.values).union(left.keys).union(apart.flatMap { $0.split(separator: " ").map(String.init) })
        return all.subtracting([mine]).compactMap { id -> Another? in
            let kept = kept(for: id)
            guard !kept.isEmpty else { return nil }
            let address = known.filter { $0.value == id }.keys.sorted().first
            return Another(id: id, address: address.map(Self.short), kept: kept.formatted(.list(type: .and).locale(Locale(identifier: "en"))))
        }.sorted { ($0.address ?? "~", $0.id) < ($1.address ?? "~", $1.id) }
    }

    /// The person says that the other one is this one after all.
    func join(with other: Another) {
        guard phase == .signedIn, let client, let mine = ids[client.base.absoluteString], other.id != mine else { return }
        handOn(from: other.id, to: mine)
    }

    /// What the NAS wants at its door, asked afresh each time the sign-in screen shows: an account
    /// added since the app last asked means there's a name to type as well. False when it couldn't
    /// be had.
    @discardableResult
    func refreshAuth() async -> Bool {
        guard let c = client, let state = try? await Self.within(8, { try await c.authState() }), client === c else { return false }
        auth = state
        try? await find(c, within: 8)       // it answers, and may have sent on to https
        return true
    }

    /// Somebody the NAS has let in, and who isn't in the app yet: going in takes away what may still wait in the
    /// Files app, from another account or from another address.
    struct Guest: Error {
        fileprivate let client: NasbyClient
        fileprivate let config: ServerConfig?
        /// The name that was typed at the door, but for one that every owner has.
        fileprivate let typed: String?
        /// Who they were here under another name, see `former`.
        fileprivate var before: Me?
    }

    /// Throws a `Guest` when there's something to ask before going in.
    func signIn(password: String, name: String?, code: String?, despite agreed: Set<Doubt.About> = []) async throws {
        guard let door = client else { return }
        // A password is for a Nasby, and not for whatever else may be at the address on this network
        try await find(door, within: 8)
        // Nor does anybody go in at another Nasby than the app knows there before the person has said that it is one
        try await tellApart(at: door, despite: agreed)
        toldApart = door
        defer { toldApart = nil }       // for this once: after a password that was mistyped, another Nasby may answer there
        let client = reach(door.base, nil)
        try await client.login(password: password, name: name, code: code)
        // The NAS goes by names that way: none is the owner's, or "owner"
        let typed = name.flatMap { ["", "owner"].contains($0.lowercased()) ? nil : $0 }
        try await letIn(client, as: typed, typed: typed, at: door)
    }

    /// Signs in with the other service that the NAS offers, called `service`. `browser` opens a page of the NAS and says where
    /// it ended up, or nothing when the person closed it: then nothing happens. From the session on it goes as after a password.
    func signIn(with service: String, despite agreed: Set<Doubt.About> = [], browser: @MainActor (URL) async throws -> URL?) async throws {
        guard let door = client else { return }
        try await find(door, within: 8)
        // Asked before the service is, not after: the code it comes back with is good for a minute
        try await tellApart(at: door, despite: agreed)
        // Made anew each time, and kept nowhere: an answer to an earlier try is no good
        let proof = ServiceSignIn.proof()
        guard let back = try await browser(ServiceSignIn.page(at: door, proof: proof)) else { return }
        // Meanwhile the person may have gone to type another address
        guard client === door, phase == .signIn else { return }
        let client = reach(door.base, nil)
        do {
            let code = try ServiceSignIn.code(in: back)
            try await Self.within(20) { try await client.signIn(appCode: code, proof: proof) }
        } catch let no as ServiceRefusal {
            throw ServiceSignIn.Trouble(words: ServiceSignIn.said(no.word, service))
        }
        toldApart = door
        defer { toldApart = nil }
        try await letIn(client, as: nil, typed: nil, at: door, mustKnowWho: true)
    }

    /// Lets in whoever has a session now, or throws a `Guest`. The session is in a client of its own: until it's sure
    /// that somebody goes in, the app has no sign-in.
    /// After a password the typed name says who it is where the NAS can't be asked. Without one (`mustKnowWho`) nobody goes in
    /// then: no name would be taken for the owner's.
    func letIn(_ client: NasbyClient, as name: String?, typed: String?, at door: NasbyClient, mustKnowWho: Bool = false) async throws {
        // Without this the app opens all the same, and asks again before its first page. Who it is goes by the name then
        var guest = Guest(client: client, config: try? await Self.within(8) { try await client.config() }, typed: typed)
        var isAsked = false
        if mustKnowWho, guest.config == nil {
            turnAway(guest)
            throw APIError.unreachable("Your Nasby didn't answer. Try again.")
        }
        // A password that was set at the door lets in as well: what there is to ask about the NAS, the sign-in card asks
        var isStrange = false
        if toldApart !== door { isStrange = (try? await tellApart(at: door)) == nil }
        toldApart = nil
        if let me = guest.config?.me { guest.before = await former(of: me, by: client, at: door) }
        if let who = (guest.before ?? guest.config?.me).flatMap({ account(of: $0) }) ?? account(name), let token = client.token {
            isAsked = await files.mayLose(to: who, by: token)
        }
        // While the NAS took its time the person may have gone to type another address: the session
        // it made is for nobody then
        guard self.client === door, phase == .signIn else { return turnAway(guest) }
        if isAsked || isStrange { throw guest }
        await goIn(guest)
    }

    /// Who that was here before they got another name to sign in with. Whoever runs Nasby can change that and end their session along with it, and then
    /// neither the name nor the sign-in says that it's them. The key this iPhone sends with does: it was made for whoever was in here, and the NAS lists
    /// it for that account alone, whatever that's called. Nil for everybody else, and where the NAS doesn't say.
    private func former(of me: Me, by client: NasbyClient, at door: NasbyClient) async -> Me? {
        let accounts = "\(nasID(for: door.base)) account "
        guard !me.owner, let held = store.sending, held.address == door.base, let was = held.whose, was.hasPrefix(accounts), was != account(of: me),
              // Another Nasby can have given the same number to somebody else's key
              await door.knows(key: held.key) == true,
              let list = try? await Self.within(8, { try await client.phones() }), list.devices.contains(where: { $0.id == held.keyID }) else { return nil }
        var before = me
        before.login = String(was.dropFirst(accounts.count))
        return before
    }

    /// The session the NAS made is for nobody.
    func turnAway(_ guest: Guest) { Task.detached { await guest.client.logout() } }

    func goIn(_ guest: Guest) async {
        client = guest.client
        keychain.set(guest.client.token, for: Self.tokenKey)
        atDoor = guest.typed
        isPutOff = false
        shareSignIn()
        // Somebody with another name comes in as who they were here, and the app hears of the new one after that, as if they had been in all the while.
        // So everything that's kept for them goes along
        if var known = guest.config, let before = guest.before {
            known.me = before
            config = known
            shareSignIn()
        }
        if let got = guest.config { take(got) } else { config = nil }
        isUnknown = guest.config == nil
        away = false
        notice = nil
        phase = .signedIn
        if let saidNo, saidNo == nasID(for: guest.client.base) { others.append(saidNo) }
        saidNo = nil
        sendOptions()
        await setUpSending()
    }

    /// The NAS gave this iPhone a new session (the owner's password changed): keep it, for the Files app too.
    func sessionRenewed() async {
        guard let client else { return }
        keychain.set(client.token, for: Self.tokenKey)
        shareSignIn()
        // It has a client of its own, and may have asked for something with the old one
        PhotoBackup.shared.run()
        await pushes.renewed()
    }

    /// Leaves the sign-in where the Files app's extension can read it, puts the NAS in Files, and goes
    /// on sending what had to wait.
    private func shareSignIn() {
        guard let client, let token = client.token else { return }
        defaults.set(client.base.absoluteString, forKey: Self.lastKey)
        Offline.shared.use(shelf: nasID(for: client.base), oldName: host)
        // Not before it's known who that is: what somebody else had left to be sent, there or here,
        // doesn't go with this sign-in. Opened without the NAS, it's still who it was.
        guard let who = account ?? PhotoBackup.shared.who else {
            return withObservationTracking { _ = config } onChange: { [weak self] in Task { @MainActor in self?.shareSignIn() } }
        }
        files.show(name: host, for: who, with: .init(address: client.base, token: token, me: config?.me ?? store.account?.me ?? .assumed(mayEdit: true)))
        Uploads.shared.belong(to: who, by: token, with: self)
    }

    /// The app's own ID for the NAS at an address. A NAS has no serial number it tells the app, so
    /// the app gives it one the first time, and carries it to each new address that NAS is found at.
    func nasID(for address: URL) -> String {
        if let id = ids[address.absoluteString] { return id }
        let id = UUID().uuidString
        remember(id, for: address)
        return id
    }

    private var ids: [String: String] { defaults.dictionary(forKey: Self.idsKey) as? [String: String] ?? [:] }

    /// Where the address had an ID already, the app has taken one NAS for two, or two homes have a NAS at the same
    /// address. So whatever goes by the other ID stays with it, as long as another address leads there. Once none does,
    /// the scans that wait under it go along: they're nowhere else.
    private func remember(_ id: String, for address: URL) {
        var known = ids
        let other = known.updateValue(id, forKey: address.absoluteString)
        defaults.set(known, forKey: Self.idsKey)
        if let other, !known.values.contains(other) { scans.handOn(from: other, to: id) }
    }

    /// One key at a time: two askings at once would leave one behind on the NAS that nobody has.
    @ObservationIgnored private var makingKey = false

    /// The share sheet's "Nasby" sends with a key of its own, which can only add files to one folder.
    /// Made once for each account that signs in here and removed at sign-out; on the NAS it's listed
    /// under Send from your phone. Another is made when the account can't add files to that folder any more.
    func setUpSending() async {
        guard !makingKey, phase == .signedIn, let client, let account else { return }
        makingKey = true
        defer { makingKey = false }
        let had = store.sending
        if let had, had.address == client.base, had.whose == account, await sends(into: had.folder, by: client) { return }
        guard self.client === client, self.account == account else { return }
        // What's shared with the key of whoever was signed in before would be filed as theirs
        store.sending = nil
        // The NAS lets an account turn off its own keys, and the owner any. A key made on another
        // NAS is left alone: here its number would be some other phone's.
        if let had, had.address == client.base { try? await client.removeDeviceKey(had.keyID) }
        #if os(iOS)
        let device = UIDevice.current.name
        #else
        let device = Host.current().localizedName ?? "Mac"
        #endif
        guard let made = try? await client.makeDeviceKey(name: device) else { return }
        // Signed out, or gone to another NAS, while it was being made
        guard self.client === client, self.account == account else {
            try? await client.removeDeviceKey(made.id)
            return
        }
        store.sending = .init(address: client.base, key: made.key, keyID: made.id, folder: made.folder, whose: account)
    }

    /// What the account could do when the NAS last said which folder is for its phones, see `sends`.
    @ObservationIgnored private var saidFor: Me?

    /// Whether the key will do that this iPhone has for a folder. When the NAS would choose the same one for a new key, it does.
    private func sends(into folder: String, by client: NasbyClient) async -> Bool {
        guard let me = config?.me else { return true }
        // The private folder is what's left to an account that adds nothing anywhere else. If this one does (again), the NAS may
        // have another for it by now, and is asked once
        let isMakeshift = folder.onDisk == me.home?.onDisk && me.may(.add) && saidFor != me.powers
        // One that somebody shared with the account the NAS knows of, and the app doesn't
        guard isMakeshift || !me.mayAdd(to: folder), let setup = try? await client.phoneSetup() else { return true }
        saidFor = me.powers
        return setup.folder.onDisk == folder.onDisk
    }

    /// Signs out here at once, whether or not the NAS can be reached. What was picked and won't be sent was named
    /// before the tap (`Uploads.staying`), so it isn't again.
    func signOut() async {
        let who = PhotoBackup.shared.who
        leave()
        if let who { Uploads.shared.forget(who) }
        phase = .signIn
    }

    /// Back to the address screen.
    func changeServer() {
        leave()
        phase = .connect
    }

    /// The NAS turned down the sign-in `asked` was made with. Nothing comes of it when that isn't the
    /// one the app has now: an answer can arrive long after somebody has signed in again.
    func ended(for asked: NasbyClient) { if client === asked { ended() } }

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
        let sending = store.sending
        store.sending = nil
        // Nobody has signed out where the session ended by itself: the NAS still knows the key, and is known by it (`tellApart`)
        if let sending, old?.token == nil, case let id = sending.whose.map(PhotoBackup.nas) ?? nasID(for: sending.address), !kept(for: id).isEmpty {
            setAside(sending, of: id)
        }
        RecentSearches.forget()         // whoever signs in next on this iPhone doesn't see what was looked for
        Asking.Made.forget()            // nor what was changed by asking
        optionsKept = nil               // nor how they had the app
        let phone = pushes.deviceID
        letGo()
        guard let old, old.token != nil else { return }
        files.hide()
        let key = sending?.address == old.base ? sending?.keyID : nil
        Task.detached {
            // Only the NAS is told: on another network something else may be at its address. It may send on to https
            guard let there = try? await old.answeringAddress() else { return }
            old.goOn(at: there)
            if let key { try? await old.removeDeviceKey(key) }
            // Not for long: the NAS ends the device along with the session anyway
            if let phone { try? await Session.within(5) { try await old.removePush(phone) } }
            await old.logout()
        }
    }

    /// Lets go of a session and of what was fetched with it: the next to sign in on this iPhone may
    /// be somebody else. The files kept on this iPhone stay, each for the account that kept it
    /// (`Offline.belong`).
    private func letGo() {
        keychain.set(nil, for: Self.tokenKey)
        pushes.forget()
        files.lock()
        MusicPlayer.shared.stop()
        Watching.Now.shared.close()      // after the music, so that the sound goes back to other apps
        Uploads.shared.stop()
        PhotoBackup.shared.belong(to: nil, by: nil)
        Pictures.shared.clear()
        Archives.Jobs.shared.forgetAll()
        Tidy.Shrunk.shared.clear()
        Tidy.Underway.shared.forget()
        FilesExtra.forgetLockedCopies()
        Asking.Talk.shared.startOver()
        Upkeep.Checkup.shared.stop()
        Task { await Opened.shared.clear() }
        config = nil
        // Another client, not the same one without its token: that's how an answer that's still on
        // its way to the old one is known for what it is
        client = client.map { reach($0.base, nil) }
    }

    /// Asks again for what the NAS knows about this account: its options, its role, what's turned on.
    func refreshConfig() async {
        guard phase == .signedIn else { return }
        _ = await look(again: true)
    }

    // ---------------------------------------------------------------- the name at the door

    /// The name that was last signed in with at the NAS the app is at, which is all that's kept of what's typed at a door. It doesn't tell
    /// whose it is: one the owner had can be somebody else's by now. An owner who left the name empty leaves none.
    private var atDoor: String? {
        get { client.flatMap { ids[$0.base.absoluteString] }.flatMap { doors[$0] } }
        set { if let client { doors[nasID(for: client.base)] = newValue } }
    }
    private var doors: [String: String] {
        get { defaults.dictionary(forKey: Self.doorsKey) as? [String: String] ?? [:] }
        set { if newValue != doors { defaults.set(newValue, forKey: Self.doorsKey) } }
    }

    /// The name to fill in at the door. None until the NAS has said what its door asks for.
    var doorName: String? { auth == nil ? nil : atDoor }

    /// A password was set at `door`, or may have been. That's the owner, who signs in with it next: it goes with the name they've just chosen,
    /// or with none, and beside the name of whoever was here last it would be a wrong one. By now the app may be at another NAS, whose name stays.
    func ownerIsAtDoor(as name: String?, of door: NasbyClient) { doors[nasID(for: door.base)] = name }

    // ---------------------------------------------------------------- an owner without a name

    /// The NAS has no name for its owner yet, and they could give it one now.
    var asksProfile: Bool { config?.me.needsProfile == true && !away && !isPutOff }

    /// That's being asked, where the app's pages would be. It's found out as somebody comes in, or comes back to pages on which they haven't
    /// begun anything (`MainView`). Then it stays until it's answered or put off, also when the NAS goes quiet, with what's typed in it.
    private(set) var isAskingProfile = false

    /// How much of what somebody has asked for (`attempt`) is still under way.
    @ObservationIgnored var atWork = 0

    /// "Continue for now": not before the next sign-in, also when iOS closes the app before that.
    private var isPutOff: Bool {
        didSet { if isPutOff { defaults.set(true, forKey: Self.putOffKey) } else { defaults.removeObject(forKey: Self.putOffKey) } }
    }

    func askProfile() { isAskingProfile = asksProfile }
    func finishLater() { (isPutOff, isAskingProfile) = (true, false) }

    /// The NAS has taken new details of whoever is signed in, and says how they stand.
    func adopt(_ me: Me, from asked: NasbyClient) {
        guard client === asked, var next = config else { return }
        // An answer that set out before the change would bring back what was
        self.asked += 1
        answered = self.asked
        next.me = me
        keepOptions(for: me)
        config = next
    }

    /// Asks only who this is, and what they may do: somebody else may have changed either. A later answer holds, whichever way it came.
    func refreshMe(from c: NasbyClient) async throws {
        asked += 1
        let mine = asked, me = try await c.me()
        guard phase == .signedIn, client === c, mine > max(answered, heardMe), var next = config else { return }
        heardMe = mine
        let isAsBefore = next.me.powers == me.powers
        next.me = me
        keepOptions(for: me)
        config = next
        if !isAsBefore { followPowers(of: me, on: c) }
    }

    /// Whoever runs Nasby can give somebody another name to sign in with. What's kept here of their options goes by that name and stays theirs,
    /// or what they chose while the NAS was away would never be sent, nor the next one they choose. Options that somebody else left behind stay
    /// where they are.
    private func keepOptions(for me: Me) {
        if let who = account(of: me), let was = PhotoBackup.Choices().former(who, by: client?.token), optionsKept?.who == was { optionsKept?.who = who }
    }

    /// Somebody may have changed what this account may do: Files goes by what was left for it, and the share sheet by where it may add files.
    private func followPowers(of me: Me, on c: NasbyClient) {
        if let left = store.account, left.token == c.token, left.me != me.powers { shareSignIn() }
        Task { await setUpSending() }
    }

    /// Goes up when the app has come to the front and it's known how things stand on the NAS.
    private(set) var fronts = 0

    /// The app has come to the front. An option changed in a browser meanwhile (the currency, what's done with sensitive photos, which pages
    /// this account gets) holds here too. And after a while what's on the screen is last night's (`isOld`).
    func comeToFront(isOld: Bool, within seconds: Double = 3) async {
        let came = ContinuousClock.now
        await refreshConfig()
        // Later than that somebody is at work on the page that's there
        if ContinuousClock.now - came < .seconds(seconds) { fronts += 1 }
        if isOld { lookAfresh() }
    }

    /// Whether an add-on is on this NAS. Yes as well for what comes with none, and until the NAS has said.
    func has(addon id: String?) -> Bool { id.flatMap { config?.has(addon: $0) } ?? true }

    /// True for plain http to an address on the open internet, where the password could be read on the way.
    var warnsAboutHTTP: Bool { client.map { Self.isExposed($0.base) } ?? false }

    /// Plain http, to an address that isn't at home or on a network of one's own.
    nonisolated static func isExposed(_ url: URL) -> Bool {
        guard url.scheme?.lowercased() == "http", let h = url.host?.lowercased() else { return false }
        return !NasbyClient.isPrivate(h.trimmingCharacters(in: CharacterSet(charactersIn: "[]")))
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

    /// Whoever runs Nasby took this page out of the account's menu for good.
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
        keepOptions(for: got.me)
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

    private func deliverOptions(to c: NasbyClient) async {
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
