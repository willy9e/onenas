import SwiftUI

// What Search and a file's own page are built from, drawn the way the web app draws its own.

/// The web app's own names for kinds of file and ways to sort (app/web/src/dom.ts), so a filter
/// reads the same on the iPhone as in a browser.
enum SearchWords {
    /// "PDFs", "Images": a kind of file as the web's File type list names it.
    static func kind(_ kind: String) -> String { Kind.name(kind) }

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

    /// An icon for a kind in the File type list. `Kind.icon` knows the everyday ones.
    static func icon(_ kind: String) -> String {
        switch kind {
        case "email": "envelope"
        case "model3d": "cube"
        case "design": "paintbrush"
        case "calendar": "calendar"
        case "contact": "person.crop.circle"
        case "track": "map"
        case "finance": "banknote"
        case "sidecar": "doc.badge.gearshape"
        default: Kind.icon(kind)
        }
    }
}

/// The filters the web's search page has beside File type. The NAS counts the files each value
/// would leave, in the same reply as the kinds.
enum SearchFilter: CaseIterable, Hashable, Sendable {
    case docType, correspondent, category, tag, folder

    /// The web's heading for it.
    var title: String {
        switch self {
        case .docType: "Document type"
        case .correspondent: "From"
        case .category: "Category"
        case .tag: "Tags"
        case .folder: "Folder"
        }
    }

    func value(in query: SearchQuery) -> String {
        switch self {
        case .docType: query.docType
        case .correspondent: query.correspondent
        case .category: query.category
        case .tag: query.tag
        case .folder: query.folder
        }
    }

    /// The values in force. Only tags can be several at once: a file has to carry them all.
    func values(in query: SearchQuery) -> [String] {
        self == .tag ? query.tags : [value(in: query)].filter { !$0.isEmpty }
    }

    /// Takes one value off: that tag, or the filter's only value.
    func remove(_ value: String, from query: inout SearchQuery) {
        if self == .tag { query.tags.removeAll { $0 == value } } else { set("", in: &query) }
    }

    func set(_ value: String, in query: inout SearchQuery) {
        switch self {
        case .docType: query.docType = value
        case .correspondent: query.correspondent = value
        case .category: query.category = value
        case .tag: query.tag = value
        case .folder: query.folder = value
        }
    }

    /// The values there are to pick from, most files first. Folders aren't counted.
    func rows(in facets: Facets) -> [FacetRow] {
        switch self {
        case .docType: facets.docType
        case .correspondent: facets.correspondent
        case .category: facets.category
        case .tag: facets.tag
        case .folder: []
        }
    }

    /// A value in a list of them. Files with no category are "Uncategorized", as on the web.
    func name(_ value: String) -> String {
        self == .category && value == "__none__" ? "Uncategorized" : value
    }

    /// A value on the chip that shows it's in force, in the web's words: "From Acme", "#bills".
    func chip(_ value: String) -> String {
        switch self {
        case .correspondent: "From \(value)"
        case .tag: "#\(value)"
        case .folder: "In \(value)"
        case .docType, .category: name(value)
        }
    }
}

/// The last few searches, kept on this iPhone as the web app keeps them in each browser.
enum RecentSearches {
    /// The web app's own name for the list.
    static let key = "recentSearches"
    /// The web's switch for remembering them. Nothing in the app turns it off yet: it's read so
    /// that a setting only has to write it.
    static let switchKey = "search.history"
    static let most = 10

    /// The list with `words` first, and there once, however they were capitalized before.
    static func adding(_ words: String, to list: [String]) -> [String] {
        Array(([words] + list.filter { $0.caseInsensitiveCompare(words) != .orderedSame }).prefix(most))
    }

    /// The searches kept on this iPhone, newest first. None when remembering them is off.
    static func kept(in defaults: UserDefaults = .standard) -> [String] {
        guard defaults.object(forKey: switchKey) as? Bool ?? true else { return [] }
        return defaults.stringArray(forKey: key) ?? []
    }

    /// Keeps a search, unless remembering them is off, and gives the list as it is now.
    static func keep(_ words: String, in defaults: UserDefaults = .standard) -> [String] {
        guard defaults.object(forKey: switchKey) as? Bool ?? true else { return [] }
        let list = adding(words, to: defaults.stringArray(forKey: key) ?? [])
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

/// Chips one after another, on as many lines as they need: the web's `.chips`.
struct ChipFlow: Layout {
    var spacing: CGFloat = 6
    var lineSpacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let lines = arrange(subviews, in: proposal.width ?? .infinity)
        return CGSize(width: lines.width, height: lines.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        // Wrapped at the width that was offered, as it was measured. Wrapping at the width it then
        // reported (its widest line) can differ by a rounding hair, and move that line's last chip
        // down onto a line nobody left room for.
        for (view, frame) in zip(subviews, arrange(subviews, in: proposal.width ?? .infinity).frames) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: frame.width, height: frame.height))
        }
    }

    private func arrange(_ subviews: Subviews, in width: CGFloat) -> (frames: [CGRect], width: CGFloat, height: CGFloat) {
        var frames: [CGRect] = [], line: [Int] = [], talls: [CGFloat] = [0]
        var x: CGFloat = 0, widest: CGFloat = 0
        for view in subviews {
            var size = view.sizeThatFits(.unspecified)
            // One longer than a whole line is held to the line: its words are cut short, not pushed off the card
            if size.width > width {
                size = view.sizeThatFits(ProposedViewSize(width: width, height: nil))
                size.width = min(size.width, width)
            }
            if x > 0, x + size.width > width {
                x = 0
                talls.append(0)
            }
            frames.append(CGRect(x: x, y: 0, width: size.width, height: size.height))
            line.append(talls.count - 1)
            talls[talls.count - 1] = max(talls[talls.count - 1], size.height)
            x += size.width + spacing
            widest = max(widest, x - spacing)
        }
        // Each line is as tall as its tallest chip, with the others centered on it
        var tops: [CGFloat] = [], top: CGFloat = 0
        for tall in talls {
            tops.append(top)
            top += tall + lineSpacing
        }
        for i in frames.indices {
            frames[i].origin.y = tops[line[i]] + (talls[line[i]] - frames[i].height) / 2
        }
        return (frames, widest, frames.isEmpty ? 0 : top - lineSpacing)
    }
}

/// Something to tap, as a chip: a filter with how many files it would leave, a search made
/// before. One that's in force is filled with the accent, as the web app marks its filters.
struct SearchChip: View {
    var text: String
    var icon: String?
    var count: Int?
    var on = false
    /// A cross after the words: tapping takes it away.
    var removes = false

    var body: some View {
        let theme = Theme.shared
        HStack(spacing: 6) {
            if let icon { Image(systemName: icon).font(.footnote.weight(.semibold)) }
            Text(text)
            // Set apart by its weight alone: fainter, it was too faint to read on the chip's own tint
            if let count { Text(count.formatted()).fontWeight(.regular).monospacedDigit() }
            if removes { Image(systemName: "xmark").font(.caption2.weight(.bold)) }
        }
        .font(.subheadline.weight(.medium))
        .lineLimit(1)
        .padding(.horizontal, 12)
        .frame(minHeight: 34)
        .foregroundStyle(on ? theme.accentInk : theme.accent)
        .background(on ? theme.accent : theme.soft, in: Capsule())
        // Easier to hit than it looks: the gap around a chip takes the tap too, up to the next chip
        .padding(4)
        .contentShape(Rectangle())
        .padding(-4)
    }
}

// MARK: - A file among search results

/// A file among search results, as the web app's list shows one: its name, where it is, what
/// OneNAS made of it, the words that matched, and its details as chips.
struct ResultRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var item: Item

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
                    if let snippet = item.snippet, !snippet.isEmpty {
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
         item.folder.isEmpty ? "Top folder" : item.folder,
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
        ChipFlow {
            if let type = item.docType, !type.isEmpty { OutlineChip(text: type) }
            if let amount = Words.money(item.amount) { OutlineChip(text: amount) }
            if let expires = item.expires { DueChip(expires: expires, daysLeft: Words.daysUntil(expires)) }
            if let category = item.category, !category.isEmpty { CategoryChip(text: category) }
            ForEach(Array((item.tags ?? []).prefix(6)), id: \.self) { Chip(text: $0) }
            if item.locked == true { EditedChip() }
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

/// "edited": the file's details were set by hand, so OneNAS leaves them as they are.
private struct EditedChip: View {
    var body: some View {
        HStack(spacing: 3) {
            Image(systemName: "lock.fill").imageScale(.small)
            Text("edited")
        }
        .font(.caption.weight(.medium))
        .lineLimit(1)
        .padding(.horizontal, 8)
        .padding(.vertical, 2)
        .foregroundStyle(Theme.muted)
        .overlay(Capsule().strokeBorder(Theme.line, style: StrokeStyle(lineWidth: 1, dash: [3, 2])))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Details edited by you")
    }
}

// MARK: - Cards and what goes on them

/// Rows on one card that runs from edge to edge, as Files draws a folder's files.
struct SearchCard<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        VStack(spacing: 0) { content }
            .background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
    }
}

/// What a page says when it has nothing to list: an icon, a few words, and a line under them.
struct SearchEmpty: View {
    var icon: String
    var title: String
    var text: String

    var body: some View {
        VStack(spacing: 10) {
            IconTile(icon: icon, size: 52)
            Text(title).font(.headline).foregroundStyle(Theme.ink)
            Text(text).font(.subheadline).foregroundStyle(Theme.muted).multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: 420)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 28)
        .accessibilityElement(children: .combine)
    }
}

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

    init(_ label: String, _ value: String, trouble: String? = nil) {
        self.label = label
        self.value = value
        self.trouble = trouble
    }
}

/// A line of a file's facts, the web's `.kv` row by row: what it is, quietly, then its value.
struct FileFactRow<Value: View>: View {
    var label: String
    @ViewBuilder var value: Value
    /// The web keeps the names in a column of their own, so the values line up under each other.
    @ScaledMetric(relativeTo: .footnote) private var column: CGFloat = 108

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(label).foregroundStyle(Theme.muted).frame(width: column, alignment: .leading)
            value.foregroundStyle(Theme.ink).frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(.footnote)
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

    /// The camera, lens and settings of a photo that carries them.
    static func camera(_ meta: [String: String]) -> [FileFact] {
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
            taken = date.formatted(date: .abbreviated, time: .shortened)
        }
        var place = ""
        if let lat = meta["geo:lat"].flatMap(Double.init), let long = meta["geo:long"].flatMap(Double.init) {
            place = String(format: "%.4f, %.4f", lat, long)
        }
        return [("Format", first("RAW format")), ("Camera", camera), ("Lens", first("Lens")), ("Settings", settings),
                ("Taken", taken), ("GPS", place)]
            .filter { !$0.1.isEmpty }.map { FileFact($0.0, $0.1) }
    }
}
