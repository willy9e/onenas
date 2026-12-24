import SwiftUI

/// A card on Home. Review, Coming up, Storage & backups and Recently added are the web app's own
/// Home cards, under the names it gives them; the rest are the phone's.
enum HomeCard: String, CaseIterable, Identifiable, Codable, Sendable {
    case review, due, going, photos, storage, addons, shortcuts, recent

    var id: String { rawValue }

    var title: String {
        switch self {
        case .review: "Review"
        case .due: "Coming up"
        case .going: "Carry on"
        case .photos: "Recent photos"
        case .shortcuts: "Shortcuts"
        case .recent: "Recently added"
        case .storage: "Storage & backups"
        case .addons: "Add-on cards"
        }
    }

    var icon: String {
        switch self {
        case .review: "tray.full"
        case .due: "calendar"
        case .going: "play.circle"
        case .photos: "photo.on.rectangle"
        case .shortcuts: "bolt"
        case .recent: "clock"
        case .storage: "internaldrive"
        case .addons: "puzzlepiece.extension"
        }
    }
}

/// How this iPhone's owner has arranged the app: the web app's Customize, for the parts a phone has.
/// The tab bar, the shortcuts and Home's cards are this iPhone's own and kept on it: nothing here is
/// sent to the NAS. What the web app has too (the layout of a folder, the spacing, the greeting, how
/// many recent files) is the account's: it's chosen through `AccountOption`, and stands here as last
/// heard, for the many views that go by it.
@MainActor @Observable
final class Prefs {
    static let shared = Prefs()

    /// As many pages as fit beside Home and Search.
    static let mostTabs = 3
    static let startingTabs: [Page] = [.files, .photos, .library]
    static let recentChoices = [0, 6, 12, 18, 24, 30]

    static let startingShortcuts: [Page] = [.files, .photos, .library, .music, .review, .due, .albums, .offline]

    /// The pages that are tabs, in order, between Home and Search.
    var tabs: [Page] { didSet { save(tabs.map(\.rawValue), "phone.tabs") } }
    /// The pages chosen as shortcuts, in order. One that's a tab keeps its place here for when it isn't.
    var chosen: [Page] { didSet { save(chosen.map(\.rawValue), "phone.shortcuts") } }
    /// The tab the app opens on: "home", "search" or a section's name.
    var start: String { didSet { save(start, "phone.start") } }
    /// Home's cards, in order. Hidden ones keep their place.
    var cards: [HomeCard] { didSet { save(cards.map(\.rawValue), "home.cards") } }
    var hidden: Set<HomeCard> { didSet { save(hidden.map(\.rawValue).sorted(), "home.hidden") } }
    /// "Good morning" and the date at the top of Home.
    private(set) var greeting: Bool { didSet { save(greeting, "home.greeting") } }
    /// How many recently added files Home shows, up to 30. 0 hides them.
    private(set) var recent: Int { didSet { save(recent, "home.recent") } }
    /// Files in a folder as a grid of pictures instead of a list.
    private(set) var grid: Bool { didSet { save(grid ? "grid" : "list", "browse.layout") } }
    /// Tighter rows in lists of files: the web's "Spacing".
    private(set) var compact: Bool { didSet { save(compact ? "compact" : "comfortable", "ui.density") } }

    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let d = defaults
        let pages = (d.stringArray(forKey: "phone.tabs") ?? Self.startingTabs.map(\.rawValue)).compactMap(Page.init(rawValue:)).filter(\.canBeTab)
        tabs = Array(pages.uniqued().prefix(Self.mostTabs))
        chosen = (d.stringArray(forKey: "phone.shortcuts") ?? Self.startingShortcuts.map(\.rawValue))
            .compactMap(Page.init(rawValue:)).filter(\.canBeTab).uniqued()
        start = d.string(forKey: "phone.start") ?? "home"
        // Cards this version adds join at their usual place; ones it no longer has drop out.
        let kept = (d.stringArray(forKey: "home.cards") ?? []).compactMap(HomeCard.init(rawValue:)).uniqued()
        cards = HomeCard.allCases.reduce(into: kept) { list, card in
            guard !list.contains(card) else { return }
            let before = HomeCard.allCases.prefix { $0 != card }.last { list.contains($0) }
            list.insert(card, at: before.flatMap { list.firstIndex(of: $0) }.map { $0 + 1 } ?? 0)
        }
        hidden = Set((d.stringArray(forKey: "home.hidden") ?? []).compactMap(HomeCard.init(rawValue:)))
        greeting = d.object(forKey: "home.greeting") as? Bool ?? true
        recent = min(30, max(0, d.object(forKey: "home.recent") as? Int ?? 12))
        grid = d.string(forKey: "browse.layout") == "grid"
        compact = d.string(forKey: "ui.density") == "compact"
    }

    private func save(_ value: Any, _ key: String) { defaults.set(value, forKey: key) }

    /// Takes over what the account chose, here or in the web app. What an older NAS says nothing
    /// about stays as it was.
    func follow(_ config: ServerConfig?) {
        guard let config else { return }
        if let on = config.option("home.greeting")?.flag, on != greeting { greeting = on }
        if case .number(let n) = config.option("home.recent"), Int(n) != recent { recent = min(30, max(0, Int(n))) }
        if let way = config.option("browse.layout")?.text, (way == "grid") != grid { grid = way == "grid" }
        if let room = config.option("ui.density")?.text, (room == "compact") != compact { compact = room == "compact" }
    }

    /// The cards Home shows, in order.
    var shown: [HomeCard] { cards.filter { !hidden.contains($0) } }

    /// The shortcuts Home offers: the chosen pages that aren't tabs already.
    var shortcuts: [Page] { chosen.filter { !tabs.contains($0) } }

    /// The tab to open on, if it still exists.
    var opensOn: String {
        start == "home" || start == "search" || tabs.contains { $0.rawValue == start } ? start : "home"
    }

    func isTab(_ page: Page) -> Bool { tabs.contains(page) }

    var tabsAreFull: Bool { tabs.count >= Self.mostTabs }

    /// Makes a page a tab, or takes it out. A fourth doesn't fit: one has to go first.
    func setTab(_ page: Page, _ on: Bool) {
        guard page.canBeTab else { return }
        var now = tabs.filter { $0 != page }
        if on {
            guard now.count < Self.mostTabs else { return }
            now.append(page)
        }
        tabs = now
    }

    /// Everything of this iPhone's own back to how the app starts.
    func reset() {
        tabs = Self.startingTabs
        chosen = Self.startingShortcuts
        start = "home"
        cards = HomeCard.allCases
        hidden = []
    }
}

extension Array where Element: Hashable {
    /// Without repeats, keeping the first of each.
    func uniqued() -> [Element] {
        var seen = Set<Element>()
        return filter { seen.insert($0).inserted }
    }
}
