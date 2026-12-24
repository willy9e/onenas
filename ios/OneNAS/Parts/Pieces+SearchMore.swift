import SwiftUI

// What the Search page has beside its results: what narrows a search, the pages that words lead to,
// and the searches that were kept.

extension SearchQuery.Sort: OptionValue {}

extension SearchWays {
    /// As the account that's signed in chose.
    @MainActor init(_ options: some OptionsKeeper) {
        self.init(sort: options.option("search.sort"), limit: options.option("search.limit"),
                  exact: options.option("search.mode", as: String.self) == "exact",
                  withoutKinds: options.option("search.exclude_kinds"), withoutCategories: options.option("search.exclude_categories"))
    }
}

// MARK: - What narrows a search

/// One thing a search is narrowed by, as the chip that says so and takes it off: the web's chips
/// over its results, in its order.
enum Narrowing: Hashable {
    /// Several people at once, who can only be taken off together here.
    case people
    case value(SearchFilter, String)
    /// The first and the last day of one year are a single chip, as they're a single tap to pick.
    case year(Int)
    case ending, from, to, least, most
    /// Only the words as they were typed.
    case exact

    static func all(in search: FullSearch) -> [Narrowing] {
        var all = SearchFilter.allCases.flatMap { filter in filter.values(in: search.base).map { Narrowing.value(filter, $0) } }
        if search.isAboutSeveral { all.insert(.people, at: 0) }
        if !search.ext.isEmpty { all.append(.ending) }
        if let year = search.year {
            all.append(.year(year))
        } else {
            if !search.from.isEmpty { all.append(.from) }
            if !search.to.isEmpty { all.append(.to) }
        }
        if !search.least.isEmpty { all.append(.least) }
        if !search.most.isEmpty { all.append(.most) }
        if search.exact, !search.text.isEmpty { all.append(.exact) }
        return all
    }

    /// The web's words for it: "From Acme", "#bills", "≥ 5 MB".
    func words(in search: FullSearch) -> String {
        switch self {
        case .people: SearchWords.photosOfSeveral
        case .value(let filter, let value): filter.chip(value, in: search.base)
        case .year(let year): String(year)
        case .ending: ".\(search.ext.drop { $0 == "." })"
        case .from: "From \(Self.day(search.from))"
        case .to: "To \(Self.day(search.to))"
        case .least: "≥ \(Self.size(search.least)) MB"
        case .most: "≤ \(Self.size(search.most)) MB"
        case .exact: "Exact words"
        }
    }

    /// The same for the ear, where a sign or a dot says little.
    func spoken(in search: FullSearch) -> String {
        switch self {
        case .value(.tag, let tag): "Tag \(tag)"
        case .ending: "Files ending in \(search.ext.drop { $0 == "." })"
        case .least: "At least \(Self.size(search.least)) MB"
        case .most: "At most \(Self.size(search.most)) MB"
        default: words(in: search)
        }
    }

    func takeOff(_ search: inout FullSearch) {
        switch self {
        case .people: search.also["person"] = nil
        case .value(let filter, let value): filter.remove(value, from: &search.base)
        case .year: search.year = nil
        case .ending: search.ext = ""
        case .from: search.from = ""
        case .to: search.to = ""
        case .least: search.least = ""
        case .most: search.most = ""
        case .exact: search.exact = false
        }
    }

    /// The web's "Clear all": the words stay, in the account's usual order.
    static func cleared(_ search: FullSearch) -> FullSearch { FullSearch(SearchQuery(text: search.text)) }

    private static func day(_ text: String) -> String { Dates.day(text)?.asDay ?? text }

    /// An amount of megabytes in this iPhone's way of writing numbers. The NAS has it with a point.
    static func size(_ mb: String, locale: Locale = .current) -> String {
        Double(mb).map { $0.formatted(.number.grouping(.never).precision(.fractionLength(0...3)).locale(locale)) } ?? mb
    }

    /// What was typed for a file's ending, as the NAS takes one: it goes by what's after the last dot,
    /// so "*.pdf" and "tar.gz" are "pdf" and "gz". Nil for more than one: it looks for one at a time.
    static func ending(typed: String) -> String? {
        let words = typed.lowercased().split { $0.isWhitespace || ",;".contains($0) }
        guard words.count < 2 else { return nil }
        return words.first?.split(separator: ".").last?.trimmingCharacters(in: CharacterSet(charactersIn: "*")) ?? ""
    }

    /// The folder that's meant by what was typed. The NAS minds capitals, and people don't.
    static func folder(typed: String, among folders: [String]) -> String {
        let typed = typed.trimmingCharacters(in: CharacterSet(charactersIn: "/ "))
        guard !typed.isEmpty, !folders.contains(typed) else { return typed }
        return folders.first { $0.caseInsensitiveCompare(typed) == .orderedSame } ?? typed
    }

    /// What was typed for a size, as the NAS takes one. Nil when it isn't an amount: the NAS has no
    /// answer at all to one it can't read.
    static func size(typed: String, locale: Locale = .current) -> String? {
        guard !typed.trimmingCharacters(in: .whitespaces).isEmpty else { return "" }
        guard let mb = DetailsEditor.amount(typed, locale: locale), !mb.hasPrefix("-") else { return nil }
        return mb
    }
}

// MARK: - Pages that words lead to

/// A page of the app that what's typed in the search field leads to: the web's palette, which finds
/// pages, settings and what can be done by a word or two.
struct GoTo: Identifiable {
    enum Place {
        case route(Route)
        /// A part of the NAS's settings, which has no route of its own.
        case setting(SettingPlace)
    }

    var id: String
    var icon: String
    var words: String
    /// Where it is, when it isn't one of the menu's pages: "Settings › Connections".
    var path: String?
    var place: Place
    /// What else it's looked for by, besides its name.
    var also = ""

    /// What the web's palette calls what's done on a page, and other names people have for it.
    private static let also: [String: String] = [
        "cleanup": "clean up", "moves": "review undo", "importing": "google takeout icloud", "apps": "docker containers",
        "activity": "what changed this week", "tasks": "look for new files now", "offline": "offline", "settings": "dark light mode options",
        "files": "browse folders", "trash": "deleted", "pools": "raid", "dupes": "duplicate files",
        "updates": "check for new version", "backups": "back up onenas now", "drives": "disks volumes", "sessions": "sign out devices",
        "twofa": "2fa two-factor", "aiaddon": "ollama", "alerts": "notifications",
    ]

    /// The best few for what's typed so far, by what this account gets on this NAS. Every word typed
    /// has to begin one of a page's own: "free up" and "undo" find one, "invoice" finds none.
    @MainActor static func find(_ typed: String, for config: ServerConfig?, most: Int = 3) -> [GoTo] {
        let asked = split(typed)
        guard asked.reduce(0, { $0 + $1.count }) > 1 else { return [] }
        func fits(_ text: String) -> Bool {
            let there = split(text)
            return asked.allSatisfy { word in there.contains { $0.hasPrefix(word) } }
        }
        // By name first, the menu's pages before the settings: then by what else they're known by
        let all = places(for: config, naming: asked)
        let named = all.filter { fits($0.words) }
        let known = all.filter { one in !named.contains { $0.id == one.id } && fits("\(one.words) \(one.also)") }
        return Array((named + known).prefix(most))
    }

    private static func split(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }

    @MainActor private static func places(for config: ServerConfig?, naming asked: [String]) -> [GoTo] {
        // One that the account took out of its menu isn't offered here either, as on the web
        let hidden = config?.ui?["menu.hidden"]?.words ?? []
        let pages = Page.allCases.filter { $0.isOffered(by: config) && !hidden.contains($0.menuName) }
        var all = pages.map { page in
            GoTo(id: "page \(page.rawValue)", icon: page.icon, words: page.title, place: .route(page.route), also: also[page.rawValue] ?? "")
        }
        // The NAS's settings are its owner's
        if let config, config.me.owner {
            for hit in SettingHit.all where hit.rank == 1 && hit.addon.map(config.has(addon:)) != false {
                let place: Place = switch hit.place {
                case .web(let web): .route(.web(route: web.page, title: web.heading ?? web.title))
                default: .setting(hit.place)
                }
                // "Connections › Alerts" is Alerts, under Connections
                let over = hit.path.components(separatedBy: " › ").dropLast()
                all.append(GoTo(id: "setting \(hit.id)", icon: hit.icon, words: hit.label, path: (["Settings"] + over).joined(separator: " › "),
                                place: place, also: "settings \(also[hit.id] ?? "")"))
            }
        }
        // A page's options are looked for by that word: "photos" by itself is Photos
        if asked.contains(where: { $0.count > 2 && "options".hasPrefix($0) }) {
            all += Options.sections.filter { $0.isOffered(by: config) }.map {
                GoTo(id: "options \($0.id)", icon: $0.icon, words: $0.heading, path: "Settings", place: .route(.options($0.id)), also: "options")
            }
        }
        return all.reduce(into: []) { list, one in
            // Add-ons is one of the menu's pages and of the settings
            if !list.contains(where: { $0.words == one.words && $0.icon == one.icon }) { list.append(one) }
        }
    }
}

/// The page of the NAS's settings that was found by a word.
private struct FoundSetting: View {
    var place: SettingPlace

    var body: some View {
        switch place {
        case .part(let part): SettingsForm(part: part)
        case .security: SecurityView()
        case .password: PasswordView()
        case .accounts: AccountsView()
        case .links: LinksView()
        case .uploads: UploadLinksView()
        case .phones: PhonesView()
        case .addons: AddonsView()
        case .page(let page): PageView(page: page)
        // One that isn't known here is found again on the settings' own page. (A page of the web
        // app's is a route, and never comes here.)
        default: NASSettingsView()
        }
    }
}

/// The way to a page that was found by a word.
struct GoToLink<Label: View>: View {
    var place: GoTo.Place
    @ViewBuilder var label: Label

    var body: some View {
        switch place {
        case .route(let route): NavigationLink(value: route) { label }
        case .setting(let setting): PageLink { FoundSetting(place: setting) } label: { label }
        }
    }
}

// MARK: - Searches that were kept

extension SavedSearch {
    /// The NAS doesn't mind who's in a photo when it looks for what's new: it would send an alert for
    /// every other new file too. One that was turned on elsewhere can be turned off.
    var canAlert: Bool { watch || !search.isAboutPeople }

    /// What its bell does.
    var bell: (words: String, icon: String) { watch ? ("Stop alerts for new matches", "bell.slash") : ("Alert me when something new matches", "bell") }
}

extension OneNASClient {
    /// Has alerts sent for a search from now on, or no more of them, and says what comes of it.
    func ring(_ one: SavedSearch, owner: Bool) async throws -> Said {
        try await watch(saved: one.id, on: !one.watch)
        // An alert needs somewhere to go to. Not knowing whether there is one is no reason to say so.
        let sends = one.watch ? nil : try? await sendsAlerts()
        return SavedSearchesCard.said(on: !one.watch, name: one.name, sends: sends, owner: owner)
    }
}

/// The web's "Saved searches", which it has in its menu: each opens as a page of its own. Who may
/// change files may also have one send an alert when something new matches, and delete it.
struct SavedSearchesCard: View {
    @Environment(Session.self) private var session
    var saved: [SavedSearch]
    @Binding var said: Said?
    @Binding var problem: String?
    /// One was changed: the list is read again.
    var changed: () async -> Void
    @State private var deleting: SavedSearch?
    /// What the NAS is asked to change right now, which can't be changed again until it has answered.
    @State private var busy: Set<Int> = []

    var body: some View {
        TitledCard(title: "Saved searches") {
            if saved.isEmpty {
                Text("Save a search to pin it here.").font(.subheadline).foregroundStyle(Theme.muted)
            } else {
                VStack(spacing: 0) {
                    ForEach(saved) { one in
                        row(one)
                        if one.id != saved.last?.id { CardDivider(inset: 34).padding(.trailing, -16) }
                    }
                }
                // The rows bring room of their own
                .padding(.vertical, -6)
            }
        }
    }

    private func row(_ one: SavedSearch) -> some View {
        HStack(spacing: 0) {
            NavigationLink(value: Route.asking(one.search, name: one.name)) {
                HStack(spacing: 12) {
                    Image(systemName: "star").foregroundStyle(Theme.shared.accent).iconColumn(22).accessibilityHidden(true)
                    Text(one.name).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                    if one.watch {
                        Image(systemName: "bell.fill").font(.footnote).foregroundStyle(Theme.muted).accessibilityLabel("Sends alerts")
                    }
                    Spacer(minLength: 6)
                    if !session.canEdit { Chevron() }
                }
                .padding(.vertical, 6)
                .frame(minHeight: 48)
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            if session.canEdit { menu(one).padding(.trailing, -8) }
        }
        .disabled(busy.contains(one.id))
        .opacity(busy.contains(one.id) ? 0.45 : 1)
    }

    private func menu(_ one: SavedSearch) -> some View {
        Menu {
            if one.canAlert { Button(one.bell.words, systemImage: one.bell.icon) { Task { await watch(one) } } }
            Button("Delete", systemImage: "trash", role: .destructive) { deleting = one }.tint(.red)
        } label: {
            Image(systemName: "ellipsis")
                .font(.body.weight(.semibold))
                .foregroundStyle(Theme.muted)
                .frame(minWidth: 44, minHeight: 48)
                .contentShape(Rectangle())
        }
        .accessibilityLabel("More for \(one.name)")
        .confirmationDialog("Delete this saved search?", isPresented: $deleting.isAbout(one), titleVisibility: .visible) {
            Button("Delete", role: .destructive) { Task { await delete(one) } }
        } message: {
            // The list is the NAS's, not this account's
            Text("“\(one.name)” goes for the other accounts on this OneNAS too. No files are deleted.")
        }
    }

    private func watch(_ one: SavedSearch) async {
        var rung: Said?
        await change(one) { rung = try await $0.ring(one, owner: session.config?.me.owner == true) } then: { said = rung }
    }

    /// The web's words, with the way to where alerts are set up for the one who can.
    nonisolated static func said(on: Bool, name: String, sends: Bool?, owner: Bool) -> Said {
        guard on else { return Said("Alerts off for this search") }
        let words = "You'll get an alert when something new matches “\(name)”"
        guard sends == false else { return Said(words) }
        return owner ? Said("\(words). Turn on Alerts in Settings → Connections to get it", link: "Alerts", to: .setting("alerts"))
                     : Said("\(words), once the owner has turned on Alerts")
    }

    private func delete(_ one: SavedSearch) async {
        await change(one) { try await $0.deleteSaved(one.id) } then: { said = Said("Deleted “\(one.name)”") }
    }

    private func change(_ one: SavedSearch, _ work: (OneNASClient) async throws -> Void, then: () -> Void) async {
        busy.insert(one.id)
        var done = false
        if let failed = await session.attempt({ try await work($0); done = true }) { problem = failed }
        await changed()
        busy.remove(one.id)
        if done { then() }
    }
}

/// What a search is about to be kept as, waiting for its name.
enum Keeping: Identifiable {
    case search(FullSearch)
    /// An album that fills itself with what the search finds.
    case album(FullSearch, [String: String])

    var id: String {
        switch self {
        case .search: "search"
        case .album: "album"
        }
    }

    /// The web's questions.
    var question: String {
        switch self {
        case .search: "Name this search:"
        case .album: "Name this smart album:"
        }
    }

    var explains: String {
        switch self {
        case .search: "It goes under Saved searches, where the other accounts on this OneNAS see it too."
        case .album(let search, _):
            "An album that keeps itself up to date." + (search.losesSizeInAlbum ? " It can't go by size: files of any size will be in it." : "")
        }
    }
}

/// The box a name is typed in for a search that's kept.
struct KeepingBox: ViewModifier {
    @Binding var keeping: Keeping?
    @Binding var name: String
    var keep: (Keeping) -> Void

    func body(content: Content) -> some View {
        content.alert(keeping?.question ?? "", isPresented: Binding(get: { keeping != nil }, set: { if !$0 { keeping = nil } }), presenting: keeping) { what in
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Save") { keep(what) }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        } message: {
            Text($0.explains)
        }
    }
}
