import SwiftUI

/// Movies, shows, books, audiobooks and music, by title rather than by file: a shelf for each.
struct LibraryView: View {
    @Environment(Session.self) private var session
    @State private var library: Loaded<Shelves> = .waiting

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
                                        NavigationLink(value: LibRef(tab: tab.0, id: card.id, title: card.title ?? "")) { LibPoster(card: card, width: 104) }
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
                                    NavigationLink(value: album) { AlbumCard(album: album).frame(width: 120) }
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

struct LibPoster: View {
    @Environment(Session.self) private var session
    var card: LibCard
    /// Nil fills the width it's given (a grid's cell).
    var width: CGFloat?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Color.clear
                .aspectRatio(2 / 3, contentMode: .fit)
                .overlay {
                    RemoteImage(url: session.client?.libraryCoverURL(card.cover)) {
                        ZStack {
                            Theme.field
                            Image(systemName: card.kind == "book" ? "book" : card.kind == "audiobook" ? "headphones" : "film").font(.title).foregroundStyle(Theme.muted)
                        }
                    }
                }
            .frame(width: width)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .contentShape(Rectangle())          // a filled picture is wider than its frame; a tap outside isn't this poster's
            .accessibilityHidden(true)
            Text(card.title ?? "Untitled").font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
            Text([card.author, card.year.map(String.init), card.n > 1 ? "\(card.seen) of \(card.n)" : (card.seen > 0 ? "Seen" : nil)].compactMap { $0 }.joined(separator: " · "))
                .font(.caption2).foregroundStyle(Theme.muted).lineLimit(1)
        }
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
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
        case "book", "comic": "book"
        default: "film"
        }
    }

    /// How far along, from 0 to 1, when its length is known.
    var share: Double? {
        guard let d = duration, d > 0 else { return nil }
        return min(1, max(0, position / d))
    }

    /// "1 h 12 min left"
    var timeLeft: String? {
        guard let d = duration, d > position else { return nil }
        let minutes = Int(((d - position) / 60).rounded(.up))
        return minutes >= 60 ? "\(minutes / 60) h \(minutes % 60) min left" : "\(minutes) min left"
    }
}

/// A film, episode or book that was left part-way: its cover, how far along, and what's left.
struct GoingTile: View {
    @Environment(Session.self) private var session
    var going: LibGoing

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            GoingCover(going: going, width: 104)
            Text(going.series ?? going.title).font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
            if let under { Text(under).font(.caption2).foregroundStyle(Theme.muted).lineLimit(1) }
        }
        .frame(width: 104, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var under: String? {
        [going.series == nil ? nil : going.title, going.timeLeft].compactMap { $0 }.joined(separator: " · ").nilIfEmpty
    }
}

/// The same, as a row: for when there's only one or two.
struct GoingRow: View {
    var going: LibGoing

    var body: some View {
        HStack(spacing: 14) {
            GoingCover(going: going, width: 60, bar: false)
            VStack(alignment: .leading, spacing: 4) {
                Text(going.series ?? going.title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
                if going.series != nil { Text(going.title).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1) }
                if let share = going.share { Meter(share: share, warns: false).padding(.top, 2) }
                if let left = going.timeLeft { Text(left).font(.caption).foregroundStyle(Theme.muted) }
            }
            // A book has no bar to stretch the row: the words take the room, so every row's button lines up
            .frame(maxWidth: .infinity, alignment: .leading)
            Image(systemName: going.kind == "book" || going.kind == "comic" ? "book.fill" : "play.fill")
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
        RemoteImage(url: session.client?.libraryCoverURL(going.id)) {
            ZStack {
                Theme.field
                Image(systemName: going.icon).font(width > 80 ? .title : .title3).foregroundStyle(Theme.muted)
            }
        }
        .frame(width: width, height: width * 1.5)
        .overlay(alignment: .bottom) {
            if bar, let share = going.share {
                GeometryReader { box in
                    ZStack(alignment: .leading) {
                        Rectangle().fill(.black.opacity(0.5))
                        Rectangle().fill(Theme.shared.accent).frame(width: box.size.width * share)
                    }
                }
                .frame(height: 4)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: width > 80 ? 10 : 8, style: .continuous))
        .accessibilityHidden(true)
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}

struct LibraryListView: View {
    @Environment(Session.self) private var session
    var tab: LibTab
    @State private var list: Loaded<LibList> = .waiting
    @State private var text = ""
    @State private var sort = "title"

    var body: some View {
        LoadedView(state: list, retry: load) { list in
            ScrollView {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 100), spacing: 12, alignment: .top)], spacing: 16) {
                    ForEach(list.items) { card in
                        NavigationLink(value: LibRef(tab: tab.tab, id: card.id, title: card.title ?? "")) { LibPoster(card: card) }
                            .buttonStyle(.plain)
                    }
                }
                .padding()
                if list.items.isEmpty { ContentUnavailableView.search(text: text) }
            }
        }
        .navigationTitle(tab.title)
        .searchable(text: $text, prompt: "Search \(tab.title.lowercased())")
        .toolbar {
            Menu("Sort", systemImage: "arrow.up.arrow.down") {
                Picker("Sort", selection: $sort) {
                    Text("Title").tag("title")
                    Text("Newest added").tag("added")
                    Text("Year").tag("year")
                    if tab.tab == "books" || tab.tab == "audiobooks" { Text("Author").tag("author") }
                }
            }
        }
        .task(id: text + sort) {
            try? await Task.sleep(for: .milliseconds(text.isEmpty ? 0 : 300))
            if !Task.isCancelled { await load() }
        }
    }

    private func load() async {
        await session.load($list) { try await $0.libraryList(tab.tab, q: text, sort: sort) }
    }
}

/// One movie, show, book or audiobook: what it is, and its files to play or read.
struct LibraryOneView: View {
    @Environment(Session.self) private var session
    var ref: LibRef
    @State private var one: Loaded<LibOne> = .waiting
    @State private var playing: Playable?
    @State private var reading: LibFile?
    @State private var problem: String?

    var body: some View {
        LoadedView(state: one, retry: load) { one in
            CardList {
                Section {
                    HStack(alignment: .top, spacing: 14) {
                        RemoteImage(url: session.client?.libraryCoverURL(one.cover)) { Color(.tertiarySystemFill) }
                            .frame(width: 110, height: 165)
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 6) {
                            Text(one.title ?? ref.title).font(.title3.weight(.semibold))
                            Text([one.author, one.year.map(String.init), one.genres.prefix(3).joined(separator: ", ")].compactMap { $0?.isEmpty == false ? $0 : nil }.joined(separator: " · "))
                                .font(.subheadline).foregroundStyle(.secondary)
                            if let next = one.files.first(where: { $0.id == one.next }) ?? one.files.first {
                                Button { open(next, in: one) } label: {
                                    Label(next.position > 0 ? "Carry on" : (ref.tab == "books" ? "Read" : "Play"), systemImage: ref.tab == "books" ? "book" : "play.fill")
                                }
                                .buttonStyle(.primary)
                                .padding(.top, 4)
                            }
                        }
                    }
                    if let text = one.overview, !text.isEmpty { Text(text).font(.subheadline) }
                }
                .listRowSeparator(.hidden)

                if one.files.count > 1 {
                    Section(ref.tab == "shows" ? "Episodes" : "Parts") {
                        ForEach(one.files) { file in
                            Button { open(file, in: one) } label: {
                                HStack {
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(label(file)).foregroundStyle(.primary)
                                        if let d = file.duration, d > 0, file.position > 0, !file.done { ProgressView(value: min(file.position, d), total: d) }
                                    }
                                    Spacer()
                                    if file.done { Image(systemName: "checkmark.circle.fill").foregroundStyle(.secondary).accessibilityLabel("Finished") }
                                }
                            }
                            .swipeActions {
                                Button(file.done ? "Not finished" : "Finished") { mark([file.id], done: !file.done) }.tint(Theme.shared.accent)
                            }
                        }
                    }
                }

                Section {
                    let all = one.files.allSatisfy(\.done)
                    Button(all ? "Mark as not finished" : "Mark as finished") { mark(one.files.map(\.id), done: !all) }
                    if let f = one.files.first, one.files.count == 1 {
                        NavigationLink(value: Route.item(f.item)) { Label("The file", systemImage: "doc") }
                    }
                }
            }
        }
        .navigationTitle(ref.title)
        .navigationBarTitleDisplayMode(.inline)
        .fullScreenCover(item: $playing, onDismiss: { Task { await load() } }) { VideoScreen(what: $0, startAt: resume, remembers: true) }
        .fullScreenCover(item: $reading) { ComicReader(file: $0) }
        .navigationDestination(item: $pushed) { ItemView(item: $0) }
        .problem($problem)
        .task { await load() }
    }

    private func label(_ f: LibFile) -> String {
        if let s = f.season, let e = f.episode { return "S\(s) E\(e.formatted()) · \(f.title)" }
        return f.title
    }

    private func open(_ file: LibFile, in one: LibOne) {
        guard let c = session.client else { return }
        let type = (file.ext ?? "").lowercased()
        switch ref.tab {
        case "movies", "shows":
            resume = file.done ? 0 : file.position
            playing = .file(file.item)
        case "audiobooks":
            let items = one.files.map { f -> Item in var i = f.item; i.kind = "audio"; i.album = one.title; i.artist = one.author; return i }
            MusicPlayer.shared.play(items, at: one.files.firstIndex(of: file) ?? 0, from: c)
        default:
            if [".cbz", ".cbr", ".cb7"].contains(type) { reading = file } else { pushed = file.item }
        }
    }

    @State private var pushed: Item?
    @State private var resume = 0.0

    private func mark(_ ids: [Int], done: Bool) {
        Task {
            problem = await session.attempt { try await $0.markSeen(ids, done: done) }
            await load()
        }
    }

    private func load() async {
        await session.load($one) { try await $0.libraryOne(ref.tab, id: ref.id) }
    }
}

/// A comic, a page at a time.
struct ComicReader: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var file: LibFile
    @State private var book: Loaded<ComicBook> = .waiting
    @State private var page = 0

    var body: some View {
        NavigationStack {
            LoadedView(state: book, retry: load) { book in
                TabView(selection: $page) {
                    ForEach(0..<book.pages, id: \.self) { n in
                        RemoteImage(url: session.client?.comicPageURL(file.id, page: n), fill: false) { ProgressView() }
                            .tag(n)
                    }
                }
                .tabViewStyle(.page(indexDisplayMode: .never))
                .background(.black)
                .navigationTitle("\(page + 1) of \(book.pages)")
                .onChange(of: page) { _, now in
                    Task { try? await session.client?.progress(file.id, position: Double(now + 1) / Double(max(book.pages, 1)), duration: nil) }
                }
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
        }
        .task { await load() }
    }

    private func load() async {
        await session.load($book) { c in
            let b = try await c.comic(file.id)
            await MainActor.run { page = min(Int(file.position * Double(b.pages)), max(b.pages - 1, 0)) }
            return b
        }
    }
}
