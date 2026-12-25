import SwiftUI

// MARK: - The pieces every screen is built from

extension View {
    /// The app's colors on the whole window: dark or light as chosen, and the accent on every control.
    func themed() -> some View { modifier(Themed()) }

    /// A List or Form on the app's own background, with rows the color of cards.
    func themedList() -> some View {
        scrollContentBackground(.hidden).background(Theme.bg.ignoresSafeArea()).toggleStyle(FilledSwitch())
    }

    /// With room to spare (an iPhone on its side, a folding iPhone opened), a list's rows keep to a
    /// width that reads comfortably, in the middle. The list itself still scrolls from edge to edge.
    /// `margin` is what they have at the sides otherwise; nil is a list's usual.
    func readableWidth(_ most: CGFloat = 720, margin: CGFloat? = nil) -> some View { modifier(ReadableWidth(most: most, margin: margin)) }

    /// For a bar over a picture that fills the screen: a little off the screen's top edge where iOS has
    /// nothing there to be kept clear of, as on an iPhone on its side or one with its bars down the side.
    func offTheTopEdge() -> some View { modifier(OffTheTopEdge()) }
}

private struct OffTheTopEdge: ViewModifier {
    @State private var gap: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .padding(.top, gap)
            .onGeometryChange(for: CGFloat.self) { ReadableRoom.gap(under: $0.safeAreaInsets.top) } action: { gap = $0 }
    }
}

private struct ReadableWidth: ViewModifier {
    var most: CGFloat
    var margin: CGFloat?
    @State private var room = Room()

    /// The width between the safe area's edges, and how far those are from the list's own.
    private struct Room: Equatable {
        var width: CGFloat = 0
        var leading: CGFloat = 0
        var trailing: CGFloat = 0
    }

    func body(content: Content) -> some View {
        // A list takes the larger of its margin and the safe area at each side, not both together. With
        // iOS's bars down one side, a margin that leaves those out was lost to them there, and the cards
        // ran up to the bars with their corners cut off.
        content
            .contentMargins(.leading, ReadableRoom.margin(in: room.width, most: most, inset: room.leading) ?? margin.map { $0 + room.leading }, for: .scrollContent)
            .contentMargins(.trailing, ReadableRoom.margin(in: room.width, most: most, inset: room.trailing) ?? margin.map { $0 + room.trailing }, for: .scrollContent)
            .onGeometryChange(for: Room.self) {
                Room(width: $0.size.width, leading: $0.safeAreaInsets.leading, trailing: $0.safeAreaInsets.trailing)
            } action: { room = $0 }
    }
}

enum ReadableRoom {
    /// The margin at one side of a list whose rows are at most so wide, from the list's own edge.
    /// `inset` is the safe area at that side. Nil when there's no room to spare, and the usual one will do.
    nonisolated static func margin(in width: CGFloat, most: CGFloat, inset: CGFloat) -> CGFloat? {
        width > most + 40 ? (width - most) / 2 + inset : nil
    }

    /// How far a strip in a column that stands in the middle of a wide page runs on past what the column
    /// holds, to end at the page's own edges as it does on a narrow one. `edge` is the column's padding.
    nonisolated static func bleed(in width: CGFloat, most: CGFloat, edge: CGFloat) -> CGFloat {
        edge + max(0, (width - most) / 2)
    }

    /// How far a bar keeps from the safe area's top, when that much of the screen is kept clear already.
    nonisolated static func gap(under inset: CGFloat) -> CGFloat { max(0, 14 - inset) }
}

/// A list's switches: one that's on is filled with the accent, as a button is, where iOS would take the
/// shade of it that words have. It isn't set for the whole app: in a menu, iOS grays out what can be ticked
/// when it has a style of its own. A switch outside a list is given the color where it stands.
private struct FilledSwitch: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        Toggle(configuration).toggleStyle(.switch).tint(Theme.shared.track)
    }
}

private struct Themed: ViewModifier {
    @State private var theme = Theme.shared

    func body(content: Content) -> some View {
        content
            .tint(theme.accent)
            .preferredColorScheme(theme.mode.scheme)
            .onChange(of: theme.pick, initial: true) { paintWindows() }
            .onChange(of: theme.mode) { paintWindows() }
    }

    /// Alerts, menus and sheets take their colors from the window, not from SwiftUI's tint. The
    /// window is told light or dark as well: going back to "System" by handing SwiftUI no
    /// preference has left apps in the old look until they were opened again.
    private func paintWindows() {
        theme.tellExtensions()
        let accent = UIColor(theme.accent), style = theme.mode.style
        for scene in UIApplication.shared.connectedScenes {
            guard let scene = scene as? UIWindowScene else { continue }
            for window in scene.windows {
                window.tintColor = accent
                window.overrideUserInterfaceStyle = style
            }
        }
    }
}

/// A List whose rows are cards on the app's background. Use it wherever a List was.
struct CardList<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        List { Group { content }.listRowBackground(Theme.card).listRowSeparatorTint(Theme.line) }
            .themedList()
            .contentMargins(.top, 10, for: .scrollContent)
            .readableWidth()
    }
}

/// A Form, the same way.
struct CardForm<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        Form { Group { content }.listRowBackground(Theme.card).listRowSeparatorTint(Theme.line) }
            .themedList()
            .contentMargins(.top, 10, for: .scrollContent)
            .readableWidth()
    }
}

extension View {
    /// The filled button as a row of a list. The row itself is filled: a list cuts what stands in a row
    /// to the row's own round ends, and with it the corners of a button drawn inside.
    func filledRow(enabled: Bool) -> some View {
        buttonStyle(.plain)
            .font(.body.weight(.semibold))
            .foregroundStyle(Theme.shared.accentInk)
            .listRowBackground(Theme.shared.fill.opacity(enabled ? 1 : 0.45))
            .disabled(!enabled)
    }
}

/// A small label in the accent on its tint, the web's chip: tags, kinds, counts.
struct Chip: View {
    @Environment(\.isTicked) private var isTicked
    var text: String
    var filled = false

    var body: some View {
        let theme = Theme.shared
        Text(text)
            .foregroundStyle(filled ? theme.accentInk : theme.accent)
            .modifier(ChipGround(back: filled ? theme.fill : isTicked ? Theme.card : theme.soft))
    }
}
