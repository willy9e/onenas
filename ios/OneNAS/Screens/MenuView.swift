import SwiftUI

/// Every page of the NAS that has no tab here, under the web app's own groups: its side menu, as a
/// page. It opens from the top of Home, and can be a tab itself.
struct MenuView: View {
    @Environment(Session.self) private var session
    @State private var stats: Stats?
    /// The add-ons' pages as the NAS gave them, for an add-on this app has no list for.
    @State private var asked: [WebPages.Entry]?
    /// The pages this account hid in the web app's menu are shown as well.
    @State private var showsHidden = false

    var body: some View {
        let config = session.config
        CardList {
            ForEach(Page.Group.allCases) { group in
                let pages = group.pages.filter { $0.isOffered(by: config) && !Prefs.shared.isTab($0) && (showsHidden || !$0.isHidden(by: config)) }
                if !pages.isEmpty {
                    Section(group.title) {
                        ForEach(pages) { page in
                            let count = Self.count(page, stats, config?.ui)
                            NavigationLink(value: page.route) {
                                HStack(spacing: 8) {
                                    SettingsLabel(title: page.title, icon: page.icon)
                                    Spacer(minLength: 0)
                                    if count > 0 { Text(count.formatted()).monospacedDigit().foregroundStyle(Theme.muted) }
                                }
                            }
                            .accessibilityIdentifier("menu-\(page.rawValue)")
                        }
                    }
                }
            }
            let added = (asked ?? WebPages.entries(on: config)).filter { $0.isOpen(to: config?.me) }
            if !added.isEmpty {
                Section("Add-ons") {
                    ForEach(added) { entry in
                        NavigationLink(value: Route.web(route: entry.route, title: entry.title)) {
                            SettingsLabel(title: entry.title, icon: WebPages.symbol(entry.icon) ?? Page.addons.icon)
                        }
                        .accessibilityIdentifier("menu-addon-\(entry.route)")
                    }
                }
            }
            let hidden = Page.allCases.filter { $0.isOffered(by: config) && $0.isHidden(by: config) }.count
            if hidden > 0 {
                Section {
                    Button { showsHidden.toggle() } label: {
                        SettingsLabel(title: showsHidden ? "Hide them again" : "Show \(Upkeep.count(hidden, "hidden page", "hidden pages"))",
                                      icon: showsHidden ? "eye.slash" : "eye")
                    }
                    .accessibilityIdentifier("menu-hidden")
                } footer: {
                    Text("You hid \(hidden == 1 ? "it" : "them") in the web app's menu.")
                }
            }
            Section {
                NavigationLink(value: Route.settings) { SettingsLabel(title: Page.settings.title, icon: Page.settings.icon) }
                    .accessibilityIdentifier("menu-settings")
            }
        }
        .navigationTitle(Page.menu.title)
        .refreshable { await load() }
        .task { await load() }
    }

    /// The number the web's menu puts beside a page: what waits in Review, and what's coming up, as
    /// this account chose in the web app's options (Menu).
    nonisolated static func count(_ page: Page, _ stats: Stats?, _ ui: [String: PrefValue]?) -> Int {
        guard let stats else { return 0 }
        switch page {
        case .review:
            if case .flag(false) = ui?["menu.badge_review"] { return 0 }
            var least = 0
            if case .number(let n) = ui?["menu.badge_review_min"] { least = Int(n) }
            return stats.pending >= least ? stats.pending : 0
        case .due:
            var within = "month"
            if case .text(let chosen) = ui?["menu.badge_due"] { within = chosen }
            return stats.dueCounts?[within] ?? 0
        default: return 0
        }
    }

    /// The counts, and the pages of an add-on newer than this app. The list is there without them,
    /// so an answer that doesn't come changes nothing.
    private func load() async {
        guard session.config?.me.isLimited != true, let client = session.client else { return }
        if let new = try? await client.stats() { stats = new }
        let on = session.config?.addons ?? []
        if on.allSatisfy({ WebPages.known[$0.id] != nil }) {
            asked = nil
        } else if let all = try? await client.addonPages() {
            asked = all.flatMap(\.entries)
        }
    }
}
