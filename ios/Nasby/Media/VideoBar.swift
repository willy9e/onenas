import SwiftUI

/// The video bar: a video that goes on while the app is used, in one line where Music's bar stands. The picture
/// moves in it. Where there's room it has the time's line and the skips too.
struct VideoBar: View {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var phase
    /// It's on the screen. Each tab has its own strips, and a player draws its picture in one place only.
    @State private var isUp = false
    @State private var held: Double?
    @State private var width: CGFloat = 0
    /// Where the fold of a half-open iPhone runs down through the page's foot.
    @State private var fold: ClosedRange<CGFloat>?

    nonisolated static func isWide(_ width: CGFloat) -> Bool { width >= 500 }

    var body: some View {
        if let deck = Watching.Now.shared.deck {
            line(deck)
                .frame(height: 50)
                .dynamicTypeSize(...DynamicTypeSize.xxLarge)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .footStrip(760)
                // Clear of the fold as the player's controls are: before it
                .frame(maxWidth: fold?.lowerBound ?? .infinity)
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: ClosedRange<CGFloat>?.self) { $0.fold } action: { fold = $0 }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("videobar")
                .onAppear {
                    isUp = true
                    Awake.stay(deck.starting, for: "a film")
                }
                .onDisappear { isUp = false }
                // What the player's screen sees to while it's up
                .onChange(of: deck.starting) { Awake.stay(deck.starting, for: "a film") }
                .onChange(of: phase) {
                    if phase == .active { deck.pip.comeBack() }
                    if phase == .background { deck.wentAway() }
                }
                .coveredWhenPutAway((session.config?.sensitiveMode ?? .blur).veils((deck.what ?? Watching.Now.shared.what)?.sensitive))
        }
    }

    private func line(_ deck: Watching.Deck) -> some View {
        let wide = Self.isWide(width)
        return HStack(spacing: 0) {
            Button { Watching.Now.shared.grow() } label: {
                HStack(spacing: 10) {
                    picture(deck)
                    Words(deck: deck).frame(maxWidth: wide ? 180 : .infinity, alignment: .leading)
                }
                .frame(maxHeight: .infinity)
            }
            .accessibilityHint("Full size")
            if wide {
                Line(deck: deck, held: $held).padding(.horizontal, 10)
                glyph("gobackward.10", "Back 10 seconds") { deck.skip(-10) }
            }
            glyph(deck.going ? "pause.fill" : "play.fill", deck.going ? "Pause" : "Play") { deck.toggle() }
            if wide {
                glyph("goforward.30", "Forward 30 seconds") { deck.skip(30) }
                glyph("arrow.up.left.and.arrow.down.right", "Full size") { Watching.Now.shared.grow() }
            }
            glyph("xmark", "Close") { Watching.Now.shared.close() }
        }
        .buttonStyle(GlyphButton())
        .foregroundStyle(Theme.ink)
        .padding(.leading, 6).padding(.trailing, 4)
    }

    private func picture(_ deck: Watching.Deck) -> some View {
        ZStack {
            Color.black
            if isUp, let player = deck.player { Watching.Picture(player: player, pip: deck.pip).allowsHitTesting(false) }
        }
        .frame(width: 38 * 16 / 9, height: 38)
        .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
        .accessibilityHidden(true)
    }

    private func glyph(_ icon: String, _ words: String, _ work: @escaping () -> Void) -> some View {
        Button(action: work) { Image(systemName: icon).font(.body.weight(.semibold)).frame(width: 44, height: 44) }
            .accessibilityLabel(words)
    }

    /// The film's name over where it is. It alone follows the clock.
    private struct Words: View {
        var deck: Watching.Deck

        var body: some View {
            VStack(alignment: .leading, spacing: 1) {
                Text([deck.title, deck.detail ?? ""].filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.subheadline.weight(.semibold))
                if let words = deck.passing {
                    Text(words).font(.caption).foregroundStyle(Theme.warn)
                } else {
                    Text(under).font(.caption.monospacedDigit()).foregroundStyle(Theme.muted)
                }
            }
            .lineLimit(1)
        }

        private var under: String {
            if let left = deck.left { return "Next in \(left)" }
            return [MusicPlayer.clock(deck.now), deck.length.map(MusicPlayer.clock)].compactMap { $0 }.joined(separator: " / ")
        }
    }

    private struct Line: View {
        var deck: Watching.Deck
        @Binding var held: Double?

        var body: some View {
            if let length = deck.length, length > 0 {
                Watching.Scrubber(now: deck.now, length: length, held: $held, ink: Theme.shared.accent) { place in
                    held = nil
                    deck.jump(to: place)
                }
                .environment(\.layoutDirection, .leftToRight)
            } else {
                Spacer(minLength: 0)
            }
        }
    }
}
