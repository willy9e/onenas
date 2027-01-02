import ImageIO
import SwiftUI

// The film strip: the row of small frames over the player's time bar while a place is being looked for, cut
// from the one picture the NAS makes of each video (app/nasby/strips.py; the web draws the same one). It's
// held in memory while the player is open, and nowhere else.

extension Watching {
    /// A video's sheet of frames, with the note that says how it's laid out.
    struct Strip {
        var about: PlayStrip
        var sheet: CGImage

        /// Which frame stands for a place in the film.
        static func index(at time: Double, step: Double, count: Int) -> Int {
            guard step > 0, count > 0 else { return 0 }
            return Int(min(Double(count - 1), max(0, time / step)))
        }

        /// The frame for a place in the film, cut from the sheet.
        func frame(at time: Double) -> CGImage? {
            guard about.cols > 0 else { return nil }
            let i = Self.index(at: time, step: about.step, count: about.count)
            return sheet.cropping(to: CGRect(x: i % about.cols * about.w, y: i / about.cols * about.h, width: about.w, height: about.h))
        }

        /// The places whose frames the row shows: this one and `each` to either side of it, as far as
        /// the film reaches.
        static func times(around time: Double, step: Double, length: Double, each: Int) -> [Double] {
            (-each...each).map { time + Double($0) * step }.filter { $0 >= 0 && $0 < length }
        }

        /// Five frames on a wide bar, three on a phone's.
        static func each(forWidth width: CGFloat) -> Int { width >= 600 ? 2 : 1 }

        static func chapter(at time: Double, in chapters: [PlayChapter]) -> String? {
            chapters.last { $0.at <= time }?.label
        }

        /// The sheet of a video from the NAS, which may have to make it first: then it's asked again now
        /// and then, for a few minutes. Nil when there's none to be had.
        static func find(of id: Int, from client: NasbyClient, every pause: Duration = .seconds(5),
                         atMost: Duration = .seconds(180)) async -> Strip? {
            let until = ContinuousClock.now + atMost
            while !Task.isCancelled {
                guard let about = try? await client.strip(of: id) else { return nil }
                if about.state == "ready" {
                    guard let data = try? await client.stripPicture(of: id), let sheet = await Task.detached(operation: { read(data) }).value else { return nil }
                    return Strip(about: about, sheet: sheet)
                }
                guard about.state == "making", .now < until else { return nil }
                try? await Task.sleep(for: pause)
            }
            return nil
        }

        private nonisolated static func read(_ data: Data) -> CGImage? {
            guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
            return CGImageSourceCreateImageAtIndex(source, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
        }
    }

    /// The row itself: the frame of the place that would be landed on in the middle, larger, with its time
    /// and chapter, and what's before and after beside it. Without frames it's the time alone.
    struct FilmStripRow: View {
        var strip: Strip?
        var time: Double
        var length: Double
        var chapters: [PlayChapter]
        /// How far along the bar the place is, from 0 to 1: the row is centred there.
        var at: Double
        /// How wide the bar is. The row stays inside it.
        var width: CGFloat
        @State private var own: CGFloat = 0
        /// Where the fold of a half-open iPhone runs down through the bar.
        @State private var fold: ClosedRange<CGFloat>?

        var body: some View {
            let centre = width * at
            let room = Self.room(centre: centre, width: width, fold: fold)
            row(Strip.each(forWidth: room.upperBound - room.lowerBound))
                .fixedSize()
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { own = $0 }
                .offset(x: Self.left(centre: centre, row: own, width: width, fold: fold))
                .frame(width: width, alignment: .leading)
                .onGeometryChange(for: ClosedRange<CGFloat>?.self) { $0.fold } action: { fold = $0 }
                .padding(.bottom, 6)
                .allowsHitTesting(false)
                // The line says where it is to VoiceOver
                .accessibilityHidden(true)
        }

        /// The part of the bar the row may stand in: all of it, or the side of the fold the place is on.
        nonisolated static func room(centre: CGFloat, width: CGFloat, fold: ClosedRange<CGFloat>?) -> ClosedRange<CGFloat> {
            guard let fold else { return 0...width }
            return centre < (fold.lowerBound + fold.upperBound) / 2 ? 0...fold.lowerBound : fold.upperBound...max(fold.upperBound, width)
        }

        /// Where the row's left edge goes.
        nonisolated static func left(centre: CGFloat, row: CGFloat, width: CGFloat, fold: ClosedRange<CGFloat>?) -> CGFloat {
            let room = room(centre: centre, width: width, fold: fold)
            return max(room.lowerBound, min(centre - row / 2, room.upperBound - row))
        }

        @ViewBuilder private func row(_ each: Int) -> some View {
            if let strip, strip.about.step > 0 {
                let side: CGFloat = each == 1 ? 72 : 96
                let tall = CGFloat(strip.about.h) / CGFloat(max(1, strip.about.w))
                HStack(alignment: .bottom, spacing: 4) {
                    ForEach(Strip.times(around: time, step: strip.about.step, length: length, each: each), id: \.self) { place in
                        let middle = place == time
                        let wide = middle ? side * 1.5 : side
                        frame(strip.frame(at: place))
                            .frame(width: wide, height: wide * tall)
                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                            .overlay {
                                RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(.white.opacity(middle ? 0.9 : 0.25), lineWidth: middle ? 2 : 1)
                            }
                            .overlay(alignment: .bottom) { if middle { words.padding(3) } }
                    }
                }
            } else {
                Text(MusicPlayer.clock(time)).font(.footnote.weight(.semibold).monospacedDigit()).modifier(Backing())
            }
        }

        @ViewBuilder private func frame(_ image: CGImage?) -> some View {
            if let image {
                Image(decorative: image, scale: 1).resizable()
            } else {
                Color.black
            }
        }

        private var words: some View {
            VStack(spacing: 0) {
                Text(MusicPlayer.clock(time)).font(.footnote.weight(.semibold).monospacedDigit())
                if let chapter = Strip.chapter(at: time, in: chapters) { Text(chapter).font(.caption2) }
            }
            .lineLimit(1)
            .modifier(Backing())
        }

        private struct Backing: ViewModifier {
            func body(content: Content) -> some View {
                content
                    .foregroundStyle(.white)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(.black.opacity(0.65), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
            }
        }
    }
}
