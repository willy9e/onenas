import SwiftUI

/// One folder: the folders in it, then its files.
struct BrowseView: View {
    @Environment(Session.self) private var session
    var path: String
    @State private var listing: Loaded<BrowseResult> = .waiting
    @AppStorage("browseSort") private var sort = BrowseSort.name
    @State private var naming: Naming?
    @State private var newName = ""
    @State private var trashing: Trashing?
    @State private var problem: String?
    @State private var adding: Adding?
    @State private var moving: Naming?

    enum Naming: Identifiable {
        case newFolder
        case file(Item)
        case folder(String)

        var id: String {
            switch self {
            case .newFolder: "new"
            case .file(let i): "f\(i.id)"
            case .folder(let n): "d\(n)"
            }
        }
    }

    enum Trashing {
        case file(Item)
        case folder(String)

        var name: String {
            switch self {
            case .file(let i): i.name
            case .folder(let n): n
            }
        }
    }

    var body: some View {
        LoadedView(state: listing, retry: load) { here in
            List {
                if here.folders.isEmpty && here.files.isEmpty {
                    ContentUnavailableView("This folder is empty", systemImage: "folder")
                        .listRowBackground(Color.clear)
                }
                if !here.folders.isEmpty {
                    Section {
                        ForEach(here.folders, id: \.name) { folder in
                            if folder.locked == true {
                                FolderRow(folder: folder)
                            } else {
                                NavigationLink(value: Route.folder(join(folder.name))) { FolderRow(folder: folder) }
                                    .contextMenu {
                                        Button("Rename", systemImage: "pencil") { newName = folder.name; naming = .folder(folder.name) }
                                        if !path.isEmpty { Button("Move", systemImage: "folder") { moving = .folder(folder.name) } }
                                        Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = .folder(folder.name) }
                                    }
                            }
                        }
                    }
                }
                if !here.files.isEmpty {
                    Section {
                        ForEach(here.files) { item in
                            NavigationLink(value: Route.item(item)) { ItemRow(item: item) }
                                .contextMenu {
                                    Button("Rename", systemImage: "pencil") { newName = item.name; naming = .file(item) }
                                    Button("Move", systemImage: "folder") { moving = .file(item) }
                                    Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = .file(item) }
                                }
                                .swipeActions {
                                    Button("Trash", systemImage: "trash", role: .destructive) { trashing = .file(item) }
                                }
                        }
                    } footer: {
                        if here.files.count >= 3000 {
                            Text("Showing the first 3,000 files. Search to find the rest.")
                        }
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle(path.isEmpty ? "Browse" : String(path.split(separator: "/").last ?? ""))
        .navigationBarTitleDisplayMode(path.isEmpty ? .large : .inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if !path.isEmpty {       // OneNAS's top folders are its own: things are added inside them
                        AddMenu(adding: $adding)
                        Divider()
                        Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = .newFolder }
                    }
                    Picker("Sort by", selection: $sort) {
                        Text("Name").tag(BrowseSort.name)
                        Text("Newest first").tag(BrowseSort.newest)
                        Text("Oldest first").tag(BrowseSort.oldest)
                        Text("Largest first").tag(BrowseSort.largest)
                    }
                } label: {
                    Label("More", systemImage: "ellipsis.circle")
                }
            }
        }
        .modifier(Dialogs(naming: $naming, newName: $newName, trashing: $trashing, problem: $problem, rename: rename, trash: trash))
        .addSheets($adding, folder: path)
        .sheet(item: $moving) { what in
            FolderPicker(title: "Move to", action: "Move here", hidden: { if case .folder(let n) = what { [join(n)] } else { [] } }()) { to in
                Task {
                    problem = await session.attempt { c in
                        switch what {
                        case .file(let item): _ = try await c.move(items: [item.id], to: to)
                        case .folder(let name): _ = try await c.move(folders: [join(name)], to: to)
                        case .newFolder: break
                        }
                    }
                    await load()
                }
            }
        }
        .task(id: sort) { await load() }
        .task(id: Uploads.shared.landed[path]) {
            // What was sent shows once the NAS has looked at the folder again: ask a few times
            guard Uploads.shared.landed[path] != nil else { return }
            for _ in 0..<5 {
                try? await Task.sleep(for: .seconds(2))
                if Task.isCancelled { return }
                await load()
            }
        }
    }

    private func join(_ name: String) -> String { path.isEmpty ? name : "\(path)/\(name)" }

    private func load() async {
        await session.load($listing) { try await $0.browse(path, sort: sort) }
    }

    private func rename(_ what: Naming) async {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        problem = await session.attempt { c in
            switch what {
            case .newFolder: try await c.newFolder(in: path, name: name)
            case .file(let item): if name != item.name { try await c.rename(item: item.id, to: name) }
            case .folder(let old): if name != old { try await c.rename(folder: join(old), to: name) }
            }
        }
        await load()
    }

    private func trash(_ what: Trashing) async {
        problem = await session.attempt { c in
            let reply = switch what {
            case .file(let item): try await c.trash(items: [item.id])
            case .folder(let name): try await c.trash(folders: [join(name)])
            }
            if let first = reply.errors.first { throw APIError.server(status: 400, message: first) }
        }
        await load()
    }
}


/// The name box, the Trash question and the "that didn't work" note.
private struct Dialogs: ViewModifier {
    @Binding var naming: BrowseView.Naming?
    @Binding var newName: String
    @Binding var trashing: BrowseView.Trashing?
    @Binding var problem: String?
    var rename: (BrowseView.Naming) async -> Void
    var trash: (BrowseView.Trashing) async -> Void

    func body(content: Content) -> some View {
        let isNaming = Binding(get: { naming != nil }, set: { if !$0 { naming = nil } })
        let isTrashing = Binding(get: { trashing != nil }, set: { if !$0 { trashing = nil } })
        let hasProblem = Binding(get: { problem != nil }, set: { if !$0 { problem = nil } })
        let isNew = naming?.id == "new"
        let question: String = trashing.map { "Move “\($0.name)” to the Trash?" } ?? ""
        return content
            .alert(isNew ? "New folder" : "Rename", isPresented: isNaming, presenting: naming) { what in
                TextField("Name", text: $newName)
                Button("Cancel", role: .cancel) {}
                Button(isNew ? "Create" : "Rename") { Task { await rename(what) } }
            }
            .confirmationDialog(question, isPresented: isTrashing, titleVisibility: .visible, presenting: trashing) { what in
                Button("Move to Trash", role: .destructive) { Task { await trash(what) } }
            } message: { _ in
                Text("It stays in OneNAS's Trash for a while, where it can be put back.")
            }
            .alert("That didn't work", isPresented: hasProblem) {
                Button("OK") {}
            } message: {
                Text(problem ?? "")
            }
    }
}

struct FolderRow: View {
    var folder: BrowseFolder

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: folder.locked == true ? "lock.fill" : "folder.fill")
                .font(.title2)
                .foregroundStyle(folder.locked == true ? Color.secondary : Color.accentColor)
                .frame(width: 44, height: 44)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(folder.name).lineLimit(2)
                Text(detail).font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    private var detail: String {
        if folder.locked == true { return "Locked. Unlock it in OneNAS in a browser." }
        if folder.files == 0 { return "Empty" }
        return [folder.files == 1 ? "1 file" : "\(folder.files.formatted()) files", Words.size(folder.bytes)].compactMap { $0 }.joined(separator: " · ")
    }
}
