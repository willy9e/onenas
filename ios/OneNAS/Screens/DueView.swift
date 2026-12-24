import SwiftUI

/// Coming up: the dates OneNAS found in your documents (a passport, a policy, a bill), soonest
/// first and grouped the way the web app groups them.
struct DueView: View {
    @Environment(Session.self) private var session
    @State private var due: Loaded<[Due]> = .waiting
    @AppStorage("due.days") private var days = 60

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

    var body: some View {
        LoadedView(state: due, retry: load) { rows in
            CardList {
                if rows.isEmpty {
                    ContentUnavailableView("Nothing in this range yet", systemImage: "calendar",
                                           description: Text("Dates appear as OneNAS reads your documents."))
                        .listRowBackground(Color.clear)
                }
                ForEach(Stretch.allCases) { stretch in
                    let group = rows.filter { Stretch.of(daysLeft: $0.left) == stretch }
                    if !group.isEmpty {
                        Section(stretch.title) {
                            ForEach(group, id: \.self) { one in
                                DueLink(due: one, inList: true) { DueRow(due: one, detailed: true) }
                            }
                        }
                    }
                }
                Section {
                } footer: {
                    Text("Passports, licenses, registrations, policies, warranties, leases and bills: dates from your documents. Each kind reminds you in time for it. Fix a document's date in its details.")
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Coming up")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker("Show", selection: $days) {
                        ForEach(Self.ranges, id: \.self) { Text($0 == 365 ? "Next year" : "Next \($0) days").tag($0) }
                    }
                } label: {
                    Label("Range", systemImage: "calendar.badge.clock")
                }
                .accessibilityIdentifier("dueRange")
            }
        }
        .task(id: days) { await load() }
    }

    private func load() async {
        let days = Self.ranges.contains(days) ? days : 60
        await session.load($due) { try await $0.deadlines(days: days, past: 60) }
    }
}

/// A date's row leads to its document. An add-on's entry (a warranty, a lease) has none to open.
struct DueLink<Label: View>: View {
    var due: Due
    /// In a List the row brings its own chevron; on a card it's drawn here.
    var inList = false
    @ViewBuilder var label: Label

    var body: some View {
        if let id = due.id {
            let item = Item(id: id, path: due.path, name: due.name, ext: due.ext, kind: due.kind, title: due.title)
            if inList {
                NavigationLink(value: Route.item(item)) { label }
            } else {
                NavigationLink(value: Route.item(item)) { label }.buttonStyle(.plain)
            }
        } else {
            label
        }
    }
}

/// One date: the day on a small calendar page, what it is, and how long is left.
struct DueRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var due: Due
    /// The fuller row of the Coming up page: what kind of date, the amount, the reminder.
    var detailed = false

    var body: some View {
        let left = due.left
        // At the largest type the chip goes under the words: beside them it would leave no room for the title
        let under = typeSize.isAccessibilitySize
        let ink = left < 0 ? Theme.warn : left <= 30 ? Color(light: 0x6b4a06, dark: 0xf4d68a) : Theme.shared.accent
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
                Text(due.title?.isEmpty == false ? due.title! : due.name).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
                Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(detailed ? 2 : 1)
                if under { DueChip(expires: due.expires, daysLeft: left).padding(.top, 2) }
            }
            Spacer(minLength: 6)
            // The chip keeps its words whole; a long title goes on to a second line instead
            if !under { DueChip(expires: due.expires, daysLeft: left).fixedSize() }
        }
        .accessibilityElement(children: .combine)
    }

    private var detail: String {
        var parts = [due.label]
        if let amount = Words.money(due.amount) { parts.append(amount) }
        if detailed, let warn = due.warnDays, warn > 7, due.left > 0 { parts.append("reminds you \(warn) days ahead") }
        return parts.filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

extension Due {
    /// Days from today to the date, by this iPhone's calendar. The NAS sends its own count, by its
    /// own clock (often UTC), which is a day out for part of every day: the web app counts from the
    /// reader's day too, and so do this app's file rows.
    var left: Int { Words.daysUntil(expires) }
}
