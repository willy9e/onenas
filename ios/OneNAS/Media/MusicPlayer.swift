import AVFoundation
import MediaPlayer
import SwiftUI

/// The music that's playing: one queue for the whole app, which keeps going in the background and
/// answers the lock screen's and headphones' buttons.
@MainActor @Observable
final class MusicPlayer {
    static let shared = MusicPlayer()

    private(set) var queue: [Item] = []
    private(set) var index = 0
    private(set) var isPlaying = false
    private(set) var position: Double = 0
    private(set) var duration: Double = 0
    private(set) var artwork: UIImage?
    /// Why the current song isn't playing, when it can't.
    private(set) var problem: String?
    /// Goes up each time the NAS has been told how far an audiobook has got, for a page that shows
    /// the book to know that it can load again.
    private(set) var heard = 0

    var current: Item? { queue.indices.contains(index) ? queue[index] : nil }
    var hasNext: Bool { index + 1 < queue.count }

    @ObservationIgnored private let player = AVPlayer()
    @ObservationIgnored private var client: OneNASClient?
    @ObservationIgnored private var ready = false
    /// A film is on screen: the lock screen and the headphones' buttons are its, not the music's.
    @ObservationIgnored private(set) var isAside = false
    /// The queue is an audiobook's parts, and the NAS keeps the place in it.
    @ObservationIgnored private(set) var isBook = false
    /// These watch the song for going wrong, and the player for starting and stopping.
    @ObservationIgnored private var watching: NSKeyValueObservation?
    @ObservationIgnored private var following: NSKeyValueObservation?
    /// The seek that hasn't landed yet. Until it does, the player still tells the old time.
    @ObservationIgnored private var seeking: UUID?
    /// When a book's place was last kept, and the last word to the NAS about it.
    @ObservationIgnored private var kept = Date.now
    @ObservationIgnored private var telling: Task<Void, Never>?

    /// Plays these from the one at `start`. An audiobook says so, and where in that part to begin:
    /// how far it gets is then kept on the NAS.
    func play(_ tracks: [Item], at start: Int, from client: OneNASClient, asBook: Bool = false, place: Double = 0) {
        guard tracks.indices.contains(start) else { return }
        setUp()
        keepPlace()
        self.client = client
        isBook = asBook
        queue = tracks
        load(start, at: place)
    }

    /// The same NAS is at another address now: what's asked of it from here on goes there. The song
    /// that's on carries on with what it has.
    func use(_ client: OneNASClient) {
        if self.client != nil { self.client = client }
    }

    func toggle() {
        isPlaying ? pause() : resume()
    }

    func pause() {
        player.pause()
        follow()
    }

    func resume() {
        guard current != nil else { return }
        // A song that failed never plays again as it is: it's asked for afresh, from where it had got to
        if problem != nil { return load(index, at: position) }
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .default)
        try? AVAudioSession.sharedInstance().setActive(true)
        player.play()
        follow()
    }

    /// Whether it's playing is the player's to say: iOS pauses it too, when the headphones come out,
    /// another app plays something or a call comes in. A song that's waiting for the NAS isn't paused.
    private func follow() {
        let playing = current != nil && player.timeControlStatus != .paused
        if playing != isPlaying {
            isPlaying = playing
            if !playing { keepPlace() }
        }
        tellLockScreen()
    }

    /// While a film plays the song stays paused, and the system's buttons and the lock screen are
    /// left to the film: both would answer the same press otherwise. The queue is kept for after.
    func standAside(_ aside: Bool) {
        guard aside != isAside else { return }
        if aside {
            pause()
            isAside = true
            if current != nil { MPNowPlayingInfoCenter.default().nowPlayingInfo = nil }
        } else {
            isAside = false
            tellLockScreen()
        }
    }

    func next() {
        guard hasNext else { return }
        keepPlace()
        load(index + 1)
    }

    /// Back to the start of this song, or to the one before when it has only just begun.
    func previous() {
        if position > 3 || index == 0 { seek(to: 0) } else { load(index - 1) }
    }

    func seek(to seconds: Double) {
        let this = UUID()
        seeking = this
        position = seconds
        player.seek(to: CMTime(seconds: seconds, preferredTimescale: 600)) { [weak self] _ in
            Task { @MainActor in
                // A newer seek, or another song, has taken over from this one
                guard let self, self.seeking == this else { return }
                self.seeking = nil
                self.tellLockScreen()
                // Moved while it's paused: nothing else would keep a book's new place
                if !self.isPlaying { self.keepPlace() }
            }
        }
    }

    /// At sign-out, and when the player is closed.
    func stop() {
        keepPlace()
        player.pause()
        player.replaceCurrentItem(with: nil)
        client = nil
        isBook = false
        queue = []
        index = 0
        isPlaying = false
        seeking = nil
        position = 0
        duration = 0
        artwork = nil
        problem = nil
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }

    /// Plays one of the queue, from `place` in it.
    private func load(_ i: Int, at place: Double = 0) {
        guard let client, queue.indices.contains(i) else { return }
        let track = queue[i]
        index = i
        seeking = nil
        position = place
        duration = Self.seconds(track.length) ?? 0
        artwork = nil
        problem = nil
        kept = .now
        // A song that's kept on this iPhone plays from here, whether or not the NAS is there
        let item = AVPlayerItem(asset: client.asset(Offline.shared.file(for: track) ?? client.fileURL(track.id), type: track.type))
        watching = item.observe(\.status) { [weak self] item, _ in
            guard item.status == .failed else { return }
            let words = Self.words(for: item.error)
            Task { @MainActor in self?.failed(item, words) }
        }
        player.replaceCurrentItem(with: item)
        if place > 0 { seek(to: place) }
        resume()
        Task {
            let cover = await Pictures.shared.image(client.thumbURL(track.id, large: true), from: client)
            guard player.currentItem === item else { return }
            artwork = cover
            tellLockScreen()
        }
    }

    /// The song can't go on. The player itself would wait for it for ever, so it's paused.
    private func failed(_ item: AVPlayerItem, _ words: String) {
        guard player.currentItem === item else { return }
        problem = words
        pause()
    }

    /// The song has played to its end: on to the next, or back to the start of the last, to wait there.
    private func ended() {
        if isBook, let part = current {
            tell { try await $0.markSeen([part.id], done: true) }
            position = 0            // it's finished: there's no place in it to keep
        }
        if hasNext {
            next()
        } else {
            pause()
            seek(to: 0)
        }
    }

    /// How far a book has got, for the NAS to keep: it's picked up from there next time, here or in a
    /// browser, as a film is.
    private func keepPlace() {
        guard isBook, let part = current, position > 1 else { return }
        kept = .now
        let (at, length) = (position, duration)
        tell { try await $0.progress(part.id, position: at, duration: length) }
    }

    /// One thing at a time and in order, so what's said last is what the NAS keeps. Each is given ten
    /// seconds, so they don't pile up behind a NAS that has gone quiet.
    private func tell(_ what: @escaping @Sendable (OneNASClient) async throws -> Void) {
        guard let client else { return }
        let before = telling
        telling = Task {
            await before?.value
            if (try? await Session.within(10) { try await what(client) }) != nil { heard += 1 }
        }
    }

    private func setUp() {
        guard !ready else { return }
        ready = true
        // The player doesn't pause between one song and the next, or the buttons would show it
        player.actionAtItemEnd = .none
        following = player.observe(\.timeControlStatus) { [weak self] _, _ in
            Task { @MainActor in self?.follow() }
        }
        player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.5, preferredTimescale: 600), queue: .main) { [weak self] time in
            MainActor.assumeIsolated { self?.tick(time.seconds) }
        }
        NotificationCenter.default.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] note in
            let ended = note.object as? AVPlayerItem
            MainActor.assumeIsolated {
                guard let self, ended === self.player.currentItem else { return }
                self.ended()
            }
        }
        NotificationCenter.default.addObserver(forName: AVPlayerItem.failedToPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] note in
            let item = note.object as? AVPlayerItem
            let words = Self.words(for: note.userInfo?[AVPlayerItemFailedToPlayToEndTimeErrorKey] as? NSError)
            MainActor.assumeIsolated {
                if let item { self?.failed(item, words) }
            }
        }
        let remote = MPRemoteCommandCenter.shared()
        remote.playCommand.addTarget { [weak self] _ in Self.answer(self) { $0.resume() } }
        remote.pauseCommand.addTarget { [weak self] _ in Self.answer(self) { $0.pause() } }
        remote.togglePlayPauseCommand.addTarget { [weak self] _ in Self.answer(self) { $0.toggle() } }
        remote.nextTrackCommand.addTarget { [weak self] _ in Self.answer(self) { $0.next() } }
        remote.previousTrackCommand.addTarget { [weak self] _ in Self.answer(self) { $0.previous() } }
        remote.changePlaybackPositionCommand.addTarget { [weak self] event in
            let to = (event as? MPChangePlaybackPositionCommandEvent)?.positionTime ?? 0
            return Self.answer(self) { $0.seek(to: to) }
        }
    }

    /// One of the system's buttons, from whatever thread it calls on: done unless a film has the floor.
    private nonisolated static func answer(_ music: MusicPlayer?,
                                           _ work: @MainActor @Sendable @escaping (MusicPlayer) -> Void) -> MPRemoteCommandHandlerStatus {
        Task { @MainActor in
            guard let music, !music.isAside else { return }
            work(music)
        }
        return .success
    }

    /// Twice a second while it plays, and when it starts, stops or jumps.
    private func tick(_ time: Double) {
        // Not there yet, or gone wrong: it says 0, whatever the place it was to begin at
        guard let item = player.currentItem, item.status == .readyToPlay else { return }
        if seeking == nil, time.isFinite { position = time }
        // The song itself knows its length best, and only it does when its tags have none
        let length = item.duration.seconds
        if length.isFinite, length > 0, length != duration {
            duration = length
            tellLockScreen()
        }
        if isPlaying, Date.now.timeIntervalSince(kept) > 15 { keepPlace() }
    }

    private func tellLockScreen() {
        guard let t = current, !isAside else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: t.displayName,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: position,
            MPNowPlayingInfoPropertyPlaybackRate: isPlaying ? 1.0 : 0.0,
        ]
        if let a = t.trackArtist ?? t.artist { info[MPMediaItemPropertyArtist] = a }
        if let a = t.album { info[MPMediaItemPropertyAlbumTitle] = a }
        if duration > 0 { info[MPMediaItemPropertyPlaybackDuration] = duration }
        if let artwork { info[MPMediaItemPropertyArtwork] = Self.cover(artwork) }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    /// Made outside the main actor: the system asks for the picture from a thread of its own.
    private nonisolated static func cover(_ image: UIImage) -> MPMediaItemArtwork {
        MPMediaItemArtwork(boundsSize: image.size) { _ in image }
    }

    /// Why a song isn't playing. A NAS that didn't answer is no fault of the file's, and Play may well
    /// work the next time it's pressed.
    nonisolated static func words(for error: Error?) -> String {
        guard let error else { return "This iPhone can't play this file." }
        switch (error as? URLError)?.code {
        case .cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet, .timedOut, .cannotFindHost, .dnsLookupFailed:
            return "Your OneNAS isn't answering."
        default:
            return "This iPhone can't play this file. (\(error.localizedDescription))"
        }
    }

    /// "3:45" or "1:02:03" as seconds.
    static func seconds(_ text: String?) -> Double? {
        guard let text else { return nil }
        let parts = text.split(separator: ":").map { Double($0) }
        guard !parts.isEmpty, !parts.contains(nil) else { return nil }
        return parts.reduce(0) { $0 * 60 + ($1 ?? 0) }
    }

    static func clock(_ seconds: Double) -> String {
        let s = Int(max(0, seconds.isFinite ? seconds : 0))
        return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : String(format: "%d:%02d", s / 60, s % 60)
    }
}

/// The strip above the tab bar while there's music loaded: what's playing, with play and next
/// within reach. A tap on the rest of it opens the full player.
struct MiniPlayer: View {
    @State private var showing = false
    /// "Close player" was chosen in the full player: the music stops once that sheet has gone.
    @State private var closes = false

    var body: some View {
        let music = MusicPlayer.shared
        if let track = music.current {
            let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
            HStack(spacing: 0) {
                Button { showing = true } label: {
                    HStack(spacing: 12) {
                        Cover(image: music.artwork, size: 38)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(track.songName).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1)
                            if let p = music.problem {
                                Text(p).font(.caption).foregroundStyle(Theme.warn).lineLimit(1)
                            } else if let a = track.trackArtist ?? track.artist {
                                Text(a).font(.caption).foregroundStyle(Theme.muted).lineLimit(1)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .frame(maxHeight: .infinity)
                }
                .accessibilityHint("Opens the player")
                Button { music.toggle() } label: {
                    Image(systemName: music.isPlaying ? "pause.fill" : "play.fill").font(.title3).frame(width: 44, height: 44)
                }
                .accessibilityLabel(music.isPlaying ? "Pause" : "Play")
                Button { music.next() } label: {
                    Image(systemName: "forward.fill").font(.body).frame(width: 38, height: 44)
                }
                .disabled(!music.hasNext)
                .accessibilityLabel("Next song")
            }
            .buttonStyle(GlyphButton())
            .foregroundStyle(Theme.ink)
            .padding(.leading, 6).padding(.trailing, 4)
            // No taller than a row at any text size: on its side an iPhone has little height to give
            .frame(height: 50)
            .dynamicTypeSize(...DynamicTypeSize.xxLarge)
            .background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
            // With room to spare (the tab bar at the side, a folding iPhone opened) it stays a strip, in the middle
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 12).padding(.bottom, 6)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("miniplayer")
            .sheet(isPresented: $showing, onDismiss: closed) { NowPlaying(closes: $closes) }
        }
    }

    private func closed() {
        guard closes else { return }
        closes = false
        MusicPlayer.shared.stop()
    }
}

/// A glyph, or a row, that's a button in the player: it dims while it's pressed, and when there's
/// nothing for it to do.
private struct GlyphButton: ButtonStyle {
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .contentShape(Rectangle())
            .opacity(enabled ? (configuration.isPressed ? 0.5 : 1) : 0.3)
    }
}

/// A song's picture, square, or a note on a quiet tile when it has none (or it hasn't arrived yet).
struct Cover: View {
    var image: UIImage?
    /// The square's side. Nil takes the room it's given.
    var size: CGFloat?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: min(16, (size ?? 360) * 0.2), style: .continuous)
        Theme.field
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if let image {
                    Image(uiImage: image).resizable().aspectRatio(contentMode: .fill)
                } else {
                    Image(systemName: "music.note").resizable().scaledToFit().scaleEffect(0.3).foregroundStyle(Theme.muted)
                }
            }
            .frame(width: size, height: size)
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
            .accessibilityHidden(true)
    }
}

/// The song that's playing, on a sheet: its cover, whose it is, where it's got to, and the buttons.
/// It fits whatever room the sheet has, from about 380 points tall: see `NowPlayingLayout`.
struct NowPlaying: View {
    @Environment(\.dismiss) private var dismiss
    /// Set when "Close player" is chosen. The strip that put this sheet up stops the music once the
    /// sheet has gone, so the sheet doesn't empty while it's still sliding away.
    @Binding var closes: Bool

    var body: some View {
        let music = MusicPlayer.shared
        VStack(spacing: 0) {
            HStack {
                // On its side an iPhone's sheet fills the screen and has nothing to pull down by
                Button { dismiss() } label: { glyph("chevron.down") }
                    .buttonStyle(GlyphButton())
                    .accessibilityLabel("Hide the player")
                Spacer()
                Menu {
                    // The web player's own "x": the music stops and the strip goes away
                    Button("Close player", systemImage: "xmark") {
                        closes = true
                        dismiss()
                    }
                } label: {
                    glyph("ellipsis")
                }
                .accessibilityLabel("More")
            }
            .padding(.horizontal, 10)
            .padding(.top, 6)
            GeometryReader { box in
                ScrollView {
                    NowPlayingLayout {
                        Cover(image: music.artwork)
                        VStack(spacing: 18) {
                            words
                            Scrubber()
                            Transport()
                        }
                    }
                    .padding(.horizontal, 28)
                    .padding(.bottom, 16)
                    // As tall as the sheet, so there's nothing to scroll unless it can't all fit
                    .frame(minHeight: box.size.height)
                }
                .scrollBounceBehavior(.basedOnSize)
            }
        }
        .presentationBackground(Theme.bg)
        .presentationDragIndicator(.visible)
    }

    private func glyph(_ name: String) -> some View {
        Image(systemName: name)
            .font(.body.weight(.semibold))
            .foregroundStyle(Theme.ink)
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
    }

    @ViewBuilder
    private var words: some View {
        let music = MusicPlayer.shared
        let track = music.current
        // As the web's player has it: whose song it is, and which album it's from
        let from = [track?.trackArtist ?? track?.artist, track?.album].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
        VStack(spacing: 4) {
            Text(track?.songName ?? "")
                .font(.title3.weight(.semibold))
                .foregroundStyle(Theme.ink)
                .lineLimit(2)
                .accessibilityAddTraits(.isHeader)
            if !from.isEmpty {
                Text(from).font(.subheadline).foregroundStyle(Theme.muted).lineLimit(2)
            }
        }
        .multilineTextAlignment(.center)
        if let p = music.problem {
            Text(p).font(.footnote).foregroundStyle(Theme.warn).multilineTextAlignment(.center)
        }
    }
}

/// Where the song has got to, to drag. On its own, so that only this is drawn again as the time ticks.
private struct Scrubber: View {
    /// Where the thumb is while it's held: the song is moved once, when it's let go.
    @State private var dragging: Double?
    /// A finger has the thumb. VoiceOver moves it without one, and then the song goes along at once.
    @State private var held = false

    var body: some View {
        let music = MusicPlayer.shared
        VStack(spacing: 2) {
            Slider(value: Binding(get: { dragging ?? music.position }, set: { if held { dragging = $0 } else { music.seek(to: $0) } }),
                   in: 0...max(music.duration, 1)) { editing in
                held = editing
                if !editing, let to = dragging {
                    music.seek(to: to)
                    dragging = nil
                }
            }
            .tint(Theme.shared.accent)
            .accessibilityLabel("Position")
            .accessibilityValue(MusicPlayer.clock(dragging ?? music.position))
            HStack {
                Text(MusicPlayer.clock(dragging ?? music.position))
                Spacer()
                Text(MusicPlayer.clock(music.duration))
            }
            .font(.caption.monospacedDigit()).foregroundStyle(Theme.muted)
        }
    }
}

/// Back, play or pause, and on. Play is the one filled thing on the sheet.
private struct Transport: View {
    var body: some View {
        let music = MusicPlayer.shared
        HStack(spacing: 28) {
            Button { music.previous() } label: {
                Image(systemName: "backward.fill").font(.system(size: 24)).frame(width: 56, height: 56)
            }
            .accessibilityLabel("Previous song")
            Button { music.toggle() } label: {
                Image(systemName: music.isPlaying ? "pause.fill" : "play.fill")
                    .font(.system(size: 26))
                    .foregroundStyle(Theme.shared.accentInk)
                    .frame(width: 64, height: 64)
                    .background(Theme.shared.accent, in: Circle())
            }
            .accessibilityLabel(music.isPlaying ? "Pause" : "Play")
            Button { music.next() } label: {
                Image(systemName: "forward.fill").font(.system(size: 24)).frame(width: 56, height: 56)
            }
            .disabled(!music.hasNext)
            .accessibilityLabel("Next song")
        }
        .buttonStyle(GlyphButton())
        .foregroundStyle(Theme.ink)
    }
}

/// Where the cover and the controls go in the player, whatever room the sheet has. Upright, the
/// cover sits over the controls, as large as the height left over lets it be. On a sheet that's
/// wide and short (an iPhone on its side), or plainly wider than it's tall (a folding iPhone
/// opened), they go side by side. The same two views are placed either way, so turning the iPhone
/// in the middle of a song moves them and loses nothing. Under what even the smallest cover needs,
/// the sheet scrolls.
struct NowPlayingLayout: Layout {
    /// The cover's side at its largest and at its smallest.
    var most: CGFloat = 360
    var least: CGFloat = 140
    /// Between the cover and the controls.
    var gap: CGFloat = 24
    /// The widest the controls run.
    var widest: CGFloat = 460

    /// Side by side when there's the width for it, and upright would leave the cover little room
    /// or the sheet is plainly wider than tall. `controls` is how tall the controls are.
    nonisolated static func sideBySide(width: CGFloat, height: CGFloat, controls: CGFloat, gap: CGFloat) -> Bool {
        width >= 540 && (height - gap - controls < 220 || width > height * 1.25)
    }

    /// Side by side, the controls get a little over half the width and the cover the rest.
    nonisolated static func columns(_ width: CGFloat, most: CGFloat, widest: CGFloat, gap: CGFloat) -> (cover: CGFloat, controls: CGFloat) {
        let controls = min(widest, ((width - gap) * 0.56).rounded())
        return (min(most, width - gap - controls), controls)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? 360
        guard subviews.count == 2 else { return CGSize(width: width, height: 0) }
        // The sheet's scroll view asks for the least this takes; the frame around it then
        // stretches it to the sheet's own height.
        let floor = need(subviews, in: width)
        guard let height = proposal.height, height.isFinite else { return CGSize(width: width, height: floor) }
        return CGSize(width: width, height: max(height, floor))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard subviews.count == 2 else { return }
        let column = min(widest, bounds.width)
        let upright = subviews[1].sizeThatFits(ProposedViewSize(width: column, height: nil)).height
        if Self.sideBySide(width: bounds.width, height: bounds.height, controls: upright, gap: gap) {
            let columns = Self.columns(bounds.width, most: most, widest: widest, gap: gap)
            let controls = subviews[1].sizeThatFits(ProposedViewSize(width: columns.controls, height: nil)).height
            let side = max(least, min(columns.cover, bounds.height))
            let left = bounds.minX + (bounds.width - side - gap - columns.controls) / 2
            subviews[0].place(at: CGPoint(x: left, y: bounds.midY), anchor: .leading,
                              proposal: ProposedViewSize(width: side, height: side))
            subviews[1].place(at: CGPoint(x: left + side + gap, y: bounds.midY), anchor: .leading,
                              proposal: ProposedViewSize(width: columns.controls, height: controls))
        } else {
            let side = max(least, min(most, bounds.width, bounds.height - gap - upright))
            let top = bounds.minY + max(0, (bounds.height - side - gap - upright) / 2)
            subviews[0].place(at: CGPoint(x: bounds.midX, y: top), anchor: .top,
                              proposal: ProposedViewSize(width: side, height: side))
            subviews[1].place(at: CGPoint(x: bounds.midX, y: top + side + gap), anchor: .top,
                              proposal: ProposedViewSize(width: column, height: upright))
        }
    }

    /// The least height it takes at this width: the smallest cover over the controls, or beside
    /// them where there's the width.
    private func need(_ subviews: Subviews, in width: CGFloat) -> CGFloat {
        if width >= 540 {
            let columns = Self.columns(width, most: most, widest: widest, gap: gap)
            return max(least, subviews[1].sizeThatFits(ProposedViewSize(width: columns.controls, height: nil)).height)
        }
        return least + gap + subviews[1].sizeThatFits(ProposedViewSize(width: min(widest, width), height: nil)).height
    }
}
