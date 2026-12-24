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
        meta = ((try? c.decode([String: Loose].self, forKey: .meta)) ?? [:]).compactMapValues(\.text)
    }

    private enum Keys: String, CodingKey {
        case textLen, copies, suggestion, versions, damaged, error, ocrSource, ocrState, ocrError, conversion, meta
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
