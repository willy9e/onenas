import SwiftUI

/// Every page of the NAS that has no tab here, under the web app's own groups: its side menu, as a
/// page. It opens from the top of Home, and can be a tab itself.
struct MenuView: View {
    @Environment(Session.self) private var session
    @State private var stats: Stats?

    var body: some View {
        let me = session.config?.me
        CardList {
            ForEach(Page.Group.allCases) { group in
                let pages = group.pages.filter { $0.isOpen(to: me) && !Prefs.shared.isTab($0) }
                if !pages.isEmpty {
                    Section(group.title) {
                        ForEach(pages) { page in
                            let count = Self.count(page, stats, session.config?.ui)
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

    /// Only the counts: the list is there without them, so an answer that doesn't come changes nothing.
    private func load() async {
        guard session.config?.me.isLimited != true, let new = try? await session.client?.stats() else { return }
        stats = new
    }
}
