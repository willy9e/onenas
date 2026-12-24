import AVKit
import QuickLook
import SwiftUI

/// Albums: sets of photos and files gathered by hand, or by a rule ("smart"). As on the web, each
/// is a cover with its name and how much is in it: this account's own first, then the ones other
/// accounts on the NAS shared with it.
struct PhotoAlbumsView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var albums: Loaded<[FileAlbum]> = .waiting
    @State private var naming = false
    @State private var name = ""
    @State private var renaming: FileAlbum?
    @State private var deleting: FileAlbum?
    @State private var problem: String?
    /// How many times the list has been read: see `AlbumCover`.
    @State private var round = 0

    /// Room for a name's first words, whatever size the type is.
    @ScaledMetric(relativeTo: .subheadline) private var nameWidth: CGFloat = 98

    /// Two covers across an iPhone held upright, however narrow; three to five with more room. With
    /// very large type it's one, for the name under it.
    private var columns: [GridItem] {
        [GridItem(.adaptive(minimum: min(280, max(150, nameWidth))), spacing: 14, alignment: .top)]
    }

    var body: some View {
        LoadedView(state: albums, retry: load) { albums in
            let mine = albums.filter(\.mine), shared = albums.filter { !$0.mine }
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if albums.isEmpty {
                        EmptyNote(icon: "rectangle.stack", title: "No albums yet",
                                  text: "Make one here, then add photos and files to it from a file's page.")
                            .padding(.top, 32)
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
                            SectionHeading("Shared with you")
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
        let large = typeSize.isAccessibilitySize
        return NavigationLink(value: album) {
            VStack(alignment: .leading, spacing: 8) {
                AlbumCover(album: album, round: round)
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Theme.line.opacity(0.7)))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(large ? nil : 1)
                    Text(Self.detail(album)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(large ? nil : 2)
                }
                .multilineTextAlignment(.leading)
                .padding(.horizontal, 2)
            }
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            if album.mine {
                Button("Rename", systemImage: "pencil") { name = album.name; renaming = album }
                Button("Delete album", systemImage: "trash", role: .destructive) { deleting = album }.tint(.red)
            }
        }
        .confirmationDialog("Delete this album? The files in it stay where they are.", isPresented: $deleting.isAbout(album), titleVisibility: .visible) {
            Button("Delete album", role: .destructive) { change { try await $0.deleteAlbum(album.id) } }
        }
    }

    /// Under an album's name, in the web's words: how much is in it, and who shares it.
    nonisolated static func detail(_ album: FileAlbum) -> String {
        let size = album.smart ? "Smart album" : Upkeep.count(album.files, "file", "files")
        if let by = album.sharedBy, !by.isEmpty { return "\(size) · from \(by)" }
        if let with = album.sharedWith, !with.isEmpty { return "\(size) · shared with \(with.joined(separator: ", "))" }
        return size
    }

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

/// One album, as the web's page for it: how much is in it and who shares it, what a smart album
/// goes by, then everything in it as tiles. A photo or video opens in the viewer, where swiping
/// moves through the album's pictures; any other file opens its own page.
///
/// In an album that somebody else shared, a file's own page may say that it isn't there: the album is
/// the permission, and not the folder the file is in. So there what's opened comes through the album.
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
    /// A song from an album that somebody else shared.
    @State private var song: AlbumFile?
    @State private var fetch = AlbumFetch()
    @State private var preview: URL?
    /// The page is the one that's open. A file that comes while it isn't is shown when it is again.
    @State private var onScreen = false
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

    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }
    private var title: String { page.value?.album.name ?? album.name }
    private var isMine: Bool { page.value?.album.mine ?? album.mine }

    var body: some View {
        LoadedView(state: page, retry: load) { page in
            // The NAS leaves these out itself for an account that hides them. This is for one marked
            // just now, and for an account that has only just come to hide them.
            let items = page.items.filter { !mode.leavesOut($0.sensitive) }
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
                        Button("Delete album", systemImage: "trash", role: .destructive) { deleting = true }.tint(.red)
                    } label: {
                        Label("Album", systemImage: "ellipsis.circle")
                    }
                    .accessibilityIdentifier("albumActions")
                    .confirmationDialog("Delete this album? The files in it stay where they are.", isPresented: $deleting, titleVisibility: .visible) {
                        Button("Delete album", role: .destructive) { Task { await delete() } }
                    }
                }
            }
        }
        .alert("Rename album", isPresented: $renaming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Rename") { Task { await rename() } }
        }
        .fullScreenCover(item: $viewing, onDismiss: showWhatCame) { v in
            if let now = page.value {
                PhotoViewer(shots: shots(in: now), start: v.id, mode: mode, shown: $shown,
                            onMark: session.canEdit ? { await mark($0, sensitive: $1) } : nil,
                            onFile: { leave(for: $0) })
            }
        }
        .fullScreenCover(item: $song, onDismiss: showWhatCame) { AlbumPlayer(file: $0) }
        .quickLookPreview($preview)
        .onChange(of: preview) { was, now in
            // The preview closed: nothing of the file stays on this iPhone
            if now == nil, let was { FilesExtra.forgetLockedCopy(was) }
        }
        .onAppear { onScreen = true; showWhatCame() }
        .onDisappear { onScreen = false }
        .onChange(of: fetch.came) { showWhatCame() }
        .opens($pushed) { Route.item($0) }
        .problem($problem)
        // This account has come to hide sensitive pictures, or to see them again: the NAS leaves them
        // out, and out of the count. One that's open goes at once, as in Photos.
        .onChange(of: mode == .hide) { _, hides in
            if hides { viewing = nil }
            Task { await load() }
        }
        // Back from a file, the album is read again: the file may have been renamed or trashed
        .task { await load() }
    }

    // ---------------------------------------------------------------- the page

    /// Under the album's name, what the web says there: how much is in it and whose it is, what a
    /// smart album goes by, and who it's shared with.
    private func head(_ page: AlbumPage) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(Upkeep.count(page.total, "file", "files") + ((page.album.sharedBy ?? album.sharedBy).map { " · shared by \($0)" } ?? ""))
                .font(.footnote)
                .foregroundStyle(Theme.muted)
            if let smart = page.album.smart {
                Flow(spacing: 6, lineSpacing: 6) {
                    Text("Smart album:").font(.footnote).foregroundStyle(Theme.muted)
                    ForEach(Array(Self.rules(smart).enumerated()), id: \.offset) { Chip(text: $0.element) }
                    if let query = Self.search(for: smart) {
                        NavigationLink(value: Route.search(query)) {
                            Text("Open as a search")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(Theme.shared.accent)
                                .padding(.vertical, 13)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .padding(.vertical, -10)            // as tall as the chips it follows, with more to tap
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
            EmptyNote(icon: "magnifyingglass", title: "Nothing matches this search yet").padding(.top, 22)
        } else {
            EmptyNote(icon: "rectangle.stack", title: "Nothing in this album yet", text: "Open a file and choose Add to album.")
                .padding(.top, 22)
        }
    }

    private func showMore(_ page: AlbumPage) -> some View {
        VStack(spacing: 8) {
            PagingButton(busy: fetchingMore) { Task { await fetchMore() } }
            Text("Showing \(page.items.count.formatted()) of \(page.total.formatted())").font(.footnote).foregroundStyle(Theme.muted)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 6)
    }

    private func tile(_ item: Item, in page: AlbumPage) -> some View {
        let key = "n\(item.id)", picture = Self.isPicture(item)
        let veiled = mode.veils(item.sensitive, tapped: shown.contains(key))
        let coming = fetch.file?.id == item.id
        let face = PhotoTile(url: thumb(of: item, in: page.album), video: item.kind == "video", veiled: veiled, tapShows: picture,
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
            } else if page.album.mine {
                NavigationLink(value: Route.item(item)) { face }
            } else {
                Button { open(AlbumFile(album: page.album.id, item: item)) } label: {
                    face.overlay { if coming { onItsWay } }
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(picture ? PhotoTile.spoken(video: item.kind == "video", veiled: veiled, item.displayName) : item.displayName)
        .accessibilityValue(coming ? "Fetching the file" : "")
        .accessibilityHint(picture && veiled ? "Shows it" : coming ? "Stops fetching it" : "")
        .contextMenu {
            // A picture's tap opens the viewer, so the way to its own page is here as well as there
            if picture, page.album.mine {
                Button("Go to the file", systemImage: "doc") { pushed = item }
            }
            // Its owner's to do, and anyone's it's shared with once the owner lets them add
            if page.album.takesFiles {
                Button("Take out of the album", systemImage: "minus.circle", role: .destructive) {
                    Task { await takeOut(item) }
                }
                .tint(.red)
            }
        }
    }

    /// Over the tile of a file that's being fetched: how far it has come, and that a tap stops it.
    private var onItsWay: some View {
        VStack(spacing: 6) {
            if let progress = fetch.progress {
                Text(progress.formatted(.percent.precision(.fractionLength(0)))).font(.footnote.weight(.semibold)).monospacedDigit()
                    .lineLimit(1).minimumScaleFactor(0.6)
            } else {
                ProgressView().tint(.white)
            }
            Image(systemName: "xmark.circle.fill").font(.title3)
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.black.opacity(0.55), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
    }

    nonisolated static func isPicture(_ item: Item) -> Bool { item.kind == "image" || item.kind == "video" }

    /// In an album someone else shared, a picture is asked for through the album: the album is the
    /// permission, and the file itself may be in a folder this account can't open.
    private func thumb(of item: Item, in album: AlbumPage.Info) -> URL? {
        guard let client = session.client else { return nil }
        return album.mine ? client.thumbURL(item.id, changed: item.mtime) : client.albumThumbURL(album.id, item: item.id)
    }

    /// The album's photos and videos, as the viewer takes them.
    private func shots(in page: AlbumPage) -> [Shot] {
        guard let client = session.client else { return [] }
        return page.items.filter { Self.isPicture($0) && !mode.leavesOut($0.sensitive) }.map { item in
            var shot = client.shot(item)
            if !page.album.mine {
                shot.thumb = client.albumThumbURL(page.album.id, item: item.id)
                shot.big = client.albumThumbURL(page.album.id, item: item.id, large: true)
                shot.play = nil
                shot.inAlbum = AlbumFile(album: page.album.id, item: item)
            }
            return shot
        }
    }

    private func leave(for file: Item) {
        viewing = nil
        pushed = file
    }

    /// Opens a song or any other file from an album that somebody else shared. A second tap on one
    /// that's being fetched stops it.
    private func open(_ file: AlbumFile) {
        if file.item.kind == "audio" {
            song = file
        } else if fetch.file?.id == file.id {
            fetch.stop()
        } else if let client = session.client {
            fetch.start(file, from: client)
        }
    }

    /// Not over a picture or a song that was opened meanwhile: once that's closed.
    private func showWhatCame() {
        guard onScreen, viewing == nil, song == nil, let came = fetch.take() else { return }
        switch came.result {
        case .success(let file):
            preview = file
        case .failure(APIError.notSignedIn):
            session.ended(for: came.client)
        case .failure(let error):
            guard session.client === came.client else { return }
            if case APIError.unreachable = error { session.wentQuiet() }
            problem = error.localizedDescription
        }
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
    /// can't ask for a kind of file by its ending, for dates, or for two people at once.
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
            case "person":
                guard let person = Int(value) else { return nil }
                query.person = person
            case "sort": query.sort = SearchQuery.Sort(rawValue: value) ?? query.sort
            default: return nil
            }
        }
        return query
    }

    // ---------------------------------------------------------------- fetching and changing

    /// Reads the album, or as much of it again as was showing: a long one isn't rolled back up under
    /// whoever has scrolled down in it.
    private func load() async {
        await session.load($page) { c in
            var now = try await c.photoAlbum(album.id)
            while now.items.count < min(page.value?.items.count ?? 0, now.total) {
                now = Self.joined(now, with: try await c.photoAlbum(album.id, offset: now.items.count))
            }
            return now
        }
    }

    /// The next lot, as the web's "Show more".
    private func fetchMore() async {
        guard !fetchingMore, let offset = page.value?.items.count else { return }
        fetchingMore = true
        defer { fetchingMore = false }
        var more: AlbumPage?
        if let failed = await session.attempt({ more = try await $0.photoAlbum(album.id, offset: offset) }) { problem = failed }
        // An album that was read again meanwhile may be shorter now: this lot would leave a gap in it
        guard let more, let now = page.value, now.items.count == offset else { return }
        page = .here(Self.joined(now, with: more))
    }

    /// An album with its next lot. When nothing new came there's no more to show, whatever the count said.
    nonisolated static func joined(_ page: AlbumPage, with more: AlbumPage) -> AlbumPage {
        var out = page
        let had = Set(page.items.map(\.id))
        let fresh = more.items.filter { !had.contains($0.id) }
        out.items += fresh
        out.total = fresh.isEmpty ? out.items.count : more.total
        return out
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
        if mode.leavesOut(on) { viewing = nil }
        if on { shown.remove(shot.id) }
        if var now = page.value, let i = now.items.firstIndex(where: { $0.id == id }) {
            now.items[i].sensitive = on
            page = .here(now)
        }
        return nil
    }
}

// MARK: - What somebody else shared

/// A file in an album that somebody else shared, opened through it: the album is the permission.
struct AlbumFile: Identifiable, Hashable, Sendable {
    var album: Int
    var item: Item

    var id: Int { item.id }
}

/// A video or a song from an album that somebody else shared. In iOS's own player, as the web has the
/// browser's there: the app's own goes by what the NAS says of the file itself, which it may not
/// say to this account.
struct AlbumPlayer: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var file: AlbumFile
    @State private var way: Loaded<Way> = .waiting
    /// Whether it was set going. That's done once: the player goes from here while it fills the whole
    /// screen, and appears anew when it's back.
    @State private var begun = false

    /// How it can be played.
    private enum Way {
        case asItIs(AVPlayer)
        /// iOS can't, and the NAS makes it into something iOS can: that's for the app's own screen.
        case converted
        case not
    }

    var body: some View {
        // In a stack, so the asking isn't started again when the one takes the place of the other
        ZStack {
            if case .converted? = way.value {
                VideoScreen(what: .file(file.item))
            } else {
                NavigationStack {
                    LoadedView(state: way, retry: open, onItsOwn: true) { way in
                        if case .asItIs(let player) = way {
                            SystemPlayer(player: player)
                                .background(.black)
                                .onAppear { start(player) }
                        } else {
                            EmptyNote(icon: "play.slash", title: "Couldn't play this", text: "This iPhone can't play this file.")
                                .padding(.horizontal, 16)
                                .frame(maxHeight: .infinity)
                        }
                    }
                    .navigationTitle(file.item.displayName)
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                    }
                }
            }
        }
        // As for any film: on black, whatever the app's look
        .preferredColorScheme(.dark)
        // Not again when the player is back from filling the screen: it would start over
        .task { if way.value == nil { await open() } }
    }

    private func open() async {
        await session.load($way) { c in
            let item = file.item
            // The NAS is asked first: it says why not, where a player has only that it couldn't
            try await c.checkAlbumFile(file.album, item: item.id)
            let asset = c.asset(c.albumFileURL(file.album, item: item.id), type: item.type)
            if (try? await asset.load(.isPlayable)) == true { return .asItIs(AVPlayer(playerItem: AVPlayerItem(asset: asset))) }
            guard item.kind == "video" else { return .not }
            do {
                _ = try await c.playInfo(item.id)
                return .converted
            } catch APIError.notFound {
                // It converts only for an account that may open the file itself
                return .not
            }
        }
    }

    /// The music in the app waits meanwhile, and so does what another app plays.
    private func start(_ player: AVPlayer) {
        guard !begun else { return }
        begun = true
        MusicPlayer.shared.standAside(true)
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        player.play()
    }

    /// iOS's own player, with its own buttons. It stops when it's taken away for good, and not each time
    /// it goes from the screen: see `begun`.
    private struct SystemPlayer: UIViewControllerRepresentable {
        var player: AVPlayer

        func makeUIViewController(context: Context) -> AVPlayerViewController {
            let screen = AVPlayerViewController()
            screen.player = player
            return screen
        }

        func updateUIViewController(_ screen: AVPlayerViewController, context: Context) {}

        static func dismantleUIViewController(_ screen: AVPlayerViewController, coordinator: ()) {
            // iOS takes the sound back only from an app that has nothing left to play
            screen.player?.replaceCurrentItem(with: nil)
            screen.player = nil
            MusicPlayer.shared.standAside(false)
            // Another app's podcast, which this made stop, hears that it may go on. Not while there's
            // music in this app, which waits to be played on.
            guard MusicPlayer.shared.current == nil else { return }
            Task.detached { try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation) }
        }
    }
}

/// A file on its way out of an album that somebody else shared, one at a time: another takes its
/// place. It goes on while the page is covered (another tab, a picture opened) and stops when the page
/// is closed.
@MainActor @Observable
private final class AlbumFetch {
    /// What came of it, for the page to show once.
    struct Came: Equatable {
        let id = UUID()
        var result: Result<URL, Error>
        /// Whose word it was, for a sign-in that has ended.
        var client: OneNASClient
        static func == (a: Came, b: Came) -> Bool { a.id == b.id }
    }

    /// The one that's being fetched.
    private(set) var file: AlbumFile?
    /// How far it has come, once that can be said.
    private(set) var progress: Double?
    private(set) var came: Came?
    @ObservationIgnored private var task: Task<Void, Never>?

    func start(_ file: AlbumFile, from client: OneNASClient) {
        stop()
        self.file = file
        // Held weakly: a page that's closed lets go of this, which stops the fetch
        task = Task { [weak self] in
            let result: Result<URL, Error>
            do {
                // Asked first: a NAS that says nothing isn't waited for as long as a whole file may take
                try await client.checkAlbumFile(file.album, item: file.item.id)
                let fetched = try await client.download(client.albumFileURL(file.album, item: file.item.id), expecting: file.item.size) { [weak self] in
                    if self?.file == file { self?.progress = $0 }
                }
                // Among the copies that nothing keeps: it's somebody else's file
                let copy = try FilesExtra.lockedCopy(of: fetched, named: file.item.name)
                if Task.isCancelled {
                    FilesExtra.forgetLockedCopy(copy)
                    throw CancellationError()
                }
                result = .success(copy)
            } catch {
                result = .failure(error)
            }
            // Stopped, and by now another one may be on its way
            guard let self, !Task.isCancelled else { return }
            self.file = nil
            if case .failure(let error) = result, error is CancellationError { return }
            self.came = Came(result: result, client: client)
        }
    }

    /// What came, handed over once.
    func take() -> Came? {
        guard let ready = came else { return nil }
        came = nil
        return ready
    }

    func stop() {
        task?.cancel()
        task = nil
        file = nil
        progress = nil
    }

    deinit { task?.cancel() }
}
