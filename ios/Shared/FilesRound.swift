import CryptoKit
import Foundation
import os

/// One file or folder in the Files app, as far as finding out what has changed goes.
protocol FilesEntry: Sendable {
    /// What iOS knows it by: "f/…" for a file, "d/…" for a folder.
    var key: String { get }
    /// The mark of the folder it's in.
    var place: String { get }
    /// All that Files shows of it. Where that's the same as before, there's nothing to tell.
    var looks: String { get }
}

/// A look round folders that Files has been shown: what has changed in them since iOS was last told, and
/// what's gone. OneNAS has no feed of changes, so each folder is listed again and compared.
struct FilesRound<Entry: FilesEntry>: Sendable {
    typealias List = (items: [Entry], isCut: Bool)

    private(set) var changed: [Entry] = []
    private(set) var gone: Set<String> = []
    /// There was more to tell than goes in one telling: iOS is to ask again.
    private(set) var isMore = false
    private var notes: [Note] = []
    /// Files that were found in another folder than the one they were in.
    private var moved: [Entry] = []

    private struct Note: Sendable {
        var mark: String
        var ids: [String]
        var beyond: [String]
        var stamp: String?
    }

    /// Tells one state of a folder from another, in whatever order it's listed.
    static func stamp(_ items: [Entry]) -> String {
        var hash = SHA256()
        for line in items.map({ "\($0.key)|\($0.looks)" }).sorted() {
            hash.update(data: Data(line.utf8))
            hash.update(data: Data([0]))
        }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }

    /// - Parameters:
    ///   - isAll: these are all the folders that Files has been shown.
    ///   - most: how many things are enough for one telling. iOS has a limit, and an extension little memory.
    ///   - asks: how many files that are missing are asked for by themselves.
    ///   - find: a file or folder as it is now, or nil when the NAS doesn't have it.
    static func look(at marks: [String], isAll: Bool, seen: FilesSeen, most: Int = 4000, asks: Int = 100,
                     list: @Sendable (String) async throws -> List, find: @escaping @Sendable (String) async throws -> Entry?) async throws -> Self {
        var round = Self(), isAll = isAll, troubles = 0
        var looks: [(mark: String, ids: [String], isCut: Bool, stamp: String)] = []
        for mark in marks {
            guard round.changed.count < most else {
                round.isMore = true
                isAll = false
                break
            }
            do {
                let now = try await list(mark), stamp = Self.stamp(now.items)
                if stamp != seen.stamp(of: mark) { round.changed += now.items }
                looks.append((mark, now.items.map(\.key), now.isCut, stamp))
            } catch APIError.notFound where !mark.isEmpty {
                round.gone.insert("d/" + mark)          // not one of this account's any more
            } catch let trouble as APIError where trouble.isAboutOneFolder && troubles < 2 {
                troubles += 1                           // that's no reason to say nothing of the others
                isAll = false
            }
        }

        // The folders in a folder are always all listed. A file that isn't there may be in another folder by
        // now, and a list that was cut short leaves some out: a new name pushes another off its end
        let here = Set(looks.flatMap(\.ids))
        var missing: [(look: Int, id: String)] = [], beyond: [(look: Int, id: String)] = []
        for (n, look) in looks.enumerated() {
            let known = look.isCut ? seen.beyond(in: look.mark) : []
            for id in seen.ids(in: look.mark).subtracting(here).sorted() {
                if id.hasPrefix("d/") { round.gone.insert(id) } else if known.contains(id) { beyond.append((n, id)) } else { missing.append((n, id)) }
            }
        }
        // Those that were found beyond the end before come last, and others of them each time
        let all = missing + beyond.shuffled()
        var left = [[String]](repeating: [], count: looks.count), still = left, unsure: Set<Int> = []
        for (one, entry) in zip(all, try await Self.find(all.prefix(asks).map(\.id), with: find)) {
            let look = looks[one.look]
            // Still there, though a list of the whole folder doesn't have it: it isn't shown to this account
            guard let entry, entry.place != look.mark || look.isCut else {
                round.gone.insert(one.id)
                continue
            }
            round.changed.append(entry)
            if entry.place == look.mark { still[one.look].append(one.id) } else { round.moved.append(entry) }
        }
        for (n, one) in all.enumerated().dropFirst(asks) {
            if n >= missing.count {
                still[one.look].append(one.id)
            } else if isAll, !looks[one.look].isCut {
                round.gone.insert(one.id)
            } else {
                left[one.look].append(one.id)           // it stays as it is until the next look
                unsure.insert(one.look)
            }
        }
        // The NAS lists a folder it doesn't have as an empty one
        let empty = looks.filter { $0.ids.isEmpty && !$0.mark.isEmpty }.map { "d/" + $0.mark }.filter { !here.contains($0) && !round.gone.contains($0) }
        for (folder, entry) in zip(empty, try await Self.find(empty, with: find)) where entry == nil { round.gone.insert(folder) }

        // The folder shown last is written down last, and so stays the first to be looked at
        round.notes = looks.indices.reversed().map {
            Note(mark: looks[$0].mark, ids: looks[$0].ids + left[$0], beyond: still[$0], stamp: unsure.contains($0) ? nil : looks[$0].stamp)
        }
        return round
    }

    /// Once iOS has been told all of it.
    func writeDown(in seen: FilesSeen, _ marks: FolderMarks) {
        let lost = gone.filter { $0.hasPrefix("d/") }.map { String($0.dropFirst(2)) }
        let notes = notes.filter { note in !lost.contains { marks.isWithin(note.mark, $0) } }
        for mark in lost {
            seen.forget(mark, marks)
            marks.forget(mark)
        }
        for note in notes { seen.remember(note.ids, beyond: note.beyond, in: note.mark, stamp: note.stamp) }
        // iOS has something in that folder now, whether it has been opened in Files or not
        for file in moved { seen.add(file.key, in: file.place) }
    }

    private static func find(_ ids: [String], with find: @escaping @Sendable (String) async throws -> Entry?) async throws -> [Entry?] {
        try await withThrowingTaskGroup(of: (Int, Entry?).self) { group in
            var found = [Entry?](repeating: nil, count: ids.count), next = 0
            for _ in 0..<min(6, ids.count) {
                group.addTask { [next] in (next, try await find(ids[next])) }
                next += 1
            }
            while let (n, entry) = try await group.next() {
                found[n] = entry
                guard next < ids.count else { continue }
                group.addTask { [next] in (next, try await find(ids[next])) }
                next += 1
            }
            return found
        }
    }
}

extension FilesSeen {
    /// Files opens a folder and lists it. What it knew of in there before and isn't on the list is looked for at
    /// the next look round: nobody has told iOS yet that it's gone.
    func opened<Entry: FilesEntry>(_ mark: String, _ items: [Entry], isCut: Bool) {
        let here = items.map(\.key), others = ids(in: mark).subtracting(here).sorted()
        remember(here + others, in: mark, stamp: others.isEmpty || isCut ? FilesRound.stamp(items) : nil)
    }
}

private extension APIError {
    /// The NAS can't list this one folder, or won't. Anything else is about the NAS or who's asking.
    var isAboutOneFolder: Bool {
        switch self {
        case .server, .notAllowed: true
        default: false
        }
    }
}

/// The folders open in the Files app that have changed. iOS can be told only that something has, not where:
/// this is for when it asks.
final class FoldersOpen: Sendable {
    static let shared = FoldersOpen()
    private let changed = OSAllocatedUnfairLock(initialState: [String: Date]())

    func hasChanged(_ mark: String, at now: Date = .now) { changed.withLock { $0[mark] = now } }

    /// Nil when it isn't because of them that iOS asks, or when that's too long ago to be sure: then it's about
    /// all the folders it knows.
    func take(at now: Date = .now) -> [String]? {
        changed.withLock { all in
            let those = all.filter { abs(now.timeIntervalSince($0.value)) < 30 }.keys.sorted()
            all = [:]
            return those.isEmpty ? nil : those
        }
    }
}
