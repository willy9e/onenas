import SwiftUI

// What Search and a file's own page are built from, drawn the way the web app draws its own.

/// The web app's own names for kinds of file and ways to sort (app/web/src/dom.ts), so a filter
/// reads the same on the iPhone as in a browser.
enum SearchWords {
    /// "PDFs", "Images": a kind of file as the web's File type list names it.
    static func kind(_ kind: String) -> String { Kind.name(kind) }

    /// "Mira's photos": one person's, who may not have been given a name yet.
    static func photos(of name: String) -> String { name.isEmpty ? "Photos of one person" : "\(name)'s photos" }

    /// The same for a search that was saved on the web, with more than one person picked there.
    static let photosOfSeveral = "Photos of these people"

    static func sort(_ sort: SearchQuery.Sort) -> String {
        switch sort {
        case .relevance: "Best match"
        case .newest: "Newest"
        case .oldest: "Oldest"
        case .largest: "Largest"
        case .smallest: "Smallest"
        case .name: "Name"
        }
    }

    static func mode(_ mode: SearchMode) -> String {
        switch mode {
        case .hybrid: "Smart + keyword"
        case .keyword: "Keyword"
        case .semantic: "Smart only"
        }
    }
}

/// The filters of the web's search page that are picked from a list. The NAS counts the files each
/// value would leave.
enum SearchFilter: CaseIterable, Hashable, Sendable {
    /// Who is in the photo comes from their own page, with no list of them to pick from here.
    case person, kind, docType, correspondent, category, tag, folder

    /// The web's heading for it.
    var title: String {
        switch self {
        case .person: "Person"
        case .kind: "File type"
        case .docType: "Document type"
        case .correspondent: "From"
        case .category: "Category"
        case .tag: "Tags"
        case .folder: "Folder"
        }
    }

    func value(in query: SearchQuery) -> String {
        switch self {
        case .person: query.person.map(String.init) ?? ""
        case .kind: query.kind
        case .docType: query.docType
        case .correspondent: query.correspondent
        case .category: query.category
        case .tag: query.tag
        case .folder: query.folder
        }
    }

    /// The values in force. All but a folder and a person can be several at once: a file is of any
    /// one of the kinds, senders and so on, but has to carry every tag. They stand one after another
    /// with commas between them. A sender with a comma of its own ("Acme, Inc.") has a space after
    /// it, and stays in one piece.
    func values(in query: SearchQuery) -> [String] {
        let all = value(in: query)
        switch self {
        case .person, .folder: return all.isEmpty ? [] : [all]
        case .tag: return query.tags
        case .kind, .docType, .correspondent, .category:
            return all.split(separator: ",", omittingEmptySubsequences: false).reduce(into: [String]()) { list, part in
                if part.hasPrefix(" "), let last = list.popLast() { list.append("\(last),\(part)") } else { list.append(String(part)) }
            }
            .filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
        }
    }

    /// Takes one value off. The others stay.
    func remove(_ value: String, from query: inout SearchQuery) { set(values(in: query).filter { $0 != value }, in: &query) }

    /// Picks a value beside the ones in force, or takes it off again.
    func toggle(_ value: String, in query: inout SearchQuery) {
        let now = values(in: query)
        if now.contains(value) { remove(value, from: &query) } else { set(now + [value], in: &query) }
    }

    private func set(_ values: [String], in query: inout SearchQuery) { set(values.joined(separator: ","), in: &query) }

    func set(_ value: String, in query: inout SearchQuery) {
        switch self {
        case .person:
            query.person = Int(value)
            if query.person == nil { query.personName = "" }
        case .kind: query.kind = value
        case .docType: query.docType = value
        case .correspondent: query.correspondent = value
        case .category: query.category = value
        case .tag: query.tag = value
        case .folder: query.folder = value
        }
    }

    /// The values there are to pick from, most files first. Folders and people aren't counted.
    func rows(in facets: Facets) -> [FacetRow] {
        switch self {
        case .kind: facets.kind
        case .docType: facets.docType
        case .correspondent: facets.correspondent
        case .category: facets.category
        case .tag: facets.tag
        case .folder, .person: []
        }
    }

    /// A value in a list of them. Files with no category are "Uncategorized", as on the web.
    func name(_ value: String) -> String {
        switch self {
        case .kind: SearchWords.kind(value)
        case .category where value == "__none__": "Uncategorized"
        default: value
        }
    }

    /// A value on the chip that shows it's in force, in the web's words: "From Acme", "#bills".
    func chip(_ value: String, in query: SearchQuery) -> String {
        switch self {
        case .person: SearchWords.photos(of: query.personName)
        case .correspondent: "From \(value)"
        case .tag: "#\(value)"
        case .folder: "In \(value)"
        case .kind, .docType, .category: name(value)
        }
    }
}

/// The last few searches, kept on this iPhone as the web app keeps them in each browser. Whether
/// they're kept, and shown, is the account's option "search.history".
enum RecentSearches {
    /// The web app's own name for the list.
    static let key = "recentSearches"
    static let most = 10

    /// The list with `words` first, and there once, however they were capitalized before.
    static func adding(_ words: String, to list: [String]) -> [String] {
        Array(([words] + list.filter { $0.caseInsensitiveCompare(words) != .orderedSame }).prefix(most))
    }

    /// The searches kept on this iPhone, newest first.
    static func kept(in defaults: UserDefaults = .standard) -> [String] { defaults.stringArray(forKey: key) ?? [] }

    /// Keeps a search, and gives the list as it is now.
    static func keep(_ words: String, in defaults: UserDefaults = .standard) -> [String] {
        let list = adding(words, to: kept(in: defaults))
        defaults.set(list, forKey: key)
        return list
    }

    static func forget(in defaults: UserDefaults = .standard) {
        defaults.removeObject(forKey: key)
    }

    /// Whose searches these are: a NAS and an account on it.
    static let ownerKey = "recentSearches.owner"

    /// Says who is signed in. The list is one account's: when another comes in (after the session
    /// ran out, or was ended from the web) it starts empty, and the same person signing in again
    /// finds theirs as it was.
    static func belong(to owner: String, in defaults: UserDefaults = .standard) {
        let was = defaults.string(forKey: ownerKey)
        guard was != owner else { return }
        // A list from before this was kept track of is the account's that's still signed in
        if was != nil { defaults.removeObject(forKey: key) }
        defaults.set(owner, forKey: ownerKey)
    }
}

// MARK: - Chips

/// Something to tap, as a chip: a filter with how many files it would leave, a search made
/// before. One that's in force is filled with the accent, as the web app marks its filters.
struct SearchChip: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var text: String
    var icon: String?
    var count: Int?
    var on = false
    /// A cross after the words: tapping takes it away.
    var removes = false
    /// Arrows after the words: tapping opens what there is to choose from.
    var opens = false

    var body: some View {
        let theme = Theme.shared
        HStack(spacing: 6) {
            if let icon { Image(systemName: icon).font(.footnote.weight(.semibold)) }
            Text(text)
            // Set apart by its weight alone: fainter, it was too faint to read on the chip's own tint
            if let count { Text(count.formatted()).fontWeight(.regular).monospacedDigit() }
            if removes { Image(systemName: "xmark").font(.caption2.weight(.bold)) }
            if opens { Image(systemName: "chevron.up.chevron.down").font(.caption2.weight(.semibold)) }
        }
        .font(.subheadline.weight(.medium))
        // On one line, but for the largest type: a sender's name would lose most of itself there
        .lineLimit(typeSize.isAccessibilitySize ? 3 : 1)
        .padding(.horizontal, 12)
        .padding(.vertical, 5)
        .frame(minHeight: 34)
        .foregroundStyle(on ? theme.accentInk : theme.accent)
        .background(on ? theme.accent : theme.soft, in: Capsule())
        // Easier to hit than it looks: the gap around a chip takes the tap too, up to the next chip
        .padding(.horizontal, 4).padding(.vertical, 5)
        .contentShape(Rectangle())
        .padding(.horizontal, -4).padding(.vertical, -5)
    }
}

/// What takes a row of chips away, at its end: only its words, as tall as the chips are.
struct ClearChip: View {
    var title: String
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(Theme.shared.accent)
                .lineLimit(1)
                .padding(.horizontal, 8)
                .frame(minHeight: 34)
                // As the chips beside it: the gap around it takes the tap too
                .padding(.horizontal, 4).padding(.vertical, 5)
                .contentShape(Rectangle())
                .padding(.horizontal, -4).padding(.vertical, -5)
        }
        .buttonStyle(.plain)
    }
}

// MARK: - A file among search results

/// A file among search results, as the web app's list shows one: its name, where it is, what
/// OneNAS made of it, the words that matched, and its details as chips.
struct ResultRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var item: Item
    /// The words that matched, under it: the account's option "search.snippets".
    var snippets = true

    /// A run of a snippet: plain, or words that matched the search.
    struct Piece: Equatable, Sendable {
        var text: String
        var marked: Bool
    }

    var body: some View {
        let compact = Prefs.shared.compact
        HStack(alignment: .top, spacing: 12) {
            ItemThumb(item: item, size: compact ? 38 : 48)
            VStack(alignment: .leading, spacing: 3) {
                Text(item.displayName).foregroundStyle(Theme.ink).lineLimit(compact ? 1 : 2)
                // Two lines hold it at the usual text sizes. At the largest they'd cut off the size and the day.
                Text(Self.place(item)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(compact ? 1 : typeSize.isAccessibilitySize ? 5 : 2)
                if let summary = item.summary, !summary.isEmpty {
                    Text(summary).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(compact ? 1 : 3).padding(.top, 1)
                }
                if !compact {
                    if snippets, let snippet = item.snippet, !snippet.isEmpty {
                        matched(snippet).font(.footnote).foregroundStyle(Theme.muted).lineLimit(3)
                    }
                    if hasChips { chips.padding(.top, 4) }
                }
            }
        }
    }

    /// The web's line under the name: the file's name when a title stands in for it, who it's
    /// from, the folder, its size, and the day on it (else the day it last changed).
    nonisolated static func place(_ item: Item) -> String {
        [item.title?.isEmpty == false ? item.name : nil,
         item.correspondent?.isEmpty == false ? item.correspondent : nil,
         Upkeep.place(item.folder),
         Words.size(item.size),
         Words.day(item.docDate ?? item.mtime)].compactMap { $0 }.joined(separator: " · ")
    }

    /// A snippet cut where the NAS marked the words that matched (`<mark>…</mark>`).
    nonisolated static func pieces(of snippet: String) -> [Piece] {
        var out: [Piece] = []
        var rest = Substring(snippet.split(whereSeparator: \.isWhitespace).joined(separator: " "))
        while let open = rest.range(of: "<mark>") {
            if open.lowerBound > rest.startIndex { out.append(Piece(text: String(rest[..<open.lowerBound]), marked: false)) }
            rest = rest[open.upperBound...]
            let close = rest.range(of: "</mark>")
            let words = rest[..<(close?.lowerBound ?? rest.endIndex)]
            if !words.isEmpty { out.append(Piece(text: String(words), marked: true)) }
            rest = close.map { rest[$0.upperBound...] } ?? Substring()
        }
        if !rest.isEmpty { out.append(Piece(text: String(rest), marked: false)) }
        return out
    }

    /// The words around a match, with the match itself picked out, between the dots the web puts there.
    private func matched(_ snippet: String) -> Text {
        var all = AttributedString("…")
        for piece in Self.pieces(of: snippet) {
            var part = AttributedString(piece.text)
            if piece.marked {
                part.foregroundColor = Theme.ink
                part.backgroundColor = Theme.shared.soft
            }
            all.append(part)
        }
        all.append(AttributedString("…"))
        return Text(all)
    }

    private var hasChips: Bool {
        item.docType?.isEmpty == false || item.amount != nil || item.expires != nil || item.category?.isEmpty == false
            || item.tags?.isEmpty == false || item.locked == true
    }

    /// The web's chips, in its order: the kind of document, an amount, a date coming up, the
    /// category, up to six tags, and a mark on a file whose details were set by hand.
    private var chips: some View {
        Flow(spacing: 6, lineSpacing: 6) {
            if let type = item.docType, !type.isEmpty { OutlineChip(text: type) }
            if let amount = Words.money(item.amount) { OutlineChip(text: amount) }
            if let expires = item.expires { DueChip(expires: expires, daysLeft: Words.daysUntil(expires)) }
            if let category = item.category, !category.isEmpty { CategoryChip(text: category) }
            ForEach(Array((item.tags ?? []).prefix(6)), id: \.self) { Chip(text: $0) }
            // Its details were set by hand, so OneNAS leaves them as they are
            if item.locked == true { DashedChip(text: "edited", icon: "lock.fill").accessibilityLabel("Details edited by you") }
        }
    }
}

/// A category: the web's chip with an edge in the accent and nothing behind it.
private struct CategoryChip: View {
    var text: String

    var body: some View {
        let accent = Theme.shared.accent
        Text(text)
            .font(.caption.weight(.medium))
            .lineLimit(1)
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .foregroundStyle(accent)
            .overlay(Capsule().strokeBorder(accent.opacity(0.7)))
    }
}

// MARK: - Words set apart

/// A few words set apart on the accent's tint, the web's `.note`: a search that was put right,
/// a move that's waiting in Review. `warn` is for something wrong with the file.
struct SoftNote<Content: View>: View {
    var icon: String
    var warn = false
    /// It leads somewhere: an arrow says so.
    var leads = false
    @ViewBuilder var content: Content

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: icon).foregroundStyle(warn ? Theme.warn : Theme.shared.accent).iconColumn(18)
                .accessibilityHidden(true)
            content
                .foregroundStyle(warn ? Theme.warn : Theme.ink)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if leads { Chevron() }
        }
        .font(.footnote)
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(Theme.shared.soft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .contentShape(Rectangle())
    }
}

// MARK: - A file's facts

/// One line among a file's facts: what it is, and its value.
struct FileFact: Hashable, Sendable {
    var label: String
    var value: String
    /// Words after the value that say something went wrong, in the warning color.
    var trouble: String?
    /// The page a tap on the value opens.
    var to: Route?

    init(_ label: String, _ value: String, trouble: String? = nil, to: Route? = nil) {
        (self.label, self.value, self.trouble, self.to) = (label, value, trouble, to)
    }
}

/// A line of a file's facts, the web's `.kv` row by row: what it is, quietly, then its value.
struct FileFactRow<Value: View>: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var label: String
    @ViewBuilder var value: Value
    /// The web keeps the names in a column of their own, so the values line up under each other.
    @ScaledMetric(relativeTo: .footnote) private var column: CGFloat = 108

    var body: some View {
        // With the largest type that column would be most of the card, or more than all of it, and a
        // value would break up into single letters: there the value goes under its name.
        let under = typeSize.isAccessibilitySize
        let layout = under ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
                           : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        layout {
            Text(label).foregroundStyle(Theme.muted).frame(width: under ? nil : column, alignment: .leading)
            value.foregroundStyle(Theme.ink).frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(.footnote)
    }
}

/// A fact that leads somewhere.
struct FactLink: View {
    var words: String
    var to: Route

    var body: some View {
        NavigationLink(value: to) {
            Text(words)
                .foregroundStyle(Theme.shared.accent)
                .multilineTextAlignment(.leading)
                // The whole line takes the tap, up to the lines above and below
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, 9)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.vertical, -9)
    }
}

/// A file's facts, one under the other.
struct FileFactList: View {
    var facts: [FileFact]

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            ForEach(Array(facts.enumerated()), id: \.offset) { _, fact in
                FileFactRow(label: fact.label) {
                    if let trouble = fact.trouble {
                        Text("\(fact.value)\(fact.value.isEmpty ? "" : " · ")\(Text(trouble).foregroundStyle(Theme.warn))")
                    } else if let to = fact.to {
                        FactLink(words: fact.value, to: to)
                    } else {
                        Text(fact.value)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}

/// What a file's own format says about it, as the web app's panel lists it (app/web/src/photos.ts):
/// a photo's camera, then the details of films, songs, books, 3D prints and the rest.
enum FormatFacts {
    /// The details the web shows, in its order.
    static let keys = [
        "Format", "Title", "Designer", "Printer", "Plates", "Objects", "Filament types", "Filament", "Print time",
        "Layer height", "Nozzle", "Slicer", "Triangles", "Size", "Name", "Author", "Organization", "Made with", "Parts",
        "Description", "Length", "Resolution", "Frame rate", "Video codec", "Audio codec", "Artist", "Album",
        "Album artist", "Year", "Genre", "Track", "Bitrate", "Events", "First event", "Last event", "Contacts",
        "Distance", "Points", "Start", "End", "Institution", "Account", "Period", "Ending balance", "Transactions",
        "Messages", "Publisher", "Published", "Language", "Rating", "Label", "Keywords", "Caption",
    ]

    /// How far the NAS is with reading a file. The web app shows the NAS's own word for it
    /// ("extracted"), which says nothing to a person; these are the words of its Status page.
    static func status(_ word: String?, byVision: Bool = false) -> String {
        let said: String? = switch word ?? "" {
        case "": nil
        case "new": "Waiting to be read"
        case "extracted": "Read, waiting for its tags"
        case "done": "Fully processed"
        case "error": "Couldn't be read"
        case let other: other
        }
        return [said, byVision ? "text read by AI vision" : nil].compactMap { $0 }.joined(separator: " · ")
    }

    static func details(_ meta: [String: String]) -> [FileFact] {
        keys.compactMap { key in
            guard var value = meta[key], !value.isEmpty else { return nil }
            // A RAW photo's format is said with its camera
            if key == "Format", meta["RAW format"]?.isEmpty == false { return nil }
            if key == "Rating", let stars = Int(value), (0...5).contains(stars) {
                value = String(repeating: "★", count: stars) + String(repeating: "☆", count: 5 - stars)
            }
            if key == "Description" || key == "Parts" { value = String(value.prefix(200)) }
            return FileFact(key == "Size" ? "Size (model units)" : key, value)
        }
    }

    /// The camera, lens and settings of a photo that carries them, and where it was taken, which can
    /// lead to the map.
    static func camera(_ meta: [String: String], to map: Route? = nil) -> [FileFact] {
        func first(_ keys: String...) -> String { keys.compactMap { meta[$0] }.first { !$0.isEmpty } ?? "" }
        let make = first("Make", "tiff:Make", "exif:Make"), model = first("Model", "tiff:Model", "exif:Model")
        // "Canon" and "Canon EOS R5" is one name, not two
        let brand = make.lowercased().split(separator: " ").first.map(String.init) ?? ""
        let camera = !model.isEmpty && !make.isEmpty && !model.lowercased().hasPrefix(brand) ? "\(make) \(model)" : (model.isEmpty ? make : model)
        let exposure = first("ExposureTime", "exif:ExposureTime")
        var shutter = ""
        if !exposure.isEmpty {
            if !exposure.contains("/"), let seconds = Double(exposure), seconds > 0, seconds < 1 {
                shutter = "1/\(Int((1 / seconds).rounded()))s"
            } else {
                shutter = exposure + "s"
            }
        }
        let iso = first("ISO", "exif:IsoSpeedRatings")
        let settings = [first("FNumber"), shutter, iso.isEmpty ? "" : "ISO \(iso)", first("FocalLength")]
            .filter { !$0.isEmpty }.joined(separator: " · ")
        var taken = first("DateTimeOriginal", "exif:DateTimeOriginal")
        // A camera's own "2024:05:01 12:30:00" is shown as it is, as on the web: only a real date is rewritten
        if taken.dropFirst(4).first == "-", let date = Dates.parse(taken) {
            taken = date.asMoment
        }
        var place = ""
        if let lat = meta["geo:lat"].flatMap(Double.init), let long = meta["geo:long"].flatMap(Double.init) {
            place = String(format: "%.4f, %.4f", lat, long)
        }
        return [("Format", first("RAW format")), ("Camera", camera), ("Lens", first("Lens")), ("Settings", settings),
                ("Taken", taken), ("GPS", place)]
            .filter { !$0.1.isEmpty }.map { FileFact($0.0, $0.1, to: $0.0 == "GPS" ? map : nil) }
    }
}
