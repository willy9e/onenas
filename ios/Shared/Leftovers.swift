import Foundation

/// What iOS leaves behind when it ends the app, or its page in the share sheet, over something under
/// way: a film picked for the NAS, a web page's download. It lies in the temporary folder for nobody,
/// and can be gigabytes.
enum Leftovers {
    /// Deletes the app's own temporary files from before `date`. What isn't named the way the app names
    /// its own is iOS's, or the photo backup's, whose copies iOS may still be sending.
    static func sweep(_ folder: URL = FileManager.default.temporaryDirectory, before date: Date) {
        let known: Set<URLResourceKey> = [.creationDateKey]
        for file in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: Array(known))) ?? [] {
            guard isOurs(file.lastPathComponent),
                  let made = try? file.resourceValues(forKeys: known).creationDate, made < date else { continue }
            try? FileManager.default.removeItem(at: file)
        }
    }

    private static func isOurs(_ name: String) -> Bool {
        UUID(uuidString: name) != nil || name.hasPrefix("WebPage-")
    }
}
