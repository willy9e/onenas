import SwiftUI

/// Another account's options, for the owner, who can change them, and can fix two of them: which pages
/// are out of its menu for good, and what's done with sensitive photos. A change holds at once and goes
/// to the NAS behind it, like this account's own. But it doesn't wait on this iPhone for a NAS that
/// isn't there: what couldn't be sent is put back, and that's said.
@MainActor @Observable
final class AccountOptions: OptionsKeeper {
    let account: Account
    /// Who asked for them, and with which sign-in: a change goes with no other.
    @ObservationIgnored private let session: Session
    @ObservationIgnored private let client: OneNASClient
    /// How the NAS has them: what the account chose, without what's fixed.
    private var said: [String: PrefValue]
    private var fixed: [String: PrefValue]
    /// Changed here, and not on the NAS yet.
    private var unsent: [String: PrefValue] = [:]
    /// The same for what's fixed.
    private var unsentLocks = Locks()
    @ObservationIgnored private var sending: Task<Void, Never>?

    /// What was changed about what's fixed, and nothing of the rest: that can have been changed on the web
    /// since it was read.
    private struct Locks: Equatable {
        /// The pages that were locked off, and with a no those that were let go of.
        var pages: [String: Bool] = [:]
        /// What was picked for sensitive photos, empty for nothing.
        var sensitive: String?

        /// All that's fixed, with this changed about it.
        func made(to fixed: [String: PrefValue]) -> [String: PrefValue] {
            var all = fixed
            if !pages.isEmpty {
                let others = (fixed["menu.hidden"]?.words ?? []).filter { pages[$0] == nil }
                all["menu.hidden"] = (others + pages.filter(\.value).keys.sorted()).asOption
            }
            if let sensitive { all["photos.sensitive"] = sensitive.isEmpty ? .nothing : .text(sensitive) }
            return all
        }
    }

    init(_ reply: OptionsReply, of account: Account, session: Session, client: OneNASClient) {
        (self.account, self.session, self.client) = (account, session, client)
        (said, fixed) = (reply.prefs, reply.locked ?? [:])
    }

    /// The account as the NAS knows it once it has signed in.
    var me: Me { Me(name: account.name, role: account.role, owner: false, home: nil, folders: account.folders) }

    /// What the NAS would tell that account about itself: which pages it gets and how it has them.
    var config: ServerConfig? {
        guard var config = session.config else { return nil }
        config.me = me
        config.ui = said.merging(unsent) { $1 }
        config.uiLocked = allFixed
        return config
    }

    // ---------------------------------------------------------------- what the account chose

    func kept(_ key: String) -> PrefValue {
        if isFixed(key), let value = allFixed[key] { return value }
        return unsent[key] ?? said[key] ?? Options.usual[key] ?? .nothing
    }

    /// Only sensitive photos: what's fixed there holds, whatever the account chose. Its own list of
    /// hidden pages stays its own beside those that are locked off.
    func isFixed(_ key: String) -> Bool { key == "photos.sensitive" && !sensitive.isEmpty }

    func choose(_ changes: [String: PrefValue]) {
        let news = changes.filter { kept($0.key) != $0.value }
        guard !news.isEmpty else { return }
        unsent.merge(news) { $1 }
        send()
    }

    // ---------------------------------------------------------------- what's fixed

    private var allFixed: [String: PrefValue] { unsentLocks.made(to: fixed) }

    /// The pages that are out of the account's menu for good.
    var lockedOff: [String] { allFixed["menu.hidden"]?.words ?? [] }

    /// Takes a page out of the menu for good, or lets go of it: then it's as the account had it.
    func lock(_ name: String, _ on: Bool) {
        guard lockedOff.contains(name) != on else { return }
        unsentLocks.pages[name] = on
        send()
    }

    /// What's always done with sensitive photos: "blur", "hide", or nothing.
    var sensitive: String {
        get { allFixed["photos.sensitive"]?.text ?? "" }
        set {
            guard newValue != sensitive else { return }
            unsentLocks.sensitive = newValue
            send()
        }
    }

    // ---------------------------------------------------------------- on their way to the NAS

    private func send() {
        guard sending == nil else { return }
        sending = Task {
            // A moment, as on the web: a few taps in a row go together
            try? await Task.sleep(for: .milliseconds(200))
            await deliver()
            sending = nil
        }
    }

    private func deliver() async {
        while !unsent.isEmpty || unsentLocks != Locks() {
            let going = unsent, locks = unsentLocks
            var isThere = false
            let wrong = await ask { client in
                if !going.isEmpty {
                    let reply = try await client.change(options: going, of: self.account.id)
                    // One that was changed again meanwhile is still to go
                    self.unsent = self.unsent.filter { going[$0.key] != $0.value }
                    self.take(reply)
                }
                if locks != Locks() {
                    var left = locks, reply: OptionsReply?
                    if !locks.pages.isEmpty {
                        reply = try await client.lock(pages: locks.pages, for: self.account.id)
                        if reply != nil { left.pages = [:] }
                    }
                    if left != Locks() {
                        // An older NAS lets go of what it isn't sent, so all that's fixed goes along, as it is now
                        let now = try await client.options(of: self.account.id).locked ?? [:]
                        reply = try await client.fix(options: left.made(to: now), for: self.account.id)
                    }
                    if self.unsentLocks == locks { self.unsentLocks = Locks() }
                    if let reply { self.take(reply) }
                }
                isThere = true
            }
            if isThere { continue }
            (unsent, unsentLocks) = ([:], Locks())
            // No words: the sign-in they were changed with is over
            guard let wrong else { return }
            session.optionTrouble = "\(account.name)'s options weren't changed. \(Self.named(wrong, among: going.keys))"
            // It may have been taken all the same, if it was the answer that got lost: the NAS knows
            _ = await ask { self.take(try await $0.options(of: self.account.id)) }
        }
    }

    /// Reads them again, for a page that was left for a while. Not over a change that's made here
    /// meanwhile: the answer to that says how all of them are.
    func catchUp(with client: OneNASClient) async throws {
        guard sending == nil else { return }
        let before = (said, fixed)
        let reply = try await client.options(of: account.id)
        if sending == nil, (said, fixed) == before { take(reply) }
    }

    /// "menu.start: a few words" with the option by the name it has on its page.
    nonisolated static func named(_ words: String, among keys: some Sequence<String>) -> String {
        guard let key = keys.first(where: { words.hasPrefix($0 + ": ") }) else { return words }
        return "“\(Options.label(key))” has to be " + words.dropFirst(key.count + 2)
    }

    private func take(_ reply: OptionsReply) { (said, fixed) = (reply.prefs, reply.locked ?? [:]) }

    /// Asks the NAS, with the sign-in these came with and with no other. It can have moved to another
    /// address since: then it's the same sign-in still.
    private func ask(_ work: (OneNASClient) async throws -> Void) async -> String? {
        await session.attempt { client in
            guard client === self.client || client.token == self.client.token else { throw CancellationError() }
            try await work(client)
        }
    }
}

/// Another account's menu and options, for the owner: on the web "Options for Ann".
struct AccountOptionsView: View {
    var account: Account
    @Environment(Session.self) private var session
    @State private var options: Loaded<AccountOptions> = .waiting

    var body: some View {
        LoadedView(state: options, retry: load, showsWayOut: false) { theirs in
            CardForm {
                SettingsIntro(text: "You're changing \(account.name)'s menu and options. They can change them too, except what you lock.")
                Section {
                    PageLink { MenuOptionsView(others: theirs) } label: {
                        let off = theirs.lockedOff.count
                        SettingsLabel(title: "Menu", icon: Page.menu.icon,
                                      detail: off == 0 ? nil : "\(Upkeep.count(off, "page", "pages")) locked off")
                    }
                    .accessibilityIdentifier("accountMenu")
                }
                Section {
                    Sensitive(options: theirs)
                } header: {
                    Text("Sensitive photos, locked for \(account.name)")
                } footer: {
                    Text("Photos and videos with nudity or sexual content, as the AI found them or you marked them.")
                }
                Section("Page options") {
                    // A page that's locked off still has its options, for when it's back
                    ForEach(Options.sections.filter { $0.isForAPage && $0.isOffered(by: theirs.config?.unlocked) }) { section in
                        PageLink { OptionsPage(section: section, others: theirs) } label: { SettingsLabel(title: section.title, icon: section.icon) }
                            .accessibilityIdentifier("accountOptions-\(section.id)")
                    }
                }
            }
        }
        .navigationTitle("Menu & options")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    /// What the owner fixed about sensitive photos.
    private struct Sensitive: View {
        @Bindable var options: AccountOptions

        /// The web's words.
        private static let choices = [Options.Choice("", "Not locked: they choose"), Options.Choice("blur", "Always blurred"),
                                      Options.Choice("hide", "Always hidden (enforced by OneNAS)")]

        var body: some View {
            ChoiceMenu(name: "Sensitive photos", now: Self.choices.first { $0.value == options.sensitive }?.words ?? options.sensitive) {
                Picker("Sensitive photos", selection: $options.sensitive) {
                    ForEach(Self.choices) { Text($0.words).tag($0.value) }
                }
            }
            .accessibilityIdentifier("accountSensitive")
        }
    }

    /// On the way back from one of its pages they stay the ones it has: what's chosen may still be on its way.
    private func load() async {
        let theirs = options.value
        await session.load($options) { client in
            if let theirs {
                try await theirs.catchUp(with: client)
                return theirs
            }
            return AccountOptions(try await client.options(of: account.id), of: account, session: session, client: client)
        }
    }
}

extension ServerConfig {
    /// The same without what the owner fixed.
    var unlocked: ServerConfig {
        var config = self
        config.uiLocked = nil
        return config
    }
}
