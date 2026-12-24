import SwiftUI

/// Music on the NAS, as the web app's Music page has it: albums, what was added lately, artists,
/// every song, and the playlists made in OneNAS.
struct MusicView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @AccountOption("music.tab") private var opensOn: MusicTab
    /// Whether audio without an artist or an album counts as music. The NAS goes by it in the lists.
    @AccountOption("music.recordings") private var recordings: Bool
    /// The list that's shown, once another was tapped.
    @State private var tapped: MusicTab?
    @State private var text = ""
    /// The words the lists were last asked for with.
    @State private var asked = ""
    @State private var albums: Loaded<Albums> = .waiting
    @State private var recent: Loaded<[Album]> = .waiting
    @State private var artists: Loaded<[Artist]> = .waiting
    @State private var songs: Loaded<[Item]> = .waiting
    @State private var playlists: Loaded<[Playlist]> = .waiting
    /// Podcasts and other long recordings that were left part-way.
    @State private var left: [PartWay] = []
    @State private var artist: Artist?
    @State private var playlist: Playlist?
    @State private var naming = false
    @State private var newName = ""
    @State private var filing = false
    /// What "Find where music belongs" came back with.
    @State private var filed: String?
    @State private var problem: String?

    private var query: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var tab: MusicTab {
        get { tapped ?? opensOn }
        nonmutating set { tapped = newValue }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                WordTabs(tabs: MusicTab.allCases, tab: Binding(get: { tab }, set: { tab = $0 })) { $0.title }
                // Over the albums and the newest of them, as on the web, but not over what a search found
                if !left.isEmpty, tab == .recent || (tab == .albums && query.isEmpty) { ListeningShelf(left: left) }
                switch tab {
                case .albums: LoadedPart(state: albums, retry: { await load(.albums) }) { albumsPane($0) }
                case .recent: LoadedPart(state: recent, retry: { await load(.recent) }) { recentPane($0) }
                case .artists: LoadedPart(state: artists, retry: { await load(.artists) }) { artistsPane($0) }
                case .songs: LoadedPart(state: songs, retry: { await load(.songs) }) { songsPane($0) }
                case .playlists: LoadedPart(state: playlists, retry: { await load(.playlists) }) { playlistsPane($0) }
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 4)
            .padding(.bottom, 28)
            .frame(maxWidth: 1180)
            .frame(maxWidth: .infinity)
        }
        .refreshable { await refresh() }
        .catchesUp(refresh)
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Music")
        // In view from the start, as the web's box is: left to itself the field hides until the page is pulled down
        .searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search music")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                if filing { ProgressView() } else { more }
            }
        }
        .opens($artist) { one in Pushed { ArtistView(artist: one.artist) } }
        .opens($playlist) { one in Pushed { PlaylistView(playlist: one) } }
        .alert("New playlist", isPresented: $naming) {
            TextField("Name", text: $newName)
            Button("Cancel", role: .cancel) {}
            Button("Create") { makePlaylist() }.disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        } message: {
            Text("Name the playlist")
        }
        .alert("Find where music belongs", isPresented: Binding(get: { filed != nil }, set: { if !$0 { filed = nil } })) {
            Button("OK") {}
        } message: {
            Text(filed ?? "")
        }
        .problem($problem)
        .onChange(of: query) {
            // Search looks through albums, artists and songs: typing anywhere else shows the albums it finds
            if !query.isEmpty, !tab.searches { tab = .albums }
        }
        .onChange(of: recordings) { (albums, artists, songs) = (.waiting, .waiting, .waiting) }
        .task(id: "\(tab.rawValue) \(recordings) \(query)") {
            if query != asked {
                // A moment for the typing to stop, so each letter isn't its own question to the NAS
                try? await Task.sleep(for: .milliseconds(300))
                if Task.isCancelled { return }
                asked = query
                // The other lists were asked for with the old words: they're asked again when next shown
                if tab != .albums { albums = .waiting }
                if tab != .artists { artists = .waiting }
                if tab != .songs { songs = .waiting }
            }
            await load(tab)
        }
        // Again each time the NAS has been told how far one has got
        .task(id: MusicPlayer.shared.heard) { await lookForLeft() }
    }

    private func refresh() async {
        await load(tab)
        await lookForLeft()
    }

    private var more: some View {
        Menu {
            Toggle("Recordings and voice memos", isOn: $recordings)
            // Filing is the owner's: the NAS refuses anyone else
            if session.config?.me.owner != false {
                Button { file() } label: {
                    Label("Find where music belongs", systemImage: "wand.and.stars")
                    Text("Suggests where audio files outside your music folder belong")
                }
            }
            Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("music")) }
        } label: {
            Label("More", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("musicMore")
    }

    // ---------------------------------------------------------------- the lists

    /// The web's small grey line beside the page's name: how much there is.
    private func note(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted)
    }

    @ViewBuilder
    private func albumsPane(_ found: Albums) -> some View {
        if found.albums.isEmpty {
            EmptyNote(musicSearching: !query.isEmpty)
        } else {
            note("\(Upkeep.count(found.tracks, "song", "songs")) · \(Upkeep.count(found.artists, "artist", "artists"))")
            MusicGrid(albums: found.albums)
        }
    }

    @ViewBuilder
    private func recentPane(_ found: [Album]) -> some View {
        if found.isEmpty {
            EmptyNote(musicSearching: false)
        } else {
            SectionHeading("Newest albums")
            MusicGrid(albums: found)
        }
    }

    @ViewBuilder
    private func artistsPane(_ found: [Artist]) -> some View {
        if found.isEmpty {
            EmptyNote(musicSearching: !query.isEmpty)
        } else {
            note(Upkeep.count(found.count, "artist", "artists"))
            let tight = Prefs.shared.compact
            LazyVStack(spacing: 0) {
                ForEach(found) { one in
                    Button { artist = one } label: {
                        HStack(spacing: 12) {
                            MusicCover(id: one.cover, corner: 8).frame(width: tight ? 38 : 44, height: tight ? 38 : 44)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(one.artist).foregroundStyle(Theme.ink).lineLimit(1)
                                Text("\(Upkeep.count(one.albums, "album", "albums")) · \(Upkeep.count(one.n, "song", "songs"))")
                                    .font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
                            }
                        }
                        .cardRow(chevron: true, tight: tight)
                    }
                    .buttonStyle(.plain)
                    if one.id != found.last?.id { CardDivider(inset: tight ? 64 : 70) }
                }
            }
            .card(padding: 0)
        }
    }

    @ViewBuilder
    private func songsPane(_ found: [Item]) -> some View {
        if found.isEmpty {
            EmptyNote(musicSearching: !query.isEmpty)
        } else {
            note(Upkeep.count(found.count, "song", "songs") + (found.count == 1000 ? " (first 1,000)" : ""))
            PlayButtons(tracks: found, play: "playsongs", shuffle: "shufflesongs")
            TrackList(tracks: found, numbers: .tag, showsAlbum: true)
        }
    }

    @ViewBuilder
    private func playlistsPane(_ found: [Playlist]) -> some View {
        // Making a playlist is for the owner and editors, as the NAS has it
        if session.canEdit {
            Button { newName = ""; naming = true } label: { Label("New playlist", systemImage: "plus") }
                .buttonStyle(.primary)
                .accessibilityIdentifier("newplaylist")
        }
        if found.isEmpty {
            EmptyNote(icon: "music.note.list", title: "No playlists yet",
                       text: session.canEdit ? "Make one here, or choose “Add to a playlist” beside any song." : "Playlists made in OneNAS show up here.")
        } else {
            MusicTiles {
                ForEach(found) { one in
                    Button { playlist = one } label: {
                        MusicTile(cover: one.cover, icon: "music.note.list", title: one.name, detail: Upkeep.count(one.n, "song", "songs"))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    // ---------------------------------------------------------------- asking the NAS

    private func load(_ tab: MusicTab) async {
        let q = String(query.prefix(100))          // the most the NAS takes
        switch tab {
        case .albums: await session.load($albums) { try await $0.albums(matching: q) }
        case .recent: await session.load($recent) { try await $0.recentAlbums(limit: 48) }
        case .artists: await session.load($artists) { try await $0.artists(matching: q) }
        case .songs: await session.load($songs) { try await $0.songs(matching: q) }
        case .playlists: await session.load($playlists) { try await $0.playlists() }
        }
    }

    /// Nothing is said when it doesn't come: the lists under it say what's wrong with the NAS.
    private func lookForLeft() async {
        if let client = session.client, let now = try? await client.leftPartWay() { left = now }
    }

    private func makePlaylist() {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        Task {
            var id: Int?
            problem = await session.attempt { id = try await $0.newPlaylist(name) }
            await load(.playlists)
            // As on the web: straight into the new playlist, to see it's there and empty
            if let id { playlist = Playlist(id: id, name: name, n: 0, cover: nil) }
        }
    }

    private func file() {
        Task {
            filing = true
            defer { filing = false }
            var made: Int?
            problem = await session.attempt { made = try await $0.findWhereMusicBelongs() }
            guard let made else { return }
            filed = made == 0 ? "Your audio files are already where they belong."
                : "\(Upkeep.count(made, "suggestion", "suggestions")) waiting in Review. Nothing moves until you approve."
        }
    }
}

/// An album as a tile: its cover, its name, and whose it is.
struct AlbumCard: View {
    var album: Album
    /// Off on an artist's own page: the line under the name says how many songs instead.
    var showsArtist = true

    var body: some View {
        MusicTile(cover: album.cover, title: album.album.isEmpty ? "Unknown album" : album.album, detail: detail)
    }

    /// "artist · year", as the web app's tiles have it.
    private var detail: String {
        let first = showsArtist ? (album.artist.isEmpty ? "Unknown artist" : album.artist) : (album.year ?? "")
        let second = showsArtist ? (album.year ?? "") : Upkeep.count(album.n, "song", "songs")
        return [first, second].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// One album: its cover and what it is, Play and Shuffle, and its songs in order.
struct AlbumView: View {
    @Environment(Session.self) private var session
    var album: Album
    @State private var tracks: Loaded<[Item]> = .waiting

    /// The most songs the NAS gives at once. Not asked for that many, it stops at 500, and an album
    /// that is all of someone's untagged recordings can have more.
    private static let most = 2000

    private var name: String { album.album.isEmpty ? "Unknown album" : album.album }

    /// "2019 · 12 songs". The list of albums knows both; the songs themselves correct them once they're here.
    private var about: String {
        let songs = tracks.value
        let year = album.year ?? songs?.first { $0.year != nil }?.year?.description ?? ""
        return [year, MusicWords.songs(songs?.count, of: album.n, most: Self.most)].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        let songs = tracks.value ?? []
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                // The heading is drawn from what the list knew, so it's there before the songs are
                MusicHeading(kind: "Album", name: name, cover: album.cover ?? songs.first?.id, tracks: songs) {
                    PageLink { ArtistView(artist: album.artist) } label: {
                        Text(album.artist.isEmpty ? "Unknown artist" : album.artist)
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(Theme.shared.accent)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                            // Easier to hit than it looks: the lines above and below it take the tap too
                            .padding(.vertical, 12)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .padding(.vertical, -12)
                    .zIndex(1)          // over those lines, which would keep the tap to themselves
                    .disabled(album.artist.isEmpty)
                    .accessibilityHint("Shows this artist's albums")
                    Text(about).font(.footnote).foregroundStyle(Theme.muted)
                }
                LoadedPart(state: tracks, retry: load) { tracks in
                    if tracks.isEmpty {
                        EmptyNote(icon: "music.note", title: "No songs here now", text: "This album's files may have been moved or renamed.")
                    } else {
                        TrackList(tracks: tracks)
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 28)
            // A list of songs reads best at a column's width, not across a folding iPhone's whole inner screen
            .frame(maxWidth: 760)
            .frame(maxWidth: .infinity)
        }
        .titleOnceScrolled(name)
        .refreshable { await load() }
        .catchesUp(load)
        .background(Theme.bg.ignoresSafeArea())
        .task { await load() }
    }

    private func load() async {
        await session.load($tracks) {
            try await $0.fetch("/api/music/tracks", ["artist": album.artist, "album": album.album, "limit": String(Self.most)])
        }
    }
}

/// One song in a list: its number, its name, how long it runs. The one that's playing is marked in the accent.
struct TrackRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var track: Item
    /// What stands in front: its number on the album, or its place in the list.
    var number: String
    /// Say whose it is and which album it's from: for lists that mix albums.
    var showsAlbum = false
    /// How wide the number's column is, the same on every row of the list.
    var lead: CGFloat = 28

    var body: some View {
        let music = MusicPlayer.shared
        let playing = music.current?.id == track.id
        // Big type leaves the name a few letters between the number and the length: there it runs on
        // to more lines, and the length goes under it
        let large = typeSize.isAccessibilitySize
        let length = track.length?.nilIfEmpty.map { Text($0).font(.footnote.monospacedDigit()).foregroundStyle(Theme.muted) }
        HStack(spacing: 12) {
            Group {
                if playing {
                    Image(systemName: music.isPlaying ? "speaker.wave.2.fill" : "speaker.fill").foregroundStyle(Theme.shared.accent)
                } else {
                    Text(number).foregroundStyle(Theme.muted).lineLimit(1).minimumScaleFactor(0.7)
                }
            }
            .font(.subheadline.monospacedDigit())
            .frame(width: lead)
            VStack(alignment: .leading, spacing: 2) {
                Text(track.songName).foregroundStyle(playing ? Theme.shared.accent : Theme.ink).lineLimit(large ? 3 : 1)
                if let under = MusicWords.under(track, showsAlbum: showsAlbum) {
                    Text(under).font(.footnote).foregroundStyle(Theme.muted).lineLimit(large ? 2 : 1)
                }
                if large { length }
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: 8)
            if !large { length }
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(playing ? .isSelected : [])
    }
}

/// One artist's albums.
struct ArtistView: View {
    @Environment(Session.self) private var session
    var artist: String
    @State private var albums: Loaded<Albums> = .waiting

    var body: some View {
        LoadedView(state: albums, retry: load) { found in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if found.albums.isEmpty {
                        EmptyNote(icon: "music.note", title: "No albums here now", text: "This artist's files may have been moved or renamed.")
                    } else {
                        Text("\(Upkeep.count(found.albums.count, "album", "albums")) · \(Upkeep.count(found.albums.reduce(0) { $0 + $1.n }, "song", "songs"))")
                            .font(.footnote).foregroundStyle(Theme.muted)
                        MusicGrid(albums: found.albums, showsArtist: false)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .refreshable { await load() }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle(artist)
        .navigationBarTitleDisplayMode(.large)
        .task { await load() }
    }

    private func load() async {
        await session.load($albums) { try await $0.albums(artist: artist) }
    }
}

/// One playlist: its songs in its own order, to play, and for the owner and editors to put in
/// another order, rename or delete, as on the web.
struct PlaylistView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// What the list of playlists knew: its name and its cover are there before its songs are.
    var playlist: Playlist
    @State private var detail: Loaded<PlaylistDetail> = .waiting
    /// The songs as the NAS has them, to go back to when a change doesn't get there.
    @State private var kept: [Item] = []
    /// The last change to their order, which the next one waits for, and how many there have been.
    @State private var arranging: Task<Void, Never>?
    @State private var changes = 0
    @State private var renaming = false
    @State private var newName = ""
    @State private var deleting = false
    @State private var problem: String?

    private var name: String { detail.value?.name ?? playlist.name }

    var body: some View {
        let loaded = detail.value
        let songs = loaded?.tracks ?? []
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                MusicHeading(kind: "Playlist", name: name, cover: loaded == nil ? playlist.cover : songs.first?.id,
                             icon: "music.note.list", tracks: songs, play: "playplaylist", shuffle: "shuffleplaylist") {
                    Text(Upkeep.count(loaded == nil ? playlist.n : songs.count, "song", "songs"))
                        .font(.subheadline).foregroundStyle(Theme.muted)
                }
                LoadedPart(state: detail, retry: load) { found in
                    if found.tracks.isEmpty {
                        EmptyNote(icon: "music.note.list", title: "This playlist is empty",
                                   text: session.canEdit ? "Add songs with “Add to a playlist” beside any song." : nil)
                    } else {
                        TrackList(tracks: found.tracks, numbers: .place, showsAlbum: true, arrange: session.canEdit ? { arrange($0) } : nil)
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 28)
            .frame(maxWidth: 760)
            .frame(maxWidth: .infinity)
        }
        .titleOnceScrolled(name)
        .refreshable { await load() }
        .catchesUp(load)
        .background(Theme.bg.ignoresSafeArea())
        .toolbar {
            // Renaming and deleting are for the owner and editors, as the NAS has it
            if session.canEdit {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button("Rename", systemImage: "pencil") { newName = name; renaming = true }
                        Button("Delete playlist", systemImage: "trash", role: .destructive) { deleting = true }.tint(.red)
                    } label: {
                        Label("More", systemImage: "ellipsis.circle")
                    }
                    .accessibilityIdentifier("playlistMore")
                    .confirmationDialog("Delete the playlist “\(name)”?", isPresented: $deleting, titleVisibility: .visible) {
                        Button("Delete playlist", role: .destructive) { delete() }
                    } message: {
                        Text("The songs stay where they are.")
                    }
                }
            }
        }
        .alert("Rename the playlist", isPresented: $renaming) {
            TextField("Name", text: $newName)
            Button("Cancel", role: .cancel) {}
            Button("Rename") { rename() }.disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .problem($problem)
        .task { await load() }
    }

    private func load() async {
        let asked = changes
        await session.load($detail) {
            let now = try await $0.playlist(playlist.id)
            // The songs were moved while this was on its way: what's shown is newer
            if asked != changes { throw CancellationError() }
            kept = now.tracks
            return now
        }
    }

    /// Shown at once; then the NAS is told, and asked what it has. A change that didn't get there is
    /// taken back, so the page isn't left showing an order the NAS doesn't have.
    private func arrange(_ songs: [Item]) {
        show(songs)
        let mine = changes + 1, before = arranging
        changes = mine
        arranging = Task {
            await before?.value
            let words = await session.attempt { try await $0.arrangePlaylist(playlist.id, songs: songs.map(\.id)) }
            if words == nil { kept = songs }
            // A newer change has this one in it: what the page says and shows is up to that one
            guard mine == changes else { return }
            problem = words
            if words != nil { show(kept) }
            await load()
        }
    }

    private func show(_ songs: [Item]) {
        guard var now = detail.value else { return }
        now.tracks = songs
        detail = .here(now)
    }

    private func rename() {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name != self.name else { return }
        Task {
            problem = await session.attempt { try await $0.renamePlaylist(playlist.id, to: name) }
            await load()
        }
    }

    private func delete() {
        Task {
            var gone = false
            problem = await session.attempt {
                try await $0.deletePlaylist(playlist.id)
                gone = true
            }
            if gone { dismiss() }
        }
    }
}
