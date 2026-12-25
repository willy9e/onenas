import Foundation

// What only Status asks the NAS for: the rest of the numbers it counts, how files and email come in
// by themselves, and the work that can be queued from there. Under the one name the pages behind
// Status share, as in OneNASClient+Insight.swift.

extension Insight {
    /// The NAS's numbers in full: GET /api/stats. Other pages read only what's in `stats`.
    struct Counts: Decodable, Sendable {
        /// A category, and how many files are filed under it.
        struct Category: Sendable, Hashable, Identifiable {
            /// "" for the files that have none.
            var name: String
            var files: Int
            var id: String { name }
        }

        var stats: Stats
        /// Documents with a date in the next 30 days.
        var dueSoon: Int
        /// Documents that were read before OneNAS took key details out of them.
        var missingDetails: Int
        /// The fullest first.
        var categories: [Category]

        private enum Keys: String, CodingKey { case due30, missingDetails, categories }
        private struct Row: Decodable { var category: String?; var n: Int }

        init(from decoder: Decoder) throws {
            stats = try Stats(from: decoder)
            let c = try decoder.container(keyedBy: Keys.self)
            // An older NAS that doesn't count these is still one whose other numbers show
            dueSoon = (try? c.decode(Int.self, forKey: .due30)) ?? 0
            missingDetails = (try? c.decode(Int.self, forKey: .missingDetails)) ?? 0
            categories = ((try? c.decode([Row].self, forKey: .categories)) ?? []).map { row in
                // The NAS's word for having none, in this list alone
                Category(name: row.category == "(untagged)" ? "" : row.category ?? "", files: row.n)
            }
        }
    }

    /// How files come in by themselves: the inbox folder, email, and scans made into PDFs that can be
    /// searched. GET /api/intake.
    struct Intake: Decodable, Sendable {
        /// The part of OneNAS that sees to all three has been heard from in the last minutes.
        var online: Bool
        /// The inbox folder, "" when there's none, and how many files are in it.
        var inbox: String
        var inInbox: Int
        /// What comes in is filed without asking.
        var autoFile: Bool
        var mailEnabled: Bool
        var mailLast: String?
        var mailError: String?
        /// How many emails had something to bring in, and how many attachments that was.
        var mailEmails: Int
        var mailFiles: Int
        /// PDFs by how far they've got: "queued", "done", "failed"…
        var ocr: [String: Int]
        /// Those that couldn't be made searchable, the first two hundred. Nil from a NAS before 0.23.18, which says
        /// only how many.
        var unmade: [Unmade]?
        /// PDFs nobody has looked at yet, to see whether they're scans.
        var pdfUnchecked: Int

        struct Unmade: Decodable, Sendable, Hashable, Identifiable {
            var id: Int
            var name: String
            /// Set for one that opens only with a password: "ask", or "skip" when somebody passed it over.
            var lock: String?
            var why: String?

            /// What there is to say of it by itself. That it needs a password is said for all of them.
            var reason: String? {
                if let lock { return lock == "ask" ? nil : "You skipped its password" }
                return "Couldn't be converted: \(why.flatMap { $0.isEmpty ? nil : $0 } ?? "no reason given")"
            }
        }

        /// Something needs looking after. The NAS goes on saying why the last check of the mailbox failed when
        /// email is off by now.
        var isTroubled: Bool { !online || (mailEnabled && mailError != nil) }

        private enum Keys: String, CodingKey {
            case online, inbox, inInbox, autoFile, mailEnabled, mailLast, mailError, mailEmails, mailFiles, ocr, ocrFailed, pdfUnchecked
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            func number(_ key: Keys) -> Int { (try? c.decode(Int.self, forKey: key)) ?? 0 }
            func isOn(_ key: Keys) -> Bool { (try? c.decode(Bool.self, forKey: key)) ?? false }
            func words(_ key: Keys) -> String? { (try? c.decode(String.self, forKey: key)).flatMap { $0.isEmpty ? nil : $0 } }
            // Without this it's some other answer, and no card is better than an empty one
            online = try c.decode(Bool.self, forKey: .online)
            inbox = words(.inbox) ?? ""
            inInbox = number(.inInbox)
            autoFile = isOn(.autoFile)
            mailEnabled = isOn(.mailEnabled)
            mailLast = words(.mailLast)
            mailError = words(.mailError)
            unmade = try? c.decode([Unmade].self, forKey: .ocrFailed)
            mailEmails = number(.mailEmails)
            mailFiles = number(.mailFiles)
            ocr = (try? c.decode([String: Int].self, forKey: .ocr)) ?? [:]
            pdfUnchecked = number(.pdfUnchecked)
        }
    }

    /// Work for the background that's started from Status.
    enum Queueing: Sendable {
        /// Key details, out of the documents that were read before there were any.
        case keyDetails
        /// The files that couldn't be read, once more.
        case errors
        /// Every PDF nobody has looked at yet, to make the scans among them searchable.
        case scans
    }
}

extension OneNASClient {
    func statusNumbers() async throws -> Insight.Counts { try await get("/api/stats") }
    func howFilesComeIn() async throws -> Insight.Intake { try await get("/api/intake") }

    /// Queues work for the background, and says how many files that is. The NAS marks every one of
    /// them before it answers, which takes a while when they're all there are.
    func queue(_ work: Insight.Queueing) async throws -> Int {
        struct Reply: Decodable { var queued: Int }
        let (path, body): (String, J) = switch work {
        case .keyDetails: ("/api/reprocess", ["scope": .s("missing_details")])
        case .errors: ("/api/reprocess", ["scope": .s("errors")])
        case .scans: ("/api/searchable/all", [:])
        }
        let reply: Reply = try await ask(path, body, within: 180)
        return reply.queued
    }

    /// Whether the NAS has anywhere to send an alert, which is set up in Settings, Alerts. One that
    /// doesn't say is taken to have.
    func canSendAlerts() async throws -> Bool {
        struct Reply: Decodable { var alerts: Bool? }
        let reply: Reply = try await get("/api/config")
        return reply.alerts ?? true
    }
}
