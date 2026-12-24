import SwiftUI

/// The apps on the NAS, as the web app's Apps page has them: every Docker container (OneNAS's own,
/// Immich, Tailscale…), whether it's running and healthy, what it uses, and whether a newer image
/// is out. The web's table is a card to each compose project here, and a row leads to the app's
/// own page, which has its log and Restart. The owner's: the NAS lists its apps for no one else.
struct NasAppsView: View {
    @Environment(Session.self) private var session
    @State private var apps: Loaded<Insight.Apps> = .waiting
    @State private var problem: String?
    /// The NAS was asked to read Docker again, and the page is waiting to see that it has.
    @State private var asked: Insight.Asked?
    @AccountOption("apps.hide_stopped") private var hidesStopped: Bool
    @AccountOption("apps.hide_onenas") private var hidesOneNAS: Bool
    @AccountOption("apps.group") private var groups: Bool
    @AccountOption("apps.pins") private var pins: [String]
    /// The owner is told of a newer image wherever the NAS sends its alerts, and not only here.
    @AccountOption("apps.alerts") private var alerts: Bool
    /// The NAS has somewhere to send them. Nil until it has said.
    @State private var canSend: Bool?
    @Environment(Router.self) private var router: Router?

    var body: some View {
        LoadedView(state: apps, retry: load) { a in
            Upkeep.Scroll {
                header(a)
                notices(a)
                let groups = Insight.arrange(a, hideStopped: hidesStopped, hideOneNAS: hidesOneNAS,
                                             grouped: groups, pins: pins)
                if a.apps.isEmpty {
                    if a.online { CardEmpty(icon: "shippingbox", text: "No containers reported yet. Give it a minute.").card() }
                } else if groups.isEmpty {
                    CardEmpty(icon: "slider.horizontal.3", text: "All of them are hidden. Choose what this page shows from the menu at the top.").card()
                }
                CardColumns(spacing: 14) {
                    ForEach(groups) { group in
                        TitledCard(title: group.name, note: Upkeep.count(group.apps.count, "app", "apps")) {
                            Upkeep.Lines {
                                ForEach(group.apps) { app in row(app) }
                            }
                        }
                    }
                }
                Text(Self.footnote(a)).font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                news
            }
            .refreshable { await load() }
        }
        .navigationTitle("Apps")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button("Refresh", systemImage: "arrow.clockwise") { refresh() }
                    .disabled(asked != nil)
                    .accessibilityHint("Has the NAS read its apps again now")
                    .accessibilityIdentifier("appsRefresh")
                showMenu
            }
        }
        .problem($problem)
        .task { await load() }
        .task(id: asked) {
            guard let asked else { return }
            // The NAS reads Docker within a few seconds of being asked; past half a minute it won't
            for _ in 0..<7 {
                try? await Task.sleep(for: .seconds(4))
                if Task.isCancelled { return }
                await load()
                if apps.value?.checked != asked.before { break }
            }
            self.asked = nil
        }
        .task(id: alerts) { await askWhetherAlertsGo() }
    }

    /// The web app's choices for this page (Customize, Apps).
    private var showMenu: some View {
        Menu {
            Group {
                Section("Show") {
                    Toggle("Stopped apps", isOn: Binding(get: { !hidesStopped }, set: { hidesStopped = !$0 }))
                    Toggle("OneNAS's own containers", isOn: Binding(get: { !hidesOneNAS }, set: { hidesOneNAS = !$0 }))
                }
                Section {
                    Toggle("Group by compose project", isOn: $groups)
                }
                Section("When a newer image is published") {
                    Toggle("Send an alert", isOn: $alerts)
                }
            }
            .menuActionDismissBehavior(.disabled)
            Section {
                Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("apps")) }
            }
        } label: {
            Label("What this page shows", systemImage: "slider.horizontal.3")
        }
        .accessibilityIdentifier("appsShow")
    }

    // ---------------------------------------------------------------- at a glance

    private func header(_ a: Insight.Apps) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            BigNumber(value: a.apps.count.formatted(), words: a.apps.count == 1 ? "container on this NAS" : "containers on this NAS")
            if asked != nil {
                Text("Refreshing…").font(.footnote).foregroundStyle(Theme.muted).padding(.top, 4)
            }
        }
        .padding(.horizontal, 4)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("appsHeader")
    }

    @ViewBuilder
    private func notices(_ a: Insight.Apps) -> some View {
        if !a.online {
            Upkeep.Notice(icon: "exclamationmark.triangle",
                          text: "OneNAS's updater service isn't running, and it's what reads Docker. Run install.sh on the NAS once (or update OneNAS) to add it.", warn: true)
        }
        if !a.problems.isEmpty {
            Upkeep.Notice(icon: "exclamationmark.circle", title: "Needs a look", text: a.problems.joined(separator: ", "), warn: true)
        }
        if !a.updates.isEmpty {
            Upkeep.Notice(icon: "arrow.down.circle", title: "Newer images published",
                          text: "\(a.updates.joined(separator: ", ")). Update them the way you installed them (UGOS's Docker app, Portainer, or “docker compose pull && docker compose up -d”). OneNAS updates itself in Settings → Updates.")
        }
    }

    /// When the list was read, and how often it is: the web app's line under it.
    nonisolated static func footnote(_ a: Insight.Apps) -> String {
        (Upkeep.dayTime(Upkeep.moment(a.checked), inLine: true).map { "Read \($0). " } ?? "")
            + (Upkeep.day(Upkeep.moment(a.updatesChecked)).map { "Image updates checked \($0). " } ?? "")
            + "Refreshed every minute; newer images are looked up once a day. Images built on this NAS (like OneNAS's) aren't checked."
    }

    /// Whether an alert is sent about a newer image, and the way to what's missing for it.
    private var news: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(Self.news(alerts: alerts, canSend: canSend)).font(.footnote).foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("appsAlerts")
            if alerts, canSend == false {
                TextLink("Set up alerts", to: .setting("alerts"), small: true).accessibilityIdentifier("appsAlertsSetUp")
            }
        }
        .padding(.horizontal, 4)
    }

    nonisolated static func news(alerts: Bool, canSend: Bool?) -> String {
        guard alerts else { return "A newer image only shows here. To get an alert as well, turn it on in the menu at the top." }
        return canSend == false ? "A newer image only shows here: alerts aren't set up yet."
                                : "An alert is sent when a newer image is published."
    }

    // ---------------------------------------------------------------- one app's row

    private func row(_ app: Insight.App) -> some View {
        let pinned = Insight.isPinned(app, pins: pins)
        return PageLink { AppDetailView(app: app) } label: {
            HStack(alignment: .top, spacing: 10) {
                Upkeep.StandingMark(standing: Insight.standing(app.app))
                VStack(alignment: .leading, spacing: 5) {
                    Upkeep.NameAndChips {
                        Text(app.title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    } chips: {
                        Insight.StateChips(app: app.app)
                    }
                    if !app.app.image.isEmpty {
                        Text(Insight.image(app.app.image)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1, large: nil).truncationMode(.middle)
                    }
                    Insight.AppUse(app: app)
                }
                .wordsColumn()
                Chevron().padding(.top, 5)
            }
            .contentShape(Rectangle())
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Insight.spoken(app))
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button(pinned ? "Unpin" : "Pin to the top", systemImage: pinned ? "pin.slash" : "pin") {
                pins = Insight.pins(pins, with: app, pinned: !pinned)
            }
        }
    }

    // ---------------------------------------------------------------- asking and loading

    /// Has the NAS read Docker now, not at its next minute, and looks again until it has.
    private func refresh() {
        Task {
            problem = await session.attempt { try await $0.refreshApps() }
            // With the updater not running nobody reads the request: just look at what's there
            if problem == nil, apps.value?.online == true {
                asked = Insight.Asked(before: apps.value?.checked)
            } else {
                await load()
            }
        }
    }

    private func load() async {
        await session.load($apps) { try await $0.appsInFull() }
    }

    /// Only of interest once there are alerts to send. Without an answer the page says nothing of it.
    private func askWhetherAlertsGo() async {
        guard alerts, let client = session.client else { return }
        do {
            let can = try await client.canSendAlerts()
            if session.client === client { canSend = can }
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {}
    }
}

// MARK: - One app

/// One app on the NAS: how it's doing and what it uses, the image it runs, the ports it answers
/// on, its recent log, and Restart. The web app keeps all of this on the row of its table, with
/// the log under it; a phone gives it a page.
struct AppDetailView: View {
    @Environment(Session.self) private var session
    @State private var app: Loaded<Insight.App>
    /// When the NAS last said how the app is doing. How long it has been up is as of then.
    @State private var read = Date.now
    @State private var problem: String?
    @State private var confirming = false
    /// A restart is on its way to the NAS.
    @State private var sending = false
    /// When a restart was asked for, until the app has been seen to come back.
    @State private var restarted: Date?
    /// When the last one was asked for, if the page gave up on seeing it.
    @State private var missed: Date?
    @State private var log: LogState = .closed
    /// When the log was asked for, until it's here.
    @State private var logAsked: Date?
    @AccountOption("apps.pins") private var pins: [String]
    private let name: String

    /// One thing at a time: the NAS has room for a single request to the updater, and one for the
    /// log would take the place of a restart that hasn't been picked up.
    private var restarting: Bool { sending || restarted != nil }

    private enum LogState: Equatable {
        case closed, asking, late
        case here(text: String, at: Date?)
    }

    /// The page opens on the app as the list had it, and then asks for itself.
    init(app: Insight.App) {
        name = app.app.name
        _app = State(initialValue: .here(app))
    }

    var body: some View {
        LoadedView(state: app, retry: load) { one in
            Upkeep.Scroll {
                header(one)
                figures(one)
                CardColumns(spacing: 14) {
                    about(one)
                    if !one.ports.isEmpty { ports(one) }
                    recentLog(one).spansColumns()
                    restart(one)
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("App")         // its name is the heading right under this
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let one = app.value {
                let pinned = Insight.isPinned(one, pins: pins)
                ToolbarItem(placement: .topBarTrailing) {
                    Button(pinned ? "Unpin" : "Pin to the top", systemImage: pinned ? "pin.fill" : "pin") {
                        pins = Insight.pins(pins, with: one, pinned: !pinned)
                    }
                    .accessibilityIdentifier("appDetailPin")
                }
            }
        }
        .problem($problem)
        .task { await load() }
        .task(id: restarted) { await watchRestart() }
        .task(id: logAsked) { await fetchLog() }
    }

    // ---------------------------------------------------------------- how it's doing

    private func header(_ one: Insight.App) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(one.title).font(.title2.weight(.semibold)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Upkeep.StandingMark(standing: Insight.standing(one.app))
                Flow(spacing: 6, lineSpacing: 6) { Insight.StateChips(app: one.app) }
            }
        }
        .padding(.horizontal, 4)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("appDetailHeader")
    }

    private func figures(_ one: Insight.App) -> some View {
        let restarts = one.app.restarts ?? 0
        return Upkeep.Figures {
            Upkeep.Figure(label: "Up for", value: one.app.upSeconds.map { Upkeep.upFor($0) } ?? "–")
            Upkeep.Figure(label: "Restarts", value: restarts.formatted(), note: restarts > 0 ? "by itself" : "", warns: restarts > 5)
            Upkeep.Figure(label: "CPU", value: one.cpu.map(Insight.cpu) ?? "–", note: one.cpu == nil ? "" : "of one core")
            Upkeep.Figure(label: "Memory", value: one.mem.map { Insight.memory($0) } ?? "–")
        }
    }

    // ---------------------------------------------------------------- what it is

    private func about(_ one: Insight.App) -> some View {
        TitledCard(title: "About this app") {
            VStack(alignment: .leading, spacing: 8) {
                if !one.app.image.isEmpty { Upkeep.Fact(label: "Image", value: one.app.image) }
                if one.title != one.app.name { Upkeep.Fact(label: "Container", value: one.app.name) }
                if !one.project.isEmpty { Upkeep.Fact(label: "Compose project", value: one.project) }
                Upkeep.Fact(label: "Newer image", value: Self.newer(one))
            }
            if one.app.update == true {
                Insight.Note("A newer image is published for this tag. Update it the way you installed it (UGOS's Docker app, Portainer, or “docker compose pull && docker compose up -d”).")
            }
        }
    }

    /// Whether its image has a newer one out, as far as the NAS can tell.
    nonisolated static func newer(_ one: Insight.App) -> String {
        if one.builtHere { return "Built on this NAS, so not checked" }
        return switch one.app.update {
        case true?: "Published"
        case false?: "None"
        case nil: "Not checked yet"
        }
    }

    /// The ports it answers on, each a way to open what's there in a browser.
    private func ports(_ one: Insight.App) -> some View {
        TitledCard(title: "Ports") {
            Upkeep.Lines {
                ForEach(one.ports, id: \.self) { port in
                    let place = Insight.port(port, on: session.client?.base)
                    if let url = place.url {
                        Link(destination: url) {
                            HStack(alignment: .firstTextBaseline, spacing: 8) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(place.number).font(.subheadline.weight(.medium)).monospacedDigit().foregroundStyle(Theme.shared.accent)
                                    if let inside = place.inside { Insight.Note("Port \(inside) inside the app") }
                                }
                                Spacer(minLength: 8)
                                Image(systemName: "arrow.up.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted.opacity(0.7))
                                    .accessibilityHidden(true)
                            }
                            // The room around a row is part of it: by itself, one line is little to hit
                            .padding(.vertical, 12)
                            .contentShape(Rectangle())
                        }
                        .padding(.vertical, -12)
                        .accessibilityLabel("Port \(place.number)")
                        .accessibilityHint("Opens it in a browser")
                    } else {
                        Text(port).font(.subheadline).monospacedDigit().foregroundStyle(Theme.ink)
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- its log

    @ViewBuilder
    private func recentLog(_ one: Insight.App) -> some View {
        TitledCard(title: "Recent log") {
            switch log {
            case .closed:
                Insight.Note("The last 300 lines it wrote.")
                TextButton("Show the log") { logAsked = .now }
                    .disabled(restarting)
                    .accessibilityIdentifier("appDetailLogs")
            case .asking:
                HStack(spacing: 10) {
                    ProgressView()
                    Insight.Note("Asking for the log…")
                }
                .accessibilityElement(children: .combine)
            case .late:
                Insight.Note("The log didn't arrive. Is the updater service running?")
                TextButton("Try again") { logAsked = .now }
                    .disabled(restarting)
            case .here(let text, let at):
                if let read = Upkeep.dayTime(at, inLine: true) { Insight.Note("As it was \(read), the newest lines last.") }
                Insight.LogText(text: text)
                    // Most of the page's height and no more, so there's page left to scroll by
                    .containerRelativeFrame(.vertical) { tall, _ in min(440, max(180, tall * 0.62)) }
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                Filing.Buttons {
                    Button("Ask again") { logAsked = .now }
                        .disabled(restarting)
                        .opacity(restarting ? 0.45 : 1)
                    PageLink { AppDetailLogView(title: one.title, text: text) } label: { Text("Full page") }
                        .accessibilityIdentifier("appDetailLogPage")
                    ShareLink("Share", item: text)
                    Button("Close") { log = .closed }
                }
                .labelStyle(.titleOnly)
            }
        }
    }

    /// Asks the NAS's updater to fetch the log, and waits for it as long as the web app does:
    /// twenty looks, a second and a half apart.
    private func fetchLog() async {
        guard logAsked != nil else { return }
        log = .asking
        let name = name
        if let failed = await session.attempt({ try await $0.askForLog(of: name) }) {
            problem = failed
            log = .closed
            logAsked = nil
            return
        }
        for _ in 0..<20 {
            try? await Task.sleep(for: .milliseconds(1500))
            if Task.isCancelled { return }
            var came: Insight.AppLog?
            // One look that goes unanswered isn't the end of it: OneNAS may be the app restarting
            _ = await session.attempt { came = try await $0.log(of: name) }
            if let came, came.ready {
                let text = Insight.tidy(log: came.text ?? "")
                log = .here(text: text.isEmpty ? "(empty)" : text, at: Upkeep.moment(came.at))
                logAsked = nil
                return
            }
        }
        if Task.isCancelled { return }
        log = .late
        logAsked = nil
    }

    // ---------------------------------------------------------------- starting it again

    private func restart(_ one: Insight.App) -> some View {
        TitledCard(title: "Restart") {
            if one.canRestart {
                Insight.Note(restarting ? "Restarting \(one.app.name)…" : "It stops for a few seconds and starts again.")
                if !restarting, let missed, !Self.hasRestarted(one.app, read: read, since: missed) {
                    Text(Self.notYet(one.app)).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
                }
                TextButton("Restart") { confirming = true }
                    .disabled(restarting || logAsked != nil)
                    .accessibilityIdentifier("appDetailRestart")
                    .confirmationDialog("Restart \(one.app.name)? It stops for a few seconds.", isPresented: $confirming, titleVisibility: .visible) {
                        Button("Restart") { restartNow() }
                    }
            } else {
                Insight.Note("This one does the restarting for OneNAS, so it can't restart itself.")
            }
        }
    }

    private func restartNow() {
        guard !restarting, logAsked == nil else { return }
        let name = name
        sending = true
        missed = nil
        Task {
            // Before it's sent: an answer that takes its time can come when the app is up again already
            let asked = Date.now
            let failed = await session.attempt { try await $0.restartApp(name) }
            problem = failed
            if failed == nil { restarted = asked }
            sending = false
        }
    }

    /// Whether the app has started since a restart was `asked` for: when it was read, it had been up
    /// for less time than had gone by.
    nonisolated static func hasRestarted(_ app: NasApp, read: Date, since asked: Date) -> Bool {
        guard let up = app.upSeconds else { return false }
        return Double(up) < read.timeIntervalSince(asked)
    }

    /// What to say of a restart that nothing has been seen of. The updater may be busy, and get to it later.
    nonisolated static func notYet(_ app: NasApp) -> String {
        "It hasn't \(app.state == "running" ? "restarted" : "started again") yet, as far as the NAS can tell. Pull down to look again."
    }

    /// Looks until the app is seen to have started again, for most of a minute.
    private func watchRestart() async {
        guard let asked = restarted else { return }
        var seen = false
        for _ in 0..<10 {
            try? await Task.sleep(for: .seconds(5))
            if Task.isCancelled { return }
            await load()
            // An app that has gone from the NAS isn't coming back either: the page says so
            guard let one = app.value else { break }
            seen = Self.hasRestarted(one.app, read: read, since: asked)
            if seen { break }
        }
        if Task.isCancelled { return }
        if !seen { missed = asked }
        restarted = nil
    }

    private func load() async {
        let name = name
        let words = "That app isn't on the NAS any more."
        var gone = false
        await session.load($app) { c in
            guard let one = try await c.appsInFull().apps.first(where: { $0.app.name == name }) else {
                gone = true
                throw APIError.notFound(words)
            }
            read = .now
            return one
        }
        // A page that has something to show isn't told what went wrong with a later look. This is
        // no trouble with looking: the NAS answered, and has no such app.
        if gone { app = .failed(words) }
    }
}

/// An app's log with the whole screen to itself, opened at its newest lines.
struct AppDetailLogView: View {
    var title: String
    var text: String

    var body: some View {
        Insight.LogText(text: text)
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) { ShareLink(item: text) }
            }
    }
}
