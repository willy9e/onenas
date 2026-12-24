import SwiftUI

/// What's been deleted, until OneNAS empties it: the web app's Trash. Each thing says where it was,
/// when it came in and when it goes for good. Whoever may change files can put one back; deleting
/// for good and emptying are the owner's, as on the web.
struct TrashView: View {
    @Environment(Session.self) private var session
    @State private var trash: Loaded<TrashList> = .waiting
    @State private var problem: String?
    @State private var deleting: TrashEntry?

    /// Deleting for good is the owner's: the NAS refuses anyone else. Until it has said who this
    /// is, nothing is held back.
    private var owner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        LoadedView(state: trash, retry: load) { trash in
            CardList {
                if trash.items.isEmpty {
                    ContentUnavailableView("The Trash is empty", systemImage: "trash",
                                           description: Text(Self.rule(days: trash.days, owner: owner)))
                        .listRowBackground(Color.clear)
                } else {
                    Section {
                        ForEach(trash.items) { entry in
                            row(entry)
                                // A swipe stays the quick way, as it was; the button says it out loud
                                .swipeActions(edge: .leading) {
                                    if session.canEdit {
                                        Button("Put back", systemImage: "arrow.uturn.backward") { change { try await $0.restore([entry.path]) } }
                                            .tint(Theme.shared.accent)
                                    }
                                }
                                .swipeActions(edge: .trailing) {
                                    if owner {
                                        // Not the destructive role: the list would take the row away before the answer
                                        Button("Delete", systemImage: "trash") { deleting = entry }.tint(Theme.critical)
                                    }
                                }
                                .contextMenu {
                                    if session.canEdit {
                                        Button("Put back", systemImage: "arrow.uturn.backward") { change { try await $0.restore([entry.path]) } }
                                    }
                                    if owner {
                                        Button("Delete for good", systemImage: "trash", role: .destructive) { deleting = entry }.tint(.red)
                                    }
                                }
                                .confirmationDialog("Delete “\(Upkeep.name(entry.from))” for good? This can't be undone.",
                                                    isPresented: $deleting.isAbout(entry), titleVisibility: .visible) {
                                    Button("Delete for good", role: .destructive) { change { try await $0.deleteForever([entry.path]) } }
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
                                 yes: "Empty the Trash", role: .destructive) { change { try await $0.emptyTrash() } }
                        .accessibilityIdentifier("emptyTrash")
                }
            }
        }
        .navigationTitle("Trash")
        .problem($problem)
        .task { await load() }
    }

    // ---------------------------------------------------------------- the pieces

    /// How much is in the Trash, and the web app's words for what ends up here and when it goes.
    private func header(_ trash: TrashList) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 0) {
                Text(trash.items.count.formatted()).font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                Text("\(trash.items.count == 1 ? "item" : "items") in the Trash · \(Words.size(trash.bytes) ?? "")")
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("trashCount")
            Text(Self.rule(days: trash.days, owner: owner)).font(.footnote).foregroundStyle(Theme.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func row(_ entry: TrashEntry) -> some View {
        HStack(spacing: 12) {
            IconTile(icon: entry.folder ? "folder" : "doc", color: Theme.muted)
            VStack(alignment: .leading, spacing: 2) {
                name(entry).lineLimit(2)
                Text(Self.detail(entry)).font(.footnote).foregroundStyle(Theme.muted)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            if session.canEdit {
                Button("Put back") { change { try await $0.restore([entry.path]) } }
                    .font(.subheadline)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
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

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($trash) { try await $0.trashList() }
    }
}
