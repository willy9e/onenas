import SwiftUI

/// The front page, card for card the web app's Home: what's waiting in Review, what's coming up,
/// how the NAS is doing, what the add-ons have to say and what's new. A phone adds its own: where you
/// left off, your latest photos, and shortcuts to the sections that aren't tabs. Which cards show,
/// their order and the greeting are chosen in Settings, Home.
struct HomeView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var home: Loaded<Home> = .waiting
    @State private var round = Round()
    @State private var adding: Adding?
    @State private var prefs = Prefs.shared
    /// What each add-on last had to say. They're asked by themselves, beside the rest: one with a year of
    /// receipts to add up keeps nobody waiting.
    @State private var heard: [String: AddonCard] = [:]
    /// Off-site copies and clean-ups are on hold.
    @State private var hold: Changes.Hold?
    @State private var carryingOn = false
    /// The PDFs that wait for a password.
    @State private var locked: [LockedPdf] = []
    /// What takes the space, by sort of file. It can take the NAS a moment after files were added.
    @State private var space: [Insight.Analytics.Share] = []
    @State private var skipping = false
    /// Goes up when the add-ons, the hold and the locked PDFs are to be asked about again.
    @State private var asks = 0
    @State private var said: Said?
    /// What's gone on with from "Carry on".
    @State private var desk = GoingDesk()
    @State private var problem: String?

    struct Home {
        var due: [Due]
        var recent: [Item]
        var sidebar: Sidebar?
        var review: SuggestionGroups
        var drives: DriveHealth?
        var integrity: Integrity?
        var going: [LibGoing]
        var photos: [Shot]
    }

    /// Who's signed in: an account that isn't the owner's gets fewer cards, as on the web.
    private var me: Me? { session.config?.me }
    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }

    /// How far ahead "Coming up" looks, and what it leaves out: the same choices as its own page's.
    @AccountOption("due.days") private var dueDays: Int
    @AccountOption("due.hidden_sources") private var leftOut: [String]
    @AccountOption("addons.home_hidden") private var quietAddons: [String]
    /// The narrowest a shortcut may be: bigger type gets fewer across.
    @ScaledMetric(relativeTo: .subheadline) private var shortcutWidth: CGFloat = 150
    /// Room for the first letters of a file's name, whatever size the type is.
    @ScaledMetric(relativeTo: .caption) private var nameWidth: CGFloat = 64
    private let edge: CGFloat = 16
    private let gap: CGFloat = 14

    var body: some View {
        LoadedView(state: home, retry: loadAll) { home in
            let cards = prefs.shown.filter { has($0, home) }
            // Review leads the page while something waits, unless it was moved down among the cards. That goes by
            // the order that was chosen: a card that has nothing to show today is still above it.
            let leads = home.review.total > 0 && prefs.shown.first(where: gets) == .review
            ScrollView {
                VStack(alignment: .leading, spacing: gap) {
                    header.padding(.bottom, 6)
                    SetUpCard()
                    if let hold {
                        HoldNotice(hold: hold, busy: carryingOn, carryOn: carryOn) {
                            TextLink("See what changed", to: Page.activity.route, small: true)
                        }
                    }
                    if !locked.isEmpty { LockedPdfs.HomeNotice(files: locked, busy: skipping, skip: skipLocked) }
                    UpdatePieces.Out()
                    // As the web app lays it out: side by side once there's room (an iPhone on its
                    // side, a foldable's inner screen), with what's new running the full width.
                    FoldedCards(spacing: gap) {
                        ForEach(cards) { one in
                            if one == .review, leads {
                                ReviewLead(review: home.review).spansColumns()
                            } else {
                                card(for: one, home).spansColumns(one == .recent)
                            }
                        }
                    }
                    PageLink { HomeCardsView() } label: {
                        Label("Customize Home", systemImage: "slider.horizontal.3").font(.footnote.weight(.medium))
                            .padding(.horizontal, 16).frame(minHeight: 44).contentShape(Rectangle())
                    }
                    .frame(maxWidth: .infinity)
                    .accessibilityIdentifier("customizeHomeHere")
                }
                .padding(.horizontal, edge)
                .padding(.top, 4)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .pulledDown(itself: true) {
                // Who this is and what they chose first: which cards there are goes by it
                await session.refreshConfig()
                await loadAll()
            }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Home")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            // The page has its own heading; "Home" is still what the back button and VoiceOver call it.
            ToolbarItem(placement: .principal) { Color.clear.frame(width: 1, height: 1).accessibilityHidden(true) }
            if !prefs.isTab(.menu) {
                ToolbarItem(placement: .topBarLeading) {
                    NavigationLink(value: Page.menu.route) { Label(Page.menu.title, systemImage: Page.menu.icon) }
                        .accessibilityIdentifier("menu")
                }
            }
            if session.canEdit {            // an account that only looks has nothing to add
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Section("Add to \(session.config?.inbox ?? "your NAS")") { AddMenu(adding: $adding) }
                    } label: {
                        Label("Add", systemImage: "plus")
                    }
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                NavigationLink(value: Route.settings) { Label("Settings", systemImage: "gearshape") }
                    .accessibilityIdentifier("settings")
            }
        }
        .addSheets($adding, folder: nil)
        .opensGoing(desk)
        .said($said)
        .problem($problem)
        // Files approved in Review can take the NAS minutes, and Home may be back on the screen by then. A
        // folder's own page, opened from here, leaves word of what was done as it closes.
        .follows(.of(.review, session), by: String(dueDays), problem: $problem, said: $said) { await load() }
        .task(id: Beside(addons: addons, isOwners: me?.owner == true, mayEdit: me?.canEdit == true, asks: asks,
                         tellsSpace: !prefs.hidden.contains(.storage))) {
            async let held: Void = askAboutHold()
            async let waiting: Void = askAboutLocked()
            async let taken: Void = askAboutSpace()
            await askAddons()
            await held
            await waiting
            await taken
        }
    }

    // ---------------------------------------------------------------- the heading

    private var header: some View {
        HStack(spacing: 12) {
            Mark(size: 44)
            VStack(alignment: .leading, spacing: 1) {
                Text(prefs.greeting ? Self.greeting() : "OneNAS")
                    .font(.title2.weight(.bold))
                    .foregroundStyle(Theme.ink)
                Text(prefs.greeting ? Date.now.formatted(.dateTime.weekday(.wide).month(.wide).day()) : session.shortAddress)
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    /// The web app's greeting, by the hour: the small hours still count as the evening.
    nonisolated static func greeting(at date: Date = .now, calendar: Calendar = .current) -> String {
        switch calendar.component(.hour, from: date) {
        case 5..<12: "Good morning"
        case 12..<18: "Good afternoon"
        default: "Good evening"
        }
    }

    // ---------------------------------------------------------------- the cards

    /// The web's cards say so when they're empty. The phone's own just step aside, and the add-ons' do in
    /// both.
    private func has(_ card: HomeCard, _ home: Home) -> Bool {
        switch card {
        case .review: Page.review.isOpen(to: me)
        case .due: Page.due.isOpen(to: me)
        case .going: !home.going.isEmpty && Page.library.isOffered(by: session.config)
        case .photos: !photos(in: home).isEmpty
        case .shortcuts: !shortcuts.isEmpty
        case .recent: prefs.recent > 0
        case .storage: home.sidebar != nil
        case .addons: !addonCards.isEmpty
        }
    }

    /// Whether this account gets the card at all, whatever is in it today.
    private func gets(_ card: HomeCard) -> Bool {
        switch card {
        case .review: Page.review.isOpen(to: me)
        case .due: Page.due.isOpen(to: me)
        case .going: Page.library.isOffered(by: session.config)
        case .photos: Page.photos.isOpen(to: me)
        case .recent: prefs.recent > 0
        case .storage: me?.isLimited != true
        case .shortcuts, .addons: true
        }
    }

    /// The add-ons to ask for a card. They share one place among Home's cards, so they're moved and hidden
    /// together; each by itself is left out in the account's options. None are asked while it's hidden.
    private var addons: [String] {
        prefs.hidden.contains(.addons) ? [] : AddonCard.wanted(on: session.config, hiding: quietAddons)
    }

    private var addonCards: [AddonCard] { addons.compactMap { heard[$0] } }

    /// The pages chosen as shortcuts, less the tabs and the ones that already have a card here.
    private var shortcuts: [Page] { prefs.chosen.filter { ShortcutsView.aside($0, prefs, session.config) == nil } }

    @ViewBuilder
    private func card(for card: HomeCard, _ home: Home) -> some View {
        switch card {
        case .review: reviewCard(home.review)
        case .due: dueCard(home.due)
        case .going: goingCard(home.going)
        case .photos: photosCard(photos(in: home))
        case .shortcuts: shortcutsCard
        case .recent: recentCard(Array(home.recent.filter { !mode.leavesOut($0.sensitive) }.prefix(prefs.recent)))
        case .storage:
            if let side = home.sidebar {
                StorageCard(side: side, drives: home.drives, integrity: home.integrity, space: space, leads: Page.status.isOpen(to: me))
            }
        case .addons:
            // Each is a card of its own, and takes its own column where there are several
            ForEach(addonCards) { AddonHomeCard(card: $0, me: me) }
        }
    }

    private func reviewCard(_ review: SuggestionGroups) -> some View {
        TitledCard(title: "Review", to: Page.review.route) {
            if review.total > 0 {
                NavigationLink(value: Page.review.route) {
                    BigNumber(value: review.total.formatted(),
                              words: review.total == 1 ? "filing suggestion waiting" : "filing suggestions waiting")
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                    .accessibilityElement(children: .combine)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("reviewCount")
                let groups = Array(review.groups.prefix(3))
                if !groups.isEmpty {
                    VStack(spacing: 0) {
                        ForEach(groups, id: \.self) { group in
                            CardDivider()
                            // A folder's row opens what's waiting for that folder, as on the web
                            NavigationLink(value: Route.reviewGroup(group.key ?? "")) {
                                // With very large text the folder and the count can't share a line
                                // without the folder losing its middle: then one goes under the other
                                let stacked = typeSize.isAccessibilitySize
                                let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2)) : AnyLayout(HStackLayout(spacing: 10))
                                layout {
                                    Text(group.key?.isEmpty == false ? group.key! : "(top folder)")
                                        .font(.subheadline).foregroundStyle(Theme.ink).lineLimit(stacked ? 3 : 1).truncationMode(.middle)
                                        .multilineTextAlignment(.leading)
                                    if !stacked { Spacer(minLength: 6) }
                                    Text(Self.sure(group)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1).layoutPriority(1)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.vertical, 9)
                                .frame(minHeight: 44)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.bottom, -10)
                }
            } else {
                CardEmpty(icon: "tray", text: "All caught up. New files get a suggestion as the AI reads them.")
            }
        }
    }

    /// "12 · 86% sure"
    nonisolated static func sure(_ group: SuggestionGroup) -> String {
        guard let conf = group.avgConf else { return group.n.formatted() }
        return "\(group.n.formatted()) · \(Int((conf * 100).rounded()))% sure"
    }

    private func dueCard(_ all: [Due]) -> some View {
        let due = all.filter { !leftOut.contains($0.source) }
        return TitledCard(title: "Coming up", to: Page.due.route) {
            if due.isEmpty {
                CardEmpty(icon: "calendar", text: "Nothing in the next \(dueDays) days.")
            } else {
                let rows = Array(due.prefix(4))
                VStack(spacing: 0) {
                    ForEach(rows, id: \.self) { one in
                        if one != rows.first { CardDivider(inset: 56) }
                        DueLink(due: one) { DueRow(due: one).padding(.vertical, 8).contentShape(Rectangle()) }
                    }
                }
                .padding(.vertical, -8)
            }
        }
    }

    private func goingCard(_ going: [LibGoing]) -> some View {
        TitledCard(title: "Carry on", to: Page.library.route) { GoingShelf(going: going, desk: desk) }
    }

    /// The newest dozen. The NAS sends none that this account hides: this is for one that has only
    /// just come to hide them.
    private func photos(in home: Home) -> [Shot] { Array(home.photos.filter { !mode.leavesOut($0.sensitive) }.prefix(12)) }

    private func photosCard(_ photos: [Shot]) -> some View {
        TitledCard(title: "Recent photos", to: Page.photos.route) {
            Strip(bleed: 16) {
                ForEach(photos) { shot in
                    NavigationLink(value: Page.photos.route) {
                        PhotoTile(url: shot.thumb, veiled: mode.veils(shot.sensitive), tapShows: false, corner: 10)
                            .frame(width: 96, height: 96)
                    }
                    .buttonStyle(.plain)
                }
            }
            // A dozen pictures that all open Photos, as the card's name does: one stop for VoiceOver, not thirteen
            .accessibilityHidden(true)
        }
    }

    private var shortcutsCard: some View {
        TitledCard(title: "Shortcuts") {
            TileGrid(least: shortcutWidth, spacing: 10) {
                ForEach(shortcuts) { page in
                    NavigationLink(value: page.route) {
                        HStack(spacing: 10) {
                            Image(systemName: page.icon).font(.body.weight(.medium)).foregroundStyle(Theme.shared.accent).iconColumn(24)
                                .accessibilityHidden(true)
                            Text(page.title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                                .lineLimit(2).multilineTextAlignment(.leading)
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .frame(maxWidth: .infinity, minHeight: 46, maxHeight: .infinity, alignment: .leading)
                        .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("shortcut-\(page.rawValue)")
                }
            }
        }
    }

    private func recentCard(_ items: [Item]) -> some View {
        // Three across an iPhone held upright, and two with very large type
        let least = min(150, max(96, nameWidth))
        return TitledCard(title: "Recently added", to: Route.search(SearchQuery(sort: .newest))) {
            if items.isEmpty {
                CardEmpty(icon: "folder", text: "Nothing indexed yet. OneNAS looks for new files every few minutes.")
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: least), spacing: 10, alignment: .top)], spacing: 12) {
                    ForEach(items) { item in
                        NavigationLink(value: Route.item(item)) {
                            VStack(alignment: .leading, spacing: 6) {
                                ItemThumb(item: item, size: nil)
                                Text(item.displayName).font(.caption).foregroundStyle(Theme.ink)
                                    .lineLimit(typeSize.isAccessibilitySize ? 3 : 1).multilineTextAlignment(.leading)
                            }
                            .contentShape(Rectangle())
                            .accessibilityElement(children: .combine)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- loading

    /// The cards, and with them what stands beside them. That isn't waited for.
    private func loadAll() async {
        asks += 1
        await load()
    }

    /// What decides which add-ons are asked, whether the hold and the locked PDFs are, and that all of
    /// them are asked again.
    private struct Beside: Equatable {
        var addons: [String]
        var isOwners: Bool
        var mayEdit: Bool
        var asks: Int
        var tellsSpace: Bool
    }

    /// Asks the add-ons, all at once, and shows each one's card as it comes. One that doesn't answer keeps
    /// the card it had.
    private func askAddons() async {
        let wanted = addons
        guard !wanted.isEmpty, await session.isBack(), let client = session.client else { return }
        await withTaskGroup(of: (id: String, answer: Result<AddonCard?, any Error>).self) { group in
            for id in wanted {
                group.addTask {
                    do { return (id, .success(try await client.homeCard(of: id))) } catch { return (id, .failure(error)) }
                }
            }
            for await one in group {
                // Asked again since, or somebody else's by now
                guard !Task.isCancelled, session.client === client else { return }
                switch one.answer {
                case .success(let card): heard[one.id] = card
                case .failure(APIError.notSignedIn): session.ended(for: client)
                case .failure: break
                }
            }
        }
    }

    /// Asks whether off-site copies and clean-ups are on hold. The NAS tells only the owner to begin with.
    private func askAboutHold() async {
        guard me?.owner == true, await session.isBack(), let client = session.client else { return }
        let mine = asks
        do {
            let now = try await client.holdOnChanges()
            guard !Task.isCancelled, mine == asks, session.client === client else { return }
            hold = now
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {
            // It isn't known to be over, so what's said about it stays
        }
    }

    /// Asks what takes the space, which the NAS tells its owner.
    private func askAboutSpace() async {
        guard me?.owner == true, !prefs.hidden.contains(.storage) else { return space = [] }
        guard await session.isBack(), let client = session.client else { return }
        let mine = asks
        do {
            let now = try await client.analytics().shares
            guard !Task.isCancelled, mine == asks, session.client === client else { return }
            withAnimation(space.isEmpty ? .easeOut(duration: 0.2) : nil) { space = now }
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {
            // What was known before stays
        }
    }

    private func carryOn() {
        carryingOn = true
        Task {
            var isOff = false
            problem = await session.attempt {
                try await $0.holdChanges(false)
                isOff = true
            }
            if isOff {
                hold = nil
                said = Said("Carrying on")
            }
            carryingOn = false
            // Also after a no: it may have been taken off hold somewhere else
            asks += 1
        }
    }

    /// Asks which PDFs wait for a password, for an account that may change files. An older OneNAS doesn't
    /// ask for passwords, and has no such list.
    private func askAboutLocked() async {
        guard me?.canEdit == true else { return locked = [] }
        guard await session.isBack(), let client = session.client else { return }
        let mine = asks
        do {
            let now = try await client.lockedPdfs()
            guard !Task.isCancelled, mine == asks, session.client === client else { return }
            locked = now
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch APIError.notFound {
            locked = []
        } catch {
            // None has been settled that's known of, so what's said about them stays
        }
    }

    private func skipLocked() {
        skipping = true
        Task {
            var skipped: Int?
            problem = await session.attempt { skipped = try await $0.skipLockedPdfs() }
            if let skipped {
                locked = []
                said = Said(LockedPdfs.skipped(skipped))
            }
            skipping = false
            asks += 1
        }
    }

    /// As the web app loads its Home: the cards ask separately, and one that gets no answer shows
    /// its empty state. Only the newest files have to come back, which every account may ask for:
    /// without them the NAS isn't answering at all. What this account isn't given isn't asked for.
    private func load() async {
        let days = dueDays
        // A card that's switched off isn't asked for
        let hidden = prefs.hidden
        await session.load($home, round: $round) { c in
            // Read in here: when the app was opened without the NAS, who this is comes in as the
            // NAS is found again, which `load` waits for first
            let feed = PhotoFeed(session.config)
            // With neither chosen, Photos shows Immich's where there is one. This card makes do with the
            // NAS's own folders when Immich doesn't answer.
            let either = feed.source == "both"
            let me = me
            async let recent = c.recent(limit: 30)
            async let due = Self.unless(!Page.due.isOpen(to: me)) { try await c.deadlines(days: days, past: 0) }
            async let groups = Self.unless(!Page.review.isOpen(to: me)) { try await Self.waiting(from: c) }
            async let side = Self.unless(me?.isLimited == true) { try await c.sidebar() }
            async let drives = Self.unless(me?.owner == false) { try await c.drives() }
            async let integrity = Self.unless(me?.owner == false) { try await c.integrity() }
            async let library = Self.unless(hidden.contains(.going)) { try await c.library() }
            async let photos = Self.unless(!Page.photos.isOpen(to: me) || hidden.contains(.photos)) { await Self.photos(from: c, feed, orItsOwn: either) }
            let home = try await Home(due: due ?? [], recent: recent, sidebar: side, review: groups ?? SuggestionGroups(total: 0, groups: []),
                                      drives: drives, integrity: integrity, going: library?.going ?? [], photos: photos ?? [])
            // Left part-way (another tab, a card tapped): the cards that hadn't answered would
            // read as empty. A load that was cut short changes nothing.
            try Task.checkCancellation()
            return home
        }
        // Not after a load that found nobody there: that would only be asked again. It goes on by
        // itself, so Home can be left, and pulled down, without waiting for a big file.
        if !session.away { Offline.shared.refreshNowAndThen(for: session) }
    }

    /// What a request brought back, or nothing when it failed or wasn't made.
    private nonisolated static func unless<T: Sendable>(_ skip: Bool, _ ask: @Sendable () async throws -> T) async -> T? {
        skip ? nil : try? await ask()
    }

    /// What waits for a yes, as far as this account is shown it. Up to 0.23.17 the NAS counts the files in other
    /// people's own folders too, and names where they'd go, while its list leaves them out: then Review has nothing
    /// for what Home says is waiting. It's counted from the list there, when that has all of it.
    nonisolated static func waiting(from c: OneNASClient) async throws -> SuggestionGroups {
        let counted = try await c.suggestionGroups(), most = 200
        // Only a newer one says how many match
        guard counted.matching == nil, counted.total > 0, let rows = try? await c.suggestions(limit: most), rows.count < most else { return counted }
        return counted.kept(to: rows.filter { $0.status == "pending" })
    }

    /// The newest photos, asked for as Photos asks for its first page, so no picture stands here that
    /// isn't there. Immich gets a few seconds: with its machine off the NAS waits half a minute on it,
    /// and Home shouldn't sit on its spinner for one card. `orItsOwn` then takes the pictures among the
    /// NAS's own files.
    nonisolated static func photos(from c: OneNASClient, _ feed: PhotoFeed, orItsOwn: Bool) async -> [Shot] {
        var feed = feed
        if !feed.nas {
            // The NAS answers at once, with an error, when Immich refuses it: that falls back as a slow one does
            let asked = feed
            if let page = try? await Session.within(4, { try await Self.newest(from: c, asked) }) { return page }
            guard orItsOwn else { return [] }
            feed.nas = true
        }
        return (try? await newest(from: c, feed)) ?? []
    }

    /// How many pages Home asks for at most, to find one with photos on it.
    nonisolated static let pagesTried = 10

    /// The first page that has anything on it. One can come with nothing to show and still name the
    /// next: all of it left out by this account's options, or, right after a big copy from a phone,
    /// all of it the short videos of Live Photos, which are no pictures of their own. Photos asks on
    /// by itself then, and so does Home: for the page the NAS names, so nothing is skipped or comes
    /// twice, and not for ever, since every other card waits for this one.
    nonisolated static func newest(from c: OneNASClient, _ feed: PhotoFeed) async throws -> [Shot] {
        var page = 1
        for _ in 0..<pagesTried {
            let got = try await c.shots(feed, page: page)
            // A next page that isn't further on would go round for ever: that's the end, as in Photos
            guard got.shots.isEmpty, let next = got.next, next > page else { return got.shots }
            page = next
        }
        return []
    }
}

// MARK: - The pieces

/// What's waiting for a yes, across the top of Home in the person's color, as on the web. It's an ordinary
/// card again once Review is moved down among Home's cards.
private struct ReviewLead: View {
    var review: SuggestionGroups
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var width: CGFloat = 0

    var body: some View {
        let theme = Theme.shared, one = review.total == 1
        // Side by side where there's room for both, as on the web
        let layout = width > 560 && !typeSize.isAccessibilitySize ? AnyLayout(HStackLayout(alignment: .center, spacing: 28))
                                                                  : AnyLayout(VStackLayout(alignment: .leading, spacing: 14))
        layout {
            VStack(alignment: .leading, spacing: 6) {
                Text("\(review.total.formatted()) \(one ? "file is" : "files are") waiting for your yes")
                    .font(.title2.weight(.bold))
                    .accessibilityAddTraits(.isHeader)
                Text("OneNAS worked out where \(one ? "it belongs" : "they belong"). Nothing moves until you approve it.")
                    .font(.subheadline)
                NavigationLink(value: Page.review.route) {
                    Text("Review \(one ? "it" : "them")").font(.body.weight(.semibold))
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 20).padding(.vertical, 8).frame(minHeight: 44)
                        .foregroundStyle(theme.fill)
                        .background(theme.accentInk, in: Capsule())
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .padding(.top, 8)
                .accessibilityIdentifier("reviewCount")
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            VStack(spacing: 0) {
                let groups = Array(review.groups.prefix(4))
                ForEach(groups, id: \.self) { group in
                    if group != groups.first { theme.accentInk.opacity(0.25).frame(height: 1) }
                    NavigationLink(value: Route.reviewGroup(group.key ?? "")) {
                        // With very large text one goes under the other, as on the ordinary card
                        let stacked = typeSize.isAccessibilitySize
                        let row = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2)) : AnyLayout(HStackLayout(spacing: 12))
                        row {
                            Text(group.key?.isEmpty == false ? group.key! : "(top folder)")
                                .lineLimit(stacked ? 3 : 1).truncationMode(.middle).multilineTextAlignment(.leading)
                            if !stacked { Spacer(minLength: 0) }
                            Text(group.n.formatted()).fontWeight(.semibold).monospacedDigit().lineLimit(1).layoutPriority(1)
                        }
                        .font(.subheadline)
                        .padding(.vertical, stacked ? 9 : 0)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            .frame(maxWidth: .infinity)
        }
        .foregroundStyle(theme.accentInk)
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(theme.fill, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }
}

/// The room each sort of file takes, as a bar for each: the web's.
private struct SpaceBars: View {
    var shares: [Insight.Analytics.Share]
    @Environment(\.dynamicTypeSize) private var typeSize
    private let tallest: CGFloat = 92

    var body: some View {
        let most = Double(shares.map(\.bytes).max() ?? 0)
        Group {
            if typeSize.isAccessibilitySize {
                // Five words side by side are too many for letters this large
                VStack(spacing: 8) {
                    ForEach(shares) { one in
                        HStack {
                            Text(one.label).foregroundStyle(Theme.muted)
                            Spacer(minLength: 8)
                            Text(Self.size(one.bytes)).foregroundStyle(Theme.ink).monospacedDigit()
                        }
                    }
                }
                .font(.footnote)
            } else {
                HStack(alignment: .bottom, spacing: 10) {
                    ForEach(shares) { one in
                        VStack(spacing: 6) {
                            Text(Self.size(one.bytes)).fontWeight(.medium).foregroundStyle(Theme.ink).monospacedDigit()
                            UnevenRoundedRectangle(topLeadingRadius: 10, bottomLeadingRadius: 4, bottomTrailingRadius: 4, topTrailingRadius: 10, style: .continuous)
                                .fill(Theme.shared.fill)
                                .frame(maxWidth: 56)
                                // The least there is still shows; none at all doesn't
                                .frame(height: one.bytes > 0 && most > 0 ? max(4, tallest * Double(one.bytes) / most) : 0)
                            Text(one.label).foregroundStyle(Theme.muted)
                        }
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                        .frame(maxWidth: .infinity)
                    }
                }
                .font(.caption2)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Space by kind of file: " + shares.map { "\($0.label) \(Self.size($0.bytes))" }.joined(separator: ", "))
        .accessibilityIdentifier("spaceBars")
    }

    /// "731 KB", not "731.2 KB": a bar is narrow. "7.8 MB" stays.
    nonisolated static func size(_ bytes: Int64) -> String {
        (Words.size(bytes) ?? "").replacing(/(\d{3,})\.\d+/) { $0.1 }
    }
}

/// How full the NAS is, whether it's backed up, and how its drives and files are. Leads to Status,
/// for the owner, whose page that is.
private struct StorageCard: View {
    var side: Sidebar
    var drives: DriveHealth?
    var integrity: Integrity?
    var space: [Insight.Analytics.Share] = []
    var leads = true

    private var ailing: Int { drives?.drives.filter { $0.status != "ok" }.count ?? 0 }
    private var damaged: Int { integrity?.issues.count ?? 0 }

    var body: some View {
        TitledCard(title: "Storage & backups", to: leads ? Page.status.route : nil, warn: ailing > 0 || damaged > 0) {
            VStack(alignment: .leading, spacing: 12) {
                if !space.isEmpty { SpaceBars(shares: space).padding(.bottom, 4) }
                if let disk = side.disk, disk.total > 0 {
                    VStack(spacing: 7) {
                        HStack {
                            Text("Storage").font(.footnote.weight(.medium)).foregroundStyle(Theme.ink)
                            Spacer(minLength: 8)
                            Text("\(Words.size(disk.used) ?? "") of \(Words.size(disk.total) ?? "")").font(.footnote).foregroundStyle(Theme.muted)
                        }
                        Meter(share: Double(disk.used) / Double(disk.total))
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("Storage: \(Words.size(disk.used) ?? "") used of \(Words.size(disk.total) ?? "")")
                }
                line(side.backup.isBad ? "icloud.slash" : "icloud") {
                    Text(side.backup.label).foregroundStyle(side.backup.isBad ? Theme.warn : Theme.ink)
                    Spacer(minLength: 6)
                    if let check = side.backup.verified {
                        if check.ok { Chip(text: "restore checked") } else { ToneChip(text: "restore check failed", tone: .over) }
                    }
                }
                if let drives, !drives.drives.isEmpty {
                    line("internaldrive") {
                        if ailing > 0 {
                            Text(ailing == 1 ? "1 drive needs attention" : "\(ailing) drives need attention")
                                .fontWeight(.semibold).foregroundStyle(Theme.warn)
                        } else {
                            Text(drives.drives.count == 1 ? "1 drive healthy" : "\(drives.drives.count) drives healthy").foregroundStyle(Theme.ink)
                        }
                        Spacer(minLength: 0)
                    }
                } else if let note = drives?.note, !note.isEmpty {
                    line("internaldrive") { Text(note).foregroundStyle(Theme.muted); Spacer(minLength: 0) }
                }
                if damaged > 0 {
                    line("exclamationmark.shield") {
                        Text(Integrity.found(integrity?.issues ?? []))
                            .fontWeight(.semibold).foregroundStyle(Theme.warn)
                        Spacer(minLength: 0)
                    }
                }
            }
        }
        .accessibilityIdentifier("storageCard")
    }

    private func line(_ icon: String, @ViewBuilder _ words: () -> some View) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon).font(.subheadline).foregroundStyle(Theme.muted).iconColumn(22).accessibilityHidden(true)
            words()
        }
        .font(.footnote)
        .accessibilityElement(children: .combine)
    }
}
