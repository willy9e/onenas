import Foundation

// What OneNAS sends back, as the app reads it. The full shapes are in app/onenas/schemas.py.
// Nearly everything is optional: lists send some of a file's fields, and an older or newer
// OneNAS may leave one out or add one.

struct Health: Codable, Sendable, Equatable {
    var ok: Bool
    var version: String
}

struct AuthState: Codable, Sendable, Equatable {
    var needsPassword: Bool
    var signedIn: Bool?
    var minLength: Int?
    var accounts: Bool?
    var passkeys: Bool?
}

struct Me: Codable, Sendable, Equatable {
    var name: String
    var role: String
    var owner: Bool
    var home: String?
    var folders: [String]?

    /// Kept to some folders: the NAS answers such an account only about its files, albums and the library.
    var isLimited: Bool { !owner && !(folders ?? []).isEmpty }
    /// May change files: the owner, and an account made an editor that isn't kept to some folders.
    var canEdit: Bool { owner || (role == "editor" && !isLimited) }
}

struct ServerConfig: Codable, Sendable {
    var version: String
    var me: Me
    var immich: Bool
    var inbox: String
    var categories: [String]
    var thumbExts: [String]
    var docTypes: [String]?
    /// The same types under headings. A NAS from before there were so many sends none.
    var docTypeGroups: [DocTypeGroup]?
    var setupDone: Bool?
    /// This account's interface options (prefs.py), under the web's names for them:
    /// "photos.sensitive", "photos.group"… An older NAS sends none.
    var ui: [String: PrefValue]?
    /// The ones the owner chose for this account, which it can't change.
    var uiLocked: [String: PrefValue]?
    /// A newer OneNAS is out, and which: "v0.24.0".
    var updateAvailable: Bool?
    var updateLatest: String?
    /// The NAS can search its own pictures by what's in them.
    var pictures: Bool?
    /// How the owner has photos and videos shown: "separate" (a tab each) or "together" (one tab with both).
    var mediaTabs: String?
    /// The owner can take these two out of the menu (Settings, Rules).
    var musicMenu: Bool?
    var libraryMenu: Bool?
    /// The add-ons that are on. A NAS from before there were add-ons names none.
    var addons: [AddonOn]?
    /// The other drives in the NAS, by the names of their folders at the top.
    var drives: [String]?

    struct DocTypeGroup: Codable, Sendable, Hashable {
        var label: String
        var types: [String]
    }

    struct AddonOn: Codable, Sendable, Hashable {
        var id: String
        var name: String?
    }

    /// Whether an add-on is on. A NAS from before there were add-ons had what's in them built in.
    func has(addon id: String) -> Bool { addons?.contains { $0.id == id } ?? true }

    /// Up to 0.23.17 the NAS counts the files in other people's own folders among those that wait for this account,
    /// and "all of them" takes those along. Only its list leaves them out.
    var countsOthersFiles: Bool { !me.owner && !isAtLeast("0.23.18") }

    /// Whether the NAS runs this OneNAS or a later one ("0.23.18"). One whose version isn't a number (made
    /// from the source by hand) is taken for the newest.
    func isAtLeast(_ wanted: String) -> Bool {
        func parts(_ text: String) -> [Int]? {
            let all = text.drop { $0 == "v" }.prefix { $0.isNumber || $0 == "." }.split(separator: ".").map { Int($0) }
            return all.isEmpty || all.contains(nil) ? nil : all.compactMap { $0 }
        }
        guard let mine = parts(version), let other = parts(wanted) else { return true }
        return !mine.lexicographicallyPrecedes(other)
    }
}

struct Item: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var path: String
    var name: String
    /// With its dot, as OneNAS sends it: ".pdf"
    var ext: String?
    var kind: String?
    var size: Int64?
    var mtime: Date?
    var title: String?
    var summary: String?
    var category: String?
    var tags: [String]?
    var status: String?
    var locked: Bool?
    var docType: String?
    var correspondent: String?
    var amount: Double?
    var docDate: Date?
    var expires: Date?
    var sensitive: Bool?
    var snippet: String?
    var mime: String?
    var textPreview: String?
    var hasThumb: Bool?
    var liveId: Int?
    // music and video
    var artist: String?
    var album: String?
    var trackArtist: String?
    var track: String?
    var length: String?
    var year: TextOrNumber?
    var genre: String?
    var duration: Double?

    /// The folder the file is in ("" at the top).
    var folder: String { path.contains("/") ? String(path[..<path.lastIndex(of: "/")!]) : "" }
    var displayName: String { title?.isEmpty == false ? title! : name }
    /// The ending without its dot, in small letters: "pdf"
    var type: String { (ext ?? "").lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ".")) }
}

/// A value OneNAS sends as text from one place and a number from another (a song's year).
struct TextOrNumber: Codable, Sendable, Hashable, CustomStringConvertible {
    var description: String

    init(_ text: String) { description = text }

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if let n = try? c.decode(Int.self) { description = String(n) }
        else if let d = try? c.decode(Double.self) { description = String(d) }
        else { description = try c.decode(String.self) }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        try c.encode(description)
    }
}

/// A dated thing in Coming up. One from an add-on isn't a file, so it has no id.
struct Due: Codable, Sendable, Hashable {
    var id: Int?
    var name: String
    var path: String
    var title: String?
    var expires: Date
    var source: String
    var what: String
    var label: String
    var daysLeft: Int
    var warnDays: Int?
    var kind: String?
    var ext: String?
    var amount: Double?
    var link: String?
    var icon: String?
    /// The file is marked sensitive. Nil when it isn't, and from an older NAS, which doesn't say.
    var sensitive: Bool?
}

struct SearchResult: Codable, Sendable {
    var results: [Item]
    var total: Int
    var note: String?
    var corrected: String?
    var original: String?
}

struct FacetRow: Codable, Sendable, Hashable {
    var v: String
    var n: Int
}

struct YearRow: Codable, Sendable, Hashable {
    var v: Int
    var n: Int
}

struct Facets: Codable, Sendable {
    var kind: [FacetRow]
    var category: [FacetRow]
    var docType: [FacetRow]
    var correspondent: [FacetRow]
    var tag: [FacetRow]
    var year: [YearRow]
}

struct SuggestFolder: Codable, Sendable, Hashable {
    var path: String
    var n: Int
}

/// What the search box offers while you type.
struct Suggestions: Codable, Sendable {
    var files: [Item]
    var folders: [SuggestFolder]
    var categories: [String]
    var senders: [String]?
    var people: [SuggestPerson]?
}

/// Somebody in the photos whose name matches the words typed so far.
struct SuggestPerson: Codable, Sendable, Hashable, Identifiable {
    var id: Int
    var name: String
}

struct BrowseFolder: Codable, Sendable, Hashable {
    var name: String
    var files: Int
    var bytes: Int64
    var mtime: Date?
    var locked: Bool?
}

struct BrowseResult: Codable, Sendable {
    var path: String
    var folders: [BrowseFolder]
    var files: [Item]
    /// There's no such folder on the NAS. One from before it said so answers as for an empty folder.
    var missing: Bool?
}

struct DiskSpace: Codable, Sendable, Equatable {
    var used: Int64
    var total: Int64
}

struct SidebarBackup: Codable, Sendable, Equatable {
    /// "ok", "running", "failed" or "off"
    var state: String
    var label: String
    var day: String?
    var time: String?
    /// The last test restore, once there's been one.
    var verified: BackupCheck?

    /// Nothing's keeping the NAS's files safe: backups are off, or the last one failed.
    var isBad: Bool { state == "off" || state == "failed" }
}

struct BackupCheck: Codable, Sendable, Equatable {
    var ok: Bool
    var at: String?
}

struct Sidebar: Codable, Sendable {
    var aiOk: Bool
    var version: String
    var disk: DiskSpace?
    var backup: SidebarBackup
}

struct SuggestionGroup: Codable, Sendable, Hashable {
    /// The folder the files would go to. "" is the top folder.
    var key: String?
    var n: Int
    /// How sure OneNAS is, from 0 to 1, across the group.
    var avgConf: Double?
    var examples: [String]
}

struct SuggestionGroups: Codable, Sendable {
    var total: Int
    var groups: [SuggestionGroup]
    /// How many the filters let through, those in groups past the 200 sent among them, and the number of the
    /// newest one counted, for a button to take no more than that. An older NAS says neither.
    var matching: Int?
    var newest: Int?
}

// ---------------------------------------------------------------- photos

/// A photo or video in Immich.
struct Photo: Codable, Sendable, Identifiable, Hashable {
    var id: String
    var name: String?
    var type: String?
    var taken: String?
    var duration: String?
    var place: String?
    var camera: String?
    var lens: String?
    var settings: String?
    var dims: String?
    var bytes: Int64?
    var people: [String]?
    var caption: String?
    /// A Live Photo: Immich's id for its short clip.
    var live: String?
    /// Its page in Immich, for a browser.
    var url: String?
    /// The same for two copies of one picture.
    var checksum: String?
    /// The NAS found nudity or sex in it, or someone marked it so.
    var sensitive: Bool?

    var isVideo: Bool { type == "VIDEO" }
}

struct PhotoPage: Codable, Sendable {
    var enabled: Bool
    var items: [Photo]
    var next: Int?
    var error: String?
}

struct PhotoSearch: Codable, Sendable {
    var enabled: Bool
    var results: [Photo]
    var error: String?
}

/// A photo or video that's a file on the NAS itself.
struct NasPhoto: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    var kind: String
    var path: String
    var size: Int64?
    var taken: Date?
    /// The NAS found nudity or sex in it, or someone marked it so.
    var sensitive: Bool?
    /// A Live Photo: the number of its short video, which isn't in the list itself. An older NAS lists both
    /// and says nothing here.
    var liveId: Int?
}

extension NasPhoto {
    /// One that can't be read for a date is a photo without one: it doesn't cost the page it's on.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        try self.init(id: c.decode(Int.self, forKey: .id), name: c.decode(String.self, forKey: .name), kind: c.decode(String.self, forKey: .kind),
                      path: c.decode(String.self, forKey: .path), size: c.decodeIfPresent(Int64.self, forKey: .size),
                      taken: try? c.decodeIfPresent(Date.self, forKey: .taken), sensitive: c.decodeIfPresent(Bool.self, forKey: .sensitive),
                      liveId: c.decodeIfPresent(Int.self, forKey: .liveId))
    }
}

struct NasPhotos: Codable, Sendable {
    var items: [NasPhoto]
    var next: Int?
}

// ---------------------------------------------------------------- music

struct Album: Codable, Sendable, Hashable {
    var artist: String
    var album: String
    var n: Int
    var year: String?
    var cover: Int?
}

struct Albums: Codable, Sendable {
    var albums: [Album]
    var tracks: Int
    var artists: Int
}

struct Playlist: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    var n: Int
    var cover: Int?
}

// ---------------------------------------------------------------- video

struct PlayVideo: Codable, Sendable, Hashable {
    var codec: String?
    var width: Int?
    var height: Int?
    /// Its colors are in 10 bits.
    var deep: Bool?
}

struct PlayAudio: Codable, Sendable, Hashable {
    var id: Int
    var codec: String?
    var channels: Int?
    var lang: String
    var label: String
}

struct PlaySub: Codable, Sendable, Hashable {
    var id: String
    var label: String
    var lang: String
}

struct PlayInfo: Codable, Sendable {
    var id: Int
    var name: String
    var ext: String?
    var kind: String
    var duration: Double?
    var video: PlayVideo?
    var audio: [PlayAudio]
    var subs: [PlaySub]
    var copyable: Bool
    /// The marks inside one long file: an audiobook's chapters.
    var chapters: [PlayChapter]?
}

struct PlayChapter: Codable, Sendable, Hashable {
    /// Where it starts, in seconds.
    var at: Double
    var label: String
}

/// A video the NAS is repackaging or converting; `url` is its HLS playlist.
struct PlaySession: Codable, Sendable {
    var session: String
    var url: String
    var at: Double
    var how: String
}

// ---------------------------------------------------------------- changing files and sending

struct PathReply: Codable, Sendable {
    var path: String
    var bytes: Int64?
}

struct MoveReply: Codable, Sendable {
    var moved: Int
    var errors: [String]
}

struct TrashReply: Codable, Sendable {
    var trashed: Int
    var errors: [String]
}

// A move or a trash answers "done" even when the NAS wouldn't do it (a file inside an app's
// library, a locked folder), and says why in `errors`. Where one thing was asked for, that's
// the answer to show.
extension MoveReply {
    @discardableResult func checked() throws -> MoveReply {
        if let first = errors.first { throw APIError.server(status: 400, message: first) }
        return self
    }
}

extension TrashReply {
    @discardableResult func checked() throws -> TrashReply {
        if let first = errors.first { throw APIError.server(status: 400, message: first) }
        return self
    }
}

/// A key this device can send files with. `key` is shown once, when it's made.
struct DeviceKey: Codable, Sendable {
    var id: Int
    var key: String
    var url: String
    var folder: String
}

struct SendReply: Codable, Sendable {
    var ok: Bool
    var message: String
    var name: String
}
