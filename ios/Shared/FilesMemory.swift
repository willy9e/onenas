import CryptoKit
import Foundation

/// What the Files extension keeps between two askings, in the folder it shares with the app: iOS starts
/// and ends the extension as it likes.
enum FilesMemory {
    /// For when the place goes from the Files app: what was known of it was the last account's.
    static func forget() {
        for shelf in [FilesSeen().shelf, FilesSent().shelf] { try? FileManager.default.removeItem(at: shelf) }
    }

    /// The name of the file about something whose own name can be long, or have a slash in it.
    static func name(_ about: String) -> String {
        SHA256.hash(data: Data(about.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}

/// What Files was last shown of each folder. OneNAS has no feed of changes by file number, so what's gone
/// from a folder is found by listing it again and comparing.
struct FilesSeen: Sendable {
    /// A file for each folder: its path on the first line, then what was in it.
    var shelf = SharedStore.container.appendingPathComponent("files-seen", isDirectory: true)

    private func file(_ path: String) -> URL { shelf.appendingPathComponent(FilesMemory.name(path)) }

    private static func lines(_ file: URL) -> [String] {
        ((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
    }

    func ids(in path: String) -> Set<String> {
        let lines = Self.lines(file(path))
        return lines.first == path ? Set(lines.dropFirst()) : []
    }

    func remember(_ ids: [String], in path: String) {
        try? FileManager.default.createDirectory(at: shelf, withIntermediateDirectories: true)
        try? Data(([path] + ids).joined(separator: "\n").utf8).write(to: file(path), options: .atomic)
    }

    func forget(_ path: String) { try? FileManager.default.removeItem(at: file(path)) }

    /// The folders Files has been shown, the last one listed first.
    func folders(atMost: Int = 40) -> [String] {
        let files = (try? FileManager.default.contentsOfDirectory(at: shelf, includingPropertiesForKeys: [.contentModificationDateKey])) ?? []
        func listed(_ file: URL) -> Date { (try? file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast }
        return files.map { ($0, listed($0)) }.sorted { $0.1 > $1.1 }.prefix(atMost).compactMap { old, _ in
            guard let path = Self.lines(old).first else { return nil }
            // Earlier versions named it by the end of the path, which two long ones can have in common
            if old.lastPathComponent != FilesMemory.name(path) {
                guard (try? FileManager.default.moveItem(at: old, to: file(path))) != nil else {
                    try? FileManager.default.removeItem(at: old)
                    return nil
                }
            }
            return path
        }
    }

    /// What a look round makes of what Files was shown in a folder (`before`) and none of the folders has
    /// any more (`here`). A list of the whole folder is word enough that something is gone from it. One
    /// that was cut short isn't: a new name pushes another off its end. Those files are to be asked for.
    static func missing(_ before: Set<String>, from here: Set<String>, isCut: Bool) -> (gone: Set<String>, unsure: Set<String>) {
        let missing = before.subtracting(here)
        let unsure: Set<String> = isCut ? missing.filter { $0.hasPrefix("f/") } : []         // folders are all listed
        return (missing.subtracting(unsure), unsure)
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
}
