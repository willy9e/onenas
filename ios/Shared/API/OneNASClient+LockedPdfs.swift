import Foundation

// PDFs that open only with a password (app/onenas/pdf_password.py). The NAS can't read what's in one,
// so it files it by its name, and lists it until somebody types the password or says not to ask. A
// password is used once, to read the words: the NAS saves it nowhere, and neither does the app.

/// How a PDF with a password stands. One that opens without has none of this, and neither has any file
/// on a OneNAS from before 0.23.14.
enum PdfLock: String, Decodable, Sendable {
    /// It waits for its password.
    case ask
    /// Somebody said not to ask for it. It can still be typed.
    case skip
    /// The password was typed, and the words were read with it.
    case open
}

/// A PDF that waits for its password.
struct LockedPdf: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    var name: String
    var path: String
}

/// What came of reading a PDF with the password that was typed.
struct PdfRead: Decodable, Sendable, Equatable {
    /// How many words were in it. None in a scan that nothing could be read off.
    var words: Int
    /// How many files with the very same contents were read along with it.
    var copies: Int
}

extension OneNASClient {
    /// The PDFs that wait for a password, newest first, and `mostLockedPdfs` of them at most. An older
    /// OneNAS doesn't know the address.
    func lockedPdfs() async throws -> [LockedPdf] {
        struct All: Decodable { var files: [LockedPdf] }
        let all: All = try await get("/api/locked-pdfs")
        return all.files
    }

    /// As many of them as the NAS lists: with this many, there may be more.
    static let mostLockedPdfs = 200

    /// Has every one of them left filed by its name, and not asked about again. The owner's and
    /// editors' to do. It gives back how many there were.
    func skipLockedPdfs() async throws -> Int {
        struct Done: Decodable { var skipped: Int }
        let done: Done = try await ask("/api/locked-pdfs/skip")
        return done.skipped
    }

    /// Has one read with its password. For a scan the NAS reads the words off its first pages, which
    /// takes minutes on a small one, and it answers when it's through.
    func readLockedPdf(item id: Int, password: String) async throws -> PdfRead {
        try await ask("/api/items/\(id)/pdf-password", ["password": .s(password)], within: 330)
    }

    /// Has one left filed by its name, and not asked about again.
    func skipLockedPdf(item id: Int) async throws { try await act("/api/items/\(id)/pdf-password", ["skip": true]) }
}
