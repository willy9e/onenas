import SwiftUI
import UniformTypeIdentifiers

// What Ask is made of: the conversation, kept while the app runs, and the pieces it's drawn with.
// All of it is under Asking, whose models and requests are in OneNASClient+Ask.swift.

// MARK: - The conversation

extension Asking {
    /// A question and what came of it, changing as the answer arrives.
    @MainActor @Observable
    final class Exchange: Identifiable {
        let id = UUID()
        let question: String
        /// The folder it was asked about. "" is everything.
        fileprivate(set) var folder = ""
        /// The answer, as much of it as has come.
        fileprivate(set) var words = ""
        fileprivate(set) var sources: [Source] = []
        /// The photos it found, for a question that wants to see some.
        fileprivate(set) var pictures: [Picture] = []
        fileprivate(set) var totals: Totals?
        /// The question asked for a change to files: what would be done, waiting for a yes.
        fileprivate(set) var plan: Plan?
        /// The change was made.
        fileprivate(set) var applied: Applied?
        /// The NAS was told to make it, and its answer got lost: it may be at it still, or done.
        fileprivate(set) var unheard = false
        /// And taken back: how many files are as they were, and which couldn't be.
        fileprivate(set) var putBack: Filing.BatchUndone?
        /// Still being answered.
        fileprivate(set) var waiting = true
        /// Being asked once more, by itself: the answer was cut off while the app was left.
        fileprivate(set) var again = false
        /// A change, or taking one back, is being carried out on the NAS.
        fileprivate(set) var working = false
        fileprivate(set) var stopped = false
        /// Why there's no answer, or not all of one.
        fileprivate(set) var trouble: String?
        /// It's the AI that didn't answer, and the owner may have to see to it.
        fileprivate(set) var aiFailed = false

        init(_ question: String) { self.question = question }

        /// A change made before its card went, to take it back all the same.
        fileprivate convenience init(_ made: Made) {
            self.init(made.question)
            plan = made.plan
            applied = made.applied
            waiting = false
        }

        func hear(_ line: Line, isOwner: Bool) {
            if let files = line.sources { sources = files }
            if let found = line.photos { pictures = found }
            if let sum = line.totals { totals = sum }
            if let more = line.t { words += more }
            if let said = line.error {
                trouble = Asking.trouble(said, begun: hasWords, isOwner: isOwner)
                aiFailed = true
            }
        }

        /// As it was before any of the answer came.
        fileprivate func startAgain() {
            again = true
            words = ""
            sources = []
            pictures = []
            totals = nil
            trouble = nil
            aiFailed = false
        }

        /// Photos were marked sensitive, or not, while they were looked at.
        fileprivate func keep(_ shots: [Shot]) {
            let marks = Dictionary(shots.map { ($0.id, $0.sensitive) }) { $1 }
            for i in pictures.indices { if let mark = marks["n\(pictures[i].id)"] { pictures[i].sensitive = mark } }
        }

        /// There's something to read, not just the blank line some models start with.
        var hasWords: Bool { words.contains { !$0.isWhitespace } }

        /// The change can be taken back, or what's left of it after some files couldn't go back.
        var canUndo: Bool { applied?.actionId != nil && putBack?.skipped.isEmpty != true }

        /// What it adds to the conversation the NAS is sent with the next question. A change to files
        /// adds nothing: the NAS looks for files by everything that was asked, and "move all 2024
        /// Duke bills" would have it find those again for a question about something else.
        fileprivate var past: (question: String, answer: String?)? {
            plan == nil ? (question, trouble == nil && hasWords ? words : nil) : nil
        }
    }

    /// Who a conversation belongs to: an account on a NAS. The account is nil until the NAS has said.
    struct Owner: Codable, Equatable, Sendable {
        var nas: String
        var account: String?
    }

    /// The last change made by asking, kept on this iPhone. The NAS gives the number that takes a
    /// change back in its answer and never again: with the card gone (a new conversation, the app
    /// ended by iOS), nothing else could undo a tag or a category. It's kept for a day. What undoing
    /// writes back is what each file had before, over whatever it was given since.
    struct Made: Codable, Equatable, Sendable {
        static let key = "askMade"
        var owner: Owner
        var question: String
        var plan: Plan
        var applied: Applied
        var at = Date.now

        func keep(in defaults: UserDefaults = .standard) {
            var made = self
            // Undoing goes by the number: the files themselves needn't be written down
            made.plan.ids = []
            made.plan.items = []
            defaults.set(try? JSONEncoder().encode(made), forKey: Self.key)
        }

        /// What this account can still take back.
        static func kept(for who: Owner, now: Date = .now, in defaults: UserDefaults = .standard) -> Made? {
            guard who.account != nil, let data = defaults.data(forKey: key), let made = try? JSONDecoder().decode(Made.self, from: data),
                  made.owner == who, now.timeIntervalSince(made.at) < 24 * 3600 else { return nil }
            return made
        }

        static func forget(in defaults: UserDefaults = .standard) { defaults.removeObject(forKey: key) }
    }

    /// The conversation. It's kept while the app runs, so an answer goes on arriving while its files
    /// are being looked at, or while another page is open, as it does in the web app.
    @MainActor @Observable
    final class Talk {
        static let shared = Talk()

        private(set) var exchanges: [Exchange] = []
        /// How often the conversation has begun anew.
        private(set) var starts = 0
        /// The last change that can still be taken back, for when its card has gone from the conversation.
        private(set) var made: Exchange?
        /// The folder chosen here to keep the questions to ("" is everything). Nil until one is:
        /// then it's the one in the account's options.
        private(set) var chosen: String?
        /// The folder this conversation has been about since its first question, so that changing the
        /// option halfway doesn't turn it into one about somewhere else.
        private var held: String?
        /// Whether this NAS has Ask at all. Nil until it has been asked.
        var hasAsk: Bool?
        private var owner: Owner?
        @ObservationIgnored private var task: Task<Void, Never>?
        /// How many answers, and changes being made, are waited for. Meanwhile the iPhone doesn't lock
        /// by itself: locked, it cuts the app off within the minute (see Hold), and an AI at home can
        /// take several.
        @ObservationIgnored private var awaited = 0 { didSet { Awake.stay(awaited > 0, for: "an answer") } }
        /// How often the app has been left. An answer that was cut off meanwhile is asked for again.
        @ObservationIgnored private var leaves = 0

        init(_ exchanges: [Exchange] = []) {
            self.exchanges = exchanges
            NotificationCenter.default.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.leaves += 1 }
            }
        }

        var isAsking: Bool { exchanges.last?.waiting == true }

        // ---------------------------------------------------------------- whose it is

        func isOf(_ who: Owner) -> Bool {
            guard let owner, owner.nas == who.nas else { return false }
            return owner.account == nil || owner.account == who.account
        }

        /// Says who is reading. Another account's questions, or another NAS's, are gone by then.
        func belong(to who: Owner) {
            if !isOf(who) {
                startOver()
                exchanges = []
                chosen = nil
                hasAsk = nil
                made = nil
            }
            owner = who
            guard made?.working != true else { return }
            // As it was left before the app was opened anew, unless it's too old by now, or was taken back
            let kept = Made.kept(for: who)
            if kept?.applied.actionId != made?.applied?.actionId { made = kept.map { Exchange($0) } }
        }

        // ---------------------------------------------------------------- what it's about

        /// The folder the next question is kept to. "" is everything.
        func scope(_ config: ServerConfig?) -> String { chosen ?? held ?? config?.askScope ?? "" }

        /// Keeps the questions to one folder, or "" for everything. As on the web, a conversation
        /// about somewhere else ends there: its answers would be read into the next one.
        func keep(to folder: String, was: String) {
            chosen = folder
            if folder != was { startOver() }
        }

        /// Photos were marked sensitive on this device, or the mark was taken off, on whichever page: every
        /// answer that has one of them goes by it. The conversation is kept, and the NAS isn't asked again.
        func mark(_ ids: Set<Int>, _ on: Bool) {
            for one in exchanges {
                for i in one.pictures.indices where ids.contains(one.pictures[i].id) && (one.pictures[i].sensitive == true) != on { one.pictures[i].sensitive = on }
            }
        }

        /// Photos went to the Trash from here: they're in no answer any more.
        func drop(_ ids: Set<Int>) {
            for one in exchanges where one.pictures.contains(where: { ids.contains($0.id) }) { one.pictures.removeAll { ids.contains($0.id) } }
        }

        /// Clears the conversation, but for a change to files that's being made this moment: how it
        /// went, and the way to take it back, are told in its place.
        func startOver() {
            starts += 1
            task?.cancel()
            exchanges.removeAll { !$0.working }
            held = nil
        }

        func remove(_ exchange: Exchange) { exchanges.removeAll { $0.id == exchange.id } }

        // ---------------------------------------------------------------- asking

        func ask(_ text: String, in session: Session) {
            let question = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !question.isEmpty, let client = session.client else { return }
            // The page doesn't send one while an answer is coming. One brought here from somewhere
            // else in the app is asked now, and the answer that was coming ends there.
            if let last = exchanges.last, last.waiting {
                stop()
                last.stopped = true
                last.waiting = false
            }
            let messages = Asking.messages(before: exchanges.compactMap(\.past), question: question)
            let exchange = Exchange(question)
            exchanges.append(exchange)
            task = Task {
                await answer(exchange, to: messages, from: client, in: session)
                exchange.waiting = false
            }
        }

        /// The same question again, for one that got no answer.
        func askAgain(_ exchange: Exchange, in session: Session) {
            guard !isAsking else { return }
            remove(exchange)
            ask(exchange.question, in: session)
        }

        func stop() { task?.cancel() }

        private func answer(_ exchange: Exchange, to messages: [Message], from client: OneNASClient, in session: Session) async {
            let leftBefore = leaves, hold = Hold()
            awaited += 1
            defer {
                awaited -= 1
                hold.end()
            }
            do {
                try await reach(client, in: session)
                // What this account may do, and its options, decide what is asked first and about what
                if session.config == nil { await session.refreshConfig() }
                try Task.checkCancellation()
                let folder = scope(session.config)
                held = folder
                exchange.folder = folder
                // "Move all 2024 Duke bills into Bills/Duke" is a change to files, and shown first
                if session.canEdit, session.config?.askChanges ?? true, let plan = try await planned(exchange.question, in: folder, from: client) {
                    exchange.plan = plan
                    return
                }
                let isOwner = session.config?.me.owner == true
                let finished = try await client.askQuestion(messages, folder: folder, detailed: session.config?.askDetailed ?? false) {
                    exchange.hear($0, isOwner: isOwner)
                }
                // With no file about it the NAS says so in a sentence, and doesn't add that it's done
                let saidAll = finished || (exchange.sources.isEmpty && exchange.hasWords)
                if !saidAll, exchange.trouble == nil { throw CutShort() }
                if !exchange.hasWords, exchange.trouble == nil {
                    exchange.trouble = "The AI gave no answer."
                    exchange.aiFailed = true
                }
            } catch is CancellationError {
                exchange.stopped = true
            } catch is NotHere {
                hasAsk = false
                exchange.trouble = "Ask needs the AI add-on."
            } catch APIError.notSignedIn {
                exchange.trouble = APIError.notSignedIn.localizedDescription
                // An answer takes a while: somebody may be signed in to another NAS by now
                session.ended(for: client)
            } catch {
                let lost = if case APIError.unreachable = error { true } else { false }
                // The app was left for longer than iOS lets it wait, and what the AI said meanwhile was
                // said to nobody. Whoever comes back for the answer finds it on its way again.
                if lost || error is CutShort, leaves != leftBefore {
                    guard await isOpenAgain() else { return exchange.stopped = true }
                    exchange.startAgain()
                    return await answer(exchange, to: messages, from: client, in: session)
                }
                if lost, session.client === client { session.wentQuiet() }
                exchange.trouble = error.localizedDescription
            }
        }

        /// The answer just ended, without the NAS saying that this was all of it.
        private struct CutShort: LocalizedError {
            var errorDescription: String? { "OneNAS stopped before the end of the answer." }
        }

        /// Waits until the app is in front again, and a moment more for the Wi-Fi to be back as well.
        /// False when the question was called off meanwhile.
        private func isOpenAgain() async -> Bool {
            do {
                while UIApplication.shared.applicationState == .background { try await Task.sleep(for: .milliseconds(500)) }
                try await Task.sleep(for: .seconds(1))
                return true
            } catch {
                return false
            }
        }

        /// Ask's requests are given minutes, for an AI that thinks and for changes to many files. A
        /// NAS that isn't there gets seconds: it's asked for a sign of life first.
        private func reach(_ client: OneNASClient, in session: Session) async throws {
            if session.away {
                guard await session.isBack() else {
                    try Task.checkCancellation()
                    throw APIError.unreachable("Your OneNAS isn't answering.")
                }
            } else {
                _ = try await Session.within(8) { try await client.health() }
            }
        }

        /// A NAS from before Ask could change files has nothing at that address: then it's a question.
        private func planned(_ text: String, in folder: String, from client: OneNASClient) async throws -> Plan? {
            do { return try await client.askPlan(text, folder: folder) } catch APIError.notFound { return nil }
        }

        // ---------------------------------------------------------------- changing files

        /// Does what a plan says, now that it was said yes to. Returns what went wrong, in words, or nil.
        func apply(_ exchange: Exchange, in session: Session) async -> String? {
            guard let plan = exchange.plan, exchange.applied == nil, !exchange.unheard, !exchange.working else { return nil }
            return await change(exchange, in: session) { client in
                do {
                    let applied = try await client.askApply(exchange.question, plan: plan)
                    exchange.applied = applied
                    // Somebody else may be signed in by now, and this isn't theirs to take back
                    if applied.actionId != nil, let owner, session.client === client {
                        made = exchange
                        Made(owner: owner, question: exchange.question, plan: plan, applied: applied).keep()
                    }
                } catch let error as APIError where Asking.mayBeDone(after: error) {
                    exchange.unheard = true
                    throw error
                }
            }
        }

        /// Looks how far a change has come whose answer got lost, by asking what is left of it to do.
        /// Changes nothing. Returns what went wrong, in words, or nil.
        func look(_ exchange: Exchange, in session: Session) async -> String? {
            guard let plan = exchange.plan, exchange.unheard, !exchange.working else { return nil }
            return await change(exchange, in: session) { client in
                guard let now = try await client.askPlan(exchange.question, folder: exchange.folder) else { return }
                let left = plan.left(by: now)
                exchange.plan = left
                // As much as the last time: nobody is at it, and it can be asked for again
                exchange.unheard = left.count < plan.count
            }
        }

        /// Takes a change back. Returns what went wrong, in words, or nil.
        func undo(_ exchange: Exchange, in session: Session) async -> String? {
            guard let applied = exchange.applied, exchange.canUndo, !exchange.working else { return nil }
            return await change(exchange, in: session) { client in
                var back = Filing.BatchUndone(done: 0, skipped: [])
                // Nothing there to take back: that was done already, and the reply was lost
                do { back = try await client.askUndo(applied) } catch APIError.notFound {}
                back.done += exchange.putBack?.done ?? 0
                exchange.putBack = back
                if made === exchange { Made.forget() }
            }
        }

        private func change(_ exchange: Exchange, in session: Session, _ work: (OneNASClient) async throws -> Void) async -> String? {
            exchange.working = true
            awaited += 1
            defer {
                awaited -= 1
                exchange.working = false
            }
            return await session.attempt { client in
                try await reach(client, in: session)
                try await work(client)
            }
        }
    }

    /// Whether a change may have been made although this came back: the NAS had been told to make it
    /// by then, and does so whether or not anyone hears how it went.
    static func mayBeDone(after error: APIError) -> Bool {
        switch error {
        case .unreachable, .notOneNAS: true
        // Something in front of the NAS gave up on it, or it broke down half way
        case .server(let status, _): status >= 500
        default: false
        }
    }

    /// The conversation as the NAS is sent it: what was asked and what was answered, without the
    /// answers that failed, and the new question last. The NAS goes by the last eight turns.
    static func messages(before: [(question: String, answer: String?)], question: String) -> [Message] {
        let past = before.flatMap { one in
            [Message(role: "user", content: one.question)] + (one.answer.map { [Message(role: "assistant", content: $0)] } ?? [])
        }
        return Array((past + [Message(role: "user", content: question)]).suffix(8))
    }
}

// MARK: - Words

extension Asking {
    /// A question to start with, as the web's page offers them.
    struct Example: Identifiable, Sendable {
        var icon: String
        var text: String
        /// It changes files, so it's for accounts that may.
        var changes = false
        /// The OneNAS that can first answer it.
        var since: String?
        var id: String { text }
    }

    static let examples = [
        Example(icon: "car", text: "When does my car insurance renew?"),
        Example(icon: "bolt", text: "How much did I pay for electricity last year?"),
        Example(icon: "checkmark.shield", text: "Which warranties expire in the next 3 months?"),
        Example(icon: "book.closed", text: "Find the manual for the dishwasher"),
        Example(icon: "photo", text: "Show me photos with a dog in them", since: "0.23.18"),
        Example(icon: "folder", text: "Move all 2024 Duke bills into Bills/Duke", changes: true),
    ]

    /// The words in the question's box once Return was typed in them, without the line it broke; nil
    /// for any other change. The box grows as it's typed in, and to a box that grows Return is a new
    /// line: here, as on the web, it asks. Lines that were pasted stay as they are.
    static func returned(from old: String, to new: String) -> String? {
        guard new.count(where: \.isNewline) == old.count(where: \.isNewline) + 1 else { return nil }
        for at in new.indices where new[at].isNewline {
            let before = new[..<at], after = new[new.index(after: at)...]
            // What follows is what followed already: nothing but the line's end came in between
            guard old.hasSuffix(after) else { continue }
            let had = old.dropLast(after.count)
            // The keyboard may put the last word right as Return is typed: "insuranse", "alot", "omw"
            let word = had.reversed().prefix { !$0.isWhitespace }.count
            let corrected = word > 0 && before.hasPrefix(had.dropLast(word)) && abs(before.count - had.count) <= 12
            if before == had || corrected { return String(before + after) }
        }
        return nil
    }

    /// "across 12 documents mentioning electric and duke in 2024, 2025 (first 500)": what a total was
    /// added up from, in the web's words.
    static func across(_ t: Totals) -> String {
        "across \(Upkeep.count(t.n, "document", "documents"))\(t.words.isEmpty ? "" : " mentioning \(t.words.joined(separator: " and "))")"
            + "\(when(t))\(t.capped == true ? " (first 500)" : "")"
    }

    /// The same for a question that found no amounts to add up.
    static func nothing(_ t: Totals) -> String {
        "No documents with an amount\(t.words.isEmpty ? "" : " mention \(t.words.joined(separator: " and "))")\(when(t))."
    }

    /// The time a total is of: the years the question named, and the days it meant by "last month".
    private static func when(_ t: Totals) -> String {
        func day(_ text: String) -> String { Dates.day(text)?.asDay ?? text }
        let years = t.years.isEmpty ? [] : ["in \(t.years.map(String.init).joined(separator: ", "))"]
        let days = (t.days ?? []).filter { $0.count == 2 }.map { "from \(day($0[0])) to \(day($0[1]))" }
        return (years + days).isEmpty ? "" : " " + (years + days).joined(separator: " and ")
    }

    /// A total year by year, oldest first, with what has no date at the end.
    static func byYear(_ t: Totals) -> [(year: String, sum: Double)] {
        t.byYear.map { (Int($0.key), $0.value) }
            .sorted { ($0.0 ?? .max) < ($1.0 ?? .max) }
            .map { ($0.0.map(String.init) ?? "no date", $0.1) }
    }

    /// Why the AI gave no answer, for whoever asked. The NAS ends its own words with the name that
    /// its program has for what went wrong: "The AI stopped answering: MissingSchema" is what it says
    /// before an AI has been chosen. `begun` is when part of the answer had come.
    static func trouble(_ said: String, begun: Bool, isOwner: Bool) -> String {
        let start = "The AI stopped answering: "
        guard said.hasPrefix(start), !said.dropFirst(start.count).contains(" ") else { return said }
        if ["MissingSchema", "InvalidSchema", "InvalidURL"].contains(String(said.dropFirst(start.count))) {
            return "No AI is set up yet." + (isOwner ? "" : " The owner of this NAS can choose one.")
        }
        return begun ? "The AI stopped answering." : "The AI isn't answering right now."
    }

    /// Why there's nothing to do for a request to change files. The NAS looks through the first two
    /// thousand that match, whether or not they're as asked already.
    static func nothing(_ plan: Plan) -> String {
        let place = plan.folder.map { " in \($0)" } ?? ""
        if plan.tooMany {
            return "Nothing to change\(place) among the first files that match “\(plan.what)”. More match than OneNAS goes through at a time: \(sayMore)"
        }
        let already = switch plan.kind {
        case "move": " outside \(plan.target)"
        case "tag": ", or they all have that tag"
        default: ", or they're all in that category"
        }
        return "Nothing to change\(place): no files match “\(plan.what)”\(already)."
    }

    /// How to get to files past the first two thousand.
    static let sayMore = "say more about the ones you mean, like a year, a sender or a word in their names."

    /// The NAS counts "file(s)". A page can do better.
    static func said(_ applied: Applied) -> String {
        if applied.done == 0, applied.errors.isEmpty { return "Nothing was left to do: the files are as you asked." }
        return applied.message.replacingOccurrences(of: "file(s)", with: applied.done == 1 ? "file" : "files") + "."
    }

    /// How many files a change couldn't be made to: the NAS names no more than twenty, and not every one
    /// says how many there are.
    static func failed(_ applied: Applied, of plan: Plan) -> Int {
        applied.failed ?? (applied.errors.count < 20 ? applied.errors.count : max(applied.errors.count, plan.count - applied.done))
    }

    /// What came of taking a change back: a file whose old place is taken by now stays where it is, and one
    /// whose tag or category was changed by hand since keeps that (an older NAS put it back all the same).
    static func undone(_ back: Filing.BatchUndone, of applied: Applied) -> String {
        guard let why = back.skipped.first?.reason else {
            let kept = applied.batch == nil ? max(0, applied.done - back.done) : 0
            if kept > 0 {
                let since = "\(kept == 1 ? "was changed since and stays as it is" : "were changed since and stay as they are")."
                if back.done == 0 { return kept == 1 ? "Nothing was put back: the file \(since)" : "Nothing was put back: the \(kept.formatted()) files \(since)" }
                return "Undone. Put back \(Upkeep.count(back.done, "file", "files")). \(kept == 1 ? "One" : kept.formatted()) \(since)"
            }
            return back.done > 0 ? "Undone. Put back \(Upkeep.count(back.done, "file", "files"))." : "That was undone already."
        }
        let left = back.skipped.count, all = back.done + left
        if back.done == 0 { return all == 1 ? "The file couldn't be put back: \(why)." : "None of the \(all.formatted()) files could be put back: \(why)." }
        return "\(back.done.formatted()) of \(all.formatted()) put back. The other \(left == 1 ? "one" : left.formatted()) couldn't be: \(why)."
    }

    /// A file an answer names, as far as the answer tells: enough for its row, and for its page to
    /// open on while that asks the NAS for the rest.
    static func file(_ id: Int, path: String, title: String? = nil) -> Item {
        let ending = Upkeep.ending(path)
        let type = ending.flatMap { UTType(filenameExtension: String($0.dropFirst())) }
        let kinds: [(UTType, String)] = [(.image, "image"), (.movie, "video"), (.audio, "audio"), (.pdf, "pdf")]
        return Item(id: id, path: path, name: Upkeep.name(path), ext: ending,
                    kind: kinds.first { type?.conforms(to: $0.0) == true }?.1, title: title)
    }
}

// MARK: - What an answer says

extension Asking {
    /// A piece of an answer that has lines to itself. The AI writes in Markdown: this is the little
    /// of it that turns up in an answer of a few sentences.
    enum Block: Equatable, Sendable {
        case paragraph(String)
        case heading(String)
        /// A line of a list: how far in it stands, its mark ("•", "3.") and its words.
        case point(depth: Int, mark: String, String)
        /// Lines to be shown just as they are.
        case code(String)
        case rule
    }

    static func blocks(of text: String) -> [Block] {
        var out: [Block] = []
        var paragraph: [String] = []
        var code: [String]?
        /// The line before was part of a list, so an indented one goes on with it.
        var inList = false

        func endParagraph() {
            if !paragraph.isEmpty { out.append(.paragraph(paragraph.joined(separator: "\n"))) }
            paragraph = []
        }

        for raw in text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if let lines = code {
                if line.hasPrefix("```") {
                    out.append(.code(lines.joined(separator: "\n")))
                    code = nil
                } else {
                    code = lines + [String(raw)]
                }
                continue
            }
            if line.hasPrefix("```") {
                endParagraph()
                inList = false
                code = []
            } else if line.isEmpty {
                endParagraph()
                inList = false
            } else if let words = heading(line) {
                endParagraph()
                inList = false
                out.append(.heading(words))
            } else if isRule(line) {
                endParagraph()
                inList = false
                out.append(.rule)
            } else if let point = point(line) {
                endParagraph()
                inList = true
                out.append(.point(depth: depth(of: raw), mark: point.mark, point.words))
            } else if line.hasPrefix("|"), line.count > 1 {
                // A table's row reads as a line of its own; the row of dashes under its names is no row
                endParagraph()
                inList = false
                let cells = line.split(separator: "|").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                if !cells.allSatisfy({ $0.allSatisfy { "-: ".contains($0) } }) { out.append(.paragraph(cells.joined(separator: " · "))) }
            } else if inList, raw.first?.isWhitespace == true, case .point(let depth, let mark, let words)? = out.last {
                out[out.count - 1] = .point(depth: depth, mark: mark, words + "\n" + line)
            } else {
                inList = false
                paragraph.append(line.hasPrefix("> ") ? String(line.dropFirst(2)) : line)
            }
        }
        // Still arriving: what there is of it is shown
        if let code { out.append(.code(code.joined(separator: "\n"))) }
        endParagraph()
        return out
    }

    // These read a line by hand and not with patterns: an answer is read again for every few words
    // of it that arrive.

    /// The words of a heading, "## Costs". Nil for any other line.
    private static func heading(_ line: String) -> String? {
        let marks = line.prefix { $0 == "#" }.count
        guard (1...6).contains(marks), line.dropFirst(marks).first?.isWhitespace == true else { return nil }
        return line.dropFirst(marks).trimmingCharacters(in: .whitespaces)
    }

    /// "---": a line across, three or more of one mark and nothing else.
    private static func isRule(_ line: String) -> Bool {
        guard let mark = line.first, "-*_".contains(mark) else { return false }
        return line.allSatisfy { $0 == mark || $0 == " " } && line.count { $0 == mark } > 2
    }

    /// A list's line, "- milk" or "3. bread", as its mark and its words. Nil for any other line:
    /// "-5 degrees" and "3.5 million" are none.
    private static func point(_ line: String) -> (mark: String, words: String)? {
        let number = line.prefix { $0.isASCII && $0.isNumber }
        let mark = line.prefix(number.count + 1)
        guard let end = mark.last, number.isEmpty ? "-*+•".contains(end) : number.count <= 3 && ".)".contains(end) else { return nil }
        let rest = line.dropFirst(mark.count)
        guard rest.first?.isWhitespace ?? true else { return nil }
        return (number.isEmpty ? "•" : String(mark), rest.trimmingCharacters(in: .whitespaces))
    }

    /// Two spaces, or a tab, is a step in. Three steps is as far as a phone has room for.
    private static func depth(of line: Substring) -> Int {
        min(3, line.prefix { $0.isWhitespace }.reduce(0) { $0 + ($1 == "\t" ? 2 : 1) } / 2)
    }

    /// The address a source's number in an answer leads to, for the page to open.
    static func link(to id: Int) -> URL? { URL(string: "onenas-ask:\(id)") }
    static func file(at url: URL) -> Int? { url.scheme == "onenas-ask" ? Int(url.absoluteString.dropFirst("onenas-ask:".count)) : nil }

    /// Words with their bold and italics. They're an AI's, drawn from documents that could say
    /// anything, so no address in them is made something to tap.
    static func inline(_ text: String) -> AttributedString {
        var out = (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace,
                                                                        failurePolicy: .returnPartiallyParsedIfPossible)))
            ?? AttributedString(text)
        out.link = nil
        return out
    }

    /// The end of words that are still arriving: bold that has begun is bold already, not two stars.
    static func closed(_ text: String) -> String {
        var text = text[...]
        while let end = text.last, end == "*" || end.isWhitespace { text.removeLast() }
        return text.ranges(of: "**").count % 2 == 1 ? text + "**" : String(text)
    }

    /// An answer as it's shown, for copying and sharing: without Markdown's stars and marks.
    static func plain(_ text: String) -> String {
        var out = "", above: Block?
        for block in blocks(of: text) {
            if let above {
                if case .point = above, case .point = block { out += "\n" } else { out += "\n\n" }
            }
            switch block {
            case .paragraph(let words), .heading(let words): out += String(inline(words).characters)
            case .point(let depth, let mark, let words):
                out += String(repeating: "  ", count: depth) + mark + " " + String(inline(words).characters)
            case .code(let lines): out += lines
            case .rule: out += "—"
            }
            above = block
        }
        return out
    }

    /// Words as an answer shows them, with the numbers of its files as ways to them. Those are the
    /// only things in an answer to tap.
    @MainActor
    static func styled(_ text: String, files: [Source]) -> AttributedString {
        var out = inline(text)
        let shown = String(out.characters)
        for cited in shown.matches(of: /\[\d{1,3}(?:\s*,\s*\d{1,3})*\]/) {
            let several = cited.output.contains(",")
            for number in cited.output.matches(of: /\d+/) {
                guard let n = Int(number.output), let file = files.first(where: { $0.n == n }) else { continue }
                // "[2]" is one thing to tap; in "[1, 3]" each number is
                let range = several ? number.range : cited.range
                let from = out.characters.index(out.startIndex, offsetBy: shown.distance(from: shown.startIndex, to: range.lowerBound))
                let to = out.characters.index(from, offsetBy: shown.distance(from: range.lowerBound, to: range.upperBound))
                out[from..<to].link = link(to: file.id)
                out[from..<to].font = .footnote.weight(.semibold)
                out[from..<to].foregroundColor = Theme.shared.accent
            }
        }
        return out
    }

    /// An answer's text: its paragraphs, lists and headings, each in its own lines.
    struct Prose: View {
        var text: String
        var files: [Source]
        /// More of it is on its way.
        var arriving = false

        var body: some View {
            let blocks = Asking.blocks(of: text)
            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(blocks.enumerated()), id: \.offset) { i, block in
                    // Only the last is still growing: the ones before it aren't worked out again
                    Piece(block: block, files: files, arriving: arriving && i == blocks.count - 1)
                        .padding(.top, i == 0 ? 0 : Self.gap(blocks[i - 1], block))
                }
            }
            .foregroundStyle(Theme.ink)
        }

        /// The lines of a list keep together; everything else gets room.
        nonisolated static func gap(_ above: Block, _ below: Block) -> CGFloat {
            if case .point = above, case .point = below { return 5 }
            if case .heading = below { return 14 }
            return 9
        }
    }

    /// One block of an answer.
    struct Piece: View {
        var block: Block
        var files: [Source]
        var arriving: Bool

        var body: some View {
            switch block {
            case .paragraph(let words):
                Text(styled(words)).fixedSize(horizontal: false, vertical: true)
            case .heading(let words):
                Text(styled(words)).font(.body.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
            case .point(let depth, let mark, let words):
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(mark).monospacedDigit().foregroundStyle(Theme.muted).frame(minWidth: 16, alignment: .trailing)
                    Text(styled(words)).fixedSize(horizontal: false, vertical: true)
                }
                .padding(.leading, CGFloat(depth) * 22)
                .accessibilityElement(children: .combine)
            case .code(let lines):
                Text(lines).font(.footnote.monospaced()).fixedSize(horizontal: false, vertical: true)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            case .rule:
                CardDivider()
            }
        }

        private func styled(_ words: String) -> AttributedString { Asking.styled(arriving ? Asking.closed(words) : words, files: files) }
    }
}

// MARK: - The files under an answer

extension Asking {
    /// The way to a file's page. A file known only by its number gets a page that asks for the rest first.
    struct FileLink<Label: View>: View {
        var id: Int
        var path: String?
        var title: String?
        @ViewBuilder var label: Label

        var body: some View {
            Group {
                if let path {
                    NavigationLink(value: Route.item(Asking.file(id, path: path, title: title))) { label }
                } else {
                    PageLink { AskFileView(id: id) } label: { label }
                }
            }
            .buttonStyle(.plain)
        }
    }

    /// A line that opens and closes what's under it.
    struct Fold<Label: View>: View {
        @Binding var open: Bool
        @ViewBuilder var label: Label

        var body: some View {
            Button { withAnimation(.snappy) { open.toggle() } } label: {
                HStack(spacing: 8) {
                    label.frame(maxWidth: .infinity, alignment: .leading)
                    Image(systemName: "chevron.down")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.muted.opacity(0.7))
                        .rotationEffect(.degrees(open ? 180 : 0))
                        .accessibilityHidden(true)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(open ? "Expanded" : "Collapsed")
        }
    }

    /// The files an answer is drawn from, each with the number the answer calls it by.
    struct SourceList: View {
        var files: [Source]
        /// Folded away or not. Nil until it's tapped: then it's as the account's options say.
        @State private var opened: Bool?
        @State private var all = false
        @Environment(Session.self) private var session
        /// More than an answer usually has (a total brings the documents it counted) start cut short.
        private let few = 6

        var body: some View {
            let open = opened ?? !(session.config?.askFoldsSources ?? false)
            VStack(alignment: .leading, spacing: 0) {
                CardDivider()
                Fold(open: Binding(get: { open }, set: { opened = $0 })) {
                    Text(Upkeep.count(files.count, "source", "sources")).font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                        .padding(.vertical, 11)
                        .frame(minHeight: 44)
                }
                .accessibilityIdentifier("askSources")
                if open {
                    ForEach(all ? files : Array(files.prefix(few))) { file in
                        if file.id != files.first?.id { CardDivider(inset: 72) }
                        FileLink(id: file.id, path: file.path, title: file.title) { row(file) }
                    }
                    if files.count > few {
                        TextButton(all ? "Show fewer" : "Show all \(files.count.formatted())") { withAnimation(.snappy) { all.toggle() } }
                            .padding(.vertical, 8)
                    }
                }
            }
            // The card's own room under the last row stands for the row's
            .padding(.bottom, -7)
        }

        private func row(_ file: Source) -> some View {
            HStack(spacing: 10) {
                Text(file.n.formatted()).font(.footnote.weight(.semibold)).monospacedDigit().foregroundStyle(Theme.shared.accent)
                    .frame(minWidth: 18)
                ItemThumb(item: Asking.file(file.id, path: file.path), size: 34, asksMark: true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(file.title).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
                    Text(Upkeep.place(Upkeep.folder(file.path)))
                        .font(.footnote).foregroundStyle(Theme.muted).lineLimit(1).truncationMode(.middle)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Chevron()
            }
            .padding(.vertical, 7)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Source \(file.n), \(file.title), in \(Upkeep.folder(file.path).isEmpty ? "the top folder" : Upkeep.folder(file.path))")
        }
    }

    /// The total OneNAS worked out for a "how much" question, set into the answer's card, with every
    /// document it counted a tap away.
    struct TotalCard: View {
        var totals: Totals
        /// The answer's own files, whose paths are known.
        var files: [Source]
        @State private var open = false

        var body: some View {
            Group {
                if totals.n == 0 {
                    Text(Asking.nothing(totals)).font(.footnote).foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    VStack(alignment: .leading, spacing: 10) {
                        Fold(open: $open) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(Words.money(totals.sum) ?? "").font(.title2.weight(.semibold)).foregroundStyle(Theme.ink)
                                Text(Asking.across(totals)).font(.footnote).foregroundStyle(Theme.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .accessibilityHint("Shows the documents it counted")
                        .accessibilityIdentifier("askTotal")
                        let years = Asking.byYear(totals)
                        if years.count > 1 {
                            Flow(spacing: 6, lineSpacing: 6) {
                                ForEach(years, id: \.year) { OutlineChip(text: "\($0.year): \(Words.money($0.sum) ?? "")") }
                            }
                        }
                        if open { documents }
                    }
                }
            }
            .padding(12)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        }

        private var documents: some View {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(totals.items) { one in
                    CardDivider()
                    FileLink(id: one.id, path: files.first { $0.id == one.id }?.path, title: one.title) {
                        NameAndAmount(spacing: 10) {
                            VStack(alignment: .leading, spacing: 1) {
                                Text(one.title).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
                                if let day = Words.day(one.date.flatMap { Dates.day($0) }) {
                                    Text(day).font(.footnote).foregroundStyle(Theme.muted)
                                }
                            }
                        } amount: {
                            Text(Words.money(Double(one.amount.description)) ?? "").font(.subheadline).monospacedDigit().foregroundStyle(Theme.ink)
                                .lineLimit(1)
                        }
                        .padding(.vertical, 9)
                        .contentShape(Rectangle())
                        .accessibilityElement(children: .combine)
                    }
                }
                if totals.n > totals.items.count {
                    CardDivider()
                    Text("…and \((totals.n - totals.items.count).formatted()) more").font(.footnote).foregroundStyle(Theme.muted).padding(.top, 9)
                }
            }
        }
    }
}

// MARK: - A question and its answer

extension Asking {
    /// A question, on the accent's tint at the right, and its answer on a card under it.
    /// The photo of an answer that's looked at large, kept by the page: hung on the answer, inside what
    /// scrolls, SwiftUI makes the open photo anew when a folding iPhone is opened (see `FoundDesk`).
    @MainActor @Observable
    final class PictureDesk {
        /// The answer the photo is in: that's what swiping moves through.
        fileprivate var from: Exchange?
        fileprivate var viewing: LookedAt?
        /// Sensitive ones that were tapped to show.
        fileprivate var shown: Set<String> = []
    }

    /// Opens what's tapped in the answers on this page.
    struct LooksAtPictures: ViewModifier {
        @Environment(Session.self) private var session
        var desk: PictureDesk

        func body(content: Content) -> some View {
            let client = session.client
            content.modifier(LooksAtPhotos(shots: Binding(get: { client.flatMap { c in desk.from?.pictures.map { c.shot($0) } } ?? [] }, set: { desk.from?.keep($0) }),
                                           viewing: Binding(get: { desk.viewing }, set: { desk.viewing = $0 }),
                                           shown: Binding(get: { desk.shown }, set: { desk.shown = $0 })))
        }
    }

    /// The photos an answer found, as tiles under its words. They're this account's to see: the NAS leaves
    /// out what it may not.
    struct PictureGrid: View {
        @Environment(Session.self) private var session
        var exchange: Exchange
        var desk: PictureDesk
        @State private var width: CGFloat = 0
        /// As big as they are in Photos.
        @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

        var body: some View {
            if let client = session.client {
                let mode = session.config?.sensitiveMode ?? .blur
                let viewing = Binding(get: { desk.viewing }, set: { (desk.from, desk.viewing) = (exchange, $0) })
                LazyVGrid(columns: PhotoTile.columns(.nearest(tileChoice), in: width), spacing: PhotoTile.gap) {
                    ForEach(exchange.pictures.map { client.shot($0) }.filter { !mode.leavesOut($0.sensitive) }) { shot in
                        FoundTile(shot: shot, viewing: viewing, shown: Binding(get: { desk.shown }, set: { desk.shown = $0 }))
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("askPictures")
            }
        }
    }

    struct Turn: View {
        @Environment(Session.self) private var session
        var talk: Talk
        var exchange: Exchange
        /// The page's, which opens the photo that's tapped.
        var desk: PictureDesk
        /// Nothing was asked after it.
        var last: Bool
        /// What a change that didn't work said, for the page to show.
        @Binding var problem: String?

        var body: some View {
            VStack(alignment: .leading, spacing: 10) {
                question
                Group {
                    if let plan = exchange.plan { Proposal(talk: talk, exchange: exchange, plan: plan, problem: $problem) } else { answer }
                }
                .card(padding: 14)
            }
        }

        private var question: some View {
            // The web's bubble, with its one tight corner where it points at whoever asked
            let shape = UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: 16, bottomTrailingRadius: 5, topTrailingRadius: 16, style: .continuous)
            return HStack(spacing: 0) {
                Spacer(minLength: 44)
                Text(exchange.question)
                    .foregroundStyle(Theme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(Theme.shared.soft, in: shape)
                    .contentShape(.contextMenuPreview, shape)
                    .contextMenu { copy(exchange.question) }
                    .accessibilityLabel("You asked: \(exchange.question)")
            }
        }

        private var answer: some View {
            VStack(alignment: .leading, spacing: 12) {
                if exchange.hasWords {
                    let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
                    Prose(text: exchange.words, files: exchange.sources, arriving: exchange.waiting)
                        // Held down, it lifts off the page on a piece of its card
                        .padding(8)
                        .background(Theme.card, in: shape)
                        .contentShape(.contextMenuPreview, shape)
                        .contextMenu {
                            copy(Asking.plain(exchange.words))
                            ShareLink(item: Asking.plain(exchange.words))
                        }
                        .padding(-8)
                } else if exchange.waiting, exchange.trouble == nil {
                    HStack(spacing: 10) {
                        ProgressView().controlSize(.small)
                        // A big model on a small NAS can think for minutes: by then its files are here
                        // to look at, and the words say what is being waited for
                        Text(!exchange.sources.isEmpty ? "Reading \(Upkeep.count(exchange.sources.count, "file", "files"))…"
                             : exchange.again ? "Asking again…" : "Searching your files…")
                            .foregroundStyle(Theme.muted)
                    }
                    .accessibilityElement(children: .combine)
                }
                if let trouble = exchange.trouble {
                    Label(trouble, systemImage: "exclamationmark.triangle").font(.footnote).foregroundStyle(Theme.warn)
                        .fixedSize(horizontal: false, vertical: true)
                } else if exchange.stopped {
                    Text("Stopped.").font(.footnote).foregroundStyle(Theme.muted)
                }
                if last, !exchange.waiting, exchange.trouble != nil || exchange.stopped {
                    Flow(spacing: 18) {
                        TextButton("Ask again") { talk.askAgain(exchange, in: session) }.accessibilityIdentifier("askAgain")
                        if exchange.aiFailed, session.config?.me.owner == true {
                            TextLink("Open the AI's settings", to: .setting("aiaddon")).accessibilityIdentifier("askAI")
                        }
                    }
                }
                if !exchange.pictures.isEmpty { PictureGrid(exchange: exchange, desk: desk) }
                if let totals = exchange.totals { TotalCard(totals: totals, files: exchange.sources) }
                if !exchange.sources.isEmpty { SourceList(files: exchange.sources) }
            }
        }

        private func copy(_ words: String) -> some View {
            Button("Copy", systemImage: "doc.on.doc") { UIPasteboard.general.string = words }
        }
    }

    /// A change Ask would make to files, with the files it found, to say yes to; then what was done.
    struct Proposal: View {
        @Environment(Session.self) private var session
        var talk: Talk
        var exchange: Exchange
        var plan: Plan
        @Binding var problem: String?
        @State private var all = false
        private let few = 5

        var body: some View {
            VStack(alignment: .leading, spacing: 12) {
                if let applied = exchange.applied { done(applied) } else if exchange.unheard { unheard } else if plan.count == 0 { nothing } else { proposal }
            }
        }

        /// The web's words for each kind of change.
        private var verb: String {
            switch plan.kind {
            case "move": "Move"
            case "tag": "Tag"
            default: "Set the category of"
            }
        }

        private var nothing: some View {
            Text(Asking.nothing(plan))
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
        }

        @ViewBuilder private var proposal: some View {
            let count = Text(plan.count.formatted()).fontWeight(.semibold), target = Text(plan.target).fontWeight(.semibold)
            let link = plan.kind == "move" ? "into" : plan.kind == "tag" ? "as" : "to"
            VStack(alignment: .leading, spacing: 3) {
                Text("\(verb) \(count) \(plan.count == 1 ? "file" : "files") matching “\(plan.what)” \(link) \(target)?")
                    .foregroundStyle(Theme.ink)
                if let folder = plan.folder {
                    Text("Only files in \(folder).").font(.footnote).foregroundStyle(Theme.muted)
                } else if !exchange.folder.isEmpty {
                    Text("From the whole NAS, not only from \(exchange.folder).").font(.footnote).foregroundStyle(Theme.warn)
                }
                if plan.tooMany {
                    Text("More files match than OneNAS changes at a time. For the rest, \(Asking.sayMore)").font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            files
            VStack(alignment: .leading, spacing: 8) {
                Flow(spacing: 18) {
                    Button(exchange.working ? "Working…" : "\(verb) \(plan.count.formatted())") {
                        Task { problem = await talk.apply(exchange, in: session) }
                    }
                    .buttonStyle(.primary)
                    .disabled(exchange.working)
                    .accessibilityIdentifier("askApply")
                    if !exchange.working {
                        TextButton("Cancel") { withAnimation(.snappy) { talk.remove(exchange) } }.accessibilityIdentifier("askCancel")
                    }
                }
                Text(plan.kind == "move" ? "You can undo it here or in History." : "You can undo it here.")
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
        }

        private var files: some View {
            VStack(alignment: .leading, spacing: 0) {
                CardDivider()
                ForEach(all ? plan.items : Array(plan.items.prefix(few))) { one in
                    if one.id != plan.items.first?.id { CardDivider(inset: 44) }
                    FileLink(id: one.id, path: one.path) { row(one) }
                }
                CardDivider()
                // The NAS changes them all, and names the first fifty
                let rest = plan.count - plan.items.count
                if rest > 0, all || plan.items.count <= few {
                    Text("…and \(rest.formatted()) more").font(.footnote).foregroundStyle(Theme.muted).padding(.top, 10)
                }
                if plan.items.count > few {
                    let more = rest > 0 ? "Show the first \(plan.items.count.formatted())" : "Show all \(plan.items.count.formatted())"
                    TextButton(all ? "Show fewer" : more) { withAnimation(.snappy) { all.toggle() } }.padding(.top, 10)
                }
            }
        }

        private func row(_ one: Change) -> some View {
            HStack(spacing: 10) {
                ItemThumb(item: Asking.file(one.id, path: one.path), size: 34, asksMark: true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(Upkeep.name(one.path)).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
                    Text(place(one)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(2).multilineTextAlignment(.leading)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Chevron()
            }
            .padding(.vertical, 7)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }

        private func place(_ one: Change) -> String {
            let from = Upkeep.place(Upkeep.folder(one.path))
            return plan.kind == "move" ? "\(from) → \(Upkeep.place(Upkeep.folder(one.to)))" : from
        }

        /// The NAS's answer got lost, and what is left to do is all there is to go by.
        @ViewBuilder private var unheard: some View {
            let left = plan.count, moves = plan.kind == "move"
            VStack(alignment: .leading, spacing: 4) {
                Text(left == 0 ? "It's done, though OneNAS's answer got lost on the way." : "OneNAS may still be working on this.").foregroundStyle(Theme.ink)
                Text(left > 0 ? "\(Upkeep.count(left, "file was", "files were")) left to change when it last said."
                     : moves ? "You can undo it in History." : "It can't be undone here.")
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
            if left > 0 {
                Button(exchange.working ? "Looking…" : "Look again") {
                    Task { problem = await talk.look(exchange, in: session) }
                }
                .buttonStyle(.primary)
                .disabled(exchange.working)
                .accessibilityIdentifier("askLook")
            } else if moves {
                TextLink("Open History", to: .page(.moves))
            }
        }

        @ViewBuilder private func done(_ applied: Applied) -> some View {
            VStack(alignment: .leading, spacing: 4) {
                Text(Asking.said(applied)).foregroundStyle(Theme.ink)
                if let first = applied.errors.first {
                    Text("\(Asking.failed(applied, of: plan).formatted()) couldn't: \(first)").font(.footnote).foregroundStyle(Theme.warn)
                }
                if let back = exchange.putBack {
                    Text(Asking.undone(back, of: applied)).font(.footnote).foregroundStyle(back.skipped.isEmpty ? Theme.muted : Theme.warn)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            if exchange.canUndo {
                TextButton(exchange.working ? "Working…" : exchange.putBack == nil ? "Undo" : "Undo the rest") {
                    Task { problem = await talk.undo(exchange, in: session) }
                }
                .disabled(exchange.working)
                .accessibilityIdentifier("askUndo")
            }
        }
    }
}

// MARK: - Where questions are typed

extension Asking {
    /// The box questions are typed in, floating over the page as the music's strip does, with the
    /// button that asks, or stops the answer that's on its way.
    struct Field: View {
        var prompt: String
        /// An answer is on its way.
        var busy: Bool
        var ask: (String) -> Void
        var stop: () -> Void
        @State private var draft = ""
        @FocusState private var typing: Bool
        @Environment(\.verticalSizeClass) private var height
        @Environment(\.dynamicTypeSize) private var type

        private var isEmpty: Bool { !draft.contains { !$0.isWhitespace } }

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
            HStack(alignment: .bottom, spacing: 0) {
                TextField(prompt, text: $draft, axis: .vertical)
                    // On its side, with the keyboard up, an iPhone has room for little more than this
                    .lineLimit(1...(height == .compact || type.isAccessibilitySize ? 2 : 5))
                    .focused($typing)
                    .submitLabel(.send)
                    .onSubmit { send(draft) }
                    .onChange(of: draft) { old, new in
                        guard let words = Asking.returned(from: old, to: new) else { return }
                        draft = words
                        send(words)
                    }
                    .foregroundStyle(Theme.ink)
                    .accessibilityIdentifier("askField")
                    .padding(.vertical, 12)
                    .padding(.leading, 14)
                button
            }
            // The room around the words takes a tap for them. It's behind the field, whose own touches
            // (placing the cursor, choosing a word) stay its own.
            .background { shape.fill(Theme.card).onTapGesture { typing = true } }
            .overlay(shape.strokeBorder(Theme.line))
            .frame(maxWidth: 796)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 12)
            .padding(.bottom, 6)
        }

        private var button: some View {
            Button { if busy { stop() } else { send(draft) } } label: {
                Image(systemName: busy ? "stop.fill" : "arrow.up")
                    .font(.system(size: busy ? 12 : 15, weight: .bold))
                    .foregroundStyle(Theme.shared.accentInk)
                    .frame(width: 32, height: 32)
                    .background(Theme.shared.fill, in: Circle())
                    .opacity(busy || !isEmpty ? 1 : 0.45)
                    .frame(width: 46, height: 46)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!busy && isEmpty)
            .accessibilityLabel(busy ? "Stop" : "Ask")
            .accessibilityIdentifier(busy ? "askStop" : "askSend")
        }

        /// While an answer is on its way the next question waits in the box.
        private func send(_ question: String) {
            guard !busy, question.contains(where: { !$0.isWhitespace }) else { return }
            draft = ""
            typing = false
            ask(question)
        }
    }
}
