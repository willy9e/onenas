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

/// What OneNAS could read off a receipt about what was bought, for the home inventory. It isn't in there yet.
struct InventoryEntry: Decodable, Sendable {
    var name: String?
    var brand: String?
    var model: String?
    var serial: String?
    var price: Double?
    var purchased: Date?
    var warrantyUntil: Date?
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

    // What an add-on does with a file. A NAS without the add-on doesn't know these.

    /// Counts a document among the resumes, where OneNAS didn't take it for one.
    func addToResumes(item id: Int) async throws { try await act("/api/resumes/\(id)", method: "PUT", ["added": true, "hidden": false]) }
    /// Something you own, filled in from its receipt.
    func inventoryEntry(from id: Int) async throws -> InventoryEntry { try await get("/api/inventory/from/\(id)") }
    /// What kinds of things the inventory goes by.
    func inventoryCategories() async throws -> [String] {
        struct Inventory: Decodable { var categories: [String]? }
        let all: Inventory = try await get("/api/inventory")
        return all.categories ?? []
    }
    func addToInventory(_ entry: J) async throws { try await act("/api/inventory", entry) }
}
