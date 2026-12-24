import SwiftUI

// What Coming up is built from, on top of Pieces.swift: an entry's row and where a tap on it goes,
// the month calendar, and the web app's small rules for both. They share one name so none can
// collide with another page's own pieces.

extension DueEntry {
    /// Days from today to the date, by this iPhone's calendar, as `Due.left` counts them.
    var left: Int { Words.daysUntil(expires) }
}

/// The pieces of Coming up, and the web app's rules for it: what the page goes by, what a row says
/// and where it leads, what a month's grid holds, which kinds have a reminder time.
enum DuePieces {
    // ---------------------------------------------------------------- what the page goes by

    /// How many days ahead the list looks: as chosen on this iPhone, else as this account has it on
    /// the NAS (the web app's options for the page), else the web's two months. A week to two years.
    static func days(here: Int?, config: ServerConfig?) -> Int {
        let allowed = 7...730
        if let here, allowed.contains(here) { return here }
        if case .number(let n)? = config?.option("due.days"), let days = Int(exactly: n), allowed.contains(days) { return days }
        return 60
    }

    /// The web app's "Leave out" choices, in its order: the NAS's word for each source, and its name.
    static let sources: [(key: String, name: String)] = [
        ("document", "Documents"), ("inventory", "Warranties"), ("upkeep", "Upkeep"), ("lease", "Leases"),
        ("vehicle", "Vehicles"), ("family", "Family & pets"), ("travel", "Trips"), ("subscription", "Subscriptions"),
        ("business", "Invoices"), ("bank", "Bank"),
    ]

    /// The sources left out, by the same rule. This iPhone keeps its choice as the NAS's words for
    /// them with commas between; none at all ("") is a choice too.
    static func leftOut(here: String?, config: ServerConfig?) -> Set<String> {
        if let here { return Set(here.split(separator: ",").map(String.init)) }
        return Set(config?.option("due.hidden_sources")?.words ?? [])
    }

    /// The sources left out, the way this iPhone keeps them.
    static func kept(_ leftOut: Set<String>) -> String { leftOut.sorted().joined(separator: ",") }

    /// The entries that stay once the sources left out are gone.
    static func shown(_ rows: [DueEntry], leftOut: Set<String>) -> [DueEntry] {
        leftOut.isEmpty ? rows : rows.filter { !leftOut.contains($0.source) }
    }

    /// How far back the list goes: two months, as the web app's does.
    static let past = 60

    /// The part of the calendar's entries that a list for `days` would hold.
    static func listed(_ rows: [DueEntry], days: Int, now: Date = .now, calendar: Calendar = .current) -> [DueEntry] {
        rows.filter { (-past...max(0, days)).contains(Words.daysUntil($0.expires, from: now, calendar: calendar)) }
    }

    // ---------------------------------------------------------------- what a row says

    /// The SF Symbol for the web app's name of an icon, which an add-on sends with its entry. One
    /// that isn't known here gets what the web gives an entry with no icon: a calendar.
    static func symbol(_ name: String?) -> String {
        switch name ?? "" {
        case "house", "home": "house"
        case "briefcase": "briefcase"
        case "people", "users": "person.2"
        case "car": "car"
        case "plane": "airplane"
        case "link": "link"
        case "box": "shippingbox"
        case "repeat": "arrow.triangle.2.circlepath"
        case "bank": "building.columns"
        case "shield": "checkmark.shield"
        case "bell": "bell"
        case "file": "doc.text"
        case "phone": "phone"
        default: "calendar"
        }
    }

    /// The line under an entry's name: what the date is, who it's from, the amount.
    @MainActor static func details(_ entry: DueEntry) -> String {
        [entry.label, entry.correspondent ?? "", Words.money(entry.amount) ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// "reminds you 180 days ahead", for a date that warns more than a week ahead and hasn't come yet.
    static func reminder(_ entry: DueEntry, left: Int) -> String? {
        guard let warn = entry.warnDays, warn > 7, left > 0 else { return nil }
        return "reminds you \(warn) days ahead"
    }

    // ---------------------------------------------------------------- where a row leads

    /// Where a tap on an entry goes.
    enum Opens {
        /// The file the date was read in.
        case file(Item)
        /// Wherever the app was told to take an entry that isn't a file.
        case inApp
        /// The entry's page of the web app, in a browser.
        case browser(URL)
        case nowhere
    }

    /// A file opens here. An add-on's entry opens at its link, as on the web: in the app when the
    /// app has somewhere to show it (`inApp`), otherwise in the web app, in a browser. Its link is
    /// only ever a page of this NAS: whatever it says goes after the NAS's own address.
    static func opens(_ entry: DueEntry, inApp: Bool, base: String) -> Opens {
        if let file = entry.file { return .file(file) }
        guard let route = entry.route else { return .nowhere }
        if inApp { return .inApp }
        if let url = InBrowserRow.url(base: base, page: route) { return .browser(url) }
        return .nowhere
    }

    // ---------------------------------------------------------------- the calendar

    /// The calendar a month is laid out by: this iPhone's, with its weeks starting where this
    /// account's do on the web ("sun" or "mon") once the NAS has said.
    static func calendar(week: String?) -> Calendar {
        var calendar = Calendar.current
        switch week {
        case "mon": calendar.firstWeekday = 2
        case "sun": calendar.firstWeekday = 1
        default: break
        }
        return calendar
    }

    /// A day as one number, 20261227, to find what falls on it.
    static func stamp(_ day: Date, calendar: Calendar) -> Int {
        let parts = calendar.dateComponents([.year, .month, .day], from: day)
        return (parts.year ?? 0) * 10_000 + (parts.month ?? 0) * 100 + (parts.day ?? 0)
    }

    /// The weeks a month's grid shows, seven days each: from the week its first day is in to the
    /// week its last day is in, so days of the months around it fill the corners.
    static func weeks(of month: Date, calendar: Calendar) -> [[Date]] {
        guard let first = calendar.dateInterval(of: .month, for: month)?.start,
              let length = calendar.range(of: .day, in: .month, for: first)?.count else { return [] }
        let lead = (calendar.component(.weekday, from: first) - calendar.firstWeekday + 7) % 7
        return (0..<(lead + length + 6) / 7).map { week in
            (0..<7).compactMap { calendar.date(byAdding: .day, value: week * 7 + $0 - lead, to: first) }
        }
    }

    /// The names of the week's days, from the day the calendar starts its week on. `narrow` is one
    /// letter each, for when three won't fit.
    static func weekdays(calendar: Calendar, narrow: Bool = false) -> [String] {
        let names = narrow ? calendar.veryShortStandaloneWeekdaySymbols : calendar.shortStandaloneWeekdaySymbols
        return names.indices.map { names[(calendar.firstWeekday - 1 + $0) % names.count] }
    }

    /// The entries by the day they fall on (see `stamp`).
    static func byDay(_ rows: [DueEntry], calendar: Calendar) -> [Int: [DueEntry]] {
        Dictionary(grouping: rows) { stamp($0.expires, calendar: calendar) }
    }

    /// How many entries fall in the month a moment is in.
    static func count(_ rows: [DueEntry], in month: Date, calendar: Calendar) -> Int {
        rows.filter { calendar.isDate($0.expires, equalTo: month, toGranularity: .month) }.count
    }

    /// The start of the month that is `by` months from the one a moment is in.
    static func month(_ month: Date, by: Int, calendar: Calendar) -> Date {
        let first = calendar.dateInterval(of: .month, for: month)?.start ?? month
        return calendar.date(byAdding: .month, value: by, to: first) ?? month
    }

    /// The colors a date is marked with on the calendar: the due chip's amber inside a month and
    /// its red once past, and the accent for one further off, as the web app's calendar has it.
    @MainActor static func paint(daysLeft: Int) -> (ink: Color, back: Color) {
        switch DueChip.tone(daysLeft: daysLeft) {
        case .over: (Tone.over.ink, Tone.over.back)
        case .soon: (Tone.soon.ink, Tone.soon.back)
        case .quiet: (Theme.shared.accent, Theme.shared.soft)
        }
    }

    // ---------------------------------------------------------------- reminder times

    /// The kinds of date a reminder time can be set for, in the web app's order: the NAS's word
    /// for each, and its name.
    static let leadKinds: [(key: String, name: String)] = [
        ("passport", "Passports"), ("license", "IDs and licenses"), ("vehicle", "Vehicle registration"),
        ("insurance", "Insurance"), ("warranty", "Warranties"), ("lease", "Leases"), ("membership", "Memberships"),
        ("card", "Cards"), ("vaccine", "Vaccines"), ("upkeep", "Upkeep"), ("trip", "Trips"),
    ]

    /// The longest a reminder time may be, in days. The NAS cuts a longer one to it.
    static let longestLead = 730

    /// What to save: the times the NAS has, with what was typed laid over them. A field that was
    /// emptied takes its kind out, which is its usual time. A kind that wasn't touched, or that
    /// this app doesn't list, stays as it was.
    static func leads(typed: [String: String], over stored: [String: Int]) -> [String: Int] {
        var leads = stored
        for (kind, text) in typed {
            // Digits that don't fit a number at all are only a very long time
            leads[kind] = text.isEmpty ? nil : min(longestLead, max(0, Int(text) ?? longestLead))
        }
        return leads
    }
}

// MARK: - A row

extension DuePieces {
    /// What makes an entry's row lead somewhere: a file's to the file, an add-on's entry's to its
    /// page. The row is handed where it leads, so it can say so at its end.
    struct Way<Content: View>: View {
        @Environment(Session.self) private var session
        var entry: DueEntry
        /// What a tap on an entry that isn't a file does. Without it, the entry's page of the web
        /// app opens in a browser.
        var open: ((DueEntry) -> Void)?
        @ViewBuilder var content: (Opens) -> Content

        var body: some View {
            let opens = DuePieces.opens(entry, inApp: open != nil, base: session.address)
            switch opens {
            case .file(let item):
                NavigationLink(value: Route.item(item)) { content(opens) }.buttonStyle(.plain)
            case .inApp:
                Button { open?(entry) } label: { content(opens) }.buttonStyle(.plain)
            case .browser(let url):
                Link(destination: url) { content(opens) }
                    .buttonStyle(.plain)
                    .accessibilityHint("Opens OneNAS in a browser")
            case .nowhere:
                content(opens)
            }
        }
    }

    /// An entry in a list, as the web app's page draws one: the file's picture or the add-on's
    /// icon, its name, what the date is with who it's from and the amount, and chips for how long
    /// is left, the date and how far ahead it warns.
    struct Row: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        var entry: DueEntry
        /// Where a tap goes, for the mark at the row's end.
        var opens: Opens

        var body: some View {
            let left = entry.left
            // At the largest type two lines hold only a few words, and a chip, which is one line,
            // hasn't the room for the reminder: the words take all the lines they need, it among them
            let large = typeSize.isAccessibilitySize
            let lines = large ? nil : 2
            let reminder = DuePieces.reminder(entry, left: left)
            let details = [DuePieces.details(entry), large ? reminder ?? "" : ""].filter { !$0.isEmpty }.joined(separator: " · ")
            HStack(spacing: 8) {
                HStack(alignment: .top, spacing: 12) {
                    if let file = entry.file {
                        ItemThumb(item: file)
                    } else {
                        IconTile(icon: DuePieces.symbol(entry.icon), size: 44)
                    }
                    VStack(alignment: .leading, spacing: 3) {
                        Text(entry.heading).foregroundStyle(Theme.ink).lineLimit(lines).multilineTextAlignment(.leading)
                        if !details.isEmpty {
                            Text(details).font(.footnote).foregroundStyle(Theme.muted).lineLimit(lines).multilineTextAlignment(.leading)
                        }
                        Flow(spacing: 6) {
                            DueChip(expires: entry.expires, daysLeft: left)
                            // The chip that counts days names no date; the one that names it needs no second
                            if (0...60).contains(left) { DayChip(day: entry.expires) }
                            if !large, let reminder { Chip(text: reminder) }
                        }
                        // A date that's wider than the row at that size shrinks to fit, rather than being cut short
                        .minimumScaleFactor(large ? 0.5 : 1)
                        .padding(.top, 3)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                switch opens {
                case .file, .inApp:
                    Chevron()
                case .browser:
                    // Out of the app, as the rows of Settings that open the web app say it
                    Image(systemName: "arrow.up.right")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.muted.opacity(0.7))
                        .accessibilityHidden(true)
                case .nowhere:
                    EmptyView()
                }
            }
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
    }

    /// The date itself, beside the chip that counts the days to it: the web's chip with a dashed edge.
    struct DayChip: View {
        var day: Date

        var body: some View {
            Text(DueChip.date(day))
                .font(.caption.weight(.medium))
                .lineLimit(1)
                .padding(.horizontal, 8)
                .padding(.vertical, 2)
                .foregroundStyle(Theme.muted)
                .overlay(Capsule().strokeBorder(Theme.line, style: StrokeStyle(lineWidth: 1, dash: [3, 2])))
                // The chip beside it is read out with the date in full
                .accessibilityHidden(true)
        }
    }
}

// MARK: - The calendar

extension DuePieces {
    /// The month calendar: the month's name with how many dates fall in it, the way to the months
    /// around it, and its days in weeks. A day with something on it is a tile in the color of how
    /// soon it is; where a day is wide enough, the things on it are named there, as on the web.
    /// Tapping a day picks it, and tapping it again lets it go.
    struct Month: View {
        @Environment(\.dynamicTypeSize) private var typeSize
        /// A moment in the month that's showing.
        @Binding var month: Date
        /// The day that was tapped, if one was.
        @Binding var picked: Date?
        var rows: [DueEntry]
        var calendar: Calendar
        /// How wide the grid is, which says whether a day has room for words.
        @State private var width: CGFloat = 0

        private let gap: CGFloat = 3

        var body: some View {
            let byDay = DuePieces.byDay(rows, calendar: calendar)
            // The days are the same buttons either way: only what a day draws inside itself changes
            // with the room, so turning the iPhone leaves the month and the picked day alone
            let roomy = (width - gap * 6) / 7 >= 80
            VStack(alignment: .leading, spacing: 8) {
                bar
                VStack(spacing: gap) {
                    HStack(spacing: gap) {
                        let names = DuePieces.weekdays(calendar: calendar, narrow: !roomy && typeSize >= .xxLarge)
                        ForEach(Array(names.enumerated()), id: \.offset) { name in
                            Text(name.element)
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(Theme.muted)
                                .lineLimit(1)
                                .minimumScaleFactor(0.7)
                                .padding(.horizontal, roomy ? 6 : 0)
                                .frame(minWidth: 0, maxWidth: .infinity, alignment: roomy ? .leading : .center)
                        }
                    }
                    // Always as tall as they are: a hair less room, and they'd shrink to fit it
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.bottom, 3)
                    // Each day says its own weekday
                    .accessibilityHidden(true)
                    ForEach(DuePieces.weeks(of: month, calendar: calendar), id: \.self) { week in
                        // Days that wide are mostly empty: a line over each week keeps them in rows
                        if roomy { CardDivider() }
                        HStack(spacing: gap) {
                            ForEach(week, id: \.self) { day in
                                cell(day, byDay[DuePieces.stamp(day, calendar: calendar)] ?? [], roomy: roomy)
                            }
                        }
                        // A week is as tall as its fullest day, and every day in it fills that
                        .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                // A day is a small square: past this size its number wouldn't fit it
                .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
            }
        }

        private var bar: some View {
            let count = DuePieces.count(rows, in: month, calendar: calendar)
            return ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    name(count)
                    Spacer(minLength: 8)
                    steps.padding(.trailing, -10)
                }
                VStack(alignment: .leading, spacing: 2) {
                    name(count)
                    steps.padding(.leading, -10)
                }
            }
        }

        private func name(_ count: Int) -> some View {
            VStack(alignment: .leading, spacing: 1) {
                Text(month.formatted(.dateTime.month(.wide).year())).font(.headline).foregroundStyle(Theme.ink)
                Text(count == 0 ? "Nothing this month" : Upkeep.count(count, "date", "dates"))
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
        }

        private var steps: some View {
            HStack(spacing: 0) {
                Button {
                    show(.now)
                } label: {
                    Text("Today")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.shared.accent)
                        .lineLimit(1)
                        .padding(.horizontal, 10)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityIdentifier("dueCalendarToday")
                step(-1, icon: "chevron.left", name: "Previous month").accessibilityIdentifier("dueCalendarPrevious")
                step(1, icon: "chevron.right", name: "Next month").accessibilityIdentifier("dueCalendarNext")
            }
            .buttonStyle(.plain)
        }

        private func step(_ by: Int, icon: String, name: String) -> some View {
            Button {
                show(DuePieces.month(month, by: by, calendar: calendar))
            } label: {
                Image(systemName: icon)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.shared.accent)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel(name)
        }

        /// Another month is another set of days: the day that was picked isn't among them.
        private func show(_ moment: Date) {
            month = moment
            picked = nil
        }

        private func cell(_ day: Date, _ entries: [DueEntry], roomy: Bool) -> some View {
            let isPicked = picked.map { calendar.isDate($0, inSameDayAs: day) } ?? false
            let today = calendar.isDateInToday(day)
            let spoken = day.formatted(.dateTime.weekday(.wide).month(.wide).day())
            return Button {
                picked = isPicked ? nil : day
            } label: {
                DayCell(number: calendar.component(.day, from: day), entries: entries,
                        left: Words.daysUntil(day, calendar: calendar),
                        inMonth: calendar.isDate(day, equalTo: month, toGranularity: .month),
                        today: today, picked: isPicked, roomy: roomy)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(today ? "Today, \(spoken)" : spoken)
            .accessibilityValue(entries.isEmpty ? "Nothing" : entries.map(\.heading).joined(separator: ", "))
            .accessibilityAddTraits(isPicked ? .isSelected : [])
            .accessibilityIdentifier("dueDay\(DuePieces.stamp(day, calendar: calendar))")
        }
    }

    /// One day of the calendar: its number (today's on the accent) and what falls on it. With room,
    /// the first two things are named on chips of the day's color and the rest are counted. Without,
    /// the day itself is the chip, with a dot for each thing on it.
    struct DayCell: View {
        var number: Int
        var entries: [DueEntry]
        /// Days from today to this day: everything on it is as soon as the day is.
        var left: Int
        var inMonth: Bool
        var today: Bool
        var picked: Bool
        var roomy: Bool
        /// Today's circle, which grows with the number inside it.
        @ScaledMetric(relativeTo: .footnote) private var circle: CGFloat = 24

        var body: some View {
            let paint = DuePieces.paint(daysLeft: left)
            let isChip = !roomy && !entries.isEmpty
            let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
            VStack(alignment: roomy ? .leading : .center, spacing: 3) {
                Text(number, format: .number)
                    .font(.footnote.weight(today || isChip ? .semibold : .medium))
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                    .foregroundStyle(today ? Theme.shared.accentInk : isChip ? paint.ink : inMonth ? Theme.ink : Theme.muted)
                    .frame(width: circle, height: circle)
                    .background { if today { Circle().fill(Theme.shared.accent) } }
                if roomy {
                    ForEach(entries.prefix(2)) { entry in
                        Text(entry.heading)
                            .font(.caption2.weight(.medium))
                            .lineLimit(1)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 2)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .foregroundStyle(paint.ink)
                            .background(paint.back, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                    }
                    if entries.count > 2 {
                        Text("+\(entries.count - 2) more").font(.caption2).foregroundStyle(Theme.muted).lineLimit(1)
                            .padding(.horizontal, 5)
                    }
                } else if isChip {
                    HStack(spacing: 3) {
                        // Three say "several" as well as thirty would
                        ForEach(0..<min(3, entries.count), id: \.self) { _ in
                            Circle().fill(paint.ink).frame(width: 5, height: 5)
                        }
                    }
                }
            }
            .padding(5)
            .frame(minWidth: 0, maxWidth: .infinity, minHeight: roomy ? 72 : 46, maxHeight: .infinity,
                   alignment: roomy ? .topLeading : .top)
            .background(isChip ? paint.back : picked ? Theme.shared.chip : Color.clear, in: shape)
            .overlay { if picked { shape.strokeBorder(Theme.shared.accent, lineWidth: 1.5) } }
            // A day of the month before or after: there to fill the week, and quieter for it
            .opacity(inMonth ? 1 : 0.5)
            .contentShape(Rectangle())
        }
    }
}
