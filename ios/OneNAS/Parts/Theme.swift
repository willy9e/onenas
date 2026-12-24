import SwiftUI

/// How the app looks: dark or light, and one accent color. The same choices, colors and rules as
/// the web app's Appearance (app/web/src/appearance.ts and the tokens at the top of app.css), kept
/// on this iPhone as the web app keeps them in each browser.
@MainActor @Observable
final class Theme {
    static let shared = Theme()

    enum Mode: String, CaseIterable, Identifiable {
        case light, dark, system

        var id: String { rawValue }
        var title: String {
            switch self {
            case .dark: "Dark"
            case .light: "Light"
            case .system: "System"
            }
        }
        /// What to ask SwiftUI for; nil follows the iPhone.
        var scheme: ColorScheme? {
            switch self {
            case .dark: .dark
            case .light: .light
            case .system: nil
            }
        }
    }

    /// The web app's own accents, in its order. The first is the one it starts with.
    static let accents: [(name: String, hex: UInt32)] = [
        ("Indigo", 0x4f5bd5), ("Sage", 0x3f7d6b), ("Ocean", 0x2f7fa8), ("Plum", 0x8a5a9e), ("Clay", 0xb86a4b),
        ("Rose", 0xb23a6b), ("Sand", 0x8a6a1f), ("Nord", 0x5e81ac), ("Graphite", 0x3a3a40),
    ]

    static let modeKey = "look.mode"
    static let pickKey = "look.accent"

    var mode: Mode { didSet { defaults.set(mode.rawValue, forKey: Self.modeKey) } }
    /// The color that was picked. What the app paints with is this color tamed: see `tame`.
    var pick: UInt32 { didSet { defaults.set(Int(pick), forKey: Self.pickKey) } }

    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        mode = Mode(rawValue: defaults.string(forKey: Self.modeKey) ?? "") ?? .dark
        pick = defaults.object(forKey: Self.pickKey).flatMap { $0 as? Int }.map { UInt32(truncatingIfNeeded: $0) & 0xffffff } ?? Self.accents[0].hex
    }

    // ---------------------------------------------------------------- the accent

    /// The accent, right for whichever of dark and light is showing.
    var accent: Color { Color(light: Self.tame(pick, dark: false), dark: Self.tame(pick, dark: true)) }
    /// What reads on top of the accent: near-black in dark, white in light.
    var accentInk: Color { Color(light: 0xffffff, dark: 0x0d0d0f) }
    /// The accent, faint, on a card: selected rows and badges. The web app's --soft.
    var soft: Color { tint(0.12) }
    /// Fainter still, for chips. The web app's --chip.
    var chip: Color { tint(0.08) }

    /// The accent under words that iOS itself draws in white, on a swiped row: the darker one of the
    /// light look, in both looks.
    var underWhite: Color { Color(hex: Self.tame(pick, dark: false)) }

    private func tint(_ share: Double) -> Color {
        Color(light: Self.mix(Self.tame(pick, dark: false), into: Self.cardLight, share: share),
              dark: Self.mix(Self.tame(pick, dark: true), into: Self.cardDark, share: share))
    }

    var isPreset: Bool { Self.accents.contains { $0.hex == pick } }

    // ---------------------------------------------------------------- the fixed colors

    static let cardLight: UInt32 = 0xffffff
    static let cardDark: UInt32 = 0x161619

    /// Behind everything.
    static let bg = Color(light: 0xf4f4f2, dark: 0x0d0d0f)
    /// Cards and list rows.
    static let card = Color(light: cardLight, dark: cardDark)
    static let ink = Color(light: 0x18181b, dark: 0xededf0)
    static let muted = Color(light: 0x6b6b73, dark: 0x8e8e98, strongLight: 0x4e4e55, strongDark: 0xb4b4bd)
    /// Hairlines and card edges.
    static let line = Color(light: 0xe6e6e3, dark: 0x27272c, strongLight: 0x666663, strongDark: 0x848489)
    /// Fields and wells set into a card.
    static let field = Color(light: 0xf4f4f2, dark: 0x1f1f23, strongLight: 0xe4e4e0, strongDark: 0x323238)
    static let warn = Color(light: 0xb4432a, dark: 0xf08a6c)

    // How something is doing, where a page has to say so (a drive, a backup, a check): the web's
    // --st-good, --st-warning, --st-serious and --st-critical, the same in light and dark.
    static let good = Color(hex: 0x0aac23)
    static let caution = Color(hex: 0xfbb315)
    static let serious = Color(hex: 0xf18a59)
    static let critical = Color(hex: 0xdc3c3d)

    // ---------------------------------------------------------------- the web app's rule for accents

    /// Any color works as an accent: this keeps its hue, sets its lightness for the mode and caps
    /// its strength (in OKLCH), stepping the strength down until the result is a real screen color.
    /// So a loud pick still reads as calm, in dark and in light. Line for line the web app's tameAccent.
    nonisolated static func tame(_ hex: UInt32, dark: Bool) -> UInt32 {
        func linear(_ byte: UInt32) -> Double {
            let c = Double(byte & 255) / 255
            return c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4)
        }
        let r = linear(hex >> 16), g = linear(hex >> 8), b = linear(hex)
        let l = cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
        let m = cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
        let s = cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
        let A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
        let B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
        let L = dark ? 0.78 : 0.5, hue = atan2(B, A)
        var C = min(hypot(A, B), 0.12)
        while true {
            let a = C * cos(hue), bb = C * sin(hue)
            let l3 = cube(L + 0.3963377774 * a + 0.2158037573 * bb)
            let m3 = cube(L - 0.1055613458 * a - 0.0638541728 * bb)
            let s3 = cube(L - 0.0894841775 * a - 1.2914855480 * bb)
            let rgb = [4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3,
                       -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
                       -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3]
            if C <= 0.004 || rgb.allSatisfy({ $0 >= -1e-4 && $0 <= 1.0001 }) {
                return rgb.reduce(UInt32(0)) { all, v in
                    let c = min(1, max(0, v))
                    let screen = c <= 0.0031308 ? 12.92 * c : 1.055 * pow(c, 1 / 2.4) - 0.055
                    return all << 8 | UInt32((screen * 255).rounded())
                }
            }
            C -= 0.004
        }
    }

    private nonisolated static func cube(_ x: Double) -> Double { x * x * x }

    /// `share` of one color laid over another, as CSS color-mix(in srgb) does it.
    nonisolated static func mix(_ top: UInt32, into under: UInt32, share: Double) -> UInt32 {
        func channel(_ shift: UInt32) -> UInt32 {
            let t = Double(top >> shift & 255), u = Double(under >> shift & 255)
            return UInt32((t * share + u * (1 - share)).rounded()) << shift
        }
        return channel(16) | channel(8) | channel(0)
    }

    nonisolated static func hex(_ value: UInt32) -> String { String(format: "#%06X", value & 0xffffff) }
}

extension Color {
    /// 0xRRGGBB.
    init(hex: UInt32) {
        self.init(.sRGB, red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255)
    }

    /// One color for light and another for dark; it follows whichever is showing. The strong ones
    /// are for somebody who has turned on Increase Contrast.
    init(light: UInt32, dark: UInt32, strongLight: UInt32? = nil, strongDark: UInt32? = nil) {
        self.init(uiColor: UIColor {
            let strong = $0.accessibilityContrast == .high
            return $0.userInterfaceStyle == .dark ? UIColor(hex: strong ? strongDark ?? dark : dark)
                                                  : UIColor(hex: strong ? strongLight ?? light : light)
        })
    }

    /// 0xRRGGBB of this color as it is right now (for the color picker).
    var hex: UInt32 {
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        UIColor(self).getRed(&r, green: &g, blue: &b, alpha: &a)
        func byte(_ v: CGFloat) -> UInt32 { UInt32((min(1, max(0, v)) * 255).rounded()) }
        return byte(r) << 16 | byte(g) << 8 | byte(b)
    }
}

extension UIColor {
    convenience init(hex: UInt32) {
        self.init(red: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255, blue: CGFloat(hex & 255) / 255, alpha: 1)
    }
}

// MARK: - The pieces every screen is built from

extension View {
    /// The app's colors on the whole window: dark or light as chosen, and the accent on every control.
    func themed() -> some View { modifier(Themed()) }

    /// A card: the web app's rounded panel with a hairline edge.
    func card(padding: CGFloat = 16) -> some View {
        self.padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Theme.line.opacity(0.7)))
    }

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
        let accent = UIColor(theme.accent)
        let style: UIUserInterfaceStyle = switch theme.mode {
        case .dark: .dark
        case .light: .light
        case .system: .unspecified
        }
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

/// The filled button: the accent, with what reads on it (white in light, near-black in dark, as on the web).
struct PrimaryButton: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    /// The plain button's too: they often stand side by side.
    @ScaledMetric(relativeTo: .body) private var height = 40.0

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.body.weight(.semibold))
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .frame(minHeight: height)
            .foregroundStyle(Theme.shared.accentInk)
            .background(Theme.shared.accent, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .contentShape(Rectangle().inset(by: -2))
            .opacity(enabled ? (configuration.isPressed ? 0.8 : 1) : 0.45)
    }
}

extension ButtonStyle where Self == PrimaryButton {
    static var primary: PrimaryButton { PrimaryButton() }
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

/// The plain button beside the filled one: the web's default button, a hairline edge on a card's
/// color. With `.controlSize(.small)` it's the web's small one, for the end of a row.
struct QuietButton: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    @Environment(\.controlSize) private var controlSize
    @ScaledMetric(relativeTo: .body) private var height = 40.0
    @ScaledMetric(relativeTo: .footnote) private var smallHeight = 30.0

    func makeBody(configuration: Configuration) -> some View {
        let small = controlSize == .small || controlSize == .mini
        configuration.label
            .font((small ? Font.footnote : .subheadline).weight(.medium))
            .padding(.horizontal, small ? 10 : 14)
            .padding(.vertical, small ? 5 : 8)
            .frame(minHeight: small ? smallHeight : height)
            .foregroundStyle(Theme.ink)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Theme.line))
            .contentShape(Rectangle().inset(by: small ? -7 : -2))
            .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.45)
    }
}

extension ButtonStyle where Self == QuietButton {
    static var quiet: QuietButton { QuietButton() }
}

/// A small label in the accent on its tint, the web's chip: tags, kinds, counts.
struct Chip: View {
    var text: String
    var filled = false

    var body: some View {
        let theme = Theme.shared
        Text(text)
            .font(.caption.weight(.medium))
            .lineLimit(1)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .foregroundStyle(filled ? theme.accentInk : theme.accent)
            .background(filled ? theme.accent : theme.soft, in: Capsule())
    }
}

// MARK: - The mark

/// The squid on its tile, as the web app draws it beside its name: the tile in the accent, the squid
/// in what reads on the accent. The shapes are app/onenas/static/brand/mark.svg, number for number.
struct Mark: View {
    var size: CGFloat = 28

    var body: some View {
        let theme = Theme.shared
        let unit = size / 56
        ZStack {
            RoundedRectangle(cornerRadius: 15 * unit, style: .continuous).fill(theme.accent)
            MarkArms().stroke(theme.accentInk, style: StrokeStyle(lineWidth: 4.2 * 0.93 * unit, lineCap: .round))
            MarkBody().fill(theme.accentInk)
            MarkBody().stroke(theme.accentInk, style: StrokeStyle(lineWidth: 1.4 * 0.93 * unit, lineJoin: .round))
            MarkEyes().fill(theme.accent)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// From the drawing's 64-unit square, where the tile runs from 4 to 60, to a view the size of the tile.
    nonisolated static func place(in rect: CGRect) -> CGAffineTransform {
        CGAffineTransform(translationX: -33.4, y: -32)
            .concatenating(CGAffineTransform(scaleX: 0.93, y: 0.93))
            .concatenating(CGAffineTransform(translationX: 32 - 4, y: 32 - 4))
            .concatenating(CGAffineTransform(scaleX: rect.width / 56, y: rect.height / 56))
            .concatenating(CGAffineTransform(translationX: rect.minX, y: rect.minY))
    }
}

private struct MarkArms: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: 14, y: 20))
        p.addCurve(to: CGPoint(x: 33, y: 32), control1: CGPoint(x: 22, y: 20), control2: CGPoint(x: 24, y: 32))
        p.move(to: CGPoint(x: 13, y: 32))
        p.addLine(to: CGPoint(x: 33, y: 32))
        p.move(to: CGPoint(x: 14, y: 44))
        p.addCurve(to: CGPoint(x: 33, y: 32), control1: CGPoint(x: 22, y: 44), control2: CGPoint(x: 24, y: 32))
        return p.applying(Mark.place(in: rect))
    }
}

private struct MarkBody: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: 32, y: 32))
        p.addCurve(to: CGPoint(x: 40.2, y: 24.4), control1: CGPoint(x: 32, y: 27.2), control2: CGPoint(x: 35.6, y: 24.4))
        p.addCurve(to: CGPoint(x: 55.5, y: 32), control1: CGPoint(x: 45.4, y: 24.4), control2: CGPoint(x: 51.2, y: 27.8))
        p.addCurve(to: CGPoint(x: 40.2, y: 39.6), control1: CGPoint(x: 51.2, y: 36.2), control2: CGPoint(x: 45.4, y: 39.6))
        p.addCurve(to: CGPoint(x: 32, y: 32), control1: CGPoint(x: 35.6, y: 39.6), control2: CGPoint(x: 32, y: 36.8))
        p.closeSubpath()
        p.move(to: CGPoint(x: 45, y: 25.6))
        p.addLine(to: CGPoint(x: 48.6, y: 20.2))
        p.addCurve(to: CGPoint(x: 55.5, y: 32), control1: CGPoint(x: 51.4, y: 23), control2: CGPoint(x: 53.6, y: 27.2))
        p.closeSubpath()
        p.move(to: CGPoint(x: 45, y: 38.4))
        p.addLine(to: CGPoint(x: 48.6, y: 43.8))
        p.addCurve(to: CGPoint(x: 55.5, y: 32), control1: CGPoint(x: 51.4, y: 41), control2: CGPoint(x: 53.6, y: 36.8))
        p.closeSubpath()
        return p.applying(Mark.place(in: rect))
    }
}

private struct MarkEyes: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        for y in [28.9, 35.1] {
            p.addEllipse(in: CGRect(x: 38.2 - 1.55, y: y - 1.55, width: 3.1, height: 3.1))
        }
        return p.applying(Mark.place(in: rect))
    }
}
