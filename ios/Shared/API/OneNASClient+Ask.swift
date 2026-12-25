import Foundation

// Ask's corner of the API: questions answered from this account's own files, sent a piece at a time
// as the AI on the NAS writes them, and changes to files asked for in words.

/// What Ask sends and gets back and, in the app, what its page is built from. One name for all of
/// it, so nothing of Ask's can collide with another page's own.
enum Asking {
    /// One turn of a conversation, as the NAS reads it back to follow what "the year before" means.
    struct Message: Sendable, Equatable {
        /// "user" or "assistant"
        var role: String
        var content: String
    }

    /// A file an answer is drawn from. The answer names it by its number: "[2]".
    struct Source: Codable, Sendable, Identifiable, Hashable {
        var n: Int
        var id: Int
        var title: String
        var path: String
    }

    /// A photo or a video found by what's in it, for a question like "photos with a dog in them" (OneNAS
    /// 0.23.18 and later). An older NAS only looks through the words it has about files.
    struct Picture: Codable, Sendable, Identifiable, Hashable {
        var id: Int
        var name: String
        /// "image" or "video"
        var kind: String?
        var sensitive: Bool?
    }

    /// What OneNAS itself added up for a "how much" question: the amounts on every document that
    /// matches, not only on the few the AI reads.
    struct Totals: Codable, Sendable, Hashable {
        struct Document: Codable, Sendable, Identifiable, Hashable {
            var id: Int
            var title: String
            /// Text here ("120.50"), where the rest of the API sends a number.
            var amount: TextOrNumber
            /// The day on the document, else the day its file last changed: "2026-03-14".
            var date: String?
        }
        /// What the documents had to mention.
        var words: [String]
        var years: [Int]
        /// The stretches of days it's of, each its first and its last: what "last month" came to. Nil
        /// from an older NAS.
        var days: [[String]]?
        /// How many documents, and what they come to.
        var n: Int
        var sum: Double
        /// By year, oldest first once sorted; documents with no date are under "None".
        var byYear: [String: Double]
        /// There were more than the NAS counts in one go.
        var capped: Bool?
        /// The newest of them, up to 40.
        var items: [Document]
    }

    /// One line of an answer as it streams: the files it's drawn from, then a total if the question
    /// wants one, then its words a few at a time, then that it's done. A question for photos gets those.
    struct Line: Decodable, Sendable {
        var sources: [Source]?
        /// Best first, or the newest first of a person's.
        var photos: [Picture]?
        var totals: Totals?
        /// The next few words.
        var t: String?
        var error: String?
        var done: Bool?

        /// Each part is read on its own: a total in a shape this app doesn't know must not cost the
        /// files that came with it.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            sources = try? c.decode([Source].self, forKey: .sources)
            photos = try? c.decode([Picture].self, forKey: .photos)
            totals = try? c.decode(Totals.self, forKey: .totals)
            t = try? c.decode(String.self, forKey: .t)
            error = try? c.decode(String.self, forKey: .error)
            done = try? c.decode(Bool.self, forKey: .done)
        }

        enum CodingKeys: String, CodingKey { case sources, photos, totals, t, error, done }
    }

    /// What a request to change files would do, with the files it means. Nothing has changed yet.
    struct Plan: Codable, Sendable, Hashable {
        /// "move", "tag" or "category"
        var kind: String
        /// The files as they were asked for: "2024 Duke bills".
        var what: String
        /// The folder, the tag or the category.
        var target: String
        var count: Int
        /// More match than the NAS changes in one go.
        var tooMany: Bool
        var ids: [Int]
        /// The first 50 of them.
        var items: [Change]
        /// The folder it keeps to. Nil when its files may be anywhere on the NAS.
        var folder: String?

        /// The same change to the files in one folder and no others. `paths` says where files are, by
        /// their numbers: the plan itself tells it of the first 50 only.
        func kept(to folder: String, paths: [Int: String]) -> Plan {
            let here = ids.compactMap { id in paths[id].map { (id: id, path: $0) } }.filter { $0.path.hasPrefix(folder + "/") }
            var plan = self
            plan.folder = folder
            plan.ids = here.map(\.id)
            plan.count = here.count
            plan.items = here.prefix(50).map { one in
                Change(id: one.id, path: one.path, to: kind == "move" ? "\(target)/\((one.path as NSString).lastPathComponent)" : target)
            }
            return plan
        }

        /// What is left of it to do, going by what the NAS says when it's asked for the same `now`.
        func left(by now: Plan) -> Plan {
            let asked = Set(ids)
            var plan = now
            plan.ids = now.ids.filter(asked.contains)
            plan.count = plan.ids.count
            plan.items = now.items.filter { asked.contains($0.id) }
            return plan
        }
    }

    /// One file in a plan, and where it would go (or the tag or category it would get).
    struct Change: Codable, Sendable, Identifiable, Hashable {
        var id: Int
        var path: String
        var to: String
    }

    /// What came of a plan that was said yes to.
    struct Applied: Codable, Sendable, Hashable {
        var done: Int
        /// The first twenty of what couldn't be done, and why.
        var errors: [String]
        /// How many it was in all. Nil from an older NAS.
        var failed: Int?
        /// For taking it back. Nil when nothing was changed.
        var actionId: Int?
        /// What History knows a move by.
        var batch: String?
        /// "Moved 12 file(s) into Bills/Duke"
        var message: String
    }

    /// Nothing at Ask's address: this NAS doesn't have the AI add-on.
    struct NotHere: Error {}
}

extension OneNASClient {
    /// Whether this NAS has Ask at all: it comes with the AI add-on. A NAS from before there were
    /// add-ons names none, and had Ask built in.
    func hasAsk() async throws -> Bool {
        struct Config: Decodable {
            struct Addon: Decodable { var id: String }
            var addons: [Addon]?
        }
        let config: Config = try await get("/api/config")
        return config.addons?.contains { $0.id == "ai" } ?? true
    }

    /// Asks a question and hands over each line of the answer as it arrives. `messages` is the
    /// conversation with the question last; `folder` keeps the answer to the files in one folder
    /// ("" is all of them). Returns whether the NAS said it was done, or the answer just stopped.
    /// Cancelling the task ends it on the NAS as well.
    func askQuestion(_ messages: [Asking.Message], folder: String, detailed: Bool,
                     hear: @MainActor @Sendable (Asking.Line) -> Void) async throws -> Bool {
        var body: [String: J] = [
            "messages": .a(messages.map { .o(["role": .s($0.role), "content": .s($0.content)]) }),
            "length": .s(detailed ? "detailed" : "short"),
        ]
        if !folder.isEmpty { body["folder"] = .s(folder) }
        let req = try askRequest("/api/ask", .o(body))
        do {
            let (bytes, reply) = try await Self.patient.bytes(for: req)
            guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
            guard http.statusCode == 200 else {
                if http.statusCode == 404 { throw Asking.NotHere() }
                var said = Data()
                for try await byte in bytes.prefix(1 << 14) { said.append(byte) }
                try Self.check(http, said)
                throw APIError.notOneNAS
            }
            for try await text in bytes.lines {
                // A line that isn't one of Ask's is passed over: the ones after it still count
                guard let line = try? Self.decoder.decode(Asking.Line.self, from: Data(text.utf8)) else { continue }
                await hear(line)
                if line.done == true { return true }
            }
            return false
        } catch let e as URLError {
            throw Self.askTrouble(e)
        }
    }

    /// What a request would change ("move all 2024 Duke bills into Bills/Duke"), or nil when it's an
    /// ordinary question. Changes nothing. Throws the NAS's words when it is a change and can't be
    /// made as asked: no such category, no such folder. `folder` keeps it to the files in one folder
    /// ("" is all of them).
    func askPlan(_ text: String, folder: String) async throws -> Asking.Plan? {
        struct Reply: Decodable { var action: Asking.Plan? }
        let reply: Reply = try await ask("/api/ask/plan", ["text": .s(text), "folder": .s(folder)])
        // A NAS that has learned to keep a change to a folder says so. Any other has looked through
        // all its files, and which of what it found is in the folder is worked out here.
        guard let plan = reply.action, !folder.isEmpty, plan.folder != folder, let paths = try await askPaths(of: plan, in: folder) else {
            return reply.action
        }
        return plan.kept(to: folder, paths: paths)
    }

    /// Where a plan's files are, as far as it takes to tell those in a folder from the rest. Nil for a
    /// folder with so many files that it isn't worth the wait to go through them all.
    private func askPaths(of plan: Asking.Plan, in folder: String) async throws -> [Int: String]? {
        guard plan.ids.count > plan.items.count else { return Dictionary(plan.items.map { ($0.id, $0.path) }) { a, _ in a } }
        var paths: [Int: String] = [:]
        for page in 0..<10 {
            let some: SearchResult = try await get("/api/search", ["folder": folder, "sort": "added", "limit": "300", "offset": String(page * 300)])
            guard some.total <= 3000 else { return nil }
            for file in some.results { paths[file.id] = file.path }
            if some.results.count < 300 { break }
        }
        return paths
    }

    /// Does what a request says, to the files its plan named and no others.
    func askApply(_ text: String, plan: Asking.Plan) async throws -> Asking.Applied {
        try await ask("/api/ask/apply", ["text": .s(text), "ids": .ints(plan.ids), "folder": .s(plan.folder ?? "")], within: Self.movingFiles)
    }

    /// Takes back a change made by asking, and says how many files were put back as they were. Moved
    /// files go back the way History takes them there: asked that way, the NAS says which of them
    /// couldn't go and why, and lets it be tried again.
    func askUndo(_ applied: Asking.Applied) async throws -> Filing.BatchUndone {
        struct Reply: Decodable { var undone: Int }
        if let batch = applied.batch { return try await undoMoveRecords(batch: batch) }
        guard let action = applied.actionId else { return .init(done: 0, skipped: []) }
        let reply: Reply = try await ask("/api/ask/actions/\(action)/undo", within: Self.movingFiles)
        return .init(done: reply.undone, skipped: [])
    }

    // ---------------------------------------------------------------- waiting longer than usual

    /// How long an answer is waited for on a silent NAS. The NAS itself gives the AI ten minutes to say
    /// something (a big model on a small computer can need several) and then says so in words: a
    /// little more than that, and it's the NAS's words that are shown.
    private static let askPatience: TimeInterval = 660

    /// A session for that: the client's own gives up after half a minute of silence.
    private static let patient: URLSession = {
        let c = configuration()
        c.timeoutIntervalForRequest = askPatience
        return URLSession(configuration: c)
    }()

    private func askRequest(_ path: String, _ body: J) throws -> URLRequest {
        var req = request(path, method: "POST")
        req.timeoutInterval = Self.askPatience
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        return req
    }

    /// Why nothing came, in the client's words.
    private static func askTrouble(_ e: URLError) -> any Error {
        switch e.code {
        case .cancelled: CancellationError()
        case .notConnectedToInternet, .dataNotAllowed: APIError.unreachable("This iPhone isn't connected to a network.")
        case .timedOut: APIError.unreachable("OneNAS took too long to answer.")
        case .networkConnectionLost: APIError.unreachable("The connection to your OneNAS was lost.")
        case .cannotFindHost, .dnsLookupFailed, .cannotConnectToHost: APIError.unreachable("Your OneNAS isn't answering.")
        default: APIError.unreachable(e.localizedDescription)
        }
    }
}

/// This account's options for Ask, under the web's names for them (app/web/src/prefs.ts).
extension ServerConfig {
    /// The folder Ask is kept to until another is chosen. "" is everything.
    var askScope: String {
        (option("ask.scope")?.text ?? "").trimmingCharacters(in: CharacterSet(charactersIn: "/ "))
    }
    var askFoldsSources: Bool { option("ask.sources")?.text == "folded" }
    /// Thorough answers, not short ones.
    var askDetailed: Bool { option("ask.length")?.text == "detailed" }
    /// The conversation is still there when the page is opened again.
    var askKeeps: Bool { option("ask.keep")?.flag ?? true }
    /// Files may be changed by asking. What would change is always shown first.
    var askChanges: Bool { option("ask.changes")?.text != "off" }
}
