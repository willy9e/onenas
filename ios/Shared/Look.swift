import SwiftUI

// How OneNAS looks, for the app and for what it draws inside other apps (its page in the share sheet).

/// How the app looks: dark or light, and one accent color. The same choices, colors and rules as
/// the web app's Appearance (app/web/src/appearance.ts and the tokens at the top of app.css), kept
/// on this iPhone as the web app keeps them in each browser.
@MainActor @Observable
final class Theme {
    /// The app's own; in an extension, as the app last said it looks.
    static let shared = Theme(defaults: SharedStore.isExtension ? SharedStore.settings : .standard)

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
        /// The same for UIKit.
        var style: UIUserInterfaceStyle {
            switch self {
            case .dark: .dark
            case .light: .light
            case .system: .unspecified
            }
        }
    }

    /// The web app's own accents, in its order. The first is the one it starts with.
    nonisolated static let accents: [(name: String, hex: UInt32)] = [
        ("Indigo", 0x4f5bd5), ("Sage", 0x3f7d6b), ("Ocean", 0x2f7fa8), ("Plum", 0x8a5a9e), ("Clay", 0xb86a4b),
        ("Rose", 0xb23a6b), ("Sand", 0x8a6a1f), ("Nord", 0x5e81ac), ("Graphite", 0x3a3a40),
    ]

    static let modeKey = "look.mode"
    static let pickKey = "look.accent"

    var mode: Mode { didSet { defaults.set(mode.rawValue, forKey: Self.modeKey) } }
    /// The color that was picked. What the app paints with is worked out from it: see `Paint`.
    var pick: UInt32 { didSet { defaults.set(Int(pick), forKey: Self.pickKey); paints = Paints(pick) } }
    /// What the picked color gives. Worked out once: every icon and button asks for it.
    private(set) var paints: Paints

    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let (mode, pick) = Self.kept(in: defaults)
        (self.mode, self.pick, paints) = (mode, pick, Paints(pick))
    }

    private static func kept(in defaults: UserDefaults) -> (Mode, UInt32) {
        (Mode(rawValue: defaults.string(forKey: modeKey) ?? "") ?? .dark,
         defaults.object(forKey: pickKey).flatMap { $0 as? Int }.map { UInt32(truncatingIfNeeded: $0) & 0xffffff } ?? accents[0].hex)
    }

    /// Leaves the look where the extensions find it: they can't read the app's own settings.
    func tellExtensions() {
        SharedStore.settings.set(mode.rawValue, forKey: Self.modeKey)
        SharedStore.settings.set(Int(pick), forKey: Self.pickKey)
    }

    /// For an extension, which iOS may keep running from one time to the next: the app may look
    /// different by now.
    func readAgain() { (mode, pick) = Self.kept(in: defaults) }

    // ---------------------------------------------------------------- the accent

    /// The colors a pick gives: what's filled with it, what's written on that, and words in it.
    struct Paint: Equatable, Sendable {
        var fill: UInt32
        var ink: UInt32
        var text: UInt32

        static let white: UInt32 = 0xffffff, black: UInt32 = 0x0d0d0f

        nonisolated init(fill: UInt32, ink: UInt32, text: UInt32) { (self.fill, self.ink, self.text) = (fill, ink, text) }

        /// The web app's accentColors (app/web/src/appearance.ts), line for line. A ready-made color is
        /// tamed, and that one is used for everything. Any other is somebody's own: it's used exactly as
        /// it is on buttons, bars and badges, and words get it too, or the nearest shade that can be read.
        nonisolated init(_ pick: UInt32, dark: Bool) {
            if Theme.accents.contains(where: { $0.hex == pick }) {
                let tamed = Theme.tame(pick, dark: dark)
                (fill, ink, text) = (tamed, dark ? Self.black : Self.white, tamed)
                return
            }
            let card = Self.parts(dark ? Theme.cardDark : Theme.cardLight), own = Self.parts(pick)
            var share = 0.0, shade = own
            // Toward white in dark and black in light, only as far as it takes to be read on a card and on
            // its own tint there
            while true {
                shade = own.map { ($0 + ((dark ? 255 : 0) - $0) * min(1, share)).rounded() }
                let tint = zip(card, shade).map { $0 + ($1 - $0) * 0.12 }
                if share >= 1 || Self.contrast(shade, tint) >= 4.5 { break }
                share += 0.02
            }
            text = shade.reduce(0) { $0 << 8 | UInt32($1) }
            // White on a white page, or black on a black one: a switch that's on couldn't be seen
            let isLost = Self.contrast(own, card) < 1.2
            (fill, ink) = isLost ? (text, Self.reads(on: shade)) : (pick, Self.reads(on: own))
        }

        /// What a switch that's on has under its knob, which iOS draws in white: the fill, or where the knob
        /// would be lost on so light a color, the first darker shade of it that the knob stands out on.
        nonisolated var track: UInt32 {
            let own = Self.parts(fill), knob = Self.parts(Self.white)
            var share = 0.0, shade = own
            // 1.9: a little less than the ready-made colors have, which stay as they are
            while Self.contrast(shade, knob) < 1.9 {
                share += 0.02
                shade = own.map { ($0 * (1 - share)).rounded() }
            }
            return shade.reduce(0) { $0 << 8 | UInt32($1) }
        }

        /// White or near-black, whichever reads better on the color.
        private nonisolated static func reads(on color: [Double]) -> UInt32 {
            contrast(color, parts(white)) >= contrast(color, parts(black)) ? white : black
        }

        private nonisolated static func parts(_ hex: UInt32) -> [Double] { [16, 8, 0].map { Double(hex >> $0 & 255) } }

        /// How well one color reads on another, from 1 to 21, as the web's accessibility rules count it.
        private nonisolated static func contrast(_ a: [Double], _ b: [Double]) -> Double {
            func light(_ color: [Double]) -> Double {
                zip([0.2126, 0.7152, 0.0722], color).reduce(0) { all, one in
                    let c = one.1 / 255
                    return all + one.0 * (c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4))
                }
            }
            let x = light(a), y = light(b)
            return (max(x, y) + 0.05) / (min(x, y) + 0.05)
        }
    }

    struct Paints: Equatable, Sendable {
        var light: Paint, dark: Paint

        nonisolated init(_ pick: UInt32) { (light, dark) = (Paint(pick, dark: false), Paint(pick, dark: true)) }

        /// As the web app of a NAS before 0.23.18 has it: every color is tamed, also somebody's own.
        nonisolated init(tamed pick: UInt32) {
            let light = Theme.tame(pick, dark: false), dark = Theme.tame(pick, dark: true)
            self.light = Paint(fill: light, ink: Paint.white, text: light)
            self.dark = Paint(fill: dark, ink: Paint.black, text: dark)
        }
    }

    /// The accent for words and symbols, right for whichever of dark and light is showing.
    var accent: Color { Color(light: paints.light.text, dark: paints.dark.text) }
    /// The accent for what's filled with it: buttons, bars and badges. A color of the person's own is that
    /// very color here.
    var fill: Color { Color(light: paints.light.fill, dark: paints.dark.fill) }
    /// The accent on a switch that's on: `fill`, but never so light that the white knob is lost on it.
    var track: Color { Color(light: paints.light.track, dark: paints.dark.track) }
    /// What reads on top of `fill`.
    var accentInk: Color { Color(light: paints.light.ink, dark: paints.dark.ink) }
    /// The squid's three arms on the accent, left to right: see `arms(on:deep:)`.
    var arms: [Color] {
        func arms(_ paint: Paint) -> [UInt32] { Self.arms(on: paint.fill, deep: paint.ink != Paint.white) }
        return zip(arms(paints.light), arms(paints.dark)).map { Color(light: $0, dark: $1) }
    }
    /// The accent, faint, on a card: selected rows and badges. The web app's --soft.
    var soft: Color { tint(0.12) }
    /// Fainter still, for chips. The web app's --chip.
    var chip: Color { tint(0.08) }

    /// The accent under words that iOS itself draws in white, on a swiped row: the darker one of the
    /// light look, in both looks.
    var underWhite: Color { Color(hex: paints.light.text) }

    private func tint(_ share: Double) -> Color {
        Color(light: Self.mix(paints.light.text, into: Self.cardLight, share: share),
              dark: Self.mix(paints.dark.text, into: Self.cardDark, share: share))
    }

    // ---------------------------------------------------------------- the fixed colors

    nonisolated static let cardLight: UInt32 = 0xffffff
    nonisolated static let cardDark: UInt32 = 0x19181d

    /// One of the colors that are the same whatever the accent is: in light, in dark, and stronger for
    /// somebody who has turned on Increase Contrast.
    struct Base: Sendable {
        var light: UInt32, dark: UInt32
        var strongLight: UInt32?, strongDark: UInt32?

        nonisolated init(_ light: UInt32, _ dark: UInt32, strong: (light: UInt32, dark: UInt32)? = nil) {
            (self.light, self.dark, strongLight, strongDark) = (light, dark, strong?.light, strong?.dark)
        }

        var color: Color { Color(light: light, dark: dark, strongLight: strongLight, strongDark: strongDark) }
    }

    /// The web app's, by the names it has for them at the top of app.css.
    nonisolated static let bases = (
        bg: Base(0xecebee, 0x09090b),
        card: Base(cardLight, cardDark),
        ink: Base(0x18171c, 0xeeedf1),
        muted: Base(0x68666f, 0x94929c, strong: (0x4c4a53, 0xb8b6c0)),
        line: Base(0xe6e4e9, 0x2a282f, strong: (0x66646c, 0x86848d)),
        field: Base(0xf4f3f6, 0x222126, strong: (0xe2e0e6, 0x35333b))
    )

    /// Behind everything.
    static let bg = bases.bg.color
    /// Cards and list rows.
    static let card = bases.card.color
    static let ink = bases.ink.color
    static let muted = bases.muted.color
    /// Hairlines and card edges.
    static let line = bases.line.color
    /// Fields and wells set into a card.
    static let field = bases.field.color
    static let warn = Color(light: 0xb4432a, dark: 0xf08a6c)

    // How something is doing, where a page has to say so (a drive, a backup, a check): the web's
    // --st-good, --st-warning, --st-serious and --st-critical, the same in light and dark.
    static let good = Color(hex: 0x0aac23)
    static let caution = Color(hex: 0xfbb315)
    static let serious = Color(hex: 0xf18a59)
    static let critical = Color(hex: 0xdc3c3d)

    // ---------------------------------------------------------------- the web app's rule for accents

    /// How round a card's corners are: the web's.
    nonisolated static let corner: CGFloat = 20

    /// What the ready-made colors go through: this keeps a color's hue, sets its lightness for the mode
    /// and caps its strength (in OKLCH), stepping the strength down until the result is a real screen
    /// color. So each reads as calm, in dark and in light. Line for line the web app's tameAccent.
    nonisolated static func tame(_ hex: UInt32, dark: Bool) -> UInt32 {
        let (strength, hue) = strengthAndHue(of: hex)
        return screen(lightness: dark ? 0.78 : 0.5, strength: min(strength, 0.12), hue: hue)
    }

    /// The colors of the squid's three arms on a tile of `fill`: the tile's own hue for the middle arm
    /// and the hues 55 degrees to either side of it for the other two, light on a tile that takes white
    /// and deep on one that takes black. A gray tile gives near-gray arms. The web app's --arm1, --arm2
    /// and --arm3 (app.css), which a browser works out for itself.
    nonisolated static func arms(on fill: UInt32, deep: Bool) -> [UInt32] {
        let (strength, hue) = strengthAndHue(of: fill)
        return [-55.0, 0, 55].map {
            screen(lightness: deep ? 0.52 : 0.86, strength: min(strength * (deep ? 6 : 4), deep ? 0.17 : 0.12),
                   hue: hue + $0 * .pi / 180)
        }
    }

    /// How strong a color is and its hue (in radians), in OKLCH.
    private nonisolated static func strengthAndHue(of hex: UInt32) -> (Double, Double) {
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
        return (hypot(A, B), atan2(B, A))
    }

    /// The screen color of that lightness and hue, its strength stepped down until there is one.
    private nonisolated static func screen(lightness L: Double, strength: Double, hue: Double) -> UInt32 {
        var C = strength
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

// MARK: - Pieces both draw with

extension View {
    /// A card: the web app's rounded panel with a hairline edge.
    func card(padding: CGFloat = 16) -> some View {
        self.padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.corner, style: .continuous).strokeBorder(Theme.line.opacity(0.7)))
    }
}

/// The shape of the buttons: the web's, round at both ends. Words that take several lines, in very large
/// type, keep clear of the corners: they're no rounder than on a button of one line.
private let buttonShape = RoundedRectangle(cornerRadius: 22, style: .continuous)

/// The filled button: the accent, with what reads on it, as on the web.
struct PrimaryButton: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    @Environment(\.controlSize) private var controlSize
    /// The plain button's too: they often stand side by side.
    @ScaledMetric(relativeTo: .body) private var height = 40.0
    @ScaledMetric(relativeTo: .footnote) private var smallHeight = 30.0

    func makeBody(configuration: Configuration) -> some View {
        let small = controlSize == .small || controlSize == .mini
        configuration.label
            .labelStyle(OnButton(small: small))
            .font((small ? Font.footnote : .body).weight(.semibold))
            .multilineTextAlignment(.center)
            .padding(.horizontal, small ? 12 : 16)
            .padding(.vertical, small ? 5 : 8)
            .frame(minHeight: small ? smallHeight : height)
            .foregroundStyle(Theme.shared.accentInk)
            .background(Theme.shared.fill, in: buttonShape)
            .contentShape(Rectangle().inset(by: small ? -7 : -2))
            .opacity(enabled ? (configuration.isPressed ? 0.8 : 1) : 0.45)
    }
}

extension ButtonStyle where Self == PrimaryButton {
    static var primary: PrimaryButton { PrimaryButton() }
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
            .labelStyle(OnButton(small: small))
            .font((small ? Font.footnote : .subheadline).weight(.medium))
            .multilineTextAlignment(.center)
            .padding(.horizontal, small ? 10 : 14)
            .padding(.vertical, small ? 5 : 8)
            .frame(minHeight: small ? smallHeight : height)
            .foregroundStyle(Theme.ink)
            .background(Theme.card, in: buttonShape)
            .overlay(buttonShape.strokeBorder(Theme.line))
            .contentShape(Rectangle().inset(by: small ? -7 : -2))
            .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.45)
    }
}

/// A symbol and its words on a button, side by side. Left to itself a list lays them out as one of its
/// rows, with a column for the symbol, and in a button that's only as wide as it needs to be nothing is
/// left for the words.
private struct OnButton: LabelStyle {
    var small: Bool
    @ScaledMetric(relativeTo: .footnote) private var gap = 6.0

    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: small ? gap : gap + 1) {
            configuration.icon.accessibilityHidden(true)
            configuration.title
        }
    }
}

extension ButtonStyle where Self == QuietButton {
    static var quiet: QuietButton { QuietButton() }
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
                // The least there is still shows; none at all doesn't
                Capsule().fill(warns && share > 0.9 ? Theme.warn : Theme.shared.fill)
                    .frame(width: share > 0 ? max(6, box.size.width * min(1, share)) : 0)
            }
        }
        .frame(height: 6)
        .accessibilityHidden(true)
    }
}

enum Words {
    /// The same words with their spaces unbreakable, so a line that wraps never leaves a number at
    /// the end of one line and its unit at the start of the next.
    static func unbroken(_ words: String) -> String { words.replacingOccurrences(of: " ", with: "\u{00A0}") }

    /// A size the way the web app writes it, so a file or a disk reads the same in both: in steps
    /// of 1024, one decimal from KB up.
    static func size(_ bytes: Int64?) -> String? {
        guard let bytes else { return nil }
        let units = ["B", "KB", "MB", "GB", "TB"]
        var amount = Double(max(0, bytes)), unit = 0
        while amount >= 1024, unit < units.count - 1 {
            amount /= 1024
            unit += 1
        }
        guard unit > 0 else { return unbroken("\(Int(amount)) B") }
        // A half goes up, as the web's toFixed sends it: 1,280 bytes is "1.3 KB" in both
        let tenths = Int((amount * 10).rounded())
        return unbroken("\(tenths / 10).\(tenths % 10) " + units[unit])
    }
}

// MARK: - The mark

/// The squid on its tile, as the web app draws it beside its name: the tile in the accent, the squid
/// in what reads on the accent, and its three arms fading from the squid into colors made from the
/// accent. The shapes are app/onenas/static/brand/mark.svg, number for number.
struct Mark: View {
    var size: CGFloat = 28

    var body: some View {
        let theme = Theme.shared
        let unit = size / 512, arms = theme.arms
        ZStack {
            RoundedRectangle(cornerRadius: size * 15 / 56, style: .continuous).fill(theme.fill)
            ForEach(0..<3, id: \.self) { arm in
                MarkArm(arm: arm)
                    .stroke(LinearGradient(colors: [theme.accentInk, arms[arm]],
                                           startPoint: UnitPoint(x: 0.5, y: 296.0 / 512),
                                           endPoint: UnitPoint(x: 0.5, y: MarkArm.full[arm] / 512)),
                            style: StrokeStyle(lineWidth: 26 * unit, lineCap: .round))
                MarkArm(arm: arm, tip: true).fill(arms[arm])
            }
            MarkBody().fill(theme.accentInk)
            MarkEyes().fill(theme.fill)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// From the drawing's 512-unit square, which is the tile, to a view the size of the tile.
    nonisolated static func place(in rect: CGRect) -> CGAffineTransform {
        CGAffineTransform(scaleX: rect.width / 512, y: rect.height / 512)
            .concatenating(CGAffineTransform(translationX: rect.minX, y: rect.minY))
    }
}

/// One arm, left to right: the line, or the dot it ends in.
private struct MarkArm: Shape {
    var arm: Int
    var tip = false

    /// How far down each arm has reached its own color.
    static let full: [CGFloat] = [400, 430, 415]

    func path(in rect: CGRect) -> Path {
        // Where the arm leaves the head, the lane it bends out to, and where it ends.
        let from: CGFloat = [222, 256, 290][arm], lane: CGFloat = [154, 256, 358][arm], end: CGFloat = [410, 452, 432][arm]
        var p = Path()
        if tip {
            p.addEllipse(in: CGRect(x: lane - 25, y: end - 25, width: 50, height: 50))
        } else {
            p.move(to: CGPoint(x: from, y: 280))
            if lane != from {
                p.addArc(tangent1End: CGPoint(x: from, y: 338), tangent2End: CGPoint(x: (from + lane) / 2, y: 338), radius: 34)
                p.addArc(tangent1End: CGPoint(x: lane, y: 338), tangent2End: CGPoint(x: lane, y: 372), radius: 34)
            }
            p.addLine(to: CGPoint(x: lane, y: end))
        }
        return p.applying(Mark.place(in: rect))
    }
}

private struct MarkBody: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: 256, y: 38))
        p.addCurve(to: CGPoint(x: 344, y: 158), control1: CGPoint(x: 290, y: 68), control2: CGPoint(x: 340, y: 118))
        p.addCurve(to: CGPoint(x: 308, y: 182), control1: CGPoint(x: 345, y: 172), control2: CGPoint(x: 330, y: 180))
        p.addLine(to: CGPoint(x: 308, y: 250))
        p.addCurve(to: CGPoint(x: 256, y: 304), control1: CGPoint(x: 308, y: 286), control2: CGPoint(x: 286, y: 304))
        p.addCurve(to: CGPoint(x: 204, y: 250), control1: CGPoint(x: 226, y: 304), control2: CGPoint(x: 204, y: 286))
        p.addLine(to: CGPoint(x: 204, y: 182))
        p.addCurve(to: CGPoint(x: 168, y: 158), control1: CGPoint(x: 182, y: 180), control2: CGPoint(x: 167, y: 172))
        p.addCurve(to: CGPoint(x: 256, y: 38), control1: CGPoint(x: 172, y: 118), control2: CGPoint(x: 222, y: 68))
        p.closeSubpath()
        return p.applying(Mark.place(in: rect))
    }
}

private struct MarkEyes: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        for x in [229.0, 283] {
            p.addEllipse(in: CGRect(x: x - 15, y: 258 - 15, width: 30, height: 30))
        }
        return p.applying(Mark.place(in: rect))
    }
}
