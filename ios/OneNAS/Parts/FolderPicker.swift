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

    var body: some View {
        LoadedView(state: folders, retry: load) { folders in
            CardList {
                ForEach(folders.filter { !hidden.contains(child($0.name)) && $0.locked != true }, id: \.name) { f in
                    NavigationLink(value: child(f.name)) {
                        Label(f.name, systemImage: "folder")
                    }
                }
                if folders.isEmpty {
                    Text("No folders in here").foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle(path.isEmpty ? title : (path as NSString).lastPathComponent)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { cancel() } }
            if !path.isEmpty {
                ToolbarItem(placement: .confirmationAction) { Button(action) { pick(path) } }
                ToolbarItem(placement: .bottomBar) {
                    Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = true }
                        .labelStyle(.titleAndIcon)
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

    private func load() async {
        await session.load($folders) { try await $0.browse(path).folders }
    }
}
