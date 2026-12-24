import Foundation

/// A copy the NAS kept of a file as it once was.
struct FileVersion: Decodable, Sendable, Identifiable, Hashable {
    var id: Int
    var size: Int64?
    var mtime: Date?
    var savedAt: Date?
    /// The file is like this now.
    var current: Bool
}

extension OneNASClient {
    // A file's earlier versions. Any account that can open the file may look at them; putting one
    // back is for the owner and editors.

    /// The kept versions of a file, newest first.
    func versions(of id: Int) async throws -> [FileVersion] { try await get("/api/items/\(id)/versions") }
    func versionURL(_ version: Int, of id: Int) -> URL { url("/api/items/\(id)/versions/\(version)/file") }
    /// Makes the file what it was. As it is now, it's kept as a version too.
    func putBack(version: Int, of id: Int) async throws { try await act("/api/items/\(id)/versions/\(version)/restore") }

    // Reading a file again. The owner's.

    /// Puts a PDF or a picture next in line for the AI to read the words off it.
    func readWithAI(item id: Int) async throws { try await act("/api/items/\(id)/vision") }
    /// Has a scan given a layer of text, so its words can be found and copied anywhere.
    func makeSearchable(item id: Int) async throws { try await act("/api/items/\(id)/searchable") }
    /// Puts back the scan as it was before that.
    func restoreOriginal(conversion id: Int) async throws { try await act("/api/conversions/\(id)/restore") }
}
