import SwiftUI

// What's asked about an album on a sheet: who it's shared with, and what a smart one looks for.

/// Which of them is up, from the list of albums, from the album itself or from a search that's to be kept
/// as one.
enum AlbumSheet: Identifiable {
    case new(from: FullSearch? = nil), rule(FileAlbum), share(FileAlbum)

    var id: String {
        switch self {
        case .new: "new"
        case .rule(let album): "rule \(album.id)"
        case .share(let album): "share \(album.id)"
        }
    }
}

struct AlbumSheets: View {
    var sheet: AlbumSheet
    /// Told once the NAS has taken it: the album as it is now, and what there is to say about it.
    var done: (FileAlbum, String?) -> Void

    var body: some View {
        switch sheet {
        case .new(let search): SmartAlbumForm(from: search) { done($0, nil) }
        case .rule(let album): SmartAlbumForm(editing: album) { done($0, "Saved") }
        case .share(let album): AlbumShareSheet(album: album) { done(album, $0) }.presentationDetents([.medium, .large])
        }
    }
}

/// Who else on this NAS sees an album: the web's "Share this album". What's ticked when it's saved is who
/// sees it from then on, and nobody else does.
struct AlbumShareSheet: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var album: FileAlbum
    /// Told what became of it, in the web's words.
    var done: (String) -> Void
    @State private var sharing: Loaded<Sharing> = .waiting
    @State private var chosen: Set<Int> = []
    /// Those it's shared with may put files in it and take them out.
    @State private var othersAdd = false
    @State private var busy = false
    @State private var problem: String?

    /// How it stands on the NAS, and who there is to share it with.
    private struct Sharing {
        var accounts: [FilesExtra.SharedAccount]
        var with: Set<Int>
        var othersAdd: Bool
    }

    var body: some View {
        NavigationStack {
            LoadedView(state: sharing, retry: load, onItsOwn: true) { now in
                CardList {
                    Section { SettingsNote(text: Self.words(smart: album.smart)) }
                    if now.accounts.isEmpty {
                        Section {
                            EmptyNote(icon: "person.2", title: "No other accounts yet",
                                      text: "There are no other accounts on this NAS yet. The owner adds them in NAS settings, under People & sharing.")
                        }
                    } else {
                        Section {
                            ForEach(now.accounts) { account in
                                let picked = chosen.contains(account.id)
                                Button { if picked { chosen.remove(account.id) } else { chosen.insert(account.id) } } label: { row(account, picked) }
                                    .accessibilityAddTraits(picked ? .isSelected : [])
                            }
                        }
                        // A smart album fills itself
                        if !album.smart, !chosen.isEmpty {
                            Section {
                                Toggle("They can \(FilesExtra.othersMay(on: session.config))", isOn: $othersAdd).accessibilityIdentifier("albumOthersAdd")
                            }
                        }
                    }
                }
                .animation(.default, value: chosen.isEmpty)
                .disabled(busy)
            }
            .navigationTitle("Share “\(album.name)”")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                if let now = sharing.value, !now.accounts.isEmpty {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") { save(over: now) }
                            .disabled(busy || (chosen == now.with && othersAdd == now.othersAdd))
                            .accessibilityIdentifier("albumShareSave")
                    }
                }
            }
            .problem($problem)
            .task { await load() }
        }
    }

    /// What they'll see of it. What a smart album finds is looked for anew by each who opens it, among what
    /// they may open themselves.
    nonisolated static func words(smart: Bool) -> String {
        smart ? "They'll see it under Shared and Albums. It finds each of them only what they can open themselves."
              : "They'll see it under Shared and Albums, with its photos, even ones outside their own folders."
    }

    private func row(_ account: FilesExtra.SharedAccount, _ picked: Bool) -> some View {
        HStack(spacing: 12) {
            AccountAvatar(name: account.name, size: 40)
            Text(account.name).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                // The line under a row starts at its name
                .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
            Spacer(minLength: 8)
            PickMark(picked: picked ? .yes : .no)
        }
        .contentShape(Rectangle())
    }

    private func load() async {
        await session.load($sharing) { c in
            async let all = c.sharedPage()
            let facts = try await c.albumFacts(album.id), accounts = try await all.users
            // One whose account is gone since can't be shared with
            let with = Set((facts.sharedWith ?? []).map(\.id)).intersection(accounts.map(\.id))
            return Sharing(accounts: accounts, with: with, othersAdd: facts.album.othersAdd == true)
        }
        if let now = sharing.value {
            chosen = now.with
            othersAdd = now.othersAdd
        }
    }

    private func save(over was: Sharing) {
        let with = chosen, adds = othersAdd
        busy = true
        Task {
            let failed = await session.attempt { c in
                if adds != was.othersAdd, !album.smart { try await c.letOthersAdd(adds, to: album.id) }
                if with != was.with { try await c.shareAlbum(album.id, with: with.sorted()) }
            }
            busy = false
            problem = failed
            guard failed == nil else { return }
            done(with.isEmpty ? "Not shared with anyone now" : "Shared")
            dismiss()
        }
    }
}

// MARK: - What a smart album looks for

/// A smart album, new or being changed: its name, and what a file has to be to be in it. What's chosen is
/// tried on the files already here at once, as with a rule.
struct SmartAlbumForm: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// The one that's changed. Nil makes a new one.
    var album: FileAlbum?
    /// Given the album as it is now.
    var saved: (FileAlbum) -> Void
    /// What the form opened with: Cancel asks when it differs.
    @State private var was: Loaded<Draft>
    @State private var draft: Draft
    @State private var lists = AlbumRuleLists()
    @State private var trial = Filing.Trial.idle
    @State private var choosing = false
    @State private var working = false
    @State private var problem: String?
    /// The album is there, only without the size.
    @State private var sizeless: FileAlbum?

    struct Draft: Equatable {
        var name = ""
        var rule = AlbumRule()
    }

    /// Said when the NAS is from before albums went by size: it drops that without a word.
    nonisolated static let noSizes = "This OneNAS can't go by size in an album yet."

    /// Said when the NAS's answer to making one never came.
    nonisolated static let doubt = "It may have made the album all the same: look in Albums before you make it again."

    /// A new one. It can start from a search that was made, with its words for a name: the web's "Save as
    /// smart album".
    init(from search: FullSearch? = nil, saved: @escaping (FileAlbum) -> Void) {
        let draft = Draft(name: search?.text ?? "", rule: search.map(AlbumRule.init) ?? AlbumRule())
        self.saved = saved
        _was = State(initialValue: .here(draft))
        _draft = State(initialValue: draft)
    }

    init(editing album: FileAlbum, saved: @escaping (FileAlbum) -> Void) {
        self.album = album
        self.saved = saved
        _was = State(initialValue: .waiting)
        _draft = State(initialValue: Draft())
    }

    private var changed: Bool { was.value.map { $0 != draft } ?? false }
    private var name: String { draft.name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            LoadedView(state: was, retry: open, onItsOwn: true) { _ in form }
                .navigationTitle(album == nil ? "New smart album" : "Edit smart album")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Filing.CancelButton(changed: changed) { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(album == nil ? "Create" : "Save") { save() }
                            .disabled(working || name.isEmpty || !draft.rule.isFit || (album != nil && !changed))
                            .accessibilityIdentifier("albumRuleSave")
                    }
                }
                .sheet(isPresented: $choosing) { FolderPicker(title: "In which folder?") { draft.rule.folder = $0 } }
                .problem($problem)
                .alert("The size isn't kept", isPresented: Binding(get: { sizeless != nil }, set: { if !$0 { finish(sizeless) } })) {
                    Button("OK") {}
                } message: {
                    Text("\(Self.noSizes) Files of any size are in it. Set the size again once OneNAS is updated.")
                }
                .task { if was.value == nil { await open() } }
                .task { await lists.load(from: session) }
                .task(id: draft.rule.sent) { await test() }
        }
        .interactiveDismissDisabled(changed)
    }

    private var form: some View {
        CardForm {
            Section {
                Filing.TextRow(label: "Name", prompt: "Receipts this year", text: $draft.name, most: 80, id: "albumRuleName")
            }
            Section {
                Filing.TestNote(trial: trial, waiting: "It keeps itself up to date with the files that match all of this.") { Filing.matching(rule: $0) }
                    .accessibilityIdentifier("albumRuleTest")
            } footer: {
                if draft.rule.isTooLong {
                    Text("There's more here than the NAS keeps. Choose fewer, or use shorter words.").foregroundStyle(Theme.warn)
                }
            }
            Section {
                Filing.TextRow(label: "Words", prompt: "Anna at the beach", text: $draft.rule.words, asTyped: true, most: AlbumRule.most, id: "albumRuleWords")
                several("Kind", .kinds, $draft.rule.kinds)
                several("Category", .categories, $draft.rule.categories)
                several("Tags", .tags, $draft.rule.tags)
                several("Document type", .docTypes, $draft.rule.docTypes)
                several("From", .senders, $draft.rule.senders)
                if !lists.people.isEmpty || !draft.rule.people.isEmpty { several("Person", .people, people) }
            }
            Section {
                Filing.FolderRow(label: "In a folder", prompt: "Bills/Utilities", text: $draft.rule.folder, id: "albumRuleFolder") { choosing = true }
                Filing.TextRow(label: "Name ends in", prompt: "pdf", text: $draft.rule.ending, asTyped: true, most: 20, id: "albumRuleEnding")
            }
            Section {
                day("Changed since", $draft.rule.from)
                day("Changed until", $draft.rule.to)
            } footer: {
                if draft.rule.isBackwards { Text("The first day is after the last: nothing can match.").foregroundStyle(Theme.warn) }
            }
            Section {
                SizeRow(label: "At least (MB)", size: $draft.rule.atLeast, id: "albumRuleLeast")
                SizeRow(label: "At most (MB)", size: $draft.rule.atMost, id: "albumRuleMost")
            } footer: {
                if let trouble = SearchFiltersSheet.trouble(Narrowing.size(draft.rule.atLeast), Narrowing.size(draft.rule.atMost)) {
                    Text(trouble).foregroundStyle(Theme.warn)
                }
            }
            Section {
                // How well a file matches is an order only a search in a browser gives an album
                Filing.ChoiceRow(label: "Order", value: $draft.rule.order,
                                 options: AlbumRule.Order.allCases.filter { $0 != .relevance || $0 == draft.rule.order }.map { ($0, $0.title) }, id: "albumRuleOrder")
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .disabled(working)
    }

    /// Something there can be several of, chosen on a page of its own.
    private func several(_ label: String, _ what: AlbumRuleLists.What, _ chosen: Binding<[String]>) -> some View {
        NavigationLink {
            AlbumRulePage(title: label, what: what, lists: lists, chosen: chosen)
        } label: {
            let words = chosen.wrappedValue.isEmpty ? "Any" : chosen.wrappedValue.map { lists.words(for: $0, what) }.joined(separator: ", ")
            VStack(alignment: .leading, spacing: 4) {
                Text(label).font(.footnote).foregroundStyle(Theme.muted)
                Text(words).foregroundStyle(chosen.wrappedValue.isEmpty ? Theme.muted : Theme.ink).multilineTextAlignment(.leading)
            }
            .padding(.vertical, 2)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(label)
            .accessibilityValue(words)
        }
        .accessibilityIdentifier("albumRule\(label.replacingOccurrences(of: " ", with: ""))")
    }

    /// The NAS knows people by number.
    private var people: Binding<[String]> {
        Binding(get: { draft.rule.people.map(String.init) }, set: { draft.rule.people = $0.compactMap(Int.init) })
    }

    /// A day the rule may have: a switch, and the day once it's on.
    @ViewBuilder private func day(_ label: String, _ date: Binding<Date?>) -> some View {
        Toggle(label, isOn: Binding(get: { date.wrappedValue != nil }, set: { date.wrappedValue = $0 ? Date() : nil }))
        if let picked = date.wrappedValue {
            DatePicker(label, selection: Binding(get: { date.wrappedValue ?? picked }, set: { date.wrappedValue = $0 }), displayedComponents: .date)
                .labelsHidden()
        }
    }

    // ---------------------------------------------------------------- the NAS

    /// The rule as it is on the NAS: a list of albums doesn't say what each goes by.
    private func open() async {
        guard let album else { return }
        await session.load($was) { c in
            let now = try await c.albumFacts(album.id).album
            return Draft(name: now.name, rule: AlbumRule(now.smart ?? [:]))
        }
        if let now = was.value { draft = now }
    }

    private func test() async {
        let rule = draft.rule
        guard !rule.isEmpty else { return trial = .idle }
        if let went = await Filing.trial(session, { try await $0.matches(rule) }) { trial = went }
    }

    private func save() {
        let name = name, rule = draft.rule
        working = true
        Task {
            defer { working = false }
            var now: FileAlbum?
            if var album {
                problem = await session.attempt {
                    try await $0.changeAlbum(album.id, name: name, rule: rule)
                    album.name = name
                    now = album
                }
            } else {
                // Asked for once more without a look, there could be two of it
                problem = await session.attempt(inDoubt: Self.doubt) {
                    now = FileAlbum(id: try await $0.makeAlbum(name, rule: rule), name: name, smart: true, files: 0, mine: true)
                }
            }
            // There was something to look for here, so all that the NAS missed is the size
            if problem?.contains("needs something to look for") == true {
                problem = "\(Self.noSizes) Look for something else as well, or update OneNAS."
            }
            guard let now else { return }
            if await isSizeless(now, for: rule) { sizeless = now } else { finish(now) }
        }
    }

    private func isSizeless(_ album: FileAlbum, for rule: AlbumRule) async -> Bool {
        guard rule.lostSize(in: [:]), let kept = try? await session.client?.albumFacts(album.id).album else { return false }
        return rule.lostSize(in: kept.smart ?? [:])
    }

    private func finish(_ album: FileAlbum?) {
        guard let album else { return }
        sizeless = nil
        saved(album)
        dismiss()
    }

    /// A size in megabytes: typed the way this iPhone writes numbers, kept the way the NAS reads them.
    private struct SizeRow: View {
        var label: String
        @Binding var size: String
        var id: String
        @State private var typed = ""

        /// What can't be read stays as it was typed, for the note under it.
        private var read: String { Narrowing.size(typed: typed) ?? typed }

        var body: some View {
            Filing.TextRow(label: label, prompt: "Any", text: $typed, decimal: true, most: 20, id: id)
                .onChange(of: typed) { size = read }
                .onChange(of: size, initial: true) { _, now in if now != read { typed = Narrowing.size(now) } }
        }
    }
}

/// What there is on this NAS for a smart album to look for, most used first.
@MainActor @Observable
final class AlbumRuleLists {
    enum What { case kinds, categories, tags, docTypes, senders, people }

    struct Choice: Identifiable, Hashable {
        /// As the NAS knows it.
        var value: String
        var words: String
        /// How many files have it, once the NAS has said.
        var count: Int?

        var id: String { value }
    }

    private(set) var facets: Facets?
    /// Those who have a name.
    private(set) var people: [Person] = []
    /// The NAS is being asked.
    private(set) var isLoading = false
    /// The NAS's own lists, for when it hasn't counted yet.
    @ObservationIgnored private var config: ServerConfig?

    func load(from session: Session) async {
        config = session.config
        guard let client = session.client, !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        async let faces = client.people(everyone: true)
        facets = try? await client.facets(SearchQuery())
        // Who is in a photo isn't said to every account: then there's nobody to choose
        people = ((try? await faces)?.people ?? []).filter { $0.name?.isEmpty == false }
    }

    func choices(_ what: What) -> [Choice] {
        switch what {
        case .kinds: Self.choices(counted: facets?.kind, all: Self.kinds) { Kind.name($0) }
        case .categories: Self.choices(counted: facets?.category, all: (config?.categories ?? []) + [AlbumRule.uncategorized], words: Self.category)
        case .tags: Self.choices(counted: facets?.tag, all: [], canHoldCommas: true) { $0 }
        case .docTypes: Self.choices(counted: facets?.docType, all: config?.docTypes ?? []) { DocType.name($0) }
        case .senders: Self.choices(counted: facets?.correspondent, all: [], canHoldCommas: true) { $0 }
        case .people: people.map { Choice(value: String($0.id), words: $0.name ?? "", count: $0.photos) }
        }
    }

    /// One of them in words, also when it isn't among the choices.
    func words(for value: String, _ what: What) -> String {
        switch what {
        case .kinds: Kind.name(value)
        case .categories: Self.category(value)
        case .docTypes: DocType.name(value)
        case .people: people.first { String($0.id) == value }?.name ?? "Someone"
        case .tags, .senders: value
        }
    }

    nonisolated private static func category(_ value: String) -> String { value == AlbumRule.uncategorized ? "Uncategorized" : value }

    /// What's counted, as the NAS sorts it, then the rest there can be. The NAS takes several with commas
    /// between them, so one it would read as two can't be asked for: among tags and senders "Acme, Inc." is
    /// one name and "Smith,John" two, and everywhere else every comma counts.
    nonisolated static func choices(counted: [FacetRow]?, all: [String], canHoldCommas: Bool = false, words: (String) -> String) -> [Choice] {
        func isOne(_ value: String) -> Bool { canHoldCommas ? SearchQuery.names(in: value) == [value] : !value.isEmpty && !value.contains(",") }
        let rows = (counted ?? []).filter { isOne($0.v) }, had = Set(rows.map(\.v))
        return rows.map { Choice(value: $0.v, words: words($0.v), count: $0.n) }
            + all.filter { !had.contains($0) && isOne($0) }.map { Choice(value: $0, words: words($0)) }
    }

    /// Every kind of file the NAS tells apart.
    private static let kinds = ["image", "video", "pdf", "document", "spreadsheet", "presentation", "audio", "email", "ebook", "archive", "code",
                                "model3d", "design", "calendar", "contact", "track", "finance", "sidecar", "other"]
}

/// Several of one thing to tick: the tags a file has to have, the kinds it may be.
private struct AlbumRulePage: View {
    @Environment(Session.self) private var session
    var title: String
    var what: AlbumRuleLists.What
    var lists: AlbumRuleLists
    @Binding var chosen: [String]
    @State private var typed = ""

    /// The NAS lists the most used of these only: any other can be typed.
    private var takesOthers: Bool { what == .tags || what == .senders }

    private var rows: [AlbumRuleLists.Choice] {
        let all = lists.choices(what), had = Set(all.map(\.value))
        return chosen.filter { !had.contains($0) }.map { .init(value: $0, words: lists.words(for: $0, what)) } + all
    }

    var body: some View {
        CardList {
            if takesOthers {
                Section {
                    TextField(what == .tags ? "Add a tag" : "Another company or person", text: $typed)
                        .textInputAutocapitalization(what == .tags ? .never : .words)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .onSubmit(add)
                        .accessibilityIdentifier("albumRuleAdd")
                } footer: {
                    if what == .senders { Text("Spelled as in the files' details.") }
                }
            }
            Section {
                if rows.isEmpty {
                    if lists.isLoading {
                        ProgressView().frame(maxWidth: .infinity)
                    } else {
                        Text(session.away ? "Your OneNAS isn't answering." : "Nothing to choose from yet.").foregroundStyle(Theme.muted)
                    }
                }
                ForEach(rows) { choice in
                    let picked = chosen.contains(choice.value)
                    Button {
                        if picked { chosen.removeAll { $0 == choice.value } } else { chosen.append(choice.value) }
                    } label: {
                        HStack(spacing: 12) {
                            Text(choice.words).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                            Spacer(minLength: 8)
                            if let count = choice.count { Text(count.formatted()).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted) }
                            PickMark(picked: picked ? .yes : .no)
                        }
                        .contentShape(Rectangle())
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(choice.words)
                    .accessibilityValue(choice.count.map { Upkeep.count($0, "file", "files") } ?? "")
                    .accessibilityAddTraits(picked ? [.isButton, .isSelected] : .isButton)
                }
            } footer: {
                Text(what == .tags ? "A file has to have all the tags you tick." : "Any one of those you tick is enough. With none ticked, it doesn't matter.")
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        // They were asked for with the form, and may not have come
        .task(id: session.returns) { if lists.facets == nil { await lists.load(from: session) } }
        // Words left in the box count: going back shouldn't lose them for want of a Return
        .onDisappear(perform: add)
    }

    private func add() {
        let more = what == .tags ? DetailsEditor.adding(typed, to: chosen)
            : SearchQuery.names(in: typed).map { $0.trimmingCharacters(in: .whitespaces) }
                .reduce(into: chosen) { all, one in if !all.contains(one) { all.append(one) } }
        if more != chosen { chosen = more }
        typed = ""
    }
}
