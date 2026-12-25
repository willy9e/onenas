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
    /// How far above and below its row the strip takes a touch, for chips that are easier to hit
    /// than they look. It takes no more room on the page for it.
    var reach: CGFloat = 0
    /// For tiles that aren't all as tall, a square cover among posters or a name on two lines: the row
    /// makes room for the tallest, and has to make all of them at once for that, so there can only be
    /// a few dozen. Otherwise it's as tall as its first tile, and cuts off what's below that.
    var uneven = false
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            Group {
                if uneven {
                    HStack(alignment: .top, spacing: 10) { content }
                } else {
                    LazyHStack(alignment: .top, spacing: 10) { content }
                }
            }
            .padding(.horizontal, bleed)
            .padding(.vertical, reach)
        }
        // It ends where its holder does: with iOS's bars at the side, it went on under their buttons
        .clipped()
        .padding(.horizontal, -bleed)
        .padding(.vertical, -reach)
    }
}

/// The column a row's symbol sits in: as wide as it's told at the usual text size, and wider as the
/// text grows, or a large symbol would run into the words beside it.
private struct IconColumn: ViewModifier {
    @ScaledMetric(relativeTo: .body) private var growth: CGFloat = 1
    var width: CGFloat

    func body(content: Content) -> some View { content.frame(width: width * max(1, growth)) }
}

extension View {
    func iconColumn(_ width: CGFloat) -> some View { modifier(IconColumn(width: width)) }
}

/// What a card says when it has nothing to show: an icon and a line of words.
struct CardEmpty: View {
    var icon: String
    var text: String

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: icon).font(.body).foregroundStyle(Theme.muted).iconColumn(22).accessibilityHidden(true)
            Text(text).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 4)
    }
}

/// The filled round mark at the end of a row that goes on with something: what a tap on the row does.
/// It keeps its size as the text grows. The words need the room more, and its symbol would outgrow it.
struct GoDot: View {
    var icon: String

    var body: some View {
        Image(systemName: icon)
            .font(.subheadline)
            .dynamicTypeSize(.large)
            .foregroundStyle(Theme.shared.accentInk)
            .frame(width: 38, height: 38)
            .background(Theme.shared.fill, in: Circle())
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

extension EnvironmentValues {
    /// The row is ticked, and stands on the accent's tint. What's quiet on it takes the card's color, and
    /// an edge a stronger one, or they'd be gone.
    @Entry var isTicked = false
}

/// A small label's words on their ground, round at the ends. They're on one line, but with the largest
/// type a row has room for a word or two: there they may take a second line, and the ends are no rounder.
struct ChipGround: ViewModifier {
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.isTicked) private var isTicked
    @ScaledMetric(relativeTo: .caption) private var round: CGFloat = 11
    var back: Color = .clear
    /// A line around it instead: whole, or in dashes.
    var edge: StrokeStyle?
    var padding = EdgeInsets(top: 3, leading: 9, bottom: 3, trailing: 9)

    func body(content: Content) -> some View {
        let large = typeSize.isAccessibilitySize
        let words = content.font(.caption.weight(.medium)).lineLimit(large ? 2 : 1).multilineTextAlignment(.leading).padding(padding)
        if large { drawn(words, in: RoundedRectangle(cornerRadius: round, style: .continuous)) } else { drawn(words, in: Capsule()) }
    }

    private func drawn(_ words: some View, in shape: some InsettableShape) -> some View {
        words.background(back, in: shape).overlay { if let edge { shape.strokeBorder(isTicked ? Theme.muted.opacity(0.6) : Theme.line, style: edge) } }
    }
}

/// A small label colored by how pressing it is.
struct ToneChip: View {
    @Environment(\.isTicked) private var isTicked
    var text: String
    var tone: Tone = .quiet

    var body: some View {
        Text(text).foregroundStyle(tone.ink).modifier(ChipGround(back: isTicked && tone == .quiet ? Theme.card : tone.back))
    }
}

/// "due in 4d", "ended Dec 3": the web app's chip for a date, amber inside a month and red once it's past.
struct DueChip: View {
    var expires: Date
    var daysLeft: Int

    var body: some View {
        ToneChip(text: Self.words(expires: expires, daysLeft: daysLeft), tone: Self.tone(daysLeft: daysLeft))
            .accessibilityLabel(Self.spoken(expires: expires, daysLeft: daysLeft))
    }

    nonisolated static func words(expires: Date, daysLeft: Int) -> String {
        switch daysLeft {
        case ..<0: "ended \(date(expires))"
        case 0: "due today"
        case ...60: "due in \(daysLeft)d"
        default: "ends \(date(expires))"
        }
    }

    /// The same, said in full: "4d" is read out as a letter, and a chip that counts days names no date.
    nonisolated static func spoken(expires: Date, daysLeft: Int) -> String {
        let day = expires.formatted(.dateTime.month(.wide).day().year())
        return switch daysLeft {
        case ..<0: "ended \(day)"
        case 0: "due today"
        case 1: "due tomorrow, \(day)"
        case ...60: "due in \(daysLeft) days, \(day)"
        default: "ends \(day)"
        }
    }

    /// The day itself, as the web's chip writes it: never "Yesterday", which would read "ended Yesterday".
    nonisolated static func date(_ day: Date) -> String {
        day.asDay
    }

    nonisolated static func tone(daysLeft: Int) -> Tone {
        daysLeft < 0 ? .over : daysLeft <= 30 ? .soon : .quiet
    }
}

/// A plain label with a hairline edge: a document's kind, an amount.
struct OutlineChip: View {
    var text: String

    var body: some View {
        Text(text).foregroundStyle(Theme.ink)
            .modifier(ChipGround(edge: StrokeStyle(lineWidth: 1), padding: EdgeInsets(top: 2, leading: 8, bottom: 2, trailing: 8)))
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
        let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
        VStack(alignment: .leading, spacing: 12) {
            if let to {
                // The name is the way to the page behind the card, and a line of small type is too
                // little to hit: the card's edge above it and the gap under it are part of it.
                NavigationLink(value: to) {
                    head(leads: true).padding(.top, 16).padding(.bottom, 12).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.top, -16)
                .padding(.bottom, -12)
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

/// Chips or buttons side by side that go on to the next line when the room runs out: the web's
/// `flex-wrap`. Each line is centered on its tallest piece, and all of it is only as wide as what's in it.
struct Flow: Layout {
    var spacing: CGFloat = 8
    var lineSpacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let lines = lines(of: subviews, in: proposal.width ?? .infinity)
        let width = lines.map { $0.sizes.reduce(0) { $0 + $1.width } + spacing * CGFloat(max(0, $0.sizes.count - 1)) }.max() ?? 0
        let height = lines.reduce(0) { $0 + $1.height } + lineSpacing * CGFloat(max(0, lines.count - 1))
        return CGSize(width: width, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var y = bounds.minY
        var index = 0
        // Wrapped at the width that was offered, as it was when measured: the size reported back is
        // the chips' own sum, and the same sum added up in another order can land a hair over it
        for line in lines(of: subviews, in: proposal.width ?? .infinity) {
            var x = bounds.minX
            for size in line.sizes {
                // Chips of different heights sit on one middle line
                subviews[index].place(at: CGPoint(x: x, y: y + (line.height - size.height) / 2), proposal: ProposedViewSize(size))
                x += size.width + spacing
                index += 1
            }
            y += line.height + lineSpacing
        }
    }

    private struct Line {
        var sizes: [CGSize] = []
        var height: CGFloat = 0
    }

    /// Which chips share a line. One wider than the whole row gets the row to itself and is cut
    /// short there, not run off the edge.
    private func lines(of subviews: Subviews, in width: CGFloat) -> [Line] {
        var lines: [Line] = []
        var used: CGFloat = 0
        for view in subviews {
            var size = view.sizeThatFits(.unspecified)
            if size.width > width { size = view.sizeThatFits(ProposedViewSize(width: width, height: nil)) }
            if lines.isEmpty || used + spacing + size.width > width {
                lines.append(Line())
                used = size.width
            } else {
                used += spacing + size.width
            }
            lines[lines.count - 1].sizes.append(size)
            lines[lines.count - 1].height = max(lines[lines.count - 1].height, size.height)
        }
        return lines
    }
}

/// A handful of tiles in as many equal columns as fit, each row as tall as its tallest tile, so a
/// name that takes two lines doesn't leave its row ragged. Not lazy: for a few tiles, not a folder's worth.
struct TileGrid: Layout {
    /// The narrowest a tile may be. Scale it with the text size and bigger type gets fewer columns.
    var least: CGFloat = 150
    var spacing: CGFloat = 10

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? least * 2 + spacing
        let rows = rows(of: subviews, in: width)
        return CGSize(width: width, height: rows.reduce(0, +) + spacing * CGFloat(max(0, rows.count - 1)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let per = Self.count(in: bounds.width, least: least, spacing: spacing)
        let each = Self.tile(in: bounds.width, per: per, spacing: spacing)
        var y = bounds.minY
        for (row, height) in rows(of: subviews, in: bounds.width).enumerated() {
            for column in 0..<per where row * per + column < subviews.count {
                subviews[row * per + column].place(at: CGPoint(x: bounds.minX + CGFloat(column) * (each + spacing), y: y),
                                                   proposal: ProposedViewSize(width: each, height: height))
            }
            y += height + spacing
        }
    }

    /// How many tiles stand side by side. Two do as soon as they fit, or a phone would have one to a
    /// row; on a wide screen a tile gets wider before there are more, so its words aren't cut in two.
    nonisolated static func count(in width: CGFloat, least: CGFloat, spacing: CGFloat) -> Int {
        max(min(2, CardColumns.count(in: width, least: least, spacing: spacing)),
            CardColumns.count(in: width, least: least * 1.2, spacing: spacing))
    }

    nonisolated static func tile(in width: CGFloat, per: Int, spacing: CGFloat) -> CGFloat {
        max(0, (width - spacing * CGFloat(per - 1)) / CGFloat(per))
    }

    /// How tall each row is: as tall as its tallest tile at the width a column has.
    private func rows(of subviews: Subviews, in width: CGFloat) -> [CGFloat] {
        let per = Self.count(in: width, least: least, spacing: spacing)
        let each = Self.tile(in: width, per: per, spacing: spacing)
        return stride(from: 0, to: subviews.count, by: per).map { start in
            subviews[start..<min(start + per, subviews.count)]
                .map { $0.sizeThatFits(ProposedViewSize(width: each, height: nil)).height }.max() ?? 0
        }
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
    /// Where a half-open iPhone's fold runs down through the cards: see `FoldedCards`.
    var fold: ClosedRange<CGFloat>?

    struct Spans: LayoutValueKey {
        static let defaultValue = false
    }

    nonisolated static func count(in width: CGFloat, least: CGFloat, spacing: CGFloat) -> Int {
        // A width with no end (inside something that scrolls sideways) has no count: one column
        guard width.isFinite, least + spacing > 0 else { return 1 }
        return max(1, Int((width + spacing) / (least + spacing)))
    }

    /// Each column's left and right edge: all as wide as each other, or the two either side of the fold.
    nonisolated static func lanes(in width: CGFloat, least: CGFloat, spacing: CGFloat, fold: ClosedRange<CGFloat>? = nil) -> [ClosedRange<CGFloat>] {
        let columns = count(in: width, least: least, spacing: spacing)
        if columns == 2, let fold {
            let middle = (fold.lowerBound + fold.upperBound) / 2
            let left = min(fold.lowerBound, middle - spacing / 2), right = max(fold.upperBound, middle + spacing / 2)
            if left >= least, width - right >= least { return [0...left, right...width] }
        }
        let each = max(0, (width - spacing * CGFloat(columns - 1)) / CGFloat(columns))
        return (0..<columns).map { n in
            let left = CGFloat(n) * (each + spacing)
            return left...(left + each)
        }
    }

    /// The column a card goes to: the next in turn, so that they read across, unless that one is a good
    /// deal longer than another. Under a tall picture the next card would be off the screen, with
    /// nothing beside the picture.
    nonisolated static func column(inTurn: Int, tops: [CGFloat]) -> Int {
        guard let shortest = tops.min(), let at = tops.firstIndex(of: shortest) else { return 0 }
        return tops[inTurn] - shortest > 80 ? at : inTurn
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? least
        return CGSize(width: width, height: frames(subviews, in: width).map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, frame) in zip(subviews, frames(subviews, in: bounds.width)) {
            // Given no height, as it was measured: a stack that's given one shares it out evenly, and a name
            // in it loses a line to the longer words under it
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: frame.width, height: nil))
        }
    }

    /// Where each card goes: see `column`. A spanning card starts a new band.
    private func frames(_ subviews: Subviews, in width: CGFloat) -> [CGRect] {
        let lanes = Self.lanes(in: width, least: least, spacing: spacing, fold: fold)
        let columns = lanes.count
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
            let column = Self.column(inTurn: next, tops: tops), lane = lanes[column]
            let each = lane.upperBound - lane.lowerBound
            let height = view.sizeThatFits(ProposedViewSize(width: each, height: nil)).height
            let frame = CGRect(x: lane.lowerBound, y: tops[column], width: each, height: height)
            tops[column] += height + spacing
            next = (column + 1) % columns
            return frame
        }
    }
}

/// `CardColumns` for a page: with an iPhone that folds held half open, its two columns stand either
/// side of the fold, and no card is bent.
struct FoldedCards<Content: View>: View {
    var spacing: CGFloat = 14
    @ViewBuilder var content: Content
    @State private var fold: ClosedRange<CGFloat>?

    var body: some View {
        CardColumns(spacing: spacing, fold: fold) { content }
            .onGeometryChange(for: ClosedRange<CGFloat>?.self) { $0.fold } action: { fold = $0 }
    }
}

extension GeometryProxy {
    /// Where the fold runs down through the view, while the iPhone is held half open. Nil when it lies
    /// flat, when the fold is elsewhere, and on every iPhone without one: iOS says where it is.
    var fold: ClosedRange<CGFloat>? { division.flatMap { Fold.down($0, in: size) } }

    /// Where it runs across the view from side to side, with the iPhone turned.
    var foldAcross: ClosedRange<CGFloat>? { division.flatMap { Fold.across($0, in: size) } }

    private var division: CGRect? {
        guard #available(iOS 27.1, *) else { return nil }
        return reservedRegions(kind: .division).first(where: \.isActive)?.frame
    }
}

/// Which way the fold that iOS tells of runs through a view, and from where to where. One that only
/// touches the view's edge has nothing on both sides of it to keep apart.
enum Fold {
    nonisolated static func down(_ place: CGRect, in size: CGSize) -> ClosedRange<CGFloat>? {
        guard place.height > place.width, place.minX > 0, place.maxX < size.width else { return nil }
        return place.minX...place.maxX
    }

    nonisolated static func across(_ place: CGRect, in size: CGSize) -> ClosedRange<CGFloat>? {
        guard place.width > place.height, place.minY > 0, place.maxY < size.height else { return nil }
        return place.minY...place.maxY
    }
}

extension View {
    /// In `CardColumns`: this card runs the full width.
    func spansColumns(_ spans: Bool = true) -> some View { layoutValue(key: CardColumns.Spans.self, value: spans) }
}

// ---------------------------------------------------------------- questions

/// A button that asks before it does anything. The system draws a question beside the view it hangs
/// on: hung on a whole page, it floats at the foot of the screen, far from what it's about.
struct AskingButton<Label: View>: View {
    var question: String
    /// What happens after a yes, when the question doesn't say it all.
    var detail: String?
    var yes: String
    var role: ButtonRole?
    var action: () -> Void
    @ViewBuilder var label: Label
    @State private var asking = false

    var body: some View {
        Button(role: role) { asking = true } label: { label }
            .confirmationDialog(question, isPresented: $asking, titleVisibility: .visible) {
                Button(yes, role: role, action: action)
            } message: {
                if let detail { Text(detail) }
            }
    }
}

extension AskingButton where Label == Text {
    init(_ title: String, question: String, detail: String? = nil, yes: String, role: ButtonRole? = nil, action: @escaping () -> Void) {
        self.init(question: question, detail: detail, yes: yes, role: role, action: action) { Text(title) }
    }
}

extension Binding {
    /// Whether `one` is what's being asked about. For a question asked by swiping or holding a row:
    /// each row has its own, and this opens the one on the row that asked.
    func isAbout<Thing: Identifiable & Sendable>(_ one: Thing) -> Binding<Bool> where Value == Thing?, Thing.ID: Sendable {
        let id = one.id
        return Binding<Bool>(get: { wrappedValue?.id == id }, set: { if !$0 { wrappedValue = nil } })
    }
}

// MARK: - What the pages have in common

/// What a page or a list says when it has nothing to show: an icon, a few words, a line under them,
/// and what can be done about it. In a list it stands on the page and not on a card.
struct EmptyNote<Actions: View>: View {
    var icon: String
    var title: String
    var text: String?
    @ViewBuilder var actions: Actions

    var body: some View {
        VStack(spacing: 14) {
            VStack(spacing: 10) {
                IconTile(icon: icon, size: 52)
                Text(title).font(.headline).foregroundStyle(Theme.ink)
                if let text { Text(text).font(.subheadline).foregroundStyle(Theme.muted) }
            }
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
            actions
        }
        .frame(maxWidth: 420)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 28)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }
}

extension EmptyNote where Actions == EmptyView {
    init(icon: String, title: String, text: String? = nil) {
        self.init(icon: icon, title: title, text: text) { EmptyView() }
    }
}

/// The number a page is about, large, and what it counts under it.
struct BigNumber: View {
    var value: String
    var words: String

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(value).font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
            Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The name of what's under it, above a card: quiet, as the web app's section names are.
struct SectionHeading: View {
    var text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(Theme.muted)
            .padding(.horizontal, 4)
            .padding(.top, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

/// A name, and what it comes to at the other end of the line. With the largest type the amount goes
/// under the name: beside it there would be no room left to read what it's the amount of.
struct NameAndAmount<Name: View, Amount: View>: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var spacing: CGFloat = 8
    @ViewBuilder var name: Name
    @ViewBuilder var amount: Amount

    var body: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: spacing))
        layout {
            name.frame(maxWidth: .infinity, alignment: .leading)
            amount.layoutPriority(1)
        }
    }
}

/// The button at the foot of a list that goes on: "Show more", with a wheel beside it while the rest
/// is fetched.
struct PagingButton: View {
    var title = "Show more"
    var busy: Bool
    var action: () -> Void

    var body: some View {
        Button(title, action: action)
            .buttonStyle(.quiet)
            .disabled(busy)
            // Beside the button, which stays where it is
            .overlay(alignment: .trailing) {
                if busy { ProgressView().controlSize(.small).offset(x: 32) }
            }
            .frame(maxWidth: .infinity)
    }
}

/// Something to do that isn't the point of the page: its words in the accent, no box round them. A
/// line of small type is too little to hit, so a finger may land above or below it. `small` is for
/// the foot of a card and beside footnotes.
struct TextButton: View {
    var title: String
    var small: Bool
    var action: () -> Void

    init(_ title: String, small: Bool = false, action: @escaping () -> Void) {
        (self.title, self.small, self.action) = (title, small, action)
    }

    var body: some View {
        Button(action: action) { TextLabel(title: title, small: small) }
            .buttonStyle(.borderless)
            .tint(Theme.shared.accent)
            .padding(.vertical, -TextLabel.reach(small))
    }
}

/// The same, for a way to another page.
struct TextLink: View {
    var title: String
    var to: Route
    var small: Bool

    init(_ title: String, to: Route, small: Bool = false) { (self.title, self.to, self.small) = (title, to, small) }

    var body: some View {
        NavigationLink(value: to) { TextLabel(title: title, small: small).foregroundStyle(Theme.shared.accent) }
            .buttonStyle(.borderless)
            .padding(.vertical, -TextLabel.reach(small))
    }
}

private struct TextLabel: View {
    var title: String
    var small: Bool

    var body: some View {
        Text(title)
            .font((small ? Font.footnote : .subheadline).weight(.medium))
            .multilineTextAlignment(.leading)
            .padding(.vertical, Self.reach(small))
            .contentShape(Rectangle())
    }

    /// How far above and below the words a tap counts: together 44 points, for a finger.
    static func reach(_ small: Bool) -> CGFloat { small ? 13 : 12 }
}

/// What's chosen, in words that wrap, opening a menu of the choices: the web app's options are often
/// whole sentences, which a picker's own label would cut short. A form's row has its name over it.
struct ChoiceMenu<Choices: View>: View {
    var name: String
    var now: String
    /// Somebody else chose it, and it can't be changed here.
    var fixed = false
    @ViewBuilder var choices: Choices

    init(name: String, now: String, fixed: Bool = false, @ViewBuilder choices: () -> Choices) {
        (self.name, self.now, self.fixed, self.choices) = (name, now, fixed, choices())
    }

    var body: some View {
        Menu { choices } label: {
            HStack(spacing: 8) {
                Text(now).foregroundStyle(Theme.ink).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Image(systemName: fixed ? "lock" : "chevron.up.chevron.down").font(.footnote.weight(.semibold))
                    .foregroundStyle(fixed ? Theme.muted : Theme.shared.accent)
                    .accessibilityHidden(true)
            }
            .padding(.vertical, Self.reach)
            .contentShape(Rectangle())
        }
        .padding(.vertical, -Self.reach)
        .accessibilityLabel(name)
        .accessibilityValue(now)
    }

    /// How far above and below the words a tap counts: together 44 points, for a finger. With small
    /// print in the same row, the row itself doesn't open the menu.
    private static var reach: CGFloat { 12 }
}

/// A chip with a dashed edge: something said beside the chips that count or can be tapped.
struct DashedChip: View {
    var text: String
    var icon: String?

    var body: some View {
        HStack(spacing: 3) {
            if let icon { Image(systemName: icon).imageScale(.small).accessibilityHidden(true) }
            Text(text)
        }
        .foregroundStyle(Theme.muted)
        .modifier(ChipGround(edge: StrokeStyle(lineWidth: 1, dash: [3, 2]), padding: EdgeInsets(top: 2, leading: 8, bottom: 2, trailing: 8)))
    }
}

/// The mark on something that can be picked: a circle, filled in the accent once it is.
struct PickMark: View {
    enum Picked: Sendable {
        case no, yes
        /// Some of what it stands for is picked, and some isn't.
        case some
    }
    var picked: Picked
    /// One of several, where picking another lets go of this one: the web's round buttons.
    var oneOnly = false
    /// It lies on a picture (a grid's tile), and gets a backing so it shows on any picture.
    var overPicture = false

    var body: some View {
        Image(systemName: icon)
            .font(.title3)
            .foregroundStyle(picked != .no ? Theme.shared.accent : overPicture ? Theme.ink.opacity(0.55) : Theme.muted)
            .background {
                if overPicture { Circle().fill(Theme.card.opacity(0.85)).padding(1) }
            }
            .frame(minWidth: 24)
            .accessibilityHidden(true)
    }

    private var icon: String {
        switch picked {
        case .no: "circle"
        case .some: "minus.circle.fill"
        case .yes: oneOnly ? "largecircle.fill.circle" : "checkmark.circle.fill"
        }
    }
}

extension View {
    /// The strip the playing song and the files being sent have above the tab bar: a card with a
    /// hairline edge, no wider than reads well.
    func footStrip() -> some View {
        let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
        return background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 12).padding(.bottom, 6)
    }

    /// The well something is typed in: the app's field color, with the accent around the one being
    /// typed in. The well is taller than its words; with `tap`, a tap anywhere in it starts the typing.
    func typingWell(on: Bool, height: CGFloat = 44, tap: (() -> Void)? = nil) -> some View {
        modifier(TypingWell(on: on, height: height, tap: tap))
    }
}

extension Text {
    /// What stands in an empty field, as easy to read as the field's name: iOS's own is fainter, and an
    /// example often says what's saved or what may be typed. With a prompt of its own a field no longer
    /// says its title to VoiceOver: outside a `LabeledContent` it needs an `accessibilityLabel` as well.
    @MainActor static func standIn(_ words: String) -> Text { Text(verbatim: words).foregroundStyle(Theme.muted) }
}

/// Room for more than a line of words, as tall as what's in it from the start. A text editor by itself
/// finds that out with the first change, and then moves the rest of the page while somebody is typing.
struct WordsEditor: View {
    /// What it's for, said by VoiceOver.
    var name: String
    @Binding var text: String
    /// What stands in it until something is typed.
    var hint = ""
    var least: CGFloat = 90

    var body: some View {
        // The room an editor keeps around its words
        let room = EdgeInsets(top: 8, leading: 5, bottom: 8, trailing: 5)
        Text(text + "\n")
            .padding(room)
            .frame(maxWidth: .infinity, minHeight: least, alignment: .topLeading)
            .hidden()
            .overlay {
                TextEditor(text: $text).scrollContentBackground(.hidden).foregroundStyle(Theme.ink).accessibilityLabel(name)
            }
            .overlay(alignment: .topLeading) {
                if text.isEmpty, !hint.isEmpty {
                    Text(hint).foregroundStyle(Theme.muted).padding(room).allowsHitTesting(false).accessibilityHidden(true)
                }
            }
    }
}

private struct TypingWell: ViewModifier {
    var on: Bool
    var height: CGFloat
    var tap: (() -> Void)?

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        content
            .padding(.horizontal, 12)
            .frame(maxWidth: .infinity, minHeight: height, alignment: .leading)
            .background {
                // The tap is for a finger. VoiceOver has the field itself to go to.
                if let tap {
                    shape.fill(Theme.field).onTapGesture(perform: tap).accessibilityHidden(true)
                } else {
                    shape.fill(Theme.field)
                }
            }
            .overlay { shape.strokeBorder(on ? Theme.shared.accent : Theme.line, lineWidth: on ? 1.5 : 1).allowsHitTesting(false) }
            .contentShape(Rectangle())
            .animation(.easeOut(duration: 0.12), value: on)
    }
}
