import SwiftUI

/// What's been deleted, until OneNAS empties it. Put things back, or delete them for good.
struct TrashView: View {
    @Environment(Session.self) private var session
    @State private var trash: Loaded<TrashList> = .waiting
    @State private var problem: String?
    @State private var emptying = false
    @State private var deleting: TrashEntry?

    var body: some View {
        LoadedView(state: trash, retry: load) { trash in
            CardList {
                if trash.items.isEmpty {
                    ContentUnavailableView("The Trash is empty", systemImage: "trash")
                } else {
                    Section {
                        ForEach(trash.items) { entry in
                            HStack(spacing: 12) {
                                Image(systemName: entry.folder ? "folder" : "doc").foregroundStyle(.secondary).frame(width: 28)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text((entry.from as NSString).lastPathComponent).lineLimit(2)
                                    Text(["from " + ((entry.from as NSString).deletingLastPathComponent.isEmpty ? "the top folder" : (entry.from as NSString).deletingLastPathComponent),
                                          Words.size(entry.bytes)].compactMap { $0 }.joined(separator: " · "))
                                        .font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                            .swipeActions(edge: .leading) {
                                Button("Put back", systemImage: "arrow.uturn.backward") { change { try await $0.restore([entry.path]) } }
                                    .tint(Theme.shared.accent)
                            }
                            .swipeActions(edge: .trailing) {
                                Button("Delete", systemImage: "trash", role: .destructive) { deleting = entry }
                            }
                            .contextMenu {
                                Button("Put back", systemImage: "arrow.uturn.backward") { change { try await $0.restore([entry.path]) } }
                                Button("Delete for good", systemImage: "trash", role: .destructive) { deleting = entry }
                            }
                        }
                    } footer: {
                        Text("\(Words.size(trash.bytes) ?? "") in the Trash. OneNAS empties what's been here \(trash.days) days. Swipe right to put something back.")
                    }
                }
            }
            .refreshable { await load() }
            .toolbar {
                if !trash.items.isEmpty {
                    Button("Empty", role: .destructive) { emptying = true }
                }
            }
        }
        .navigationTitle("Trash")
        .confirmationDialog("Delete everything in the Trash for good? This can't be undone.", isPresented: $emptying, titleVisibility: .visible) {
            Button("Empty the Trash", role: .destructive) { change { try await $0.emptyTrash() } }
        }
        .confirmationDialog("Delete this for good? This can't be undone.", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
            Button("Delete for good", role: .destructive) {
                if let d = deleting { change { try await $0.deleteForever([d.path]) } }
            }
        }
        .problem($problem)
        .task { await load() }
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
