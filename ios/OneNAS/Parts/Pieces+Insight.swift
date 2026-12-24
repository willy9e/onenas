import Charts
import SwiftUI

// What the pages behind Status's cards (Analytics, a drive's own page, Apps, Storage pools, Import)
// are built from, on top of Pieces.swift and Pieces+Upkeep.swift: the charts, each with its
// numbers in words beside or under it, an app's log, and the choices these pages keep. They go
// under Insight, the name the NAS's answers for these pages have, so none can collide with
// another page's pieces.

// MARK: - Words

extension Insight {
    /// Docker's "3.953MiB" as "4 MB", the way sizes are written everywhere else. Anything that
    /// isn't such a size comes back as it was.
    static func memory(_ text: String?) -> String {
        guard let text else { return "" }
        let digits = text.prefix { $0.isASCII && ($0.isNumber || $0 == ".") }
        var unit = text.dropFirst(digits.count).trimmingCharacters(in: .whitespaces).uppercased()
        guard let amount = Double(digits), unit.hasSuffix("B") else { return text }
        unit.removeLast()
        if unit.hasSuffix("I") { unit.removeLast() }
        switch unit {
        case "", "K": return "under 1 MB"
        case "M": return "\(Int(amount.rounded())) MB"
        case "G", "T": return String(format: "%.1f %@B", amount, unit)
        default: return text
        }
    }

    /// An image's name without the 64-character fingerprint some carry.
    static func image(_ name: String) -> String {
        guard let mark = name.range(of: "@sha256:", options: .backwards) else { return name }
        let tail = name[mark.upperBound...]
        guard !tail.isEmpty, tail.allSatisfy({ $0.isHexDigit && !$0.isUppercase }) else { return name }
        return String(name[..<mark.lowerBound])
    }

    /// What an app uses of one processor core, as the web app writes it: "1.2%".
    static func cpu(_ share: Double) -> String { String(format: "%.1f%%", share) }

    /// A port as the NAS sends it ("8080→80": the one on the NAS, then the one inside the
    /// container), taken apart, with the address that opens it: this OneNAS's own, at that port,
    /// as the web app links it.
    static func port(_ text: String, on base: URL?) -> (number: String, inside: String?, url: URL?) {
        let sides = text.split(separator: "→", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
        let number = sides.first ?? text
        let inside = sides.count > 1 && !sides[1].isEmpty ? sides[1] : nil
        guard let port = Int(number), (1...65_535).contains(port), let base,
              var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return (number, inside, nil) }
        parts.port = port
        parts.path = ""
        parts.query = nil
        parts.fragment = nil
        return (number, inside, parts.url)
    }

    /// A log as a phone can show it. Docker puts a 30-character time before every line, and the
    /// billionths of a second in it would take a third of the screen: "2026-12-24 01:02:03Z" says
    /// it. The codes that color a terminal are left out: here they'd be noise between the words.
    static func tidy(log text: String) -> String {
        text.replacing(#/\u{1B}\[[0-9;?]*[A-Za-z]/#, with: "")
            .replacing(#/^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)\.\d+Z /#.anchorsMatchLineEndings()) { "\($0.1) \($0.2)Z " }
    }

    /// How long a drive has been powered on, from its hours, as the web app writes it: "412 days",
    /// and from a year on "1.3 years".
    static func poweredOn(_ hours: Int64?) -> String {
        guard let hours else { return "–" }
        if hours >= 24 * 365 { return String(format: "%.1f years", Double(hours) / 24 / 365) }
        return Upkeep.count(Int((Double(hours) / 24).rounded()), "day", "days")
    }

    /// A day on a chart or in a table: "Dec 3".
    static func shortDay(_ date: Date) -> String {
        date.formatted(.dateTime.month(.abbreviated).day())
    }
}

// MARK: - Choices kept on this iPhone

extension Insight {
    /// A part of the Analytics page that can be switched off, under the web app's key and name for it.
    enum AnalyticsPart: String, CaseIterable, Identifiable, Sendable {
        case forecast, hero, tiles, backups, cleanup, types, folders, exts, age, history, cameras, largest

        var id: String { rawValue }

        var title: String {
            switch self {
            case .forecast: "When it will be full"
            case .hero: "Space used"
            case .tiles: "Numbers"
            case .backups: "Backups"
            case .cleanup: "Where to free space"
            case .types: "By file type"
            case .folders: "Biggest folders"
            case .exts: "By extension"
            case .age: "By age"
            case .history: "Over time"
            case .cameras: "Cameras"
            case .largest: "Largest files"
            }
        }
    }

    /// The web app's own choices for these pages (Customize: Analytics and Apps). Until one is
    /// changed here, it's what this account chose on the web; from then on it's this iPhone's own,
    /// kept under the web's name for it as Prefs keeps the rest. Nothing here is sent to the NAS.
    @MainActor @Observable
    final class Options {
        static let shared = Options()

        // What was chosen on this iPhone. Nil: nothing was.
        private var myHidden: [String]? { didSet { keep(myHidden, "analytics.hidden") } }
        private var myHidesStopped: Bool? { didSet { keep(myHidesStopped, "apps.hide_stopped") } }
        private var myHidesOneNAS: Bool? { didSet { keep(myHidesOneNAS, "apps.hide_onenas") } }
        private var myGroups: Bool? { didSet { keep(myGroups, "apps.group") } }
        private var myPins: [String]? { didSet { keep(myPins, "apps.pins") } }

        @ObservationIgnored private let defaults: UserDefaults

        init(defaults: UserDefaults = .standard) {
            self.defaults = defaults
            myHidden = defaults.stringArray(forKey: "analytics.hidden")
            myHidesStopped = defaults.object(forKey: "apps.hide_stopped") as? Bool
            myHidesOneNAS = defaults.object(forKey: "apps.hide_onenas") as? Bool
            myGroups = defaults.object(forKey: "apps.group") as? Bool
            myPins = defaults.stringArray(forKey: "apps.pins")
        }

        private func keep(_ value: Any?, _ key: String) { defaults.set(value, forKey: key) }

        // ---------------------------------------------------------------- Analytics

        /// The parts of Analytics that are switched off, by the web's names for them.
        func hiddenParts(_ config: ServerConfig?) -> [String] { myHidden ?? config?.option("analytics.hidden")?.words ?? [] }

        func shows(_ part: AnalyticsPart, _ config: ServerConfig?) -> Bool { !hiddenParts(config).contains(part.rawValue) }

        func show(_ part: AnalyticsPart, _ on: Bool, _ config: ServerConfig?) {
            myHidden = hiddenParts(config).filter { $0 != part.rawValue } + (on ? [] : [part.rawValue])
        }

        // ---------------------------------------------------------------- Apps

        /// Leave out the apps that aren't running. One that needs a look still shows.
        func hidesStopped(_ config: ServerConfig?) -> Bool { myHidesStopped ?? config?.option("apps.hide_stopped")?.flag ?? false }
        func setHidesStopped(_ on: Bool) { myHidesStopped = on }

        /// Leave out OneNAS's own containers.
        func hidesOneNAS(_ config: ServerConfig?) -> Bool { myHidesOneNAS ?? config?.option("apps.hide_onenas")?.flag ?? false }
        func setHidesOneNAS(_ on: Bool) { myHidesOneNAS = on }

        /// A list to each compose project, or one of everything.
        func groups(_ config: ServerConfig?) -> Bool { myGroups ?? config?.option("apps.group")?.flag ?? true }
        func setGroups(_ on: Bool) { myGroups = on }

        /// The apps kept at the top of the page, by name.
        func pins(_ config: ServerConfig?) -> [String] { myPins ?? config?.option("apps.pins")?.words ?? [] }

        /// Pins an app to the top of Apps, or lets it go. The web app pins by a container's name or
        /// its compose service's, so letting go takes out both.
        func pin(_ app: App, _ on: Bool, _ config: ServerConfig?) {
            let names = [app.app.name.lowercased(), (app.app.service ?? "").lowercased()].filter { !$0.isEmpty }
            let rest = pins(config).filter { !names.contains($0.trimmingCharacters(in: .whitespaces).lowercased()) }
            myPins = rest + (on ? [app.app.name] : [])
        }
    }
}

// MARK: - The apps, arranged

extension Insight {
    /// The apps under one heading of the Apps page.
    struct AppGroup: Identifiable, Hashable {
        var name: String
        var apps: [App]

        var id: String { name }
    }

    /// Whether an app is pinned: by its container's name or its compose service's, whatever the capitals.
    static func isPinned(_ app: App, pins: [String]) -> Bool {
        let pins = pins.map { $0.trimmingCharacters(in: .whitespaces).lowercased() }.filter { !$0.isEmpty }
        return pins.contains(app.app.name.lowercased()) || pins.contains((app.app.service ?? "").lowercased())
    }

    /// The Apps page's lists, by the web app's rules: the pinned ones first, then a list to each
    /// compose project in the order the NAS sends them ("Other" for an app started by itself), or
    /// one list of everything. A stopped app that needs a look is never hidden.
    static func arrange(_ listing: Apps, hideStopped: Bool, hideOneNAS: Bool, grouped: Bool, pins: [String]) -> [AppGroup] {
        let shown = listing.apps.filter { one in
            let stopped = hideStopped && one.app.state != "running" && !listing.problems.contains(one.app.name)
            let own = hideOneNAS && one.builtHere && (one.project + one.app.name).lowercased().contains("onenas")
            return !stopped && !own
        }
        var groups: [AppGroup] = []
        func add(_ app: App, to name: String) {
            if let at = groups.firstIndex(where: { $0.name == name }) {
                groups[at].apps.append(app)
            } else {
                groups.append(AppGroup(name: name, apps: [app]))
            }
        }
        for app in shown where isPinned(app, pins: pins) { add(app, to: "Pinned") }
        for app in shown where !isPinned(app, pins: pins) {
            add(app, to: grouped ? (app.project.isEmpty ? "Other" : app.project) : "All apps")
        }
        return groups
    }
}

// MARK: - An app, at a glance

extension Insight {
    /// An app's place on the four steps, from the web app's word for how it's doing. One that was
    /// stopped on purpose is on none of them.
    static func standing(_ app: NasApp) -> Upkeep.Standing {
        switch StatusView.state(app).tone {
        case nil: .good
        case .soon?: .caution
        case .over?: .critical
        case .quiet?: .unknown
        }
    }

    /// An app's row for VoiceOver, everything on it in one go.
    static func spoken(_ app: App) -> String {
        [app.title, StatusView.state(app.app).words, app.app.update == true ? "a newer image is published" : nil,
         app.app.image.isEmpty ? nil : image(app.app.image),
         app.app.upSeconds.map { "up for \(Upkeep.upFor($0))" },
         (app.app.restarts ?? 0) > 0 ? Upkeep.count(app.app.restarts ?? 0, "restart", "restarts") : nil,
         app.cpu.map { "CPU \(cpu($0))" }, app.mem.map { "memory \(memory($0))" },
         app.ports.isEmpty ? nil : "\(app.ports.count == 1 ? "port" : "ports") \(app.ports.map { port($0, on: nil).number }.joined(separator: ", "))"]
            .compactMap { $0 }.joined(separator: ", ")
    }

    /// The web app's chips for an app: what it's doing, and that a newer image is out.
    struct StateChips: View {
        var app: NasApp

        var body: some View {
            let state = StatusView.state(app)
            if let tone = state.tone { ToneChip(text: state.words, tone: tone) } else { Chip(text: state.words) }
            if app.update == true { ToneChip(text: "Update", tone: .soon) }
        }
    }

    /// The web app's columns for an app (Up for, CPU, Memory, Ports) as small marked facts that
    /// wrap: only the ones there are.
    struct AppUse: View {
        var app: App

        var body: some View {
            let restarts = app.app.restarts ?? 0
            Upkeep.Flow(spacing: 14, lineSpacing: 5) {
                if let up = app.app.upSeconds { fact("clock", Upkeep.upFor(up)) }
                if restarts > 0 { fact("arrow.clockwise", Upkeep.count(restarts, "restart", "restarts"), warns: restarts > 5) }
                if let cpu = app.cpu { fact("cpu", Insight.cpu(cpu)) }
                if let mem = app.mem, !mem.isEmpty { fact("memorychip", Insight.memory(mem)) }
                if !app.ports.isEmpty { fact("network", app.ports.map { Insight.port($0, on: nil).number }.uniqued().joined(separator: " ")) }
            }
        }

        private func fact(_ icon: String, _ words: String, warns: Bool = false) -> some View {
            HStack(spacing: 4) {
                Image(systemName: icon).font(.caption2)
                Text(words).font(.footnote).monospacedDigit()
            }
            .foregroundStyle(warns ? Theme.warn : Theme.muted)
        }
    }
}

// MARK: - Ranked bars

extension Insight {
    /// One row of ranked bars, or one column: what it is, how much, and that amount in words.
    struct Bar: Identifiable, Hashable {
        var id: Int
        var label: String
        var value: Double
        /// The amount as it's written beside the bar: "81.5 MB", "1,204".
        var text: String
        /// What the web app keeps for its tooltip, written out here: how many files that is.
        var count: String?
        /// The rest of the tooltip, where there's more to it: a camera's RAW files and their size.
        var note: String?
        /// The whole row for VoiceOver, as the web app's tooltip says it: "Videos: 81.5 MB in 7 files".
        var spoken: String
        /// Where the row leads, if anywhere.
        var to: Route?
    }

    /// Ranked bars, the web app's horizontal ones, as a phone reads them: the name and the amount
    /// on a line (or the amount under a long name), and below them a bar as long as its share of
    /// the biggest. The amount is written in every row, so these need no table.
    struct Bars: View {
        var rows: [Bar]

        var body: some View {
            let top = max(1, rows.map(\.value).max() ?? 1)
            // Every bar has the same room, whether or not its own row leads somewhere: their
            // lengths are there to be compared
            let leads = rows.contains { $0.to != nil }
            VStack(alignment: .leading, spacing: 0) {
                ForEach(rows) { row in
                    if let to = row.to {
                        NavigationLink(value: to) { line(row, top: top, leads: leads) }
                            .buttonStyle(.plain)
                    } else {
                        line(row, top: top, leads: leads)
                    }
                }
            }
            // The card's own spacing stands for the room above the first row and below the last
            .padding(.vertical, -6)
        }

        private func line(_ row: Bar, top: Double, leads: Bool) -> some View {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 5) {
                    Upkeep.NameAndChips {
                        Text(row.label).font(.subheadline).foregroundStyle(Theme.ink)
                    } chips: {
                        Text([row.count, row.text].compactMap { $0 }.joined(separator: " · "))
                            .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                    }
                    Meter(share: row.value / top, warns: false)
                    if let note = row.note, !note.isEmpty {
                        Text(note).font(.caption).monospacedDigit().foregroundStyle(Theme.muted)
                    }
                }
                if leads { Chevron().opacity(row.to == nil ? 0 : 1) }
            }
            .padding(.vertical, 6)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(row.spoken)
        }
    }
}

// MARK: - One whole, split into parts

extension Insight {
    /// A part of a whole: one of the things the NAS's space goes to, or what's still free.
    struct Part: Identifiable, Hashable, Sendable {
        var name: String
        var bytes: Int64
        /// What's left over: drawn as the empty track, not as a part.
        var free = false

        var id: String { name }
    }

    /// What a measured volume splits into, by the web app's rule for its bar: the NAS's groups in
    /// the order it gives them, less the empty ones, with what's free at the end.
    static func parts(_ groups: [Analytics.GroupSum], total: Int64) -> [Part] {
        let used = groups.map { Part(name: $0.name, bytes: $0.bytes?.whole ?? 0) }.filter { $0.bytes > 0 }
        let free = max(0, total - used.reduce(0) { $0 + $1.bytes })
        return used + (free > 0 ? [Part(name: "Free", bytes: free, free: true)] : [])
    }

    /// How strongly a part is drawn. Each of the NAS's six groups keeps its own shade of the
    /// accent whatever else is on the bar, so a group reads the same from one day to the next.
    static func shade(_ name: String) -> Double {
        switch name {
        case "Your files": 1
        case "Photo library": 0.8
        case "Backups": 0.62
        case "Apps (Docker)": 0.46
        case "Recycle bin": 0.32
        default: 0.2
        }
    }

    /// Where one part ends and the next begins along the bar, for the gaps between them.
    static func edges(_ parts: [Part]) -> [Double] {
        var at = 0.0
        return parts.dropLast().map { part in
            at += Double(part.bytes)
            return at
        }
    }

    /// The color a part is drawn in, on the bar and on the mark beside its name.
    @MainActor static func color(_ part: Part) -> Color {
        part.free ? Theme.line : Theme.shared.accent.opacity(shade(part.name))
    }

    /// One thin bar split into its parts, each as wide as its share. It carries no words: the
    /// list under it names every part with its amount, and VoiceOver is read the same list.
    struct SpaceBar: View {
        var parts: [Part]
        /// The parts as one sentence: "Your files 2.1 TB, Backups 1.4 TB, Free 8.6 TB".
        var spoken: String

        var body: some View {
            let whole = Double(max(1, parts.reduce(0) { $0 + $1.bytes }))
            Chart {
                ForEach(parts) { part in
                    BarMark(x: .value("Size", Double(part.bytes)))
                        .foregroundStyle(Insight.color(part))
                }
                // A gap in the card's own color where two parts meet: shades of one color need it
                ForEach(Insight.edges(parts), id: \.self) { edge in
                    RuleMark(x: .value("Edge", edge))
                        .foregroundStyle(Theme.card)
                        .lineStyle(StrokeStyle(lineWidth: 2))
                }
            }
            .chartXScale(domain: 0...whole)
            .chartXAxis(.hidden)
            .chartYAxis(.hidden)
            .chartLegend(.hidden)
            .frame(height: 12)
            .clipShape(Capsule())
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(spoken)
        }
    }
}

// MARK: - Columns, and lines over time

extension Insight {
    /// Columns side by side, one to each row: the web app's "By age". As many columns are named
    /// underneath as there's room to name; every one is in the table that goes with the chart, and
    /// a finger on a column reads it out in the line under the chart, as the web's tooltip does.
    struct Columns: View {
        var rows: [Bar]
        /// What the line under the chart says while nothing is touched.
        var reading: String
        var spoken: String
        @State private var touched: String?

        var body: some View {
            let picked = touched.flatMap { name in rows.first { $0.label == name } }
            VStack(alignment: .leading, spacing: 8) {
                GeometryReader { box in
                    let room = max(1, box.size.width)
                    // No wider than 24 points, with a gap between neighbors: a lone year isn't a wall
                    let width = max(2, min(24, room / CGFloat(max(1, rows.count)) - 2))
                    let every = max(1, Int((CGFloat(rows.count) * 44 / room).rounded(.up)))
                    let named = rows.enumerated().filter { $0.offset % every == 0 }.map(\.element.label)
                    Chart(rows) { row in
                        BarMark(x: .value("Year", row.label), y: .value("Size", row.value), width: .fixed(width))
                            .clipShape(UnevenRoundedRectangle(topLeadingRadius: 4, topTrailingRadius: 4))
                            .foregroundStyle(Theme.shared.accent.opacity(picked == nil || picked?.id == row.id ? 1 : 0.4))
                    }
                    .chartYAxis(.hidden)
                    .chartXAxis {
                        AxisMarks(values: named) { _ in
                            AxisValueLabel().font(.caption2).foregroundStyle(Theme.muted)
                        }
                    }
                    .chartXSelection(value: $touched)
                }
                .frame(height: 170)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(spoken)
                Reading(words: picked?.spoken ?? reading, live: picked != nil)
            }
        }
    }

    /// The line under a chart: what it comes to, or the one value under the finger. It keeps to
    /// two lines' room, so touching the chart doesn't move what's below it.
    struct Reading: View {
        var words: String
        /// It's reading out what's being touched.
        var live = false

        var body: some View {
            Text(words)
                .font(.footnote)
                .monospacedDigit()
                .foregroundStyle(live ? Theme.ink : Theme.muted)
                .lineLimit(2, reservesSpace: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// How much was used day by day: a line from nothing up to a little over the most there was,
    /// with the amounts down the side. A finger on it finds the nearest day and reads it out in
    /// the line under the chart, the web app's crosshair and tooltip.
    struct UsedLine: View {
        var points: [DayValue]
        /// What the line under the chart says while nothing is touched.
        var reading: String
        var spoken: String
        @State private var touched: Date?

        /// The day nearest the finger.
        private var picked: DayValue? {
            guard let touched else { return nil }
            return points.min { abs($0.date.timeIntervalSince(touched)) < abs($1.date.timeIntervalSince(touched)) }
        }

        var body: some View {
            let top = max(1, (points.map(\.value).max() ?? 0) * 1.05)
            let picked = picked
            VStack(alignment: .leading, spacing: 8) {
                Chart {
                    ForEach(points) { point in
                        AreaMark(x: .value("Day", point.date), y: .value("Used", point.value))
                            .foregroundStyle(Theme.shared.accent.opacity(0.1))
                        LineMark(x: .value("Day", point.date), y: .value("Used", point.value))
                            .foregroundStyle(Theme.shared.accent)
                            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                    }
                    if let picked {
                        RuleMark(x: .value("Day", picked.date))
                            .foregroundStyle(Theme.muted)
                            .lineStyle(StrokeStyle(lineWidth: 1))
                    }
                    if let marked = picked ?? points.last {
                        PointMark(x: .value("Day", marked.date), y: .value("Used", marked.value))
                            .symbol { EndDot() }
                    }
                }
                .chartYScale(domain: 0...top)
                .chartXAxis(.hidden)
                .chartYAxis {
                    AxisMarks(position: .leading, values: [0, top / 2, top]) { value in
                        AxisGridLine().foregroundStyle(Theme.line)
                        AxisValueLabel {
                            if let bytes = value.as(Double.self) { Text(Words.size(Insight.Amount.nearest(bytes)) ?? "") }
                        }
                        .font(.caption2)
                        .foregroundStyle(Theme.muted)
                    }
                }
                .chartXSelection(value: $touched)
                // Room for the top amount, which sits half above the line it names
                .padding(.top, 8)
                .frame(height: 180)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(spoken)
                Reading(words: picked.map { "\(DueChip.date($0.date)): \(Words.size(Insight.Amount.nearest($0.value)) ?? "") used" } ?? reading,
                        live: picked != nil)
            }
        }
    }

    /// The dot at the end of a line: the latest reading, ringed in the card's color so it stands
    /// clear of the line it ends.
    struct EndDot: View {
        var body: some View {
            Circle().fill(Theme.shared.accent).frame(width: 8, height: 8)
                .padding(2)
                .background(Theme.card, in: Circle())
        }
    }

    /// One reading over the days it was kept, small: the web app's line under a drive's
    /// "Over time". It runs from the lowest reading to the highest, so a change shows; what those
    /// are is written beside its name.
    struct Spark: View {
        var points: [DayValue]
        var spoken: String

        var body: some View {
            let low = points.map(\.value).min() ?? 0, high = points.map(\.value).max() ?? 0
            // A reading that never changed is a level line across the middle
            let flat = low == high
            Chart {
                ForEach(points) { point in
                    LineMark(x: .value("Day", point.date), y: .value("Reading", point.value))
                        .foregroundStyle(Theme.shared.accent)
                        .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                }
                if let last = points.last {
                    PointMark(x: .value("Day", last.date), y: .value("Reading", last.value))
                        .symbol { EndDot() }
                }
            }
            .chartYScale(domain: (flat ? low - 1 : low)...(flat ? high + 1 : high))
            .chartXAxis(.hidden)
            .chartYAxis(.hidden)
            .padding(8)
            .frame(height: 70)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(spoken)
        }
    }
}

// MARK: - A chart's numbers

extension Insight {
    /// The numbers a chart draws, as a table under it: the web app's "Table". Shut until asked
    /// for; a long one shows its first rows with a way to the rest.
    struct Numbers: View {
        /// What each column holds. The first is what a row is, the rest its figures.
        var columns: [String]
        var rows: [[String]]
        /// How many rows show before "Show all".
        var first = 12
        @State private var open = false
        @State private var all = false

        var body: some View {
            DisclosureGroup(isExpanded: $open) {
                VStack(alignment: .leading, spacing: 10) {
                    Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 6) {
                        GridRow {
                            ForEach(Array(columns.enumerated()), id: \.offset) { at, name in
                                cell(name, at: at).foregroundStyle(Theme.muted)
                                    .gridColumnAlignment(at == 0 ? .leading : .trailing)
                            }
                        }
                        ForEach(Array((all ? rows : Array(rows.prefix(first))).enumerated()), id: \.offset) { _, row in
                            GridRow {
                                ForEach(Array(row.enumerated()), id: \.offset) { at, words in
                                    cell(words, at: at).foregroundStyle(Theme.ink)
                                }
                            }
                        }
                    }
                    .font(.footnote)
                    .monospacedDigit()
                    if rows.count > first { Upkeep.More(total: rows.count, open: $all) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 10)
            } label: {
                Text("Table").font(.footnote.weight(.medium)).foregroundStyle(Theme.shared.accent)
            }
            .tint(Theme.shared.accent)
        }

        /// The first column takes the room the figures leave, so they line up at the far side.
        @ViewBuilder
        private func cell(_ words: String, at: Int) -> some View {
            if at == 0 {
                Text(words).frame(maxWidth: .infinity, alignment: .leading)
            } else {
                Text(words).lineLimit(1)
            }
        }
    }
}

// MARK: - Small things on a card

extension Insight {
    /// A line or more of quiet words on a card, which wrap as far as they need to.
    struct Note: View {
        var words: String

        init(_ words: String) { self.words = words }

        var body: some View {
            Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Something to do that isn't the point of the page: its words in the accent, no box round
    /// them. A line of small type is too little to hit, so a finger may land above or below it.
    struct TextButton: View {
        var title: String
        var action: () -> Void

        init(_ title: String, action: @escaping () -> Void) {
            self.title = title
            self.action = action
        }

        var body: some View {
            Button(action: action) {
                Text(title).font(.subheadline.weight(.medium)).multilineTextAlignment(.leading)
                    .padding(.vertical, 12).contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
            .tint(Theme.shared.accent)
            .padding(.vertical, -12)
        }
    }

    /// The NAS was asked to go and look at something again, and a page is waiting to see that it has.
    struct Asked: Equatable {
        var at: Date = .now
        /// When what's on the page was read. Once the NAS gives another time, it's the newer reading.
        var before: String?
    }
}

// MARK: - Out to the web app

extension Insight {
    /// The way to something the web app has in this place and this app doesn't: its name in the
    /// accent with the arrow that leaves the app, opening OneNAS in a browser on that page, as
    /// Settings' own such rows do.
    struct InBrowser: View {
        @Environment(Session.self) private var session
        var title: String
        /// The page in the web app: "cleanup".
        var page: String

        var body: some View {
            if let url = InBrowserRow.url(base: session.address, page: page) {
                Link(destination: url) {
                    HStack(spacing: 4) {
                        Text(title)
                        Image(systemName: "arrow.up.right").font(.caption2.weight(.semibold)).accessibilityHidden(true)
                    }
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(Theme.shared.accent)
                    .padding(.vertical, 12)
                    .contentShape(Rectangle())
                }
                .padding(.vertical, -12)
                .accessibilityHint("Opens OneNAS in a browser")
            }
        }
    }
}

// MARK: - A log

extension Insight {
    /// A log: small fixed-width type that can be selected and copied a line or a screen at a
    /// time, opened at its newest lines, which are at the bottom. It scrolls by itself, so it
    /// goes in a box of a set height.
    struct LogText: UIViewRepresentable {
        var text: String

        func makeUIView(context: Context) -> Box {
            // The older of UIKit's two ways to lay text out measures all of it at once. The newer
            // one guesses at what hasn't been seen yet, and "the end" would land somewhere near it.
            let view = Box(usingTextLayoutManager: false)
            view.layoutManager.allowsNonContiguousLayout = false
            view.isEditable = false
            view.isSelectable = true
            view.backgroundColor = .clear
            view.textContainerInset = UIEdgeInsets(top: 10, left: 10, bottom: 10, right: 10)
            view.textContainer.lineFragmentPadding = 0
            view.alwaysBounceVertical = true
            view.adjustsFontForContentSizeCategory = true
            view.font = UIFontMetrics(forTextStyle: .caption1).scaledFont(for: .monospacedSystemFont(ofSize: 12, weight: .regular))
            view.accessibilityIdentifier = "appDetailLog"
            return view
        }

        func updateUIView(_ view: Box, context: Context) {
            // Asked for here, so the words are colored afresh when the app goes light or dark
            let dark = context.environment.colorScheme == .dark
            view.textColor = UIColor(Theme.ink).resolvedColor(with: UITraitCollection(userInterfaceStyle: dark ? .dark : .light))
            guard view.shown != text else { return }
            view.shown = text
            view.text = text
            view.opensAtEnd = true
            view.setNeedsLayout()
        }

        /// A text view that goes to its last line once it has both its words and its room.
        final class Box: UITextView {
            /// The words it was last given.
            var shown: String?
            var opensAtEnd = false

            override func layoutSubviews() {
                super.layoutSubviews()
                guard opensAtEnd, bounds.height > 0, bounds.width > 0 else { return }
                opensAtEnd = false
                layoutManager.ensureLayout(for: textContainer)
                let tall = layoutManager.usedRect(for: textContainer).height + textContainerInset.top + textContainerInset.bottom
                let down = tall + adjustedContentInset.bottom - bounds.height
                setContentOffset(CGPoint(x: 0, y: max(-adjustedContentInset.top, down)), animated: false)
            }
        }
    }
}
