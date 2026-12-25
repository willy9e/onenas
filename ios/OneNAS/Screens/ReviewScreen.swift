import SwiftUI

/// Where OneNAS would like to file things, as the web app's Review: how many are waiting, the
/// folders they'd go to, and each suggestion with its reason and how sure OneNAS is. Say yes, no,
/// or somewhere else, to one file, to those that are ticked or to a whole group. The page can be
/// kept to some of them by the web's filters, and those kept as views. Opened on one group (as Home's
/// card opens it on the web), it shows that group's suggestions alone.
struct ReviewScreen: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    /// The group the suggestions shown are in, a folder ("" is the top folder) or a category. Nil is
    /// everything.
    private let group: String?
    /// What the page under a group's was kept to, and what its groups went by. By itself a group is a
    /// folder the files would go to.
    private let within: Filing.Filter

    @AccountOption("review.group") private var usualGrouping: Filing.Grouping
    @AccountOption("review.batch") private var batch: Int
    @AccountOption("review.reasons") private var showsReasons: Bool
    @AccountOption("review.confirm") private var asks: Bool

    @State private var review: Loaded<Review> = .waiting
    @State private var round = Round()
    /// The filter that was last asked for: a list for another isn't shown while the new one is on its way.
    @State private var asked: Filing.Filter?
    /// How many wait whatever the filter is, as the NAS last said. It and the filters stay on the page
    /// while a list loads.
    @State private var total: Int?
    @State private var views: Loaded<[Filing.SavedView]> = .waiting
    // What's chosen at the top of the page is for this visit, as on the web
    @State private var grouping: Filing.Grouping?
    @State private var kept = Filing.Filter()
    /// The two fields as they're being typed in.
    @State private var typedFolder = ""
    @State private var typedWords = ""
    /// How many more than usual were asked for with "Show more".
    @State private var extra = 0
    @State private var fetching = false
    @State private var allGroups = false

    /// Where files go that were given another place here, by suggestion. A group's page shares those of
    /// the page it was opened from: the same cards stand on both.
    @State private var ownPlaces: Filing.Places = [:]
    private let sharedPlaces: Binding<Filing.Places>?
    @State private var offers: [Filing.Offered] = []
    /// Suggestions whose rule the NAS is thinking about.
    @State private var wondering: Set<Int> = []
    @State private var picks = Upkeep.Picks<Int>()
    @State private var choosing: Choosing?
    /// A view on its way to being saved, and its name; and one that's to be deleted. That one is kept
    /// when the question has been answered: its name stands in it until it's off the screen.
    @State private var naming = false
    @State private var newName = ""
    @State private var deleting = false
    @State private var unwanted: Filing.SavedView?

    @State private var problem: String?
    @State private var said: Said?
    /// This is the page that's looked at: nothing has been opened over it.
    @State private var onScreen = false
    /// The list hasn't been scrolled to yet: its heading is on the screen or below it.
    @State private var aboveList = true

    init(group: String? = nil, within: Filing.Filter = .init(), places: Binding<Filing.Places>? = nil) {
        self.group = group
        self.within = within
        sharedPlaces = places
    }

    private var places: Filing.Places {
        get { sharedPlaces?.wrappedValue ?? ownPlaces }
        nonmutating set { if let sharedPlaces { sharedPlaces.wrappedValue = newValue } else { ownPlaces = newValue } }
    }

    struct Review {
        var rows: [QueueRow]
        /// Nil when the NAS didn't say: the page still works from the rows.
        var groups: SuggestionGroups?
        /// How many rows were asked for.
        var limit: Int
        /// How much the NAS had answered when this was asked for, see `Filing.Underway`.
        var asOf: Int

        /// How many the NAS counted: those of a group, or all that a filter leaves. Nil when it didn't
        /// say, or may have left some out: it names the biggest 200 groups at most, and an older NAS
        /// doesn't count the rest.
        func counted(in group: String?, of filter: Filing.Filter) -> Int? {
            guard let groups else { return nil }
            if let group { return groups.groups.first { ($0.key ?? "").onDisk == group.onDisk }?.n }
            if !filter.isFiltered { return groups.total }
            return groups.matching ?? (groups.groups.count < 200 ? groups.groups.reduce(0) { $0 + $1.n } : nil)
        }

        /// The rows are all there is. Then the page goes by them alone, and what it asks about is what
        /// it lists: the NAS counts a moment before or after it lists, and it counts files in other
        /// people's own folders too, which this account isn't shown.
        func isWhole(in group: String?, of filter: Filing.Filter) -> Bool {
            counted(in: group, of: filter).map { $0 <= limit } ?? (rows.count < limit)
        }

        /// The groups on the page, each with as many as are listed of it when those are all.
        func groups(of filter: Filing.Filter) -> [SuggestionGroup] {
            guard let groups else { return [] }
            return isWhole(in: nil, of: filter) ? groups.kept(to: rows, by: filter).groups : groups.groups
        }
    }

    /// A folder that's being picked, and what for.
    private enum Choosing: Identifiable {
        /// The file goes there at once.
        case elsewhere(QueueRow)
        /// It's put in the place that stands on the card.
        case place(QueueRow)
        /// All that are ticked go there.
        case several(Int)

        var id: String {
            switch self {
            case .elsewhere(let row): "e\(row.id)"
            case .place(let row): "p\(row.id)"
            case .several: "s"
            }
        }
    }

    /// What's being decided, on whichever of Review's pages it was asked for: those buttons wait.
    private var underway: Filing.Underway { .of(.review, session) }

    /// What the page is kept to, and what its groups go by.
    private var filter: Filing.Filter {
        guard group == nil else { return within }
        var now = kept
        now.by = grouping ?? usualGrouping
        return now
    }

    /// How many suggestions are asked for: the account's number, and as many again with each "Show
    /// more". A group's page has more to begin with, as on the web. The NAS sends 1,000 at most.
    private var limit: Int { min(1000, step + extra) }
    private var step: Int { group == nil ? batch : 500 }

    /// The page as a whole. Once the NAS has said what waits it stays, and only its list is loaded anew.
    private var page: Loaded<Int> {
        if let total { return .here(total) }
        if case .failed(let why) = review { return .failed(why) }
        return .waiting
    }

    /// The list, but not under a filter it wasn't asked for with: its buttons would be about other files.
    private var listed: Loaded<Review> { asked == filter ? review : .waiting }

    // ---------------------------------------------------------------- the page

    var body: some View {
        LoadedView(state: page, retry: refresh) { total in
            ScrollViewReader { scroll in
                Upkeep.Scroll {
                    if group == nil, total > 0 {
                        header(total)
                        if total > 1 || filter.isFiltered { choices.stepsBack(while: picks.isOn) }
                    }
                    LoadedPart(state: listed, retry: load) { list($0, of: total) }
                }
                .scrollDismissesKeyboard(.immediately)
                .pulledDown { await refresh() }
                .onChange(of: picks.isOn) {
                    guard picks.isOn else { return }
                    // A rule that's only being thought about stands where a card to tick belongs
                    offers.removeAll { !$0.moved }
                    // What can be ticked is under all the rest
                    if aboveList { withAnimation(.snappy) { scroll.scrollTo(Self.listID, anchor: .top) } }
                }
            }
        }
        .toolbar { if !picks.isOn { bars } }
        .sheet(item: $choosing) { what in picker(what) }
        .alert("Name this view", isPresented: $naming) {
            TextField("Name", text: $newName)
            Button("Cancel", role: .cancel) {}
            Button("Save", action: save).disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .alert("Delete the view “\(unwanted?.name ?? "")”?", isPresented: $deleting, presenting: unwanted) { view in
            Button("Cancel", role: .cancel) {}
            Button("Delete the view", role: .destructive) { delete(view) }
        } message: { _ in
            Text("Nothing waiting changes.")
        }
        .problem($problem)
        .said($said)
        .picking($picks, from: ids, title: "Review", id: "review") { pickBar }
        // A page that closes when its group has been decided leaves word for the one under it
        .follows(underway, by: String(describing: filter), problem: $problem, said: group == nil ? $said : nil, load: load)
        .task { if group == nil { await loadViews() } }
        .onAppear { onScreen = true }
        .onDisappear { onScreen = false }
    }

    private static let listID = "suggestions"

    /// What can be ticked: all that the page lists, but what the NAS is at.
    private var ids: [Int] {
        guard let review = listed.value else { return [] }
        return review.rows.filter { !isHeld($0, review) }.map(\.id)
    }

    /// The groups and the suggestions themselves: what changes with the filters.
    @ViewBuilder private func list(_ review: Review, of total: Int) -> some View {
        let entries = Filing.entries(review.rows, offers: offers), isWhole = review.isWhole(in: group, of: filter)
        if !review.rows.isEmpty || !isWhole {
            Group {
                if let group { groupHeader(group, review) } else { everything(review) }
                let groups = group == nil ? review.groups(of: filter) : []
                if !groups.isEmpty { groupsCard(groups, review) }
            }
            .stepsBack(while: picks.isOn)
        } else if entries.isEmpty {
            nothing(total)
        }
        if !entries.isEmpty {
            if !review.rows.isEmpty {
                SectionHeading("Most confident first" + (isWhole ? "" : " (top \(review.rows.count.formatted()))"))
                    .id(Self.listID)
                    .onGeometryChange(for: Bool.self) { $0.frame(in: .scrollView).minY > 0 } action: { aboveList = $0 }
            }
            // One card to a suggestion, side by side where there's room: each is its own decision.
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 14, alignment: .top)], spacing: 14) {
                ForEach(entries) { entry in
                    switch entry {
                    case .suggestion(let row): card(row, review)
                    case .offer(let offered):
                        Filing.RuleOfferCard(offer: offered.offer, moved: offered.moved, busy: underway.isAt(offered.id),
                                             make: { make(offered) }, close: { offers.removeAll { $0.id == offered.id } })
                            .stepsBack(while: picks.isOn)
                    }
                }
            }
        }
        if !isWhole, review.limit < 1000 {
            PagingButton(busy: fetching) { Task { await more() } }
        }
    }

    private func card(_ row: QueueRow, _ review: Review) -> some View {
        Filing.SuggestionCard(row: row, to: place(of: row), canEdit: session.canEdit, showsReasons: showsReasons,
                              busy: underway.holds(row.id, asOf: review.asOf) || wondering.contains(row.id),
                              waits: underway.atMany?.has(row) == true,
                              picked: picks.isOn ? picks.has(row.id) : nil) { answer($0, to: row, in: review) }
    }

    /// The NAS is at it, by itself or with many others, or done with it already.
    private func isHeld(_ row: QueueRow, _ review: Review) -> Bool {
        underway.holds(row.id, asOf: review.asOf) || underway.atMany?.has(row) == true
    }

    // ---------------------------------------------------------------- the bars

    @ToolbarContentBuilder private var bars: some ToolbarContent {
        if underway.atMany != nil {
            ToolbarItem(placement: .topBarTrailing) { ProgressView() }
        }
        ToolbarItem(placement: .topBarTrailing) {
            PageLink { ReviewHistoryView() } label: { Text("History") }
                .accessibilityIdentifier("reviewHistory")
        }
        ToolbarItem(placement: .topBarTrailing) { menu }
    }

    private var menu: some View {
        Menu {
            if session.canEdit {
                // In a section of its own: at the top of the menu itself VoiceOver is told it's "selected"
                Section {
                    Button("Select", systemImage: "checkmark.circle") { picks.start() }
                        .disabled(ids.isEmpty)
                        .accessibilityIdentifier("reviewSelect")
                }
                if group == nil, filter.isFiltered {
                    if let view = views.value?.first(where: { $0.filter == filter }) {
                        Button("Delete this view…", systemImage: "trash", role: .destructive) { (unwanted, deleting) = (view, true) }.tint(.red)
                    } else {
                        Button("Save this view…", systemImage: "plus", action: name)
                    }
                }
            }
            Section {
                // The web's options for the page, under its names for them
                Toggle("The AI's reasons", isOn: $showsReasons)
                if session.canEdit { Toggle("Ask before approving many at once", isOn: $asks) }
                Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("review")) }
            }
        } label: {
            Label("View", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("reviewMenu")
    }

    /// What can be done with those that are ticked. The web's words for it are "Approve selected" and
    /// "Reject selected"; another folder for several is this app's own.
    private var pickBar: some View {
        let n = picks.count, files = Upkeep.count(n, "file", "files")
        return Group {
            Upkeep.MayAskButton(asks: asks, question: Filing.question(approve: true, n), detail: goElsewhere(.these(Array(picks.ids))),
                                yes: "Approve \(n.formatted())", action: { decidePicked(approve: true) }) {
                FilesExtra.BulkLabel(title: "Approve", icon: "checkmark.circle")
            }
            .accessibilityLabel("Approve \(files)")
            .accessibilityIdentifier("reviewPickApprove")
            FilesExtra.BulkButton(title: "Move to…", icon: "folder", says: "Move \(files) to a folder you choose") { choosing = .several(n) }
                .accessibilityIdentifier("reviewPickFolder")
            FilesExtra.BulkButton(title: "Reject", icon: "xmark.circle", says: "Reject \(files)") { decidePicked(approve: false) }
                .accessibilityIdentifier("reviewPickReject")
        }
        .buttonStyle(FilesExtra.BulkPress())
        .disabled(picks.isEmpty || underway.isBusy)
    }

    private func picker(_ what: Choosing) -> some View {
        switch what {
        case .elsewhere(let row):
            FolderPicker(title: "Move to", action: "Move here") { approve(row, to: $0 + "/" + Upkeep.name(path(of: row))) }
        case .place(let row):
            FolderPicker { places[row.id] = .init(row: row, to: $0 + "/" + Upkeep.name(path(of: row))) }
        case .several(let n):
            FolderPicker(title: "Move \(Upkeep.count(n, "file", "files")) to", action: "Move here") { decidePicked(approve: true, into: $0) }
        }
    }

    // ---------------------------------------------------------------- the headings

    @ViewBuilder private func nothing(_ total: Int) -> some View {
        Group {
            if group != nil {
                EmptyNote(icon: "checkmark.circle", title: "Nothing to review",
                          text: within.isFiltered ? "Nothing here that matches your filters is waiting now." : "Nothing here is waiting now.")
            } else if total == 0 {
                EmptyNote(icon: "checkmark.circle", title: "Nothing to review", text: "When OneNAS isn't sure where a file belongs, it asks here.")
            } else {
                EmptyNote(icon: "line.3.horizontal.decrease.circle", title: "Nothing matches",
                          text: (total == 1 ? "The one that's waiting is" : "The \(total.formatted()) that are waiting are") + " left out by these filters.") {
                    Button("Show everything") { show(.init(by: filter.by)) }.buttonStyle(.quiet)
                }
            }
        }
        .padding(.vertical, 32)
    }

    /// Everything that's waiting: the number, and the web app's promise.
    private func header(_ total: Int) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            BigNumber(value: total.formatted(), words: total == 1 ? "filing suggestion waiting" : "filing suggestions waiting")
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("reviewTotal")
            Text("Nothing moves until you approve it, and every move can be undone in History.")
                .font(.footnote).foregroundStyle(Theme.muted)
            Filing.TakesLong(underway: underway)
        }
        .padding(.bottom, 4)
    }

    /// One button for all of it, or for all that the filters leave.
    @ViewBuilder private func everything(_ review: Review) -> some View {
        let n = matching(review), more = isMore(review)
        if filter.isFiltered || (session.canEdit && n > 1) {
            Flow(spacing: 12, lineSpacing: 10) {
                if filter.isFiltered {
                    Text("\(n.formatted())\(more ? " or more" : "") \(n == 1 ? "matches" : "match") these filters")
                        .font(.subheadline).foregroundStyle(Theme.ink)
                        .accessibilityIdentifier("reviewMatching")
                }
                if session.canEdit, n > 1 {
                    button(more ? "Approve all" : "Approve \(Filing.allOf(n))", approve: true, n, orMore: more, about: review)
                        .buttonStyle(.quiet)
                        .accessibilityIdentifier("reviewApproveAll")
                }
            }
            .disabled(underway.isBusy)
        }
    }

    /// One group's worth: where they'd go, how many and how sure, and yes or no to all of them.
    private func groupHeader(_ key: String, _ review: Review) -> some View {
        let n = waiting(in: key, review)
        let sure = review.groups?.groups.first { ($0.key ?? "").onDisk == key.onDisk }?.avgConf
        let facts = [Upkeep.count(n, "file", "files"), sure.map { "\(Int(($0 * 100).rounded()))% sure" }, filter.isFiltered ? "matching your filters" : nil]
        return VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(filter.by.title).font(.footnote).foregroundStyle(Theme.muted)
                Text(filter.by.label(key)).font(.title2.weight(.bold)).foregroundStyle(Theme.ink).lineLimit(3, large: nil)
                Text(facts.compactMap { $0 }.joined(separator: " · ")).font(.subheadline).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            if session.canEdit {
                Flow(spacing: 8, lineSpacing: 0) {
                    button("Approve \(min(n, Filing.Lot.most).formatted())", approve: true, n, in: key, about: review)
                        .buttonStyle(.primary)
                    button("Reject", approve: false, n, in: key, about: review)
                        .buttonStyle(.doorLink)
                        .opacity(underway.isBusy ? 0.45 : 1)
                }
                .disabled(underway.isBusy)
            }
            Filing.TakesLong(underway: underway)
        }
        .padding(.bottom, 4)
    }

    /// How many the filters leave, all groups together.
    private func matching(_ review: Review) -> Int {
        guard let groups = review.groups, !review.isWhole(in: nil, of: filter) else { return review.rows.count }
        return review.counted(in: nil, of: filter) ?? groups.groups.reduce(0) { $0 + $1.n }
    }

    /// With a filter there may be more than that, when the NAS counted no more than the biggest 200 groups.
    private func isMore(_ review: Review) -> Bool {
        review.groups != nil && review.counted(in: nil, of: filter) == nil && !review.isWhole(in: nil, of: filter)
    }

    /// How many are waiting in the group the page is about: those it lists, or as many as the NAS
    /// counted when there are more.
    private func waiting(in key: String, _ review: Review) -> Int {
        review.isWhole(in: key, of: filter) ? review.rows.count : review.counted(in: key, of: filter) ?? review.rows.count
    }

    // ---------------------------------------------------------------- the filters

    /// The web's views and filters: the views on a line of their own once there are any, or something
    /// to save as one. What the groups go by is chosen on their card.
    private var choices: some View {
        VStack(alignment: .leading, spacing: 12) {
            if filter.isFiltered || views.value?.isEmpty == false { viewStrip }
            Flow(spacing: 8, lineSpacing: 10) {
                Upkeep.Choice(name: "Confidence", value: $kept.sure, options: Filing.sures(with: kept.sure))
                    .accessibilityIdentifier("reviewSure")
                Upkeep.Choice(name: "Type", value: $kept.kind, options: Filing.choices(Filing.kinds, with: kept.kind))
                    .accessibilityIdentifier("reviewKind")
            }
            // Side by side while both have room for what's typed
            let layout = typeSize > .large ? AnyLayout(VStackLayout(spacing: 8)) : AnyLayout(HStackLayout(spacing: 8))
            layout {
                Filing.WordsField(prompt: "In folder…", name: "Only files in a folder", icon: "folder", typed: $typedFolder,
                                  id: "reviewFolderWords", apply: takeWords)
                Filing.WordsField(prompt: "Name contains…", name: "Only names containing", typed: $typedWords, id: "reviewNameWords", apply: takeWords)
            }
            .frame(maxWidth: 560)
        }
    }

    private var viewStrip: some View {
        Strip(bleed: 16, reach: 5) {
            viewChip("Everything", .init(by: usualGrouping))
            ForEach(Array((views.value ?? []).enumerated()), id: \.offset) { _, view in
                viewChip(view.name, view.filter)
                    .contextMenu {
                        if session.canEdit {
                            Button("Delete this view…", systemImage: "trash", role: .destructive) { (unwanted, deleting) = (view, true) }.tint(.red)
                        }
                    }
            }
            if session.canEdit, filter.isFiltered, views.value?.contains(where: { $0.filter == filter }) != true {
                Button(action: name) { SearchChip(text: "Save this view", icon: "plus") }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("reviewSaveView")
            }
        }
    }

    /// A view as a chip, filled while the page is kept to it. Tapping it again shows everything.
    private func viewChip(_ name: String, _ its: Filing.Filter) -> some View {
        let on = its == filter
        return Button { show(on ? .init(by: usualGrouping) : its) } label: { SearchChip(text: name, on: on) }
            .buttonStyle(.plain)
            .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// Keeps the page to a view, or to nothing.
    private func show(_ its: Filing.Filter) {
        grouping = its.by == usualGrouping ? nil : its.by
        kept = its
        (typedFolder, typedWords) = (its.folder, its.words)
    }

    /// Keeps the page to what stands in the two fields.
    private func takeWords() {
        (kept.folder, kept.words) = (typedFolder.trimmingCharacters(in: .whitespaces), typedWords.trimmingCharacters(in: .whitespaces))
    }

    /// Asks for the name of a new view, and has one to offer.
    private func name() {
        // Words that are still being typed are meant to be in it
        takeWords()
        newName = Filing.name(for: filter)
        naming = true
    }

    private func save() {
        let name = String(newName.trimmingCharacters(in: .whitespacesAndNewlines).prefix(Filing.SavedView.longest)), filter = filter
        guard !name.isEmpty else { return }
        change(saying: "View saved") { try Filing.SavedView.adding(.init(name: name, filter: filter), to: $0) }
    }

    private func delete(_ view: Filing.SavedView) {
        change(saying: "View deleted") { list in
            var left = list
            if let at = left.firstIndex(of: view) { left.remove(at: at) }
            return left
        }
    }

    /// Changes the views, which are one list for everybody who has Review. The NAS takes it whole: so
    /// it's read again first, and what somebody else did to it meanwhile isn't undone.
    private func change(saying words: String, _ how: @escaping ([Filing.SavedView]) throws -> [Filing.SavedView]) {
        Task {
            var now: [Filing.SavedView]?
            problem = await session.attempt { c in now = try await c.keepViews(try how(try await c.savedViews())) }
            guard let now else { return }
            views = .here(now)
            said = Said(words)
        }
    }

    // ---------------------------------------------------------------- the groups

    private func groupsCard(_ all: [SuggestionGroup], _ review: Review) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            NameAndAmount {
                Upkeep.Choice(name: "Group by", value: Binding(get: { filter.by }, set: { grouping = $0 }),
                              options: Filing.Grouping.allCases.map { ($0, $0.title) }, bare: true)
                    .accessibilityIdentifier("reviewGroupBy")
            } amount: {
                Text(filter.by.count(all.count)).font(.footnote).foregroundStyle(Theme.muted)
            }
            Upkeep.Lines(leading: false) {
                ForEach(allGroups ? all : Array(all.prefix(6)), id: \.self) { one in groupRow(one, review) }
            }
            if all.count > 6 { Upkeep.More(total: all.count, open: $allGroups) }
            if all.count >= 200 {
                Text("Showing the 200 biggest groups.").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        .card()
    }

    private func groupRow(_ one: SuggestionGroup, _ review: Review) -> some View {
        let key = one.key ?? "", filter = filter
        // There are as many of these buttons as groups: to VoiceOver each says which it's about
        let which = "\(Upkeep.count(one.n, "file", "files")), \(filter.by.label(one.key))"
        return VStack(alignment: .leading, spacing: 8) {
            PageLink { ReviewScreen(group: key, within: filter, places: $ownPlaces) } label: {
                HStack(alignment: .top, spacing: 10) {
                    NameAndAmount(spacing: 26) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(filter.by.label(one.key)).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                                .lineLimit(2, large: nil).truncationMode(.middle)
                            if !one.examples.isEmpty {
                                Text(one.examples.joined(separator: ", ")).font(.footnote).foregroundStyle(Theme.muted)
                                    .lineLimit(1, large: 3).truncationMode(.middle)
                            }
                        }
                        .multilineTextAlignment(.leading)
                    } amount: {
                        VStack(alignment: typeSize.isAccessibilitySize ? .leading : .trailing, spacing: 2) {
                            Text(Upkeep.count(one.n, "file", "files")).font(.subheadline).foregroundStyle(Theme.ink)
                            if let sure = one.avgConf {
                                Text("\(Int((sure * 100).rounded()))% sure").font(.footnote).foregroundStyle(Theme.muted)
                            }
                        }
                        .lineLimit(1)
                    }
                    Chevron().padding(.top, 3)
                }
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            if session.canEdit {
                Flow(spacing: 6, lineSpacing: 0) {
                    button("Approve \(min(one.n, Filing.Lot.most).formatted())", approve: true, one.n, in: key, about: review)
                        .buttonStyle(.quiet)
                        .accessibilityLabel("Approve \(which)")
                    button("Reject", approve: false, one.n, in: key, about: review)
                        .buttonStyle(.doorLink)
                        .opacity(underway.isBusy ? 0.45 : 1)
                        .accessibilityLabel("Reject \(which)")
                }
                .font(.subheadline)
                .disabled(underway.isBusy)
                // The finger's room around Reject is taken from the spacing around the row
                .padding(.vertical, -2)
            }
        }
    }

    // ---------------------------------------------------------------- deciding on many

    /// A button that decides many files at once: all that the page is kept to, or a group of them.
    /// Its question is about `review`, what the page listed when it asked, and so is the answer.
    private func button(_ title: String, approve: Bool, _ n: Int, orMore: Bool = false, in key: String? = nil, about review: Review) -> some View {
        let which = Self.asked(about: orMore ? .max : n, to: key, in: review.rows, of: filter, upto: review.groups?.newest)
        return Upkeep.MayAskButton(title, asks: asks,
                                   question: Filing.question(approve: approve, n, in: key.map(filter.by.label), all: key == nil, orMore: orMore,
                                                             filtered: filter.isFiltered),
                                   detail: approve ? goElsewhere(which) : nil,
                                   yes: key == nil ? title : "\(approve ? "Approve" : "Reject") \(min(n, Filing.Lot.most).formatted())") {
            // On a group's own page there's nothing left to show after it, so it goes back where it came from
            decide(which, approve: approve, closes: group != nil)
        }
    }

    /// What a question about `n` files was about. When the page lists every one of them it's those, and
    /// nothing that came in since is moved unseen. When there are more than the page lists, the NAS finds
    /// them: up to the newest it had counted (`upto`), as for the web app, or, when it doesn't say which that
    /// was, whatever is waiting when it's asked.
    nonisolated static func asked(about n: Int, to group: String?, in rows: [QueueRow], of filter: Filing.Filter = .init(),
                                  upto: Int? = nil) -> Filing.Underway.Many {
        let key = group?.onDisk
        let these = rows.filter { key == nil || filter.group(of: $0).onDisk == key }
        if these.count >= n { return .these(these.map(\.id)) }
        if upto != nil || filter.isFiltered || (group != nil && filter.by != .to) { return .lot(.init(filter: filter, group: group, upto: upto)) }
        return group.map { .folder($0) } ?? .everything
    }

    private func decidePicked(approve: Bool, into folder: String? = nil) {
        // In the order they're listed
        let ids = (review.value?.rows ?? []).map(\.id).filter(picks.has)
        guard !ids.isEmpty else { return }
        picks.stop()
        decide(.these(ids), approve: approve, into: folder)
    }

    /// Has the NAS decide many at once. Files that were given another place here go there, or all of
    /// them to `folder`.
    private func decide(_ which: Filing.Underway.Many, approve: Bool, into folder: String? = nil, closes: Bool = false) {
        let underway = underway, me = session.config?.me, byNumber = session.config?.countsOthersFiles == true
        var given: [Int: String] = [:], old: [Int: String] = [:]
        if approve {
            for row in Self.listed(review.value?.rows ?? [], and: places, of: filter) where which.has(row) {
                let to = folder.map { $0 + "/" + Upkeep.name(path(of: row)) } ?? path(of: row)
                // A rule that's made here can have a file wait to go where it is: that one isn't for the NAS either
                if folder != nil || isChanged(row) || to.onDisk == row.fromPath.onDisk { given[row.id] = to }
                old[row.id] = row.fromPath
            }
        }
        Task { [given, old] in
            var done: [Int] = []
            let went = await underway.many(which) { c in
                let (result, stopped) = try await Filing.decide(which, approve: approve, sendingTo: given, from: old, byNumber: byNumber, on: c)
                done = result.done
                let trouble = Self.trouble(result, approve: approve, stopped: stopped)
                return (result.done, result.done.isEmpty ? trouble : trouble.map { Problem.titled("Not all of them", $0) })
            }
            for id in done { places[id] = nil }
            // When something went wrong that's said instead, with how many went well
            guard went else { return }
            // None, when all of them had been decided somewhere else meanwhile
            let words = done.isEmpty ? nil : Filing.decided(done.count, approve: approve)
            let news = words.map { approve ? Said($0, see: .moves, me: me) : Said($0) }
            // By now a file may have been opened over the page, and that's not to be closed with it
            if closes, onScreen {
                if let news { underway.tell(news) }
                dismiss()
            } else if let news {
                said = news
            }
        }
    }

    /// What to say about the files of many that nothing came of. One that was decided already, on the
    /// web or by a go before this one, isn't among them. `stopped` is why it ended early.
    nonisolated static func trouble(_ result: BulkResult, approve: Bool, stopped: String? = nil) -> String? {
        let failed = result.failed.filter { $0.error != Filing.notWaiting }
        guard !failed.isEmpty || stopped != nil else { return nil }
        let done = result.done.isEmpty ? nil : Filing.decided(result.done.count, approve: approve) + "."
        let not = failed.isEmpty ? nil : "\(failed.count.formatted()) couldn't be \(approve ? "moved" : "rejected"):" + Filing.reasons(failed.map(\.error))
        return [done, not, stopped].compactMap { $0 }.joined(separator: not != nil && stopped != nil ? "\n" : " ")
    }

    /// What's on the page, and the files that were given another place on a group's own page. Of a long list
    /// this one has only the first, and those may not be among them. Only what the filter lets through, though:
    /// which type a file is, a question about many doesn't look at.
    nonisolated static func listed(_ rows: [QueueRow], and places: Filing.Places, of filter: Filing.Filter = .init()) -> [QueueRow] {
        let here = Set(rows.map(\.id))
        return rows + places.values.map(\.row).filter { !here.contains($0.id) && filter.takes(kind: $0.kind) }.sorted { $0.id < $1.id }
    }

    /// The web's question says they go where OneNAS suggested. Some may have been given another place.
    private func goElsewhere(_ which: Filing.Underway.Many) -> String? {
        let some = Self.listed(review.value?.rows ?? [], and: places, of: filter).contains { isChanged($0) && which.has($0) }
        return some ? "Files you gave another place here go there." : nil
    }

    // ---------------------------------------------------------------- one by one

    private func answer(_ answer: Filing.SuggestionCard.Answer, to row: QueueRow, in review: Review) {
        switch answer {
        case .approve: approve(row, to: path(of: row))
        case .elsewhere: choosing = .elsewhere(row)
        case .folder: choosing = .place(row)
        case .reject: reject(row)
        case .rule: wonder(about: row)
        case .pick: picks.tap(row.id)
        }
    }

    /// What stands on a suggestion's card as its file's place, for the field there.
    private func place(of row: QueueRow) -> Binding<String> {
        Binding(get: { places[row.id]?.to ?? row.toPath }, set: { places[row.id] = $0 == row.toPath ? nil : .init(row: row, to: $0) })
    }

    /// Where a file goes: what was put on its card, or what OneNAS suggested.
    private func path(of row: QueueRow) -> String { places[row.id].map { Filing.path($0.to, insteadOf: row.toPath) } ?? row.toPath }
    private func isChanged(_ row: QueueRow) -> Bool { path(of: row) != row.toPath }

    /// How far down the list a suggestion's card is, for what may stand there after it.
    private func spot(of row: QueueRow) -> Int {
        Filing.entries(review.value?.rows ?? [], offers: offers).firstIndex { $0.id == row.id } ?? 0
    }

    /// Sends a file to `path`. When that's another folder than OneNAS suggested, a rule is offered in
    /// the card's place, so the next ones like it go there by themselves. Rules are the owner's.
    private func approve(_ row: QueueRow, to path: String) {
        guard path.onDisk != row.fromPath.onDisk else { return said = Said(Filing.thereAlready) }
        let underway = underway, me = session.config?.me, folder = Upkeep.folder(path), spot = spot(of: row)
        let learns = Page.rules.isOpen(to: me) && !folder.isEmpty && folder != Upkeep.folder(row.toPath)
        Task {
            var offer: Filing.RuleOffer?
            let went = await underway.one(row.id) { c in
                try await c.approveOne(row.id, to: path)
                // Not for every file there's something to go by: then there's no rule to offer
                if learns { offer = try? await c.ruleOffer(for: row.id, into: folder) }
            }
            guard went else { return }
            places[row.id] = nil
            if let offer { put(.init(id: row.id, offer: offer, moved: true, place: spot)) }
            said = Said("Moved", see: .moves, me: me)
        }
    }

    private func reject(_ row: QueueRow) {
        let underway = underway
        Task {
            guard await underway.one(row.id, { try await $0.reject(row.id) }) else { return }
            places[row.id] = nil
            said = Said("Rejected")
        }
    }

    /// Asks the NAS what a rule for files like this one would be, for the folder on its card.
    private func wonder(about row: QueueRow) {
        let folder = Upkeep.folder(path(of: row)), spot = spot(of: row)
        guard wondering.insert(row.id).inserted else { return }
        Task {
            var offer: Filing.RuleOffer?
            let why = await session.attempt { offer = try await $0.ruleOffer(for: row.id, into: folder) }
            wondering.remove(row.id)
            if let why { problem = why }
            // Its card is for ticking by now
            guard let offer, !picks.isOn else { return }
            put(.init(id: row.id, offer: offer, place: spot))
        }
    }

    private func put(_ offered: Filing.Offered) { offers = offers.filter { $0.id != offered.id } + [offered] }

    /// Makes the rule. Others that wait may go somewhere else for it, so the list is read again after.
    private func make(_ offered: Filing.Offered) {
        let underway = underway, me = session.config?.me
        Task {
            var made: Filing.RuleMade?
            guard await underway.one(offered.id, { made = try await $0.makeRule(from: offered.id, into: offered.offer.folder) }), let made else { return }
            offers.removeAll { $0.id == offered.id }
            said = Said(Filing.made(made), see: .rules, me: me)
        }
    }

    // ---------------------------------------------------------------- loading

    private func refresh() async {
        await load()
        if group == nil { await loadViews() }
    }

    /// The groups come with the rows, as the web app asks for both. The rows are what the page
    /// can't do without.
    private func load() async {
        let group = group, filter = filter, limit = limit, asOf = underway.answers
        if asked != filter {
            // What's here is for another one
            if asked != nil {
                review = .waiting
                offers = []
                picks.keep([])
            }
            asked = filter
        }
        await session.load($review, round: $round) { c in
            async let groups = try? c.waitingGroups(filter)
            let rows = try await c.waiting(filter, in: group, limit: limit).filter { $0.status == "pending" }
            let now = await Review(rows: rows, groups: groups, limit: limit, asOf: asOf)
            // Another filter was chosen meanwhile. Its own list may have been called off with the page,
            // and this one isn't to stand in for it
            guard asked == filter else { throw CancellationError() }
            return now
        }
        guard asked == filter, let now = review.value else { return }
        let isAll = group == nil && !filter.isFiltered && now.isWhole(in: nil, of: filter)
        total = isAll ? now.rows.count : now.groups?.total ?? total ?? now.rows.count
        picks.keep(now.rows.map(\.id))
        offers.removeAll { offered in !offered.moved && !now.rows.contains { $0.id == offered.id } }
        await recount()
    }

    /// An offer says how many others wait that would go where it goes. That was so when it was made: some
    /// may have been decided since.
    private func recount() async {
        for offered in offers {
            guard let now = try? await session.client?.ruleOffer(for: offered.id, into: offered.offer.folder),
                  let at = offers.firstIndex(where: { $0.id == offered.id }) else { continue }
            offers[at].offer.waiting = now.waiting
        }
    }

    /// As many again under those that are here.
    private func more() async {
        let was = extra
        extra += step
        fetching = true
        await load()
        fetching = false
        // They couldn't be had: the next tap asks for the same ones
        if let now = review.value, now.limit < limit { extra = was }
    }

    /// The page does without the views when they can't be had.
    private func loadViews() async { await session.load($views) { try await $0.savedViews() } }
}
