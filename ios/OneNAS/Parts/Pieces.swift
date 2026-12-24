import SwiftUI

// Small things cards and lists are built from, drawn the way the web app draws its own.

/// The hairline between rows on a card.
struct CardDivider: View {
    @Environment(\.displayScale) private var scale
    var inset: CGFloat = 0

    var body: some View {
        Rectangle().fill(Theme.line).frame(height: 1 / max(1, scale)).padding(.leading, inset)
    }
}

extension View {
    /// A row on a card: room around it, the whole width tappable, a chevron when it leads somewhere.
    func cardRow(chevron: Bool = false, tight: Bool = false) -> some View {
        HStack(spacing: 8) {
            self.frame(maxWidth: .infinity, alignment: .leading)
            if chevron { Chevron() }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, tight ? 7 : 10)
        .contentShape(Rectangle())
    }
}

/// The small arrow at the end of a row that leads somewhere.
struct Chevron: View {
    var body: some View {
        Image(systemName: "chevron.right")
            .font(.footnote.weight(.semibold))
            .foregroundStyle(Theme.muted.opacity(0.7))
            .accessibilityHidden(true)
    }
}

/// An icon on a small tinted square.
struct IconTile: View {
    var icon: String
    var size: CGFloat = 40
    /// Nil is the accent.
    var color: Color?

    var body: some View {
        let ink = color ?? Theme.shared.accent
        Image(systemName: icon)
            .font(.system(size: size * 0.46, weight: .medium))
            .foregroundStyle(ink)
            .frame(width: size, height: size)
            .background(ink.opacity(0.14), in: RoundedRectangle(cornerRadius: size * 0.28, style: .continuous))
            .accessibilityHidden(true)
    }
}

/// A row of tiles that scrolls sideways, out to the edges of the card or page that holds it.
struct Strip<Content: View>: View {
    /// How far the holder's padding is: the strip runs through it, and starts level with the rest.
    var bleed: CGFloat = 0
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(alignment: .top, spacing: 10) { content }
                .padding(.horizontal, bleed)
        }
        .padding(.horizontal, -bleed)
    }
}

/// What a card says when it has nothing to show: an icon and a line of words.
struct CardEmpty: View {
    var icon: String
    var text: String

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: icon).font(.body).foregroundStyle(Theme.muted).frame(width: 22).accessibilityHidden(true)
            Text(text).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 4)
    }
}

/// How full something is: the web app's thin bar. It turns to the warning color when nearly full.
struct Meter: View {
    /// From 0 to 1.
    var share: Double
    /// Nearly full is a worry (a disk), or just nearly done (a film).
    var warns = true

    var body: some View {
        GeometryReader { box in
            ZStack(alignment: .leading) {
                Capsule().fill(Theme.line)
                Capsule().fill(warns && share > 0.9 ? Theme.warn : Theme.shared.accent)
                    .frame(width: max(6, box.size.width * min(1, max(0, share))))
            }
        }
        .frame(height: 6)
        .accessibilityHidden(true)
    }
}

/// How pressing a chip's news is, in the web app's colors: amber for soon or "look at this", red
/// for past or failed.
enum Tone: Sendable, Equatable {
    case quiet, soon, over

    @MainActor var ink: Color {
        switch self {
        case .quiet: Theme.muted
        case .soon: Color(light: 0x6b4a06, dark: 0xf4d68a)
        case .over: Color(light: 0x7a2e12, dark: 0xf2b49a)
        }
    }

    @MainActor var back: Color {
        switch self {
        case .quiet: Theme.shared.chip
        case .soon: Color(light: 0xf6e3b3, dark: 0x4d3b10)
        case .over: Color(light: 0xf5d2c4, dark: 0x4a2516)
        }
    }
}

/// A small label colored by how pressing it is.
struct ToneChip: View {
    var text: String
    var tone: Tone = .quiet

    var body: some View {
        Text(text)
            .font(.caption.weight(.medium))
            .lineLimit(1)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .foregroundStyle(tone.ink)
            .background(tone.back, in: Capsule())
    }
}

/// "due in 4d", "ended Dec 3": the web app's chip for a date, amber inside a month and red once it's past.
struct DueChip: View {
    var expires: Date
    var daysLeft: Int

    var body: some View {
        ToneChip(text: Self.words(expires: expires, daysLeft: daysLeft), tone: Self.tone(daysLeft: daysLeft))
    }

    nonisolated static func words(expires: Date, daysLeft: Int) -> String {
        switch daysLeft {
        case ..<0: "ended \(Words.day(expires) ?? "")"
        case 0: "due today"
        case ...60: "due in \(daysLeft)d"
        default: "ends \(Words.day(expires) ?? "")"
        }
    }

    nonisolated static func tone(daysLeft: Int) -> Tone {
        daysLeft < 0 ? .over : daysLeft <= 30 ? .soon : .quiet
    }
}

/// A plain label with a hairline edge: a document's kind, an amount.
struct OutlineChip: View {
    var text: String

    var body: some View {
        Text(text)
            .font(.caption.weight(.medium))
            .lineLimit(1)
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .foregroundStyle(Theme.ink)
            .overlay(Capsule().strokeBorder(Theme.line))
    }
}

/// A card with its name at the top, as the web app draws its Home cards. The name leads to the
/// page behind the card when there is one.
struct TitledCard<Link: Hashable, Content: View>: View {
    var title: String
    /// A few words beside the arrow: how many there are.
    var note: String?
    var to: Link?
    /// Something on it needs looking at: its edge says so.
    var warn = false
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        VStack(alignment: .leading, spacing: 12) {
            if let to {
                NavigationLink(value: to) { head(leads: true) }.buttonStyle(.plain)
            } else {
                head(leads: false)
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .clipShape(shape)
        .overlay(shape.strokeBorder(warn ? Theme.warn.opacity(0.5) : Theme.line.opacity(0.7)))
    }

    private func head(leads: Bool) -> some View {
        HStack(spacing: 6) {
            // Quiet, as the web app's card names are: what's on the card is what's read first.
            Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.muted)
            Spacer(minLength: 8)
            if let note { Text(note).font(.footnote).foregroundStyle(Theme.muted) }
            if leads { Chevron() }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

extension TitledCard where Link == Route {
    /// A card whose name leads nowhere.
    init(title: String, note: String? = nil, warn: Bool = false, @ViewBuilder content: () -> Content) {
        self.init(title: title, note: note, to: nil, warn: warn, content: content)
    }
}

/// Cards in as many columns as fit, the web's `repeat(auto-fill, minmax(300px, 1fr))`: one on a
/// phone held upright, two on its side or on a foldable's inner screen. The cards are the same
/// views however many columns there are, so turning or unfolding moves them and nothing reloads.
/// A card marked `.spansColumns()` takes the full width, below whatever came before it.
struct CardColumns: Layout {
    /// The narrowest a column may be.
    var least: CGFloat = 300
    var spacing: CGFloat = 14

    struct Spans: LayoutValueKey {
        static let defaultValue = false
    }

    nonisolated static func count(in width: CGFloat, least: CGFloat, spacing: CGFloat) -> Int {
        max(1, Int((width + spacing) / (least + spacing)))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? least
        return CGSize(width: width, height: frames(subviews, in: width).map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, frame) in zip(subviews, frames(subviews, in: bounds.width)) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: frame.width, height: frame.height))
        }
    }

    /// Each card goes to the next column in turn, so they read across; a spanning card starts a new band.
    private func frames(_ subviews: Subviews, in width: CGFloat) -> [CGRect] {
        let columns = Self.count(in: width, least: least, spacing: spacing)
        let each = (width - spacing * CGFloat(columns - 1)) / CGFloat(columns)
        var tops = [CGFloat](repeating: 0, count: columns)
        var next = 0
        return subviews.map { view in
            if columns == 1 || view[Spans.self] {
                let top = tops.max() ?? 0
                let height = view.sizeThatFits(ProposedViewSize(width: width, height: nil)).height
                tops = [CGFloat](repeating: top + height + spacing, count: columns)
                next = 0
                return CGRect(x: 0, y: top, width: width, height: height)
            }
            let height = view.sizeThatFits(ProposedViewSize(width: each, height: nil)).height
            let frame = CGRect(x: CGFloat(next) * (each + spacing), y: tops[next], width: each, height: height)
            tops[next] += height + spacing
            next = (next + 1) % columns
            return frame
        }
    }
}

extension View {
    /// In `CardColumns`: this card runs the full width.
    func spansColumns(_ spans: Bool = true) -> some View { layoutValue(key: CardColumns.Spans.self, value: spans) }
}
