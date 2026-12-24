import QuickLook
import SwiftUI

/// One file: what it is, what OneNAS knows about it, and opening it.
struct ItemView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// What the list that led here knew. The rest is fetched.
    var item: Item
    @State private var full: Item?
    @State private var opening = false
    @State private var progress: Double?
    @State private var preview: URL?
    @State private var problem: String?
    @State private var playing: Playable?
    @State private var offline = Offline.shared
    @State private var sharing: Shared?
    @State private var renaming = false
    @State private var newName = ""
    @State private var moving = false
    @State private var trashing = false
    @State private var choosingAlbum = false
    @State private var editing = false

    struct Shared: Identifiable { var url: URL; var id: URL { url } }

    private var it: Item { full ?? item }

    var body: some View {
        CardList {
            Section {
                VStack(spacing: 12) {
                    RemoteImage(url: bigThumb, fill: false, oneAtATime: Kind.isDrawn(it.kind)) {
                        Image(systemName: Kind.icon(it.kind, type: it.type))
                            .font(.system(size: 56))
                            .foregroundStyle(Kind.color(it.kind))
                            .frame(maxWidth: .infinity, minHeight: 140)
                    }
                    .frame(maxWidth: .infinity, maxHeight: 320)
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .accessibilityHidden(true)

                    Text(it.displayName).font(.headline).multilineTextAlignment(.center)
                    if let s = it.summary, !s.isEmpty {
                        Text(s).font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 6)
                .listRowBackground(Color.clear)
            }

            Section {
                if it.kind == "video" {
                    Button { playing = .file(it) } label: { Label("Play", systemImage: "play.fill") }
                        .accessibilityIdentifier("play")
                }
                if it.kind == "audio" {
                    Button {
                        if let c = session.client { MusicPlayer.shared.play([it], at: 0, from: c) }
                    } label: {
                        Label("Play", systemImage: "play.fill")
                    }
                    .accessibilityIdentifier("play")
                }
                Button {
                    Task { await open() }
                } label: {
                    HStack {
                        Label(it.kind == "video" || it.kind == "audio" ? "Download and open" : "Open", systemImage: "eye")
                        Spacer()
                        if opening {
                            if let progress { ProgressView(value: progress).frame(width: 80) } else { ProgressView() }
                        }
                    }
                }
                .disabled(opening)
                .accessibilityIdentifier("open")
                Toggle(isOn: Binding(get: { offline.has(it.id) }, set: { on in
                    if on {
                        Task {
                            guard let c = session.client else { return }
                            do { try await offline.keep(it, from: c) } catch { problem = error.localizedDescription }
                        }
                    } else {
                        offline.remove(it)
                    }
                })) {
                    HStack {
                        Label("Keep on this iPhone", systemImage: "arrow.down.circle")
                        if offline.fetching.contains(it.id) { ProgressView() }
                    }
                }
                .disabled(offline.fetching.contains(it.id))
            }

            Section("About") {
                if it.title?.isEmpty == false { LabeledContent("File name", value: it.name) }
                NavigationLink(value: Route.folder(it.folder)) {
                    LabeledContent("Folder", value: it.folder.isEmpty ? "Top folder" : it.folder)
                }
                if let v = Words.size(it.size) { LabeledContent("Size", value: v) }
                if let d = it.mtime { LabeledContent("Changed", value: d.formatted(date: .abbreviated, time: .shortened)) }
                if let v = it.correspondent, !v.isEmpty { LabeledContent("From", value: v) }
                if let v = it.docType, !v.isEmpty { LabeledContent("Type", value: v.capitalized) }
                if let v = Words.money(it.amount) { LabeledContent("Amount", value: v) }
                if let d = it.docDate { LabeledContent("Dated", value: d.formatted(date: .abbreviated, time: .omitted)) }
                if let d = it.expires { LabeledContent("Due or ends", value: d.formatted(date: .abbreviated, time: .omitted)) }
                if let v = it.category, !v.isEmpty { LabeledContent("Category", value: v) }
                if it.locked == true { Label("Details edited by you; OneNAS won't change them", systemImage: "pencil.line").font(.footnote).foregroundStyle(.secondary) }
                if let v = it.artist, !v.isEmpty { LabeledContent("Artist", value: v) }
                if let v = it.album, !v.isEmpty { LabeledContent("Album", value: v) }
            }

            if let tags = it.tags, !tags.isEmpty {
                Section("Tags") {
                    ForEach(tags, id: \.self) { tag in
                        NavigationLink(value: Route.search(SearchQuery(tag: tag, sort: .newest))) {
                            Label(tag, systemImage: "tag")
                        }
                    }
                }
            }

            if let text = it.textPreview?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty {
                Section("What it says") {
                    Text(text).font(.footnote).lineLimit(12)
                }
            }
        }
        .navigationTitle(it.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            do {
                Menu("Actions", systemImage: "ellipsis.circle") {
                    Button("Share or save a copy", systemImage: "square.and.arrow.up") { Task { await share() } }
                    // Sharing a link and changing the file are for the owner and editors, as on the web
                    if session.canEdit {
                        Button("Share a link (a week)", systemImage: "link") {
                            Task {
                                problem = await session.attempt { c in
                                    if let made = try await c.share(item: it.id, days: 7).url, let url = URL(string: made) { sharing = Shared(url: url) }
                                }
                            }
                        }
                        Button("Edit details", systemImage: "square.and.pencil") { editing = true }
                        Button("Rename", systemImage: "pencil") { newName = it.name; renaming = true }
                        Button("Move", systemImage: "folder") { moving = true }
                    }
                    Button("Add to album", systemImage: "rectangle.stack.badge.plus") { choosingAlbum = true }
                    if session.canEdit {
                        Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = true }
                    }
                }
            }
        }
        .sheet(item: $sharing) { ShareSheet(file: $0.url) }
        .sheet(isPresented: $moving) {
            FolderPicker(title: "Move to", action: "Move here") { to in
                change { _ = try await $0.move(items: [it.id], to: to) }
            }
        }
        .sheet(isPresented: $choosingAlbum) { AlbumChooser(item: it.id) }
        .sheet(isPresented: $editing) { DetailsEditor(item: it) { full = $0 } }
        .alert("Rename", isPresented: $renaming) {
            TextField("Name", text: $newName)
            Button("Cancel", role: .cancel) {}
            Button("Rename") {
                let name = newName.trimmingCharacters(in: .whitespaces)
                if !name.isEmpty, name != it.name { change { _ = try await $0.rename(item: it.id, to: name) } }
            }
        }
        .confirmationDialog("Move \(it.name) to the Trash?", isPresented: $trashing, titleVisibility: .visible) {
            Button("Move to Trash", role: .destructive) {
                Task {
                    problem = await session.attempt { _ = try await $0.trash(items: [it.id]) }
                    if problem == nil { dismiss() }
                }
            }
        }
        .quickLookPreview($preview)
        .fullScreenCover(item: $playing) { VideoScreen(what: $0) }
        .alert("Couldn't open this", isPresented: Binding(get: { problem != nil }, set: { if !$0 { problem = nil } })) {
            Button("OK") {}
        } message: {
            Text(problem ?? "")
        }
        .task {
            guard let c = session.client else { return }
            do {
                full = try await c.item(item.id)
            } catch APIError.notSignedIn {
                session.ended()
            } catch APIError.notFound {
                problem = "This file isn't on the NAS any more."
            } catch {}
        }
    }

    private var bigThumb: URL? {
        guard it.locked != true, let ext = it.ext?.lowercased(), let c = session.client,
              it.hasThumb == true || session.config?.thumbExts.contains(ext) == true else { return nil }
        return c.thumbURL(it.id, large: true)
    }

    /// Makes a change to this file, then reads it again.
    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            if let c = session.client, let now = try? await c.item(item.id) { full = now }
        }
    }

    private func share() async {
        if let here = offline.file(for: it) { return sharing = Shared(url: here) }
        guard let c = session.client else { return }
        opening = true
        defer { opening = false }
        do {
            sharing = Shared(url: try await Opened.shared.file(for: it, from: c) { progress = $0 })
        } catch APIError.notSignedIn {
            session.ended()
        } catch is CancellationError {
        } catch {
            problem = error.localizedDescription
        }
    }

    private func open() async {
        if let here = offline.file(for: it) { return preview = here }
        guard let c = session.client else { return }
        opening = true
        progress = nil
        defer { opening = false }
        do {
            preview = try await Opened.shared.file(for: it, from: c) { progress = $0 }
        } catch APIError.notSignedIn {
            session.ended()
        } catch is CancellationError {
        } catch {
            problem = error.localizedDescription
        }
    }
}

/// Files fetched to look at. They live in the caches folder, which iOS may empty when space is short.
actor Opened {
    static let shared = Opened()

    private var folder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("Opened", isDirectory: true)
    }

    /// The file on this iPhone, fetched if it isn't here or has changed on the NAS since.
    func file(for item: Item, from client: OneNASClient, progress: @MainActor @Sendable @escaping (Double) -> Void) async throws -> URL {
        let stamp = Int(item.mtime?.timeIntervalSince1970 ?? 0)
        let dir = folder.appendingPathComponent("\(client.base.host ?? "nas")-\(item.id)-\(stamp)-\(item.size ?? 0)", isDirectory: true)
        let dest = dir.appendingPathComponent(item.name.replacingOccurrences(of: "/", with: "_"))
        if FileManager.default.fileExists(atPath: dest.path) { return dest }
        let tmp = try await client.download(client.fileURL(item.id), expecting: item.size, progress: progress)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: tmp, to: dest)
        return dest
    }
}

/// The system's share sheet for a file: AirDrop, Save to Files, other apps.
struct ShareSheet: UIViewControllerRepresentable {
    var file: URL

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [file], applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

/// Pick an album to add a file to, or make a new one.
struct AlbumChooser: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var item: Int
    @State private var albums: Loaded<[FileAlbum]> = .waiting
    @State private var name = ""
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            LoadedView(state: albums, retry: load) { albums in
                CardList {
                    Section {
                        ForEach(albums.filter { !$0.smart }) { album in
                            Button(album.name) { add { try await $0.addToAlbum(album.id, items: [item]) } }
                        }
                    }
                    Section("New album") {
                        TextField("Name", text: $name)
                        Button("Create and add") { add { try await $0.newAlbum(name.trimmingCharacters(in: .whitespaces), items: [item]) } }
                            .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
            .navigationTitle("Add to album")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .problem($problem)
            .task { await load() }
        }
    }

    private func add(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            if problem == nil { dismiss() }
        }
    }

    private func load() async {
        await session.load($albums) { try await $0.photoAlbums() }
    }
}
