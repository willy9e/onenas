import SwiftUI

/// Every filter a search can have, under the web's headings and with its counts: what the web has
/// beside its results, or in a drawer where the window is narrow. The search changes with Done.
struct SearchFiltersSheet: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    /// The search as it was when the sheet came up.
    private var was: FullSearch
    private var ways: SearchWays
    private var apply: (FullSearch) -> Void
    @State private var draft: FullSearch
    /// The sizes as they're typed. What the NAS takes is made of them.
    @State private var least: String
    @State private var most: String
    @State private var counts: Counts
    /// What `counts` were counted for.
    @State private var countedFor: [String: String]?
    /// The NAS's folders, to offer while one is typed.
    @State private var folders: [String] = []
    @State private var choosingFolder = false
    /// The filters whose lists are shown to their end.
    @State private var whole: Set<SearchFilter> = []
    @FocusState private var typing: Field?

    private enum Field { case least, most, ending, folder }

    /// How many files each value would leave.
    private enum Counts {
        case waiting
        case here(Facets)
        /// The NAS doesn't count for this account or this search, or couldn't be asked: what there is
        /// to pick is offered without numbers, as far as the app knows of it.
        case unknown
    }

    /// `facets` are what was counted for this very search, if it was.
    init(_ search: FullSearch, facets: Facets?, ways: SearchWays, apply: @escaping (FullSearch) -> Void) {
        (self.was, self.ways, self.apply) = (search, ways, apply)
        _draft = State(initialValue: search)
        _least = State(initialValue: Narrowing.size(search.least))
        _most = State(initialValue: Narrowing.size(search.most))
        _counts = State(initialValue: facets.map { .here($0) } ?? .waiting)
        _countedFor = State(initialValue: facets.map { _ in search.facetParams(by: ways) })
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { sheet in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        if case .waiting = counts {
                            ProgressView("Loading filters…").font(.subheadline).foregroundStyle(Theme.muted)
                                .frame(maxWidth: .infinity).padding(.vertical, 24)
                        } else {
                            ForEach(SearchFilter.allCases.filter { !rows($0).isEmpty }, id: \.self) { list($0) }
                            years
                        }
                        dates
                        size
                        ending
                        folder.id(Field.folder)
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 28)
                    .frame(maxWidth: 720)
                    .frame(maxWidth: .infinity)
                }
                .scrollDismissesKeyboard(.interactively)
                // The folders offered stand under the field, where the keyboard would cover them
                .onChange(of: typing == .folder ? draft.folder : nil) { _, typed in
                    if typed != nil { withAnimation(.easeOut(duration: 0.2)) { sheet.scrollTo(Field.folder, anchor: .bottom) } }
                }
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Filters")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        guard let asked else { return }
                        apply(asked)
                        dismiss()
                    }
                    .disabled(asked == nil)
                    .accessibilityIdentifier("searchFiltersDone")
                }
                if isNarrowed {
                    ToolbarItem(placement: .bottomBar) {
                        Button("Clear all") { clear() }
                            .accessibilityIdentifier("searchFiltersClear")
                    }
                }
                // The number pad has no key that says it's done
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") { typing = nil }
                }
            }
            .sheet(isPresented: $choosingFolder) { FolderPicker(title: "Folder") { draft.folder = $0 } }
            .task(id: Counting(params: toCount?.facetParams(by: ways), returns: session.returns)) { await count() }
            .task { await findFolders() }
        }
        // Pulled down by mistake, what was picked would be gone
        .interactiveDismissDisabled(asked != was)
    }

    /// The search as it's put together here. Nil while something typed can't be read.
    private var asked: FullSearch? {
        guard let least = Narrowing.size(typed: least), let most = Narrowing.size(typed: most), let ending = typedEnding else { return nil }
        var search = draft
        (search.least, search.most, search.ext) = (least, most, ending)
        search.folder = Narrowing.folder(typed: search.folder, among: folders)
        return search
    }

    /// What the counts are for. Not while a folder is being typed: half its name leaves no files, and all
    /// the lists over the field would go, and it with them.
    private var toCount: FullSearch? { typing == .folder ? nil : asked }

    private var isNarrowed: Bool { asked.map { !Narrowing.all(in: $0).isEmpty } ?? true }

    private func clear() {
        typing = nil
        draft = Narrowing.cleared(draft)
        (least, most) = ("", "")
    }

    // ---------------------------------------------------------------- picked from a list

    /// Something to pick, with how many files it would leave when that's known.
    private struct Row: Hashable {
        var value: String
        var count: Int?
    }

    /// How many of a list are shown before it's asked for whole: about three lines of them.
    private static let first = 12

    /// What there is to pick, most files first. What's in force is always among it, so that it can be
    /// taken off again even when it left nothing.
    private func rows(_ filter: SearchFilter) -> [Row] {
        // A folder has a field of its own, further down, and who's in the photo isn't picked here
        guard filter != .folder, filter != .person else { return [] }
        let there: [Row] = if case .here(let facets) = counts {
            filter.rows(in: facets).filter { $0.n > 0 }.map { Row(value: $0.v, count: $0.n) }
        } else {
            Self.known(filter, config: session.config).map { Row(value: $0) }
        }
        let lost = filter.values(in: draft.base).filter { value in !there.contains { $0.value == value } }
        return lost.map { Row(value: $0) } + there
    }

    /// What can be picked without the NAS's counts.
    private static func known(_ filter: SearchFilter, config: ServerConfig?) -> [String] {
        switch filter {
        case .kind: Options.list(.kinds, config: config).map(\.value)
        case .category: Options.list(.categories, config: config).map(\.value)
        case .docType: config?.docTypes ?? []
        case .person, .correspondent, .tag, .folder: []
        }
    }

    private func list(_ filter: SearchFilter) -> some View {
        let all = rows(filter), picked = Set(filter.values(in: draft.base)), isWhole = whole.contains(filter)
        // One that's in force shows wherever in the list it stands
        let some = all.enumerated().filter { isWhole || $0.offset < Self.first || picked.contains($0.element.value) }.map(\.element)
        return TitledCard(title: filter.title) {
            if filter == .docType {
                // There are many of these: they stand under the NAS's headings
                ForEach(DocType.grouped(some.map(\.value), by: session.config?.docTypeGroups)) { group in
                    if let label = group.label { Text(label).font(.footnote).foregroundStyle(Theme.muted).accessibilityAddTraits(.isHeader) }
                    chips(some.filter { group.types.contains($0.value) }, filter, picked)
                }
            } else {
                chips(some, filter, picked)
            }
            if some.count < all.count {
                TextButton("Show all \(all.count)", small: true) { whole.insert(filter) }
                    .accessibilityLabel("Show all \(all.count) under \(filter.title)")
            }
        }
    }

    private func chips(_ rows: [Row], _ filter: SearchFilter, _ picked: Set<String>) -> some View {
        Flow(spacing: 8, lineSpacing: 8) {
            ForEach(rows, id: \.value) { row in
                chip(filter.name(row.value), row.count, on: picked.contains(row.value)) { filter.toggle(row.value, in: &draft.base) }
            }
        }
    }

    private func chip(_ words: String, _ count: Int?, on: Bool, _ pick: @escaping () -> Void) -> some View {
        Button(action: pick) { SearchChip(text: words, count: count, on: on) }
            .buttonStyle(.plain)
            .accessibilityLabel([words, count.map(FilesExtra.files)].compactMap { $0 }.joined(separator: ", "))
            .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The web's list of years, the last dozen: one tap for the first and the last day of one.
    @ViewBuilder private var years: some View {
        if case .here(let facets) = counts, !facets.year.isEmpty {
            TitledCard(title: "Year") {
                Flow(spacing: 8, lineSpacing: 8) {
                    ForEach(facets.year.prefix(Self.first), id: \.v) { row in
                        let on = draft.year == row.v
                        chip(String(row.v), row.n, on: on) { draft.year = on ? nil : row.v }
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- set by hand

    /// The days there are to pick from.
    private static let days = (first: Dates.day("1970-01-01") ?? .distantPast, last: Dates.day("2100-12-31") ?? .distantFuture)

    private var dates: some View {
        TitledCard(title: "Date") {
            VStack(spacing: 4) {
                // The first can't be picked after the last
                day("From", $draft.from, Self.days.first, Dates.day(draft.to) ?? Self.days.last)
                day("To", $draft.to, Dates.day(draft.from) ?? Self.days.first, Self.days.last)
            }
            Text("By the day a file last changed.").font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
    }

    /// A day, or none: then the search is open at that end.
    private func day(_ label: String, _ text: Binding<String>, _ first: Date, _ last: Date) -> some View {
        // A search that was saved can have its days the wrong way round
        let range = first...max(first, last), large = typeSize.isAccessibilitySize
        let picker = Dates.day(text.wrappedValue).map { picked in
            DatePicker(label, selection: Binding(get: { picked }, set: { text.wrappedValue = Dates.dayText($0) }), in: range, displayedComponents: .date)
                .labelsHidden()
        }
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Text(label).foregroundStyle(Theme.ink).accessibilityHidden(true)
                Spacer(minLength: 8)
                if !large { picker }
                Toggle(label, isOn: Binding(get: { !text.wrappedValue.isEmpty }, set: { on in
                    // It starts out with today, or as near to it as the other day lets it
                    text.wrappedValue = on ? Dates.dayText(min(max(.now, range.lowerBound), range.upperBound)) : ""
                }))
                .tint(Theme.shared.track)
                .labelsHidden()
            }
            .frame(minHeight: 44)
            if large { picker }
        }
    }

    private var size: some View {
        TitledCard(title: "Size (MB)") {
            let line = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10)) : AnyLayout(HStackLayout(spacing: 10))
            line {
                field("min", $least, .least, spoken: "At least, in megabytes")
                field("max", $most, .most, spoken: "At most, in megabytes")
            }
            if let trouble = Self.trouble(least, most) { warning(trouble) }
        }
    }

    private func warning(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true).aloud(words)
    }

    private func field(_ hint: String, _ text: Binding<String>, _ field: Field, spoken: String) -> some View {
        TextField(hint, text: text, prompt: .standIn(hint))
            .keyboardType(.decimalPad)
            .foregroundStyle(Theme.ink)
            .focused($typing, equals: field)
            .typingWell(on: typing == field) { typing = field }
            .accessibilityLabel(spoken)
    }

    /// What there is to say about the sizes typed. One that isn't an amount can't be asked for. A least
    /// that's more than the most can, and finds nothing: one of the two may still be on its way.
    nonisolated static func trouble(_ least: String, _ most: String, locale: Locale = .current) -> String? {
        let typed = [least, most].map { Narrowing.size(typed: $0, locale: locale) }
        if typed.contains(nil) { return "Type a number of megabytes, like 5 or \(Narrowing.size("0.5", locale: locale))." }
        guard let from = Double(typed[0] ?? ""), let to = Double(typed[1] ?? ""), from > to else { return nil }
        return "No file is over \(Narrowing.size(String(from), locale: locale)) MB and under \(Narrowing.size(String(to), locale: locale)) MB."
    }

    /// The ending that's typed. Several that the search came with (Analytics' installers) stay as they are.
    private var typedEnding: String? { draft.ext == was.ext ? draft.ext : Narrowing.ending(typed: draft.ext) }

    private var ending: some View {
        TitledCard(title: "File ending") {
            TextField("File ending", text: $draft.ext, prompt: .standIn("e.g. pdf"))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.done)
                .foregroundStyle(Theme.ink)
                .focused($typing, equals: .ending)
                .typingWell(on: typing == .ending) { typing = .ending }
                .accessibilityLabel("File ending")
                .accessibilityIdentifier("searchFilterEnding")
            if typedEnding == nil { warning("One ending at a time, like pdf.") }
        }
    }

    // ---------------------------------------------------------------- the folder

    private var folder: some View {
        let offered = typing == .folder ? Self.offered(draft.folder, among: folders) : []
        return TitledCard(title: SearchFilter.folder.title) {
            HStack(spacing: 8) {
                TextField("Folder", text: $draft.base.folder, prompt: .standIn("e.g. Documents/Taxes"))
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .foregroundStyle(Theme.ink)
                    .focused($typing, equals: .folder)
                    .accessibilityLabel("Folder")
                    .accessibilityIdentifier("searchFilterFolder")
                if !draft.folder.isEmpty { Upkeep.Cross("Clear the folder") { draft.folder = "" } }
            }
            .typingWell(on: typing == .folder) { typing = .folder }
            if !offered.isEmpty {
                VStack(spacing: 0) {
                    ForEach(offered, id: \.self) { path in
                        Button {
                            draft.folder = path
                            typing = nil
                        } label: {
                            HStack(spacing: 12) {
                                Image(systemName: "folder").foregroundStyle(Theme.shared.accent).iconColumn(22).accessibilityHidden(true)
                                Text(path).font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                                Spacer(minLength: 0)
                            }
                            .padding(.vertical, 6)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            TextButton("Choose a folder…") {
                typing = nil
                choosingFolder = true
            }
        }
    }

    /// The folders to offer for what's typed, as the web's field does: those with it anywhere in
    /// their path, the ones that begin with it first.
    nonisolated static func offered(_ typed: String, among folders: [String], most: Int = 6) -> [String] {
        let whole = typed.trimmingCharacters(in: CharacterSet(charactersIn: "/ ")), typed = whole.lowercased()
        guard !typed.isEmpty else { return [] }
        let hits = folders.filter { $0.lowercased().contains(typed) && $0 != whole }
        return Array((hits.filter { $0.lowercased().hasPrefix(typed) } + hits.filter { !$0.lowercased().hasPrefix(typed) }).prefix(most))
    }

    // ---------------------------------------------------------------- asking the NAS

    /// What the counts go by, and the NAS's coming back: they're asked for again with either.
    private struct Counting: Equatable {
        var params: [String: String]?
        var returns: Int
    }

    /// Asks what each filter would leave of the search as it is now. Not at every letter or tap: once
    /// there's a pause. What was counted before stays until the answer comes.
    private func count() async {
        guard let search = toCount, let c = session.client else { return }
        let params = search.facetParams(by: ways)
        guard params != countedFor else { return }
        guard !search.isAboutPeople, session.config?.me.isLimited != true else { return counts = .unknown }
        if countedFor != nil {
            try? await Task.sleep(for: .milliseconds(350))
            guard !Task.isCancelled else { return }
        }
        do {
            guard await session.isBack() else { throw APIError.unreachable("") }
            let now = try await c.facets(search, by: ways)
            guard !Task.isCancelled, session.client === c else { return }
            if case .here(let before) = counts { counts = .here(Self.settled(now, after: before)) } else { counts = .here(now) }
            countedFor = params
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch {
            // Numbers from before are better than none
            if !Task.isCancelled, case .waiting = counts { counts = .unknown }
        }
    }

    /// New counts in the order the values stood in before: they don't change places under the finger
    /// that's picking one after another.
    nonisolated static func settled(_ now: Facets, after before: Facets) -> Facets {
        func rows(_ list: KeyPath<Facets, [FacetRow]>) -> [FacetRow] {
            let place = Dictionary(before[keyPath: list].enumerated().map { ($0.element.v, $0.offset) }) { a, _ in a }
            return now[keyPath: list].enumerated()
                .sorted { (place[$0.element.v] ?? .max, $0.offset) < (place[$1.element.v] ?? .max, $1.offset) }
                .map(\.element)
        }
        return Facets(kind: rows(\.kind), category: rows(\.category), docType: rows(\.docType), correspondent: rows(\.correspondent),
                      tag: rows(\.tag), year: now.year)
    }

    private func findFolders() async {
        guard let c = session.client, let me = session.config?.me else { return }
        // An account kept to some folders isn't given the list of all: it has its own to offer
        guard !me.isLimited else { return folders = (me.folders ?? []) + [me.home].compactMap { $0 } }
        folders = (try? await c.folders()) ?? []
    }
}
