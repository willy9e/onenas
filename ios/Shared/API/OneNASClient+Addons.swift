import Foundation

/// The web app's own pages, for showing inside this app. An add-on's pages are JavaScript the NAS
/// hands to a browser, so they aren't built again here: this app needs to know only which there
/// are, what they're called and who gets them.
enum WebPages {
    /// An add-on that's on and running, with the pages it puts in the web app's menu.
    struct AddonOn: Sendable, Identifiable, Hashable {
        var id: String
        /// "Rentals"
        var name: String
        /// What it's for, in its own words. Empty for one this app has no list for.
        var summary = ""
        /// Empty for one that only adds to other pages, as the Document editor does.
        var entries: [Entry] = []
    }

    /// One of an add-on's entries in the web app's menu.
    struct Entry: Sendable, Identifiable, Hashable {
        /// What follows "#/" in the web app's address: "properties".
        var route: String
        /// "Properties"
        var title: String
        /// The web app's name for its icon: "house".
        var icon: String
        /// The kinds of account that have it in their menu besides the owner, who has them all.
        var roles: Set<String> = []
        var id: String { route }

        /// Whether to offer this page to an account. An account kept to folders gets no add-on's
        /// pages, as in the web app's menu.
        func isOpen(to me: Me?, on nas: ServerConfig?) -> Bool {
            guard let me, !me.owner else { return true }
            return WebPages.letsOthersIn(nas) && !me.isLimited && roles.contains(me.role)
        }
    }

    /// The web app puts some add-ons' pages in an editor's and a viewer's menu too, and the NAS
    /// answers them there. But up to 0.23.19 its router turned every account except the owner's away
    /// from them (render() in app/web/src/router.ts looked in ROLE_NAV and not in addonRoles), and
    /// showed Home instead: a door to one led nowhere, so there is none. `roles` says who gets what.
    static func letsOthersIn(_ nas: ServerConfig?) -> Bool { nas?.isAtLeast("0.23.20") == true }

    /// Whether an account gets to an add-on's page by a link to it ("recipes/12").
    static func isOpen(_ route: String, to me: Me?, on nas: ServerConfig?) -> Bool {
        guard let me, !me.owner else { return true }
        var page = String(route.prefix { $0 != "/" && $0 != "?" })
        // The household's upkeep is a page of its own, and in no menu
        if page == "upkeep" { page = "inventory" }
        return known.values.contains { $0.entries.contains { $0.route == page && $0.isOpen(to: me, on: nas) } }
    }

    /// The add-ons OneNAS has, by ID. The NAS says only which are on; what each puts in the menu is
    /// in its own code (addons/<id>/web/index.ts), and its line in addons/<id>/addon.json.
    static let known: [String: AddonOn] = {
        let both: Set<String> = ["editor", "viewer"]
        let all = [
            AddonOn(id: "ai", name: "AI",
                    summary: "Summaries, better details and filing, hard scans read, and Ask: questions answered from your own files.",
                    entries: [Entry(route: "ai", title: "AI", icon: "ask")]),
            AddonOn(id: "binder", name: "Emergency binder",
                    summary: "What someone would need if something happened to you: who to call, where things are, and the key documents.",
                    entries: [Entry(route: "binder", title: "Emergency binder", icon: "shield")]),
            AddonOn(id: "business", name: "Small business",
                    summary: "Clients, invoices and whether they're paid, expenses, mileage, and a Schedule C year.",
                    entries: [Entry(route: "business", title: "Business", icon: "briefcase")]),
            AddonOn(id: "docedit", name: "Document editor",
                    summary: "Edit Word, Excel, PowerPoint and PDF files right in OneNAS, on the computer or the phone."),
            AddonOn(id: "family", name: "Family & pets",
                    summary: "Vaccines, school papers, IDs and medical documents for each person, and each pet's vet records, with a one-page summary.",
                    entries: [Entry(route: "family", title: "Family & pets", icon: "people")]),
            AddonOn(id: "household", name: "Household",
                    summary: "What you own, for an insurance claim, and the upkeep that comes round again.",
                    entries: [Entry(route: "inventory", title: "Household", icon: "house", roles: both)]),
            AddonOn(id: "recipes", name: "Recipes",
                    summary: "Recipe photos and PDFs read into searchable recipes, a week's meal plan and a shopping list.",
                    entries: [Entry(route: "recipes", title: "Recipes", icon: "chef", roles: both)]),
            AddonOn(id: "remote", name: "Remote access",
                    summary: "Open OneNAS away from home without opening ports on your router: Tailscale, Cloudflare Tunnel or Pangolin.",
                    entries: [Entry(route: "remote", title: "Remote access", icon: "link")]),
            AddonOn(id: "rentals", name: "Rentals",
                    summary: "Rental properties, leases and rent roll, bank transactions and Schedule E.",
                    entries: [Entry(route: "properties", title: "Properties", icon: "house", roles: both),
                              Entry(route: "bank", title: "Bank", icon: "bank")]),
            AddonOn(id: "resumes", name: "Resumes",
                    summary: "Every resume and cover letter on the NAS by person, what changed between versions, a check against a job posting, and your applications.",
                    entries: [Entry(route: "resumes", title: "Resumes", icon: "briefcase")]),
            AddonOn(id: "subscriptions", name: "Subscriptions",
                    summary: "Recurring charges found in your bills and bank exports, with what they cost a year.",
                    entries: [Entry(route: "subscriptions", title: "Subscriptions", icon: "repeat")]),
            AddonOn(id: "taxes", name: "Taxes",
                    summary: "Each year's tax documents in one list and one zip for your accountant.",
                    entries: [Entry(route: "taxes", title: "Taxes", icon: "taxes", roles: both)]),
            AddonOn(id: "travel", name: "Travel",
                    summary: "Each trip's bookings in one place, and a check that everyone's passport is good for it.",
                    entries: [Entry(route: "trips", title: "Travel", icon: "plane", roles: both)]),
            AddonOn(id: "vehicles", name: "Vehicles",
                    summary: "Each car's registration, insurance, service log, mileage and reminders.",
                    entries: [Entry(route: "vehicles", title: "Vehicles", icon: "car", roles: both)]),
        ]
        return Dictionary(uniqueKeysWithValues: all.map { ($0.id, $0) })
    }()

    /// The pages the add-ons that are on put in the menu, for those this app has a list for.
    static func entries(on config: ServerConfig?) -> [Entry] {
        (config?.addons ?? []).flatMap { known[$0.id]?.entries ?? [] }
    }

    /// The nearest of the iPhone's own symbols to one of the web app's icons, by the name that has.
    static func symbol(_ icon: String?) -> String? {
        switch icon {
        case "ask": "sparkles"
        case "shield": "checkmark.shield"
        case "briefcase": "briefcase"
        case "people", "users": "person.2"
        case "house", "home": "house"
        case "chef": "fork.knife"
        case "link": "link"
        case "bank": "building.columns"
        case "repeat": "arrow.triangle.2.circlepath"
        case "taxes", "file": "doc.text"
        case "plane": "airplane"
        case "car": "car"
        case "pen": "square.and.pencil"
        case "box": "shippingbox"
        case "bell": "bell"
        case "phone": "phone"
        default: nil
        }
    }

    /// The menu entries written in an add-on's own code, for one newer than this app's list. The
    /// code hands them over as `nav:[["properties","Properties","house"],…]` and
    /// `roles:{viewer:["properties"],…}`. It's only ever read as words, never run; written any
    /// other way, it gives none.
    static func entries(in code: String) -> [Entry] {
        let lists = code.matches(of: #/\bnav:\s*(\[(?:\s*\[[^\[\]]*\]\s*,?)+\s*\])/#)
        let nav = lists.compactMap { strings([[String]].self, in: $0.output.1) }.last { !$0.isEmpty } ?? []
        var roles: [String: Set<String>] = [:]
        if let given = code.matches(of: #/\broles:\s*\{([^{}]*)\}/#).last?.output.1 {
            for match in given.matches(of: #/\b(viewer|editor):\s*(\[[^\[\]]*\])/#) {
                roles[String(match.output.1)] = Set(strings([String].self, in: match.output.2) ?? [])
            }
        }
        return nav.compactMap { entry in
            guard entry.count >= 2, entry[0].wholeMatch(of: #/[a-z][a-z0-9_-]{0,40}/#) != nil, !entry[1].isEmpty else { return nil }
            return Entry(route: entry[0], title: entry[1], icon: entry.count > 2 ? entry[2] : "box",
                         roles: Set(roles.filter { $0.value.contains(entry[0]) }.keys))
        }
    }

    private static func strings<T: Decodable>(_ type: T.Type, in text: Substring) -> T? {
        try? JSONDecoder().decode(type, from: Data(text.utf8))
    }
}

extension OneNASClient {
    /// The add-ons that are on, in the NAS's order, each with its pages. One that's added but isn't
    /// running (its files couldn't be fetched) isn't among them: it has no pages to open.
    func addonPages() async throws -> [WebPages.AddonOn] {
        let config: AddonPagesConfig = try await get("/api/config")
        var all: [WebPages.AddonOn] = []
        for addon in config.addons ?? [] {
            var here = WebPages.known[addon.id] ?? WebPages.AddonOn(id: addon.id, name: addon.id)
            if let name = addon.name, !name.isEmpty { here.name = name }
            if WebPages.known[addon.id] == nil, let code = try? await data(url("/addons/\(addon.id)/web.js")) {
                here.entries = WebPages.entries(in: String(decoding: code, as: UTF8.self))
            }
            all.append(here)
        }
        return all
    }
}

/// The one part of /api/config the add-ons' list needs: which are on. A NAS from before add-ons
/// sends no such list.
private struct AddonPagesConfig: Decodable, Sendable {
    struct Addon: Decodable, Sendable {
        var id: String
        var name: String?
    }
    var addons: [Addon]?
}
