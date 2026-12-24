import SwiftUI

/// What the NAS is doing in the background, as the web app's Tasks: what OneNAS is using, what
/// it's working on now, what's waiting and why, and the ways to make it wait. The page keeps
/// itself current while it's on screen.
struct TasksView: View {
    @Environment(Session.self) private var session
    @State private var tasks: Loaded<Tasks> = .waiting
    @State private var round = Round()
    /// Changes on their way to the NAS.
    @State private var changing = 0
    @State private var problem: String?
    /// The jobs asked for by hand a moment ago ("scan", "backup") and when: their rows say so
    /// until the NAS has had time to start them.
    @State private var asked: [String: Date] = [:]

    var body: some View {
        LoadedView(state: tasks, retry: load) { t in
            let running = t.tasks.filter { $0.state == "running" }
            let idle = t.tasks.filter { $0.state == "idle" && $0.key != "update" }
            let off = t.tasks.filter { $0.state == "off" }
            // Waiting, paused or failed; and any state a newer NAS adds, so no job goes unseen
            let waiting = t.tasks.filter { !["running", "idle", "off"].contains($0.state) }
            Upkeep.Scroll {
                Text("Updates by itself").font(.footnote).foregroundStyle(Theme.muted)
                notices(t)
                figures(t, running: running.count, waiting: waiting.count)
                // Side by side on a wide screen, as Home's cards are
                CardColumns(spacing: 14) {
                    controlCard(t)
                    TitledCard(title: "Working on now") {
                        if running.isEmpty {
                            CardEmpty(icon: "checkmark.circle", text: "Nothing right now. OneNAS looks for new files on its own.")
                        } else {
                            lines(running)
                        }
                    }
                    if !waiting.isEmpty {
                        TitledCard(title: "Waiting") { lines(waiting) }
                    }
                    if let parts = t.containers, !parts.isEmpty { partsCard(parts) }
                    if !idle.isEmpty {
                        TitledCard(title: "Done for now") { lines(idle) }
                    }
                }
                if !off.isEmpty {
                    Text("Turned off or not set up: \(off.map(\.name).joined(separator: ", ")).")
                        .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Tasks")
        .problem($problem)
        .task { await load() }
        .keepsCurrent(every: 5, load)
    }

    // ---------------------------------------------------------------- what OneNAS is using

    @ViewBuilder
    private func notices(_ t: Tasks) -> some View {
        if !t.workerOk {
            Upkeep.Notice(icon: "exclamationmark.triangle",
                          text: "The background worker hasn't reported in for a while. It may be restarting; if this stays, check it on Apps.",
                          warn: true) {
                TextLink("Open Apps", to: Page.apps.route, small: true).accessibilityIdentifier("tasksApps")
            }
        }
        if !t.aiOk {
            Upkeep.Notice(icon: "sparkles", text: "The AI isn't answering, so reading new files is waiting. Everything else carries on, and OneNAS looks for it again by itself.") {
                // Its page is the AI add-on's
                if session.config?.has(addon: "ai") == true {
                    TextLink("Open AI", to: .web(route: "ai", title: "AI"), small: true).accessibilityIdentifier("tasksAI")
                }
            }
        }
    }

    private func figures(_ t: Tasks, running: Int, waiting: Int) -> some View {
        Upkeep.Figures {
            Upkeep.Figure(label: "CPU", value: t.cpu.map { Upkeep.percent($0) } ?? "–",
                          note: "of this NAS's \(Upkeep.count(t.cores, "core", "cores")), by OneNAS")
            Upkeep.Figure(label: "Memory", value: t.mem.flatMap { Words.size($0) } ?? "–",
                          note: t.memTotal.flatMap { $0 > 0 ? Words.size($0) : nil }.map { "of \($0), by OneNAS" } ?? "used by OneNAS")
            Upkeep.Figure(label: "Running", value: running.formatted(), note: "\(waiting.formatted()) waiting")
            if t.errors > 0 {
                NavigationLink(value: Route.page(.status)) {
                    Upkeep.Figure(label: "Couldn't be read", value: t.errors.formatted(), note: "See which files", leads: true)
                }
                .buttonStyle(.plain)
            }
        }
    }

    /// OneNAS's own parts, the hungriest first: each one's memory as a bar against the biggest.
    private func partsCard(_ parts: [TaskPart]) -> some View {
        let top = Double(max(1, parts.map { $0.mem ?? 0 }.max() ?? 1))
        return TitledCard(title: "CPU and memory by part") {
            VStack(alignment: .leading, spacing: 11) {
                ForEach(parts) { part in
                    VStack(alignment: .leading, spacing: 5) {
                        NameAndAmount(spacing: 22) {
                            Text(part.name).font(.subheadline).foregroundStyle(Theme.ink)
                        } amount: {
                            Text(Self.use(part)).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1, large: nil)
                        }
                        Meter(share: Double(part.mem ?? 0) / top, warns: false)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            Text("The bars are memory. CPU here is per core: 100% is one core fully busy. Parts that don't report themselves are up to a minute old.")
                .font(.footnote).foregroundStyle(Theme.muted)
        }
    }

    /// "312.4 MB · 1.2% CPU"
    nonisolated static func use(_ part: TaskPart) -> String {
        let memory = part.mem.flatMap { Words.size($0) } ?? "–"
        let cpu = part.cpu.map { Upkeep.percent($0) + " CPU" } ?? "–"
        return "\(memory) · \(cpu)"
    }

    // ---------------------------------------------------------------- making it wait

    /// Pause and carry on, and the three rules the web app has under them: at what hours, which
    /// hours are the night, and how much of the processor.
    private func controlCard(_ t: Tasks) -> some View {
        let c = t.control
        return TitledCard(title: "Background work") {
            if c.paused {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Image(systemName: "pause.circle.fill").foregroundStyle(Theme.muted).accessibilityHidden(true)
                        Text("Background work is paused\(Self.until(c.pausedUntil))")
                            .font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    }
                    Text("New files are still found, and backups and email still run.").font(.footnote).foregroundStyle(Theme.muted)
                    Button("Carry on now") {
                        control(["pause": 0]) { $0.paused = false; $0.pausedUntil = nil }
                    }
                    .buttonStyle(.primary)
                    .accessibilityIdentifier("carryOn")
                }
            } else {
                Flow {
                    Button("Pause for an hour") {
                        control(["pause": 60]) { $0.paused = true; $0.pausedUntil = Date.now.timeIntervalSince1970 + 3600 }
                    }
                    Button("Until morning") { control(["pause": "morning"]) { $0.paused = true; $0.pausedUntil = nil } }
                    Button("Until I say") { control(["pause": "on"]) { $0.paused = true; $0.pausedUntil = nil } }
                }
                .buttonStyle(.quiet)
            }
            Upkeep.Lines(leading: true) {
                rule("Runs") {
                    Upkeep.Choice(name: "Runs", value: Binding(get: { c.nightAll }, set: { on in control(["night_all": .b(on)]) { $0.nightAll = on } }),
                                  options: [(false, "at any hour"), (true, "only at night")], bare: true)
                }
                if c.night.count == 2 {
                    rule("Night is") {
                        Upkeep.Choice(name: "Night starts at", value: Binding(get: { c.night[0] }, set: { night($0, c.night[1]) }), options: Self.hours, bare: true)
                        Text("to").font(.subheadline).foregroundStyle(Theme.muted)
                        Upkeep.Choice(name: "Night ends at", value: Binding(get: { c.night[1] }, set: { night(c.night[0], $0) }), options: Self.hours, bare: true)
                    }
                }
                rule("May use") {
                    Upkeep.Choice(name: "May use", value: Binding(get: { c.cpu }, set: { share in control(["cpu": .i(share)]) { $0.cpu = share } }),
                                  options: [25, 50, 75, 100].map { ($0, $0 == 100 ? "the whole processor" : "\($0)% of the processor") }, bare: true)
                }
                // The scan has a row of its own with this on it; without that row, it's here
                if !t.tasks.contains(where: { $0.key == "scan" && $0.state != "off" }) {
                    if let words = note("scan") {
                        Text(words).font(.subheadline).foregroundStyle(Theme.muted)
                    } else {
                        TextButton("Look for new files now") { start("scan") { try await $0.scanNow() } }
                    }
                }
            }
        }
    }

    /// A rule on the control card: its name, and the choice at the end of the row.
    private func rule(_ name: String, @ViewBuilder _ choice: () -> some View) -> some View {
        NameAndAmount(spacing: 24) {
            Text(name).font(.subheadline).foregroundStyle(Theme.ink)
        } amount: {
            Flow { choice() }
        }
    }

    private func night(_ from: Int, _ to: Int) {
        control(["night": [.i(from), .i(to)]]) { $0.night = [from, to] }
    }

    /// " until today 7:00 AM"; nothing for "until I say", which the NAS keeps as a time far off.
    nonisolated static func until(_ seconds: Double?, now: Date = .now) -> String {
        guard let seconds, seconds > 0 else { return "" }
        let date = Date(timeIntervalSince1970: seconds)
        guard date < now.addingTimeInterval(30 * 86_400), let words = Upkeep.dayTime(date, inLine: true) else { return "" }
        return " until \(words)"
    }

    /// The hours of the day, as they're written for this account: "11 PM" or "23:00".
    private static var hours: [(value: Int, label: String)] {
        (0..<24).map { hour in
            let date = Calendar.current.date(from: DateComponents(year: 2000, month: 1, day: 1, hour: hour)) ?? .now
            return (hour, date.asHour)
        }
    }

    // ---------------------------------------------------------------- the jobs

    private func lines(_ rows: [TaskRow]) -> some View {
        Upkeep.Lines {
            ForEach(rows) { task in
                // Once it's running, the row says what it's doing: no need to say it was asked for
                TaskLine(task: task, asked: task.state == "running" ? nil : note(task.key), setMode: { setMode(task, $0) }, start: starter(task))
            }
        }
    }

    /// The two jobs that can be started by hand, as on the web: the scan and OneNAS's own backup.
    private func starter(_ task: TaskRow) -> (name: String, action: () -> Void)? {
        switch task.key {
        case "scan": return (name: "Scan now", action: { start("scan") { try await $0.scanNow() } })
        case "backup": return (name: "Back up now", action: { start("backup") { try await $0.act("/api/backups/run") } })
        default: return nil
        }
    }

    /// What the web app says in a toast after asking: here it stands on the job's row for a minute.
    private func note(_ key: String) -> String? {
        guard let at = asked[key], Date.now.timeIntervalSince(at) < 60 else { return nil }
        return key == "backup" ? "Asked for a backup; it takes a minute or so" : "Asked for a scan; it starts within a minute"
    }

    private func start(_ key: String, _ work: @escaping (OneNASClient) async throws -> Void) {
        // From the tap on, in the button's place: a NAS that's slow to answer isn't asked twice
        asked[key] = .now
        Task {
            let failed = await session.attempt(work)
            problem = failed
            if failed != nil { asked[key] = nil }
            await load()
        }
    }

    private func setMode(_ task: TaskRow, _ mode: String) {
        if var now = tasks.value, let i = now.tasks.firstIndex(where: { $0.key == task.key }) {
            now.tasks[i].mode = mode
            tasks = .here(now)
        }
        change { try await $0.taskControl(["jobs": .o([task.key: .s(mode)])]) }
    }

    /// Changes how background work runs. The page shows the change at once, sends it, and reads
    /// back what the NAS made of it.
    private func control(_ body: J, _ edit: (inout TaskControl) -> Void) {
        if var now = tasks.value {
            edit(&now.control)
            tasks = .here(now)
        }
        change { try await $0.taskControl(body) }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        // An answer that's still on its way tells of how things were, and would undo what the page shows
        _ = round.ask()
        changing += 1
        Task {
            problem = await session.attempt(work)
            changing -= 1
            await load()
        }
    }

    private func load() async {
        // Until a change has got there, the NAS tells of how things were. It's read back after that.
        guard changing == 0 else { return }
        await session.load($tasks, round: $round) { try await $0.tasks() }
    }
}

/// One job: what it is, what it's doing or why it's waiting, how far along it is, and when it may run.
private struct TaskLine: View {
    var task: TaskRow
    /// Asked for by hand a moment ago: what to say about that.
    var asked: String?
    var setMode: (String) -> Void
    /// "Scan now" or "Back up now", on the jobs that can be started by hand.
    var start: (name: String, action: () -> Void)?

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: Upkeep.icon(task.icon))
                .font(.body)
                .foregroundStyle(task.state == "running" ? Theme.shared.accent : Theme.muted)
                .iconColumn(24)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                let bits = Self.bits(task)
                NameAndAmount(spacing: 22) {
                    // VoiceOver reads the whole job at its name, and the control beside it by itself
                    Upkeep.SideBySide {
                        Text(task.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        if task.state == "failed" { ToneChip(text: "Failed", tone: .over).fixedSize() }
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel([task.name, task.state == "failed" ? "Failed" : nil, Self.words(task), bits, asked]
                        .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", "))
                } amount: {
                    when
                }
                Group {
                    Text(Self.words(task)).font(.footnote).foregroundStyle(Theme.muted)
                    if !bits.isEmpty { Text(bits).font(.footnote).foregroundStyle(Theme.ink) }
                    if let asked { Text(asked).font(.footnote).foregroundStyle(Theme.muted) }
                    if let p = task.progress, p.count == 2, p[1] > 0 {
                        Meter(share: Double(min(p[0], p[1])) / Double(p[1]), warns: false).padding(.top, 3)
                    }
                }
                .accessibilityHidden(true)
            }
            .wordsColumn()
        }
    }

    /// At the end of the row: when this job may run, or the button that starts it.
    @ViewBuilder private var when: some View {
        if let mode = task.mode {
            Menu {
                Picker("When \(task.name) runs", selection: Binding(get: { mode }, set: { setMode($0) })) {
                    Text("Any time").tag("auto")
                    Text("At night").tag("night")
                    Text("Paused").tag("off")
                }
            } label: {
                HStack(spacing: 3) {
                    Text(Self.modeWord(mode))
                    Image(systemName: "chevron.up.chevron.down").font(.caption2.weight(.semibold))
                }
                .font(.footnote.weight(.medium))
                .foregroundStyle(Theme.shared.accent)
                // As the bare Choice: more room for a finger than the words take
                .padding(.vertical, 13)
                .contentShape(Rectangle())
            }
            .fixedSize()
            .padding(.vertical, -13)
            .accessibilityLabel("When \(task.name) runs")
            .accessibilityValue(Self.modeWord(mode))
        } else if let start, asked == nil, task.state != "running" {
            TextButton(start.name, small: true, action: start.action)
        }
    }

    nonisolated static func modeWord(_ mode: String) -> String {
        switch mode {
        case "night": "At night"
        case "off": "Paused"
        default: "Any time"
        }
    }

    /// What it's on right now while it runs; otherwise why it's waiting, or what it does.
    nonisolated static func words(_ task: TaskRow) -> String {
        if task.state == "running", !task.detail.isEmpty { return task.detail }
        return task.why.isEmpty ? task.what : task.why
    }

    /// "12 waiting · 30 of 120 · 96 done in the last hour · about 4 minutes left at this pace"
    nonisolated static func bits(_ task: TaskRow) -> String {
        // Jobs that are one long run, not a count of files: how many they did in an hour means nothing
        let once: Set<String> = ["scan", "measure", "backup", "update", "import", "cloud", "offsite"]
        var bits: [String] = []
        if let left = task.left, left > 0 { bits.append("\(left.formatted()) waiting") }
        if let p = task.progress, p.count == 2 { bits.append("\(p[0].formatted()) of \(p[1].formatted())") }
        if !once.contains(task.key) {
            if let hour = task.hour, hour > 0 {
                bits.append("\(hour.formatted()) done in the last hour")
            } else if let day = task.day, day > 0 {
                bits.append("\(day.formatted()) done in the last day")
            }
        }
        if let eta = task.eta, eta > 0 { bits.append("\(Upkeep.howLong(eta)) left at this pace") }
        if task.state != "running", let last = Upkeep.dayTime(Upkeep.moment(task.last), inLine: true) { bits.append("last \(last)") }
        return bits.joined(separator: " · ")
    }
}
