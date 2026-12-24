import SwiftUI

/// Every place in the app besides Home and Search, by the names the web app's menu has for them.
/// Any but Settings can be a tab or a shortcut on Home (Settings chooses which); the Menu has the rest.
enum Page: String, Hashable, CaseIterable, Identifiable, Sendable {
    case files, photos, library, music, review, due, albums, offline, trash, tasks, status, activity, settings
    case menu, rules, automations, moves, analytics, pools, apps, importing, ask, addons
    case shared, dupes, similar, cleanup

    var id: String { rawValue }

    /// The web app's groups (Settings, Menu, "Group the menu"), and what's in each in its order.
    enum Group: String, CaseIterable, Identifiable, Sendable {
        case main, library, organize, system

        var id: String { rawValue }

        var title: String {
            switch self {
            case .main: "Main"
            case .library: "Library"
            case .organize: "Organize"
            case .system: "System"
            }
        }

        var pages: [Page] {
            switch self {
            case .main: [.ask, .files]
            case .library: [.photos, .albums, .shared, .offline, .music, .library]
            case .organize: [.due, .review, .dupes, .similar, .cleanup, .rules, .automations, .moves, .trash]
            case .system: [.analytics, .status, .pools, .tasks, .apps, .activity, .importing, .addons]
            }
        }
    }

    var canBeTab: Bool { self != .settings }

    /// Whether this account gets the page, by the web app's own rule for its menu: an account kept
    /// to some folders has its files, albums and the library; a viewer everything but Review, Trash
    /// and the upkeep; the upkeep is the owner's. The NAS refuses the rest whatever the app shows.
    /// Before the NAS has said who this is, nothing is held back.
    func isOpen(to me: Me?) -> Bool {
        guard let me, !me.owner else { return true }
        switch self {
        case .files, .library, .albums, .shared, .offline, .settings, .menu: return true
        case .photos, .music, .due, .ask: return !me.isLimited
        case .review, .dupes, .similar, .moves, .trash: return me.canEdit
        case .cleanup, .tasks, .status, .activity, .rules, .automations, .analytics, .pools, .apps, .importing, .addons: return false
        }
    }

    /// Whether this NAS has the page: Ask comes with the AI add-on, and the owner can take Music and
    /// the Library out of the menu.
    func isThere(on config: ServerConfig?) -> Bool {
        guard let config else { return true }
        switch self {
        case .ask: return config.has(addon: "ai")
        case .music: return config.musicMenu != false
        case .library: return config.libraryMenu != false
        default: return true
        }
    }

    /// Whether to offer it: the NAS has it, and this account gets it.
    func isOffered(by config: ServerConfig?) -> Bool { isThere(on: config) && isOpen(to: config?.me) }

    var title: String {
        switch self {
        case .files: "Files"
        case .photos: "Photos"
        case .library: "Library"
        case .music: "Music"
        case .review: "Review"
        case .due: "Coming up"
        case .albums: "Albums"
        case .offline: "On this iPhone"
        case .trash: "Trash"
        case .tasks: "Tasks"
        case .status: "Status"
        case .activity: "Activity"
        case .settings: "Settings"
        case .menu: "Menu"
        case .rules: "Rules"
        case .automations: "Automations"
        case .moves: "History"
        case .analytics: "Analytics"
        case .pools: "Storage pools"
        case .apps: "Apps"
        case .importing: "Import"
        case .ask: "Ask"
        case .addons: "Add-ons"
        case .shared: "Shared"
        case .dupes: "Duplicates"
        case .similar: "Similar photos"
        case .cleanup: "Free up space"
        }
    }

    var icon: String {
        switch self {
        case .files: "folder"
        case .photos: "photo.on.rectangle"
        case .library: "books.vertical"
        case .music: "music.note"
        case .review: "tray.full"
        case .due: "calendar"
        case .albums: "rectangle.stack"
        case .offline: "arrow.down.circle"
        case .trash: "trash"
        case .tasks: "gearshape.2"
        case .status: "waveform.path.ecg"
        case .activity: "clock.arrow.circlepath"
        case .settings: "gearshape"
        case .menu: "line.3.horizontal"
        case .rules: "list.bullet.rectangle"
        case .automations: "wand.and.stars"
        case .moves: "arrow.uturn.backward.circle"
        case .analytics: "chart.bar"
        case .pools: "externaldrive.connected.to.line.below"
        case .apps: "shippingbox"
        case .importing: "square.and.arrow.down.on.square"
        case .ask: "questionmark.bubble"
        case .addons: "puzzlepiece.extension"
        case .shared: "person.2"
        case .dupes: "doc.on.doc"
        case .similar: "square.on.square"
        case .cleanup: "externaldrive.badge.minus"
        }
    }

    var route: Route {
        switch self {
        case .offline: .offline
        case .settings: .settings
        default: .page(self)
        }
    }
}

struct PageView: View {
    var page: Page

    var body: some View {
        switch page {
        case .files: BrowseView(path: "")
        case .photos: PhotosView()
        case .library: LibraryView()
        case .music: MusicView()
        case .review: ReviewScreen()
        case .due: DueView()
        case .albums: PhotoAlbumsView()
        case .trash: TrashView()
        case .tasks: TasksView()
        case .status: StatusView()
        case .activity: ActivityView()
        case .offline: OfflineView()
        case .settings: SettingsView()
        case .menu: MenuView()
        case .rules: RulesView()
        case .automations: AutomationsView()
        case .moves: MovesView()
        case .analytics: AnalyticsView()
        case .pools: StoragePoolsView()
        case .apps: NasAppsView()
        case .importing: ImportView()
        case .ask: AskView()
        case .addons: AddonPagesView()
        case .shared: SharedView()
        case .dupes: DuplicatesView()
        case .similar: SimilarPhotosView()
        case .cleanup: CleanupView()
        }
    }
}

/// A list that changes things on the NAS: shows what went wrong in an alert. The words stay until
/// they've been read: a second change that goes well meanwhile sets `text` back to nil, which would
/// take the alert about the first one off the screen.
struct Problem: ViewModifier {
    @Binding var text: String?
    @State private var words = ""
    @State private var isUp = false

    func body(content: Content) -> some View {
        content
            .onChange(of: text, initial: true) {
                guard let text else { return }
                words = text
                isUp = true
            }
            .alert("That didn't work", isPresented: $isUp) {
                Button("OK") { text = nil }
            } message: {
                Text(words)
            }
    }
}

extension View {
    func problem(_ text: Binding<String?>) -> some View { modifier(Problem(text: text)) }
}

/// What's been happening on the NAS, in two lists that share the page: the files that were added,
/// changed, gone or moved, as the web app's What changed; and the log of who did what, as its
/// Activity.
struct ActivityView: View {
    @Environment(Session.self) private var session
    /// Which list the page is on, kept from one visit to the next.
    @AppStorage("activity.pane") private var pane = Pane.changes
    @State private var changes: Loaded<Changes> = .waiting
    @State private var activity: Loaded<Activity> = .waiting
    /// What each of the two lists was asked for.
    @State private var changesAsked: Query?
    @State private var activityAsked: Query?
    @State private var changesRound = Round()
    @State private var activityRound = Round()
    @State private var problem: String?
    /// What changed: the period in days, the kind ("" is every kind) and the folder it's kept to.
    @State private var days = 7
    @State private var kind = ""
    @State private var folder = ""
    @State private var allDays = false
    @State private var allFolders = false
    /// The log: the kinds shown ("" is every kind), what's typed to filter it, and what was sent.
    @State private var show = ""
    @State private var typed = ""
    @State private var words = ""
    @State private var fetching = false
    /// The last ask for older rows brought none that weren't here already: there are no older ones.
    @State private var noOlder = false
    /// What goes for the page whatever is chosen, as the NAS last said, so that it stays while
    /// another choice loads: the failed sign-ins of the last 7 days, and whether the off-site copy
    /// and clean-ups can be put on hold (they aren't already).
    @State private var failedSignIns = 0
    @State private var canHold = false

    private enum Pane: String {
        case changes, log
    }

    /// Everything that decides what's asked of the NAS for the list on the page: when any of it
    /// changes, the page asks again.
    private enum Query: Equatable {
        case changes(days: Int, kind: String, folder: String)
        case log(show: String, words: String)
    }

    private var query: Query {
        switch pane {
        case .changes: .changes(days: days, kind: kind, folder: folder)
        case .log: .log(show: show, words: words)
        }
    }

    /// A change with its place in the list, which is all that tells two alike apart.
    private struct Latest: Identifiable {
        var id: Int
        var event: Changes.Event
    }

    /// The log's rows that happened on one day.
    private struct LogDay: Identifiable {
        var id: Date
        var rows: [Activity.Row]
    }

    /// Putting things on hold and letting them carry on are the owner's: the NAS refuses anyone else.
    private var owner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        Upkeep.Scroll {
            Picker("Show", selection: $pane) {
                Text("What changed").tag(Pane.changes)
                Text("Activity log").tag(Pane.log)
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 420)
            .accessibilityIdentifier("activityPane")
            // The choices stay where they are while a list loads, and when it couldn't be had
            switch pane {
            case .changes:
                changeChoices
                part(changes) { changed($0) }
            case .log:
                logChoices
                part(activity) { logged($0) }
            }
        }
        .scrollDismissesKeyboard(.immediately)
        .refreshable { await load() }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Activity")
        .toolbar {
            if pane == .changes, owner, canHold {
                Menu {
                    Section("Stops the off-site copy and clean-ups until you say") {
                        Button("Put on hold", systemImage: "pause.circle") { hold(true) }
                    }
                } label: {
                    Label("More", systemImage: "ellipsis.circle")
                }
            }
        }
        .problem($problem)
        .task(id: query) { await load() }
    }

    /// One of the two lists: waiting for it, why it couldn't be had, or the list. The way to the
    /// other list stays above it whichever it is.
    @ViewBuilder
    private func part<Value>(_ state: Loaded<Value>, @ViewBuilder content: (Value) -> some View) -> some View {
        switch state {
        case .waiting: ProgressView().frame(maxWidth: .infinity).padding(.vertical, 80)
        case .failed(let why): Upkeep.Failed(words: why, retry: load)
        case .here(let value): content(value)
        }
    }

    // ---------------------------------------------------------------- what changed

    private var changeChoices: some View {
        Upkeep.Flow {
            Upkeep.Choice(name: "Period", value: $days, options: [1, 7, 30, 90].map { ($0, $0 == 1 ? "Today" : "Last \($0) days") })
            Upkeep.Choice(name: "Kind", value: $kind,
                          options: [("", "Everything"), ("added", "Added"), ("changed", "Changed"), ("deleted", "Gone"), ("moved", "Moved")])
            if !folder.isEmpty { folderChip }
        }
    }

    @ViewBuilder
    private func changed(_ d: Changes) -> some View {
        if let hold = d.hold {
            held(hold)
        } else if let alert = d.alert, !alert.isEmpty {
            Upkeep.Notice(icon: "exclamationmark.shield", title: "Lots changed at once.", text: alert, warn: true)
        }
        Text("Files added, changed, gone or moved on the NAS, as OneNAS saw them on its scans (every few minutes). A burst of changes you didn't make can be ransomware or a sync gone wrong: OneNAS alerts you when it sees one.")
            .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
        // The web app's button beside the page's name
        NavigationLink("Moves and approvals", value: Page.moves.route)
            .buttonStyle(.doorLink)
            .padding(.horizontal, -6)
            .accessibilityIdentifier("activityMoves")
        if d.total > 0 {
            // Side by side on a wide screen, as the web app has them
            CardColumns(spacing: 14) {
                TitledCard(title: "By day") {
                    Upkeep.Lines {
                        ForEach(allDays ? d.days : Array(d.days.prefix(8))) { day in
                            tally(Self.dayName(day.day), added: day.added, changed: day.changed, deleted: day.deleted, moved: day.moved)
                                .accessibilityElement(children: .combine)
                        }
                    }
                    if d.days.count > 8 { Upkeep.More(total: d.days.count, open: $allDays) }
                }
                TitledCard(title: "By folder") {
                    Upkeep.Lines {
                        ForEach(allFolders ? d.folders : Array(d.folders.prefix(8))) { place in
                            // The NAS's name for files in no folder isn't a folder to keep the list to
                            if place.folder == "(top level)" {
                                tally(place.folder, added: place.added, changed: place.changed, deleted: place.deleted, moved: place.moved)
                                    .accessibilityElement(children: .combine)
                            } else {
                                Button { folder = place.folder } label: {
                                    tally(place.folder, added: place.added, changed: place.changed, deleted: place.deleted, moved: place.moved, leads: true)
                                        .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .accessibilityHint("Shows only what changed in this folder")
                            }
                        }
                    }
                    if d.folders.count > 8 { Upkeep.More(total: d.folders.count, open: $allFolders) }
                }
            }
            Upkeep.Heading(text: "Latest")
            if d.events.isEmpty {
                CardEmpty(icon: "checkmark.circle", text: "Nothing of this kind changed in this period\(folder.isEmpty ? "" : " in this folder").").card()
            } else {
                Upkeep.Rows(items: d.events.enumerated().map { Latest(id: $0.offset, event: $0.element) }) { latest in
                    eventRow(latest.event)
                }
                // The NAS counts every kind, so the rest is only known when every kind is shown
                if kind.isEmpty, d.total > d.events.count {
                    Text("…and \((d.total - d.events.count).formatted()) more").font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                }
            }
        } else {
            CardEmpty(icon: "checkmark.circle", text: "Nothing changed in this period\(folder.isEmpty ? "" : " in this folder").").card()
        }
    }

    /// The folder the lists are kept to, and the way back out of it.
    private var folderChip: some View {
        Button { folder = "" } label: {
            HStack(spacing: 5) {
                Image(systemName: "folder").font(.caption2).foregroundStyle(Theme.muted)
                Text(folder).lineLimit(1).truncationMode(.middle)
                Image(systemName: "xmark").font(.caption2.weight(.bold)).foregroundStyle(Theme.muted)
            }
            .font(.footnote.weight(.medium))
            .foregroundStyle(Theme.ink)
            .padding(.horizontal, 11)
            .padding(.vertical, 6)
            .background(Theme.shared.soft, in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Only \(folder)")
        .accessibilityHint("Shows every folder again")
    }

    /// Off-site copies and clean-ups are on hold: why, and the way on.
    private func held(_ hold: Changes.Hold) -> some View {
        let moving = hold.by == "move"
        let next = moving ? "Finish the move in OneNAS in a browser."
            : "So good copies aren't replaced by damaged ones. If these changes were yours, carry on. If not, turn off the computer that made them first."
        return Upkeep.Notice(icon: "exclamationmark.shield", title: "Off-site copies and clean-ups are on hold.",
                             text: [hold.text, next].compactMap { $0 }.joined(separator: " "), warn: true) {
            if !moving, owner {
                Upkeep.Flow(spacing: 16) {
                    AskingButton("These changes were mine: carry on",
                                 question: "Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too.",
                                 yes: "Carry on") { self.hold(false) }
                        .buttonStyle(.primary)
                    if days != 1 {
                        Insight.TextButton("See what changed", font: .subheadline) { days = 1 }
                    }
                }
            }
        }
    }

    /// A day or a folder and what changed in it, in the web app's order. `leads` when tapping
    /// the row goes somewhere: the name says so in the accent.
    private func tally(_ name: String, added: Int, changed: Int, deleted: Int, moved: Int, leads: Bool = false) -> some View {
        Upkeep.NameAndChips {
            Text(name).font(.subheadline).foregroundStyle(leads ? Theme.shared.accent : Theme.ink)
        } chips: {
            if added > 0 { Chip(text: "\(added.formatted()) added") }
            if changed > 0 { Chip(text: "\(changed.formatted()) changed") }
            if deleted > 0 { ToneChip(text: "\(deleted.formatted()) gone", tone: .soon) }
            if moved > 0 { Chip(text: "\(moved.formatted()) moved") }
        }
    }

    private func eventRow(_ event: Changes.Event) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                ToneChip(text: Self.word(event.kind), tone: event.kind == "deleted" ? .soon : .quiet)
                Text(Upkeep.name(event.path)).foregroundStyle(Theme.ink).lineLimit(1).truncationMode(.middle)
            }
            Text(Self.detail(event)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(3).truncationMode(.middle)
        }
        .cardRow()
        .accessibilityElement(children: .combine)
    }

    /// The web app's word for a kind of change: a file that's deleted is "gone".
    nonisolated static func word(_ kind: String) -> String { kind == "deleted" ? "gone" : kind }

    /// "Documents/Tax/2025.pdf → Archive/2025.pdf · 1.2 MB · Today 3:04 PM"
    nonisolated static func detail(_ event: Changes.Event) -> String {
        let path = event.toPath.map { "\(event.path) → \($0)" } ?? event.path
        return [path, Words.size(event.size), Upkeep.dayTime(event.at)].compactMap { $0 }.joined(separator: " · ")
    }

    /// "Sat, Mar 14", for a day as the NAS sends it ("2026-03-14").
    nonisolated static func dayName(_ day: String) -> String {
        Dates.parse(day)?.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day()) ?? day
    }

    // ---------------------------------------------------------------- the log

    @ViewBuilder private var logChoices: some View {
        if failedSignIns > 0 {
            Upkeep.Notice(icon: "exclamationmark.triangle", text: "\(Upkeep.count(failedSignIns, "failed sign-in", "failed sign-ins")) in the last 7 days.", warn: true) {
                if show != "signin_failed" {
                    Insight.TextButton("Show them", font: .subheadline) { show = "signin_failed" }
                }
            }
        }
        Upkeep.Flow(spacing: 12) {
            Upkeep.Choice(name: "Show", value: $show, options: Self.shows)
            if let total = activity.value?.total {
                Text("\(Upkeep.count(total, "event", "events")) · kept for a year").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        filterField
    }

    @ViewBuilder
    private func logged(_ a: Activity) -> some View {
        if a.rows.isEmpty {
            CardEmpty(icon: "clock", text: "Nothing yet.").card()
        } else {
            ForEach(Self.byDay(a.rows)) { day in
                Upkeep.Heading(text: Words.day(day.id) ?? "")
                Upkeep.Rows(items: day.rows) { row in logRow(row) }
            }
            if a.total > a.rows.count, !noOlder {
                Button("Show older") { Task { await older() } }
                    .buttonStyle(.bordered)
                    .disabled(fetching)
                    .frame(maxWidth: .infinity)
            }
        }
    }

    /// The web app's filter over the log. It's sent when Search is pressed, not at every letter.
    private var filterField: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(Theme.muted).accessibilityHidden(true)
            TextField("Filter by file, address or browser", text: $typed)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .foregroundStyle(Theme.ink)
                .onSubmit { words = typed.trimmingCharacters(in: .whitespaces) }
            if !typed.isEmpty {
                Button {
                    typed = ""
                    words = ""
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.muted)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear the filter")
            }
        }
        .font(.subheadline)
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .frame(maxWidth: 420)
    }

    private func logRow(_ row: Activity.Row) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                ToneChip(text: Self.label(row.kind), tone: row.kind == "signin_failed" ? .over : .quiet)
                Spacer(minLength: 6)
                if let at = row.at {
                    Text(at.formatted(date: .omitted, time: .shortened)).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                }
            }
            if !row.detail.isEmpty { Text(row.detail).foregroundStyle(Theme.ink) }
            let from = Self.from(row)
            if !from.isEmpty { Text(from).font(.footnote).foregroundStyle(Theme.muted) }
        }
        .cardRow()
        .accessibilityElement(children: .combine)
    }

    /// The web app's choices of what the log shows; several of the NAS's kinds can stand behind one.
    private static let shows: [(value: String, label: String)] = [
        ("", "Everything"), ("signin,signin_failed,signout", "Sign-ins"), ("signin_failed", "Failed sign-ins"),
        ("security", "Security changes"), ("download", "Files opened"), ("move", "Moves"), ("delete", "Deletions"),
        ("settings", "Settings"), ("system", "Updates & backups"),
    ]

    /// The web app's word for one of the log's kinds.
    nonisolated static func label(_ kind: String) -> String {
        switch kind {
        case "signin": "Signed in"
        case "signin_failed": "Failed sign-in"
        case "signout": "Signed out"
        case "security": "Security"
        case "download": "Opened"
        case "move": "Moved"
        case "delete": "Deleted"
        case "settings": "Settings"
        case "system": "System"
        default: kind
        }
    }

    /// "Anna · Safari on iPhone · 192.168.1.20": who did it, and from what and where.
    nonisolated static func from(_ row: Activity.Row) -> String {
        [row.who, row.agent, row.ip].compactMap { $0?.isEmpty == false ? $0 : nil }.joined(separator: " · ")
    }

    /// The rows under the day they happened on. They come newest first, so a day's rows are together.
    private nonisolated static func byDay(_ rows: [Activity.Row]) -> [LogDay] {
        var days: [LogDay] = []
        for row in rows {
            let day = Calendar.current.startOfDay(for: row.at ?? .distantPast)
            if days.last?.id == day {
                days[days.count - 1].rows.append(row)
            } else {
                days.append(LogDay(id: day, rows: [row]))
            }
        }
        return days
    }

    // ---------------------------------------------------------------- asking and loading

    private func hold(_ on: Bool) {
        Task {
            problem = await session.attempt { try await $0.holdChanges(on) }
            await load()
        }
    }

    /// The next hundred of the log, under the ones already here.
    private func older() async {
        guard let now = activity.value else { return }
        fetching = true
        let show = show, words = words
        let mine = activityRound.ask()
        var next: Activity?
        problem = await session.attempt { next = try await $0.activity(kind: show, q: words, offset: now.rows.count) }
        if next == nil { activityRound.takeBack(mine) }
        // Asked for something else meanwhile, or read afresh: these don't go under what's showing now
        if let next, activityRound.isLast(mine) {
            let have = Set(now.rows.map(\.id))
            let more = next.rows.filter { !have.contains($0.id) }
            // New things at the top push the count past what's listed: nothing more down here is the end
            noOlder = more.isEmpty
            activity = .here(Activity(rows: now.rows + more, total: next.total, failed7D: next.failed7D))
        }
        fetching = false
    }

    /// Asks for the list that's on the page. The rows of another choice aren't what was asked for
    /// now, so they go first: if no answer comes, they'd stand under the new choice for good.
    private func load() async {
        let asked = query
        switch asked {
        case .changes(let days, let kind, let folder):
            if changesAsked != asked { changes = .waiting }
            changesAsked = asked
            await session.load($changes, round: $changesRound) { try await $0.changes(days: days, kind: kind, folder: folder) }
            if let now = changes.value { canHold = now.hold == nil }
        case .log(let show, let words):
            if activityAsked != asked { activity = .waiting }
            activityAsked = asked
            noOlder = false
            await session.load($activity, round: $activityRound) { try await $0.activity(kind: show, q: words) }
            if let now = activity.value { failedSignIns = now.failed7D ?? 0 }
        }
    }
}
