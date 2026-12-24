import Foundation

// The searches that were saved under a name, which the web app has in its sidebar and this app in its
// Menu. They're the whole NAS's and nobody's own: one that's deleted is gone for everybody.

/// A saved search.
struct MenuSearch: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    /// What it looks for, by the names the web app's address has for it: "q", "kind", "date_from".
    var params: [String: String]
    /// An alert is sent when something new matches it.
    var watch: Bool?

    /// The search as this app's own page has it. Nil when it's narrowed by something that page
    /// doesn't know (dates, sizes): without that it would find more than was asked for.
    /// `usual` is how the account has results sorted that aren't told how.
    func query(sort usual: SearchQuery.Sort = .relevance) -> SearchQuery? {
        var query = SearchQuery(sort: usual)
        for (name, value) in params where !value.isEmpty {
            // Several values of one of these are one after another with commas. The page has room for one
            let one = value.contains(",") ? nil : value
            switch name {
            case "q": query.text = value
            case "tag": query.tag = value
            case "folder": query.folder = value
            case "kind": guard let one else { return nil }; query.kind = one
            case "category": guard let one else { return nil }; query.category = one
            case "doc_type": guard let one else { return nil }; query.docType = one
            case "correspondent": guard let one else { return nil }; query.correspondent = one
            case "person": guard let person = Int(value) else { return nil }; query.person = person
            case "sort": guard let sort = SearchQuery.Sort(rawValue: value) else { return nil }; query.sort = sort
            case "mode": guard value == "hybrid" else { return nil }        // the usual one
            default: return nil
            }
        }
        // With no words there's nothing to match best
        if query.text.isEmpty, query.sort == .relevance { query.sort = .newest }
        return query
    }

    /// What follows "#/" in the web app's address for it. The address is escaped where it's made up,
    /// all but the two signs that mean something in it: a value with one of those is written escaped.
    var webRoute: String {
        let escapes = params.values.contains { $0.contains("&") || $0.contains("+") }
        func written(_ value: String) -> String {
            escapes ? value.replacing("%", with: "%25").replacing("&", with: "%26").replacing("+", with: "%2B") : value
        }
        return "search?" + params.filter { !$0.value.isEmpty }.sorted { $0.key < $1.key }.map { "\($0.key)=\(written($0.value))" }.joined(separator: "&")
    }
}

extension OneNASClient {
    func menuSearches() async throws -> [MenuSearch] { try await get("/api/saved") }

    /// Has an alert sent when something new matches a search, or no more of them.
    func watch(_ search: MenuSearch, _ on: Bool) async throws {
        try await act("/api/saved/\(search.id)/watch", method: "PUT", ["on": .b(on)])
    }

    func remove(_ search: MenuSearch) async throws { try await act("/api/saved/\(search.id)", method: "DELETE") }

    /// Whether this NAS sends alerts at all. True as well for one that doesn't say.
    func sendsAlerts() async throws -> Bool {
        let config: MenuAlerts = try await get("/api/config")
        return config.alerts ?? true
    }
}

/// The one part of /api/config that says whether alerts are set up.
private struct MenuAlerts: Decodable, Sendable { var alerts: Bool? }
