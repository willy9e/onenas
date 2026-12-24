import SwiftUI

/// How audiobooks, podcasts and other long recordings are listened to: the web app's rules
/// (app/web/src/music.ts).
enum Listening {
    /// A book's own two buttons: a little back, a little on. In seconds.
    static let back = 15.0
    static let ahead = 30.0
    /// How fast a book can be read.
    static let speeds = [0.8, 1, 1.2, 1.5, 1.75, 2]
    /// After how many minutes it can stop by itself.
    static let timers = [10, 20, 30, 45, 60]

    /// A speed as it was kept: one that can be chosen, or the usual one.
    static func speed(_ kept: Double) -> Double { speeds.contains(kept) ? kept : 1 }

    /// Whether the NAS keeps the place in it: audiobooks and spoken words by their name or their genre,
    /// and anything of twenty minutes or more.
    static func isLong(_ track: Item, _ seconds: Double) -> Bool {
        if seconds >= 20 * 60 || track.name.lowercased().hasSuffix(".m4b") { return true }
        let genre = track.genre?.lowercased() ?? ""
        return ["audiobook", "podcast", "spoken", "lecture", "speech"].contains { genre.contains($0) }
    }

    /// Where a step of so many seconds lands: never before the beginning, and nil when it's past the end.
    static func skip(_ seconds: Double, from position: Double, of duration: Double) -> Double? {
        let to = max(0, position + seconds)
        return duration > 0 && to >= duration ? nil : to
    }

    /// Where to go on with something that was paused here, when the NAS knows of a place further on in it:
    /// somebody has listened to it in a browser since. A few seconds more are none.
    static func further(_ there: (part: Int, at: Double), than here: (part: Int, at: Double)) -> Bool {
        there.part > here.part || (there.part == here.part && there.at > here.at + 15)
    }

    /// The song that's on first, and the others mixed after it.
    static func mixed(_ queue: [Item], from index: Int) -> [Item] {
        guard queue.indices.contains(index) else { return queue.shuffled() }
        var others = queue
        let current = others.remove(at: index)
        return [current] + others.shuffled()
    }
}

extension PartWay {
    /// How far along, from 0 to 1. Nil when it isn't known how long it runs.
    var share: Double? {
        guard let duration, duration > 0 else { return nil }
        return min(1, max(0, position / duration))
    }

    /// "42 min left", or "at 12 min" when it isn't known how long it runs.
    var timeLeft: String? {
        if let duration, duration > position { return Words.length(duration - position).map { "\($0) left" } }
        return Words.length(position).map { "at \($0)" }
    }

    var who: String? { track.trackArtist?.nilIfEmpty ?? track.artist?.nilIfEmpty ?? track.album?.nilIfEmpty }
}

/// "Continue listening" on the Music page: the long recordings that were left part-way. As the
/// Library's "Carry on" is drawn: a row each while there are one or two, a strip once there are more.
struct ListeningShelf: View {
    @Environment(Session.self) private var session
    var left: [PartWay]

    var body: some View {
        TitledCard(title: "Continue listening") {
            if left.count <= 2 {
                VStack(spacing: 12) {
                    ForEach(left) { one in
                        Button { go(on: one) } label: { PartWayRow(one: one) }.buttonStyle(.plain)
                    }
                }
            } else {
                Strip(bleed: 16, uneven: true) {
                    ForEach(left) { one in
                        Button { go(on: one) } label: { PartWayTile(one: one) }.buttonStyle(.plain)
                    }
                }
            }
        }
    }

    private func go(on one: PartWay) {
        guard let client = session.client else { return }
        let music = MusicPlayer.shared
        // The one that's on is further along than this page may have heard
        if music.current?.id == one.id { return music.resume() }
        music.play([one.track], at: 0, from: client, place: one.position)
    }
}

private struct PartWayRow: View {
    var one: PartWay

    var body: some View {
        HStack(spacing: 14) {
            MusicCover(id: one.track.id, corner: 8, icon: "waveform").frame(width: 60, height: 60)
            VStack(alignment: .leading, spacing: 4) {
                Text(one.track.songName).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
                if let who = one.who { Text(who).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1) }
                if let share = one.share { Meter(share: share, warns: false).padding(.top, 2) }
                if let left = one.timeLeft { Text(left).font(.caption).foregroundStyle(Theme.muted) }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            GoDot(icon: "play.fill")
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityHint("Carries on")
    }
}

private struct PartWayTile: View {
    var one: PartWay
    /// Wider for bigger type, as the Library's covers are.
    @ScaledMetric(relativeTo: .caption) private var side: CGFloat = 104

    var body: some View {
        let width = min(side, LibPoster.widest)
        VStack(alignment: .leading, spacing: 4) {
            MusicCover(id: one.track.id, icon: "waveform")
                .overlay(alignment: .bottom) {
                    if let share = one.share { Meter(share: share, warns: false).padding(6) }
                }
            Text(one.track.songName).font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(2)
            if let left = one.timeLeft { Text(left).font(.caption2).foregroundStyle(Theme.muted).lineLimit(1) }
        }
        .multilineTextAlignment(.leading)
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityHint("Carries on")
    }
}

/// Under a book's buttons in the player: how fast it's read, and when it stops by itself. Side by
/// side, or one under the other where the words are too large for that.
struct BookButtons: View {
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 10) { speed; timer }
            VStack(spacing: 10) { speed; timer }
        }
    }

    private var speed: some View {
        let music = MusicPlayer.shared
        return Menu {
            Picker("Speed", selection: Binding(get: { music.speed }, set: { music.choose(speed: $0) })) {
                ForEach(Listening.speeds, id: \.self) { Text(Watching.speedWords($0)).tag($0) }
            }
        } label: {
            button("speedometer", on: music.speed != 1) { Text(Watching.speedWords(music.speed)) }
        }
        .accessibilityLabel("Speed")
        .accessibilityValue(Watching.speedWords(music.speed))
    }

    private var timer: some View {
        let music = MusicPlayer.shared
        return Menu {
            ForEach(Listening.timers, id: \.self) { minutes in
                Button("Stop in \(minutes) min") { music.sleep(in: minutes) }
            }
            if music.stopsAt != nil {
                Divider()
                Button("Don't stop", systemImage: "xmark") { music.sleep(in: nil) }
            }
        } label: {
            button("moon.zzz", on: music.stopsAt != nil) {
                if let end = music.stopsAt, end > .now {
                    Text(timerInterval: .now...end, countsDown: true).monospacedDigit()
                } else {
                    Text("Sleep timer")
                }
            }
        }
        .accessibilityLabel("Sleep timer")
        .accessibilityValue(music.stopsAt.map { "Stops at \($0.asTime)" } ?? "Off")
    }

    private func button(_ icon: String, on: Bool, @ViewBuilder words: () -> some View) -> some View {
        HStack(spacing: 7) {
            Image(systemName: icon)
            words().lineLimit(1)
        }
        .font(.subheadline.weight(.medium))
        .foregroundStyle(on ? Theme.shared.accent : Theme.ink)
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .frame(minHeight: 40)
        .background(on ? Theme.shared.soft : Theme.card, in: Capsule())
        .overlay(Capsule().strokeBorder(on ? .clear : Theme.line))
        .contentShape(Rectangle().inset(by: -2))
        .fixedSize()
    }
}
