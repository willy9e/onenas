import Foundation

// Reading books: what the web app's reader asks the NAS for.

/// An EPUB as the NAS lays it out for reading: its chapters in order, how big each one is, and
/// its table of contents.
struct EpubBook: Codable, Sendable {
    var id: Int
    var title: String
    /// One path on the NAS per chapter, already escaped.
    var chapters: [String]
    /// Each chapter's size, by which a place in one chapter is a place in the whole book.
    var sizes: [Int]
    var toc: [EpubMark]
}

/// A line of a book's contents, and the chapter it opens.
struct EpubMark: Codable, Sendable, Hashable {
    var label: String
    var chapter: Int
}

/// A PDF's pages, each with the size it shows at.
struct PdfPages: Decodable, Sendable {
    var pages: [[Double]]

    /// The same as sizes; nil for a page that has none.
    var sizes: [CGSize?] {
        pages.map { $0.count == 2 && $0[0] > 0 && $0[1] > 0 ? CGSize(width: $0[0], height: $0[1]) : nil }
    }
}

extension OneNASClient {
    func epub(_ id: Int) async throws -> EpubBook { try await get("/api/library/epub/\(id)") }

    func pdfPages(_ id: Int) async throws -> PdfPages { try await get("/api/pdf/\(id)") }

    /// A picture of one page, `width` dots across. The NAS draws between 60 and 2000.
    func pdfPageURL(_ id: Int, page: Int, width: Int) -> URL {
        url("/api/pdf/\(id)/page/\(page)", ["w": String(min(2000, max(60, width)))])
    }

    /// Where a book has been read to: how far through it, 0 to 1, and the place in the reader's
    /// own words, which is what the web app's reader opens it at.
    func reading(_ id: Int, position: Double, place: String) async throws {
        try await act("/api/library/progress/\(id)", method: "PUT", ["position": .d(position), "place": .s(place)])
    }
}
