import SwiftUI

/// What the NAS is busy with (/api/tasks/now). A NAS that's older than it has no answer, and there's no line.
struct TasksNow: Decodable, Sendable, Equatable {
    struct Job: Decodable, Sendable, Equatable {
        var name: String
        var left: Int?
    }
    var jobs: [Job]
    var cpu: Double?
    var mem: Int64?
}

extension NasbyClient {
    func tasksNow() async throws -> TasksNow { try await get("/api/tasks/now") }
}

/// The lines of the card at the foot of the menu, in the web app's words (router.ts, renderSideFoot). What the NAS
/// didn't tell has no line.
struct SideFootLines: Equatable {
    struct Disk: Equatable {
        var used: String
        var share: Double
    }
    struct Backup: Equatable {
        var words: String
        var ago: String
        var isWarn: Bool
        var needsSetUp: Bool
    }
    struct Busy: Equatable {
        var words: String
        var use: String
        var isWorking = true
    }
    enum Dot { case online, aiOff, away }

    var disk: Disk?
    var backup: Backup?
    var busy: Busy?
    var status: String
    var dot: Dot
    var version: String?

    static func of(side: Sidebar?, now: TasksNow?, version: String?, isAway: Bool, showsCard: Bool = true, at date: Date = .now) -> SideFootLines {
        if isAway { return SideFootLines(status: "Can't reach Nasby", dot: .away) }
        guard let side else { return SideFootLines(status: "Online", dot: .online, version: version) }
        var lines = SideFootLines(status: side.aiOk ? "Online" : "Online · AI offline", dot: side.aiOk ? .online : .aiOff, version: side.version)
        if showsCard {
            if let disk = side.disk, disk.total > 0 {
                lines.disk = Disk(used: "\(Words.size(disk.used) ?? "") of \(Words.size(disk.total) ?? "") used", share: min(1, Double(disk.used) / Double(disk.total)))
            }
            let when = Self.when(side.backup)
            let hours = when.map { date.timeIntervalSince($0) / 3600 }
            let ago = hours.map { $0 < 1 ? "just now" : $0 < 24 ? "\(Int($0.rounded()))h ago" : "\(Int(($0 / 24).rounded()))d ago" } ?? ""
            lines.backup = Backup(words: side.backup.label, ago: ago, isWarn: side.backup.isBad || (hours ?? 0) > 48, needsSetUp: side.backup.isBad)
        }
        if let now {
            let job = now.jobs.first, more = now.jobs.count - 1
            // As the web words it: the job and what's left of it, or how many more there are
            let words = job.map { job in
                job.name + (job.left.flatMap { $0 > 0 ? " · \($0.formatted()) left" : nil } ?? (more > 0 ? " +\(more) more" : ""))
            } ?? "Nothing running"
            let use = [now.cpu.map { "CPU \(Self.percent($0))" }, now.mem.flatMap { Words.size($0) }].compactMap { $0 }.joined(separator: " · ")
            lines.busy = Busy(words: words, use: use, isWorking: job != nil)
        }
        return lines
    }

    private static func percent(_ x: Double) -> String {
        x < 10 ? "\(((x * 10).rounded() / 10).formatted())%" : "\(Int(x.rounded()))%"
    }

    private static func when(_ backup: SidebarBackup) -> Date? {
        guard let day = backup.day, let time = backup.time else { return nil }
        let form = DateFormatter()
        form.locale = Locale(identifier: "en_US_POSIX")
        for pattern in ["yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd'T'HH:mm"] {
            form.dateFormat = pattern
            if let date = form.date(from: "\(day)T\(time)") { return date }
        }
        return nil
    }
}

/// The web app's card at the foot of its menu: how full the NAS is, when it was backed up, what it's busy with, and
/// under it whether it's there.
struct MacSideFoot: View {
    var go: (SidePlace) -> Void
    @Environment(Session.self) private var session
    @AccountOption("menu.foot") private var showsCard: Bool
    @State private var side: Sidebar?
    @State private var now: TasksNow?

    private var runsIt: Bool { session.config?.me.runsIt != false }

    var body: some View {
        let lines = SideFootLines.of(side: side, now: now, version: session.config?.version, isAway: session.away, showsCard: showsCard)
        VStack(spacing: 0) {
            if lines.disk != nil || lines.backup != nil || lines.busy != nil {
                VStack(spacing: 0) {
                    if let disk = lines.disk { diskRow(disk) }
                    if let backup = lines.backup { backupRow(backup, ruled: lines.disk != nil) }
                    if let busy = lines.busy {
                        let ruled = lines.disk != nil || lines.backup != nil
                        if MacUploadCard.isUploading, !MacUploadPlace.shared.isOnBrowse { uploadRow(ruled: ruled) } else { busyRow(busy, ruled: ruled) }
                    }
                }
                .background(MacWeb.navCard, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(MacWeb.navSoft))
            }
            HStack(spacing: 7) {
                Circle().fill(lines.dot == .online ? MacWeb.online : lines.dot == .aiOff ? MacWeb.aiOff : MacWeb.navMuted).frame(width: 8, height: 8)
                Text(lines.status).lineLimit(1)
                Spacer(minLength: 4)
                if let version = lines.version { Text("v\(version)").foregroundStyle(MacWeb.navMuted).lineLimit(1) }
            }
            .font(.system(size: 12.5))
            .padding(.horizontal, 6).padding(.top, 10).padding(.bottom, 2)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("side-status")
        }
        .onChange(of: lines.busy != nil, initial: true) { _, has in MacUploadPlace.shared.hasRow = has }
        .onDisappear { MacUploadPlace.shared.hasRow = false }
        .task(id: "\(session.phase == .signedIn) \(runsIt) \(session.away)") {
            while !Task.isCancelled {
                await load()
                try? await Task.sleep(for: .seconds(now?.jobs.isEmpty == false ? 15 : 60))
            }
        }
    }

    /// Only whoever runs Nasby is told, as on the web. What doesn't come keeps what was there.
    private func load() async {
        guard runsIt, session.phase == .signedIn, session.config?.me.isLimited != true, let client = session.client else { return (side, now) = (nil, nil) }
        let before = now
        async let told = try? client.sidebar()
        async let busy = Self.busy(client, before: before)
        let (newSide, newNow) = await (told, busy)
        guard client === session.client, !Task.isCancelled else { return }
        side = newSide ?? side
        now = newNow
    }

    private nonisolated static func busy(_ client: NasbyClient, before: TasksNow?) async -> TasksNow? {
        do { return try await client.tasksNow() } catch { return before }
    }

    private func row(_ place: SidePlace, ruled: Bool, warn: Bool = false, @ViewBuilder _ content: () -> some View) -> some View {
        row(ruled: ruled, warn: warn, action: { go(place) }, content)
    }

    private func row(ruled: Bool, warn: Bool = false, action: @escaping () -> Void, @ViewBuilder _ content: () -> some View) -> some View {
        Button(action: action) {
            content()
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 12).padding(.vertical, 9)
                .background(warn ? MacWeb.navWarn.opacity(0.12) : .clear)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .overlay(alignment: .top) { if ruled { MacWeb.navLine.frame(height: 1) } }
    }

    private func diskRow(_ disk: SideFootLines.Disk) -> some View {
        row(.page(.analytics), ruled: false) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Storage space").font(.system(size: 12.5, weight: .bold))
                Text(disk.used).font(.system(size: 12.5)).foregroundStyle(MacWeb.navMuted)
                Meter(share: disk.share).padding(.top, 4)
            }
            .padding(.vertical, 3)
        }
        .accessibilityIdentifier("side-storage")
    }

    private func backupRow(_ backup: SideFootLines.Backup, ruled: Bool) -> some View {
        row(.page(.status), ruled: ruled, warn: backup.isWarn) {
            HStack(spacing: 8) {
                WebIcon(name: backup.isWarn ? "cloudoff" : "cloud", otherwise: "icloud", size: 16)
                    .foregroundStyle(backup.isWarn ? MacWeb.navWarn : Theme.shared.accent)
                (Text(backup.words) + Text(backup.ago.isEmpty ? "" : " \(backup.ago)").foregroundStyle(MacWeb.navMuted))
                    .font(.system(size: 12.5)).fixedSize(horizontal: false, vertical: true)
                if backup.needsSetUp {
                    Spacer(minLength: 0)
                    Text("Set up ›").font(.system(size: 12.5)).foregroundStyle(Theme.shared.accent)
                }
            }
        }
        .accessibilityIdentifier("side-backup")
    }

    /// "Uploading 1 of 3", how far and how fast (.sfup). A press opens Browse at the folder it's going into.
    private func uploadRow(ruled: Bool) -> some View {
        let uploads = Uploads.shared, pace = uploads.pace, share = pace?.share ?? 0
        return row(ruled: ruled, action: { MacTop.shared.asked = .folder(uploads.sendingFolder ?? session.config?.inbox ?? "Scans") }) {
            HStack(spacing: 8) {
                WebIcon(name: "upload", otherwise: "arrow.up", size: 16).foregroundStyle(Theme.shared.accent)
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 8) {
                        Text(Self.uploading(uploads.done, of: uploads.total)).lineLimit(1)
                        Spacer(minLength: 0)
                        Text("\(Int(share * 100))%").foregroundStyle(MacWeb.navMuted)
                    }
                    GeometryReader { box in
                        ZStack(alignment: .leading) {
                            MacWeb.navLine
                            Theme.shared.fill.frame(width: box.size.width * share)
                        }
                    }
                    .frame(height: 6)
                    .clipShape(RoundedRectangle(cornerRadius: 4))
                    .padding(.top, 4).padding(.bottom, 2)
                    // It looks again every second: the speed changes also when nothing goes
                    TimelineView(.periodic(from: .now, by: 1)) { time in
                        Text(pace?.words(at: time.date) ?? "").font(.system(size: 11.5)).foregroundStyle(MacWeb.navMuted).lineLimit(1)
                            .minimumScaleFactor(0.9)
                    }
                }
                .font(.system(size: 12.5)).monospacedDigit()
            }
        }
        .help("Open the folder it's going into")
        .accessibilityIdentifier("side-upload")
    }

    nonisolated static func uploading(_ done: Int, of total: Int) -> String { "Uploading \(min(done + 1, total).formatted()) of \(total.formatted())" }

    private func busyRow(_ busy: SideFootLines.Busy, ruled: Bool) -> some View {
        row(.page(.tasks), ruled: ruled) {
            HStack(spacing: 8) {
                WebIcon(name: busy.isWorking ? "spin" : "check", otherwise: busy.isWorking ? "arrow.triangle.2.circlepath" : "checkmark.circle", size: 16).foregroundStyle(Theme.shared.accent)
                VStack(alignment: .leading, spacing: 0) {
                    Text(busy.words).font(.system(size: 12.5)).lineLimit(2)
                    if !busy.use.isEmpty { Text(busy.use).font(.system(size: 11.5)).foregroundStyle(MacWeb.navMuted).lineLimit(1) }
                }
            }
        }
        .accessibilityIdentifier("side-busy")
    }
}
