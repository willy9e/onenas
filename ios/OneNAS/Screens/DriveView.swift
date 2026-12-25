import SwiftUI

/// One drive in full, as the web app's page for it: what its health means, its numbers and how
/// they've changed, its self-tests, what it is, and every reading it reports. It's the page behind
/// a drive on Status and on Storage pools. The owner's: the NAS tells no one else about a drive.
struct DriveView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    /// The drive's name in the NAS's links to it: its serial number, tidied.
    var key: String
    @State private var detail: Loaded<Insight.DriveDetail> = .waiting
    @State private var problem: String?
    /// What the web app says once a self-test has been asked for, until the test is over.
    @State private var testSaid: String?
    /// The NAS is reading its drives again, because someone asked or a self-test has just ended,
    /// and the page is waiting to see that it has.
    @State private var asked: Insight.Asked?
    /// It was asked, and two minutes later still hadn't.
    @State private var notRead = false
    @State private var showsReadings = false

    private static let notReadYet = "The NAS hasn't read its drives yet. It does by itself once an hour, as long as OneNAS's drive health service is running."

    init(key: String) { self.key = key }

    /// The page for a drive as Status lists it.
    init(drive: Drive) { key = drive.key }

    private var owner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        LoadedView(state: detail, retry: load) { d in
            Upkeep.Scroll {
                header(d)
                note(d)
                if !d.issues.isEmpty { issues(d) }
                figures(d)
                // A card to each thing, side by side where there's room
                FoldedCards {
                    overTime(d)
                    selfTests(d)
                    if !d.facts.isEmpty { about(d) }
                    if !d.attributes.isEmpty || !d.nvme.isEmpty { readings(d) }
                }
                footer(d)
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Drive")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
        // A self-test takes a few minutes: look now and then for how it came out
        .keepsCurrent(every: 20, while: detail.value?.testRunning == true) {
            await load()
            // Over. How it came out is known once the NAS has read the drive again, which it does by itself
            if detail.value?.testRunning == false { asked = Insight.Asked(before: detail.value?.checked) }
        }
        .task(id: asked) {
            guard let asked else { return }
            // The drive health service wakes twice a minute, and then has every drive to read
            for _ in 0..<12 {
                try? await Task.sleep(for: .seconds(10))
                if Task.isCancelled { return }
                await OneNASClient.byItself(load)
                if detail.value?.checked != asked.before {
                    self.asked = nil
                    return
                }
            }
            self.asked = nil
            notRead = true
            AccessibilityNotification.Announcement(Self.notReadYet).post()
        }
    }

    // ---------------------------------------------------------------- what it is, and how it's doing

    private func header(_ d: Insight.DriveDetail) -> some View {
        let health = StatusView.health(d.drive.status)
        let facts = [d.drive.device?.isEmpty == false ? d.drive.device : nil, (d.drive.size ?? 0) > 0 ? Words.size(d.drive.size) : nil]
            .compactMap { $0 }.joined(separator: " · ")
        return VStack(alignment: .leading, spacing: 8) {
            Text(d.drive.name).font(.title2.weight(.semibold)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Flow {
                HStack(spacing: 8) {
                    Upkeep.StandingMark(standing: StatusView.standing(drive: d.drive.status))
                    if let tone = health.tone { ToneChip(text: health.words, tone: tone) } else { Chip(text: health.words) }
                }
                if !facts.isEmpty { Insight.Note(facts) }
            }
        }
        .padding(.horizontal, 4)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("driveHeader")
    }

    /// What its health means and what to do about it. On a drive that isn't well, what's wrong
    /// comes first, in bold.
    @ViewBuilder
    private func note(_ d: Insight.DriveDetail) -> some View {
        let wrong = d.drive.status == "ok" ? "" : d.drive.notes.joined(separator: " · ")
        if !d.advice.isEmpty || !wrong.isEmpty {
            Upkeep.Notice(icon: d.drive.status == "ok" ? "info.circle" : "exclamationmark.triangle",
                          title: d.advice.isEmpty ? "" : wrong, text: d.advice.isEmpty ? wrong : d.advice,
                          warn: d.drive.status == "fail")
        }
    }

    /// The readings that aren't as they should be, each with what it means and, where the NAS has
    /// kept it day by day, how it has changed this last month.
    private func issues(_ d: Insight.DriveDetail) -> some View {
        TitledCard(title: "What to look at", warn: d.drive.status == "fail") {
            Upkeep.Lines {
                ForEach(Array(d.issues.enumerated()), id: \.offset) { _, issue in
                    VStack(alignment: .leading, spacing: 4) {
                        let name = Text("\(issue.name): \(issue.value)").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        if let trend = Self.reading(for: issue.name).flatMap({ Self.trend(d.history, $0) }) {
                            Upkeep.NameAndChips { name } chips: {
                                if trend.up { ToneChip(text: trend.words, tone: .over) } else { Chip(text: trend.words) }
                            }
                        } else {
                            name.fixedSize(horizontal: false, vertical: true)
                        }
                        Insight.Note(issue.what)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }

    /// Which of the readings kept day by day an issue is about, by the NAS's name for the issue.
    nonisolated static func reading(for issue: String) -> KeyPath<Insight.DriveDetail.Day, Insight.Amount?>? {
        switch issue {
        case "Reallocated sectors": return \Insight.DriveDetail.Day.reallocated
        case "Sectors waiting to be reallocated": return \Insight.DriveDetail.Day.pending
        case "Unreadable sectors", "Uncorrectable errors": return \Insight.DriveDetail.Day.uncorrectable
        default: return nil
        }
    }

    /// How a reading changed over the last 30 days of its history, in the web app's words: "up 8
    /// since Dec 3, 2026", or "no change since". Nil when there aren't two days to compare.
    nonisolated static func trend(_ history: [Insight.DriveDetail.Day], _ reading: KeyPath<Insight.DriveDetail.Day, Insight.Amount?>,
                                  now: Date = .now) -> (words: String, up: Bool)? {
        // The NAS names its days in UTC
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = .gmt
        let from = utc.dateComponents([.year, .month, .day], from: now.addingTimeInterval(-30 * 86_400))
        let back = String(format: "%04d-%02d-%02d", from.year ?? 0, from.month ?? 0, from.day ?? 0)
        guard let old = history.first(where: { $0.day >= back && $0[keyPath: reading] != nil }), let last = history.last,
              let was = old[keyPath: reading], let isNow = last[keyPath: reading], old.day != last.day else { return nil }
        let since = Dates.parse(old.day).map { DueChip.date($0) } ?? old.day
        let change = isNow.whole - was.whole
        return change > 0 ? ("up \(change.formatted()) since \(since)", true) : ("no change since \(since)", false)
    }

    // ---------------------------------------------------------------- its numbers

    /// The web app's tiles. A name too long for a tile carries on under its number.
    private func figures(_ d: Insight.DriveDetail) -> some View {
        let r = d.readings
        return Upkeep.Figures {
            Upkeep.Figure(label: "Temperature", value: r?.temp.map { "\($0.whole)°C" } ?? "–",
                          note: Self.lifeRange(r?.temp, d.tempMin, d.tempMax))
            Upkeep.Figure(label: "Powered on", value: Insight.poweredOn(r?.hours?.whole))
            Upkeep.Figure(label: "Power cycles", value: d.powerCycles.map { $0.whole.formatted() } ?? "–")
            Upkeep.Figure(label: "Written", value: r?.written.flatMap { Words.size($0.whole) } ?? "–", note: "over its life")
                .accessibilityLabel("Written over its life: \(r?.written.flatMap { Words.size($0.whole) } ?? "not known")")
            if let wear = r?.wear {
                Upkeep.Figure(label: "Rated life used", value: "\(wear.whole)%")
            }
            if let lost = d.unsafeShutdowns {
                Upkeep.Figure(label: "Power lost", value: lost.whole.formatted(), note: "without shutting down")
                    .accessibilityLabel("Power lost without shutting down: \(lost.whole.formatted())")
            }
            Upkeep.Figure(label: "Errors", value: (d.errorsLogged?.whole ?? 0).formatted(), note: "it has logged")
                .accessibilityLabel("Errors it has logged: \((d.errorsLogged?.whole ?? 0).formatted())")
        }
    }

    /// "21–47°C over its life", for a drive that says how cold and hot it has been.
    nonisolated static func lifeRange(_ temp: Insight.Amount?, _ low: Insight.Amount?, _ high: Insight.Amount?) -> String {
        guard temp != nil, let low, let high else { return "" }
        return "\(low.whole)–\(high.whole)°C over its life"
    }

    // ---------------------------------------------------------------- over time

    /// One reading over the days the NAS has kept it: what a small line is drawn of.
    struct Trace: Identifiable {
        var label: String
        /// Its name at the top of a column of numbers.
        var short: String
        var unit: String
        var reading: KeyPath<Insight.DriveDetail.Day, Insight.Amount?>
        var points: [Insight.DayValue]

        var id: String { label }
        var low: Double { points.map(\.value).min() ?? 0 }
        var high: Double { points.map(\.value).max() ?? 0 }
    }

    /// The lines the web app draws under "Over time": the temperature, the two counts of bad
    /// sectors if either has ever been other than zero, and how worn an SSD is. A reading with
    /// fewer than two days kept has no line.
    nonisolated static func traces(_ history: [Insight.DriveDetail.Day]) -> [Trace] {
        func trace(_ label: String, _ short: String, _ unit: String, _ reading: KeyPath<Insight.DriveDetail.Day, Insight.Amount?>) -> Trace {
            Trace(label: label, short: short, unit: unit, reading: reading, points: history.compactMap { row in
                guard let date = row.date, let value = row[keyPath: reading] else { return nil }
                return Insight.DayValue(date: date, value: Double(value.whole))
            })
        }
        var all = [trace("Temperature", "Temp", "°C", \.temp)]
        if history.contains(where: { ($0.reallocated?.whole ?? 0) != 0 }) { all.append(trace("Reallocated sectors", "Reallocated", "", \.reallocated)) }
        if history.contains(where: { ($0.pending?.whole ?? 0) != 0 }) { all.append(trace("Sectors waiting to be reallocated", "Waiting", "", \.pending)) }
        if history.contains(where: { $0.wear != nil }) { all.append(trace("Rated life used", "Life used", "%", \.wear)) }
        return all.filter { $0.points.count >= 2 }
    }

    /// "Dec 3, 2026 – now · 31°C to 44°C"
    nonisolated static func range(_ trace: Trace) -> String {
        guard let first = trace.points.first else { return "" }
        return "\(DueChip.date(first.date)) – now · \(Int64(trace.low).formatted())\(trace.unit) to \(Int64(trace.high).formatted())\(trace.unit)"
    }

    /// The days and their readings as rows of a table, the newest first.
    nonisolated static func table(_ history: [Insight.DriveDetail.Day], _ traces: [Trace]) -> [[String]] {
        history.reversed().compactMap { row in
            guard let date = row.date else { return nil }
            return [Insight.shortDay(date)] + traces.map { trace in
                row[keyPath: trace.reading].map { "\($0.whole.formatted())\(trace.unit)" } ?? "–"
            }
        }
    }

    private func overTime(_ d: Insight.DriveDetail) -> some View {
        let traces = d.history.count >= 2 ? Self.traces(d.history) : []
        return TitledCard(title: "Over time") {
            if traces.isEmpty {
                Insight.Note("OneNAS starts keeping this drive's readings day by day now; charts of how they change show up after a couple of days.")
            } else {
                ForEach(traces) { trace in
                    let range = Self.range(trace)
                    VStack(alignment: .leading, spacing: 6) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(trace.label).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                            Insight.Note(range)
                        }
                        .accessibilityElement(children: .combine)
                        Insight.Spark(points: trace.points, spoken: "\(trace.label) over time: \(range)")
                    }
                }
                Insight.Numbers(columns: ["Day"] + traces.map(\.short), rows: Self.table(d.history, traces))
                    .accessibilityIdentifier("driveHistory")
            }
        }
    }

    // ---------------------------------------------------------------- self-tests

    private func selfTests(_ d: Insight.DriveDetail) -> some View {
        TitledCard(title: "Self-tests") {
            Insight.Note("The drive checks itself (about two minutes; your files aren't touched, and the drive keeps working). The result shows here when it's done.")
            if d.tests.isEmpty {
                Insight.Note("No tests on record.")
            } else {
                Upkeep.Lines(leading: true) {
                    ForEach(Array(d.tests.enumerated()), id: \.offset) { _, test in
                        NameAndAmount(spacing: 28) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(test.kind).font(.subheadline).foregroundStyle(Theme.ink)
                                Text(test.result).font(.footnote).foregroundStyle(test.passed == false ? Theme.warn : Theme.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        } amount: {
                            // How long the drive had been on when it ran
                            if let hours = test.hours {
                                Text("at \(Insight.poweredOn(hours.whole))").font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                                    .lineLimit(1, large: nil)
                            }
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
            }
            if let testSaid { Insight.Note(testSaid) }
            if owner, d.canTest {
                TextButton(d.testRunning ? "Testing…" : "Run a short self-test") { test() }
                    .disabled(d.testRunning || testSaid != nil)
                    .accessibilityIdentifier("driveTest")
            }
        }
    }

    // ---------------------------------------------------------------- what it is, and all it reports

    private func about(_ d: Insight.DriveDetail) -> some View {
        TitledCard(title: "About this drive") {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(d.facts.enumerated()), id: \.offset) { _, fact in
                    Upkeep.Fact(label: fact.label, value: fact.value)
                }
            }
        }
    }

    /// Every reading the drive reports, shut until asked for: a SATA drive's SMART table, or an
    /// NVMe drive's health log. The web app's six columns don't fit a phone, so each reading has
    /// its name and its count on one line and the three scores under them.
    private func readings(_ d: Insight.DriveDetail) -> some View {
        DisclosureGroup(isExpanded: $showsReadings) {
            VStack(alignment: .leading, spacing: 10) {
                if d.attributes.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(Array(d.nvme.enumerated()), id: \.offset) { _, line in
                            Upkeep.Fact(label: line.name, value: line.raw)
                        }
                    }
                } else {
                    Insight.Note("“Value” counts down from 100 or more as a part wears; the drive is in trouble when it reaches “Limit”. “Raw” is the actual count or measurement.")
                    Upkeep.Lines(leading: true) {
                        ForEach(Array(d.attributes.enumerated()), id: \.offset) { _, reading in attribute(reading) }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 10)
        } label: {
            Text("Every reading it reports \(Text("(SMART)").fontWeight(.regular).foregroundStyle(Theme.muted))")
                .font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                .multilineTextAlignment(.leading)
        }
        .tint(Theme.shared.accent)
        .card()
        .accessibilityIdentifier("driveReadings")
    }

    private func attribute(_ a: Insight.DriveDetail.Attribute) -> some View {
        let large = typeSize.isAccessibilitySize
        return VStack(alignment: .leading, spacing: 3) {
            // As an Upkeep.Fact: a count can be long, and shares the line with its name
            Upkeep.SideBySide {
                Text(a.name).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                if !large { Spacer(minLength: 6) }
                Text(a.raw).font(.footnote).monospacedDigit().foregroundStyle(Theme.ink)
                    .multilineTextAlignment(large ? .leading : .trailing)
            }
            Flow(spacing: 8, lineSpacing: 4) {
                Insight.Note(Self.scores(a))
                // The web app says these two with a color alone; here the color has words
                if a.failing == true {
                    ToneChip(text: "Past its limit", tone: .over)
                } else if a.watch == true {
                    ToneChip(text: "Look at this", tone: .soon)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Self.spoken(a))
    }

    /// "ID 5 · Value 100 · Worst 100 · Limit 10", less what the drive doesn't give.
    nonisolated static func scores(_ a: Insight.DriveDetail.Attribute) -> String {
        [a.id.map { "ID \($0)" }, a.value.map { "Value \($0)" }, a.worst.map { "Worst \($0)" }, a.thresh.map { "Limit \($0)" }]
            .compactMap { $0 }.joined(separator: " · ")
    }

    nonisolated static func spoken(_ a: Insight.DriveDetail.Attribute) -> String {
        ["\(a.name): raw \(a.raw)", a.value.map { "value \($0)" }, a.worst.map { "worst \($0)" }, a.thresh.map { "limit \($0)" },
         a.failing == true ? "past its limit" : a.watch == true ? "look at this" : nil]
            .compactMap { $0 }.joined(separator: ", ")
    }

    // ---------------------------------------------------------------- when it was read

    private func footer(_ d: Insight.DriveDetail) -> some View {
        Flow(spacing: 14) {
            Insight.Note((Upkeep.dayTime(Upkeep.moment(d.checked), inLine: true).map { "Read \($0). " } ?? "") + "Read once an hour.")
            if asked != nil {
                Insight.Note("Reading the drives. This takes up to a minute.")
            } else if owner {
                if notRead { Insight.Note(Self.notReadYet) }
                TextButton("Read it now") { readNow() }
                    .accessibilityIdentifier("driveReadNow")
            }
        }
        .padding(.horizontal, 4)
    }

    // ---------------------------------------------------------------- asking and loading

    /// Starts the drive's short self-test. The NAS says at once that one is running, and the page
    /// keeps looking until it's over.
    private func test() {
        Task {
            let failed = await session.attempt { try await $0.testDrive(key) }
            problem = failed
            if failed == nil { testSaid = "Self-test started. The result shows here in a few minutes." }
            await load()
        }
    }

    /// Has every drive read again now. It takes the NAS up to a minute, so the page says so and
    /// looks until it's done.
    private func readNow() {
        notRead = false
        Task {
            let failed = await session.attempt { try await $0.act("/api/drives/check") }
            problem = failed
            if failed == nil { asked = Insight.Asked(before: detail.value?.checked) }
        }
    }

    private func load() async {
        await session.load($detail) { try await $0.driveInFull(key) }
        if detail.value?.testRunning != true { testSaid = nil }
    }
}
