import Foundation

// What only Home asks the NAS for: what the add-ons have to say there, and whether off-site copies
// and clean-ups are on hold.

/// What an add-on has to say on Home. In a browser the add-on's own code draws its card, from the
/// answer its page is made of (`home` in addons/<id>/web). Four have one, and this is what each of
/// those goes by.
enum AddonCard: Sendable, Hashable, Identifiable {
    case business(Business)
    case subscriptions(Subscriptions)
    case properties([Property])
    case vehicles([Vehicle])

    /// The add-on it's from, by the NAS's name for it.
    var id: String {
        switch self {
        case .business: "business"
        case .subscriptions: "subscriptions"
        case .properties: "rentals"
        case .vehicles: "vehicles"
        }
    }

    /// What's owed to the owner's business, and what it was paid in a year.
    struct Business: Sendable, Hashable {
        /// What the owner calls it; "" for no name yet.
        var name: String
        var owed: Double
        /// How much of what's owed is past its day.
        var overdue: Double
        var income: Double
        /// The year the income is of.
        var year: Int
        /// There's an invoice of that year, or one that isn't paid yet.
        var hasInvoices: Bool
    }

    /// What everything that's charged again and again comes to.
    struct Subscriptions: Sendable, Hashable {
        var perMonth: Double
        var perYear: Double
        /// Free trials that end soon.
        var trials: Int
        /// At least one of them is still being charged.
        var isAny: Bool
    }

    struct Property: Sendable, Hashable, Identifiable {
        var id: Int
        var name: String
        var documents: Int
        /// What its documents of the `year` come to.
        var total: Double
        var year: Int?
    }

    struct Vehicle: Sendable, Hashable, Identifiable {
        var id: Int
        var name: String
        /// How many of its reminders are past their day or their miles.
        var overdue: Int
        var next: Next?
        var miles: Double?

        /// What's to be done to it next: "Oil change", and when.
        struct Next: Decodable, Sendable, Hashable {
            var what: String
            var dueOn: Date?
        }
    }

    /// The add-ons to ask for a card: those that are on and have one, in the NAS's order, less the ones
    /// this account doesn't want on Home. What's owed and what's spent is the owner's alone to know, and
    /// an account kept to folders is told of none.
    static func wanted(on config: ServerConfig?, hiding hidden: [String]) -> [String] {
        guard let config, !config.me.isLimited else { return [] }
        let open = ["rentals", "vehicles"], owners = ["business", "subscriptions"]
        return (config.addons ?? []).map(\.id).filter { id in
            !hidden.contains(id) && (open.contains(id) || (config.me.owner && owners.contains(id)))
        }
    }
}

private extension KeyedDecodingContainer {
    /// A sum, as the number it is or written as text. None is nothing.
    func sum(_ key: Key) -> Double {
        (try? decode(Double.self, forKey: key)) ?? (try? decode(String.self, forKey: key)).flatMap(Double.init) ?? 0
    }

    func whole(_ key: Key) -> Int { (try? decode(Int.self, forKey: key)) ?? 0 }

    /// How many there are in a list whose rows are of no interest here.
    func count(_ key: Key) -> Int { (try? decode([AddonCard.Row].self, forKey: key))?.count ?? 0 }
}

extension AddonCard {
    /// A row of a list that's only counted.
    fileprivate struct Row: Decodable {
        init(from decoder: Decoder) {}
    }
}

extension AddonCard.Business: Decodable {
    private enum Keys: String, CodingKey { case settings, owed, overdue, income, year, invoices, unpaid }
    private struct Settings: Decodable { var name: String? }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        name = (try? c.decode(Settings.self, forKey: .settings))?.name ?? ""
        owed = c.sum(.owed)
        overdue = c.sum(.overdue)
        income = c.sum(.income)
        year = try c.decode(Int.self, forKey: .year)
        hasInvoices = c.count(.invoices) + c.count(.unpaid) > 0
    }
}

extension AddonCard.Subscriptions: Decodable {
    private enum Keys: String, CodingKey { case subscriptions, perMonth, perYear, trials }
    private struct One: Decodable { var active: Bool? }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        perMonth = c.sum(.perMonth)
        perYear = c.sum(.perYear)
        trials = c.count(.trials)
        isAny = try c.decode([One].self, forKey: .subscriptions).contains { $0.active == true }
    }
}

extension AddonCard.Property: Decodable {
    private enum Keys: String, CodingKey { case id, name, n, yearTotal, year }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = try c.decode(Int.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        documents = c.whole(.n)
        total = c.sum(.yearTotal)
        year = try? c.decode(Int.self, forKey: .year)
    }
}

extension AddonCard.Vehicle: Decodable {
    private enum Keys: String, CodingKey { case id, name, overdue, next, milesNow }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = try c.decode(Int.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        overdue = c.whole(.overdue)
        next = try? c.decode(Next.self, forKey: .next)
        miles = try? c.decode(Double.self, forKey: .milesNow)
    }
}

extension OneNASClient {
    /// Counts a new OneNAS's first steps as done, also those nobody took: everything in them is in
    /// Settings too. The owner's to say.
    func finishSetUp() async throws { try await act("/api/setup/complete") }

    /// What an add-on has to say on Home. Nil when that's nothing, and then the web app shows no card for
    /// it either: no invoice, nothing being charged, no property or vehicle yet.
    func homeCard(of addon: String) async throws -> AddonCard? {
        switch addon {
        case "business":
            let business: AddonCard.Business = try await get("/api/business")
            return business.hasInvoices ? .business(business) : nil
        case "subscriptions":
            let subscriptions: AddonCard.Subscriptions = try await get("/api/subscriptions")
            return subscriptions.isAny ? .subscriptions(subscriptions) : nil
        case "rentals":
            let properties: [AddonCard.Property] = try await get("/api/properties")
            return properties.isEmpty ? nil : .properties(properties)
        case "vehicles":
            let vehicles: [AddonCard.Vehicle] = try await get("/api/vehicles")
            return vehicles.isEmpty ? nil : .vehicles(vehicles)
        default:
            return nil
        }
    }

    /// Whether off-site copies and clean-ups are on hold, and why: a great deal changed at once, the owner
    /// said so, or a move to this NAS isn't finished. Nil while they carry on as usual.
    func holdOnChanges() async throws -> Changes.Hold? {
        struct Told: Decodable { var hold: Bool?; var moveWaiting: Bool? }
        // Whether there's one comes first, as in a browser: to say why, the NAS goes through everything
        // that changed in a day, and that's every file there is on the day it was set up
        let told: Told = try await get("/api/config")
        guard told.hold == true || told.moveWaiting == true else { return nil }
        struct Reply: Decodable { var hold: Changes.Hold? }
        let reply: Reply = try await get("/api/changes", ["days": "1", "limit": "1"])
        return reply.hold
    }
}
