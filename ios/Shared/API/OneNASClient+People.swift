import Foundation

// People and the Map: whose faces the NAS found in its photos, and what it knows the place of.

/// Somebody the NAS keeps seeing in its photos: the faces it takes for one person, put together.
struct Person: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    /// Nil until someone says who it is.
    var name: String?
    /// Kept off the People page.
    var hidden: Bool
    /// How many photos they're in, of those this account may see. Their own page says it another way.
    var photos: Int?
    /// The face that stands for them.
    var cover: Int?
}

/// The People page, as the NAS sends it: those with a name first, then by how many photos they're in.
struct PeopleList: Decodable, Sendable {
    var people: [Person]
    /// This OneNAS has what it needs to find faces.
    var available: Bool
    /// The owner has it looking for them.
    var on: Bool
    /// Photos it hasn't looked through yet.
    var left: Int
    /// Every face found so far.
    var faces: Int
}

/// Somebody, and the photos they're in, newest first, as many as were asked for.
struct PersonPage: Decodable, Sendable {
    struct Picture: Decodable, Sendable, Identifiable, Hashable {
        var id: Int
        var name: String
        var path: String
        var mtime: Date?
        var kind: String?
        /// Which of the faces in it is theirs.
        var face: Int
    }

    var person: Person
    var photos: [Picture]
    var total: Int
}

/// A face in one photo, from left to right, and whose it is when that's known.
struct FoundFace: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    var personId: Int?
    var name: String?

    /// Somebody with a name: their page is worth going to.
    var isNamed: Bool { personId != nil && name?.isEmpty == false }

    /// Who's in a photo, each once: a face can be found twice, in a mirror or a collage.
    static func names(in faces: [FoundFace]) -> [String] {
        var had: Set<String> = []
        return faces.compactMap { $0.isNamed ? $0.name : nil }.filter { had.insert($0).inserted }
    }
}

/// Everything with a place: photos and videos from Immich, and files on the NAS that say where they
/// were taken or, for a GPS track, where it went.
struct MapPoints: Decodable, Sendable {
    struct Asset: Decodable, Sendable {
        var id: String
        var lat: Double
        var lon: Double
        /// "Asheville, North Carolina, USA"
        var place: String?
        var sensitive: Bool?
    }

    struct File: Decodable, Sendable {
        var id: Int
        var lat: Double
        var lon: Double
        var name: String
        var kind: String?
        var folder: String
        /// The way a track went: latitude and longitude, point after point.
        var track: [[Double]]?
        var sensitive: Bool?
    }

    var immich: [Asset]
    var files: [File]
    /// Why Immich's part is missing, when it couldn't be asked.
    var immichError: String?
}

extension OneNASClient {
    /// `hidden` adds the people taken off the page, `everyone` those in only one photo or two.
    func people(hidden: Bool = false, everyone: Bool = false) async throws -> PeopleList {
        try await get("/api/people", ["hidden": hidden ? "1" : "0", "all": everyone ? "1" : "0"])
    }

    func person(_ id: Int, offset: Int = 0, limit: Int = 200) async throws -> PersonPage {
        try await get("/api/people/\(id)", ["offset": String(offset), "limit": String(limit)])
    }

    /// Says who it is; no name takes theirs away. When somebody else goes by it already the NAS
    /// refuses with a 409, unless `merging` says they're the same person: then it answers with who
    /// they both are now.
    @discardableResult
    func name(person id: Int, _ name: String, merging: Bool = false) async throws -> Int? {
        struct Answer: Decodable { var id: Int? }
        let answer: Answer = try await ask("/api/people/\(id)", method: "PUT", merging ? ["name": .s(name), "merge": true] : ["name": .s(name)])
        return answer.id
    }

    /// Keeps them off the People page, or puts them back.
    func hide(person id: Int, _ on: Bool) async throws {
        try await act("/api/people/\(id)", method: "PUT", ["hidden": .b(on)])
    }

    /// The face that stands for them from now on.
    func setCover(person id: Int, face: Int) async throws {
        try await act("/api/people/\(id)", method: "PUT", ["cover": .i(face)])
    }

    /// Two groups that are the same person: everything of `id` goes to the other. For good.
    func merge(person id: Int, into other: Int) async throws {
        try await act("/api/people/\(id)/merge", ["into": .i(other)])
    }

    /// Everybody in a photo on the NAS.
    func faces(in item: Int) async throws -> [FoundFace] { try await get("/api/items/\(item)/faces") }

    /// Says whose face it is. A name nobody has yet is given to the whole group the face is in.
    func name(face id: Int, _ name: String) async throws { try await act("/api/faces/\(id)", ["name": .s(name)]) }

    /// The NAS took this face for somebody it isn't.
    func takeOut(face id: Int) async throws { try await act("/api/faces/\(id)", ["person": .null]) }

    /// The face itself, cut out of its photo as a square.
    func faceURL(_ id: Int) -> URL { url("/api/faces/\(id)/thumb") }

    // ---------------------------------------------------------------- the map

    /// The NAS asks Immich for its part, and gives it a minute.
    func mapPoints() async throws -> MapPoints { try await get("/api/map/points", within: 75) }

    /// One photo of Immich's, with all that's known about it.
    func immichPhoto(_ id: String) async throws -> Photo { try await get("/api/immich/asset/\(id)", within: 30) }

    /// Which files the NAS marked sensitive, of one person's photos or of all there are. In an older NAS neither
    /// the map nor a person's page says it of a photo, and an account that wants them blurred has to know.
    func sensitiveItems(person: Int? = nil) async throws -> Set<Int> {
        let lot = 300
        var params = ["sensitive": "only", "sort": "newest", "limit": String(lot)]
        if let person { params["person"] = String(person) }
        var all: Set<Int> = []
        // The NAS answers up to a hundred thousand in. Far fewer are ever marked.
        for offset in stride(from: 0, through: 100_000, by: lot) {
            params["offset"] = String(offset)
            let page: SearchResult = try await get("/api/search", params)
            all.formUnion(page.results.map(\.id))
            if page.results.count < lot { break }
        }
        return all
    }
}
