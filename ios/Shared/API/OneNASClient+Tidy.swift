import Foundation

/// Duplicates, Similar photos and Clean-up: what takes up room on the NAS without needing to, and
/// setting it aside. Nothing here deletes: whatever isn't kept goes to the Trash, and waits there.
extension OneNASClient {
    // Duplicates
    /// Sets of files with the very same contents, the most wasted space first.
    func duplicates(limit: Int = 100, offset: Int = 0) async throws -> DuplicateSets {
        var params = ["limit": String(limit)]
        if offset > 0 { params["offset"] = String(offset) }
        return try await patiently("/api/duplicates", params)
    }
    /// The next lot of sets with one in it that counts. All of a lot can be copies in folders that
    /// don't, or that this account can't open: then it looks on, through a few thousand sets at a
    /// time, and may still come back without. The lot is the sets `from` one place in the NAS's list
    /// `to` another.
    func duplicates(from start: Int, without folders: [String]) async throws -> (sets: DuplicateSets, from: Int, to: Int) {
        var from = start, to = start + (start == 0 ? 100 : 500)
        var sets = try await duplicates(limit: to - from, offset: from)
        while Tidy.counted(sets.groups, without: folders).isEmpty, to < min(sets.totalGroups, start + 5000) {
            from = to
            to += 500
            sets = try await duplicates(limit: 500, offset: from)
        }
        return (sets, from, to)
    }
    /// Keeps one copy and sends the others to the Trash. The NAS checks that each really is a copy
    /// of the one kept, and says which ones it wouldn't move. `size` is how big each of them is.
    func resolveDuplicates(keep: Int, remove: [Int], size: Int64) async throws -> DuplicateResult {
        guard try await stays(keep, size: size) else {
            await lookAgain()
            throw APIError.notFound("The copy to keep has changed or isn't there any more, so the others stay where they are.")
        }
        do {
            return try await patiently("/api/duplicates/resolve", body: ["keep_id": .i(keep), "remove_ids": .ints(remove)])
        } catch APIError.notFound {
            throw APIError.notFound("The copy to keep isn't there any more, so the others stay where they are.")
        }
    }
    /// Pairs of folders that hold the same files, the most shared space first.
    func duplicateFolders() async throws -> DuplicateFolders { try await patiently("/api/duplicates/folders") }
    /// Sends the files in one folder that another also has to the Trash. "" is the top folder.
    func resolveDuplicateFolders(keep: String, remove: String) async throws -> DuplicateResult {
        async let going = browse(remove), staying = browse(keep)
        // Copies are the same size: none of the others is why a file goes
        let sizes = Set(try await going.files.compactMap(\.size))
        let copies = try await staying.files.filter { $0.size.map(sizes.contains) == true }
        guard try await each(copies, isSo: { try await self.stays($0.id, size: $0.size) }).allSatisfy({ $0 }) else {
            await lookAgain()
            throw APIError.notFound("Some files in \(keep.isEmpty ? "the top folder" : "“\(keep)”") have changed or aren't there any more, so nothing was moved.")
        }
        return try await patiently("/api/duplicates/folders/resolve", body: ["keep": .s(keep), "remove": .s(remove)])
    }

    // Similar photos
    /// Photos that look alike without being the same file, the most to be freed first.
    func similarPhotos(limit: Int = 60) async throws -> SimilarPhotos {
        try await patiently("/api/similar", ["limit": String(limit)])
    }
    /// Keeps one photo and sends the others to the Trash. Gives back how many went: the NAS passes
    /// over one it can't move without saying so. It takes 200 at a time, and a long burst has more.
    func keepSimilar(_ keep: Int, remove: [Int]) async throws -> Int {
        var trashed = 0
        for start in stride(from: 0, to: remove.count, by: 200) {
            guard try await stays(keep) else {
                await lookAgain()
                throw APIError.notFound("The photo to keep isn't there any more, so the others stay where they are.")
            }
            let some = Array(remove[start..<min(start + 200, remove.count)])
            let reply: SimilarResult = try await patiently("/api/similar/keep", body: ["keep": .i(keep), "remove": .ints(some)])
            trashed += reply.trashed
        }
        return trashed
    }

    // Clean-up
    /// Everything that could go to free space, in one plan. The owner's.
    func cleanupPlan() async throws -> CleanupPlan { try await patiently("/api/cleanup") }
    /// Sends files from the plan to the Trash. The NAS takes up to 5,000 at a time. The owner's.
    func cleanupTrash(_ ids: [Int]) async throws -> CleanupResult {
        try await patiently("/api/cleanup/trash", body: ["ids": .ints(ids)])
    }
    /// The files among those `going` that would leave nothing behind: the plan lists them for being
    /// copies, or for another photo that's sharper, and nothing that stays of their set is there any
    /// more. One that's listed for what it is itself, an old installer say, may go all the same.
    func lastOnes(among going: [Int], of plan: CleanupPlan) async throws -> Set<Int> {
        let reasons = plan.reasons, all = Set(going)
        var sets: [[(id: Int, size: Int64?)]] = []
        var copies = all.filter { reasons[$0]?.contains("duplicates") == true && reasons[$0]?.isSubset(of: ["duplicates", "similar"]) == true }
        var offset = 0
        while !copies.isEmpty {
            let some = try await duplicates(limit: 500, offset: offset)
            for set in some.groups where !copies.isDisjoint(with: set.files.map(\.id)) {
                sets.append(set.files.map { ($0.id, set.size) })
                copies.subtract(set.files.map(\.id))
            }
            offset += 500
            if offset >= some.totalGroups { break }
        }
        let alike = all.filter { reasons[$0] == ["similar"] }
        if !alike.isEmpty {
            sets += try await similarPhotos(limit: 500).groups.map { $0.photos.map { ($0.id, nil) } }.filter { !alike.isDisjoint(with: $0.map(\.id)) }
        }
        let answers = try await each(sets) { set in
            for file in set where !all.contains(file.id) {
                if try await self.stays(file.id, size: file.size) { return true }
            }
            return false
        }
        let last = zip(sets, answers).filter { !$1 }.flatMap { $0.0.map(\.id) }
        if !last.isEmpty { await lookAgain() }
        return all.intersection(last)
    }

    // Before anything goes
    /// Whether a file that's to be kept really is there, as big as it was. The NAS sets the others
    /// aside by its list, and that may be an hour old: with this one deleted over the network since,
    /// they'd be all there is.
    private func stays(_ id: Int, size: Int64? = nil) async throws -> Bool {
        do {
            guard let file = try await fileItself(id) else { return false }
            guard let size, let range = file.value(forHTTPHeaderField: "Content-Range"),
                  let now = range.split(separator: "/").last.flatMap({ Int64($0) }) else { return true }
            return now == size
        } catch APIError.notFound {
            return false
        }
    }
    /// Has the NAS go through its folders now, so that its list is right the next time it's read. It
    /// does that for the owner only; for anyone else it's done within the hour.
    private func lookAgain() async { try? await act("/api/scan") }
    /// Asks the same of many, eight at a time, and gives the answers in their order.
    private func each<T: Sendable>(_ things: [T], isSo: @escaping @Sendable (T) async throws -> Bool) async throws -> [Bool] {
        try await withThrowingTaskGroup(of: (Int, Bool).self) { group in
            var answers = [Bool](repeating: false, count: things.count), next = 0
            func ask() {
                guard next < things.count else { return }
                group.addTask { [next] in (next, try await isSo(things[next])) }
                next += 1
            }
            for _ in 0..<8 { ask() }
            while let (place, answer) = try await group.next() {
                answers[place] = answer
                ask()
            }
            return answers
        }
    }

    /// Which pictures to blur on these pages. What they're sent doesn't say which are sensitive, so
    /// for an account that blurs those the NAS is asked on the side, through Search.
    func veil(for mode: SensitiveMode) async -> Tidy.Veil {
        guard mode == .blur else { return Tidy.Veil() }
        var marked: Set<Int> = []
        // Hardly ever more than one page. At a great many it isn't worth the wait to name them all.
        for page in 0..<10 {
            let params = ["sensitive": "only", "sort": "newest", "limit": "300", "offset": String(page * 300)]
            guard let some: SearchResult = try? await get("/api/search", params) else { return Tidy.Veil(marked: nil) }
            // An older NAS doesn't know the question and answers with any file: it has none marked
            guard some.results.allSatisfy({ $0.sensitive == true }) else { return Tidy.Veil() }
            marked.formUnion(some.results.map(\.id))
            if some.results.count < 300 { return Tidy.Veil(marked: marked) }
        }
        return Tidy.Veil(marked: nil)
    }

    /// Puts the options these pages share ("dupes.") back to how they start.
    func resetDuplicateOptions() async throws {
        let (data, http) = try await send(request("/api/prefs", ["section": "dupes"], method: "DELETE"))
        try Self.check(http, data)
    }

    /// These look through every file on the NAS, or move thousands one after another (from one
    /// drive to another they are copied). The NAS says nothing until it's done, and the usual half
    /// a minute would give up on work that is going well. With a body it's a change; without, a read.
    private func patiently<T: Decodable>(_ path: String, _ params: [String: String] = [:], body: J? = nil) async throws -> T {
        var req = request(path, params, method: body == nil ? "GET" : "POST")
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONEncoder().encode(body)
        }
        let (data, http) = try await sendAndWait(req, atMost: body == nil ? 300 : Self.movingFiles)
        try Self.check(http, data)
        return try Self.decode(data)
    }
}

// ------------------------------------------------------------------ what those pages get back

/// One of several files with the same contents.
struct DuplicateFile: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var path: String
    var mtime: Date?
    var ext: String?
    var kind: String?
}

/// Files with the very same contents: a set of copies.
struct DuplicateSet: Codable, Sendable, Identifiable, Hashable {
    /// What their contents come to, the same for each: it names the set.
    var hash: String
    var copies: Int
    /// How big each copy is.
    var size: Int64
    /// How much all of them but one take up.
    var wasted: Int64
    /// Oldest first, as the NAS sends them.
    var files: [DuplicateFile]
    var id: String { hash }
}

struct DuplicateSets: Codable, Sendable {
    var groups: [DuplicateSet]
    /// Of every set there is, not only the ones sent.
    var totalGroups: Int
    var totalWasted: Int64
}

/// Two folders with some of the same files in them.
struct DuplicatePair: Codable, Sendable, Identifiable, Hashable {
    var a: String
    var b: String
    /// How many files are in both, and what they come to.
    var files: Int
    var bytes: Int64
    /// How many files each has in all.
    var aFiles: Int
    var bFiles: Int
    var aInsideB: Bool
    var bInsideA: Bool
    /// No name has a line break in it, so two pairs never share an id.
    var id: String { a + "\n" + b }
}

struct DuplicateFolders: Codable, Sendable {
    var pairs: [DuplicatePair]
}

/// What setting copies aside came to: where each went, and the ones that couldn't be moved.
struct DuplicateResult: Codable, Sendable {
    struct Failure: Codable, Sendable { var id: Int; var error: String }
    var moved: [String]
    var failed: [Failure]
}

/// One of several photos that look alike.
struct SimilarPhoto: Codable, Sendable, Identifiable, Hashable {
    var id: Int
    var path: String
    var name: String
    /// How sharp the NAS found it. Only good for comparing one with another.
    var sharp: Double?
    /// Its width times its height.
    var px: Int?
    var size: Int64?
}

/// Photos that look alike: a burst, a retake, an original and its edited copy.
struct SimilarSet: Codable, Sendable, Identifiable, Hashable {
    /// The one the NAS would keep: the sharpest, or the bigger of two about as sharp.
    var best: Int
    /// Best first.
    var photos: [SimilarPhoto]
    /// What everything but the best comes to.
    var bytesSaved: Int64
    /// A photo is in one set only, so the one the NAS picked names it.
    var id: Int { best }
}

struct SimilarPhotos: Codable, Sendable {
    var groups: [SimilarSet]
    /// Of every set there is, not only the ones sent.
    var total: Int
    /// Photos the NAS hasn't looked at yet.
    var stillChecking: Int
}

private struct SimilarResult: Decodable {
    var trashed: Int
}

/// Files that could go for the same reason: extra copies, old installers.
struct CleanupGroup: Codable, Sendable, Identifiable, Hashable {
    var key: String
    var label: String
    var why: String
    /// How many there are and what they come to, though only the 300 biggest are sent.
    var files: Int
    var bytes: Int64
    var items: [Item]
    var id: String { key }
}

/// What could go to free space, and what's in the Trash already.
struct CleanupPlan: Codable, Sendable {
    struct Trash: Codable, Sendable {
        var files: Int
        var bytes: Int64
    }
    var groups: [CleanupGroup]
    var bytes: Int64
    var trash: Trash
    /// How long the Trash keeps things. 0: until someone empties it.
    var trashDays: Int

    /// Why each file is listed: the keys of the sections it's in. It can be in two.
    var reasons: [Int: Set<String>] {
        groups.reduce(into: [:]) { all, group in
            for file in group.items { all[file.id, default: []].insert(group.key) }
        }
    }
}

struct CleanupResult: Codable, Sendable {
    var trashed: Int
    var bytes: Int64
    /// Why some couldn't be moved: the first twenty.
    var errors: [String]
}

// ------------------------------------------------------------------ which copy to keep

/// The rules Duplicates, Similar photos and Clean-up share.
enum Tidy {
    /// The pictures that stay blurred until they're opened, for an account that blurs sensitive ones.
    struct Veil: Sendable, Equatable {
        /// The files the NAS marked. Nil when it didn't say: then any picture may be one of them.
        var marked: Set<Int>? = []

        func covers(_ id: Int, kind: String?) -> Bool {
            marked?.contains(id) ?? (kind == "image" || kind == "video")
        }
    }

    /// Which copy Duplicates picks to keep: the account's "dupes.keep" option, under the web's names.
    enum Keep: String, CaseIterable, Identifiable, Sendable {
        case organized, oldest, newest, largest

        var id: String { rawValue }

        /// The web's words for it in its options.
        var title: String {
            switch self {
            case .organized: "The copy in a tidy folder"
            case .oldest: "The oldest"
            case .newest: "The newest"
            case .largest: "The largest"
            }
        }

        /// The web's words for it in the middle of a sentence. Copies are all the same size, so
        /// "the largest" comes down to the oldest.
        var label: String {
            switch self {
            case .organized: "the copy in a tidy folder"
            case .oldest, .largest: "the oldest copy"
            case .newest: "the newest copy"
            }
        }
    }

    /// The copy to keep of a set, and what sets it apart from the rest.
    struct Pick: Sendable, Equatable {
        var id: Int
        var why: String
    }

    /// Picks the copy to keep, as the web app's Duplicates picks it: for `organized`, one that
    /// isn't in a folder like Downloads or a backup, and of those the one the fewest folders deep.
    /// Between two that are as good, the first (the NAS sends the oldest first).
    static func pick(from files: [DuplicateFile], keep: Keep) -> Pick? {
        guard let first = files.first else { return nil }
        let day = { (file: DuplicateFile) in file.mtime ?? Date(timeIntervalSince1970: 0) }
        switch keep {
        case .newest:
            return Pick(id: files.dropFirst().reduce(first) { day($1) > day($0) ? $1 : $0 }.id, why: "The newest")
        case .oldest, .largest:
            return Pick(id: files.dropFirst().reduce(first) { day($1) < day($0) ? $1 : $0 }.id, why: "The oldest")
        case .organized:
            let tidy = files.filter { !isMessy($0.path) }
            let among = tidy.isEmpty ? files : tidy
            let best = among.dropFirst().reduce(among[0]) { depth($1.path) < depth($0.path) ? $1 : $0 }
            // Said as it was decided: copies that are all in tidy folders weren't told apart by that
            let why = !tidy.isEmpty && tidy.count < files.count ? "In a tidy folder"
                : among.contains { depth($0.path) > depth(best.path) } ? "Nearest the top folder" : "The oldest"
            return Pick(id: best.id, why: why)
        }
    }

    /// A place, or a name, that says a file is a copy left behind: Downloads, a backup, "photo (2).jpg".
    static func isMessy(_ path: String) -> Bool {
        let low = path.lowercased()
        if low.contains("copy.") || low.contains(" (") && low.contains(#/ \([0-9]+\)\./#) { return true }
        return low.split(separator: "/").contains { leftovers.contains(String($0)) }
    }

    private static let leftovers: Set<String> = [
        "download", "downloads", "backup", "backups", "copy", "copies", "old", "temp", "tmp", "desktop",
        "duplicate", "duplicates", "to_delete", "_to_delete", "untitled folder",
    ]

    /// How deep a path goes: one for a file in the top folder.
    static func depth(_ path: String) -> Int { path.split(separator: "/", omittingEmptySubsequences: false).count }

    /// The copies that count: those in folders the account said never count (backups, mostly) are
    /// left out, and with them a set that has only one copy left.
    static func counted(_ sets: [DuplicateSet], without folders: [String]) -> [DuplicateSet] {
        let left = folders.map { $0.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/" }
        return sets.compactMap { set in
            var set = set
            set.files.removeAll { file in left.contains { file.path.hasPrefix($0) } }
            set.copies = set.files.count
            set.wasted = Int64(max(0, set.copies - 1)) * set.size
            return set.copies > 1 ? set : nil
        }
    }

    /// Which of the files ticked in Clean-up can go now, by the plan as the NAS has it `now`, and
    /// which have to wait for the plan after that.
    ///
    /// A file goes only while it's still listed for a reason it was ticked for. Since the page was
    /// read the copy that was to stay may have gone, and this one be the last. And "Extra copies" and
    /// "Similar photos" each keep one without a look at the other: between them they can list every
    /// copy of a photo there is. With both ticked the copies go first, and what's only like another
    /// photo waits until the NAS has worked out again which one stays.
    static func lots(of ticked: [Int], shown: CleanupPlan, now: CleanupPlan) -> (next: [Int], later: [Int]) {
        let before = shown.reasons, after = now.reasons
        let still = ticked.filter { !before[$0, default: []].isDisjoint(with: after[$0, default: []]) }
        guard still.contains(where: { after[$0, default: []].contains("duplicates") }) else { return (still, []) }
        return (still.filter { after[$0] != ["similar"] }, still.filter { after[$0] == ["similar"] })
    }

    /// "12.2 MP": how many millions of dots a photo has, as the web app writes it.
    static func megapixels(_ dots: Int?) -> String? {
        guard let dots, dots > 0 else { return nil }
        let tenths = Int((Double(dots) / 100_000).rounded())
        return (tenths % 10 == 0 ? "\(tenths / 10)" : "\(tenths / 10).\(tenths % 10)") + " MP"
    }

    /// What two folders have to do with each other, in the web app's words.
    static func relation(_ pair: DuplicatePair) -> String {
        switch (pair.aInsideB, pair.bInsideA) {
        case (true, true): "The same files in both"
        case (true, false): "Everything in the first is also in the second"
        case (false, true): "Everything in the second is also in the first"
        case (false, false): "Some files in both"
        }
    }
}
