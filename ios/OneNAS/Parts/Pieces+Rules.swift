import SwiftUI
import UniformTypeIdentifiers

// What Rules, Automations, a file's reminders and History are built from, on top of Pieces.swift
// and the upkeep pieces: the web app's words for a rule, an automation and a move, its toast, the
// note that says how many files match, a form's fields under their names, and the sheet with one
// file's reminders. And what Review and History have asked of the NAS that it's still at.

// MARK: - Words

extension Filing {
    /// A run of words in a sentence about a rule or an automation: plain, or a value the web app
    /// sets in bold.
    struct Phrase: Equatable, Sendable {
        var text: String
        var strong = false

        init(_ text: String, strong: Bool = false) {
            self.text = text
            self.strong = strong
        }
    }

    /// The web form's choices for where a rule looks and how it matches, in its order.
    static let ruleFields: [(value: String, label: String)] = [
        ("any", "Name, path or text"), ("name", "File name"), ("path", "Folder path"), ("text", "Document text"),
    ]
    static let ruleMatches: [(value: String, label: String)] = [("contains", "Contains"), ("regex", "Regex"), ("ext", "File extension(s)")]
    /// An automation's form offers the same things in its own words and order.
    static let automationFields: [(value: String, label: String)] = [
        ("any", "Name, folder or text"), ("name", "Name"), ("path", "Folder path"), ("text", "Text"),
    ]
    static let automationMatches: [(value: String, label: String)] = [("contains", "Contains"), ("ext", "File type"), ("regex", "Regex")]

    /// A form's choices, with what's chosen added when the list doesn't have it, so a value this
    /// app doesn't know still shows as what it is.
    static func choices(_ list: [(value: String, label: String)], with chosen: String) -> [(value: String, label: String)] {
        list.contains { $0.value == chosen } ? list : list + [(chosen, chosen)]
    }

    /// "If text contains electric company → category Bills, tags #utility, file into Bills/Utilities":
    /// a rule as the web app's list says it.
    static func sentence(_ rule: Rule) -> [Phrase] {
        var all = [Phrase("If ")]
        if rule.matchType == "ext" {
            all.append(Phrase("extension is \(rule.pattern)"))
        } else {
            let place = ["any": "name, path or text", "name": "name", "path": "path", "text": "text"][rule.field] ?? rule.field
            all.append(Phrase("\(place) \(rule.matchType == "regex" ? "matches" : "contains") "))
            all.append(Phrase(rule.pattern, strong: true))
        }
        all.append(Phrase(" → "))
        var then: [[Phrase]] = []
        if let category = rule.setCategory, !category.isEmpty { then.append([Phrase("category "), Phrase(category, strong: true)]) }
        if !rule.addTags.isEmpty { then.append([Phrase("tags " + hashed(rule.addTags))]) }
        if let folder = rule.targetFolder, !folder.isEmpty { then.append([Phrase("file into "), Phrase(folder, strong: true)]) }
        all += then.isEmpty ? [Phrase("nothing")] : joined(then, by: ", ")
        return all
    }

    /// "When a file arrives that has “lease agreement” in its text: tag it #lease, remind me 60 days
    /// before it ends, send me an alert.": an automation as the web app's list says it.
    static func sentence(_ automation: Automation) -> [Phrase] {
        let match = automation.match, does = automation.actions
        var when: [[Phrase]] = []
        if !match.pattern.isEmpty {
            if match.matchType == "ext" {
                when.append([Phrase("is a "), Phrase(match.pattern, strong: true), Phrase(" file")])
            } else {
                let place = ["any": "name, folder or text", "name": "name", "path": "folder path", "text": "text"][match.field] ?? match.field
                when.append([Phrase("has “"), Phrase(match.pattern, strong: true), Phrase("” in its \(place)")])
            }
        }
        if !match.folder.isEmpty { when.append([Phrase("is in "), Phrase(match.folder, strong: true)]) }
        if !match.category.isEmpty { when.append([Phrase("is tagged "), Phrase(match.category, strong: true), Phrase(" by the AI")]) }
        var then: [[Phrase]] = []
        if let folder = does.folder, !folder.isEmpty {
            then.append([Phrase(does.review == true ? "suggest moving it to " : "move it to "), Phrase(folder, strong: true)])
        }
        if let category = does.category, !category.isEmpty { then.append([Phrase("set its category to "), Phrase(category, strong: true)]) }
        if let tags = does.addTags, !tags.isEmpty { then.append([Phrase("tag it " + hashed(tags))]) }
        if let days = does.remindBefore { then.append([Phrase("remind me "), Phrase("\(days) days", strong: true), Phrase(" before it ends")]) }
        if let days = does.remindAfter { then.append([Phrase("remind me after "), Phrase("\(days) days", strong: true)]) }
        if does.notify == true { then.append([Phrase("send me an alert")]) }
        var all = [Phrase("When a file arrives that ")]
        all += joined(when, by: " and ")
        all.append(Phrase(": "))
        all += joined(then, by: ", ")
        all.append(Phrase("."))
        return all
    }

    private static func hashed(_ tags: [String]) -> String { tags.map { "#" + $0 }.joined(separator: " ") }

    private static func joined(_ parts: [[Phrase]], by separator: String) -> [Phrase] {
        var all: [Phrase] = []
        for part in parts {
            if !all.isEmpty { all.append(Phrase(separator)) }
            all += part
        }
        return all
    }

    /// A sentence as plain words.
    static func plain(_ phrases: [Phrase]) -> String { phrases.map(\.text).joined() }

    /// A sentence with its values in bold, as the web app sets them.
    static func text(_ phrases: [Phrase]) -> AttributedString {
        var all = AttributedString()
        for phrase in phrases {
            var part = AttributedString(phrase.text)
            if phrase.strong { part.inlinePresentationIntent = .stronglyEmphasized }
            all.append(part)
        }
        return all
    }

    /// What's typed under "Add tags (comma separated)", as the list the NAS is sent.
    static func tags(from typed: String) -> [String] {
        typed.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    /// A whole number as it was typed, in any script's digits. Nil when it isn't one.
    static func number(from typed: String) -> Int? {
        var text = ""
        for ch in typed.trimmingCharacters(in: .whitespaces) {
            if let digit = ch.wholeNumberValue, (0...9).contains(digit) {
                text.append(String(digit))
            } else if text.isEmpty, ch == "-" || ch == "\u{2212}" {
                text = "-"
            } else {
                return nil
            }
        }
        return Int(text)
    }

    /// What applying a rule to the files already here does to them, said before it's done.
    static func consequence(_ rule: Rule) -> String {
        var gets: [String] = []
        if let category = rule.setCategory, !category.isEmpty { gets.append("the category \(category)") }
        if !rule.addTags.isEmpty { gets.append(rule.addTags.count == 1 ? "the tag \(hashed(rule.addTags))" : "the tags \(hashed(rule.addTags))") }
        var all: [String] = []
        if !gets.isEmpty { all.append("Files that match get \(gets.joined(separator: " and ")), except ones whose details you've edited.") }
        if let folder = rule.targetFolder, !folder.isEmpty { all.append("Moves to \(folder) wait in Review.") }
        return all.isEmpty ? "This rule sets no category, tags or folder, so nothing changes." : all.joined(separator: " ")
    }

    /// "Matches 12 files": what trying a rule found.
    static func matching(rule matched: Int) -> [Phrase] {
        [Phrase("Matches "), Phrase(matched.formatted(), strong: true), Phrase(matched == 1 ? " file" : " files")]
    }

    /// What trying an automation found, with the web form's word that those files stay as they are.
    static func matching(automation matched: Int) -> [Phrase] {
        [Phrase(matched.formatted(), strong: true),
         Phrase(" file\(matched == 1 ? "" : "s") already here match\(matched == 1 ? "es" : ""). \(matched == 1 ? "It stays as it is" : "They stay as they are"); this is for ones that arrive from now on.")]
    }

    /// The web app's words once a rule has been applied to the files already here.
    static func applied(_ result: Applied) -> String {
        "Matched \(result.matched.formatted()) · tagged \(result.updated.formatted()) · \(Upkeep.count(result.suggested, "move", "moves")) sent to Review"
    }

    /// The web app's question before an automation is run on the files already here.
    static func runQuestion(_ automation: Automation, matched: Int) -> String {
        let moves = automation.actions.folder?.isEmpty == false && automation.actions.review != true
        return "Do this for the \(matched.formatted()) matching file\(matched == 1 ? "" : "s") already here?"
            + (moves ? " They'll be moved." : "") + (automation.actions.notify == true ? " You'd get an alert for each." : "")
    }

    /// "Done 3 times, last today 3:04 PM". Nil for one that hasn't run.
    static func ran(_ automation: Automation) -> String? {
        guard automation.times > 0 else { return nil }
        let last = Upkeep.dayTime(automation.recent.first?.at, inLine: true).map { ", last \($0)" } ?? ""
        return "Done \(Upkeep.count(automation.times, "time", "times"))\(last)"
    }

    /// "Dec 3, 2026 (30 days before it ends) · sent": when a reminder comes due, as the web app says it.
    static func when(_ reminder: Reminder) -> String {
        let day = reminder.due.map { $0.asDay } ?? "once it has an end date"
        let counted = reminder.beforeDays.map { " (\($0) days before it ends)" } ?? ""
        return day + counted + (reminder.sentAt == nil ? "" : " · sent")
    }

    /// How far back History can go, as choices. The web app's option takes any number of days
    /// from 7 to 3,650; a number that isn't one of the choices is kept among them.
    static func periods(with days: Int) -> [(value: Int, label: String)] {
        let usual = [7, 30, 90, 365, 3650]
        return (usual.contains(days) ? usual : (usual + [days]).sorted()).map { ($0, "Last \(period($0))") }
    }

    static func period(_ days: Int) -> String {
        days == 3650 ? "10 years" : Upkeep.count(days, "day", "days")
    }
}

extension Filing.Automation {
    /// The web app's three ideas for a first automation. Each opens the form filled in.
    static let ideas: [Filing.Automation] = [
        Filing.Automation(id: 0, name: "Remind me before a lease ends", match: Match(field: "text", pattern: "lease agreement"),
                          actions: Actions(addTags: ["lease"], remindBefore: 60, note: "Decide on the renewal", notify: true)),
        Filing.Automation(id: 0, name: "File bank statements by year", match: Match(field: "text", pattern: "account statement"),
                          actions: Actions(folder: "Finance/Statements/{year}", addTags: ["statement"])),
        Filing.Automation(id: 0, name: "Tell me when a file lands in the inbox", match: Match(folder: "Inbox"), actions: Actions(notify: true)),
    ]
}

// MARK: - History

extension Filing {
    /// A row of History: one move, or the moves OneNAS made in one go taken together.
    struct Moved: Identifiable, Hashable, Sendable {
        /// The move the row stands for: of several made in one go, the newest.
        var move: Move
        /// Every move made in that go, newest first. Nil for a move made by itself.
        var all: [Move]?
        /// The list ends in the middle of that go: there may be more of them than `all` has.
        var isCut = false

        var id: Int { move.id }
        /// How many of them haven't been undone.
        var open: Int { (all ?? [move]).filter { $0.undoneAt == nil }.count }
        /// Only names changed, as in a bulk rename. The moves that Ask makes in one go change folders.
        var renames: Bool { (all ?? [move]).allSatisfy { Upkeep.folder($0.fromPath) == Upkeep.folder($0.toPath) } }
    }

    /// The rows of History that happened on one day.
    struct MovedDay: Identifiable, Sendable {
        var id: Date
        var rows: [Moved]
    }

    /// The moves as History lists them: those of one bulk rename are one row, where the newest stands.
    /// `isFull` when these are as many as the NAS would send, so there may be older ones.
    static func rows(of moves: [Move], isFull: Bool = false) -> [Moved] {
        let cut = isFull ? moves.last?.batch : nil
        var batches: [String: [Move]] = [:]
        for move in moves {
            if let batch = move.batch, !batch.isEmpty { batches[batch, default: []].append(move) }
        }
        var seen: Set<String> = []
        var rows: [Moved] = []
        for move in moves {
            guard let batch = move.batch, !batch.isEmpty else {
                rows.append(Moved(move: move))
                continue
            }
            if seen.insert(batch).inserted { rows.append(Moved(move: move, all: batches[batch], isCut: batch == cut)) }
        }
        return rows
    }

    /// The rows under the day they happened on. They come newest first, so a day's rows are together.
    static func days(of rows: [Moved]) -> [MovedDay] {
        var days: [MovedDay] = []
        for row in rows {
            let day = Calendar.current.startOfDay(for: row.move.movedAt)
            if days.last?.id == day {
                days[days.count - 1].rows.append(row)
            } else {
                days.append(MovedDay(id: day, rows: [row]))
            }
        }
        return days
    }

    /// Files these moves put in the Trash. The NAS forgets such a file, and to an older one a file that's put
    /// back is a new file: there may be no page to open under the old number.
    static func forgotten(in moves: [Move]) -> Set<Int> {
        Set(moves.filter { isTrash($0.toPath) }.compactMap(\.itemId))
    }

    /// A file known only by its number and its path: enough for a row about it and the way to its
    /// page, which reads the rest.
    static func file(_ id: Int, at path: String) -> Item {
        Item(id: id, path: path, name: Upkeep.name(path), ext: Upkeep.ending(path), kind: kind(at: path))
    }

    /// Whether a path is a photo's, a film's or a song's, by its ending. Nil for anything else. It
    /// decides whether a file's picture fills its square or lies on it as a page of paper.
    static func kind(at path: String) -> String? {
        guard let ending = Upkeep.ending(path), let type = UTType(filenameExtension: String(ending.dropFirst())) else { return nil }
        if type.conforms(to: .image) { return "image" }
        if type.conforms(to: .movie) { return "video" }
        return type.conforms(to: .audio) ? "audio" : nil
    }

    /// The icon for something that was moved and has no picture. Without an ending it's a folder.
    static func icon(at path: String) -> String {
        guard let ending = Upkeep.ending(path) else { return "folder" }
        return Kind.icon(kind(at: path), type: String(ending.dropFirst()))
    }

    /// How History tells a move: the file's name, and where from and where to. The web app writes
    /// both paths out; here the name is said once, and a name that changed shows what it was.
    struct Told: Equatable, Sendable {
        var name: String
        var from: String
        var to: String
    }

    static func told(_ move: Move) -> Told {
        let was = Upkeep.name(move.fromPath), now = Upkeep.name(move.toPath)
        // In the Trash a file can get a number after its name: it's told by the name it had
        if isTrash(move.toPath) { return Told(name: was, from: place(move.fromPath), to: "Trash") }
        if isTrash(move.fromPath) { return Told(name: now, from: "Trash", to: place(move.toPath)) }
        return Told(name: now, from: was == now ? place(move.fromPath) : move.fromPath, to: place(move.toPath))
    }

    /// Whether a row tells of a name or a folder with these words in it: the NAS lists moves by their
    /// day alone. A bulk rename is one when any of its files is.
    static func has(_ words: String, in moved: Moved) -> Bool {
        words.isEmpty || (moved.all ?? [moved.move]).contains { move in
            [move.fromPath, move.toPath].contains { path in
                // As the page says it: "Trash" and not what that folder is called on the disk
                (isTrash(path) ? "Trash" + path.drop { $0 != "/" } : path).localizedStandardContains(words)
            }
        }
    }

    /// The folder a path is in, by name.
    private static func place(_ path: String) -> String { Upkeep.place(Upkeep.folder(path)) }

    /// The folder the web app's Trash page shows, under the name it has on the disk.
    private static func isTrash(_ path: String) -> Bool { path.hasPrefix("_to_delete/") }

    /// "Renamed 12 files". Moves made in one go that weren't renames are told as what they were.
    static func title(_ moved: Moved) -> String {
        "\(moved.renames ? "Renamed" : "Moved") \(Upkeep.count(moved.all?.count ?? 1, "file", "files"))\(moved.isCut ? " or more" : "")"
    }

    /// "e.g. IMG_0001.jpg → 2026-12-03 Trip.jpg", or the folder for a move.
    static func example(_ moved: Moved) -> String {
        let move = moved.move
        return "e.g. \(Upkeep.name(move.fromPath)) → \(moved.renames ? Upkeep.name(move.toPath) : place(move.toPath))"
    }

    /// Takes one move back, and says so. The NAS's undo is for files: of a folder that went to the Trash
    /// it would say that it "no longer exists". Only such a move names no file and ends there, and the
    /// folder is put back as on the Trash's own page.
    static func undo(_ move: Move, on client: OneNASClient) async throws -> String {
        guard move.itemId == nil, isTrash(move.toPath) else {
            try await client.undoMoveRecord(move.id)
            return "Undone"
        }
        // The whole path, as its name may be another one now
        return "Put back in \(try await client.restore([move.toPath]).first ?? move.fromPath)"
    }

    /// The web app's question before a bulk rename is undone. The NAS undoes all of it, so one that
    /// may have more files than the list got is asked about without a number.
    static func undoQuestion(_ moved: Moved) -> String {
        let many = moved.open != 1 || moved.isCut
        let which = moved.isCut ? "all the" : many ? "the \(moved.open.formatted())" : "the"
        let files = "\(moved.renames ? "renamed" : "moved") file\(many ? "s" : "")"
        return moved.renames ? "Put \(which) \(files) back to \(many ? "their old names" : "its old name")?"
                             : "Put \(which) \(files) back where \(many ? "they were" : "it was")?"
    }

    /// The web app's words once a bulk rename has been undone.
    static func undone(_ result: BatchUndone, renames: Bool) -> String {
        "\(result.done.formatted()) back \(renames ? "to their old names" : "where they were")\(skipped(result.skipped.map(\.reason)))"
    }

    /// The question before the rows that are ticked are undone, by how many moves they stand for.
    static func undoQuestion(_ rows: [Moved]) -> String {
        let moves = Upkeep.count(rows.reduce(0) { $0 + $1.open }, "move", "moves")
        return "Undo \(moves)\(rows.contains(where: \.isCut) ? " or more" : "")?"
    }

    /// What's said once they have been: how many went back, and why others didn't.
    static func undone(_ moves: Int, skipped reasons: [String]) -> String { "\(moves.formatted()) undone\(skipped(reasons))" }

    private static func skipped(_ reasons: [String]) -> String {
        reasons.first.map { ", \(reasons.count.formatted()) skipped (\($0))" } ?? ""
    }
}

// MARK: - What the NAS is still at

extension Filing {
    /// What the NAS has been asked to do with files and hasn't answered for yet. It answers once it's
    /// done, which for a thousand files, or a big one going to another drive, can take many minutes,
    /// and until it gets to a file its lists go on naming it. So the app remembers, and not a page:
    /// whoever leaves Review and comes back isn't offered the same files again.
    @MainActor @Observable
    final class Underway {
        /// Review with its own History, and the History of every move. Each knows a file by a number
        /// of its own, and says itself what went wrong.
        enum Part { case review, moves }

        /// Suggestions decided in one go: all that wait, those for one folder, just these, or those the
        /// NAS finds by Review's filters.
        enum Many: Equatable {
            case everything, folder(String), these([Int]), lot(Lot)
            /// Decisions that are taken back, all that a page of History goes on with: nothing that waits.
            case decided

            /// Whether a suggestion is one of them. `folder` is where its file would go.
            func has(_ id: Int, to folder: String) -> Bool {
                switch self {
                case .everything, .lot: true
                case .folder(let one): one.onDisk == folder.onDisk
                case .these(let ids): ids.contains(id)
                case .decided: false
                }
            }

            /// The same for one on a list, which says enough about itself to hold it against a filter.
            func has(_ row: QueueRow) -> Bool {
                if case .lot(let lot) = self { return lot.mayHave(row) }
                return has(row.id, to: Upkeep.folder(row.toPath))
            }
        }

        private static var parts: [Part: Underway] = [:]
        private static weak var client: OneNASClient?

        /// The one for a part of the app, for as long as the sign-in lasts: what was asked with
        /// another one, or of another NAS, holds nothing up here.
        static func of(_ part: Part, _ session: Session) -> Underway {
            if session.client !== client {
                client = session.client
                parts = [:]
            }
            if let here = parts[part] { return here }
            let new = Underway(session)
            parts[part] = new
            return new
        }

        /// Files it's at one by one.
        private var ones: Set<Int> = []
        /// Those it's at in one go.
        private(set) var atMany: Many?
        /// It has been at them for a moment now, so a page says why its buttons wait. Not sooner: with a
        /// few files it answers at once, and the words would only make the page jump.
        private(set) var takesLong = false
        /// How many times it has answered. A list keeps this number from when it was asked for: what
        /// a later answer was about, it may not know yet.
        private(set) var answers = 0
        /// The files something was done with, each with the number of the answer that said so.
        private var done: [Int: Int] = [:]
        /// What went wrong, until a page has said it.
        @ObservationIgnored private var troubles: [String] = []
        /// What was done, for a page that closes as it's done to have said by the one under it.
        @ObservationIgnored private var news: (said: Said, at: Date)?
        private let session: Session

        init(_ session: Session) { self.session = session }

        /// It's at something, so nothing is to be asked for many at once.
        var isBusy: Bool { atMany != nil || !ones.isEmpty }

        /// It's at this one by itself.
        func isAt(_ id: Int) -> Bool { ones.contains(id) }

        /// Whether a file on a list has to be left alone: the NAS is at it, or has done it since the
        /// list was asked for, after `asOf` answers.
        func holds(_ id: Int, asOf: Int) -> Bool { ones.contains(id) || done[id, default: 0] > asOf }

        /// Has the NAS do something with one file. True when it went well.
        @discardableResult
        func one(_ id: Int, _ work: (OneNASClient) async throws -> Void) async -> Bool {
            guard ones.insert(id).inserted else { return false }
            var went = false
            let why = await session.attempt {
                try await work($0)
                went = true
            }
            ones.remove(id)
            answered(for: went ? [id] : [], trouble: why)
            return went
        }

        /// Has it do something with many. `work` gives those it was done with, and what there is to
        /// say about the rest. True when it went well for all.
        func many(_ these: Many, _ work: (OneNASClient) async throws -> (done: [Int], trouble: String?)) async -> Bool {
            atMany = these
            let moment = Task {
                try? await Task.sleep(for: .seconds(1))
                if !Task.isCancelled { takesLong = true }
            }
            var result: (done: [Int], trouble: String?)?
            let why = await session.attempt { result = try await work($0) }
            moment.cancel()
            (atMany, takesLong) = (nil, false)
            answered(for: result?.done ?? [], trouble: why ?? result?.trouble)
            return result != nil && result?.trouble == nil
        }

        /// The NAS has answered: `ids` are the files it did something with.
        func answered(for ids: [Int], trouble: String? = nil) {
            answers += 1
            done.merge(ids.map { ($0, answers) }) { $1 }
            if let trouble, !troubles.contains(trouble) { troubles.append(trouble) }
        }

        /// What went wrong since this was last asked, for the page that says it.
        func takeTrouble() -> String? {
            defer { troubles = [] }
            return troubles.isEmpty ? nil : troubles.joined(separator: "\n")
        }

        /// Leaves word of what was done for the page that's shown next.
        func tell(_ said: Said) { news = (said, .now) }

        /// What there is to say. After a while nobody knows any more what it was about.
        func takeNews() -> Said? {
            defer { news = nil }
            return news.flatMap { Date.now.timeIntervalSince($0.at) < 10 ? $0.said : nil }
        }
    }

    fileprivate struct Following: ViewModifier {
        var underway: Underway
        var by: String
        @Binding var problem: String?
        var said: Binding<Said?>?
        var load: () async -> Void
        @State private var onScreen = false

        func body(content: Content) -> some View {
            content
                .onAppear {
                    onScreen = true
                    say()
                }
                .onDisappear { onScreen = false }
                .task(id: "\(underway.answers) \(by)") {
                    say()
                    await load()
                }
        }

        private func say() {
            guard onScreen else { return }
            if let why = underway.takeTrouble() { problem = why }
            if let said, let news = underway.takeNews() { said.wrappedValue = news }
        }
    }
}

extension View {
    /// Reads a page's list when the page comes up, and again each time the NAS has answered for
    /// something, whichever page it was asked on; and when `by` changes, what else the list goes by.
    /// What went wrong is said on the page that's looked at: the one it was asked on may be long closed.
    /// With `said`, so is what a page left word of as it closed.
    func follows(_ underway: Filing.Underway, by: String = "", problem: Binding<String?>, said: Binding<Said?>? = nil,
                 load: @escaping () async -> Void) -> some View {
        modifier(Filing.Following(underway: underway, by: by, problem: problem, said: said, load: load))
    }
}

// MARK: - On a card

extension Filing {
    /// A rule's or an automation's sentence, with the values in it bold as on the web.
    struct Sentence: View {
        var phrases: [Phrase]
        /// The rule is turned off: its sentence steps back with it.
        var quiet = false

        var body: some View {
            Text(Filing.text(phrases))
                .font(.subheadline)
                .foregroundStyle(quiet ? Theme.muted : Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                // An arrow is read out by its name
                .accessibilityLabel(Filing.plain(phrases).replacingOccurrences(of: " → ", with: ", then "))
        }
    }

    /// The top of a card for something that can be turned off: its name, and the switch.
    struct NameAndSwitch: View {
        var name: String
        var on: Bool
        /// Nil for an account that only reads: a word stands where the switch would be.
        var turn: ((Bool) -> Void)?
        /// The switch's accessibilityIdentifier.
        var id = ""

        var body: some View {
            if let turn {
                Toggle(isOn: Binding(get: { on }, set: { turn($0) })) { title }
                    .tint(Theme.shared.track)
                    .accessibilityIdentifier(id)
            } else {
                HStack(spacing: 12) {
                    title.frame(maxWidth: .infinity, alignment: .leading)
                    ToneChip(text: on ? "On" : "Off")
                }
                .accessibilityElement(children: .combine)
            }
        }

        private var title: some View {
            Text(name).font(.body.weight(.semibold)).foregroundStyle(on ? Theme.ink : Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// A card's plain buttons, side by side and on to the next line when they don't fit: words in
    /// the accent, and one that deletes in the warning color, as the web app's small buttons are.
    /// While `busy` they wait, and a spinner says something is on its way to the NAS.
    struct Buttons<Content: View>: View {
        var busy = false
        @ViewBuilder var content: Content

        var body: some View {
            Flow(spacing: 0, lineSpacing: 0) {
                content.opacity(busy ? 0.45 : 1)
                if busy { ProgressView().controlSize(.small).padding(.leading, 10) }
            }
            .buttonStyle(.doorLink)
            .disabled(busy)
            // Each button keeps a finger's room around its words. The card's own spacing stands
            // for that room at the edges, so the words line up with the rest of the card.
            .padding(.leading, -10)
            .padding(.vertical, -10)
        }
    }
}

// MARK: - In a form

extension Filing {
    /// How trying a rule or an automation on the files already here went.
    enum Trial: Equatable, Sendable {
        /// Nothing to try yet.
        case idle
        case found(Matches)
        /// The NAS couldn't try it, and why.
        case failed(String)
    }

    /// Waits for typing to pause, as the web's forms do, then asks the NAS how many files match.
    /// Nil when what was typed has changed meanwhile or the form has gone: the answer is nobody's.
    @MainActor static func trial(_ session: Session, _ ask: (OneNASClient) async throws -> Matches) async -> Trial? {
        try? await Task.sleep(for: .milliseconds(400))
        guard !Task.isCancelled else { return nil }
        var found: Matches?
        let words = await session.attempt { found = try await ask($0) }
        guard !Task.isCancelled else { return nil }
        if let found { return .found(found) }
        return words.map(Trial.failed)
    }

    /// A word that may be missing, as a field edits it: empty stands for none.
    @MainActor static func filled(_ word: Binding<String?>) -> Binding<String> {
        Binding(get: { word.wrappedValue ?? "" }, set: { word.wrappedValue = $0.isEmpty ? nil : $0 })
    }

    /// The NAS's categories as a form's choices, after its words for "no category".
    static func categories(_ config: ServerConfig?, none: String, with chosen: String?) -> [(value: String, label: String)] {
        choices([("", none)] + (config?.categories ?? []).map { ($0, $0) }, with: chosen ?? "")
    }

    /// What trying a rule or an automation found: the web forms' note, on the accent's tint. A
    /// row of a form by itself in its section, so the tint fills the section's card.
    struct TestNote: View {
        var trial: Trial
        /// What it says while there's nothing to try.
        var waiting: String
        /// How many files match, in words.
        var words: (Int) -> [Phrase]

        var body: some View {
            VStack(alignment: .leading, spacing: 6) {
                switch trial {
                case .idle: Text(waiting).foregroundStyle(Theme.ink)
                case .failed(let why): Text(why).foregroundStyle(Theme.warn)
                case .found(let matches):
                    Text(Filing.text(words(matches.matched))).foregroundStyle(Theme.ink)
                    if !matches.sample.isEmpty {
                        VStack(alignment: .leading, spacing: 3) {
                            ForEach(matches.sample) { Text($0.path).font(.caption).foregroundStyle(Theme.muted) }
                        }
                    }
                }
            }
            .font(.footnote)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .listRowBackground(Theme.shared.soft)
            .accessibilityElement(children: .combine)
        }
    }

    /// A field of a form under its name, as the web's forms put a label over each input. The name
    /// is the field's own for VoiceOver.
    struct TextRow: View {
        var label: String
        var prompt = ""
        @Binding var text: String
        /// Words the NAS matches or keeps as they are typed (a pattern, tags): nothing is
        /// capitalized or corrected.
        var asTyped = false
        /// A whole number: "60 days" pasted in is 60.
        var number = false
        /// A number that can have a part of one: 0.5.
        var decimal = false
        /// The most letters it takes, where the web's field has a limit.
        var most = 1000
        /// The field's accessibilityIdentifier.
        var id = ""

        var body: some View {
            VStack(alignment: .leading, spacing: 4) {
                FieldName(text: label)
                field.onChange(of: text) { _, now in
                    let kept = String((number ? now.filter { $0.isWholeNumber || $0 == "-" } : now).prefix(most))
                    if kept != now { text = kept }
                }
            }
            .padding(.vertical, 2)
        }

        private var field: some View {
            TextField(label, text: $text, prompt: .standIn(prompt))
                .foregroundStyle(Theme.ink)
                .keyboardType(number ? .numberPad : decimal ? .decimalPad : .default)
                .textInputAutocapitalization(number || asTyped ? .never : .sentences)
                .autocorrectionDisabled(number || asTyped)
                .accessibilityLabel(label)
                .accessibilityIdentifier(id)
        }
    }

    /// A choice in a form under its name, like a TextRow: what's chosen, and a menu of the rest.
    struct ChoiceRow<Value: Hashable>: View {
        var label: String
        @Binding var value: Value
        var options: [(value: Value, label: String)]
        /// The menu's accessibilityIdentifier.
        var id = ""

        var body: some View {
            let chosen = options.first { $0.value == value }?.label ?? ""
            Menu {
                Picker(label, selection: $value) {
                    ForEach(options, id: \.value) { Text($0.label).tag($0.value) }
                }
            } label: {
                VStack(alignment: .leading, spacing: 4) {
                    FieldName(text: label)
                    HStack(spacing: 8) {
                        Text(chosen).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                        Spacer(minLength: 8)
                        Image(systemName: "chevron.up.chevron.down").font(.footnote.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                    }
                }
                .padding(.vertical, 2)
                .contentShape(Rectangle())
            }
            .accessibilityLabel(label)
            .accessibilityValue(chosen)
            .accessibilityIdentifier(id)
        }
    }

    /// A folder in a form: typed, as in the web's field, or picked from the NAS's own folders.
    struct FolderRow: View {
        var label: String
        var prompt = ""
        @Binding var text: String
        /// A line under the field that says more about what it takes.
        var help: String?
        var id = ""
        /// Opens the folder picker. The form holds that sheet, not this row: a list lets go of a
        /// row that scrolls away.
        var choose: () -> Void
        @Environment(\.dynamicTypeSize) private var typeSize

        var body: some View {
            // With the largest type the word goes under the field: beside it there'd be room for
            // neither, and each folder would show a few letters
            let large = typeSize.isAccessibilitySize
            let layout = large ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: 0))
            VStack(alignment: .leading, spacing: 4) {
                FieldName(text: label)
                layout {
                    TextField(label, text: $text, prompt: .standIn(prompt))
                        .foregroundStyle(Theme.ink)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .accessibilityLabel(label)
                        .accessibilityIdentifier(id)
                    Button("Choose", action: choose)
                        .buttonStyle(.doorLink)
                        // A finger's room around the word, which the row doesn't grow by
                        .padding(.vertical, large ? 0 : -12)
                        .padding(large ? .leading : .trailing, -10)
                        .accessibilityLabel("Choose a folder")
                }
                if let help {
                    Text(help).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.vertical, 2)
        }
    }

    /// The name over a field.
    private struct FieldName: View {
        var text: String

        var body: some View {
            Text(text).font(.footnote).foregroundStyle(Theme.muted).multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityHidden(true)
        }
    }

    /// A form's Cancel, which doesn't throw away what was typed without asking.
    struct CancelButton: View {
        /// Something on the form differs from what it opened with.
        var changed: Bool
        var close: () -> Void
        @State private var discarding = false

        var body: some View {
            Button("Cancel") { if changed { discarding = true } else { close() } }
                // On the button itself: iOS draws the question beside what it's attached to
                .confirmationDialog("Discard your changes?", isPresented: $discarding, titleVisibility: .visible) {
                    Button("Discard changes", role: .destructive, action: close)
                    Button("Keep editing", role: .cancel) {}
                }
        }
    }
}

// MARK: - A file's reminders

extension Filing {
    /// One file's reminders, as the web app lists them in the file's details: what each is about
    /// and when it comes due, with a cross to take it away and "Remind me…" for another. Adding
    /// and removing are for the owner and editors, as on the web; anyone else only reads. A sheet
    /// of its own: `.sheet { Filing.RemindersSheet(item: file) }`. `adding` opens it on a new
    /// reminder, for a file that has none to show.
    struct RemindersSheet: View {
        var item: Item
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var path: [Adding]
        @State private var reminders: Loaded<[Reminder]> = .waiting
        @State private var round = Round()
        @State private var problem: String?
        @State private var said: Said?
        /// Reminders being taken away.
        @State private var busy: Set<Int> = []

        private enum Adding: Hashable { case another }

        init(item: Item, adding: Bool = false) {
            self.item = item
            _path = State(initialValue: adding ? [.another] : [])
        }

        var body: some View {
            NavigationStack(path: $path) {
                LoadedView(state: reminders, retry: load, onItsOwn: true) { list in
                    CardList {
                        Section {
                            if list.isEmpty {
                                EmptyNote(icon: "bell", title: "No reminders for this file",
                                              text: session.canEdit ? "Be reminded on a day you pick, or some days before the file ends."
                                                                    : "Reminders set for this file show here.")
                            }
                            ForEach(list) { reminder in row(reminder) }
                        } header: {
                            Text(item.displayName).textCase(nil)
                        }
                        if session.canEdit {
                            Section {
                                NavigationLink(value: Adding.another) { SettingsLabel(title: "Remind me…", icon: "bell.badge") }
                                    .accessibilityIdentifier("remindersAdd")
                            }
                        }
                    }
                    .pulledDown { await load() }
                }
                .navigationTitle("Reminders")
                .navigationBarTitleDisplayMode(.inline)
                .navigationDestination(for: Adding.self) { _ in
                    ReminderEditor(item: item) { now in
                        // Newer than a list that's still on its way
                        _ = round.ask()
                        reminders = .here(now)
                        said = Said("You'll be reminded")
                    }
                }
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") { dismiss() }.accessibilityIdentifier("remindersDone")
                    }
                }
                .said($said)
                .problem($problem)
                .task { await load() }
            }
        }

        private func row(_ reminder: Reminder) -> some View {
            HStack(spacing: 8) {
                SettingsLabel(title: reminder.text.isEmpty ? "Reminder" : reminder.text, icon: "bell", detail: Filing.when(reminder))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                if session.canEdit {
                    Button { remove(reminder) } label: {
                        Image(systemName: "xmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                            .padding(.horizontal, 6).frame(minWidth: 44, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.borderless)
                    .disabled(busy.contains(reminder.id))
                    .padding(.trailing, -12)
                    .accessibilityLabel("Remove")
                    .accessibilityIdentifier("remindersRemove")
                }
            }
        }

        /// The web app asks nothing first: a reminder is soon set again.
        private func remove(_ reminder: Reminder) {
            Task {
                busy.insert(reminder.id)
                var gone = false
                problem = await session.attempt {
                    try await $0.removeReminder(reminder.id)
                    gone = true
                }
                if gone, let list = reminders.value { reminders = .here(list.filter { $0.id != reminder.id }) }
                await load()
                busy.remove(reminder.id)
            }
        }

        private func load() async {
            await session.load($reminders, round: $round) { try await $0.reminders(item: item.id) }
        }
    }

    /// The web app's "Remind me about this file": what the reminder is about, and when: on a day,
    /// or, for a file that has an end date, some days before it. A page of the reminders' sheet.
    struct ReminderEditor: View {
        var item: Item
        /// Given the file's reminders as they are once this one is saved.
        var saved: ([Reminder]) -> Void
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var text = ""
        /// Counted back from the day the file ends, not set for a day.
        @State private var counted = false
        @State private var day = Calendar.current.date(byAdding: .day, value: 1, to: .now) ?? .now
        @State private var before = ""
        @State private var working = false
        @State private var problem: String?

        /// The days counted back, when that's what is chosen and the NAS takes the number typed.
        private var days: Int? {
            guard counted, item.expires != nil, let n = Filing.number(from: before), (0...3650).contains(n) else { return nil }
            return n
        }

        var body: some View {
            CardForm {
                Section {
                    TextRow(label: "About", prompt: "Renew it", text: $text, most: 200, id: "remindersAbout")
                }
                Section {
                    // The web's date field can be left empty, which is how its form says "count back
                    // from the end date". A date picker always holds a day, so here that's a choice.
                    if item.expires != nil {
                        Picker("When", selection: $counted) {
                            Text("On a day").tag(false)
                            Text("Before it ends").tag(true)
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .accessibilityIdentifier("remindersWhen")
                    }
                    if counted, let ends = item.expires {
                        TextRow(label: "Days before it ends (\(ends.asDay))", prompt: "30",
                                text: $before, number: true, most: 4, id: "remindersBefore")
                    } else {
                        DatePicker(selection: $day, displayedComponents: .date) { Text("On").foregroundStyle(Theme.ink) }
                            .accessibilityIdentifier("remindersOn")
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Remind me about this file")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { save() }
                        .disabled(working || (counted && item.expires != nil && days == nil))
                        .accessibilityIdentifier("remindersSave")
                }
            }
            .problem($problem)
            // Putting the keyboard away with a swipe doesn't take the sheet and what was typed along
            .interactiveDismissDisabled(!text.isEmpty || !before.isEmpty)
        }

        private func save() {
            let about = text.trimmingCharacters(in: .whitespaces)
            let count = days
            let on = count == nil ? day : nil
            working = true
            Task {
                defer { working = false }
                var now: [Reminder]?
                problem = await session.attempt { now = try await $0.addReminder(item: item.id, text: about, on: on, before: count) }
                if let now {
                    saved(now)
                    dismiss()
                }
            }
        }
    }
}
