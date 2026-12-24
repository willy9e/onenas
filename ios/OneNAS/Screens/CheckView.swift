import SwiftUI

/// The system check, the web app's #/check: every part of OneNAS tried for real, one after another,
/// and how to fix what doesn't work. Status has a card of it with what needs a look. Here is all of
/// it, to go through, and to copy for somebody who helps.
struct CheckView: View {
    @Environment(Session.self) private var session
    @State private var checks: Loaded<TimedChecks> = .waiting
    @State private var round = Round()
    @State private var said: Said?
    @State private var problem: String?
    /// The diagnostics on their way here, and once they are, until they've been handed on.
    @State private var gathering = false
    @State private var gathered: Gathered?
    /// OneNAS was told to compact its database from here, and hasn't said that it's through.
    @State private var compacting = false

    struct Gathered: Identifiable {
        let id = UUID()
        var copy: BackupCopy
    }

    /// The check as it runs, for this sign-in. It's one with Status's, and goes on without either page.
    private var run: Upkeep.Checkup.Run { Upkeep.Checkup.shared.run(of: session.client) }

    var body: some View {
        LoadedView(state: checks, retry: load) { checks in
            let all = StatusView.latest(checks.all.checks, found: run.found)
            Upkeep.Scroll(most: 760) {
                head(all)
                Upkeep.Rows(items: all, inset: 50) { row($0) }
                diagnostics
            }
            .pulledDown { await load() }
        }
        .navigationTitle("System check")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Copy report", systemImage: "doc.on.doc", action: copy).disabled(checks.value == nil)
            }
        }
        .said($said)
        .problem($problem)
        .sheet(item: $gathered) { got in
            ShareSheet(files: [got.copy.file]) { said = Said("Shared. It names files that couldn't be read.") }
        }
        .task(id: compacting) { if compacting { await seeCompacted() } }
        // It may have something to say from before this page opened
        .onChange(of: run.trouble, initial: true) {
            guard let words = run.trouble else { return }
            problem = words
            Upkeep.Checkup.shared.wasHeard()
        }
        // How long each took is only in the NAS's list
        .onChange(of: run.at) { if run.at == nil { Task { await load() } } }
        .task { await load() }
    }

    private func load() async {
        await session.load($checks, round: $round) { try await $0.timedChecks() }
    }

    /// How the last run came out, or how this one is going, and the button for the next.
    private func head(_ all: [CheckRow]) -> some View {
        let run = run
        let words = StatusView.summary(all, running: run.isRound ? run.at : nil, stopping: run.stopping)
        return VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 3) {
                Text(words.title).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink)
                Text(words.note).font(.footnote).foregroundStyle(Theme.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
            if run.isRound {
                Button("Stop") { Upkeep.Checkup.shared.stopSoon() }
                    .buttonStyle(.quiet)
                    .disabled(run.stopping)
            } else {
                Button("Check everything") { Upkeep.Checkup.shared.start(all, in: session) }
                    .buttonStyle(.primary)
                    .disabled(run.at != nil)
                    .accessibilityIdentifier("checkEverything")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card(padding: 16)
    }

    private func row(_ check: CheckRow) -> some View {
        let busy = run.at == check.key
        let verdict = busy ? "Checking…" : StatusView.verdict(check.state)
        let lead = check.state == "off" ? "To use it:" : "What to do:"
        return HStack(alignment: .top, spacing: 10) {
            if busy {
                ProgressView().iconColumn(24)
            } else {
                Upkeep.StandingMark(standing: StatusView.standing(check: check.state))
            }
            VStack(alignment: .leading, spacing: 3) {
                NameAndAmount(spacing: 22) {
                    // VoiceOver reads the whole check at its name, and the button beside it by itself
                    Text(check.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        .accessibilityLabel(busy ? "\(check.name), \(verdict)"
                                            : [check.name, verdict, check.said, check.fix.isEmpty ? "" : "\(lead) \(check.fix)"]
                                                .filter { !$0.isEmpty }.joined(separator: ", "))
                } amount: {
                    TextButton(check.state == nil ? "Check" : "Again", small: true) { Upkeep.Checkup.shared.start([check], in: session) }
                        .disabled(run.at != nil)
                        .accessibilityLabel("\(check.state == nil ? "Check" : "Check again"): \(check.name)")
                }
                Group {
                    Text(verdict).foregroundStyle(Theme.muted)
                    if !busy, !check.said.isEmpty { Text(check.said).foregroundStyle(Theme.ink) }
                    if !busy, !check.fix.isEmpty {
                        Text("\(Text(lead).fontWeight(.semibold)) \(check.fix)").foregroundStyle(Theme.ink)
                    }
                }
                .font(.footnote)
                .accessibilityHidden(true)
                if !busy, let to = Self.way(from: check) {
                    TextLink(check.state == "off" ? "Set it up" : "Open", to: to, small: true)
                        .accessibilityLabel("\(check.state == "off" ? "Set up" : "Open where to fix"): \(check.name)")
                }
                if !busy, check.state != "ok", check.link == Self.compactLink { compact }
            }
            .wordsColumn()
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    /// What the NAS says of a check that's put right here, by a button.
    nonisolated static let compactLink = "act:dbCompact"

    /// The button for a database that's half empty room, or that it's being compacted.
    @ViewBuilder private var compact: some View {
        if compacting {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("Compacting…").font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .padding(.top, 4)
        } else {
            AskingButton("Compact", question: "Compact the database?", detail: Self.compactWords, yes: "Compact", action: startCompacting)
                .buttonStyle(.quiet)
                .controlSize(.small)
                .padding(.top, 4)
                .accessibilityLabel("Compact the database")
                .accessibilityIdentifier("compactDatabase")
        }
    }

    nonisolated static let compactWords = "It gives the empty room in it back to the drive. Search and the lists pause for a few minutes while it runs. Nothing is lost."

    /// "Done: 4.2 GB is now 1.1 GB". A gigabyte is a thousand million bytes here, as in what the check
    /// says of the same database just above.
    nonisolated static func compacted(_ last: DatabaseState.Last) -> String {
        func size(_ bytes: Int64) -> String { String(format: "%.1f GB", locale: Locale(identifier: "en_US_POSIX"), Double(bytes) / 1_000_000_000) }
        return "Done: \(size(last.before)) is now \(size(last.after))"
    }

    private func startCompacting() {
        Task {
            var begun = false
            problem = await session.attempt {
                try await $0.compactDatabase()
                begun = true
            }
            guard begun else { return }
            said = Said("Compacting. This page says when it's done.")
            compacting = true
        }
    }

    /// Asks now and then whether the database has been compacted, while the page is open, for twenty
    /// minutes at most, as the web's page does.
    private func seeCompacted() async {
        guard let client = session.client else { return compacting = false }
        for _ in 0..<240 {
            guard (try? await Task.sleep(for: .seconds(5))) != nil, session.client === client else { return }
            // No answer: it's busy with it. That's no sign that the NAS is gone
            guard let now = try? await client.databaseState(), !now.running else { continue }
            if let last = now.last { said = Said(Self.compacted(last)) }
            if let check = checks.value?.all.checks.first(where: { $0.link == Self.compactLink || $0.key == "database" }) {
                Upkeep.Checkup.shared.start([check], in: session)
            }
            break
        }
        if !Task.isCancelled { compacting = false }
    }

    /// The web's button at the top, with what it says when it's pointed at.
    private var diagnostics: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text("Diagnostics").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                Text(Self.diagnosticsWords).font(.footnote).foregroundStyle(Theme.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 10) {
                Button(action: gather) { Label("Download diagnostics", systemImage: "arrow.down.circle") }
                    .buttonStyle(.quiet)
                    .disabled(gathering)
                    .accessibilityIdentifier("downloadDiagnostics")
                if gathering { ProgressView().accessibilityLabel("Putting it together") }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card(padding: 16)
    }

    nonisolated static let diagnosticsWords = "One text file to send along with a problem: versions, containers, what's indexed and what failed, the last scans, the drives, and the last warnings. No file contents, passwords or keys; it does name files that couldn't be read."
    /// For a OneNAS from before there was such a file.
    nonisolated static let tooOld = "Your OneNAS doesn't have this yet. It comes with an update."

    private func gather() {
        gathering = true
        Task {
            var got: BackupCopy?
            let why = await session.attempt { client in
                do {
                    let file = try await client.diagnostics()
                    let copy = try BackupCopy(named: file.name)
                    try file.data.write(to: copy.file)
                    got = copy
                } catch APIError.notFound {
                    throw APIError.notFound(Self.tooOld)
                }
            }
            gathering = false
            problem = why
            if let got { gathered = Gathered(copy: got) }
        }
    }

    /// Where to go about a check that isn't well, or isn't set up. What Status has a card for, and so
    /// has no way to from there, is a page away from here.
    nonisolated static func way(from check: CheckRow) -> Route? {
        // Its button is right here
        if check.link?.hasPrefix("act:") == true { return nil }
        if let way = StatusView.way(from: check) { return way }
        guard let state = check.state, state != "ok", let link = check.link, link.hasPrefix("#/") else { return nil }
        return Page.status.route
    }

    private func copy() {
        guard let checks = checks.value else { return }
        UIPasteboard.general.string = Self.report(checks, found: run.found, from: "\(OneNASClient.userAgent), iOS \(UIDevice.current.systemVersion)")
        said = Said("Copied. It has no passwords or keys in it, but it may name other computers' addresses on your network.")
    }

    /// The report as the web app writes it: which OneNAS it is and what it was asked with, then a line
    /// for each check.
    nonisolated static func report(_ checks: TimedChecks, found: [String: CheckRow], from device: String) -> String {
        let lines = StatusView.latest(checks.all.checks, found: found).map { check in
            let verdict = check.state == nil ? "Not checked" : StatusView.verdict(check.state)
            // One that was made again since took its own time, which only the NAS's next list has
            let isListed = checks.all.checks.contains { $0.key == check.key && $0.at == check.at }
            let took = isListed ? checks.took[check.key].map { " (\(String(format: "%g", $0))s)" } : nil
            return "\(verdict.padding(toLength: 13, withPad: " ", startingAt: 0)) \(check.name): \(check.said)\(took ?? "")"
        }
        return (["OneNAS \(checks.all.version) system check", device] + lines).joined(separator: "\n")
    }
}
