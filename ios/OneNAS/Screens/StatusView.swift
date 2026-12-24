import SwiftUI

/// How the NAS is doing, as a dashboard: how full it is and what OneNAS has read, then a card each
/// for the bit-rot check, the drives, OneNAS's own backups, what takes the space, the system
/// check, the apps on the NAS and OneNAS itself. The facts and words are the web app's Status,
/// with its System check, Apps and Updates pages folded in.
struct StatusView: View {
    @Environment(Session.self) private var session
    @State private var status: Loaded<Status> = .waiting
    @State private var problem: String?
    @State private var checking: Set<String> = []
    /// Every check is being run, one after another: the card counts along.
    @State private var sweep = false
    /// That run was told to stop after the check it's on.
    @State private var stopping = false
    /// What was just asked for that takes the NAS a while ("backup", "drives"), in the web app's words.
    @State private var said: [String: String] = [:]
    /// When to read everything again after such a thing.
    @State private var nudge: Nudge?
    @State private var allChecks = false
    @State private var allKinds = false
    @State private var allApps = false
    @State private var showsErrors = false

    struct Status {
        var side: Sidebar?
        var stats: Stats?
        var backups: Backups?
        var drives: DriveHealth?
        var integrity: Integrity?
        var apps: NasApps?
        var checks: SelfCheck?
        var updates: Updates?
    }

    /// A second look at everything, some seconds after asking for something slow.
    private struct Nudge: Equatable {
        var at: Date
        var seconds: Double
    }

    var body: some View {
        LoadedView(state: status, retry: load) { s in
            Upkeep.Scroll {
                if let disk = s.side?.disk, disk.total > 0 { storage(disk) }
                if let stats = s.stats { figures(stats) }
                if let words = said["scan"] { quiet(words).padding(.horizontal, 4) }
                // A card to each thing, side by side on a wide screen as Home's are
                CardColumns(spacing: 14) {
                    if let immich = s.stats?.immich {
                        TitledCard(title: "Connections") {
                            Upkeep.Fact(label: "Immich", value: immich ? "connected" : "not configured")
                        }
                    }
                    if let g = s.integrity { bitRot(g) }
                    if let d = s.drives { drives(d) }
                    TitledCard(title: "Storage pools", to: Page.pools.route) {
                        quiet("The RAID arrays, the volumes on them, and what to do when a drive goes missing.")
                    }
                    if let b = s.backups { backups(b, s.side?.backup) }
                    if let stats = s.stats, !stats.kinds.isEmpty { kinds(stats) }
                    if let stats = s.stats, !stats.errors.isEmpty { errors(stats) }
                    if let c = s.checks { checks(c) }
                    if let a = s.apps { apps(a) }
                    about(s)
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Status")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Scan now") {
                    slow("scan", "Scan queued; the worker picks it up within a minute.", after: 30) { try await $0.scanNow() }
                }
                .disabled(said["scan"] != nil)
                .accessibilityIdentifier("statusScan")
            }
        }
        .problem($problem)
        .task { await load() }
        .task(id: nudge) {
            guard let nudge else { return }
            try? await Task.sleep(for: .seconds(nudge.seconds))
            guard !Task.isCancelled else { return }
            said = [:]
            await load()
            self.nudge = nil
        }
    }

    // ---------------------------------------------------------------- at a glance

    /// How full the NAS is: the page's big number.
    private func storage(_ disk: DiskSpace) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 0) {
                Text(Words.size(disk.used) ?? "").font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                Text("used of \(Words.size(disk.total) ?? "")").font(.footnote).foregroundStyle(Theme.muted)
            }
            Meter(share: Double(disk.used) / Double(disk.total)).frame(maxWidth: 520)
        }
        .padding(.bottom, 4)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Storage: \(Words.size(disk.used) ?? "") used of \(Words.size(disk.total) ?? "")")
        .accessibilityIdentifier("statusStorage")
    }

    /// The web app's four numbers: what's indexed, what's been read through, what waits in Review,
    /// and whether files are being read at all.
    private func figures(_ stats: Stats) -> some View {
        let steps = Dictionary((stats.status ?? []).map { ($0.status ?? "", $0.n) }, uniquingKeysWith: +)
        let toExtract = (steps["new"] ?? 0).formatted(), toTag = (steps["extracted"] ?? 0).formatted()
        return Upkeep.Figures {
            Upkeep.Figure(label: "Indexed", value: stats.totals.n.formatted(), note: Words.size(stats.totals.bytes) ?? "")
            if stats.status != nil {
                Upkeep.Figure(label: "Fully processed", value: (steps["done"] ?? 0).formatted(), note: "\(toExtract) to extract · \(toTag) to tag")
            }
            NavigationLink(value: Route.page(.review)) {
                Upkeep.Figure(label: "Waiting for review", value: stats.pending.formatted(), note: "Review now", leads: true)
            }
            .buttonStyle(.plain)
            if let notes = stats.state {
                let down = notes.aiOk == "0"
                Upkeep.Figure(label: "Reading files", value: down ? "Offline" : "OK", note: Self.lastScan(notes), warns: down)
            }
        }
    }

    /// "Last scan today 3:04 PM · scanning"
    nonisolated static func lastScan(_ notes: Stats.Notes) -> String {
        // A note that isn't a moment is shown as it came: only none at all is "never"
        let when = Upkeep.dayTime(Upkeep.moment(notes.lastScan), inLine: true) ?? notes.lastScan.flatMap { $0.isEmpty ? nil : $0 } ?? "never"
        return "Last scan \(when)" + (notes.scanRunning == "1" ? " · scanning" : "")
    }

    /// How something is doing, said twice over: a mark in its color, and the words on a chip.
    private func standing(_ standing: Upkeep.Standing, _ words: String, tone: Tone?) -> some View {
        HStack(spacing: 8) {
            Upkeep.StandingMark(standing: standing)
            if let tone { ToneChip(text: words, tone: tone) } else { Chip(text: words) }
        }
        .accessibilityElement(children: .combine)
    }

    private func quiet(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted)
    }

    private func trouble(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.warn)
    }

    // ---------------------------------------------------------------- the bit-rot check

    /// The web app's words for a drive's SMART health, and how loudly to say them (nil: all is well).
    nonisolated static func health(_ status: String) -> (words: String, tone: Tone?) {
        switch status {
        case "ok": ("Healthy", nil)
        case "warn": ("Needs attention", .soon)
        case "fail": ("Failing", .over)
        default: ("No health data", .quiet)
        }
    }

    /// "1,204 of 1,300 files (93%) re-read and matched in the last 30 days."
    nonisolated static func reRead(_ g: Integrity) -> String {
        let share = g.files > 0 ? Int((Double(g.checked) / Double(g.files) * 100).rounded()) : 100
        return "\(g.checked.formatted()) of \(g.files.formatted()) files (\(share)%) re-read and matched in the last \(g.days) days."
    }

    /// The bit-rot check: how far it has got, and each file it found changed by itself with what
    /// can be done about it.
    private func bitRot(_ g: Integrity) -> some View {
        TitledCard(title: "Bit-rot check", warn: g.on && !g.issues.isEmpty) {
            if g.on {
                if g.issues.isEmpty {
                    standing(.good, "no problems", tone: nil)
                } else {
                    standing(.critical, g.issues.count == 1 ? "1 problem" : "\(g.issues.count) problems", tone: .over)
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text(Self.reRead(g)).font(.subheadline).foregroundStyle(Theme.ink)
                    Meter(share: g.files > 0 ? Double(g.checked) / Double(g.files) : 1, warns: false)
                    if let last = Upkeep.moment(g.last) { quiet("Last re-read \(Upkeep.ago(last)).") }
                }
                .accessibilityElement(children: .combine)
                if g.issues.isEmpty {
                    quiet("Each file is re-read every \(g.days) days, slowly, and compared with how it was when OneNAS first read it. A file that changed while its size and date didn't was damaged, not edited.")
                } else {
                    Upkeep.Lines(leading: true) {
                        ForEach(g.issues) { issue in damaged(issue) }
                    }
                    quiet("A file that changed while its size and date didn't was damaged, not edited. More than one or two of these, or new ones every month, usually means a disk or memory is failing: check Drives on this page, and the NAS's own disk health.")
                }
            } else {
                Upkeep.Fact(label: "Re-reading files", value: "Off")
                quiet("Turn it on in Settings, NAS settings, Backups, Bit-rot check and versions.")
            }
        }
    }

    /// A file the check found changed by itself. It opens the file where OneNAS still knows it.
    private func damaged(_ issue: IntegrityIssue) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if let id = issue.itemId {
                NavigationLink(value: Route.item(Item(id: id, path: issue.path, name: Upkeep.name(issue.path), ext: Upkeep.ending(issue.path), kind: nil, size: issue.size))) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(issue.path).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                            .lineLimit(3).truncationMode(.middle).multilineTextAlignment(.leading)
                        Spacer(minLength: 6)
                        Chevron()
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            } else {
                Text(issue.path).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(3).truncationMode(.middle)
            }
            quiet([issue.foundAt.flatMap { Words.day($0) }.map { "Found \($0)" }, Words.size(issue.size),
                   issue.hasGoodCopy ? "OneNAS has a good copy" : "no copy kept: restore it from your backup"]
                .compactMap { $0 }.joined(separator: " · "))
            Upkeep.Flow(spacing: 18) {
                if issue.hasGoodCopy {
                    AskingButton("Put back the good copy", question: "Put back the good copy OneNAS kept? The damaged file is replaced.",
                                 yes: "Put back the good copy") { change { try await $0.restoreGoodCopy(issue.id) } }
                        .fontWeight(.semibold)
                }
                AskingButton("It's fine", question: "Mark this file as changed on purpose? Its contents now become the ones it's checked against.",
                             yes: "It's fine") { change { try await $0.acceptChange(issue.id) } }
                    .accessibilityHint("You changed it with something that kept its date")
            }
            .font(.subheadline)
            .buttonStyle(.borderless)
            .tint(Theme.shared.accent)
        }
    }

    // ---------------------------------------------------------------- the drives

    /// A drive's place on the four steps: no data is not a step.
    nonisolated static func standing(drive status: String) -> Upkeep.Standing {
        switch status {
        case "ok": .good
        case "warn": .caution
        case "fail": .critical
        default: .unknown
        }
    }

    private func drives(_ d: DriveHealth) -> some View {
        let ailing = d.drives.contains { $0.status == "warn" || $0.status == "fail" }
        return TitledCard(title: "Drives", note: d.drives.isEmpty ? nil : Upkeep.count(d.drives.count, "drive", "drives"), warn: ailing) {
            if d.drives.isEmpty {
                CardEmpty(icon: "internaldrive", text: d.note?.isEmpty == false ? d.note ?? "" : "No drive reports yet.")
            } else {
                Upkeep.Lines {
                    ForEach(d.drives) { drive in
                        // As on the web, each opens the drive's own page
                        NavigationLink { DriveView(drive: drive) } label: {
                            HStack(alignment: .top, spacing: 10) {
                                Upkeep.StandingMark(standing: Self.standing(drive: drive.status))
                                VStack(alignment: .leading, spacing: 3) {
                                    Upkeep.NameAndChips {
                                        Text(drive.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                                    } chips: {
                                        let health = Self.health(drive.status)
                                        if let tone = health.tone { ToneChip(text: health.words, tone: tone) } else { Chip(text: health.words) }
                                    }
                                    quiet(Self.facts(drive))
                                    if !drive.notes.isEmpty {
                                        Text(drive.notes.joined(separator: " · ")).font(.footnote)
                                            .foregroundStyle(drive.status == "fail" ? Theme.warn : Theme.muted)
                                    }
                                }
                                .multilineTextAlignment(.leading)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                Chevron().padding(.top, 3)
                            }
                            .contentShape(Rectangle())
                            .accessibilityElement(children: .combine)
                        }
                        .buttonStyle(.plain)
                    }
                }
                if let note = d.note, !note.isEmpty { quiet(note) }
            }
            if let words = said["drives"] {
                quiet(words)
            } else if d.online {
                Button("Check now") {
                    slow("drives", "Reading the drives. This takes up to a minute.", after: 45) { try await $0.act("/api/drives/check") }
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
            quiet((Upkeep.dayTime(Upkeep.moment(d.checked), inLine: true).map { "Checked \($0). " } ?? "")
                  + "Read once an hour. A drive that needs attention or is failing sends an alert if “Disk” alerts are on.")
        }
    }

    /// "sda · 3.6 TB · serial …K4XZ · 34°C · 412 days powered on · 3% worn"
    nonisolated static func facts(_ drive: Drive) -> String {
        [drive.device?.isEmpty == false ? drive.device : nil,
         Words.size(drive.size),
         drive.serial?.isEmpty == false ? drive.serial.map { "serial …\($0)" } : nil,
         drive.temp.map { "\($0)°C" },
         drive.hours.map { "\(Int((Double($0) / 24).rounded()).formatted()) days powered on" },
         drive.wear.map { "\($0)% worn" }]
            .compactMap { $0 }.joined(separator: " · ")
    }

    // ---------------------------------------------------------------- OneNAS's own backups

    /// Where the newest backup stands on the four steps: none at all is serious, one that failed
    /// is worse.
    nonisolated static func standing(backup state: String?) -> Upkeep.Standing {
        switch state {
        case "ok": .good
        case "failed": .critical
        case "off": .serious
        default: .unknown
        }
    }

    private func backups(_ b: Backups, _ side: SidebarBackup?) -> some View {
        let last = b.files.first
        let made = last.flatMap { Upkeep.moment("\($0.day)T\($0.time)") }
        let old = made.map { Date.now.timeIntervalSince($0) > 2 * 86_400 } ?? false
        return TitledCard(title: "Backups of OneNAS", warn: side?.isBad == true || b.verify?.ok == false) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Upkeep.StandingMark(standing: Self.standing(backup: side?.state))
                    Text(side?.label ?? "Backups").font(.subheadline.weight(.semibold))
                        .foregroundStyle(side?.isBad == true ? Theme.warn : Theme.ink)
                }
                .accessibilityElement(children: .combine)
                if !b.online {
                    trouble("The backup service isn't running on the NAS. Run install.sh on the NAS once to add it.")
                } else if b.status?.state == "running" {
                    quiet("Backing up now…")
                } else if b.status?.state == "failed" {
                    trouble("Last backup failed: \(b.status?.message ?? "")")
                }
            }
            if let last {
                VStack(alignment: .leading, spacing: 6) {
                    Upkeep.Fact(label: "Last", value: "\(Upkeep.dayTime(made) ?? "\(last.day) \(last.time)") (\(Words.size(last.bytes) ?? ""))")
                    if old { trouble("More than 2 days old") }
                    Upkeep.Fact(label: "Kept", value: "\(b.count) (newest \(b.keep)), \(Words.size(b.totalBytes) ?? "") in all")
                }
                restoreCheck(b)
            } else {
                quiet("No backups yet.")
            }
            if b.online {
                if let words = said["backup"] {
                    quiet(words)
                } else {
                    Upkeep.Flow {
                        Button("Back up now") {
                            slow("backup", "Backing up. It takes a minute or so.", after: 8) { try await $0.act("/api/backups/run") }
                        }
                        if last != nil {
                            Button("Test a restore now") {
                                slow("backup", "Restoring the newest backup into a scratch database. It takes a minute or so.", after: 20) { try await $0.act("/api/backups/verify") }
                            }
                        }
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                }
            }
            quiet(Self.backupRule(b))
        }
    }

    /// Whether the newest backup has been restored for real: the only way to know it's a backup.
    @ViewBuilder
    private func restoreCheck(_ b: Backups) -> some View {
        let when = Upkeep.moment(b.verify?.at)?.formatted(date: .abbreviated, time: .shortened)
        VStack(alignment: .leading, spacing: 6) {
            if let v = b.verify, let ok = v.ok {
                if ok {
                    Chip(text: "restore checked")
                    Text("\(v.file ?? "The newest backup") restored into a scratch database\(when.map { " on \($0)" } ?? ""), with \((v.items ?? 0).formatted()) file records.")
                        .font(.footnote).foregroundStyle(Theme.ink)
                } else {
                    ToneChip(text: "restore check failed", tone: .over)
                    trouble([v.message, when.map { "(\($0))" }].compactMap { $0 }.joined(separator: " "))
                }
            } else {
                Text("The newest backup hasn't been test-restored yet.").font(.footnote).foregroundStyle(Theme.ink)
            }
            quiet("Checked by itself every \(b.verifyDays ?? 30) days.")
        }
    }

    /// What these backups are, and aren't: the web app's words under the card.
    nonisolated static func backupRule(_ b: Backups) -> String {
        let ran = b.status?.state == "done" ? Upkeep.dayTime(Upkeep.moment(b.status?.at), inLine: true).map { " Last run \($0)." } ?? "" : ""
        guard let hour = b.hour, let dir = b.dir else {
            return "OneNAS's database (tags, summaries, filing history, settings) and its .env. Your files aren't copied." + ran
        }
        return "Every night at \(hour):00: OneNAS's database (tags, summaries, filing history, settings) and its .env, into \(dir). Your files aren't copied. Set BACKUP_DIR in .env to another disk so a failed drive can't take them too." + ran
    }

    // ---------------------------------------------------------------- what takes the space

    private func kinds(_ stats: Stats) -> some View {
        let top = Double(max(1, stats.kinds.map(\.bytes).max() ?? 1))
        return TitledCard(title: "Storage by type", to: Page.analytics.route) {
            VStack(alignment: .leading, spacing: 11) {
                ForEach(allKinds ? stats.kinds : Array(stats.kinds.prefix(8)), id: \.self) { kind in
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(Upkeep.kind(kind.kind)).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(1)
                            Spacer(minLength: 6)
                            Text("\(kind.n.formatted()) · \(Words.size(kind.bytes) ?? "")")
                                .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1).layoutPriority(1)
                        }
                        Meter(share: Double(kind.bytes) / top, warns: false)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            if stats.kinds.count > 8 { Upkeep.More(total: stats.kinds.count, open: $allKinds) }
        }
    }

    /// Files OneNAS couldn't read, the latest of them with why. Closed until asked for: it's a
    /// list to work through, not something to see every time.
    private func errors(_ stats: Stats) -> some View {
        let total = stats.status?.first { $0.status == "error" }?.n ?? stats.errors.count
        return TitledCard(title: "Recent errors", note: "\(total.formatted()) total") {
            DisclosureGroup(isExpanded: $showsErrors) {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(stats.errors, id: \.self) { e in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(e.path).font(.footnote).foregroundStyle(Theme.ink)
                            if let why = e.error, !why.isEmpty { Text(why).font(.caption).foregroundStyle(Theme.warn) }
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 10)
            } label: {
                Text(Upkeep.count(total, "file couldn't be read", "files couldn't be read"))
                    .font(.subheadline).foregroundStyle(Theme.ink)
            }
            .tint(Theme.shared.accent)
        }
    }

    // ---------------------------------------------------------------- the system check

    /// A check's place on the four steps. Not set up, and never run, are not steps.
    nonisolated static func standing(check state: String?) -> Upkeep.Standing {
        switch state {
        case "ok": .good
        case "warn": .caution
        case "fail": .critical
        default: .unknown
        }
    }

    /// Where to go about a check that isn't well, or isn't set up. None for what's on this page.
    static func way(from check: CheckRow) -> Route? {
        guard let state = check.state, state != "ok", let link = check.link,
              let to = Route.link(link, title: check.name), to != Page.status.route else { return nil }
        return to
    }

    /// The web app's word for how a check came out.
    nonisolated static func verdict(_ state: String?) -> String {
        switch state {
        case "ok": "Works"
        case "warn": "Look at this"
        case "fail": "Doesn't work"
        case "off": "Not set up"
        default: "Not checked yet"
        }
    }

    /// What the web app says above its checks: how the last run came out, or how this one is going.
    nonisolated static func summary(_ checks: [CheckRow], running: String?, stopping: Bool = false) -> (title: String, note: String) {
        func n(_ state: String) -> Int { checks.filter { $0.state == state }.count }
        if let running {
            let at = (checks.firstIndex { $0.key == running } ?? 0) + 1
            return ("Checking \(at) of \(checks.count)", stopping ? "Stopping after this one." : "The AI can take a minute if its model has to load.")
        }
        guard checks.contains(where: { $0.state != nil }) else {
            return ("Not run yet", "Takes about a minute. It sends one test alert, and changes nothing.")
        }
        let bad = n("fail"), meh = n("warn"), off = n("off")
        let title = bad > 0 ? "\(bad) \(bad == 1 ? "thing doesn't" : "things don't") work"
            : meh > 0 ? "Everything works, \(meh) \(meh == 1 ? "thing" : "things") to look at" : "Everything works"
        let last = Upkeep.dayTime(Upkeep.moment(checks.compactMap(\.at).max()), inLine: true)
        return (title, "\(n("ok")) working" + (off > 0 ? ", \(off) not set up" : "") + (last.map { " · last checked \($0)" } ?? ""))
    }

    private func checks(_ c: SelfCheck) -> some View {
        let head = Self.summary(c.checks, running: sweep ? checking.first : nil, stopping: stopping)
        // What needs a look is always out; the ones that work are a tap away
        let shown = allChecks ? c.checks : c.checks.filter { $0.state == "fail" || $0.state == "warn" || checking.contains($0.key) }
        return TitledCard(title: "System check", warn: c.checks.contains { $0.state == "fail" }) {
            VStack(alignment: .leading, spacing: 3) {
                Text(head.title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                quiet(head.note)
            }
            .accessibilityElement(children: .combine)
            if !shown.isEmpty {
                Upkeep.Lines(leading: true) {
                    ForEach(shown) { check in checkRow(check) }
                }
            }
            Upkeep.Flow(spacing: 16) {
                if sweep {
                    Button("Stop") { stopping = true }
                        .buttonStyle(.bordered)
                        .disabled(stopping)
                } else {
                    Button("Check everything") { Task { await runChecks(c.checks) } }
                        .buttonStyle(.bordered)
                        .disabled(!checking.isEmpty)
                        .accessibilityIdentifier("statusCheckEverything")
                }
                Upkeep.More(total: c.checks.count, open: $allChecks)
            }
            .controlSize(.small)
        }
    }

    private func checkRow(_ check: CheckRow) -> some View {
        let busy = checking.contains(check.key)
        return HStack(alignment: .top, spacing: 10) {
            if busy {
                ProgressView().iconColumn(24)
            } else {
                Upkeep.StandingMark(standing: Self.standing(check: check.state))
            }
            VStack(alignment: .leading, spacing: 3) {
                let verdict = busy ? "Checking…" : Self.verdict(check.state)
                let lead = check.state == "off" ? "To use it:" : "What to do:"
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    // VoiceOver reads the whole check at its name, and the button beside it by itself
                    Text(check.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        .accessibilityLabel(busy ? "\(check.name), \(verdict)"
                                            : [check.name, verdict, check.said, check.fix.isEmpty ? "" : "\(lead) \(check.fix)"]
                                                .filter { !$0.isEmpty }.joined(separator: ", "))
                    Spacer(minLength: 6)
                    Button(check.state == nil ? "Check" : "Again") { Task { await runChecks([check]) } }
                        .font(.footnote.weight(.medium))
                        .buttonStyle(.borderless)
                        .tint(Theme.shared.accent)
                        .disabled(!checking.isEmpty)
                        .accessibilityLabel("\(check.state == nil ? "Check" : "Check again"): \(check.name)")
                }
                Group {
                    quiet(verdict)
                    if !busy, !check.said.isEmpty { Text(check.said).font(.footnote).foregroundStyle(Theme.ink) }
                    if !busy, !check.fix.isEmpty {
                        Text("\(Text(lead).fontWeight(.semibold)) \(check.fix)").font(.footnote).foregroundStyle(Theme.ink)
                    }
                }
                .accessibilityHidden(true)
                if !busy, let to = Self.way(from: check) {
                    Insight.PageLink(title: check.state == "off" ? "Set it up" : "Open", to: to)
                        .accessibilityLabel("\(check.state == "off" ? "Set up" : "Open where to fix"): \(check.name)")
                }
            }
        }
    }

    /// Tries each part for real, one after another, as the web app does. A check that couldn't be
    /// asked for at all is one that doesn't work.
    private func runChecks(_ checks: [CheckRow]) async {
        guard let c = session.client else { return }
        stopping = false
        sweep = checks.count > 1
        for check in checks {
            if stopping { break }
            checking.insert(check.key)
            var row = check
            do {
                row = try await c.runCheck(check.key)
            } catch APIError.notSignedIn {
                checking.remove(check.key)
                session.ended()
                break
            } catch {
                row.state = "fail"
                row.said = "The check couldn't finish: \(error.localizedDescription)"
                row.fix = ""
                row.link = nil
            }
            if var now = status.value, let i = now.checks?.checks.firstIndex(where: { $0.key == row.key }) {
                now.checks?.checks[i] = row
                status = .here(now)
            }
            checking.remove(check.key)
        }
        sweep = false
        stopping = false
    }

    // ---------------------------------------------------------------- the apps, and OneNAS

    /// The web app's chip for a container: what it's doing, and how loudly to say so (nil: it's running).
    nonisolated static func state(_ app: NasApp) -> (words: String, tone: Tone?) {
        switch (app.state, app.health) {
        case ("running", "unhealthy"): ("Unhealthy", .over)
        case ("running", "starting"): ("Starting", .soon)
        case ("running", _): ("Running", nil)
        case ("restarting", _): ("Restarting over and over", .over)
        case ("exited", _): (app.exitCode ?? 0) != 0 ? ("Stopped (error \(app.exitCode ?? 0))", .over) : ("Stopped", .quiet)
        default: (app.state, .quiet)
        }
    }

    private func apps(_ a: NasApps) -> some View {
        // The ones that need a look come first, so cutting the list short never hides them
        let ordered = a.apps.filter { a.problems.contains($0.name) } + a.apps.filter { !a.problems.contains($0.name) }
        return TitledCard(title: "Apps on the NAS", note: a.apps.isEmpty ? nil : Upkeep.count(a.apps.count, "container", "containers"), to: Page.apps.route,
                          warn: !a.problems.isEmpty) {
            if !a.online {
                trouble("OneNAS's updater service isn't running, and it's what reads Docker. Run install.sh on the NAS once (or update OneNAS) to add it.")
            }
            if !a.problems.isEmpty {
                Text("Needs a look: \(a.problems.joined(separator: ", "))").font(.footnote.weight(.semibold)).foregroundStyle(Theme.warn)
            }
            if !ordered.isEmpty {
                Upkeep.Lines(leading: !a.online || !a.problems.isEmpty) {
                    ForEach(allApps ? ordered : Array(ordered.prefix(8))) { app in
                        VStack(alignment: .leading, spacing: 3) {
                            Upkeep.NameAndChips {
                                Text(app.service?.isEmpty == false ? app.service ?? app.name : app.name)
                                    .font(.subheadline).foregroundStyle(Theme.ink)
                            } chips: {
                                let state = Self.state(app)
                                if let tone = state.tone { ToneChip(text: state.words, tone: tone) } else { Chip(text: state.words) }
                                if app.update == true { ToneChip(text: "Update", tone: .soon) }
                            }
                            let more = Self.more(app)
                            if !more.isEmpty { quiet(more) }
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                if ordered.count > 8 { Upkeep.More(total: ordered.count, open: $allApps) }
            } else if a.online {
                CardEmpty(icon: "shippingbox", text: "No containers reported yet. Give it a minute.")
            }
        }
    }

    /// "up for 3 h · 2 restarts"
    nonisolated static func more(_ app: NasApp) -> String {
        [app.state == "running" ? app.upSeconds.map { "up for \(Upkeep.upFor($0))" } : nil,
         (app.restarts ?? 0) > 0 ? Upkeep.count(app.restarts ?? 0, "restart", "restarts") : nil]
            .compactMap { $0 }.joined(separator: " · ")
    }

    /// OneNAS itself: the version it's on, and whether a newer one is out.
    private func about(_ s: Status) -> some View {
        let version = s.updates?.current ?? s.side?.version ?? ""
        return TitledCard(title: "OneNAS") {
            VStack(alignment: .leading, spacing: 8) {
                Upkeep.Fact(label: "Installed", value: version.isEmpty ? "–" : "v\(version)")
                if let u = s.updates { Upkeep.Fact(label: "Latest on GitHub", value: u.latest.isEmpty ? "–" : u.latest) }
            }
            if let u = s.updates {
                VStack(alignment: .leading, spacing: 6) {
                    if u.available {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: "arrow.down.circle").foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
                            Text("Version \(u.latest) is ready. Update from OneNAS in a browser.").font(.subheadline).foregroundStyle(Theme.ink)
                        }
                    } else if !u.latest.isEmpty {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: "checkmark").foregroundStyle(Theme.muted).accessibilityHidden(true)
                            Text("You're on the latest version.").font(.subheadline).foregroundStyle(Theme.ink)
                        }
                    }
                    quiet(Upkeep.dayTime(Upkeep.moment(u.checked), inLine: true).map { "Checked \($0)" } ?? "Not checked yet")
                    if !u.error.isEmpty { trouble(u.error) }
                }
                Button("Check for updates") { change { try await $0.act("/api/updates/check") } }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
            }
        }
    }

    // ---------------------------------------------------------------- asking and loading

    /// Asks for something the NAS takes a while over. The web app says so in a toast and looks
    /// again later; here the words stand on the card until that second look.
    private func slow(_ key: String, _ words: String, after seconds: Double, _ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            let failed = await session.attempt(work)
            problem = failed
            if failed == nil {
                said[key] = words
                nudge = Nudge(at: .now, seconds: seconds)
            }
            await load()
        }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($status) { c in
            async let side = try? c.sidebar()
            async let stats = try? c.stats()
            async let backups = try? c.backups()
            async let drives = try? c.drives()
            async let integrity = try? c.integrity()
            async let apps = try? c.nasApps()
            async let checks = try? c.selfCheck()
            async let updates = try? c.updates()
            let s = await Status(side: side, stats: stats, backups: backups, drives: drives, integrity: integrity, apps: apps, checks: checks, updates: updates)
            if s.side == nil && s.stats == nil { _ = try await c.sidebar() }      // say why, when nothing came back
            return s
        }
    }
}
