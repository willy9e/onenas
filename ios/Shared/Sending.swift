import Foundation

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

extension BrowseResult {
    /// OneNAS lists 3,000 files of a folder at most, and doesn't say that there are more.
    var mayBeCut: Bool { files.count >= 3000 }

    /// The file that's called this and is this big, where that's known: as far as a list tells, the same one.
    func twin(of name: String, size: Int64?) -> Item? {
        files.first { $0.name == name && (size == nil || $0.size == size) }
    }
}
