import SwiftUI

// MARK: - The pieces every screen is built from

extension View {
    /// The app's colors on the whole window: dark or light as chosen, and the accent on every control.
    func themed() -> some View { modifier(Themed()) }

    /// A List or Form on the app's own background, with rows the color of cards.
    func themedList() -> some View {
        scrollContentBackground(.hidden).background(Theme.bg.ignoresSafeArea())
    }

    /// With room to spare (an iPhone on its side, a folding iPhone opened), a list's rows keep to a
    /// width that reads comfortably, in the middle. The list itself still scrolls from edge to edge.
    func readableWidth(_ most: CGFloat = 720) -> some View { modifier(ReadableWidth(most: most)) }
}

private struct ReadableWidth: ViewModifier {
    var most: CGFloat
    @State private var width: CGFloat = 0

    func body(content: Content) -> some View {
        content
            // nil leaves the list its usual margins
            .contentMargins(.horizontal, width > most + 40 ? (width - most) / 2 : nil, for: .scrollContent)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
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
            .listRowBackground(Theme.shared.accent.opacity(enabled ? 1 : 0.45))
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
            .modifier(ChipGround(back: filled ? theme.accent : isTicked ? Theme.card : theme.soft))
    }
}
