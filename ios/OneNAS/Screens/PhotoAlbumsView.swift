import SwiftUI

/// Albums: sets of photos and files gathered by hand, or by a rule ("smart"). As on the web, each
/// is a cover with its name and how much is in it: this account's own first, then the ones other
/// accounts on the NAS shared with it.
struct PhotoAlbumsView: View {
    @Environment(Session.self) private var session
    @State private var albums: Loaded<[FileAlbum]> = .waiting
    @State private var naming = false
    @State private var name = ""
    @State private var renaming: FileAlbum?
    @State private var deleting: FileAlbum?
    @State private var problem: String?
    /// How many times the list has been read: see `AlbumCover`.
    @State private var round = 0

    /// Two covers across an iPhone held upright, however narrow; three to five with more room.
    private let columns = [GridItem(.adaptive(minimum: 150), spacing: 14, alignment: .top)]

    var body: some View {
        LoadedView(state: albums, retry: load) { albums in
            let mine = albums.filter(\.mine), shared = albums.filter { !$0.mine }
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if albums.isEmpty {
                        ContentUnavailableView("No albums yet", systemImage: "rectangle.stack",
                                               description: Text("Make one here, then add photos and files to it from a file's page."))
                            .frame(maxWidth: .infinity)
                            .padding(.top, 60)
                    } else {
                        // The web's line under its heading, saying what's true on the iPhone
                        Text("Add photos and files to an album from a file's page. Smart albums (searches that keep themselves up to date) and sharing an album with the other accounts on this NAS are set up in OneNAS in a browser.")
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.horizontal, 4)
                        if mine.isEmpty {
                            CardEmpty(icon: "rectangle.stack", text: "No albums yet.").card()
                        } else {
                            grid(mine)
                        }
                        if !shared.isEmpty {
                            Text("Shared with you")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(Theme.muted)
                                .padding(.horizontal, 4)
                                .padding(.top, 6)
                                .accessibilityAddTraits(.isHeader)
                            grid(shared)
                        }
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .refreshable {
                // As loading the page again in a browser: this account's options are read again too,
                // and with them what's to be done with a sensitive picture on a cover
                Task { await session.refreshConfig() }
                await load()
            }
        }
        .navigationTitle("Albums")
        .navigationDestination(for: FileAlbum.self) { PhotoAlbumView(album: $0) }
        // Every account may make albums of its own, as on the web: the NAS keeps them apart
        .toolbar { Button("New album", systemImage: "plus") { name = ""; naming = true } }
        .alert("New album", isPresented: $naming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Create") { change { try await $0.newAlbum(name.trimmingCharacters(in: .whitespaces)) } }
        }
        .alert("Rename album", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } }), presenting: renaming) { album in
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Rename") {
                let new = name.trimmingCharacters(in: .whitespaces)
                if !new.isEmpty, new != album.name { change { try await $0.renameAlbum(album.id, to: new) } }
            }
        }
        .confirmationDialog("Delete this album? The files in it stay where they are.",
                            isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                            titleVisibility: .visible, presenting: deleting) { album in
            Button("Delete album", role: .destructive) { change { try await $0.deleteAlbum(album.id) } }
        }
        .problem($problem)
        .task { await load() }
    }

    private func grid(_ albums: [FileAlbum]) -> some View {
        LazyVGrid(columns: columns, alignment: .leading, spacing: 16) {
            ForEach(albums) { card($0) }
        }
    }

    /// An album as the web draws it: its cover, its name, and how much is in it.
    private func card(_ album: FileAlbum) -> some View {
        NavigationLink(value: album) {
            VStack(alignment: .leading, spacing: 8) {
                AlbumCover(album: album, round: round)
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Theme.line.opacity(0.7)))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1)
                    Text(Self.detail(album)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(2).multilineTextAlignment(.leading)
                }
                .padding(.horizontal, 2)
            }
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            if album.mine {
                Button("Rename", systemImage: "pencil") { name = album.name; renaming = album }
                Button("Delete album", systemImage: "trash", role: .destructive) { deleting = album }
            }
        }
    }

    /// Under an album's name, in the web's words: how much is in it, and who shares it.
    nonisolated static func detail(_ album: FileAlbum) -> String {
        let size = album.smart ? "Smart album" : count(album.files)
        if let by = album.sharedBy, !by.isEmpty { return "\(size) · from \(by)" }
        if let with = album.sharedWith, !with.isEmpty { return "\(size) · shared with \(with.joined(separator: ", "))" }
        return size
    }

    nonisolated static func count(_ files: Int) -> String { files == 1 ? "1 file" : "\(files.formatted()) files" }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($albums) { try await $0.photoAlbums() }
        round += 1
    }
}

/// An album's cover. The list of albums doesn't say whether the picture on it is one the NAS marked
/// sensitive. So for an account that blurs those, a cover waits until the NAS has been asked about
/// it, and stays blurred when it is one: the album still opens, and in it the picture can be tapped
/// to show. (An account that hides them gets no such picture from the NAS at all.)
private struct AlbumCover: View {
    @Environment(Session.self) private var session
    var album: FileAlbum
    /// Goes up each time the list is read again: time to ask again, a picture may have been marked since.
    var round: Int
    /// What the NAS said about the cover. Nil until it has, and when it wouldn't.
    @State private var sensitive: Bool?
    /// The picture the answer is about.
    @State private var askedAbout: Int?

    var body: some View {
        let blurs = album.cover != nil && (session.config?.sensitiveMode ?? .blur) == .blur
        let waiting = blurs && askedAbout != album.cover
        // A cover the NAS wouldn't answer for isn't shown: the album's mark stands in for it
        PhotoTile(url: blurs && !waiting && sensitive == nil ? nil : url, veiled: blurs && sensitive == true, tapShows: false, held: waiting,
                  icon: album.smart ? "magnifyingglass" : "rectangle.stack", corner: 12)
            .task(id: [blurs ? album.cover ?? 0 : 0, round]) {
                guard blurs, let cover = album.cover, let client = session.client else { return }
                let answer = await client.isSensitive(item: cover, in: album.id, mine: album.mine)
                if Task.isCancelled { return }
                sensitive = answer
                askedAbout = cover
            }
    }

    /// An album's own is this account's file. One that was shared is asked for through the album,
    /// which is the permission: the file may be in a folder this account can't open.
    private var url: URL? {
        guard let client = session.client, let cover = album.cover else { return nil }
        return album.mine ? client.thumbURL(cover) : client.albumThumbURL(album.id, item: cover)
    }
}

/// One album, as the web's page for it: how much is in it and who shares it, what a smart album
/// goes by, then everything in it as tiles. A photo or video opens in the viewer, where swiping
/// moves through the album's pictures; any other file opens its own page.
struct PhotoAlbumView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var album: FileAlbum
    @State private var page: Loaded<AlbumPage> = .waiting
    @State private var problem: String?
    /// Sensitive pictures that were tapped to show, by the name the viewer knows each by.
    @State private var shown: Set<String> = []
    @State private var viewing: Viewing?
    @State private var pushed: Item?
    @State private var width: CGFloat = 0
    @State private var fetchingMore = false
    @State private var renaming = false
    @State private var name = ""
    @State private var deleting = false
    /// The size chosen in Photos: the two grids are the same tiles.
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    /// The picture the viewer was opened on, by the name the viewer knows it by.
    struct Viewing: Identifiable {
        var id: String
    }

    /// How many the NAS sends at a time.
    private static let pageSize = 200

    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }
    private var title: String { page.value?.album.name ?? album.name }
    private var isMine: Bool { page.value?.album.mine ?? album.mine }

    var body: some View {
        LoadedView(state: page, retry: load) { page in
            // The NAS leaves these out itself for an account that hides them. This is for one marked just now.
            let items = page.items.filter { !(mode == .hide && $0.sensitive == true) }
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    head(page)
                    if items.isEmpty {
                        nothing(page)
                    } else {
                        LazyVGrid(columns: PhotoTile.columns(.nearest(tileChoice), in: width), spacing: PhotoTile.gap) {
                            ForEach(items) { tile($0, in: page) }
                        }
                    }
                    if page.items.count < page.total { showMore(page) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .refreshable {
                // As in Photos: this account's options are read again with the album, and a
                // picture tapped to show goes back to blurred
                Task { await session.refreshConfig() }
                await load()
                shown = []
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            // An album is its maker's to rename and delete, whatever else the account may do
            if isMine {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button("Rename", systemImage: "pencil") { name = title; renaming = true }
                        Button("Delete album", systemImage: "trash", role: .destructive) { deleting = true }
                    } label: {
                        Label("Album", systemImage: "ellipsis.circle")
                    }
                    .accessibilityIdentifier("albumActions")
                }
            }
        }
        .alert("Rename album", isPresented: $renaming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Rename") { Task { await rename() } }
        }
        .confirmationDialog("Delete this album? The files in it stay where they are.", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete album", role: .destructive) { Task { await delete() } }
        }
        .fullScreenCover(item: $viewing) { v in
            if let now = page.value {
                PhotoViewer(shots: shots(in: now), start: v.id, mode: mode, shown: $shown,
                            onMark: session.canEdit ? { await mark($0, sensitive: $1) } : nil,
                            onFile: opensFiles(now) ? { leave(for: $0) } : nil)
            }
        }
        .navigationDestination(item: $pushed) { ItemView(item: $0).background(Theme.bg.ignoresSafeArea()) }
        .problem($problem)
        .task {
            // Back from a file, the album is read again: the file may have been renamed or trashed.
            // Not once more than the first lot is showing, which reading again would roll back up.
            if (page.value?.items.count ?? 0) <= Self.pageSize { await load() }
        }
    }

    // ---------------------------------------------------------------- the page

    /// Under the album's name, what the web says there: how much is in it and whose it is, what a
    /// smart album goes by, and who it's shared with.
    private func head(_ page: AlbumPage) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(PhotoAlbumsView.count(page.total) + ((page.album.sharedBy ?? album.sharedBy).map { " · shared by \($0)" } ?? ""))
                .font(.footnote)
                .foregroundStyle(Theme.muted)
            if let smart = page.album.smart {
                ChipFlow(spacing: 6) {
                    Text("Smart album:").font(.footnote).foregroundStyle(Theme.muted)
                    ForEach(Array(Self.rules(smart).enumerated()), id: \.offset) { Chip(text: $0.element) }
                    if let query = Self.search(for: smart) {
                        NavigationLink(value: Route.search(query)) {
                            Text("Open as a search")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(Theme.shared.accent)
                                .padding(.vertical, 3)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            if page.album.mine, let with = page.sharedWith?.map(\.name) ?? album.sharedWith, !with.isEmpty {
                Text("Shared with \(with.joined(separator: ", ")).").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
    }

    @ViewBuilder private func nothing(_ page: AlbumPage) -> some View {
        if page.album.smart != nil {
            ContentUnavailableView("Nothing matches this search yet", systemImage: "magnifyingglass")
                .frame(maxWidth: .infinity)
                .padding(.top, 50)
        } else {
            ContentUnavailableView("Nothing in this album yet", systemImage: "rectangle.stack",
                                   description: Text("Open a file and choose Add to album."))
                .frame(maxWidth: .infinity)
                .padding(.top, 50)
        }
    }

    private func showMore(_ page: AlbumPage) -> some View {
        VStack(spacing: 8) {
            Button("Show more") { Task { await fetchMore() } }
                .buttonStyle(.bordered)
                .disabled(fetchingMore)
            Text("Showing \(page.items.count.formatted()) of \(page.total.formatted())").font(.footnote).foregroundStyle(Theme.muted)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 6)
    }

    private func tile(_ item: Item, in page: AlbumPage) -> some View {
        let key = "n\(item.id)", picture = Self.isPicture(item)
        let veiled = picture && item.sensitive == true && mode == .blur && !shown.contains(key)
        let face = PhotoTile(url: thumb(of: item, in: page.album), video: item.kind == "video", veiled: veiled,
                             icon: Kind.icon(item.kind, type: item.type), oneAtATime: Kind.isDrawn(item.kind))
        return Group {
            if picture {
                Button {
                    if veiled {
                        // As in Photos: the first tap shows a blurred picture, the next one opens it
                        withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(key) }
                    } else {
                        viewing = Viewing(id: key)
                    }
                } label: {
                    face
                }
            } else {
                NavigationLink(value: Route.item(item)) { face }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(veiled ? "Sensitive, blurred, \(item.displayName)" : item.displayName)
        .accessibilityHint(veiled ? "Shows it" : "")
        .contextMenu {
            // A picture's tap opens the viewer, so the way to its own page is here as well as there
            if picture, opensFiles(page) {
                Button("Go to the file", systemImage: "doc") { pushed = item }
            }
            // Its owner's to do, and anyone's it's shared with once the owner lets them add
            if page.album.takesFiles {
                Button("Take out of the album", systemImage: "minus.circle", role: .destructive) {
                    Task { await takeOut(item) }
                }
            }
        }
    }

    nonisolated static func isPicture(_ item: Item) -> Bool { item.kind == "image" || item.kind == "video" }

    /// In an album someone else shared, a picture is asked for through the album: the album is the
    /// permission, and the file itself may be in a folder this account can't open.
    private func thumb(of item: Item, in album: AlbumPage.Info) -> URL? {
        guard let client = session.client else { return nil }
        return album.mine ? client.thumbURL(item.id) : client.albumThumbURL(album.id, item: item.id)
    }

    /// The album's photos and videos, as the viewer takes them.
    private func shots(in page: AlbumPage) -> [Shot] {
        guard let client = session.client else { return [] }
        return page.items.filter { Self.isPicture($0) && !(mode == .hide && $0.sensitive == true) }.map { item in
            var shot = client.shot(item)
            if !page.album.mine {
                shot.thumb = client.albumThumbURL(page.album.id, item: item.id)
                shot.big = client.albumThumbURL(page.album.id, item: item.id, large: true)
            }
            return shot
        }
    }

    /// Whether a file in this album has a page of its own that this account can open. In an album
    /// someone else shared, an account kept to some folders may not: the album is its only way in.
    private func opensFiles(_ page: AlbumPage) -> Bool {
        page.album.mine || session.config?.me.isLimited != true
    }

    private func leave(for file: Item) {
        viewing = nil
        pushed = file
    }

    /// What a smart album goes by, in the web's words for each rule: "words: beach", "kind: image".
    nonisolated static func rules(_ smart: [String: String]) -> [String] {
        // The app reads the NAS's names its own way ("date_from" arrives as "dateFrom"): both are known here
        let labels: [(keys: [String], label: String)] = [
            (["q"], "words"), (["kind"], "kind"), (["category"], "category"), (["tag"], "tag"), (["folder"], "folder"),
            (["ext"], "type"), (["date_from", "dateFrom"], "from"), (["date_to", "dateTo"], "to"),
            (["doc_type", "docType"], "document type"), (["correspondent"], "from"), (["person"], "person"),
        ]
        var out: [String] = [], known: Set<String> = ["sort"]
        for (keys, label) in labels {
            known.formUnion(keys)
            guard let key = keys.first(where: { smart[$0] != nil }), let value = smart[key] else { continue }
            // A person is a number to the NAS, which says nothing to anyone
            out.append("\(label): \(key == "person" ? "someone" : value)")
        }
        for key in smart.keys.sorted() where !known.contains(key) {
            out.append("\(key): \(smart[key] ?? "")")
        }
        return out
    }

    /// The same search on the Search page, when that page can ask everything the album asks. It
    /// can't ask for a kind of file by its ending, for dates or for a person.
    nonisolated static func search(for smart: [String: String]) -> SearchQuery? {
        var query = SearchQuery()
        for (key, value) in smart where !value.isEmpty {
            switch key {
            case "q": query.text = value
            case "kind": query.kind = value
            case "category": query.category = value
            case "tag": query.tag = value
            case "folder": query.folder = value
            case "doc_type", "docType": query.docType = value
            case "correspondent": query.correspondent = value
            case "sort": query.sort = SearchQuery.Sort(rawValue: value) ?? query.sort
            default: return nil
            }
        }
        return query
    }

    // ---------------------------------------------------------------- fetching and changing

    private func load() async {
        await session.load($page) { try await $0.photoAlbum(album.id) }
    }

    /// The next lot, as the web's "Show more".
    private func fetchMore() async {
        guard !fetchingMore, let client = session.client, let offset = page.value?.items.count else { return }
        fetchingMore = true
        defer { fetchingMore = false }
        do {
            let more = try await client.photoAlbum(album.id, offset: offset)
            guard var now = page.value else { return }
            let had = Set(now.items.map(\.id))
            let fresh = more.items.filter { !had.contains($0.id) }
            now.items += fresh
            // Nothing new came: there's no more to show, whatever the count said
            now.total = fresh.isEmpty ? now.items.count : more.total
            page = .here(now)
        } catch APIError.notSignedIn {
            session.ended()
        } catch is CancellationError {
        } catch {
            problem = error.localizedDescription
        }
    }

    private func takeOut(_ item: Item) async {
        if let failed = await session.attempt({ try await $0.removeFromAlbum(album.id, items: [item.id]) }) {
            problem = failed
        } else if var now = page.value {
            now.items.removeAll { $0.id == item.id }
            now.total = max(0, now.total - 1)
            page = .here(now)
        }
    }

    private func rename() async {
        let new = name.trimmingCharacters(in: .whitespaces)
        guard !new.isEmpty, new != title else { return }
        if let failed = await session.attempt({ try await $0.renameAlbum(album.id, to: new) }) {
            problem = failed
        } else if var now = page.value {
            now.album.name = new
            page = .here(now)
        }
    }

    private func delete() async {
        if let failed = await session.attempt({ try await $0.deleteAlbum(album.id) }) {
            problem = failed
        } else {
            dismiss()
        }
    }

    /// Tells the NAS a picture is sensitive, or isn't, and has the album show it that way at once.
    /// Gives back what went wrong, if anything did.
    private func mark(_ shot: Shot, sensitive on: Bool) async -> String? {
        guard case .nas(let id) = shot.home else { return nil }
        if let failed = await session.attempt({ try await $0.markSensitive(item: id, on: on) }) { return failed }
        // Hidden means gone, from in front of whoever just marked it too
        if on, mode == .hide { viewing = nil }
        if on { shown.remove(shot.id) }
        if var now = page.value, let i = now.items.firstIndex(where: { $0.id == id }) {
            now.items[i].sensitive = on
            page = .here(now)
        }
        return nil
    }
}
