import MapKit
import SwiftUI

// What the Map is drawn with: its pins, which of them stand for others while they'd lie on one
// another, and Apple's map under them. SwiftUI's own Map can't put pins together, and MapKit's way of
// doing it makes a view for every pin in sight first: with a life's photos, that's tens of thousands.

/// Something on the map: a photo or video of Immich's, or a file on the NAS that says where it was made.
struct MapPin: Sendable, Identifiable, Hashable {
    enum Home: Sendable, Hashable {
        case immich(String)
        case file(Int)
    }

    /// A point on a track's way.
    struct Step: Sendable, Hashable {
        var lat: Double
        var lon: Double
    }

    var home: Home
    var lat: Double
    var lon: Double
    /// A file's name. Of its own photos Immich says only where they were taken.
    var name = ""
    /// "Asheville, North Carolina, USA", from Immich.
    var place = ""
    /// The folder a file is in.
    var folder = ""
    var kind = ""
    var sensitive = false
    /// The way a GPS track went.
    var track: [Step] = []

    /// The name Photos' viewer knows the same picture by.
    var id: String {
        switch home {
        case .immich(let id): "i\(id)"
        case .file(let id): "n\(id)"
        }
    }

    /// A photo or a video, which opens in the viewer. Anything else opens its own page.
    var isPicture: Bool {
        if case .immich = home { return true }
        return kind == "image" || kind == "video"
    }

    /// The file, as far as the map knows it: enough for its page to begin with.
    var file: Item? {
        guard case .file(let id) = home else { return nil }
        return Item(id: id, path: folder.isEmpty ? name : folder + "/" + name, name: name, kind: kind.isEmpty ? nil : kind)
    }
}

/// Which pins are drawn as one: those that would lie on one another, with how many there are.
enum MapGroups {
    /// A place in MapKit's own flat measure of the world, which is the same size all over at one zoom.
    struct Spot: Sendable, Equatable {
        var x: Double
        var y: Double

        init(x: Double, y: Double) { (self.x, self.y) = (x, y) }

        init(lat: Double, lon: Double) {
            // The flat map ends short of the poles
            let point = MKMapPoint(CLLocationCoordinate2D(latitude: min(85, max(-85, lat)), longitude: min(180, max(-180, lon))))
            self.init(x: point.x, y: point.y)
        }
    }

    struct Group: Sendable, Equatable {
        /// Their places in the list they came in, lowest first.
        var members: [Int]
        /// In the middle of them.
        var x: Double
        var y: Double
    }

    /// Every spot, each in one group, a spot by itself in a group of its own. The first that's left
    /// takes in all that are left within `reach` of it, and so on.
    static func groups(of spots: [Spot], within reach: Double) -> [Group] {
        struct Cell: Hashable {
            var x: Int
            var y: Int
        }
        guard reach > 0 else { return spots.enumerated().map { Group(members: [$0.offset], x: $0.element.x, y: $0.element.y) } }
        func cell(_ spot: Spot) -> Cell { Cell(x: Int((spot.x / reach).rounded(.down)), y: Int((spot.y / reach).rounded(.down))) }

        // In squares as wide as the reach, what's near a spot is in its own or one of the eight around it
        var cells: [Cell: [Int]] = [:]
        for (i, spot) in spots.enumerated() { cells[cell(spot), default: []].append(i) }
        var taken = [Bool](repeating: false, count: spots.count)
        var groups: [Group] = []
        for i in spots.indices where !taken[i] {
            let middle = spots[i], home = cell(middle)
            var group = Group(members: [], x: 0, y: 0)
            for x in home.x - 1...home.x + 1 {
                for y in home.y - 1...home.y + 1 {
                    guard let here = cells[Cell(x: x, y: y)] else { continue }
                    var left: [Int] = []
                    for j in here {
                        let dx = spots[j].x - middle.x, dy = spots[j].y - middle.y
                        if dx * dx + dy * dy <= reach * reach {
                            taken[j] = true
                            group.members.append(j)
                            group.x += spots[j].x
                            group.y += spots[j].y
                        } else {
                            left.append(j)
                        }
                    }
                    // Each is looked at until it's taken, and never again
                    cells[Cell(x: x, y: y)] = left
                }
            }
            group.x /= Double(group.members.count)
            group.y /= Double(group.members.count)
            group.members.sort()
            groups.append(group)
        }
        return groups
    }

    /// The groups are worked out for steps of half a zoom level, so they hold still while the map is
    /// moved or zoomed a little. `scale` is how much of the map one point of the screen shows.
    static func step(at scale: Double) -> Int { Int((log2(max(scale, 0.001)) * 2).rounded(.up)) }

    /// How far a pin reaches at a step, for one that takes up `points` of the screen.
    static func reach(at step: Int, points: Double) -> Double { points * pow(2, Double(step) / 2) }

    /// The smallest rectangle with all of these in it. Nil for none.
    static func bounds(of spots: [Spot]) -> MKMapRect? {
        guard let first = spots.first else { return nil }
        var (left, right, top, bottom) = (first.x, first.x, first.y, first.y)
        for spot in spots {
            (left, right) = (min(left, spot.x), max(right, spot.x))
            (top, bottom) = (min(top, spot.y), max(bottom, spot.y))
        }
        return MKMapRect(x: left, y: top, width: right - left, height: bottom - top)
    }

    /// "240", "1.2k": how many a pin stands for, as the web writes it.
    static func short(_ count: Int) -> String {
        guard count > 999 else { return String(count) }
        let hundreds = (Double(count) / 100).rounded()
        return hundreds.truncatingRemainder(dividingBy: 10) == 0 ? "\(Int(hundreds / 10))k" : String(format: "%.1fk", hundreds / 10)
    }
}

/// The map's look: the web's "Map style".
enum MapLook: String, CaseIterable, Identifiable, OptionValue {
    case street, satellite, dark

    var id: String { rawValue }

    var title: String {
        switch self {
        case .street: "Streets"
        case .satellite: "Satellite"
        case .dark: "Dark"
        }
    }
}

/// Apple's map with the pins on it. A tap on one picks it, and all it stands for; a tap beside them
/// lets go.
struct PinMap: UIViewRepresentable {
    var pins: [MapPin]
    /// Other words for another list of pins: comparing the lists themselves would take too long.
    var version: String
    var look: MapLook
    /// Off, only pins right on top of one another are drawn as one.
    var together: Bool
    /// The pictures the map may show as they are, though they're marked sensitive.
    var bare: Bool
    var client: OneNASClient?
    /// What to have in sight. `asked` goes up each time: the map is the person's to move in between.
    var target: [MapPin]
    var asked: Int
    /// How much of the map the page draws over: at its foot, above the tabs, or at its right side.
    var under: PinMap.Under = .init()
    /// The app's color. Here so the map hears of another one being picked: the pins are drawn by hand.
    var color: UInt32 = Theme.shared.pick
    @Binding var picked: [MapPin]

    struct Under: Equatable {
        var foot: CGFloat = 0
        var side: CGFloat = 0
    }

    func makeCoordinator() -> Keeper { Keeper(self) }

    func makeUIView(context: Context) -> MKMapView {
        let map = SizedMap()
        map.delegate = context.coordinator
        map.isPitchEnabled = false
        map.isRotateEnabled = false
        map.showsCompass = false
        map.register(PinView.self, forAnnotationViewWithReuseIdentifier: PinView.name)
        context.coordinator.attach(to: map)
        // Nothing can be looked at before the map has a size
        map.sized = { [weak keeper = context.coordinator] in keeper?.sized() }
        return map
    }

    func updateUIView(_ map: MKMapView, context: Context) {
        context.coordinator.update(to: self)
    }

    static func dismantleUIView(_ map: MKMapView, coordinator: Keeper) {
        map.delegate = nil
        (map as? SizedMap)?.sized = nil
    }

    /// Says when it has a size, and when that changes.
    private final class SizedMap: MKMapView {
        var sized: (() -> Void)?
        private var last = CGSize.zero

        override func layoutSubviews() {
            super.layoutSubviews()
            guard bounds.size != last, bounds.width > 0, bounds.height > 0 else { return }
            last = bounds.size
            sized?()
        }
    }
}

extension PinMap {
    /// Keeps the map's pins to what's in sight, and to the groups for how far it's zoomed in.
    @MainActor
    final class Keeper: NSObject, MKMapViewDelegate, UIGestureRecognizerDelegate {
        private var page: PinMap
        private weak var map: MKMapView?
        private var version: String?
        private var asked: Int?
        private var together: Bool?
        private var look: MapLook?
        private var bare: Bool?
        private var spots: [MapGroups.Spot] = []
        /// The groups at each step they were worked out for.
        private var groups: [Int: [MapGroups.Group]] = [:]
        private var working: Set<Int> = []
        /// What's on the map now, for which step, and how far around the screen it reaches.
        private var notes: [PinNote.Key: PinNote] = [:]
        private var step: Int?
        private var covered = MKMapRect.null
        /// Goes up when the pins or the way they're put together change, so what was being worked out
        /// for the old ones is dropped.
        private var round = 0
        /// The view was asked to look somewhere before it had a size.
        private var looksAt: (() -> Void)?
        /// Finding out how far a place is, without going there yet.
        private var isTrying = false

        init(_ page: PinMap) { self.page = page }

        func attach(to map: MKMapView) {
            self.map = map
            let tap = UITapGestureRecognizer(target: self, action: #selector(tapped))
            // A double tap zooms: it isn't two taps beside the pins
            let twice = UITapGestureRecognizer()
            twice.numberOfTapsRequired = 2
            twice.cancelsTouchesInView = false
            twice.delegate = self
            tap.require(toFail: twice)
            tap.cancelsTouchesInView = false
            tap.delegate = self
            map.addGestureRecognizer(twice)
            map.addGestureRecognizer(tap)
        }

        func update(to page: PinMap) {
            let before = self.page.picked.first?.id, under = self.page.under, color = self.page.color
            self.page = page
            guard let map else { return }
            if look != page.look { dress(map) }
            if version != page.version { start(over: map) }
            if together != page.together || bare != page.bare {
                together = page.together
                bare = page.bare
                regroup(map)
            }
            if before != page.picked.first?.id { mark() }
            if color != page.color { recolor(map) }
            if asked != page.asked {
                look(at: page.target, animated: asked != nil)
                asked = page.asked
            }
            if !page.picked.isEmpty, before != page.picked.first?.id || under != page.under { uncover(map) }
        }

        /// What was picked isn't left under the card that tells about it.
        private func uncover(_ map: MKMapView) {
            guard page.under != PinMap.Under(), let note = notes.values.first(where: isPicked) else { return }
            let at = map.convert(note.coordinate, toPointTo: map), size = map.bounds.size, edges = map.safeAreaInsets
            guard CGRect(origin: .zero, size: size).contains(at) else { return }
            let lowest = size.height - edges.bottom - page.under.foot - 40, farthest = size.width - edges.right - page.under.side - 40
            let down = page.under.foot > 0 && lowest > 40 ? max(0, at.y - lowest) : 0
            let along = page.under.side > 0 && farthest > 40 ? max(0, at.x - farthest) : 0
            guard down > 0 || along > 0 else { return }
            let scale = Self.scale(of: map)
            var center = MKMapPoint(map.centerCoordinate)
            center.x += along * scale
            center.y += down * scale
            map.setCenter(center.coordinate, animated: true)
        }

        /// How much of the world one point of the screen shows. The map's own `visibleMapRect` is only
        /// what's beside the bars and the iPhone's round corners.
        private static func scale(of map: MKMapView) -> Double {
            func x(_ by: CGFloat) -> Double {
                MKMapPoint(map.convert(CGPoint(x: map.bounds.midX + by, y: map.bounds.midY), toCoordinateFrom: map)).x
            }
            let wide = x(40) - x(-40)
            // Past the 180th meridian it begins again from the other side
            return max(0.001, (wide > 0 ? wide : wide + MKMapRect.world.width) / 80)
        }

        private func dress(_ map: MKMapView) {
            look = page.look
            switch page.look {
            case .satellite:
                let photographed = MKHybridMapConfiguration()
                photographed.pointOfInterestFilter = .excludingAll
                map.preferredConfiguration = photographed
            case .street, .dark:
                // Quiet, and without the shops: the photos are what's looked for
                let plain = MKStandardMapConfiguration(emphasisStyle: .muted)
                plain.pointOfInterestFilter = .excludingAll
                map.preferredConfiguration = plain
            }
            map.overrideUserInterfaceStyle = page.look == .dark ? .dark : .unspecified
        }

        // ---------------------------------------------------------------- the pins

        private func start(over map: MKMapView) {
            version = page.version
            spots = page.pins.map { MapGroups.Spot(lat: $0.lat, lon: $0.lon) }
            map.removeOverlays(map.overlays)
            for pin in page.pins where pin.track.count > 1 {
                let way = pin.track.map { CLLocationCoordinate2D(latitude: $0.lat, longitude: $0.lon) }
                map.addOverlay(MKPolyline(coordinates: way, count: way.count))
            }
            together = page.together
            bare = page.bare
            regroup(map)
        }

        private func regroup(_ map: MKMapView) {
            round += 1
            groups = [:]
            working = []
            map.removeAnnotations(Array(notes.values))
            notes = [:]
            step = nil
            covered = .null
            refresh()
        }

        /// Puts on the map what's in sight and a little around it, and takes off what no longer is.
        private func refresh() {
            guard let map, map.bounds.width > 0, !spots.isEmpty, !isTrying else { return }
            let seen = map.visibleMapRect
            let now = MapGroups.step(at: Self.scale(of: map))
            if now == step, covered.contains(seen) { return }
            guard let ready = groups[now] else { return workOut(now) }
            step = now
            covered = seen.insetBy(dx: -seen.width * 0.35, dy: -seen.height * 0.35)
            var wanted: [PinNote.Key: MapGroups.Group] = [:]
            for group in ready where Self.isIn(covered, group) { wanted[PinNote.Key(group)] = group }
            let gone = notes.filter { wanted[$0.key] == nil }
            map.removeAnnotations(Array(gone.values))
            for key in gone.keys { notes[key] = nil }
            var fresh: [PinNote] = []
            for (key, group) in wanted where notes[key] == nil {
                let note = PinNote(key, group)
                notes[key] = note
                fresh.append(note)
            }
            map.addAnnotations(fresh)
        }

        /// East and west of the 180th meridian the same place goes by two numbers.
        private static func isIn(_ rect: MKMapRect, _ group: MapGroups.Group) -> Bool {
            let world = MKMapRect.world.width
            return [0, -world, world].contains { rect.contains(MKMapPoint(x: group.x + $0, y: group.y)) }
        }

        /// Off the main thread: with fifty thousand photos it takes a moment, and the map is moving.
        /// What's on it stays meanwhile.
        private func workOut(_ step: Int) {
            guard working.insert(step).inserted else { return }
            let mine = round, spots = spots
            let reach = MapGroups.reach(at: step, points: page.together ? 56 : 22)
            Task {
                let found = await Task.detached(priority: .userInitiated) { MapGroups.groups(of: spots, within: reach) }.value
                guard mine == round else { return }
                working.remove(step)
                groups[step] = found
                // Zoomed all the way in and out, every step would be a lot to keep
                if groups.count > 5, let far = groups.keys.max(by: { abs($0 - step) < abs($1 - step) }) { groups[far] = nil }
                refresh()
            }
        }

        func mapViewDidChangeVisibleRegion(_ map: MKMapView) { refresh() }

        // ---------------------------------------------------------------- where to look

        /// The map has another size. The first time, it can look where it was asked to.
        func sized() {
            if let look = looksAt {
                looksAt = nil
                look()
            }
            refresh()
        }

        /// Has these in sight, no closer than shows what's around them.
        private func look(at pins: [MapPin], animated: Bool) {
            guard let map else { return }
            guard map.bounds.width > 0 else {
                looksAt = { [weak self] in self?.look(at: pins, animated: false) }
                return
            }
            var spots = pins.map { MapGroups.Spot(lat: $0.lat, lon: $0.lon) }
            for pin in pins { spots += pin.track.map { MapGroups.Spot(lat: $0.lat, lon: $0.lon) } }
            guard var rect = MapGroups.bounds(of: spots) else { return }
            // A part of a town, as close as the web goes by itself
            let least = 32 * min(map.bounds.width, map.bounds.height)
            rect = rect.insetBy(dx: min(0, (rect.width - least) / 2), dy: min(0, (rect.height - least) / 2))
            // First without being seen: how much of the world fits is the map's to say
            let before = map.camera.copy() as? MKMapCamera
            isTrying = true
            // Room for a pin at the edge, with its count. On its side an iPhone has less to give.
            let above = min(48, map.bounds.height * 0.14)
            map.setVisibleMapRect(rect, edgePadding: UIEdgeInsets(top: above, left: 40, bottom: above, right: 40), animated: false)
            // Photos from all over the world don't fit on an iPhone: then where most of them are
            if !map.visibleMapRect.contains(rect), let most = MapGroups.groups(of: spots, within: rect.width / 8).max(by: { $0.members.count < $1.members.count }) {
                map.setCenter(MKMapPoint(x: most.x, y: most.y).coordinate, animated: false)
            }
            if animated, let before, let there = map.camera.copy() as? MKMapCamera {
                map.setCamera(before, animated: false)
                isTrying = false
                map.setCamera(there, animated: true)
            } else {
                isTrying = false
                refresh()
            }
        }

        // ---------------------------------------------------------------- the pins' looks

        func mapView(_ map: MKMapView, viewFor annotation: any MKAnnotation) -> MKAnnotationView? {
            guard let note = annotation as? PinNote else { return nil }
            let view = map.dequeueReusableAnnotationView(withIdentifier: PinView.name, for: note)
            if let view = view as? PinView { dress(view, for: note) }
            return view
        }

        /// Another color was picked while the map was open: what's on it already is drawn again.
        private func recolor(_ map: MKMapView) {
            for note in notes.values {
                if let view = map.view(for: note) as? PinView { dress(view, for: note) }
            }
        }

        private func dress(_ view: PinView, for note: PinNote) {
            let all = page.pins, pins = note.members.lazy.map { all[$0] }
            // A picture that may be seen stands for the group before one that's kept covered
            let face = pins.first { $0.isPicture && (page.bare || !$0.sensitive) } ?? pins.first { $0.track.isEmpty } ?? all[note.members[0]]
            let covered = face.isPicture && face.sensitive && !page.bare
            view.show(face, url: covered ? nil : url(of: face), covered: covered, count: note.members.count, from: page.client)
            view.isPicked = isPicked(note)
            view.accessibilityLabel = PlaceWords.spoken(note.members.map { all[$0] })
        }

        private func url(of pin: MapPin) -> URL? {
            switch pin.home {
            case .immich(let id): page.client?.immichThumbURL(id, preview: false, video: false)
            // A document is drawn page by page, and a track has nothing to draw
            case .file(let id): pin.isPicture ? page.client?.thumbURL(id) : nil
            }
        }

        private func isPicked(_ note: PinNote) -> Bool {
            guard let first = page.picked.first, note.members.count == page.picked.count else { return false }
            return note.members.contains { page.pins[$0].id == first.id }
        }

        private func mark() {
            guard let map else { return }
            for note in notes.values {
                if let view = map.view(for: note) as? PinView { view.isPicked = isPicked(note) }
            }
        }

        func mapView(_ map: MKMapView, didAdd views: [MKAnnotationView]) {
            for view in views where view is PinView {
                view.alpha = 0
                UIView.animate(withDuration: 0.18, delay: 0, options: [.allowUserInteraction]) { view.alpha = 1 }
            }
        }

        func mapView(_ map: MKMapView, rendererFor overlay: any MKOverlay) -> MKOverlayRenderer {
            guard let way = overlay as? MKPolyline else { return MKOverlayRenderer(overlay: overlay) }
            let pen = MKPolylineRenderer(polyline: way)
            pen.strokeColor = PinView.trackColor
            pen.lineWidth = 3
            pen.alpha = 0.9
            return pen
        }

        // ---------------------------------------------------------------- taps

        func mapView(_ map: MKMapView, didSelect annotation: any MKAnnotation) {
            guard let note = annotation as? PinNote else { return }
            // Picked is this page's own to keep: the pin may go and another stand for the same photos
            map.deselectAnnotation(note, animated: false)
            page.picked = note.members.map { page.pins[$0] }
        }

        /// Beside the pins: on the line of a track, which is as good as its pin, or on nothing.
        @objc private func tapped(_ tap: UITapGestureRecognizer) {
            guard let map else { return }
            page.picked = track(at: tap.location(in: map), on: map).map { [$0] } ?? []
        }

        private func track(at point: CGPoint, on map: MKMapView) -> MapPin? {
            let scale = Self.scale(of: map)
            let at = MKMapPoint(map.convert(point, toCoordinateFrom: map))
            var best: (pin: MapPin, distance: Double)?
            for pin in page.pins where pin.track.count > 1 {
                let way = pin.track.map { MapGroups.Spot(lat: $0.lat, lon: $0.lon) }
                for (a, b) in zip(way, way.dropFirst()) {
                    let distance = Self.distance(from: MapGroups.Spot(x: at.x, y: at.y), to: a, b) / scale
                    if distance < 16, distance < best?.distance ?? .infinity { best = (pin, distance) }
                }
            }
            return best?.pin
        }

        /// From a spot to the nearest point of the line between two others.
        nonisolated static func distance(from p: MapGroups.Spot, to a: MapGroups.Spot, _ b: MapGroups.Spot) -> Double {
            let dx = b.x - a.x, dy = b.y - a.y
            let length = dx * dx + dy * dy
            let t = length > 0 ? min(1, max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / length)) : 0
            return hypot(p.x - a.x - t * dx, p.y - a.y - t * dy)
        }

        func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
            var view = touch.view
            while let one = view {
                if one is MKAnnotationView { return false }
                view = one.superview
            }
            return true
        }

        func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool { true }
    }
}

/// One pin on the map, and the places in the list of what it stands for.
@MainActor
private final class PinNote: NSObject, MKAnnotation {
    /// The same for the same photos in the same place, whatever step they were put together for: such a
    /// pin stays as it is when the map is zoomed.
    struct Key: Hashable {
        var first: Int
        var count: Int
        var x: Int
        var y: Int

        init(_ group: MapGroups.Group) {
            first = group.members[0]
            count = group.members.count
            x = Int(group.x.rounded())
            y = Int(group.y.rounded())
        }
    }

    let key: Key
    let members: [Int]
    let coordinate: CLLocationCoordinate2D

    init(_ key: Key, _ group: MapGroups.Group) {
        self.key = key
        members = group.members
        coordinate = MKMapPoint(x: group.x, y: group.y).coordinate
    }
}

/// A pin's look: its picture on a small card with a white edge, as the web draws it, and for a group how
/// many it stands for. A track is a dot in the color of its line, where it begins.
private final class PinView: MKAnnotationView {
    static let name = "pin"
    static let trackColor = UIColor(hex: 0xe0892b)

    private let card = UIView()
    private let picture = UIImageView()
    private let symbol = UIImageView()
    private let badge = UILabel()
    private var job: Task<Void, Never>?

    var isPicked = false { didSet { if oldValue != isPicked { edge() } } }

    override init(annotation: (any MKAnnotation)?, reuseIdentifier: String?) {
        super.init(annotation: annotation, reuseIdentifier: reuseIdentifier)
        displayPriority = .required
        collisionMode = .none
        canShowCallout = false
        isAccessibilityElement = true
        accessibilityTraits = .button
        card.layer.cornerCurve = .continuous
        card.layer.shadowColor = UIColor.black.cgColor
        card.layer.shadowOpacity = 0.45
        card.layer.shadowRadius = 5
        card.layer.shadowOffset = CGSize(width: 0, height: 2)
        picture.contentMode = .scaleAspectFill
        picture.clipsToBounds = true
        picture.layer.cornerCurve = .continuous
        symbol.contentMode = .center
        symbol.preferredSymbolConfiguration = UIImage.SymbolConfiguration(pointSize: 17, weight: .medium)
        badge.font = .systemFont(ofSize: 12, weight: .bold)
        badge.textAlignment = .center
        badge.clipsToBounds = true
        addSubview(card)
        card.addSubview(picture)
        card.addSubview(symbol)
        addSubview(badge)
    }

    required init?(coder: NSCoder) { fatalError("made in code") }

    func show(_ pin: MapPin, url: URL?, covered: Bool, count: Int, from client: OneNASClient?) {
        let isTrack = count == 1 && !pin.track.isEmpty
        let side: CGFloat = count > 1 ? 54 : 46
        frame = CGRect(origin: frame.origin, size: CGSize(width: side, height: side))
        let drawn = isTrack ? bounds.insetBy(dx: 13, dy: 13) : bounds
        card.frame = drawn
        card.layer.cornerRadius = isTrack ? drawn.width / 2 : 11
        card.layer.shadowPath = UIBezierPath(roundedRect: card.bounds, cornerRadius: card.layer.cornerRadius).cgPath
        card.backgroundColor = isTrack ? Self.trackColor : UIColor(Theme.card)
        picture.frame = card.bounds.insetBy(dx: 2.5, dy: 2.5)
        picture.layer.cornerRadius = 8.5
        symbol.frame = card.bounds
        symbol.tintColor = UIColor(covered ? Theme.muted : Theme.shared.accent)
        symbol.image = isTrack ? nil : UIImage(systemName: covered ? "eye.slash.fill" : Kind.icon(pin.kind.isEmpty ? "image" : pin.kind, type: (pin.name as NSString).pathExtension.lowercased()))
        badge.isHidden = count < 2
        if count > 1 {
            badge.text = MapGroups.short(count)
            badge.textColor = UIColor(Theme.shared.accentInk)
            badge.backgroundColor = UIColor(Theme.shared.fill)
            let size = badge.intrinsicContentSize
            let width = max(22, size.width + 12)
            badge.frame = CGRect(x: side - width + 10, y: -9, width: width, height: 22)
            badge.layer.cornerRadius = 11
        }
        // More on top of fewer
        zPriority = count > 1 ? .max : .defaultUnselected
        edge()
        fetch(url, from: client)
    }

    private func edge() {
        card.layer.borderWidth = isPicked ? 3 : 2.5
        card.layer.borderColor = (isPicked ? UIColor(Theme.shared.accent).resolvedColor(with: traitCollection) : .white).cgColor
        transform = isPicked ? CGAffineTransform(scaleX: 1.12, y: 1.12) : .identity
    }

    private func fetch(_ url: URL?, from client: OneNASClient?) {
        job?.cancel()
        job = nil
        picture.image = url.flatMap { PinPictures.shared.ready($0) }
        symbol.isHidden = picture.image != nil
        guard picture.image == nil, let url, let client else { return }
        job = Task { [weak self] in
            let got = await PinPictures.shared.picture(url, from: client)
            guard !Task.isCancelled, let self, let got else { return }
            // The symbol stood in for it until now
            UIView.transition(with: card, duration: 0.15, options: [.transitionCrossDissolve, .allowUserInteraction]) {
                self.picture.image = got
                self.symbol.isHidden = true
            }
        }
    }

    /// Off the map, it wants no picture any more.
    override func didMoveToSuperview() {
        super.didMoveToSuperview()
        if superview == nil {
            job?.cancel()
            job = nil
        }
    }

    /// The edge and the count reach past the square, and so may a finger.
    override func point(inside point: CGPoint, with event: UIEvent?) -> Bool { bounds.insetBy(dx: -4, dy: -4).contains(point) }
}

/// The pins' pictures, cut down to the size of a pin: as they come from the NAS a screenful of them
/// would take a hundred times the room.
@MainActor
private final class PinPictures {
    static let shared = PinPictures()
    private let kept = NSCache<NSURL, UIImage>()

    init() { kept.countLimit = 1500 }

    func ready(_ url: URL) -> UIImage? { kept.object(forKey: url as NSURL) }

    func picture(_ url: URL, from client: OneNASClient) async -> UIImage? {
        if let ready = ready(url) { return ready }
        guard let whole = await Pictures.shared.image(url, from: client), !Task.isCancelled else { return nil }
        let small = await Task.detached(priority: .utility) { Self.cut(whole) }.value
        kept.setObject(small, forKey: url as NSURL)
        return small
    }

    nonisolated private static func cut(_ image: UIImage) -> UIImage {
        let side: CGFloat = 52, scale = side / max(1, min(image.size.width, image.size.height))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 3
        return UIGraphicsImageRenderer(size: CGSize(width: side, height: side), format: format).image { _ in
            image.draw(in: CGRect(x: (side - size.width) / 2, y: (side - size.height) / 2, width: size.width, height: size.height))
        }
    }
}
