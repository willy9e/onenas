import AVKit
import MediaPlayer
import SwiftUI

/// Something to play full screen.
enum Playable: Identifiable, Hashable {
    /// A video file on the NAS.
    case file(Item)
    /// A video in Immich, and whether it's marked sensitive.
    case immich(id: String, name: String, sensitive: Bool? = nil)

    var id: String {
        switch self {
        case .file(let item): "f\(item.id)"
        case .immich(let id, _, _): "i\(id)"
        }
    }

    /// Whether it's marked sensitive. Nil when whoever opened it wasn't told.
    var sensitive: Bool? {
        switch self {
        case .file(let item): item.sensitive
        case .immich(_, _, let mark): mark
        }
    }
}

/// Plays a video, full screen. What iOS can play as it is comes straight from the file; anything
/// else the NAS repackages or converts and sends as HLS, for as long as this screen says it's
/// still watching.
///
/// The controls are the app's own for both. A converted film arrives as a stream that's still being
/// made, which Apple's label LIVE and won't let you move around in; and only the app's know the
/// NAS's subtitles, languages and sizes, and the episode that comes next. `Watching.Deck` does the
/// playing, and this draws it.
struct VideoScreen: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.accessibilitySwitchControlEnabled) private var switchControl
    var what: Playable
    /// Where to pick up, in seconds. Given by the Library, which also hears how far this got.
    var startAt: Double = 0
    var remembers = false
    /// What the file is one of: its show's episodes in order, from `Watching.queue`. Left out, a
    /// file opened from the Library has its show looked up, as the web's player does.
    var queue: [Watching.Entry] = []
    /// The player that's on already, for a screen that comes back out of the video bar.
    var existing: Watching.Deck?
    /// Whether it may shrink into the video bar: not where that would be out of sight, or can't play this.
    var canShrink = true
    @Environment(\.coverDepth) private var coverDepth
    @State private var own = Watching.Deck()
    /// The player of this very video that was found in the bar, as the screen opened.
    @State private var found: Watching.Deck?
    private var deck: Watching.Deck { existing ?? found ?? own }
    /// It went into the bar, so its going ends nothing.
    @State private var shrunk = false
    /// It's on its way already.
    @State private var gone = false
    /// Where the thumb is while the film's line is being dragged.
    @State private var held: Double?
    @State private var shown = true
    /// When a finger last did something. The controls go a few quiet seconds after that.
    @State private var touched = Date()
    /// The picture fills the screen and loses its edges, instead of showing whole.
    @State private var fills = false
    @State private var skipped: Watching.Skip?
    /// A tap on the picture that may be the first of two: where it was, and what it does by itself.
    @State private var tap: (place: CGPoint, alone: Task<Void, Never>)?
    /// How tall the bar at the foot is, for what stands above it.
    @State private var foot: CGFloat = 0
    /// Where the fold runs down the screen of a half-open iPhone.
    @State private var fold: ClosedRange<CGFloat>?
    /// Where it runs across it, with the iPhone turned.
    @State private var foldAcross: ClosedRange<CGFloat>?
    #if os(macOS)
    /// The place under the pointer on the film's line: a Mac shows the frames there without a press.
    @State private var pointed: Double?
    #endif

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let words = deck.problem {
                trouble(words)
            } else {
                if let player = deck.player {
                    Watching.Picture(player: player, pip: deck.pip, fills: fills).ignoresSafeArea()
                    Watching.Scrim().opacity(shown ? 1 : 0)
                    surface
                    if elsewhere == nil {
                        Watching.Subtitles(deck: deck, foot: shown ? foot : 0, fills: fills)
                    }
                    if let skipped { Watching.Nudge(forward: skipped.forward).transition(.opacity) }
                }
                if deck.waits {
                    PageSquid(white: true, under: .black)
                        .ignoresSafeArea()
                }
                controls
                offer
            }
        }
        .overlay(alignment: .top) {
            if let words = deck.passing { Watching.Passing(words: words).padding(.top, 60).transition(.opacity) }
        }
        .animation(.easeOut(duration: 0.2), value: deck.passing)
        .animation(.easeOut(duration: 0.2), value: deck.ending)
        .animation(.easeOut(duration: 0.2), value: deck.left == nil)
        // A film is on black whatever the app's look, so what's drawn over it is the dark kind
        .preferredColorScheme(.dark)
        .statusBarHidden(!shown)
        .persistentSystemOverlays(shown ? .automatic : .hidden)
        .task {
            guard existing == nil, !shrunk else { return }
            let now = Watching.Now.shared
            found = found ?? now.playing(what)
            now.take(deck, for: what)
            if let found {
                // Opened again while it was in the bar: it carries on, unless it was asked for from the start
                if remembers, startAt == 0 { found.jump(to: 0) }
                if !found.going { found.toggle() }
            }
            await deck.start(what, at: startAt, remembers: remembers, queue: queue, in: session)
        }
        // Ended from elsewhere: music was started, or the session is over
        .onChange(of: deck.closed) { if deck.closed, !gone { dismiss() } }
        .task(id: Attention(shown: shown, stays: stays, touched: touched)) {
            guard shown, !stays else { return }
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { withAnimation(.easeOut(duration: 0.25)) { shown = false } }
        }
        .task(id: skipped) {
            guard skipped != nil else { return }
            try? await Task.sleep(for: .milliseconds(600))
            if !Task.isCancelled { withAnimation(.easeOut(duration: 0.2)) { skipped = nil } }
        }
        // Stopped, from here or from the lock screen, or over: what can be done about it is shown
        .onChange(of: deck.going) { if !deck.going { withAnimation(.easeOut(duration: 0.2)) { shown = true } } }
        .onChange(of: deck.over) { if deck.over { leave() } }
        .onChange(of: phase) {
            if phase == .active { deck.pip.comeBack() }
            if phase == .background { deck.wentAway() }
        }
        // It plays sharp, wherever it was opened from, and so does the next episode
        .coveredWhenPutAway((session.config?.sensitiveMode ?? .blur).veils((deck.what ?? what).sensitive))
        // The NAS may need a minute or two to get a big film ready, and nothing plays meanwhile to
        // keep the iPhone from locking, which would cut that off
        .onChange(of: deck.starting, initial: true) { Awake.stay(deck.starting, for: "a film") }
        .onDisappear {
            // In the bar the wait, if there's one, is the bar's to see to
            if !shrunk { Awake.stay(false, for: "a film") }
            Watching.Now.shared.left(deck, shrunk: shrunk)
        }
    }

    // MARK: - Showing the controls and putting them away

    /// What the wait before the controls go depends on. Any of it changing starts the wait again.
    private struct Attention: Equatable {
        var shown: Bool
        var stays: Bool
        var touched: Date
    }

    /// The controls stay while the film isn't playing by itself on this screen, while its line is
    /// held, and for anyone who finds them by listening or with a switch.
    private var stays: Bool {
        !deck.going || deck.waits || sought != nil || deck.left != nil || elsewhere != nil || voiceOver || switchControl
    }

    /// The place being looked for on the film's line, while one is.
    private var sought: Double? {
        #if os(macOS)
        held ?? pointed
        #else
        held
        #endif
    }

    /// Where the picture is, when it isn't here.
    private var elsewhere: String? {
        if let tv = deck.tv { return "Playing on \(tv)" }
        return deck.pip.active ? "Playing in Picture in Picture" : nil
    }

    private func leave() {
        // Before the screen starts to go, so the Library behind it, which asks how far the film
        // got as soon as it's back, hears of it
        gone = true
        Watching.Now.shared.left(deck, shrunk: false)
        dismiss()
    }

    private func skip(_ by: Double) {
        touched = .now
        deck.skip(by)
    }

    /// The whole picture answers to a finger: a tap shows the controls or puts them away, two at
    /// the left or the right skip, and two in the middle, or a pinch, fill the screen with the
    /// picture or show all of it again.
    private var surface: some View {
        GeometryReader { box in
            Color.clear
                .contentShape(Rectangle())
                .gesture(SpatialTapGesture().onEnded { tapped(at: $0.location, across: box.size.width) })
                .simultaneousGesture(MagnifyGesture().onEnded { pinch in
                    withAnimation(.easeOut(duration: 0.2)) { fills = pinch.magnification > 1 }
                })
        }
        .ignoresSafeArea()
        .accessibilityElement()
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(shown ? "Hide the controls" : "Show the controls")
        .accessibilityAction { tapOnce() }
        .accessibilityIdentifier("videoPicture")
    }

    /// A tap waits a moment for a second one. That has to land near it, which SwiftUI's own double tap
    /// can't be told: one at the left and one at the right are two taps, and don't skip. Of those only
    /// the last counts, or the controls would come and go again at once.
    private func tapped(at place: CGPoint, across width: CGFloat) {
        let before = tap
        before?.alone.cancel()
        if let before, Watching.isDouble(before.place, place) {
            tap = nil
            return tapTwice(at: place.x / max(1, width))
        }
        tap = (place, Task {
            try? await Task.sleep(for: .milliseconds(350))
            guard !Task.isCancelled else { return }
            tap = nil
            tapOnce()
        })
    }

    private func tapOnce() {
        touched = .now
        withAnimation(.easeOut(duration: 0.2)) { shown.toggle() }
    }

    /// `share` is how far across the screen: 0 at the left, 1 at the right.
    private func tapTwice(at share: Double) {
        guard deck.left == nil else { return }
        switch share {
        case ..<(1 / 3.0): nudge(forward: false)
        case (2 / 3.0)...: nudge(forward: true)
        default: withAnimation(.easeOut(duration: 0.2)) { fills.toggle() }
        }
    }

    private func nudge(forward: Bool) {
        withAnimation(.easeOut(duration: 0.1)) { skipped = Watching.Skip(forward: forward) }
        skip(forward ? 30 : -10)
    }

    // MARK: - The controls

    /// Everything over the picture. Put away it's only invisible, not gone: a menu that's open when
    /// the controls go stays open, and a keyboard's space bar goes on working.
    private var controls: some View {
        ZStack {
            if deck.player != nil, deck.left == nil { middle }
            VStack(spacing: 0) {
                top
                Spacer(minLength: 0)
                if deck.player != nil, deck.left == nil { bottom }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 6)
        }
        .foregroundStyle(.white)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .opacity(shown ? 1 : 0)
        .allowsHitTesting(shown)
        .accessibilityHidden(!shown)
    }

    private var top: some View {
        HStack(spacing: 14) {
            Button { leave() } label: {
                Text("Done").font(.body.weight(.semibold)).frame(minHeight: 44)
            }
            .buttonStyle(Watching.Glyph())
            .keyboardShortcut(.cancelAction)
            .accessibilityIdentifier("videoDone")
            // On one cover of its own there's a page right under it, with the bar at its foot
            if canShrink, coverDepth <= 1, deck.player != nil, !deck.pip.active {
                Button {
                    (shrunk, gone) = (true, true)
                    Watching.Now.shared.shrink()
                    dismiss()
                } label: {
                    Image(systemName: "chevron.down").font(.title3.weight(.semibold)).frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(Watching.Glyph())
                .accessibilityLabel("Keep playing in a bar")
                .accessibilityIdentifier("videoShrink")
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(deck.title).font(.subheadline.weight(.semibold))
                if let detail = deck.detail { Text(detail).font(.footnote).foregroundStyle(.white.opacity(0.75)) }
            }
            .lineLimit(2)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("videoTitle")
            if deck.player != nil {
                HStack(spacing: 2) {
                    Watching.RoutePicker()
                        .frame(width: 44, height: 44)
                        .accessibilityIdentifier("videoAirPlay")
                    if Watching.Pip.supported {
                        Button { deck.pip.toggle(); touched = .now } label: {
                            Image(systemName: deck.pip.active ? "pip.exit" : "pip.enter").font(.title3)
                                .padding(.horizontal, 6).frame(minWidth: 44, minHeight: 44)
                        }
                        .buttonStyle(Watching.Glyph())
                        .disabled(!deck.pip.possible && !deck.pip.active)
                        .accessibilityLabel("Picture in Picture")
                        .accessibilityIdentifier("videoPip")
                    }
                }
                // A glyph is narrower than its button: this puts what's seen of it on the edge
                .padding(.trailing, -10)
            }
        }
    }

    private var middle: some View {
        HStack(spacing: 44) {
            Button { skip(-10) } label: {
                Image(systemName: "gobackward.10").font(.system(size: 30, weight: .medium)).frame(width: 60, height: 60)
            }
            .keyboardShortcut(.leftArrow, modifiers: [])
            .accessibilityLabel("Back 10 seconds")
            Button { touched = .now; deck.toggle() } label: {
                Image(systemName: deck.going ? "pause.fill" : "play.fill")
                    .font(.system(size: 50))
                    // The wheel turns here while the film is on its way; a tap still pauses
                    .opacity(deck.waits ? 0 : 1)
                    .frame(width: 76, height: 76)
            }
            .keyboardShortcut(.space, modifiers: [])
            .accessibilityLabel(deck.going ? "Pause" : "Play")
            .accessibilityIdentifier("playPause")
            Button { skip(30) } label: {
                Image(systemName: "goforward.30").font(.system(size: 30, weight: .medium)).frame(width: 60, height: 60)
            }
            .keyboardShortcut(.rightArrow, modifiers: [])
            .accessibilityLabel("Forward 30 seconds")
        }
        .buttonStyle(Watching.Glyph())
        .overlay(alignment: .top) {
            // Under the buttons, and out of the way of where they stand
            if let elsewhere {
                Text(elsewhere)
                    .font(.subheadline)
                    .foregroundStyle(.white.opacity(0.75))
                    // A TV can have a long name: it goes on over more lines
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 84)
            }
        }
        // In the middle of the picture, which is drawn across the whole screen. On a half-open iPhone
        // that's the fold, where a button is hard to press: then in the middle of the half before it, or
        // of the lower half, which is the one that lies on a table, when the fold runs across.
        .frame(maxWidth: fold?.lowerBound ?? .infinity, maxHeight: .infinity)
        .padding(.top, foldAcross?.upperBound ?? 0)
        .frame(maxWidth: .infinity, alignment: .leading)
        .onGeometryChange(for: ClosedRange<CGFloat>?.self) { $0.fold } action: { fold = $0 }
        .onGeometryChange(for: ClosedRange<CGFloat>?.self) { $0.foldAcross } action: { foldAcross = $0 }
        .ignoresSafeArea()
    }

    private var bottom: some View {
        VStack(spacing: 0) {
            #if os(macOS)
            Watching.TimeBar(deck: deck, held: $held, pointed: $pointed)
            #else
            Watching.TimeBar(deck: deck, held: $held)
            #endif
            HStack(spacing: 2) {
                Watching.Choices(deck: deck)
                Spacer(minLength: 0)
                if deck.next != nil {
                    Button { touched = .now; deck.playNext() } label: {
                        Image(systemName: "forward.end.fill").font(.title3)
                            .padding(.horizontal, 6).frame(minWidth: 44, minHeight: 44)
                    }
                    .buttonStyle(Watching.Glyph())
                    .accessibilityLabel("Next")
                    .accessibilityIdentifier("videoNext")
                }
            }
            .padding(.horizontal, -10)
        }
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { foot = $0 }
    }

    /// What comes next, at the lower right as on the web: a button while the credits run, and once
    /// the episode is over the count to the next one.
    private var offer: some View {
        Group {
            if let left = deck.left, let next = deck.next {
                Watching.NextCard(left: left, title: next.line, playNow: { deck.playNext() }, stopHere: leave)
            } else if deck.ending, !deck.waits {
                Button { touched = .now; deck.playNext() } label: { Label("Next episode", systemImage: "forward.end.fill") }
                    .buttonStyle(.primary)
                    .accessibilityIdentifier("videoNextEpisode")
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .padding(.horizontal, 16)
        .padding(.bottom, shown && deck.left == nil ? foot + 14 : 16)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
    }

    private func trouble(_ words: String) -> some View {
        ContentUnavailableView {
            Label("Couldn't play this", systemImage: "play.slash")
        } description: {
            Text(words)
        } actions: {
            Button("Try again") { deck.again() }
                .buttonStyle(.primary)
                .accessibilityIdentifier("videoTryAgain")
            Button("Close") { leave() }
        }
        // As the controls: on a phone on its side larger type would push Close, the only way out, off the screen
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    // MARK: - Words and rules

    /// What an iPhone plays without help: MP4 or QuickTime holding H.264 or HEVC with common sound.
    /// Not H.264 in 10 bits, though: chips don't play that, and the web's player has it converted too.
    nonisolated static func playsAsItIs(_ info: PlayInfo) -> Bool {
        guard [".mp4", ".m4v", ".mov"].contains((info.ext ?? "").lowercased()) else { return false }
        if let v = info.video?.codec?.lowercased() {
            guard ["h264", "hevc", "h265"].contains(v), v != "h264" || info.video?.deep != true else { return false }
        }
        return info.audio.prefix(1).allSatisfy { ["aac", "mp3", "ac3", "eac3", "alac"].contains(($0.codec ?? "").lowercased()) }
    }
}

// MARK: - The playing

extension Watching {
    /// What plays the film: one for each time the player opens, going from one file to the next when
    /// there are episodes to go on with. The screen draws what it says here; the screen's controls,
    /// the lock screen's and the small window's all work it.
    @MainActor @Observable
    final class Deck {
        // What's on

        private(set) var what: Playable?
        /// The film's name or the show's, and an episode's own line under that.
        private(set) var title = ""
        private(set) var detail: String?
        /// What the NAS says is in the file. Nil for a video in Immich, which plays as it comes.
        private(set) var film: Film?
        private(set) var player: AVPlayer?
        /// The NAS's session while it repackages or converts. Nil while the file plays as it is.
        private(set) var playing: PlaySession?
        /// The film's real length in seconds. A stream that's still being made can't say.
        private(set) var length: Double?
        /// The picture's own size, once there is one.
        private(set) var shape = CGSize.zero

        // How it's going

        /// Where the film is, for the controls.
        private(set) var now = 0.0
        /// It's playing, or will be as soon as it can.
        private(set) var going = true
        /// On its way: opening, or starting again somewhere else.
        private(set) var starting = true
        /// Playing, and waiting for more of the film to arrive.
        private(set) var stalled = false
        /// Why it can't be played at all.
        private(set) var problem: String? {
            didSet {
                if let problem { AccessibilityNotification.Announcement("Couldn't play this. \(problem)").post() }
            }
        }
        /// What went wrong without stopping the film. Goes by itself.
        private(set) var passing: String?
        /// The subtitles for this moment.
        private(set) var said = ""
        /// The credits are running, and there's an episode after this one.
        private(set) var ending = false
        /// Seconds until the next episode starts by itself, once this one is over.
        private(set) var left: Int?
        /// It's over and nothing follows: the screen can go.
        private(set) var over = false
        /// The TV the picture has gone to over AirPlay.
        private(set) var tv: String?

        // What's chosen

        private(set) var speed = 1.0
        /// 0 is the picture as it is, or as tall as the NAS converts.
        private(set) var height = 0
        /// One of the film's languages by its id. Nil is the first, which a file plays by itself.
        private(set) var audio: Int?
        /// The subtitles' id, or "" for none.
        private(set) var subs = ""

        let pip = Pip()
        private var queue: [Entry] = []

        @ObservationIgnored private var session: Session?
        @ObservationIgnored private var remembers = false
        private(set) var closed = false
        /// Told when it's over for good, or has stopped and says why. The bar has no room for either.
        @ObservationIgnored var whenDone: ((String?) -> Void)?
        /// Counts what's been started: a film opened, a place moved to. An answer that comes back
        /// for an earlier one is out of date, and dropped.
        @ObservationIgnored private var turn = 0
        /// Between two places, or two films: what the player says about itself now isn't about this one.
        @ObservationIgnored private var moving = true
        /// Nothing of this film can be moved or paused yet.
        @ObservationIgnored private var opening = true
        /// The place last asked for.
        @ObservationIgnored private var asked = 0.0
        /// This iPhone was to play the file as it is, and couldn't.
        @ObservationIgnored private var converts = false
        /// The film as it's kept on this iPhone, to be played from here.
        @ObservationIgnored private var copy: URL?
        /// That copy stands in for the film, which the NAS couldn't give: what's to be said of it once
        /// it plays.
        @ObservationIgnored private var standsIn: String?
        /// The film has changed since the copy that's playing was fetched. A place in the one is no
        /// place in the other, so the Library isn't told how far this got.
        @ObservationIgnored private var isOlder = false
        /// How often it has broken off lately.
        @ObservationIgnored private var failures = 0
        /// Some of this film has been on the screen.
        @ObservationIgnored private var seen = false
        /// A new session, not moved in yet.
        @ObservationIgnored private var fresh = false
        /// It has been watched to its end.
        @ObservationIgnored private var finished = false
        /// What the player gave up on. It may say so more than once, and once is enough.
        @ObservationIgnored private weak var fallen: AVPlayerItem?
        /// When it last stopped without being told to here.
        @ObservationIgnored private var stoppedAt = Date.distantPast
        /// The size and the language it's playing in: what to go back to when the NAS can't make
        /// the ones picked since.
        @ObservationIgnored private var works: (height: Int, audio: Int?) = (0, nil)
        /// What was picked by hand, by name, so the next episode goes on with it. "" is subtitles off.
        @ObservationIgnored private var pickedSubs: String?
        @ObservationIgnored private var pickedAudio: String?
        /// The film's name is being looked up, and what the file is called isn't shown meanwhile.
        @ObservationIgnored private var looking = false
        @ObservationIgnored private var cues: [Cue] = []
        @ObservationIgnored private var cover: UIImage?
        @ObservationIgnored private var reading: Task<Void, Never>?
        /// The frames of this film, for looking for a place in it. Nil until the NAS has them.
        private(set) var strip: Strip?
        @ObservationIgnored private var stripping: Task<Void, Never>?
        @ObservationIgnored private var counting: Task<Void, Never>?
        @ObservationIgnored private var fading: Task<Void, Never>?
        @ObservationIgnored private var ticking: Any?
        @ObservationIgnored private var playerWatch: [NSKeyValueObservation] = []
        @ObservationIgnored private var itemWatch: [NSKeyValueObservation] = []
        @ObservationIgnored private var itemNotes: [any NSObjectProtocol] = []
        #if os(iOS)
        @ObservationIgnored private var awake = UIBackgroundTaskIdentifier.invalid
        #endif
        @ObservationIgnored private let remote = Remote()

        private var client: NasbyClient? { session?.client }
        var waits: Bool { starting || stalled }

        /// The episode after this one.
        var next: Entry? {
            guard case .file(let item) = what, let at = queue.firstIndex(where: { $0.id == item.id }), at + 1 < queue.count else { return nil }
            return queue[at + 1]
        }

        /// One of the account's options for the player, as the web has it under Settings, Pages, Library.
        private func option(_ name: String, unset: Bool) -> Bool { session?.config?.option(name)?.flag ?? unset }

        // MARK: Opening a film

        /// Opens on a file or a video. Called once, as the screen appears.
        func start(_ what: Playable, at place: Double, remembers: Bool, queue: [Entry], in session: Session) async {
            guard self.session == nil, !closed, session.client != nil else { return }
            self.session = session
            self.remembers = remembers
            self.queue = queue
            MusicPlayer.shared.standAside(true)
            #if os(iOS)
            try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
            #endif
            remote.take(for: self)
            #if os(iOS)
            pip.whenClosed = { [weak self] in
                // Closed over the app itself, the film is still there, on the screen
                if UIApplication.shared.applicationState == .background { self?.wentAway() }
            }
            #endif
            if remembers, queue.isEmpty {
                looking = true
                Task { await findQueue(for: what) }
            }
            await open(what, at: place)
        }

        /// "Try again", after it couldn't be played.
        func again() {
            guard let what else { return }
            going = true
            Task { await open(what, at: asked) }
        }

        private func open(_ what: Playable, at place: Double) async {
            guard let session, let client else { return }
            let mine = newTurn()
            self.what = what
            opening = true
            starting = true
            player?.pause()
            problem = nil
            now = place
            asked = place
            ending = false
            finished = false
            converts = false
            copy = nil
            standsIn = nil
            isOlder = false
            seen = false
            failures = 0
            shape = .zero
            quietSubtitles()
            dropStrip()
            call()
            Task { await findCover(for: what) }
            do {
                // A NAS that went quiet is asked for a few seconds whether it's there, not for half a minute
                guard await session.isBack() else { throw APIError.unreachable("Your Nasby isn't answering.") }
                guard mine == turn else { return }
                if case .file(let item) = what {
                    let copy = try await findCopy(of: item, from: client)
                    let film = try await client.videoInfo(item.id)
                    guard mine == turn else { return }
                    self.copy = copy
                    take(film)
                }
                do {
                    try await begin(at: place, mine)
                } catch let error as APIError where error != .notSignedIn && mine == turn && (height != 0 || audio != nil) && film.map({ VideoScreen.playsAsItIs($0.info) }) == true {
                    // The size or the language is one picked for another film, and the NAS can't
                    // make it just now: better this film as it is than not at all
                    (height, audio) = (0, nil)
                    say(error.localizedDescription)
                    try await begin(at: place, mine)
                }
                guard mine == turn else { return }
                works = (height, audio)
                opening = false
                settle(mine)
            } catch {
                guard mine == turn, let words = words(for: error, from: client) else { return }
                if case .file(let item) = what, await playCopy(of: item, from: place, instead: error, mine) { return }
                guard mine == turn else { return }
                opening = false
                starting = false
                problem = words
                tell()
                rest()
                whenDone?(words)
            }
        }

        /// The film as it's kept on this iPhone, when that's still the film the NAS has.
        private func findCopy(of item: Item, from client: NasbyClient) async throws -> URL? {
            let offline = Offline.shared
            guard offline.has(item.id) else { return nil }
            do {
                // With a copy here, a NAS that says nothing isn't waited for longer than to see if it's there
                let now = try await Session.within(4) { try await client.item(item.id) }
                guard client === self.client else { return nil }
                offline.heard(now)
                return offline.file(for: now)
            } catch APIError.notFound(let why) {
                if client === self.client { offline.missed(item.id) }
                throw APIError.notFound(why)
            }
        }

        /// Plays the copy that's kept on this iPhone, an older one too, when there's no NAS to give the
        /// film, or no such film there any more. False when there's no copy, or when the NAS is there,
        /// has the film, and says itself what's wrong.
        private func playCopy(of item: Item, from place: Double, instead error: any Error, _ mine: Int) async -> Bool {
            let offline = Offline.shared
            guard let one = offline.kept(item.id), let here = offline.copy(of: item.id) else { return false }
            switch error {
            case APIError.unreachable: break
            case APIError.notFound where one.gone: break
            default: return false
            }
            copy = here
            standsIn = one.note ?? "Playing the copy on this \(ThisDevice.name)"
            isOlder = one.isOlder
            // What's in it, only the NAS could say: there's nothing to choose from
            (film, length) = (nil, nil)
            dropStrip()
            (height, audio) = (0, nil)
            works = (0, nil)
            try? await begin(at: place, mine)
            if mine == turn { opening = false }
            settle(mine)
            return true
        }

        /// What's in the file is known: the menus are set for it.
        private func take(_ film: Film) {
            self.film = film
            length = film.info.duration
            // The size last picked on this iPhone goes for the next film too, if that one is taller.
            // A clip opened from its folder plays as it is when it can, as in the web's preview, and
            // so does a film that's here already: a smaller one would only cost data
            let asIs = VideoScreen.playsAsItIs(film.info)
            let size = asIs && (!remembers || copy != nil) ? 0 : UserDefaults.standard.integer(forKey: Watching.heightKey)
            height = Watching.qualities(film.info, most: film.most, asIs: asIs).contains { $0.height == size } ? size : 0
            let track = pickedAudio.flatMap { name in film.info.audio.first { $0.label == name } }
            audio = track?.id == film.info.audio.first?.id ? nil : track?.id
            works = (height, audio)
            if let pickedSubs {
                show(subtitles: film.info.subs.first { $0.label == pickedSubs }?.id ?? "")
            } else if option("library.subs", unset: false) || Spoken.wantsCaptions {
                show(subtitles: Watching.firstSubtitles(film.info.subs, language: Watching.language)?.id ?? "")
            }
            findStrip()
        }

        /// Gets the frames of this film, where the NAS can make them. While it does, the film plays on.
        private func findStrip() {
            dropStrip()
            guard !closed, film?.info.strip == true, let client, case .file(let item) = what else { return }
            stripping = Task { [weak self] in
                let found = await Strip.find(of: item.id, from: client)
                if !Task.isCancelled { self?.strip = found }
            }
        }

        private func dropStrip() {
            stripping?.cancel()
            stripping = nil
            strip = nil
        }

        /// Starts at a place in the film, as the web's from() does: the file itself, when it's wanted
        /// as it is and this iPhone plays it; else a session, in which the NAS makes it playable.
        private func begin(at place: Double, _ mine: Int) async throws {
            guard let client, let what else { return }
            if case .immich(let id, _, _) = what { return await playAsItIs(client.immichVideoURL(id), from: place) }
            guard case .file(let item) = what else { return }
            if film == nil, let copy { return await playAsItIs(copy, type: item.type, from: place) }
            guard let info = film?.info else { return }
            if height == 0, audio == nil, !converts, VideoScreen.playsAsItIs(info) {
                let type = item.type.isEmpty ? (info.ext ?? "").replacingOccurrences(of: ".", with: "") : item.type
                return await playAsItIs(copy ?? client.fileURL(item.id), type: type, from: place)
            }
            // Once it's been asked the NAS gets to work, so its answer is waited for even when the
            // screen has gone or the film has been moved again: it has to be told to stop
            let (size, track, old) = (height, audio, playing?.session)
            let made = try await Task { try await client.videoStart(item.id, at: place, height: size, audio: track, replaces: old) }.value
            guard mine == turn, !closed else {
                stop(made)
                throw CancellationError()
            }
            playing = made
            now = made.at
            fresh = true
            load(client.playlistURL(made))
        }

        private func playAsItIs(_ url: URL, type: String? = nil, from place: Double) async {
            if let playing { stop(playing) }
            playing = nil
            load(url, type: type)
            if place > 0 { await player?.seek(to: CMTime(seconds: place, preferredTimescale: 600)) }
        }

        private func load(_ url: URL, type: String? = nil) {
            guard let client else { return }
            let item = AVPlayerItem(asset: client.asset(url, type: type))
            watch(item)
            if let player {
                player.replaceCurrentItem(with: item)
            } else {
                let made = AVPlayer(playerItem: item)
                watch(made)
                player = made
            }
            player?.defaultRate = Float(speed)
            // Where this screen has a menu for a film's subtitles or its languages, the menu says
            // which. Elsewhere the system goes by the iPhone's own settings for captions
            player?.appliesMediaSelectionCriteriaAutomatically = film.map { $0.info.subs.isEmpty && $0.info.audio.count < 2 } ?? true
        }

        /// Keeps a file that plays as it is to what the menus say: its first language, and none of
        /// its own subtitles, which the screen draws when they're asked for.
        private func keepToMenus(_ item: AVPlayerItem) async {
            guard let info = film?.info else { return }
            if info.audio.count > 1, playing == nil, let voices = try? await item.asset.loadMediaSelectionGroup(for: .audible), let first = voices.options.first {
                item.select(first, in: voices)
            }
            if !info.subs.isEmpty, let own = try? await item.asset.loadMediaSelectionGroup(for: .legible), own.allowsEmptySelection {
                item.select(nil, in: own)
            }
        }

        /// It's where it was asked to be: it plays on, if it was playing.
        private func settle(_ mine: Int) {
            guard mine == turn, !closed, let player else { return }
            moving = false
            starting = false
            if going { player.play() }
            stalled = player.timeControlStatus == .waitingToPlayAtSpecifiedRate
            tick()
            tell()
            rest()
        }

        private func newTurn() -> Int {
            turn += 1
            moving = true
            return turn
        }

        /// What to say about something that went wrong. Nil when there's nothing to say: it was
        /// called off, or the session has ended and the app is on its way to the sign-in screen.
        private func words(for error: any Error, from client: NasbyClient) -> String? {
            switch error {
            case is CancellationError: return nil
            case APIError.notSignedIn:
                session?.ended(for: client)
                return nil
            case APIError.unreachable:
                if let session, session.client === client { session.wentQuiet() }
                return error.localizedDescription
            default: return error.localizedDescription
            }
        }

        private func say(_ words: String) {
            passing = words
            // VoiceOver is somewhere else, and the words go again by themselves
            AccessibilityNotification.Announcement(words).post()
            fading?.cancel()
            fading = Task { [weak self] in
                try? await Task.sleep(for: .seconds(6))
                if !Task.isCancelled { self?.passing = nil }
            }
        }

        // MARK: Moving about in it

        /// Where the film is, in its own seconds: a converted stream starts counting where it was asked to start.
        private var position: Double? {
            guard let t = player?.currentTime().seconds, t.isFinite else { return nil }
            return (playing?.at ?? 0) + t
        }

        /// The player won't get any further with what it has.
        private var broken: Bool {
            guard let item = player?.currentItem else { return false }
            return item.status == .failed || item === fallen
        }

        func toggle() { going ? pause() : play() }

        func play() {
            guard !closed else { return }
            if left != nil {
                playNext()                          // the count is on, and this comes from the headphones
            } else if moving {
                going = true                        // it plays as soon as it's there
                tell()
            } else if let length, now >= max(length - 1, length * 0.95) {
                // Play at the very end starts the film over
                going = true
                jump(to: 0)
            } else if broken {
                going = true
                restart(at: now)
            } else {
                player?.play()
                follow()
            }
        }

        func pause() {
            guard !closed else { return }
            player?.pause()
            if left != nil {
                stopCounting()
            } else if moving {
                going = false
                tell()
            } else {
                follow()
                stoppedAt = .distantPast
            }
        }

        func skip(_ by: Double) { jump(to: now + by) }

        /// Moves to a place in the film. Inside what the NAS has converted so far it's an ordinary
        /// seek; anywhere else the NAS starts converting again from there.
        func jump(to wanted: Double) {
            guard let player, !opening, wanted.isFinite else { return }
            // Not quite to the end: there has to be something left to play
            let last = length.map { playing == nil ? $0 - min(1, $0 * 0.02) : $0 - 2 } ?? .infinity
            let to = max(0, min(wanted, last))
            stopCounting()
            finished = false
            // On its way somewhere already, maybe in a new size or language, or broken off: what the
            // player has now isn't what to move in
            if starting || broken { return restart(at: to, after: .milliseconds(350)) }
            if let s = playing {
                let ready = player.currentItem?.seekableTimeRanges.last?.timeRangeValue.end.seconds ?? 0
                guard to >= s.at, ready.isFinite, to - s.at <= ready else { return restart(at: to, after: .milliseconds(350)) }
            }
            let mine = newTurn()
            fresh = false
            now = to
            asked = to
            said = ""
            let place = CMTime(seconds: to - (playing?.at ?? 0), preferredTimescale: 600)
            Task {
                await player.seek(to: place, toleranceBefore: .zero, toleranceAfter: .zero)
                settle(mine)
            }
            Task {
                // Usually it's there at once. Over a slow connection it isn't, and the wheel says so
                try? await Task.sleep(for: .milliseconds(400))
                guard mine == turn, moving else { return }
                stalled = true
                tell()
            }
        }

        /// Has the film start again from a place: one beyond what's been made, or the same one in
        /// another size or language, or after it broke off.
        private func restart(at wanted: Double, after pause: Duration = .zero) {
            guard let client else { return }
            let mine = newTurn()
            // From the very end there'd be nothing for the NAS to make
            let place = max(0, min(wanted, length.map { $0 - 2 } ?? .infinity))
            starting = true
            finished = false
            now = place
            asked = place
            said = ""
            player?.pause()
            tell()          // the lock screen's clock stands still until it plays again
            Task {
                // Three taps on "forward 30 seconds" are one move, not three sessions
                if pause > .zero { try? await Task.sleep(for: pause) }
                guard mine == turn, !closed else { return }
                do {
                    try await begin(at: place, mine)
                    guard mine == turn, !closed else { return }
                    keepChoice()
                } catch {
                    guard mine == turn, !closed else { return }
                    (height, audio) = works
                    let why = words(for: error, from: client)
                    guard seen else {
                        starting = why == nil
                        problem = why
                        tell()
                        if let why { whenDone?(why) }
                        return
                    }
                    // Couldn't move: carry on from where it was
                    if let why { say(why) }
                    now = position ?? now
                    if broken { going = false }
                }
                settle(mine)
            }
        }

        // MARK: Choosing

        func choose(speed: Double) {
            self.speed = speed
            player?.defaultRate = Float(speed)
            if going, !moving { player?.rate = Float(speed) }
            tell()
        }

        /// Another size, from where the film is.
        func choose(height: Int) {
            guard !opening, height != self.height else { return }
            self.height = height
            restart(at: now)
        }

        /// Another language, from where the film is.
        func choose(audio id: Int) {
            let wanted = id == film?.info.audio.first?.id ? nil : id
            guard !opening, wanted != audio else { return }
            audio = wanted
            restart(at: now)
        }

        /// A size or a language that was picked, and plays, is what the next film starts in too: the
        /// size on this iPhone from now on, the language as long as the player is open.
        private func keepChoice() {
            if height != works.height { UserDefaults.standard.set(height, forKey: Watching.heightKey) }
            if audio != works.audio, let tracks = film?.info.audio { pickedAudio = (tracks.first { $0.id == audio } ?? tracks.first)?.label }
            works = (height, audio)
        }

        func choose(subtitles id: String) {
            guard !opening else { return }
            pickedSubs = film?.info.subs.first { $0.id == id }?.label ?? ""
            show(subtitles: id)
        }

        private func show(subtitles id: String) {
            quietSubtitles()
            guard !id.isEmpty, let client, case .file(let item) = what else { return }
            subs = id
            reading = Task { [weak self] in
                // The NAS reads a track out of the file the first time it's asked for. Until then
                // nothing shows, so it says why
                let slow = Task { [weak self] in
                    try? await Task.sleep(for: .seconds(2.5))
                    if !Task.isCancelled { self?.say("Reading the subtitles out of the video. A long one takes a few minutes the first time.") }
                }
                defer { slow.cancel() }
                do {
                    let text = try await client.videoSubtitles(item.id, id)
                    // A long film has a couple of thousand lines: read away from the screen's own thread
                    let read = await Task.detached { Watching.cues(in: text) }.value
                    guard let self, !Task.isCancelled else { return }
                    slow.cancel()
                    guard !read.isEmpty else {
                        subs = ""
                        return say("These subtitles have no lines in them")
                    }
                    cues = read
                    tick()
                } catch {
                    guard let self, !Task.isCancelled else { return }
                    subs = ""
                    if error as? APIError == .notSignedIn { session?.ended(for: client) } else { say("Those subtitles couldn't be read") }
                }
            }
        }

        private func quietSubtitles() {
            reading?.cancel()
            reading = nil
            subs = ""
            cues = []
            said = ""
        }

        // MARK: Following what the player does

        private func watch(_ player: AVPlayer) {
            // Often enough for subtitles to come with the words they're for
            ticking = player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.1, preferredTimescale: 600), queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.tick() }
            }
            playerWatch = [
                player.observe(\.timeControlStatus) { [weak self] _, _ in Task { @MainActor in self?.follow() } },
                player.observe(\.isExternalPlaybackActive) { [weak self] _, _ in Task { @MainActor in self?.findTV() } },
            ]
        }

        private func watch(_ item: AVPlayerItem) {
            itemWatch = [
                item.observe(\.status) { [weak self] item, _ in Task { @MainActor in self?.changed(item) } },
                item.observe(\.presentationSize) { [weak self] item, _ in
                    let size = item.presentationSize
                    Task { @MainActor in
                        guard let self, item === self.player?.currentItem, size.width > 0 else { return }
                        self.shape = size
                    }
                },
            ]
            itemNotes.forEach(NotificationCenter.default.removeObserver)
            itemNotes = [
                NotificationCenter.default.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: item, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.cameToEnd(item) }
                },
                NotificationCenter.default.addObserver(forName: AVPlayerItem.failedToPlayToEndTimeNotification, object: item, queue: .main) { [weak self] note in
                    let why = note.userInfo?[AVPlayerItemFailedToPlayToEndTimeErrorKey] as? NSError
                    MainActor.assumeIsolated { self?.fell(item, why) }
                },
            ]
        }

        private func tick() {
            guard !moving, !closed, let place = position else { return }
            if length == nil, playing == nil, let whole = player?.currentItem?.duration.seconds, whole.isFinite, whole > 0 {
                length = whole
                tell()
            }
            if abs(place - now) >= 0.2 { now = place }
            let words = Watching.words(at: place, in: cues)
            if words != said { said = words }
            let close = next != nil && !finished && (length.map { place >= $0 - Watching.credits(of: $0) } ?? false)
            if close != ending { ending = close }
            // It has played on for a while since it broke off: whatever that was is over
            if failures > 0, place > asked + 15 { failures = 0 }
        }

        /// The player started, stopped or ran short, whoever told it to: these controls, the lock
        /// screen, the small window, a phone call.
        private func follow() {
            guard !moving, !closed, let player else { return }
            let waited = stalled
            stalled = player.timeControlStatus == .waitingToPlayAtSpecifiedRate
            let on = player.timeControlStatus != .paused
            guard on != going else {
                // The lock screen's clock waits with the film, and goes on with it
                if stalled != waited { tell() }
                return
            }
            going = on
            if !on { stoppedAt = .now }
            tell()
            guard !on, !finished else { return }
            // Paused: how far it got is kept at once, as the web's player does, and the NAS hears
            // that nobody will ask for more for a while, which it would otherwise take for the end
            Task { await remember() }
            if let playing, let client { Task { try? await client.keepPlaying(playing.session, paused: true) } }
        }

        private func changed(_ item: AVPlayerItem) {
            guard item === player?.currentItem, !closed else { return }
            switch item.status {
            case .readyToPlay:
                seen = true
                if let standsIn { say(standsIn) }
                standsIn = nil
                Task { await keepToMenus(item) }
                // A stream that's still being made opens near its end, as live TV would, once
                // there's enough of it by then. This one starts where it was asked to
                if fresh, playing != nil, item.currentTime().seconds > 2 {
                    Task { await player?.seek(to: .zero, toleranceBefore: .zero, toleranceAfter: .zero) }
                }
                fresh = false
            case .failed: fell(item, item.error)
            default: break
            }
        }

        /// The player gave up on what it was given.
        private func fell(_ item: AVPlayerItem, _ why: (any Error)?) {
            guard item === player?.currentItem, item !== fallen, !closed else { return }
            fallen = item
            opening = false
            let here = position ?? 0
            let place = moving || here <= 1 ? asked : here
            let cutOff = Self.isNetwork(why)
            if playing == nil, !cutOff, !converts, film?.info.video != nil {
                // It said it could play this and couldn't: have the NAS convert it
                converts = true
                carryOn(from: place)
            } else if playing != nil || cutOff, failures < 2 {
                // The way to the NAS broke, or the NAS stopped sending (it was restarted, or this
                // iPhone slept too long): from here again
                failures += 1
                carryOn(from: place, after: .seconds(1))
            } else if let why, cutOff {
                session?.wentQuiet()
                giveUp(why.localizedDescription)
            } else if film == nil, copy != nil {
                giveUp("This \(ThisDevice.name) can't play this video without your Nasby.")
            } else {
                giveUp("This \(ThisDevice.name) can't play this video." + (why.map { " (\($0.localizedDescription))" } ?? ""))
            }
        }

        /// Starts again after a break, and plays on if it was playing: the player may have stopped a
        /// moment before it said what's wrong.
        private func carryOn(from place: Double, after pause: Duration = .zero) {
            if Date.now.timeIntervalSince(stoppedAt) < 1 { going = true }
            restart(at: place, after: pause)
        }

        /// It stops where it is, and says why. Play has another go from there.
        private func giveUp(_ words: String) {
            turn += 1
            moving = false
            starting = false
            stalled = false
            going = false
            player?.pause()
            if seen { say(words) } else { problem = words }
            tell()
            rest()
            whenDone?(words)
        }

        /// Whether it was the way to the NAS that failed, and not the film.
        private static func isNetwork(_ error: (any Error)?) -> Bool {
            var next = error as NSError?
            while let e = next {
                if e.domain == NSURLErrorDomain { return true }
                next = e.userInfo[NSUnderlyingErrorKey] as? NSError
            }
            return false
        }

        private func cameToEnd(_ item: AVPlayerItem) {
            guard item === player?.currentItem, !moving, !closed else { return }
            if playing != nil, let length, let position, position < length - 30 {
                // The pieces ran out early: on from here
                guard failures < 2 else {
                    fallen = item
                    return giveUp("The NAS stopped sending this video. Play tries again from here.")
                }
                failures += 1
                return carryOn(from: position)
            }
            finished = true
            going = false
            stalled = false
            ending = false
            if let length { now = length }
            said = ""
            tell()
            if remembers, !isOlder, let client, case .file(let file) = what { Task { try? await client.videoFinished(file.id) } }
            if next != nil, option("library.next", unset: true) {
                countDown()
            } else if remembers {
                over = true
                whenDone?(nil)
            }
        }

        private func findTV() {
            guard let player, player.isExternalPlaybackActive else {
                tv = nil
                return
            }
            #if os(iOS)
            let screen = AVAudioSession.sharedInstance().currentRoute.outputs.first { $0.portType == .airPlay }
            tv = screen?.portName ?? "your TV"
            #else
            tv = "your TV"
            #endif
        }

        // MARK: The next episode

        private func countDown() {
            #if os(iOS)
            if UIApplication.shared.applicationState == .background {
                // With the app left, the next one starts by itself only where this one was watched:
                // in the small window, or on a TV. "Next" is there on coming back
                guard isWatchedElsewhere else { return }
                stayAwake()
            }
            #endif
            counting?.cancel()
            // Longer for those who look for "Stop here" by listening or with a switch
            let wait = Spoken.isVoiceOverOn || Spoken.isSwitchControlOn ? 20 : 8
            left = wait
            if let next { AccessibilityNotification.Announcement("Next in \(wait) seconds: \(next.line)").post() }
            counting = Task { [weak self] in
                while let left = self?.left, left > 0 {
                    try? await Task.sleep(for: .seconds(1))
                    if Task.isCancelled { return }
                    self?.left = left - 1
                }
                // The iPhone may have been locked with the small window on it
                #if os(iOS)
                if UIApplication.shared.applicationState == .background { self?.wentAway() }
                #endif
                if self?.left != nil { self?.playNext() }
            }
        }

        private func stopCounting() {
            counting?.cancel()
            left = nil
            rest()
        }

        /// The picture is somewhere that stays when the app is left.
        private var isWatchedElsewhere: Bool { pip.isSeen || tv != nil }

        /// The app was left, or the iPhone locked; or the small window was closed after that. The next
        /// episode doesn't start by itself where nobody would see it.
        func wentAway() {
            guard left != nil else { return }
            if isWatchedElsewhere { stayAwake() } else { stopCounting() }
        }

        /// Between two episodes nothing plays, and iOS would put the app to sleep behind the small
        /// window before the next one starts. This asks it for the moment that takes.
        private func stayAwake() {
            #if os(iOS)
            guard awake == .invalid else { return }
            awake = UIApplication.shared.beginBackgroundTask { [weak self] in self?.rest() }
            #endif
        }

        private func rest() {
            #if os(iOS)
            guard awake != .invalid else { return }
            UIApplication.shared.endBackgroundTask(awake)
            awake = .invalid
            #endif
        }

        /// Goes on to the next episode, from its start as the web's player does.
        func playNext() {
            guard let next, !closed else { return }
            save()
            counting?.cancel()
            left = nil
            going = true
            Task { await open(.file(next.item), at: 0) }
        }

        /// What the file is called at the top of the screen: an episode under its show's name.
        private func call() {
            guard !looking else { return }
            switch what {
            case .immich(_, let name, _): (title, detail) = (name, nil)
            case .file(let item):
                let entry = queue.first { $0.id == item.id } ?? Entry(item)
                (title, detail) = (entry.title, entry.detail)
            case nil: break
            }
            tell()
        }

        /// Which film or show this is, for its name and for the episodes that come after it.
        private func findQueue(for what: Playable) async {
            if case .file(let item) = what, await session?.isBack() == true, let client, let one = try? await client.videoTitle(item.id) {
                queue = Watching.queue(one, playing: item.id)
            }
            looking = false
            call()
        }

        // MARK: What the NAS is told

        /// How far this got, for the Library. Nil when that isn't kept, or it has hardly begun.
        private var reached: (id: Int, position: Double, length: Double?)? {
            guard remembers, !opening, !finished, !isOlder, case .file(let item) = what, let position = moving ? now : position, position > 1 else { return nil }
            return (item.id, position, length)
        }

        /// Tells the Library how far this got, so it can be picked up later, here or in a browser.
        private func remember() async {
            guard let client, let reached else { return }
            try? await client.progress(reached.id, position: reached.position, duration: reached.length)
        }

        /// The same just before the film changes or the screen goes, without waiting for it.
        private func save() {
            guard let client, let reached else { return }
            Task { try? await client.progress(reached.id, position: reached.position, duration: reached.length) }
        }

        /// The same, for whoever puts the player's screen away while it plays on.
        func keepPlace() { save() }

        /// While it plays. A pause tells the Library at once.
        func rememberNowAndThen() async {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(15))
                if Task.isCancelled { return }
                if going { await remember() }
            }
        }

        /// Every 30 seconds the NAS hears that this is still being watched; without that it stops converting.
        func keepAlive() async {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(30))
                if Task.isCancelled { return }
                guard let playing, let client else { continue }
                try? await client.keepPlaying(playing.session, paused: player?.rate == 0)
            }
        }

        private func stop(_ session: PlaySession) {
            guard let client else { return }
            Task { try? await client.keepPlaying(session.session, stop: true) }
        }

        /// The screen is going: the film stops, how far it got is kept, the NAS stops converting, and
        /// the lock screen and the headphones' buttons are the music's again.
        func close() {
            guard !closed else { return }
            save()
            closed = true
            turn += 1
            dropStrip()
            [reading, counting, fading].forEach { $0?.cancel() }
            player?.pause()
            if let playing { stop(playing) }
            if let ticking { player?.removeTimeObserver(ticking) }
            ticking = nil
            playerWatch = []
            itemWatch = []
            itemNotes.forEach(NotificationCenter.default.removeObserver)
            itemNotes = []
            pip.close()
            rest()
            guard session != nil else { return }
            remote.giveBack()
            MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
            MusicPlayer.shared.standAside(false)
        }

        /// Once the screen has gone: another app's podcast, which the film made stop, hears that it may
        /// go on. Not while there's music in this app, which waits to be played on.
        func giveSoundBack() {
            guard session != nil, MusicPlayer.shared.current == nil, !MusicPlayer.shared.isAside else { return }
            // iOS takes the sound back only from an app that has nothing left to play
            player?.replaceCurrentItem(with: nil)
            #if os(iOS)
            Task.detached { try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation) }
            #endif
        }

        // MARK: What the lock screen shows

        /// The lock screen shows its picture to whoever picks the phone up. It gets none of a film that's
        /// marked sensitive, unless this account shows those.
        private func findCover(for what: Playable) async {
            cover = nil
            guard let client, !(session?.config?.sensitiveMode ?? .blur).veils(what.sensitive) else { return }
            let url = switch what {
            case .file(let item): remembers ? client.libraryCoverURL(item.id) : client.thumbURL(item.id, large: true)
            case .immich(let id, _, _): client.immichThumbURL(id, preview: true, video: true)
            }
            guard let image = await Pictures.shared.image(url, from: client), what == self.what else { return }
            cover = image
            tell()
        }

        /// Fills in the lock screen, Control Center and the headphones' display. Only when something
        /// changes: between times they keep the clock themselves.
        private func tell() {
            guard session != nil, !closed else { return }
            var info: [String: Any] = [
                MPMediaItemPropertyTitle: detail ?? title,
                MPNowPlayingInfoPropertyMediaType: MPNowPlayingInfoMediaType.video.rawValue,
                MPNowPlayingInfoPropertyElapsedPlaybackTime: now,
                MPNowPlayingInfoPropertyDefaultPlaybackRate: speed,
                MPNowPlayingInfoPropertyPlaybackRate: going && !waits && problem == nil ? speed : 0,
            ]
            if detail != nil { info[MPMediaItemPropertyArtist] = title }
            if let length { info[MPMediaItemPropertyPlaybackDuration] = length }
            if let cover { info[MPMediaItemPropertyArtwork] = Self.artwork(cover) }
            MPNowPlayingInfoCenter.default().nowPlayingInfo = info
        }

        /// Made outside the main actor: the system asks for the picture from a thread of its own.
        private nonisolated static func artwork(_ image: UIImage) -> MPMediaItemArtwork {
            MPMediaItemArtwork(boundsSize: image.size) { _ in image }
        }
    }

    /// The lock screen's and the headphones' buttons while a film is on: targets of its own beside
    /// the music's, which stand aside meanwhile. Everything goes back as it was.
    @MainActor
    final class Remote {
        private var targets: [(command: MPRemoteCommand, token: Any)] = []
        private var others: [(command: MPRemoteCommand, was: Bool)] = []
        private var steps: [(command: MPSkipIntervalCommand, was: [NSNumber])] = []

        func take(for deck: Deck) {
            guard targets.isEmpty else { return }
            let center = MPRemoteCommandCenter.shared()
            steps = [center.skipBackwardCommand, center.skipForwardCommand].map { ($0, $0.preferredIntervals) }
            center.skipBackwardCommand.preferredIntervals = [10]
            center.skipForwardCommand.preferredIntervals = [30]
            targets = [
                Self.target(center.playCommand, deck) { deck, _ in deck.play() },
                Self.target(center.pauseCommand, deck) { deck, _ in deck.pause() },
                Self.target(center.togglePlayPauseCommand, deck) { deck, _ in deck.toggle() },
                Self.target(center.skipBackwardCommand, deck) { deck, seconds in deck.skip(-seconds) },
                Self.target(center.skipForwardCommand, deck) { deck, seconds in deck.skip(seconds) },
                Self.target(center.changePlaybackPositionCommand, deck) { deck, seconds in deck.jump(to: seconds) },
            ]
            // The music's "next" and "previous" would take the two skips' places on the lock screen
            others = [center.nextTrackCommand, center.previousTrackCommand, center.skipBackwardCommand, center.skipForwardCommand].map { ($0, $0.isEnabled) }
            for other in others { other.command.isEnabled = other.command is MPSkipIntervalCommand }
        }

        /// Only its own targets, by what `addTarget` gave for each: the music's stay.
        func giveBack() {
            for target in targets { target.command.removeTarget(target.token) }
            for other in others { other.command.isEnabled = other.was }
            for step in steps { step.command.preferredIntervals = step.was }
            targets = []
            others = []
            steps = []
        }

        /// The system calls from whatever thread it likes, so the work is handed to the main one.
        private nonisolated static func target(_ command: MPRemoteCommand, _ deck: Deck,
                                               _ work: @MainActor @Sendable @escaping (Deck, Double) -> Void) -> (command: MPRemoteCommand, token: Any) {
            let token = command.addTarget { [weak deck] event in
                let seconds = (event as? MPSkipIntervalCommandEvent)?.interval ?? (event as? MPChangePlaybackPositionCommandEvent)?.positionTime ?? 0
                Task { @MainActor in
                    if let deck { work(deck, seconds) }
                }
                return .success
            }
            return (command, token)
        }
    }
}

extension NasbyClient {
    /// Something for AVPlayer to play from this NAS, carrying the session.
    ///
    /// `type` is the file's ending ("m4a"). The player goes by the type the NAS names, the address
    /// having no ending, and Nasby names some that iOS doesn't know (audio/mp4a-latm for .m4a).
    func asset(_ url: URL, type: String? = nil) -> AVURLAsset {
        var options: [String: Any] = [:]
        if !sessionCookies.isEmpty { options[AVURLAssetHTTPCookiesKey] = sessionCookies }
        if let type, let mime = Self.mime(type) { options[AVURLAssetOverrideMIMETypeKey] = mime }
        return AVURLAsset(url: url, options: options)
    }

    static func mime(_ type: String) -> String? {
        switch type.lowercased() {
        case "m4a", "m4b", "alac": "audio/mp4"
        case "mp3": "audio/mpeg"
        case "aac": "audio/aac"
        case "flac": "audio/flac"
        case "wav": "audio/wav"
        case "aif", "aiff": "audio/aiff"
        case "caf": "audio/x-caf"
        case "mp4": "video/mp4"
        case "m4v": "video/x-m4v"
        case "mov": "video/quicktime"
        default: nil
        }
    }
}
