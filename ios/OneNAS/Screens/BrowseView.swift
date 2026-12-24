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
    @State private var prefs = Prefs.shared
    @State private var width: CGFloat = 0
    private let edge: CGFloat = 16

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
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if here.folders.isEmpty && here.files.isEmpty {
                        ContentUnavailableView("This folder is empty", systemImage: "folder").padding(.top, 80)
                    }
                    if !here.folders.isEmpty { folders(here.folders) }
                    if !here.files.isEmpty {
                        if !here.folders.isEmpty {
                            Text(here.files.count == 1 ? "1 file" : "\(here.files.count.formatted()) files")
                                .font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                                .padding(.horizontal, 4).padding(.top, 6)
                                .accessibilityAddTraits(.isHeader)
                        }
                        if prefs.grid { grid(here.files) } else { rows(here.files) }
                        if here.files.count >= 3000 {
                            Text("Showing the first 3,000 files. Search to find the rest.")
                                .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                        }
                    }
                }
                .padding(.horizontal, edge)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .refreshable { await load() }
        }
        .background(Theme.bg.ignoresSafeArea())
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .navigationTitle(path.isEmpty ? "Files" : String(path.split(separator: "/").last ?? ""))
        .navigationBarTitleDisplayMode(path.isEmpty ? .large : .inline)
        .toolbar {
            if !path.isEmpty, session.canEdit {       // OneNAS's top folders are its own: things are added inside them
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        AddMenu(adding: $adding)
                        Divider()
                        Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = .newFolder }
                    } label: {
                        Label("Add", systemImage: "plus")
                    }
                    .accessibilityIdentifier("addHere")
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker("Show as", selection: $prefs.grid) {
                        Label("List", systemImage: "list.bullet").tag(false)
                        Label("Grid", systemImage: "square.grid.2x2").tag(true)
                    }
                    Picker("Sort by", selection: $sort) {
                        Text("Name").tag(BrowseSort.name)
                        Text("Newest first").tag(BrowseSort.newest)
                        Text("Oldest first").tag(BrowseSort.oldest)
                        Text("Largest first").tag(BrowseSort.largest)
                    }
                } label: {
                    Label("View", systemImage: "ellipsis.circle")
                }
                .accessibilityIdentifier("viewOptions")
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

    // ---------------------------------------------------------------- folders, then files

    /// Folders as tiles, as the web app shows them: two across on an iPhone, more with more room.
    /// Each row's tiles are as tall as its tallest, so a long name doesn't leave the row ragged.
    private func folders(_ all: [BrowseFolder]) -> some View {
        let per = max(2, Int((max(width, 320) - edge * 2 + 10) / (158 + 10)))
        let rows = stride(from: 0, to: all.count, by: per).map { Array(all[$0..<min($0 + per, all.count)]) }
        return LazyVStack(spacing: 10) {
            ForEach(rows.indices, id: \.self) { row in
                HStack(alignment: .top, spacing: 10) {
                    ForEach(rows[row], id: \.name) { folder in
                        if folder.locked == true {
                            FolderTile(folder: folder, top: path.isEmpty)
                        } else {
                            NavigationLink(value: Route.folder(join(folder.name))) { FolderTile(folder: folder, top: path.isEmpty) }
                                .buttonStyle(.plain)
                                .contextMenu {
                                    if session.canEdit {
                                        Button("Rename", systemImage: "pencil") { newName = folder.name; naming = .folder(folder.name) }
                                        if !path.isEmpty { Button("Move", systemImage: "folder") { moving = .folder(folder.name) } }
                                        Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = .folder(folder.name) }
                                    }
                                }
                        }
                    }
                    ForEach(0..<(per - rows[row].count), id: \.self) { _ in Color.clear.frame(maxWidth: .infinity).frame(height: 1) }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private func fileMenu(_ item: Item) -> some View {
        if session.canEdit {
            Button("Rename", systemImage: "pencil") { newName = item.name; naming = .file(item) }
            Button("Move", systemImage: "folder") { moving = .file(item) }
            Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = .file(item) }
        }
    }

    private func rows(_ files: [Item]) -> some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        return LazyVStack(spacing: 0) {
            ForEach(files) { item in
                NavigationLink(value: Route.item(item)) {
                    ItemRow(item: item, chips: true).cardRow(chevron: true, tight: prefs.compact)
                }
                .buttonStyle(.plain)
                .contextMenu { fileMenu(item) }
                if item.id != files.last?.id { CardDivider(inset: prefs.compact ? 64 : 74) }
            }
        }
        .background(Theme.card, in: shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
    }

    private func grid(_ files: [Item]) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: prefs.compact ? 84 : 104), spacing: 10, alignment: .top)], spacing: 14) {
            ForEach(files) { item in
                NavigationLink(value: Route.item(item)) { ItemTile(item: item) }
                    .buttonStyle(.plain)
                    .contextMenu { fileMenu(item) }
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

/// A folder, as a tile: its icon, its name, and how much is in it.
struct FolderTile: View {
    var folder: BrowseFolder
    /// One of the NAS's own top folders: the well-known ones get an icon of their own.
    var top = false

    var body: some View {
        let locked = folder.locked == true
        HStack(spacing: 10) {
            IconTile(icon: locked ? "lock.fill" : top ? Self.icon(for: folder.name) : "folder.fill", size: 36, color: locked ? Theme.muted : nil)
            VStack(alignment: .leading, spacing: 2) {
                Text(folder.name).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
                Text(detail).font(.caption).foregroundStyle(Theme.muted).lineLimit(locked ? 3 : 1).minimumScaleFactor(0.85)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, minHeight: 60, maxHeight: .infinity, alignment: .leading)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Theme.line.opacity(0.7)))
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(folder.name), \(locked ? "locked folder" : "folder"), \(detail)")
    }

    private var detail: String {
        if folder.locked == true { return "Locked. Unlock it in OneNAS in a browser." }
        if folder.files == 0 { return "Empty" }
        return [folder.files == 1 ? "1 file" : "\(folder.files.formatted()) files", Words.size(folder.bytes)].compactMap { $0 }.joined(separator: " · ")
    }

    /// An icon for the folders most NAS's have at the top. Any other is a folder.
    static func icon(for name: String) -> String {
        switch name.lowercased() {
        case "inbox": "tray.and.arrow.down.fill"
        case "scans": "doc.viewfinder.fill"
        case "documents", "docs", "paperwork": "doc.text.fill"
        case "bills", "receipts", "invoices", "finance", "finances", "taxes": "creditcard.fill"
        case "photos", "pictures", "images": "photo.fill.on.rectangle.fill"
        case "movies", "films", "videos": "film.fill"
        case "shows", "tv", "tv shows", "series": "tv.fill"
        case "music": "music.note"
        case "books", "ebooks": "book.fill"
        case "audiobooks": "headphones"
        case "recipes": "fork.knife"
        case "users", "people", "family", "home": "person.2.fill"
        case "backups", "backup": "externaldrive.fill"
        case "downloads": "arrow.down.circle.fill"
        default: "folder.fill"
        }
    }
}
