import Foundation

// What Review asks the NAS once it shows more than everything that waits: the list and its groups
// kept to some of it, the views saved of that, a rule made from one suggestion, and many decisions
// taken back at once. And what the Trash is asked for several things together.

extension Filing {
    // ---------------------------------------------------------------- what Review is kept to

    /// What Review's groups go by, under the names the NAS and the account's option have for it.
    enum Grouping: String, CaseIterable, Sendable {
        /// The folder the files would go to.
        case to
        /// The folder they're in now.
        case from
        case category
    }

    /// Which of the waiting suggestions Review shows, and what their groups go by: the web app's
    /// filters, and what a saved view holds.
    struct Filter: Hashable, Sendable {
        /// How sure OneNAS is, as shares of 1. A suggestion at `most` is left out already: "under 70%"
        /// and "70% and more" have none in common.
        struct Sure: Hashable, Sendable {
            var least = 0.0
            var most = 1.0
        }

        var by = Grouping.to
        var sure = Sure()
        /// "document", "image", "video" or "other". "" is every type.
        var kind = ""
        /// Words in the name of the folder a file is in now.
        var folder = ""
        /// Words in the file's name.
        var words = ""

        /// Something that waits may be left out. How the rest is grouped leaves nothing out.
        var isFiltered: Bool { self != Filter(by: by) }

        /// The filters as the NAS takes them with a question. One that's off isn't mentioned.
        var params: [String: String] {
            var all: [String: String] = [:]
            if sure.least > 0 { all["min_conf"] = String(sure.least) }
            if sure.most < 1 { all["max_conf"] = String(sure.most) }
            if !kind.isEmpty { all["kind"] = kind }
            if !folder.isEmpty { all["src"] = folder }
            if !words.isEmpty { all["q"] = words }
            return all
        }
    }

    /// Suggestions the NAS is to find for itself, there being more than a page lists: all that a
    /// filter lets through, or those in one of its groups.
    struct Lot: Hashable, Sendable {
        var filter: Filter
        /// The group's name as the NAS gave it: "" is the top folder. Nil is every group.
        var group: String?
        /// The newest of them there was when they were counted. What has come in since isn't one of them. Nil
        /// with a NAS that doesn't say (`SuggestionGroups.newest`): that one takes what's waiting when it's asked.
        var upto: Int?

        /// What the NAS is sent to decide them all.
        var body: J {
            var all = filter.params.mapValues(J.s)
            if let group {
                all["by"] = .s(filter.by.rawValue)
                all["key"] = .s(group)
            } else {
                all["all"] = true
            }
            if let upto { all["upto"] = .i(upto) }
            return .o(all)
        }

        /// How many the NAS decides at one press, the surest first. For more it's pressed again.
        static let most = 5000
    }

    /// A filter under a name of its own. The NAS keeps one list of them for everybody who has Review.
    struct SavedView: Hashable, Sendable {
        /// All that the NAS keeps of it. The whole list goes back when one is added or taken away, and
        /// with it whatever a newer NAS keeps that this app doesn't know.
        var kept: [String: PrefValue]

        init(_ kept: [String: PrefValue]) { self.kept = kept }

        init(name: String, filter: Filter) {
            kept = ["name": .text(name), "by": .text(filter.by.rawValue), "min": .number(filter.sure.least), "max": .number(filter.sure.most),
                    "kind": .text(filter.kind), "src": .text(filter.folder), "q": .text(filter.words)]
        }

        var name: String { kept["name"]?.text ?? "" }

        /// What it shows. The NAS leaves out what isn't filtered by.
        var filter: Filter {
            func share(_ key: String, else usual: Double) -> Double {
                if case .number(let share) = kept[key] { share } else { usual }
            }
            return Filter(by: Grouping(rawValue: kept["by"]?.text ?? "") ?? .to,
                          sure: .init(least: share("min", else: 0), most: share("max", else: 1)),
                          kind: kept["kind"]?.text ?? "", folder: kept["src"]?.text ?? "", words: kept["q"]?.text ?? "")
        }

        /// How many the NAS keeps, and how long a name it takes. It leaves out what's over without a word.
        static let most = 30, longest = 60

        /// The list with one more. When it has just that one already it stays as it is: it was saved by
        /// a go whose answer got lost.
        static func adding(_ new: SavedView, to list: [SavedView]) throws -> [SavedView] {
            if list.contains(where: { $0.name == new.name && $0.filter == new.filter }) { return list }
            guard list.count < most else { throw APIError.notAllowed("There can be \(most) views. Delete one you don't use first.") }
            return list + [new]
        }
    }

    // ---------------------------------------------------------------- what comes of a decision

    /// What the NAS says of a suggestion that doesn't wait any more.
    static let notWaiting = "suggestion not pending"

    /// A rule OneNAS could make from one suggestion: "files from Acme Energy" always go to a folder.
    struct RuleOffer: Decodable, Sendable, Hashable {
        /// Which files it would be for, in the NAS's words.
        var describe: String
        var folder: String
        /// How many others that wait in Review it would send there too.
        var waiting: Int
    }

    /// A rule that was made from a suggestion.
    struct RuleMade: Decodable, Sendable, Equatable {
        var id: Int
        var name: String
        /// How many of those that wait go to its folder now.
        var retargeted: Int
    }

    /// What taking back many decisions did.
    struct Reopened: Decodable, Sendable, Equatable {
        /// One that couldn't be taken back, and why, in the NAS's words.
        struct Skipped: Decodable, Sendable, Equatable {
            var id: Int
            var reason: String
        }

        /// How many wait in Review again, and for how many of them the file moved back.
        var done: Int
        var movedBack: Int
        var skipped: Int
        /// The first few of those skipped.
        var why: [Skipped]
    }
}

extension Filing.SavedView: Codable {
    // As a value of its own, not through a container with keys: that would rewrite the NAS's names
    init(from decoder: Decoder) throws { self.init(try decoder.singleValueContainer().decode([String: PrefValue].self)) }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        try c.encode(kept)
    }
}

extension String {
    /// A path byte by byte, which is how the NAS and its disks tell one from another. An "ü" can be
    /// written as one sign, or as a "u" and two dots: to Swift those are equal, there they're two files.
    var onDisk: [UInt8] { Array(utf8) }
}

extension TrashList {
    /// These are all there is. The NAS stops listing at five thousand.
    var isWhole: Bool { more.map { $0 <= 0 } ?? (items.count < 5000) }
    /// How many things are in it, as far as the NAS says.
    var count: Int { total ?? items.count }
}

extension Tidy {
    /// What came of putting several things back from the Trash.
    struct Returned: Sendable, Equatable {
        /// How many are back, and how many couldn't be.
        var done: Int
        var left = 0
        /// How many weren't in the Trash any more: somebody else put them back, or deleted them for good.
        var gone = 0
        /// Why, for the first of those that couldn't be: "path: why".
        var errors: [String] = []
    }

    /// What was deleted from the Trash for good: how many things, and the room they took.
    struct Deleted: Decodable, Sendable, Equatable {
        var deleted: Int
        var bytes: Int64
    }
}

extension OneNASClient {
    // Review. Reading is for accounts that see every folder, deciding for the owner and editors.

    /// What a filter lets through, most confident first, or only what's in one of its groups: `limit`
    /// at most, which the NAS takes up to 1,000.
    func waiting(_ filter: Filing.Filter, in group: String? = nil, limit: Int) async throws -> [QueueRow] {
        var params = filter.params
        params["limit"] = String(limit)
        if let group {
            params["by"] = filter.by.rawValue
            params["key"] = group
        }
        return try await get("/api/suggestions", params)
    }

    /// The groups of what a filter lets through, the biggest 200, and how many wait whatever it is.
    func waitingGroups(_ filter: Filing.Filter) async throws -> SuggestionGroups {
        try await get("/api/suggestions/groups", filter.params.merging(["by": filter.by.rawValue]) { $1 })
    }

    /// Approves or rejects ("approve", "reject") all of a lot, up to 5,000 of them: as it was counted, or,
    /// with a NAS that can't tell, as it stands when it's asked. Each goes where OneNAS suggested.
    func bulk(_ action: String, lot: Filing.Lot) async throws -> BulkResult {
        try await ask("/api/suggestions/bulk", ["action": .s(action), "group": lot.body], within: Self.movingFiles)
    }

    /// Approves one, in plain words when it was decided already: on the web since the list was read, or
    /// by a go whose answer got lost.
    func approveOne(_ suggestion: Int, to path: String) async throws {
        do {
            try await approve(suggestion, to: path)
        } catch APIError.server(_, Filing.notWaiting) {
            throw APIError.notFound("That one was decided already.")
        }
    }

    func savedViews() async throws -> [Filing.SavedView] { try await get("/api/review/views") }
    /// The whole list, in place of the one the NAS has. Answers with it as it's kept now.
    func keepViews(_ views: [Filing.SavedView]) async throws -> [Filing.SavedView] {
        try await call("/api/review/views", method: "PUT", json: views)
    }

    /// What a rule for files like a suggestion's would be, if they always went to `folder`. The NAS
    /// says no, and why, when there's nothing about the file to go by. It counts what else would
    /// match, and isn't waited for longer than somebody looks at a card.
    func ruleOffer(for suggestion: Int, into folder: String) async throws -> Filing.RuleOffer {
        try await get("/api/suggestions/\(suggestion)/rule", ["folder": folder], within: 15)
    }
    /// Makes that rule, and sends what waits and matches it to its folder too. The owner's.
    func makeRule(from suggestion: Int, into folder: String) async throws -> Filing.RuleMade {
        try await ask("/api/suggestions/\(suggestion)/rule", ["folder": .s(folder)], within: 60)
    }

    /// What was decided, newest first, a hundred at a time: "approved", "rejected", "failed" or ""
    /// for all, and with `words` only files whose old or new path has them.
    func decisions(status: String, words: String, offset: Int = 0) async throws -> ReviewHistory {
        try await get("/api/suggestions/history", ["status": status, "q": words, "limit": "100", "offset": String(offset)])
    }

    /// Takes one decision back: the suggestion waits in Review again. True when its file was moved
    /// back for it.
    func reopen(_ suggestion: Int) async throws -> Bool {
        struct Reply: Decodable { var result: String }
        let reply: Reply = try await ask("/api/suggestions/\(suggestion)/undo", within: Self.movingFiles)
        return reply.result.hasPrefix("moved back")
    }

    /// Takes these back, 5,000 at most, newest first. One that can't be is passed over.
    func reopen(_ suggestions: [Int]) async throws -> Filing.Reopened {
        try await ask("/api/suggestions/undo", ["ids": .ints(suggestions)], within: Self.movingFiles)
    }

    /// Takes back all that `decisions` lists for the same choices, the newest 5,000.
    func reopen(status: String, words: String) async throws -> Filing.Reopened {
        try await ask("/api/suggestions/undo", ["filter": ["status": .s(status), "q": .s(words)]], within: Self.movingFiles)
    }

    // The Trash. Putting back is for the owner and editors, deleting for good the owner's.

    /// Puts several things back where they were, and says how many it was. An older NAS stops
    /// at the first one that isn't in the Trash any more, and says nothing of those it had put back
    /// already: so it's asked what's there first, and only for that.
    func putBack(_ paths: [String]) async throws -> Tidy.Returned {
        let there = Set(try await trashList().items.map(\.path.onDisk))
        let left = paths.filter { there.contains($0.onDisk) }
        guard !left.isEmpty else {
            throw APIError.notFound(paths.count == 1 ? "It's not in the Trash any more." : "They're not in the Trash any more.")
        }
        var all = Tidy.Returned(done: 0, gone: paths.count - left.count)
        for lot in Self.lots(of: left, most: 2000) {
            let back = try await bringBack(lot), done = back.paths?.count ?? 0
            all.done += done
            all.left += lot.count - done
            all.errors += back.errors ?? []
        }
        return all
    }

    /// Deletes several things for good. What isn't in the Trash any more is passed over.
    func deleteTrash(_ paths: [String]) async throws -> Tidy.Deleted {
        var all = Tidy.Deleted(deleted: 0, bytes: 0)
        for lot in Self.lots(of: paths, most: 5000) {
            let one: Tidy.Deleted = try await ask("/api/trash/delete", ["paths": .strings(lot)], within: Self.movingFiles)
            all.deleted += one.deleted
            all.bytes += one.bytes
        }
        return all
    }

    /// Empties the Trash: everything `trash` lists is deleted for good, and nothing that came in since,
    /// which whoever said yes hasn't seen there. Only when there may be more than it lists is it left
    /// to the NAS to look.
    func empty(_ trash: TrashList) async throws -> Tidy.Deleted {
        if trash.isWhole { return try await deleteTrash(trash.items.map(\.path)) }
        return try await ask("/api/trash/delete", ["all": true], within: Self.movingFiles)
    }

    /// A list cut into as many as the NAS takes at a time: it leaves out what's over without a word.
    static func lots<One>(of all: [One], most: Int) -> [[One]] {
        stride(from: 0, to: all.count, by: most).map { Array(all[$0..<min($0 + most, all.count)]) }
    }
}
