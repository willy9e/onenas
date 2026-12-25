import SwiftUI

/// Search everything on the NAS, as the web app's search page does: suggestions while you type,
/// then how many files matched, how they're sorted, the filters with their counts, and the files.
/// It goes by the account's options for Search.
struct SearchView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router
    /// What the page was opened to list. The Search tab is opened for nothing yet.
    private var start: FullSearch?
    /// The name a saved search was kept under.
    private var named: String?
    @State private var text = ""
    @State private var query: FullSearch?
    /// The search that was showing when its words began to change: the next one keeps its filters.
    @State private var last: FullSearch?
    @State private var results: Loaded<SearchResult> = .waiting
    /// The search whose files are on screen.
    @State private var shown: Asked?
    /// A search on its way while the one before it is still on screen.
    @State private var fetching: Asked?
    /// What the NAS counted for each filter, and the search it counted them for: when that isn't
    /// the one showing (the page was left while the counts were out), they're asked for again.
    @State private var facets: Facets?
    @State private var countedFor: Asked?
    /// More of the list was asked for and couldn't be had: the end of the list says so.
    @State private var stalled = false
    @State private var offered: Suggestions?
    @State private var recent = RecentSearches.kept()
    /// The searches kept on the NAS. Nil until it has said, and for an account that isn't given them.
    @State private var saved: [SavedSearch]?
    /// How often they were asked for: only the latest answer counts.
    @State private var savedRound = 0
    /// What the NAS counts for all its files, for the page before a search and the filters it can
    /// start with.
    @State private var everything: Loaded<Facets> = .waiting
    @State private var counted: Date?
    /// How often the results were pulled down.
    @State private var pulls = 0
    @State private var picks = SearchPicks()
    /// The photos over the files, and the one that's looked at large.
    @State private var photos = FoundDesk()
    @State private var filtering: Filtering?
    /// Filters picked before there was a search: it opens once their sheet is gone.
    @State private var wanted: FullSearch?
    /// A search that's about to be kept, waiting for its name.
    @State private var keeping: FullSearch?
    /// A search that's becoming an album, and the album once it's made: it's opened, as on the web.
    @State private var saving: AlbumSheet?
    @State private var made: FileAlbum?
    @State private var name = ""
    @State private var said: Said?
    @State private var problem: String?
    @State private var prefs = Prefs.shared
    /// The search field has the keyboard.
    @FocusState private var typing: Bool
    @AccountOption("search.layout") private var layout: BrowseLayout
    @AccountOption("search.snippets") private var showsMatches: Bool
    @AccountOption("search.history") private var remembers: Bool
    @AccountOption("search.suggest") private var suggests: Bool
    @AccountOption("search.suggest_count") private var suggestsMost: Int
    private let edge: CGFloat = 16
    /// How far the strips run on past the column, out to the page's edges.
    @State private var bleed: CGFloat = 16
    private let gap: CGFloat = 14
    /// The least a File type tile is wide. It grows with the text, so that large text gets one
    /// tile to a line with its name whole, not two with the names cut to a few letters.
    @ScaledMetric(relativeTo: .subheadline) private var tile: CGFloat = 140
    /// The same for a file's picture in the grid, as in Files, and in the compact look.
    @ScaledMetric(relativeTo: .caption) private var pictureWidth: CGFloat = 104
    @ScaledMetric(relativeTo: .caption) private var compactWidth: CGFloat = 84

    /// A search, and what the account's options add to it: with either changed it's another one.
    private struct Asked: Hashable {
        var search: FullSearch
        var ways: SearchWays
    }

    /// What the sheet of filters is opened with.
    private struct Filtering: Identifiable {
        let id = UUID()
        var search: FullSearch
        var facets: Facets?
        /// There's no search yet for them to narrow, nor words for one: they make one by themselves.
        var opens = false
    }

    init(start: SearchQuery? = nil) { self.start = start.map { FullSearch($0) } }

    /// A search with all the web's page can ask for, under the name it was saved by when it has one.
    init(asking: FullSearch, named: String? = nil) { (start, self.named) = (asking, named) }

    private var ways: SearchWays { SearchWays(session) }
    private var asked: Asked? { query.map { Asked(search: $0, ways: ways) } }

    var body: some View {
        states
            // The Search tab keeps its field showing: iOS would tuck it under the title until the page
            // is pulled down, and a search page with nowhere to type reads as broken. So does the list of
            // one person's photos, which is opened to search among them, and a saved search, whose words
            // are in it. Any other list opened by name has its files to show first, so its field stays a
            // pull away.
            .searchable(text: $text, placement: .navigationBarDrawer(displayMode: keepsField ? .always : .automatic),
                        prompt: (query ?? start)?.isAboutPeople == true ? "Search among these" : "Files, words, senders")
            // iOS puts the bar away for as long as there's a search in the field. What was found has its
            // menu there, and selecting files its way out.
            .searchPresentationToolbarBehavior(.avoidHidingContent)
            .searchFocused($typing)
            // All that opens over the page is outside the field: inside it, a sheet that's up would be made
            // anew when a folding iPhone is opened, without what was picked and typed in it
            .looksAtFound(photos)
            .said($said)
            .modifier(SearchPicking(picks: picks, files: results.value?.results ?? [], said: $said, problem: $problem) { await reread() })
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle(picks.isOn ? FilesExtra.selected(picks.ids.count) : title)
            // Small, as on the other tabs: iOS takes a large title away while the field is in use, but leaves
            // the place where it was empty
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { bars }
            .modifier(KeepingBox(keeping: $keeping, name: $name, keep: keep))
            .problem($problem)
            .sheet(item: $filtering, onDismiss: open) { one in
                SearchFiltersSheet(one.search, facets: one.facets, ways: ways) { asked in
                    if one.opens {
                        if asked.isAsking { wanted = asked }
                    } else {
                        if query == nil { remember(asked.text) }
                        query = asked
                    }
                }
            }
            .sheet(item: $saving) { AlbumSheets(sheet: $0) { album, _ in made = album } }
            .opens($made) { $0 }
            .autocorrectionDisabled()
            // Other words on this page look among what it's narrowed to, as on the web's search page
            .onSubmit(of: .search) { search(for: text, among: query ?? last) }
            .onChange(of: text) { _, now in retyped(now) }
            // With no list showing there's nothing to select from
            .onChange(of: query == nil) { _, none in if none { picks.stop() } }
            .task(id: Typed(text: text, suggests: suggests, most: suggestsMost)) { await suggest() }
            .task(id: asked) {
                if let asked { await refresh(asked) }
            }
            .onAppear {
                if query == nil, let start {
                    query = start
                    text = start.text
                }
            }
    }

    @ViewBuilder private var states: some View {
        if let asked {
            LoadedView(state: results, retry: { await refresh(asked) }) { found in
                page(widest: layout == .grid ? 1180 : 720) { matches(found, for: asked) }
                    .pulledDown { await pulled(asked) }
            }
        } else if start != nil {
            // A list that was asked for by name: its search starts as it appears
            Color.clear
        } else if !text.isEmpty, offered != nil || !suggests {
            page { suggestions(suggests ? offered : nil) }
        } else {
            page { landing }
                .task { await prepare() }
                .catchesUp { await prepare() }
                // Counts that couldn't be had are no card at all: they come when the NAS is back
                .whenBack { if everything.value == nil { Task { await prepare() } } }
        }
    }

    private var keepsField: Bool { start == nil || start?.isAboutPeople == true || (named != nil && start?.text.isEmpty == false) }

    /// A list that was asked for by name is called what it lists, and goes on saying so as its
    /// filters change. The Search tab is Search.
    private var title: String {
        guard let start else { return "Search" }
        let now = query ?? start, q = now.base
        if let named, now.finds(theSameAs: start) { return named }
        if now.isAboutSeveral { return SearchWords.photosOfSeveral }
        if q.person != nil { return SearchWords.photos(of: q.personName) }
        func all(_ filter: SearchFilter) -> String { filter.values(in: q).map(filter.name).joined(separator: ", ") }
        if let named = [all(.category), all(.tag), all(.correspondent), q.text].first(where: { !$0.isEmpty }) { return named }
        if !q.docType.isEmpty { return all(.docType).capitalized }
        if !q.folder.isEmpty { return Upkeep.name(q.folder) }
        if !q.kind.isEmpty { return all(.kind) }
        if let year = now.year { return String(year) }
        return now.sort == .newest && !now.isAsking ? "Recently added" : "Search"
    }

    /// Every state of this screen is one column that scrolls, kept to a width that reads well.
    private func page(widest: CGFloat = 720, @ViewBuilder _ content: () -> some View) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: gap) { content() }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, edge)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: widest)
                .frame(maxWidth: .infinity)
        }
        .onGeometryChange(for: CGFloat.self) { ReadableRoom.bleed(in: $0.size.width, most: widest, edge: edge) } action: { bleed = $0 }
    }

    // ---------------------------------------------------------------- the bar

    /// While files are being selected its two ends are the selection's, see `SearchPicking`.
    @ToolbarContentBuilder private var bars: some ToolbarContent {
        if let asked, !picks.isOn {
            ToolbarItem(placement: .topBarTrailing) { viewMenu(asked.search) }
        } else if start == nil, !picks.isOn {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Filters", systemImage: "line.3.horizontal.decrease", action: filterFirst)
                    .accessibilityIdentifier("searchFilters")
            }
        }
    }

    /// How the results are shown, and what the web's bar over them does with the search itself.
    private func viewMenu(_ search: FullSearch) -> some View {
        Menu {
            // In a section of its own: beside the picker below, VoiceOver was told it's "selected"
            Section {
                Button("Select", systemImage: "checkmark.circle") { picks.start() }
                    .disabled(results.value?.results.isEmpty != false)
                    .accessibilityIdentifier("searchSelect")
            }
            Picker("Show as", selection: $layout) {
                Label("List", systemImage: "list.bullet").tag(BrowseLayout.list)
                Label("Grid", systemImage: "square.grid.2x2").tag(BrowseLayout.grid)
            }
            Section {
                // The list on the NAS is everyone's, so only who may change files puts something on it
                if session.canEdit, !search.saved.isEmpty {
                    Button("Save this search…", systemImage: "star") {
                        name = search.text
                        keeping = search
                    }
                    .accessibilityIdentifier("searchSave")
                }
                if search.smart != nil {
                    Button("Save as a smart album…", systemImage: "rectangle.stack") { saving = .new(from: search) }
                        .accessibilityIdentifier("searchSaveAlbum")
                }
            }
            Section {
                // Under a picture there's no room for them
                if layout == .list { Toggle("Text matches under each result", isOn: $showsMatches) }
                Button("More options…", systemImage: "slider.horizontal.3") { router.push(.options("search")) }
            }
        } label: {
            Label("View", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("searchView")
    }

    /// Keeps the search on the NAS, to come back to.
    private func keep(_ search: FullSearch) {
        let name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        Task {
            var done = false
            problem = await session.attempt {
                try await $0.save(search, as: name)
                done = true
            }
            if done { said = Said("Saved") }
        }
    }

    /// Picks filters before there's a search: for the words typed so far, or by themselves, which finds
    /// everything of one year, or in one folder.
    private func filterFirst() {
        typing = false
        let typed = text.trimmingCharacters(in: .whitespaces)
        if typed.isEmpty {
            let search = FullSearch()
            filtering = Filtering(search: search, facets: isCounted(search) ? everything.value : nil, opens: true)
        } else {
            filtering = Filtering(search: (last ?? FullSearch()).looking(for: typed))
        }
    }

    /// The filters that were picked with no search to narrow open one, on a page of its own.
    private func open() {
        guard let asking = wanted else { return }
        wanted = nil
        router.push(Pushed { SearchView(asking: asking) })
    }

    // ---------------------------------------------------------------- before a search

    @ViewBuilder
    private var landing: some View {
        let recent = remembers ? recent : []
        EmptyNote(icon: "magnifyingglass", title: "Search your NAS",
                    text: "Words in a document, a name, a sender, or what a file is about.")
            // With nothing to come under it (no search made yet, by an account that isn't given
            // the counts), it sits further down the page, where the eye lands
            .padding(.top, recent.isEmpty && session.config?.me.isLimited == true ? 56 : 0)
        if !recent.isEmpty { recentCard(recent) }
        // With none yet it says how one gets there, to who can put one there
        if let saved, !saved.isEmpty || session.canEdit {
            SavedSearchesCard(saved: saved, said: $said, problem: $problem) { await findSaved() }
        }
        let kinds = (everything.value?.kind ?? []).filter { $0.n > 0 }
        if !kinds.isEmpty { kindsCard(kinds) }
    }

    /// The web's "Recent" line: the last searches as chips, and a way to forget them.
    private func recentCard(_ recent: [String]) -> some View {
        TitledCard(title: "Recent searches") {
            Flow(spacing: 8, lineSpacing: 8) {
                ForEach(recent, id: \.self) { words in
                    Button { search(for: words) } label: { SearchChip(text: words) }
                        .buttonStyle(.plain)
                }
                ClearChip(title: "Clear", action: forget).accessibilityLabel("Clear recent searches")
            }
        }
    }

    /// The web's File type list, for the whole NAS: each kind leads to its files, newest first.
    private func kindsCard(_ kinds: [FacetRow]) -> some View {
        TitledCard(title: "File type") {
            TileGrid(least: tile) {
                ForEach(kinds, id: \.v) { row in
                    NavigationLink(value: Route.search(SearchQuery(kind: row.v, sort: .newest))) {
                        HStack(spacing: 10) {
                            Image(systemName: Kind.icon(row.v))
                                .font(.body.weight(.medium))
                                .foregroundStyle(Theme.shared.accent)
                                .iconColumn(24)
                                .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(SearchWords.kind(row.v)).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                                    .lineLimit(2).minimumScaleFactor(0.9).multilineTextAlignment(.leading)
                                Text(row.n.formatted()).font(.caption).monospacedDigit().foregroundStyle(Theme.muted)
                            }
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .frame(maxWidth: .infinity, minHeight: 52, maxHeight: .infinity, alignment: .leading)
                        .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .contentShape(Rectangle())
                        .accessibilityElement(children: .combine)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    /// What the page before a search shows: the searches made lately, the ones that were kept, and
    /// how much there is of each kind of file.
    private func prepare() async {
        recent = RecentSearches.kept()
        async let kept: Void = findSaved()
        await countEverything()
        await kept
    }

    private func countEverything() async {
        if let counted, counted.timeIntervalSinceNow > -60 { return }
        await session.load($everything) { c in
            // An account kept to some folders isn't told the counts, so it isn't asked for them
            guard session.config?.me.isLimited != true else { return Facets(kind: [], category: [], docType: [], correspondent: [], tag: [], year: []) }
            let all = try await c.facets(SearchQuery())
            counted = .now
            return all
        }
    }

    /// The searches kept on the NAS, read each time the page is come to: another account, or the web,
    /// may have kept one. When they can't be had the ones from before stay.
    private func findSaved() async {
        guard session.config?.me.isLimited != true else { return saved = nil }
        guard let c = session.client, await session.isBack() else { return }
        savedRound += 1
        let mine = savedRound
        do {
            let now = try await c.savedSearches()
            if session.client === c, mine == savedRound { saved = now }
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch {}
    }

    /// Starts a search for these words: everywhere, or with the filters of another one.
    private func search(for words: String, among filters: FullSearch? = nil) {
        let t = words.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty else { return }
        if text.trimmingCharacters(in: .whitespaces) != t { text = t }
        query = (filters ?? FullSearch()).looking(for: t)
        // A search started with a tap puts the keyboard away, as one started from the keyboard does
        typing = false
        remember(t)
    }

    private func remember(_ words: String) {
        if remembers { recent = RecentSearches.keep(words) }
    }

    /// The words in the field changed. On the Search tab what they could lead to takes the place of the
    /// files found before. A list opened by name stays, and is whole again once the field is emptied.
    private func retyped(_ now: String) {
        if start == nil {
            if now.isEmpty {
                (query, last) = (nil, nil)
            } else if let q = query, q.text != now.trimmingCharacters(in: .whitespaces) {
                (query, last) = (nil, q)
            }
        } else if now.isEmpty, let q = query, !q.text.isEmpty {
            query = q.looking(for: "")
        }
    }

    private func forget() {
        recent = []
        RecentSearches.forget()
    }

    // ---------------------------------------------------------------- while typing

    /// What the suggestions go by: the words, and the account's options for them.
    private struct Typed: Equatable {
        var text: String
        var suggests: Bool
        var most: Int
    }

    /// As you type: waits for a pause, then asks.
    private func suggest() async {
        let t = text.trimmingCharacters(in: .whitespaces)
        guard suggests, query == nil, t.count >= 2 else { return offered = nil }
        try? await Task.sleep(for: .milliseconds(250))
        guard !Task.isCancelled, let c = session.client else { return }
        if let s = try? await c.suggest(t, limit: suggestsMost), !Task.isCancelled { offered = s }
    }

    /// A place the words typed so far could lead, besides a file: a folder, a category, a sender.
    private struct Lead: Identifiable {
        var id: String
        var icon: String
        var words: String
        var note: String?
        var route: Route
    }

    /// Nothing is offered to an account that doesn't want suggestions: only the search itself.
    @ViewBuilder
    private func suggestions(_ offered: Suggestions?) -> some View {
        let typed = text.trimmingCharacters(in: .whitespaces)
        let pages = offered == nil ? [] : GoTo.find(typed, for: session.config)
        let elsewhere = offered.map(leads) ?? []
        if !pages.isEmpty {
            SectionHeading("Go to")
            VStack(spacing: 0) {
                ForEach(pages) { one in
                    GoToLink(place: one.place) { line(one.icon, one.words, under: one.path) }.buttonStyle(.plain)
                    if one.id != pages.last?.id { CardDivider(inset: 48) }
                }
            }
            .card(padding: 0)
        }
        if let offered, !offered.files.isEmpty {
            SectionHeading("Files")
            VStack(spacing: 0) {
                ForEach(offered.files) { item in
                    NavigationLink(value: Route.item(item)) {
                        ItemRow(item: item, showsFolder: true).cardRow(chevron: true, tight: prefs.compact)
                    }
                    .buttonStyle(.plain)
                    if item.id != offered.files.last?.id { CardDivider(inset: prefs.compact ? 64 : 74) }
                }
            }
            .card(padding: 0)
        }
        if !elsewhere.isEmpty {
            SectionHeading("Folders and more")
            VStack(spacing: 0) {
                ForEach(elsewhere) { lead in
                    NavigationLink(value: lead.route) { line(lead.icon, lead.words, note: lead.note) }
                        .buttonStyle(.plain)
                    if lead.id != elsewhere.last?.id { CardDivider(inset: 48) }
                }
            }
            .card(padding: 0)
        }
        if let offered, offered.files.isEmpty, elsewhere.isEmpty, pages.isEmpty {
            EmptyNote(icon: "magnifyingglass", title: "Nothing matches yet",
                        text: "Press Search on the keyboard to search everything.")
        }
        VStack(spacing: 0) {
            Button { search(for: typed) } label: { line("magnifyingglass", "All results for “\(typed)”") }
                .buttonStyle(.plain)
            if Page.ask.isOffered(by: session.config) {
                CardDivider(inset: 48)
                NavigationLink(value: Route.ask(question: typed)) { line(Page.ask.icon, "Ask: \(typed)") }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("searchAsk")
            }
        }
        .card(padding: 0)
    }

    /// The web's "Folders and more", in its order: folders with how many files matched in each,
    /// then categories, then who files are from, then who is in the photos.
    private func leads(in offered: Suggestions) -> [Lead] {
        offered.folders.map { Lead(id: "folder \($0.path)", icon: "folder", words: $0.path, note: $0.n.formatted(), route: .folder($0.path)) }
            + offered.categories.map {
                Lead(id: "category \($0)", icon: "tag", words: "Category: \($0)", route: .search(SearchQuery(category: $0, sort: .newest)))
            }
            + (offered.senders ?? []).map {
                Lead(id: "from \($0)", icon: "person.2", words: "From \($0)", route: .search(SearchQuery(correspondent: $0, sort: .newest)))
            }
            + (Page.people.isOpen(to: session.config?.me) ? offered.people ?? [] : []).map {
                Lead(id: "person \($0.id)", icon: Page.people.icon, words: SearchWords.photos(of: $0.name), route: .person($0.id, name: $0.name))
            }
    }

    private func line(_ icon: String, _ words: String, under: String? = nil, note: String? = nil) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon).foregroundStyle(Theme.shared.accent).iconColumn(22).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(words).foregroundStyle(Theme.ink).lineLimit(2)
                if let under { Text(under).font(.footnote).foregroundStyle(Theme.muted) }
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: 6)
            if let note { Text(note).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted) }
        }
        .cardRow(chevron: true)
        .accessibilityElement(children: .combine)
    }

    // ---------------------------------------------------------------- what a search found

    @ViewBuilder
    private func matches(_ found: SearchResult, for asked: Asked) -> some View {
        let search = asked.search, finds = photoFinds(for: search)
        // Asked for what's meant alone, a NAS that can't tell counts the files with the words, and
        // lists none of them
        let isLost = found.results.isEmpty && found.total > 0
        header(found, asked)
        strip(asked)
        if let fixed = found.corrected, !fixed.isEmpty { corrected(found.original ?? search.text, to: fixed) }
        if let note = found.note, !note.isEmpty, !isLost {
            SoftNote(icon: "info.circle") { Text(note) }
        }
        VStack(alignment: .leading, spacing: 0) {
            if !finds.isEmpty {
                PhotoStrips(words: search.text, finds: finds, pulls: pulls, bleed: bleed, desk: photos)
                    .id(search.text)
                    .disabled(picks.isOn)
                    .opacity(picks.isOn ? 0.45 : 1)
            }
            if isLost {
                EmptyNote(icon: "magnifyingglass", title: "No matches", text: "Your OneNAS can't search by meaning right now.") {
                    Button("Search for the words") { change { $0.mode = .keyword } }.buttonStyle(.quiet)
                }
            } else if found.results.isEmpty {
                EmptyNote(icon: "magnifyingglass", title: "No matches", text: "Try fewer filters or different words.")
            } else if layout == .grid {
                grid(found, asked)
            } else {
                list(found, asked)
            }
        }
    }

    /// Where the web looks for photos beside the files: for words, among what isn't one person's
    /// already. The NAS's own aren't offered beside a filter for a kind of file.
    private func photoFinds(for search: FullSearch) -> [PhotoFind] {
        guard !search.text.isEmpty, !search.isAboutPeople, let config = session.config else { return [] }
        return (config.immich && !config.me.isLimited ? [.immich] : []) + (config.pictures == true && search.kind.isEmpty ? [.alike] : [])
    }

    /// The NAS found nothing for what was typed and looked for what it takes to be meant.
    private func corrected(_ typed: String, to fixed: String) -> some View {
        SoftNote(icon: "text.magnifyingglass") {
            VStack(alignment: .leading, spacing: 8) {
                Text("Nothing matched \(Text(typed).fontWeight(.semibold)), so these are results for \(Text(fixed).fontWeight(.semibold)).")
                TextButton("Search for \(typed) exactly", small: true) { change { $0 = $0.asTyped } }
                    .accessibilityIdentifier("searchExactly")
            }
        }
    }

    /// How many files there are, large, and how they're sorted: the web page's toolbar.
    private func header(_ found: SearchResult, _ asked: Asked) -> some View {
        // On one line where they fit. With large text they don't, and the sort goes under the count
        // so that neither is cut short.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                count(found)
                Spacer(minLength: 8)
                sortMenu(asked)
            }
            VStack(alignment: .leading, spacing: 4) {
                count(found)
                sortMenu(asked)
            }
        }
        .padding(.horizontal, 4)
    }

    private func count(_ found: SearchResult) -> some View {
        let total = found.results.isEmpty ? 0 : found.total
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(total.formatted()).font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                    .lineLimit(1).minimumScaleFactor(0.6)
                Text(total == 1 ? "file" : "files").font(.subheadline).foregroundStyle(Theme.muted).lineLimit(1)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            if fetching != nil { ProgressView().controlSize(.small) }
        }
    }

    private func sortMenu(_ asked: Asked) -> some View {
        let now = asked.search.sorted(by: asked.ways)
        return Menu {
            Picker("Sort by", selection: Binding(get: { now }, set: { sort in change { $0.sort = sort } })) {
                ForEach(Self.sorts(for: asked.search.query(by: asked.ways)), id: \.self) { Text(SearchWords.sort($0)).tag($0) }
            }
        } label: {
            HStack(spacing: 4) {
                Text(SearchWords.sort(now))
                Image(systemName: "chevron.up.chevron.down").font(.caption2.weight(.semibold))
            }
            .font(.subheadline.weight(.medium))
            .foregroundStyle(Theme.shared.accent)
            .lineLimit(1)
            .fixedSize()
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        // As tall to the finger as a button should be, and no taller on the page than its words
        .padding(.vertical, -4)
        .accessibilityLabel("Sort by")
        .accessibilityValue(SearchWords.sort(now))
    }

    /// The web's choices, in its order. "Best match" needs words to match.
    nonisolated static func sorts(for query: SearchQuery) -> [SearchQuery.Sort] {
        let all: [SearchQuery.Sort] = [.relevance, .newest, .oldest, .largest, .smallest, .name]
        return all.filter { $0 != .relevance || !query.text.isEmpty || query.sort == .relevance }
    }

    /// The kinds to offer, most files first. The ones in force are always among them, so they can be
    /// taken off again even when they left nothing.
    private func kinds(for search: FullSearch) -> [FacetRow] {
        let rows = isCounted(search) ? (facets?.kind ?? []).filter { $0.n > 0 } : []
        let lost = SearchFilter.kind.values(in: search.base).filter { kind in !rows.contains { $0.v == kind } }
        return lost.map { FacetRow(v: $0, n: 0) } + rows
    }

    /// The web's filters on one line that scrolls sideways: all of them behind a button, how the
    /// words are looked for, the ones in force as filled chips a tap takes off, then the kinds of
    /// file with their counts.
    private func strip(_ asked: Asked) -> some View {
        let search = asked.search, inForce = Narrowing.all(in: search)
        let picked = SearchFilter.kind.values(in: search.base)
        return Strip(bleed: bleed, reach: 5) {
            Button { filtering = Filtering(search: search, facets: countedFor == asked ? facets : nil) } label: {
                SearchChip(text: "Filters", icon: "line.3.horizontal.decrease")
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("searchFilters")
            if !search.text.isEmpty { modeMenu(asked) }
            ForEach(inForce, id: \.self) { one in
                // A kind of file stands among the kinds, which has them all in one place
                if case .value(.kind, _) = one {} else {
                    Button { change { one.takeOff(&$0) } } label: { SearchChip(text: one.words(in: search), on: true, removes: true) }
                        .buttonStyle(.plain)
                        .accessibilityLabel(one.spoken(in: search))
                        .accessibilityHint("Takes this filter off")
                }
            }
            if inForce.count > 1 { ClearChip(title: "Clear all") { change { $0 = Narrowing.cleared($0) } } }
            ForEach(kinds(for: search), id: \.v) { row in
                let on = picked.contains(row.v), count = row.n > 0 ? row.n : nil
                Button { change { SearchFilter.kind.toggle(row.v, in: &$0.base) } } label: {
                    SearchChip(text: SearchWords.kind(row.v), count: count, on: on)
                }
                .buttonStyle(.plain)
                .accessibilityLabel([SearchWords.kind(row.v), count?.formatted()].compactMap { $0 }.joined(separator: ", "))
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
    }

    /// The web's choice of how words are looked for: by what they mean, as they're written, or both.
    private func modeMenu(_ asked: Asked) -> some View {
        let now = asked.search.mode(by: asked.ways)
        return Menu {
            Picker("Search mode", selection: Binding(get: { now }, set: { mode in change { $0.mode = mode } })) {
                ForEach(SearchMode.allCases, id: \.self) { Text(SearchWords.mode($0)).tag($0) }
            }
        } label: {
            SearchChip(text: SearchWords.mode(now), opens: true)
        }
        .accessibilityLabel("Search mode")
        .accessibilityValue(SearchWords.mode(now))
        .accessibilityIdentifier("searchMode")
    }

    /// Narrows or re-sorts the search that's showing, from its first page.
    private func change(_ edit: (inout FullSearch) -> Void) {
        guard var q = query else { return }
        edit(&q)
        query = q
    }

    // ---------------------------------------------------------------- the files

    /// What the end of the list waits on: more of this search, once nothing else is being fetched.
    private struct Paging: Hashable {
        var asked: Asked
        var have: Int
        var busy: Bool
    }

    private func list(_ found: SearchResult, _ asked: Asked) -> some View {
        LazyVStack(spacing: 0) {
            ForEach(found.results) { item in
                let on = picks.ids.contains(item.id), row = ResultRow(item: item, snippets: showsMatches)
                Group {
                    if picks.isOn {
                        Button { picks.toggle(item.id) } label: {
                            HStack(alignment: .top, spacing: 12) {
                                PickMark(picked: on ? .yes : .no).padding(.top, prefs.compact ? 8 : 12)
                                row
                            }
                            .cardRow(tight: prefs.compact)
                            .environment(\.isTicked, on)
                        }
                        .accessibilityAddTraits(on ? .isSelected : [])
                    } else {
                        NavigationLink(value: Route.item(item)) { row.cardRow(chevron: true, tight: prefs.compact) }
                            .contextMenu { fileMenu(item) }
                    }
                }
                .buttonStyle(.plain)
                // As a shape: a background that's only a color gets round corners of its own from
                // iOS 27, which leaves a notch between two ticked rows. And a little further down than
                // the row: under the part of the line below it that isn't drawn
                .background { if picks.isOn && on { Rectangle().fill(Theme.shared.soft).padding(.bottom, -1) } }
                .modifier(OnItsWay(yes: picks.isOnItsWay(item, on: session.client)))
                if item.id != found.results.last?.id { CardDivider(inset: (prefs.compact ? 64 : 74) + (picks.isOn ? 36 : 0)) }
            }
            if found.results.count < found.total {
                CardDivider()
                rest(found, asked)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .card(padding: 0)
        .opacity(fetching == nil ? 1 : 0.45)
    }

    /// The files as pictures beside each other, as in Files.
    private func grid(_ found: SearchResult, _ asked: Asked) -> some View {
        // No wider than the Library's covers get: on a narrow screen one has to fit
        let least = min(prefs.compact ? compactWidth : pictureWidth, LibPoster.widest)
        return VStack(spacing: gap) {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: least), spacing: 10, alignment: .top)], spacing: 14) {
                ForEach(found.results) { item in
                    Group {
                        if picks.isOn {
                            let on = picks.ids.contains(item.id)
                            Button { picks.toggle(item.id) } label: {
                                ItemTile(item: item, picks: true)
                                    .overlay(alignment: .topLeading) { PickMark(picked: on ? .yes : .no, overPicture: true).padding(6) }
                            }
                            .accessibilityAddTraits(on ? .isSelected : [])
                        } else {
                            NavigationLink(value: Route.item(item)) { ItemTile(item: item) }
                                .contextMenu { fileMenu(item) }
                        }
                    }
                    .buttonStyle(.plain)
                    .modifier(OnItsWay(yes: picks.isOnItsWay(item, on: session.client)))
                }
            }
            if found.results.count < found.total { rest(found, asked) }
        }
        .opacity(fetching == nil ? 1 : 0.45)
    }

    @ViewBuilder
    private func fileMenu(_ item: Item) -> some View {
        // In a section of its own: at the top of the menu itself VoiceOver is told it's "selected"
        Section { Button("Select", systemImage: "checkmark.circle") { picks.start(with: item.id) } }
        Button("Go to its folder", systemImage: "folder") { router.push(.folder(item.folder)) }
    }

    /// The end of what's loaded: the next lot is fetched as it comes into view.
    @ViewBuilder
    private func rest(_ found: SearchResult, _ asked: Asked) -> some View {
        if stalled {
            // The rest couldn't be had. Said, with a way to ask again: a list that just
            // stopped here would read as all there is.
            Button { stalled = false } label: {
                Label("Couldn't load more. Tap to try again.", systemImage: "arrow.clockwise")
                    .font(.subheadline)
                    .foregroundStyle(Theme.shared.accent)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .whenBack { stalled = false }
        } else {
            ProgressView()
                .frame(maxWidth: .infinity)
                .padding(.vertical, 14)
                .task(id: Paging(asked: asked, have: found.results.count, busy: fetching != nil)) { await more() }
        }
    }

    // ---------------------------------------------------------------- asking the NAS

    /// The most files the NAS gives in one reply.
    private static let atOnce = 300

    /// Coming back from a file, or to a NAS that was away, finds the list as it was left and reads it
    /// again quietly. A search that isn't on the screen yet is made.
    private func refresh(_ q: Asked) async {
        if shown == q, results.value != nil { await renew(q, whole: picks.isOn) } else { await run(q) }
    }

    /// Pulled down, it's looked for again from the start, the strips of photos too.
    private func pulled(_ q: Asked) async {
        pulls += 1
        await run(q)
    }

    /// After a change to some of the files: the list as it is now, to where it had been scrolled.
    private func reread() async {
        if let asked, shown == asked, results.value != nil { await renew(asked, whole: true) }
    }

    private func show(_ found: SearchResult) {
        results = .here(found)
        picks.follow(found.results)
    }

    private func run(_ q: Asked) async {
        guard let c = session.client else { return }
        stalled = false
        // Narrowing or re-sorting keeps the page up, dimmed, until its files arrive. Other words
        // start from a clean page, without the last search's counts on it.
        if results.value != nil, shown?.search.text == q.search.text {
            fetching = q
        } else {
            results = .waiting
            facets = nil
            countedFor = nil
        }
        defer { if fetching == q { fetching = nil } }
        guard await isThere(for: q, asking: c) else { return }
        // The counts are asked for alongside the files. Each filter's counts leave that filter out,
        // so one request serves the kinds and the rest.
        let counts = isCounted(q.search)
        async let counted: Facets? = counts ? (try? await c.facets(q.search, by: q.ways)) : nil
        do {
            let found = try await c.search(q.search, by: q.ways)
            // A search that was overtaken while it was out (pulled down, then narrowed) isn't shown
            guard q == asked else { return }
            show(found)
            shown = q
        } catch is CancellationError {
            return
        } catch APIError.notSignedIn {
            return session.ended(for: c)
        } catch {
            return missed(q, error, asking: c)
        }
        // The files are in, so the page is whole again and can go on to its next page. The counts
        // take the NAS longer: the filters catch up when they come.
        if fetching == q { fetching = nil }
        if let now = await counted, q == asked {
            facets = now
            countedFor = q
        }
    }

    /// Whether the NAS counts what each filter would leave of a search. An account kept to some folders
    /// isn't given the counts. Among one person's photos they'd be those of all the files: the NAS
    /// doesn't count by who is in a photo.
    private func isCounted(_ search: FullSearch) -> Bool { !search.isAboutPeople && session.config?.me.isLimited != true }

    /// After the NAS went quiet a search doesn't sit out a whole request to learn that it still is:
    /// it asks first, for a few seconds, as every other screen does.
    private func isThere(for q: Asked, asking c: OneNASClient) async -> Bool {
        if await session.isBack() { return !Task.isCancelled }
        if !Task.isCancelled { missed(q, APIError.unreachable("Your OneNAS isn't answering."), asking: c) }
        return false
    }

    /// Files already showing for this very search stay when it couldn't be made again (it was pulled
    /// down, or come back to), and the strip above the tab bar says they're from before. A different
    /// search that couldn't be had says so, in place of files that aren't its own.
    private func missed(_ q: Asked, _ error: Error, asking c: OneNASClient) {
        guard session.client === c else { return }
        let stays = shown == q && results.value != nil
        if case APIError.unreachable = error {
            session.wentQuiet()
            if stays, q == asked { session.fellBehind() }
        }
        if !stays, q == asked { results = .failed(error.localizedDescription) }
    }

    /// Reads again what's on screen, as far as it was loaded, so a file that was renamed or
    /// trashed from its own page is right in the list without the list starting over. A list longer
    /// than one reply waits to be pulled down, but for one whose files were changed here: `whole`.
    private func renew(_ q: Asked, whole: Bool = false) async {
        guard let c = session.client, await isThere(for: q, asking: c) else { return }
        var grew = false
        if let have = results.value?.results.count, whole || have <= Self.atOnce {
            do {
                var fresh = try await c.search(q.search, by: q.ways, limit: min(Self.atOnce, max(q.ways.limit, have)))
                while whole, fresh.results.count < min(have, fresh.total) {
                    let next = try await c.search(q.search, by: q.ways, offset: fresh.results.count, limit: Self.atOnce)
                    guard let longer = Self.joined(fresh, with: next) else { break }
                    fresh = longer
                }
                // Not over another search. And when more of this one came meanwhile, that was added to the
                // list as it was, with what has gone still in it: it's read once more, as far as it goes now
                if q == asked, shown == q {
                    guard results.value?.results.count == have else { return await renew(q, whole: whole) }
                    grew = fresh.total != results.value?.total
                    show(fresh)
                }
            } catch is CancellationError {
                return
            } catch APIError.notSignedIn {
                return session.ended(for: c)
            } catch {
                return missed(q, error, asking: c)
            }
        }
        // Counts that never came (the page was left while they were out) are asked for again, or
        // the filters would stay missing, or keep the numbers of the search before. So are those of a
        // list that has more or fewer files now: something was put back from the Trash, say.
        guard countedFor != q || whole || grew, q == asked, !Task.isCancelled, isCounted(q.search) else { return }
        if let now = try? await c.facets(q.search, by: q.ways), q == asked {
            facets = now
            countedFor = q
        }
    }

    private func more() async {
        guard fetching == nil, let q = asked, let have = results.value?.results.count, let c = session.client else { return }
        guard await session.isBack() else {
            if !Task.isCancelled, q == asked { stalled = true }
            return
        }
        let reply: SearchResult
        do {
            reply = try await c.search(q.search, by: q.ways, offset: have)
        } catch is CancellationError {
            return      // the end of the list scrolled away: it asks again when it's back
        } catch APIError.notSignedIn {
            return session.ended(for: c)
        } catch {
            // Couldn't ask isn't "nothing more came": the list keeps its count, and says so
            if case APIError.unreachable = error { session.wentQuiet() }
            if q == asked { stalled = true }
            return
        }
        // Only if the list is still the one that was asked about, and no longer
        guard q == asked, case .here(var found) = results, found.results.count == have else { return }
        // With nothing more in the reply the list ends here, and stops asking
        found.total = found.results.count
        results = .here(Self.joined(found, with: reply) ?? found)
    }

    /// A list with its next page. Nil when there was nothing in it that isn't in the list already. The
    /// NAS says how many there are with every page, and under "Best match" it learns of more as it
    /// goes: the count follows it, as the web's does.
    nonisolated static func joined(_ found: SearchResult, with next: SearchResult) -> SearchResult? {
        let known = Set(found.results.map(\.id))
        let fresh = next.results.filter { !known.contains($0.id) }
        guard !fresh.isEmpty else { return nil }
        var all = found
        all.results += fresh
        all.total = max(next.total, all.results.count)
        return all
    }
}

/// A file the NAS is still moving or changing steps back until it's done.
private struct OnItsWay: ViewModifier {
    var yes: Bool

    func body(content: Content) -> some View { content.disabled(yes).opacity(yes ? 0.45 : 1) }
}
