import CryptoKit
import Foundation

/// What the Files extension keeps between two askings, in the folder it shares with the app: iOS starts
/// and ends the extension as it likes.
enum FilesMemory {
    /// For when the place goes from the Files app: what was known of it was the last account's.
    static func forget() {
        for shelf in [FilesSeen().shelf, FilesSent().shelf, FilesTold().file, FolderMarks.shared.file] { try? FileManager.default.removeItem(at: shelf) }
    }

    /// The name of the file about something whose own name can be long, or have a slash in it.
    static func name(_ about: String) -> String {
        SHA256.hash(data: Data(about.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}

/// What iOS knows each folder by. The NAS has no numbers for folders, so it's the path a folder had when Files
/// was first shown it. That has to stay for as long as the folder is there. Of one that has got another name
/// in Files it's written down here where it is now, and what's inside it goes by that too.
struct FolderMarks: Sendable {
    struct Now: Codable, Equatable, Sendable {
        /// What iOS knows it by.
        var mark: String
        /// Where the NAS has it.
        var path: String
    }

    static let shared = FolderMarks()
    var file = SharedStore.container.appendingPathComponent("files-marks.json")
    private static let lock = NSLock()

    /// Nil when it's gone and another folder is in its place. iOS can still ask for things to be done to it, and
    /// they mustn't be done to that one.
    func path(of mark: String) -> String? {
        Self.lock.withLock { Self.path(of: mark, in: read()) }
    }

    /// Where it is by now, if it or a folder it's in has got another name since it was at `old`. Nil for one that's
    /// known to be gone: its first name says nothing any more, and can be another's.
    func path(of mark: String, after old: String) -> String? {
        Self.lock.withLock {
            let all = read()
            guard let (its, _) = Self.closest(\.mark, to: mark, in: all), Self.rest(of: old, below: its.path) == nil else { return nil }
            return Self.path(of: mark, in: all)
        }
    }

    func mark(of path: String) -> String {
        Self.lock.withLock {
            let all = read(), mark = Self.mark(of: path, in: all)
            guard let (other, rest) = Self.closest(\.mark, to: mark, in: all), !Self.isSame(other.path + rest, path) else { return mark }
            // iOS knows another one by that, which had this place before it got its own name. No path begins
            // with a slash, so this is nobody's
            let new = Now(mark: "//" + UUID().uuidString, path: String(decoding: path.utf8.dropLast(rest.utf8.count), as: UTF8.self))
            write(all + [new])
            return new.mark + rest
        }
    }

    /// Made in Files just now, where there was one before. iOS can ask for that one to be deleted once more, so this
    /// one gets a mark that was never another's.
    func made(_ path: String) {
        Self.lock.withLock {
            write(read().filter { Self.rest(of: $0.path, below: path) == nil } + [Now(mark: "//" + UUID().uuidString, path: path)])
        }
    }

    /// The NAS has given it another name.
    func moved(_ mark: String, to path: String) {
        Self.lock.withLock {
            var all = read()
            guard let old = Self.path(of: mark, in: all), !Self.isSame(old, path) else { return }
            // Nothing was there, or the NAS wouldn't have put it there: what's still said of that place is old
            all.removeAll { Self.rest(of: $0.path, below: path) != nil }
            for i in all.indices {
                if let rest = Self.rest(of: all[i].path, below: old) { all[i].path = path + rest }
            }
            if !all.contains(where: { Self.isSame($0.mark, mark) }) { all.append(Now(mark: mark, path: path)) }
            write(all)
        }
    }

    /// iOS knows that it's gone, with all that was in it. It can be told so more than once.
    func forget(_ mark: String) {
        Self.lock.withLock {
            let all = read(), path = Self.path(of: mark, in: all)
            let left = all.filter { one in Self.rest(of: one.mark, below: mark) == nil && path.flatMap { Self.rest(of: one.path, below: $0) } == nil }
            if left != all { write(left) }
        }
    }

    /// Whether it's one of these folders itself, or anywhere inside one. Of those that are gone only the marks still
    /// say so.
    func isWithin(_ mark: String, _ tops: [String]) -> Bool {
        if tops.contains(where: { Self.rest(of: mark, below: $0) != nil }) { return true }
        return Self.lock.withLock {
            let all = read()
            guard let path = Self.path(of: mark, in: all) else { return false }
            return tops.contains { Self.path(of: $0, in: all).flatMap { Self.rest(of: path, below: $0) } != nil }
        }
    }

    private func read() -> [Now] { (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode([Now].self, from: $0) } ?? [] }
    private func write(_ all: [Now]) { try? JSONEncoder().encode(all).write(to: file, options: .atomic) }

    private static func path(of mark: String, in all: [Now]) -> String? {
        let path = closest(\.mark, to: mark, in: all).map { $0.path + $1 } ?? mark
        return path.hasPrefix("/") || !isSame(self.mark(of: path, in: all), mark) ? nil : path
    }

    private static func mark(of path: String, in all: [Now]) -> String {
        closest(\.path, to: path, in: all).map { $0.mark + $1 } ?? path
    }

    /// What's written down of a folder itself, or else of the closest one it's in, and the way on from there.
    private static func closest(_ what: KeyPath<Now, String>, to whole: String, in all: [Now]) -> (Now, String)? {
        all.compactMap { one in rest(of: whole, below: one[keyPath: what]).map { (one, $0) } }.min { $0.1.utf8.count < $1.1.utf8.count }
    }

    /// Byte for byte: two names that read the same can be two folders to the NAS.
    private static func isSame(_ one: String, _ other: String) -> Bool { one.utf8.elementsEqual(other.utf8) }

    /// Empty for the folder itself, "/a/b" for what's in it, nil for any other. Byte for byte, too.
    private static func rest(of whole: String, below top: String) -> String? {
        guard whole.utf8.starts(with: top.utf8) else { return nil }
        let rest = whole.utf8.dropFirst(top.utf8.count)
        return rest.isEmpty || rest.first == UInt8(ascii: "/") ? String(decoding: rest, as: UTF8.self) : nil
    }
}

/// Keeps what's done to folders apart, and what the NAS is asked meanwhile. Seen half way through, one that
/// gets another name is a new folder, and the one Files has is gone.
actor Turns {
    static let shared = Turns()
    private var isTaken = false
    private var turns = 0

    func alone<T: Sendable>(_ work: @Sendable () async throws -> T) async throws -> T {
        while isTaken { try await Task.sleep(for: .milliseconds(50)) }
        isTaken = true
        turns += 1
        defer { isTaken = false }
        return try await work()
    }

    /// Something was done to a file. That can take long, and goes on beside everything else; but a folder that
    /// was listed before it was done is listed once more.
    func passed() { turns += 1 }

    /// For asking: once more, if something was done in the meantime.
    nonisolated func between<T: Sendable>(_ work: @Sendable () async throws -> T) async throws -> T {
        while true {
            let before = try await quiet()
            do {
                let found = try await work()
                if await turns == before { return found }
            } catch {
                guard await turns != before else { throw error }
            }
        }
    }

    private func quiet() async throws -> Int {
        while isTaken { try await Task.sleep(for: .milliseconds(50)) }
        return turns
    }
}

/// What Files was last shown of each folder. OneNAS has no feed of changes by file number, so what's gone
/// from a folder is found by listing it again and comparing. A folder is named by its mark here.
struct FilesSeen: Sendable {
    /// A file for each folder: its mark on the first line, its stamp (`FilesRound.stamp`) on the second if there's
    /// one ("=…"), then what was in it ("~f/…" for what's `beyond` its list).
    var shelf = SharedStore.container.appendingPathComponent("files-seen", isDirectory: true)
    /// iOS adds several files at once, and asks what has changed meanwhile: one mustn't be written down without
    /// the other.
    private static let lock = NSLock()

    private func file(_ mark: String) -> URL { shelf.appendingPathComponent(FilesMemory.name(mark)) }

    private static func lines(_ file: URL) -> [String] {
        ((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
    }

    func ids(in mark: String) -> Set<String> {
        let lines = Self.lines(file(mark))
        return lines.first == mark ? Set(lines.dropFirst().filter { !$0.hasPrefix("=") }.map { $0.hasPrefix("~") ? String($0.dropFirst()) : $0 }) : []
    }

    /// All that goes with folders that are gone: the folders in them, and what was in each. What was moved out of
    /// them in Files is known in another folder by now, and stays.
    func inside(_ gone: [String], _ marks: FolderMarks) -> Set<String> {
        guard !gone.isEmpty else { return [] }
        let all = folders(atMost: .max), those = all.filter { marks.isWithin($0, gone) }
        var inside = Set(those.flatMap(ids))
        for var mark in those {
            // iOS has the folders on the way there too, though they may never have been opened in Files
            while marks.isWithin(mark, gone), inside.insert("d/" + mark).inserted {
                mark = mark.lastIndex(of: "/").map { String(mark[..<$0]) } ?? ""
            }
        }
        for mark in all where !those.contains(mark) { inside.subtract(ids(in: mark)) }
        return inside
    }

    /// Files that were found in the folder, though its list was cut short before it came to them.
    func beyond(in mark: String) -> Set<String> {
        let lines = Self.lines(file(mark))
        return lines.first == mark ? Set(lines.filter { $0.hasPrefix("~") }.map { String($0.dropFirst()) }) : []
    }

    /// What it was like when iOS was last told all of it; nil if it never was.
    func stamp(of mark: String) -> String? {
        let lines = Self.lines(file(mark))
        guard lines.first == mark, lines.count > 1, lines[1].hasPrefix("=") else { return nil }
        return String(lines[1].dropFirst())
    }

    /// `known` is what was known to be in it before the NAS was asked: what has been added in Files since stays.
    func remember(_ ids: [String], beyond: [String] = [], in mark: String, stamp: String? = nil, known: Set<String>? = nil) {
        Self.lock.withLock {
            let since = known.map { self.ids(in: mark).subtracting($0).subtracting(ids) } ?? []
            write([mark] + (stamp.map { ["=" + $0] } ?? []) + ids + since + beyond.map { "~" + $0 })
        }
    }

    private func write(_ lines: [String]) {
        try? FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
        try? Data(lines.joined(separator: "\n").utf8).write(to: file(lines[0]), options: .atomic)
    }

    /// Put there in Files just now.
    func add(_ id: String, in mark: String) {
        Self.lock.withLock {
            guard !ids(in: mark).contains(id) else { return }
            let lines = Self.lines(file(mark))
            write((lines.first == mark ? lines : [mark]) + [id])
        }
    }

    /// A folder made in Files. iOS never asks what's in one it made itself, so from now on it's looked at.
    func start(_ mark: String) {
        if Self.lines(file(mark)).first != mark { remember([], in: mark) }
    }

    /// iOS wasn't told all of it after all.
    func untold(_ mark: String) {
        Self.lock.withLock {
            if stamp(of: mark) != nil { write([mark] + Self.lines(file(mark)).dropFirst(2)) }
        }
    }

    /// Something was done to it in Files, so iOS has it otherwise than it was last told. That can be undone on the web
    /// before anybody looks, and the folder it was in looks then as if there were nothing to tell.
    func touched(_ id: String) {
        for file in (try? FileManager.default.contentsOfDirectory(at: shelf, includingPropertiesForKeys: nil)) ?? [] {
            let lines = Self.lines(file)
            if lines.contains(id), let mark = lines.first { untold(mark) }
        }
    }

    /// Of folders that are gone, and of all that were in them.
    func forget(_ gone: [String], _ marks: FolderMarks = .shared) {
        for one in folders(atMost: .max) where marks.isWithin(one, gone) { try? FileManager.default.removeItem(at: file(one)) }
    }

    /// The folders Files has been shown, the last one listed first.
    func folders(atMost: Int = 40) -> [String] {
        let files = (try? FileManager.default.contentsOfDirectory(at: shelf, includingPropertiesForKeys: [.contentModificationDateKey])) ?? []
        func listed(_ file: URL) -> Date { (try? file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast }
        return files.map { ($0, listed($0)) }.sorted { $0.1 > $1.1 }.prefix(atMost).compactMap { old, _ in
            guard let mark = Self.lines(old).first else { return nil }
            // Earlier versions named it by the end of the path, which two long ones can have in common
            if old.lastPathComponent != FilesMemory.name(mark) {
                guard (try? FileManager.default.moveItem(at: old, to: file(mark))) != nil else {
                    try? FileManager.default.removeItem(at: old)
                    return nil
                }
            }
            return mark
        }
    }
}

/// What iOS was told the last time it asked what had changed. That may never have got there: iOS can end the
/// extension at any moment, and itself with the iPhone. It asks from the same point then as it did before, and
/// has to be told all of it once more, since `FilesSeen` has it as told.
struct FilesTold: Sendable {
    private struct Answer: Codable {
        /// Where iOS asked from.
        var point: Data
        /// The folders it was told all of.
        var folders: [String]
        var gone: [String]
    }

    var file = SharedStore.container.appendingPathComponent("files-told.json")

    func keep(_ folders: [String], gone: Set<String>, from point: Data) {
        try? JSONEncoder().encode(Answer(point: point, folders: folders, gone: gone.sorted())).write(to: file, options: .atomic)
    }

    /// Whether iOS asks for the last answer again. The next look at all the folders gives it, then.
    func isAskedAgain(from point: Data, _ seen: FilesSeen) -> Bool {
        guard let last = (try? Data(contentsOf: file)).flatMap({ try? JSONDecoder().decode(Answer.self, from: $0) }), last.point == point else { return false }
        last.folders.forEach(seen.untold)
        // In whatever folder it was: anything that isn't where it's looked for is asked for by itself
        if !last.gone.isEmpty { seen.remember(seen.ids(in: "").union(last.gone).sorted(), in: "") }
        return true
    }
}

/// What was added in the Files app and has reached the NAS. The NAS lists a file only some time after it
/// has come, and until it does iOS isn't told that it's there: it asks again then, and also when the
/// extension was closed meanwhile. By this it's known not to send the file a second time.
struct FilesSent: Sendable {
    struct Note: Codable, Equatable, Sendable {
        /// Where the NAS put it.
        var path: String
        /// What was sent: a file that's changed since is another one.
        var size: Int64
        var changed: Date?
        var at = Date.now
        /// iOS knows that it's there. Missing in what earlier versions wrote down.
        var isTold: Bool?
    }

    var shelf = SharedStore.container.appendingPathComponent("files-sent", isDirectory: true)

    /// `id` is what iOS calls the file while it's being added, however often it asks.
    func note(for id: String, size: Int64, changed: Date?) -> Note? {
        guard let data = try? Data(contentsOf: shelf.appendingPathComponent(FilesMemory.name(id))),
              let note = try? JSONDecoder().decode(Note.self, from: data) else { return nil }
        return note.size == size && note.changed == changed ? note : nil
    }

    func keep(_ note: Note, for id: String) {
        try? FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
        // iOS doesn't say when it has stopped asking: after a week it has
        for old in (try? FileManager.default.contentsOfDirectory(at: shelf, includingPropertiesForKeys: [.contentModificationDateKey])) ?? [] {
            let at = try? old.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate
            if let at, note.at.timeIntervalSince(at) > 7 * 86_400 { try? FileManager.default.removeItem(at: old) }
        }
        try? JSONEncoder().encode(note).write(to: shelf.appendingPathComponent(FilesMemory.name(id)), options: .atomic)
    }

    func told(_ id: String) {
        let file = shelf.appendingPathComponent(FilesMemory.name(id))
        guard let data = try? Data(contentsOf: file), var note = try? JSONDecoder().decode(Note.self, from: data) else { return }
        note.isTold = true
        try? JSONEncoder().encode(note).write(to: file, options: .atomic)
    }

    /// Where the NAS has files that iOS is still adding. Shown them as something new, it would have them twice.
    /// It may have stopped (the file was deleted there before it was all done), so that's only for a while.
    func waiting(at now: Date = .now) -> Set<String> {
        let files = (try? FileManager.default.contentsOfDirectory(at: shelf, includingPropertiesForKeys: [.contentModificationDateKey])) ?? []
        return Set(files.compactMap { file in
            guard let written = try? file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate, now.timeIntervalSince(written) < 600,
                  let data = try? Data(contentsOf: file), let note = try? JSONDecoder().decode(Note.self, from: data) else { return nil }
            return note.isTold == true || now.timeIntervalSince(note.at) >= 600 ? nil : note.path
        })
    }

    /// A folder has got another name, and what was sent there is found by the new one.
    func moved(_ folder: String, to path: String) {
        for file in (try? FileManager.default.contentsOfDirectory(at: shelf, includingPropertiesForKeys: nil)) ?? [] {
            guard let data = try? Data(contentsOf: file), var note = try? JSONDecoder().decode(Note.self, from: data),
                  note.path.utf8.starts(with: (folder + "/").utf8) else { continue }
            note.path = path + String(decoding: note.path.utf8.dropFirst(folder.utf8.count), as: UTF8.self)
            try? JSONEncoder().encode(note).write(to: file, options: .atomic)
        }
    }
}
