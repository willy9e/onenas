import Foundation

// What the pages that file things by themselves ask the NAS: the owner's filing rules and
// automations, the reminders of one file, and the record of every move OneNAS made, with the way
// to take a move back. The web app's Rules, Automations and History.

/// The types of those pages, under one name so none can collide with another page's.
enum Filing {
    // ---------------------------------------------------------------- filing rules

    /// A filing rule: what it looks for in a file, and what it does to one that matches.
    struct Rule: Decodable, Sendable, Identifiable, Hashable {
        /// 0 for one that hasn't been saved yet.
        var id: Int
        var name: String
        var enabled: Bool
        /// Where it looks: "any", "name", "path" or "text".
        var field: String
        /// How it matches: "contains", "regex", or "ext" for a list of file endings.
        var matchType: String
        var pattern: String
        var setCategory: String?
        var addTags: [String]
        /// A file that matches is offered this folder in Review.
        var targetFolder: String?
        /// Rules are tried lowest first, and the first that matches wins.
        var priority: Int

        /// A rule as the web's form starts one.
        static let blank = Rule(id: 0, name: "", enabled: true, field: "any", matchType: "contains", pattern: "",
                                setCategory: nil, addTags: [], targetFolder: nil, priority: 100)

        var isNew: Bool { id == 0 }

        /// What the NAS is sent to make, change or try the rule: the web form's fields under the
        /// NAS's names. An empty category or folder is how the form says "none".
        var body: J {
            ["name": .s(name), "enabled": .b(enabled), "field": .s(field), "match_type": .s(matchType), "pattern": .s(pattern),
             "set_category": .s(setCategory ?? ""), "add_tags": .strings(addTags), "target_folder": .s(targetFolder ?? ""),
             "priority": .i(priority)]
        }
    }

    /// How many of the files already on the NAS a rule or an automation matches, with a few of
    /// the newest.
    struct Matches: Decodable, Sendable, Equatable {
        /// One of the files that match.
        struct Found: Decodable, Sendable, Identifiable, Hashable {
            var id: Int
            var path: String
        }

        var matched: Int
        var sample: [Found]
    }

    /// What applying a rule to the files already here did: how many matched, how many got its
    /// category and tags, and how many moves it sent to Review.
    struct Applied: Decodable, Sendable, Equatable {
        var matched: Int
        var updated: Int
        var suggested: Int
    }

    // ---------------------------------------------------------------- automations

    /// Something OneNAS does by itself when a file arrives that matches. The owner's.
    struct Automation: Sendable, Identifiable, Hashable {
        /// Which files it's for. Any part left empty isn't asked about.
        struct Match: Sendable, Hashable {
            /// Where it looks for the words: "any", "name", "path" or "text".
            var field = "any"
            /// "contains", "regex", or "ext" for a list of file endings.
            var matchType = "contains"
            var pattern = ""
            var folder = ""
            /// The category the AI gave the file.
            var category = ""
        }

        /// What it does. The NAS keeps only what was asked for, so everything can be missing.
        struct Actions: Decodable, Sendable, Hashable {
            /// Where the file goes. "{year}" and "{month}" stand for the document's date.
            var folder: String?
            /// The move waits in Review for a yes.
            var review: Bool?
            var category: String?
            var addTags: [String]?
            /// Days before the file's end date to remind the owner.
            var remindBefore: Int?
            /// Days after the file arrived to remind the owner.
            var remindAfter: Int?
            /// What the reminder or the alert says.
            var note: String?
            var notify: Bool?
        }

        /// A file it was done for: when, and what was done, in the NAS's words.
        struct Run: Decodable, Sendable, Identifiable, Hashable {
            var at: Date?
            var said: String
            /// The file's.
            var id: Int
            var name: String
        }

        /// 0 for one that hasn't been saved yet.
        var id: Int
        var name: String
        var enabled = true
        var match = Match()
        var actions = Actions()
        /// How many files it has been done for.
        var times = 0
        /// The latest five of them, newest first.
        var recent: [Run] = []

        var isNew: Bool { id == 0 }

        /// What the NAS is sent to make, change or try it. Of the actions only what's set goes,
        /// which is also all the NAS keeps.
        var body: J {
            var act: [String: J] = [:]
            if let folder = actions.folder, !folder.isEmpty {
                act["folder"] = .s(folder)
                act["review"] = .b(actions.review == true)
            }
            if let category = actions.category, !category.isEmpty { act["category"] = .s(category) }
            if let tags = actions.addTags, !tags.isEmpty { act["add_tags"] = .strings(tags) }
            if let days = actions.remindBefore { act["remind_before"] = .i(days) }
            if let days = actions.remindAfter { act["remind_after"] = .i(days) }
            if let note = actions.note, !note.isEmpty { act["note"] = .s(note) }
            if actions.notify == true { act["notify"] = .b(true) }
            return ["name": .s(name), "enabled": .b(enabled),
                    "match": ["field": .s(match.field), "match_type": .s(match.matchType), "pattern": .s(match.pattern),
                              "folder": .s(match.folder), "category": .s(match.category)],
                    "actions": .o(act)]
        }
    }

    // ---------------------------------------------------------------- a file's reminders

    /// A reminder about one file: on a day, or some days before the file ends.
    struct Reminder: Decodable, Sendable, Identifiable, Hashable {
        var id: Int
        /// What it's about. Empty when nothing was said.
        var text: String
        /// The day it was set for, or...
        var onDate: Date?
        /// ...how many days before the file's end date.
        var beforeDays: Int?
        /// When its alert went out.
        var sentAt: Date?
        /// The day it comes due. Nil while it counts back from an end date the file doesn't have.
        var due: Date?
    }

    // ---------------------------------------------------------------- the moves OneNAS made

    /// A file that was moved or renamed, or a folder that went to the Trash or came back, and
    /// whether that was undone.
    struct Move: Decodable, Sendable, Identifiable, Hashable {
        var id: Int
        /// The file, when the move was of one OneNAS knows.
        var itemId: Int?
        var fromPath: String
        var toPath: String
        var movedAt: Date
        var undoneAt: Date?
        /// The moves of one bulk rename share this, and can be undone together.
        var batch: String?
    }

    /// What undoing a bulk rename did: how many names went back, and which couldn't.
    struct BatchUndone: Decodable, Sendable, Equatable {
        /// A move that couldn't be undone, and why, in the NAS's words.
        struct Skipped: Decodable, Sendable, Equatable {
            var id: Int
            var reason: String
        }

        var done: Int
        var skipped: [Skipped]
    }

    /// How many days back this account's History goes: the web app's option, 90 unless it was
    /// changed. The NAS keeps it between 7 and 3,650.
    static func historyDays(_ config: ServerConfig?) -> Int {
        guard case .number(let days)? = config?.option("history.days"), days.isFinite else { return 90 }
        return Int(min(3650, max(7, days)))
    }
}

// The NAS writes every part of a match and counts the runs itself. Read with what the web's form
// starts from where a part is missing, so one odd automation can't keep the whole list from showing.
extension Filing.Automation.Match: Decodable {
    private enum Keys: String, CodingKey {
        case field, matchType, pattern, folder, category
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        self.init(field: try c.decodeIfPresent(String.self, forKey: .field) ?? "any",
                  matchType: try c.decodeIfPresent(String.self, forKey: .matchType) ?? "contains",
                  pattern: try c.decodeIfPresent(String.self, forKey: .pattern) ?? "",
                  folder: try c.decodeIfPresent(String.self, forKey: .folder) ?? "",
                  category: try c.decodeIfPresent(String.self, forKey: .category) ?? "")
    }
}

extension Filing.Automation: Decodable {
    private enum Keys: String, CodingKey {
        case id, name, enabled, match, actions, times, recent
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        self.init(id: try c.decode(Int.self, forKey: .id),
                  name: try c.decode(String.self, forKey: .name),
                  enabled: try c.decode(Bool.self, forKey: .enabled),
                  match: try c.decode(Match.self, forKey: .match),
                  actions: try c.decode(Actions.self, forKey: .actions),
                  times: try c.decodeIfPresent(Int.self, forKey: .times) ?? 0,
                  recent: try c.decodeIfPresent([Run].self, forKey: .recent) ?? [])
    }
}

extension OneNASClient {
    /// Asks for something the NAS may work on for longer than the half minute every other request is
    /// given: trying a rule looks through the text of every file, twice, for up to 15 seconds each,
    /// and applying one, or undoing a bulk rename, goes through its files one by one. The web page
    /// waits as long as it takes.
    private func askPatiently<T: Decodable>(_ path: String, _ body: J = [:], seconds: TimeInterval) async throws -> T {
        let configuration = Self.configuration()
        configuration.timeoutIntervalForRequest = seconds
        let patient = URLSession(configuration: configuration)
        defer { patient.finishTasksAndInvalidate() }
        var req = request(path, method: "POST")
        req.timeoutInterval = seconds
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        let (data, http) = try await OneNASClient(base: base, token: token, session: patient).send(req)
        try Self.check(http, data)
        return try Self.decode(data)
    }

    // Filing rules. Any account that sees every folder may read the list; making, changing,
    // trying and applying one are the owner's (accounts.py).
    func filingRules() async throws -> [Filing.Rule] { try await get("/api/rules") }
    /// Both answer with the rule as the NAS kept it.
    func makeRule(_ rule: Filing.Rule) async throws -> Filing.Rule { try await ask("/api/rules", rule.body) }
    func changeRule(_ rule: Filing.Rule) async throws -> Filing.Rule { try await ask("/api/rules/\(rule.id)", method: "PUT", rule.body) }
    func deleteRule(_ id: Int) async throws { try await act("/api/rules/\(id)", method: "DELETE") }
    /// How many files a rule would match, saved or not. Nothing is changed.
    func testRule(_ rule: Filing.Rule) async throws -> Filing.Matches {
        try await askPatiently("/api/rules/test", rule.body, seconds: 45)
    }
    /// Gives the rule's category and tags to every file already here that matches (20,000 at most),
    /// and sends its moves to Review.
    func applyRule(_ id: Int) async throws -> Filing.Applied { try await askPatiently("/api/rules/\(id)/apply", seconds: 300) }

    // Automations. All of it is the owner's.
    func automations() async throws -> [Filing.Automation] { try await get("/api/automations") }
    func makeAutomation(_ automation: Filing.Automation) async throws { try await act("/api/automations", automation.body) }
    func changeAutomation(_ automation: Filing.Automation) async throws {
        try await act("/api/automations/\(automation.id)", method: "PUT", automation.body)
    }
    func deleteAutomation(_ id: Int) async throws { try await act("/api/automations/\(id)", method: "DELETE") }
    /// How many files already here match, whatever it would do to them. Nothing is changed.
    func testAutomation(_ automation: Filing.Automation) async throws -> Filing.Matches {
        try await askPatiently("/api/automations/test", automation.body, seconds: 45)
    }
    /// Has it look at the files already here too. The NAS works through them in the background.
    func runAutomationOnExisting(_ id: Int) async throws { try await act("/api/automations/\(id)/existing") }

    // A file's reminders. Reading is for accounts that see every folder; adding and removing for
    // the owner and editors.
    func reminders(item id: Int) async throws -> [Filing.Reminder] { try await get("/api/items/\(id)/reminders") }
    /// A reminder on `day`, or `before` days ahead of the file's end date when no day is given.
    /// Answers with the file's reminders as they are now.
    func addReminder(item id: Int, text: String, on day: Date?, before: Int?) async throws -> [Filing.Reminder] {
        let on: J = day.map { .s(Dates.dayText($0)) } ?? .null
        // A day wins over a count, as in the web's form
        let count: J = day == nil ? (before.map(J.i) ?? .null) : .null
        return try await ask("/api/items/\(id)/reminders", ["text": .s(text), "on_date": on, "before_days": count])
    }
    func removeReminder(_ id: Int) async throws { try await act("/api/reminders/\(id)", method: "DELETE") }

    // History. Reading is for accounts that see every folder; undoing for the owner and editors.
    /// The moves of the last `days` days (1 to 3,650), newest first, `limit` at most (1 to 2,000).
    func moveRecords(days: Int, limit: Int = 300) async throws -> [Filing.Move] {
        try await get("/api/moves", ["days": String(days), "limit": String(limit)])
    }
    /// Puts a file back where it was. The NAS says why when it can't (409).
    func undoMoveRecord(_ id: Int) async throws { try await act("/api/moves/\(id)/undo") }
    /// Undoes every move of one bulk rename that hasn't been undone yet: up to 2,000, one by one.
    func undoMoveRecords(batch: String) async throws -> Filing.BatchUndone {
        try await askPatiently("/api/moves/batch/\(batch)/undo", seconds: 180)
    }
}
