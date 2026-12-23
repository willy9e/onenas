import SwiftUI

/// Pictures from the NAS, kept in memory so lists scroll back without asking again.
@MainActor
final class Pictures {
    static let shared = Pictures()
    private let cache = NSCache<NSURL, UIImage>()

    init() { cache.totalCostLimit = 80 << 20 }

    func cached(_ url: URL) -> UIImage? { cache.object(forKey: url as NSURL) }

    /// `oneAtATime` is for thumbnails OneNAS draws from a document. Up to 0.23.4 it draws PDFs with
    /// a library that can't do two at once: asking for two together can stop the whole NAS's web page.
    func image(_ url: URL, from client: OneNASClient, oneAtATime: Bool = false) async -> UIImage? {
        if let hit = cached(url) { return hit }
        guard oneAtATime else { return await fetch(url, from: client) }
        let before = line
        let mine = Task { () -> UIImage? in
            await before?.value
            return await self.fetch(url, from: client)
        }
        line = Task { _ = await mine.value }
        return await mine.value
    }

    private var line: Task<Void, Never>?

    private func fetch(_ url: URL, from client: OneNASClient) async -> UIImage? {
        if let hit = cached(url) { return hit }
        guard let data = try? await client.data(url), let raw = UIImage(data: data) else { return nil }
        let ready = await raw.byPreparingForDisplay() ?? raw
        cache.setObject(ready, forKey: url as NSURL, cost: Int(ready.size.width * ready.size.height * ready.scale * ready.scale * 4))
        return ready
    }

    func clear() { cache.removeAllObjects() }
}

/// A picture from the NAS, or `placeholder` until it arrives (and when there isn't one).
struct RemoteImage<Placeholder: View>: View {
    @Environment(Session.self) private var session
    var url: URL?
    var fill = true
    var oneAtATime = false
    @ViewBuilder var placeholder: () -> Placeholder
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image).resizable().aspectRatio(contentMode: fill ? .fill : .fit)
            } else {
                placeholder()
            }
        }
        .task(id: url) {
            guard let url, let client = session.client else { return image = nil }
            image = Pictures.shared.cached(url)
            if image == nil { image = await Pictures.shared.image(url, from: client, oneAtATime: oneAtATime) }
        }
    }
}

/// A file's small square: its thumbnail when the NAS makes one for that kind, else an icon.
struct ItemThumb: View {
    @Environment(Session.self) private var session
    var item: Item
    var size: CGFloat = 44

    var body: some View {
        RemoteImage(url: url, oneAtATime: Kind.isDrawn(item.kind)) {
            Image(systemName: Kind.icon(item.kind, type: item.type))
                .font(.system(size: size * 0.45))
                .foregroundStyle(Kind.color(item.kind))
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Kind.color(item.kind).opacity(0.12))
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: size * 0.18, style: .continuous).strokeBorder(.quaternary))
        .accessibilityHidden(true)
    }

    private var url: URL? {
        guard item.locked != true, let ext = item.ext?.lowercased(), let client = session.client,
              item.hasThumb == true || session.config?.thumbExts.contains(ext) == true else { return nil }
        return client.thumbURL(item.id)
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

    static func color(_ kind: String?) -> Color {
        switch kind {
        case "image": .teal
        case "video": .pink
        case "audio": .orange
        case "archive": .brown
        default: .accentColor
        }
    }

    static func name(_ kind: String) -> String {
        switch kind {
        case "image": "Pictures"
        case "video": "Videos"
        case "audio": "Music"
        case "document": "Documents"
        case "pdf": "PDFs"
        case "text": "Text"
        case "archive": "Archives"
        case "ebook": "Books"
        case "spreadsheet": "Spreadsheets"
        case "presentation": "Slides"
        case "code": "Code"
        default: kind.prefix(1).uppercased() + kind.dropFirst()
        }
    }
}

enum Words {
    static func size(_ bytes: Int64?) -> String? {
        bytes.map { $0.formatted(.byteCount(style: .file)) }
    }

    static func day(_ date: Date?) -> String? {
        guard let date else { return nil }
        if Calendar.current.isDateInToday(date) { return "Today" }
        if Calendar.current.isDateInYesterday(date) { return "Yesterday" }
        let sameYear = Calendar.current.isDate(date, equalTo: .now, toGranularity: .year)
        return date.formatted(sameYear ? .dateTime.month(.abbreviated).day() : .dateTime.month(.abbreviated).day().year())
    }

    static func money(_ amount: Double?) -> String? {
        amount.map { $0.formatted(.number.precision(.fractionLength(2))) }
    }
}

/// A file in a list.
struct ItemRow: View {
    var item: Item
    /// Show which folder it's in (search results and Recent), not its size.
    var showsFolder = false

    var body: some View {
        HStack(spacing: 12) {
            ItemThumb(item: item)
            VStack(alignment: .leading, spacing: 2) {
                Text(item.displayName).lineLimit(2)
                Text(detail).font(.footnote).foregroundStyle(.secondary).lineLimit(1)
            }
            if item.locked == true {
                Spacer(minLength: 0)
                Image(systemName: "lock.fill").foregroundStyle(.secondary).accessibilityLabel("Locked")
            }
        }
    }

    private var detail: String {
        let where_ = showsFolder ? (item.folder.isEmpty ? "Top folder" : item.folder) : nil
        return [where_, Words.day(item.mtime), showsFolder ? nil : Words.size(item.size)].compactMap { $0 }.joined(separator: " · ")
    }
}
