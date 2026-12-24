import SwiftUI

/// A sheet for choosing a folder on the NAS: walk down, then "Choose".
struct FolderPicker: View {
    var title = "Choose a folder"
    var action = "Choose"
    /// Folders that can't be picked or opened (when moving a folder: itself).
    var hidden: Set<String> = []
    var onPick: (String) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            FolderLevel(path: "", title: title, action: action, hidden: hidden, pick: { _ in }, cancel: { dismiss() })
            .navigationDestination(for: String.self) { path in
                FolderLevel(path: path, title: title, action: action, hidden: hidden, pick: { picked in
                    onPick(picked)
                    dismiss()
                }, cancel: { dismiss() })
            }
        }
    }
}

/// One folder's folders, as rows like the ones in Files: the folder's icon on a tile, its name and
/// how much is in it.
private struct FolderLevel: View {
    @Environment(Session.self) private var session
    var path: String
    var title: String
    var action: String
    var hidden: Set<String>
    var pick: (String) -> Void
    var cancel: () -> Void = {}
    @State private var folders: Loaded<[BrowseFolder]> = .waiting
    @State private var naming = false
    @State private var newName = ""
    @State private var problem: String?

    private func child(_ name: String) -> String { path.isEmpty ? name : "\(path)/\(name)" }
    private var name: String { (path as NSString).lastPathComponent }

    var body: some View {
        states
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle(path.isEmpty ? title : name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { cancel() } }
                if !path.isEmpty {
                    ToolbarItem(placement: .confirmationAction) { Button(action) { pick(path) } }
                    if session.canEdit {
                        ToolbarItem(placement: .bottomBar) {
                            Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = true }
                                .labelStyle(.titleAndIcon)
                        }
                    }
                }
            }
            .alert("New folder", isPresented: $naming) {
                TextField("Name", text: $newName)
                Button("Cancel", role: .cancel) {}
                Button("Create") {
                    Task {
                        problem = await session.attempt { _ = try await $0.newFolder(in: path, name: newName) }
                        await load()
                    }
                }
            }
            .alert("That didn't work", isPresented: .constant(problem != nil)) {
                Button("OK") { problem = nil }
            } message: {
                Text(problem ?? "")
            }
            .task { await load() }
    }

    /// Waiting, the folders, or why not. Its own, and not LoadedView's: the ways out that offers
    /// lead to pages this sheet can't open.
    @ViewBuilder private var states: some View {
        switch folders {
        case .waiting:
            ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
        case .failed(let words):
            ContentUnavailableView {
                Label("Couldn't load this", systemImage: "wifi.exclamationmark")
            } description: {
                Text(words)
            } actions: {
                Button("Try again") { Task { await load() } }
            }
        case .here(let all):
            let open = all.filter { !hidden.contains(child($0.name)) && $0.locked != true }
            CardList {
                if open.isEmpty {
                    Section {
                        SettingsEmpty(icon: "folder", title: "No folders in here",
                                      text: path.isEmpty ? "Folders you make in Files show up here."
                                          : "Tap \(action) to use \(name)\(session.canEdit ? ", or make a new folder inside it" : "").")
                    }
                } else {
                    Section {
                        ForEach(open, id: \.name) { folder in
                            NavigationLink(value: child(folder.name)) { row(folder) }
                        }
                    } footer: {
                        Text(path.isEmpty ? "Open the folder you want, then tap \(action)." : "Tap \(action) to use \(name), or open a folder inside it.")
                    }
                }
            }
        }
    }

    private func row(_ folder: BrowseFolder) -> some View {
        HStack(spacing: 12) {
            // The NAS's own top folders get the icons Files gives them.
            IconTile(icon: path.isEmpty ? FolderTile.icon(for: folder.name) : "folder.fill", size: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text(folder.name).foregroundStyle(Theme.ink).lineLimit(2)
                Text(Self.detail(folder)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(folder.name), folder, \(Self.detail(folder))")
    }

    /// "12 files · 3.4 MB", as Files says under a folder.
    nonisolated static func detail(_ folder: BrowseFolder) -> String {
        if folder.files == 0 { return "Empty" }
        return [folder.files == 1 ? "1 file" : "\(folder.files.formatted()) files", Words.size(folder.bytes)].compactMap { $0 }.joined(separator: " · ")
    }

    private func load() async {
        await session.load($folders) { try await $0.browse(path).folders }
    }
}
