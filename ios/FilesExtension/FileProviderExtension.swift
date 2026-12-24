@preconcurrency import FileProvider
import UniformTypeIdentifiers
import os

let log = Logger(subsystem: "app.onenas.files", category: "files")

/// The NAS in the Files app: folders are listed from `/api/browse`, a file is fetched when opened.
///
/// Files can be added, renamed, moved and deleted (deleting moves them to OneNAS's Trash). Folders
/// can be made and deleted. What isn't here yet: changing a file's contents in place (OneNAS never
/// overwrites on upload) and renaming or moving folders (a folder is known by its path).
final class FileProviderExtension: NSObject, NSFileProviderReplicatedExtension {
    required init(domain: NSFileProviderDomain) { super.init() }

    func invalidate() {}

    static func client() throws -> OneNASClient {
        guard let a = SharedStore().account else { throw NSFileProviderError(.notAuthenticated) }
        return OneNASClient(base: a.address, token: a.token)
    }

    /// Runs the work, hands its result or its error (in Files' own terms) to `done`.
    private func run<T: Sendable>(_ done: @escaping @Sendable (Result<T, Error>) -> Void, _ work: @escaping @Sendable (OneNASClient) async throws -> T) -> Progress {
        let progress = Progress(totalUnitCount: 1)
        let task = Task {
            do {
                let value = try await work(Self.client())
                progress.completedUnitCount = 1
                done(.success(value))
            } catch {
                done(.failure(Self.filesError(error)))
            }
        }
        progress.cancellationHandler = { task.cancel() }
        return progress
    }

    static func filesError(_ error: Error) -> Error {
        switch error {
        case APIError.notSignedIn: return NSFileProviderError(.notAuthenticated)
        case APIError.notFound: return NSFileProviderError(.noSuchItem)
        case APIError.unreachable, APIError.notOneNAS: return NSFileProviderError(.serverUnreachable)
        case APIError.notAllowed: return CocoaError(.fileWriteNoPermission)
        case APIError.server(_, let message):
            return NSError(domain: NSCocoaErrorDomain, code: NSFileWriteUnknownError, userInfo: [NSLocalizedDescriptionKey: message])
        case is CancellationError: return CocoaError(.userCancelled)
        default: return error
        }
    }

    // ------------------------------------------------------------ reading

    func item(for identifier: NSFileProviderItemIdentifier, request: NSFileProviderRequest,
              completionHandler: @escaping (NSFileProviderItem?, Error?) -> Void) -> Progress {
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<FilesItem, Error>) in
            switch r {
            case .success(let item): completionHandler(item, nil)
            case .failure(let e): completionHandler(nil, e)
            }
        }) { client in
            try await FilesItem.find(identifier, with: client)
        }
    }

    func fetchContents(for itemIdentifier: NSFileProviderItemIdentifier, version requestedVersion: NSFileProviderItemVersion?, request: NSFileProviderRequest,
                       completionHandler: @escaping (URL?, NSFileProviderItem?, Error?) -> Void) -> Progress {
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<(URL, FilesItem), Error>) in
            switch r {
            case .success(let (url, item)): completionHandler(url, item, nil)
            case .failure(let e): completionHandler(nil, nil, e)
            }
        }) { client in
            guard case .file(let id) = Ref(itemIdentifier) else { throw NSFileProviderError(.noSuchItem) }
            let item = try await client.item(id)
            let file = try await client.download(client.fileURL(id), expecting: item.size)
            return (file, FilesItem(item))
        }
    }

    // ------------------------------------------------------------ changing

    func createItem(basedOn itemTemplate: NSFileProviderItem, fields: NSFileProviderItemFields, contents url: URL?, options: NSFileProviderCreateItemOptions = [],
                    request: NSFileProviderRequest, completionHandler: @escaping (NSFileProviderItem?, NSFileProviderItemFields, Bool, Error?) -> Void) -> Progress {
        let name = itemTemplate.filename
        let parent = Ref(itemTemplate.parentItemIdentifier)
        let isFolder = itemTemplate.contentType == .folder
        let isPlainFile = itemTemplate.contentType.map { !$0.conforms(to: .directory) && !$0.conforms(to: .symbolicLink) } ?? true
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<FilesItem, Error>) in
            switch r {
            case .success(let item): completionHandler(item, [], false, nil)
            case .failure(let e): completionHandler(nil, [], false, e)
            }
        }) { client in
            guard case .folder(let into) = parent else { throw CocoaError(.fileWriteNoPermission) }     // not at the very top
            if isFolder {
                let made = try await client.newFolder(in: into, name: name)
                return FilesItem(folder: made.path, files: 0, mtime: .now)
            }
            guard isPlainFile, let url else { throw CocoaError(.featureUnsupported) }
            let landed = try await client.upload(file: url, name: name, to: into)
            guard let item = try await client.browse(into).files.first(where: { $0.path == landed.path }) else {
                throw NSFileProviderError(.cannotSynchronize)
            }
            return FilesItem(item)
        }
    }

    func modifyItem(_ item: NSFileProviderItem, baseVersion version: NSFileProviderItemVersion, changedFields: NSFileProviderItemFields, contents newContents: URL?,
                    options: NSFileProviderModifyItemOptions = [], request: NSFileProviderRequest,
                    completionHandler: @escaping (NSFileProviderItem?, NSFileProviderItemFields, Bool, Error?) -> Void) -> Progress {
        let ref = Ref(item.itemIdentifier)
        let name = item.filename
        log.notice("modify \(item.itemIdentifier.rawValue, privacy: .public) fields \(changedFields.rawValue) contents \(newContents != nil)")
        let parent = Ref(item.parentItemIdentifier)
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<FilesItem, Error>) in
            switch r {
            case .success(let item): completionHandler(item, [], false, nil)
            case .failure(let e): completionHandler(nil, [], false, e)
            }
        }) { client in
            guard case .file(let id) = ref else { throw CocoaError(.featureUnsupported) }
            // A changed copy can't replace the file on the NAS (uploads never overwrite), so Files is
            // told what the NAS has and puts that back.
            if changedFields.contains(.parentItemIdentifier) {
                guard case .folder(let to) = parent else { throw CocoaError(.fileWriteNoPermission) }
                try await client.move(items: [id], to: to).checked()
            }
            if changedFields.contains(.filename) {
                _ = try await client.rename(item: id, to: name)
            }
            return FilesItem(try await client.item(id))
        }
    }

    func deleteItem(identifier: NSFileProviderItemIdentifier, baseVersion version: NSFileProviderItemVersion, options: NSFileProviderDeleteItemOptions = [],
                    request: NSFileProviderRequest, completionHandler: @escaping (Error?) -> Void) -> Progress {
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<Bool, Error>) in
            if case .failure(let e) = r { completionHandler(e) } else { completionHandler(nil) }
        }) { client in
            switch Ref(identifier) {
            case .file(let id): try await client.trash(items: [id]).checked()
            case .folder(let path): try await client.trash(folders: [path]).checked()
            case .root, .other: throw CocoaError(.fileWriteNoPermission)
            }
            return true
        }
    }

    func enumerator(for containerItemIdentifier: NSFileProviderItemIdentifier, request: NSFileProviderRequest) throws -> NSFileProviderEnumerator {
        switch Ref(containerItemIdentifier) {
        case .root: return FolderEnumerator(path: "")
        case .folder(let path): return FolderEnumerator(path: path)
        case .other where containerItemIdentifier == .workingSet: return FolderEnumerator(path: nil)
        default: throw NSFileProviderError(.noSuchItem)
        }
    }
}

/// What an identifier in Files stands for. A file is its OneNAS number, which stays when it's
/// renamed or moved; a folder is its path.
enum Ref: Sendable {
    case root
    case folder(String)
    case file(Int)
    case other

    init(_ id: NSFileProviderItemIdentifier) {
        let raw = id.rawValue
        if id == .rootContainer { self = .root }
        else if raw.hasPrefix("d/") { self = .folder(String(raw.dropFirst(2))) }
        else if raw.hasPrefix("f/"), let n = Int(raw.dropFirst(2)) { self = .file(n) }
        else { self = .other }
    }

    static func id(folder path: String) -> NSFileProviderItemIdentifier {
        path.isEmpty ? .rootContainer : NSFileProviderItemIdentifier("d/" + path)
    }
}

final class FilesItem: NSObject, NSFileProviderItem, @unchecked Sendable {
    let itemIdentifier: NSFileProviderItemIdentifier
    let parentItemIdentifier: NSFileProviderItemIdentifier
    let filename: String
    let contentType: UTType
    let capabilities: NSFileProviderItemCapabilities
    let documentSize: NSNumber?
    let childItemCount: NSNumber?
    let contentModificationDate: Date?
    let itemVersion: NSFileProviderItemVersion

    init(_ item: Item) {
        itemIdentifier = NSFileProviderItemIdentifier("f/\(item.id)")
        parentItemIdentifier = Ref.id(folder: item.folder)
        filename = item.name
        contentType = UTType(filenameExtension: item.type) ?? .data
        capabilities = item.locked == true ? [] : [.allowsReading, .allowsRenaming, .allowsReparenting, .allowsDeleting]
        documentSize = item.size.map { NSNumber(value: $0) }
        childItemCount = nil
        contentModificationDate = item.mtime
        itemVersion = .init(contentVersion: Data("\(item.size ?? 0)-\(item.mtime?.timeIntervalSince1970 ?? 0)".utf8),
                            metadataVersion: Data(item.path.utf8))
    }

    init(folder path: String, files: Int?, mtime: Date?, locked: Bool = false) {
        itemIdentifier = Ref.id(folder: path)
        let above = (path as NSString).deletingLastPathComponent
        parentItemIdentifier = Ref.id(folder: above)
        filename = (path as NSString).lastPathComponent
        contentType = .folder
        // OneNAS's top folders are its own: things go inside them, and they stay
        capabilities = locked ? [] : above.isEmpty ? [.allowsContentEnumerating, .allowsAddingSubItems]
            : [.allowsContentEnumerating, .allowsAddingSubItems, .allowsDeleting]
        documentSize = nil
        childItemCount = files.map { NSNumber(value: $0) }
        contentModificationDate = mtime
        itemVersion = .init(contentVersion: Data("0".utf8), metadataVersion: Data(path.utf8))
    }

    static let root: FilesItem = {
        FilesItem(rootNamed: "OneNAS")
    }()

    private init(rootNamed name: String) {
        itemIdentifier = .rootContainer
        parentItemIdentifier = .rootContainer
        filename = name
        contentType = .folder
        capabilities = [.allowsContentEnumerating]
        documentSize = nil
        childItemCount = nil
        contentModificationDate = nil
        itemVersion = .init(contentVersion: Data("0".utf8), metadataVersion: Data("0".utf8))
    }

    static func find(_ identifier: NSFileProviderItemIdentifier, with client: OneNASClient) async throws -> FilesItem {
        switch Ref(identifier) {
        case .root: return .root
        case .file(let id): return FilesItem(try await client.item(id))
        case .folder(let path):
            let above = (path as NSString).deletingLastPathComponent
            let name = (path as NSString).lastPathComponent
            guard let f = try await client.browse(above).folders.first(where: { $0.name == name }) else { throw NSFileProviderError(.noSuchItem) }
            return FilesItem(folder: path, files: f.files, mtime: f.mtime, locked: f.locked == true)
        case .other: throw NSFileProviderError(.noSuchItem)
        }
    }

    /// Everything directly inside a folder.
    static func children(of path: String, with client: OneNASClient) async throws -> [FilesItem] {
        let there = try await client.browse(path)
        return there.folders.map { FilesItem(folder: path.isEmpty ? $0.name : "\(path)/\($0.name)", files: $0.files, mtime: $0.mtime, locked: $0.locked == true) }
            + there.files.map(FilesItem.init)
    }
}

/// Lists one folder; with no path, it's the "working set", through which Files asks what changed.
///
/// OneNAS has no feed of changes by file number, so a change is found by listing the folder again
/// and comparing with what was listed last time (kept in a small file per folder).
final class FolderEnumerator: NSObject, NSFileProviderEnumerator, Sendable {
    let path: String?

    init(path: String?) { self.path = path }

    func invalidate() {}

    private static var cache: URL { SharedStore.container.appendingPathComponent("files-seen", isDirectory: true) }

    private static func seenFile(_ path: String) -> URL {
        let name = Data(path.utf8).base64EncodedString().replacingOccurrences(of: "/", with: "_")
        return cache.appendingPathComponent(name.isEmpty ? "_" : String(name.suffix(200)))
    }

    private static func remember(_ items: [FilesItem], in path: String) {
        try? FileManager.default.createDirectory(at: cache, withIntermediateDirectories: true)
        let lines = ([path] + items.map(\.itemIdentifier.rawValue)).joined(separator: "\n")
        try? Data(lines.utf8).write(to: seenFile(path), options: .atomic)
    }

    private static func seen(in path: String) -> Set<String> {
        guard let text = try? String(contentsOf: seenFile(path), encoding: .utf8) else { return [] }
        return Set(text.split(separator: "\n", omittingEmptySubsequences: false).dropFirst().map(String.init))
    }

    /// The folders Files has been shown, most recently listed first.
    private static func seenFolders() -> [String] {
        let files = (try? FileManager.default.contentsOfDirectory(at: cache, includingPropertiesForKeys: [.contentModificationDateKey])) ?? []
        return files
            .sorted { ((try? $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast)
                    > ((try? $1.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast) }
            .prefix(40)
            .compactMap { (try? String(contentsOf: $0, encoding: .utf8))?.split(separator: "\n", omittingEmptySubsequences: false).first.map(String.init) }
    }

    private static func anchor() -> NSFileProviderSyncAnchor {
        NSFileProviderSyncAnchor(Data(String(Date().timeIntervalSince1970).utf8))
    }

    func enumerateItems(for observer: NSFileProviderEnumerationObserver, startingAt page: NSFileProviderPage) {
        guard let path else { return observer.finishEnumerating(upTo: nil) }
        nonisolated(unsafe) let observer = observer
        Task {
            do {
                let items = try await FilesItem.children(of: path, with: FileProviderExtension.client())
                Self.remember(items, in: path)
                observer.didEnumerate(items)
                observer.finishEnumerating(upTo: nil)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
    }

    func enumerateChanges(for observer: NSFileProviderChangeObserver, from syncAnchor: NSFileProviderSyncAnchor) {
        nonisolated(unsafe) let observer = observer
        let folders = path.map { [$0] } ?? Self.seenFolders()
        Task {
            do {
                let client = try FileProviderExtension.client()
                for folder in folders {
                    let now = try await FilesItem.children(of: folder, with: client)
                    let before = Self.seen(in: folder)
                    let gone = before.subtracting(now.map(\.itemIdentifier.rawValue))
                    Self.remember(now, in: folder)
                    observer.didUpdate(now)
                    if !gone.isEmpty {
                        // A file that moved to another folder shows up there as an update, which wins
                        observer.didDeleteItems(withIdentifiers: gone.map { NSFileProviderItemIdentifier($0) })
                    }
                }
                observer.finishEnumeratingChanges(upTo: Self.anchor(), moreComing: false)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
    }

    func currentSyncAnchor(completionHandler: @escaping (NSFileProviderSyncAnchor?) -> Void) {
        completionHandler(Self.anchor())
    }
}
