import Foundation

// How an account has arranged its menu: the web app's Settings, Menu. The page called Menu here goes by
// the same options, so this is the web app's own rule for them (router.ts), and what becomes of them
// when a page is dragged to another place in the list.

/// One thing the Menu can have in it: a page of this app's, or one that an add-on brings.
enum MenuItem: Identifiable, Hashable, Sendable {
    case page(Page)
    case addon(WebPages.Entry)

    /// What the account's options call it: the web app's name for it.
    var name: String {
        switch self {
        case .page(let page): page.menuName
        case .addon(let entry): entry.route
        }
    }

    var id: String { name }

    var title: String {
        switch self {
        case .page(let page): page.title
        case .addon(let entry): entry.title
        }
    }

    var icon: String {
        switch self {
        case .page(let page): page.icon
        case .addon(let entry): WebPages.symbol(entry.icon) ?? Page.addons.icon
        }
    }

    var route: Route {
        switch self {
        case .page(let page): page.route
        case .addon(let entry): .web(route: entry.route, title: entry.title)
        }
    }

    var page: Page? { if case .page(let page) = self { page } else { nil } }
    var isAddon: Bool { page == nil }

    /// All that an account can have in its Menu, those the owner locked off as well.
    static func all(for config: ServerConfig?, added: [WebPages.Entry]) -> [MenuItem] {
        Page.allCases.filter { $0 != .menu && $0 != .settings && $0.isThere(on: config) && $0.isOpen(to: config?.me) }.map(MenuItem.page)
            + added.filter { $0.isOpen(to: config?.me, on: config) }.map(MenuItem.addon)
    }
}

extension ServerConfig {
    /// The owner took this page out of the account's menu for good: on the web, "Lock off".
    func isLockedOff(_ name: String) -> Bool { uiLocked?["menu.hidden"]?.words.contains(name) ?? false }
}

/// What an account chose for its menu, and what comes of it.
struct MenuPlan: Equatable, Sendable {
    /// The pages by name, first to last. One that isn't among them follows, in its usual place.
    var order: [String] = []
    var hidden: [String] = []
    /// Under headings, or one plain list.
    var headings = true
    /// The headings that are folded, by title.
    var folded: [String] = []
    /// The heading each page was put under, by title, where that isn't the usual one.
    var groupOf: [String: String] = [:]
    /// The add-ons' pages are together at the end.
    var addonsApart = false

    func isHidden(_ item: MenuItem) -> Bool { hidden.contains(item.name) }

    /// The hidden pages once one of them is shown again, or one more isn't.
    func showing(_ name: String, _ on: Bool) -> [String] { hidden.filter { $0 != name } + (on ? [] : [name]) }

    // ---------------------------------------------------------------- the order

    /// The pages this app has and the web app's menu doesn't. There they're reached some other way,
    /// and moving something in that menu writes an order without them.
    static let onlyHere: Set<String> = ["cleanup", "pools", "changes", "import"]

    /// Every page in the web app's order, with this app's own where they belong.
    static func usual(added: [String]) -> [String] {
        ["home", "search", "ask", "browse", "scan", "photos", "videos", "map", "people", "albums", "shared", "offline", "music", "library", "deadlines"]
            + added
            + ["review", "dupes", "similar", "cleanup", "rules", "automations", "history", "trash", "analytics", "status", "pools", "tasks", "apps",
               "changes", "import", "addons"]
    }

    /// Every page in this account's order: first those it placed, then the rest as they usually come.
    /// One that only this app has stays behind the page it usually follows, until it's placed too.
    func inOrder(_ usual: [String]) -> [String] {
        guard !order.isEmpty else { return usual }
        let placed = Set(order)
        var names = order.uniqued() + usual.filter { !placed.contains($0) && !Self.onlyHere.contains($0) }
        for (at, name) in usual.enumerated() where Self.onlyHere.contains(name) && !placed.contains(name) {
            let before = at > 0 ? names.firstIndex(of: usual[at - 1]) : nil
            names.insert(name, at: before.map { $0 + 1 } ?? 0)
        }
        return names
    }

    /// The items as this account has them, one after another.
    func inOrder(_ items: [MenuItem]) -> [MenuItem] {
        let names = inOrder(Self.usual(added: items.filter(\.isAddon).map(\.name)))
        let place = Dictionary(names.enumerated().map { ($1, $0) }) { first, _ in first }
        return items.sorted { (place[$0.name] ?? .max) < (place[$1.name] ?? .max) }
    }

    // ---------------------------------------------------------------- the headings

    /// The heading a page is under.
    func group(of item: MenuItem) -> Page.Group { groupOf[item.name].flatMap(Page.Group.init(title:)) ?? usualGroup(of: item) }

    /// The heading it's under until the account says otherwise.
    func usualGroup(of item: MenuItem) -> Page.Group {
        guard let page = item.page else { return addonsApart ? .addons : .organize }
        return Page.Group.allCases.first { $0.pages.contains(page) } ?? .organize
    }

    /// A heading and what's under it. Without one it's the plain list.
    struct Part: Identifiable, Equatable, Sendable {
        var group: Page.Group?
        var items: [MenuItem]
        var id: String { group?.rawValue ?? "" }
    }

    /// The menu as it's shown. A heading with nothing under it isn't.
    func parts(_ items: [MenuItem]) -> [Part] {
        let all = inOrder(items)
        let parts = if headings {
            Page.Group.allCases.map { group in Part(group: group, items: all.filter { self.group(of: $0) == group }) }
        } else if addonsApart {
            [Part(items: all.filter { !$0.isAddon }), Part(group: .addons, items: all.filter(\.isAddon))]
        } else {
            [Part(items: all)]
        }
        return parts.filter { !$0.items.isEmpty }
    }

    // ---------------------------------------------------------------- the list it's arranged in

    /// A row of that list. The headings are rows of it too: what's below one is under it, so a page can
    /// be dragged past one, and so can a heading past a page.
    enum Row: Identifiable, Hashable, Sendable {
        case heading(Page.Group)
        case item(MenuItem)

        var id: String {
            switch self {
            case .heading(let group): "heading-\(group.rawValue)"
            case .item(let item): "item-\(item.name)"
            }
        }

        var item: MenuItem? { if case .item(let item) = self { item } else { nil } }
    }

    func rows(_ items: [MenuItem]) -> [Row] {
        let parts = parts(items)
        guard headings else {
            return parts.flatMap { part in (part.group.map { [Row.heading($0)] } ?? []) + part.items.map(Row.item) }
        }
        // One with nothing under it as well: there's to be somewhere to drag a page to
        return Page.Group.allCases.flatMap { group in [.heading(group)] + (parts.first { $0.group == group }?.items ?? []).map(Row.item) }
    }

    /// What it becomes when the row at `from` is let go before the one at `to`, both counted as the
    /// list was: the page goes under the heading it was let go below, and next to what stands there.
    func moving(_ from: Int, to: Int, in rows: [Row]) -> MenuPlan {
        guard rows.indices.contains(from) else { return self }
        guard let item = rows[from].item else { return movingHeading(from, to: to, in: rows) }
        var rest = rows
        rest.remove(at: from)
        var at = min(max(to > from ? to - 1 : to, 0), rest.count)
        var new = self
        if headings {
            // Above the first heading is under it all the same
            at = max(at, 1)
            for case .heading(let group) in rest[..<at].reversed() {
                new.put(item, under: group)
                break
            }
        } else if let line = rest.firstIndex(of: .heading(.addons)) {
            // The add-ons' pages are at the end whatever the order says: nothing crosses their heading
            at = item.isAddon ? max(at, line + 1) : min(at, line)
        }
        let items = rows.compactMap(\.item)
        let usual = Self.usual(added: items.filter(\.isAddon).map(\.name)), before = inOrder(usual)
        var names = before.filter { $0 != item.name }
        /// Whether a page that isn't in this list usually comes earlier than this one. Nil for one that is.
        func isEarlier(_ name: String) -> Bool? {
            guard !items.contains(where: { $0.name == name }), let theirs = usual.firstIndex(of: name), let own = usual.firstIndex(of: item.name) else { return nil }
            return theirs < own
        }
        // Next to its neighbor under the same heading. A page between them that isn't in this list (Videos
        // is only in the web app's menu) stays on the side where it usually is
        if at > 0, case .item(let last) = rest[at - 1], var place = names.firstIndex(of: last.name) {
            repeat { place += 1 } while place < names.count && isEarlier(names[place]) == true
            names.insert(item.name, at: place)
        } else if at < rest.count, case .item(let next) = rest[at], var place = names.firstIndex(of: next.name) {
            while place > 0, isEarlier(names[place - 1]) == false { place -= 1 }
            names.insert(item.name, at: place)
        } else {
            names = before      // alone under its heading
        }
        // Back where everything usually is, it goes by the usual order again: then a page that's new
        // on the NAS comes in its place, not at the end
        if names != before { new.order = names == usual ? [] : names }
        // Let go where it was, that's no change
        return new.rows(items) == rows ? self : new
    }

    /// A heading that's dragged up has the pages it passes under it then, and one that's dragged down
    /// leaves them to the one before it. It stops at the next: the headings' own order is always the same.
    private func movingHeading(_ from: Int, to: Int, in rows: [Row]) -> MenuPlan {
        guard headings, from > 0 else { return self }       // nothing can be above the first
        let isUp = to < from, items = rows.compactMap(\.item)
        // The nearest first: so they stay in their order as one after another changes sides
        let passed = isUp ? Array(rows[max(to, 0)..<from].reversed()) : Array(rows[(from + 1)..<max(from + 1, min(to, rows.count))])
        var new = self
        for page in passed.prefix(while: { $0.item != nil }) {
            let now = new.rows(items)
            guard let at = now.firstIndex(of: page), let line = now.firstIndex(of: rows[from]) else { continue }
            new = new.moving(at, to: isUp ? line + 1 : line, in: now)
        }
        return new
    }

    /// Where a page is in the list, in words: "under Library, 3 of 8".
    func place(of item: MenuItem, among items: [MenuItem]) -> String? {
        for part in parts(items) {
            guard let at = part.items.firstIndex(of: item) else { continue }
            return (part.group.map { "under \($0.title), " } ?? "") + "\(at + 1) of \(part.items.count)"
        }
        return nil
    }

    /// Puts a page under a heading.
    mutating func put(_ item: MenuItem, under group: Page.Group) {
        groupOf[item.name] = group == usualGroup(of: item) ? nil : group.title
    }

    /// The options that make another plan into this one.
    func changes(from old: MenuPlan) -> [String: PrefValue] {
        var changes: [String: PrefValue] = [:]
        if order != old.order { changes["menu.order"] = order.asOption }
        if groupOf != old.groupOf { changes["menu.group_of"] = groupOf.asOption }
        if hidden != old.hidden { changes["menu.hidden"] = hidden.asOption }
        if folded != old.folded { changes["menu.collapsed"] = folded.asOption }
        return changes
    }

    /// What "Back to the usual menu" sets: the options it does in the web app, and no others.
    static let usualMenu: [String: PrefValue] = {
        let keys = ["menu.order", "menu.hidden", "menu.group_of", "menu.groups", "menu.collapsed", "addons.group"] + WebMenu.merges.map(\.key)
        return Dictionary(uniqueKeysWithValues: keys.compactMap { key in Options.usual[key].map { (key, $0) } })
    }()
}

extension MenuPlan {
    /// The menu as somebody has it.
    @MainActor init(_ keeper: some OptionsKeeper) {
        order = keeper.option("menu.order")
        hidden = keeper.option("menu.hidden")
        headings = keeper.option("menu.groups")
        folded = keeper.option("menu.collapsed")
        groupOf = keeper.option("menu.group_of")
        addonsApart = keeper.option("addons.group")
    }
}

extension Page.Group {
    init?(title: String) {
        guard let group = Self.allCases.first(where: { $0.title == title }) else { return nil }
        self = group
    }
}

/// The web app's own menu, where it isn't as this app's: for the options only the web app goes by.
enum WebMenu {
    /// What's in it for an account, under its own names, in its usual order.
    static func items(for config: ServerConfig?, added: [WebPages.Entry]) -> [Options.Choice] {
        let me = config?.me
        var titles = ["search": "Search"]
        if me?.isLimited != true {
            titles["home"] = "Home"
            if config?.mediaTabs != "together" { titles["videos"] = "Videos" }
        }
        if me?.canEdit != false { titles["scan"] = "Scan" }
        for case .page(let page) in MenuItem.all(for: config, added: []) where !MenuPlan.onlyHere.contains(page.menuName) {
            titles[page.menuName] = title(of: page)
        }
        for entry in added where entry.isOpen(to: me, on: config) { titles[entry.route] = entry.title }
        return MenuPlan.usual(added: added.map(\.route)).compactMap { name in titles[name].map { Options.Choice(name, $0) } }
    }

    static func title(of page: Page) -> String {
        switch page {
        case .files: "Browse"
        case .offline: "Offline"
        default: page.title
        }
    }

    /// The title of what goes by a name there, also when the account doesn't have it.
    static func title(named name: String) -> String { Page.allCases.first { $0.webName == name }.map(title(of:)) ?? name.capitalized }

    /// What of it isn't a page of this app's Menu: Home and Search are tabs here, a scan starts from
    /// the + of Home or a folder, and videos are with the photos.
    static let onlyThere = ["home", "search", "scan", "videos"]

    static func icon(of name: String) -> String {
        switch name {
        case "home": "house"
        case "search": "magnifyingglass"
        case "scan": "doc.viewfinder"
        case "videos": "video"
        default: Page.allCases.first { $0.webName == name }?.icon ?? Page.addons.icon
        }
    }

    /// Pages that can share one item there, with tabs at the top to go between them.
    struct Merge: Sendable {
        /// The option that says whether they do.
        var key: String
        var title: String
        var names: [String]
    }

    static let merges = [
        Merge(key: "menu.merge_files", title: "Browse", names: ["browse", "shared", "offline"]),
        Merge(key: "menu.merge_photos", title: "Photos", names: ["photos", "videos", "map", "people", "albums"]),
        Merge(key: "menu.merge_cleanup", title: "Clean up", names: ["dupes", "similar", "cleanup"]),
        Merge(key: "menu.merge_history", title: "History", names: ["history", "trash"]),
        Merge(key: "menu.merge_system", title: "System", names: ["status", "tasks", "apps", "analytics"]),
        Merge(key: "menu.merge_review", title: "Review", names: ["review", "rules", "automations"]),
    ]

    /// Its tab bar on a phone, with another page at one of the four places. A page that has a place
    /// already changes with the one that was there: the NAS wants four different ones.
    static func tabs(_ now: [String], with name: String, at place: Int) -> [String] {
        guard now.indices.contains(place) else { return now }
        var tabs = now
        if let other = tabs.firstIndex(of: name) { tabs[other] = tabs[place] }
        tabs[place] = name
        return tabs
    }
}
