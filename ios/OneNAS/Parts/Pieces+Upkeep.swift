import SwiftUI

// What the pages that look after the NAS (Review, Trash, Tasks, Status, Activity) are built from,
// on top of Pieces.swift. They share one name so none can collide with another page's own pieces.

/// The pieces the upkeep pages share, and the web app's small rules for words: how many, how long,
/// how long ago.
enum Upkeep {
    // ---------------------------------------------------------------- words

    /// "1 file", "1,204 files"
    static func count(_ n: Int, _ one: String, _ many: String) -> String {
        "\(n.formatted()) \(n == 1 ? one : many)"
    }

    /// A file's name, from its path.
    static func name(_ path: String) -> String { (path as NSString).lastPathComponent }

    /// The folder a path is in; "" at the top.
    static func folder(_ path: String) -> String { (path as NSString).deletingLastPathComponent }

    /// A folder as it's named in a line about a file: the top of the NAS has no name of its own.
    static func place(_ folder: String) -> String { folder.isEmpty ? "Top folder" : folder }

    /// A file's ending with its dot, as OneNAS sends it (".pdf"), for a file known only by its path.
    static func ending(_ path: String) -> String? {
        let ext = (path as NSString).pathExtension.lowercased()
        return ext.isEmpty ? nil : "." + ext
    }

    /// A share as the web app writes it: one decimal under 10 ("2.5%"), none from there ("42%").
    static func percent(_ share: Double) -> String {
        if share >= 10 { return "\(Int(share.rounded()))%" }
        let one = String(format: "%.1f", share)
        return (one.hasSuffix(".0") ? String(one.dropLast(2)) : one) + "%"
    }

    /// "about 4 minutes": how long something has left, as roughly as the web app says it.
    static func howLong(_ seconds: Int) -> String {
        let s = Double(seconds)
        switch seconds {
        case ..<90: return "about a minute"
        case ..<5400: return "about \(Int((s / 60).rounded())) minutes"
        case ..<172_800: return "about \(Int((s / 3600).rounded())) hours"
        default: return "about \(Int((s / 86_400).rounded())) days"
        }
    }

    /// "5 min ago", "3 h ago", "2 days ago"
    static func ago(_ date: Date, now: Date = .now) -> String {
        let s = now.timeIntervalSince(date)
        if s < 3600 { return "\(max(1, Int((s / 60).rounded()))) min ago" }
        if s < 86_400 { return "\(Int((s / 3600).rounded())) h ago" }
        let days = Int((s / 86_400).rounded())
        return days == 1 ? "1 day ago" : "\(days) days ago"
    }

    /// How long something has been up: "5 min", "3 h", "12 days".
    static func upFor(_ seconds: Int) -> String {
        let s = Double(seconds)
        if seconds < 3600 { return "\(max(1, Int((s / 60).rounded()))) min" }
        if seconds < 172_800 { return "\(Int((s / 3600).rounded())) h" }
        return "\(Int((s / 86_400).rounded())) days"
    }

    /// A moment where OneNAS sends one as plain text: a full timestamp, or a backup's "2026-03-14T03:00".
    /// Nil for anything else, so a note that isn't a moment is simply not shown as one.
    static func moment(_ text: String?) -> Date? {
        guard let text, text.count >= 10 else { return nil }
        if text.count == 16 {
            let short = DateFormatter()
            short.locale = Locale(identifier: "en_US_POSIX")
            short.dateFormat = "yyyy-MM-dd'T'HH:mm"
            if let date = short.date(from: text) { return date }
        }
        return Dates.parse(text)
    }

    /// A day in the middle of a line: "today", "yesterday", "Dec 3".
    static func day(_ date: Date?) -> String? {
        guard let words = Words.day(date) else { return nil }
        return words == "Today" || words == "Yesterday" ? words.lowercased() : words
    }

    /// A day and a time, as the web app writes a moment: "Today 3:04 PM", "Dec 3 3:04 PM".
    /// `inLine` is for the middle of a line: "today 3:04 PM".
    static func dayTime(_ date: Date?, inLine: Bool = false) -> String? {
        guard let date, let words = inLine ? day(date) : Words.day(date) else { return nil }
        return "\(words) \(date.asTime)"
    }

    /// The SF Symbol for one of the web app's icon names, which the NAS sends with a task or a check.
    static func icon(_ name: String) -> String {
        switch name {
        case "repeat": "arrow.triangle.2.circlepath"
        case "cloud": "icloud"
        case "folder": "folder"
        case "file": "doc.text"
        case "ask": "sparkles"
        case "camera": "camera"
        case "bell": "bell"
        case "search": "magnifyingglass"
        case "users": "person.2"
        case "photo": "photo"
        case "eye": "eye"
        case "similar": "square.on.square"
        case "film": "film"
        case "wand": "wand.and.stars"
        case "shield": "checkmark.shield"
        case "music": "music.note"
        case "history": "clock.arrow.circlepath"
        case "upload": "square.and.arrow.up"
        case "chart": "chart.bar"
        case "more": "ellipsis"
        case "status": "waveform.path.ecg"
        case "tasks": "gearshape.2"
        case "box": "shippingbox"
        case "drive": "internaldrive"
        case "mail": "envelope"
        case "pen": "pencil"
        default: "gearshape"
        }
    }

    /// The web app's name for a kind of file, where it counts them: "PDFs", "Code & config".
    static func kind(_ kind: String?) -> String {
        guard let kind, !kind.isEmpty else { return "(none)" }
        return Kind.name(kind)
    }

    // ---------------------------------------------------------------- how something is doing

    /// How something is doing, on the web app's four steps. It's said with a mark in the step's
    /// color and words beside it: the color never has to carry the words.
    enum Standing: Sendable, Equatable {
        case good, caution, serious, critical
        /// Not known, or not a thing that goes well or badly.
        case unknown

        @MainActor var color: Color {
            switch self {
            case .good: Theme.good
            case .caution: Theme.caution
            case .serious: Theme.serious
            case .critical: Theme.critical
            case .unknown: Theme.muted
            }
        }

        var icon: String {
            switch self {
            case .good: "checkmark.circle.fill"
            case .caution: "exclamationmark.circle.fill"
            case .serious: "exclamationmark.triangle.fill"
            case .critical: "xmark.octagon.fill"
            case .unknown: "minus.circle"
            }
        }
    }
}

// MARK: - Laying a page out

extension Upkeep {
    /// A page of cards that scrolls: the app's margins, and no wider than reads well on a wide screen.
    struct Scroll<Content: View>: View {
        /// The widest the cards go. The page itself still scrolls from edge to edge.
        var most: CGFloat = 1180
        @ViewBuilder var content: Content

        var body: some View {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) { content }
                    .padding(.horizontal, 16)
                    .padding(.top, 4)
                    .padding(.bottom, 28)
                    .frame(maxWidth: most)
                    .frame(maxWidth: .infinity)
            }
        }
    }

    /// Rows on one card with hairlines between them, made as they scroll into view: for a list
    /// that can be long.
    struct Rows<Item: Identifiable, Row: View>: View {
        var items: [Item]
        /// Where the hairlines start: past a thumbnail, so they run under the words.
        var inset: CGFloat = 0
        @ViewBuilder var row: (Item) -> Row

        var body: some View {
            LazyVStack(spacing: 0) {
                ForEach(items) { item in
                    if item.id != items.first?.id { CardDivider(inset: inset) }
                    row(item)
                }
            }
            .card(padding: 0)
        }
    }

    /// Rows inside a card that has a name, with hairlines between them as the web app's Home cards
    /// have. Each view given is a row. `leading` draws a hairline above the first row too, for
    /// rows that come after something else on the card.
    struct Lines<Content: View>: View {
        var leading = false
        @ViewBuilder var content: Content

        var body: some View {
            Group(subviews: content) { rows in
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(rows) { row in
                        if leading || row.id != rows.first?.id { CardDivider() }
                        // As tall as its words take. A card that's given its height shares it out among
                        // its rows, and one with much to say was cut short for another's sake
                        row.padding(.vertical, 10).frame(maxWidth: .infinity, alignment: .leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                // The card's own spacing stands for the room above the first row and below the last
                .padding(.top, leading ? 0 : -10)
                .padding(.bottom, -10)
            }
        }
    }

    /// A name with its chips at the other end of the line where both fit; where they don't, the
    /// chips go under the name. Neither is cut short to make room for the other. The name and
    /// the chips must keep nothing of their own: turning the phone can draw them afresh.
    struct NameAndChips<Name: View, Chips: View>: View {
        @ViewBuilder var name: Name
        @ViewBuilder var chips: Chips

        var body: some View {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    name.lineLimit(1).fixedSize()
                    Spacer(minLength: 8)
                    Flow(spacing: 6, lineSpacing: 6) { chips }.fixedSize()
                }
                VStack(alignment: .leading, spacing: 6) {
                    name.lineLimit(2, large: nil).truncationMode(.middle).multilineTextAlignment(.leading)
                    Flow(spacing: 6, lineSpacing: 6) { chips }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// The cross at the end of a field that empties it again. It's drawn small, and a finger may
    /// land beside it: over the words' last letter, or on the field's edge.
    struct Cross: View {
        var label: String
        var action: () -> Void

        init(_ label: String, action: @escaping () -> Void) { (self.label, self.action) = (label, action) }

        var body: some View {
            Button(action: action) {
                Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.muted)
                    .padding(.horizontal, 6).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.horizontal, -13)
            .accessibilityLabel(label)
        }
    }

    /// Short things side by side, one under the other with the largest type: a line has no room
    /// for two of them then, and would break both in the middle of a word.
    struct SideBySide<Content: View>: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        var spacing: CGFloat = 8
        @ViewBuilder var content: Content

        var body: some View {
            let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
                                                      : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: spacing))
            layout { content }
        }
    }

    /// Figures side by side, as many as fit: two across on a phone held upright, all of them in
    /// one row on a wide screen. With the largest text sizes they go one under another: half a
    /// phone's width holds no more than a few letters then.
    struct Figures<Content: View>: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        @ViewBuilder var content: Content

        var body: some View {
            Tiles(least: typeSize.isAccessibilitySize ? .infinity : 150) { content }
        }
    }

    /// Tiles in rows of as many as fit, each at least so wide. The tiles of a row are as tall as the
    /// tallest of them, and share its whole width: an odd one out leaves no hole beside it. Rows are
    /// as even as they can be, so five where four fit are three and two.
    struct Tiles: Layout {
        var least: CGFloat
        var gap: CGFloat = 10

        /// How many go in each row.
        static func rows(of count: Int, in width: CGFloat, least: CGFloat, gap: CGFloat) -> [Int] {
            guard count > 0 else { return [] }
            let fits = width.isFinite && least.isFinite ? max(1, min(count, Int((width + gap) / (least + gap)))) : 1
            let rows = (count + fits - 1) / fits
            return (0..<rows).map { count / rows + ($0 < count % rows ? 1 : 0) }
        }

        private func lines(_ subviews: Subviews, _ width: CGFloat) -> [(tiles: Range<Int>, wide: CGFloat, tall: CGFloat)] {
            var first = 0
            return Self.rows(of: subviews.count, in: width, least: least, gap: gap).map { n in
                let tiles = first..<(first + n)
                first += n
                let wide = max(0, (width - gap * CGFloat(n - 1)) / CGFloat(n))
                return (tiles, wide, tiles.map { subviews[$0].sizeThatFits(.init(width: wide, height: nil)).height }.max() ?? 0)
            }
        }

        func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
            let asked = proposal.width ?? 320
            let width = asked.isFinite ? asked : 320
            let lines = lines(subviews, width)
            return CGSize(width: width, height: lines.reduce(0) { $0 + $1.tall } + gap * CGFloat(max(0, lines.count - 1)))
        }

        func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
            var y = bounds.minY
            for line in lines(subviews, bounds.width) {
                for (i, tile) in line.tiles.enumerated() {
                    subviews[tile].place(at: CGPoint(x: bounds.minX + CGFloat(i) * (line.wide + gap), y: y),
                                         proposal: .init(width: line.wide, height: line.tall))
                }
                y += line.tall + gap
            }
        }
    }
}

extension View {
    /// The most lines some words get, and the most with the largest type: nil is as many as they
    /// take. A line holds a word or two then, so a limit that's right at the usual sizes would
    /// leave out most of what the words say.
    func lineLimit(_ usual: Int, large: Int?) -> some View { modifier(LineLimit(usual: usual, large: large)) }

    /// The column of words beside an icon: as tall as the words take. A row hands each of its parts
    /// the row's own height, and a stack that's given a height shares it out evenly. A name with its
    /// chip and its amount under it, as the largest type has them, then lost its last line to the
    /// longer words below, and the room for that line stayed empty.
    func wordsColumn() -> some View { fixedSize(horizontal: false, vertical: true) }
}

private struct LineLimit: ViewModifier {
    @Environment(\.dynamicTypeSize) private var typeSize
    var usual: Int
    var large: Int?

    func body(content: Content) -> some View { content.lineLimit(typeSize.isAccessibilitySize ? large : usual) }
}

// MARK: - A page that keeps itself current

extension View {
    /// Asks the NAS again every so many seconds, for as long as `waiting` says there's something to
    /// come. Only while the page is looked at: music keeps the app going behind the lock screen, and
    /// it would ask all the while for a page nobody sees. The web's timer rests in a hidden tab too.
    /// Back in the app, it asks at once. The NAS is told that it's the page that asks (`byItself`).
    func keepsCurrent(every seconds: Double, while waiting: Bool = true, _ load: @escaping () async -> Void) -> some View {
        modifier(KeepsCurrent(seconds: seconds, waiting: waiting, load: load))
    }
}

private struct KeepsCurrent: ViewModifier {
    @Environment(\.scenePhase) private var scenePhase
    /// The app was left while there was something to come.
    @State private var wasLeft = false
    var seconds: Double
    var waiting: Bool
    var load: () async -> Void

    func body(content: Content) -> some View {
        let isSeen = scenePhase == .active
        // How often is part of it: one that's chosen while the page is up holds from then on
        content.task(id: waiting && isSeen ? seconds : 0) {
            guard waiting, isSeen else {
                wasLeft = waiting
                return
            }
            // The page has only just loaded, unless it's the app that was come back to
            if wasLeft { wasLeft = false } else { try? await Task.sleep(for: .seconds(seconds)) }
            while !Task.isCancelled {
                await OneNASClient.byItself(load)
                try? await Task.sleep(for: .seconds(seconds))
            }
        }
    }
}

// MARK: - What goes on a page

extension Upkeep {
    /// A number that reads at a glance, as the web app's stat tiles: what it counts, the number,
    /// and a line under it. It fills the room `Figures` gives it.
    struct Figure: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        var label: String
        var value: String
        var note = ""
        /// The number is bad news.
        var warns = false
        /// The tile leads somewhere, and its note says where: the note is drawn in the accent.
        var leads = false
        /// Where the tile leads, on a line of its own, when the note has something else to say.
        var way = ""

        var body: some View {
            let alone = typeSize.isAccessibilitySize
            VStack(alignment: .leading, spacing: 2) {
                Text(label).font(.footnote).foregroundStyle(Theme.muted).lineLimit(alone ? nil : 1)
                Text(value).font(.title2.weight(.semibold)).foregroundStyle(warns ? Theme.warn : Theme.ink)
                    .lineLimit(1).minimumScaleFactor(0.6)
                if !note.isEmpty {
                    Text(note).font(.footnote).foregroundStyle(leads ? Theme.shared.accent : Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !way.isEmpty {
                    Text(way).font(.footnote).foregroundStyle(Theme.shared.accent).fixedSize(horizontal: false, vertical: true)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .card(padding: 14)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
    }

    /// Something to know before reading on, on a panel of its own, with what can be done about it
    /// under the words. `warn` when it's trouble.
    struct Notice<Actions: View>: View {
        var icon: String
        var title = ""
        var text: String
        var warn = false
        @ViewBuilder var actions: Actions

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: icon).font(.body.weight(.medium)).foregroundStyle(warn ? Theme.warn : Theme.muted)
                    .iconColumn(24).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 10) {
                    VStack(alignment: .leading, spacing: 3) {
                        if !title.isEmpty { Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink) }
                        Text(text).font(.footnote).foregroundStyle(title.isEmpty ? Theme.ink : Theme.muted)
                    }
                    .accessibilityElement(children: .combine)
                    actions
                }
                .wordsColumn()
                Spacer(minLength: 0)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(warn ? Theme.warn.opacity(0.5) : Theme.line.opacity(0.7)))
        }
    }

    /// A fact on a card: what it is on the left, quiet, and its value on the right, or under it
    /// with the largest type. It isn't a NameAndAmount, where the amount takes what room it likes:
    /// a value can be long, and shares the line with its label.
    struct Fact: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        var label: String
        var value: String

        var body: some View {
            let large = typeSize.isAccessibilitySize
            SideBySide(spacing: 12) {
                Text(label).foregroundStyle(Theme.muted)
                if !large { Spacer(minLength: 8) }
                Text(value).foregroundStyle(Theme.ink).multilineTextAlignment(large ? .leading : .trailing)
            }
            .font(.subheadline)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }

    /// The mark for how something is doing, in its step's color.
    struct StandingMark: View {
        var standing: Standing

        var body: some View {
            Image(systemName: standing.icon).font(.body).foregroundStyle(standing.color).iconColumn(24)
                .accessibilityHidden(true)
        }
    }

    /// A choice with a menu of the rest: the web app's small selects. Above a list it's drawn as
    /// a chip; `bare`, at the end of a row on a card, as the chosen words in the accent.
    struct Choice<Value: Hashable>: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        /// What is being chosen, for VoiceOver: "Period".
        var name: String
        @Binding var value: Value
        var options: [(value: Value, label: String)]
        var bare = false
        /// Last in the menu: the way to something that isn't among the options ("Other number of days…").
        var other: (label: String, ask: () -> Void)?

        var body: some View {
            let chosen = options.first { $0.value == value }?.label ?? name
            // Round at the ends. In two lines, with the largest type, that would run through the words
            let shape = RoundedRectangle(cornerRadius: typeSize.isAccessibilitySize ? 16 : 100, style: .continuous)
            Menu {
                Picker(name, selection: $value) {
                    ForEach(options, id: \.value) { Text($0.label).tag($0.value) }
                }
                if let other { Section { Button(other.label, action: other.ask) } }
            } label: {
                if bare {
                    HStack(spacing: 4) {
                        Text(chosen).lineLimit(1, large: nil).multilineTextAlignment(.leading)
                        Image(systemName: "chevron.up.chevron.down").font(.caption2.weight(.semibold))
                    }
                    .font(.subheadline)
                    .foregroundStyle(Theme.shared.accent)
                    // One line of type is too little to hit: a finger may land above or below it
                    .padding(.vertical, 12)
                    .contentShape(Rectangle())
                } else {
                    HStack(spacing: 5) {
                        Text(chosen).lineLimit(1, large: nil).multilineTextAlignment(.leading)
                        Image(systemName: "chevron.down").font(.caption2.weight(.semibold)).foregroundStyle(Theme.muted)
                    }
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(Theme.ink)
                    .padding(.horizontal, 11)
                    .padding(.vertical, 6)
                    .background(Theme.card, in: shape)
                    .overlay(shape.strokeBorder(Theme.line))
                    // The chip is drawn less than a finger high, and is hit just above and below it too
                    .padding(.vertical, 7)
                    .contentShape(Rectangle())
                }
            }
            .padding(.vertical, bare ? -12 : -7)
            .accessibilityLabel(name)
            .accessibilityValue(chosen)
        }
    }

    /// "Show all 37" under a list cut short on a card, and "Show fewer" once it's open.
    struct More: View {
        var total: Int
        @Binding var open: Bool

        var body: some View {
            TextButton(open ? "Show fewer" : "Show all \(total.formatted())", small: true) {
                withAnimation(.snappy) { open.toggle() }
            }
        }
    }

}

extension Upkeep.Notice where Actions == EmptyView {
    /// A notice with nothing to do about it.
    init(icon: String, title: String = "", text: String, warn: Bool = false) {
        self.init(icon: icon, title: title, text: text, warn: warn) { EmptyView() }
    }
}

// MARK: - The system check, while it runs

extension Upkeep {
    /// Has the NAS try its parts for real, one after another, as the web app's System check does.
    /// All of them can take minutes, so the run isn't Status's own: it goes on while other pages are
    /// looked at, and Status, however often it's left and opened again, finds it where it is.
    @MainActor @Observable
    final class Checkup {
        static let shared = Checkup()

        struct Run {
            /// The check it's on, by its key. Nil when nothing is being checked.
            var at: String?
            /// Every check was asked for, not one of them: Status counts along, and can stop it.
            var isRound = false
            /// It was told to stop after the check it's on.
            var stopping = false
            /// How each check came out.
            var found: [String: CheckRow] = [:]
            /// The NAS wasn't heard about one of them: what to say, once.
            var trouble: String?
        }

        private var run = Run()
        /// The sign-in it's run with. Watched as `run` is: to a page that has seen no run of its own
        /// yet, this changing is the only sign that one has begun.
        private var client: OneNASClient?
        @ObservationIgnored private var task: Task<Void, Never>?

        /// The run as far as `asking` is concerned: what another sign-in's found is none of its business.
        func run(of asking: OneNASClient?) -> Run { client != nil && client === asking ? run : Run() }

        /// One run at a time: a second beside it would have the NAS do everything twice, and send
        /// two test alerts.
        func start(_ checks: [CheckRow], in session: Session) {
            guard let asked = session.client, let first = checks.first else { return }
            if client !== asked { stop() }
            guard run.at == nil else { return }
            client = asked
            run.at = first.key
            run.isRound = checks.count > 1
            run.trouble = nil
            task = Task { await go(through: checks, for: asked, in: session) }
        }

        /// No more after the one it's on, which the NAS finishes whatever happens here.
        func stopSoon() { run.stopping = true }

        /// What there was to say has been said.
        func wasHeard() { run.trouble = nil }

        /// Signed out: nothing more is asked, and whoever signs in next doesn't see what was found.
        func stop() {
            task?.cancel()
            task = nil
            client = nil
            run = Run()
        }

        private func go(through checks: [CheckRow], for asked: OneNASClient, in session: Session) async {
            for check in checks {
                if Task.isCancelled { return }
                if run.stopping { break }
                run.at = check.key
                var row = check
                let failed = await session.attempt { row = try await $0.runCheck(check.key) }
                // Not having heard says nothing about the part itself, so what the NAS said of it last
                // stays. It may have been the iPhone that slept: a NAS that's there gets the rest.
                let unheard = failed != nil && session.away
                let isThere = await unheard ? session.isBack() : true
                // Stopped meanwhile: what's in `run` now is nobody's, or the next one's
                if Task.isCancelled { return }
                guard session.client === asked else { return stop() }
                if let failed, unheard {
                    run.trouble = "\(check.name) couldn't be checked. \(failed)"
                    if !isThere { break }
                } else {
                    // A check the NAS couldn't do at all is one that doesn't work, as on the web
                    if let failed {
                        row.state = "fail"
                        row.said = "The check couldn't finish: \(failed)"
                        row.fix = ""
                        row.link = nil
                    }
                    run.found[check.key] = row
                }
            }
            run.at = nil
            run.isRound = false
            run.stopping = false
            task = nil
        }
    }
}
