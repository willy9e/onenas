import Foundation

/// The rest of the web app's Music page: its search, artists, every song, playlists and filing.
/// Any account that isn't kept to a folder may read these; changing a playlist is for the owner
/// and editors, and filing is the owner's (app/onenas/accounts.py).
extension OneNASClient {
    /// Albums that match what was typed into Music's search ("" is every album), or one artist's.
    func albums(matching q: String, artist: String = "") async throws -> Albums {
        try await get("/api/music/albums", ["q": q, "artist": artist].filter { !$0.value.isEmpty })
    }

    func artists(matching q: String = "") async throws -> [Artist] {
        try await get("/api/music/artists", q.isEmpty ? [:] : ["q": q])
    }

    /// Songs across every album, by artist, album and track number. The web app's Songs list stops
    /// at a thousand too.
    func songs(matching q: String = "", limit: Int = 1000) async throws -> [Item] {
        var params = ["limit": String(limit)]
        if !q.isEmpty { params["q"] = q }
        return try await get("/api/music/tracks", params)
    }

    func playlist(_ id: Int) async throws -> PlaylistDetail { try await get("/api/music/playlists/\(id)") }

    /// Makes a playlist, with these songs on it to start with. Returns the new playlist's id.
    @discardableResult
    func newPlaylist(_ name: String, songs: [Int] = []) async throws -> Int {
        let made: Made = try await ask("/api/music/playlists", ["name": .s(name), "ids": .ints(songs)])
        return made.id
    }

    /// Returns how many of the songs were new to the playlist: one that's already on it isn't added twice.
    func addToPlaylist(_ id: Int, songs: [Int]) async throws -> Int {
        let reply: Added = try await ask("/api/music/playlists/\(id)/add", ["ids": .ints(songs)])
        return reply.added
    }

    func renamePlaylist(_ id: Int, to name: String) async throws {
        try await act("/api/music/playlists/\(id)", method: "PUT", ["name": .s(name)])
    }

    /// Sets a playlist's songs and their order. A song left out comes off the playlist.
    func arrangePlaylist(_ id: Int, songs: [Int]) async throws {
        try await act("/api/music/playlists/\(id)", method: "PUT", ["ids": .ints(songs)])
    }

    /// The playlist only: its songs stay where they are.
    func deletePlaylist(_ id: Int) async throws { try await act("/api/music/playlists/\(id)", method: "DELETE") }

    /// The long recordings (podcasts, lectures) that were left part-way, the last one first.
    func leftPartWay() async throws -> [PartWay] { try await get("/api/music/continue") }

    /// Where a long recording was left, in seconds.
    func listeningPlace(_ id: Int) async throws -> Double {
        let kept: Place = try await get("/api/music/position/\(id)")
        return kept.position
    }

    /// Keeps how far a long recording has got. Within half a minute of its end the NAS takes it as
    /// finished, and forgets the place.
    func keepListening(_ id: Int, at position: Double, of length: Double) async throws {
        try await act("/api/music/position/\(id)", method: "PUT", ["position": .d(position), "duration": .d(length)])
    }

    /// Has OneNAS suggest where the audio files outside the music folder belong. The suggestions
    /// wait in Review, and nothing moves until they're approved there. Returns how many it made.
    func findWhereMusicBelongs() async throws -> Int {
        let reply: Organized = try await ask("/api/music/organize")
        return reply.suggested
    }
}

/// An artist in Music's list.
struct Artist: Codable, Sendable, Identifiable, Hashable {
    var artist: String
    /// How many songs.
    var n: Int
    var albums: Int
    /// A song of theirs, whose picture stands for them.
    var cover: Int?

    var id: String { artist }
}

/// One playlist with its songs, in its order.
struct PlaylistDetail: Codable, Sendable {
    var id: Int
    var name: String
    var tracks: [Item]
}

/// A long recording that was left part-way, and where.
struct PartWay: Decodable, Sendable, Identifiable, Hashable {
    var track: Item
    /// In seconds, as is how long it runs, when that's known.
    var position: Double
    var duration: Double?

    var id: Int { track.id }

    private enum CodingKeys: String, CodingKey { case position, duration }

    init(track: Item, position: Double, duration: Double?) {
        self.track = track
        self.position = position
        self.duration = duration
    }

    init(from decoder: Decoder) throws {
        track = try Item(from: decoder)
        let more = try decoder.container(keyedBy: CodingKeys.self)
        position = try more.decode(Double.self, forKey: .position)
        duration = try more.decodeIfPresent(Double.self, forKey: .duration)
    }
}

/// Where one was left, as the NAS answers when asked about it alone.
private struct Place: Decodable {
    var position: Double
}

/// What OneNAS answers when a playlist is made.
private struct Made: Decodable {
    var id: Int
}

/// What it answers when songs are added to one.
private struct Added: Decodable {
    var added: Int
}

/// What it answers when asked where music belongs.
private struct Organized: Decodable {
    var suggested: Int
}
