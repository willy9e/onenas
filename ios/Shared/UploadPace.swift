import Foundation

/// How far an upload is and how fast it goes, in the web card's words (upload.ts).
struct UploadPace: Equatable, Sendable {
    /// Speed is that of the last seconds, and isn't said before there's enough to go by.
    static let average: TimeInterval = 8, enough: TimeInterval = 3

    /// Bytes to go, and how many of them are there or on their way.
    var total: Int64 = 0
    private(set) var sent: Int64 = 0
    /// No answer just now.
    private(set) var isWaiting = false
    var isStopping = false
    /// Bytes that have gone since this began, and how many that was at each moment of the last seconds.
    private var moved: Int64 = 0
    private var seen: [Seen] = []

    private struct Seen: Equatable, Sendable {
        var at: Date
        var moved: Int64
    }

    /// `sent` of all of it, of which `moved` has gone just now.
    mutating func heard(sent: Int64, moved: Int64 = 0, waiting: Bool = false, at now: Date = .now) {
        (self.sent, isWaiting) = (sent, waiting)
        if waiting { return seen = [] }
        self.moved += moved
        seen.append(Seen(at: now, moved: self.moved))
        seen.removeAll { $0.at < now - Self.average }
    }

    var share: Double { total > 0 ? min(1, Double(sent) / Double(total)) : 0 }

    /// Bytes a second over the last seconds. Nil while there isn't enough to go by, or nothing moves.
    func speed(at now: Date = .now) -> Double? {
        guard !isWaiting, let first = seen.first(where: { $0.at >= now - Self.average }) else { return nil }
        let time = now.timeIntervalSince(first.at)
        guard time >= Self.enough else { return nil }
        let speed = Double(moved - first.moved) / time
        return speed > 0 ? speed : nil
    }

    /// "5.3 of 14.0 GB": the unit once where both have the same one.
    var amounts: String {
        let a = Words.size(sent) ?? "", b = Words.size(total) ?? ""
        // A size's number and unit are held together by a space that doesn't break
        let unit = b.drop { $0 != "\u{00A0}" }
        return "\(a.hasSuffix(unit) ? String(a.dropLast(unit.count)) : a) of \(b)"
    }

    /// "42 MB/s · about 4 min left", or why nothing moves.
    func words(at now: Date = .now) -> String {
        if isStopping { return "Stopping…" }
        if isWaiting { return "Waiting for the connection…" }
        guard let speed = speed(at: now), let each = Words.size(Int64(speed)) else { return "" }
        return "\(each)/s · \(Self.left(Double(total - sent) / speed))"
    }

    static func left(_ seconds: Double) -> String {
        if seconds < 60 { return "under a minute left" }
        let minutes = Int((seconds / 60).rounded())
        return minutes < 60 ? "about \(minutes) min left" : "about \(minutes / 60) h \(minutes % 60) min left"
    }
}
