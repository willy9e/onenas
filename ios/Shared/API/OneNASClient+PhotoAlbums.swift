import Foundation

// Albums, beyond the reading, naming and deleting of them in OneNASClient+Pages.swift: what a smart
// album goes by, its cover, and who an album is shared with (app/onenas/albums.py).

/// What a smart album goes by: a search that the NAS makes anew each time the album is looked at. The
/// parts are the NAS's own, `SMART_KEYS` in albums.py. Where one has several values any of them will
/// do, but for the tags: a file has to carry every one of those.
struct AlbumRule: Equatable, Sendable {
    /// The order the album is in. The NAS has the newest first until told otherwise.
    enum Order: String, CaseIterable, Identifiable, Sendable {
        case newest, oldest, added, largest, smallest, name
        /// Only from a search saved in a browser: how well a file matches the words.
        case relevance

        var id: String { rawValue }

        var title: String {
            switch self {
            case .newest: "Newest first"
            case .oldest: "Oldest first"
            case .added: "Last added first"
            case .largest: "Largest first"
            case .smallest: "Smallest first"
            case .name: "Name"
            case .relevance: "Best match"
            }
        }
    }

    var words = ""
    var kinds: [String] = []
    /// `uncategorized` stands for a file that has none.
    var categories: [String] = []
    var tags: [String] = []
    var folder = ""
    /// A file's ending, with its dot or without.
    var ending = ""
    /// The first and the last day a file may have changed on.
    var from: Date?
    var to: Date?
    /// The least and the most a file may be, in MB with a point: "0.5".
    var atLeast = ""
    var atMost = ""
    var docTypes: [String] = []
    var senders: [String] = []
    /// By the numbers the NAS has for them.
    var people: [Int] = []
    var order = Order.newest

    /// The NAS's word for "no category".
    static let uncategorized = "__none__"
    /// How much the NAS keeps of each part. An older one cuts the rest off without a word.
    static let most = 200

    init() {}

    /// As an album has it. The app reads the NAS's names its own way ("date_from" arrives as
    /// "dateFrom"): both are known here.
    init(_ smart: [String: String]) {
        func value(_ names: String...) -> String { names.compactMap { smart[$0] }.first ?? "" }
        func list(_ names: String...) -> [String] {
            (names.compactMap { smart[$0] }.first ?? "").split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        }
        words = value("q")
        kinds = list("kind")
        categories = list("category")
        tags = SearchQuery.names(in: value("tag"))
        folder = value("folder")
        ending = value("ext")
        from = Dates.day(value("date_from", "dateFrom"))
        to = Dates.day(value("date_to", "dateTo"))
        atLeast = value("size_min", "sizeMin")
        atMost = value("size_max", "sizeMax")
        docTypes = list("doc_type", "docType")
        senders = SearchQuery.names(in: value("correspondent"))
        people = list("person").compactMap(Int.init)
        order = Order(rawValue: value("sort")) ?? .newest
    }

    /// A search, kept as an album: the web's "Save as smart album". One in no order that was chosen, which
    /// has the best match first, becomes an album with the newest first, as it does there.
    init(_ search: FullSearch) { self.init(search.smart ?? [:]) }

    /// As the NAS takes it: only the parts that say something.
    var sent: [String: String] {
        ["q": words.trimmingCharacters(in: .whitespacesAndNewlines), "kind": kinds.joined(separator: ","), "category": categories.joined(separator: ","),
         "tag": tags.joined(separator: ","), "folder": place,
         "ext": ending.trimmingCharacters(in: .whitespaces),
         "date_from": from.map { Dates.dayText($0) } ?? "", "date_to": to.map { Dates.dayText($0) } ?? "",
         "size_min": atLeast, "size_max": atMost,
         "doc_type": docTypes.joined(separator: ","), "correspondent": senders.joined(separator: ","),
         "person": people.map(String.init).joined(separator: ","), "sort": order.rawValue].filter { !$0.value.isEmpty }
    }

    /// The folder as the NAS reads it (`safe_rel` in organize.py). One that leads to none there, as "." and ".."
    /// do, it leaves out without a word, and looks in all of them.
    private var place: String {
        var parts: [Substring] = []
        for part in folder.trimmingCharacters(in: CharacterSet(charactersIn: "/ ")).split(separator: "/") where part != "." {
            if part != ".." { parts.append(part) } else if parts.popLast() == nil { return "" }
        }
        return parts.first?.hasPrefix("..") == true ? "" : parts.joined(separator: "/")
    }

    /// Nothing to look for. An order alone isn't, nor is a smallest size of nothing: the album would hold every
    /// file on the NAS.
    var isEmpty: Bool { Self.isEmpty(sent) }

    static func isEmpty(_ parts: [String: String]) -> Bool {
        parts.allSatisfy { $0.key == "sort" || ($0.key == "size_min" && Double($0.value) == 0) }
    }

    /// No number the NAS could read, or more than the most.
    var isOffSize: Bool {
        let sizes = [atLeast, atMost].filter { !$0.isEmpty }.map(Double.init)
        return sizes.contains(nil) || (sizes.count == 2 && (sizes[0] ?? 0) > (sizes[1] ?? 0))
    }

    /// An album with this rule that the NAS has as `kept` holds files of any size. One from before albums went by
    /// size drops it without a word.
    func lostSize(in kept: [String: String]) -> Bool {
        let now = AlbumRule(kept)
        return (!atLeast.isEmpty && now.atLeast.isEmpty) || (!atMost.isEmpty && now.atMost.isEmpty)
    }

    /// More in one part than the NAS keeps.
    var isTooLong: Bool { sent.values.contains { $0.unicodeScalars.count > Self.most } }
    /// It ends before it begins, so nothing could ever match.
    var isBackwards: Bool {
        guard let from, let to else { return false }
        return Dates.dayText(to) < Dates.dayText(from)
    }
    /// The NAS can take it, and it could find something.
    var isFit: Bool { !isEmpty && !isTooLong && !isBackwards && !isOffSize }
}

extension OneNASClient {
    private struct AlbumMade: Decodable { var id: Int }

    /// Makes an album, to be filled by hand or, with a rule, one that fills itself. Gives its number.
    func makeAlbum(_ name: String, rule: AlbumRule? = nil) async throws -> Int {
        var body: [String: J] = ["name": .s(name)]
        if let rule { body["smart"] = .o(rule.sent.mapValues(J.s)) }
        let made: AlbumMade = try await ask("/api/albums", .o(body))
        return made.id
    }

    /// Has a smart album go by something else from now on, under a new name if it's given one.
    func changeAlbum(_ id: Int, name: String, rule: AlbumRule) async throws {
        try await act("/api/albums/\(id)", method: "PUT", ["name": .s(name), "smart": .o(rule.sent.mapValues(J.s))])
    }

    /// The picture on an album's front. Nil goes back to the NAS's own choice: the file added last.
    func setCover(of album: Int, to item: Int?) async throws {
        try await act("/api/albums/\(album)", method: "PUT", ["cover": item.map(J.i) ?? .null])
    }

    /// Takes files out of an album. A picture that was chosen as its cover goes from there too: an older NAS
    /// would keep it on the front of an album it isn't in any more.
    func takeOut(_ items: [Int], of album: Int, cover: Int?) async throws {
        var body: [String: J] = ["remove": .ints(items)]
        if let cover, items.contains(cover) { body["cover"] = .null }
        try await act("/api/albums/\(album)", method: "PUT", .o(body))
    }

    /// An album without what's in it: its name, whose it is and who it's shared with.
    func albumFacts(_ id: Int) async throws -> AlbumPage { try await get("/api/albums/\(id)", ["limit": "1"]) }

    /// These accounts see the album from now on, and nobody else.
    func shareAlbum(_ id: Int, with accounts: [Int]) async throws {
        try await act("/api/albums/\(id)/share", method: "PUT", ["users": .ints(accounts)])
    }

    /// Whether those it's shared with may put files in and take them out.
    func letOthersAdd(_ on: Bool, to album: Int) async throws {
        try await act("/api/albums/\(album)", method: "PUT", ["others_add": .b(on)])
    }

    /// What a smart album with this rule would hold just now: how many files, and the first few of them.
    /// It's asked as the album itself asks, by words and not by meaning.
    func matches(_ rule: AlbumRule) async throws -> Filing.Matches {
        struct Found: Decodable {
            var results: [Filing.Matches.Found]
            var total: Int
        }
        let found: Found = try await get("/api/search", rule.sent.merging(["mode": "keyword", "limit": "3"]) { $1 })
        return Filing.Matches(matched: found.total, sample: found.results)
    }
}
