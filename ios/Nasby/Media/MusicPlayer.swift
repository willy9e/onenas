import AVFoundation
import MediaPlayer
import SwiftUI

/// The music that's playing, or an audiobook: one queue for the whole app, which keeps going in the
/// background and answers the lock screen's and headphones' buttons.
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
    /// Goes up each time the NAS has been told how far an audiobook or another long recording has got,
    /// for a page that shows it to know that it can load again.
    private(set) var heard = 0
    /// The queue plays in a mixed order. Turned off, it goes back to the list's own.
    private(set) var isShuffled = false
    /// The queue is an audiobook's parts, and the NAS keeps the place in it.
    private(set) var isBook = false
    /// How fast books are read, kept on this iPhone from one to the next. Music is played as it was made.
    private(set) var speed = Listening.speed(UserDefaults.standard.double(forKey: "book.speed"))
    /// When it stops by itself, while the sleep timer is set.
    private(set) var stopsAt: Date?
    /// What this account wants done with pictures marked sensitive, as the cover of what plays may be.
    var sensitives = SensitiveMode.blur {
        didSet { if sensitives != oldValue { tellLockScreen() } }
    }
    /// The blurred cover was tapped, to see it. It stays so for the parts of the same book.
    private(set) var showsCover = false

    var current: Item? { queue.indices.contains(index) ? queue[index] : nil }
    var hasNext: Bool { index + 1 < queue.count }
    /// The cover as the player draws it. An account that hides the marked ones gets the sign for none, as on
    /// the web: the NAS sends it none, but the app may have one from before that was chosen.
    var picture: UIImage? { sensitives.leavesOut(current?.sensitive) ? nil : artwork }
    /// Whether it's drawn blurred.
    var veilsPicture: Bool { picture != nil && sensitives.veils(current?.sensitive, tapped: showsCover) }

    @ObservationIgnored private let player = AVPlayer()
    #if os(macOS) && DEBUG
    /// For a long try on a Mac that somebody else sits at.
    func hush() { player.isMuted = true }
    #endif
    @ObservationIgnored private var client: NasbyClient?
    @ObservationIgnored private var ready = false
    /// A film is on screen: the lock screen and the headphones' buttons are its, not the music's.
    @ObservationIgnored private(set) var isAside = false
    /// A long recording goes on from where it was left: the web's "When you come back", for this account.
    @ObservationIgnored var picksUp = true
    /// The list in its own order, for when the mixing is turned off.
    @ObservationIgnored private var inOrder: [Item] = []
    @ObservationIgnored private var stopping: Task<Void, Never>?
    /// This recording's place is settled or has been asked for, and the asking that's still on its way.
    /// Until that's back nothing is kept, or a few seconds from the start would take the place of an hour.
    @ObservationIgnored private var hasAsked = false
    @ObservationIgnored private var asking: UUID?
    /// These watch the song for going wrong, and the player for starting and stopping.
    @ObservationIgnored private var watching: NSKeyValueObservation?
    @ObservationIgnored private var following: NSKeyValueObservation?
    /// The seek that hasn't landed yet. Until it does, the player still tells the old time.
    @ObservationIgnored private var seeking: UUID?
    /// Since when it has been paused, while it is.
    @ObservationIgnored private var paused: Date?
    /// Paused by somebody here, not by iOS. And a call or an alarm has cut into what was playing.
    @ObservationIgnored private var held = false
    @ObservationIgnored private var cutOff = false
    /// When the place was last kept, and the last word to the NAS about it.
    @ObservationIgnored private var kept = Date.now
    @ObservationIgnored private var telling: Task<Void, Never>?

    /// Plays these from the one at `start`, or all of them mixed. An audiobook says so, and where in
    /// that part to begin: how far it gets is then kept on the NAS.
    func play(_ tracks: [Item], at start: Int, from client: NasbyClient, asBook: Bool = false, place: Double = 0, mixed: Bool = false) {
        guard tracks.indices.contains(start) else { return }
        setUp()
        keepPlace()
        self.client = client
        // The sleep timer's button is a book's, and so is the timer
        if !asBook { sleep(in: nil) }
        isBook = asBook
        player.defaultRate = Float(rate)
        tellSkips()
        inOrder = tracks
        isShuffled = mixed
        showsCover = false
        queue = mixed ? tracks.shuffled() : tracks
        load(mixed ? 0 : start, at: place)
    }

    func showCover() { showsCover = true }

    /// Mixes what comes after the song that's on, or puts the list back in its own order. The song
    /// itself goes on either way.
    func shuffle(_ on: Bool) {
        guard on != isShuffled, let current else { return }
        isShuffled = on
        if on {
            inOrder = queue
            queue = Listening.mixed(queue, from: index)
            index = 0
        } else {
            queue = inOrder
            index = inOrder.firstIndex { $0.id == current.id } ?? 0
        }
    }

    /// How fast it goes: a book's own speed, and music as it was made.
    private var rate: Double { isBook ? speed : 1 }

    func choose(speed: Double) {
        self.speed = speed
        UserDefaults.standard.set(speed, forKey: "book.speed")
        guard isBook else { return }
        player.defaultRate = Float(speed)
        if player.timeControlStatus != .paused { player.rate = Float(speed) }
        tellLockScreen()
    }

    /// Stops what's playing in so many minutes, or doesn't after all.
    func sleep(in minutes: Int?) {
        stopping?.cancel()
        let end = minutes.map { Date.now + Double($0) * 60 }
        stopsAt = end
        stopping = end.map { end in
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(end.timeIntervalSinceNow))
                guard !Task.isCancelled, let self, stopsAt == end else { return }
                stopsAt = nil
                pause()
            }
        }
    }

    /// The same NAS is at another address now: what's asked of it from here on goes there. The song
    /// that's on carries on with what it has.
    func use(_ client: NasbyClient) {
        if self.client != nil { self.client = client }
    }

    func toggle() {
        isPlaying ? pause() : resume()
    }

    func pause() {
        held = true
        player.pause()
        follow()
    }

    func resume() {
        guard current != nil else { return }
        // One sound: whatever starts the music ends the video in the bar
        Watching.Now.shared.close()
        (held, cutOff) = (false, false)
        // A song that failed never plays again as it is: it's asked for afresh, from where it had got to
        if problem != nil { return load(index, at: position) }
        catchUp()
        #if os(iOS)
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .default)
        try? AVAudioSession.sharedInstance().setActive(true)
        #endif
        player.play()
        follow()
    }

    /// Whether it's playing is the player's to say: iOS pauses it too, when the headphones come out,
    /// another app plays something or a call comes in. A song that's waiting for the NAS isn't paused.
    private func follow() {
        let playing = current != nil && player.timeControlStatus != .paused
        if playing != isPlaying {
            isPlaying = playing
            paused = playing ? nil : .now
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

    /// A book's own two buttons: a little back, a little on. Past a part's end while it plays, the next
    /// one begins.
    func skip(_ seconds: Double) {
        if let to = Listening.skip(seconds, from: position, of: duration) { return seek(to: to) }
        isPlaying ? ended() : seek(to: max(0, duration - 1))
    }

    func seek(to seconds: Double) {
        // Whoever moves it has chosen the place: the kept one isn't asked for any more, nor waited for
        hasAsked = true
        asking = nil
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
        sleep(in: nil)
        player.pause()
        player.replaceCurrentItem(with: nil)
        client = nil
        isBook = false
        isShuffled = false
        inOrder = []
        asking = nil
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
        if !isBook { showsCover = false }
        problem = nil
        kept = .now
        paused = nil
        asking = nil
        hasAsked = false
        // A song that's kept on this iPhone plays from here, whether or not the NAS is there
        let item = AVPlayerItem(asset: client.asset(Offline.shared.file(for: track) ?? client.fileURL(track.id), type: track.type))
        watching = item.observe(\.status) { [weak self] item, _ in
            guard item.status == .failed else { return }
            let words = Self.words(for: item.error)
            Task { @MainActor in self?.failed(item, words) }
        }
        player.replaceCurrentItem(with: item)
        if place > 0 { seek(to: place) } else { pickUp() }
        resume()
        // A book has a cover of its own, which may be a picture beside its parts
        let picture = isBook ? client.libraryCoverURL(track.id) : client.thumbURL(track.id, large: true)
        Task {
            let cover = await Pictures.shared.image(picture, from: client)
            guard player.currentItem === item else { return }
            artwork = cover
            tellLockScreen()
        }
    }

    /// A long recording that was left part-way goes on from there, as on the web. It starts meanwhile:
    /// a NAS that doesn't answer only means that it begins at the beginning.
    private func pickUp() {
        guard !isBook, picksUp, !hasAsked, let client, let track = current, Listening.isLong(track, duration) else { return }
        hasAsked = true
        let this = UUID()
        asking = this
        Task {
            let place = try? await Session.within(10) { try await client.listeningPlace(track.id) }
            guard asking == this else { return }
            asking = nil
            if let place, place > 5 { seek(to: place) }
        }
    }

    /// Paused for a while, and somebody may have listened on in a browser since. It goes on from there then:
    /// the older place here would soon be the one the NAS keeps. It starts meanwhile, as in `pickUp`.
    private func catchUp() {
        guard let since = paused, Date.now.timeIntervalSince(since) > 60, let client, let track = current,
              isBook || (picksUp && Listening.isLong(track, duration)) else { return }
        let this = UUID(), isBook = isBook
        asking = this
        Task {
            let there = try? await Session.within(10) { () -> (id: Int, at: Double)? in
                guard isBook else { return (track.id, try await client.listeningPlace(track.id)) }
                // It may have got to another of its parts
                let book = try await client.libraryOne("audiobooks", id: track.id)
                return book.files.first { $0.id == book.next }.map { ($0.id, $0.position) }
            }
            // Something else is on by now, or somebody has chosen a place
            guard asking == this else { return }
            asking = nil
            guard let there = there ?? nil, let part = queue.firstIndex(where: { $0.id == there.id }),
                  Listening.further((part, there.at), than: (index, position)) else { return }
            // Paused again already: it's asked again when it goes on
            guard isPlaying else { return paused = since }
            if part == index { seek(to: there.at) } else { load(part, at: there.at) }
        }
    }

    /// The song can't go on. The player itself would wait for it for ever, so it's paused.
    private func failed(_ item: AVPlayerItem, _ words: String) {
        guard player.currentItem === item else { return }
        problem = words
        AccessibilityNotification.Announcement(words).post()
        pause()
    }

    /// The song has played to its end: on to the next, or back to the start of the last, to wait there.
    private func ended() {
        if let part = current, isBook || Listening.isLong(part, duration) {
            let (book, length) = (isBook, duration)
            tell { if book { try await $0.markSeen([part.id], done: true) } else { try await $0.keepListening(part.id, at: length, of: length) } }
            position = 0            // it's finished: there's no place in it to keep
        }
        if hasNext {
            next()
        } else {
            pause()
            seek(to: 0)
        }
    }

    /// How far a book or a long recording has got, for the NAS to keep: it's picked up from there next
    /// time, here or in a browser, as a film is.
    private func keepPlace() {
        guard let part = current, position > 1, asking == nil, isBook || Listening.isLong(part, duration) else { return }
        kept = .now
        let (book, at, length) = (isBook, position, duration)
        tell { if book { try await $0.progress(part.id, position: at, duration: length) } else { try await $0.keepListening(part.id, at: at, of: length) } }
    }

    /// One thing at a time and in order, so what's said last is what the NAS keeps. Each is given ten
    /// seconds, so they don't pile up behind a NAS that has gone quiet.
    private func tell(_ what: @escaping @Sendable (NasbyClient) async throws -> Void) {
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
        #if os(iOS)
        // A call or an alarm stops the player, and nothing but this starts it again
        NotificationCenter.default.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let type = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
            let options = note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0
            MainActor.assumeIsolated { self?.interrupted(type, options) }
        }
        #endif
        let remote = MPRemoteCommandCenter.shared()
        remote.playCommand.addTarget { [weak self] _ in Self.answer(self) { $0.resume() } }
        remote.pauseCommand.addTarget { [weak self] _ in Self.answer(self) { $0.pause() } }
        remote.togglePlayPauseCommand.addTarget { [weak self] _ in Self.answer(self) { $0.toggle() } }
        remote.nextTrackCommand.addTarget { [weak self] _ in Self.answer(self) { $0.next() } }
        remote.previousTrackCommand.addTarget { [weak self] _ in Self.answer(self) { $0.previous() } }
        remote.skipForwardCommand.addTarget { [weak self] event in
            let by = (event as? MPSkipIntervalCommandEvent)?.interval ?? Listening.ahead
            return Self.answer(self) { $0.skip(by) }
        }
        remote.skipBackwardCommand.addTarget { [weak self] event in
            let by = (event as? MPSkipIntervalCommandEvent)?.interval ?? Listening.back
            return Self.answer(self) { $0.skip(-by) }
        }
        remote.changePlaybackPositionCommand.addTarget { [weak self] event in
            let to = (event as? MPChangePlaybackPositionCommandEvent)?.positionTime ?? 0
            return Self.answer(self) { $0.seek(to: to) }
        }
    }

#if os(iOS)
    /// iOS may have paused the player before it says why, so a pause of its own just now counts as playing.
    private func interrupted(_ type: UInt?, _ options: UInt) {
        switch type.flatMap(AVAudioSession.InterruptionType.init) {
        case .began:
            cutOff = !held && (isPlaying || paused.map { Date.now.timeIntervalSince($0) < 2 } == true)
        case .ended:
            if cutOff, !held, AVAudioSession.InterruptionOptions(rawValue: options).contains(.shouldResume) { resume() }
            cutOff = false
        default:
            break
        }
    }
#endif

    /// The lock screen has one button at each side of Play: a book's go a little back and a little on,
    /// music's to the song before and the next.
    private func tellSkips() {
        let remote = MPRemoteCommandCenter.shared()
        remote.skipBackwardCommand.preferredIntervals = [NSNumber(value: Listening.back)]
        remote.skipForwardCommand.preferredIntervals = [NSNumber(value: Listening.ahead)]
        for command in [remote.skipBackwardCommand, remote.skipForwardCommand] { command.isEnabled = isBook }
        for command in [remote.previousTrackCommand, remote.nextTrackCommand] { command.isEnabled = !isBook }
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
            pickUp()                // only now is it known to be a long one, if its tags don't say
        }
        if isPlaying, Date.now.timeIntervalSince(kept) > 15 { keepPlace() }
    }

    private func tellLockScreen() {
        guard let t = current, !isAside else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: t.displayName,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: position,
            MPNowPlayingInfoPropertyDefaultPlaybackRate: rate,
            MPNowPlayingInfoPropertyPlaybackRate: isPlaying ? rate : 0,
        ]
        if let a = t.trackArtist ?? t.artist { info[MPMediaItemPropertyArtist] = a }
        if let a = t.album { info[MPMediaItemPropertyAlbumTitle] = a }
        if duration > 0 { info[MPMediaItemPropertyPlaybackDuration] = duration }
        // It's shown to whoever picks the phone up: a marked cover isn't, unless this account shows those
        if let artwork, !sensitives.veils(t.sensitive) { info[MPMediaItemPropertyArtwork] = Self.cover(artwork) }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    /// Made outside the main actor: the system asks for the picture from a thread of its own.
    private nonisolated static func cover(_ image: UIImage) -> MPMediaItemArtwork {
        MPMediaItemArtwork(boundsSize: image.size) { _ in image }
    }

    /// Why a song isn't playing. A NAS that didn't answer is no fault of the file's, and Play may well
    /// work the next time it's pressed.
    nonisolated static func words(for error: Error?) -> String {
        guard let error else { return "This \(ThisDevice.name) can't play this file." }
        switch (error as? URLError)?.code {
        case .cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet, .timedOut, .cannotFindHost, .dnsLookupFailed:
            return "Your Nasby isn't answering."
        default:
            return "This \(ThisDevice.name) can't play this file. (\(error.localizedDescription))"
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
            HStack(spacing: 0) {
                Button { showing = true } label: {
                    HStack(spacing: 12) {
                        Cover(image: music.picture, size: 38, icon: music.isBook ? "headphones" : "music.note", veiled: music.veilsPicture)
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
                if music.isBook {
                    Button { music.skip(Listening.ahead) } label: {
                        Image(systemName: "goforward.30").font(.title3).frame(width: 44, height: 44)
                    }
                    .accessibilityLabel("Ahead 30 seconds")
                } else {
                    Button { music.next() } label: {
                        Image(systemName: "forward.fill").font(.body).frame(width: 44, height: 44)
                    }
                    .disabled(!music.hasNext)
                    .accessibilityLabel("Next song")
                }
            }
            .buttonStyle(GlyphButton())
            .foregroundStyle(Theme.ink)
            .padding(.leading, 6).padding(.trailing, 4)
            // No taller than a row at any text size: on its side an iPhone has little height to give
            .frame(height: 50)
            .dynamicTypeSize(...DynamicTypeSize.xxLarge)
            .footStrip()
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("miniplayer")
            .bareSheet(isPresented: $showing, onDismiss: closed) { NowPlaying(closes: $closes) }
            // Tapped to show in the full player, the cover is sharp in this strip too, on every page
            .coveredWhenPutAway(music.sensitives.unveils(track.sensitive, tapped: music.showsCover))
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
struct GlyphButton: ButtonStyle {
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
    var icon = "music.note"
    /// It's marked sensitive, and this account has those blurred.
    var veiled = false
    /// What a tap on a blurred one does. Nil where a tap is for something else.
    var reveal: (() -> Void)?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: min(16, (size ?? 360) * 0.2), style: .continuous)
        Theme.field
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if let image {
                    Image(uiImage: image).resizable().aspectRatio(contentMode: .fill)
                        .veiled(veiled, size: size)
                        // As large as in Photos, it takes as much to hide what's in it
                        .blur(radius: veiled && size == nil ? 34 : 0, opaque: veiled)
                } else {
                    Image(systemName: icon).resizable().scaledToFit().scaleEffect(0.3).foregroundStyle(Theme.muted)
                }
            }
            .overlay { if veiled { VeilMark(size: size ?? 160) } }
            .overlay(alignment: .bottom) {
                if veiled, reveal != nil {
                    // As Photos says it, white on a dark strip
                    Text("Sensitive · \(ThisDevice.tap) to show")
                        .font(.footnote).foregroundStyle(.white)
                        .padding(8)
                        .frame(maxWidth: .infinity)
                        .background(.black.opacity(0.45))
                        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                }
            }
            .frame(width: size, height: size)
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
            .contentShape(shape)
            .gesture(TapGesture().onEnded { reveal?() }, isEnabled: veiled && reveal != nil)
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
                .ownShape()
                .accessibilityLabel("More")
            }
            .padding(.horizontal, 10)
            .padding(.top, 6)
            GeometryReader { box in
                ScrollView {
                    NowPlayingLayout {
                        Cover(image: music.picture, icon: music.isBook ? "headphones" : "music.note", veiled: music.veilsPicture, reveal: music.showCover)
                        VStack(spacing: 18) {
                            words
                            Scrubber()
                            Transport()
                            if music.isBook { BookButtons() }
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
            .padding(.horizontal, 6)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .dynamicTypeSize(...DynamicTypeSize.accessibility1)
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
            .tint(Theme.shared.fill)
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

/// Back, play or pause, and on. Play is the one filled thing on the sheet. Music has the web's Shuffle
/// at the start of the row, and where the sound goes at its end; a book goes a little back or on beside
/// Play, and from part to part at the ends.
private struct Transport: View {
    var body: some View {
        let music = MusicPlayer.shared
        HStack(spacing: 0) {
            if music.isBook {
                step("backward.end.fill", size: 18, "Previous part") { music.previous() }
                Spacer(minLength: 0)
                step("gobackward.15", "Back 15 seconds") { music.skip(-Listening.back) }
            } else {
                Button { music.shuffle(!music.isShuffled) } label: {
                    Image(systemName: "shuffle")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(music.isShuffled ? Theme.shared.accent : Theme.muted)
                        .frame(width: 48, height: 48)
                        .background(music.isShuffled ? Theme.shared.soft : .clear, in: Circle())
                }
                .disabled(music.queue.count < 2)
                .accessibilityLabel("Shuffle")
                .accessibilityAddTraits(.isToggle)
                .accessibilityValue(music.isShuffled ? "On" : "Off")
                Spacer(minLength: 0)
                step("backward.fill", "Previous song") { music.previous() }
            }
            Spacer(minLength: 0)
            Button { music.toggle() } label: {
                Image(systemName: music.isPlaying ? "pause.fill" : "play.fill")
                    .font(.system(size: 26))
                    .foregroundStyle(Theme.shared.accentInk)
                    .frame(width: 64, height: 64)
                    .background(Theme.shared.fill, in: Circle())
            }
            .accessibilityLabel(music.isPlaying ? "Pause" : "Play")
            Spacer(minLength: 0)
            if music.isBook {
                step("goforward.30", "Ahead 30 seconds") { music.skip(Listening.ahead) }
                Spacer(minLength: 0)
                step("forward.end.fill", size: 18, "Next part") { music.next() }.disabled(!music.hasNext)
            } else {
                step("forward.fill", "Next song") { music.next() }.disabled(!music.hasNext)
                Spacer(minLength: 0)
                Watching.RoutePicker(video: false).frame(width: 48, height: 48).accessibilityLabel("Play on another speaker")
            }
        }
        .frame(maxWidth: 360)
        .buttonStyle(GlyphButton())
        .foregroundStyle(Theme.ink)
    }

    private func step(_ icon: String, size: CGFloat = 24, _ words: String, _ act: @escaping () -> Void) -> some View {
        Button(action: act) { Image(systemName: icon).font(.system(size: size)).frame(width: 52, height: 56) }
            .accessibilityLabel(words)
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
