import AVKit
import SwiftUI

// What the video player is made of: its words and rules as the web app's player has them
// (app/web/src/player.ts), subtitles read from WebVTT, and the pieces drawn over the picture.

// MARK: - Words and rules

extension Watching {
    /// The speeds the web's player offers.
    static let speeds: [Double] = [0.75, 1, 1.25, 1.5, 2]

    /// Where the web keeps the size last picked ("vheight", in each browser), and so where this
    /// iPhone does.
    static let heightKey = "vheight"

    /// "1.25×"
    static func speedWords(_ speed: Double) -> String { String(format: "%g×", speed) }

    /// "S1 E3", or "Special 3" for an episode outside the seasons. Nil when it has no number.
    static func code(season: Int?, episode: Double?) -> String? {
        guard let episode else { return nil }
        let number = String(format: "%g", episode)
        guard let season, season > 0 else { return "Special \(number)" }
        return "S\(season) E\(number)"
    }

    /// A film or an episode in the player's queue, and what the player calls it.
    struct Entry: Identifiable, Hashable, Sendable {
        var item: Item
        /// The film's name, or the show's.
        var title: String
        /// An episode's own line under that: "S1 E3 · The Lighthouse Keeper".
        var detail: String?

        var id: Int { item.id }

        /// Both on one line, for where there's only one: "Tidewater · S1 E3 · The Lighthouse Keeper".
        var line: String { [title, detail ?? ""].filter { !$0.isEmpty }.joined(separator: " · ") }

        init(item: Item, title: String, detail: String? = nil) {
            self.item = item
            self.title = title
            self.detail = detail
        }

        /// A file known only by its own name.
        init(_ item: Item) { self.init(item: item, title: item.displayName) }
    }

    /// The queue a file from the Library plays in, as the web's playVideo makes it: a show's
    /// numbered episodes in the NAS's order (with the one being played, numbered or not), each
    /// named for the show; a film alone, under the film's name.
    static func queue(_ one: LibOne, playing id: Int) -> [Entry] {
        let name = one.title ?? ""
        guard one.kind == "show" else {
            return one.files.filter { $0.id == id }.map { Entry(item: one.plays($0), title: name.isEmpty ? $0.title : name) }
        }
        return one.files.filter { $0.episode != nil || $0.id == id }.map { file in
            let line = [code(season: file.season, episode: file.episode) ?? "", file.title].filter { !$0.isEmpty }.joined(separator: " · ")
            return name.isEmpty ? Entry(item: one.plays(file), title: line) : Entry(item: one.plays(file), title: name, detail: line)
        }
    }

    /// A size in the Quality menu. 0 is the picture as it is, or as tall as the NAS converts.
    struct Quality: Identifiable, Hashable, Sendable {
        var height: Int
        /// "Original (1080p)", "720p, less data"
        var words: String
        /// The same where there's little room: "Original", "720p"
        var short: String

        var id: Int { height }
    }

    /// The sizes the Quality menu offers, worked out as the web's player does: what the film
    /// arrives as when nothing smaller is asked for ("Original" when its picture comes untouched,
    /// "Best" when the NAS has to convert it, which it does no taller than `most`), then each
    /// smaller size the NAS makes. `asIs` is whether this iPhone plays the file without help.
    static func qualities(_ info: PlayInfo, most: Int, asIs: Bool) -> [Quality] {
        let tall = info.video?.height ?? 0
        let untouched = info.copyable || asIs
        let top = untouched ? tall : min(tall, most)
        let name = untouched ? "Original" : "Best"
        let first = Quality(height: 0, words: name + (top > 0 ? " (\(top)p)" : ""), short: name)
        return [first] + [2160, 1080, 720, 480].filter { $0 < top && $0 <= most }.map {
            Quality(height: $0, words: "\($0)p, less data", short: "\($0)p")
        }
    }

    /// What a track is called in a menu. The NAS gives a track its own name, or failing that its
    /// language as the file has it, a code: "eng" is said as English. "und" is how a file says it
    /// doesn't know, and that's no name at all.
    /// What the subtitles' menu offers: "off" and each track, or only the news that there are none.
    /// The id is "" for the line that shows no subtitles.
    static func subtitleChoices(_ subs: [PlaySub]) -> [(id: String, words: String)] {
        guard !subs.isEmpty else { return [("", "No subtitles for this video")] }
        return [("", "Subtitles off")] + subs.enumerated().map { i, sub in (sub.id, trackName(sub.label, lang: sub.lang, number: i + 1)) }
    }

    static func trackName(_ label: String, lang: String, number: Int) -> String {
        guard !label.isEmpty else { return "Track \(number)" }
        guard label == lang else { return label }
        let code = lang.lowercased()
        if ["und", "mis", "mul", "zxx"].contains(code) { return "Track \(number)" }
        guard let name = Locale.current.localizedString(forLanguageCode: code), name.lowercased() != code else { return label }
        return name.prefix(1).uppercased() + name.dropFirst()
    }

    /// Whether a tap soon after another is the second of two. It has to land near the first: taps at
    /// either side of the picture are one and one.
    static func isDouble(_ first: CGPoint, _ second: CGPoint) -> Bool {
        hypot(second.x - first.x, second.y - first.y) <= 60
    }

    /// How long before its end a film counts as finished, where the credits run: the NAS's own
    /// rule for marking one as watched. The next episode is offered from there.
    static func credits(of length: Double) -> Double { min(180, max(5, length * 0.04)) }

    /// The subtitles that come on by themselves when the account asks for that: the first in this
    /// iPhone's language, else the first there are. `language` is two letters ("en").
    static func firstSubtitles(_ subs: [PlaySub], language: String?) -> PlaySub? {
        subs.first { language != nil && twoLetters($0.lang) == language } ?? subs.first
    }

    /// This iPhone's first language, the way the web's player goes by the browser's.
    static var language: String? { twoLetters(Locale.preferredLanguages.first ?? "en") }

    /// A language as its two letters, however it's written: "en" for "eng", "en-US" and "en". Films
    /// mostly have three, and German is "ger" in some and "deu" in others.
    static func twoLetters(_ lang: String) -> String? {
        Locale(identifier: lang).language.languageCode?.identifier(.alpha2)
    }
}

// MARK: - Subtitles

extension Watching {
    /// A line of subtitles and when it shows, in the film's own seconds.
    struct Cue: Equatable, Sendable {
        var start: Double
        var end: Double
        var text: String
    }

    /// Reads WebVTT, which is how the NAS sends every kind of subtitles it has (a .vtt or .srt
    /// file beside the film, or a text track inside it): the cues and their times, in order.
    /// Anything that isn't a cue (the header, notes, styles) is passed over, and so is styling
    /// inside one: the words are what's shown.
    static func cues(in vtt: String) -> [Cue] {
        var cues: [Cue] = []
        var block: [Substring] = []
        func close() {
            defer { block = [] }
            guard let at = block.firstIndex(where: { $0.contains("-->") }) else { return }
            let times = block[at].components(separatedBy: "-->")
            // After the second time there may be where on the picture the cue goes
            guard times.count == 2, let start = seconds(times[0]),
                  let end = seconds(String(times[1].split(whereSeparator: \.isWhitespace).first ?? "")), end > start else { return }
            let words = plain(block[(at + 1)...].joined(separator: "\n"))
            if !words.isEmpty { cues.append(Cue(start: start, end: end, text: words)) }
        }
        let lines = vtt.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
        for line in lines.split(separator: "\n", omittingEmptySubsequences: false) {
            if line.allSatisfy(\.isWhitespace) { close() } else { block.append(line) }
        }
        close()
        return cues.sorted { $0.start < $1.start }
    }

    /// "01:02:03.500", or "02:03.500" with no hours, as seconds. A comma for the dot is read too.
    static func seconds(_ text: String) -> Double? {
        let parts = text.trimmingCharacters(in: .whitespaces).split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2 || parts.count == 3, let last = parts.last,
              let secs = Double(last.replacingOccurrences(of: ",", with: ".")), secs.isFinite, secs >= 0 else { return nil }
        var total = secs
        for (place, part) in parts.dropLast().reversed().enumerated() {
            guard let n = Int(part), n >= 0 else { return nil }
            total += Double(n) * (place == 0 ? 60 : 3600)
        }
        return total
    }

    /// A cue's words without its dress: tags (<i>, <c.yellow>, <v Nora>), the {\an8} some .srt
    /// files carry, and the few characters WebVTT writes as &names;.
    static func plain(_ text: String) -> String {
        var out = ""
        var rest = text[...]
        while let c = rest.first {
            // A < or { with nothing closing it on its line is only a character
            if c == "<" || (c == "{" && rest.dropFirst().first == "\\"),
               let close = rest.firstIndex(of: c == "<" ? ">" : "}"), !rest[..<close].contains(where: \.isNewline) {
                rest = rest[rest.index(after: close)...]
            } else {
                out.append(c)
                rest = rest.dropFirst()
            }
        }
        for (name, character) in [("&lt;", "<"), ("&gt;", ">"), ("&nbsp;", "\u{a0}"), ("&lrm;", ""), ("&rlm;", ""), ("&amp;", "&")] {
            out = out.replacingOccurrences(of: name, with: character)
        }
        return out.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }.joined(separator: "\n")
    }

    /// What the subtitles say at a moment of the film: every cue that's showing then, one under
    /// another. `cues` are in order of when they start.
    static func words(at time: Double, in cues: [Cue]) -> String {
        var low = 0, high = cues.count
        while low < high {
            let mid = (low + high) / 2
            if cues[mid].start <= time { low = mid + 1 } else { high = mid }
        }
        // `low` is the first cue that starts later. The ones showing are just before it: seldom
        // more than one, never many
        var showing: [String] = []
        var at = low - 1
        while at >= 0, at >= low - 8 {
            if cues[at].end > time { showing.append(cues[at].text) }
            at -= 1
        }
        return showing.reversed().joined(separator: "\n")
    }

    /// The subtitles for this moment, over the picture as the web draws a cue: white on a soft
    /// dark backing, so they read over any picture. Low in the picture where it fills the screen;
    /// just under it where there's a black band to use (an iPhone held upright); and clear of the
    /// controls either way.
    struct Subtitles: View {
        var deck: Deck
        /// How much of the foot of the screen the controls are using just now.
        var foot: CGFloat
        var fills: Bool

        var body: some View {
            GeometryReader { box in
                let band = band(in: box)
                let below = band > 110
                Group {
                    if !deck.said.isEmpty {
                        Text(deck.said)
                            .font(.title3.weight(.medium))
                            .foregroundStyle(.white)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 4)
                            .background(.black.opacity(0.65), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                            .frame(maxWidth: 720)
                            .padding(.horizontal, 24)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: below ? .top : .bottom)
                .padding(.top, below ? box.size.height - band + 10 : 0)
                .padding(.bottom, below ? 0 : foot > 0 ? foot + 10 : 20)
            }
            .dynamicTypeSize(...DynamicTypeSize.accessibility2)
            .allowsHitTesting(false)
            // Read out over the film's own sound, they'd only get in its way
            .accessibilityHidden(true)
        }

        /// How much black there is under the picture, inside the part of the screen that's safe to
        /// write on. The picture itself is drawn across the whole screen, notch and all.
        private func band(in box: GeometryProxy) -> CGFloat {
            guard !fills, deck.shape.width > 0, deck.shape.height > 0 else { return 0 }
            let edges = box.safeAreaInsets
            let width = box.size.width + edges.leading + edges.trailing
            let height = box.size.height + edges.top + edges.bottom
            let picture = min(height, width * deck.shape.height / deck.shape.width)
            return (height - picture) / 2 - edges.bottom
        }
    }
}

// MARK: - The picture

extension Watching {
    /// Picture in Picture for the film: whether it can start, whether it's on, and the button's
    /// work. Leaving the app while a film plays starts it by itself.
    @MainActor @Observable
    final class Pip: NSObject, AVPictureInPictureControllerDelegate {
        /// False where there's no Picture in Picture at all, and the button isn't drawn.
        static var supported: Bool { AVPictureInPictureController.isPictureInPictureSupported() }

        private(set) var possible = false
        private(set) var active = false
        /// The small window is there and shows the film. Behind a locked screen, say, it doesn't.
        var isSeen: Bool { active && controller?.isPictureInPictureSuspended != true }
        /// Told when the small window is closed, and not to go on watching in the app.
        @ObservationIgnored var whenClosed: (() -> Void)?

        @ObservationIgnored private var controller: AVPictureInPictureController?
        @ObservationIgnored private var watching: NSKeyValueObservation?
        /// The button was pressed. Without that, it's leaving the app that starts it.
        @ObservationIgnored private var pressed = false
        @ObservationIgnored private var byLeaving = false
        /// It goes because "back to the app" was pressed on it.
        @ObservationIgnored private var returning = false

        /// Ties it to the layer the film is drawn on. Called again only if that layer is replaced.
        func attach(_ layer: AVPlayerLayer) {
            // Not while the small window is out: it would go with the controller it came from
        guard Self.supported, !active, controller?.playerLayer !== layer else { return }
            let made = AVPictureInPictureController(playerLayer: layer)
            made?.delegate = self
            #if os(iOS)      // a Mac's window stays on the screen when another app is in front
            made?.canStartPictureInPictureAutomaticallyFromInline = true
            #endif
            controller = made
            watching = made?.observe(\.isPictureInPicturePossible, options: [.initial, .new]) { [weak self] controller, _ in
                let can = controller.isPictureInPicturePossible
                Task { @MainActor in self?.possible = can }
            }
        }

        func toggle() {
            guard let controller else { return }
            if controller.isPictureInPictureActive {
                controller.stopPictureInPicture()
            } else {
                pressed = true
                controller.startPictureInPicture()
            }
        }

        /// The app is back in front. A film that went into the small window because the app was left
        /// comes back to the screen; one put there with the button stays where it was put.
        func comeBack() {
            if active, byLeaving { controller?.stopPictureInPicture() }
        }

        /// Lets go of the layer, so the small window closes with the screen.
        func close() {
            watching = nil
            if controller?.isPictureInPictureActive == true { controller?.stopPictureInPicture() }
            controller = nil
            possible = false
            active = false
        }

        // The system doesn't say which thread it calls these on, so each goes to the main one itself.

        nonisolated func pictureInPictureControllerWillStartPictureInPicture(_ controller: AVPictureInPictureController) {
            Task { @MainActor in
                self.active = true
                self.byLeaving = !self.pressed
                self.pressed = false
            }
        }

        nonisolated func pictureInPictureControllerDidStopPictureInPicture(_ controller: AVPictureInPictureController) {
            Task { @MainActor in
                self.active = false
                if !self.returning { self.whenClosed?() }
                self.returning = false
            }
        }

        nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, failedToStartPictureInPictureWithError error: any Error) {
            Task { @MainActor in
                self.active = false
                self.pressed = false
            }
        }

        /// The small window's "back to the app" button. The screen never went away, so there's
        /// nothing to put back.
        nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController,
                                                    restoreUserInterfaceForPictureInPictureStopWithCompletionHandler done: @escaping (Bool) -> Void) {
            Task { @MainActor in self.returning = true }
            done(true)
        }
    }

#if os(iOS)
    /// The film's picture: a player's layer and nothing else, so the screen can lay its own
    /// controls over it and hand it to Picture in Picture.
    struct Picture: UIViewRepresentable {
        var player: AVPlayer
        var pip: Pip
        /// Fills the screen, losing the picture's edges, instead of showing all of it.
        var fills = false

        func makeUIView(context: Context) -> Surface {
            let view = Surface()
            view.backgroundColor = .black
            view.playerLayer.player = player
            view.playerLayer.videoGravity = fills ? .resizeAspectFill : .resizeAspect
            pip.attach(view.playerLayer)
            return view
        }

        func updateUIView(_ view: Surface, context: Context) {
            if view.playerLayer.player !== player { view.playerLayer.player = player }
            let gravity: AVLayerVideoGravity = fills ? .resizeAspectFill : .resizeAspect
            if view.playerLayer.videoGravity != gravity { view.playerLayer.videoGravity = gravity }
        }

        static func dismantleUIView(_ view: Surface, coordinator: ()) {
            view.playerLayer.player = nil
        }
    }

    /// A view whose layer is a player's.
    final class Surface: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }

        var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }
    }

    /// The system's AirPlay button, white over the picture and the accent while a TV is showing it.
    /// For sound alone it offers the speakers first, and takes the page's own ink.
    struct RoutePicker: UIViewRepresentable {
        var video = true

        func makeUIView(context: Context) -> AVRoutePickerView {
            let view = AVRoutePickerView()
            view.backgroundColor = .clear
            view.tintColor = video ? .white : UIColor(Theme.muted)
            view.activeTintColor = UIColor(Theme.shared.accent)
            view.prioritizesVideoDevices = video
            return view
        }

        func updateUIView(_ view: AVRoutePickerView, context: Context) {}
    }
#endif

}

// MARK: - Over the picture

extension Watching {
    /// What makes white controls read over any picture, as on the web: its top and its foot
    /// darkened softly, and the rest of it a little.
    struct Scrim: View {
        var body: some View {
            VStack(spacing: 0) {
                LinearGradient(colors: [.black.opacity(0.65), .clear], startPoint: .top, endPoint: .bottom)
                    .frame(maxHeight: 160)
                Spacer(minLength: 0)
                LinearGradient(colors: [.clear, .black.opacity(0.75)], startPoint: .top, endPoint: .bottom)
                    .frame(maxHeight: 220)
            }
            .background(.black.opacity(0.3))
            .ignoresSafeArea()
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
    }

    /// A glyph over the picture that's a button: it dims while it's pressed, and when there's
    /// nothing for it to do.
    struct Glyph: ButtonStyle {
        @Environment(\.isEnabled) private var enabled

        func makeBody(configuration: Configuration) -> some View {
            configuration.label
                .contentShape(Rectangle())
                .opacity(enabled ? (configuration.isPressed ? 0.5 : 1) : 0.35)
        }
    }

    /// How far the film is, where that is in it, and how much is left. It alone follows the clock,
    /// so a menu that's open beside it isn't drawn again several times a second.
    struct TimeBar: View {
        var deck: Deck
        /// Where the thumb is while it's held.
        @Binding var held: Double?
        #if os(macOS)
        /// The place under the pointer.
        @Binding var pointed: Double?
        #endif
        /// Where the line stands between the times at its ends, and how wide the whole bar is.
        @State private var line = CGRect.zero
        @State private var width: CGFloat = 0

        var body: some View {
            if let length = deck.length, length > 0 {
                let now = min(held ?? deck.now, length)
                HStack(spacing: 10) {
                    Text(MusicPlayer.clock(now))
                    scrubber(length)
                        .onGeometryChange(for: CGRect.self) { $0.frame(in: .named("timeBar")) } action: { line = $0 }
                    Text("-" + MusicPlayer.clock(length - now))
                }
                .font(.footnote.monospacedDigit())
                .lineLimit(1)
                .coordinateSpace(.named("timeBar"))
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                // The frames stand right on top of the bar and take no room: nothing under or over them moves
                .overlay(alignment: .topLeading) {
                    if let place = sought, width > 0 {
                        FilmStripRow(strip: deck.strip, time: min(place, length), length: length, chapters: deck.film?.info.chapters ?? [],
                                     at: (line.minX + line.width * min(1, max(0, place / length))) / width, width: width)
                            // No height at the bar's top edge, so all of the row rises from there
                            .frame(height: 0, alignment: .bottom)
                    }
                }
                // A film runs from left to right in every language
                .environment(\.layoutDirection, .leftToRight)
            }
        }

        private var sought: Double? {
            #if os(macOS)
            held ?? pointed
            #else
            held
            #endif
        }

        private func scrubber(_ length: Double) -> some View {
            let bar = Scrubber(now: deck.now, length: length, held: $held) { place in
                held = nil
                deck.jump(to: place)
            }
            #if os(macOS)
            return bar.pointedPlace($pointed, length: length)
            #else
            return bar
            #endif
        }
    }

    /// Where the film has got to, to drag: a thin line, filled as far as it's played, as the web's
    /// player draws it. The film moves once, when it's let go.
    struct Scrubber: View {
        /// Where the film is and how long it runs, in seconds.
        var now: Double
        var length: Double
        @Binding var held: Double?
        /// Let go at a place in the film.
        var drop: (Double) -> Void
        /// White over the picture; the video bar's is the app's accent.
        var ink: Color
        /// A finger is on it. Goes back by itself when the system takes the finger away for something
        /// of its own, which ends the drag without a word.
        @GestureState private var touching = false

        init(now: Double, length: Double, held: Binding<Double?>, ink: Color = .white, drop: @escaping (Double) -> Void) {
            (self.now, self.length, _held, self.ink, self.drop) = (now, length, held, ink, drop)
        }

        var body: some View {
            GeometryReader { box in
                let width = max(1, box.size.width)
                let share = min(1, max(0, (held ?? now) / length))
                let knob: CGFloat = held == nil ? 12 : 18
                ZStack(alignment: .leading) {
                    Capsule().fill(ink.opacity(0.3)).frame(height: 4)
                    Capsule().fill(ink).frame(width: max(4, width * share), height: 4)
                    Circle().fill(ink)
                        .frame(width: knob, height: knob)
                        .offset(x: max(0, min(width - knob, width * share - knob / 2)))
                }
                .frame(maxHeight: .infinity)
                .contentShape(Rectangle())
                .gesture(
                    DragGesture(minimumDistance: 0)
                        .updating($touching) { _, on, _ in on = true }
                        .onChanged { held = place($0.location.x, across: width) }
                        .onEnded { drop(place($0.location.x, across: width)) }
                )
                .animation(.easeOut(duration: 0.12), value: held == nil)
            }
            .onChange(of: touching) { if !touching, held != nil { held = nil } }
            // Taller than it looks, and than the room it takes: a thin line is too little to put a thumb on
            .frame(height: 44)
            .padding(.vertical, -4)
            // To VoiceOver it's a slider like any other, but one that moves by the skip buttons'
            // steps: a tenth of a film at a time is no way to find a scene
            .accessibilityRepresentation {
                Slider(value: Binding(get: { min(held ?? now, length) }, set: { drop($0) }), in: 0...length)
                    .accessibilityLabel("Position")
                    .accessibilityValue(MusicPlayer.clock(held ?? now))
                    .accessibilityAdjustableAction { direction in
                        switch direction {
                        case .increment: drop(min(length, now + 30))
                        case .decrement: drop(max(0, now - 10))
                        @unknown default: break
                        }
                    }
                    .accessibilityIdentifier("position")
            }
        }

        private func place(_ x: CGFloat, across width: CGFloat) -> Double {
            Double(min(1, max(0, x / width))) * length
        }
    }

    /// The web's menus at the foot of its player, in its order: subtitles, language, quality and
    /// speed. Each is there only when there's something to choose.
    struct Choices: View {
        var deck: Deck

        var body: some View {
            HStack(spacing: 2) {
                if let film = deck.film {
                    let info = film.info
                    if info.video != nil {
                        // With none, the menu says so: a missing button looks like one that won't open
                        Choice(name: "Subtitles", id: "videoSubtitles", icon: deck.subs.isEmpty ? "captions.bubble" : "captions.bubble.fill",
                               options: subtitleChoices(info.subs).map { .init($0.id, $0.words) },
                               chosen: deck.subs) { deck.choose(subtitles: $0) }
                            .opacity(info.subs.isEmpty ? 0.45 : 1)
                    }
                    if let first = info.audio.first, info.audio.count > 1 {
                        Choice(name: "Language", id: "videoLanguage", icon: "waveform",
                               options: info.audio.enumerated().map { i, track in
                                   .init(track.id, trackName(track.label, lang: track.lang, number: i + 1))
                               },
                               chosen: deck.audio ?? first.id) { deck.choose(audio: $0) }
                    }
                    if info.video != nil {
                        let sizes = qualities(info, most: film.most, asIs: VideoScreen.playsAsItIs(info))
                        Choice(name: "Quality", id: "videoQuality", short: sizes.first { $0.height == deck.height }?.short ?? "\(deck.height)p",
                               options: sizes.map { .init($0.height, $0.words) }, chosen: deck.height) { deck.choose(height: $0) }
                    }
                }
                Choice(name: "Speed", id: "videoSpeed", short: speedWords(deck.speed),
                       options: speeds.map { .init($0, speedWords($0)) }, chosen: deck.speed) { deck.choose(speed: $0) }
            }
        }
    }

    /// One of those menus: its button shows what's chosen, in a word or as a picture.
    struct Choice<Value: Hashable>: View {
        struct Option: Identifiable {
            var value: Value
            var words: String

            var id: Value { value }

            init(_ value: Value, _ words: String) {
                self.value = value
                self.words = words
            }
        }

        var name: String
        var id: String
        var icon: String?
        var short = ""
        var options: [Option]
        var chosen: Value
        var pick: (Value) -> Void

        var body: some View {
            Menu {
                Picker(name, selection: Binding(get: { chosen }, set: { pick($0) })) {
                    ForEach(options) { Text($0.words).tag($0.value) }
                }
                .pickerStyle(.inline)
            } label: {
                Group {
                    if let icon {
                        Image(systemName: icon).font(.title3)
                    } else {
                        Text(short).font(.subheadline.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.6)
                    }
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 10)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
            }
            .wholeLabel()
            .ownShape()
            // At the foot of the screen it opens upwards, which would turn the order around
            .menuOrder(.fixed)
            .buttonStyle(.plain)
            .accessibilityLabel(name)
            .accessibilityValue(options.first { $0.value == chosen }?.words ?? short)
            .accessibilityIdentifier(id)
        }
    }

    /// What the web's player puts up when an episode ends and another follows: a count to the
    /// next one, with a way to start it now and a way out.
    struct NextCard: View {
        /// Seconds until it starts by itself.
        var left: Int
        var title: String
        var playNow: () -> Void
        var stopHere: () -> Void

        var body: some View {
            VStack(alignment: .leading, spacing: 8) {
                Text("Next in \(left)")
                    .font(.footnote.monospacedDigit())
                    .foregroundStyle(Theme.muted)
                Text(title)
                    .font(.body.weight(.semibold))
                    .foregroundStyle(Theme.ink)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 8) {
                    Button("Play now", action: playNow)
                        .buttonStyle(.primary)
                        .accessibilityIdentifier("videoPlayNow")
                    Button(action: stopHere) {
                        // As tall as the filled button beside it
                        Text("Stop here").font(.body.weight(.medium)).padding(.vertical, 1)
                    }
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("videoStopHere")
                }
                .padding(.top, 2)
            }
            .card(padding: 14)
            .frame(maxWidth: 300)
            .accessibilityElement(children: .contain)
        }
    }

    /// A skip made with a double tap. Two one after the other are two, so each has an id.
    struct Skip: Equatable {
        var forward: Bool
        var id = UUID()
    }

    /// The answer to that double tap, on the side it landed, for a moment.
    struct Nudge: View {
        var forward: Bool

        var body: some View {
            Image(systemName: forward ? "goforward.30" : "gobackward.10")
                .font(.system(size: 34, weight: .medium))
                .foregroundStyle(.white)
                .padding(18)
                .background(.black.opacity(0.45), in: Circle())
                .padding(.horizontal, 40)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: forward ? .trailing : .leading)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        }
    }

    /// A few words that come and go by themselves, for what went wrong without stopping the
    /// film: the web's toast.
    struct Passing: View {
        var words: String

        var body: some View {
            Text(words)
                .font(.subheadline)
                .foregroundStyle(.white)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .background(.black.opacity(0.65), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                .frame(maxWidth: 420)
                .padding(.horizontal, 24)
                .allowsHitTesting(false)
        }
    }
}
