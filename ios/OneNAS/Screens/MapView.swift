import SwiftUI

/// Where the photos, the videos and the files that know their place were made: the web app's Map. What
/// would lie on one another is one pin with a count on it, and a tap on a pin shows what's there.
struct MapView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @Environment(\.verticalSizeClass) private var vertical
    @Environment(\.colorScheme) private var scheme
    /// A file to begin at: the way here from its own page.
    var from: MapPin?
    @State private var places: Loaded<Places> = .waiting
    @State private var round = Round()
    @State private var lately = MapNews()
    @State private var picked: [MapPin] = []
    /// What the map is told to look at, and how often it was told.
    @State private var target: [MapPin] = []
    @State private var asked = 0
    /// The room the card takes, while there is one.
    @State private var card: CGSize = .zero
    @State private var gallery = PlaceGallery()
    @State private var viewing: PlaceGallery.Viewing?
    @State private var pushed: Item?
    /// All that's at one place, on a page of its own.
    @State private var opened: [MapPin]?
    @AccountOption("map.show") private var usualShow: Show
    @AccountOption("map.layer") private var look: MapLook
    @AccountOption("map.cluster") private var together: Bool
    /// What's chosen at the top of the page is for this visit, as on the web.
    @State private var showChoice: Show?

    /// The web's "Show".
    enum Show: String, CaseIterable, Identifiable, OptionValue {
        case all, media, files

        var id: String { rawValue }
        var title: String {
            switch self {
            case .all: "Everything"
            case .media: "Photos & videos"
            case .files: "Files"
            }
        }
    }

    /// Everything with a place, told apart as the page's switch has it.
    struct Places: Sendable, Equatable {
        /// Another one each time something in it is different.
        var id = UUID()
        var all: [MapPin] = []
        var media: [MapPin] = []
        var files: [MapPin] = []
        /// Why Immich's part is missing.
        var trouble: String?

        init(_ pins: [MapPin], trouble: String? = nil) {
            all = pins
            media = pins.filter(\.isPicture)
            files = pins.filter { !$0.isPicture }
            self.trouble = trouble
        }

        func pins(_ show: Show) -> [MapPin] {
            switch show {
            case .all: all
            case .media: media
            case .files: files
            }
        }

        static func == (a: Places, b: Places) -> Bool { a.all == b.all && a.trouble == b.trouble }
    }

    private var config: ServerConfig? { session.config }
    private var show: Show { showChoice ?? usualShow }
    private var mode: SensitiveMode { config?.sensitiveMode ?? .blur }
    /// On its side an iPhone has room beside the map's middle, and none under it.
    private var isWide: Bool { vertical == .compact }

    var body: some View {
        LoadedView(state: places, retry: load) { places in
            if places.all.isEmpty {
                ScrollView { nothing(places) }
            } else {
                VStack(spacing: 0) {
                    head(places)
                    map(places)
                }
            }
        }
        .navigationTitle("Map")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if places.value?.all.isEmpty == false {
                ToolbarItem(placement: .topBarTrailing) { options }
            }
        }
        .modifier(PlaceViewer(gallery: gallery, viewing: $viewing, mode: mode, tell: heard, onFile: { pushed = $0 }))
        .opens($pushed) { Route.item($0) }
        .opens($opened) { pins in Pushed { PlaceView(pins: pins, tell: heard) } }
        .task { await load() }
        .onChange(of: show) {
            picked = []
            aim(at: places.value?.pins(show) ?? [])
        }
        .onChange(of: mode) {
            // What this account hides from now on goes at once, and the NAS sends the rest
            if mode == .hide {
                viewing = nil
                picked = []
                places = .waiting
            }
            Task { await load() }
        }
    }

    // ---------------------------------------------------------------- the page

    private var options: some View {
        Menu {
            Picker("Map style", selection: $look) {
                // Where the app is dark, so are the streets: a dark map would be the same one again
                ForEach(MapLook.allCases.filter { $0 != .dark || $0 == look || scheme == .light }) { Text($0.title).tag($0) }
            }
            Toggle("Group nearby pins", isOn: $together)
            // An older NAS has no such page to change
            if config?.ui != nil {
                Section { Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("map")) } }
            }
        } label: {
            Label("View", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("mapOptions")
    }

    /// What to show, and how much of it there is. On its side an iPhone has no height to spare for two lines.
    private func head(_ places: Places) -> some View {
        let layout = isWide ? AnyLayout(HStackLayout(spacing: 16)) : AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
        return layout {
            Picker("Show", selection: Binding(get: { show }, set: { showChoice = $0 })) {
                ForEach(Show.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 520)
            .accessibilityIdentifier("mapShow")
            VStack(alignment: .leading, spacing: 2) {
                Text(PlaceWords.count(places.pins(show))).foregroundStyle(Theme.muted)
                if let trouble = places.trouble { Text(trouble).foregroundStyle(Theme.warn) }
            }
            .font(.footnote)
            .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 10)
    }

    private func map(_ places: Places) -> some View {
        PinMap(pins: places.pins(show), version: "\(places.id) \(show.rawValue)", look: look, together: together, bare: mode == .show,
               client: session.client, target: target, asked: asked, under: under, picked: $picked)
            .ignoresSafeArea(edges: [.bottom, .horizontal])
            .overlay(alignment: .top) {
                if places.pins(show).isEmpty {
                    Text(show == .files ? "No files with a location." : "No photos or videos with a location.")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.ink)
                        .padding(.horizontal, 14).padding(.vertical, 9)
                        .background(.regularMaterial, in: Capsule())
                        .padding(.top, 14)
                }
            }
            .overlay(alignment: isWide ? .trailing : .bottom) {
                if !picked.isEmpty {
                    PlaceCard(pins: picked, gallery: gallery, mode: mode, isNarrow: isWide, onView: { view($0) }, onFile: { pushed = $0 },
                              onAll: { opened = picked },
                              onNearer: {
                                  // Nearer, it comes apart into others: there's nothing left for the card to tell about
                                  aim(at: picked)
                                  picked = []
                              },
                              onClose: { picked = [] })
                        .padding(isWide ? 8 : 12)
                        .onGeometryChange(for: CGSize.self) { $0.size } action: { card = $0 }
                        .transition(.move(edge: isWide ? .trailing : .bottom).combined(with: .opacity))
                }
            }
            .animation(.snappy(duration: 0.25), value: picked.isEmpty)
    }

    /// What of the map the card is over.
    private var under: PinMap.Under {
        if picked.isEmpty { return .init() }
        return isWide ? .init(side: card.width) : .init(foot: card.height)
    }

    private func nothing(_ places: Places) -> some View {
        VStack(spacing: 14) {
            if let trouble = places.trouble { SoftNote(icon: "exclamationmark.triangle", warn: true) { Text(trouble) } }
            EmptyNote(icon: "map", title: "Nothing with a location yet",
                      text: config?.immich == true
                          ? "Photos from a phone usually have one; Immich needs to finish reading them first."
                          : "Photos from a phone usually have one. They show here once OneNAS has read them.")
        }
        .padding(.horizontal, 16)
        .padding(.top, 22)
    }

    // ---------------------------------------------------------------- what's done

    private func aim(at pins: [MapPin]) {
        target = pins
        asked += 1
    }

    private func view(_ pin: MapPin) {
        guard let client = session.client else { return }
        gallery.fill(with: picked, from: client)
        viewing = .init(id: pin.id)
    }

    private func load() async {
        let before = places.value, blurs = mode == .blur
        await session.load($places, round: $round) { client in
            async let points = client.mapPoints()
            async let marked = blurs ? client.sensitiveItems() : []
            var now = try await Self.places(points, marked: marked, with: from)
            if !lately.isEmpty { now = Places(lately.puttingRight(now.all, mode), trouble: now.trouble) }
            // As it was: the map needn't be made again under somebody's finger
            if let there = places.value, there == now { return there }
            return now
        }
        guard let now = places.value else { return }
        if before != nil {
            // What isn't on the map any more can't stay on the card
            let ids = Set(picked.map(\.id))
            if !ids.isEmpty { picked = now.all.filter { ids.contains($0.id) } }
        } else if let from {
            let there = PlaceWords.same(as: from, in: now.all)
            if !Set(now.pins(show)).isSuperset(of: there) { showChoice = .all }
            aim(at: there)
            picked = there
        } else {
            aim(at: now.pins(show))
        }
    }

    /// Off the main thread: there may be fifty thousand. A file that was asked for by itself is among them,
    /// also where the NAS leaves it out.
    nonisolated private static func places(_ points: MapPoints, marked: Set<Int>, with from: MapPin?) async -> Places {
        let media = points.immich.map {
            MapPin(home: .immich($0.id), lat: $0.lat, lon: $0.lon, place: $0.place ?? "", sensitive: $0.sensitive ?? false)
        }
        // The NAS sends them in no order, and without a date. By their names backwards, what a phone took
        // comes newest first, as in Photos.
        let files = points.files.sorted { ($0.folder, $0.name) > ($1.folder, $1.name) }.map { file in
            MapPin(home: .file(file.id), lat: file.lat, lon: file.lon, name: file.name, folder: file.folder, kind: file.kind ?? "",
                   sensitive: file.sensitive ?? marked.contains(file.id),
                   track: (file.track ?? []).compactMap { $0.count == 2 ? MapPin.Step(lat: $0[0], lon: $0[1]) : nil })
        }
        let all = media + files
        let missing = from.map { PlaceWords.same(as: $0, in: all).isEmpty ? [$0] : [] } ?? []
        return Places(all + missing, trouble: points.immichError)
    }

    /// Something was done with what's at a place, and the map shows it at once.
    private func heard(_ news: ShotDeeds.News) {
        switch news.what {
        // Which of them went isn't known
        case .partly, .unsure: Task { await load() }
        // Nothing a map shows: it needn't be made again
        case .changed, .cover: break
        case .gone, .marked, .moved:
            lately.hear(news)
            if let before = places.value { places = .here(Places(before.all.after(news, mode), trouble: before.trouble)) }
            picked = picked.after(news, mode)
        }
    }
}

extension [MapPin] {
    /// What they are once something was done with some of them.
    func after(_ news: ShotDeeds.News, _ mode: SensitiveMode) -> [MapPin] {
        let gone = news.isGone(mode)
        return compactMap { pin in
            guard news.ids.contains(pin.id) else { return pin }
            if gone { return nil }
            var pin = pin
            if case .marked(let on) = news.what { pin.sensitive = on }
            if case .moved(let folder) = news.what { pin.folder = folder }
            return pin
        }
    }
}

/// What was done lately with what's on the map. An older NAS sends its files as they were for up to five
/// minutes, whatever becomes of them, and of Immich's pictures it never says which are marked: the next answer
/// would put back what's in the Trash, and show what has just been blurred. So each answer is put right with this.
struct MapNews {
    private var heard: [(news: ShotDeeds.News, at: Date)] = []
    var isEmpty: Bool { heard.isEmpty }

    /// Those five minutes, and what an answer may be on its way.
    private static let most: TimeInterval = 7 * 60

    mutating func hear(_ news: ShotDeeds.News, at: Date = .now) { heard.append((news, at)) }

    func puttingRight(_ pins: [MapPin], _ mode: SensitiveMode, now: Date = .now) -> [MapPin] {
        heard.reduce(pins) { pins, one in
            if now.timeIntervalSince(one.at) < Self.most { return pins.after(one.news, mode) }
            // The NAS knows by now, but for the marks on Immich's own
            guard case .marked = one.news.what else { return pins }
            var news = one.news
            news.ids = news.ids.filter { $0.hasPrefix("i") }
            return pins.after(news, mode)
        }
    }
}

/// How the map puts what's at a place into words.
enum PlaceWords {
    /// "1,204 photos and videos · 32 files"
    static func count(_ pins: [MapPin]) -> String {
        let pictures = pins.reduce(0) { $0 + ($1.isPicture ? 1 : 0) }, files = pins.count - pictures
        return [pictures == 1 ? "1 photo or video" : pictures > 1 ? "\(pictures.formatted()) photos and videos" : nil,
                files == 1 ? "1 file" : files > 1 ? "\(files.formatted()) files" : nil].compactMap { $0 }.joined(separator: " · ")
    }

    /// The town they were all taken in, else what their towns have in common: "North Carolina, USA".
    /// For files without a town, the folder they're all in. Empty when there's nothing to say.
    static func place(_ pins: [MapPin]) -> String {
        let towns = Set(pins.map(\.place)).subtracting([""])
        if let first = towns.first {
            var common = first.components(separatedBy: ", ")
            for town in towns.dropFirst() {
                let parts = town.components(separatedBy: ", ")
                var same = 0
                while same < min(common.count, parts.count), common[common.count - 1 - same] == parts[parts.count - 1 - same] { same += 1 }
                common = Array(common.suffix(same))
            }
            return common.joined(separator: ", ")
        }
        let folders = Set(pins.map(\.folder))
        return folders.count == 1 ? folders.first ?? "" : ""
    }

    /// What on the map is this very file. While Immich is on, the NAS leaves the pictures in the photo
    /// folders to it: then it's the picture Immich has from the same spot.
    static func same(as pin: MapPin, in pins: [MapPin]) -> [MapPin] {
        if let itself = pins.first(where: { $0.home == pin.home }) { return [itself] }
        guard pin.isPicture else { return [] }
        // To about ten meters: the two may have rounded it differently
        let near = pins.filter {
            if case .file = $0.home { return false }
            return abs($0.lat - pin.lat) < 0.0001 && abs($0.lon - pin.lon) < 0.0001
        }
        return near
    }

    /// A page's name for it: the town, or the last of the folder's names.
    static func title(_ pins: [MapPin]) -> String {
        let place = place(pins), isTown = pins.contains { !$0.place.isEmpty }
        let name = isTown ? place.components(separatedBy: ", ").first : place.split(separator: "/").last.map(String.init)
        return name.flatMap { $0.isEmpty ? nil : $0 } ?? "On the map"
    }

    /// What VoiceOver says a pin is.
    static func spoken(_ pins: [MapPin]) -> String {
        guard pins.count == 1, let pin = pins.first else { return [count(pins), place(pins)].filter { !$0.isEmpty }.joined(separator: ", ") }
        guard pin.isPicture else { return pin.name }
        return [pin.sensitive ? "Sensitive photo or video" : pin.kind == "video" ? "Video" : "Photo", pin.name, pin.place].filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

/// The pictures at a place, as the viewer takes them. The map knows where each is and little more: the
/// rest is asked for when it's looked at.
@MainActor @Observable
final class PlaceGallery {
    struct Viewing: Identifiable {
        var id: String
    }

    private(set) var shots: [Shot] = []
    /// Sensitive pictures that were tapped to show.
    var shown: Set<String> = []
    @ObservationIgnored private var asked: Set<String> = []

    func fill(with pins: [MapPin], from client: OneNASClient) {
        asked = []
        shots = pins.filter(\.isPicture).compactMap { Self.shot($0, from: client) }
    }

    static func shot(_ pin: MapPin, from client: OneNASClient) -> Shot? {
        var shot: Shot
        switch pin.home {
        case .immich(let id): shot = client.shot(Photo(id: id, place: pin.place))
        case .file:
            guard let file = pin.file else { return nil }
            shot = client.shot(file)
        }
        shot.sensitive = pin.sensitive
        return shot
    }

    /// When it was taken, with what, and whether it's a video.
    func learn(_ id: String, from client: OneNASClient) async {
        guard let before = shots.first(where: { $0.id == id }), asked.insert(id).inserted else { return }
        let got: Shot? = switch before.home {
        case .immich(let asset): (try? await client.immichPhoto(asset)).map { client.shot($0) }
        case .nas(let item): (try? await client.item(item)).map { client.shot($0) }
        }
        guard var now = got else {
            asked.remove(id)
            return
        }
        guard let i = shots.firstIndex(where: { $0.id == id }) else { return }
        // The picture on the screen stays the one it is
        (now.thumb, now.big) = (before.thumb, before.big)
        now.sensitive = shots[i].sensitive || now.sensitive
        shots[i] = now
    }

    /// Something was done with some of them.
    func hear(_ news: ShotDeeds.News, _ mode: SensitiveMode) {
        if case .marked(let on) = news.what {
            shown.subtract(news.ids)
            shots.change(news.ids) { $0.sensitive = on }
        }
        if case .moved(let folder) = news.what { shots.change(news.ids) { $0.move(to: folder) } }
        if news.isGone(mode) { shots.removeAll { news.ids.contains($0.id) } }
    }
}

/// Photos' viewer over the map, or over all there is at a place.
private struct PlaceViewer: ViewModifier {
    @Environment(Session.self) private var session
    @Bindable var gallery: PlaceGallery
    @Binding var viewing: PlaceGallery.Viewing?
    var mode: SensitiveMode
    /// The page behind keeps up with what's done with a picture here.
    var tell: ShotDeeds.Teller
    var onFile: (Item) -> Void
    /// What was done with the picture the viewer closed with.
    @State private var said: Said?

    func body(content: Content) -> some View {
        content.said($said).coveredWhenPutAway(mode == .blur && !gallery.shown.isEmpty).fullScreenCover(item: $viewing) { v in
            PhotoViewer(shots: gallery.shots, start: v.id, mode: mode, shown: $gallery.shown,
                        showsLive: session.config?.showsLivePhotos ?? true,
                        onArrive: { shot in
                            guard let client = session.client else { return }
                            Task { await gallery.learn(shot.id, from: client) }
                        },
                        onMark: session.canEdit ? { await mark($0, $1) } : nil,
                        onFile: { file in
                            viewing = nil
                            onFile(file)
                        },
                        onNews: heard)
        }
    }

    private func mark(_ shot: Shot, _ on: Bool) async -> String? {
        if let failed = await session.attempt({ try await $0.mark(shot, sensitive: on) }) { return failed }
        // Hidden means gone, also from in front of whoever has just marked it
        if mode.leavesOut(on) { viewing = nil }
        heard(ShotDeeds.News(what: .marked(on), ids: [shot.id]))
        return nil
    }

    private func heard(_ news: ShotDeeds.News) {
        // With the last picture it had, the viewer closes
        if news.closes {
            viewing = nil
            said = news.said
        }
        gallery.hear(news, mode)
        tell(news)
    }
}

/// A photo, a video or a file as a tile. One that's blurred is shown by the first tap and opened by the next.
private struct PlaceTile: View {
    @Environment(Session.self) private var session
    var pin: MapPin
    @Bindable var gallery: PlaceGallery
    var mode: SensitiveMode
    var corner: CGFloat = 6
    /// Takes a tap while tiles are being picked.
    var onPick: (() -> Void)?
    var onView: (MapPin) -> Void
    var onFile: (Item) -> Void

    var body: some View {
        let veiled = pin.isPicture && mode.veils(pin.sensitive, tapped: gallery.shown.contains(pin.id))
        Button {
            if let onPick {
                onPick()
            } else if veiled {
                withAnimation(.easeOut(duration: 0.2)) { _ = gallery.shown.insert(pin.id) }
            } else if pin.isPicture {
                onView(pin)
            } else if let file = pin.file {
                onFile(file)
            }
        } label: {
            PhotoTile(url: url, video: pin.kind == "video", veiled: veiled, tapShows: onPick == nil,
                      icon: pin.isPicture ? nil : Kind.icon(pin.kind, type: (pin.name as NSString).pathExtension.lowercased()), corner: corner,
                      oneAtATime: !pin.isPicture)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(veiled ? "Sensitive, blurred" : PlaceWords.spoken([pin]))
        .accessibilityHint(veiled && onPick == nil ? "Shows it" : "")
    }

    private var url: URL? {
        switch pin.home {
        case .immich(let id): session.client?.immichThumbURL(id, preview: false, video: false)
        case .file(let id): pin.track.isEmpty ? session.client?.thumbURL(id) : nil
        }
    }
}

/// What was tapped on the map, over the foot of it: one photo or file with what's known about it, or all
/// there is at a place.
private struct PlaceCard: View {
    @Environment(Session.self) private var session
    @Environment(\.openURL) private var openURL
    var pins: [MapPin]
    var gallery: PlaceGallery
    var mode: SensitiveMode
    /// At the side of the map, where there's less height than width.
    var isNarrow = false
    var onView: (MapPin) -> Void
    var onFile: (Item) -> Void
    var onAll: () -> Void
    var onNearer: () -> Void
    var onClose: () -> Void
    /// More about the one photo: when it was taken, and its page in Immich.
    @State private var one: Shot?
    @ScaledMetric(relativeTo: .body) private var tall = 76.0
    private var side: CGFloat { min(tall, isNarrow ? 58 : 110) }

    /// A strip is for a look. For more there's the page with all of them.
    private static let most = 40

    var body: some View {
        // At the largest text it may be taller than what's left of the map
        ViewThatFits(in: .vertical) {
            words
            ScrollView { words }.scrollBounceBehavior(.basedOnSize)
        }
        .background(Theme.card, in: shape)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Theme.line))
        .shadow(color: .black.opacity(0.35), radius: 14, y: 4)
        .frame(maxWidth: isNarrow ? 300 : 520)
        .aloud(pins.count == 1 ? "" : "\(title), \(detail)")
        // Not by the first alone: the one that's tapped next can be the first of those that were here
        .task(id: pins.count == 1 ? pins.first?.id : nil) {
            one = nil
            guard pins.count == 1, let pin = pins.first, case .immich(let id) = pin.home, let client = session.client else { return }
            let photo = try? await client.immichPhoto(id)
            if !Task.isCancelled { one = photo.map { client.shot($0) } }
        }
    }

    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: 20, style: .continuous) }

    private var words: some View {
        VStack(alignment: .leading, spacing: isNarrow ? 10 : 12) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).font(.headline).foregroundStyle(Theme.ink).lineLimit(2)
                    if !detail.isEmpty { Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(2) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                Button(action: onClose) {
                    // Of one size: the circle doesn't grow with the text
                    Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(Theme.muted)
                        .frame(width: 30, height: 30).background(Theme.field, in: Circle())
                        .contentShape(Circle().inset(by: -7))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close")
            }
            Strip(bleed: isNarrow ? 14 : 16) {
                ForEach(pins.prefix(Self.most)) { pin in
                    PlaceTile(pin: pin, gallery: gallery, mode: mode, corner: 10, onView: onView, onFile: onFile).frame(width: side, height: side)
                }
            }
            .frame(height: side)
            Flow(spacing: 8, lineSpacing: 8) { buttons }
        }
        .padding(isNarrow ? 14 : 16)
    }

    @ViewBuilder private var buttons: some View {
        if pins.count > 1 {
            Button("Show all \(pins.count.formatted())", action: onAll).buttonStyle(.primary)
            if canGoNearer { Button("Zoom in", action: onNearer).buttonStyle(.quiet) }
        } else if let pin = pins.first {
            if pin.isPicture {
                Button("View") { onView(pin) }.buttonStyle(.primary)
            } else if let file = pin.file {
                Button("Open") { onFile(file) }.buttonStyle(.primary)
            }
            if let link = one?.link { Button("Open in Immich") { openURL(link) }.buttonStyle(.quiet) }
        }
    }

    private var title: String {
        if pins.count > 1 {
            let place = PlaceWords.place(pins)
            return place.isEmpty ? PlaceWords.count(pins) : place
        }
        guard let pin = pins.first else { return "" }
        return [pin.name, pin.place].first { !$0.isEmpty } ?? "Photo"
    }

    private var detail: String {
        if pins.count > 1 { return PlaceWords.place(pins).isEmpty ? "" : PlaceWords.count(pins) }
        guard let pin = pins.first else { return "" }
        if case .file = pin.home { return pin.folder.isEmpty ? "Top folder" : pin.folder }
        return one?.taken?.asLongMoment ?? " "
    }

    /// Whether zooming in could tell them apart, or they were all taken on the same spot.
    private var canGoNearer: Bool {
        guard let area = MapGroups.bounds(of: pins.map { MapGroups.Spot(lat: $0.lat, lon: $0.lon) }) else { return false }
        return max(area.width, area.height) > 400
    }
}

/// All there is at one place, as a page of tiles.
struct PlaceView: View {
    @Environment(Session.self) private var session
    var pins: [MapPin]
    /// The map behind keeps up with what's done here.
    var tell: ShotDeeds.Teller
    @State private var gallery = PlaceGallery()
    @State private var viewing: PlaceGallery.Viewing?
    @State private var pushed: Item?
    /// The pins as they are since something was done with some of them here.
    @State private var changed: [MapPin]?
    @State private var picks = Picks()
    @State private var deeds = ShotDeeds()
    @State private var width: CGFloat = 0
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }
    private var all: [MapPin] { (changed ?? pins).filter { !mode.leavesOut($0.sensitive) } }

    var body: some View {
        let pins = all
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text(PlaceWords.count(pins)).font(.footnote).foregroundStyle(Theme.muted)
                LazyVGrid(columns: PhotoTile.columns(.nearest(tileChoice), in: width), spacing: PhotoTile.gap) {
                    ForEach(pins) { tile($0) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 28)
            .frame(maxWidth: 1180)
            .frame(maxWidth: .infinity)
        }
        .shotDesk(deeds, $picks, of: picks.on ? pins.compactMap(shot) : [], heard)
        .navigationTitle(picks.on ? picks.title(pins.allSatisfy(\.isPicture) ? "photos" : "files") : PlaceWords.title(pins))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if picks.on {
                PicksTools(picks: $picks, all: pins.map(\.id))
            } else {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Select") { picks.start() }.disabled(pins.isEmpty).accessibilityIdentifier("placeSelect")
                }
            }
        }
        .modifier(PlaceViewer(gallery: gallery, viewing: $viewing, mode: mode, tell: heard, onFile: { pushed = $0 }))
        .opens($pushed) { Route.item($0) }
    }

    private func tile(_ pin: MapPin) -> some View {
        let shot = shot(pin), veiled = pin.isPicture && mode.veils(pin.sensitive, tapped: gallery.shown.contains(pin.id))
        return PlaceTile(pin: pin, gallery: gallery, mode: mode, onPick: picks.on ? { picks.tap(pin.id) } : nil, onView: view, onFile: { pushed = $0 })
            .pickable(picks, pin.id, away: shot.map { ShotDeeds.isAway($0, on: session.client) } ?? false)
            .heldForMenu(shot, veiled: veiled, $picks, deeds, session, open: { pushed = $0 }, tell: heard)
    }

    private func shot(_ pin: MapPin) -> Shot? { session.client.flatMap { PlaceGallery.shot(pin, from: $0) } }

    private func heard(_ news: ShotDeeds.News) {
        withAnimation(.easeOut(duration: 0.2)) { changed = (changed ?? pins).after(news, mode) }
        if case .marked = news.what { gallery.shown.subtract(news.ids) }
        tell(news)
        if news.what == .partly || news.what == .unsure { Task { await look() } }
    }

    /// Some of them went, and which isn't known: the NAS says what still has a place.
    private func look() async {
        var there: MapPoints?
        _ = await session.attempt { there = try await $0.mapPoints() }
        guard let there else { return }
        let ids = Set(there.immich.map { MapPin(home: .immich($0.id), lat: 0, lon: 0).id } + there.files.map { MapPin(home: .file($0.id), lat: 0, lon: 0).id })
        changed = (changed ?? pins).filter { ids.contains($0.id) }
    }

    private func view(_ pin: MapPin) {
        guard let client = session.client else { return }
        gallery.fill(with: all, from: client)
        viewing = .init(id: pin.id)
    }
}
