import AVFoundation
import SwiftUI

// A Live Photo that moves where its picture is, as in the web's viewer and in iOS's own Photos: once and
// without its sound when it's come to, and with it when that's asked for or a finger is held on it.

/// Plays the short clip of the Live Photo that's on the screen. The viewer has one of these for all its
/// pictures: only one of them moves at a time.
@MainActor @Observable
final class LivePlayer {
    /// The picture that moves, by the name its page knows it by.
    private(set) var on: String?
    /// The clip is running, and stands in the picture's place.
    private(set) var isShowing = false
    /// It was asked for, and the NAS hasn't sent enough of it yet.
    private(set) var isWaiting = false
    /// The clips of pictures in the NAS's own folders, by the pictures: see `learn`.
    private(set) var found: [String: URL] = [:]
    /// The days pictures were taken that came with only the day their file has.
    private(set) var taken: [String: Date] = [:]
    /// Why one couldn't be played that somebody asked for.
    var problem: String?

    /// Made when there's something to play: SwiftUI makes a page's state over and over, and keeps the first.
    @ObservationIgnored private(set) lazy var player: AVPlayer = {
        let player = AVPlayer()
        // Only ever a part of the picture it's in: not for a TV, and not a reason to keep the screen on
        player.allowsExternalPlayback = false
        player.preventsDisplaySleepDuringVideoPlayback = false
        return player
    }()
    /// The pictures the NAS has been asked about.
    @ObservationIgnored private var asked: Set<String> = []
    @ObservationIgnored private var watching: [NSKeyValueObservation] = []
    /// A finger is held on a picture, and when one was last lifted off one.
    @ObservationIgnored private var isHeld = false
    @ObservationIgnored private var lifted = Date.distantPast

    /// Where a picture's clip is, if it's a Live Photo as far as is known. Immich says so with the picture,
    /// and so does a NAS that isn't an older one.
    func clip(of shot: Shot, on client: OneNASClient?) -> URL? {
        guard !shot.isVideo else { return nil }
        return shot.live.flatMap { client?.immichVideoURL($0) } ?? shot.liveFile.flatMap { client?.fileURL($0) } ?? found[shot.id]
    }

    /// Asks the NAS whether a picture in its own folders is a Live Photo: whether there's a short video of
    /// the same name beside it. And when it was taken, where that isn't known. Once for each, and only for
    /// those that leave something to ask.
    func learn(_ shot: Shot, from client: OneNASClient) async {
        let mayMove = !shot.isLive && Self.canMove(shot)
        guard case .nas(let id) = shot.home, mayMove || shot.hasFileDay, !asked.contains(shot.id), let facts = try? await client.photoFacts(id) else { return }
        asked.insert(shot.id)
        if mayMove { found[shot.id] = facts.liveId.map(client.fileURL) }
        if shot.hasFileDay { taken[shot.id] = facts.taken }
    }

    /// The kinds the NAS looks for a clip beside (`LIVE_STILL` in common.py): what a phone takes photos in.
    nonisolated static func canMove(_ shot: Shot) -> Bool {
        !shot.isVideo && ["heic", "heif", "jpg", "jpeg", "avif"].contains((shot.name as NSString).pathExtension.lowercased())
    }

    /// Where a video itself is, for a held tile to play. One in somebody else's album is had through that.
    nonisolated static func video(_ shot: Shot, on client: OneNASClient) -> URL {
        if let shared = shot.inAlbum { return client.albumFileURL(shared.album, item: shared.item.id) }
        return switch shot.home {
        case .immich(let id): client.immichVideoURL(id)
        case .nas(let id): client.fileURL(id)
        }
    }

    /// Runs a picture's clip once, from its beginning. `wanted` is for one that somebody asked for: it's
    /// then said that it's on its way, and why it didn't come.
    func play(_ clip: URL, in shot: Shot, aloud: Bool, wanted: Bool, from client: OneNASClient) {
        // One that has just run is still here
        if on == shot.id, let item = player.currentItem, item.status != .failed {
            player.seek(to: .zero, toleranceBefore: .zero, toleranceAfter: .zero)
        } else {
            let item = AVPlayerItem(asset: client.asset(clip))
            isShowing = false
            watching = [
                player.observe(\.timeControlStatus) { [weak self] _, _ in Task { @MainActor in self?.follow() } },
                item.observe(\.status) { [weak self] item, _ in Task { @MainActor in self?.failed(item) } },
            ]
            player.replaceCurrentItem(with: item)
            on = shot.id
        }
        isWaiting = wanted && player.timeControlStatus != .playing
        // Over another app's music, not in place of it, and silent when the iPhone is. The app's own song
        // needs the sound the way it has it while it plays, to go on when the iPhone is locked. One that's
        // paused takes it again when it goes on: another app's may be playing by now.
        if !MusicPlayer.shared.isPlaying { try? AVAudioSession.sharedInstance().setCategory(.ambient) }
        player.isMuted = !aloud
        player.play()
    }

    /// Back to the still picture. What has come of the clip is kept until another picture is come to.
    func rest() {
        guard on != nil else { return }
        player.pause()
        isWaiting = false
        isShowing = false
    }

    /// Another picture has been come to, or the viewer closes.
    func leave() {
        guard on != nil else { return }
        rest()
        watching = []
        player.replaceCurrentItem(with: nil)
        on = nil
    }

    /// A finger is held on a picture, or is lifted again.
    func finger(_ down: Bool) {
        isHeld = down
        if !down { lifted = .now }
    }

    /// Whether a tap was only the end of that: SwiftUI may count a finger that's lifted as one, before it's
    /// said here that it was lifted or just after.
    func isEndOfHold() -> Bool {
        defer { isHeld = false }
        return isHeld || Date.now.timeIntervalSince(lifted) < 0.35
    }

    /// The clip runs, or has come to its end: it stops by itself there, and the still picture is back.
    private func follow() {
        switch player.timeControlStatus {
        case .playing:
            isWaiting = false
            isShowing = true
        case .paused:
            isWaiting = false
            isShowing = false
        default: break          // the NAS is still sending
        }
    }

    private func failed(_ item: AVPlayerItem) {
        guard item.status == .failed, item === player.currentItem else { return }
        if isWaiting { problem = "This Live Photo couldn't be played." }
        rest()
    }
}

/// The clip, over the picture it belongs to and just as big. There's nothing to see of it until the first
/// of it is there.
struct LiveClip: UIViewRepresentable {
    var player: AVPlayer

    func makeUIView(context: Context) -> Watching.Surface {
        let view = Watching.Surface()
        view.playerLayer.player = player
        // A clip's shape is a little off its picture's: it's cut to that, not set in it
        view.playerLayer.videoGravity = .resizeAspectFill
        view.clipsToBounds = true
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: Watching.Surface, context: Context) {}

    static func dismantleUIView(_ view: Watching.Surface, coordinator: ()) { view.playerLayer.player = nil }
}

/// What a tile shows while it's held, over its menu: the whole picture, where the tile has only the middle
/// of it. A Live Photo moves there, with its sound, as on the web while a finger is on it. So does a video,
/// for an account that wants previews of those.
struct ShotPeek: View {
    var shot: Shot
    var veiled: Bool
    /// Handed over: what's drawn over the page doesn't have what the page's own views have.
    var session: Session
    @State private var live: LivePlayer?

    var body: some View {
        // Its shape is known from the tile's own picture, which is here by now
        let picture = Pictures.shared.cached(shot.thumb)?.size ?? CGSize(width: 1, height: 1)
        let fit = min(360 / max(1, picture.width), 420 / max(1, picture.height))
        Color.black
            .aspectRatio(picture, contentMode: .fit)
            .frame(idealWidth: picture.width * fit, idealHeight: picture.height * fit)
            .overlay {
                RemoteImage(url: shot.big) { RemoteImage(url: shot.thumb) { Color.clear } }
                    .blur(radius: veiled ? 40 : 0, opaque: veiled)
                    .saturation(veiled ? 0.6 : 1)
            }
            .overlay {
                if let live { LiveClip(player: live.player).opacity(live.isShowing ? 1 : 0).animation(.easeOut(duration: 0.18), value: live.isShowing) }
            }
            .clipped()
            .environment(session)
            .task { await move() }
            .onDisappear { live?.leave() }
    }

    private func move() async {
        guard !veiled, session.option(shot.isVideo ? "photos.autoplay" : "photos.live"), let client = session.client else { return }
        let live = LivePlayer()
        await live.learn(shot, from: client)
        guard !Task.isCancelled, let clip = shot.isVideo ? LivePlayer.video(shot, on: client) : live.clip(of: shot, on: client) else { return }
        self.live = live
        // A video goes on for as long as the menu is up: not over the app's own song
        live.play(clip, in: shot, aloud: !shot.isVideo || !MusicPlayer.shared.isPlaying, wanted: false, from: client)
    }
}

/// A finger held on a picture, and lifted again. iOS's own recognizer and not SwiftUI's, which keeps the
/// pages under it from being swiped, and doesn't say when the finger is lifted.
struct HoldGesture: UIGestureRecognizerRepresentable {
    var on: Bool
    /// True when it has been held long enough, and false when it's lifted.
    var held: (Bool) -> Void

    func makeUIGestureRecognizer(context: Context) -> UILongPressGestureRecognizer {
        let press = UILongPressGestureRecognizer()
        press.minimumPressDuration = 0.28           // the web's
        press.isEnabled = on
        return press
    }

    func updateUIGestureRecognizer(_ press: UILongPressGestureRecognizer, context: Context) {
        if press.isEnabled != on { press.isEnabled = on }
    }

    func handleUIGestureRecognizerAction(_ press: UILongPressGestureRecognizer, context: Context) {
        switch press.state {
        case .began: held(true)
        case .ended, .cancelled: held(false)
        default: break
        }
    }
}
