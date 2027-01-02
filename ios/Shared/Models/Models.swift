import Foundation

// What Nasby sends back, as the app reads it. The full shapes are in app/nasby/schemas.py.
// Nearly everything is optional: lists send some of a file's fields, and an older or newer
// Nasby may leave one out or add one.

struct Health: Codable, Sendable, Equatable {
    var ok: Bool
    var version: String
}

struct AuthState: Codable, Sendable, Equatable {
    var needsPassword: Bool
    var signedIn: Bool?
    var minLength: Int?
    var accounts: Bool?
    /// Its owner has a name to sign in with.
    var named: Bool?
    var passkeys: Bool?
    /// What the other service to sign in with is called, where one is on. A Nasby that has none, or is too old for it, says nothing.
    var service: String?

    /// Whether there's a name to type: another account's, or the owner's own.
    var asksName: Bool { accounts == true || named == true }
}

/// Who the owner of a Nasby is, as they say it themselves.
struct Profile: Equatable, Sendable {
    var name = "", login = "", email = ""

    /// The name to sign in with that goes with a person's name: the first word of it in small letters, without what such a
    /// name can't have. The web app suggests the same (signin-name.ts).
    static func login(for name: String) -> String {
        let first = String(name.split(whereSeparator: \.isWhitespace).first ?? "")
        let fine = CharacterSet.alphanumerics.subtracting(.nonBaseCharacters).union(CharacterSet(charactersIn: ".-"))
        let plain = String(first.decomposedStringWithCompatibilityMapping.unicodeScalars.filter(fine.contains))
        // A Σ at the end of a word is a ς in small letters, which Swift's own `lowercased()` doesn't go by. Then it's put together again as a
        // keyboard types it: the NAS compares it letter by letter, and takes 40
        return String(plain.lowercased(with: Locale(identifier: "en_US_POSIX")).precomposedStringWithCanonicalMapping.unicodeScalars.prefix(40))
    }
}

struct Me: Codable, Sendable, Equatable {
    var name: String
    var role: String
    var owner: Bool
    var home: String?
    var folders: [String]?
    /// The owner hasn't said yet who they are.
    var needsProfile: Bool?
    /// The name it signs in with, which its private folder goes by too. `name` is only what somebody is
    /// shown as: they change it as they like, and it may be the sign-in name of another account.
    var login: String?
    var email: String?
    /// The level and the switches (Rights.swift), as the NAS words them: one this app doesn't know mustn't stop it reading the rest.
    var level: String?
    var rights: [String]?
    var admin: Bool?
    /// Signing in asks for a code as well.
    var twofa: Bool?

    /// What this iPhone keeps for one person goes by this.
    var key: String { owner ? "owner" : "account " + (login ?? name) }

    /// How Home greets this account: the first word of its name, or nothing for an owner the NAS has no name for.
    var firstName: String? {
        if owner, needsProfile == true { return nil }
        return name.split(whereSeparator: \.isWhitespace).first.map(String.init)
    }
}

struct ServerConfig: Codable, Sendable {
    var version: String
    var me: Me
    var immich: Bool
    var inbox: String
    var categories: [String]
    var thumbExts: [String]
    /// The endings of the compressed files the NAS can look inside.
    var archiveExts: [String]?
    var docTypes: [String]?
    /// The same under headings, in the order they're offered in.
    var docTypeGroups: [DocTypeGroup]?
    var setupDone: Bool?
    /// This account's interface options (prefs.py), under the web's names for them:
    /// "photos.sensitive", "photos.group"…
    var ui: [String: PrefValue]?
    /// The ones the owner chose for this account, which it can't change.
    var uiLocked: [String: PrefValue]?
    /// A newer Nasby is out, and which: "v0.24.0".
    var updateAvailable: Bool?
    var updateLatest: String?
    /// The NAS can search its own pictures by what's in them.
    var pictures: Bool?
    /// How the owner has photos and videos shown: "separate" (a tab each) or "together" (one tab with both).
    var mediaTabs: String?
    /// The owner can take these two out of the menu (Settings, Photos & media).
    var musicMenu: Bool?
    var libraryMenu: Bool?
    /// The add-ons that are on.
    var addons: [AddonOn]?
    /// The other drives in the NAS, by the names of their folders at the top.
    var drives: [String]?
    /// The NAS sends notifications to phones. Older ones don't say.
    var push: Bool?
    /// The NAS keeps favorites and an archive of Photos, each account's own. Older ones don't say.
    var photoMarks: Bool?
    /// The NAS lets dates, places and stars of photos be set by hand. Older ones don't say.
    var photoDetails: Bool?
    /// Photos can be filtered by stars, place, camera and lens.
    var photoFilters: Bool?
    /// Photos that carry a position have their town and country, and search finds them by it.
    var places: Bool?

    struct AddonOn: Codable, Sendable, Hashable {
        var id: String
        var name: String?
    }

    struct DocTypeGroup: Codable, Sendable, Hashable {
        var label: String
        var types: [String]
    }

    /// Whether an add-on is on.
    func has(addon id: String) -> Bool { addons?.contains { $0.id == id } == true }

    /// The oldest Nasby on a NAS that this app works with.
    static let oldest = "0.40.0"

    /// Whether this version ("0.45.0") is that one or a later one. One that isn't a number (made from the source
    /// by hand) is taken for the newest.
    static func isAtLeast(_ version: String, _ wanted: String) -> Bool {
        func parts(_ text: String) -> [Int]? {
            let all = text.drop { $0 == "v" }.prefix { $0.isNumber || $0 == "." }.split(separator: ".").map { Int($0) }
            return all.isEmpty || all.contains(nil) ? nil : all.compactMap { $0 }
        }
        guard let mine = parts(version), let other = parts(wanted) else { return true }
        return !mine.lexicographicallyPrecedes(other)
    }
}

/// Another file of a photo: its clip, its RAW, its edit, or the edit's clip.
struct PhotoFile: Codable, Sendable, Identifiable, Hashable {
    var kind: String
    var id: Int
    var name: String
    var size: Int64?

    /// "Edit IMG_E0001.HEIC, 2.1 MB · RAW IMG_0001.DNG, 25.0 MB". Nil for a photo of one file.
    static func line(_ all: [PhotoFile]?) -> String? {
        let words = ["edit": "Edit", "raw": "RAW", "motion": "Motion", "edit_motion": "Edit's motion"]
        guard let all, !all.isEmpty else { return nil }
        return all.map { one in [(words[one.kind] ?? one.kind) + " " + one.name, Words.size(one.size)].compactMap { $0 }.joined(separator: ", ") }.joined(separator: " · ")
    }
}

/// A photo as it's looked at. One that was edited shows and plays its edit; all that is done to it is done to itself.
protocol Edited {
    var editId: Int? { get }
    /// How new the edit's picture is, for its address: a later edit takes its place under the same number.
    var editV: Int? { get }
    var editLiveId: Int? { get }
    var liveId: Int? { get }
}

extension Edited {
    /// The few seconds that play: the edit's own, where the edit is what's shown.
    var clip: Int? { editId == nil ? liveId : editLiveId }
}

extension Item: Edited {
    /// The file whose picture is shown.
    var shownId: Int { editId ?? id }
}

struct Item: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var path: String
    var name: String
    /// With its dot, as Nasby sends it: ".pdf"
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
    /// Of a photo that was edited: the edit, whose picture is shown in its place, and the edit's own clip. A NAS from before
    /// says neither.
    var editId: Int?
    var editV: Int?
    var editLiveId: Int?
    /// In one file's details: what else belongs to this photo.
    var parts: [PhotoFile]?
    /// In one file's details: what to say to save over it.
    var state: String?
    // music and video
    var artist: String?
    var album: String?
    var trackArtist: String?
    var track: String?
    var length: String?
    var year: TextOrNumber?
    var genre: String?
    var duration: Double?
    /// This account's own marks on a photo or video, where the NAS says them.
    var favorite: Bool?
    var archived: Bool?
    /// In an album: when a photo was taken, which the date of its file needn't be. A NAS from before doesn't say.
    var taken: Date?

    /// The folder the file is in ("" at the top).
    var folder: String { path.contains("/") ? String(path[..<path.lastIndex(of: "/")!]) : "" }
    var displayName: String { title?.isEmpty == false ? title! : name }
    /// The ending without its dot, in small letters: "pdf"
    var type: String { (ext ?? "").lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ".")) }
}

/// A value Nasby sends as text from one place and a number from another (a song's year).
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
    /// The file is marked sensitive. Nil when it isn't.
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
    /// There's no such folder on the NAS.
    var missing: Bool?
    /// It's a locked one. Until it's opened with the password the NAS shows it as empty.
    var locked: Bool?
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
    /// How sure Nasby is, from 0 to 1, across the group.
    var avgConf: Double?
    var examples: [String]
    /// Of all `n`, how many are whole folders, and how many files stay where they are and only get another name.
    var folders: Int?
    var renames: Int?
}

/// Folders with movies or shows in them that lie outside those Movies & books looks in, by where they would go.
struct FoundFilms: Codable, Sendable, Hashable {
    /// "movie" or "show"
    var kind: String
    var to: String
    var n: Int
    /// The number of the newest suggestion among them, for a button to take no more than that.
    var newest: Int
    var examples: [String]
}

struct SuggestionGroups: Codable, Sendable {
    var total: Int
    var groups: [SuggestionGroup]
    /// How many the filters let through, those in groups past the 200 sent among them, and the number of the
    /// newest one counted, for a button to take no more than that.
    var matching: Int?
    var newest: Int?
    var found: [FoundFilms]?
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
    /// Width ÷ height as it's shown.
    var ratio: Double?

    var isVideo: Bool { type == "VIDEO" }
}

struct PhotoPage: Codable, Sendable {
    var enabled: Bool
    var items: [Photo]
    var next: Int?
    /// Asked for by month: what to send for the rest of it. Nil: that was all.
    var after: String?
    var error: String?
}

/// How many photos and videos one month of the timeline has: "2026-12", or "undated".
struct PhotoMonth: Codable, Sendable, Hashable {
    var month: String
    var n: Int
}

/// The months of the timeline, newest first. A NAS from before 0.46 has no such address.
struct PhotoMonths: Codable, Sendable {
    var months: [PhotoMonth]
    var error: String?
}

struct PhotoSearch: Codable, Sendable {
    var enabled: Bool
    var results: [Photo]
    var error: String?
}

/// A photo or video that's a file on the NAS itself.
struct NasPhoto: Codable, Sendable, Identifiable, Hashable, Edited {
    var id: Int
    var name: String
    var kind: String
    var path: String
    var size: Int64?
    var taken: Date?
    /// The NAS found nudity or sex in it, or someone marked it so.
    var sensitive: Bool?
    /// A Live Photo: the number of its short video, which isn't in the list itself.
    var liveId: Int?
    var editId: Int?
    var editV: Int?
    var editLiveId: Int?
    /// Width ÷ height as it's shown, and a video's length ("0:34").
    var ratio: Double?
    var length: String?
    var favorite: Bool?
    var archived: Bool?
    /// "Lisbon, Portugal", where the NAS has place names on.
    var place: String?
}

extension NasPhoto {
    /// One that can't be read for a date is a photo without one: it doesn't cost the page it's on.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        try self.init(id: c.decode(Int.self, forKey: .id), name: c.decode(String.self, forKey: .name), kind: c.decode(String.self, forKey: .kind),
                      path: c.decode(String.self, forKey: .path), size: c.decodeIfPresent(Int64.self, forKey: .size),
                      taken: try? c.decodeIfPresent(Date.self, forKey: .taken), sensitive: c.decodeIfPresent(Bool.self, forKey: .sensitive),
                      liveId: c.decodeIfPresent(Int.self, forKey: .liveId),
                      editId: c.decodeIfPresent(Int.self, forKey: .editId), editV: c.decodeIfPresent(Int.self, forKey: .editV), editLiveId: c.decodeIfPresent(Int.self, forKey: .editLiveId), ratio: c.decodeIfPresent(Double.self, forKey: .ratio),
                      length: c.decodeIfPresent(String.self, forKey: .length), favorite: c.decodeIfPresent(Bool.self, forKey: .favorite),
                      archived: c.decodeIfPresent(Bool.self, forKey: .archived), place: c.decodeIfPresent(String.self, forKey: .place))
    }
}

struct NasPhotos: Codable, Sendable {
    var items: [NasPhoto]
    var next: Int?
    var after: String?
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
    /// Whether the NAS can make this video's film strip. Nil from a NAS older than the strip.
    var strip: Bool?
}

/// The note on a video's film strip: one picture of small frames laid out in rows.
struct PlayStrip: Codable, Sendable {
    /// "ready", "making" or "none". The numbers are 0 unless it's ready.
    var state: String
    /// Seconds between one frame and the next.
    var step: Double
    var count: Int
    /// Frames in a row.
    var cols: Int
    /// One frame, in pixels.
    var w: Int
    var h: Int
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
