import SwiftUI

/// Movies, shows, books, audiobooks and music, by title rather than by file: a shelf for each.
struct LibraryView: View {
    @Environment(Session.self) private var session
    @State private var library: Loaded<Shelves> = .waiting
    /// Bigger type gets wider covers, as on a shelf's own page: under a narrow one a name is cut to
    /// a few letters.
    @ScaledMetric(relativeTo: .caption) private var coverWidth: CGFloat = 104
    @ScaledMetric(relativeTo: .subheadline) private var albumWidth: CGFloat = 120

    struct Shelves {
        var library: Library
        var albums: [Album]
    }

    static let tabs = [("movies", "Movies", "film"), ("shows", "Shows", "tv"), ("books", "Books", "book"), ("audiobooks", "Audiobooks", "headphones")]

    var body: some View {
        LoadedView(state: library, retry: load) { shelves in
            let lib = shelves.library
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if !lib.going.isEmpty {
                        TitledCard(title: "Carry on") { GoingShelf(going: lib.going) }
                    }
                    ForEach(Self.tabs, id: \.0) { tab in
                        let count = Self.count(tab.0, in: lib)
                        if count > 0 {
                            TitledCard(title: tab.1, note: count.formatted(), to: LibTab(tab: tab.0, title: tab.1)) {
                                Strip(bleed: 16) {
                                    ForEach(lib.recent[tab.0] ?? []) { card in
                                        NavigationLink(value: LibRef(tab: tab.0, id: card.id, title: card.title ?? "")) { LibPoster(card: card, width: min(coverWidth, LibPoster.widest)) }
                                            .buttonStyle(.plain)
                                    }
                                }
                            }
                            .accessibilityIdentifier("shelf-\(tab.0)")
                        }
                    }
                    if !shelves.albums.isEmpty {
                        TitledCard(title: "Music", to: Page.music.route) {
                            Strip(bleed: 16) {
                                ForEach(shelves.albums, id: \.self) { album in
                                    NavigationLink(value: album) { AlbumCard(album: album).frame(width: min(albumWidth, LibPoster.widest)) }
                                        .buttonStyle(.plain)
                                }
                            }
                        }
                        .accessibilityIdentifier("shelf-music")
                    }
                    if lib.counts.movies + lib.counts.shows + lib.counts.books + lib.counts.audiobooks == 0, shelves.albums.isEmpty {
                        ContentUnavailableView("Nothing in the Library yet", systemImage: "books.vertical",
                                               description: Text("Movies, shows, books, audiobooks and music on your NAS show up here once OneNAS has looked at them."))
                            .padding(.top, 60)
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
        .navigationTitle("Library")
        .task { await load() }
    }

    nonisolated static func count(_ tab: String, in lib: Library) -> Int {
        switch tab {
        case "movies": lib.counts.movies
        case "shows": lib.counts.shows
        case "books": lib.counts.books
        default: lib.counts.audiobooks
        }
    }

    nonisolated static func tab(for kind: String) -> String {
        switch kind {
        case "movie": "movies"
        case "episode", "show": "shows"
        case "audiobook": "audiobooks"
        default: "books"
        }
    }

    private func load() async {
        await session.load($library) { c in
            async let library = c.library()
            async let albums = try? c.recentAlbums(limit: 12)
            return try await Shelves(library: library, albums: albums ?? [])
        }
    }
}

struct LibTab: Hashable { var tab: String; var title: String }
struct LibRef: Hashable { var tab: String; var id: Int; var title: String }

extension LibCard {
    /// An audiobook's cover is square, as a record's is; everything else is a poster.
    var isSquare: Bool { kind == "audiobook" }

    var icon: String {
        switch kind {
        case "book": "book"
        case "audiobook": "headphones"
        case "show": "tv"
        default: "film"
        }
    }

    /// The line under the name, as the web app writes it: a show's episodes, a film's year and
    /// length, a book's author.
    var detail: String {
        switch kind {
        case "show": n == 1 ? "1 episode" : "\(n) episodes"
        case "movie": [year.map(String.init), Words.length(duration)].compactMap { $0 }.joined(separator: " · ")
        default: author?.nilIfEmpty ?? year.map(String.init) ?? ""
        }
    }

    /// All of it watched, read or heard.
    var isFinished: Bool { n > 0 && seen >= n }

    /// Episodes still to watch, for a show that's been started.
    var left: Int? { kind == "show" && seen > 0 && seen < n ? n - seen : nil }
}

/// What a cover shows while its picture is on the way, and when there isn't one.
struct CoverBlank: View {
    var icon: String
    var big = true

    var body: some View {
        ZStack {
            Theme.field
            Image(systemName: icon).font(big ? .title : .title3).foregroundStyle(Theme.muted)
        }
    }
}

struct LibPoster: View {
    @Environment(Session.self) private var session
    var card: LibCard
    /// Nil fills the width it's given (a grid's cell).
    var width: CGFloat?

    /// As wide as big type makes a cover on a strip: some of the next one still shows beside it, so
    /// the strip is seen to go on.
    static let widest: CGFloat = 220

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        VStack(alignment: .leading, spacing: 4) {
            Color.clear
                .aspectRatio(card.isSquare ? 1 : 2 / 3, contentMode: .fit)
                // A PDF's cover is its first page, which the NAS draws when it has no picture of it yet
                .overlay { RemoteImage(url: session.client?.libraryCoverURL(card.cover), oneAtATime: card.kind == "book") { CoverBlank(icon: card.icon) } }
                .frame(width: width)
                .clipShape(shape)
                .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
                .overlay(alignment: .topTrailing) { badge }
                .contentShape(Rectangle())          // a filled picture is wider than its frame; a tap outside isn't this poster's
                .accessibilityHidden(true)
            Text(card.title ?? "Untitled").font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
            if !card.detail.isEmpty {
                Text(card.detail).font(.caption2).foregroundStyle(Theme.muted).lineLimit(1)
            }
        }
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityValue(card.isFinished ? "Finished" : card.left.map { "\($0) left" } ?? "")
    }

    /// The web's corner marks: a tick once it's finished, the number left of a show that's under way.
    @ViewBuilder private var badge: some View {
        if card.isFinished {
            Image(systemName: "checkmark")
                .font(.caption2.weight(.bold))
                .foregroundStyle(.white)
                .frame(width: 20, height: 20)
                .background(.black.opacity(0.6), in: Circle())
                .padding(6)
        } else if let left = card.left {
            Text(left.formatted())
                .font(.caption2.weight(.bold))
                .foregroundStyle(Theme.shared.accentInk)
                .padding(.horizontal, 6)
                .frame(minWidth: 20, minHeight: 20)
                .background(Theme.shared.accent, in: Capsule())
                .padding(6)
        }
    }
}

/// What was left part-way: a row each while there are one or two, a strip of covers once there are more.
struct GoingShelf: View {
    var going: [LibGoing]

    var body: some View {
        if going.count <= 2 {
            VStack(spacing: 12) {
                ForEach(going) { one in
                    NavigationLink(value: one.ref) { GoingRow(going: one) }.buttonStyle(.plain)
                }
            }
        } else {
            Strip(bleed: 16) {
                ForEach(going) { one in
                    NavigationLink(value: one.ref) { GoingTile(going: one) }.buttonStyle(.plain)
                }
            }
        }
    }
}

extension LibGoing {
    var ref: LibRef { LibRef(tab: LibraryView.tab(for: kind), id: id, title: series ?? title) }

    var icon: String {
        switch kind {
        case "audiobook": "headphones"
        case "book": "book"
        default: "film"
        }
    }

    /// How far along, from 0 to 1. A book's place is kept as that already; anything played needs its length.
    var share: Double? {
        if kind == "book" { return min(1, max(0, position)) }
        guard let d = duration, d > 0 else { return nil }
        return min(1, max(0, position / d))
    }

    /// "1 h 12 min left", "34% read", or "Next up" for the episode after the one just finished.
    var timeLeft: String? {
        if kind == "book" { return "\(Int((min(1, max(0, position)) * 100).rounded()))% read" }
        if position <= 0 { return "Next up" }
        guard let d = duration, d > position else { return nil }
        return Words.length(d - position).map { "\($0) left" }
    }

    /// Under the name: which episode of the show, or who wrote the book.
    var detail: String? {
        if kind == "episode", series != nil {
            let code = episode.map { e in (season ?? 0) > 0 ? "S\(season ?? 1) E\(e.formatted())" : "Special \(e.formatted())" }
            return [code, title].compactMap { $0 }.joined(separator: " · ")
        }
        return series != nil ? title : author?.nilIfEmpty
    }
}

/// A film, episode or book that was left part-way: its cover, how far along, and what's left.
struct GoingTile: View {
    var going: LibGoing
    /// Wider for bigger type, as the shelves' covers are.
    @ScaledMetric(relativeTo: .caption) private var coverWidth: CGFloat = 104

    var body: some View {
        let width = min(coverWidth, LibPoster.widest)
        VStack(alignment: .leading, spacing: 4) {
            GoingCover(going: going, width: width)
            Text(going.series ?? going.title).font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
            if let left = going.timeLeft {
                Text(left).font(.caption2).foregroundStyle(Theme.muted).lineLimit(1)
            }
        }
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// The same, with room for its name beside it.
struct GoingRow: View {
    var going: LibGoing

    var body: some View {
        HStack(spacing: 14) {
            GoingCover(going: going, width: 60, bar: false)
            VStack(alignment: .leading, spacing: 4) {
                Text(going.series ?? going.title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
                if let detail = going.detail { Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1) }
                if let share = going.share, share > 0 { Meter(share: share, warns: false).padding(.top, 2) }
                if let left = going.timeLeft { Text(left).font(.caption).foregroundStyle(Theme.muted) }
            }
            // A book has no bar to stretch the row: the words take the room, so every row's button lines up
            .frame(maxWidth: .infinity, alignment: .leading)
            Image(systemName: going.kind == "book" ? "book.fill" : "play.fill")
                .font(.subheadline)
                .foregroundStyle(Theme.shared.accentInk)
                .frame(width: 38, height: 38)
                .background(Theme.shared.accent, in: Circle())
                .accessibilityHidden(true)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityHint("Carries on")
    }
}

private struct GoingCover: View {
    @Environment(Session.self) private var session
    var going: LibGoing
    var width: CGFloat
    var bar = true

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: width > 80 ? 10 : 8, style: .continuous)
        RemoteImage(url: session.client?.libraryCoverURL(going.id), oneAtATime: going.kind == "book") { CoverBlank(icon: going.icon, big: width > 80) }
            .frame(width: width, height: going.kind == "audiobook" ? width : width * 1.5)
            .overlay(alignment: .bottom) {
                if bar, let share = going.share, share > 0 {
                    Meter(share: share, warns: false).padding(6)
                }
            }
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
            .accessibilityHidden(true)
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}

/// Every movie, show, book or audiobook: covers to look through, by name, genre or how new.
struct LibraryListView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router
    var tab: LibTab
    @State private var list: Loaded<LibList> = .waiting
    @State private var text = ""
    @State private var genre = ""
    /// One choice for every shelf, as the web app keeps one.
    @AppStorage("library.sort") private var saved = "title"
    /// Bigger type gets wider covers, so a name still has room under its own.
    @ScaledMetric(relativeTo: .caption) private var coverWidth: CGFloat = 104

    var body: some View {
        LoadedView(state: list, retry: load) { list in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if !list.genres.isEmpty { genres(list.genres) }
                    if list.items.isEmpty {
                        empty.frame(maxWidth: .infinity).padding(.top, 40)
                    } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: coverWidth), spacing: 12, alignment: .top)], spacing: 18) {
                            ForEach(list.items) { card in
                                NavigationLink(value: LibRef(tab: tab.tab, id: card.id, title: card.title ?? "")) { LibPoster(card: card) }
                                    .buttonStyle(.plain)
                            }
                        }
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
        .navigationTitle(tab.title)
        .searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search \(tab.title.lowercased())")
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                if tab.tab == "movies" || tab.tab == "shows" {
                    Button("Surprise me", systemImage: "shuffle", action: surprise)
                        .disabled(unseen.isEmpty)
                }
                Menu("Sort", systemImage: "arrow.up.arrow.down") {
                    Picker("Sort by", selection: Binding(get: { sort }, set: { saved = $0 })) {
                        ForEach(Self.sorts(for: tab.tab), id: \.key) { Text($0.name).tag($0.key) }
                    }
                }
            }
        }
        .task(id: [text, sort, genre]) {
            try? await Task.sleep(for: .milliseconds(text.isEmpty ? 0 : 300))
            if !Task.isCancelled { await load() }
        }
    }

    /// The ways to order a shelf: the web app's, with an author for what's written and a rating for what's filmed.
    nonisolated static func sorts(for tab: String) -> [(key: String, name: String)] {
        [("title", "Title"), ("added", "Newest here"), ("year", "Year"),
         tab == "books" || tab == "audiobooks" ? ("author", "Author") : ("rating", "Rating")]
    }

    /// The saved order, when this shelf has it: "Author" means nothing to a shelf of films.
    private var sort: String {
        Self.sorts(for: tab.tab).contains { $0.key == saved } ? saved : "title"
    }

    private var unseen: [LibCard] { (list.value?.items ?? []).filter { $0.seen < $0.n } }

    /// The web's "Surprise me": one that hasn't been watched yet, picked for you.
    private func surprise() {
        guard let card = unseen.randomElement() else { return }
        router.push(LibRef(tab: tab.tab, id: card.id, title: card.title ?? ""))
    }

    private func genres(_ all: [String]) -> some View {
        Strip(bleed: 16, reach: 4) {
            ForEach([""] + all, id: \.self) { name in
                Button { genre = name } label: {
                    // Easier to hit than it looks: the gap around a chip takes the tap too
                    Chip(text: name.isEmpty ? "Every genre" : name, filled: genre == name)
                        .frame(minHeight: 36)
                        .padding(4)
                        .contentShape(Rectangle())
                        .padding(-4)
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(genre == name ? .isSelected : [])
            }
        }
    }

    @ViewBuilder private var empty: some View {
        if !text.isEmpty || !genre.isEmpty {
            ContentUnavailableView("Nothing matches", systemImage: "magnifyingglass", description: Text("Try another name\(genre.isEmpty ? "" : " or another genre")."))
        } else {
            ContentUnavailableView("Nothing here yet", systemImage: LibraryView.tabs.first { $0.0 == tab.tab }?.2 ?? "books.vertical",
                                   description: Text("Files in a folder named \(Self.folder(for: tab.tab)) show up here by themselves."))
        }
    }

    nonisolated static func folder(for tab: String) -> String {
        switch tab {
        case "movies": "Movies"
        case "shows": "TV Shows"
        case "books": "Books"
        default: "Audiobooks"
        }
    }

    private func load() async {
        let (text, sort, genre) = (text, sort, genre)
        await session.load($list) { try await $0.libraryList(tab.tab, q: text, sort: sort, genre: genre) }
    }
}
