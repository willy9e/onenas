import SwiftUI

/// How the NAS is doing, as a dashboard: how full it is and what OneNAS has read, then a card each
/// for how files come in, the bit-rot check, the pools and drives, OneNAS's own backups, what the AI
/// has read, what takes the space, the system check, the apps on the NAS and OneNAS itself. The
/// facts and words are the web app's Status, with its System check, Apps and Updates pages folded
/// in. Its cards can be left out, and it can look again by itself, as this account's options say.
struct StatusView: View {
    @Environment(Session.self) private var session
    /// The way on to the rest of the page's options.
    @Environment(Router.self) private var router: Router?
    @AccountOption("status.hidden") private var hidden: [String]
    /// Every how many seconds it looks again by itself; 0 is never.
    @AccountOption("status.refresh") private var refresh: Int
    @State private var status: Loaded<Status> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    /// What's on its way to the NAS ("backup", "updates"): its button waits until that has answered.
    @State private var asking: Set<String> = []
    /// What the NAS was just asked for that takes it a while ("backup", "drives"): the web app's
    /// words for it, which stand on its card until there's something to see, and when that is.
    @State private var said: [String: (words: String, due: Date)] = [:]
    /// Goes up with each of those: the wait for the one that's due first starts over.
    @State private var asks = 0
    @State private var allIssues = false
    @State private var allChecks = false
    @State private var allKinds = false
    @State private var allApps = false
    @State private var showsErrors = false

    struct Status {
        var side: Sidebar?
        var numbers: Insight.Counts?
        var intake: Insight.Intake?
        var backups: Backups?
        var storage: Insight.Storage?
        var drives: DriveHealth?
        var integrity: Integrity?
        var apps: NasApps?
        var checks: SelfCheck?
        var updates: Updates?
        /// The parts that couldn't be read this time: what the page shows of them is from before.
        var unread: [String] = []

        var stats: Stats? { numbers?.stats }
    }

    /// The system check as it runs, for this sign-in.
    private var run: Upkeep.Checkup.Run { Upkeep.Checkup.shared.run(of: session.client) }

    var body: some View {
        LoadedView(state: status, retry: load) { s in
            Upkeep.Scroll {
                if let words = Self.unread(s.unread) { quiet(words).padding(.horizontal, 4) }
                if shows("stats") {
                    if let disk = s.side?.disk, disk.total > 0 { storage(disk) }
                    if let stats = s.stats { figures(stats) }
                }
                if let one = said["scan"] { quiet(one.words).padding(.horizontal, 4) }
                // A card to each thing, side by side on a wide screen as Home's are
                FoldedCards {
                    if shows("connections"), let immich = s.stats?.immich {
                        TitledCard(title: "Connections") {
                            Upkeep.Fact(label: "Immich", value: immich ? "connected" : "not configured")
                        }
                    }
                    if shows("inbox"), let intake = s.intake { inbox(intake) }
                    if shows("integrity"), let g = s.integrity { bitRot(g) }
                    if shows("pools") { StatusPoolsCard(storage: s.storage) }
                    if shows("drives"), let d = s.drives { drives(d) }
                    if shows("backups"), let b = s.backups { backups(b, s.side?.backup) }
                    if shows("details"), let numbers = s.numbers { details(numbers) }
                    if shows("kinds"), let stats = s.stats, !stats.kinds.isEmpty { kinds(stats) }
                    if shows("categories"), let all = s.numbers?.categories, !all.isEmpty { StatusCategoriesCard(categories: all) }
                    if shows("errors"), let stats = s.stats, !stats.errors.isEmpty { errors(stats) }
                    // The web app has a page of its own for each of these, so they aren't among its cards to leave out
                    if let c = s.checks { checks(c) }
                    if let a = s.apps { apps(a) }
                    about(s)
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Status")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Scan now") {
                    slow("scan", "Scan queued; the worker picks it up within a minute.", after: 30) { try await $0.scanNow() }
                }
                .disabled(asking.contains("scan") || said["scan"] != nil)
                .accessibilityIdentifier("statusScan")
            }
            ToolbarItem(placement: .topBarTrailing) { cardsMenu }
        }
        .problem($problem)
        // The check goes on without this page, so it may have something to say from before it opened
        .onChange(of: run.trouble, initial: true) {
            guard let words = run.trouble else { return }
            problem = words
            Upkeep.Checkup.shared.wasHeard()
        }
        .task { await load() }
        .task(id: asks) { await lookAgain() }
        // As often as this account wants it, and never more than the web app does
        .keepsCurrent(every: Double(max(15, refresh)), while: refresh > 0, load)
    }

    private func shows(_ card: String) -> Bool { !hidden.contains(card) }

    /// The web app's "Cards" to hide, said the other way round: a tick is a card that shows.
    private var cardsMenu: some View {
        Menu {
            Section("Show") {
                ForEach(Options.list(.statusCards, config: session.config)) { card in
                    Toggle(card.words, isOn: Binding(get: { shows(card.value) }, set: { on in hidden = hidden.filter { $0 != card.value } + (on ? [] : [card.value]) }))
                }
            }
            // Several can be ticked without opening the menu again for each
            .menuActionDismissBehavior(.disabled)
            Section {
                Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("status")) }
            }
        } label: {
            Label("What this page shows", systemImage: "slider.horizontal.3")
        }
        .accessibilityIdentifier("statusCards")
    }

    // ---------------------------------------------------------------- at a glance

    /// How full the NAS is: the page's big number.
    private func storage(_ disk: DiskSpace) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            BigNumber(value: Words.size(disk.used) ?? "", words: "used of \(Words.size(disk.total) ?? "")")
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
                // It's the AI that reads them, which has a page of its own where it's an add-on that's on
                if session.config?.has(addon: "ai") == true {
                    NavigationLink(value: Route.web(route: "ai", title: "AI")) {
                        Upkeep.Figure(label: "AI", value: down ? "Offline" : "OK", note: Self.lastScan(notes), warns: down, way: "Open AI")
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("statusAI")
                } else {
                    Upkeep.Figure(label: "Reading files", value: down ? "Offline" : "OK", note: Self.lastScan(notes), warns: down)
                }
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
        Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }

    private func trouble(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
    }

    // ---------------------------------------------------------------- what comes in, and what's read

    private func inbox(_ intake: Insight.Intake) -> some View {
        StatusInboxCard(intake: intake, mailWords: said["mail"]?.words, scanWords: said["scans"]?.words,
                        isAsking: (asking.contains("mail"), asking.contains("scans"))) {
            slow("mail", "Checking email…", after: 8) { try await $0.act("/api/mail/check") }
        } checkScans: {
            slow("scans", after: 20) { "\(Upkeep.count(try await $0.queue(.scans), "PDF", "PDFs")) queued." }
        }
    }

    private func details(_ numbers: Insight.Counts) -> some View {
        StatusDetailsCard(numbers: numbers, detailWords: said["details"]?.words, errorWords: said["errors"]?.words,
                          isAsking: (asking.contains("details"), asking.contains("errors"))) {
            slow("details", after: 12) { StatusDetailsCard.queued(try await $0.queue(.keyDetails)) }
        } retry: {
            // The NAS counts its files again every 20 seconds, and would still have as many errors before that
            slow("errors", after: 22) { StatusDetailsCard.queued(try await $0.queue(.errors)) }
        }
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
                    standing(.critical, Upkeep.count(g.issues.count, "problem", "problems"), tone: .over)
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
                        ForEach(allIssues ? g.issues : Array(g.issues.prefix(8))) { issue in damaged(issue) }
                    }
                    if g.issues.count > 8 { Upkeep.More(total: g.issues.count, open: $allIssues) }
                    quiet("A file that changed while its size and date didn't was damaged, not edited. More than one or two of these, or new ones every month, usually means a disk or memory is failing: check Drives on this page, and the NAS's own disk health.")
                }
            } else {
                Upkeep.Fact(label: "Re-reading files", value: "Off")
                quiet("Turn it on in Settings, NAS settings, Backups, Bit-rot check and versions.")
            }
        }
    }

    /// When it was found, how big it is, and whether there's a good copy of it.
    nonisolated static func about(_ issue: IntegrityIssue) -> String {
        [issue.foundAt.flatMap { Words.day($0) }.map { "Found \($0)" }, Words.size(issue.size), issue.isUnreadable ? "can't be read" : nil,
         issue.hasGoodCopy ? "OneNAS has a good copy" : "no copy kept: restore it from your backup"]
            .compactMap { $0 }.joined(separator: " · ")
    }

    /// A file the check found changed by itself, or couldn't read. It opens the file where OneNAS still knows it.
    private func damaged(_ issue: IntegrityIssue) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if let id = issue.itemId {
                NavigationLink(value: Route.item(Item(id: id, path: issue.path, name: Upkeep.name(issue.path), ext: Upkeep.ending(issue.path), kind: nil, size: issue.size))) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(issue.path).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                            .lineLimit(3, large: nil).truncationMode(.middle).multilineTextAlignment(.leading)
                        Spacer(minLength: 6)
                        Chevron()
                    }
                    // A path is often one line, which is little to hit
                    .padding(.vertical, 12)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -12)
            } else {
                Text(issue.path).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(3, large: nil).truncationMode(.middle)
            }
            quiet(Self.about(issue))
            Filing.Buttons {
                if issue.hasGoodCopy {
                    AskingButton("Put back the good copy", question: "Put back the good copy OneNAS kept? The damaged file is replaced.",
                                 yes: "Put back the good copy") { change { try await $0.restoreGoodCopy(issue.id) } }
                        .fontWeight(.semibold)
                }
                AskingButton("It's fine", question: issue.isUnreadable
                                ? "Have you put a good copy in its place? Its contents now become the ones it's checked against."
                                : "Mark this file as changed on purpose? Its contents now become the ones it's checked against.",
                             yes: "It's fine") { change { try await $0.acceptChange(issue.id) } }
                    .accessibilityHint(issue.isUnreadable ? "You've put a good copy in its place" : "You changed it with something that kept its date")
            }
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
                        PageLink { DriveView(drive: drive) } label: {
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
                                .wordsColumn()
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
            if let one = said["drives"] {
                quiet(one.words)
            } else if d.online {
                Button("Check now") {
                    slow("drives", "Reading the drives. This takes up to a minute.", after: 45) { try await $0.act("/api/drives/check") }
                }
                .buttonStyle(.quiet)
                .disabled(asking.contains("drives"))
            }
            quiet((Upkeep.dayTime(Upkeep.moment(d.checked), inLine: true).map { "Checked \($0). " } ?? "")
                  + "Read once an hour. A drive that needs attention or is failing sends an alert if “Disk” alerts are on.")
        }
    }

    /// "sda · 3.6 TB · serial …K4XZ · 34°C · 412 days powered on · 3% worn"
    nonisolated static func facts(_ drive: Drive) -> String {
        [drive.device?.isEmpty == false ? drive.device : nil,
         Words.size(drive.size),
         drive.serial?.isEmpty == false ? drive.serial.map { "serial …\u{2060}\($0)" } : nil,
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
                if let one = said["backup"] {
                    quiet(one.words)
                } else {
                    Flow {
                        Button("Back up now") {
                            slow("backup", "Backing up. It takes a minute or so.", after: 8) { try await $0.act("/api/backups/run") }
                        }
                        if last != nil {
                            Button("Test a restore now") {
                                slow("backup", "Restoring the newest backup into a scratch database. It takes a minute or so.", after: 20) { try await $0.act("/api/backups/verify") }
                            }
                        }
                    }
                    .buttonStyle(.quiet)
                    .disabled(asking.contains("backup"))
                }
            }
            quiet(Self.backupRule(b))
        }
    }

    /// Whether the newest backup has been restored for real: the only way to know it's a backup.
    @ViewBuilder
    private func restoreCheck(_ b: Backups) -> some View {
        let when = Upkeep.moment(b.verify?.at)?.asMoment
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
                        NameAndAmount(spacing: 22) {
                            Text(Upkeep.kind(kind.kind)).font(.subheadline).foregroundStyle(Theme.ink)
                        } amount: {
                            Text("\(kind.n.formatted()) · \(Words.size(kind.bytes) ?? "")")
                                .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1, large: nil)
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
    nonisolated static func way(from check: CheckRow) -> Route? {
        guard let state = check.state, state != "ok", let link = check.link else { return nil }
        switch link {
        // Where this app's own page of that name hasn't got what the check says to do
        case "#/photos": return .web(route: "settings/ai", title: "Smart features")
        case "#/settings/drives": return Page.pools.route
        // Back up now and Test a restore now are on this page, on the card for the backups
        case "#/settings/backups": return nil
        // Put right by a button beside the check, on the check's own page
        case _ where link.hasPrefix("act:"): return .web(route: "check", title: "System check")
        default:
            guard let to = Route.link(link, title: check.name), to != Page.status.route else { return nil }
            return to
        }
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
        let title = bad > 0 ? "\(Upkeep.count(bad, "thing doesn't", "things don't")) work"
            : meh > 0 ? "Everything works, \(Upkeep.count(meh, "thing", "things")) to look at" : "Everything works"
        let last = Upkeep.dayTime(Upkeep.moment(checks.compactMap(\.at).max()), inLine: true)
        return (title, "\(n("ok")) working" + (off > 0 ? ", \(off) not set up" : "") + (last.map { " · last checked \($0)" } ?? ""))
    }

    /// The checks as the NAS listed them, each as this run found it. The list may be the newer of
    /// the two: the check was made again since, from here or in a browser.
    nonisolated static func latest(_ listed: [CheckRow], found: [String: CheckRow]) -> [CheckRow] {
        listed.map { row in
            guard let new = found[row.key], (new.at ?? "") >= (row.at ?? "") else { return row }
            return new
        }
    }

    private func checks(_ c: SelfCheck) -> some View {
        let run = run, all = Self.latest(c.checks, found: run.found)
        let head = Self.summary(all, running: run.isRound ? run.at : nil, stopping: run.stopping)
        // What needs a look is always out; the ones that work are a tap away
        let shown = allChecks ? all : all.filter { $0.state == "fail" || $0.state == "warn" || $0.key == run.at }
        return TitledCard(title: "System check", to: Route.web(route: "check", title: "System check"), warn: all.contains { $0.state == "fail" }) {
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
            Flow(spacing: 16) {
                if run.isRound {
                    Button("Stop") { Upkeep.Checkup.shared.stopSoon() }
                        .buttonStyle(.quiet)
                        .disabled(run.stopping)
                } else {
                    Button("Check everything") { Upkeep.Checkup.shared.start(c.checks, in: session) }
                        .buttonStyle(.quiet)
                        .disabled(run.at != nil)
                        .accessibilityIdentifier("statusCheckEverything")
                }
                Upkeep.More(total: c.checks.count, open: $allChecks)
            }
        }
    }

    private func checkRow(_ check: CheckRow) -> some View {
        let busy = run.at == check.key
        return HStack(alignment: .top, spacing: 10) {
            if busy {
                ProgressView().iconColumn(24)
            } else {
                Upkeep.StandingMark(standing: Self.standing(check: check.state))
            }
            VStack(alignment: .leading, spacing: 3) {
                let verdict = busy ? "Checking…" : Self.verdict(check.state)
                let lead = check.state == "off" ? "To use it:" : "What to do:"
                NameAndAmount(spacing: 22) {
                    // VoiceOver reads the whole check at its name, and the button beside it by itself
                    Text(check.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        .accessibilityLabel(busy ? "\(check.name), \(verdict)"
                                            : [check.name, verdict, check.said, check.fix.isEmpty ? "" : "\(lead) \(check.fix)"]
                                                .filter { !$0.isEmpty }.joined(separator: ", "))
                } amount: {
                    TextButton(check.state == nil ? "Check" : "Again", small: true) {
                        Upkeep.Checkup.shared.start([check], in: session)
                    }
                    .disabled(run.at != nil)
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
                    TextLink(check.state == "off" ? "Set it up" : "Open", to: to, small: true)
                        .accessibilityLabel("\(check.state == "off" ? "Set up" : "Open where to fix"): \(check.name)")
                }
            }
            .wordsColumn()
        }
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
                                Insight.StateChips(app: app)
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
        return TitledCard(title: "OneNAS", to: Route.setting("updates")) {
            VStack(alignment: .leading, spacing: 8) {
                Upkeep.Fact(label: "Installed", value: version.isEmpty ? "–" : "v\(version)")
                if let u = s.updates { Upkeep.Fact(label: "Latest on GitHub", value: u.latest.isEmpty ? "–" : u.latest) }
            }
            if let u = s.updates {
                VStack(alignment: .leading, spacing: 6) {
                    if u.available {
                        Upkeep.SideBySide {
                            HStack(alignment: .firstTextBaseline, spacing: 8) {
                                Image(systemName: "arrow.down.circle").foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
                                Text("\(u.latest) is out.").font(.subheadline).foregroundStyle(Theme.ink)
                            }
                            TextLink("What's new, and update", to: .setting("updates"), small: true)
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
                Button(asking.contains("updates") ? "Checking…" : "Check for updates") { lookForUpdates() }
                    .buttonStyle(.quiet)
                    .disabled(asking.contains("updates"))
            }
        }
    }

    // ---------------------------------------------------------------- asking and loading

    /// Asks for something the NAS takes a while over. The web app says so in a toast and looks
    /// again later; here the words stand on the card until that second look.
    private func slow(_ key: String, _ words: String, after seconds: Double, _ work: @escaping (OneNASClient) async throws -> Void) {
        slow(key, after: seconds) {
            try await work($0)
            return words
        }
    }

    /// The same for what has its words from the NAS's answer: how many files are in line now.
    private func slow(_ key: String, after seconds: Double, _ work: @escaping (OneNASClient) async throws -> String) {
        asking.insert(key)
        Task {
            var words: String?
            problem = await session.attempt { words = try await work($0) }
            asking.remove(key)
            if let words {
                said[key] = (words, .now.addingTimeInterval(seconds))
                asks += 1
            }
            await load()
        }
    }

    /// The second look at what was asked for, each thing in its own time: everything is read again,
    /// and its words make way for what there is to see.
    private func lookAgain() async {
        while let (key, one) = said.min(by: { $0.value.due < $1.value.due }) {
            try? await Task.sleep(for: .seconds(max(0, one.due.timeIntervalSinceNow)))
            if Task.isCancelled { return }
            await load()
            // Called off half way: the look that takes its place finds this one due
            if Task.isCancelled { return }
            said[key] = nil
        }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    /// Has the NAS ask GitHub for a new version, which can take it a minute.
    private func lookForUpdates() {
        asking.insert("updates")
        Task {
            problem = await session.attempt { try await $0.checkForUpdates() }
            await load()
            asking.remove("updates")
        }
    }

    /// The line that names what couldn't be read. Nil when everything was.
    nonisolated static func unread(_ parts: [String]) -> String? {
        parts.isEmpty ? nil : "Couldn't be read just now: \(parts.joined(separator: ", ")). Pull down to try again."
    }

    private func load() async {
        await session.load($status, round: $round) { c in
            async let side = Self.answer { try await c.sidebar() }
            async let numbers = Self.answer { try await c.statusNumbers() }
            async let intake = Self.answer { try await c.howFilesComeIn() }
            async let backups = Self.answer { try await c.backups() }
            async let storage = Self.answer { try await c.storageLayout() }
            async let drives = Self.answer { try await c.drives() }
            async let integrity = Self.answer { try await c.integrity() }
            async let apps = Self.answer { try await c.nasApps() }
            async let checks = Self.answer { try await c.selfCheck() }
            async let updates = Self.answer { try await c.updates() }
            // With neither of these there's no page to speak of
            if case .failure(let why) = await side, case .failure = await numbers { throw why }
            let was = status.value, leftOut = hidden
            var now = Status()
            func put<Part>(_ answer: Result<Part, any Error>, at part: WritableKeyPath<Status, Part?>, _ name: String, on card: String? = nil) throws {
                switch answer {
                case .success(let new): now[keyPath: part] = new
                case .failure(APIError.notSignedIn): throw APIError.notSignedIn
                // Not on this NAS, or not for this account
                case .failure(APIError.notFound), .failure(APIError.notAllowed): break
                case .failure:
                    // A card doesn't go for that, least of all one with a warning on it
                    now[keyPath: part] = was?[keyPath: part]
                    // One that's left out isn't missed
                    if let card, leftOut.contains(card) { break }
                    now.unread.append(name)
                }
            }
            try put(await side, at: \.side, "how full the NAS is")
            try put(await numbers, at: \.numbers, "the numbers")
            try put(await intake, at: \.intake, "the inbox", on: "inbox")
            try put(await integrity, at: \.integrity, "the bit-rot check", on: "integrity")
            try put(await storage, at: \.storage, "the storage pools", on: "pools")
            try put(await drives, at: \.drives, "the drives", on: "drives")
            try put(await backups, at: \.backups, "the backups", on: "backups")
            try put(await checks, at: \.checks, "the system check")
            try put(await apps, at: \.apps, "the apps")
            try put(await updates, at: \.updates, "OneNAS's version")
            return now
        }
    }

    /// What came of one of the page's questions: the NAS's answer, or why there's none.
    private nonisolated static func answer<Part: Sendable>(_ ask: @Sendable () async throws -> Part) async -> Result<Part, any Error> {
        do { return .success(try await ask()) } catch { return .failure(error) }
    }
}
