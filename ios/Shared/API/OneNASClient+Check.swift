import Foundation

/// The system check as the NAS has it, with how long each part of it took: for the report, which the
/// web's page writes that into.
struct TimedChecks: Decodable, Sendable {
    var all: SelfCheck
    /// In seconds, by the check's key.
    var took: [String: Double]

    private struct Times: Decodable {
        struct One: Decodable {
            var key: String
            var seconds: Double?
        }
        var checks: [One]
    }

    init(all: SelfCheck, took: [String: Double]) { (self.all, self.took) = (all, took) }

    init(from decoder: Decoder) throws {
        all = try SelfCheck(from: decoder)
        took = Dictionary(try Times(from: decoder).checks.compactMap { one in one.seconds.map { (one.key, $0) } }, uniquingKeysWith: { $1 })
    }
}

/// The file that says how a OneNAS is doing, to send along with a problem: its versions, what's indexed
/// and what failed, the last warnings. No file contents, passwords or keys, but names of files and folders.
struct Diagnostics: Sendable, Equatable {
    /// "onenas-diagnostics-2026-12-24-1605.txt"
    var name: String
    var data: Data
}

/// How it is with compacting the database, which gives the empty room in it back to the drive.
struct DatabaseState: Decodable, Sendable, Equatable {
    /// How the last time came out.
    struct Last: Decodable, Sendable, Equatable {
        var before: Int64
        var after: Int64
    }

    /// It was asked for, and isn't through.
    var running: Bool
    var last: Last?
}

extension OneNASClient {
    func timedChecks() async throws -> TimedChecks { try await get("/api/selfcheck") }

    /// The owner's to have. The NAS looks through everything for it, which on a busy one takes a while.
    /// A OneNAS from before 0.23.5 hasn't got it.
    func diagnostics() async throws -> Diagnostics {
        let (data, http) = try await sendAndWait(request("/api/diagnostics"), atMost: 180)
        try Self.check(http, data)
        // Something else may answer at that address on another network, with a page of its own
        guard http.value(forHTTPHeaderField: "Content-Type")?.hasPrefix("text/plain") == true else { throw APIError.notOneNAS }
        return Diagnostics(name: Self.fileName(in: http.value(forHTTPHeaderField: "Content-Disposition"), orElse: "onenas-diagnostics.txt"), data: data)
    }

    /// Asked while it's being compacted, the NAS may not get to it: nothing can read a table that's being
    /// rewritten. A OneNAS from before 0.23.6 can't compact it.
    func databaseState() async throws -> DatabaseState { try await get("/api/database", within: 15) }
    /// Has the database compacted. The NAS says yes at once, and does it when its worker gets to it.
    func compactDatabase() async throws { try await act("/api/database/compact") }
}
