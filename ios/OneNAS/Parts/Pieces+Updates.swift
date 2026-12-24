import SwiftUI

// What the Updates page has besides its settings, as the web app's has it (updates.ts): which version
// is on the NAS, the new one and how installing it goes, the programs OneNAS works with, and its restart.

/// What's known about OneNAS's version, and what's being done about it. The page keeps one, and has it
/// ask for news for as long as the page shows and there's something going on.
@MainActor @Observable
final class Updating {
    /// How a restart asked for here is going.
    enum Restart { case going, back, lost }

    /// Nil until the NAS has said.
    private(set) var now: Updates?
    private(set) var restart: Restart?
    /// GitHub is being asked for new versions.
    private(set) var checking = false
    /// The NAS doesn't answer in the middle of an update: that's OneNAS restarting.
    private(set) var offline = false
    /// An update's bar never goes back, whatever the build prints.
    private(set) var furthest = 0
    /// When an update was started here. One that was going already began nobody here knows when.
    private(set) var began: Date?
    /// Goes up when something was started here: there's news to ask for again.
    private(set) var round = 0
    /// The version there was when the update began. Another one means it's done.
    @ObservationIgnored private var before: String?
    /// How long it waits between one look and the next, as a share of what's usual. The tests don't.
    @ObservationIgnored private let pace: Double

    init(pace: Double = 1) { self.pace = pace }

    /// An update is being installed, or the programs are being fetched: OneNAS restarts at the end of
    /// either, and nothing else can be started meanwhile.
    var isBusy: Bool { now?.isBusy == true || now?.system?.isBusy == true || restart == .going }
    /// There is a new version, or word of how installing one went.
    var hasNews: Bool { now.map { $0.available || $0.status?.state != nil } ?? false }

    func wake() { round += 1 }

    /// Asks how things are, and goes on asking until nothing is going on any more.
    func follow(_ session: Session) async {
        guard let client = session.client else { return }
        await ask(client, session)
        while !Task.isCancelled, session.client === client, let now, now.isBusy || now.system?.isBusy == true {
            // A few minutes for an update, up to twenty for the programs
            try? await Task.sleep(for: .seconds((now.isBusy ? 2 : 5) * pace))
            guard !Task.isCancelled else { return }
            await ask(client, session)
        }
    }

    private func ask(_ client: OneNASClient, _ session: Session) async {
        do {
            let got = try await Session.within(8) { try await client.updates() }
            guard !Task.isCancelled else { return }
            take(got, session)
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {
            guard !Task.isCancelled, let now, now.isBusy || now.system?.isBusy == true else { return }
            offline = true
            if now.isBusy { furthest = max(furthest, now.progress(offline: true).percent) }
        }
    }

    private func take(_ got: Updates, _ session: Session) {
        offline = false
        if let before, got.current != before {
            self.before = nil
            var done = got
            done.status = .init(state: "done", message: "Updated to v\(got.current)")
            now = done
            furthest = 100
            // What this version has and can do, for every page
            Task { await session.refreshConfig() }
            return
        }
        now = got
        before = got.isBusy ? got.current : nil
        guard got.status?.state != nil else { return }
        let percent = got.progress().percent
        // Failed, it stays where it got to
        if got.status?.state != "failed" { furthest = max(furthest, percent) } else if furthest == 0 { furthest = percent }
    }

    // ---------------------------------------------------------------- what can be asked for. Each gives back what went wrong

    func check(_ session: Session) async -> String? {
        checking = true
        defer { checking = false }
        var got: Updates?
        let problem = await session.attempt { got = try await $0.checkForUpdates() }
        if let got {
            take(got, session)
            Task { await session.refreshConfig() }          // whether there's one to tell of elsewhere
        }
        return problem
    }

    func install(_ session: Session) async -> String? {
        if let problem = await session.attempt({ try await $0.installUpdate() }) { return problem }
        restart = nil
        furthest = 0
        began = .now
        if var going = now {
            before = going.current
            going.status = .init(state: "queued", tag: going.latest)
            going.log = nil
            now = going
        }
        wake()
        return nil
    }

    func refreshTools(_ session: Session) async -> String? {
        var got: Updates.Tools?
        let problem = await session.attempt { got = try await $0.refreshTools() }
        if let got {
            now?.system = got
            wake()
        }
        return problem
    }

    func refreshTools(monthly: Bool, _ session: Session) async -> String? {
        let was = now?.system
        now?.system?.auto = monthly         // at once, under the finger
        var got: Updates.Tools?
        let problem = await session.attempt { got = try await $0.refreshTools(monthly: monthly) }
        now?.system = got ?? was
        return problem
    }

    /// Asks OneNAS to restart and waits for it: it has to go away first, and then come back.
    func restart(_ session: Session) async -> String? {
        guard let client = session.client else { return nil }
        restart = .going
        if let problem = await session.attempt({ try await $0.restartOneNAS() }) {
            restart = nil
            return problem
        }
        let asked = Date.now
        var went = false
        while -asked.timeIntervalSinceNow < 180 {
            try? await Task.sleep(for: .seconds(2 * pace))
            guard session.client === client else { return nil }
            let there = (try? await Session.within(4) { try await client.health() }) != nil
            if !there { went = true }
            // One that was never seen to go was quick about it: half a minute is enough
            else if went || -asked.timeIntervalSinceNow > 30 * pace {
                restart = .back
                await session.refreshConfig()
                wake()
                return nil
            }
        }
        restart = .lost
        return nil
    }
}

enum UpdatePieces {
    /// Which version is on the NAS, and a way to look for a newer one.
    struct Version: View {
        var updating: Updating
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            HStack(spacing: 14) {
                Mark(size: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text("OneNAS v\(updating.now?.current ?? session.config?.version ?? "")").font(.headline).foregroundStyle(Theme.ink)
                    Text(standing).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.vertical, 6)
            .accessibilityElement(children: .combine)

            Button { Task { problem = await updating.check(session) } } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: "Check now", icon: "arrow.clockwise", detail: checked)
                    Spacer(minLength: 8)
                    if updating.checking { ProgressView() }
                }
            }
            .disabled(updating.checking || updating.isBusy)
            .opacity(updating.isBusy ? 0.55 : 1)
            // What GitHub said just now, or why the last look came to nothing
            if let check = updating.now?.check, let words = check.message, !words.isEmpty {
                if check.ok { small(words) } else { SettingsWarning(text: words) }
            } else if let error = updating.now?.error, !error.isEmpty {
                SettingsWarning(text: error)
            }
        }

        private var standing: String {
            guard let now = updating.now else { return " " }
            if now.isBusy { return now.latest.isEmpty ? "Being updated" : "Being updated to \(now.latest)" }
            if now.available { return "\(now.latest) is out" }
            return now.latest.isEmpty ? "What's the latest isn't known yet" : "You're on the latest version"
        }

        private var checked: String {
            Upkeep.dayTime(Upkeep.moment(updating.now?.checked), inLine: true).map { "Last checked \($0)" } ?? "Not checked yet"
        }
    }

    /// The new version: what's in it and the button that installs it, or how installing it goes.
    struct New: View {
        var updating: Updating
        @Binding var problem: String?
        @Environment(Session.self) private var session
        /// All of what's new, and not only the start of it.
        @State private var whole = false
        @State private var asked = false

        var body: some View {
            if let now = updating.now {
                if now.status?.state != nil { Going(updating: updating, now: now) }
                if now.available, !now.isBusy { offer(now) }
            }
        }

        @ViewBuilder private func offer(_ now: Updates) -> some View {
            Group {
                VStack(alignment: .leading, spacing: 12) {
                    Label {
                        Text("\(now.latest) is available").font(.headline).foregroundStyle(Theme.ink)
                    } icon: {
                        Image(systemName: "arrow.down.circle.fill").foregroundStyle(Theme.shared.accent)
                    }
                    AskingButton(question: "Install \(now.latest)?",
                                 detail: "OneNAS will be unavailable for a few minutes while it rebuilds. Your settings and index are kept.",
                                 yes: "Install \(now.latest)") {
                        asked = true
                        Task {
                            problem = await updating.install(session)
                            asked = false
                        }
                    } label: {
                        Text(asked ? "Starting…" : "Update now").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.primary)
                    .disabled(!now.updaterOnline || updating.isBusy || asked)
                }
                .padding(.vertical, 6)
                if !now.updaterOnline {
                    SettingsWarning(text: "The updater isn't running on the NAS yet. Run install.sh on the NAS once (see the README); after that, updates install from here.")
                }
                let news = now.news
                if !news.isEmpty {
                    let some = 7
                    VStack(alignment: .leading, spacing: 9) {
                        ForEach(whole ? news : Array(news.prefix(some))) { News(note: $0) }
                    }
                    .padding(.vertical, 4)
                    if news.count > some {
                        Button(whole ? "Show less" : "Show everything that's new") { withAnimation(.snappy) { whole.toggle() } }
                            .font(.subheadline)
                    }
                }
            }
            .listRowBackground(Theme.card.overlay(Theme.shared.soft))
        }
    }

    /// One line of what's new.
    struct News: View {
        var note: Updates.Note

        var body: some View {
            switch note.kind {
            case .version:
                let (version, day) = Self.version(note.text)
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(version).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    if let day { Text(day).font(.footnote).foregroundStyle(Theme.muted) }
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
            case .heading:
                Text(note.text).font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
            case .bullet:
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("•").foregroundStyle(Theme.muted).accessibilityHidden(true)
                    Text(Self.marked(note.text)).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                }
                .font(.subheadline)
            case .text:
                Text(Self.marked(note.text)).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            }
        }

        /// The bold and the code of a line, as the change log marks them.
        nonisolated static func marked(_ text: String) -> AttributedString {
            (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(text)
        }

        /// "0.24.0 - 2026-12-30" as a name and a day.
        nonisolated static func version(_ text: String) -> (String, String?) {
            let parts = text.components(separatedBy: " - ")
            guard parts.count == 2, let day = Words.day(Dates.parse(parts[1])) else { return (text, nil) }
            return ("v\(parts[0])", day)
        }
    }

    /// How installing goes, from the first download to the restart, and how it ended.
    struct Going: View {
        var updating: Updating
        var now: Updates
        /// The build's own words. Open by itself when it failed.
        @State private var open: Bool?

        private var failed: Bool { now.status?.state == "failed" }
        private var done: Bool { now.status?.state == "done" }

        var body: some View {
            let progress = now.progress(offline: updating.offline)
            VStack(alignment: .leading, spacing: 12) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text(failed ? "Update failed" : done && progress.words.isEmpty ? "Updated" : progress.words)
                        .font(.headline).foregroundStyle(Theme.ink)
                    Spacer(minLength: 8)
                    if !failed, !done { HowFar(percent: percent(progress), began: updating.began) }
                }
                if !done {
                    ProgressView(value: Double(percent(progress)), total: 100)
                        .tint(failed ? Theme.critical : Theme.shared.accent)
                        .accessibilityHidden(true)
                }
                Upkeep.Flow(spacing: 14, lineSpacing: 6) {
                    ForEach(Updates.Progress.Stage.allCases, id: \.self) { step($0, at: progress.stage) }
                }
                if failed {
                    Text(now.status?.message ?? "").font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
                } else if !done {
                    small("This takes a few minutes. You can leave this page: the update keeps going.")
                }
            }
            .padding(.vertical, 6)
            .animation(.snappy, value: progress)
            if let log = now.log, !log.isEmpty {
                // Not a DisclosureGroup: that sets what it unfolds in from the edge, and the log needs the width
                let shown = open ?? failed
                Button { withAnimation { open = !shown } } label: {
                    HStack {
                        Text("Details").foregroundStyle(Theme.ink)
                        Spacer()
                        Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                            .rotationEffect(.degrees(shown ? 90 : 0))
                            .accessibilityHidden(true)
                    }
                    .contentShape(Rectangle())
                }
                .accessibilityValue(shown ? "Open" : "Closed")
                .listRowSeparator(shown ? .hidden : .automatic, edges: .bottom)
                if shown {
                    ScrollView {
                        Text(log).font(.caption2.monospaced()).foregroundStyle(Theme.ink).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                    }
                    .defaultScrollAnchor(.bottom)
                    .frame(height: 240)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .padding(.bottom, 6)
                }
            }
        }

        private func percent(_ progress: Updates.Progress) -> Int { failed ? updating.furthest : max(updating.furthest, progress.percent) }

        /// "Build", with a tick once it's behind, a cross where it stopped, and in the accent while it's at it.
        private func step(_ stage: Updates.Progress.Stage, at now: Updates.Progress.Stage) -> some View {
            let behind = stage.rawValue < now.rawValue || done
            let here = stage == now && !behind
            let name = switch stage { case .download: "Download"; case .build: "Build"; case .restart: "Restart"; case .done: "Done" }
            return HStack(spacing: 5) {
                Image(systemName: behind ? "checkmark.circle.fill" : here ? failed ? "xmark.circle.fill" : "circle.dotted" : "circle")
                    .foregroundStyle(behind ? Theme.good : here ? failed ? Theme.warn : Theme.shared.accent : Theme.muted)
                    .accessibilityHidden(true)
                Text(name).foregroundStyle(here ? Theme.ink : Theme.muted)
            }
            .font(.footnote.weight(here ? .semibold : .regular))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(name + (behind ? ", done" : here ? failed ? ", failed" : ", going on" : ", still to come"))
        }
    }

    /// "42% · 3:05", counting by itself.
    private struct HowFar: View {
        var percent: Int
        var began: Date?

        var body: some View {
            TimelineView(.periodic(from: .now, by: 1)) { at in
                let seconds = began.map { max(0, Int(at.date.timeIntervalSince($0))) }
                Text("\(percent)%" + (seconds.map { " · \($0 / 60):" + String(format: "%02d", $0 % 60) } ?? ""))
                    .font(.footnote.monospacedDigit()).foregroundStyle(Theme.muted)
            }
        }
    }

    /// The programs OneNAS works with: fetched afresh once a month, or now.
    struct Tools: View {
        var updating: Updating
        /// What a search in Settings brings up this card by.
        var anchor: String
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            let tools = updating.now?.system
            Toggle(isOn: Binding(get: { tools?.auto ?? true }, set: { on in
                Task { problem = await updating.refreshTools(monthly: on, session) }
            })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Refresh once a month").foregroundStyle(Theme.ink)
                    Text("At 4 in the morning. Off, only when you ask.").font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .disabled(tools == nil)
            .id(anchor)
            Button { Task { problem = await updating.refreshTools(session) } } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: tools?.isBusy == true ? "Refreshing…" : "Refresh now", icon: "arrow.triangle.2.circlepath", detail: when(tools))
                    Spacer(minLength: 8)
                    if tools?.isBusy == true { ProgressView() }
                }
            }
            .disabled(tools == nil || updating.isBusy)
            .opacity(tools == nil || updating.isBusy ? 0.55 : 1)
            if let tools, tools.isBusy {
                small((updating.offline ? "Restarting OneNAS" : tools.message?.isEmpty == false ? tools.message! : "Waiting for the updater")
                      + ". It takes 5 to 20 minutes; you can leave this page.")
            } else if tools?.state == "failed", let words = tools?.message, !words.isEmpty {
                SettingsWarning(text: words)
            }
        }

        private func when(_ tools: Updates.Tools?) -> String {
            Upkeep.dayTime(Upkeep.moment(tools?.done), inLine: true).map { "Last refreshed \($0)" } ?? "Not refreshed yet"
        }
    }

    /// OneNAS's own restart.
    struct Restart: View {
        var updating: Updating
        var anchor: String
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            let offline = updating.now?.updaterOnline == false
            let still = offline || updating.isBusy || updating.now == nil
            AskingButton(question: "Restart OneNAS now?", detail: "It's back in about half a minute.", yes: "Restart OneNAS") {
                Task { problem = await updating.restart(session) }
            } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: updating.restart == .going ? "Restarting…" : "Restart OneNAS", icon: "power",
                                  detail: offline ? "Needs the updater, which isn't running on the NAS." : nil)
                    Spacer(minLength: 8)
                    if updating.restart == .going { ProgressView() }
                }
            }
            .disabled(still)
            .opacity(still && updating.restart != .going ? 0.55 : 1)
            .id(anchor)
            switch updating.restart {
            case .back:
                Label {
                    Text("OneNAS is back.").font(.footnote).foregroundStyle(Theme.ink)
                } icon: {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.good)
                }
            case .lost:
                SettingsWarning(text: "OneNAS hasn't come back yet. If it stays away, look at the NAS itself.")
            default: EmptyView()
            }
        }
    }

    /// Where new versions come from, which is only changed on the NAS.
    struct Source: View {
        var updating: Updating

        var body: some View {
            if let repo = updating.now?.repo, !repo.isEmpty {
                small("Updates come from \(repo), branch \(updating.now?.branch ?? "main"). For safety this can only be changed in .env on the NAS (UPDATE_REPO, UPDATE_BRANCH), not here.")
            }
        }
    }

    /// On the front page, to the owner: a new version is out. The web app's "Update" in its top bar.
    struct Out: View {
        @Environment(Session.self) private var session

        var body: some View {
            if let config = session.config, config.me.owner, config.updateAvailable == true {
                NavigationLink(value: Route.setting("updates")) {
                    HStack(spacing: 12) {
                        Image(systemName: "arrow.down.circle.fill").foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
                        Text("OneNAS \(config.updateLatest ?? "") is available").font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 8)
                        Chevron()
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 12)
                    .frame(minHeight: 44)
                    .background(Theme.shared.soft, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Theme.shared.accent.opacity(0.35)))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("updateOut")
            }
        }
    }
}

/// A line of small print, for the pieces above.
@MainActor private func small(_ text: String) -> some View {
    Text(text).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
}
