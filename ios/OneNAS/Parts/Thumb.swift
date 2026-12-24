import SwiftUI

/// Pictures from the NAS, kept in memory so lists scroll back without asking again.
@MainActor
final class Pictures {
    static let shared = Pictures()
    private let cache = NSCache<NSURL, UIImage>()
    /// How often it has been emptied: a picture asked for before that isn't kept after it.
    private var emptied = 0
    private var hiding = false

    init() { cache.totalCostLimit = 80 << 20 }

    func cached(_ url: URL) -> UIImage? { cache.object(forKey: url as NSURL) }

    /// Once this account hides sensitive pictures, the NAS doesn't send them any more. Any that came
    /// before may be one, and not every page is told which are: so none of those is kept.
    func follow(hiding: Bool) {
        if hiding, !self.hiding { clear() }
        self.hiding = hiding
    }

    /// `oneAtATime` is for thumbnails OneNAS draws from a document. Up to 0.23.4 it draws PDFs with
    /// a library that can't do two at once: asking for two together can stop the whole NAS's web page.
    func image(_ url: URL, from client: OneNASClient, oneAtATime: Bool = false) async -> UIImage? {
        if let hit = cached(url) { return hit }
        guard oneAtATime else { return await fetch(url, from: client) }
        let before = line
        // A cover scrolled past while it waited in line isn't asked for, so what's on the screen has
        // its turn. One that was asked for runs its course: the NAS draws on, whoever still listens.
        let gone = Locked(false)
        let mine = Task { () -> UIImage? in
            await before?.value
            return gone.value ? nil : await self.fetch(url, from: client)
        }
        line = Task { _ = await mine.value }
        return await withTaskCancellationHandler { await mine.value } onCancel: { gone.value = true }
    }

    private var line: Task<Void, Never>?

    private func fetch(_ url: URL, from client: OneNASClient) async -> UIImage? {
        if let hit = cached(url) { return hit }
        let round = emptied
        guard let data = try? await client.data(url), let raw = UIImage(data: data) else { return nil }
        let ready = await raw.byPreparingForDisplay() ?? raw
        if round == emptied {
            cache.setObject(ready, forKey: url as NSURL, cost: Int(ready.size.width * ready.size.height * ready.scale * ready.scale * 4))
        }
        return ready
    }

    func clear() {
        cache.removeAllObjects()
        emptied += 1
    }
}

/// A picture from the NAS, or `placeholder` until it arrives (and when there isn't one).
struct RemoteImage<Placeholder: View>: View {
    @Environment(Session.self) private var session
    var url: URL?
    var fill = true
    var oneAtATime = false
    /// A drawing of a document's page: shown whole, as a sheet of paper lying on a tile.
    var paper = false
    /// Set when the NAS was asked and had no picture to give, so the placeholder can say more
    /// than "on its way".
    var missed: Binding<Bool>?
    @ViewBuilder var placeholder: () -> Placeholder
    @State private var image: UIImage?
    /// What was last asked for.
    @State private var asked: Asking?

    /// One that didn't come is asked for again once the NAS is back, and every one when this account
    /// comes to hide sensitive pictures or to see them again: the NAS then sends others.
    private struct Asking: Equatable {
        var url: URL?
        var round: Int
        var hides: Bool
    }

    private var asking: Asking { Asking(url: url, round: session.returns, hides: session.config?.sensitiveMode == .hide) }

    var body: some View {
        ZStack {
            if let image, paper {
                Theme.field
                Image(uiImage: image).resizable().aspectRatio(contentMode: .fit)
                    .clipShape(RoundedRectangle(cornerRadius: 2, style: .continuous))
                    .shadow(color: .black.opacity(0.35), radius: 1.5, y: 1)
                    .scaleEffect(0.8)
            } else if let image {
                Image(uiImage: image).resizable().aspectRatio(contentMode: fill ? .fill : .fit)
            } else {
                placeholder()
            }
        }
        .task(id: asking) {
            let now = asking, before = asked
            asked = now
            // The NAS is back, and this one wasn't missing
            if image != nil, let before, before.url == url, before.hides == now.hides, before.round != now.round { return }
            Pictures.shared.follow(hiding: now.hides)
            missed?.wrappedValue = false
            guard let url, let client = session.client else { return image = nil }
            image = Pictures.shared.cached(url)
            if image == nil {
                let got = await Pictures.shared.image(url, from: client, oneAtATime: oneAtATime)
                // Scrolled away before it answered isn't "no picture": that row asks again. And where
                // another picture is wanted by now, this isn't put over that one.
                guard !Task.isCancelled else { return }
                image = got
                if got == nil { missed?.wrappedValue = true }
            }
        }
    }
}

/// A file's square: its picture, its first page as a sheet of paper, or an icon for its kind.
struct ItemThumb: View {
    @Environment(Session.self) private var session
    var item: Item
    /// The square's side. Nil takes the width it's given (grids).
    var size: CGFloat? = 44
    /// The NAS was asked for a picture and had none: a song with no cover, a document it can't draw.
    @State private var missed = false

    var body: some View {
        let drawn = Kind.isDrawn(item.kind)
        let corner = min(14, (size ?? 78) * 0.18)
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                RemoteImage(url: url, oneAtATime: drawn, paper: drawn, missed: $missed) {
                    // As the web app marks a file it has no picture of: its ending, in the accent.
                    // A picture that's on its way gets the bare tile.
                    Text(url == nil || missed ? Self.badge(for: item) : "")
                        .font(.system(size: max(9, (size ?? 78) * 0.23), weight: .bold))
                        .tracking(0.3)
                        .lineLimit(1)
                        .minimumScaleFactor(0.6)
                        .foregroundStyle(Theme.shared.accent)
                        .padding(.horizontal, 3)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(Theme.shared.chip)
                }
                // Nudity the NAS found is blurred in lists, as the web app blurs it until it's opened:
                // its blur and its washed-out colors, opaque so the edges don't fade into the tile.
                .blur(radius: hides ? min(22, max(10, (size ?? 100) * 0.22)) : 0, opaque: hides)
                .saturation(hides ? 0.6 : 1)
            }
            .overlay {
                if hides { Image(systemName: "eye.slash.fill").font(.system(size: (size ?? 78) * 0.3)).foregroundStyle(.white.opacity(0.9)) }
            }
            .overlay(alignment: .bottomLeading) {
                if item.kind == "video", size == nil || (size ?? 0) >= 60 {
                    Image(systemName: "play.fill").font(.caption2).foregroundStyle(.white).padding(5)
                        .background(.black.opacity(0.55), in: Circle()).padding(6)
                }
            }
            .frame(width: size, height: size)
            .clipShape(RoundedRectangle(cornerRadius: corner, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: corner, style: .continuous).strokeBorder(Theme.line.opacity(0.8)))
            .accessibilityHidden(true)
    }

    /// Whether it's drawn blurred, as this account chose in Photos' options (the same on the web).
    private var hides: Bool { url != nil && (session.config?.sensitiveMode ?? .blur).veils(item.sensitive) }

    /// "PDF", "DOCX": a file's ending without its dot, else its kind, in at most five capitals.
    nonisolated static func badge(for item: Item) -> String {
        let name = item.type.isEmpty ? (item.kind ?? "") : item.type
        return String((name.isEmpty ? "file" : name).prefix(5)).uppercased()
    }

    private var url: URL? {
        guard let ext = item.ext?.lowercased(), let client = session.client,
              item.hasThumb == true || session.config?.thumbExts.contains(ext) == true else { return nil }
        // The NAS's small picture (400 pixels) for every tile and row, as the web app uses: its large
        // one is 1600, sixteen times the memory, and is for looking at one file.
        return client.thumbURL(item.id, changed: item.mtime)
    }
}

/// How each kind of file looks.
enum Kind {
    static func icon(_ kind: String?, type: String = "") -> String {
        switch kind {
        case "image": "photo"
        case "pdf": "doc.richtext"
        case "video": "film"
        case "audio": "music.note"
        case "archive": "archivebox"
        case "ebook": "book"
        case "code": "chevron.left.forwardslash.chevron.right"
        case "spreadsheet": "tablecells"
        case "presentation": "rectangle.on.rectangle"
        case "email": "envelope"
        case "model3d": "cube"
        case "design": "paintbrush"
        case "calendar": "calendar"
        case "contact": "person.crop.circle"
        case "track": "map"
        case "finance": "banknote"
        case "sidecar": "doc.badge.gearshape"
        default:
            switch type {
            case "pdf": "doc.richtext"
            case "csv", "xlsx", "xls", "numbers": "tablecells"
            case "zip", "tar", "gz", "7z", "rar": "archivebox"
            case "epub", "mobi": "book"
            default: "doc.text"
            }
        }
    }

    /// True when the thumbnail is a drawing of a document's first page, not a smaller picture.
    static func isDrawn(_ kind: String?) -> Bool {
        !["image", "video", "audio"].contains(kind ?? "")
    }

    /// The web app's own name for a kind of file (KIND_LABEL in app/web/src/dom.ts), so a filter
    /// or a count reads the same on the iPhone as in a browser: "PDFs", "Code & config". A kind
    /// the web has no name for is written as the NAS sends it, there and here.
    static func name(_ kind: String) -> String {
        switch kind {
        case "image": "Images"
        case "video": "Videos"
        case "audio": "Audio"
        case "pdf": "PDFs"
        case "document": "Documents"
        case "spreadsheet": "Spreadsheets"
        case "presentation": "Presentations"
        case "archive": "Archives"
        case "code": "Code & config"
        case "email": "Email"
        case "model3d": "3D & CAD"
        case "design": "Design files"
        case "ebook": "E-books"
        case "calendar": "Calendars"
        case "contact": "Contacts"
        case "track": "GPS tracks"
        case "finance": "Bank exports"
        case "sidecar": "Photo sidecars"
        case "other": "Other"
        default: kind
        }
    }
}

enum Words {
    /// The same words with their spaces unbreakable, so a line that wraps never leaves a number at
    /// the end of one line and its unit at the start of the next.
    static func unbroken(_ words: String) -> String { words.replacingOccurrences(of: " ", with: "\u{00A0}") }

    /// A size the way the web app writes it, so a file or a disk reads the same in both: in steps
    /// of 1024, one decimal from KB up.
    static func size(_ bytes: Int64?) -> String? {
        guard let bytes else { return nil }
        let units = ["B", "KB", "MB", "GB", "TB"]
        var amount = Double(max(0, bytes)), unit = 0
        while amount >= 1024, unit < units.count - 1 {
            amount /= 1024
            unit += 1
        }
        guard unit > 0 else { return unbroken("\(Int(amount)) B") }
        // A half goes up, as the web's toFixed sends it: 1,280 bytes is "1.3 KB" in both
        let tenths = Int((amount * 10).rounded())
        return unbroken("\(tenths / 10).\(tenths % 10) " + units[unit])
    }

    static func day(_ date: Date?) -> String? {
        guard let date else { return nil }
        if Calendar.current.isDateInToday(date) { return "Today" }
        if Calendar.current.isDateInYesterday(date) { return "Yesterday" }
        let sameYear = Calendar.current.isDate(date, equalTo: .now, toGranularity: .year)
        return unbroken(date.formatted(sameYear ? .dateTime.month(.abbreviated).day() : .dateTime.month(.abbreviated).day().year()))
    }

    /// Whole days from today to a date; negative once it's past.
    static func daysUntil(_ date: Date, from now: Date = .now, calendar: Calendar = .current) -> Int {
        calendar.dateComponents([.day], from: calendar.startOfDay(for: now), to: calendar.startOfDay(for: date)).day ?? 0
    }

    /// "1 h 47 min", "47 min": how long a film or a book runs, cut to the minute as the web app
    /// cuts it. Anything under a minute is a minute: "0 min" tells nobody anything.
    static func length(_ seconds: Double?) -> String? {
        guard let seconds, seconds.isFinite, seconds > 0 else { return nil }
        let whole = Int(min(seconds, 8_640_000).rounded())
        let hours = whole / 3600, minutes = whole / 60 % 60
        return hours > 0 ? "\(hours) h \(minutes) min" : "\(max(1, minutes)) min"
    }

    /// An amount as money: in the currency this account chose on the NAS (the web's Options,
    /// "Currency"), written the way this iPhone writes money, as the web writes it the browser's
    /// way. "$1,234.50", "1.234,50 €".
    @MainActor static func money(_ amount: Double?) -> String? {
        money(amount, in: Formats.shared.currency)
    }

    static func money(_ amount: Double?, in currency: String) -> String? {
        amount.map { $0.formatted(.currency(code: currency)) }
    }
}

/// How this account wants things written, as it chose in the web app's Options and as the NAS
/// sends it with everything else it knows about the account (the web keeps the same in dom.ts).
@MainActor @Observable
final class Formats {
    static let shared = Formats()

    /// Three letters, as the NAS keeps them: "USD", "EUR". US dollars until the NAS says, as on the web.
    private(set) var currency = "USD"

    func follow(_ config: ServerConfig?) {
        let next = Self.currency(from: config?.option("ui.currency")?.text)
        if next != currency { currency = next }
    }

    /// The NAS only keeps three letters, but an older one, or none, says nothing.
    nonisolated static func currency(from code: String?) -> String {
        let code = (code ?? "").trimmingCharacters(in: .whitespaces).uppercased()
        return code.count == 3 && code.allSatisfy(\.isLetter) ? code : "USD"
    }
}

/// A file in a list.
struct ItemRow: View {
    var item: Item
    /// Show which folder it's in (search results and Recent), not its size.
    var showsFolder = false
    /// What OneNAS read in it, as the web app's rows show: the kind of document, an amount, a date coming up.
    var chips = false

    var body: some View {
        let compact = Prefs.shared.compact
        HStack(spacing: 12) {
            ItemThumb(item: item, size: compact ? 38 : 48)
            VStack(alignment: .leading, spacing: 2) {
                Text(item.displayName).foregroundStyle(Theme.ink).lineLimit(compact ? 1 : 2)
                Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
                if chips, !compact, hasChips {
                    Flow(spacing: 6, lineSpacing: 5) {
                        if let type = item.docType, !type.isEmpty { OutlineChip(text: type) }
                        if let amount = Words.money(item.amount) { OutlineChip(text: amount) }
                        if let expires = item.expires { DueChip(expires: expires, daysLeft: Words.daysUntil(expires)) }
                    }
                    .padding(.top, 3)
                }
            }
            // The line under a row starts at its name, whatever else is said below that
            .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
        }
    }

    private var hasChips: Bool {
        item.docType?.isEmpty == false || item.amount != nil || item.expires != nil
    }

    private var detail: String {
        [showsFolder ? Upkeep.place(item.folder) : nil, Words.day(item.mtime), showsFolder ? nil : Words.size(item.size)]
            .compactMap { $0 }.joined(separator: " · ")
    }
}

/// A file in a grid: its picture large, its name under it.
struct ItemTile: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var item: Item

    var body: some View {
        // Few letters of very large type fit across a tile, and there's room under it
        let large = typeSize.isAccessibilitySize
        VStack(alignment: .leading, spacing: 6) {
            ItemThumb(item: item, size: nil)
            Text(item.displayName).font(.caption).foregroundStyle(Theme.ink).lineLimit(large ? 3 : 2).multilineTextAlignment(.leading)
            Text([item.type.isEmpty ? nil : item.type.uppercased(), Words.size(item.size)].compactMap { $0 }.joined(separator: " · "))
                .font(.caption2).foregroundStyle(Theme.muted).lineLimit(large ? 2 : 1)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}
