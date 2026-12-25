import Foundation

// Photos' corner of the API: what an account has chosen for the page, the timeline asked for the
// way those choices say, and the little that Photos changes on the NAS.

/// One of an account's interface options, as /api/config sends them under "ui": a yes or no, a
/// number, some words, a list, or named values. Reading one never fails: an option this app has
/// never heard of, in a shape it didn't expect, must not be what stops the app signing in.
enum PrefValue: Codable, Sendable, Hashable {
    case flag(Bool)
    case number(Double)
    case text(String)
    case list([PrefValue])
    case named([String: PrefValue])
    case nothing

    init(from decoder: Decoder) throws {
        guard let c = try? decoder.singleValueContainer() else {
            self = .nothing
            return
        }
        if c.decodeNil() { self = .nothing }
        else if let v = try? c.decode(Bool.self) { self = .flag(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .text(v) }
        else if let v = try? c.decode([PrefValue].self) { self = .list(v) }
        else if let v = try? c.decode([String: PrefValue].self) { self = .named(v) }
        else { self = .nothing }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .flag(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .text(let v): try c.encode(v)
        case .list(let v): try c.encode(v)
        case .named(let v): try c.encode(v)
        case .nothing: try c.encodeNil()
        }
    }

    var text: String? {
        if case .text(let v) = self { return v }
        return nil
    }

    var flag: Bool? {
        if case .flag(let v) = self { return v }
        return nil
    }

    /// The words in a list, leaving out anything in it that isn't words.
    var words: [String] {
        if case .list(let v) = self { return v.compactMap(\.text) }
        return []
    }

    /// Words or a number, as words: what a camera wrote into a picture comes as either.
    var shown: String? {
        switch self {
        case .text(let v): return v
        case .number(let v): return v == v.rounded() && abs(v) < 1e15 ? String(Int(v)) : String(v)
        default: return nil
        }
    }
}

/// What an account wants done with pictures the NAS found nudity or sex in (prefs.py's
/// photos.sensitive). The NAS itself only sees to `hide`; showing and blurring are up to whoever
/// draws the picture.
enum SensitiveMode: String, Sendable, CaseIterable, Identifiable {
    case show, blur, hide

    var id: String { rawValue }

    /// The web's words for each, in Photos' options.
    var title: String {
        switch self {
        case .show: "Show them"
        case .blur: "Blur them until tapped"
        case .hide: "Hide them everywhere"
        }
    }

    /// Whether a picture is drawn blurred: the one rule for it, wherever the app draws one. `sensitive`
    /// is the NAS's mark, and `tapped` that somebody has just asked to see this one. An account that
    /// hides them is sent none, but the choice can be made (by the owner too) while the app has some
    /// on the screen: those stay blurred, whatever is tapped, until they've gone.
    func veils(_ sensitive: Bool?, tapped: Bool = false) -> Bool {
        guard sensitive == true else { return false }
        return switch self {
        case .show: false
        case .blur: !tapped
        case .hide: true
        }
    }

    /// Whether a picture the app has already goes from its lists, without waiting for the NAS to send
    /// them anew without it.
    func leavesOut(_ sensitive: Bool?) -> Bool { self == .hide && sensitive == true }
}

extension ServerConfig {
    /// One of this account's options, by the web's name for it ("photos.group").
    func option(_ key: String) -> PrefValue? { ui?[key] }

    /// The web blurs unless told otherwise, so a NAS that names no choice gets the blur as well.
    var sensitiveMode: SensitiveMode { SensitiveMode(rawValue: option("photos.sensitive")?.text ?? "") ?? .blur }

    /// The owner chose for this account, and the NAS won't take another choice from it.
    var sensitiveIsLocked: Bool { uiLocked?["photos.sensitive"]?.text?.isEmpty == false }

    /// "both" (Immich, or the NAS's folders without it), "immich" or "nas".
    var photoSource: String { option("photos.source")?.text ?? "both" }

    var showsScreenshots: Bool { option("photos.screenshots")?.flag ?? true }

    /// Whether a Live Photo is marked as one, and its motion offered.
    var showsLivePhotos: Bool { option("photos.live")?.flag ?? true }

    /// Folders this account keeps out of Photos.
    var photoExclusions: [String] { option("photos.exclude")?.words ?? [] }
}

/// What Photos asks for its timeline with, as this account's options have it. Home's recent photos
/// are asked for with the same.
struct PhotoFeed: Hashable, Sendable {
    /// From the NAS's own folders, and not from Immich.
    var nas: Bool
    /// Where the pictures are to come from: "both" (Immich, or the NAS's folders without it), "immich" or "nas".
    var source: String
    /// There's an Immich to ask.
    var immich: Bool
    /// The web's: "photos", "videos", or "" for both.
    var kind: String
    var screenshots: Bool
    var exclude: [String]
    var hide: Bool

    init(_ config: ServerConfig?, kind: String = "") {
        source = config?.photoSource ?? "both"
        immich = config?.immich == true
        // The web's rule: the NAS's own folders when asked for, or when there's no Immich to ask
        nas = source == "nas" || (source == "both" && !immich)
        self.kind = kind
        screenshots = config?.showsScreenshots ?? true
        exclude = config?.photoExclusions ?? []
        hide = config?.sensitiveMode == .hide
    }
}

/// What the NAS's own picture search found, best match first. `on` is false until the owner has
/// turned that search on and the NAS has fetched what it needs for it.
struct PictureHits: Codable, Sendable {
    var on: Bool
    var items: [Item]
}

/// How far the NAS is with searching its own pictures by what's in them. Its owner turns that on, and
/// the NAS first fetches what it needs for it.
struct PictureSearchState: Decodable, Sendable, Equatable {
    var on: Bool
    var ready: Bool
    var downloading: Bool
    var percent: Int?
    var error: String?
    /// Pictures it hasn't looked at yet.
    var left: Int?
    /// How much there is to fetch.
    var bytes: Int64?

    /// Pictures can be searched by what's in them, as far as it has got.
    var works: Bool { on && ready }
}

/// The part of a file's own page that Photos reads: whether it's marked sensitive, and what the
/// camera wrote into it.
struct PhotoFacts: Decodable, Sendable {
    var sensitive: Bool?
    var meta: [String: PrefValue]?
    /// A Live Photo on the NAS: the number of the short video of the same name beside it.
    var liveId: Int?
    /// Where it is, and the day its file has: for a photo that came without them.
    var path: String?
    var mtime: Date?

    /// The first of these the picture has, as the web's file panel looks them up.
    private func first(_ keys: String...) -> String {
        for key in keys {
            if let v = meta?[key]?.shown, !v.isEmpty, v != "0" { return v }
        }
        return ""
    }

    /// When it was taken, by the clock of the camera. The day its file has can be the one it came to the NAS on.
    var taken: Date? {
        // Some write it as the camera does, "2024:05:01 12:30:00"
        let said = first("DateTimeOriginal", "exif:DateTimeOriginal")
        return Dates.parse(said.prefix(10).replacing(":", with: "-") + String(said.dropFirst(10)))
    }

    /// The camera's maker and model, without the maker twice ("Canon Canon EOS R6").
    var camera: String {
        let make = first("Make", "tiff:Make", "exif:Make"), model = first("Model", "tiff:Model", "exif:Model")
        let brand = make.lowercased().split(separator: " ").first.map(String.init) ?? ""
        if !model.isEmpty, !make.isEmpty, !model.lowercased().hasPrefix(brand) { return "\(make) \(model)" }
        return model.isEmpty ? make : model
    }

    var lens: String { first("Lens") }

    /// Opening, shutter, sensitivity and length of lens, as far as the picture says.
    var settings: String {
        let exposure = first("ExposureTime", "exif:ExposureTime"), iso = first("ISO", "exif:IsoSpeedRatings")
        var shutter = ""
        if !exposure.isEmpty {
            // A camera writes a fast shutter as a fraction of a second, or as the decimal it comes to
            if !exposure.contains("/"), let seconds = Double(exposure), seconds > 0, seconds < 1 {
                shutter = "1/\(Int((1 / seconds).rounded()))s"
            } else {
                shutter = exposure + "s"
            }
        }
        return [first("FNumber"), shutter, iso.isEmpty ? "" : "ISO \(iso)", first("FocalLength")].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// A RAW file's kind ("Canon CR3").
    var format: String { first("RAW format") }

    /// Where it was taken, to four places, as the web writes it.
    var place: String {
        guard let lat = Double(first("geo:lat")), let long = Double(first("geo:long")) else { return "" }
        return String(format: "%.4f, %.4f", lat, long)
    }
}

extension OneNASClient {
    /// Immich's timeline a page at a time. `kind` is the web's: "photos", "videos", or "" for both.
    func photoTimeline(page: Int, kind: String) async throws -> PhotoPage {
        try await get("/api/photos/timeline", Self.asking(["page": String(page)], kind: kind), within: Self.immichToo)
    }

    func photoSearch(_ text: String, kind: String) async throws -> PhotoSearch {
        try await get("/api/photos", Self.asking(["q": text], kind: kind), within: Self.immichToo)
    }

    /// The NAS gives Immich half a minute, and may ask it twice.
    private static let immichToo: TimeInterval = 75

    /// The NAS's own pictures a page at a time, leaving out screenshots and whole folders when the
    /// account's options say to.
    func nasPhotos(page: Int, kind: String, screenshots: Bool, exclude: [String]) async throws -> NasPhotos {
        var params = Self.asking(["page": String(page), "screenshots": screenshots ? "1" : "0"], kind: kind)
        if !exclude.isEmpty { params["exclude"] = exclude.joined(separator: ",") }
        return try await get("/api/photos/nas", params)
    }

    /// The NAS's own pictures by what's in them ("dog on the beach").
    func pictureSearch(_ text: String, kind: String, limit: Int = 200) async throws -> PictureHits {
        try await get("/api/pictures/search", Self.asking(["q": text, "limit": String(limit)], kind: kind))
    }

    func pictureSearchState() async throws -> PictureSearchState { try await get("/api/pictures") }

    /// Turns that search on. The NAS answers at once and fetches what it needs for it afterwards.
    func turnOnPictureSearch() async throws { try await act("/api/pictures/setup") }

    private static func asking(_ params: [String: String], kind: String) -> [String: String] {
        var out = params
        if !kind.isEmpty { out["kind"] = kind }
        return out
    }

    /// A picture from Immich. For a video Immich has no picture of, saying it's a video has the NAS
    /// take a frame from the video itself.
    func immichThumbURL(_ id: String, preview: Bool, video: Bool) -> URL {
        var params = ["size": preview ? "preview" : "thumbnail"]
        if video { params["kind"] = "video" }
        return url("/api/immich/thumb/\(id)", params)
    }

    /// A picture in an album someone else shared. The album is the permission, so it's asked for
    /// through the album: the file itself may be in a folder this account can't open.
    func albumThumbURL(_ album: Int, item: Int, large: Bool = false) -> URL {
        url("/api/albums/\(album)/thumb/\(item)", large ? ["size": "large"] : [:])
    }

    /// The whole file, by the same permission.
    func albumFileURL(_ album: Int, item: Int) -> URL { url("/api/albums/\(album)/file/\(item)") }

    /// Asks whether that can be had, before a player is given the address. One byte of it will do.
    func checkAlbumFile(_ album: Int, item: Int) async throws {
        var req = authorized(albumFileURL(album, item: item))
        req.setValue("bytes=0-0", forHTTPHeaderField: "Range")
        let (data, http) = try await read(req)
        if http.statusCode == 416 { return }        // an empty one has no first byte, and is there all the same
        do {
            try Self.check(http, data)
        } catch APIError.notFound {
            // Taken out of the album, or gone from the NAS. Its own words for both are "not found".
            throw APIError.notFound("That file isn't there any more.")
        }
    }

    /// What the camera wrote into a file on the NAS, and whether it's marked sensitive.
    func photoFacts(_ id: Int) async throws -> PhotoFacts { try await get("/api/items/\(id)") }

    /// Whether a file in an album is a picture the NAS marked sensitive: for the cover of an album, when the
    /// list of albums doesn't say (`FileAlbum.coverSensitive`). Nil when the NAS wouldn't say either.
    func isSensitive(item id: Int, in album: Int, mine: Bool) async -> Bool? {
        // The file answers for itself, when it's this account's to ask about
        if let facts = try? await photoFacts(id) { return facts.sensitive == true }
        // In an album someone else shared it may not be. The album answers for what's in it.
        if !mine, let page = try? await photoAlbum(album), let item = page.items.first(where: { $0.id == id }) {
            return item.sensitive == true
        }
        return nil
    }

    /// Says a picture on the NAS is sensitive, or isn't. A person's say wins over the NAS's own
    /// guess from then on. For the owner and editors.
    func markSensitive(item id: Int, on: Bool) async throws {
        try await act("/api/items/\(id)/sensitive", ["on": .b(on)])
    }

    /// The same for a picture in Immich.
    func markSensitive(asset id: String, on: Bool) async throws {
        try await act("/api/immich/asset/\(id)/sensitive", ["on": .b(on)])
    }
}
