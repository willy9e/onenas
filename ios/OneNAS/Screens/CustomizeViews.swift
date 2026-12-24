import SwiftUI

/// Which cards Home shows and in what order: the web app's Customize, Home.
struct HomeCardsView: View {
    @State private var editing = EditMode.active
    @AccountOption("home.greeting") private var greeting: Bool
    @AccountOption("home.recent") private var recent: Int
    @Environment(Router.self) private var router: Router?

    var body: some View {
        @Bindable var prefs = Prefs.shared
        CardList {
            Section {
                ForEach(prefs.cards) { card in
                    Toggle(isOn: Binding(get: { !prefs.hidden.contains(card) },
                                         set: { on in if on { prefs.hidden.remove(card) } else { prefs.hidden.insert(card) } })) {
                        Label(card.title, systemImage: card.icon)
                    }
                    .accessibilityIdentifier("card-\(card.rawValue)")
                }
                .onMove { from, to in prefs.cards.move(fromOffsets: from, toOffset: to) }
            } header: {
                Text("Cards")
            } footer: {
                Text("Drag to change the order. Carry on, Recent photos, Add-on cards and Shortcuts step aside when they have nothing to show. Every page is in the menu at the top of Home, whatever is here.")
            }

            Section {
                Toggle("Greeting", isOn: $greeting)
                Picker("Recently added: how many", selection: $recent) {
                    // The web app takes any number up to 30
                    ForEach(Set(Prefs.recentChoices + [recent]).sorted(), id: \.self) { n in
                        Text(n == 0 ? "None" : Upkeep.count(n, "file", "files")).tag(n)
                    }
                }
            } footer: {
                Text("The greeting is “Good morning” and the date at the top. The web app's Home goes by these two as well.")
            }

            Section {
                // A link does nothing in a list that's being arranged: a button that goes there does
                Button { router?.push(.options("home")) } label: {
                    SettingsLabel(title: "Which add-ons have a card", icon: Page.addons.icon)
                }
                .accessibilityIdentifier("homeAddonCards")
            }

            Section {
                Button("Put Home back as it started") {
                    withAnimation {
                        prefs.cards = HomeCard.allCases
                        prefs.hidden = []
                        greeting = true
                        recent = 12
                    }
                }
            }
        }
        .environment(\.editMode, $editing)
        .navigationTitle("Home")
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// The pages that can be picked for a place, under the web app's groups: a tap adds one.
private struct PagesToAdd: View {
    /// The pages that are there already.
    var chosen: [Page]
    /// The Menu itself is among them: it can be a tab, and needs no shortcut to it on Home.
    var withMenu = false
    var isFull = false
    var hint: String
    var add: (Page) -> Void
    @Environment(Session.self) private var session

    var body: some View {
        ForEach(Page.Group.allCases) { group in
            let offered = ((withMenu && group == .main ? [.menu] : []) + group.pages)
                .filter { !chosen.contains($0) && $0.isOffered(by: session.config) }
            if !offered.isEmpty {
                Section(group.title) {
                    ForEach(offered) { page in
                        Button { add(page) } label: {
                            HStack {
                                Label(page.title, systemImage: page.icon).foregroundStyle(Theme.ink)
                                Spacer()
                                Image(systemName: "plus.circle.fill").foregroundStyle(isFull ? Theme.muted.opacity(0.5) : Color.green)
                            }
                        }
                        .disabled(isFull)
                        .accessibilityIdentifier("add-\(page.rawValue)")
                        .accessibilityHint(hint)
                    }
                }
            }
        }
    }
}

/// Which pages are shortcuts on Home, and in what order.
struct ShortcutsView: View {
    @Environment(Session.self) private var session
    /// Always arranging: the rows keep their handles.
    @State private var editing = EditMode.active
    @State private var made = 0

    var body: some View {
        let prefs = Prefs.shared
        CardList {
            Section {
                ForEach(prefs.chosen) { page in
                    if let why = Self.aside(page, prefs, session.config) {
                        // Chosen, but not on Home now: it keeps its place for when it can be.
                        LabeledContent { Text(why).font(.footnote) } label: { Label(page.title, systemImage: page.icon) }
                            .foregroundStyle(Theme.muted)
                    } else {
                        Label(page.title, systemImage: page.icon).accessibilityIdentifier("shortcut-\(page.rawValue)")
                    }
                }
                .onMove { from, to in prefs.chosen.move(fromOffsets: from, toOffset: to) }
                .onDelete { prefs.chosen.remove(atOffsets: $0) }
                if prefs.chosen.isEmpty { Text("None").foregroundStyle(Theme.muted) }
            } header: {
                Text("On Home")
            } footer: {
                Text("Drag to change the order. Tap a page below to add it.")
            }

            PagesToAdd(chosen: prefs.chosen, hint: "Adds it to Home") { page in
                prefs.chosen.append(page)
                made += 1
            }

            Section {
                Button("Put the shortcuts back as they started") {
                    prefs.chosen = Prefs.startingShortcuts
                    made += 1
                }
            }
        }
        .environment(\.editMode, $editing)
        .id(made)       // as in Tabs: a row that joins the list would have no handle otherwise
        .navigationTitle("Shortcuts")
        .navigationBarTitleDisplayMode(.inline)
    }

    /// Why a chosen shortcut isn't on Home: it's a tab, it has a card there, or it isn't offered here.
    static func aside(_ page: Page, _ prefs: Prefs, _ config: ServerConfig?) -> String? {
        if let why = missing(page, config) { return why }
        if prefs.isTab(page) { return "In the tab bar" }
        if page == .review && prefs.shown.contains(.review) || page == .due && prefs.shown.contains(.due) { return "Has a card" }
        return nil
    }

    /// Why this NAS or this account doesn't have a page that was chosen. Nil when it does.
    nonisolated static func missing(_ page: Page, _ config: ServerConfig?) -> String? {
        if !page.isOpen(to: config?.me) { return "Not for this account" }
        if page.isLockedOff(by: config) { return "Off, set by the owner" }
        return page.isThere(on: config) ? nil : page == .ask ? "Needs the AI add-on" : "Not in this NAS's menu"
    }
}

/// Which pages sit in the tab bar between Home and Search, and where the app opens.
struct TabsView: View {
    @Environment(Session.self) private var session
    /// Always arranging: the rows keep their handles.
    @State private var editing = EditMode.active
    @State private var made = 0

    var body: some View {
        @Bindable var prefs = Prefs.shared
        let config = session.config
        CardList {
            Section {
                Label("Home", systemImage: "house").foregroundStyle(Theme.muted)
                ForEach(prefs.tabs) { page in
                    if let why = ShortcutsView.missing(page, config) {
                        // Chosen, but it isn't offered here: it holds a place and shows nothing.
                        LabeledContent { Text(why).font(.footnote) } label: { Label(page.title, systemImage: page.icon) }
                            .foregroundStyle(Theme.muted)
                    } else {
                        Label(page.title, systemImage: page.icon)
                            .accessibilityIdentifier("tab-\(page.rawValue)")
                    }
                }
                .onMove { from, to in prefs.tabs.move(fromOffsets: from, toOffset: to) }
                .onDelete { prefs.tabs.remove(atOffsets: $0) }
                Label("Search", systemImage: "magnifyingglass").foregroundStyle(Theme.muted)
            } header: {
                Text("In the tab bar")
            } footer: {
                Text(prefs.tabsAreFull ? "Home and Search are always there. The bar is full: take one out to make room for another."
                     : "Home and Search are always there, and \(Prefs.mostTabs) more fit between them. Tap a page below to add it.")
            }

            Section {
                Picker("Open on", selection: Binding(get: {
                    let on = prefs.opensOn
                    return Page(rawValue: on)?.isOffered(by: config) == false ? "home" : on
                }, set: { prefs.start = $0 })) {
                    Text("Home").tag("home")
                    ForEach(prefs.tabs.filter { $0.isOffered(by: config) }) { Text($0.title).tag($0.rawValue) }
                    Text("Search").tag("search")
                }
            }

            PagesToAdd(chosen: prefs.tabs, withMenu: true, isFull: prefs.tabsAreFull,
                       hint: prefs.tabsAreFull ? "The tab bar is full" : "Adds it to the tab bar") { page in
                prefs.setTab(page, true)
                made += 1
            }

            Section {
                Button("Put the tabs back as they started") {
                    prefs.tabs = Prefs.startingTabs
                    prefs.start = "home"
                    made += 1
                }
            }
        }
        .environment(\.editMode, $editing)
        // A row that joins a list that's already being arranged comes without its handles (iOS 27.3),
        // so the list is made afresh whenever a tab is added.
        .id(made)
        .navigationTitle("Tabs")
        .navigationBarTitleDisplayMode(.inline)
    }
}
