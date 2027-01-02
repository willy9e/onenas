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
    @State private var sheet: AlbumSheet?
    /// An album that has just been made: its page opens, as on the web.
    @State private var made: FileAlbum?
    @State private var said: Said?
    @State private var problem: String?
    @State private var asking = Round()

    private static let about = "Pick photos and files for an album in Photos or Browse (Select, then Album), or make a smart album: a search that keeps itself up to date (“receipts this year”, “Anna at the beach”). \(ThisDevice.Hold) an album to share it with the other accounts on this NAS."

    /// Room for a name's first words, whatever size the type is.
    @ScaledMetric(relativeTo: .subheadline) private var nameWidth: CGFloat = 98

    /// Two covers across an iPhone held upright, however narrow; three to five with more room. With
    /// very large type it's one, for the name under it.
    private var columns: [GridItem] {
        [GridItem(.adaptive(minimum: min(280, max(Space.shared.isTight ? 132 : 150, nameWidth))), spacing: Space.gap, alignment: .top)]
    }

    var body: some View {
        LoadedView(state: albums, retry: load) { albums in
            let mine = albums.filter(\.mine), shared = albums.filter { !$0.mine }
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if albums.isEmpty {
                        EmptyNote(icon: "rectangle.stack", title: "No albums yet",
                                  text: "Make one, then pick photos and files for it in Photos or Browse. Or make a smart album: a search that keeps itself up to date.") {
                            Button("New album") { name = ""; naming = true }.buttonStyle(.quiet)
                            Button("New smart album") { sheet = .new() }.buttonStyle(.quiet)
                        }
                        .padding(.top, 32)
                    } else {
                        // The web's line under its heading, with the iPhone's words for the ways there
                        if mine.isEmpty {
                            CardEmpty(icon: "rectangle.stack", text: "No albums yet.").card()
                        } else {
                            grid(mine)
                        }
                        if !shared.isEmpty {
                            SectionHeading("Shared with you")
                            grid(shared)
                        }
                        PageWords(Self.about)
                    }
                }
                .padding(.horizontal, Space.edge)
                .padding(.top, 4)
                .padding(.bottom, 28)
                .pageWidth()
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Albums")
        // Every account may make albums of its own, as on the web: the NAS keeps them apart
        .toolbar {
            Menu {
                Button("New album", systemImage: "rectangle.stack.badge.plus") { name = ""; naming = true }
                Button("New smart album", systemImage: "sparkle.magnifyingglass") { sheet = .new() }
            } label: {
                Label("New album", systemImage: "plus")
            }
            .accessibilityIdentifier("albumNew")
        }
        .alert("New album", isPresented: $naming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Create") { make() }
        }
        .alert("Rename album", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } }), presenting: renaming) { album in
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Rename") {
                let new = name.trimmingCharacters(in: .whitespaces)
                if !new.isEmpty, new != album.name { change { try await $0.renameAlbum(album.id, to: new) } }
            }
        }
        .bareSheet(item: $sheet) { sheet in
            AlbumSheets(sheet: sheet) { album, words in
                said = words.map { Said($0) }
                if case .new = sheet { made = album }
                Task { await load() }
            }
        }
        .opens($made) { $0 }
        .said($said)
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
                AlbumCover(album: album)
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
                Section {
                    // Sharing goes by the album's files, which only its page knows. One that's shared can always stop being it
                    if session.mayGiveAlbum(of: nil) || !(album.sharedWith ?? []).isEmpty {
                        Button("Share with people…", systemImage: "person.2") { sheet = .share(album) }
                    }
                    if album.smart { Button("Edit smart album…", systemImage: "slider.horizontal.3") { sheet = .rule(album) } }
                    Button("Rename…", systemImage: "pencil") { name = album.name; renaming = album }
                }
                Section { Button("Delete album", systemImage: "trash", role: .destructive) { deleting = album }.tint(.red) }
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

    private func make() {
        let name = name.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { return }
        Task {
            // Asked for once more without a look, there could be two of it
            problem = await session.attempt(inDoubt: SmartAlbumForm.doubt) {
                made = FileAlbum(id: try await $0.makeAlbum(name), name: name, smart: false, files: 0, mine: true)
            }
            await load()
        }
    }

    private func change(_ work: @escaping (NasbyClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($albums, round: $asking) { try await $0.photoAlbums() }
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
    @State private var round = Round()
    @State private var problem: String?
    /// Sensitive pictures that were tapped to show, by the name the viewer knows each by.
    @State private var shown: Set<String> = []
    @Environment(Router.self) private var router: Router?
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
    @State private var sheet: AlbumSheet?
    @State private var picks = Picks()
    @State private var deeds = ShotDeeds()
    /// The names of the people a smart album looks for, which it has only the numbers of.
    @State private var people: [Int: String] = [:]
    /// The size chosen in Photos: the two grids are the same tiles.
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    /// The picture the viewer was opened on, by the name the viewer knows it by.
    struct Viewing: Identifiable {
        var id: String
    }

    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }
    private var title: String { page.value?.album.name ?? album.name }
    private var isMine: Bool { page.value?.album.mine ?? album.mine }
    /// The album as it's known now, for the sheets that ask about it.
    private var now: FileAlbum {
        var now = album
        if let page = page.value { (now.name, now.smart, now.cover) = (page.album.name, page.album.smart != nil, page.album.cover) }
        return now
    }

    /// What's on the page. The NAS leaves out itself what this account hides: this is for a picture marked
    /// just now, and for an account that has only just come to hide them.
    private var items: [Item] { (page.value?.items ?? []).filter { !mode.leavesOut($0.sensitive) } }

    var body: some View {
        LoadedView(state: page, retry: load) { page in
            let items = items
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    head(page)
                    if items.isEmpty {
                        // All that was loaded has gone, and there's more: that's asked for
                        if page.items.count >= page.total { nothing(page) }
                    } else {
                        LazyVGrid(columns: PhotoTile.columns(.nearest(tileChoice), in: width), spacing: PhotoTile.gap) {
                            ForEach(items) { tile($0, in: page) }
                        }
                        .scrollTargetLayout()
                    }
                    if page.items.count < page.total { showMore(page) }
                }
                .frame(maxWidth: .infinity, alignment: .topLeading)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .padding(.horizontal, Space.edge)
                .padding(.top, 4)
                .padding(.bottom, 28)
                .pageWidth()
            }
            .keepsPlace { items.map(\.id) }
            .pulledDown {
                // As in Photos, a picture tapped to show goes back to blurred
                await load()
                shown = []
            }
        }
        .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
        .shotDesk(deeds, $picks, of: picks.on ? shots : [], in: page.value?.album, details: true, heard)
        .navigationTitle(picks.on ? picks.title("files") : title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if picks.on {
                PicksTools(picks: $picks, all: items.map(Self.key))
            } else {
                ToolbarItem(placement: .topBarTrailing) { actions }
            }
        }
        .alert("Rename album", isPresented: $renaming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Rename") { Task { await rename() } }
        }
        .bareSheet(item: $sheet) { sheet in
            AlbumSheets(sheet: sheet) { _, words in
                deeds.said = words.map { Said($0) }
                Task { await load() }
            }
        }
        .bareCover(item: $viewing, onDismiss: showWhatCame) { v in
            PhotoViewer(shots: shots.filter(\.isPicture), start: v.id, mode: mode, shown: $shown, showsLive: session.config?.showsLivePhotos ?? true,
                        onMark: { await mark($0, sensitive: $1) },
                        onFile: { leave(for: $0) },
                        onFolder: { viewing = nil; router?.push(.folder($0)) },
                        album: page.value?.album, onNews: heardInViewer)
        }
        .bareCover(item: $song, onDismiss: showWhatCame) { AlbumPlayer(file: $0) }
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
        .task(id: page.value?.album.smart?["person"]) { await findNames() }
    }

    // ---------------------------------------------------------------- the page

    /// Sharing it takes the switch for the files in it. One that's shared can always stop being it.
    /// (One that no longer is can still hold what others put in, which the NAS doesn't ask about: Share is then missing
    /// here although the NAS would say yes.)
    private var mayShare: Bool {
        let isShared = !(page.value?.sharedWith?.map(\.name) ?? album.sharedWith ?? []).isEmpty
        return isShared || session.mayGiveAlbum(of: now.smart ? nil : page.value?.items.map(\.path))
    }

    /// What can be done with the album itself. It's its maker's to share, rename and delete, whatever else
    /// the account may do.
    private var actions: some View {
        Menu {
            Section { Button("Select", systemImage: "checkmark.circle") { picks.start() }.disabled(items.isEmpty) }
            if isMine {
                Section {
                    if mayShare { Button("Share with people…", systemImage: "person.2") { sheet = .share(now) } }
                    if now.smart { Button("Edit smart album…", systemImage: "slider.horizontal.3") { sheet = .rule(now) } }
                    // Until one is chosen it's the file added last, and a smart album has none
                    if let album = page.value?.album, album.cover != nil {
                        Button("Back to the usual cover", systemImage: "photo.on.rectangle") { deeds.cover(nil, of: album, with: session, heard) }
                    }
                    Button("Rename…", systemImage: "pencil") { name = title; renaming = true }
                }
                Section { Button("Delete album", systemImage: "trash", role: .destructive) { deleting = true }.tint(.red) }
            }
        } label: {
            Label("Album", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("albumActions")
        .confirmationDialog("Delete this album? The files in it stay where they are.", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete album", role: .destructive) { Task { await delete() } }
        }
    }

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
                    ForEach(Array(Self.rules(smart, people: people).enumerated()), id: \.offset) { Chip(text: $0.element) }
                    NavigationLink(value: Route.asking(Self.search(for: smart))) {
                        Text("Open as a search")
                            .font(.footnote.weight(.medium))
                            .foregroundStyle(Theme.shared.accent)
                            .padding(.vertical, 13)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .padding(.vertical, -10)            // as tall as the chips it follows, with more to tap
                    if page.album.mine {
                        Button { sheet = .rule(now) } label: {
                            Text("Edit")
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(Theme.shared.accent)
                                .padding(.vertical, 13)
                                .padding(.horizontal, 10)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .padding(.vertical, -10)
                        .padding(.horizontal, -4)
                        .accessibilityLabel("Edit what it looks for")
                        .accessibilityIdentifier("albumRuleEdit")
                    }
                }
            }
            if page.album.mine, let with = page.sharedWith?.map(\.name) ?? album.sharedWith, !with.isEmpty {
                Text("Shared with \(with.joined(separator: ", ")).\(page.album.takesFiles && page.album.othersAdd == true ? " They can \(FilesExtra.othersMay)." : "")")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
        }
    }

    @ViewBuilder private func nothing(_ page: AlbumPage) -> some View {
        if page.album.smart != nil {
            EmptyNote(icon: "magnifyingglass", title: "Nothing matches this search yet").padding(.top, 22)
        } else {
            EmptyNote(icon: "rectangle.stack", title: "Nothing in this album yet",
                      text: page.album.takesFiles ? "Select photos or files elsewhere and choose Album." : nil)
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
        let key = Self.key(item), picture = Self.isPicture(item)
        let veiled = mode.veils(item.sensitive, tapped: shown.contains(key))
        let coming = fetch.file?.id == item.id && !picks.on, shot = shot(of: item, in: page.album)
        let face = PhotoTile(url: thumb(of: item, in: page.album), video: item.kind == "video", veiled: veiled, tapShows: picture,
                             icon: Kind.icon(item.kind, type: item.type), oneAtATime: Kind.isDrawn(item.kind), favorite: item.favorite == true)
        return Group {
            if picks.on {
                Button { picks.tap(key) } label: { face }
            } else if picture {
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
            } else if Self.isOwnFile(item, in: page.album) {
                NavigationLink(value: Route.item(item)) { face }
            } else {
                Button { open(AlbumFile(album: page.album.id, item: item)) } label: {
                    face.overlay { if coming { onItsWay } }
                }
            }
        }
        .buttonStyle(.plain)
        .pickable(picks, key, away: shot.map { ShotDeeds.isAway($0, on: session.client) } ?? false)
        .accessibilityLabel(picture ? PhotoTile.spoken(video: item.kind == "video", veiled: veiled, favorite: item.favorite == true, item.displayName) : item.displayName)
        .accessibilityValue(coming ? "Fetching the file" : "")
        .accessibilityHint(picks.on ? "" : picture && veiled ? "Shows it" : coming ? "Stops fetching it" : "")
        .heldForMenu(shot, veiled: veiled, $picks, deeds, session, in: page.album, tell: heard)
    }

    /// The name the viewer and the picking know a file by.
    nonisolated private static func key(_ item: Item) -> String { "n\(item.id)" }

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

    /// Whether the file itself is this account's to ask for. In an album someone else shared it's had
    /// through the album, and so is one that somebody else added to this account's own, from a folder it
    /// can't open: that comes without its folder.
    nonisolated static func isOwnFile(_ item: Item, in album: AlbumPage.Info) -> Bool { album.mine && !item.path.isEmpty }

    /// Where its picture is asked for.
    private func thumb(of item: Item, in album: AlbumPage.Info) -> URL? {
        guard let client = session.client else { return nil }
        return Self.isOwnFile(item, in: album) ? client.thumbURL(item.shownId, edit: item.editV, changed: item.mtime) : client.albumThumbURL(album.id, item: item.id)
    }

    /// A file of the album's, as the viewer and the bar for picking take it. In somebody else's album it's
    /// had through the album.
    private func shot(of item: Item, in album: AlbumPage.Info) -> Shot? {
        guard let client = session.client else { return nil }
        var shot = client.shot(item)
        if !Self.isOwnFile(item, in: album) {
            shot.thumb = client.albumThumbURL(album.id, item: item.id)
            shot.big = client.albumThumbURL(album.id, item: item.id, large: true)
            shot.play = nil
            shot.inAlbum = AlbumFile(album: album.id, item: item)
        }
        return shot
    }

    /// Everything on the page.
    private var shots: [Shot] {
        guard let album = page.value?.album else { return [] }
        return items.compactMap { shot(of: $0, in: album) }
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
    nonisolated static func rules(_ smart: [String: String], people: [Int: String] = [:]) -> [String] {
        // The app reads the NAS's names its own way ("date_from" arrives as "dateFrom"): both are known here
        let labels: [(keys: [String], label: String)] = [
            (["q"], "words"), (["kind"], "kind"), (["category"], "category"), (["tag"], "tag"), (["folder"], "folder"),
            (["ext"], "type"), (["date_from", "dateFrom"], "from"), (["date_to", "dateTo"], "to"),
            (["size_min", "sizeMin"], "at least"), (["size_max", "sizeMax"], "at most"),
            (["doc_type", "docType"], "document type"), (["correspondent"], "from"), (["person"], "person"),
        ]
        var out: [String] = [], known: Set<String> = ["sort"]
        for (keys, label) in labels {
            known.formUnion(keys)
            guard let key = keys.first(where: { smart[$0] != nil }), let value = smart[key] else { continue }
            // A person is a number to the NAS, which says nothing to anyone, and "no category" a word of its own
            let words = key == "person" ? AlbumRule(["person": value]).people.map { people[$0] ?? "someone" }
                : key == "tag" || key == "correspondent" ? SearchQuery.names(in: value)
                : key.hasPrefix("size") ? ["\(Narrowing.size(value)) MB"]
                : value.split(separator: ",").map { $0 == AlbumRule.uncategorized ? "uncategorized" : String($0) }
            out.append("\(label): \(key == "q" || key == "folder" ? value : words.joined(separator: ", "))")
        }
        let order = AlbumRule(smart).order
        if order != .newest { out.append("order: \(order.title.lowercased())") }
        for key in smart.keys.sorted() where !known.contains(key) {
            out.append("\(key): \(smart[key] ?? "")")
        }
        return out
    }

    /// The same search on the Search page. In the album's own order: an album that names none has the
    /// newest first, where a search would go by the account's option.
    nonisolated static func search(for smart: [String: String]) -> FullSearch {
        var search = FullSearch(saved: smart)
        if search.sort == nil { search.sort = .newest }
        return search
    }

    // ---------------------------------------------------------------- fetching and changing

    /// Reads the album, or as much of it again as was showing: a long one isn't rolled back up under
    /// whoever has scrolled down in it.
    private func load() async {
        await session.load($page, round: $round) { c in
            try await deeds.latest {
                var now = try await c.photoAlbum(album.id)
                while now.items.count < min(page.value?.items.count ?? 0, now.total) {
                    now = Self.joined(now, with: try await c.photoAlbum(album.id, offset: now.items.count))
                }
                return now
            }
        }
        picks.keep(only: items.map(Self.key))
    }

    private func findNames() async {
        guard let smart = page.value?.album.smart, !AlbumRule(smart).people.isEmpty, let all = try? await session.client?.people(hidden: true, everyone: true) else { return }
        people = Dictionary(all.people.compactMap { one in one.name.map { (one.id, $0) } }, uniquingKeysWith: { first, _ in first })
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

    /// Something was done with files of the album, and the page shows it at once.
    private func heard(_ news: ShotDeeds.News) {
        let ids = news.ids
        deeds.noted()
        change { now in
            if news.isGone(mode) {
                let before = now.items.count
                now.items.removeAll { ids.contains(Self.key($0)) }
                now.total = max(0, now.total - (before - now.items.count))
            }
            for i in now.items.indices where ids.contains(Self.key(now.items[i])) {
                if case .marked(let on) = news.what { now.items[i].sensitive = on }
                if case .favorite(let on) = news.what { now.items[i].favorite = on }
                if case .archived(let on) = news.what { now.items[i].archived = on }
                if case .moved(let folder) = news.what { now.items[i].path = Shot.path(now.items[i].name, in: folder) }
                if case .renamed(let name) = news.what {
                    now.items[i].path = Shot.path(name, in: (now.items[i].path as NSString).deletingLastPathComponent)
                    now.items[i].name = name
                }
            }
        }
        if news.what == .gone, let cover = page.value?.album.cover, ids.contains("n\(cover)") {
            // The NAS would keep a picture on the album's front that's in the Trash now
            change { $0.album.cover = nil }
            Task { try? await session.client?.setCover(of: album.id, to: nil) }
        }
        switch news.what {
        case .cover(let item): change { $0.album.cover = item }
        case .partly, .unsure: Task { await load() }
        // Another date puts them elsewhere in it, and a smart album may look for the day or the place
        case .edited(let field): if field != .rating || now.smart { Task { await load() } }
        default:
            if news.what == .marked(true) { shown.subtract(ids) }
            // A smart album may not find them any more, or find others. And of a long album there can be more
            // when all of it that was here has gone.
            if now.smart || items.isEmpty { Task { await load() } }
        }
    }

    /// The same from the viewer. When it closes, with the last picture it had, it's said here.
    private func heardInViewer(_ news: ShotDeeds.News) {
        if news.closes {
            viewing = nil
            if let done = news.marked { deeds.say(done, with: session, heard) } else { deeds.said = news.said }
        }
        heard(news)
    }

    private func change(_ change: (inout AlbumPage) -> Void) {
        guard var now = page.value else { return }
        change(&now)
        withAnimation(.easeOut(duration: 0.2)) { page = .here(now) }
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
        if let failed = await session.attempt({ try await $0.mark(shot, sensitive: on) }) { return failed }
        // Hidden means gone, from in front of whoever just marked it too
        if mode.leavesOut(on) { viewing = nil }
        heard(ShotDeeds.News(what: .marked(on), ids: [shot.id]))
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
                VideoScreen(what: .file(file.item), canShrink: false)
            } else {
                NavigationStack {
                    LoadedView(state: way, retry: open, onItsOwn: true) { way in
                        if case .asItIs(let player) = way {
                            SystemPlayer(player: player)
                                .background(.black)
                                .onAppear { start(player) }
                        } else {
                            EmptyNote(icon: "play.slash", title: "Couldn't play this", text: "This \(ThisDevice.name) can't play this file.")
                                .padding(.horizontal, 16)
                                .frame(maxHeight: .infinity)
                        }
                    }
                    .navigationTitle(file.item.displayName)
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) { BarButton("Done") { dismiss() } }
                    }
                }
                .barsAcross()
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
        #if os(iOS)
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        #endif
        player.play()
    }

#if os(iOS)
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
            #if os(iOS)
            Task.detached { try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation) }
            #endif
        }
    }
#endif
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
        var client: NasbyClient
        static func == (a: Came, b: Came) -> Bool { a.id == b.id }
    }

    /// The one that's being fetched.
    private(set) var file: AlbumFile?
    /// How far it has come, once that can be said.
    private(set) var progress: Double?
    private(set) var came: Came?
    @ObservationIgnored private var task: Task<Void, Never>?

    func start(_ file: AlbumFile, from client: NasbyClient) {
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
