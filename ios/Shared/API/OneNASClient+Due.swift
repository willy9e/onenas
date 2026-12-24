import Foundation

// Coming up's corner of the API: the dated things with everything the NAS says about each, and how
// far ahead each kind of date warns.

/// A dated thing in Coming up, with everything the NAS says about it. `Due` keeps what Home's card
/// shows; the page also says who a document is from, and an add-on's entry (a warranty, a lease)
/// isn't a file: where a file has an id, it brings a link to its own page of the web app and the
/// name of an icon.
struct DueEntry: Sendable, Hashable, Identifiable {
    /// The file the date was read in. An add-on's entry usually has none.
    var item: Int?
    var name: String
    /// Where the file is; "" for an entry that isn't one.
    var path: String
    var title: String?
    var expires: Date
    /// "document", or what the add-on keeps: "lease", "inventory", "vehicle".
    var source: String
    /// The kind of date, which a reminder time is set by: "passport", "warranty", "bill".
    var what: String
    /// "Due", "Renews", "Passport expires".
    var label: String
    /// How many days ahead the NAS starts to warn about it.
    var warnDays: Int?
    var kind: String?
    var ext: String?
    var amount: Double?
    /// Who a document is from.
    var correspondent: String?
    /// An add-on's entry: its page of the web app ("#/properties/3"), and the web app's name for its icon.
    var link: String?
    var icon: String?
    /// The file is marked sensitive. Nil when it isn't, and from an older NAS, which doesn't say.
    var sensitive: Bool?
    /// Which one this is among entries that read exactly alike, so each keeps a place of its own in a list.
    var copy = 0

    /// Put together from what tells entries apart. A file can be here twice, once for its own date
    /// and once for a reminder about it, and an add-on's entries have no number of their own.
    var id: String {
        "\(source)|\(what)|\(item ?? 0)|\(Int(expires.timeIntervalSinceReferenceDate))|\(name)|\(label)|\(link ?? "")|\(copy)"
    }

    /// What the entry is called: the title OneNAS or the add-on gave it, else the file's name.
    var heading: String { title?.isEmpty == false ? title! : name }

    /// The entry's page as the web app names its pages: "properties/3" for "#/properties/3".
    var route: String? {
        guard let link else { return nil }
        let route = String(link.drop(while: { $0 == "#" || $0 == "/" }))
        return route.isEmpty ? nil : route
    }

    /// The file to open, when the entry is one. An add-on's entry can point at a file too (a free
    /// trial found in a bill): its name and title are the add-on's words then, not the file's, and
    /// the file's ending is only in its path.
    var file: Item? {
        guard let item, item > 0 else { return nil }
        let own = source == "document"
        let ending = (path as NSString).pathExtension.lowercased()
        return Item(id: item, path: path, name: own || path.isEmpty ? name : (path as NSString).lastPathComponent,
                    ext: ext ?? (ending.isEmpty ? nil : "." + ending), kind: kind, title: own ? title : nil, sensitive: sensitive)
    }
}

extension DueEntry {
    /// What Home's card knows of an entry, as the page's own kind.
    init(_ due: Due) {
        self.init(item: due.id, name: due.name, path: due.path, title: due.title, expires: due.expires, source: due.source,
                  what: due.what, label: due.label, warnDays: due.warnDays, kind: due.kind, ext: due.ext, amount: due.amount,
                  link: due.link, icon: due.icon, sensitive: due.sensitive)
    }
}

extension DueEntry: Decodable {
    private enum Keys: String, CodingKey {
        case id, name, path, title, expires, source, what, label, warnDays, kind, ext, amount, correspondent, link, icon, sensitive
    }

    /// Only the date has to be there. An add-on writes its own entries, and one that leaves a word
    /// out is still worth showing.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        func text(_ key: Keys) -> String? { try? c.decode(String.self, forKey: key) }
        expires = try c.decode(Date.self, forKey: .expires)
        item = try? c.decode(Int.self, forKey: .id)
        name = text(.name) ?? ""
        path = text(.path) ?? ""
        title = text(.title)
        source = text(.source) ?? ""
        what = text(.what) ?? ""
        label = text(.label) ?? ""
        warnDays = try? c.decode(Int.self, forKey: .warnDays)
        kind = text(.kind)
        ext = text(.ext)
        // A number, or a number written as text
        amount = (try? c.decode(Double.self, forKey: .amount)) ?? text(.amount).flatMap { Double($0) }
        correspondent = text(.correspondent)
        link = text(.link)
        icon = text(.icon)
        sensitive = try? c.decode(Bool.self, forKey: .sensitive)
    }

    /// The NAS's list without any entry that can't be read: one odd entry from an add-on mustn't
    /// take the whole page with it.
    struct Listed: Decodable {
        var rows: [DueEntry] = []

        init(from decoder: Decoder) throws {
            var list = try decoder.unkeyedContainer()
            var alike: [String: Int] = [:]
            while !list.isAtEnd {
                let place = list.currentIndex
                if var row = try? list.decode(DueEntry.self) {
                    let before = alike[row.id, default: 0]
                    alike[row.id] = before + 1
                    row.copy = before
                    rows.append(row)
                } else {
                    // Step over it. A list that won't move on is given up, not read for ever.
                    _ = try? list.decode(Unread.self)
                    if list.currentIndex == place { break }
                }
            }
        }

        /// Anything at all, read only to get past it.
        private struct Unread: Decodable {
            init(from decoder: Decoder) {}
        }
    }
}

/// The part of /api/prefs that holds how far ahead each kind of date warns.
struct DueLeads: Decodable, Sendable {
    /// Days ahead for each kind the owner changed: ["passport": 200]. A kind that isn't here has
    /// its usual time.
    var leads: [String: Int]

    private enum Keys: String, CodingKey { case prefs }

    init(from decoder: Decoder) throws {
        let prefs = try decoder.container(keyedBy: Keys.self).decode([String: PrefValue].self, forKey: .prefs)
        guard case .named(let kinds)? = prefs["due.leads"] else {
            leads = [:]
            return
        }
        leads = kinds.compactMapValues { days in
            if case .number(let n) = days { return Int(exactly: n) }
            return nil
        }
    }
}

extension OneNASClient {
    /// Everything with a date from `past` days back to `days` on, soonest first: documents, and
    /// what the add-ons keep. A few add-ons' entries come whatever the period, because they need
    /// seeing to early (a passport that won't do for a trip next year).
    func dueEntries(days: Int, past: Int) async throws -> [DueEntry] {
        let listed: DueEntry.Listed = try await get("/api/deadlines", ["days": String(days), "past": String(past)])
        return listed.rows
    }

    /// The reminder times of the account that's signed in. The NAS goes by the owner's for everyone.
    func dueLeads() async throws -> [String: Int] {
        let reply: DueLeads = try await get("/api/prefs")
        return reply.leads
    }

    /// Sets them, and gives back what the NAS made of them. They go all at once, as the web app
    /// sends them: a kind that's left out goes back to its usual time.
    func setDueLeads(_ leads: [String: Int]) async throws -> [String: Int] {
        let reply: DueLeads = try await ask("/api/prefs", method: "PUT", ["due.leads": .o(leads.mapValues(J.i))])
        return reply.leads
    }

    /// What reads from the NAS by a private link.
    enum PrivateLink: String, Sendable { case calendar, homeAssistant = "ha" }

    /// Puts a new key in a private link. Whatever asks at the old one gets nothing from then on.
    func renewLink(_ which: PrivateLink) async throws { try await act("/api/connections/rotate", ["which": .s(which.rawValue)]) }
}
