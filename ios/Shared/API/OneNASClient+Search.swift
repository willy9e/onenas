import Foundation

/// What a file's own page is told about the file beyond what a list knows. It comes in the same
/// reply as the file (GET /api/items/{id}). Every part of it is optional and read on its own, so
/// an older OneNAS, or a newer one that says something differently, still shows the file.
struct ItemExtras: Decodable, Sendable {
    /// Another file with the very same contents.
    struct Copy: Decodable, Sendable, Hashable, Identifiable {
        var id: Int
        var path: String
    }

    /// How long the text read from the file is. The reply carries its first 8,000 characters.
    var textLen: Int?
    var copies: [Copy] = []
    /// Where a filing suggestion that's waiting in Review would move the file.
    var suggestedMove: String?
    /// How many versions of the file are kept, the current one among them.
    var versions = 0
    /// The check for files that changed by themselves found this one.
    var damaged = false
    /// Why OneNAS couldn't read the file, when it couldn't.
    var error: String?
    /// "vision" when the AI read the text off the page.
    var ocrSource: String?
    /// Making a scan searchable: "queued", "done", "failed" or "skipped".
    var ocrState: String?
    var ocrError: String?
    /// Where the original is kept, once OneNAS has made a searchable copy of a scan, and the
    /// number that work has, to undo it by.
    var original: String?
    var conversion: Int?
    /// A PDF that opens only with a password: whether it waits for it, was skipped, or was read with it.
    var pdfLock: PdfLock?
    /// What the file's own format says: a photo's camera, a song's album, a film's length.
    var meta: [String: String] = [:]

    /// Where the file was made, by the rule the NAS's map goes by: a place at zero and zero is a
    /// camera that didn't know it.
    var place: (lat: Double, lon: Double)? {
        guard let lat = meta["geo:lat"].flatMap(Double.init), let lon = meta["geo:long"].flatMap(Double.init),
              abs(lat) <= 90, abs(lon) <= 180, lat != 0 || lon != 0 else { return nil }
        return (lat, lon)
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        textLen = try? c.decode(Int.self, forKey: .textLen)
        copies = (try? c.decode([Copy].self, forKey: .copies)) ?? []
        suggestedMove = (try? c.decode(Move.self, forKey: .suggestion))?.toPath
        versions = (try? c.decode(Int.self, forKey: .versions)) ?? 0
        damaged = (try? c.decode(Bool.self, forKey: .damaged)) ?? false
        error = try? c.decode(String.self, forKey: .error)
        ocrSource = try? c.decode(String.self, forKey: .ocrSource)
        ocrState = try? c.decode(String.self, forKey: .ocrState)
        ocrError = try? c.decode(String.self, forKey: .ocrError)
        let kept = try? c.decode(Kept.self, forKey: .conversion)
        original = kept?.original
        conversion = kept?.id
        pdfLock = try? c.decode(PdfLock.self, forKey: .pdfLock)
        meta = ((try? c.decode([String: Loose].self, forKey: .meta)) ?? [:]).compactMapValues(\.text)
    }

    private enum Keys: String, CodingKey {
        case textLen, copies, suggestion, versions, damaged, error, ocrSource, ocrState, ocrError, conversion, pdfLock, meta
    }

    /// A filing suggestion, of which the page shows where it would put the file.
    private struct Move: Decodable {
        var toPath: String
    }

    /// The record of a scan made searchable, of which the page shows where the original went.
    private struct Kept: Decodable {
        var id: Int?
        var original: String
    }

    /// A value of any shape, as the words to show for it: text as it is, a whole number without
    /// ".0". A list or a group has no one line to show, so it has none.
    private struct Loose: Decodable {
        var text: String?

        init(from decoder: Decoder) throws {
            let c = try decoder.singleValueContainer()
            if let words = try? c.decode(String.self) {
                text = words
            } else if let whole = try? c.decode(Int.self) {
                text = String(whole)
            } else if let number = try? c.decode(Double.self) {
                text = String(number)
            } else if let flag = try? c.decode(Bool.self) {
                text = flag ? "true" : "false"
            }
        }
    }
}

/// A file as its own page shows it: the file, and what only that page is told.
struct ItemPage: Decodable, Sendable {
    var item: Item
    var extras: ItemExtras

    init(from decoder: Decoder) throws {
        item = try Item(from: decoder)
        extras = (try? ItemExtras(from: decoder)) ?? ItemExtras()
    }
}

extension OneNASClient {
    /// One file with everything its own page shows. The same request as `item(_:)`, read whole.
    func itemPage(_ id: Int) async throws -> ItemPage { try await get("/api/items/\(id)") }
}

// ---------------------------------------------------------------- everything a search can ask

/// How the words of a search are looked for, under the NAS's names for its three ways.
enum SearchMode: String, Sendable, Hashable, CaseIterable {
    /// By what the words mean and by the words themselves: what the NAS does unless it's told.
    case hybrid
    /// The words as they're written.
    case keyword
    /// Only by what they mean.
    case semantic
}

/// How this account wants its searches made: those of its Search options that say what the NAS is
/// asked for. The NAS doesn't mind them by itself: the app puts them into each request, as the web does.
struct SearchWays: Sendable, Hashable {
    var sort: SearchQuery.Sort
    var limit: Int
    /// Only the very words that were typed.
    var exact: Bool
    /// Kinds of file and categories that stay out of what's found until they're filtered for.
    var withoutKinds: [String] = []
    var withoutCategories: [String] = []
}

/// Everything the web's search page can ask for: the words and filters of a `SearchQuery`, and the
/// ones it has no place for. What nobody chose here is left open, and goes by the account's options.
@dynamicMemberLookup
struct FullSearch: Sendable, Hashable {
    /// The words and the filters. Its sort and its page aren't used: see `sort`, and what `params` is given.
    var base: SearchQuery
    /// A file's ending: "pdf".
    var ext = ""
    /// The first and the last day, as the NAS writes one: "2026-01-31".
    var from = "", to = ""
    /// The least and the most a file may be, in MB with a point: "0.5".
    var least = "", most = ""
    var mode: SearchMode?
    /// These words and no others: the NAS doesn't put their spelling right.
    var exact = false
    var sort: SearchQuery.Sort?
    /// What a saved search asks for that this app has no filter for, sent on as it is: two people at once.
    var also: [String: String] = [:]

    /// A list is asked for "newest first" all over the app where the web says nothing: that's left to
    /// the account's option too. Not where newest first is all that was asked: that's Recently added.
    init(_ query: SearchQuery = SearchQuery()) {
        base = query
        let plain = query.sort == .relevance || (query.sort == .newest && query.text.isEmpty && !query.filterParams.isEmpty)
        sort = plain ? nil : query.sort
        (base.sort, base.limit, base.offset) = (SearchQuery().sort, SearchQuery().limit, 0)
    }

    subscript<Value>(dynamicMember path: WritableKeyPath<SearchQuery, Value>) -> Value {
        get { base[keyPath: path] }
        set { base[keyPath: path] = newValue }
    }

    /// The order the files come in. The best matches first takes words to match.
    func sorted(by ways: SearchWays) -> SearchQuery.Sort {
        let picked = sort ?? ways.sort
        return picked == .relevance && base.text.isEmpty ? .newest : picked
    }

    /// How its words are looked for: as was chosen here, or else as the account's option has it.
    func mode(by ways: SearchWays) -> SearchMode { mode ?? (ways.exact ? .keyword : .hybrid) }

    /// The words and filters as a page of files: with its order, from `offset`.
    func query(by ways: SearchWays, offset: Int = 0, limit: Int? = nil) -> SearchQuery {
        var q = base
        (q.sort, q.offset, q.limit) = (sorted(by: ways), offset, limit ?? ways.limit)
        return q
    }

    /// The filters a `SearchQuery` has no place for, under the NAS's names.
    private var bounds: [String: String] {
        ["ext": ext, "date_from": from, "date_to": to, "size_min": least, "size_max": most].filter { !$0.value.isEmpty }
    }

    /// The request for a page of files, with the account's options where nothing was chosen here.
    func params(by ways: SearchWays, offset: Int = 0, limit: Int? = nil) -> [String: String] {
        var p = query(by: ways, offset: offset, limit: limit).params.merging(bounds) { $1 }.merging(also) { mine, _ in mine }
        if !base.text.isEmpty {
            p["mode"] = mode(by: ways).rawValue
            if isExact(by: ways) { p["exact"] = "1" }
        }
        return p.merging(never(by: ways)) { mine, _ in mine }
    }

    /// What the account never wants shown, unless it's what's asked for. An ending says the kind as well:
    /// whoever asks for .dmg files wants to see them, archives left out or not.
    private func never(by ways: SearchWays) -> [String: String] {
        ["not_kind": base.kind.isEmpty && ext.isEmpty ? ways.withoutKinds.joined(separator: ",") : "",
         "not_category": base.category.isEmpty ? ways.withoutCategories.joined(separator: ",") : ""].filter { !$0.value.isEmpty }
    }

    /// The request for how many files each filter would leave. An older NAS counts without
    /// minding who's in a photo, so among somebody's photos there are no numbers.
    func facetParams(by ways: SearchWays) -> [String: String] {
        var p = base.filterParams.merging(bounds) { $1 }.merging(never(by: ways)) { mine, _ in mine }
        p["person"] = nil
        if !base.text.isEmpty, isExact(by: ways) { p["exact"] = "1" }
        return p
    }

    private func isExact(by ways: SearchWays) -> Bool { exact || (mode == nil && ways.exact) }

    /// This search for other words: still narrowed to what it was and looked for the same way, in the
    /// order the account has them. As on the web.
    func looking(for words: String) -> FullSearch {
        var next = self
        (next.base.text, next.sort, next.exact) = (words, nil, false)
        return next
    }

    /// The very words that were typed, after the NAS had put their spelling right.
    var asTyped: FullSearch {
        var next = self
        next.exact = true
        return next
    }

    /// There's something it looks for, and not only an order for everything there is.
    var isAsking: Bool { saved.contains { !["sort", "mode", "exact"].contains($0.key) } }

    /// It finds the same files as another, in whatever order and however its words are looked for.
    func finds(theSameAs other: FullSearch) -> Bool {
        var mine = self
        (mine.sort, mine.mode, mine.exact) = (other.sort, other.mode, other.exact)
        return mine == other
    }

    /// The endings it's kept to, without their dots: "pdf". Several come from a link, as the filters take one.
    var endings: [String] {
        ext.split(separator: ",").map { $0.trimmingCharacters(in: CharacterSet(charactersIn: ". ")) }.filter { !$0.isEmpty }
    }

    /// It's among the photos of one person, or of several.
    var isAboutPeople: Bool { base.person != nil || isAboutSeveral }
    /// Photos with all of these people in them: only the web picks more than one.
    var isAboutSeveral: Bool { also["person"] != nil }

    /// The year it's kept to, when its days are the first and the last of one: the web's Year list.
    var year: Int? {
        get { Int(from.prefix(4)).flatMap { Self.days(of: $0) == [from, to] ? $0 : nil } }
        set {
            let days = newValue.map(Self.days) ?? ["", ""]
            (from, to) = (days[0], days[1])
        }
    }

    private static func days(of year: Int) -> [String] { ["01-01", "12-31"].map { String(format: "%04d-", year) + $0 } }

    // ---------------------------------------------------------------- kept under a name

    /// This search as the NAS keeps one, under the web's names. What goes by the account's options is
    /// left out of it, so that it goes by them wherever it's opened.
    var saved: [String: String] {
        var p = base.filterParams.merging(bounds) { $1 }.merging(also) { mine, _ in mine }
        if let sort { p["sort"] = sort.rawValue }
        if !base.text.isEmpty {
            if let mode { p["mode"] = mode.rawValue }
            if exact { p["exact"] = "1" }
        }
        return p
    }

    /// A search that was kept, here or on the web. A part of it nobody knows here is sent on as it is.
    init(saved parts: [String: String]) {
        self.init()
        for (name, value) in parts where !value.isEmpty {
            // The app reads the NAS's names its own way ("docType"): both are known
            switch name.reduce(into: "", { $0 += $1.isUppercase ? "_" + $1.lowercased() : String($1) }) {
            case "q": base.text = value
            case "kind": base.kind = value
            case "category": base.category = value
            case "tag": base.tag = value
            case "doc_type": base.docType = value
            case "correspondent": base.correspondent = value
            case "folder": base.folder = value
            case "person":
                // Several people at once: photos with all of them, which nothing here picks
                if let one = Int(value) { base.person = one } else { also["person"] = value }
            case "ext": ext = String(value.drop { $0 == "." })
            case "date_from": from = value
            case "date_to": to = value
            case "size_min": least = value
            case "size_max": most = value
            case "sort": sort = SearchQuery.Sort(rawValue: value)
            case "mode": mode = SearchMode(rawValue: value)
            case "exact": exact = value == "1" || value == "true"
            case "limit", "offset", "open": break       // where somebody was in it, not what it asks
            case let other: also[other] = value
            }
        }
    }

    /// The parts of a search an album can go by.
    private static let forAlbums: Set = ["q", "kind", "category", "tag", "folder", "ext", "date_from", "date_to", "doc_type", "correspondent", "person", "sort"]

    /// What a smart album made of this search goes by. Nil when that would be every file there is.
    var smart: [String: String]? {
        let parts = saved.filter { Self.forAlbums.contains($0.key) }
        return parts.contains { $0.key != "sort" } ? parts : nil
    }

    /// An album has no place for a size: one made of this search holds files of any.
    var losesSizeInAlbum: Bool { !least.isEmpty || !most.isEmpty }
}

/// A search kept on the NAS under a name. They're everyone's who signs in to it, as on the web.
struct SavedSearch: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    /// What it asks for, under the web's names.
    var params: [String: String]
    /// An alert goes out when something new matches it.
    var watch: Bool

    var search: FullSearch { FullSearch(saved: params) }

    init(id: Int, name: String, params: [String: String], watch: Bool = false) {
        (self.id, self.name, self.params, self.watch) = (id, name, params, watch)
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = try c.decode(Int.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        params = ((try? c.decode([String: PrefValue].self, forKey: .params)) ?? [:]).compactMapValues(\.shown)
        watch = (try? c.decode(Bool.self, forKey: .watch)) ?? false
    }

    private enum Keys: String, CodingKey { case id, name, params, watch }
}

extension OneNASClient {
    func search(_ search: FullSearch, by ways: SearchWays, offset: Int = 0, limit: Int? = nil) async throws -> SearchResult {
        try await get("/api/search", search.params(by: ways, offset: offset, limit: limit))
    }
    func facets(_ search: FullSearch, by ways: SearchWays) async throws -> Facets { try await get("/api/facets", search.facetParams(by: ways)) }
    /// The folders there are, so many deep, four at most. The NAS names a thousand of them.
    func folders(deep: Int = 3) async throws -> [String] { try await get("/api/folders", ["depth": "\(deep)"]) }

    func savedSearches() async throws -> [SavedSearch] { try await get("/api/saved") }
    func save(_ search: FullSearch, as name: String) async throws {
        try await act("/api/saved", ["name": .s(name), "params": .o(search.saved.mapValues(J.s))])
    }
    /// The bell: an alert when something new matches.
    func watch(saved id: Int, on: Bool) async throws { try await act("/api/saved/\(id)/watch", method: "PUT", ["on": .b(on)]) }
    func deleteSaved(_ id: Int) async throws { try await act("/api/saved/\(id)", method: "DELETE") }

    /// Whether the NAS has a way to send alerts at all. Nil when it doesn't say.
    func sendsAlerts() async throws -> Bool? {
        struct Said: Decodable { var alerts: Bool? }
        let said: Said = try await get("/api/config")
        return said.alerts
    }
}
