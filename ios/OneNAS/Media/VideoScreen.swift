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

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let player {
                PlayerView(player: player).ignoresSafeArea()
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
        .onDisappear {
            player?.pause()
            Task { await remember() }
            if let s = playing, let c = session.client {
                Task { try? await c.keepPlaying(s.session, stop: true) }
            }
        }
    }

    private func start() async {
        guard player == nil, let c = session.client else { return }
        MusicPlayer.shared.pause()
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
        let length = player?.currentItem?.duration.seconds
        try? await c.progress(item.id, position: position, duration: length.flatMap { $0.isFinite ? (playing?.at ?? 0) + $0 : nil })
    }

    private func rememberNowAndThen() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(15))
            if Task.isCancelled { return }
            await remember()
        }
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

    func makeUIViewController(context: Context) -> AVPlayerViewController {
        let c = AVPlayerViewController()
        c.player = player
        c.allowsPictureInPicturePlayback = true
        return c
    }

    func updateUIViewController(_ c: AVPlayerViewController, context: Context) {
        if c.player !== player { c.player = player }
    }
}
