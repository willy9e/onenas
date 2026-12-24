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
    var isVideo: Bool
    var length: String?
    var thumb: URL
    var big: URL
    var play: Playable?
    /// The NAS found nudity or sex in it, or someone marked it so.
    var sensitive = false
    /// A Live Photo: Immich's id for its short clip.
    var live: String?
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
        s.bytes = item.size
        s.file = item
        return s
    }
}

/// Every photo and video, newest first, under the day, month or year it was taken: the web app's
/// Photos page. They come from Immich when the NAS has it, else (or when chosen) from the NAS's own
/// folders. A picture the NAS marked sensitive is blurred until tapped, shown or left out, as the
/// account chose.
struct PhotosView: View {
    @Environment(Session.self) private var session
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
    /// What's picked at the top of the page: "photos", "videos", or "" for both. Nil until something is.
    @State private var picked: String?
    /// Sensitive pictures that were tapped to show. They stay shown until the page is refreshed.
    @State private var shown: Set<String> = []
    @State private var width: CGFloat = 0
    @State private var pushed: Item?
    @State private var optionProblem: String?
    // Kept on this iPhone under the web's names for them, as the web keeps its tile size in each
    // browser. Until one is chosen here, the account's own choice on the NAS stands.
    @AppStorage("photos.group") private var groupChoice = ""
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0
    @AppStorage("photos.source") private var sourceChoice = ""

    /// The picture the viewer was opened on.
    struct Viewing: Identifiable {
        var id: String
        /// Opened from what a search found: that's what swiping moves through.
        var searching = false
    }

    /// What the timeline's headings go by: the web's "Group by".
    enum Grouping: String, CaseIterable, Identifiable, Sendable {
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

    /// Everything the timeline is asked for with. When any of it changes, the timeline starts over.
    private struct Feed: Hashable {
        var nas: Bool
        var immich: Bool
        var kind: String
        var screenshots: Bool
        var exclude: [String]
        var hide: Bool
    }

    private var config: ServerConfig? { session.config }
    private var immich: Bool { config?.immich == true }
    private var source: String { ["both", "immich", "nas"].contains(sourceChoice) ? sourceChoice : config?.photoSource ?? "both" }
    /// The web's rule: the NAS's own folders when asked for, or when there's no Immich to ask.
    private var nas: Bool { source == "nas" || (source == "both" && !immich) }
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
    private var grouping: Grouping { Grouping(rawValue: groupChoice) ?? Grouping(rawValue: config?.option("photos.group")?.text ?? "") ?? .month }
    private var tile: PhotoTile.Size { .nearest(tileChoice) }
    private var showsLive: Bool { config?.showsLivePhotos ?? true }
    private var canSearch: Bool { nas ? config?.pictures == true : immich }
    private var what: String { kind == "videos" ? "videos" : kind == "photos" ? "photos" : "photos and videos" }
    private var columns: [GridItem] { PhotoTile.columns(tile, in: width) }

    private var feed: Feed {
        Feed(nas: nas, immich: immich, kind: kind, screenshots: config?.showsScreenshots ?? true,
             exclude: config?.photoExclusions ?? [], hide: mode == .hide)
    }

    /// Time for the next page: the end of the timeline is near, and the last asking didn't fail.
    /// After one that did, it's "Try again" that asks, not every turn of the scrolling.
    private var wantsMore: Bool { nearEnd && found == nil && problem == nil }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                head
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
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Photos")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { options }
        }
        .modifier(PhotoSearchBox(on: canSearch, text: $text, prompt: nas ? "Dog on the beach, red car at night…" : "Beach, birthday, a person's name…"))
        .onSubmit(of: .search) { Task { await search() } }
        .onChange(of: text) { _, now in if now.isEmpty { endSearch() } }
        .onChange(of: feed) {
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
        .refreshable { await refresh() }
        .fullScreenCover(item: $viewing) { v in
            PhotoViewer(shots: v.searching ? found ?? [] : shots, start: v.id, mode: mode, shown: $shown, showsLive: showsLive,
                        onNearEnd: { if !v.searching { Task { await more() } } },
                        onMark: session.canEdit ? { await mark($0, sensitive: $1) } : nil,
                        onFile: { leave(for: $0) })
        }
        .navigationDestination(item: $pushed) { ItemView(item: $0).background(Theme.bg.ignoresSafeArea()) }
        .problem($optionProblem)
    }

    // ---------------------------------------------------------------- the page

    /// The page's choices, as the web's options for Photos. How it's grouped, how big the tiles are
    /// and where the pictures come from are kept on this iPhone. What's done with sensitive pictures
    /// is the account's own, kept on the NAS: the NAS does the hiding, on the web and here alike.
    private var options: some View {
        Menu {
            Picker("Group by", selection: Binding(get: { grouping }, set: { groupChoice = $0.rawValue })) {
                ForEach(Grouping.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.menu)
            Picker("Tile size", selection: Binding(get: { tile }, set: { tileChoice = $0.rawValue })) {
                ForEach(PhotoTile.Size.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.menu)
            if immich || source == "immich" {
                Picker("Show photos from", selection: Binding(get: { source }, set: { sourceChoice = $0 })) {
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
                    Picker("Photos with nudity or sexual content", selection: Binding(get: { mode }, set: { new in Task { await choose(new) } })) {
                        ForEach(SensitiveMode.allCases) { Text($0.title).tag($0) }
                    }
                    .pickerStyle(.menu)
                    .disabled(locked)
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
            .accessibilityIdentifier("photoKind")
            if nas, !canSearch {
                Text("Photos and videos in the NAS's folders").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        .padding(.bottom, 2)
    }

    @ViewBuilder private var timeline: some View {
        LazyVGrid(columns: columns, spacing: PhotoTile.gap, pinnedViews: .sectionHeaders) {
            ForEach(groups) { group in
                Section {
                    ForEach(group.shots) { cell($0) }
                } header: {
                    heading(group.title)
                }
            }
        }
        if let problem {
            ContentUnavailableView {
                Label("Couldn't load photos", systemImage: "wifi.exclamationmark")
            } description: {
                Text(session.away ? "Your OneNAS isn't answering. This loads by itself when it's back." : problem)
            } actions: {
                Button("Try again") { retry() }
            }
            .frame(maxWidth: .infinity)
            .whenBack(retry)
        } else if next != nil {
            ProgressView().frame(maxWidth: .infinity).padding(30)
        } else if shots.isEmpty {
            nothing.frame(maxWidth: .infinity).padding(.top, 40)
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
        .padding(.top, 10)
        .padding(.bottom, 8)
        if list.isEmpty, !searching {
            Group {
                if let searchNote {
                    ContentUnavailableView("Couldn't search", systemImage: "wifi.exclamationmark", description: Text(searchNote))
                } else if nas {
                    ContentUnavailableView("No \(what) look like that", systemImage: "magnifyingglass",
                                           description: Text("Try simpler words, like the main thing in the picture."))
                } else {
                    ContentUnavailableView("No \(what) matched", systemImage: "magnifyingglass")
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.top, 40)
        }
        LazyVGrid(columns: columns, spacing: PhotoTile.gap) {
            ForEach(list) { cell($0, searching: true) }
        }
    }

    /// A day, month or year over its pictures. It stays at the top while they scroll under it, so
    /// it's as wide as the grid and the page's own color.
    private func heading(_ title: String) -> some View {
        Text(title)
            .font(.headline)
            .foregroundStyle(Theme.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 14)
            .padding(.bottom, 7)
            .background(Theme.bg)
            .accessibilityAddTraits(.isHeader)
    }

    private func cell(_ shot: Shot, searching: Bool = false) -> some View {
        let veiled = isVeiled(shot)
        return Button {
            if veiled {
                // As on the web: the first tap shows a blurred picture, the next one opens it
                withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(shot.id) }
            } else {
                viewing = Viewing(id: shot.id, searching: searching)
            }
        } label: {
            PhotoTile(url: shot.thumb, video: shot.isVideo, length: shot.length, live: shot.live != nil && showsLive, veiled: veiled)
        }
        .buttonStyle(.plain)
        .accessibilityLabel([veiled ? "Sensitive, blurred" : nil, shot.isVideo ? "Video" : "Photo",
                             shot.taken?.formatted(date: .abbreviated, time: .shortened)].compactMap { $0 }.joined(separator: ", "))
        .accessibilityHint(veiled ? "Shows it" : "")
    }

    private func isVeiled(_ shot: Shot) -> Bool { shot.sensitive && mode == .blur && !shown.contains(shot.id) }

    /// What the page says when there's nothing to show, in the web's words for each case.
    @ViewBuilder private var nothing: some View {
        if !nas, !immich {
            ContentUnavailableView {
                Label("Immich isn't connected", systemImage: "photo.on.rectangle")
            } description: {
                Text("Add it in OneNAS in a browser (Settings, then Immich), or show the pictures in the NAS's own folders.")
            } actions: {
                Button("Show the NAS's own folders") { sourceChoice = "nas" }
            }
        } else if nas {
            ContentUnavailableView("No \(what) found", systemImage: "photo.on.rectangle",
                                   description: Text("Pictures and videos in the NAS's folders show up here."))
        } else {
            ContentUnavailableView("No \(what) yet", systemImage: "photo.on.rectangle",
                                   description: Text("Has Immich finished scanning your library?"))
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
        guard mine == round, let page = next, let c = session.client else { return }
        guard feed.nas || feed.immich else { return next = nil }
        do {
            let new: [Shot], after: Int?
            if feed.nas {
                let p = try await c.nasPhotos(page: page, kind: feed.kind, screenshots: feed.screenshots, exclude: feed.exclude)
                new = p.items.map { c.shot($0) }
                after = p.next
            } else {
                let p = try await c.photoTimeline(page: page, kind: feed.kind)
                if let e = p.error, p.items.isEmpty { throw APIError.server(status: 502, message: e) }
                new = p.items.filter { feed.screenshots || !Shot.isScreenshot($0.name) }.map { c.shot($0) }
                after = p.next
            }
            guard mine == round else { return }
            add(new)
            // The NAS says whether there's more, as the web takes it: a page can come with nothing
            // to show (all of it left out, by Immich or by this account's options) and still have
            // more after it. A next page that isn't further on would go round for ever: that's the end.
            next = after.flatMap { $0 > page ? $0 : nil }
            problem = nil
        } catch APIError.notSignedIn {
            if session.client === c { session.ended() }     // not for a session that has been replaced since
        } catch is CancellationError {
        } catch {
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            // The page is still the one to ask for: "Try again" goes on from here, not from the top
            guard mine == round else { return }
            problem = error.localizedDescription
        }
    }

    /// Puts a page onto the timeline, leaving out what's there already: the same photo twice (a
    /// repeat across pages, or an exact copy in Immich) shows once, as on the web.
    private func add(_ page: [Shot]) {
        var fresh: [Shot] = []
        // The NAS leaves out what an account hides. This is for one that slipped through.
        for shot in page where !(mode == .hide && shot.sensitive) {
            let copy = shot.checksum ?? shot.id
            guard !seen.contains(shot.id), !seen.contains(copy) else { continue }
            seen.insert(shot.id)
            seen.insert(copy)
            fresh.append(shot)
        }
        shots += fresh
        groups = Self.grouped(fresh, by: grouping, onto: groups)
    }

    /// Starts the timeline over. The first page is then asked for like any other.
    private func reload() {
        round += 1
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

    /// Pulled down to refresh: as loading the page again in a browser, which reads this account's
    /// options again along with its pictures. One changed on the web, or by the owner, counts from here.
    private func refresh() async {
        reload()
        // Each asked on its own, so neither is called off with the pull if the page, which has
        // just changed, is drawn again before they answer
        Task { await session.refreshConfig() }
        if found != nil { await Task { await search() }.value }
    }

    /// After a page couldn't be had: asks for that same page again.
    private func retry() { problem = nil }

    private func search() async {
        let asked = text.trimmingCharacters(in: .whitespaces)
        guard !asked.isEmpty, let c = session.client else { return }
        searchRound += 1
        let mine = searchRound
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
            var hits: [Shot], note: String?
            if nas {
                hits = try await c.pictureSearch(asked, kind: kind).items.map { c.shot($0) }
            } else {
                let r = try await c.photoSearch(asked, kind: kind)
                note = r.error
                let screenshots = feed.screenshots
                hits = r.results.filter { screenshots || !Shot.isScreenshot($0.name) }.map { c.shot($0) }
            }
            // Something else has been asked for since: this answer is to an old question
            guard mine == searchRound else { return }
            let hide = mode == .hide
            var had = Set<String>()
            hits = hits.filter { !(hide && $0.sensitive) && had.insert($0.checksum ?? $0.id).inserted }
            found = hits
            searchNote = note
        } catch APIError.notSignedIn {
            session.ended()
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
        searching = false
        searchNote = nil
        found = nil
    }

    /// Tells the NAS a picture is sensitive, or isn't, and has the page show it that way at once.
    /// Gives back what went wrong, if anything did.
    private func mark(_ shot: Shot, sensitive on: Bool) async -> String? {
        let failed = await session.attempt { c in
            switch shot.home {
            case .immich(let id): try await c.markSensitive(asset: id, on: on)
            case .nas(let id): try await c.markSensitive(item: id, on: on)
            }
        }
        if let failed { return failed }
        if on, mode == .hide {
            // Hidden means gone: from the timeline, and from in front of whoever just marked it
            viewing = nil
            shots.removeAll { $0.id == shot.id }
            found?.removeAll { $0.id == shot.id }
        } else {
            if on { shown.remove(shot.id) }
            if let i = shots.firstIndex(where: { $0.id == shot.id }) { shots[i].sensitive = on }
            if let i = found?.firstIndex(where: { $0.id == shot.id }) { found?[i].sensitive = on }
        }
        groups = Self.grouped(shots, by: grouping)
        return nil
    }

    /// Changes what this account wants done with sensitive pictures. The NAS keeps that, for the
    /// web app and every device, so it's read back from the NAS and not assumed.
    private func choose(_ new: SensitiveMode) async {
        optionProblem = await session.attempt { try await $0.setOption("photos.sensitive", to: .s(new.rawValue)) }
        await session.refreshConfig()
    }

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
        Button("Back to timeline") {
            clear()
            dismissSearch()
        }
        .font(.subheadline)
        .foregroundStyle(Theme.shared.accent)
        .buttonStyle(.plain)
    }
}

/// One photo at a time, swiping between them. Always on black, as the web's own viewer is,
/// whichever of dark and light the app is in.
struct PhotoViewer: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.verticalSizeClass) private var vertical
    var shots: [Shot]
    var start: String
    /// What this account wants done with sensitive pictures.
    var mode: SensitiveMode
    /// The sensitive pictures tapped to show so far: the grid behind keeps the same list.
    @Binding var shown: Set<String>
    var showsLive = true
    /// The last few pictures have been reached: time to fetch more.
    var onNearEnd: () -> Void = {}
    /// Marks a picture sensitive or not, and gives back what went wrong. Nil when this account may not.
    var onMark: ((Shot, Bool) async -> String?)?
    /// Leaves for a file's own page.
    var onFile: ((Item) -> Void)?
    @State private var at: String?
    /// The picture last come to rest on: the one to stay with when the screen changes size.
    @State private var settled: String?
    @State private var chrome = true
    @State private var details = false
    @State private var playing: Playable?
    /// The picture that's zoomed into, if one is.
    @State private var zoomed: String?

    private var shot: Shot? { shots.first { $0.id == at } }

    private func isVeiled(_ shot: Shot) -> Bool { shot.sensitive && mode == .blur && !shown.contains(shot.id) }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            ScrollViewReader { pages in
                ScrollView(.horizontal) {
                    LazyHStack(spacing: 0) {
                        ForEach(shots) { shot in
                            ZoomablePhoto(shot: shot, veiled: isVeiled(shot),
                                          onTap: { withAnimation { chrome.toggle() } },
                                          onPlay: { playing = shot.play },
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
                HStack {
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.headline).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
                    }
                    .accessibilityLabel("Close")
                    Spacer()
                    if let d = shot?.taken {
                        VStack(spacing: 0) {
                            Text(d.formatted(date: .abbreviated, time: .omitted)).font(.subheadline.weight(.semibold))
                            Text(d.formatted(date: .omitted, time: .shortened)).font(.caption)
                        }
                        .padding(.horizontal, 14).padding(.vertical, 6).background(.ultraThinMaterial, in: Capsule())
                    }
                    Spacer()
                    Button { details = true } label: {
                        Image(systemName: "info").font(.headline).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
                    }
                    .accessibilityLabel("Details")
                }
                .foregroundStyle(.white)
                .padding(.horizontal)
                // On its side, an iPhone's screen has nothing at the top to keep clear of
                .padding(.top, vertical == .compact ? 14 : 0)
            }
        }
        .overlay(alignment: .bottom) {
            if chrome, let shot, !isVeiled(shot) { foot(shot) }
        }
        // The pictures are on black whatever the app's look, so what's drawn over them is the dark kind
        .environment(\.colorScheme, .dark)
        .statusBarHidden(!chrome)
        .onAppear {
            if at == nil {
                at = start
                settled = start
            }
        }
        .onChange(of: at) {
            if let at, let i = shots.firstIndex(where: { $0.id == at }), i >= shots.count - 6 { onNearEnd() }
        }
        .sheet(isPresented: $details) {
            if let shot { PhotoDetails(shot: shot, mode: mode, onMark: onMark, onFile: onFile) }
        }
        .fullScreenCover(item: $playing) { VideoScreen(what: $0) }
    }

    /// Under the picture, as the web's viewer has it: what's in it, in the NAS's words, and for a
    /// Live Photo the way to see it move.
    private func foot(_ shot: Shot) -> some View {
        VStack(spacing: 10) {
            if let live = shot.live, showsLive {
                Button { playing = .immich(id: live, name: shot.name) } label: {
                    Label("Play Live", systemImage: "livephoto")
                        .font(.subheadline.weight(.semibold))
                        .padding(.horizontal, 14).padding(.vertical, 8)
                        .background(.ultraThinMaterial, in: Capsule())
                }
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

    /// The lines, in the web's order. `extra` fills in the camera for a file on the NAS.
    nonisolated static func facts(for shot: Shot, extra: PhotoFacts? = nil) -> [Fact] {
        func pick(_ own: String?, _ read: String?) -> String { own?.isEmpty == false ? own! : read ?? "" }
        var out: [Fact] = []
        let kind = [shot.isVideo ? "Video" : nil, shot.length, shot.live != nil ? "Live Photo" : nil].compactMap { $0 }.joined(separator: " · ")
        out.append(Fact(icon: "calendar", text: shot.taken?.formatted(date: .long, time: .shortened) ?? "Undated", detail: kind, strong: true))
        let place = pick(shot.place, extra?.place)
        if !place.isEmpty { out.append(Fact(icon: "mappin.and.ellipse", text: place)) }
        if !shot.people.isEmpty { out.append(Fact(icon: "person.2", text: shot.people.joined(separator: ", "))) }
        let camera = [pick(shot.camera, extra?.camera), pick(shot.settings, extra?.settings), pick(shot.lens, extra?.lens)].filter { !$0.isEmpty }
        if let first = camera.first { out.append(Fact(icon: "camera", text: first, detail: camera.dropFirst().joined(separator: "\n"))) }
        if let caption = shot.caption, !caption.isEmpty { out.append(Fact(icon: "text.quote", text: caption)) }
        if let file = shot.file { out.append(Fact(icon: "folder", text: file.folder.isEmpty ? "Top folder" : file.folder)) }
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
            said = nil
            guard case .nas(let id) = shot.home, let c = session.client else { return }
            extra = try? await c.photoFacts(id)
        }
    }

    private var lines: some View {
        let facts = Self.facts(for: shot, extra: extra)
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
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
        .background(Theme.card, in: shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
    }

    /// Marking a picture is for the owner and editors, as on the web. The rest is for anyone.
    private var canMark: Bool { onMark != nil && session.canEdit }
    private var hasActions: Bool { canMark || shot.link != nil || (shot.file != nil && onFile != nil) }

    private var actions: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        return VStack(spacing: 0) {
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
            if let file = shot.file, let onFile {
                if canMark || shot.link != nil { CardDivider(inset: 48) }
                Button { onFile(file) } label: {
                    action("Go to the file", icon: "doc", detail: "Open it, share it, keep it on this iPhone, add it to an album.")
                        .cardRow(chevron: true)
                }
            }
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.shared.accent)
        .background(Theme.card, in: shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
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

/// A photo that can be pinched and double-tapped to zoom. A video shows its still with a play
/// button. One marked sensitive stays blurred until it's tapped.
struct ZoomablePhoto: View {
    var shot: Shot
    var veiled = false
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

    var body: some View {
        RemoteImage(url: shot.big, fill: false) {
            RemoteImage(url: shot.thumb, fill: false) { ProgressView().tint(.white) }
        }
        .blur(radius: veiled ? 40 : 0)
        .saturation(veiled ? 0.6 : 1)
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
        .onTapGesture { if veiled { onReveal() } else { onTap() } }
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
        .accessibilityLabel(veiled ? "Sensitive \(shot.isVideo ? "video" : "photo"), blurred" : shot.isVideo ? "Video" : "Photo")
        .accessibilityHint(veiled ? "Shows it" : "")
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
