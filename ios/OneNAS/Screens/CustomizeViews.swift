import SwiftUI

/// Which cards Home shows and in what order: the web app's Customize, Home.
struct HomeCardsView: View {
    @State private var editing = EditMode.active

    var body: some View {
        @Bindable var prefs = Prefs.shared
        CardList {
            Section {
                ForEach(prefs.cards) { card in
                    if card.canHide {
                        Toggle(isOn: Binding(get: { !prefs.hidden.contains(card) },
                                             set: { on in if on { prefs.hidden.remove(card) } else { prefs.hidden.insert(card) } })) {
                            Label(card.title, systemImage: card.icon)
                        }
                        .accessibilityIdentifier("card-\(card.rawValue)")
                    } else {
                        LabeledContent { Text("Always") } label: { Label(card.title, systemImage: card.icon) }
                            .accessibilityIdentifier("card-\(card.rawValue)")
                    }
                }
                .onMove { from, to in prefs.cards.move(fromOffsets: from, toOffset: to) }
            } header: {
                Text("Cards")
            } footer: {
                Text("Drag to change the order. Shortcuts stays: it's the way to the sections that aren't tabs. Carry on, Recent photos and Shortcuts step aside when they have nothing to show.")
            }

            Section {
                Toggle("Greeting", isOn: $prefs.greeting)
                Picker("Recently added: how many", selection: $prefs.recent) {
                    ForEach(Prefs.recentChoices, id: \.self) { n in
                        Text(n == 0 ? "None" : "\(n) files").tag(n)
                    }
                }
            } footer: {
                Text("The greeting is “Good morning” and the date at the top.")
            }

            Section {
                Button("Put Home back as it started") {
                    withAnimation {
                        prefs.cards = HomeCard.allCases
                        prefs.hidden = []
                        prefs.greeting = true
                        prefs.recent = 12
                    }
                }
            }
        }
        .environment(\.editMode, $editing)
        .navigationTitle("Home")
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// Which sections sit in the tab bar between Home and Search, and where the app opens.
struct TabsView: View {
    @Environment(Session.self) private var session
    /// Always arranging: the rows keep their handles.
    @State private var editing = EditMode.active
    @State private var made = 0

    var body: some View {
        @Bindable var prefs = Prefs.shared
        let me = session.config?.me
        let offered = prefs.shortcuts.filter { $0.isOpen(to: me) }
        CardList {
            Section {
                Label("Home", systemImage: "house").foregroundStyle(Theme.muted)
                ForEach(prefs.tabs) { page in
                    if page.isOpen(to: me) {
                        Label(page.title, systemImage: page.icon)
                            .accessibilityIdentifier("tab-\(page.rawValue)")
                    } else {
                        // Chosen, but this account doesn't get it: it holds a place and shows nothing.
                        LabeledContent { Text("Not for this account").font(.footnote) } label: { Label(page.title, systemImage: page.icon) }
                            .foregroundStyle(Theme.muted)
                    }
                }
                .onMove { from, to in prefs.tabs.move(fromOffsets: from, toOffset: to) }
                .onDelete { prefs.tabs.remove(atOffsets: $0) }
                Label("Search", systemImage: "magnifyingglass").foregroundStyle(Theme.muted)
            } header: {
                Text("In the tab bar")
            } footer: {
                Text("Home and Search are always there. \(Prefs.mostTabs) more fit between them.")
            }

            if !offered.isEmpty {
                Section {
                    ForEach(offered) { page in
                        Button {
                            prefs.setTab(page, true)
                            made += 1
                        } label: {
                            HStack {
                                Label(page.title, systemImage: page.icon).foregroundStyle(Theme.ink)
                                Spacer()
                                Image(systemName: "plus.circle.fill")
                                    .foregroundStyle(prefs.tabsAreFull ? Theme.muted.opacity(0.5) : Color.green)
                            }
                        }
                        .disabled(prefs.tabsAreFull)
                        .accessibilityIdentifier("add-\(page.rawValue)")
                        .accessibilityHint(prefs.tabsAreFull ? "The tab bar is full" : "Adds it to the tab bar")
                    }
                } header: {
                    Text("Shortcuts on Home")
                } footer: {
                    Text(prefs.tabsAreFull ? "Take one out of the tab bar to make room for another." : "Tap one to put it in the tab bar.")
                }
            }

            Section {
                Picker("Open on", selection: Binding(get: {
                    let on = prefs.opensOn
                    return Page(rawValue: on)?.isOpen(to: me) == false ? "home" : on
                }, set: { prefs.start = $0 })) {
                    Text("Home").tag("home")
                    ForEach(prefs.tabs.filter { $0.isOpen(to: me) }) { Text($0.title).tag($0.rawValue) }
                    Text("Search").tag("search")
                }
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
