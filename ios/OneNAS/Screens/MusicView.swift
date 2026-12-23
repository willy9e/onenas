import SwiftUI

/// Albums on the NAS, and playlists made in OneNAS.
struct MusicView: View {
    @Environment(Session.self) private var session
    @State private var music: Loaded<Music> = .waiting

    struct Music {
        var albums: Albums
        var playlists: [Playlist]
    }

    private let columns = [GridItem(.adaptive(minimum: 150), spacing: 16, alignment: .top)]

    var body: some View {
        LoadedView(state: music, retry: load) { music in
            ScrollView {
                if music.albums.albums.isEmpty {
                    ContentUnavailableView("No music yet", systemImage: "music.note",
                                           description: Text("Songs you put on your NAS show up here."))
                        .padding(.top, 80)
                }
                LazyVGrid(columns: columns, spacing: 20) {
                    ForEach(music.albums.albums, id: \.self) { album in
                        NavigationLink(value: album) { AlbumCard(album: album) }
                            .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal)
                if !music.albums.albums.isEmpty {
                    Text("\(music.albums.tracks.formatted()) songs · \(music.albums.artists.formatted()) artists")
                        .font(.footnote).foregroundStyle(.secondary).padding(.vertical, 20)
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Music")
        .navigationDestination(for: Album.self) { AlbumView(album: $0) }
        .task { await load() }
    }

    private func load() async {
        await session.load($music) { c in
            async let albums = c.albums()
            async let lists = try? c.playlists()
            return try await Music(albums: albums, playlists: lists ?? [])
        }
    }
}

struct AlbumCard: View {
    @Environment(Session.self) private var session
    var album: Album

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Color(.tertiarySystemFill)
                .aspectRatio(1, contentMode: .fit)
                .overlay {
                    RemoteImage(url: album.cover.flatMap { session.client?.thumbURL($0, large: true) }) {
                        Image(systemName: "music.note").font(.largeTitle).foregroundStyle(.secondary)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                .accessibilityHidden(true)
            Text(album.album.isEmpty ? "Unknown album" : album.album).font(.subheadline.weight(.medium)).lineLimit(1)
            Text(album.artist.isEmpty ? "Unknown artist" : album.artist).font(.footnote).foregroundStyle(.secondary).lineLimit(1)
        }
        .accessibilityElement(children: .combine)
    }
}

struct AlbumView: View {
    @Environment(Session.self) private var session
    var album: Album
    @State private var tracks: Loaded<[Item]> = .waiting

    var body: some View {
        LoadedView(state: tracks, retry: load) { tracks in
            List {
                Section {
                    VStack(spacing: 10) {
                        RemoteImage(url: album.cover.flatMap { session.client?.thumbURL($0, large: true) }, fill: false) {
                            Cover(image: nil, size: 200)
                        }
                        .frame(width: 220, height: 220)
                        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .accessibilityHidden(true)
                        Text(album.album.isEmpty ? "Unknown album" : album.album).font(.title3.weight(.semibold)).multilineTextAlignment(.center)
                        Text([album.artist, album.year].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                            .font(.subheadline).foregroundStyle(.secondary)
                        Button {
                            play(tracks, 0)
                        } label: {
                            Label("Play", systemImage: "play.fill").frame(maxWidth: 200)
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(tracks.isEmpty)
                        .accessibilityIdentifier("playalbum")
                    }
                    .frame(maxWidth: .infinity)
                    .listRowBackground(Color.clear)
                }
                Section {
                    ForEach(Array(tracks.enumerated()), id: \.element.id) { i, track in
                        Button { play(tracks, i) } label: { TrackRow(track: track, number: i + 1) }
                            .buttonStyle(.plain)
                    }
                }
            }
        }
        .navigationTitle(album.album)
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func play(_ tracks: [Item], _ i: Int) {
        if let c = session.client { MusicPlayer.shared.play(tracks, at: i, from: c) }
    }

    private func load() async {
        await session.load($tracks) { try await $0.tracks(artist: album.artist, album: album.album) }
    }
}

struct TrackRow: View {
    var track: Item
    var number: Int

    var body: some View {
        let playing = MusicPlayer.shared.current?.id == track.id
        HStack(spacing: 12) {
            Group {
                if playing {
                    Image(systemName: MusicPlayer.shared.isPlaying ? "speaker.wave.2.fill" : "speaker.fill").foregroundStyle(Color.accentColor)
                } else {
                    Text(track.track?.split(separator: "/").first.map(String.init) ?? "\(number)").foregroundStyle(.secondary)
                }
            }
            .font(.subheadline.monospacedDigit())
            .frame(width: 28)
            Text(track.displayName).lineLimit(1).foregroundStyle(playing ? Color.accentColor : Color.primary)
            Spacer(minLength: 0)
            if let l = track.length { Text(l).font(.subheadline.monospacedDigit()).foregroundStyle(.secondary) }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(playing ? .isSelected : [])
    }
}
