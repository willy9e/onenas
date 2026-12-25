import SwiftUI

/// One movie, show, book or audiobook: what it is, the button that starts it, and its seasons,
/// parts or chapters. The web app's page for a title, laid out for a phone.
struct LibraryOneView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.colorScheme) private var scheme
    var ref: LibRef
    @State private var one: Loaded<LibOne> = .waiting
    /// The marks inside an audiobook that's one long file.
    @State private var chapters: [PlayChapter] = []
    @State private var showing: Showing?
    @State private var reading: LibFile?
    @State private var pushed: Item?
    /// Seasons opened or closed by hand. The rest are open when they hold the next episode.
    @State private var opened: [Int: Bool] = [:]
    @State private var wholeStory = false
    /// The name at the top of the page has scrolled under the bar, which then says it instead.
    @State private var nameInBar = false
    @State private var problem: String?
    /// A film has closed and the NAS hasn't been heard since: it knows better than this page where
    /// that was left.
    @State private var behind = false
    /// A tap to start is waiting to hear where that is.
    @State private var asking = false
    /// How wide the page's column is.
    @State private var width: CGFloat = 0
    /// Goes up when something happens that changes what the NAS would say. An answer that was asked
    /// for before that is old news, and isn't shown over what the page knows by now.
    @State private var news = 0

    /// A film or an episode to play, and where to begin, in seconds. The player is handed the two as
    /// one: a start kept in a state of its own, which nothing on this page reads, still said nought
    /// when the player was made. So the film began at 0:00, and that was then kept as its place.
    private struct Showing: Identifiable {
        var what: Playable
        var at: Double

        var id: String { what.id }
    }

    var body: some View {
        LoadedView(state: one, retry: load) { one in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    hero(one)
                    if let text = one.overview?.nilIfEmpty { about(text) }
                    lists(one)
                }
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 720)
                .frame(maxWidth: .infinity)
            }
            .pulledDown { await load() }
            .onScrollGeometryChange(for: Bool.self) { $0.contentOffset.y + $0.contentInsets.top > 56 } action: { _, under in
                nameInBar = under
            }
        }
        .navigationTitle(ref.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            // The page opens with its name in large letters: the bar repeats it only once that's gone
            ToolbarItem(placement: .principal) {
                Text(ref.title).font(.headline).lineLimit(1)
                    .opacity(nameInBar ? 1 : 0)
                    .animation(.easeOut(duration: 0.15), value: nameInBar)
                    .accessibilityHidden(true)
            }
        }
        .fullScreenCover(item: $showing, onDismiss: watched) { it in
            VideoScreen(what: it.what, startAt: it.at, remembers: true, queue: queue(for: it.what))
        }
        .fullScreenCover(item: $reading) { file in
            if file.type == "epub" {
                EpubReader(file: file, title: one.value?.title?.nilIfEmpty ?? file.title, appIsDark: scheme == .dark) { left(file, at: $0, kept: $1) }
            } else {
                PageReader(file: file) { left(file, at: $0, kept: $1) }
            }
        }
        .opens($pushed) { Route.item($0) }
        .problem($problem)
        .task { await load() }
        // The player has told the NAS how far a book has got
        .onChange(of: MusicPlayer.shared.heard) { if ref.tab == "audiobooks" { Task { await load() } } }
    }

    /// What the player goes on to after `what`: the show's other episodes, as this page has them.
    private func queue(for what: Playable) -> [Watching.Entry] {
        guard case .file(let item) = what, let one = one.value else { return [] }
        return Watching.queue(one, playing: item.id)
    }

    // MARK: - The top: cover, name, facts, and what to do

    /// Whether the buttons fit beside the cover, which is larger then. Under it they'd be a bar across
    /// the whole of a wide screen, with nothing next to the cover but its name.
    nonisolated static func isWide(_ width: CGFloat) -> Bool { width >= 560 }

    private func hero(_ one: LibOne) -> some View {
        // Big type gets the cover above the words: beside it, a name would be a letter or two wide
        let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 16))
                                                  : AnyLayout(HStackLayout(alignment: .top, spacing: Self.isWide(width) ? 24 : 16))
        let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
        let wide = Self.isWide(width) && !typeSize.isAccessibilitySize
        let width: CGFloat = wide ? 184 : 116
        return VStack(alignment: .leading, spacing: 16) {
            layout {
                LibCover(url: session.client?.libraryCoverURL(one.cover), icon: Self.icon(for: ref.tab), sensitive: one.sensitive, size: width,
                         oneAtATime: ref.tab == "books", opens: true)
                    .frame(width: width, height: ref.tab == "audiobooks" ? width : width * 1.5)
                    .clipShape(shape)
                    .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
                    .shadow(color: .black.opacity(0.22), radius: 10, y: 6)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 6) {
                    Text(one.title ?? ref.title)
                        .font(.title2.weight(.bold))
                        .foregroundStyle(Theme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    if let author = one.author?.nilIfEmpty {
                        Text(author).font(.subheadline).foregroundStyle(Theme.ink)
                    }
                    let facts = Self.facts(one, tab: ref.tab)
                    if !facts.isEmpty {
                        Text(facts.joined(separator: " · "))
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel(Self.spoken(facts))
                    }
                    if !one.genres.isEmpty {
                        Flow(spacing: 6, lineSpacing: 5) {
                            ForEach(one.genres.prefix(4), id: \.self) { Chip(text: $0) }
                        }
                        .padding(.top, 4)
                    }
                    if wide { actions(one, wide: true).padding(.top, 12) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if !wide { actions(one, wide: false) }
        }
        .padding(.bottom, 4)
    }

    @ViewBuilder private func actions(_ one: LibOne, wide: Bool) -> some View {
        if let next = Self.next(in: one) {
            let all = one.files.allSatisfy(\.done)
            // Whether it's read here, or opens on its file's page
            let read = ref.tab != "books" || Self.reads(next, limited: session.config?.me.isLimited == true)
            VStack(alignment: .leading, spacing: 10) {
                Button { start(next, in: one) } label: {
                    Label(read ? Self.verb(for: next, in: one, tab: ref.tab) : "Open", systemImage: ref.tab == "books" ? "book.fill" : "play.fill")
                        .frame(maxWidth: wide ? 280 : .infinity)
                }
                .buttonStyle(.primary)
                .disabled(asking)
                Flow(spacing: 8, lineSpacing: 8) {
                    if let first = Self.restart(in: one, tab: ref.tab) {
                        Button("From the start") { open(first, in: one, at: 0) }
                    }
                    Button { mark(one.files.map(\.id), done: !all) } label: {
                        Label(Self.markWords(all: all, tab: ref.tab), systemImage: all ? "arrow.uturn.backward" : "checkmark")
                    }
                    // A show's files are its episodes, each with its own; a book that opens on its
                    // file's page has the big button for that
                    if ref.tab != "shows", read {
                        Button { pushed = next.item } label: { Label("Details", systemImage: "info.circle") }
                    }
                }
                .buttonStyle(.quiet)
            }
        }
    }

    private func about(_ text: String) -> some View {
        // A long description is cut short until it's asked for: the episodes are what the page is for
        let long = text.count > 260
        return TitledCard(title: "About") {
            VStack(alignment: .leading, spacing: 8) {
                Text(text)
                    .font(.subheadline)
                    .foregroundStyle(Theme.ink)
                    .lineSpacing(3)
                    .lineLimit(long && !wholeStory ? 4 : nil)
                    .fixedSize(horizontal: false, vertical: true)
                if long {
                    Button { withAnimation(.snappy) { wholeStory.toggle() } } label: {
                        // Easier to hit than it looks: the gaps above and below it take the tap too
                        Text(wholeStory ? "Less" : "More")
                            .font(.subheadline.weight(.medium))
                            .frame(minWidth: 44, minHeight: 30, alignment: .leading)
                            .padding(.vertical, 7)
                            .contentShape(Rectangle())
                    }
                    .padding(.vertical, -7)
                }
            }
        }
    }

    // MARK: - What it's made of

    @ViewBuilder private func lists(_ one: LibOne) -> some View {
        switch ref.tab {
        case "shows":
            let seasons = Self.seasons(one.files)
            let current = Self.next(in: one)?.season ?? seasons.first?.number ?? 1
            ForEach(seasons, id: \.number) { season in
                seasonCard(season, in: one, open: opened[season.number] ?? (season.number == current || seasons.count == 1))
            }
        case "audiobooks":
            if one.files.count > 1 {
                rowsCard("Parts", note: one.files.count.formatted()) {
                    ForEach(Array(one.files.enumerated()), id: \.element.id) { n, file in
                        if n > 0 { CardDivider() }
                        Button { open(file, in: one) } label: { PartRow(number: n + 1, file: file) }
                    }
                }
            } else if chapters.count > 1, let file = one.files.first {
                rowsCard("Chapters", note: chapters.count.formatted()) {
                    ForEach(Array(chapters.enumerated()), id: \.offset) { n, chapter in
                        if n > 0 { CardDivider() }
                        Button { open(file, in: one, at: chapter.at) } label: {
                            LineRow(lead: "\(n + 1)", title: chapter.label, note: MusicPlayer.clock(chapter.at))
                        }
                    }
                }
            }
        case "movies":
            // The same film kept twice, in two sizes: either can be played
            if one.files.count > 1 {
                rowsCard("Versions", note: one.files.count.formatted()) {
                    ForEach(Array(one.files.enumerated()), id: \.element.id) { n, file in
                        if n > 0 { CardDivider() }
                        Button { start(file, in: one) } label: {
                            LineRow(lead: nil, title: file.resolution?.nilIfEmpty ?? file.name, note: Words.size(file.size) ?? "", done: file.done)
                        }
                    }
                }
            }
        default:
            if let file = Self.next(in: one), !Reading.reads(file) {
                CardEmpty(icon: "square.and.arrow.up",
                          text: "OneNAS on iPhone doesn't read this kind of book (\(file.type.uppercased())) itself. Open it, then share it to an app that does, like Books.")
                    .card()
            }
        }
    }

    /// A card of rows under a name, the rows running to the card's edges.
    private func rowsCard(_ title: String, note: String? = nil, @ViewBuilder rows: () -> some View) -> some View {
        TitledCard(title: title, note: note) {
            VStack(spacing: 0) { rows() }
                .buttonStyle(.plain)
                .padding(.top, -6)
                .padding(.bottom, -8)
        }
    }

    private func seasonCard(_ season: Season, in one: LibOne, open: Bool) -> some View {
        let left = season.files.filter { !$0.done }.count
        let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
        return VStack(spacing: 0) {
            HStack(spacing: 0) {
                Button {
                    withAnimation(.snappy) { opened[season.number] = !open }
                } label: {
                    HStack(spacing: 10) {
                        Image(systemName: "chevron.right")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(Theme.muted)
                            .rotationEffect(.degrees(open ? 90 : 0))
                            .iconColumn(14)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(season.number == 0 ? "Specials" : "Season \(season.number)").font(.headline).foregroundStyle(Theme.ink)
                            Text(Self.seasonNote(count: season.files.count, left: left)).font(.footnote).foregroundStyle(Theme.muted)
                        }
                        Spacer(minLength: 8)
                    }
                    .padding(.leading, 16)
                    .padding(.vertical, 14)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityValue(open ? "Open" : "Closed")
                Menu {
                    Button(left > 0 ? "Mark as watched" : "Mark as not watched", systemImage: left > 0 ? "checkmark.circle" : "arrow.uturn.backward") {
                        mark(season.files.map(\.id), done: left > 0)
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(Theme.muted)
                        .padding(.horizontal, 8)
                        .frame(minWidth: 48, minHeight: 48)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel("More for this season")
            }
            if open {
                ForEach(season.files) { file in
                    CardDivider(inset: 16)
                    EpisodeRow(file: file, play: { start(file, in: one) }, mark: { mark([file.id], done: !file.done) }, details: { pushed = file.item })
                }
            }
        }
        .background(Theme.card)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
    }

    // MARK: - What the page says, worked out apart from how it's drawn

    struct Season: Equatable {
        var number: Int
        var files: [LibFile]
    }

    /// Episodes by season, in the order the NAS gives them. Season 0 is the specials.
    nonisolated static func seasons(_ files: [LibFile]) -> [Season] {
        var seasons: [Season] = []
        for file in files {
            let number = file.season ?? 1
            if let at = seasons.firstIndex(where: { $0.number == number }) {
                seasons[at].files.append(file)
            } else {
                seasons.append(Season(number: number, files: [file]))
            }
        }
        return seasons
    }

    nonisolated static func seasonNote(count: Int, left: Int) -> String {
        let episodes = Upkeep.count(count, "episode", "episodes")
        if left == 0 { return episodes + " · watched" }
        return left < count ? episodes + " · \(left.formatted()) left" : episodes
    }

    /// How far into an episode, from 0 to 1, when it was left part-way.
    nonisolated static func share(of file: LibFile) -> Double? {
        guard let d = file.duration, d > 0, file.position > 0, !file.done else { return nil }
        return min(1, file.position / d)
    }

    /// The same for VoiceOver: the bar across an episode's picture, and the dimming of one that's
    /// been watched, are only there to be seen.
    nonisolated static func seenWords(_ file: LibFile) -> String {
        if file.done { return "Watched" }
        return share(of: file).map { "\(max(1, Int(($0 * 100).rounded())))% watched" } ?? ""
    }

    /// The file the big button starts: the one the NAS says is next, else the first.
    nonisolated static func next(in one: LibOne) -> LibFile? {
        one.files.first { $0.id == one.next } ?? one.files.first
    }

    /// What "From the start" starts, when there's a place to go back from: a film that's part
    /// watched, an audiobook that's been begun.
    nonisolated static func restart(in one: LibOne, tab: String) -> LibFile? {
        guard let next = next(in: one) else { return nil }
        let started = next.position > 0 && !next.done
        switch tab {
        case "movies": return started ? next : nil
        case "audiobooks": return started || one.files.contains(where: \.done) ? one.files.first : nil
        default: return nil
        }
    }

    /// What the big button says, as the web app's does: "Play", "Resume · 21 min left",
    /// "Resume S1 E2", "Carry on", "Carry on · 34%".
    nonisolated static func verb(for next: LibFile, in one: LibOne, tab: String) -> String {
        let started = next.position > 0 && !next.done
        switch tab {
        case "movies":
            guard started else { return "Play" }
            let left = next.duration.flatMap { Words.length($0 - next.position) }.map { "\($0) left" }
            return ["Resume", left].compactMap { $0 }.joined(separator: " · ")
        case "shows":
            return [started ? "Resume" : "Play", code(next)].compactMap { $0 }.joined(separator: " ")
        case "audiobooks":
            return started || one.files.contains(where: \.done) ? "Carry on" : "Listen"
        default:
            guard Reading.reads(next) else { return "Open" }
            return started ? "Carry on · \(Int((min(1, next.position) * 100).rounded()))%" : "Read"
        }
    }

    /// "S1 E2", or "Special 2" for an episode outside the seasons.
    nonisolated static func code(_ file: LibFile) -> String? {
        guard let episode = file.episode else { return nil }
        guard let season = file.season, season > 0 else { return "Special \(episode.formatted())" }
        return "S\(season) E\(episode.formatted())"
    }

    nonisolated static func markWords(all: Bool, tab: String) -> String {
        if all { return "Mark as not finished" }
        return tab == "movies" || tab == "shows" ? "Mark as watched" : "Mark as finished"
    }

    /// The small facts under the name, in the web app's order: its year, how much of it there is,
    /// how long it runs, its rating, the size of its picture. Its genres are chips of their own.
    nonisolated static func facts(_ one: LibOne, tab: String) -> [String] {
        var facts: [String] = []
        if let year = one.year { facts.append(String(year)) }
        let count = one.n ?? one.files.count
        if tab == "shows" {
            facts.append(Upkeep.count(count, "episode", "episodes"))
        } else if tab == "audiobooks", count > 1 {
            facts.append(Upkeep.count(count, "part", "parts"))
        }
        if tab != "shows", let length = Words.length(one.duration) { facts.append(length) }
        if let rating = one.rating, rating > 0 { facts.append("★ " + rating.formatted(.number.precision(.fractionLength(1)))) }
        if tab == "movies", let size = next(in: one)?.resolution?.nilIfEmpty { facts.append(size) }
        return facts
    }

    /// The same for VoiceOver, which reads a star as "black star".
    nonisolated static func spoken(_ facts: [String]) -> String {
        facts.map { $0.hasPrefix("★ ") ? "rated \($0.dropFirst(2)) out of 10" : $0 }.joined(separator: ", ")
    }

    nonisolated static func icon(for tab: String) -> String {
        switch tab {
        case "shows": "tv"
        case "books": "book"
        case "audiobooks": "headphones"
        default: "film"
        }
    }

    /// The title with a book of it read to a new place, as the NAS keeps one: a hair from the end
    /// it's finished, and a finished book has no place to go back to.
    nonisolated static func read(_ id: Int, to place: Bookmark.Place, in one: LibOne) -> LibOne {
        guard let n = one.files.firstIndex(where: { $0.id == id }) else { return one }
        var one = one
        one.files[n].done = place.share >= 0.995
        one.files[n].position = one.files[n].done ? 0 : place.share
        one.files[n].place = place.words
        return one
    }

    // MARK: - Doing it

    /// `at` is where to begin, in seconds; nil picks up where this person stopped.
    private func open(_ file: LibFile, in one: LibOne, at start: Double? = nil) {
        guard let c = session.client else { return }
        let from = start ?? (file.done ? 0 : file.position)
        switch ref.tab {
        case "movies", "shows":
            showing = Showing(what: .file(one.plays(file)), at: from)
        case "audiobooks":
            let music = MusicPlayer.shared
            // The part that's on carries on from where it is, which this page may not have heard yet
            if music.isBook, music.current?.id == file.id {
                if let start {
                    music.seek(to: start)
                } else if !music.isPlaying, Listening.further((0, file.position), than: (0, music.position)) {
                    music.seek(to: file.position)       // somebody has listened on in a browser since
                }
                music.resume()
                return
            }
            let items = one.files.map { f -> Item in
                var i = one.plays(f)
                i.kind = "audio"
                i.album = one.title
                i.artist = one.author
                i.length = f.duration.map(MusicPlayer.clock)
                return i
            }
            music.play(items, at: one.files.firstIndex(of: file) ?? 0, from: c, asBook: true, place: from)
        default:
            if Self.reads(file, limited: session.config?.me.isLimited == true) { reading = file } else { pushed = file.item }
        }
    }

    /// Whether a book opens in a reader here. The NAS doesn't draw a PDF's pages for an account that's
    /// kept to some folders (`limited`): there it opens as the file it is.
    nonisolated static func reads(_ file: LibFile, limited: Bool) -> Bool {
        Reading.reads(file) && !(limited && file.type == "pdf")
    }

    private func mark(_ ids: [Int], done: Bool) {
        Task {
            problem = await session.attempt { try await $0.markSeen(ids, done: done) }
            news += 1
            await load()
        }
    }

    /// Starts something from where it was left. Just after a film has closed this page may still
    /// hold the place from before, and a film started there is soon kept there: a tap then waits
    /// for the NAS to say where it really is.
    private func start(_ file: LibFile, in one: LibOne) {
        guard behind else { return open(file, in: one) }
        guard !asking else { return }
        asking = true
        Task {
            problem = await session.attempt { c in
                guard await session.isBack() else { throw APIError.unreachable("Your OneNAS isn't answering.") }
                self.one = .here(try await ask(c))
            }
            asking = false
            guard !behind, let now = self.one.value, let file = now.files.first(where: { $0.id == file.id }) else { return }
            open(file, in: now)
        }
    }

    /// A film has closed, and where it stopped is on its way to the NAS.
    private func watched() {
        news += 1
        behind = true
        Task { await load() }
    }

    /// A book has closed at a place. The page has it from the reader, at once: a tap before the NAS
    /// has answered would open the book where it was before, and that would then be kept.
    private func left(_ file: LibFile, at place: Bookmark.Place, kept: Bool) {
        news += 1
        if let now = one.value { one = .here(Self.read(file.id, to: place, in: now)) }
        // A NAS that hasn't heard of the place yet could only say the old one
        if kept { Task { await load() } }
    }

    /// What the NAS knows about this title now.
    private func ask(_ c: OneNASClient) async throws -> LibOne {
        let asked = news
        // The film's own word of where it stopped goes first, as in the web app
        if behind { try await Task.sleep(for: .milliseconds(250)) }
        let got = try await c.libraryOne(ref.tab, id: ref.id)
        try Task.checkCancellation()
        guard asked == news else { throw CancellationError() }
        behind = false
        return got
    }

    private func load() async {
        await session.load($one) { try await ask($0) }
        // One long file has its chapters inside it: what the NAS knows about playing it lists them
        if ref.tab == "audiobooks", chapters.isEmpty, let files = one.value?.files, files.count == 1, let c = session.client {
            chapters = (try? await c.playInfo(files[0].id))?.chapters ?? []
        }
    }
}

extension LibFile {
    /// The ending without its dot, in small letters: "epub"
    var type: String { item.type }
}

/// An episode in its season: a frame from it, its number and name, what happens, and whether it's been watched.
private struct EpisodeRow: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    var file: LibFile
    var play: () -> Void
    var mark: () -> Void
    var details: () -> Void

    var body: some View {
        // Big type gets the still above the words, as the cover at the top of the page is then
        let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
                                                  : AnyLayout(HStackLayout(alignment: .top, spacing: 12))
        HStack(alignment: .top, spacing: 4) {
            Button(action: play) {
                layout {
                    still
                    VStack(alignment: .leading, spacing: 3) {
                        Text(name).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(typeSize.isAccessibilitySize ? 4 : 2)
                        if let length = Words.length(file.duration) {
                            Text(length).font(.caption).foregroundStyle(Theme.muted)
                        }
                        if let text = file.overview?.nilIfEmpty {
                            Text(text).font(.footnote).foregroundStyle(Theme.muted).lineLimit(3).padding(.top, 1)
                        }
                    }
                    // Under the still they'd share the row's height with it, and lose lines to it
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(LibraryOneView.seenWords(file))
            .accessibilityHint("Plays")
            Button(action: mark) {
                Image(systemName: file.done ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(file.done ? Theme.shared.accent : Theme.muted.opacity(0.7))
                    .padding(.horizontal, 6)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(file.done ? "Mark as not watched" : "Mark as watched")
        }
        .padding(.leading, 16)
        .padding(.trailing, 4)
        .padding(.vertical, 12)
        .contextMenu {
            Button("Play", systemImage: "play", action: play)
            Button(file.done ? "Mark as not watched" : "Mark as watched", systemImage: file.done ? "arrow.uturn.backward" : "checkmark.circle", action: mark)
            Button("Details", systemImage: "info.circle", action: details)
        }
    }

    private var name: String {
        (file.episode.map { "\($0.formatted()). " } ?? "") + file.title
    }

    private var still: some View {
        let shape = RoundedRectangle(cornerRadius: 8, style: .continuous), width: CGFloat = 112
        return Color.clear
            .aspectRatio(16 / 9, contentMode: .fit)
            // The still is a picture from the episode itself: it's the file that's marked, not a cover
            .overlay { LibCover(url: session.client?.thumbURL(file.id), icon: "film", big: false, sensitive: file.sensitive, size: width * 9 / 16) }
            .overlay(alignment: .bottomLeading) {
                Image(systemName: "play.fill").font(.caption2).foregroundStyle(.white).padding(5)
                    .background(.black.opacity(0.55), in: Circle()).padding(5)
            }
            .overlay(alignment: .bottom) {
                if let share = LibraryOneView.share(of: file) { Meter(share: share, warns: false).padding(.horizontal, 5).padding(.bottom, 4) }
            }
            .frame(width: width)
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
            // Watched is quieter, as the web app dims it
            .opacity(file.done ? 0.55 : 1)
            .accessibilityHidden(true)
    }
}

/// A part of an audiobook: its number, its name, and how much of it is left.
private struct PartRow: View {
    var number: Int
    var file: LibFile

    var body: some View {
        LineRow(lead: "\(number)", title: file.title, note: note, done: file.done)
    }

    private var note: String {
        if let d = file.duration, file.position > 0, !file.done, d > file.position {
            return Words.length(d - file.position).map { "\($0) left" } ?? ""
        }
        return Words.length(file.duration) ?? ""
    }
}

/// A line on a card that starts something: a number, a name, and a fact at the far end.
private struct LineRow: View {
    var lead: String?
    var title: String
    var note: String
    var done = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            if let lead {
                Text(lead).font(.subheadline.monospacedDigit()).foregroundStyle(Theme.muted).frame(minWidth: 20, alignment: .leading)
            }
            NameAndAmount(spacing: 10) {
                Text(title).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
            } amount: {
                if !note.isEmpty { Text(note).font(.footnote.monospacedDigit()).foregroundStyle(Theme.muted) }
            }
            if done {
                Image(systemName: "checkmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.shared.accent).accessibilityLabel("Finished")
            }
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
}
