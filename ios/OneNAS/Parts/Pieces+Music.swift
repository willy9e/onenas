import SwiftUI

// What the Music pages are built from, drawn the way the web app draws its own
// (app/web/src/music.ts, and the .mu… rules in app.css).

/// Music's lists, in the web app's order. Each goes by the name the web app keeps its own
/// "open on" choice under.
enum MusicTab: String, CaseIterable, Identifiable, Sendable {
    case albums, recent, artists, songs = "tracks", playlists

    var id: String { rawValue }

    var title: String {
        switch self {
        case .albums: "Albums"
        case .recent: "Recently added"
        case .artists: "Artists"
        case .songs: "Songs"
        case .playlists: "Playlists"
        }
    }

    /// Whether what's typed into search narrows this list. The newest albums and the playlists are
    /// always shown whole, as on the web.
    var searches: Bool { self == .albums || self == .artists || self == .songs }
}

/// How Music writes its counts and names, the same as the web app.
enum MusicWords {
    /// "1 song", "1,204 songs".
    static func count(_ n: Int, _ one: String) -> String {
        n == 1 ? "1 \(one)" : "\(n.formatted()) \(one)s"
    }

    /// How many songs an album has. The list of albums says it first, and the songs know better once
    /// they're here, unless the NAS stopped at the most it gives: "3,210 songs (first 2,000)".
    static func songs(_ here: Int?, of all: Int, most: Int) -> String {
        guard let here else { return count(all, "song") }
        return here >= most && all > here ? "\(count(all, "song")) (first \(here.formatted()))" : count(here, "song")
    }

    /// A song's number on its album, from a tag that may read "3/12". Nil when its tags don't say.
    static func number(_ tag: String?) -> String? {
        guard let first = tag?.split(separator: "/").first.map(String.init), !first.isEmpty else { return nil }
        return first
    }

    /// The line under a song's name: whose it is when that isn't the album's artist, and the album
    /// too in a list that mixes albums. Nil when there's nothing to add.
    static func under(_ track: Item, showsAlbum: Bool) -> String? {
        let own = track.trackArtist ?? ""
        guard showsAlbum || (!own.isEmpty && own != track.artist) else { return nil }
        let parts = [own.isEmpty ? track.artist : own, showsAlbum ? track.album : nil].compactMap { $0 }.filter { !$0.isEmpty }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }
}

extension Item {
    /// A song's name as the web app writes it: its title, or its file's name without the ending.
    var songName: String {
        if let title, !title.isEmpty { return title }
        return (name as NSString).deletingPathExtension
    }
}

// MARK: - The tabs

/// The web app's underlined tabs: quiet words in a row, the chosen one in ink with the accent under
/// it. Five don't fit across an iPhone held upright, so the row scrolls sideways there, as the web's
/// does on a phone, and fades out at that edge while there's more of it.
struct MusicTabs: View {
    @Binding var tab: MusicTab
    /// How far the page's padding is: the row runs through it to the screen's edges, as a strip of
    /// tiles does, and starts level with the rest.
    var bleed: CGFloat = 16
    /// Some of the last tab's name is past the screen's edge.
    @State private var goesOn = false
    /// The room at each side of a tab's name.
    private static let room: CGFloat = 9

    var body: some View {
        ScrollViewReader { reader in
            ScrollView(.horizontal, showsIndicators: false) {
                // Close together, so that at the usual text size the last one begins before the screen's edge
                HStack(spacing: 0) {
                    ForEach(MusicTab.allCases) { one in
                        Button { tab = one } label: { label(one) }
                            .buttonStyle(.plain)
                            .id(one)
                            .accessibilityAddTraits(one == tab ? .isSelected : [])
                    }
                }
                .padding(.horizontal, bleed)
                .accessibilityElement(children: .contain)
                .accessibilityAddTraits(.isTabBar)
            }
            .onScrollGeometryChange(for: Bool.self) { $0.visibleRect.maxX < $0.contentSize.width - bleed - Self.room } action: { _, more in goesOn = more }
            // Wider than the space between two tabs, so there's always a letter for it to fade
            .mask {
                HStack(spacing: 0) {
                    Color.black
                    LinearGradient(colors: [.black, goesOn ? .clear : .black], startPoint: .leading, endPoint: .trailing).frame(width: 36)
                }
            }
            // The chosen tab may be off the edge: when Music opens on Playlists, for one
            .onChange(of: tab, initial: true) {
                withAnimation(.easeOut(duration: 0.2)) { reader.scrollTo(tab, anchor: .center) }
            }
        }
        // The web's hairline under the row, as wide as the cards below it
        .background(alignment: .bottom) { CardDivider().padding(.horizontal, bleed) }
        .padding(.horizontal, -bleed)
    }

    private func label(_ one: MusicTab) -> some View {
        let on = one == tab
        return ZStack {
            // The bold word holds the width, so choosing a tab doesn't nudge the others along
            Text(one.title).fontWeight(.semibold).hidden()
            Text(one.title).fontWeight(on ? .semibold : .regular).foregroundStyle(on ? Theme.ink : Theme.muted)
        }
        .font(.subheadline)
        .lineLimit(1)
        .padding(.horizontal, Self.room)
        .frame(minHeight: 44)
        .overlay(alignment: .bottom) {
            Rectangle().fill(on ? Theme.shared.accent : Color.clear).frame(height: 2)
        }
        .contentShape(Rectangle())
    }
}

// MARK: - Covers and tiles

/// The square picture music goes by, the web app's .mucover: a song's cover from the NAS, or a note
/// on a quiet tile until it arrives (and when the song has none). It takes the width it's given.
struct MusicCover: View {
    @Environment(Session.self) private var session
    /// The song whose picture it is.
    var id: Int?
    /// The NAS's large picture, for the one cover at the top of a page. Tiles and rows take the
    /// small one, as the web app does: the large is sixteen times the memory.
    var large = false
    var corner: CGFloat = 10
    /// What stands in for a picture.
    var icon = "music.note"

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: corner, style: .continuous)
        Theme.field
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if large {
                    // The small picture is usually here already from the list: it holds the place
                    RemoteImage(url: url(large: true)) { small }
                } else {
                    small
                }
            }
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
            .contentShape(Rectangle())          // a filled picture is wider than its frame; a tap outside isn't this cover's
            .accessibilityHidden(true)
    }

    private var small: some View {
        RemoteImage(url: url(large: false)) {
            Image(systemName: icon).resizable().scaledToFit().scaleEffect(0.3).foregroundStyle(Theme.muted)
        }
    }

    private func url(large: Bool) -> URL? {
        id.flatMap { session.client?.thumbURL($0, large: large) }
    }
}

/// A cover with a name and a line under it, the web app's .mucard: an album, or a playlist.
struct MusicTile: View {
    /// The song whose picture is the cover.
    var cover: Int?
    var icon = "music.note"
    var title: String
    var detail: String

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            MusicCover(id: cover, icon: icon).padding(.bottom, 6)
            Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1)
            Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// Albums as tiles, as many across as fit: two on an iPhone held upright, more with more room.
struct MusicGrid: View {
    var albums: [Album]
    /// Off on an artist's own page, where every album is theirs.
    var showsArtist = true

    /// The same columns for playlists' tiles.
    static let columns = [GridItem(.adaptive(minimum: 150), spacing: 14, alignment: .top)]

    var body: some View {
        LazyVGrid(columns: Self.columns, spacing: 18) {
            ForEach(albums, id: \.self) { album in
                NavigationLink(value: album) { AlbumCard(album: album, showsArtist: showsArtist) }
                    .buttonStyle(.plain)
            }
        }
    }
}

// MARK: - The top of an album's or a playlist's page

/// Where an album's or a playlist's cover, words and buttons go at the top of its page. As on the
/// web: the cover at the left, the words beside it along its foot. The buttons go under the words
/// where that column is wide enough for them (an iPhone on its side, a folding iPhone opened), and
/// under the cover, the full width, where it isn't. The same three views are placed either way, so
/// turning the iPhone moves them and nothing is made again.
struct MusicHeadingLayout: Layout {
    /// The cover's side at its largest.
    var most: CGFloat = 200
    var gap: CGFloat = 16
    /// The narrowest column the buttons share with the words.
    var roomy: CGFloat = 320
    /// The type is at one of the accessibility sizes: in a narrow column beside the cover a name
    /// would get a word to a line, or less, so there the words go under it.
    var large = false

    /// The cover's side, and the width left beside it, on a page this wide: a little over a third
    /// goes to the cover, as the web gives it on a phone.
    nonisolated static func split(_ width: CGFloat, most: CGFloat, gap: CGFloat) -> (cover: CGFloat, column: CGFloat) {
        let cover = min(most, max(112, (width * 0.37).rounded()))
        return (cover, max(0, width - cover - gap))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? 360
        return CGSize(width: width, height: frames(subviews, in: width).map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, frame) in zip(subviews, frames(subviews, in: bounds.width)) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: frame.width, height: frame.height))
        }
    }

    /// The cover, the words and the buttons, in that order.
    private func frames(_ subviews: Subviews, in width: CGFloat) -> [CGRect] {
        guard subviews.count == 3 else { return subviews.map { _ in .zero } }
        let (side, column) = Self.split(width, most: most, gap: gap)
        let cover = CGRect(x: 0, y: 0, width: side, height: side)
        let beside = column >= roomy
        let under = large && !beside
        let words = subviews[1].sizeThatFits(ProposedViewSize(width: under ? width : column, height: nil))
        let buttons = subviews[2].sizeThatFits(ProposedViewSize(width: beside ? column : width, height: nil))
        if under {
            return [cover,
                    CGRect(x: 0, y: side + 14, width: width, height: words.height),
                    CGRect(x: 0, y: side + words.height + 28, width: buttons.width, height: buttons.height)]
        }
        if beside {
            // Words that run taller than the cover start level with its top; shorter, they sit along its foot
            let top = max(0, side - words.height - 14 - buttons.height)
            return [cover,
                    CGRect(x: side + gap, y: top, width: column, height: words.height),
                    CGRect(x: side + gap, y: top + words.height + 14, width: buttons.width, height: buttons.height)]
        }
        return [cover,
                CGRect(x: side + gap, y: max(0, side - words.height), width: column, height: words.height),
                CGRect(x: 0, y: max(side, words.height) + 14, width: buttons.width, height: buttons.height)]
    }
}

/// The top of an album's or a playlist's page: its cover, what it is, and Play and Shuffle.
struct MusicHeading<About: View>: View {
    @Environment(\.verticalSizeClass) private var height
    @Environment(\.dynamicTypeSize) private var typeSize
    /// "Album" or "Playlist".
    var kind: String
    var name: String
    /// The song whose picture is the cover.
    var cover: Int?
    var icon = "music.note"
    /// What Play and Shuffle start. Empty while they're on their way: the buttons wait, dimmed.
    var tracks: [Item]
    /// What the two buttons go by, for the tests.
    var play = "playalbum"
    var shuffle = "shufflealbum"
    /// The lines under the name.
    @ViewBuilder var about: About

    var body: some View {
        // An iPhone on its side is short: a smaller cover leaves the first songs in sight
        MusicHeadingLayout(most: height == .compact ? 148 : 200, large: typeSize.isAccessibilitySize) {
            MusicCover(id: cover, large: true, corner: 12, icon: icon)
            VStack(alignment: .leading, spacing: 4) {
                Text(kind).font(.caption.weight(.medium)).foregroundStyle(Theme.muted)
                Text(name)
                    .font(.title2.weight(.bold))
                    .foregroundStyle(Theme.ink)
                    .lineLimit(typeSize.isAccessibilitySize ? nil : 3)
                    .minimumScaleFactor(0.8)
                    .accessibilityAddTraits(.isHeader)
                about
            }
            PlayButtons(tracks: tracks, play: play, shuffle: shuffle)
        }
    }
}

/// "Play" and "Shuffle" over a list of songs, as the web app has them: side by side, the same size.
/// At the accessibility text sizes half the width would break the words, so one goes under the other.
struct PlayButtons: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    var tracks: [Item]
    /// What the two buttons go by, for the tests.
    var play = "playalbum"
    var shuffle = "shufflealbum"

    var body: some View {
        let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10)) : AnyLayout(HStackLayout(spacing: 10))
        layout {
            Button { start(tracks) } label: {
                Label("Play", systemImage: "play.fill").frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .buttonStyle(.primary)
            .accessibilityIdentifier(play)
            Button { start(tracks.shuffled()) } label: {
                Label("Shuffle", systemImage: "shuffle").font(.body.weight(.semibold)).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .buttonStyle(.bordered)
            .buttonBorderShape(.roundedRectangle(radius: 10))
            .accessibilityIdentifier(shuffle)
        }
        // As tall as the taller of the two, whichever that is at this text size
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: 420)
        .disabled(tracks.isEmpty)
    }

    private func start(_ songs: [Item]) {
        if let client = session.client { MusicPlayer.shared.play(songs, at: 0, from: client) }
    }
}

extension View {
    /// On the scroll view of a page with its own heading: the name shows in the bar only once the
    /// heading has gone under it, so it isn't written twice at the top. The back button and
    /// VoiceOver have the name all along.
    func titleOnceScrolled(_ title: String) -> some View { modifier(TitleOnceScrolled(title: title)) }
}

/// Keeps a page's name out of the bar until its own heading has scrolled away.
private struct TitleOnceScrolled: ViewModifier {
    var title: String
    @State private var scrolled = false

    func body(content: Content) -> some View {
        content
            .onScrollGeometryChange(for: Bool.self) { $0.contentOffset.y + $0.contentInsets.top > 110 } action: { _, now in scrolled = now }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    Text(title)
                        .font(.headline)
                        .foregroundStyle(Theme.ink)
                        .lineLimit(1)
                        .opacity(scrolled ? 1 : 0)
                        .animation(.easeOut(duration: 0.15), value: scrolled)
                        .accessibilityHidden(true)
                }
            }
    }
}

// MARK: - Songs

/// Songs as rows on a card, the web app's table of them. A tap plays the list from that song on;
/// the dots at the end of a row hold what else can be done with it.
struct TrackList: View {
    @Environment(Session.self) private var session
    var tracks: [Item]
    var numbers = Numbers.album
    /// Say whose each song is and which album it's from: for lists that mix albums.
    var showsAlbum = false
    /// In a playlist, for accounts that may change it: takes the songs in a new order, or with one
    /// taken out. Nil anywhere else.
    var arrange: (([Item]) -> Void)?
    @State private var adding: Item?
    @State private var detail: Item?
    /// The numbers' column grows with the text, to a point: at the largest sizes the names need the
    /// room more, and a number of three figures still fits.
    @ScaledMetric(relativeTo: .subheadline) private var figures: CGFloat = 28
    private var lead: CGFloat { min(figures, 64) }

    /// What stands at the front of each row.
    enum Numbers {
        /// The song's number on its album, or its place in the list when its tags don't say.
        case album
        /// Its number on its album, or a dot: among every song there is, a place means nothing.
        case tag
        /// Its place in the list: a playlist's own order.
        case place
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        let playing = MusicPlayer.shared.current?.id
        let tight = Prefs.shared.compact
        LazyVStack(spacing: 0) {
            ForEach(Array(tracks.enumerated()), id: \.element.id) { i, track in
                HStack(spacing: 0) {
                    Button { play(from: i) } label: {
                        TrackRow(track: track, number: number(track, at: i), showsAlbum: showsAlbum, lead: lead)
                            .padding(.leading, 14)
                            .padding(.vertical, tight ? 7 : 10)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .contextMenu { actions(track, at: i) }
                    more(track, at: i)
                }
                // The web's marked row: the accent, faint, behind the song that's playing
                .background(track.id == playing ? Theme.shared.soft : Color.clear)
                if i < tracks.count - 1 { CardDivider(inset: 14 + lead + 12) }
            }
        }
        .background(Theme.card)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
        .sheet(item: $adding) { PlaylistChooser(song: $0) }
        .navigationDestination(item: $detail) { ItemView(item: $0).background(Theme.bg.ignoresSafeArea()) }
    }

    private func number(_ track: Item, at i: Int) -> String {
        switch numbers {
        case .album: MusicWords.number(track.track) ?? "\(i + 1)"
        case .tag: MusicWords.number(track.track) ?? "·"
        case .place: "\(i + 1)"
        }
    }

    private func play(from i: Int) {
        if let client = session.client { MusicPlayer.shared.play(tracks, at: i, from: client) }
    }

    /// The end of a row. An account that only looks has one thing it can do there, so it gets that
    /// thing itself and not a menu of one.
    @ViewBuilder
    private func more(_ track: Item, at i: Int) -> some View {
        if session.canEdit {
            Menu { actions(track, at: i) } label: { end("More", icon: "ellipsis") }
                .accessibilityLabel("More for \(track.songName)")
        } else {
            Button { detail = track } label: { end("Details", icon: "info.circle") }
                .buttonStyle(.plain)
                .accessibilityLabel("Details of \(track.songName)")
        }
    }

    private func end(_ title: String, icon: String) -> some View {
        Label(title, systemImage: icon)
            .labelStyle(.iconOnly)
            .font(.body.weight(.medium))
            .foregroundStyle(Theme.muted)
            .frame(width: 42, height: 44)
            .contentShape(Rectangle())
    }

    /// The web's small links at the end of each row: "+" and "⋯", and in a playlist "↑", "↓" and "✕".
    /// Adding to a playlist and changing one are for the owner and editors, as the NAS has it.
    @ViewBuilder
    private func actions(_ track: Item, at i: Int) -> some View {
        if session.canEdit {
            if let arrange {
                Button("Move up", systemImage: "arrow.up") { arrange(swapped(i, i - 1)) }.disabled(i == 0)
                Button("Move down", systemImage: "arrow.down") { arrange(swapped(i, i + 1)) }.disabled(i >= tracks.count - 1)
            } else {
                Button("Add to a playlist", systemImage: "text.badge.plus") { adding = track }
            }
        }
        Button("Details", systemImage: "info.circle") { detail = track }
        if session.canEdit, let arrange {
            Button("Remove from playlist", systemImage: "minus.circle", role: .destructive) {
                arrange(tracks.filter { $0.id != track.id })
            }
            .tint(.red)
        }
    }

    private func swapped(_ a: Int, _ b: Int) -> [Item] {
        guard tracks.indices.contains(a), tracks.indices.contains(b) else { return tracks }
        var now = tracks
        now.swapAt(a, b)
        return now
    }
}

/// "Add to a playlist": the playlists there are, and room to make a new one, as the web app asks.
struct PlaylistChooser: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var song: Item
    @State private var playlists: Loaded<[Playlist]> = .waiting
    @State private var name = ""
    @State private var busy = false
    /// The playlists that turned out to have the song already.
    @State private var already: Set<Int> = []
    @State private var problem: String?

    private var newName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            Group {
                switch playlists {
                case .waiting:
                    ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
                case .here(let playlists):
                    list(playlists)
                case .failed(let words):
                    // The app's own "couldn't load this", less its ways out: they lead nowhere from a sheet
                    ContentUnavailableView {
                        Label("Couldn't load this", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(words)
                    } actions: {
                        Button("Try again") { Task { await load() } }
                    }
                }
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Add to a playlist")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .problem($problem)
            .task { await load() }
        }
    }

    private func list(_ playlists: [Playlist]) -> some View {
        CardList {
            Section {
                HStack(spacing: 12) {
                    MusicCover(id: song.id, corner: 8).frame(width: 44, height: 44)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(song.songName).foregroundStyle(Theme.ink).lineLimit(1)
                        if let under = MusicWords.under(song, showsAlbum: true) {
                            Text(under).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
            }
            if !playlists.isEmpty {
                Section {
                    ForEach(playlists) { playlist in
                        let has = already.contains(playlist.id)
                        Button { add(to: playlist) } label: {
                            HStack(spacing: 8) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(playlist.name).foregroundStyle(Theme.ink)
                                    // As the web says "Already in…" rather than add a song twice
                                    Text(has ? "Already in this playlist" : MusicWords.count(playlist.n, "song"))
                                        .font(.footnote).foregroundStyle(Theme.muted)
                                }
                                Spacer(minLength: 0)
                                if has { Image(systemName: "checkmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted) }
                            }
                            .contentShape(Rectangle())
                        }
                        .disabled(has)
                    }
                }
            }
            Section(playlists.isEmpty ? "A new playlist" : "Or a new playlist") {
                HStack(spacing: 10) {
                    TextField("Name", text: $name)
                        .submitLabel(.done)
                        .onSubmit(make)
                    Button("Make", action: make)
                        .buttonStyle(.primary)
                        .disabled(newName.isEmpty)
                }
            }
        }
        .disabled(busy)
    }

    private func add(to playlist: Playlist) {
        Task {
            busy = true
            defer { busy = false }
            var added: Int?
            problem = await session.attempt { added = try await $0.addToPlaylist(playlist.id, songs: [song.id]) }
            guard let added else { return }
            if added == 0 { already.insert(playlist.id) } else { dismiss() }
        }
    }

    private func make() {
        let name = newName
        guard !name.isEmpty, !busy else { return }
        Task {
            busy = true
            defer { busy = false }
            var made = false
            problem = await session.attempt {
                try await $0.newPlaylist(name, songs: [song.id])
                made = true
            }
            if made { dismiss() }
        }
    }

    private func load() async {
        await session.load($playlists) { try await $0.playlists() }
    }
}

// MARK: - Not here yet, and nothing to show

/// A list on a Music page, or the spinner or the reason in its place. The page around it (its tabs,
/// an album's heading) stays where it is while the list is on its way.
struct MusicPane<Value, Content: View>: View {
    var state: Loaded<Value>
    var retry: () async -> Void
    @ViewBuilder var content: (Value) -> Content

    var body: some View {
        if let value = state.value {
            content(value)
        } else {
            // The app's own "couldn't load this", with its ways out
            LoadedView(state: state, retry: retry) { _ in EmptyView() }
                .padding(.top, 40)
        }
    }
}

/// What a Music page says when it has nothing to show: a quiet icon, what's so, and what to do about it.
struct MusicEmpty: View {
    var icon = "music.note"
    var title: String
    var text: String?

    var body: some View {
        VStack(spacing: 10) {
            IconTile(icon: icon, size: 52, color: Theme.muted)
            Text(title).font(.headline).foregroundStyle(Theme.ink)
            if let text { Text(text).font(.subheadline).foregroundStyle(Theme.muted) }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 440)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 44)
        .accessibilityElement(children: .combine)
    }
}

extension MusicEmpty {
    /// No songs at all, or none that match what was typed: the web app's two sentences.
    init(searching: Bool) {
        if searching {
            self.init(icon: "magnifyingglass", title: "Nothing matches")
        } else {
            self.init(title: "No music yet",
                      text: "OneNAS shows audio files here as it finds them (MP3, M4A, FLAC, WAV and more), sorted by the artist and album in their tags.")
        }
    }
}
