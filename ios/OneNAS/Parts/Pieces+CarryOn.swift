import SwiftUI

// "Carry on", in the Library and on Home: what was left part-way, and going on with it from there
// (libGo and libForget in app/web/src/library.ts).

/// What was tapped on the shelf and opens over the whole page. The page keeps it and puts it up (see
/// `opensGoing`): hung on the shelf, inside what scrolls or under a search field, SwiftUI makes a film or
/// a book on a tab's first page anew when a folding iPhone is opened, and the place in it is gone.
@MainActor @Observable
final class GoingDesk {
    /// A film or an episode, with where to begin and what comes after it: the player is handed all of
    /// it as one, since what it would read from the shelf's own state is stale the first time.
    struct Film: Identifiable {
        var file: LibFile
        /// The file as the player takes it: see `LibOne.plays`.
        var item: Item
        var queue: [Watching.Entry]

        var id: Int { file.id }
    }

    struct Book: Identifiable {
        var file: LibFile
        var title: String

        var id: Int { file.id }
    }

    var film: Film?
    var book: Book?
    /// Where a book was left, and whether the NAS has heard of it.
    @ObservationIgnored var left: (LibFile, Bookmark.Place, Bool) -> Void = { _, _, _ in }
    /// What was open has closed.
    @ObservationIgnored var closed: () -> Void = {}
}

extension View {
    /// Puts up what a `GoingShelf` on this page goes on with. Outside the page's own search field.
    func opensGoing(_ desk: GoingDesk) -> some View { modifier(OpensGoing(desk: desk)) }
}

private struct OpensGoing: ViewModifier {
    @Environment(\.colorScheme) private var scheme
    @Bindable var desk: GoingDesk

    func body(content: Content) -> some View {
        content
            .fullScreenCover(item: $desk.film, onDismiss: { desk.closed() }) { film in
                VideoScreen(what: .file(film.item), startAt: film.file.start, remembers: true, queue: film.queue)
            }
            .fullScreenCover(item: $desk.book, onDismiss: { desk.closed() }) { book in
                if book.file.type == "epub" {
                    EpubReader(file: book.file, title: book.title, appIsDark: scheme == .dark) { desk.left(book.file, $0, $1) }
                } else {
                    PageReader(file: book.file) { desk.left(book.file, $0, $1) }
                }
            }
    }
}

/// What was left part-way: a row each while there are one or two, a strip of covers once there are
/// more. The picture goes on with it at once, and the name opens its page, as on the web.
struct GoingShelf: View {
    @Environment(Session.self) private var session
    /// As the page that holds the shelf had it.
    var going: [LibGoing]
    /// The page's, which opens what's tapped here.
    var desk: GoingDesk
    /// Loads that page again once something here was watched or read. Without it the shelf only asks
    /// for its own part anew.
    var changed: (() async -> Void)?
    /// What the shelf asked for by itself since: newer than what the page has.
    @State private var fresh: [LibGoing]?
    /// The one that was tapped, while the NAS says where it was left.
    @State private var asking: Int?
    /// A book that isn't read here: it opens as the file it is.
    @State private var file: Item?
    /// Places the NAS hasn't heard of: a book closed without it. Opened again, it opens there.
    @State private var unheard: [Int: Bookmark.Place] = [:]
    /// Something has just closed, and word of where it was left may still be on its way.
    @State private var behind = false
    @State private var problem: String?

    var body: some View {
        let going = fresh ?? going
        // One view whatever is in it, for what's asked and said here to hold on to while the shelf changes
        VStack(alignment: .leading, spacing: 12) {
            if going.isEmpty {
                CardEmpty(icon: "checkmark", text: "You're not in the middle of anything now.")
            } else if going.count <= 2 {
                // Side by side where there is room for two: one row alone doesn't stretch over a wide page
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 24, alignment: .top)], alignment: .leading, spacing: 12) {
                    ForEach(going) { GoingOne(going: $0, asRow: true, busy: asking == $0.id, start: start, forget: forget) }
                }
            } else {
                Strip(bleed: 16, uneven: true) {
                    ForEach(going) { GoingOne(going: $0, asRow: false, busy: asking == $0.id, start: start, forget: forget) }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .opens($file) { Route.item($0) }
        .problem($problem)
        .onChange(of: self.going) { fresh = nil }
        // The player has told the NAS how far an audiobook has got, and isn't about to again
        .onChange(of: MusicPlayer.shared.heard) {
            if MusicPlayer.shared.isBook, !MusicPlayer.shared.isPlaying { Task { await refresh() } }
        }
        // Gone on to something else meanwhile: it doesn't start over that, out of nowhere
        .onDisappear { asking = nil }
    }

    /// Goes on with one. The shelf knows which file it is and about where; the title with all its
    /// files, and the place as it is now, are the NAS's to say.
    private func start(_ one: LibGoing) {
        let music = MusicPlayer.shared
        if one.kind == "audiobook", music.isBook, music.current?.id == one.id {
            // It was paused here, maybe days ago, and somebody has listened on in a browser since: from there,
            // or the older place here would soon be the one that's kept
            if !music.isPlaying, one.position > music.position + 15 { music.seek(to: one.position) }
            return music.resume()
        }
        guard asking == nil else { return }
        asking = one.id
        Task {
            var title: LibOne?
            let trouble = await session.attempt { client in
                if behind { try await Task.sleep(for: .milliseconds(250)) }
                title = try await client.libraryOne(LibraryView.tab(for: one.kind), id: one.id)
            }
            guard asking == one.id else { return }
            asking = nil
            guard let title, let file = title.files.first(where: { $0.id == one.id }) else { return problem = trouble }
            behind = false
            open(file, of: title)
        }
    }

    private func open(_ file: LibFile, of title: LibOne) {
        guard let client = session.client else { return }
        desk.left = { left($0, at: $1, kept: $2) }
        desk.closed = closed
        switch LibraryView.tab(for: title.kind) {
        case "movies", "shows":
            desk.film = GoingDesk.Film(file: file, item: title.plays(file), queue: Watching.queue(title, playing: file.id))
        case "audiobooks":
            MusicPlayer.shared.carryOn(with: file, of: title, from: client)
        default:
            var file = file
            if let place = unheard[file.id] { (file.position, file.place) = (place.share, place.words) }
            if LibraryOneView.reads(file, limited: session.config?.me.isLimited == true) {
                desk.book = GoingDesk.Book(file: file, title: title.title?.nilIfEmpty ?? file.title)
            } else {
                self.file = file.item
            }
        }
    }

    private func left(_ file: LibFile, at place: Bookmark.Place, kept: Bool) {
        unheard[file.id] = kept ? nil : place
    }

    /// What was open has closed, and where it was left is on its way to the NAS.
    private func closed() {
        behind = true
        Task {
            try? await Task.sleep(for: .milliseconds(250))
            await refresh()
        }
    }

    private func forget(_ one: LibGoing) {
        Task {
            problem = await session.attempt { try await $0.forgetPlace(one.id) }
            unheard[one.id] = nil
            await refresh()
        }
    }

    private func refresh() async {
        if let changed { return await changed() }
        guard let client = session.client, let now = try? await client.library(), session.client === client else { return }
        fresh = now.going
    }
}

extension LibFile {
    /// Where it begins, in seconds: where it was left, or the very start once it has been finished.
    var start: Double { done ? 0 : position }
}

extension MusicPlayer {
    /// Goes on with an audiobook from the Library: from where this part of it was left, and on through
    /// the parts after it.
    func carryOn(with part: LibFile, of book: LibOne, from client: OneNASClient) {
        let parts = book.files.map { file -> Item in
            var item = book.plays(file)
            item.kind = "audio"
            item.album = book.title
            item.artist = book.author
            item.length = file.duration.map(Self.clock)
            return item
        }
        play(parts, at: book.files.firstIndex { $0.id == part.id } ?? 0, from: client, asBook: true, place: part.start)
    }
}

/// One of them, as a row or as a cover on the strip. Held down, it offers to forget the place.
private struct GoingOne: View {
    @Environment(Router.self) private var router: Router?
    var going: LibGoing
    var asRow: Bool
    /// It was tapped, and the NAS is saying where it was left.
    var busy: Bool
    var start: (LibGoing) -> Void
    var forget: (LibGoing) -> Void
    @State private var forgets = false

    var body: some View {
        Group {
            if asRow { GoingRow(going: going, busy: busy) { start(going) } } else { GoingTile(going: going, busy: busy) { start(going) } }
        }
        .contextMenu {
            Button("Carry on", systemImage: going.kind == "book" ? "book" : "play") { start(going) }
            Button("Details", systemImage: "info.circle") { router?.push(going.ref) }
            // The next episode of a show hasn't been begun: there's no place in it to forget
            if going.position > 0 {
                Button("Forget where I stopped", systemImage: "xmark.circle", role: .destructive) { forgets = true }.tint(.red)
            }
        }
        .confirmationDialog("Forget where you stopped in “\(going.series ?? going.title)”?", isPresented: $forgets, titleVisibility: .visible) {
            Button("Forget it", role: .destructive) { forget(going) }
        } message: {
            Text("Next time it starts at the beginning.")
        }
    }
}

/// A film, episode or book that was left part-way: its cover, how far along, and what's left.
struct GoingTile: View {
    var going: LibGoing
    var busy = false
    var start: () -> Void
    /// Wider for bigger type, as the shelves' covers are.
    @ScaledMetric(relativeTo: .caption) private var coverWidth: CGFloat = 104

    var body: some View {
        let width = min(coverWidth, LibPoster.widest)
        VStack(alignment: .leading, spacing: 4) {
            Button(action: start) {
                GoingCover(going: going, width: width, eye: false)
                    .overlay { mark }
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(going.startWords)
            NavigationLink(value: going.ref) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(going.series ?? going.title).font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
                    if let left = going.timeLeft {
                        Text(left).font(.caption2).foregroundStyle(Theme.muted).lineLimit(1)
                    }
                }
                .multilineTextAlignment(.leading)
                .frame(width: width, alignment: .leading)
                // Easier to hit than it looks: a little above and below the words takes the tap too
                .padding(.top, 2)
                .padding(.bottom, 12)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.top, -2)
            .padding(.bottom, -12)
            .accessibilityHint("Opens its page")
        }
        .frame(width: width, alignment: .leading)
    }

    /// The web's dark round on the picture, which says that a tap there starts it.
    private var mark: some View {
        Group {
            if busy {
                ProgressView().tint(.white)
            } else {
                Image(systemName: going.kind == "book" ? "book.fill" : "play.fill").font(.subheadline)
            }
        }
        .dynamicTypeSize(.large)
        .foregroundStyle(.white)
        .frame(width: 38, height: 38)
        .background(.black.opacity(0.55), in: Circle())
        .accessibilityHidden(true)
    }
}

/// The same, with room for its name beside it.
struct GoingRow: View {
    var going: LibGoing
    var busy = false
    var start: () -> Void

    var body: some View {
        HStack(spacing: 14) {
            // The round button at the end says the same to VoiceOver
            Button(action: start) { GoingCover(going: going, width: 60, bar: false).contentShape(Rectangle()) }
                .buttonStyle(.plain)
                .accessibilityHidden(true)
            NavigationLink(value: going.ref) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(going.series ?? going.title).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2, large: 4)
                    if let detail = going.detail { Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1, large: 3) }
                    if let share = going.share, share > 0 { Meter(share: share, warns: false).padding(.top, 2) }
                    if let left = going.timeLeft { Text(left).font(.caption).foregroundStyle(Theme.muted) }
                }
                .multilineTextAlignment(.leading)
                // A book has no bar to stretch the row: the words take the room, so every row's button lines up
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            .accessibilityHint("Opens its page")
            Button(action: start) {
                GoDot(icon: going.kind == "book" ? "book.fill" : "play.fill")
                    .opacity(busy ? 0 : 1)
                    .overlay { if busy { ProgressView() } }
                    .padding(3)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(-3)
            .accessibilityLabel(going.startWords)
        }
    }
}

private struct GoingCover: View {
    @Environment(Session.self) private var session
    var going: LibGoing
    var width: CGFloat
    var bar = true
    /// A blurred cover's mark. Off on a tile, where the round that starts it stands in its place.
    var eye = true

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: width > 80 ? 10 : 8, style: .continuous)
        LibCover(url: session.client?.libraryCoverURL(going.id), icon: going.icon, big: width > 80, sensitive: going.sensitive, size: width, eye: eye,
                 oneAtATime: going.kind == "book")
            .frame(width: width, height: going.kind == "audiobook" ? width : width * 1.5)
            .overlay(alignment: .bottom) {
                if bar, let share = going.share, share > 0 {
                    Meter(share: share, warns: false).padding(6)
                }
            }
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
    }
}

extension LibGoing {
    /// What the button that starts it says to VoiceOver: on the picture there's only a mark.
    var startWords: String {
        (kind == "episode" && position <= 0 ? "Play the next episode of " : "Carry on with ") + (series ?? title)
    }
}
