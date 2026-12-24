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
        if first == "search", parts.count == 1, let search = search(in: address) { return .asking(search) }
        // With more in it than the page's name ("ask?q=…"), only the web app knows what it means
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

    /// What a link to the web app's search page asks for: "search?q=roof+repair&kind=pdf". Nil when it
    /// asks for nothing, or for one file to be opened over the page, which only the web app does.
    private static func search(in address: Substring) -> FullSearch? {
        var asked: [String: String] = [:]
        for part in address.drop(while: { $0 != "?" }).dropFirst().split(separator: "&") {
            // A space is a plus in there
            func read(_ text: Substring) -> String { text.replacing("+", with: " ").removingPercentEncoding ?? String(text) }
            asked[read(part.prefix { $0 != "=" })] = read(part.drop { $0 != "=" }.dropFirst())
        }
        guard asked["open"] == nil else { return nil }
        let search = FullSearch(saved: asked)
        return search.isAsking ? search : nil
    }
}
