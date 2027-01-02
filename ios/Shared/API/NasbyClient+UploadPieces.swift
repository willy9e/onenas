import Foundation

// A big file goes to the NAS in pieces (app/nasby/upload_pieces.py), as the web page sends it (upload.ts): a tunnel takes
// no more than 100 MB in a request, and a connection that breaks doesn't start a film over.

enum UploadPieces {
    /// The first Nasby that takes a file in pieces.
    static let since = "0.62.0"
    /// A file over this many bytes goes in pieces. How big each is, the NAS says.
    static let over: Int64 = 64 * 1024 * 1024
    /// A piece that the connection or the NAS broke is tried again this many times, a few seconds apart.
    static let tries = 3
    static let wait = Duration.seconds(3)
    static let stillMissing = "The NAS is still missing pieces of it. Send it again"

    static func takes(size: Int64, version: String) -> Bool { size > over && ServerConfig.isAtLeast(version, since) }

    static func count(size: Int64, piece: Int64) -> Int { Int((size + piece - 1) / piece) }

    /// How long piece `n` is: the last one has what's left.
    static func length(_ n: Int, size: Int64, piece: Int64) -> Int64 { max(0, min(piece, size - Int64(n) * piece)) }

    /// What the NAS has already, by the pieces it still wants.
    static func had(size: Int64, piece: Int64, left: [Int]) -> Int64 {
        size - left.reduce(0) { $0 + length($1, size: size, piece: piece) }
    }

    /// The file's own date as the NAS is told it, in milliseconds. By this and its size it's known again.
    static func stamp(of file: URL) -> Int64 {
        let date = (try? file.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
        return Int64((date?.timeIntervalSince1970 ?? 0) * 1000)
    }

    /// What's worth another try: no answer, the NAS or what's in between failing, and a piece that's still on its
    /// way from before. Any other no is said as it comes (507: there's no room, and trying doesn't make any).
    static func isTriedAgain(_ error: Error) -> Bool {
        switch error as? APIError {
        case .unreachable: true
        case .server(let status, let message): (status >= 500 && status != 507) || (status == 409 && message.contains("being sent a second time"))
        default: false
        }
    }

    /// The NAS has lost what had arrived: asked again, it says which pieces to send.
    static func isLost(_ error: Error) -> Bool {
        if case .server(409, let message) = error as? APIError { message.contains("What had arrived of that file") } else { false }
    }

    /// Piece `n` as a file of its own, which URLSession can send without holding it in memory.
    static func cut(_ n: Int, of file: URL, size: Int64, piece: Int64) throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        do {
            let out = folder.appendingPathComponent("piece")
            try Data().write(to: out)
            let from = try FileHandle(forReadingFrom: file), to = try FileHandle(forWritingTo: out)
            defer { try? from.close(); try? to.close() }
            try from.seek(toOffset: UInt64(n) * UInt64(piece))
            var left = length(n, size: size, piece: piece)
            while left > 0 {
                try autoreleasepool {
                    guard let some = try from.read(upToCount: Int(min(left, 1 << 20))), !some.isEmpty else {
                        // It has got shorter since it was picked
                        throw APIError.server(status: 400, message: "The file changed while it was being sent. Send it again")
                    }
                    try to.write(contentsOf: some)
                    left -= Int64(some.count)
                }
            }
            return out
        } catch {
            try? FileManager.default.removeItem(at: folder)
            throw error
        }
    }
}

/// How an upload is coming along.
struct UploadNews: Sendable, Equatable {
    /// How much of the file is there or on its way.
    var sent: Int64
    /// How much of that has gone just now: not what the NAS had from before.
    var moved: Int64 = 0
    /// No answer: it's tried again in a moment.
    var waiting = false
}

/// Somebody's wish that a file isn't sent any more. Nothing else takes away the half that arrived: a sign-in that
/// ends, or a NAS that's gone, leaves it to go on with.
final class UploadStop: Sendable {
    private struct State: Sendable {
        var isStopped = false
        /// All of the request under way has left: the NAS may be putting the file in its place, and its answer says.
        var isGone = false
        var cancel: (@Sendable () -> Void)?
    }

    private let state = Locked(State())

    var isStopped: Bool { state.value.isStopped }

    func stop() {
        state.value.isStopped = true
        let now = state.value
        if !now.isGone { now.cancel?() }
    }

    func allGone() { state.value.isGone = true }

    /// One request, which stopping breaks off.
    func run<T: Sendable>(_ work: @escaping @Sendable () async throws -> T) async throws -> T {
        state.value.isGone = false
        let task = Task { try await work() }
        state.value.cancel = { task.cancel() }
        defer { state.value.cancel = nil }
        if isStopped { task.cancel() }
        return try await withTaskCancellationHandler { try await task.value } onCancel: { task.cancel() }
    }
}

/// It was stopped, and isn't on the NAS. `half`: what had arrived couldn't be taken away just now.
struct UploadStopped: Error, Equatable {
    var half = false
}

extension NasbyClient {
    private struct Start: Encodable {
        var path: String
        var name: String
        var size: Int64
        var modified: Int64
    }

    private struct Wanted: Decodable {
        var id: String
        var piece: Int64
        var left: [Int]
    }

    private struct Arrived: Decodable {
        var done: Bool
        var path: String?
        var bytes: Int64?
    }

    /// Sends a file in pieces. Asked again for the same folder, name, size and date it goes on where it stopped.
    func uploadInPieces(file: URL, name: String, to path: String, size: Int64, modified: Int64, stop: UploadStop = UploadStop(),
                        retryAfter: Duration = UploadPieces.wait, told: (@Sendable (UploadNews) -> Void)? = nil) async throws -> PathReply {
        let what = Start(path: path, name: Self.whole(name), size: size, modified: modified)
        var id: String?
        do {
            for round in 0... {
                // Asked again, the NAS says which pieces are still missing: also when what had arrived was lost on the way
                let wanted: Wanted = try await tried(stop, after: retryAfter, have: 0, told: told) {
                    try await self.call("/api/fs/upload/pieces", method: "POST", json: what)
                }
                guard wanted.piece > 0 else { throw APIError.notNasby }
                id = wanted.id
                var have = UploadPieces.had(size: size, piece: wanted.piece, left: wanted.left)
                told?(UploadNews(sent: have))
                var lost: Error?
                for n in wanted.left {
                    if stop.isStopped { throw CancellationError() }
                    do {
                        let reply = try await put(n, of: file, size: size, piece: wanted.piece, as: wanted.id, have: have, stop: stop, after: retryAfter, told: told)
                        if reply.done { return PathReply(path: reply.path ?? Self.joined(path, what.name), bytes: reply.bytes) }
                    } catch where UploadPieces.isLost(error) {
                        lost = error
                        break
                    }
                    have += UploadPieces.length(n, size: size, piece: wanted.piece)
                }
                // Round after round and still not all there: said as that, never as uploaded
                if round == UploadPieces.tries { throw lost ?? APIError.server(status: 500, message: UploadPieces.stillMissing) }
            }
            throw CancellationError()
        } catch {
            guard stop.isStopped else { throw error }
            return try await giveUp(id, at: Self.joined(path, what.name), size: size)
        }
    }

    private static func joined(_ path: String, _ name: String) -> String { path.isEmpty ? name : "\(path)/\(name)" }

    private func put(_ n: Int, of file: URL, size: Int64, piece: Int64, as id: String, have: Int64, stop: UploadStop,
                     after: Duration, told: (@Sendable (UploadNews) -> Void)?) async throws -> Arrived {
        let part = try await Task.detached { try UploadPieces.cut(n, of: file, size: size, piece: piece) }.value
        defer { try? FileManager.default.removeItem(at: part.deletingLastPathComponent()) }
        var req = request("/api/fs/upload/pieces/\(id)/\(n)", method: "PUT")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        // With the last piece the NAS puts the file in its place, which takes a while for a big one: it isn't hurried
        let length = UploadPieces.length(n, size: size, piece: piece)
        req.timeoutInterval = have + length >= size ? Self.movingFiles : 60
        let asked = req
        return try await tried(stop, after: after, have: have, told: told) {
            let (body, http) = try await self.send(asked, upload: .file(part), gone: Self.counting(length, after: have, stop: stop, told: told))
            try Self.check(http, body)
            return try Self.decode(body)
        }
    }

    /// Turns the share of a request's body that has left into news of the file.
    static func counting(_ length: Int64, after have: Int64, stop: UploadStop, told: (@Sendable (UploadNews) -> Void)?) -> @Sendable (Double) -> Void {
        let before = Locked<Int64>(0)
        return { share in
            if share >= 1 { stop.allGone() }
            let now = Int64(share * Double(length)), moved = max(0, now - before.value)
            before.value = now
            told?(UploadNews(sent: have + now, moved: moved))
        }
    }

    /// The same again while it's the connection's fault.
    private func tried<T: Sendable>(_ stop: UploadStop, after: Duration, have: Int64, told: (@Sendable (UploadNews) -> Void)?,
                                    _ work: @escaping @Sendable () async throws -> T) async throws -> T {
        var again = 0
        while true {
            do {
                return try await stop.run(work)
            } catch {
                if stop.isStopped || again == UploadPieces.tries || !UploadPieces.isTriedAgain(error) { throw error }
                again += 1
                told?(UploadNews(sent: have, waiting: true))
                try await stop.run { try await Task.sleep(for: after) }
            }
        }
    }

    /// Takes away what had arrived of a stopped file.
    private func giveUp(_ id: String?, at path: String, size: Int64) async throws -> PathReply {
        guard let id else { throw UploadStopped() }
        do {
            let (body, http) = try await send(request("/api/fs/upload/pieces/\(id)", method: "DELETE"))
            try Self.check(http, body)
        } catch APIError.server(409, _) {
            return PathReply(path: path, bytes: size)           // all of it had arrived by then
        } catch APIError.notFound {
        } catch {
            throw UploadStopped(half: true)
        }
        throw UploadStopped()
    }
}
