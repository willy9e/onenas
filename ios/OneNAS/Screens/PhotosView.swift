import SwiftUI

/// A photo or video in the grid, from Immich or from the NAS's own folders.
struct Shot: Identifiable, Hashable {
    /// Where it lives, which decides what can be asked about it and done to it.
    enum Home: Hashable {
        case immich(String)
        case nas(Int)
    }

    var id: String
    var home: Home
    var name: String
    var taken: Date?
    /// That's the day its file has. When it was taken can be another day: see `LivePlayer.learn`.
    var hasFileDay = false
    var isVideo: Bool
    var length: String?
    var thumb: URL
    var big: URL
    var play: Playable?
    /// The NAS found nudity or sex in it, or someone marked it so.
    var sensitive = false
    /// A Live Photo: Immich's id for its short clip.
    var live: String?
    /// The same for one in the NAS's own folders: the number of the short video beside it. An older NAS says it
    /// only on the photo's own page: see `LivePlayer.learn`.
    var liveFile: Int?
    /// The same for two copies of one picture, so a copy shows once.
    var checksum: String?
    /// Its page in Immich.
    var link: URL?
    var place: String?
    var people: [String] = []
    var camera: String?
    var lens: String?
    var settings: String?
    /// What's in the picture, in a sentence the NAS wrote.
    var caption: String?
    var dims: String?
    var bytes: Int64?
    /// On the NAS: the file itself, for its own page.
    var file: Item?
    /// In an album that somebody else shared: what it's played through, in place of `play`.
    var inAlbum: AlbumFile?

    /// A Live Photo, as far as the list it came in says.
    var isLive: Bool { live != nil || liveFile != nil }

    /// `play` with the mark the video has now: it may have been marked sensitive since the list came.
    var film: Playable? {
        switch play {
        case .file(var item):
            item.sensitive = sensitive
            return .file(item)
        case .immich(let id, let name, _): return .immich(id: id, name: name, sensitive: sensitive)
        case nil: return nil
        }
    }

    /// The file on the NAS, and where it is when only the NAS's own answer about it says so: one that Ask
    /// found comes without that.
    func file(knowing extra: PhotoFacts?) -> Item? {
        guard var file else { return nil }
        if file.path.isEmpty, let path = extra?.path { file.path = path }
        return file
    }

    /// Immich writes when a photo was taken as the clock on the wall there read, sometimes with a
    /// zone on the end that isn't the photo's. As the web app does: read the clock, drop the zone.
    static func wallClock(_ text: String?) -> Date? {
        guard var clock = text, !clock.isEmpty else { return nil }
        if clock.hasSuffix("Z") {
            clock.removeLast()
        } else if let zone = clock.range(of: #"[+-]\d\d:\d\d$"#, options: .regularExpression) {
            clock.removeSubrange(zone)
        }
        return Dates.parse(clock)
    }

    /// A screenshot, by the web's rule for a name: for accounts that keep those out of Photos.
    static func isScreenshot(_ name: String?) -> Bool {
        let name = (name ?? "").lowercased()
        return name.hasPrefix("screenshot") || name.hasPrefix("screen shot") || name.hasPrefix("scr_") || name.contains("_screenshot")
    }

    /// An address a browser can open. The NAS sends one without a host when it hasn't been told Immich's.
    static func link(_ text: String?) -> URL? {
        guard let text, let url = URL(string: text), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https", url.host?.isEmpty == false else { return nil }
        return url
    }
}

/// The shots under one heading of the timeline.
struct ShotGroup: Identifiable, Hashable {
    /// Its place in the timeline.
    var id: Int
    /// The same for every moment under the heading: see `PhotosView.Grouping.key`.
    var key: Int
    var title: String
    var shots: [Shot]
}

extension OneNASClient {
    func shot(_ p: Photo) -> Shot {
        var s = Shot(id: "i\(p.id)", home: .immich(p.id), name: p.name ?? "", taken: Shot.wallClock(p.taken), isVideo: p.isVideo, length: p.duration,
                     thumb: immichThumbURL(p.id, preview: false, video: p.isVideo), big: immichThumbURL(p.id, preview: true, video: p.isVideo),
                     play: p.isVideo ? .immich(id: p.id, name: p.name ?? "") : nil)
        s.sensitive = p.sensitive == true
        s.live = p.isVideo ? nil : p.live
        s.checksum = p.checksum
        s.link = Shot.link(p.url)
        s.place = p.place
        s.people = p.people ?? []
        s.camera = p.camera
        s.lens = p.lens
        s.settings = p.settings
        s.caption = p.caption
        s.dims = p.dims
        s.bytes = p.bytes
        return s
    }

    func shot(_ p: NasPhoto) -> Shot {
        let video = p.kind == "video"
        let file = Item(id: p.id, path: p.path, name: p.name, kind: p.kind, size: p.size)
        var s = Shot(id: "n\(p.id)", home: .nas(p.id), name: p.name, taken: p.taken, isVideo: video, length: nil,
                     thumb: thumbURL(p.id), big: thumbURL(p.id, large: true), play: video ? .file(file) : nil)
        s.sensitive = p.sensitive == true
        s.liveFile = video ? nil : p.liveId
        s.bytes = p.size
        s.file = file
        return s
    }

    /// A photo or video that came as a file: one the NAS's own search found, or one in an album.
    func shot(_ item: Item) -> Shot {
        let video = item.kind == "video"
        var s = Shot(id: "n\(item.id)", home: .nas(item.id), name: item.name, taken: item.mtime, isVideo: video, length: nil,
                     thumb: thumbURL(item.id, changed: item.mtime), big: thumbURL(item.id, large: true, changed: item.mtime),
                     play: video ? .file(item) : nil)
        s.sensitive = item.sensitive == true
        s.liveFile = video ? nil : item.liveId
        s.bytes = item.size
        s.file = item
        s.hasFileDay = true
        return s
    }

    /// One that Ask found. It comes without its folder and its day: its details ask for them.
    func shot(_ p: Asking.Picture) -> Shot {
        var s = shot(Item(id: p.id, path: "", name: p.name, ext: Upkeep.ending(p.name), kind: p.kind))
        s.sensitive = p.sensitive == true
        return s
    }

    /// A page of what Photos shows, newest first, and the page after it: from Immich or from the NAS's
    /// own folders, as this account's options have it. Nothing when it's to be Immich and there is none.
    func shots(_ feed: PhotoFeed, page: Int = 1) async throws -> (shots: [Shot], next: Int?) {
        guard feed.nas || feed.immich else { return ([], nil) }
        if feed.nas {
            let p = try await nasPhotos(page: page, kind: feed.kind, screenshots: feed.screenshots, exclude: feed.exclude)
            return (p.items.map { shot($0) }, p.next)
        }
        let p = try await photoTimeline(page: page, kind: feed.kind)
        if let e = p.error, p.items.isEmpty { throw APIError.server(status: 502, message: e) }
        return (p.items.filter { feed.screenshots || !Shot.isScreenshot($0.name) }.map { shot($0) }, p.next)
    }
}

/// Every photo and video, newest first, under the day, month or year it was taken: the web app's
/// Photos page. They come from Immich when the NAS has it, else (or when chosen) from the NAS's own
/// folders. A picture the NAS marked sensitive is blurred until tapped, shown or left out, as the
/// account chose.
struct PhotosView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @State private var shots: [Shot] = []
    @State private var groups: [ShotGroup] = []
    /// Every shot's id and checksum so far, so the same picture isn't shown twice.
    @State private var seen: Set<String> = []
    @State private var next: Int? = 1
    /// Goes up each time the timeline starts over, so an answer meant for the old one is dropped.
    @State private var round = 0
    /// The round a page is being fetched for, so two aren't asked for at once.
    @State private var inFlight: Int?
    /// The end of what's loaded is on the screen or close under it: time for the next page.
    @State private var nearEnd = true
    @State private var problem: String?
    @State private var text = ""
    @State private var found: [Shot]?
    @State private var searching = false
    /// Goes up with each search, and when one is left: an answer to an earlier asking is dropped.
    @State private var searchRound = 0
    /// Why a search couldn't be made, when it couldn't: said in place of "nothing matched".
    @State private var searchNote: String?
    @State private var viewing: Viewing?
    /// The timeline was to be read again while a picture was open: it is once that's closed.
    @State private var owed = false
    /// What was searched for is to be looked for again: see `catchUp`.
    @State private var searchOwed = false
    /// Something was done with pictures here, and what became of them isn't known: when the timeline is
    /// next read, none of it is kept.
    @State private var stale = false
    @State private var picks = Picks()
    @State private var deeds = ShotDeeds()
    /// How often the page was pulled down to refresh.
    @State private var pulls = 0
    /// What's picked at the top of the page: "photos", "videos", or "" for both. Nil until something is.
    @State private var picked: String?
    /// Sensitive pictures that were tapped to show. They stay shown until the page is refreshed.
    @State private var shown: Set<String> = []
    @State private var width: CGFloat = 0
    @State private var pushed: Item?
    @AccountOption("photos.group") private var grouping: Grouping
    @AccountOption("photos.source") private var source: String
    @AccountOption("photos.sensitive") private var sensitive: SensitiveMode
    /// This iPhone's own, as the web keeps one in each browser: what the account has is a size for a
    /// computer's screen.
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    /// The picture the viewer was opened on.
    struct Viewing: Identifiable {
        var id: String
        /// Opened from what a search found: that's what swiping moves through.
        var searching = false
    }

    /// What the timeline's headings go by: the web's "Group by".
    enum Grouping: String, CaseIterable, Identifiable, OptionValue {
        case day, month, year

        var id: String { rawValue }
        var title: String { rawValue.capitalized }

        /// The same number for every moment that goes under one heading. A picture with no date is 0.
        func key(for date: Date?, calendar: Calendar = .current) -> Int {
            guard let date else { return 0 }
            let parts = calendar.dateComponents([.year, .month, .day], from: date)
            let year = (parts.year ?? 0) * 10_000
            switch self {
            case .year: return year
            case .month: return year + (parts.month ?? 0) * 100
            case .day: return year + (parts.month ?? 0) * 100 + (parts.day ?? 0)
            }
        }

        /// The heading itself, as the web writes it: "2026", "December 2026", "Sat, December 19, 2026".
        func heading(for date: Date?) -> String {
            guard let date else { return "Undated" }
            switch self {
            case .year: return date.formatted(.dateTime.year())
            case .month: return date.formatted(.dateTime.month(.wide).year())
            case .day: return date.formatted(.dateTime.weekday(.abbreviated).month(.wide).day().year())
            }
        }
    }

    private var config: ServerConfig? { session.config }
    /// Everything the timeline is asked for with. When any of it changes, the timeline starts over.
    private var feed: PhotoFeed { PhotoFeed(config, kind: kind) }
    private var immich: Bool { feed.immich }
    private var nas: Bool { feed.nas }
    private var mode: SensitiveMode { config?.sensitiveMode ?? .blur }
    /// The NAS's owner has photos and videos on one page, to be told apart with All, Photos and
    /// Videos. Otherwise (the NAS's way until told) the web gives each a tab of its own. An older
    /// NAS doesn't say: then both together, as this page always had them.
    private var together: Bool { config?.mediaTabs != "separate" }
    /// The web's "kind": "photos", "videos", or "" for both, which is only on offer when they're together.
    private var kind: String {
        let chosen = picked ?? ""
        return chosen.isEmpty && !together ? "photos" : chosen
    }
    private var tile: PhotoTile.Size { .nearest(tileChoice) }
    private var showsLive: Bool { config?.showsLivePhotos ?? true }
    private var canSearch: Bool { nas ? config?.pictures == true : immich }
    private var what: String { kind == "videos" ? "videos" : kind == "photos" ? "photos" : "photos and videos" }
    private var columns: [GridItem] { PhotoTile.columns(tile, in: width) }

    /// The timeline, as a page that's here or isn't. Once some of it is, it stays: how it goes with
    /// the next page is said under it.
    private var first: Loaded<Void> {
        if !shots.isEmpty || next == nil { return .here(()) }
        return problem.map { .failed($0) } ?? .waiting
    }

    /// Time for the next page: the end of the timeline is near, and the last asking didn't fail.
    /// After one that did, it's "Try again" that asks, not every turn of the scrolling.
    private var wantsMore: Bool { nearEnd && found == nil && problem == nil }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                head
                // It stays where it is while pictures are being picked, or they'd all move up under the finger
                if nas, config?.me.owner == true { PictureSearchNote(pulls: pulls).disabled(picks.on) }
                if let found { results(found) } else { timeline }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 28)
            .frame(maxWidth: 1180)
            .frame(maxWidth: .infinity)
        }
        // The next page is asked for a screen or so before the end is reached, as the web does it.
        // Asked for from here, and not from a spinner at the foot of the grid, it doesn't matter
        // when the grid makes or drops its last row.
        .onScrollGeometryChange(for: Bool.self) { $0.contentSize.height - $0.visibleRect.maxY < 1200 } action: { _, near in nearEnd = near }
        .task(id: [round, next ?? 0, wantsMore ? 1 : 0]) {
            // Asked for on its own, so a page on its way is let arrive when this is called off (the
            // end of the grid scrolled away again). Called off half way, it could leave the next
            // asking waiting on a page that never came.
            if wantsMore { Task { await more() } }
        }
        // Inside all that opens over the page: around it, a sheet that's up would be made anew when a
        // folding iPhone is opened
        .modifier(PhotoSearchBox(on: canSearch, text: $text, prompt: nas ? "Dog on the beach, red car at night…" : "Beach, birthday, a person's name…"))
        .background(Theme.bg.ignoresSafeArea())
        .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
        .shotDesk(deeds, $picks, of: onPage, heard)
        .navigationTitle(picks.on ? picks.title(kind == "videos" ? "videos" : "photos") : "Photos")
        .toolbar {
            if picks.on {
                PicksTools(picks: $picks, all: onPage.map(\.id))
            } else {
                ToolbarItem(placement: .topBarTrailing) { options }
            }
        }
        .onSubmit(of: .search) {
            picks.stop()
            Task { await search() }
        }
        .onChange(of: text) { _, now in if now.isEmpty { endSearch() } }
        .onChange(of: feed) {
            // What this account hides from now on goes at once, not when the NAS has answered
            found?.removeAll { mode.leavesOut($0.sensitive) }
            reload()
            // What a search found answers the page as it was: it's asked again as the page is now
            if found != nil, canSearch { Task { await search() } }
        }
        // The search box comes or goes with what can be searched (see `PhotoSearchBox`), and the
        // page under it is made again, at its top. So the timeline starts again too, and without
        // the box what was typed there and what that found go with it.
        .onChange(of: canSearch) { _, can in
            if !can { text = "" }
            reload()
        }
        .onChange(of: grouping) { groups = Self.grouped(shots, by: grouping) }
        .pulledDown { await refresh() }
        // Come back to, from another tab or a file's page, and when the app looks afresh. The first
        // time there's nothing here yet, and the end of it asks (above).
        .task { if first.value != nil { await renew() } }
        .catchesUp { await catchUp() }
        .fullScreenCover(item: $viewing, onDismiss: { if owed || searchOwed { Task { await catchUp() } } }) { v in
            PhotoViewer(shots: v.searching ? found ?? [] : shots, start: v.id, mode: mode, shown: $shown, showsLive: showsLive,
                        onNearEnd: { if !v.searching { Task { await more() } } },
                        onMark: session.canEdit ? { await mark($0, sensitive: $1) } : nil,
                        onFile: { leave(for: $0) },
                        onNews: heardInViewer)
        }
        .opens($pushed) { Route.item($0) }
    }

    // ---------------------------------------------------------------- the page

    /// The page's choices, as the web's options for Photos: the account's, but for the tiles' size.
    private var options: some View {
        Menu {
            Section {
                Button("Select", systemImage: "checkmark.circle") { picks.start() }
                    .disabled(onPage.isEmpty)
            }
            Picker("Group by", selection: $grouping) {
                ForEach(Grouping.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.menu)
            Picker("Tile size", selection: Binding(get: { tile }, set: { tileChoice = $0.rawValue })) {
                ForEach(PhotoTile.Size.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.menu)
            if immich || source == "immich" {
                Picker("Show photos from", selection: $source) {
                    Text("Immich, or the NAS's folders without it").tag("both")
                    Text("Immich").tag("immich")
                    Text("The NAS's own folders").tag("nas")
                }
                .pickerStyle(.menu)
            }
            // An older NAS has no such choice to change
            if config?.ui != nil {
                let locked = config?.sensitiveIsLocked == true
                Section {
                    Picker("Photos with nudity or sexual content", selection: $sensitive) {
                        ForEach(SensitiveMode.allCases) { Text($0.title).tag($0) }
                    }
                    .pickerStyle(.menu)
                    .disabled(locked)
                    Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("photos")) }
                } header: {
                    if locked { Text("The owner set this for your account") }
                }
            }
        } label: {
            Label("View", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("photoOptions")
    }

    /// The top of the page. On the web, Photos and Videos are two tabs, or one tab with this same
    /// switch between All, Photos and Videos, as the NAS's owner set it up. Here they're one page
    /// either way, so the two tabs are the switch's two halves.
    private var head: some View {
        VStack(alignment: .leading, spacing: 10) {
            Picker("Show", selection: Binding(get: { kind }, set: { picked = $0 })) {
                if together { Text("All").tag("") }
                Text("Photos").tag("photos")
                Text("Videos").tag("videos")
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: together ? 520 : 440)          // as wide as the photos on a phone held upright
            .disabled(picks.on)
            .accessibilityIdentifier("photoKind")
            if nas, !canSearch {
                Text("Photos and videos in the NAS's folders").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        .padding(.bottom, 2)
    }

    private var timeline: some View {
        LoadedPart(state: first, retry: more) { _ in
            LazyVGrid(columns: columns, spacing: PhotoTile.gap, pinnedViews: .sectionHeaders) {
                ForEach(groups) { group in
                    Section {
                        ForEach(group.shots) { cell($0) }
                    } header: {
                        heading(group)
                    }
                }
            }
            foot
        }
    }

    /// Under what's loaded: that more is on its way, why it couldn't be had, or that there's nothing.
    @ViewBuilder private var foot: some View {
        if let problem {
            EmptyNote(icon: "wifi.exclamationmark", title: "Couldn't load more \(what)",
                      text: session.away ? "Your OneNAS isn't answering. This loads by itself when it's back." : problem) {
                PagingButton(title: "Try again", busy: inFlight == round) { Task { await more() } }
            }
            .whenBack { Task { await more() } }
        } else if next != nil {
            ProgressView().frame(maxWidth: .infinity).padding(30)
        } else if shots.isEmpty {
            nothing.padding(.horizontal, 16).padding(.top, 12)
        }
    }

    /// What a search found: one grid, best match first, with no dates between.
    @ViewBuilder private func results(_ list: [Shot]) -> some View {
        HStack(spacing: 10) {
            if searching { ProgressView() }
            Spacer(minLength: 0)
            BackToTimeline {
                text = ""
                endSearch()
            }
        }
        // The room its words have to be tapped in, and none of it on the first row of pictures
        .padding(.top, 10)
        .padding(.bottom, 12)
        if list.isEmpty, !searching {
            Group {
                if let searchNote {
                    EmptyNote(icon: "wifi.exclamationmark", title: "Couldn't search", text: searchNote)
                        .whenBack { Task { await search() } }
                } else if nas {
                    EmptyNote(icon: "magnifyingglass", title: "No \(what) look like that", text: "Try simpler words, like the main thing in the picture.")
                } else {
                    EmptyNote(icon: "magnifyingglass", title: "No \(what) matched")
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 12)
        }
        LazyVGrid(columns: columns, spacing: PhotoTile.gap) {
            ForEach(list) { cell($0, searching: true) }
        }
    }

    /// A day, month or year over its pictures. It stays at the top while they scroll under it, so
    /// it's as wide as the grid and the page's own color. While pictures are being picked it picks all
    /// of its own at once.
    @ViewBuilder private func heading(_ group: ShotGroup) -> some View {
        let words = Text(group.title)
            .font(.headline)
            .foregroundStyle(Theme.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 14)
            .padding(.bottom, 7)
        if picks.on {
            let all = group.shots.map(\.id), mark = picks.mark(all)
            Button { picks.tap(all) } label: {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    words
                    PickMark(picked: mark).padding(.trailing, 6)
                }
                .background(Theme.bg)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(group.title)
            .accessibilityValue(mark == .some ? "Some selected" : "")
            .accessibilityHint("Selects everything under it")
            .accessibilityAddTraits(mark == .yes ? [.isHeader, .isSelected] : .isHeader)
        } else {
            words
                .background(Theme.bg)
                .accessibilityAddTraits(.isHeader)
        }
    }

    private func cell(_ shot: Shot, searching: Bool = false) -> some View {
        let veiled = isVeiled(shot), lives = shot.isLive && showsLive
        return Button {
            if picks.on {
                picks.tap(shot.id)
            } else if veiled {
                // As on the web: the first tap shows a blurred picture, the next one opens it
                withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(shot.id) }
            } else {
                viewing = Viewing(id: shot.id, searching: searching)
            }
        } label: {
            // The mark that it's picked goes where the one for a Live Photo is
            PhotoTile(url: shot.thumb, video: shot.isVideo, length: shot.length, live: lives && !picks.on, veiled: veiled, tapShows: !picks.on)
        }
        .buttonStyle(.plain)
        .pickable(picks, shot.id, away: ShotDeeds.isAway(shot, on: session.client))
        .accessibilityLabel(PhotoTile.spoken(video: shot.isVideo, length: shot.length, live: lives, veiled: veiled, shot.taken?.asMoment))
        .accessibilityHint(veiled && !picks.on ? "Shows it" : "")
        .heldForMenu(shot, veiled: veiled, $picks, deeds, session, open: { pushed = $0 }, tell: heard)
    }

    private func isVeiled(_ shot: Shot) -> Bool { mode.veils(shot.sensitive, tapped: shown.contains(shot.id)) }

    /// What can be picked: all that's loaded of the timeline, or what a search found.
    private var onPage: [Shot] { found ?? shots }

    /// What the page says when there's nothing to show, in the web's words for each case.
    @ViewBuilder private var nothing: some View {
        if !nas, !immich {
            EmptyNote(icon: "photo.on.rectangle", title: "Immich isn't connected",
                      text: "The NAS's owner can connect it. Until then, the pictures in the NAS's own folders can be shown.") {
                Button("Show the NAS's own folders") { source = "nas" }.buttonStyle(.quiet)
                if config?.me.owner == true { TextLink("Connect Immich", to: .setting("immich")) }
            }
        } else if nas {
            EmptyNote(icon: "photo.on.rectangle", title: "No \(what) found", text: "Pictures and videos in the NAS's folders show up here.")
        } else {
            EmptyNote(icon: "photo.on.rectangle", title: "No \(what) yet", text: "Has Immich finished scanning your library?")
        }
    }

    // ---------------------------------------------------------------- fetching

    /// Shots under the day, month or year each was taken, in the order they came. More can be put
    /// onto what's grouped already: a page that carries a month on joins it.
    nonisolated static func grouped(_ shots: [Shot], by grouping: Grouping, onto before: [ShotGroup] = [], calendar: Calendar = .current) -> [ShotGroup] {
        var out = before
        for shot in shots {
            let key = grouping.key(for: shot.taken, calendar: calendar)
            if let last = out.indices.last, out[last].key == key {
                out[last].shots.append(shot)
            } else {
                out.append(ShotGroup(id: out.count, key: key, title: grouping.heading(for: shot.taken), shots: [shot]))
            }
        }
        return out
    }

    /// The next page of the timeline. Asked for when the end of what's loaded nears the screen, and
    /// by the viewer when it's swiped near the last picture there is so far.
    private func more() async {
        let mine = round
        guard inFlight != mine, next != nil else { return }
        inFlight = mine
        defer { if inFlight == mine { inFlight = nil } }
        // After the NAS went quiet the page doesn't sit out a whole request to learn that it still
        // is: it asks first, for a few seconds, as every other screen does
        guard await session.isBack() else {
            if mine == round { problem = "Your OneNAS isn't answering." }
            return
        }
        // Read now and not before: with the NAS can come what this account's options are
        let feed = feed
        guard mine == round, var page = next, let c = session.client else { return }
        do {
            let got = try await deeds.latest {
                // Something trashed meanwhile has moved it: see `next(_:without:)`
                page = next ?? page
                return try await c.shots(feed, page: page)
            }
            guard mine == round else { return }
            let new = Self.fresh(got.shots, seen: &seen, mode: mode)
            shots += new
            groups = Self.grouped(new, by: grouping, onto: groups)
            // The NAS says whether there's more, as the web takes it: a page can come with nothing
            // to show (all of it left out, by Immich or by this account's options) and still have
            // more after it. A next page that isn't further on would go round for ever: that's the end.
            next = got.next.flatMap { $0 > page ? $0 : nil }
            problem = nil
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch is CancellationError {
        } catch {
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            // The page is still the one to ask for: "Try again" goes on from here, not from the top
            guard mine == round else { return }
            problem = error.localizedDescription
        }
    }

    /// Of a page's shots, those that aren't in the timeline yet: the same photo twice (a repeat across
    /// pages, or an exact copy in Immich) shows once, as on the web. The NAS leaves out what an account
    /// hides, and one that slipped through is left out here.
    nonisolated static func fresh(_ page: [Shot], seen: inout Set<String>, mode: SensitiveMode) -> [Shot] {
        var out: [Shot] = []
        for shot in page where !mode.leavesOut(shot.sensitive) {
            let copy = shot.checksum ?? shot.id
            guard !seen.contains(shot.id), !seen.contains(copy) else { continue }
            seen.insert(shot.id)
            seen.insert(copy)
            out.append(shot)
        }
        return out
    }

    /// Reads the top of the timeline again, for what's new. When that's nothing the page stays exactly
    /// as it is, at the place it was scrolled to. What's here also stays when the NAS doesn't answer:
    /// the strip above the tab bar then says that it's from before. `over` keeps none of the pages under
    /// the first, as loading the page again in a browser would.
    private func renew(over: Bool = false) async {
        guard first.value != nil else { return await more() }
        // Pictures aren't moved about under the one that's open
        guard viewing == nil else { return owed = true }
        owed = false
        let mine = round, over = over || stale
        await session.load(.constant(.here(()))) { c in
            let got = try await deeds.latest { try await c.shots(feed) }
            try Task.checkCancellation()
            guard mine == round else { return }
            guard viewing == nil else { return owed = true }
            if over { stale = false }
            let rest = over || got.next == nil ? [] : Self.rest(of: shots, under: got.shots)
            var had = Set<String>()
            let all = Self.fresh(got.shots + rest, seen: &had, mode: mode)
            let same = all.map(\.id) == shots.map(\.id)
            if rest.isEmpty {
                next = got.next
            } else if !same {
                // Something went from the top, maybe, and what was on the next page moved up onto the
                // one before it. So that's asked for once more, and what's here already isn't put in twice.
                next = next.map { max(2, $0 - 1) }
            }
            if !same {
                round += 1
                problem = nil
            }
            // The same pictures can have been marked, or read, since
            guard all != shots else { return }
            shots = all
            seen = had
            groups = Self.grouped(all, by: grouping)
            if found == nil { picks.keep(only: all.lazy.map(\.id)) }
        }
    }

    /// Reads again what had to wait for the NAS to be back, or for the viewer to close.
    private func catchUp() async {
        await renew()
        if searchOwed, found != nil, viewing == nil, !session.away { await search() }
    }

    /// What stays of a timeline under its first page once that has been read again: all that came
    /// after the last of the page's shots. Nothing when the two have too little in common to say where
    /// the one goes on in the other. The timeline then starts over from the page.
    nonisolated static func rest(of old: [Shot], under page: [Shot]) -> ArraySlice<Shot> {
        let places = Dictionary(old.enumerated().map { ($1.id, $0) }, uniquingKeysWith: { first, _ in first })
        let known = page.compactMap { places[$0.id] }
        guard let last = known.last, zip(known, known.dropFirst()).allSatisfy({ $0 < $1 }), last < page.count * 2 else { return [] }
        return old[(last + 1)...]
    }

    /// Starts the timeline over. The first page is then asked for like any other.
    private func reload() {
        round += 1
        viewing = nil           // the picture that's open goes with the rest
        picks.stop()
        stale = false
        problem = nil
        shots = []
        groups = []
        seen = []
        shown = []
        next = 1
        // With nothing loaded, the end is on the screen. Said here, and not left to the scrolling
        // to report: that tells of a change, and to a page just made nothing has changed yet.
        nearEnd = true
    }

    /// Pulled down to refresh: what's shown is looked for or read again, and what was tapped to show is
    /// blurred again.
    private func refresh() async {
        shown = []
        pulls += 1
        // While pictures are being picked, those further down stay: they may be among them
        if found != nil { await search() } else { await renew(over: !picks.on) }
    }

    private func search() async {
        let asked = text.trimmingCharacters(in: .whitespaces)
        guard !asked.isEmpty, let c = session.client else { return }
        searchRound += 1
        let mine = searchRound
        searchOwed = false
        searching = true
        found = found ?? []
        searchNote = nil
        // An answer that comes after a newer asking leaves that one's spinner turning
        defer { if mine == searchRound { searching = false } }
        // After it went quiet nothing sits out a whole request to learn that it still is
        guard await session.isBack() else {
            if mine == searchRound, !Task.isCancelled { found = []; searchNote = "Your OneNAS isn't answering." }
            return
        }
        do {
            let (hits, note) = try await deeds.latest { () -> ([Shot], String?) in
                if nas { return (try await c.pictureSearch(asked, kind: kind).items.map { c.shot($0) }, nil) }
                let r = try await c.photoSearch(asked, kind: kind), screenshots = feed.screenshots
                return (r.results.filter { screenshots || !Shot.isScreenshot($0.name) }.map { c.shot($0) }, r.error)
            }
            // Something else has been asked for since: this answer is to an old question
            guard mine == searchRound else { return }
            var had = Set<String>()
            found = Self.fresh(hits, seen: &had, mode: mode)
            picks.keep(only: had)
            searchNote = note
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch is CancellationError {
        } catch {
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            // What an earlier search found isn't the answer to this one
            guard mine == searchRound else { return }
            found = []
            searchNote = error.localizedDescription
        }
    }

    /// Back to the timeline: the search box was emptied, or left. An answer still on its way is
    /// for nobody now.
    private func endSearch() {
        searchRound += 1
        searchOwed = false
        searching = false
        searchNote = nil
        // What's picked in the timeline stays when a word is only typed and taken back
        if found != nil { picks.stop() }
        found = nil
    }

    // ---------------------------------------------------------------- what's done with pictures

    /// Tells the NAS a picture is sensitive, or isn't, and has the page show it that way at once.
    /// Gives back what went wrong, if anything did.
    private func mark(_ shot: Shot, sensitive on: Bool) async -> String? {
        if let failed = await session.attempt({ try await $0.mark(shot, sensitive: on) }) { return failed }
        // Hidden means gone: from the timeline, and from in front of whoever just marked it
        if mode.leavesOut(on) { viewing = nil }
        heard(ShotDeeds.News(what: .marked(on), ids: [shot.id]))
        return nil
    }

    /// Something was done with pictures, and the page shows it at once.
    private func heard(_ news: ShotDeeds.News) {
        deeds.noted()
        if news.isGone(mode) { return drop(news.ids) }
        switch news.what {
        case .marked(let on):
            if on { shown.subtract(news.ids) }
            change(news.ids) { $0.sensitive = on }
        case .moved(let folder): change(news.ids) { $0.move(to: folder) }
        case .partly, .unsure:
            stale = true
            Task {
                // What was found waits for a NAS that's gone quiet, and isn't changed under a picture that's open
                searchOwed = found != nil
                await catchUp()
            }
        case .gone, .changed, .cover: break
        }
    }

    /// The same from the viewer. When it closes, with the last picture it had, what was done with that is
    /// said here.
    private func heardInViewer(_ news: ShotDeeds.News) {
        if news.closes {
            viewing = nil
            deeds.said = news.said
        }
        heard(news)
    }

    private func change(_ ids: Set<String>, _ change: (inout Shot) -> Void) {
        shots.change(ids, change)
        found?.change(ids, change)
        groups = Self.grouped(shots, by: grouping)
    }

    private func drop(_ ids: Set<String>) {
        let before = shots.count
        withAnimation(.easeOut(duration: 0.2)) {
            shots.removeAll { ids.contains($0.id) }
            found?.removeAll { ids.contains($0.id) }
            groups = Self.grouped(shots, by: grouping)
        }
        next = next.map { Self.next($0, without: before - shots.count) }
    }

    /// The page to ask for next, once so many of those that came are gone: as many have moved up onto the
    /// pages before it, which the NAS sends 120 at a time, and would never be seen. What's here already
    /// isn't put in twice.
    nonisolated static func next(_ page: Int, without gone: Int) -> Int { max(1, page - (gone + 119) / 120) }

    /// From the viewer to a file's own page: the viewer closes, and the page is there under it.
    private func leave(for file: Item) {
        viewing = nil
        pushed = file
    }
}

/// Searching photos by what's in them is Immich's doing, or the NAS's own once its owner has
/// turned that on: the box is there only when one of them can answer.
private struct PhotoSearchBox: ViewModifier {
    var on: Bool
    @Binding var text: String
    var prompt: String

    func body(content: Content) -> some View {
        if on {
            content.searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: prompt)
                // What a search found can be picked too: the way to that is in the bar over the box
                .searchPresentationToolbarBehavior(.avoidHidingContent)
        } else {
            content
        }
    }
}

/// The way out of what a search found, in the web's words. It puts the search box away as well.
private struct BackToTimeline: View {
    @Environment(\.dismissSearch) private var dismissSearch
    var clear: () -> Void

    var body: some View {
        TextButton("Back to timeline") {
            clear()
            dismissSearch()
        }
    }
}

/// One photo at a time, swiping between them. Always on black, as the web's own viewer is,
/// whichever of dark and light the app is in.
struct PhotoViewer: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var shots: [Shot]
    var start: String
    /// What this account wants done with sensitive pictures.
    var mode: SensitiveMode
    /// The sensitive pictures tapped to show so far: the grid behind keeps the same list.
    @Binding var shown: Set<String>
    var showsLive = true
    /// The last few pictures have been reached: time to fetch more.
    var onNearEnd: () -> Void = {}
    /// A picture has come to the screen: for a page that knows more about each only once it asks.
    var onArrive: (Shot) -> Void = { _ in }
    /// Marks a picture sensitive or not, and gives back what went wrong. Nil when this account may not.
    var onMark: ((Shot, Bool) async -> String?)?
    /// Leaves for a file's own page.
    var onFile: ((Item) -> Void)?
    /// The album these are in, which has things of its own to do with them.
    var album: AlbumPage.Info?
    /// Told what became of a picture that something was done with here. Without it nothing can be.
    var onNews: ShotDeeds.Teller?
    @State private var deeds = ShotDeeds()
    @State private var live = LivePlayer()
    @State private var at: String?
    /// The picture last come to rest on: the one to stay with when the screen changes size.
    @State private var settled: String?
    @State private var chrome = true
    @State private var details = false
    @State private var playing: Playable?
    /// A video in an album that somebody else shared, which has a player of its own.
    @State private var clip: AlbumFile?
    /// The picture that's zoomed into, if one is.
    @State private var zoomed: String?

    private var shot: Shot? { shots.first { $0.id == at } }

    private func isVeiled(_ shot: Shot) -> Bool { mode.veils(shot.sensitive, tapped: shown.contains(shot.id)) }
    /// Where the clip of a Live Photo is, for an account that wants them to move.
    private func liveClip(_ shot: Shot) -> URL? { showsLive && !isVeiled(shot) ? live.clip(of: shot, on: session.client) : nil }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            ScrollViewReader { pages in
                ScrollView(.horizontal) {
                    LazyHStack(spacing: 0) {
                        ForEach(shots) { shot in
                            ZoomablePhoto(shot: shot, veiled: isVeiled(shot), live: live,
                                          onHold: liveClip(shot) == nil ? nil : { held in if held { move(shot, aloud: true) } else { live.rest() } },
                                          onTap: { withAnimation { chrome.toggle() } },
                                          onPlay: { if let file = shot.inAlbum { clip = file } else { playing = shot.film } },
                                          onReveal: { withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(shot.id) } },
                                          onZoom: { big in
                                              if big { zoomed = shot.id } else if zoomed == shot.id { zoomed = nil }
                                          })
                                .containerRelativeFrame([.horizontal, .vertical])
                                .id(shot.id)
                        }
                    }
                    .scrollTargetLayout()
                }
                .scrollTargetBehavior(.paging)
                .scrollPosition(id: $at)
                .scrollIndicators(.hidden)
                // A finger on a zoomed picture moves the picture, not on to the next one
                .scrollDisabled(zoomed != nil && zoomed == at)
                .ignoresSafeArea()
                .onScrollPhaseChange { _, phase in
                    if phase == .idle, let at { settled = at }
                }
                .onChange(of: shots.count) { was, now in
                    // Some have gone from among them, and the pages have moved up: stay with the one that's there
                    guard now < was, let here = settled else { return }
                    Task {
                        pages.scrollTo(here, anchor: .leading)
                        at = here
                    }
                }
                .onGeometryChange(for: CGSize.self) { $0.size } action: { _ in
                    // The iPhone was turned, or a folding one opened or closed. Every page is a new width,
                    // so where the pages were scrolled to may now fall between two pictures: go back to
                    // the one that was showing.
                    guard let here = settled else { return }
                    Task {
                        pages.scrollTo(here, anchor: .leading)
                        at = here
                    }
                }
            }
        }
        .overlay(alignment: .top) {
            if chrome {
                HStack(spacing: 8) {
                    Button { dismiss() } label: { Self.mark("xmark") }
                        .accessibilityLabel("Close")
                        // Both ends as wide as each other, so the day stands in the middle
                        .frame(maxWidth: .infinity, alignment: .leading)
                    if let shot, let d = live.taken[shot.id] ?? shot.taken {
                        VStack(spacing: 0) {
                            Text(d.asDay).font(.subheadline.weight(.semibold))
                            Text(d.asTime).font(.caption)
                        }
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 14).padding(.vertical, 6).background(.ultraThinMaterial, in: Capsule())
                        .layoutPriority(1)
                    }
                    HStack(spacing: 8) {
                        if let shot, onNews != nil { menu(shot) }
                        Button { details = true } label: { Self.mark("info") }
                            .accessibilityLabel("Details")
                    }
                    .frame(maxWidth: .infinity, alignment: .trailing)
                }
                .foregroundStyle(.white)
                .padding(.horizontal)
                .offTheTopEdge()
            }
        }
        .overlay(alignment: .bottom) {
            VStack(spacing: 0) {
                if chrome, let shot, !isVeiled(shot) { foot(shot) }
                // The way to stop it stays when the rest is tapped away
                if deeds.work.busy { OneByOneStrip(work: deeds.work).transition(.opacity) }
            }
            .animation(.easeOut(duration: 0.2), value: deeds.work.busy)
        }
        // The pictures are on black whatever the app's look, so what's drawn over them is the dark kind
        .environment(\.colorScheme, .dark)
        .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
        .shotAsks(deeds, heard)
        .problem($live.problem)
        .statusBarHidden(!chrome)
        .onAppear {
            if at == nil {
                at = start
                settled = start
            }
        }
        .onChange(of: at) {
            if live.on != at { live.leave() }
            guard let at, let i = shots.firstIndex(where: { $0.id == at }) else { return }
            onArrive(shots[i])
            if i >= shots.count - 6 { onNearEnd() }
        }
        .task(id: landing) { await land() }
        .onDisappear { live.rest() }
        .sheet(isPresented: $details) {
            if let shot { PhotoDetails(shot: shot, mode: mode, onMark: onMark, onFile: onFile) }
        }
        .fullScreenCover(item: $playing) { VideoScreen(what: $0) }
        .fullScreenCover(item: $clip) { AlbumPlayer(file: $0) }
    }

    /// One of the round marks over the picture.
    private static func mark(_ icon: String) -> some View {
        Image(systemName: icon).font(.headline).foregroundStyle(.white).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
    }

    /// What can be done with the picture that's open.
    private func menu(_ shot: Shot) -> some View {
        Menu {
            ShotMenu(shot: shot, deeds: deeds, session: session, album: album, open: onFile, askTrash: { deeds.trashing = shot.id }, tell: heard)
        } label: {
            Self.mark("ellipsis")
        }
        .accessibilityLabel("More")
        .accessibilityIdentifier("photoMore")
        .asksToTrash(shot, deeds, session, heard)
    }

    private func heard(_ news: ShotDeeds.News) {
        var news = news
        if news.isGone(mode), let here = at, news.ids.contains(here) {
            if let next = Self.next(after: here, in: shots.map(\.id), without: news.ids) {
                at = next
                settled = next
            } else {
                // It's said on the page behind
                news.closes = true
                deeds.said = nil
            }
        }
        // There's no way from here to another page of the app
        if let now = deeds.said, now.to != nil { deeds.said = Said(now.words) }
        onNews?(news)
    }

    /// Where to go when the picture that's open has gone: on to the next, as in iOS's own Photos, or back to
    /// the one before when there's none after it.
    nonisolated static func next(after id: String, in all: [String], without gone: Set<String>) -> String? {
        guard let i = all.firstIndex(of: id) else { return nil }
        return all[(i + 1)...].first { !gone.contains($0) } ?? all[..<i].last { !gone.contains($0) }
    }

    /// The picture the pages have come to rest on. It's looked at again when it's tapped to show, and when
    /// it has only now become known that it's a Live Photo.
    private struct Landing: Equatable {
        var on: String?
        var live: Bool
        var veiled: Bool
    }

    private var landing: Landing {
        let shot = shots.first { $0.id == settled }
        return Landing(on: shot?.id, live: shot?.isLive == true, veiled: shot.map(isVeiled) ?? true)
    }

    /// A Live Photo that's come to moves once, quietly, as on the web: but not for someone who wants less of
    /// that, nor while the iPhone is saving its battery.
    private func land() async {
        guard let shot = shots.first(where: { $0.id == settled }), let client = session.client else { return }
        async let known: Void = live.learn(shot, from: client)
        guard showsLive, !isVeiled(shot) else { return await known }
        // Swiping on from picture to picture fetches no clips
        try? await Task.sleep(for: .milliseconds(350))
        await known
        guard !Task.isCancelled, session.client === client, at == shot.id, live.on != shot.id, !reduceMotion,
              !ProcessInfo.processInfo.isLowPowerModeEnabled, let clip = liveClip(shot) else { return }
        live.play(clip, in: shot, aloud: false, wanted: false, from: client)
    }

    /// Somebody asks for it to move.
    private func move(_ shot: Shot, aloud: Bool) {
        guard let client = session.client, let clip = liveClip(shot) else { return }
        live.play(clip, in: shot, aloud: aloud, wanted: true, from: client)
    }

    /// Under the picture, as the web's viewer has it: what's in it, in the NAS's words, and for a
    /// Live Photo the way to see it move.
    private func foot(_ shot: Shot) -> some View {
        VStack(spacing: 10) {
            if liveClip(shot) != nil {
                Button { move(shot, aloud: true) } label: {
                    Label("Play Live", systemImage: "livephoto")
                        .font(.subheadline.weight(.semibold))
                        .opacity(live.isWaiting ? 0 : 1)
                        .overlay { if live.isWaiting { ProgressView().tint(.white) } }
                        .padding(.horizontal, 14).padding(.vertical, 8)
                        .background(.ultraThinMaterial, in: Capsule())
                        .padding(.vertical, 5)
                        .contentShape(Rectangle())
                }
                .padding(.vertical, -5)
                .accessibilityLabel("Play Live Photo")
            }
            if let caption = shot.caption, !caption.isEmpty {
                Text(caption)
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .lineLimit(3)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }
        }
        .foregroundStyle(.white)
        .frame(maxWidth: 720)
        .padding(.horizontal)
        .padding(.bottom, 8)
    }
}

/// What's known about one photo, read the way the web's card for it reads: when, where, who, with
/// what, what's in it, then the file. Under that, what can be done about it.
struct PhotoDetails: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    var shot: Shot
    var mode: SensitiveMode
    var onMark: ((Shot, Bool) async -> String?)?
    var onFile: ((Item) -> Void)?
    /// What the camera wrote into a file on the NAS: asked for when the sheet opens.
    @State private var extra: PhotoFacts?
    /// Who the NAS found in it, those that have a name.
    @State private var people: [String] = []
    @State private var marking = false
    /// What marking it did, in the web's words.
    @State private var said: String?
    @State private var problem: String?

    /// A line of the sheet: a small mark for the kind of fact, the fact, and a quieter line under it.
    struct Fact: Identifiable, Hashable {
        var icon: String
        var text: String
        var detail = ""
        var strong = false

        var id: String { icon + text }
    }

    /// The lines, in the web's order. `extra` and `people` fill in the camera and the names for a file on the NAS.
    nonisolated static func facts(for shot: Shot, extra: PhotoFacts? = nil, people: [String] = []) -> [Fact] {
        func pick(_ own: String?, _ read: String?) -> String { own?.isEmpty == false ? own! : read ?? "" }
        var out: [Fact] = []
        let kind = [shot.isVideo ? "Video" : nil, shot.length, shot.isLive || extra?.liveId != nil ? "Live Photo" : nil].compactMap { $0 }.joined(separator: " · ")
        if let day = extra?.taken ?? shot.taken ?? extra?.mtime {
            out.append(Fact(icon: "calendar", text: day.asLongMoment, detail: kind, strong: true))
        } else if shot.file == nil || extra != nil {
            // One of the NAS's own that came without its day isn't undated: that's for the NAS to say
            out.append(Fact(icon: "calendar", text: "Undated", detail: kind, strong: true))
        }
        let place = pick(shot.place, extra?.place)
        if !place.isEmpty { out.append(Fact(icon: "mappin.and.ellipse", text: place)) }
        let names = shot.people.isEmpty ? people : shot.people
        if !names.isEmpty { out.append(Fact(icon: "person.2", text: names.joined(separator: ", "))) }
        let camera = [pick(shot.camera, extra?.camera), pick(shot.settings, extra?.settings), pick(shot.lens, extra?.lens)].filter { !$0.isEmpty }
        if let first = camera.first { out.append(Fact(icon: "camera", text: first, detail: camera.dropFirst().joined(separator: "\n"))) }
        if let caption = shot.caption, !caption.isEmpty { out.append(Fact(icon: "text.quote", text: caption)) }
        // One that came without its place says nothing of it until the NAS has said
        if let file = shot.file(knowing: extra), !file.path.isEmpty { out.append(Fact(icon: "folder", text: Upkeep.place(file.folder))) }
        let about = [extra?.format, shot.dims, Words.size(shot.bytes)].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
        if !shot.name.isEmpty {
            out.append(Fact(icon: shot.isVideo ? "film" : "photo", text: shot.name, detail: about))
        } else if !about.isEmpty {
            out.append(Fact(icon: shot.isVideo ? "film" : "photo", text: about))
        }
        return out
    }

    /// What the web says once a picture is marked: what became of it, by this account's choice.
    nonisolated static func words(marked on: Bool, mode: SensitiveMode) -> String {
        guard on else { return "Marked as not sensitive" }
        switch mode {
        case .show: return "Marked as sensitive: it's still shown, by your Photos options"
        case .blur: return "Marked as sensitive: it's blurred now"
        case .hide: return "Marked as sensitive: it's hidden now"
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    lines
                    if hasActions { actions }
                    if let said {
                        Text(said).font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 720)
                .frame(maxWidth: .infinity)
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Details")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
        }
        .presentationDetents([.medium, .large])
        .presentationBackground(Theme.bg)
        .presentationDragIndicator(.visible)
        .problem($problem)
        .task(id: shot.id) {
            extra = nil
            people = []
            said = nil
            guard case .nas(let id) = shot.home, let c = session.client else { return }
            async let faces = c.faces(in: id)
            extra = try? await c.photoFacts(id)
            people = FoundFace.names(in: (try? await faces) ?? [])
        }
    }

    private var lines: some View {
        let facts = Self.facts(for: shot, extra: extra, people: people)
        return VStack(spacing: 0) {
            ForEach(Array(facts.enumerated()), id: \.element.id) { i, fact in
                if i > 0 { CardDivider(inset: 48) }
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Image(systemName: fact.icon).font(.subheadline).foregroundStyle(Theme.muted).iconColumn(22).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(fact.text).font(fact.strong ? .body.weight(.semibold) : .body).foregroundStyle(Theme.ink)
                        if !fact.detail.isEmpty { Text(fact.detail).font(.footnote).foregroundStyle(Theme.muted) }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
                .cardRow()
                .accessibilityElement(children: .combine)
            }
        }
        .card(padding: 0)
    }

    /// Whether the file itself is this account's to go to. One in an album that somebody else shared may
    /// not be: it is once the NAS has said something about it.
    private var reaches: Bool { shot.inAlbum == nil || extra != nil }
    /// Marking a picture is for the owner and editors, as on the web. The rest is for anyone.
    private var canMark: Bool { onMark != nil && session.canEdit && reaches }
    /// The file, once it's known where it is: without that its page would have it in the top folder.
    private var goesTo: Item? { reaches ? shot.file(knowing: extra).flatMap { $0.path.isEmpty ? nil : $0 } : nil }
    private var hasActions: Bool { canMark || shot.link != nil || (goesTo != nil && onFile != nil) }

    private var actions: some View {
        VStack(spacing: 0) {
            if canMark {
                Button { Task { await mark() } } label: {
                    HStack {
                        action(shot.sensitive ? "Not sensitive" : "Mark as sensitive", icon: shot.sensitive ? "eye" : "eye.slash")
                        Spacer(minLength: 8)
                        if marking { ProgressView() }
                    }
                    .cardRow()
                }
                .disabled(marking)
                .accessibilityIdentifier("markSensitive")
            }
            if let link = shot.link {
                if canMark { CardDivider(inset: 48) }
                Button { openURL(link) } label: {
                    action("Open in Immich", icon: "arrow.up.forward.square").cardRow()
                }
            }
            if let file = goesTo, let onFile {
                if canMark || shot.link != nil { CardDivider(inset: 48) }
                Button { onFile(file) } label: {
                    action("Go to the file", icon: "doc", detail: "Open it, share it, keep it on this iPhone, add it to an album.")
                        .cardRow(chevron: true)
                }
            }
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.shared.accent)
        .card(padding: 0)
    }

    /// Something to do about it, its mark and its words under those of the lines above.
    private func action(_ words: String, icon: String, detail: String? = nil) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: icon).font(.subheadline).iconColumn(22).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(words)
                if let detail { Text(detail).font(.footnote).foregroundStyle(Theme.muted) }
            }
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func mark() async {
        guard let onMark, !marking else { return }
        marking = true
        defer { marking = false }
        let on = !shot.sensitive
        if let failed = await onMark(shot, on) {
            problem = failed
        } else {
            said = Self.words(marked: on, mode: mode)
        }
    }
}

/// In a picture's place when the NAS has none to give: the web app's line for it, so nobody waits
/// at a spinner that never ends. It's asked for again when the NAS is back.
struct NoPicture: View {
    @Environment(Session.self) private var session
    var shot: Shot

    /// What to say: Immich draws its own previews, some time after a photo arrives.
    nonisolated static func words(immich: Bool, reachable: Bool) -> String {
        if !reachable { return "The NAS isn't answering, so this can't be shown right now." }
        return immich ? "Immich hasn't made a preview for this yet." : "The NAS has no picture of this to show."
    }

    private var fromImmich: Bool { if case .immich = shot.home { true } else { false } }

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: shot.isVideo ? "video.slash" : "photo")
                .font(.system(size: 34, weight: .light))
                .accessibilityHidden(true)
            Text(Self.words(immich: fromImmich, reachable: !session.away))
                .font(.subheadline)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .foregroundStyle(.white.opacity(0.75))
        .padding(.horizontal, 40)
        .accessibilityElement(children: .combine)
    }
}

/// A photo that can be pinched and double-tapped to zoom. A video shows its still with a play
/// button. One marked sensitive stays blurred until it's tapped.
struct ZoomablePhoto: View {
    var shot: Shot
    var veiled = false
    /// What plays the clip of a Live Photo, in the picture's place.
    var live: LivePlayer?
    /// A finger is held on a Live Photo, or is lifted again. Nil for any other picture.
    var onHold: ((Bool) -> Void)?
    var onTap: () -> Void
    var onPlay: () -> Void
    var onReveal: () -> Void = {}
    /// Told when the picture grows past the screen and when it's back to fitting, so swiping
    /// between pictures can wait while a finger is moving this one about.
    var onZoom: (Bool) -> Void = { _ in }
    @State private var scale: CGFloat = 1
    @State private var base: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var baseOffset: CGSize = .zero
    /// The room the picture has: the screen, as it is now.
    @State private var box: CGSize = .zero
    /// Neither the picture nor its small one came: there's nothing to wait for.
    @State private var missed = false

    var body: some View {
        RemoteImage(url: shot.big, fill: false) {
            RemoteImage(url: shot.thumb, fill: false, missed: $missed) {
                if missed { NoPicture(shot: shot) } else { ProgressView().tint(.white) }
            }
        }
        .blur(radius: veiled ? 40 : 0)
        .saturation(veiled ? 0.6 : 1)
        .overlay {
            if let live, live.on == shot.id, !veiled {
                LiveClip(player: live.player)
                    .opacity(live.isShowing ? 1 : 0)
                    .animation(.easeOut(duration: 0.18), value: live.isShowing)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
        .scaleEffect(scale)
        .offset(offset)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .clipped()
        .contentShape(Rectangle())
        .onGeometryChange(for: CGSize.self) { $0.size } action: { size in
            // The iPhone was turned, or a folding one opened or closed: what was within the old
            // edges may be past the new ones
            box = size
            settle()
        }
        .gesture(
            MagnifyGesture()
                .onChanged { scale = min(max(base * $0.magnification, 1), 5) }
                .onEnded { _ in
                    base = scale
                    withAnimation(.snappy) { settle() }
                }
        )
        .simultaneousGesture(
            // Dragging moves a zoomed photo. Unzoomed, the drag is left to the swipe between photos.
            DragGesture(minimumDistance: scale > 1 ? 0 : .infinity)
                .onChanged {
                    offset = Self.limit(CGSize(width: baseOffset.width + $0.translation.width, height: baseOffset.height + $0.translation.height),
                                        scale: scale, picture: pictureSize, in: box)
                }
                .onEnded { _ in baseOffset = offset }
        )
        .onTapGesture(count: 2) {
            guard !veiled else { return }
            withAnimation(.snappy) {
                if scale > 1 { reset() } else { scale = 2.5; base = 2.5 }
            }
        }
        .onTapGesture {
            if live?.isEndOfHold() == true { return }
            if veiled { onReveal() } else { onTap() }
        }
        // A finger resting on a zoomed picture is there to move it about
        .gesture(HoldGesture(on: onHold != nil && !veiled && scale <= 1.01) { held in
            live?.finger(held)
            onHold?(held)
        })
        .onChange(of: scale > 1.01) { _, big in onZoom(big) }
        // A page made again after being scrolled away starts unzoomed, whatever it was before
        .onAppear { onZoom(scale > 1.01) }
        .overlay {
            if veiled {
                Label("Sensitive · tap to show", systemImage: "eye.slash.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.black.opacity(0.45), in: Capsule())
                    .allowsHitTesting(false)        // the whole picture takes the tap
            } else if shot.isVideo {
                Button(action: onPlay) {
                    Image(systemName: "play.fill").font(.system(size: 34)).foregroundStyle(.white)
                        .frame(width: 84, height: 84).background(.ultraThinMaterial, in: Circle())
                }
                .accessibilityLabel("Play video")
            }
        }
        .accessibilityLabel(veiled ? "Sensitive \(shot.isVideo ? "video" : "photo"), blurred" : shot.isVideo ? "Video" : onHold != nil ? "Live Photo" : "Photo")
        .accessibilityHint(veiled ? "Shows it" : "")
        .accessibilityActions {
            if let onHold, !veiled { Button("Play Live Photo") { onHold(true) } }
        }
    }

    /// The picture's own shape, once any of it has arrived.
    private var pictureSize: CGSize? {
        (Pictures.shared.cached(shot.big) ?? Pictures.shared.cached(shot.thumb))?.size
    }

    /// How far a zoomed picture may be moved: until its edge meets the screen's, and no further.
    /// A side that still fits the screen when zoomed stays in the middle.
    nonisolated static func limit(_ offset: CGSize, scale: CGFloat, picture: CGSize?, in box: CGSize) -> CGSize {
        guard scale > 1, box.width > 0, box.height > 0 else { return .zero }
        var fitted = box
        if let picture, picture.width > 0, picture.height > 0 {
            let fit = min(box.width / picture.width, box.height / picture.height)
            fitted = CGSize(width: picture.width * fit, height: picture.height * fit)
        }
        let x = max(0, (fitted.width * scale - box.width) / 2), y = max(0, (fitted.height * scale - box.height) / 2)
        return CGSize(width: min(max(offset.width, -x), x), height: min(max(offset.height, -y), y))
    }

    /// Brings the picture back inside the edges: after a pinch, and when the screen changes size.
    private func settle() {
        if scale <= 1.01 { return reset() }
        offset = Self.limit(offset, scale: scale, picture: pictureSize, in: box)
        baseOffset = offset
    }

    private func reset() {
        scale = 1
        base = 1
        offset = .zero
        baseOffset = .zero
    }
}
