import Foundation
import UniformTypeIdentifiers

// What the app, the Files extension and the share sheet have in common when they send something.

/// When a OneNAS last answered at an address.
private let answered = Locked<[URL: ContinuousClock.Instant]>([:])

extension OneNASClient {
    /// Asks whether it's a OneNAS that answers at the address, before the sign-in, this iPhone's key or a
    /// file goes there: on another network the same address can be somebody else's device. A yes holds for
    /// a little while, so looking through folders doesn't ask each time; `again` asks all the same.
    func knock(again: Bool = false) async throws {
        if !again, let at = answered.value[base], ContinuousClock.now - at < .seconds(15) { return }
        answered.value[base] = nil
        try await withThrowingTaskGroup(of: Void.self) { group in
            defer { group.cancelAll() }
            group.addTask { _ = try await self.health() }
            group.addTask {
                try await Task.sleep(for: .seconds(8))
                throw APIError.unreachable("Your OneNAS isn't answering.")
            }
            try await group.next()
        }
        answered.value[base] = .now
    }
}

extension APIError {
    /// The NAS has understood what's asked, and won't do it: asked again it says the same. Anything else
    /// may well work later.
    var isRefusal: Bool {
        switch self {
        case .notAllowed: true
        case .server(let status, _): (400..<500).contains(status) && status != 408
        default: false
        }
    }
}

/// What another app hands over in the share sheet.
enum Handed {
    /// The kind to ask for, of the kinds it's offered as, to be given the file itself. iOS counts a file's
    /// address as data too, and for that it gives a few words that say where the file is, which would go to
    /// the NAS in the file's place and under its name. Nil when no other is data: for a folder, and for a file
    /// that iOS doesn't know the kind of, or takes for a folder as it does a Pages document.
    static func kind(among kinds: [String]) -> String? {
        kinds.first { UTType($0).map { $0.conforms(to: .data) && !$0.conforms(to: .url) } ?? false }
    }

    /// What it's called on the NAS, without what a name can't have there. A disk takes 255 bytes of one:
    /// that's as many Latin letters, but only 85 Chinese ones, and fewer emoji. This leaves room for an
    /// ending, and for the "(2)" of a name that's taken.
    static func name(_ given: String) -> String {
        let bad = CharacterSet(charactersIn: "/\\:*?\"<>|\n\r\t")
        let whole = given.components(separatedBy: bad).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        var room = 200
        let name = whole.prefix(120).prefix {
            room -= $0.utf8.count
            return room >= 0
        }
        return name.isEmpty ? "Shared" : String(name)
    }
}

extension BrowseResult {
    /// OneNAS lists 3,000 files of a folder at most, and doesn't say that there are more.
    var mayBeCut: Bool { files.count >= 3000 }

    /// The file that's called this and is this big, where that's known: as far as a list tells, the same one.
    func twin(of name: String, size: Int64?) -> Item? {
        files.first { $0.name == name && (size == nil || $0.size == size) }
    }
}
