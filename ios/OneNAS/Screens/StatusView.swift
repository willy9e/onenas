import SwiftUI

/// How the NAS is doing: space, backups, drives, its own checks, updates.
struct StatusView: View {
    @Environment(Session.self) private var session
    @State private var status: Loaded<Status> = .waiting
    @State private var problem: String?
    @State private var checking: Set<String> = []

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

    var body: some View {
        LoadedView(state: status, retry: load) { s in
            CardList {
                Section("Files") {
                    if let disk = s.side?.disk, disk.total > 0 {
                        VStack(alignment: .leading, spacing: 6) {
                            ProgressView(value: Double(disk.used), total: Double(disk.total))
                                .tint(Double(disk.used) / Double(disk.total) > 0.9 ? Theme.warn : Theme.shared.accent)
                            Text("\(Words.size(disk.used) ?? "") used of \(Words.size(disk.total) ?? "")").font(.footnote).foregroundStyle(.secondary)
                        }
                        .accessibilityElement(children: .combine)
                    }
                    if let stats = s.stats {
                        LabeledContent("Files OneNAS knows", value: "\(stats.totals.n.formatted()) · \(Words.size(stats.totals.bytes) ?? "")")
                        ForEach(stats.kinds, id: \.self) { k in
                            LabeledContent(k.kind == "pdf" ? "PDF" : (k.kind ?? "other").capitalized, value: "\(k.n.formatted()) · \(Words.size(k.bytes) ?? "")")
                                .font(.subheadline)
                        }
                        if stats.pending > 0 { NavigationLink(value: Route.page(.review)) { LabeledContent("Waiting in Review", value: "\(stats.pending)") } }
                        if !stats.errors.isEmpty {
                            DisclosureGroup("\(stats.errors.count) files couldn't be read") {
                                ForEach(stats.errors, id: \.self) { e in
                                    VStack(alignment: .leading) {
                                        Text(e.path).font(.footnote)
                                        Text(e.error ?? "").font(.caption).foregroundStyle(.secondary)
                                    }
                                }
                            }
                        }
                    }
                }

                if let b = s.backups {
                    Section {
                        Label(s.side?.backup.label ?? "Backups", systemImage: s.side?.backup.state == "ok" ? "checkmark.shield" : "shield.slash")
                        if let m = b.status?.message, !m.isEmpty { Text(m).font(.footnote).foregroundStyle(.secondary) }
                        if let last = b.files.first { LabeledContent("Latest", value: "\(last.day) \(last.time) · \(Words.size(last.bytes) ?? "")") }
                        if b.count > 0 { LabeledContent("Kept", value: "\(b.count) of up to \(b.keep)") }
                        if let v = b.verify, let ok = v.ok { LabeledContent("Last test restore", value: ok ? "Worked" : (v.message ?? "Failed")) }
                        if b.online {
                            Button("Back up now") { change { try await $0.act("/api/backups/run") } }
                            Button("Test the latest backup") { change { try await $0.act("/api/backups/verify") } }
                        }
                    } header: {
                        Text("Backups of OneNAS itself")
                    } footer: {
                        if !b.online { Text("The backup service isn't running on the NAS.") }
                    }
                }

                if let g = s.integrity { bitRot(g) }

                if let d = s.drives {
                    Section {
                        ForEach(d.drives) { drive in
                            VStack(alignment: .leading, spacing: 3) {
                                HStack {
                                    Text(drive.name)
                                    Spacer()
                                    let health = Self.health(drive.status)
                                    if let tone = health.tone { ToneChip(text: health.words, tone: tone) } else { Chip(text: health.words) }
                                }
                                Text([Words.size(drive.size), drive.temp.map { "\($0)°C" }, drive.hours.map { "\(($0 / 24).formatted()) days on" }, drive.wear.map { "\($0)% worn" }]
                                    .compactMap { $0 }.joined(separator: " · "))
                                    .font(.footnote).foregroundStyle(.secondary)
                                ForEach(drive.notes, id: \.self) { Text($0).font(.footnote) }
                            }
                            .accessibilityElement(children: .combine)
                        }
                        if d.online { Button("Check the drives now") { change { try await $0.act("/api/drives/check") } } }
                    } header: {
                        Text("Drives")
                    } footer: {
                        if let note = d.note, !note.isEmpty { Text(note) }
                    }
                }

                if let a = s.apps, a.online, !a.apps.isEmpty {
                    Section("Apps on the NAS") {
                        ForEach(a.apps) { app in
                            HStack {
                                Text(app.name)
                                Spacer()
                                Text(app.health ?? app.state).foregroundStyle(app.state == "running" ? Color.secondary : .red)
                            }
                        }
                    }
                }

                if let c = s.checks {
                    Section {
                        ForEach(c.checks) { check in
                            HStack(alignment: .top) {
                                Image(systemName: check.state == "ok" ? "checkmark.circle.fill" : check.state == nil ? "circle" : "exclamationmark.triangle.fill")
                                    .foregroundStyle(check.state == "ok" ? .green : check.state == nil ? .secondary : .orange)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(check.name)
                                    if !check.said.isEmpty { Text(check.said).font(.footnote).foregroundStyle(.secondary) }
                                    if !check.fix.isEmpty { Text(check.fix).font(.footnote) }
                                }
                                Spacer()
                                if checking.contains(check.key) { ProgressView() }
                            }
                            .accessibilityElement(children: .combine)
                        }
                        Button("Run the checks") { Task { await runChecks(c.checks) } }.disabled(!checking.isEmpty)
                    } header: {
                        Text("Self-check")
                    }
                }

                Section("OneNAS") {
                    LabeledContent("Version", value: s.updates?.current ?? s.side?.version ?? "")
                    if let u = s.updates {
                        if u.available {
                            Label("Version \(u.latest) is ready. Update from OneNAS in a browser.", systemImage: "arrow.down.circle")
                        } else if !u.error.isEmpty {
                            Text(u.error).font(.footnote).foregroundStyle(.secondary)
                        }
                        Button("Check for updates") { change { try await $0.act("/api/updates/check") } }
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Status")
        .problem($problem)
        .task { await load() }
    }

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
    @ViewBuilder
    private func bitRot(_ g: Integrity) -> some View {
        Section {
            if g.on {
                HStack(alignment: .firstTextBaseline) {
                    Text(Self.reRead(g)).font(.subheadline)
                    Spacer(minLength: 8)
                    if g.issues.isEmpty {
                        Chip(text: "no problems")
                    } else {
                        ToneChip(text: g.issues.count == 1 ? "1 problem" : "\(g.issues.count) problems", tone: .over)
                    }
                }
                .accessibilityElement(children: .combine)
                ForEach(g.issues) { issue in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(issue.path).font(.subheadline.weight(.medium)).lineLimit(3).truncationMode(.middle)
                        Text([issue.foundAt.flatMap { Words.day($0) }.map { "Found \($0)" }, Words.size(issue.size),
                              issue.hasGoodCopy ? "OneNAS has a good copy" : "no copy kept: restore it from your backup"]
                            .compactMap { $0 }.joined(separator: " · "))
                            .font(.footnote).foregroundStyle(.secondary)
                        HStack(spacing: 18) {
                            if issue.hasGoodCopy {
                                Button("Put back the good copy") { change { try await $0.restoreGoodCopy(issue.id) } }
                                    .fontWeight(.semibold)
                            }
                            Button("It's fine") { change { try await $0.acceptChange(issue.id) } }
                                .accessibilityHint("You changed it with something that kept its date")
                        }
                        .font(.subheadline)
                        .buttonStyle(.borderless)
                    }
                    .padding(.vertical, 2)
                }
            } else {
                LabeledContent("Re-reading files", value: "Off")
            }
        } header: {
            Text("Bit-rot check")
        } footer: {
            if !g.on {
                Text("Turn it on in Settings, NAS settings, Safety.")
            } else if g.issues.isEmpty {
                Text("Each file is re-read every \(g.days) days, slowly, and compared with how it was when OneNAS first read it. A file that changed while its size and date didn't was damaged, not edited.")
            } else {
                Text("A file that changed while its size and date didn't was damaged, not edited. More than one or two of these, or new ones every month, usually means a disk or memory is failing: check the drives below.")
            }
        }
    }

    private func runChecks(_ checks: [CheckRow]) async {
        guard let c = session.client else { return }
        for check in checks {
            checking.insert(check.key)
            if let row = try? await c.runCheck(check.key), var now = status.value, let i = now.checks?.checks.firstIndex(where: { $0.key == row.key }) {
                now.checks?.checks[i] = row
                status = .here(now)
            }
            checking.remove(check.key)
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
