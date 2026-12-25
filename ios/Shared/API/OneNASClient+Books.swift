import Foundation

// The Library's first page and its places, and reading books: what the web app's reader asks the NAS for.

/// The Library's first page, and whether its posters come from TMDB, which wants that said.
struct LibraryFront: Decodable, Sendable {
    var library: Library
    var tmdb: Bool
    /// Why themoviedb.org gave nothing at the last try. Only the owner is told, by a newer NAS.
    var trouble: String?

    private enum CodingKeys: String, CodingKey { case tmdb, tmdbSaid }

    init(from decoder: Decoder) throws {
        library = try Library(from: decoder)
        let more = try decoder.container(keyedBy: CodingKeys.self)
        tmdb = try more.decodeIfPresent(Bool.self, forKey: .tmdb) ?? false
        trouble = try? more.decodeIfPresent(String.self, forKey: .tmdbSaid)
    }
}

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
    /// How many pages it really has: the NAS gives the sizes of the first 3,000 only, and shows them all.
    /// An older one doesn't say.
    var total: Int?

    /// The same as sizes, one for every page; nil for a page that has none, and for those past the NAS's list.
    var sizes: [CGSize?] {
        let known = pages.map { $0.count == 2 && $0[0] > 0 && $0[1] > 0 ? CGSize(width: $0[0], height: $0[1]) : nil }
        return known + Array(repeating: nil, count: max(0, (total ?? 0) - known.count))
    }
}

extension OneNASClient {
    func libraryFront() async throws -> LibraryFront { try await get("/api/library") }

    /// Has the NAS forget where a film, an episode or a book was left: it's no longer something this
    /// person is in the middle of.
    func forgetPlace(_ id: Int) async throws { try await act("/api/library/progress/\(id)", method: "PUT", ["forget": .b(true)]) }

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
