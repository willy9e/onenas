import SwiftUI

/// Every page of the NAS that has no tab here, in the order and under the headings this account chose
/// (`MenuOptionsView`), and the searches that were saved: the web app's side menu, as a page. It opens
/// from the top of Home, and can be a tab itself.
struct MenuView: View {
    @Environment(Session.self) private var session
    @State private var counts = MenuCounts.shared
    /// The add-ons' pages as the NAS gave them, for an add-on this app has no list for.
    @State private var asked: [WebPages.Entry]?
    /// The pages this account hid are shown as well.
    @State private var showsHidden = false
    @AccountOption("menu.saved") private var savedGo: SavedGo
    @State private var searches: Loaded<[MenuSearch]> = .waiting
    @State private var round = Round()
    /// The saved searches something is being done with.
    @State private var busy: Set<Int> = []
    @State private var removing: MenuSearch?
    @State private var said: Said?
    @State private var problem: String?

    /// Where the saved searches go, by the web app's names for it.
    enum SavedGo: String, OptionValue { case show, top, hide }

    /// An account that's kept to some folders gets neither the counts nor the saved searches.
    private var isLimited: Bool { session.config?.me.isLimited == true }

    var body: some View {
        let config = session.config
        let plan = MenuPlan(session)
        let all = MenuItem.all(for: config, added: asked ?? WebPages.entries(on: config))
            .filter { config?.isLockedOff($0.name) != true && $0.page.map(Prefs.shared.isTab) != true }
        let hidden = all.count(where: plan.isHidden)
        CardList {
            if savedGo == .top { saved }
            ForEach(plan.parts(showsHidden ? all : all.filter { !plan.isHidden($0) })) { part($0, of: plan) }
            if hidden > 0 {
                Section {
                    Button { withAnimation { showsHidden.toggle() } } label: {
                        SettingsLabel(title: showsHidden ? "Hide them again" : "Show \(Upkeep.count(hidden, "hidden page", "hidden pages"))",
                                      icon: showsHidden ? "eye.slash" : "eye")
                    }
                    .accessibilityIdentifier("menu-hidden")
                } footer: {
                    Text("Hidden in the menu's options, here or in the web app.")
                }
            }
            if savedGo == .show { saved }
            Section {
                NavigationLink(value: Route.settings) { SettingsLabel(title: Page.settings.title, icon: Page.settings.icon) }
                    .accessibilityIdentifier("menu-settings")
            }
        }
        .navigationTitle(Page.menu.title)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                NavigationLink(value: Route.options("menu")) { Label("Menu options", systemImage: "slider.horizontal.3") }
                    .accessibilityIdentifier("menuArrange")
            }
        }
        .refreshable {
            // How it's arranged comes with what the NAS knows about the account
            await session.refreshConfig()
            await load()
        }
        .catchesUp(load)
        // Again when the saved searches are shown after all
        .task(id: savedGo == .hide) { await load() }
        .problem($problem)
        .said($said)
    }

    // ---------------------------------------------------------------- the pages

    @ViewBuilder private func part(_ part: MenuPlan.Part, of plan: MenuPlan) -> some View {
        if let group = part.group {
            let isFolded = plan.folded.contains(group.title)
            Section {
                if !isFolded { ForEach(part.items) { row($0) } }
            } header: {
                heading(group, isFolded: isFolded) {
                    var new = plan
                    if isFolded { new.folded.removeAll { $0 == group.title } } else { new.folded.append(group.title) }
                    withAnimation { session.choose(new.changes(from: plan)) }
                }
            }
        } else {
            Section { ForEach(part.items) { row($0) } }
        }
    }

    /// A heading, which folds what's under it away, as on the web.
    private func heading(_ group: Page.Group, isFolded: Bool, fold: @escaping () -> Void) -> some View {
        Button(action: fold) {
            HStack(spacing: 8) {
                Text(group.title).multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                Image(systemName: "chevron.down").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                    .rotationEffect(.degrees(isFolded ? -90 : 0))
                    .accessibilityHidden(true)
            }
            .padding(.vertical, 13)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.vertical, -13)
        .accessibilityAddTraits(.isHeader)
        .accessibilityValue(isFolded ? "Folded" : "Open")
        .accessibilityHint(isFolded ? "Shows its pages" : "Folds its pages away")
        .accessibilityIdentifier("menuGroup-\(group.rawValue)")
    }

    private func row(_ item: MenuItem) -> some View {
        let count = item.page.map { counts.count($0, in: session) } ?? 0
        return NavigationLink(value: item.route) {
            HStack(spacing: 8) {
                SettingsLabel(title: item.title, icon: item.icon)
                Spacer(minLength: 0)
                if count > 0 { Text(count.formatted()).monospacedDigit().foregroundStyle(Theme.muted) }
            }
        }
        .accessibilityIdentifier(item.page.map { "menu-\($0.rawValue)" } ?? "menu-addon-\(item.name)")
    }

    /// The number the web's menu puts beside a page: what waits in Review, and what's coming up, as
    /// this account chose in the menu's options.
    nonisolated static func count(_ page: Page, _ stats: Stats?, _ ui: [String: PrefValue]?) -> Int {
        guard let stats else { return 0 }
        switch page {
        case .review:
            if case .flag(false) = ui?["menu.badge_review"] { return 0 }
            var least = 0
            if case .number(let n) = ui?["menu.badge_review_min"] { least = Int(n) }
            return stats.pending >= least ? stats.pending : 0
        case .due:
            var within = "month"
            if case .text(let chosen) = ui?["menu.badge_due"] { within = chosen }
            return stats.dueCounts?[within] ?? 0
        default: return 0
        }
    }

    // ---------------------------------------------------------------- the saved searches

    @ViewBuilder private var saved: some View {
        if !isLimited {
            Section("Saved searches") {
                switch searches {
                case .waiting:
                    ProgressView().frame(maxWidth: .infinity).accessibilityLabel("Loading")
                case .here(let all):
                    if all.isEmpty { Text("Save a search to pin it here.").foregroundStyle(Theme.muted) }
                    ForEach(all) { row($0) }
                case .failed(let words):
                    VStack(alignment: .leading, spacing: 8) {
                        Text(session.away ? "Your OneNAS isn't answering. They show here when it's back." : words)
                            .font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        TextButton("Try again") { Task { await loadSearches() } }
                    }
                    .whenBack { Task { await loadSearches() } }
                }
            }
        }
    }

    private func row(_ search: MenuSearch) -> some View {
        let watched = search.watch == true, change = watched ? "Stop alerts for new matches" : "Alert me when something new matches"
        return NavigationLink(value: route(to: search)) {
            HStack(spacing: 8) {
                SettingsLabel(title: search.name, icon: "star")
                Spacer(minLength: 0)
                if session.canEdit { bell(search, watched) }
            }
        }
        .accessibilityValue(watched ? "Alerts on for new matches" : "")
        .accessibilityIdentifier("menuSearch-\(search.id)")
        .accessibilityActions { if session.canEdit { Button(change) { watch(search) } } }
        .contextMenu {
            if session.canEdit {
                Button(change, systemImage: watched ? "bell.slash" : "bell") { watch(search) }
                Button("Delete", systemImage: "trash", role: .destructive) { removing = search }.tint(.red)
            }
        }
        .swipeActions {
            // Not the destructive role: the list would take the row away before the answer
            if session.canEdit { Button("Delete", systemImage: "trash") { removing = search }.tint(Theme.critical) }
        }
        .confirmationDialog("Delete this saved search?", isPresented: $removing.isAbout(search), titleVisibility: .visible) {
            Button("Delete", role: .destructive) { remove(search) }
        } message: {
            Text("“\(search.name)” goes for everyone on this OneNAS. The files stay.")
        }
    }

    /// The web's bell. With VoiceOver it's one of the row's actions.
    private func bell(_ search: MenuSearch, _ watched: Bool) -> some View {
        Button { watch(search) } label: {
            ZStack {
                if busy.contains(search.id) {
                    ProgressView().controlSize(.small)
                } else {
                    Image(systemName: watched ? "bell.fill" : "bell").foregroundStyle(watched ? Theme.shared.accent : Theme.muted)
                }
            }
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .padding(.vertical, -11)
        .accessibilityHidden(true)
    }

    /// The Search page, looking for the same. One that's narrowed by what that page doesn't have
    /// opens as the web app shows it.
    private func route(to search: MenuSearch) -> Route {
        let sort: String = session.option("search.sort")
        return search.query(sort: SearchQuery.Sort(rawValue: sort) ?? .relevance).map(Route.search) ?? .web(route: search.webRoute, title: search.name)
    }

    private func watch(_ search: MenuSearch) {
        let on = search.watch != true
        change(search) { client in
            try await client.watch(search, on)
            let sends = on ? (try? await client.sendsAlerts()) ?? true : true
            let owner = session.config?.me.owner == true
            said = Said(Self.words(for: search.name, on: on, sends: sends, owner: owner),
                        link: on && !sends && owner ? "Alerts" : "", to: on && !sends && owner ? .setting("alerts") : nil)
        }
    }

    /// The web's words for it, less the way to the setting: that's a link here, for whoever has it.
    nonisolated static func words(for name: String, on: Bool, sends: Bool, owner: Bool) -> String {
        guard on else { return "Alerts off for this search" }
        let what = "You'll get an alert when something new matches “\(name)”"
        return sends ? what : owner ? what + ". Turn on Alerts to get it" : what + ", once this NAS's owner has turned on Alerts"
    }

    private func remove(_ search: MenuSearch) {
        change(search) { try await $0.remove(search) }
    }

    /// Does something with a saved search, and has the list say how it is then.
    private func change(_ search: MenuSearch, _ work: @escaping (OneNASClient) async throws -> Void) {
        guard busy.insert(search.id).inserted else { return }
        Task {
            if let wrong = await session.attempt(work) { problem = wrong }
            await loadSearches()
            busy.remove(search.id)
        }
    }

    // ---------------------------------------------------------------- loading

    /// The counts, the saved searches, and the pages of an add-on newer than this app. The list of
    /// pages is there without them, so an answer that doesn't come takes nothing off it.
    private func load() async {
        guard !isLimited, let client = session.client else { return }
        async let counted: Void = counts.refresh(for: session)
        async let looked: Void = loadSearches()
        let on = session.config?.addons ?? []
        if on.allSatisfy({ WebPages.known[$0.id] != nil }) {
            asked = nil
        } else if let all = try? await client.addonPages() {
            asked = all.flatMap(\.entries)
        }
        _ = await (counted, looked)
    }

    private func loadSearches() async {
        guard savedGo != .hide, !isLimited else { return }
        await session.load($searches, round: $round) { try await $0.menuSearches() }
    }
}

/// What waits in Review and what's coming up, as the NAS last counted them, for the Menu and for those
/// pages' tabs.
@MainActor @Observable
final class MenuCounts {
    static let shared = MenuCounts()

    private var stats: Stats?
    /// Whose they are: another account that signs in here isn't shown them.
    @ObservationIgnored private weak var client: OneNASClient?

    /// The number beside a page, as this account wants it. 0 is none.
    func count(_ page: Page, in session: Session) -> Int {
        guard let stats, client === session.client else { return 0 }
        return MenuView.count(page, stats, session.config?.ui)
    }

    /// Counts again. When there's no answer they stay as they were.
    func refresh(for session: Session) async {
        guard session.phase == .signedIn, session.config?.me.isLimited != true, let client = session.client else { return }
        do {
            let new = try await client.stats()
            guard client === session.client else { return }
            self.client = client
            stats = new
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {}
    }

    /// Keeps them fresh for the tab bar, once a minute as the web app does, as long as one of the
    /// tabs has a count.
    func follow(_ session: Session, tabs: [Page]) async {
        while tabs.contains(.review) || tabs.contains(.due), !Task.isCancelled {
            await refresh(for: session)
            try? await Task.sleep(for: .seconds(60))
        }
    }
}
