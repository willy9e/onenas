import SwiftUI

/// The NAS's drives and what's built on them: the RAID arrays and pools with the drives in each,
/// the volumes files are kept on and whether OneNAS indexes them, and the drives themselves, each
/// leading to its health. It's the web app's Storage pools card on Status together with what its
/// Drives & folders settings show. OneNAS only watches: pools are created, grown and repaired in
/// the NAS's own storage manager. The owner's: the NAS tells no one else how it's put together.
struct StoragePoolsView: View {
    @Environment(Session.self) private var session
    @State private var storage: Loaded<Insight.Storage> = .waiting
    @State private var problem: String?
    /// The NAS was asked to look at its drives again, and the page is waiting to see that it has.
    @State private var asked: Insight.Asked?
    /// What came of the last button pressed at the foot: the details are copied, or the NAS never
    /// looked at its drives.
    @State private var outcome: String?
    @State private var showsSystem = false

    var body: some View {
        LoadedView(state: storage, retry: load) { s in
            Upkeep.Scroll {
                if s.available {
                    figures(s)
                    notices(s)
                    CardColumns(spacing: 14) {
                        pools(s)
                        drives(s)
                        volumes(s).spansColumns()
                    }
                    footer(s)
                } else {
                    notReported(s)
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Storage pools")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
        .task(id: asked) {
            guard let asked else { return }
            // The drive health service wakes twice a minute, and looks for whoever asked
            for _ in 0..<10 {
                try? await Task.sleep(for: .seconds(5))
                if Task.isCancelled { return }
                await load()
                if storage.value?.checked != asked.before {
                    self.asked = nil
                    return
                }
            }
            self.asked = nil
            tell("The NAS hasn't looked at its drives yet. It does by itself every few minutes, as long as OneNAS's drive health service is running.")
        }
        .task(id: storage.value.map { $0.pending && $0.error == nil }) {
            // OneNAS is restarting to mount another choice of drives: look until it has, for as
            // long as the web app does
            guard let storage = storage.value, storage.pending, storage.error == nil else { return }
            for _ in 0..<60 {
                try? await Task.sleep(for: .seconds(5))
                if Task.isCancelled { return }
                await load()
            }
        }
    }

    // ---------------------------------------------------------------- at a glance

    /// A pool that's checking itself is fine; the NAS counts everything short of that as trouble.
    nonisolated static func isTrouble(_ pool: Insight.Storage.Pool) -> Bool { !["healthy", "checking"].contains(pool.state) }

    private func figures(_ s: Insight.Storage) -> some View {
        let trouble = s.pools.filter(Self.isTrouble).count
        let mine = s.volumes.filter { !Self.isSystem($0) }
        let main = s.volumes.first { $0.indexed == "main" }
        return Upkeep.Figures {
            Upkeep.Figure(label: "Pools", value: s.pools.count.formatted(),
                          note: s.pools.isEmpty ? "None on this NAS" : trouble == 0 ? (s.pools.count == 1 ? "Healthy" : "All healthy") : trouble == 1 ? "One needs a look" : "\(trouble) need a look",
                          warns: trouble > 0)
            Upkeep.Figure(label: "Drives", value: s.disks.count.formatted(), note: Self.kinds(s.disks))
            Upkeep.Figure(label: "Volumes", value: mine.count.formatted(), note: "\(mine.filter { $0.indexed != "no" }.count.formatted()) indexed")
            if let main, let space = Self.space(main) {
                Upkeep.Figure(label: "Main volume", value: Upkeep.percent(space.share * 100), note: "\(space.used) of \(space.total)", warns: space.share > 0.9)
            }
        }
    }

    /// What the drives are, the commonest first: "4 hard drives, 2 NVMe SSDs".
    nonisolated static func kinds(_ disks: [Insight.Storage.Disk]) -> String {
        Dictionary(grouping: disks.compactMap(\.kind), by: { $0 })
            .map { (kind: $0.key, count: $0.value.count) }
            .sorted { ($1.count, $0.kind) < ($0.count, $1.kind) }
            .map { kind, count in
                switch kind {
                case "Hard drive": Upkeep.count(count, "hard drive", "hard drives")
                case "eMMC": "\(count) eMMC"
                default: Upkeep.count(count, kind, kind + "s")
                }
            }
            .joined(separator: ", ")
    }

    /// What's used of a volume, in words and as a share. Nil when the NAS couldn't measure it.
    nonisolated static func space(_ volume: Insight.Storage.Volume) -> (used: String, total: String, share: Double)? {
        guard let total = volume.total?.whole, total > 0, let free = volume.free?.whole else { return nil }
        let used = max(0, total - free)
        return (Words.size(used) ?? "", Words.size(total) ?? "", Double(used) / Double(total))
    }

    @ViewBuilder
    private func notices(_ s: Insight.Storage) -> some View {
        if s.pending, let error = s.error {
            Volumes.CouldntStart(error: error) {
                TextLink("Drives and volumes", to: .web(route: "settings/drives", title: "Drives and volumes"), small: true)
            }
        } else if s.pending {
            Upkeep.Notice(icon: "arrow.triangle.2.circlepath", title: "Applying your choice of drives",
                          text: "OneNAS restarts once to mount them. "
                            + (s.updater ? "This page looks again by itself." : "This needs OneNAS's updater service, which isn't running: run install.sh on the NAS once."),
                          warn: !s.updater)
        }
        let away = Self.away(s)
        if !away.isEmpty {
            Upkeep.Notice(icon: "externaldrive.badge.xmark", title: "Not connected",
                          text: "Added to OneNAS, but not there right now: \(away.joined(separator: ", ")). The files on \(away.count == 1 ? "it" : "them") stay in search instead of counting as deleted.", warn: true)
        }
    }

    /// Added drives the NAS can't see at all, by the folder each is indexed as. One that's
    /// unplugged has no row among the volumes to say so on.
    nonisolated static func away(_ s: Insight.Storage) -> [String] {
        let here = Set(s.volumes.filter { $0.indexed == "added" }.compactMap(\.name))
        return s.offline.filter { !here.contains($0) }
    }

    // ---------------------------------------------------------------- RAID and pools

    /// The web app's words for a pool's state, and how pressing each is.
    nonisolated static func state(_ pool: Insight.Storage.Pool) -> (words: String, tone: Tone?, standing: Upkeep.Standing) {
        switch pool.state {
        case "healthy": ("Healthy", nil, .good)
        case "checking": ("Checking", .soon, .caution)
        case "rebuilding": ("Rebuilding", .soon, .caution)
        case "degraded": ("Degraded", .over, .serious)
        case "inactive": ("Not running", .over, .critical)
        case "failed": ("Failed", .over, .critical)
        default: (pool.state.isEmpty ? "Unknown" : pool.state, .soon, .caution)
        }
    }

    /// What it's made with, how big it is and which volumes are on it.
    nonisolated static func line(_ pool: Insight.Storage.Pool) -> String {
        let made = switch pool.kind {
        case "mdadm": "Software RAID (mdadm)"
        case "btrfs": "btrfs"
        default: "ZFS"
        }
        let on = pool.volumes ?? []
        return [made, (pool.size?.whole).flatMap { $0 > 0 ? Words.size($0) : nil }, on.isEmpty ? nil : "holds \(on.joined(separator: ", "))"]
            .compactMap { $0 }.joined(separator: " · ")
    }

    /// What it's busy with and how far along: "Rebuilding 12.3%, about 3.4 hours left".
    nonisolated static func work(_ pool: Insight.Storage.Pool) -> String? {
        guard let progress = pool.progress else { return nil }
        let doing = switch pool.action {
        case "recovery": "Rebuilding"
        case "reshape": "Reshaping"
        default: "Checking"
        }
        let left = pool.finishMin.map { $0 > 90 ? String(format: "%.1f hours", $0 / 60) : Upkeep.count(Int($0.rounded()), "minute", "minutes") }
        return doing + String(format: " %.1f%%", progress) + (left.map { ", about \($0) left" } ?? "")
    }

    /// A pool short of drives, and what losing another would do.
    nonisolated static func missing(_ pool: Insight.Storage.Pool) -> String? {
        guard let want = pool.want, let have = pool.have, have < want else { return nil }
        let short = want - have
        let next = (pool.level ?? "").hasPrefix("RAID 6") && short == 1 ? "would leave no spare copy" : "could lose it"
        return "\(Upkeep.count(short, "drive is", "drives are")) missing. The data is still there, but another failure \(next). "
            + "Replace the drive and repair the pool in your NAS's own storage manager."
    }

    private func pools(_ s: Insight.Storage) -> some View {
        TitledCard(title: "RAID and pools", warn: s.pools.contains(where: Self.isTrouble)) {
            if s.pools.isEmpty {
                Insight.Note("No RAID arrays or pools found: \(s.disks.count > 1 ? "each volume is on drives of its own, without a second copy" : "the volume is on one drive"). "
                    + "A drive failure would lose what's on it, so keep a backup (Settings → Backups → Your files off-site).")
            } else {
                Upkeep.Lines {
                    ForEach(s.pools) { pool in row(pool) }
                }
            }
        }
    }

    private func row(_ pool: Insight.Storage.Pool) -> some View {
        let state = Self.state(pool)
        return HStack(alignment: .top, spacing: 10) {
            Upkeep.StandingMark(standing: state.standing)
            VStack(alignment: .leading, spacing: 6) {
                Upkeep.NameAndChips {
                    Upkeep.SideBySide(spacing: 6) {
                        Text(pool.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        if let level = pool.level, !level.isEmpty { Text(level).font(.footnote).foregroundStyle(Theme.muted) }
                    }
                } chips: {
                    if let tone = state.tone { ToneChip(text: state.words, tone: tone) } else { Chip(text: state.words) }
                }
                Insight.Note(Self.line(pool))
                if let members = pool.drives, !members.isEmpty {
                    Flow(spacing: 6, lineSpacing: 6) {
                        ForEach(Array(members.enumerated()), id: \.offset) { _, member in chip(member) }
                    }
                }
                if let work = Self.work(pool) {
                    Meter(share: (pool.progress ?? 0) / 100, warns: false)
                    Insight.Note(work).monospacedDigit()
                }
                if let missing = Self.missing(pool) { trouble(missing) }
                if let errors = pool.errors?.whole, errors > 0 { trouble("\(errors.formatted()) read or write errors recorded by btrfs.") }
            }
            .wordsColumn()
        }
        .accessibilityElement(children: .combine)
    }

    /// A drive in the pool, with its part in it when that isn't simply being one of them.
    private func chip(_ member: Insight.Storage.Member) -> some View {
        let part = member.state ?? "active"
        return ToneChip(text: part == "active" ? member.disk : "\(member.disk) · \(part)", tone: part == "failed" ? .over : .quiet)
    }

    private func trouble(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
    }

    // ---------------------------------------------------------------- the drives

    /// The rest of what a drive's row says: "sda · 16 TB · serial …4F2K · in md1 · holds /volume1".
    nonisolated static func line(_ disk: Insight.Storage.Disk) -> String {
        let pools = disk.pools ?? [], volumes = disk.volumes ?? []
        let serial = disk.serial ?? ""
        return [disk.name, (disk.size?.whole).flatMap { $0 > 0 ? Words.size($0) : nil }, serial.isEmpty ? nil : "serial …\u{2060}\(serial.suffix(4))",
                pools.isEmpty ? nil : "in \(pools.joined(separator: ", "))", volumes.isEmpty ? nil : "holds \(volumes.joined(separator: ", "))"]
            .compactMap { $0 }.joined(separator: " · ")
    }

    private func drives(_ s: Insight.Storage) -> some View {
        TitledCard(title: "Drives") {
            if s.disks.isEmpty {
                Insight.Note("None found.")
            } else {
                Upkeep.Lines {
                    ForEach(s.disks) { disk in
                        // A drive's page goes by its serial number: one that keeps it to itself has none
                        if let serial = disk.serial, !serial.isEmpty {
                            PageLink { DriveView(key: serial) } label: { row(disk, leads: true) }
                                .buttonStyle(.plain)
                                .accessibilityHint("Opens its health")
                        } else {
                            row(disk, leads: false)
                        }
                    }
                }
            }
        }
    }

    private func row(_ disk: Insight.Storage.Disk, leads: Bool) -> some View {
        HStack(alignment: .top, spacing: 12) {
            IconTile(icon: disk.usb == true ? "externaldrive" : "internaldrive", size: 32)
            VStack(alignment: .leading, spacing: 3) {
                Text(disk.model.flatMap { $0.isEmpty ? nil : $0 } ?? disk.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                Insight.Note([disk.kind, disk.usb == true ? "USB" : nil].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                Insight.Note(Self.line(disk))
            }
            Spacer(minLength: 0)
            if leads { Chevron().padding(.top, 8) }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    // ---------------------------------------------------------------- the volumes

    nonisolated static func isSystem(_ volume: Insight.Storage.Volume) -> Bool { volume.system?.isEmpty == false }

    /// Whether OneNAS indexes it, where else it's mounted, what it's on.
    nonisolated static func line(_ volume: Insight.Storage.Volume) -> String {
        let also = volume.also ?? [], disks = volume.disks ?? []
        return [volume.system.flatMap { $0.isEmpty ? nil : "System volume. \($0)" }, volume.how, also.isEmpty ? nil : "also at \(also.prefix(3).joined(separator: ", "))",
                disks.isEmpty ? nil : "on \(disks.joined(separator: ", "))", volume.fstype]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private func volumes(_ s: Insight.Storage) -> some View {
        let system = s.volumes.filter(Self.isSystem)
        let shown = s.volumes.filter { showsSystem || !Self.isSystem($0) }
        return TitledCard(title: "Volumes") {
            Insight.Note("The main folder is \(s.main).")
            if shown.isEmpty {
                Insight.Note("No volumes found.")
            } else {
                Upkeep.Lines(leading: true) {
                    ForEach(shown) { volume in
                        row(volume, away: volume.indexed == "added" && s.offline.contains(volume.name ?? ""))
                    }
                }
            }
            if !system.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    Insight.Note(showsSystem
                        ? "These hold the NAS's own system, not your files: \(system.prefix(6).map(\.path).joined(separator: ", "))\(system.count > 6 ? "…" : ""). Leave them alone unless you know you need one."
                        : "\(Upkeep.count(system.count, "system volume", "system volumes")) not shown: \(system.count == 1 ? "it holds" : "they hold") the NAS's own system, not your files.")
                    TextButton(showsSystem ? "Hide them again" : "Show them in the list anyway") { withAnimation(.snappy) { showsSystem.toggle() } }
                        .accessibilityIdentifier("storageSystem")
                }
                .padding(.top, 6)
            }
            // Another choice restarts OneNAS: that's a page of its own, with the web's warnings
            TextLink("Choose which volumes are indexed", to: .web(route: "settings/drives", title: "Drives and volumes"), small: true)
        }
    }

    private func row(_ volume: Insight.Storage.Volume, away: Bool) -> some View {
        HStack(alignment: .top, spacing: 12) {
            IconTile(icon: volume.removable == true ? "externaldrive" : "cylinder", size: 32)
            VStack(alignment: .leading, spacing: 5) {
                Upkeep.NameAndChips {
                    Upkeep.SideBySide(spacing: 6) {
                        Text(volume.path).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        if let label = volume.label, !label.isEmpty { Text(label).font(.footnote).foregroundStyle(Theme.muted) }
                    }
                } chips: {
                    if volume.removable == true { Chip(text: "USB") }
                    if away { ToneChip(text: "Not connected", tone: .over) }
                    if Self.isSystem(volume) { ToneChip(text: "System", tone: .soon) }
                }
                Insight.Note(Self.line(volume))
                if let space = Self.space(volume) {
                    Meter(share: space.share).padding(.top, 2)
                    Insight.Note("\(space.used) of \(space.total)").monospacedDigit()
                }
            }
            .wordsColumn()
        }
        .accessibilityElement(children: .combine)
    }

    // ---------------------------------------------------------------- when it was read

    private func footer(_ s: Insight.Storage) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Flow(spacing: 18, lineSpacing: 14) {
                if asked != nil {
                    Insight.Note("Looking at the drives…")
                } else {
                    TextButton("Look again") { lookAgain() }
                        .accessibilityIdentifier("storageLookAgain")
                }
                TextButton("Copy details") { copyDetails() }
                    .accessibilityHint("For a bug report when a volume is missing or looks wrong: mount points, device names and sizes. No file names.")
                    .accessibilityIdentifier("storageCopyDetails")
            }
            if let outcome { Insight.Note(outcome) }
            Insight.Note((Upkeep.dayTime(Upkeep.moment(s.checked), inLine: true).map { "Checked \($0). " } ?? "")
                + "Read from the NAS every few minutes. OneNAS only watches pools; create, grow and repair them in your NAS's own storage manager. A degraded pool sends an alert if “Disk” alerts are on.")
        }
        .padding(.horizontal, 4)
    }

    /// Nothing to show yet: the list of drives comes from a service of OneNAS's own that hasn't
    /// said anything so far.
    private func notReported(_ s: Insight.Storage) -> some View {
        TitledCard(title: "Drives and pools") {
            Insight.Note("The list of drives comes from OneNAS's drive health service, which hasn't reported yet (or is turned off with DRIVE_HEALTH=off). If you just installed or updated, give it a minute. If it's still empty, run install.sh on the NAS once to add the service.")
            if !s.main.isEmpty { Insight.Note("The main folder is \(s.main).") }
            if asked != nil {
                Insight.Note("Looking at the drives…")
            } else {
                TextButton("Check again") { lookAgain() }
                    .accessibilityIdentifier("storageLookAgain")
                if let outcome { Insight.Note(outcome) }
            }
        }
    }

    // ---------------------------------------------------------------- asking and loading

    /// Has the drive health service look at the drives now, not in a few minutes.
    private func lookAgain() {
        outcome = nil
        Task {
            let failed = await session.attempt { try await $0.lookAtStorageAgain() }
            problem = failed
            if failed == nil { asked = Insight.Asked(before: storage.value?.checked) }
        }
    }

    /// The web app's text for a bug report, onto the clipboard.
    private func copyDetails() {
        Task {
            var text: String?
            problem = await session.attempt { text = try await $0.volumesDetails() }      // says so when the NAS is too old for it
            guard let text else { return }
            UIPasteboard.general.string = text
            tell("Copied. Paste it into an issue on GitHub if a volume is missing or looks wrong.")
        }
    }

    /// Says what came of it, on the page and to VoiceOver.
    private func tell(_ words: String) {
        outcome = words
        AccessibilityNotification.Announcement(words).post()
    }

    private func load() async {
        await session.load($storage) { try await $0.storageLayout() }
    }
}
