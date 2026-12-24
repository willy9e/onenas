import AVFoundation
import SwiftUI

/// A Live Photo on its file's page, as the web shows one: the still, which moves with its sound for as long as
/// a finger is held on it. A tap does what one on any other picture does.
struct LivePicture<Still: View>: View {
    /// The few seconds of film that were taken with the photo: a file of its own on the NAS.
    var clip: Int
    var tap: () -> Void
    @ViewBuilder var still: Still
    @Environment(Session.self) private var session
    @State private var motion = LiveMotion()

    var body: some View {
        VStack(spacing: 0) {
            still
                .overlay {
                    LiveSurface(player: motion.player, isMoving: motion.state == .moving, tap: tap) { isHeld in
                        if isHeld { play() } else { motion.stop() }
                    }
                }
                .overlay(alignment: .topLeading) {
                    HStack(spacing: 0) {
                        LiveMark()
                        if motion.state == .coming { ProgressView().controlSize(.small).tint(.white).shadow(radius: 2) }
                    }
                    .opacity(motion.state == .moving ? 0 : 1)
                    .animation(.easeOut(duration: 0.2), value: motion.state)
                    .padding(4)
                }
                .sensoryFeedback(.impact(weight: .light), trigger: motion.state) { $1 == .moving }
                .accessibilityHidden(true)
            hint
        }
        .onDisappear(perform: motion.stop)
    }

    /// How it's played. A tap here plays it once through, for whoever can't hold the picture or doesn't see it.
    private var hint: some View {
        let isMissed = motion.state == .missed
        return Button(action: play) {
            Label(isMissed ? "The Live Photo couldn't be played." : "Live Photo: press and hold to play.", systemImage: "livephoto")
                .font(.footnote)
                .foregroundStyle(isMissed ? Theme.warn : Theme.muted)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .padding(.horizontal, 16)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Play the Live Photo")
        .accessibilityIdentifier("livePlay")
        .aloud(isMissed ? "The Live Photo couldn't be played." : "")
    }

    private func play() {
        guard let client = session.client else { return }
        motion.play(clip, from: client)
    }
}

/// On a picture that moves: the web's badge.
struct LiveMark: View {
    var body: some View {
        Text("LIVE")
            .font(.caption2.weight(.bold))
            .tracking(0.6)
            .foregroundStyle(.white)
            .padding(.horizontal, 6)
            .padding(.vertical, 1)
            .background(.black.opacity(0.5), in: Capsule())
            .padding(6)
            .accessibilityLabel("Live Photo")
    }
}

/// Plays a Live Photo's film. It's fetched the first time it's played, and not before.
@MainActor @Observable
final class LiveMotion {
    enum State { case still, coming, moving, missed }

    private(set) var state = State.still
    @ObservationIgnored private(set) lazy var player = AVPlayer()
    @ObservationIgnored private var clip: Int?
    @ObservationIgnored private var going: Task<Void, Never>?

    /// Plays it from its start.
    func play(_ clip: Int, from client: OneNASClient) {
        stop()
        if self.clip != clip {
            player.replaceCurrentItem(with: AVPlayerItem(asset: client.asset(client.fileURL(clip))))
            self.clip = clip
        }
        // Another app's music plays on, and an iPhone that's set to silent stays silent. The app's own
        // music, when it's on, has said for itself how the two go together
        if !MusicPlayer.shared.isPlaying { try? AVAudioSession.sharedInstance().setCategory(.ambient) }
        state = .coming
        going = Task {
            if player.currentTime() > .zero { await player.seek(to: .zero) }
            guard !Task.isCancelled else { return }
            player.play()
            await follow()
        }
    }

    func stop() {
        going?.cancel()
        going = nil
        player.pause()
        state = .still
    }

    /// It's over in a few seconds, so for as long how it's getting on is simply looked at.
    private func follow() async {
        let start = ContinuousClock.now
        while !Task.isCancelled {
            guard let film = player.currentItem, film.status != .failed, state == .moving || start.duration(to: .now) < .seconds(12) else { return miss() }
            if film.duration.isNumeric, film.duration > .zero, film.currentTime().seconds > film.duration.seconds - 0.05 { return stop() }
            if state != .moving, film.status == .readyToPlay, player.timeControlStatus == .playing { state = .moving }
            guard (try? await Task.sleep(for: .milliseconds(60))) != nil else { return }
        }
    }

    /// The next time it's asked for anew.
    private func miss() {
        stop()
        player.replaceCurrentItem(with: nil)
        clip = nil
        state = .missed
    }
}

/// What the film is drawn on, over the still, and what a finger on that means.
private struct LiveSurface: UIViewRepresentable {
    let player: AVPlayer
    var isMoving: Bool
    var tap: () -> Void
    var hold: (Bool) -> Void

    final class Face: UIView {
        let film = AVPlayerLayer()

        override func layoutSubviews() {
            super.layoutSubviews()
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            film.frame = bounds
            CATransaction.commit()
        }
    }

    /// UIKit's own two gestures: they know of each other, and of the page's scrolling.
    @MainActor final class Finger: NSObject {
        var tap: () -> Void = {}
        var hold: (Bool) -> Void = { _ in }

        @objc func tapped() { tap() }

        @objc func held(_ press: UILongPressGestureRecognizer) {
            switch press.state {
            case .began: hold(true)
            case .ended, .cancelled, .failed: hold(false)
            default: break
            }
        }
    }

    func makeCoordinator() -> Finger { Finger() }

    func makeUIView(context: Context) -> Face {
        let face = Face()
        face.film.player = player
        face.film.videoGravity = .resizeAspect
        face.film.opacity = 0
        face.layer.addSublayer(face.film)
        let press = UILongPressGestureRecognizer(target: context.coordinator, action: #selector(Finger.held))
        press.minimumPressDuration = 0.28           // the web's
        face.addGestureRecognizer(press)
        face.addGestureRecognizer(UITapGestureRecognizer(target: context.coordinator, action: #selector(Finger.tapped)))
        return face
    }

    func updateUIView(_ face: Face, context: Context) {
        (context.coordinator.tap, context.coordinator.hold) = (tap, hold)
        // It fades in and out by itself
        face.film.opacity = isMoving ? 1 : 0
    }
}
