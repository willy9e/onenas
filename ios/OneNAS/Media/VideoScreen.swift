import AVKit
import SwiftUI

/// Something to play full screen.
enum Playable: Identifiable, Hashable {
    /// A video file on the NAS.
    case file(Item)
    /// A video in Immich.
    case immich(id: String, name: String)

    var id: String {
        switch self {
        case .file(let item): "f\(item.id)"
        case .immich(let id, _): "i\(id)"
        }
    }
}

/// Plays a video. What iOS can play as it is comes straight from the file; anything else the NAS
/// repackages or converts and sends as HLS, for as long as this screen says it's still watching.
struct VideoScreen: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var what: Playable
    /// Where to pick up, in seconds. Given by the Library, which also hears how far this got.
    var startAt: Double = 0
    var remembers = false
    @State private var player: AVPlayer?
    @State private var playing: PlaySession?
    @State private var problem: String?
    // A converted film arrives as a stream that's still being made, which Apple's own controls label
    // LIVE and won't let you move around in. So it gets controls of its own, on the film's real length.
    @State private var length: Double?
    @State private var now = 0.0
    @State private var scrub: Double?
    @State private var shown = true
    @State private var going = true
    @State private var jumping = false
    @State private var touched = Date()

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let player {
                PlayerView(player: player, controls: playing == nil).ignoresSafeArea()
                if playing != nil { controls(player) }
            } else if let problem {
                ContentUnavailableView {
                    Label("Couldn't play this", systemImage: "play.slash")
                } description: {
                    Text(problem)
                } actions: {
                    Button("Close") { dismiss() }
                }
                .foregroundStyle(.white)
            } else {
                ProgressView().tint(.white)
            }
        }
        .overlay(alignment: .topLeading) {
            if player == nil {
                Button { dismiss() } label: {
                    Image(systemName: "xmark").font(.headline).padding(12).background(.ultraThinMaterial, in: Circle())
                }
                .padding()
                .accessibilityLabel("Close")
            }
        }
        .task { await start() }
        .task(id: playing?.session) { await keepAlive() }
        .task { await rememberNowAndThen() }
        .task { await watchTheClock() }
        .onDisappear {
            player?.pause()
            MusicPlayer.shared.standAside(false)
            Task { await remember() }
            if let s = playing, let c = session.client {
                Task { try? await c.keepPlaying(s.session, stop: true) }
            }
        }
    }

    private func start() async {
        guard player == nil, let c = session.client else { return }
        MusicPlayer.shared.standAside(true)
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        do {
            let url: URL
            var type: String?
            switch what {
            case .immich(let id, _):
                url = c.immichVideoURL(id)
            case .file(let item):
                let info = try await c.playInfo(item.id)
                if Self.playsAsItIs(info) {
                    url = c.fileURL(item.id)
                    type = item.type.isEmpty ? (info.ext ?? "").replacingOccurrences(of: ".", with: "") : item.type
                } else {
                    let s = try await c.startPlay(item.id, at: startAt)
                    length = info.duration
                    now = s.at
                    playing = s
                    url = c.playlistURL(s)
                }
            }
            let p = AVPlayer(playerItem: AVPlayerItem(asset: c.asset(url, type: type)))
            player = p
            if startAt > 0, playing == nil { await p.seek(to: CMTime(seconds: startAt, preferredTimescale: 600)) }
            p.play()
        } catch APIError.notSignedIn {
            session.ended()
        } catch is CancellationError {
        } catch {
            problem = error.localizedDescription
        }
    }

    /// Where the film is, in its own seconds: a converted stream starts counting where it was asked to start.
    private var position: Double? {
        guard let t = player?.currentTime().seconds, t.isFinite else { return nil }
        return (playing?.at ?? 0) + t
    }

    /// Tells the Library how far this got, so it can be picked up later, here or in a browser.
    private func remember() async {
        guard remembers, case .file(let item) = what, let c = session.client, let position, position > 1 else { return }
        let played = player?.currentItem?.duration.seconds
        try? await c.progress(item.id, position: position, duration: length ?? played.flatMap { $0.isFinite ? $0 : nil })
    }

    private func rememberNowAndThen() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(15))
            if Task.isCancelled { return }
            await remember()
        }
    }

    // ---------------------------------------------------------------- controls for a converted film

    private func controls(_ p: AVPlayer) -> some View {
        ZStack {
            Color.black.opacity(shown ? 0.35 : 0.001)
                .ignoresSafeArea()
                .onTapGesture { withAnimation { shown.toggle() }; touched = .now }
            if jumping { ProgressView().tint(.white).controlSize(.large) }
            if shown {
                VStack {
                    HStack {
                        Button { dismiss() } label: {
                            Image(systemName: "xmark").font(.headline).padding(12).background(.ultraThinMaterial, in: Circle())
                        }
                        .accessibilityLabel("Close")
                        Spacer()
                    }
                    Spacer()
                    HStack(spacing: 44) {
                        Button { skip(-10) } label: { Image(systemName: "gobackward.10").font(.title) }
                            .accessibilityLabel("Back 10 seconds")
                        Button {
                            if going { p.pause() } else { p.play() }
                            going.toggle()
                            // Play at the very end starts the film over.
                            if going, let length, now >= length - 1 { Task { await jump(to: 0) } }
                            touched = .now
                        } label: {
                            Image(systemName: going ? "pause.fill" : "play.fill").font(.system(size: 44)).frame(width: 60, height: 60)
                        }
                        .accessibilityLabel(going ? "Pause" : "Play")
                        .accessibilityIdentifier("playPause")
                        Button { skip(30) } label: { Image(systemName: "goforward.30").font(.title) }
                            .accessibilityLabel("Forward 30 seconds")
                    }
                    .opacity(jumping ? 0 : 1)
                    Spacer()
                    if let length, length > 0 {
                        VStack(spacing: 2) {
                            Slider(value: Binding(get: { scrub ?? min(now, length) }, set: { scrub = $0; touched = .now }), in: 0...length) { moving in
                                if !moving, let to = scrub { Task { await jump(to: to); scrub = nil } }
                            }
                            .accessibilityLabel("Position")
                            .accessibilityValue(Self.clock(scrub ?? now))
                            .accessibilityIdentifier("position")
                            HStack {
                                Text(Self.clock(scrub ?? now))
                                Spacer()
                                Text(Self.clock(length))
                            }
                            .font(.caption.monospacedDigit())
                        }
                    }
                }
                .padding()
                .foregroundStyle(.white)
                .tint(.white)
                .transition(.opacity)
            }
        }
    }

    private func skip(_ by: Double) {
        touched = .now
        Task { await jump(to: now + by) }
    }

    /// Moves to a place in the film. Inside what the NAS has converted so far it's an ordinary seek;
    /// anywhere else the NAS starts converting again from there.
    private func jump(to wanted: Double) async {
        guard !jumping, let p = player, let s = playing, let c = session.client, case .file(let item) = what else { return }
        let to = max(0, min(wanted, (length ?? wanted) - 2))
        let ready = p.currentItem?.seekableTimeRanges.last?.timeRangeValue.end.seconds ?? 0
        now = to
        if to >= s.at, ready.isFinite, to - s.at <= ready {
            await p.seek(to: CMTime(seconds: to - s.at, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
            return
        }
        jumping = true
        defer { jumping = false }
        p.pause()
        do {
            let next = try await c.startPlay(item.id, at: to)
            try? await c.keepPlaying(s.session, stop: true)
            playing = next
            now = next.at
            p.replaceCurrentItem(with: AVPlayerItem(asset: c.asset(c.playlistURL(next))))
        } catch APIError.notSignedIn {
            session.ended()
        } catch {
            // Couldn't move: carry on from where it was.
            now = position ?? now
        }
        if going { p.play() }
    }

    /// Keeps the clock on the controls right, and puts the controls away after a few quiet seconds.
    private func watchTheClock() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .milliseconds(500))
            guard playing != nil, let p = player else { continue }
            if !jumping, scrub == nil, let position { now = position }
            if !jumping { going = p.timeControlStatus != .paused }
            if shown, going, scrub == nil, Date().timeIntervalSince(touched) > 4 { withAnimation { shown = false } }
        }
    }

    static func clock(_ seconds: Double) -> String {
        let s = Int(max(0, seconds))
        return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, s % 3600 / 60, s % 60) : String(format: "%d:%02d", s / 60, s % 60)
    }

    /// Every 30 seconds the NAS hears that this is still being watched; without that it stops converting.
    private func keepAlive() async {
        guard let s = playing, let c = session.client else { return }
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(30))
            if Task.isCancelled { return }
            try? await c.keepPlaying(s.session, paused: player?.rate == 0)
        }
    }

    /// What an iPhone plays without help: MP4 or QuickTime holding H.264 or HEVC with common sound.
    static func playsAsItIs(_ info: PlayInfo) -> Bool {
        guard [".mp4", ".m4v", ".mov"].contains((info.ext ?? "").lowercased()) else { return false }
        if let v = info.video?.codec?.lowercased(), !["h264", "hevc", "h265"].contains(v) { return false }
        return info.audio.prefix(1).allSatisfy { ["aac", "mp3", "ac3", "eac3", "alac"].contains(($0.codec ?? "").lowercased()) }
    }
}

extension OneNASClient {
    /// Something for AVPlayer to play from this NAS, carrying the session.
    ///
    /// `type` is the file's ending ("m4a"). The player goes by the type the NAS names, the address
    /// having no ending, and OneNAS names some that iOS doesn't know (audio/mp4a-latm for .m4a).
    func asset(_ url: URL, type: String? = nil) -> AVURLAsset {
        var options: [String: Any] = [:]
        if let c = sessionCookie { options[AVURLAssetHTTPCookiesKey] = [c] }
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

/// Apple's player, with its own controls, AirPlay and picture in picture.
struct PlayerView: UIViewControllerRepresentable {
    var player: AVPlayer
    var controls = true

    func makeUIViewController(context: Context) -> AVPlayerViewController {
        let c = AVPlayerViewController()
        c.player = player
        c.allowsPictureInPicturePlayback = true
        c.showsPlaybackControls = controls
        return c
    }

    func updateUIViewController(_ c: AVPlayerViewController, context: Context) {
        if c.player !== player { c.player = player }
        if c.showsPlaybackControls != controls { c.showsPlaybackControls = controls }
    }
}
