import SwiftUI

/// How an account has its menu: the web app's Settings, Menu. The pages are listed as the menu has
/// them, to be hidden, or dragged to another place or under another heading. What only the web app
/// goes by is apart, further down.
struct MenuOptionsView: View {
    /// Whose it is, when it's somebody else's and the owner is changing it.
    var others: AccountOptions?
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    /// Always arranging: the rows keep their handles.
    @State private var editing = EditMode.active
    /// The add-ons' pages as the NAS gave them, for an add-on this app has no list for.
    @State private var asked: [WebPages.Entry]?
    @State private var said: Said?
    @FocusState private var typing: String?

    private var keeper: any OptionsKeeper { if let others { others } else { session } }
    private var config: ServerConfig? { if let others { others.config } else { session.config } }
    private var added: [WebPages.Entry] { asked ?? WebPages.entries(on: session.config) }

    var body: some View {
        let config = config
        let plan = MenuPlan(keeper)
        let items = MenuItem.all(for: config, added: added)
        CardList {
            OptionsNote(others: others)
            OptionRows(fields: fields("menu.groups", "addons.group"), keeper: keeper, typing: $typing)
            pages(plan, items)
            OptionRows(fields: fields("menu.badge_review", "menu.badge_review_min", "menu.badge_due", "menu.saved"), keeper: keeper, typing: $typing)
            webMenu(plan)
            OptionRows(fields: fields(WebMenu.merges.map(\.key)), title: "Pages that share one menu item there, as tabs at the top",
                       keeper: keeper, typing: $typing)
            webTabs
            Section {
                AskingButton("Back to the usual menu", question: "Put the menu back the way it comes (order, hidden items, groups, merges)?",
                             yes: "Back to the usual menu") {
                    withAnimation { keeper.choose(MenuPlan.usualMenu) }
                    said = Said("Back to the usual menu")
                }
                .accessibilityIdentifier("menuUsual")
            }
        }
        .environment(\.editMode, $editing)
        // A row that joins a list that's already being arranged comes without its handle (iOS 27.3), so
        // the list is made afresh when there's another page
        .id(Set(items.map(\.name)))
        .optionsTyping($typing)
        .navigationTitle(others.map { "\($0.account.name)'s menu" } ?? "Menu options")
        .navigationBarTitleDisplayMode(.inline)
        .said($said)
        .task { await askAddons() }
    }

    // ---------------------------------------------------------------- the pages

    @ViewBuilder private func pages(_ plan: MenuPlan, _ items: [MenuItem]) -> some View {
        let rows = plan.rows(items)
        // The add-ons' pages at the end of a plain list are a list of their own: nothing crosses into it
        let end = plan.headings ? rows.count : rows.firstIndex { $0.item == nil } ?? rows.count
        Section {
            arranging(0..<end, of: rows, items, plan)
        } header: {
            Text("Pages")
        } footer: {
            if end == rows.count { hint(plan) }
        }
        if end < rows.count {
            Section {
                arranging(end + 1..<rows.count, of: rows, items, plan)
            } header: {
                Text(Page.Group.addons.title)
            } footer: {
                hint(plan)
            }
        }
    }

    private func hint(_ plan: MenuPlan) -> some View {
        Text((others == nil ? "Switch a page off to hide it. " : "“Locked off” hides it for them for good: they can't turn it back on. ")
             + (plan.headings ? "Drag a page to change the order, or to put it under another heading. A heading can be dragged too: what's below it is under it."
                : "Drag a page to change the order."))
    }

    /// Some of the rows, to be dragged among each other.
    private func arranging(_ part: Range<Int>, of rows: [MenuPlan.Row], _ items: [MenuItem], _ plan: MenuPlan) -> some View {
        ForEach(Array(rows[part])) { row in
            switch row {
            case .heading(let group):
                let next = rows.firstIndex(of: row).map { $0 + 1 } ?? 0
                let isEmpty = next >= rows.count || rows[next].item == nil
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(group.title).fontWeight(.semibold)
                    if isEmpty { Text("Nothing here") }
                }
                .font(.footnote).foregroundStyle(Theme.muted)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                // iOS lets nothing go in the place of a row that can't be moved itself. Only the first
                // stays where it is, with nothing above it
                .moveDisabled(row == rows.first)
            case .item(let item):
                switcher(item.name, title: item.title, icon: item.icon, isTab: item.page.map(Prefs.shared.isTab) == true, plan)
                    .accessibilityActions { moves(row, item, in: rows, items, plan) }
            }
        }
        .onMove { from, to in
            if let from = from.first { arrange(plan.moving(part.lowerBound + from, to: part.lowerBound + to, in: rows), from: plan) }
        }
    }

    /// Whether a page is in the menu. For another account the owner can also lock it off, which that
    /// account then can't undo.
    @ViewBuilder private func switcher(_ name: String, title: String, icon: String, isTab: Bool = false, _ plan: MenuPlan) -> some View {
        if let others {
            let now = Showing(name, plan, others)
            let choice = Binding(get: { now }, set: { $0.choose(for: name, plan, others) })
            let choices = ForEach(Showing.allCases, id: \.self) { Text($0.words).tag($0) }
            Group {
                if typeSize.isAccessibilitySize {
                    // Beside the handle there's no room for both
                    VStack(alignment: .leading, spacing: 8) {
                        SettingsLabel(title: title, icon: icon).accessibilityHidden(true)
                        ChoiceMenu(name: title, now: now.words) { Picker(title, selection: choice) { choices } }
                    }
                } else {
                    Picker(selection: choice) { choices } label: { SettingsLabel(title: title, icon: icon) }
                }
            }
            .accessibilityIdentifier("menuShows-\(name)")
        } else if config?.isLockedOff(name) == true {
            HStack(spacing: 8) {
                SettingsLabel(title: title, icon: icon, detail: "Off, set by the owner")
                Spacer(minLength: 8)
                Image(systemName: "lock").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted).accessibilityHidden(true)
            }
            .accessibilityElement(children: .combine)
        } else {
            Toggle(isOn: Binding(get: { !plan.hidden.contains(name) }, set: { show(name, $0, plan) })) {
                SettingsLabel(title: title, icon: icon, detail: isTab ? "In the tab bar" : nil)
            }
            .accessibilityIdentifier("menuShows-\(name)")
        }
    }

    /// How another account has a page.
    private enum Showing: CaseIterable {
        case shown, hidden, locked

        @MainActor init(_ name: String, _ plan: MenuPlan, _ theirs: AccountOptions) {
            self = theirs.lockedOff.contains(name) ? .locked : plan.hidden.contains(name) ? .hidden : .shown
        }

        var words: String {
            switch self {
            case .shown: "Shown"
            case .hidden: "Hidden"
            case .locked: "Locked off"
            }
        }

        /// What the account chose itself stays as it is when the page is locked off, for when it isn't any more.
        @MainActor func choose(for name: String, _ plan: MenuPlan, _ theirs: AccountOptions) {
            theirs.lock(name, self == .locked)
            guard self != .locked else { return }
            theirs.choose("menu.hidden", plan.showing(name, self == .shown))
        }
    }

    private func show(_ name: String, _ on: Bool, _ plan: MenuPlan) {
        // The pages the owner locked off are among the hidden ones the NAS tells of. They aren't this
        // account's choice, and sent as one they'd stay hidden when the owner lets go of them
        session.choose("menu.hidden", plan.showing(name, on).filter { config?.isLockedOff($0) != true })
    }

    /// The same as dragging, for VoiceOver and for whoever can't drag.
    @ViewBuilder private func moves(_ row: MenuPlan.Row, _ item: MenuItem, in rows: [MenuPlan.Row], _ items: [MenuItem], _ plan: MenuPlan) -> some View {
        let at = rows.firstIndex(of: row) ?? 0
        Button("Move up") { tell(item, items, arrange(plan.moving(at, to: at - 1, in: rows), from: plan)) }
        Button("Move down") { tell(item, items, arrange(plan.moving(at, to: at + 2, in: rows), from: plan)) }
        if plan.headings {
            ForEach(Page.Group.allCases.filter { $0 != plan.group(of: item) }) { group in
                Button("Put under \(group.title)") {
                    var new = plan
                    new.put(item, under: group)
                    tell(item, items, arrange(new, from: plan))
                }
            }
        }
    }

    @discardableResult private func arrange(_ new: MenuPlan, from plan: MenuPlan) -> MenuPlan {
        withAnimation { keeper.choose(new.changes(from: plan)) }
        return new
    }

    private func tell(_ item: MenuItem, _ items: [MenuItem], _ plan: MenuPlan) {
        guard let place = plan.place(of: item, among: items) else { return }
        AccessibilityNotification.Announcement("\(item.title), \(place)").post()
    }

    // ---------------------------------------------------------------- only in the web app

    @ViewBuilder private func webMenu(_ plan: MenuPlan) -> some View {
        let there = WebMenu.items(for: config, added: added).filter { WebMenu.onlyThere.contains($0.value) }
        Section {
            ForEach(there) { switcher($0.value, title: $0.words, icon: WebMenu.icon(of: $0.value), plan) }
        } header: {
            Text("Only in the web app")
        } footer: {
            Text("What its menu has besides these pages. This app has Home and Search in its tab bar, and videos with the photos."
                 + (config?.me.canEdit == false ? "" : " A scan starts from the + of Home or of a folder."))
        }
        OptionRows(fields: fields("menu.start", "menu.foot", "menu.compact"), keeper: keeper, typing: $typing)
    }

    /// The web app's own tab bar, on a phone.
    private var webTabs: some View {
        let kept: [String] = keeper.option("menu.tabs")
        // The NAS takes four and no fewer
        let now = kept.count == 4 ? kept : Options.usual["menu.tabs"]?.words ?? []
        let there = WebMenu.items(for: config, added: added)
        // One that isn't there (Ask, without the AI) is still what's chosen
        let choices = there + now.filter { name in !there.contains { $0.value == name } }.map { Options.Choice($0, WebMenu.title(named: $0)) }
        return Section {
            ForEach(now.indices, id: \.self) { place in
                let name = "Tab \(place + 1)"
                NamedOption(name: name) {
                    ChoiceMenu(name: name, now: choices.first { $0.value == now[place] }?.words ?? now[place]) {
                        Picker(name, selection: Binding(get: { now[place] }, set: { keeper.choose("menu.tabs", WebMenu.tabs(now, with: $0, at: place)) })) {
                            ForEach(choices) { Text($0.words).tag($0.value) }
                        }
                    }
                }
                .accessibilityIdentifier("menuTab-\(place + 1)")
            }
        } header: {
            Text("The tab bar there, on a phone")
        } footer: {
            Text("4 tabs, then More. Picking one that's there already swaps the two. This app's own tabs are in Settings, Tabs.")
        }
    }

    // ---------------------------------------------------------------- the rest

    private func fields(_ keys: String...) -> [Options.Field] { fields(keys) }

    /// Some of the menu's options, less those about pages the account doesn't get.
    private func fields(_ keys: [String]) -> [Options.Field] {
        let all = Options.section("menu")?.fields ?? [], there = WebMenu.items(for: config, added: added)
        func has(_ name: String) -> Bool { there.contains { $0.value == name } }
        return keys.compactMap { key in
            guard var field = all.first(where: { $0.key == key }) else { return nil }
            switch key {
            case "menu.badge_review": if !has("review") { return nil }
            case "menu.badge_review_min": if !has("review") || !keeper.option("menu.badge_review") { return nil }
            case "menu.badge_due": if !has("deadlines") { return nil }
            case "menu.saved": if config?.me.isLimited == true { return nil }
            // At the bottom of anybody else's sidebar there's only their name
            case "menu.foot": if config?.me.owner == false { return nil }
            case "menu.start":
                let now: String = keeper.option(key)
                guard case .pick(let choices) = field.kind else { return nil }
                field.kind = .pick(choices.filter { has($0.value) || $0.value == now })
            default:
                // Two pages at least, or there's nothing to share. "Free up space" is only ever a tab there
                if let merge = WebMenu.merges.first(where: { $0.key == key }) {
                    let names = merge.names.filter { has($0) || $0 == "cleanup" && Page.cleanup.isOpen(to: config?.me) }
                    if names.count < 2 { return nil }
                    field.help = names.map(WebMenu.title(named:)).joined(separator: " + ")
                }
            }
            return field
        }
    }

    /// The pages of an add-on newer than this app.
    private func askAddons() async {
        guard (session.config?.addons ?? []).contains(where: { WebPages.known[$0.id] == nil }), let client = session.client,
              let all = try? await client.addonPages() else { return }
        asked = all.flatMap(\.entries)
    }
}
