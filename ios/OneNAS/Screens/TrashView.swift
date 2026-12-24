import SwiftUI

/// What's been deleted, until OneNAS empties it: the web app's Trash. Each thing says where it was,
/// when it came in and when it goes for good. Whoever may change files can put one back; deleting
/// for good and emptying are the owner's, as on the web.
struct TrashView: View {
    @Environment(Session.self) private var session
    @State private var trash: Loaded<TrashList> = .waiting
    @State private var round = Round()
    @State private var said: Said?
    @State private var problem: String?
    @State private var deleting: TrashEntry?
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

    var body: some View {
        LoadedView(state: trash, retry: load) { trash in
            CardList {
                if trash.items.isEmpty {
                    EmptyNote(icon: "trash", title: "The Trash is empty", text: Self.rule(days: trash.days, owner: owner))
                } else {
                    Section {
                        ForEach(trash.items) { entry in
                            let free = works.isEmpty && work(with: entry) == nil
                            row(entry, free: free)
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
                                                    isPresented: $deleting.isAbout(entry), titleVisibility: .visible) {
                                    Button("Delete for good", role: .destructive) {
                                        change("Deleting “\(Upkeep.name(entry.from))” for good…", entry) { try await $0.deleteForever([entry.path]) }
                                    }
                                }
                        }
                    } header: {
                        header(trash)
                            .textCase(nil)
                            .listRowInsets(EdgeInsets(top: 4, leading: 4, bottom: 14, trailing: 4))
                    } footer: {
                        if session.canEdit {
                            Text(owner ? "Swipe right to put something back, left to delete it for good." : "Swipe right to put something back.")
                                .foregroundStyle(Theme.muted)
                        }
                    }
                }
            }
            .refreshable { await load() }
            .toolbar {
                if owner, !trash.items.isEmpty {
                    AskingButton("Empty Trash",
                                 question: "Empty the Trash? Everything in it (\(Upkeep.count(trash.items.count, "item", "items"))) is deleted for good. This can't be undone.",
                                 yes: "Empty the Trash", role: .destructive) { change("Emptying the Trash…") { try await $0.emptyTrash() } }
                        .disabled(!Tidy.Underway.shared.isIdle(on: session.client))
                        .accessibilityIdentifier("emptyTrash")
                }
            }
        }
        .navigationTitle("Trash")
        .said($said)
        .problem($problem)
        .sharesTidying(page, problem: $problem, load: load)
        .task { await load() }
    }

    // ---------------------------------------------------------------- the pieces

    /// How much is in the Trash, and the web app's words for what ends up here and when it goes.
    private func header(_ trash: TrashList) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Tidy.Waiting(works: works).padding(.bottom, 6)
            BigNumber(value: trash.items.count.formatted(),
                      words: "\(trash.items.count == 1 ? "item" : "items") in the Trash · \(Words.size(trash.bytes) ?? "")")
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("trashCount")
            Text(Self.rule(days: trash.days, owner: owner)).font(.footnote).foregroundStyle(Theme.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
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
            if session.canEdit {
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

    /// The web app's words for what the Trash holds and when it empties itself. Where to change
    /// that is the owner's to know: the setting is theirs.
    nonisolated static func rule(days: Int, owner: Bool) -> String {
        let what = "Things you deleted, duplicates set aside, and originals OneNAS replaced."
        let place = "Settings, NAS settings, Rules, Organizing"
        return days > 0 ? "\(what) Each is deleted for good \(days) days after it came in\(owner ? " (change it in \(place))" : "")."
                        : "\(what) Nothing is deleted automatically\(owner ? " (\(place))" : "")."
    }

    private func putBack(_ entry: TrashEntry) {
        change("Putting “\(Upkeep.name(entry.from))” back…", entry) {
            let back = try await $0.restore([entry.path])
            // The web's words. The whole path, as its name may be another one now
            said = Said("Put back in \(back.first ?? entry.from)")
        }
    }

    /// Has the NAS do something with one thing here, or with all there is. A folder with thousands of
    /// files takes it a while, and one that goes back to another drive is copied.
    private func change(_ words: String, _ entry: TrashEntry? = nil, _ work: @escaping (OneNASClient) async throws -> Void) {
        guard works.isEmpty, entry.flatMap({ self.work(with: $0) }) == nil else { return }
        Task {
            await Tidy.Underway.shared.during(words, with: entry?.path, by: page, on: session.client) { await session.attempt(work) }
            await load()
        }
    }

    private func load() async {
        await session.load($trash, round: $round) { try await $0.trashList() }
    }
}
