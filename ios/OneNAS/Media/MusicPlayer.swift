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

    var current: Item? { queue.indices.contains(index) ? queue[index] : nil }
    var hasNext: Bool { index + 1 < queue.count }

    @ObservationIgnored private let player = AVPlayer()
    @ObservationIgnored private var client: OneNASClient?
    @ObservationIgnored private var ready = false
    @ObservationIgnored private var watching: NSKeyValueObservation?

    func play(_ tracks: [Item], at start: Int, from client: OneNASClient) {
        guard tracks.indices.contains(start) else { return }
        setUp()
        self.client = client
        queue = tracks
        load(start, andPlay: true)
    }

    func toggle() {
        isPlaying ? pause() : resume()
    }

    func pause() {
        player.pause()
        isPlaying = false
        tellLockScreen()
    }

    func resume() {
        guard current != nil else { return }
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .default)
        try? AVAudioSession.sharedInstance().setActive(true)
        player.play()
        isPlaying = true
        tellLockScreen()
    }

    func next() {
        if hasNext { load(index + 1, andPlay: true) }
    }

    /// Back to the start of this song, or to the one before when it has only just begun.
    func previous() {
        if position > 3 || index == 0 { seek(to: 0) } else { load(index - 1, andPlay: true) }
    }

    func seek(to seconds: Double) {
        position = seconds
        player.seek(to: CMTime(seconds: seconds, preferredTimescale: 600)) { [weak self] _ in
            Task { @MainActor in self?.tellLockScreen() }
        }
    }

    /// At sign-out.
    func stop() {
        player.pause()
        player.replaceCurrentItem(with: nil)
        queue = []
        index = 0
        isPlaying = false
        position = 0
        duration = 0
        artwork = nil
        problem = nil
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }

    private func load(_ i: Int, andPlay: Bool) {
        guard let client, queue.indices.contains(i) else { return }
        index = i
        position = 0
        duration = Self.seconds(queue[i].length) ?? 0
        artwork = nil
        problem = nil
        let item = AVPlayerItem(asset: client.asset(client.fileURL(queue[i].id), type: queue[i].type))
        watching = item.observe(\.status) { [weak self] item, _ in
            guard item.status == .failed else { return }
            let words = item.error?.localizedDescription
            Task { @MainActor in
                guard let self, self.player.currentItem === item else { return }
                self.isPlaying = false
                self.problem = "This iPhone can't play this file." + (words.map { " (\($0))" } ?? "")
            }
        }
        player.replaceCurrentItem(with: item)
        if andPlay { resume() }
        let track = queue[i]
        Task {
            let cover = await Pictures.shared.image(client.thumbURL(track.id, large: true), from: client)
            if current?.id == track.id {
                artwork = cover
                tellLockScreen()
            }
        }
    }

    private func setUp() {
        guard !ready else { return }
        ready = true
        player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.5, preferredTimescale: 600), queue: .main) { [weak self] time in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.position = time.seconds.isFinite ? time.seconds : 0
                if let d = self.player.currentItem?.duration.seconds, d.isFinite, d > 0 { self.duration = d }
            }
        }
        NotificationCenter.default.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] note in
            let ended = note.object as? AVPlayerItem
            MainActor.assumeIsolated {
                guard let self, ended === self.player.currentItem else { return }
                if self.hasNext { self.next() } else { self.pause(); self.seek(to: 0) }
            }
        }
        let remote = MPRemoteCommandCenter.shared()
        remote.playCommand.addTarget { [weak self] _ in Self.onMain { self?.resume() } }
        remote.pauseCommand.addTarget { [weak self] _ in Self.onMain { self?.pause() } }
        remote.togglePlayPauseCommand.addTarget { [weak self] _ in Self.onMain { self?.toggle() } }
        remote.nextTrackCommand.addTarget { [weak self] _ in Self.onMain { self?.next() } }
        remote.previousTrackCommand.addTarget { [weak self] _ in Self.onMain { self?.previous() } }
        remote.changePlaybackPositionCommand.addTarget { [weak self] event in
            let to = (event as? MPChangePlaybackPositionCommandEvent)?.positionTime ?? 0
            return Self.onMain { self?.seek(to: to) }
        }
    }

    private nonisolated static func onMain(_ work: @MainActor @Sendable @escaping () -> Void) -> MPRemoteCommandHandlerStatus {
        Task { @MainActor in work() }
        return .success
    }

    private func tellLockScreen() {
        guard let t = current else { return }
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

/// The strip above the tab bar while there's music loaded.
struct MiniPlayer: View {
    @State private var showing = false

    var body: some View {
        let music = MusicPlayer.shared
        if let track = music.current {
            HStack(spacing: 12) {
                Cover(image: music.artwork, size: 40)
                VStack(alignment: .leading, spacing: 1) {
                    Text(track.displayName).font(.subheadline.weight(.medium)).lineLimit(1)
                    if let p = music.problem {
                        Text(p).font(.caption).foregroundStyle(.red).lineLimit(1)
                    } else if let a = track.trackArtist ?? track.artist {
                        Text(a).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                }
                Spacer(minLength: 0)
                Button { music.toggle() } label: {
                    Image(systemName: music.isPlaying ? "pause.fill" : "play.fill").font(.title3).frame(width: 44, height: 44)
                }
                .accessibilityLabel(music.isPlaying ? "Pause" : "Play")
                Button { music.next() } label: {
                    Image(systemName: "forward.fill").font(.body).frame(width: 36, height: 44)
                }
                .disabled(!music.hasNext)
                .accessibilityLabel("Next song")
            }
            .padding(.leading, 10).padding(.trailing, 4).padding(.vertical, 6)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .padding(.horizontal, 12).padding(.bottom, 6)
            .contentShape(Rectangle())
            .onTapGesture { showing = true }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("miniplayer")
            .sheet(isPresented: $showing) { NowPlaying() }
        }
    }
}

struct Cover: View {
    var image: UIImage?
    var size: CGFloat

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image).resizable().aspectRatio(contentMode: .fill)
            } else {
                Color(.tertiarySystemFill)
                Image(systemName: "music.note").font(.system(size: size * 0.4)).foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.12, style: .continuous))
        .accessibilityHidden(true)
    }
}

/// The song that's playing, full height.
struct NowPlaying: View {
    @Environment(\.dismiss) private var dismiss
    @State private var dragging: Double?

    var body: some View {
        let music = MusicPlayer.shared
        VStack(spacing: 24) {
            Capsule().fill(.tertiary).frame(width: 40, height: 5).padding(.top, 10).accessibilityHidden(true)
            Spacer(minLength: 0)
            Cover(image: music.artwork, size: 280)
                .shadow(radius: 12, y: 6)
            VStack(spacing: 4) {
                Text(music.current?.displayName ?? "").font(.title3.weight(.semibold)).multilineTextAlignment(.center)
                Text([music.current?.trackArtist ?? music.current?.artist, music.current?.album].compactMap { $0 }.joined(separator: " · "))
                    .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
            }
            if let p = music.problem {
                Text(p).font(.footnote).foregroundStyle(.red).multilineTextAlignment(.center)
            }
            VStack(spacing: 2) {
                Slider(value: Binding(get: { dragging ?? music.position }, set: { dragging = $0 }), in: 0...max(music.duration, 1)) { editing in
                    if !editing, let to = dragging {
                        music.seek(to: to)
                        dragging = nil
                    }
                }
                .accessibilityLabel("Position")
                .accessibilityValue(MusicPlayer.clock(dragging ?? music.position))
                HStack {
                    Text(MusicPlayer.clock(dragging ?? music.position))
                    Spacer()
                    Text(MusicPlayer.clock(music.duration))
                }
                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            HStack(spacing: 44) {
                Button { music.previous() } label: { Image(systemName: "backward.fill").font(.title) }
                    .accessibilityLabel("Previous song")
                Button { music.toggle() } label: { Image(systemName: music.isPlaying ? "pause.fill" : "play.fill").font(.system(size: 46)).frame(width: 60, height: 60) }
                    .accessibilityLabel(music.isPlaying ? "Pause" : "Play")
                Button { music.next() } label: { Image(systemName: "forward.fill").font(.title) }
                    .disabled(!music.hasNext)
                    .accessibilityLabel("Next song")
            }
            .foregroundStyle(.primary)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 28)
        .presentationDragIndicator(.hidden)
    }
}
