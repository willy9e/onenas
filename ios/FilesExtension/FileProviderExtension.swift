import CryptoKit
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

    /// The NAS this iPhone is signed in to, and whether the account may change anything there.
    struct NAS: Sendable {
        let client: OneNASClient
        let canEdit: Bool
    }

    /// It's asked first whether it is a OneNAS that answers: the sign-in isn't for anything else.
    static func nas() async throws -> NAS {
        guard let a = SharedStore().account else { throw NSFileProviderError(.notAuthenticated) }
        let client = OneNASClient(base: a.address, token: a.token)
        try await client.knock()
        return NAS(client: client, canEdit: a.canEdit)
    }

    /// Runs the work, hands its result or its error (in Files' own terms) to `done`. The work is given
    /// the progress to move, if it can take long: iOS calls off what doesn't seem to get anywhere.
    private func run<T: Sendable>(_ done: @escaping @Sendable (Result<T, Error>) -> Void, _ work: @escaping @Sendable (NAS, Progress) async throws -> T) -> Progress {
        let progress = Progress(totalUnitCount: 100)
        let task = Task {
            do {
                let value = try await work(Self.nas(), progress)
                progress.completedUnitCount = 100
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
        case let e as URLError: return e.code == .cancelled ? CocoaError(.userCancelled) : NSFileProviderError(.serverUnreachable)
        default: return error
        }
    }

    /// For what the NAS won't take, however often it's sent. iOS says so on the file and leaves it at
    /// that; after any other error it would send it again and again.
    private static func turnedDown(_ why: String) -> Error {
        NSFileProviderError(.cannotSynchronize, userInfo: [NSLocalizedDescriptionKey: why])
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
        }) { nas, _ in
            try await FilesItem.find(identifier, with: nas)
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
        }) { nas, progress in
            guard case .file(let id) = Ref(itemIdentifier) else { throw NSFileProviderError(.noSuchItem) }
            let item = try await nas.client.item(id)
            let file = try await nas.client.download(nas.client.fileURL(id), expecting: item.size) { progress.completedUnitCount = Int64($0 * 99) }
            return (file, FilesItem(item, canEdit: nas.canEdit))
        }
    }

    // ------------------------------------------------------------ changing

    func createItem(basedOn itemTemplate: NSFileProviderItem, fields: NSFileProviderItemFields, contents url: URL?, options: NSFileProviderCreateItemOptions = [],
                    request: NSFileProviderRequest, completionHandler: @escaping (NSFileProviderItem?, NSFileProviderItemFields, Bool, Error?) -> Void) -> Progress {
        let new = New(id: itemTemplate.itemIdentifier.rawValue, name: itemTemplate.filename, parent: itemTemplate.parentItemIdentifier,
                      type: itemTemplate.contentType, changed: itemTemplate.contentModificationDate ?? nil,
                      file: url, mayBeThere: options.contains(.mayAlreadyExist))
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<FilesItem?, Error>) in
            switch r {
            case .success(let item):
                // The NAS may have made another file of it by now: it makes what's scanned searchable. Files
                // is told to fetch that one then, or it would take its own for the same
                let sent = try? new.file?.resourceValues(forKeys: [.fileSizeKey]).fileSize, there = item?.documentSize?.intValue
                completionHandler(item, [], sent != nil && there != nil && sent != there, nil)
            case .failure(let e): completionHandler(nil, [], false, e)
            }
        }) { nas, progress in
            do {
                return try await Self.add(new, to: nas, progress)
            } catch let refusal as APIError where refusal.isRefusal {
                throw Self.turnedDown(refusal.localizedDescription)
            }
        }
    }

    /// Something added in Files, as iOS describes it.
    private struct New: Sendable {
        /// The same however often iOS asks for it to be added.
        var id: String
        var name: String
        var parent: NSFileProviderItemIdentifier
        var type: UTType?
        var changed: Date?
        /// Nil for a folder, and for a file iOS has the name of but not what's in it.
        var file: URL?
        /// iOS isn't sure that it's new: it has lost track of what the NAS has.
        var mayBeThere: Bool
    }

    private static let atTheTop = APIError.notAllowed("Nothing can be added at the very top of your OneNAS. Choose a folder.")

    /// Nil when iOS can let go of its own: the NAS has it, though not here any more, or there's nothing
    /// to it.
    private static func add(_ new: New, to nas: NAS, _ progress: Progress) async throws -> FilesItem? {
        let into: String
        switch Ref(new.parent) {
        case .root: into = ""
        case .folder(let path): into = path
        case .file, .other: throw NSFileProviderError(.noSuchItem)
        }
        if new.type == .folder {
            do {
                guard !into.isEmpty else { throw atTheTop }
                let made = try await nas.client.newFolder(in: into, name: new.name)
                return FilesItem(folder: made.path, files: 0, mtime: .now, canEdit: nas.canEdit)
            } catch let refusal as APIError where refusal.isRefusal {
                // Made the last time iOS asked, or by somebody else: what's added to it goes in that one
                guard let there = try await FilesItem.folder(at: into.isEmpty ? new.name : "\(into)/\(new.name)", on: nas) else { throw refusal }
                return there
            }
        }
        guard new.type.map({ !$0.conforms(to: .directory) && !$0.conforms(to: .symbolicLink) }) ?? true else {
            throw turnedDown("OneNAS can't keep this kind of file.")
        }
        let size = try new.file?.resourceValues(forKeys: [.fileSizeKey]).fileSize.map(Int64.init)
        let sent = FilesSent()
        if let size, let note = sent.note(for: new.id, size: size, changed: new.changed) {
            if let item = try await listed(note.path, by: nas, progress) { return item }
            guard Date.now.timeIntervalSince(note.at) > 3600 else { throw NSFileProviderError(.serverUnreachable) }
            // It has had it for a while. When it isn't there, the NAS has put it elsewhere, as it does with
            // some of what it's given
            return try await nas.client.browse(into).files.first { $0.path == note.path }.map { FilesItem($0, canEdit: nas.canEdit) }
        }
        // It may be there already: iOS thinks so, or the NAS had all of it the last time and only its
        // answer was lost
        if let twin = try await nas.client.browse(into, sort: .newest).twin(of: new.name, size: size) {
            var isIt = new.mayBeThere
            if !isIt, let file = new.file { isIt = try await isSame(twin, as: file, on: nas, progress) }
            if isIt { return FilesItem(twin, canEdit: nas.canEdit) }
        }
        guard let file = new.file, let size else {
            if new.mayBeThere { return nil }
            throw turnedDown("There's nothing in this file.")
        }
        guard !into.isEmpty else { throw atTheTop }
        let landed: PathReply
        do {
            landed = try await send(file, named: new.name, to: into, by: nas, progress)
        } catch let refusal as APIError where refusal.isRefusal {
            // If that's because the folder is gone, this says so, and iOS makes it again first
            _ = try await FilesItem.find(new.parent, with: nas)
            throw refusal
        }
        // Not all of it: iOS keeps its own then, and isn't told to send another and another
        guard landed.bytes ?? size == size else { throw turnedDown("It didn't arrive whole.") }
        sent.keep(.init(path: landed.path, size: size, changed: new.changed), for: new.id)
        // Not there yet: iOS asks again after a while, and `sent` knows then that it needn't be sent
        guard let item = try await listed(landed.path, by: nas, progress) else { throw NSFileProviderError(.serverUnreachable) }
        return item
    }

    /// Whether a file on the NAS is this one to the last byte. Another one can have its name and size, and
    /// is found out early on. Compared as it comes: a copy would need as much room again on the iPhone.
    private static func isSame(_ item: Item, as file: URL, on nas: NAS, _ progress: Progress) async throws -> Bool {
        let mine = try FileHandle(forReadingFrom: file), line = URLSession(configuration: OneNASClient.configuration())
        defer {
            try? mine.close()
            line.invalidateAndCancel()
        }
        let (theirs, reply) = try await line.bytes(for: nas.client.authorized(nas.client.fileURL(item.id)))
        guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
        if http.statusCode == 404 { return false }          // still on the NAS's list, but gone from its drive
        try OneNASClient.check(http, Data())
        let most = 1 << 16
        var piece = Data(capacity: most), done: Int64 = 0
        for try await byte in theirs {
            piece.append(byte)
            guard piece.count == most else { continue }
            guard try mine.read(upToCount: most) == piece else { return false }
            done += Int64(most)
            progress.completedUnitCount = 50 * done / max(item.size ?? 0, done)
            piece.removeAll(keepingCapacity: true)
        }
        return try mine.read(upToCount: most) ?? Data() == piece
    }

    /// Like `OneNASClient.upload`, and tells iOS how much of the file has gone: what doesn't seem to get
    /// anywhere is called off, and begins again from nothing.
    private static func send(_ file: URL, named name: String, to folder: String, by nas: NAS, _ progress: Progress) async throws -> PathReply {
        let line = URLSession(configuration: OneNASClient.configuration())
        defer { line.finishTasksAndInvalidate() }
        let (body, reply) = try await line.upload(for: nas.client.uploadRequest(name: name, to: folder), fromFile: file, delegate: Gone(progress: progress))
        guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
        try OneNASClient.check(http, body)
        return try OneNASClient.decode(body)
    }

    /// How much of an upload has gone. What's left of the progress is for the NAS to list it (`listed`).
    private final class Gone: NSObject, URLSessionTaskDelegate, Sendable {
        let progress: Progress
        init(progress: Progress) { self.progress = progress }

        func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64, totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
            if totalBytesExpectedToSend > 0 { progress.completedUnitCount = 50 * totalBytesSent / totalBytesExpectedToSend }
        }
    }

    /// A file the NAS has been sent, once it lists it: that's when it has gone through its folders again,
    /// some seconds later, or a few minutes on a big one. Nil when it hasn't after two minutes. Only what's
    /// newest is asked for: a folder can have thousands of files.
    private static func listed(_ path: String, by nas: NAS, _ progress: Progress) async throws -> FilesItem? {
        let newest = SearchQuery(folder: (path as NSString).deletingLastPathComponent, sort: .newest, limit: 200)
        for tick in 0..<40 {
            if let item = try await nas.client.search(newest).results.first(where: { $0.path == path }) {
                return FilesItem(item, canEdit: nas.canEdit)
            }
            progress.completedUnitCount = Int64(51 + tick)
            try await Task.sleep(for: .seconds(3))
        }
        return nil
    }

    func modifyItem(_ item: NSFileProviderItem, baseVersion version: NSFileProviderItemVersion, changedFields: NSFileProviderItemFields, contents newContents: URL?,
                    options: NSFileProviderModifyItemOptions = [], request: NSFileProviderRequest,
                    completionHandler: @escaping (NSFileProviderItem?, NSFileProviderItemFields, Bool, Error?) -> Void) -> Progress {
        let identifier = item.itemIdentifier
        let ref = Ref(identifier)
        let name = item.filename
        log.notice("modify \(item.itemIdentifier.rawValue, privacy: .public) fields \(changedFields.rawValue) contents \(newContents != nil)")
        let parent = Ref(item.parentItemIdentifier)
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<FilesItem, Error>) in
            switch r {
            case .success(let item): completionHandler(item, [], false, nil)
            case .failure(let e): completionHandler(nil, [], false, e)
            }
        }) { nas, progress in
            // A changed copy can't replace the file on the NAS (uploads never overwrite), so no app may write
            // to it (`capabilities`). From one that has done so all the same, what it wrote stays here, and
            // Files says that it didn't go. iOS also takes files for changed that aren't: those are compared,
            // since one that's fetched again each time would never come to rest
            if case .file(let id) = ref, let newContents {
                guard try await Self.isSame(nas.client.item(id), as: newContents, on: nas, progress) else {
                    throw Self.turnedDown("OneNAS can't replace a file from here. Save it under another name.")
                }
            }
            do {
                if case .file(let id) = ref {
                    if changedFields.contains(.parentItemIdentifier), case .folder(let to) = parent {
                        try await nas.client.move(items: [id], to: to).checked()
                    }
                    if changedFields.contains(.filename) {
                        _ = try await nas.client.rename(item: id, to: name)
                    }
                }
            } catch let refusal as APIError where refusal.isRefusal {
                // Told so, iOS would leave it changed here and go on asking. Told what the NAS has, it
                // puts that back
                log.notice("refused: \(refusal.localizedDescription, privacy: .private)")
            }
            return try await FilesItem.find(identifier, with: nas)
        }
    }

    func deleteItem(identifier: NSFileProviderItemIdentifier, baseVersion version: NSFileProviderItemVersion, options: NSFileProviderDeleteItemOptions = [],
                    request: NSFileProviderRequest, completionHandler: @escaping (Error?) -> Void) -> Progress {
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<Bool, Error>) in
            if case .failure(let e) = r { completionHandler(e) } else { completionHandler(nil) }
        }) { nas, _ in
            do {
                switch Ref(identifier) {
                case .file(let id): try await nas.client.trash(items: [id]).checked()
                case .folder(let path):
                    if !options.contains(.recursive) {
                        let there = try await nas.client.browse(path)
                        guard there.folders.isEmpty, there.files.isEmpty else { throw NSFileProviderError(.directoryNotEmpty) }
                    }
                    try await nas.client.trash(folders: [path]).checked()
                case .root: throw APIError.notAllowed("OneNAS itself can't be deleted.")
                case .other: break              // nothing the NAS ever had
                }
            } catch APIError.notFound {
                // Gone already
            } catch let refusal as APIError where refusal.isRefusal {
                // Only this puts it back in Files. After any other error it stays away there, and iOS
                // goes on asking: allowed one day, it would go then
                throw NSError.fileProviderErrorForRejectedDeletion(of: try await FilesItem.find(identifier, with: nas))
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

    init(_ item: Item, canEdit: Bool) {
        itemIdentifier = NSFileProviderItemIdentifier("f/\(item.id)")
        parentItemIdentifier = Ref.id(folder: item.folder)
        filename = item.name
        contentType = UTType(filenameExtension: item.type) ?? .data
        // A file's `locked` says that its details were edited by hand. What's in a locked folder isn't listed
        capabilities = canEdit ? [.allowsReading, .allowsRenaming, .allowsReparenting, .allowsDeleting] : [.allowsReading]
        documentSize = item.size.map { NSNumber(value: $0) }
        childItemCount = nil
        contentModificationDate = item.mtime
        itemVersion = .init(contentVersion: Data("\(item.size ?? 0)-\(item.mtime?.timeIntervalSince1970 ?? 0)".utf8),
                            metadataVersion: Self.version(of: item.path))
    }

    #if targetEnvironment(simulator)
    /// iOS marks what can't be written to as read-only on the disk. In a simulator its own service can't get
    /// at such a file either: fetched, it counts as failed, and nothing can be tried. So the mark is left out
    /// there. What's offered in Files goes by `capabilities`, here as on an iPhone.
    var fileSystemFlags: NSFileProviderFileSystemFlags { contentType == .folder ? [.userReadable, .userWritable, .userExecutable] : [.userReadable, .userWritable] }
    #endif

    /// iOS takes 128 bytes for it, and a path can be longer.
    private static func version(of path: String) -> Data { Data(SHA256.hash(data: Data(path.utf8))) }

    init(folder path: String, files: Int?, mtime: Date?, locked: Bool = false, canEdit: Bool) {
        itemIdentifier = Ref.id(folder: path)
        let above = (path as NSString).deletingLastPathComponent
        parentItemIdentifier = Ref.id(folder: above)
        filename = (path as NSString).lastPathComponent
        contentType = .folder
        // OneNAS's top folders are its own: things go inside them, and they stay
        capabilities = locked ? [] : !canEdit ? [.allowsContentEnumerating] : above.isEmpty ? [.allowsContentEnumerating, .allowsAddingSubItems]
            : [.allowsContentEnumerating, .allowsAddingSubItems, .allowsDeleting]
        documentSize = nil
        childItemCount = files.map { NSNumber(value: $0) }
        contentModificationDate = mtime
        itemVersion = .init(contentVersion: Data("0".utf8), metadataVersion: Self.version(of: path))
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

    static func find(_ identifier: NSFileProviderItemIdentifier, with nas: FileProviderExtension.NAS) async throws -> FilesItem {
        switch Ref(identifier) {
        case .root: return .root
        case .file(let id): return FilesItem(try await nas.client.item(id), canEdit: nas.canEdit)
        case .folder(let path):
            guard let folder = try await folder(at: path, on: nas) else { throw NSFileProviderError(.noSuchItem) }
            return folder
        case .other: throw NSFileProviderError(.noSuchItem)
        }
    }

    /// Nil when there's no such folder.
    static func folder(at path: String, on nas: FileProviderExtension.NAS) async throws -> FilesItem? {
        let above = (path as NSString).deletingLastPathComponent, name = (path as NSString).lastPathComponent
        return try await nas.client.browse(above).folders.first { $0.name == name }.map {
            FilesItem(folder: path, files: $0.files, mtime: $0.mtime, locked: $0.locked == true, canEdit: nas.canEdit)
        }
    }

    /// Everything directly inside a folder, unless there's more than the NAS lists (`isCut`).
    static func children(of path: String, with nas: FileProviderExtension.NAS) async throws -> (items: [FilesItem], isCut: Bool) {
        let there = try await nas.client.browse(path)
        let folders = there.folders.map {
            FilesItem(folder: path.isEmpty ? $0.name : "\(path)/\($0.name)", files: $0.files, mtime: $0.mtime, locked: $0.locked == true, canEdit: nas.canEdit)
        }
        return (folders + there.files.map { FilesItem($0, canEdit: nas.canEdit) }, there.mayBeCut)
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

    private static func anchor() -> NSFileProviderSyncAnchor {
        NSFileProviderSyncAnchor(Data(String(Date().timeIntervalSince1970).utf8))
    }

    func enumerateItems(for observer: NSFileProviderEnumerationObserver, startingAt page: NSFileProviderPage) {
        guard let path else { return observer.finishEnumerating(upTo: nil) }
        nonisolated(unsafe) let observer = observer
        Task {
            do {
                let now = try await FilesItem.children(of: path, with: FileProviderExtension.nas())
                let seen = FilesSeen(), here = now.items.map(\.itemIdentifier.rawValue)
                // What a list that was cut short leaves out may still be there: the next look round asks
                seen.remember(here + (now.isCut ? seen.ids(in: path).subtracting(here).sorted() : []), in: path)
                observer.didEnumerate(now.items)
                observer.finishEnumerating(upTo: nil)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
    }

    func enumerateChanges(for observer: NSFileProviderChangeObserver, from syncAnchor: NSFileProviderSyncAnchor) {
        nonisolated(unsafe) let observer = observer
        let seen = FilesSeen()
        let folders = path.map { [$0] } ?? seen.folders()
        Task {
            do {
                let nas = try await FileProviderExtension.nas()
                // All of them first: what's gone from one folder may be in another by now. Only the numbers
                // are held on to: forty folders of files are more than iOS lets an extension have in memory
                var looks: [(path: String, ids: [String], isCut: Bool)] = []
                for folder in folders {
                    do {
                        let now = try await FilesItem.children(of: folder, with: nas)
                        observer.didUpdate(now.items)
                        looks.append((folder, now.items.map(\.itemIdentifier.rawValue), now.isCut))
                    } catch APIError.notFound where path == nil {
                        seen.forget(folder)         // not one of this account's any more
                    }
                }
                let here = Set(looks.flatMap(\.ids))
                var gone: Set<String> = [], found: [FilesItem] = [], still: [String: [String]] = [:]
                var asks = 100          // no more than that at a time: the rest stay as they are until the next look
                for look in looks {
                    let missing = FilesSeen.missing(seen.ids(in: look.path), from: here, isCut: look.isCut)
                    gone.formUnion(missing.gone)
                    for id in missing.unsure {
                        guard asks > 0, case .file(let number) = Ref(NSFileProviderItemIdentifier(id)) else { still[look.path, default: []].append(id); continue }
                        asks -= 1
                        do {
                            let item = try await nas.client.item(number)
                            found.append(FilesItem(item, canEdit: nas.canEdit))
                            if item.folder == look.path { still[look.path, default: []].append(id) }
                        } catch APIError.notFound {
                            gone.insert(id)
                        }
                    }
                }
                if !found.isEmpty { observer.didUpdate(found) }
                if !gone.isEmpty { observer.didDeleteItems(withIdentifiers: gone.map { NSFileProviderItemIdentifier($0) }) }
                // Written down once all of it is said, and the folder shown last comes last, so it stays the first to be looked at
                for look in looks.reversed() { seen.remember(look.ids + still[look.path, default: []], in: look.path) }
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
