import SwiftUI

/// What's been deleted, until OneNAS empties it: the web app's Trash. Each thing says where it was,
/// when it came in and when it goes for good. Whoever may change files can put one back, or all that
/// are ticked; deleting for good and emptying are the owner's, as on the web.
struct TrashView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @AccountOption("trash.confirm") private var asks: Bool
    @State private var trash: Loaded<TrashList> = .waiting
    @State private var round = Round()
    @State private var said: Said?
    @State private var problem: String?
    @State private var deleting: TrashEntry?
    /// By their paths, byte for byte: what's ticked can be deleted for good, and of two names that look
    /// the same that's not to be both.
    @State private var picks = Upkeep.Picks<[UInt8]>()
    /// Tells what was asked for here from what was on another page, see `Tidy.Underway`.
    @State private var page = UUID()

    /// Deleting for good is the owner's: the NAS refuses anyone else. Until it has said who this
    /// is, nothing is held back.
    private var owner: Bool { session.config?.me.owner ?? true }

    /// The Trash is being emptied, or files are on their way here from Duplicates or Clean-up: those
    /// may have to come back. Nothing here can be touched until it's done.
    private var works: [Tidy.Underway.Work] { Tidy.Underway.shared.works(on: session.client) }

    /// Something is being done with this one, here or on this page in another tab.
    private func work(with entry: TrashEntry) -> Tidy.Underway.Work? { Tidy.Underway.shared.work(with: entry.path, on: session.client) }

    /// Whether it's this one that would be deleted for good. By its path as `picks` has it: a question
    /// that opened on two rows could be answered on the wrong one.
    private func isAsked(about entry: TrashEntry) -> Binding<Bool> {
        Binding(get: { deleting?.path.onDisk == entry.path.onDisk }, set: { if !$0 { deleting = nil } })
    }

    /// What can be ticked: nothing is being done with it.
    private var free: [TrashEntry] {
        guard session.canEdit, works.isEmpty else { return [] }
        return (trash.value?.items ?? []).filter { work(with: $0) == nil }
    }

    var body: some View {
        LoadedView(state: trash, retry: load) { trash in
            CardList {
                if trash.items.isEmpty {
                    EmptyNote(icon: "trash", title: "The Trash is empty", text: Self.rule(days: trash.days, owner: owner))
                } else {
                    Section {
                        ForEach(trash.items, id: \.path.onDisk) { entry in
                            // While things are being picked a row does nothing but that
                            let free = works.isEmpty && work(with: entry) == nil && !picks.isOn
                            line(entry, free: free)
                                .listRowBackground(picks.has(entry.path.onDisk) ? Theme.shared.soft : Theme.card)
                                // A swipe stays the quick way, as it was; the button says it out loud
                                .swipeActions(edge: .leading) {
                                    if session.canEdit, free {
                                        Button("Put back", systemImage: "arrow.uturn.backward") { putBack(entry) }.tint(Theme.shared.underWhite)
                                    }
                                }
                                .swipeActions(edge: .trailing) {
                                    if owner, free {
                                        // Not the destructive role: the list would take the row away before the answer
                                        Button("Delete", systemImage: "trash") { deleting = entry }.tint(Theme.critical)
                                    }
                                }
                                .contextMenu {
                                    if session.canEdit, free {
                                        Button("Put back", systemImage: "arrow.uturn.backward") { putBack(entry) }
                                    }
                                    if owner, free {
                                        Button("Delete for good", systemImage: "trash", role: .destructive) { deleting = entry }.tint(.red)
                                    }
                                }
                                .confirmationDialog("Delete “\(Upkeep.name(entry.from))” for good? This can't be undone.",
                                                    isPresented: isAsked(about: entry), titleVisibility: .visible) {
                                    Button("Delete for good", role: .destructive) {
                                        delete([entry.path], saying: "Deleting “\(Upkeep.name(entry.from))” for good…")
                                    }
                                }
                        }
                    } header: {
                        header(trash)
                            .textCase(nil)
                            .listRowInsets(EdgeInsets(top: 4, leading: 4, bottom: 14, trailing: 4))
                    } footer: {
                        if session.canEdit, !picks.isOn {
                            Text(owner ? "Swipe right to put something back, left to delete it for good." : "Swipe right to put something back.")
                                .foregroundStyle(Theme.muted)
                        }
                    }
                }
            }
            .pulledDown { await load() }
            .toolbar {
                if !picks.isOn, !trash.items.isEmpty { bars(trash) }
            }
        }
        .said($said)
        .problem($problem)
        .picking($picks, from: free.map(\.path.onDisk), title: "Trash", id: "trash") { bar }
        .sharesTidying(page, problem: $problem, load: load)
        .task { await load() }
    }

    // ---------------------------------------------------------------- the bars

    @ToolbarContentBuilder private func bars(_ trash: TrashList) -> some ToolbarContent {
        if owner {
            ToolbarItem(placement: .topBarTrailing) {
                Upkeep.MayAskButton("Empty Trash", asks: asks,
                                    question: "Empty the Trash? Everything in it (\(trash.count.formatted()) \(Self.items(trash))) is deleted for good. This can't be undone.",
                                    yes: "Empty the Trash", role: .destructive) { empty(trash) }
                    .disabled(!Tidy.Underway.shared.isIdle(on: session.client))
                    .accessibilityIdentifier("emptyTrash")
            }
        }
        ToolbarItem(placement: .topBarTrailing) {
            Menu {
                if session.canEdit {
                    // In a section of its own: at the top of the menu itself VoiceOver is told it's "selected"
                    Section {
                        Button("Select", systemImage: "checkmark.circle") { picks.start() }
                            .disabled(free.isEmpty)
                            .accessibilityIdentifier("trashSelect")
                    }
                }
                Section {
                    if owner { Toggle("Ask before emptying the Trash", isOn: $asks) }
                    Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("trash")) }
                }
            } label: {
                Label("View", systemImage: "ellipsis.circle")
            }
            .accessibilityIdentifier("trashMenu")
        }
    }

    /// What can be done with the things that are ticked, in the web's words. Deleting them for good asks
    /// whatever the account's option says: that's about emptying.
    private var bar: some View {
        let paths = free.map(\.path).filter { picks.has($0.onDisk) }, n = paths.count, things = Upkeep.count(n, "item", "items")
        return Group {
            FilesExtra.BulkButton(title: n == 0 ? "Put back" : "Put back \(n.formatted())", icon: "arrow.uturn.backward",
                                  says: "Put back \(things)") { putBack(paths) }
                .accessibilityIdentifier("trashPickPutBack")
            if owner {
                AskingButton(question: "Delete \(things) for good? This can't be undone.", yes: "Delete \(n.formatted()) for good", role: .destructive) {
                    delete(paths, saying: "Deleting \(things) for good…")
                } label: {
                    FilesExtra.BulkLabel(title: n == 0 ? "Delete for good" : "Delete \(n.formatted()) for good", icon: "trash", warns: true)
                }
                .buttonStyle(FilesExtra.BulkPress())
                .accessibilityLabel("Delete \(things) for good")
                .accessibilityIdentifier("trashPickDelete")
            }
        }
        .disabled(paths.isEmpty)
    }

    // ---------------------------------------------------------------- the pieces

    /// How much is in the Trash, and the web app's words for what ends up here and when it goes.
    private func header(_ trash: TrashList) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Tidy.Waiting(works: works).padding(.bottom, 6)
            BigNumber(value: trash.count.formatted(), words: "\(Self.items(trash)) in the Trash · \(Words.size(trash.bytes) ?? "")")
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("trashCount")
            Text(Self.rule(days: trash.days, owner: owner)).font(.footnote).foregroundStyle(Theme.muted)
            if let more = Self.unlisted(trash) { Text(more).font(.footnote).foregroundStyle(Theme.muted) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// What's counted, after the number. Emptying the Trash takes what the NAS didn't list too.
    nonisolated static func items(_ trash: TrashList) -> String {
        trash.count == 1 ? "item" : trash.isWhole || trash.total != nil ? "items" : "items or more"
    }

    /// The web app's words when the NAS doesn't list all there is, and says how many more there are.
    nonisolated static func unlisted(_ trash: TrashList) -> String? {
        guard let more = trash.more, more > 0 else { return nil }
        return "Showing the newest \(trash.items.count.formatted()); \(more.formatted()) more \(more == 1 ? "is" : "are") in the Trash too."
    }

    /// What's said once several things were put back: how many, and, when others wouldn't, why not.
    nonisolated static func returned(_ back: Tidy.Returned) -> FilesExtra.BulkResult {
        var words = "Put back \(back.done.formatted())"
        if back.gone > 0 { words += "; \(back.gone.formatted()) \(back.gone == 1 ? "wasn't" : "weren't") in the Trash any more" }
        guard back.left > 0 else { return .init(words: words) }
        return .init(words: "\(words); \(back.left.formatted()) couldn't be put back",
                     why: back.errors.isEmpty ? "They're still in the Trash." : Filing.reasons(back.errors).trimmingCharacters(in: .whitespacesAndNewlines))
    }

    /// A row, or, while things are being picked, one that a tap picks.
    @ViewBuilder private func line(_ entry: TrashEntry, free: Bool) -> some View {
        if picks.isOn {
            let on = picks.has(entry.path.onDisk)
            Button { picks.tap(entry.path.onDisk) } label: {
                HStack(spacing: 12) {
                    PickMark(picked: on ? .yes : .no)
                    row(entry, free: free)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .stepsBack(while: !works.isEmpty || work(with: entry) != nil)
            .accessibilityAddTraits(on ? .isSelected : [])
        } else {
            row(entry, free: free)
        }
    }

    private func row(_ entry: TrashEntry, free: Bool) -> some View {
        HStack(spacing: 12) {
            IconTile(icon: Self.icon(entry), color: Theme.muted)
            VStack(alignment: .leading, spacing: 2) {
                name(entry).lineLimit(2)
                Text(Self.detail(entry)).font(.footnote).foregroundStyle(Theme.muted)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            if session.canEdit, !picks.isOn {
                let work = work(with: entry)
                Button("Put back") { putBack(entry) }
                    .buttonStyle(.quiet)
                    .controlSize(.small)
                    .disabled(!free)
                    // In its place, so the words beside it don't shift for the moment it mostly takes
                    .opacity(work == nil ? 1 : 0)
                    .overlay {
                        if let work { ProgressView().accessibilityLabel(work.words) }
                    }
            }
        }
        .padding(.vertical, 2)
    }

    /// What it was called, and for a folder how much was in it, quieter: "Tax · folder, 12 files".
    private func name(_ entry: TrashEntry) -> Text {
        let name = Text(Upkeep.name(entry.from)).foregroundStyle(Theme.ink)
        guard entry.folder else { return name }
        let held = Text(" · folder, \(Upkeep.count(entry.files ?? 0, "file", "files"))").font(.footnote).foregroundStyle(Theme.muted)
        return Text("\(name)\(held)")
    }

    /// What Files shows for such a file, by its ending: the NAS keeps no picture of what's in the Trash.
    nonisolated static func icon(_ entry: TrashEntry) -> String {
        if entry.folder { return "folder" }
        return Upkeep.ending(entry.from) == nil ? Kind.icon(nil) : Filing.icon(at: entry.from)
    }

    /// "was in Documents/Tax · 1.2 MB · Dec 3 · stays until Jan 2". The web says "deleted Jan 2", which
    /// beside the day it came in reads as though it had gone already.
    nonisolated static func detail(_ entry: TrashEntry) -> String {
        let folder = Upkeep.folder(entry.from)
        return ["was in \(folder.isEmpty ? "the top folder" : folder)",
                Words.size(entry.bytes),
                Upkeep.day(entry.at),
                Upkeep.day(entry.empties).map { "stays until \($0)" }]
            .compactMap { $0 }.joined(separator: " · ")
    }

    /// Where the owner says how long the Trash keeps things.
    nonisolated static let place = "Settings, NAS settings, Rules, Organizing"

    /// The web app's words for what the Trash holds and when it empties itself. Where to change
    /// that is the owner's to know: the setting is theirs.
    nonisolated static func rule(days: Int, owner: Bool) -> String {
        let what = "Things you deleted, duplicates set aside, and originals OneNAS replaced."
        return days > 0 ? "\(what) Each is deleted for good \(days) days after it came in\(owner ? " (change it in \(place))" : "")."
                        : "\(what) Nothing is deleted automatically\(owner ? " (\(place))" : "")."
    }

    private func putBack(_ entry: TrashEntry) {
        change("Putting “\(Upkeep.name(entry.from))” back…", [entry.path]) {
            let back = try await $0.restore([entry.path])
            // The web's words. The whole path, as its name may be another one now
            return .init(words: "Put back in \(back.first ?? entry.from)")
        }
    }

    private func putBack(_ paths: [String]) {
        change("Putting \(Upkeep.count(paths.count, "item", "items")) back…", paths) { Self.returned(try await $0.putBack(paths)) }
    }

    private func delete(_ paths: [String], saying words: String) {
        change(words, paths) {
            let gone = try await $0.deleteTrash(paths)
            return .init(words: "Deleted \(gone.deleted.formatted())" + (Words.size(gone.bytes).map { " (\($0))" } ?? ""))
        }
    }

    private func empty(_ trash: TrashList) {
        change("Emptying the Trash…") {
            let gone = try await $0.empty(trash)
            return .init(words: Words.size(gone.bytes).map { "Emptied: \($0) freed" } ?? "The Trash is empty")
        }
    }

    /// Has the NAS do something with some of what's here, or with all there is. A folder with thousands
    /// of files takes it a while, and one that goes back to another drive is copied. `work` says what
    /// was done, and why it wasn't done to all of them.
    private func change(_ words: String, _ paths: [String] = [], _ work: @escaping (OneNASClient) async throws -> FilesExtra.BulkResult) {
        let underway = Tidy.Underway.shared, client = session.client
        guard works.isEmpty, !paths.contains(where: { underway.work(with: $0, on: client) != nil }) else { return }
        // Those are spoken for, and what's left is for the page to show
        picks.stop()
        Task {
            await underway.during(words, with: Set(paths), by: page, on: client) {
                var result: FilesExtra.BulkResult?
                let trouble = await session.attempt { result = try await work($0) }
                guard let result else { return trouble }
                if let why = result.why { return Problem.titled(result.words, why) }
                said = Said(result.words)
                return nil
            }
            await load()
        }
    }

    private func load() async {
        await session.load($trash, round: $round) { try await $0.trashList() }
        picks.keep((trash.value?.items ?? []).map(\.path.onDisk))
    }
}
