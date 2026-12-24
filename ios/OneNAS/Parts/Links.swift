import Foundation

// Where a link of the NAS's own leads in this app. The NAS names its pages as the web app's
// addresses do: "#/settings/backups", "#/cleanup", "#/browse/Documents/Bills".

extension Page {
    /// The page's name in the web app's addresses. Nil for what is a page of its own only here.
    var webName: String? {
        switch self {
        case .files: "browse"
        case .due: "deadlines"
        case .moves: "history"
        case .importing: "import"
        case .activity: "changes"
        case .menu, .settings, .pools: nil
        default: rawValue
        }
    }

    /// The page's name in the account's options for its menu: the web app's. One that's only here goes
    /// by its own, which the web app passes over.
    var menuName: String { webName ?? rawValue }
}

extension Route {
    /// The page of this app a link of the NAS's stands for. What the app has no page for opens as
    /// the web app's own, under `title`. Nil when it isn't a link to a page of the NAS.
    static func link(_ link: String, title: String) -> Route? {
        guard link.hasPrefix("#/") else { return nil }
        let address = link.dropFirst(2)
        let parts = address.prefix { $0 != "?" }.split(separator: "/").map { $0.removingPercentEncoding ?? String($0) }
        guard let first = parts.first else { return nil }
        // With more in it than the page's name ("search?q=…"), only the web app knows what it means
        if !address.contains("?") {
            if first == "settings", parts.count == 2, SettingPageView.has(parts[1]) { return .setting(parts[1]) }
            // Not one of the NAS's settings: how the account has its own menu
            if first == "settings", parts.count == 2, parts[1] == "menu" { return .options("menu") }
            if first == "browse", parts.count > 1 { return .folder(parts.dropFirst().joined(separator: "/")) }
            if first == "people", parts.count == 2, let person = Int(parts[1]) { return .person(person) }
            if parts.count == 1, let page = Page.allCases.first(where: { $0.webName == first }) { return page.route }
        }
        return .web(route: String(address), title: title)
    }
}
