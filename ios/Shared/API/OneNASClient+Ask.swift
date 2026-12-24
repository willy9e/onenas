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
    /// wants one, then its words a few at a time, then that it's done.
    struct Line: Decodable, Sendable {
        var sources: [Source]?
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
            totals = try? c.decode(Totals.self, forKey: .totals)
            t = try? c.decode(String.self, forKey: .t)
            error = try? c.decode(String.self, forKey: .error)
            done = try? c.decode(Bool.self, forKey: .done)
        }

        enum CodingKeys: String, CodingKey { case sources, totals, t, error, done }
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
        var errors: [String]
        /// For taking it back. Nil when nothing was changed.
        var actionId: Int?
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
    /// made as asked: no such category, no such folder.
    func askPlan(_ text: String) async throws -> Asking.Plan? {
        struct Reply: Decodable { var action: Asking.Plan? }
        let reply: Reply = try await ask("/api/ask/plan", ["text": .s(text)])
        return reply.action
    }

    /// Does what a request says, to the files its plan named and no others.
    func askApply(_ text: String, ids: [Int]) async throws -> Asking.Applied {
        try await askAndWait("/api/ask/apply", ["text": .s(text), "ids": .ints(ids)])
    }

    /// Takes back a change made by asking. Returns how many files were put back as they were.
    func askUndo(_ action: Int) async throws -> Int {
        struct Reply: Decodable { var undone: Int }
        let reply: Reply = try await askAndWait("/api/ask/actions/\(action)/undo", [:])
        return reply.undone
    }

    /// Puts this account's options for Ask back to how OneNAS starts them.
    func resetAskOptions() async throws {
        let (data, http) = try await send(request("/api/prefs", ["section": "ask"], method: "DELETE"))
        try Self.check(http, data)
    }

    // ---------------------------------------------------------------- waiting longer than usual

    /// How long Ask waits on a silent NAS. The NAS itself gives the AI ten minutes to say something
    /// (a big model on a small computer can need several) and then says so in words: a little more
    /// than that, and it's the NAS's words that are shown.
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

    /// A change that can take the NAS minutes (two thousand files moved to another disk), waited for
    /// to the end: giving up on it early would leave nobody knowing whether it was made.
    private func askAndWait<T: Decodable>(_ path: String, _ body: J) async throws -> T {
        let req = try askRequest(path, body)
        do {
            let (data, reply) = try await Self.patient.data(for: req)
            guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
            try Self.check(http, data)
            return try Self.decode(data)
        } catch let e as URLError {
            throw Self.askTrouble(e)
        }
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
