import SwiftUI

/// Movies, shows, books and audiobooks, by title rather than by file.
struct LibraryView: View {
    @Environment(Session.self) private var session
    @State private var library: Loaded<Library> = .waiting

    static let tabs = [("movies", "Movies", "film"), ("shows", "Shows", "tv"), ("books", "Books", "book"), ("audiobooks", "Audiobooks", "headphones")]

    var body: some View {
        LoadedView(state: library, retry: load) { lib in
            List {
                if !lib.going.isEmpty {
                    Section("Carry on") {
                        ForEach(lib.going) { g in
                            NavigationLink(value: LibRef(tab: Self.tab(for: g.kind), id: g.id, title: g.series ?? g.title)) {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(g.series.map { "\($0) · \(g.title)" } ?? g.title).lineLimit(2)
                                    if let d = g.duration, d > 0 { ProgressView(value: min(g.position, d), total: d) }
                                }
                            }
                        }
                    }
                }
                ForEach(Self.tabs, id: \.0) { tab in
                    let count = [lib.counts.movies, lib.counts.shows, lib.counts.books, lib.counts.audiobooks][Self.tabs.firstIndex { $0.0 == tab.0 } ?? 0]
                    if count > 0 {
                        Section {
                            ScrollView(.horizontal, showsIndicators: false) {
                                LazyHStack(alignment: .top, spacing: 12) {
                                    ForEach(lib.recent[tab.0] ?? []) { card in
                                        NavigationLink(value: LibRef(tab: tab.0, id: card.id, title: card.title ?? "")) { LibPoster(card: card, width: 110) }
                                            .buttonStyle(.plain)
                                    }
                                }
                                .padding(.vertical, 4)
                            }
                            .listRowInsets(EdgeInsets(top: 4, leading: 16, bottom: 4, trailing: 0))
                            NavigationLink(value: LibTab(tab: tab.0, title: tab.1)) { Label("All \(count) \(tab.1.lowercased())", systemImage: tab.2) }
                        } header: {
                            Text(tab.1)
                        }
                    }
                }
                if lib.counts.movies + lib.counts.shows + lib.counts.books + lib.counts.audiobooks == 0 {
                    ContentUnavailableView("Nothing in the Library yet", systemImage: "books.vertical",
                                           description: Text("Movies, shows, books and audiobooks on your NAS show up here once OneNAS has looked at them."))
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Library")
        .navigationDestination(for: LibTab.self) { LibraryListView(tab: $0) }
        .navigationDestination(for: LibRef.self) { LibraryOneView(ref: $0) }
        .task { await load() }
    }

    static func tab(for kind: String) -> String {
        switch kind {
        case "movie": "movies"
        case "episode", "show": "shows"
        case "audiobook": "audiobooks"
        default: "books"
        }
    }

    private func load() async {
        await session.load($library) { try await $0.library() }
    }
}

struct LibTab: Hashable { var tab: String; var title: String }
struct LibRef: Hashable { var tab: String; var id: Int; var title: String }

struct LibPoster: View {
    @Environment(Session.self) private var session
    var card: LibCard
    var width: CGFloat

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            RemoteImage(url: session.client?.libraryCoverURL(card.cover)) {
                ZStack {
                    Color(.tertiarySystemFill)
                    Image(systemName: card.kind == "book" ? "book" : card.kind == "audiobook" ? "headphones" : "film").font(.title).foregroundStyle(.secondary)
                }
            }
            .frame(width: width, height: width * 1.5)
            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            .contentShape(Rectangle())          // a filled picture is wider than its frame; a tap outside isn't this poster's
            .accessibilityHidden(true)
            Text(card.title ?? "Untitled").font(.caption).lineLimit(2)
            Text([card.author, card.year.map(String.init), card.n > 1 ? "\(card.seen) of \(card.n)" : (card.seen > 0 ? "Seen" : nil)].compactMap { $0 }.joined(separator: " · "))
                .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
        }
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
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
                        NavigationLink(value: LibRef(tab: tab.tab, id: card.id, title: card.title ?? "")) { LibPoster(card: card, width: 100) }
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
            List {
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
                                .buttonStyle(.borderedProminent)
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
                                Button(file.done ? "Not finished" : "Finished") { mark([file.id], done: !file.done) }.tint(.accentColor)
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
