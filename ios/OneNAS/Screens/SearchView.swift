import SwiftUI

/// Search everything on the NAS, as the web app's search page does: suggestions while you type,
/// then how many files matched, how they're sorted, the filters with their counts, and the files.
struct SearchView: View {
    @Environment(Session.self) private var session
    var start: SearchQuery?
    @State private var text = ""
    @State private var query: SearchQuery?
    /// The search that was showing when its words began to change: the next one keeps its filters.
    @State private var last: SearchQuery?
    @State private var results: Loaded<SearchResult> = .waiting
    /// The search whose files are on screen.
    @State private var shown: SearchQuery?
    /// A search on its way while the one before it is still on screen.
    @State private var fetching: SearchQuery?
    /// What the NAS counted for each filter, and the search it counted them for: when that isn't
    /// the one showing (the page was left while the counts were out), they're asked for again.
    @State private var facets: Facets?
    @State private var countedFor: SearchQuery?
    /// More of the list was asked for and couldn't be had: the end of the list says so.
    @State private var stalled = false
    @State private var offered: Suggestions?
    @State private var recent = RecentSearches.kept()
    /// How many files of each kind the NAS has, for the page before a search.
    @State private var everything: Loaded<[FacetRow]> = .waiting
    @State private var counted: Date?
    @State private var prefs = Prefs.shared
    /// The search field has the keyboard.
    @FocusState private var typing: Bool
    private let edge: CGFloat = 16
    private let gap: CGFloat = 14
    /// The least a File type tile is wide. It grows with the text, so that large text gets one
    /// tile to a line with its name whole, not two with the names cut to a few letters.
    @ScaledMetric(relativeTo: .subheadline) private var tile: CGFloat = 140

    var body: some View {
        Group {
            if let query {
                LoadedView(state: results, retry: { await refresh(query) }) { found in
                    page { matches(found, for: query) }
                        .refreshable { await run(query) }
                }
            } else if start != nil {
                // A list that was asked for by name: its search starts as it appears
                Color.clear
            } else if let offered, !text.isEmpty {
                page { suggestions(offered) }
            } else {
                page { landing }
                    .task { await prepare() }
                    .catchesUp { await prepare() }
                    // Counts that couldn't be had are no card at all: they come when the NAS is back
                    .whenBack { if everything.value == nil { Task { await prepare() } } }
            }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(start == nil ? .large : .inline)
        // The Search tab keeps its field showing: iOS would tuck it under the title until the page
        // is pulled down, and a search page with nowhere to type reads as broken. So does the list of
        // one person's photos, which is opened to search among them. Any other list opened by name has
        // its files to show first, so its field stays a pull away.
        .searchable(text: $text, placement: .navigationBarDrawer(displayMode: start == nil || start?.person != nil ? .always : .automatic),
                    prompt: (query ?? start)?.person == nil ? "Files, words, senders" : "Search among these")
        .searchFocused($typing)
        .autocorrectionDisabled()
        // Other words on this page look among what it's narrowed to, as on the web's search page
        .onSubmit(of: .search) { search(for: text, among: query ?? last) }
        .onChange(of: text) { _, now in retyped(now) }
        .task(id: text) {
            // As you type: wait for a pause, then ask
            let t = text.trimmingCharacters(in: .whitespaces)
            guard query == nil, t.count >= 2 else { return offered = nil }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled, let c = session.client else { return }
            if let s = try? await c.suggest(t, limit: 6), !Task.isCancelled { offered = s }
        }
        .task(id: query) {
            if let query { await refresh(query) }
        }
        .onAppear {
            if query == nil, let start {
                query = start
                text = start.text
            }
        }
    }

    /// A list that was asked for by name is called what it lists, and goes on saying so as its
    /// filters change. The Search tab is Search.
    private var title: String {
        guard let start else { return "Search" }
        let q = query ?? start
        if q.person != nil { return SearchWords.photos(of: q.personName) }
        if let named = [SearchFilter.category.name(q.category), q.tags.joined(separator: ", "), q.correspondent, q.text]
            .first(where: { !$0.isEmpty }) { return named }
        if !q.docType.isEmpty { return q.docType.capitalized }
        if !q.folder.isEmpty { return Upkeep.name(q.folder) }
        if !q.kind.isEmpty { return SearchWords.kind(q.kind) }
        return q.sort == .newest ? "Recently added" : "Search"
    }

    /// Every state of this screen is one column that scrolls, kept to a width that reads well.
    private func page(@ViewBuilder _ content: () -> some View) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: gap) { content() }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, edge)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 720)
                .frame(maxWidth: .infinity)
        }
    }

    // ---------------------------------------------------------------- before a search

    @ViewBuilder
    private var landing: some View {
        EmptyNote(icon: "magnifyingglass", title: "Search your NAS",
                    text: "Words in a document, a name, a sender, or what a file is about.")
            // With nothing to come under it (no search made yet, by an account that isn't given
            // the counts), it sits further down the page, where the eye lands
            .padding(.top, recent.isEmpty && session.config?.me.isLimited == true ? 56 : 0)
        if !recent.isEmpty { recentCard }
        if let kinds = everything.value, !kinds.isEmpty { kindsCard(kinds) }
    }

    /// The web's "Recent" line: the last searches as chips, and a way to forget them.
    private var recentCard: some View {
        TitledCard(title: "Recent searches") {
            Flow(spacing: 8, lineSpacing: 8) {
                ForEach(recent, id: \.self) { words in
                    Button { search(for: words) } label: { SearchChip(text: words) }
                        .buttonStyle(.plain)
                }
                Button { forget() } label: {
                    Text("Clear")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.shared.accent)
                        .padding(.horizontal, 8)
                        .frame(minHeight: 34)
                        // As the chips beside it: the gap around it takes the tap too
                        .padding(.horizontal, 4).padding(.vertical, 5)
                        .contentShape(Rectangle())
                        .padding(.horizontal, -4).padding(.vertical, -5)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear recent searches")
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
                            Image(systemName: SearchWords.icon(row.v))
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

    /// What the page before a search shows: the searches made lately, and how much there is of
    /// each kind of file.
    private func prepare() async {
        recent = RecentSearches.kept()
        if let counted, counted.timeIntervalSinceNow > -60 { return }
        await session.load($everything) { c in
            // An account kept to some folders isn't told the counts, so it isn't asked for them
            guard session.config?.me.isLimited != true else { return [] }
            let all = try await c.facets(SearchQuery())
            counted = .now
            return all.kind.filter { $0.n > 0 }
        }
    }

    /// Starts a search for these words: everywhere, or with the filters of another one.
    private func search(for words: String, among filters: SearchQuery? = nil) {
        let t = words.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty else { return }
        if text.trimmingCharacters(in: .whitespaces) != t { text = t }
        query = (filters ?? SearchQuery()).looking(for: t)
        // A search started with a tap puts the keyboard away, as one started from the keyboard does
        typing = false
        recent = RecentSearches.keep(t)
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

    /// A place the words typed so far could lead, besides a file: a folder, a category, a sender.
    private struct Lead: Identifiable {
        var id: String
        var icon: String
        var words: String
        var note: String?
        var route: Route
    }

    @ViewBuilder
    private func suggestions(_ offered: Suggestions) -> some View {
        let typed = text.trimmingCharacters(in: .whitespaces)
        let elsewhere = leads(in: offered)
        if !offered.files.isEmpty {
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
        if offered.files.isEmpty && elsewhere.isEmpty {
            EmptyNote(icon: "magnifyingglass", title: "Nothing matches yet",
                        text: "Press Search on the keyboard to search everything.")
        }
        VStack(spacing: 0) {
            Button { search(for: typed) } label: { line("magnifyingglass", "All results for “\(typed)”", note: nil) }
                .buttonStyle(.plain)
            if Page.ask.isOffered(by: session.config) {
                CardDivider(inset: 48)
                NavigationLink(value: Route.ask(question: typed)) { line(Page.ask.icon, "Ask: \(typed)", note: nil) }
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

    private func line(_ icon: String, _ words: String, note: String?) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon).foregroundStyle(Theme.shared.accent).iconColumn(22).accessibilityHidden(true)
            Text(words).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
            Spacer(minLength: 6)
            if let note { Text(note).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted) }
        }
        .cardRow(chevron: true)
    }

    // ---------------------------------------------------------------- what a search found

    @ViewBuilder
    private func matches(_ found: SearchResult, for query: SearchQuery) -> some View {
        header(found, query)
        if showsStrip(query) { strip(query) }
        if let fixed = found.corrected, !fixed.isEmpty {
            SoftNote(icon: "text.magnifyingglass") {
                Text("Nothing matched \(Text(found.original ?? query.text).fontWeight(.semibold)), so these are results for \(Text(fixed).fontWeight(.semibold)).")
            }
        }
        if let note = found.note, !note.isEmpty {
            SoftNote(icon: "info.circle") { Text(note) }
        }
        if found.results.isEmpty {
            EmptyNote(icon: "magnifyingglass", title: "No matches", text: "Try fewer filters or different words.")
        } else {
            files(found, query)
        }
    }

    /// How many files there are, large, and how they're sorted: the web page's toolbar.
    private func header(_ found: SearchResult, _ query: SearchQuery) -> some View {
        // On one line where they fit. With large text they don't, and the sort goes under the count
        // so that neither is cut short.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                count(found)
                Spacer(minLength: 8)
                sortMenu(query)
            }
            VStack(alignment: .leading, spacing: 4) {
                count(found)
                sortMenu(query)
            }
        }
        .padding(.horizontal, 4)
    }

    private func count(_ found: SearchResult) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(found.total.formatted()).font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                    .lineLimit(1).minimumScaleFactor(0.6)
                Text(found.total == 1 ? "file" : "files").font(.subheadline).foregroundStyle(Theme.muted).lineLimit(1)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            if fetching != nil { ProgressView().controlSize(.small) }
        }
    }

    private func sortMenu(_ query: SearchQuery) -> some View {
        Menu {
            Picker("Sort by", selection: Binding(get: { query.sort }, set: { sort in change { $0.sort = sort } })) {
                ForEach(Self.sorts(for: query), id: \.self) { Text(SearchWords.sort($0)).tag($0) }
            }
        } label: {
            HStack(spacing: 4) {
                Text(SearchWords.sort(query.sort))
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
        .accessibilityValue(SearchWords.sort(query.sort))
    }

    /// The web's choices, in its order. "Best match" needs words to match.
    nonisolated static func sorts(for query: SearchQuery) -> [SearchQuery.Sort] {
        let all: [SearchQuery.Sort] = [.relevance, .newest, .oldest, .largest, .smallest, .name]
        return all.filter { $0 != .relevance || !query.text.isEmpty || query.sort == .relevance }
    }

    /// The kinds to offer, most files first. The one in force is always among them, so it can be
    /// taken off again even when it left nothing.
    private func kinds(for query: SearchQuery) -> [FacetRow] {
        let rows = isCounted(query) ? (facets?.kind ?? []).filter { $0.n > 0 } : []
        guard !query.kind.isEmpty, !rows.contains(where: { $0.v == query.kind }) else { return rows }
        return [FacetRow(v: query.kind, n: 0)] + rows
    }

    /// A filter that's in force, as one chip. Tags add up, so each tag is one of its own.
    private struct InForce: Hashable {
        var filter: SearchFilter
        var value: String
    }

    private func filters(on query: SearchQuery) -> [InForce] {
        SearchFilter.allCases.flatMap { filter in filter.values(in: query).map { InForce(filter: filter, value: $0) } }
    }

    /// The NAS counted something to narrow by besides the kind of file.
    private var offersFilters: Bool {
        guard let facets, query.map(isCounted) != false else { return false }
        return SearchFilter.allCases.contains { !$0.rows(in: facets).isEmpty }
    }

    private func showsStrip(_ query: SearchQuery) -> Bool {
        offersFilters || !filters(on: query).isEmpty || !kinds(for: query).isEmpty
    }

    /// The web's filters on one line that scrolls sideways: the rest of them behind a menu, the
    /// ones in force as filled chips a tap takes off, then the kinds of file with their counts.
    private func strip(_ query: SearchQuery) -> some View {
        Strip(bleed: edge, reach: 5) {
            if let facets, offersFilters { filtersMenu(facets, query) }
            ForEach(filters(on: query), id: \.self) { one in
                let words = one.filter.chip(one.value, in: query)
                Button { change { one.filter.remove(one.value, from: &$0) } } label: { SearchChip(text: words, on: true, removes: true) }
                    .buttonStyle(.plain)
                    .accessibilityLabel(words)
                    .accessibilityHint("Takes this filter off")
            }
            ForEach(kinds(for: query), id: \.v) { row in
                let on = query.kind == row.v
                Button { change { $0.kind = on ? "" : row.v } } label: {
                    SearchChip(text: SearchWords.kind(row.v), count: row.n, on: on)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(SearchWords.kind(row.v)), \(row.n.formatted())")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
    }

    /// Document type, From, Category and Tags, each with the web's counts. One value at a time of
    /// the first three. Tags add up, as on the web: a file has to carry every one that's picked,
    /// which is what the NAS's count beside each tag says.
    private func filtersMenu(_ facets: Facets, _ query: SearchQuery) -> some View {
        let active = filters(on: query).count + (query.kind.isEmpty ? 0 : 1)
        return Menu {
            ForEach(SearchFilter.allCases, id: \.self) { filter in
                let rows = filter.rows(in: facets), now = filter.value(in: query)
                if filter == .tag {
                    if !rows.isEmpty || !query.tags.isEmpty { tagsMenu(rows, query) }
                } else if !rows.isEmpty {
                    Picker(filter.title, selection: Binding(get: { now }, set: { picked in change { filter.set(picked, in: &$0) } })) {
                        Text("Any").tag("")
                        ForEach(rows, id: \.v) { row in
                            Text("\(filter.name(row.v)) (\(row.n.formatted()))").tag(row.v)
                        }
                        // What's in force stays in the list when the NAS's own list is cut short of it
                        if !now.isEmpty, !rows.contains(where: { $0.v == now }) { Text(filter.name(now)).tag(now) }
                    }
                    .pickerStyle(.menu)
                }
            }
            if active > 1 {
                Button("Clear all", systemImage: "xmark") {
                    change { q in
                        q.kind = ""
                        for filter in SearchFilter.allCases { filter.set("", in: &q) }
                    }
                }
            }
        } label: {
            SearchChip(text: "Filters", icon: "line.3.horizontal.decrease")
        }
        .accessibilityLabel("Filters")
    }

    private func tagsMenu(_ rows: [FacetRow], _ query: SearchQuery) -> some View {
        let picked = query.tags
        // The ones in force stay in the list when the NAS's own list is cut short of them
        let lost = picked.filter { tag in !rows.contains { $0.v == tag } }
        return Menu(SearchFilter.tag.title) {
            ForEach(lost, id: \.self) { tag in
                Toggle(tag, isOn: Binding(get: { true }, set: { _ in change { $0.tags.removeAll { $0 == tag } } }))
            }
            ForEach(rows, id: \.v) { row in
                Toggle("\(row.v) (\(row.n.formatted()))", isOn: Binding(get: { picked.contains(row.v) }, set: { on in
                    change { q in
                        var tags = q.tags.filter { $0 != row.v }
                        if on { tags.append(row.v) }
                        q.tags = tags
                    }
                }))
            }
        }
    }

    /// Narrows or re-sorts the search that's showing, from its first page.
    private func change(_ edit: (inout SearchQuery) -> Void) {
        guard var q = query else { return }
        edit(&q)
        q.offset = 0
        query = q
    }

    /// What the end of the list waits on: more of this search, once nothing else is being fetched.
    private struct Paging: Hashable {
        var query: SearchQuery
        var have: Int
        var busy: Bool
    }

    private func files(_ found: SearchResult, _ query: SearchQuery) -> some View {
        LazyVStack(spacing: 0) {
            ForEach(found.results) { item in
                NavigationLink(value: Route.item(item)) {
                    ResultRow(item: item).cardRow(chevron: true, tight: prefs.compact)
                }
                .buttonStyle(.plain)
                if item.id != found.results.last?.id { CardDivider(inset: prefs.compact ? 64 : 74) }
            }
            if found.results.count < found.total {
                CardDivider()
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
                        .task(id: Paging(query: query, have: found.results.count, busy: fetching != nil)) { await more() }
                }
            }
        }
        .card(padding: 0)
        .opacity(fetching == nil ? 1 : 0.45)
    }

    // ---------------------------------------------------------------- asking the NAS

    /// Coming back from a file, or to a NAS that was away, finds the list as it was left and reads it
    /// again quietly. A search that isn't on the screen yet is made.
    private func refresh(_ q: SearchQuery) async {
        if shown == q, results.value != nil { await renew(q) } else { await run(q) }
    }

    private func run(_ q: SearchQuery) async {
        guard let c = session.client else { return }
        stalled = false
        // Narrowing or re-sorting keeps the page up, dimmed, until its files arrive. Other words
        // start from a clean page, without the last search's counts on it.
        if results.value != nil, shown?.text == q.text {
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
        let counts = isCounted(q)
        async let counted: Facets? = counts ? (try? await c.facets(q)) : nil
        do {
            let found = try await c.search(q)
            // A search that was overtaken while it was out (pulled down, then narrowed) isn't shown
            guard q == query else { return }
            results = .here(found)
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
        if let now = await counted, q == query {
            facets = now
            countedFor = q
        }
    }

    /// Whether the NAS counts what each filter would leave of a search. An account kept to some folders
    /// isn't given the counts. Among one person's photos they'd be those of all the files: the NAS
    /// doesn't count by who is in a photo.
    private func isCounted(_ q: SearchQuery) -> Bool { q.person == nil && session.config?.me.isLimited != true }

    /// After the NAS went quiet a search doesn't sit out a whole request to learn that it still is:
    /// it asks first, for a few seconds, as every other screen does.
    private func isThere(for q: SearchQuery, asking c: OneNASClient) async -> Bool {
        if await session.isBack() { return !Task.isCancelled }
        if !Task.isCancelled { missed(q, APIError.unreachable("Your OneNAS isn't answering."), asking: c) }
        return false
    }

    /// Files already showing for this very search stay when it couldn't be made again (it was pulled
    /// down, or come back to), and the strip above the tab bar says they're from before. A different
    /// search that couldn't be had says so, in place of files that aren't its own.
    private func missed(_ q: SearchQuery, _ error: Error, asking c: OneNASClient) {
        guard session.client === c else { return }
        let stays = shown == q && results.value != nil
        if case APIError.unreachable = error {
            session.wentQuiet()
            if stays, q == query { session.fellBehind() }
        }
        if !stays, q == query { results = .failed(error.localizedDescription) }
    }

    /// Reads again what's on screen, as far as it was loaded, so a file that was renamed or
    /// trashed from its own page is right in the list without the list starting over.
    private func renew(_ q: SearchQuery) async {
        guard let c = session.client, await isThere(for: q, asking: c) else { return }
        // The NAS gives at most 300 at a time; a longer list waits to be pulled down
        if let have = results.value?.results.count, have <= 300 {
            var again = q
            again.limit = max(q.limit, have)
            do {
                let fresh = try await c.search(again)
                // Only if nothing else changed the list meanwhile: another search, or more of this one
                if q == query, shown == q, results.value?.results.count == have { results = .here(fresh) }
            } catch is CancellationError {
                return
            } catch APIError.notSignedIn {
                return session.ended(for: c)
            } catch {
                return missed(q, error, asking: c)
            }
        }
        // Counts that never came (the page was left while they were out) are asked for again, or
        // the filters would stay missing, or keep the numbers of the search before
        guard countedFor != q, q == query, !Task.isCancelled, isCounted(q) else { return }
        if let now = try? await c.facets(q), q == query {
            facets = now
            countedFor = q
        }
    }

    private func more() async {
        guard fetching == nil, let asked = query, let have = results.value?.results.count, let c = session.client else { return }
        guard await session.isBack() else {
            if !Task.isCancelled, asked == query { stalled = true }
            return
        }
        var q = asked
        q.offset = have
        let reply: SearchResult
        do {
            reply = try await c.search(q)
        } catch is CancellationError {
            return      // the end of the list scrolled away: it asks again when it's back
        } catch APIError.notSignedIn {
            return session.ended(for: c)
        } catch {
            // Couldn't ask isn't "nothing more came": the list keeps its count, and says so
            if case APIError.unreachable = error { session.wentQuiet() }
            if asked == query { stalled = true }
            return
        }
        // Only if the list is still the one that was asked about, and no longer
        guard asked == query, case .here(var found) = results, found.results.count == have else { return }
        let known = Set(found.results.map(\.id))
        let fresh = reply.results.filter { !known.contains($0.id) }
        if fresh.isEmpty {
            // Nothing more came: the list ends here, and stops asking
            found.total = found.results.count
        } else {
            // The NAS says how many there are with every page, and under "Best match" it learns
            // of more as it goes: the count follows it, as the web's does
            found.results += fresh
            found.total = max(reply.total, found.results.count)
        }
        results = .here(found)
    }
}
