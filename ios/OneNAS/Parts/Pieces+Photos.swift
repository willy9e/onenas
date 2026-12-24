import SwiftUI

// What Photos and Albums build their grids from, drawn the way the web app draws its own.

/// A photo, a video or an album's cover as a square in a grid: the web's tile. The picture fills
/// it; a video carries its length and a Live Photo says it is one. With no picture to show (Immich
/// hasn't made one yet, or the file has none) it shows a quiet mark of what it is, and while the
/// picture is still on its way just the bare tile.
///
/// A picture the NAS marked sensitive is drawn blurred, and says so, for as long as `veiled` is
/// true. The tile takes no taps itself: whoever holds it decides what a tap does.
struct PhotoTile: View {
    @Environment(Session.self) private var session
    var url: URL?
    var video = false
    /// "0:40", when the NAS says how long a video is.
    var length: String?
    var live = false
    var veiled = false
    /// A tap shows a blurred picture, and the tile says so. Off where a tap does something else.
    var tapShows = true
    /// Whether it may be shown isn't known yet: the picture is fetched, and nothing is drawn.
    var held = false
    /// The mark for a tile with no picture. Nil is a photo, or a play mark for a video.
    var icon: String?
    /// The web's 6 for a photo. An album's cover is rounder.
    var corner: CGFloat = 6
    /// For a drawing the NAS makes of a document's first page: see `Pictures.image`.
    var oneAtATime = false
    @State private var fetched: Fetched?
    @State private var missing = false

    /// A picture, and the address it came from.
    private struct Fetched {
        var url: URL
        var image: UIImage
    }

    /// A picture that didn't come is asked for again once the NAS is back.
    private struct Asking: Equatable {
        var url: URL?
        var round: Int
    }

    var body: some View {
        // Only ever the picture of the address the tile has now. One whose address was taken away, or
        // is another by now, goes at once, and not when the next has come: it may be one that isn't to
        // be seen. A tile scrolled back into view has its picture at once, not a frame later.
        let picture = held ? nil : url.flatMap { fetched?.url == $0 ? fetched?.image : Pictures.shared.cached($0) }
        Theme.shared.chip
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if let picture {
                    Image(uiImage: picture).resizable().aspectRatio(contentMode: .fill)
                        // The web's blur(22px) saturate(.6). Opaque, so the edges don't fade to the tile behind.
                        .blur(radius: veiled ? 22 : 0, opaque: veiled)
                        .saturation(veiled ? 0.6 : 1)
                } else if missing, !held {
                    Image(systemName: icon ?? (video ? "play.fill" : "photo"))
                        .font(.title2)
                        .foregroundStyle(Theme.muted.opacity(0.45))
                }
            }
            .overlay {
                // The tile doesn't grow with the type: past a point these words would only be cut off
                Color.clear
                    .overlay { if veiled, picture != nil { veil } }
                    .overlay(alignment: .topLeading) { if live, !veiled, !held { liveMark } }
                    .overlay(alignment: .bottomTrailing) { if video, !held { videoMark } }
                    .dynamicTypeSize(...DynamicTypeSize.accessibility1)
            }
            .clipShape(RoundedRectangle(cornerRadius: corner, style: .continuous))
            .contentShape(Rectangle())          // a filled picture is wider than its tile; a tap outside isn't this tile's
            .task(id: Asking(url: url, round: session.returns)) { await fetch() }
    }

    // What's written over a picture is white on a dark patch, as on the web: over a photo, no color
    // of the app's own can be counted on to read, in dark or in light.

    /// What the web writes across a blurred tile. A narrow tile gets the short of it.
    private var veil: some View {
        ZStack(alignment: .bottom) {
            Image(systemName: "eye.slash.fill").font(.title3).foregroundStyle(.white.opacity(0.9))
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            if tapShows {
                ViewThatFits(in: .horizontal) {
                    Text("Sensitive · tap to show")
                    Text("Tap to show")
                    Text("Show")
                }
                .font(.caption2)
                .lineLimit(1)
                .foregroundStyle(.white)
                .padding(.horizontal, 6)
                .padding(.vertical, 4)
                .frame(maxWidth: .infinity)
                .background(.black.opacity(0.45))
            }
        }
    }

    private var liveMark: some View {
        Text("LIVE")
            .font(.caption2.weight(.bold))
            .tracking(0.6)
            .foregroundStyle(.white)
            .padding(.horizontal, 6)
            .padding(.vertical, 1)
            .background(.black.opacity(0.5), in: Capsule())
            .padding(6)
    }

    private var videoMark: some View {
        HStack(spacing: 3) {
            Image(systemName: "play.fill").font(.system(size: 8, weight: .bold))
            if let length, !length.isEmpty { Text(length) }
        }
        .font(.caption2.weight(.semibold))
        .monospacedDigit()
        .foregroundStyle(.white)
        .padding(.leading, 6)
        .padding(.trailing, length?.isEmpty == false ? 8 : 6)
        .padding(.vertical, 2)
        .background(.black.opacity(0.6), in: Capsule())
        .padding(6)
    }

    /// Fetches the picture, and notes when there isn't one. Scrolled away before it arrived, the
    /// tile hasn't learned anything.
    private func fetch() async {
        // The NAS is back, and this one wasn't missing
        if let url, fetched?.url == url { return }
        missing = false
        guard let url, let client = session.client else {
            fetched = nil
            missing = true
            return
        }
        Pictures.shared.follow(hiding: session.config?.sensitiveMode == .hide)
        let got = await Pictures.shared.image(url, from: client, oneAtATime: oneAtATime)
        if Task.isCancelled { return }
        fetched = got.map { Fetched(url: url, image: $0) }
        missing = got == nil
    }
}

extension PhotoTile {
    /// What's drawn on a tile, for VoiceOver to say: that it's blurred, what it is and how long a
    /// video runs. `rest` is what else there is to tell it by: when it was taken, or its name.
    nonisolated static func spoken(video: Bool, length: String? = nil, live: Bool = false, veiled: Bool, _ rest: String?) -> String {
        [veiled ? "Sensitive, blurred" : nil, video ? "Video" : live && !veiled ? "Live Photo" : "Photo",
         video ? inWords(length) : nil, rest].compactMap { $0 }.joined(separator: ", ")
    }

    /// A video's length as it's said and not as it's written: "1 minute, 5 seconds" for "1:05".
    nonisolated static func inWords(_ length: String?) -> String? {
        let parts = (length ?? "").split(separator: ":", omittingEmptySubsequences: false).map { Int($0) }
        guard parts.count == 2 || parts.count == 3, !parts.contains(nil) else { return nil }
        let seconds = parts.reduce(0) { $0 * 60 + ($1 ?? 0) }
        return seconds > 0 ? Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .wide)) : nil
    }
}

extension PhotoTile {
    /// How big the tiles are: the web's slider, as three stops. The number kept is roughly the
    /// tile's width on an iPhone held upright, in the web's own range for it.
    enum Size: Int, CaseIterable, Identifiable, Sendable {
        case small = 70, medium = 90, large = 120

        /// The web's name for where this is kept.
        static let key = "photos.tile"

        var id: Int { rawValue }

        var title: String {
            switch self {
            case .small: "Small"
            case .medium: "Medium"
            case .large: "Large"
            }
        }

        /// What the grid is asked for: just under the tile's width, so five, four or three fit
        /// across every iPhone held upright, from the narrowest to the widest.
        var least: CGFloat {
            switch self {
            case .small: 66
            case .medium: 82
            case .large: 106
            }
        }

        /// The stop nearest a number kept before, or the web's own look on a phone: four across.
        static func nearest(_ kept: Int) -> Size {
            kept == 0 ? .medium : allCases.min { abs($0.rawValue - kept) < abs($1.rawValue - kept) } ?? .medium
        }
    }

    /// The web's gap between tiles on a phone.
    nonisolated static let gap: CGFloat = 3

    /// The narrowest a tile may be, for a grid that fits as many as it can. On an iPhone held
    /// upright that's the size chosen. With more room (on its side, a folding iPhone opened) tiles
    /// grow as well as multiply, as the web's do between its phone page and its desktop one.
    nonisolated static func least(_ size: Size, in width: CGFloat) -> CGFloat {
        (size.least * (1 + max(0, width - 410) / 1000)).rounded()
    }

    /// The columns for a grid of tiles in a space `width` wide: one adaptive grid at every width,
    /// so turning or unfolding the iPhone moves the tiles and reloads nothing.
    nonisolated static func columns(_ size: Size, in width: CGFloat) -> [GridItem] {
        [GridItem(.adaptive(minimum: least(size, in: width)), spacing: gap)]
    }
}

/// An album's cover, wherever albums are listed. The list names a picture for each and doesn't say
/// whether that's one the NAS marked sensitive, and with "hide" it names one that's hidden all the
/// same. So unless this account shows them, nothing is drawn until the NAS has been asked about the
/// picture. A sensitive one is then blurred, and stays so (the album still opens, and in it the picture
/// can be tapped to show), or isn't there at all, as this account chose.
struct AlbumCover: View {
    @Environment(Session.self) private var session
    var album: FileAlbum
    /// Goes up each time the list is read again: time to ask again, a picture may have been marked since.
    var round = 0
    var corner: CGFloat = 12
    @State private var answer: Answer?

    /// What the NAS said about a cover. Nil when it wouldn't say.
    private struct Answer {
        var cover: Int
        var sensitive: Bool?
    }

    /// When there's something to ask: about another picture, with a list that was read again, and
    /// once the NAS is back.
    private struct Asking: Equatable {
        var cover: Int?
        var round: Int
        var returns: Int
    }

    /// What stands where the picture would.
    enum Look: Equatable {
        case picture, blurred
        /// A bare tile, until the NAS has said what the picture is.
        case waiting
        /// The mark albums have without a picture.
        case mark
    }

    /// `asked` is that the NAS has answered for this very picture, and `sensitive` what it said, nil
    /// when it wouldn't say. That isn't a picture to show either.
    nonisolated static func look(_ mode: SensitiveMode, asked: Bool, sensitive: Bool?) -> Look {
        if mode == .show { return .picture }
        guard asked else { return .waiting }
        guard sensitive != nil, !mode.leavesOut(sensitive) else { return .mark }
        return mode.veils(sensitive) ? .blurred : .picture
    }

    var body: some View {
        let mode = session.config?.sensitiveMode ?? .blur
        let asks = album.cover != nil && mode != .show
        let look = Self.look(mode, asked: !asks || answer?.cover == album.cover, sensitive: answer?.sensitive)
        PhotoTile(url: look == .mark ? nil : url, veiled: look == .blurred, tapShows: false, held: look == .waiting,
                  icon: album.smart ? "magnifyingglass" : "rectangle.stack", corner: corner)
            .task(id: Asking(cover: asks ? album.cover : nil, round: round, returns: session.returns)) {
                guard asks, let cover = album.cover, let client = session.client else { return }
                let sensitive = await client.isSensitive(item: cover, in: album.id, mine: album.mine)
                if !Task.isCancelled { answer = Answer(cover: cover, sensitive: sensitive) }
            }
    }

    /// An album's own is this account's file. One that was shared is asked for through the album,
    /// which is the permission: the file may be in a folder this account can't open.
    private var url: URL? {
        guard let client = session.client, let cover = album.cover else { return nil }
        return album.mine ? client.thumbURL(cover) : client.albumThumbURL(album.id, item: cover)
    }
}
