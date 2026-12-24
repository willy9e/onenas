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

extension OneNASClient {
    func timedChecks() async throws -> TimedChecks { try await get("/api/selfcheck") }
}
