import SwiftUI

/// Coming up: the dates OneNAS found in your documents (a passport, a policy, a bill) and the ones
/// its add-ons keep (a warranty, a lease), as the web app's page has them: a list grouped by how
/// soon, a month calendar, and how far ahead each kind warns.
struct DueView: View {
    @Environment(Session.self) private var session
    @State private var due: Loaded<Got> = .waiting
    @AccountOption("due.days") private var usualDays: Int
    @AccountOption("due.view") private var usualView: Showing
    @AccountOption("due.hidden_sources") private var sourcesOut: [String]
    // What's chosen at the top of the page is for this visit, as on the web
    @State private var daysChoice: Int?
    @State private var viewChoice: Showing?
    /// A number of days that isn't among the choices is being asked for.
    @State private var asksDays = false
    /// Another period may be asked for before the last one's list is here.
    @State private var round = Round()
    /// The calendar: a moment in the month it shows, and the day that was tapped. Kept by the page,
    /// so turning the iPhone or putting the calendar first leaves it where it was.
    @State private var month = Date.now
    @State private var picked: Date?
    /// The way on from the page's menu.
    @Environment(Router.self) private var router: Router?

    static let ranges = [30, 60, 120, 365]

    /// How far off a date is.
    enum Stretch: Int, CaseIterable, Identifiable {
        case over, month, quarter, later

        var id: Int { rawValue }

        var title: String {
            switch self {
            case .over: "Ended or overdue"
            case .month: "Next 30 days"
            case .quarter: "31–90 days"
            case .later: "Later"
            }
        }

        static func of(daysLeft: Int) -> Stretch {
            switch daysLeft {
            case ..<0: .over
            case ...30: .month
            case ...90: .quarter
            default: .later
            }
        }
    }

    /// The list first or the calendar first: the web's two choices, under its words for them.
    enum Showing: String, CaseIterable, Identifiable, OptionValue {
        case list, calendar

        var id: String { rawValue }
        var title: String { self == .list ? "List" : "Calendar" }
    }

    /// What the page asks the NAS for: the list for a period, and everything its calendar can show.
    private struct Got {
        var days: Int
        var rows: [DueEntry]
        var all: [DueEntry]
    }

    private var period: Int { daysChoice ?? usualDays }
    private var showing: Showing { viewChoice ?? usualView }
    private var leftOut: Set<String> { Set(sourcesOut) }

    /// The reminder times and the calendar's private link are the owner's. Until the NAS has said
    /// who this is, nothing is held back.
    private var owner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        LoadedView(state: due, retry: load) { got in
            // A period that was only just chosen is filled from what the calendar has, until the
            // NAS's own list for it is here
            let inPeriod = got.days == period ? got.rows : DuePieces.listed(got.all, days: period)
            let rows = DuePieces.shown(inPeriod, leftOut: leftOut)
            let all = DuePieces.shown(got.all, leftOut: leftOut)
            ScrollViewReader { page in
                Upkeep.Scroll(most: 760) {
                    choices
                    Text("Passports, licenses, registrations, policies, warranties, leases and bills: dates from your documents, your home inventory and your leases. Each kind reminds you in time for it (a passport 6 months ahead, a warranty a month). Fix a document's date in its details.")
                        .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                        .fixedSize(horizontal: false, vertical: true)
                    if showing == .calendar { monthCard(all) }
                    list(rows, emptied: rows.isEmpty && !inPeriod.isEmpty)
                    if showing == .list {
                        SectionHeading("Calendar")
                        monthCard(all)
                    }
                    leadTimes
                }
                .refreshable { await refresh() }
                .onChange(of: picked) { _, day in
                    // What falls on the day opens under the calendar, which can be below the edge
                    // of the screen: once it's laid out, the page moves as far as it takes to show it
                    guard day != nil else { return }
                    Task {
                        try? await Task.sleep(for: .milliseconds(60))
                        withAnimation(.snappy) { page.scrollTo(Self.dayID) }
                    }
                }
            }
        }
        .navigationTitle("Coming up")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { options }
        }
        .task(id: period) { await load() }
    }

    // ---------------------------------------------------------------- the parts of the page

    /// The web toolbar's two choices: how far ahead the list looks, and which of the list and the
    /// calendar comes first. On one line where they fit.
    private var choices: some View {
        Flow(spacing: 10, lineSpacing: 10) {
            Upkeep.Choice(name: "Range", value: Binding(get: { period }, set: { daysChoice = $0 }),
                          options: Set(Self.ranges + [period]).sorted().map { (value: $0, label: Self.range($0)) },
                          other: ("Other number of days…", { asksDays = true }))
                .accessibilityIdentifier("dueRange")
                .modifier(DaysAsked(isAsking: $asksDays) { daysChoice = $0 })
            Picker("Show as", selection: Binding(get: { showing }, set: { viewChoice = $0 })) {
                ForEach(Showing.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.segmented)
            .frame(width: 210)
            .accessibilityIdentifier("dueView")
        }
    }

    nonisolated static func range(_ days: Int) -> String {
        days == 365 ? "Next year" : days == 1 ? "Next day" : "Next \(days.formatted()) days"
    }

    /// The page's other options, as the web has them behind its gear: what to leave out, and the
    /// way to the rest. The way to the calendar's link is the web toolbar's last button.
    private var options: some View {
        Menu {
            if owner {
                Button("Add to my calendar", systemImage: "calendar.badge.plus") { router?.push(Pushed { DueCalendarView() }) }
            }
            Menu("Leave out", systemImage: "eye.slash") {
                ForEach(DuePieces.sources, id: \.key) { source in
                    Toggle(source.name, isOn: leaves(source.key))
                }
            }
            // Several can be ticked without opening the menu again for each
            .menuActionDismissBehavior(.disabled)
            Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("due")) }
        } label: {
            Label("Options", systemImage: leftOut.isEmpty ? "line.3.horizontal.decrease.circle" : "line.3.horizontal.decrease.circle.fill")
        }
        .accessibilityValue(leftOut.isEmpty ? "" : "\(leftOut.count) left out")
        .accessibilityIdentifier("dueOptions")
    }

    private func leaves(_ source: String) -> Binding<Bool> {
        Binding(get: { sourcesOut.contains(source) }, set: { out in sourcesOut = sourcesOut.filter { $0 != source } + (out ? [source] : []) })
    }

    /// The dates in the period, grouped by how soon as the web app groups them, what's past first
    /// and on a card of its own. `emptied` when there are some, and the page's options leave out
    /// every one of them.
    @ViewBuilder
    private func list(_ rows: [DueEntry], emptied: Bool) -> some View {
        if rows.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                CardEmpty(icon: "calendar", text: emptied ? "Everything in this range is of a kind you leave out. Options, at the top, says which."
                                                          : "Nothing in this range yet. Dates appear as the AI reads your documents.")
                // Documents from before there were key details are read again from there. It's the owner's page.
                if owner, !emptied {
                    Text("On the Status page you can queue older documents for key details.")
                        .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    TextLink("Open Status", to: Page.status.route, small: true).accessibilityIdentifier("dueStatus")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .card()
        } else {
            ForEach(Stretch.allCases) { stretch in
                let group = rows.filter { Stretch.of(daysLeft: $0.left) == stretch }
                if !group.isEmpty {
                    SectionHeading(stretch.title)
                    Upkeep.Rows(items: group, inset: 70) { entry in
                        DuePieces.Way(entry: entry) { opens in
                            DuePieces.Row(entry: entry, opens: opens).cardRow()
                        }
                    }
                }
            }
        }
    }

    private static let dayID = "due.day"

    /// The calendar on its card and, under it, what falls on the day that was tapped.
    private func monthCard(_ rows: [DueEntry]) -> some View {
        let calendar = DuePieces.calendar(week: session.config?.option("ui.week")?.text)
        return VStack(alignment: .leading, spacing: 12) {
            DuePieces.Month(month: $month, picked: $picked, rows: rows, calendar: calendar)
            if let picked {
                let onDay = rows.filter { calendar.isDate($0.expires, inSameDayAs: picked) }
                Upkeep.Lines(leading: true) {
                    NameAndAmount {
                        Text(picked.formatted(.dateTime.weekday(.wide).month(.wide).day()))
                            .font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    } amount: {
                        Text(onDay.isEmpty ? "Nothing on this day" : Upkeep.count(onDay.count, "date", "dates"))
                            .font(.footnote).foregroundStyle(Theme.muted)
                    }
                    .accessibilityElement(children: .combine)
                    ForEach(onDay) { entry in
                        DuePieces.Way(entry: entry) { opens in
                            DuePieces.Row(entry: entry, opens: opens)
                        }
                    }
                }
                .id(Self.dayID)
            } else if DuePieces.count(rows, in: month, calendar: calendar) > 0 {
                Text("Tap a day to see what falls on it.").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        .card()
    }

    /// The web page's last part, "Reminder times". Only the owner's times count, so only the owner
    /// is led to them; anyone else is told whose they are.
    private var leadTimes: some View {
        let label = HStack(spacing: 12) {
            IconTile(icon: "bell", size: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text("Reminder times").foregroundStyle(Theme.ink)
                Text(owner ? "How far ahead each kind warns you." : "How far ahead each kind warns you. The owner sets these.")
                    .font(.footnote).foregroundStyle(Theme.muted).multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
        return Group {
            if owner {
                PageLink { DueLeadsView() } label: { label.cardRow(chevron: true) }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("dueLeads")
            } else {
                label.cardRow()
            }
        }
        .card(padding: 0)
        .padding(.top, 6)
    }

    // ---------------------------------------------------------------- loading

    /// Both at once, as the web app asks: the list for the period, and a year back to two years on
    /// for the calendar, which can then go from month to month without asking again. Further on
    /// when the list goes further: what it names is on the calendar too.
    private func load() async {
        await session.load($due, round: $round) { c in
            // The account's options say where the page starts. When the NAS never got to say them (it
            // wasn't answering as the app opened), they're asked for first. Not before this: in here
            // the NAS is known to answer, and one that's still quiet would hold the page up.
            if session.config == nil { await session.refreshConfig() }
            let days = period
            async let rows = c.dueEntries(days: days, past: DuePieces.past)
            async let all = c.dueEntries(days: max(730, days), past: 365)
            return try await Got(days: days, rows: rows, all: all)
        }
    }

    /// Pulled down to refresh: as loading the page again in a browser, which reads this account's
    /// options again along with the dates.
    private func refresh() async {
        // On its own, so it isn't called off with the pull
        Task { await session.refreshConfig() }
        await load()
    }
}

/// Asks for a number of days to look ahead, for one that isn't among the choices.
private struct DaysAsked: ViewModifier {
    @Binding var isAsking: Bool
    var choose: (Int) -> Void
    @State private var typed = ""

    func body(content: Content) -> some View {
        let isDays = DuePieces.days(typed: typed) != nil
        content
            .alert("How many days ahead?", isPresented: $isAsking) {
                TextField("Days", text: $typed).keyboardType(.numberPad)
                Button("Cancel", role: .cancel) {}
                Button("Show") { if let days = DuePieces.days(typed: typed) { choose(days) } }.disabled(!isDays)
            } message: {
                Text("Up to \(DuePieces.furthest.formatted()), for this visit. Options, at the top, has the number this page starts with.")
            }
            .onChange(of: isAsking) { _, asks in if asks { typed = "" } }
    }
}

/// A date's row leads to its document. An add-on's entry (a warranty, a lease) isn't a file: it
/// leads to its page of the web app.
struct DueLink<Label: View>: View {
    var due: Due
    @ViewBuilder var label: Label

    var body: some View {
        DuePieces.Way(entry: DueEntry(due)) { _ in label }
    }
}

/// One date on Home's card: the day on a small calendar page, what it is, and how long is left.
struct DueRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var due: Due

    var body: some View {
        let left = due.left
        // At the largest type the chip goes under the words: beside them it would leave no room for the title
        let under = typeSize.isAccessibilitySize
        let ink = left < 0 ? Theme.warn : left <= 30 ? Tone.soon.ink : Theme.shared.accent
        HStack(spacing: 12) {
            VStack(spacing: 0) {
                Text(due.expires.formatted(.dateTime.month(.abbreviated))).font(.caption2.weight(.semibold)).textCase(.uppercase)
                Text(due.expires.formatted(.dateTime.day())).font(.headline)
            }
            .foregroundStyle(ink)
            .frame(minWidth: 44, minHeight: 44)
            .fixedSize()
            .background(ink.opacity(0.14), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(due.title?.isEmpty == false ? due.title! : due.name).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(under ? 4 : 2)
                Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(under ? 2 : 1)
                if under { DueChip(expires: due.expires, daysLeft: left).padding(.top, 2) }
            }
            Spacer(minLength: 6)
            // The chip keeps its words whole; a long title goes on to a second line instead
            if !under { DueChip(expires: due.expires, daysLeft: left).fixedSize() }
        }
        .accessibilityElement(children: .combine)
    }

    private var detail: String {
        [due.label, Words.money(due.amount) ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

extension Due {
    /// Days from today to the date, by this iPhone's calendar. The NAS sends its own count, by its
    /// own clock (often UTC), which is a day out for part of every day: the web app counts from the
    /// reader's day too, and so do this app's file rows.
    var left: Int { Words.daysUntil(expires) }
}

/// Reminder times: how many days ahead each kind of date starts to warn, the last part of the web
/// app's Coming up. They are the owner's (the NAS goes by the owner's times for everyone), so only
/// the owner is led here. Nothing is sent until Save.
struct DueLeadsView: View {
    @Environment(Session.self) private var session
    /// The times the NAS has: days ahead for each kind that was changed.
    @State private var stored: Loaded<[String: Int]> = .waiting
    /// What was typed and isn't saved yet, by kind: digits, or "" for the kind's usual time.
    @State private var typed: [String: String] = [:]
    @State private var problem: String?
    @State private var saving = false
    @State private var saved = false
    /// Room for "usual", which an empty field says, as the text grows.
    @ScaledMetric(relativeTo: .body) private var hint: CGFloat = 60

    private var changed: Bool {
        guard let times = stored.value else { return false }
        return DuePieces.leads(typed: typed, over: times) != times
    }

    var body: some View {
        LoadedView(state: stored, retry: load, catchesUp: false) { times in
            CardForm {
                SettingsIntro(text: "How far ahead each kind warns you.")
                Section {
                    ForEach(DuePieces.leadKinds, id: \.key) { kind in
                        NameAndAmount {
                            // The field says it to VoiceOver
                            Text(kind.name).foregroundStyle(Theme.ink).accessibilityHidden(true)
                        } amount: {
                            HStack(spacing: 6) {
                                TextField("Days", text: days(kind.key, times), prompt: .standIn("usual"))
                                    .keyboardType(.numberPad)
                                    .multilineTextAlignment(.trailing)
                                    .foregroundStyle(Theme.ink)
                                    .frame(maxWidth: max(90, hint))
                                    .accessibilityLabel("\(kind.name), days ahead")
                                    .accessibilityIdentifier("dueLead" + kind.key.capitalized)
                                Text("days").foregroundStyle(Theme.muted).accessibilityHidden(true)
                            }
                        }
                    }
                } footer: {
                    Text("Empty: the usual time (a passport 180 days, an ID 60, most things 30).").foregroundStyle(Theme.muted)
                }
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .navigationTitle("Reminder times")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if saving { ProgressView() } else {
                    Button(saved && !changed ? "Saved" : "Save") { save() }
                        .disabled(!changed)
                        .accessibilityIdentifier("dueLeadsSave")
                }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    /// The days for one kind, as they stand or as they were typed. Only digits count.
    private func days(_ kind: String, _ times: [String: Int]) -> Binding<String> {
        Binding(get: { typed[kind] ?? times[kind].map(String.init) ?? "" }, set: { new in
            let digits = new.filter { ("0"..."9").contains($0) }
            // A field that's only looked at sends back what it shows
            guard digits != typed[kind] ?? times[kind].map(String.init) ?? "" else { return }
            typed[kind] = digits
            saved = false
        })
    }

    private func save() {
        let sending = typed
        saving = true
        Task {
            var now: [String: Int]?
            problem = await session.attempt { c in
                // The NAS takes every kind's time at once. They're read again first, so one that
                // was changed on the web since this page opened is kept.
                let times = try await c.dueLeads()
                now = try await c.setDueLeads(DuePieces.leads(typed: sending, over: times))
            }
            if let now {
                stored = .here(now)
                // Anything typed while this was on its way is still to be saved
                typed = typed.filter { sending[$0.key] != $0.value }
                saved = true
            }
            saving = false
        }
    }

    private func load() async {
        await session.load($stored) { try await $0.dueLeads() }
    }
}
