@preconcurrency import FileProvider
import UniformTypeIdentifiers
import os

let log = Logger(subsystem: "app.nasby.files", category: "files")

/// The NAS in the Files app: folders are listed from `/api/browse`, a file is fetched when opened.
///
/// Files can be added, renamed, moved and deleted (deleting moves them to Nasby's Trash). Folders
/// can be made, renamed and deleted. Which of that is offered goes by what the account may do
/// (`Me.filesPowers`). A file's contents are saved over it where the NAS can do that (`savesOver`):
/// it keeps what was there. What isn't here yet: moving folders (to another drive that's a long copy, and iOS would
/// ask for it a second time meanwhile).
final class FileProviderExtension: NSObject, NSFileProviderReplicatedExtension {
    private let place: NSFileProviderDomain

    required init(domain: NSFileProviderDomain) {
        place = domain
        super.init()
    }

    func invalidate() {}

    /// The NAS this iPhone is signed in to, and what the account may do there.
    struct NAS: Sendable {
        let client: NasbyClient
        let me: Me
        /// Whether it can save over a file.
        let saves: Bool
    }

    /// It's asked first whether it is a Nasby that answers: the sign-in isn't for anything else.
    static func nas() async throws -> NAS {
        guard let a = SharedStore().account else { throw NSFileProviderError(.notAuthenticated) }
        let client = NasbyClient(base: a.address, token: a.token)
        try await client.knock()
        return NAS(client: client, me: a.me, saves: try await client.savesOver())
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
        case APIError.unreachable, APIError.notNasby: return NSFileProviderError(.serverUnreachable)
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
            let item = try await FilesItem.find(identifier, with: nas)
            // The folder of something that iOS was told of can be new to it. Once that's gone, iOS has to be told, too
            if identifier != .rootContainer { FilesSeen().add(item.key, in: item.place) }
            return item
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
            let item = try await FilesItem.find(itemIdentifier, with: nas)
            let had = OSAllocatedUnfairLock<String?>(initialState: nil)
            let file = try await nas.client.download(nas.client.fileURL(id), expecting: item.documentSize?.int64Value,
                                                     progress: { progress.completedUnitCount = Int64($0 * 99) },
                                                     answered: { reply in had.withLock { $0 = NasbyClient.state(in: reply) } })
            if let state = had.withLock({ $0 }) { FilesOpened().keep(state, for: id, as: item.itemVersion.contentVersion) }
            return (file, item)
        }
    }

    // ------------------------------------------------------------ changing

    func createItem(basedOn itemTemplate: NSFileProviderItem, fields: NSFileProviderItemFields, contents url: URL?, options: NSFileProviderCreateItemOptions = [],
                    request: NSFileProviderRequest, completionHandler: @escaping (NSFileProviderItem?, NSFileProviderItemFields, Bool, Error?) -> Void) -> Progress {
        let new = New(id: itemTemplate.itemIdentifier.rawValue, name: itemTemplate.filename, parent: itemTemplate.parentItemIdentifier,
                      type: itemTemplate.contentType, made: itemTemplate.creationDate ?? nil, changed: itemTemplate.contentModificationDate ?? nil,
                      file: url, mayBeThere: options.contains(.mayAlreadyExist))
        nonisolated(unsafe) let completionHandler = completionHandler
        nonisolated(unsafe) let place = place
        return run({ (r: Result<FilesItem?, Error>) in
            switch r {
            case .success(let item):
                // The NAS may have made another file of it by now: it makes what's scanned searchable. Files
                // is told to fetch that one then, or it would take its own for the same
                let sent = try? new.file?.resourceValues(forKeys: [.fileSizeKey]).fileSize, there = item?.documentSize?.intValue
                completionHandler(item, [], sent != nil && there != nil && sent != there, nil)
            case .failure(let e):
                completionHandler(nil, [], false, e)
                if (e as? NSFileProviderError)?.code == .excludedFromSync { Self.askAgain(in: place) }
            }
        }) { nas, progress in
            do {
                let item = try await Self.add(new, to: nas, progress)
                if let item {
                    FilesSeen().add(item.key, in: item.place)
                    FilesSent().told(new.id)
                }
                return item
            } catch let refusal as APIError where refusal.isRefusal {
                throw Self.turnedDown(refusal.localizedDescription)
            }
        }
    }

    /// iOS lets a folder that waits for its name be until that's another. This is for one that nobody gives any (`FoldersUnnamed`).
    private static func askAgain(in place: NSFileProviderDomain) {
        guard let manager = NSFileProviderManager(for: place) else { return }
        NamesAwaited.shared.start {
            // The extension may sleep as soon as this is done, so iOS has to have heard it by then
            let heard = DispatchSemaphore(value: 0)
            manager.signalErrorResolved(NSFileProviderError(.excludedFromSync)) { _ in heard.signal() }
            _ = heard.wait(timeout: .now() + 2)
        }
    }

    /// Something added in Files, as iOS describes it.
    private struct New: Sendable {
        /// The same however often iOS asks for it to be added.
        var id: String
        var name: String
        var parent: NSFileProviderItemIdentifier
        var type: UTType?
        var made: Date?
        var changed: Date?
        /// Nil for a folder, and for a file iOS has the name of but not what's in it.
        var file: URL?
        /// iOS isn't sure that it's new: it has lost track of what the NAS has.
        var mayBeThere: Bool
    }

    private static let atTheTop = APIError.notAllowed("Nothing can be added at the very top of your Nasby. Choose a folder.")

    /// Where something is to be added. Told that this folder is gone, iOS makes it again first.
    private static func path(of parent: NSFileProviderItemIdentifier) throws -> String {
        switch Ref(parent) {
        case .root: return ""
        case .folder(let path): return path
        case .file, .other: throw NSFileProviderError(.noSuchItem)
        }
    }

    /// Nil when iOS can let go of its own: the NAS has it, though not here any more, or there's nothing
    /// to it.
    private static func add(_ new: New, to nas: NAS, _ progress: Progress) async throws -> FilesItem? {
        let into = try path(of: new.parent)
        if new.type == .folder {
            // Somebody may be typing its name just now. Files shows it all the same, with what's put into it, and iOS comes back with it
            if !into.isEmpty, !new.mayBeThere, nas.me.mustNameFolderFirst(in: into),
               FoldersUnnamed().waits(new.id, named: new.name, made: new.made, changed: new.changed) {
                throw NSFileProviderError(.excludedFromSync)
            }
            return try await Turns.shared.alone { try await makeFolder(new, on: nas) }
        }
        guard new.type.map({ !$0.conforms(to: .directory) && !$0.conforms(to: .symbolicLink) }) ?? true else {
            throw turnedDown("Nasby can't keep this kind of file.")
        }
        let size = try new.file?.resourceValues(forKeys: [.fileSizeKey]).fileSize.map(Int64.init)
        let sent = FilesSent()
        if let size, let note = sent.note(for: new.id, size: size, changed: new.changed) {
            if let item = try await listed(note.path, by: nas, progress) { return await opened(item, size: size, by: nas) }
            guard Date.now.timeIntervalSince(note.at) > 3600 else { throw NSFileProviderError(.serverUnreachable) }
            // It has had it for a while. When it isn't there, the NAS has put it elsewhere, as it does with
            // some of what it's given
            return try await nas.client.browse(into).files.first { $0.path == note.path }.map { FilesItem($0, me: nas.me, saves: nas.saves) }
        }
        // It may be there already: iOS thinks so, or the NAS had all of it the last time and only its
        // answer was lost
        if let twin = try await nas.client.browse(into, sort: .newest).twin(of: new.name, size: size) {
            var isIt = new.mayBeThere
            if !isIt, let file = new.file { isIt = try await isSame(twin, as: file, on: nas, progress) }
            if isIt { return try await FilesItem.find(Ref.id(file: twin.id), with: nas) }
        }
        guard let file = new.file, let size else {
            if new.mayBeThere { return nil }
            throw turnedDown("There's nothing in this file.")
        }
        guard !into.isEmpty else { throw atTheTop }
        let landed: PathReply
        do {
            // The same however often iOS asks for this one to be added
            let key = UploadKey.of("files", new.id, new.name, String(size), String(new.changed?.timeIntervalSince1970 ?? 0))
            landed = try await send(file, named: new.name, to: into, size: size, changed: new.changed, key: key, by: nas, progress)
        } catch let refusal as APIError where refusal.isRefusal {
            // If that's because the folder is gone, this says so, and iOS makes it again first
            _ = try await FilesItem.find(new.parent, with: nas)
            // It has got another name meanwhile: iOS asks again after a while
            if case .folder(let now) = Ref(new.parent), now != into { throw NSFileProviderError(.serverUnreachable) }
            throw refusal
        }
        // Not all of it: iOS keeps its own then, and isn't told to send another and another
        guard landed.bytes ?? size == size else { throw turnedDown("It didn't arrive whole.") }
        sent.keep(.init(path: landed.path, size: size, changed: new.changed), for: new.id)
        // Not there yet: iOS asks again after a while, and `sent` knows then that it needn't be sent
        guard let item = try await listed(landed.path, by: nas, progress) else { throw NSFileProviderError(.serverUnreachable) }
        return await opened(item, size: size, by: nas)
    }

    /// For a file that iOS has just sent, and may save over without fetching it first.
    private static func opened(_ item: FilesItem, size: Int64, by nas: NAS) async -> FilesItem {
        // Another size: the NAS has made another file of it, which iOS fetches (`createItem`)
        if nas.saves, case .file(let id) = Ref(item.itemIdentifier), item.documentSize?.int64Value == size,
           let state = try? await nas.client.item(id).state {
            FilesOpened().keep(state, for: id, as: item.itemVersion.contentVersion)
        }
        return item
    }

    private static func makeFolder(_ new: New, on nas: NAS) async throws -> FilesItem {
        let into = try path(of: new.parent), made: FilesItem
        do {
            guard !into.isEmpty else { throw atTheTop }
            // Not in one that has been deleted or renamed on the NAS: that one would come back
            let path = try await nas.client.newFolder(in: into, name: new.name, there: true).path
            // One that iOS knew by this name is gone, or the NAS wouldn't have made another
            if FilesSeen().ids(in: Ref.mark(new.parent)).contains(Ref.id(folder: path).rawValue) { FolderMarks.shared.made(path) }
            made = FilesItem(folder: path, files: 0, mtime: .now, locked: false, me: nas.me)
        } catch let refusal as APIError where refusal.isRefusal {
            // If that's because the folder it goes in is gone, this says so, and iOS makes that one again first
            _ = try await FilesItem.find(new.parent, with: nas)
            // It has got another name meanwhile: iOS asks again after a while
            if case .folder(let now) = Ref(new.parent), now != into { throw NSFileProviderError(.serverUnreachable) }
            guard let there = try await FilesItem.folder(at: into.isEmpty ? new.name : "\(into)/\(new.name)", on: nas) else { throw refusal }
            // One that Files has besides: iOS gives one of the two another name then, and asks again
            if !new.mayBeThere, FilesSeen().ids(in: Ref.mark(new.parent)).contains(there.key) {
                throw NSError.fileProviderErrorForCollision(with: there)
            }
            // Made the last time iOS asked, or by somebody else: what's added to it goes in that one
            made = there
        }
        FilesSeen().add(made.key, in: Ref.mark(new.parent))
        FilesSeen().start(Ref.mark(made.itemIdentifier))
        return made
    }

    /// Gives a folder another name. For Files it stays the one it was.
    private static func rename(folder id: NSFileProviderItemIdentifier, to name: String, on nas: NAS) async throws {
        guard case .folder(let old) = Ref(id) else { return }
        let above = (old as NSString).deletingLastPathComponent
        let now: String
        do {
            now = try await nas.client.rename(folder: old, to: name).path
        } catch let refusal as APIError where refusal.isRefusal {
            // The NAS may have done it the last time iOS asked, and only its answer was lost. Then the old
            // name is gone, and the new one is there and not a folder that Files has besides
            let wanted = above.isEmpty ? name : "\(above)/\(name)"
            guard try await FilesItem.folder(at: old, on: nas) == nil, let there = try await FilesItem.folder(at: wanted, on: nas),
                  !FilesSeen().ids(in: FolderMarks.shared.mark(of: above)).contains(there.key) else { throw refusal }
            now = wanted
        }
        FolderMarks.shared.moved(Ref.mark(id), to: now)
        FilesSent().moved(old, to: now)
    }

    /// Whether a file on the NAS is this one to the last byte. Another one can have its name and size, and
    /// is found out early on. Compared as it comes: a copy would need as much room again on the iPhone.
    private static func isSame(_ item: Item, as file: URL, on nas: NAS, _ progress: Progress) async throws -> Bool {
        let mine = try FileHandle(forReadingFrom: file), line = URLSession(configuration: NasbyClient.configuration())
        defer {
            try? mine.close()
            line.invalidateAndCancel()
        }
        let (theirs, reply) = try await line.bytes(for: nas.client.authorized(nas.client.fileURL(item.id)))
        guard let http = reply as? HTTPURLResponse else { throw APIError.notNasby }
        if http.statusCode == 404 { return false }          // still on the NAS's list, but gone from its drive
        try NasbyClient.check(http, Data())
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

    /// Like `NasbyClient.upload`, and tells iOS how much of the file has gone: what doesn't seem to get
    /// anywhere is called off, and begins again from nothing.
    private static func send(_ file: URL, named name: String, to folder: String, size: Int64, changed: Date?, key: String, by nas: NAS,
                             _ progress: Progress) async throws -> PathReply {
        // A big file goes in pieces. When iOS calls it off, what has arrived stays for the next time it asks
        if size > UploadPieces.over, UploadPieces.takes(size: size, version: try await nas.client.health().version) {
            let modified = changed.map { Int64($0.timeIntervalSince1970 * 1000) } ?? UploadPieces.stamp(of: file)
            return try await nas.client.uploadInPieces(file: file, name: name, to: folder, size: size, modified: modified) { news in
                progress.completedUnitCount = 50 * news.sent / size
            }
        }
        let line = URLSession(configuration: NasbyClient.configuration())
        defer { line.finishTasksAndInvalidate() }
        let (body, reply) = try await line.upload(for: nas.client.uploadRequest(name: name, to: folder, key: key), fromFile: file, delegate: Gone(progress: progress))
        guard let http = reply as? HTTPURLResponse else { throw APIError.notNasby }
        try NasbyClient.check(http, body)
        return try NasbyClient.decode(body)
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
                return try await FilesItem.find(Ref.id(file: item.id), with: nas)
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
        log.notice("modify \(item.itemIdentifier.rawValue, privacy: .private(mask: .hash)) fields \(changedFields.rawValue) contents \(newContents != nil)")
        let parent = item.parentItemIdentifier
        let had = version.contentVersion
        nonisolated(unsafe) let completionHandler = completionHandler
        return run({ (r: Result<(FilesItem, Bool), Error>) in
            switch r {
            case .success(let (item, fetch)): completionHandler(item, [], fetch, nil)
            case .failure(let e): completionHandler(nil, [], false, e)
            }
        }) { nas, progress in
            // Where the NAS can't save over a file, no app may write to one (`capabilities`). From one that has done so
            // all the same, what it wrote stays here, and Files says that it didn't go. iOS also takes files for
            // changed that aren't: those are compared, since one that's fetched again each time would never come to rest
            var saved: (state: String?, size: Int64?)?, same: String?
            if case .file(let id) = ref, let newContents {
                var isSame = false
                do {
                    let there = try await nas.client.item(id)
                    isSame = try await Self.isSame(there, as: newContents, on: nas, progress)
                    if isSame { same = there.state }
                } catch APIError.notFound {
                    // Told that it's gone from the NAS, iOS would delete what was written too, and nobody else has that
                }
                if !isSame { saved = try await Self.save(newContents, over: id, had: had, on: nas, progress) }
            }
            do {
                if case .file(let id) = ref {
                    if changedFields.contains(.parentItemIdentifier), case .folder(let to) = Ref(parent) {
                        do {
                            try await nas.client.move(items: [id], to: to).checked()
                        } catch let refusal as APIError where refusal.isRefusal {
                            // "New Folder with 6 Items" gets its name while they're still on their way into it
                            guard let now = try await Turns.shared.between({ FolderMarks.shared.path(of: Ref.mark(parent), after: to) }) else { throw refusal }
                            try await nas.client.move(items: [id], to: now).checked()
                        }
                        FilesSeen().add(identifier.rawValue, in: Ref.mark(parent))
                        await Turns.shared.passed()
                    }
                    if changedFields.contains(.filename) {
                        _ = try await nas.client.rename(item: id, to: name)
                        await Turns.shared.passed()
                    }
                } else if case .folder = ref, changedFields.contains(.filename) {
                    try await Turns.shared.alone { try await Self.rename(folder: identifier, to: name, on: nas) }
                }
            } catch let refusal as APIError where refusal.isRefusal {
                // Told so, iOS would leave it changed here and go on asking. Told what the NAS has, it
                // puts that back
                log.notice("refused: \(refusal.localizedDescription, privacy: .private)")
            } catch APIError.notFound {
                // The file is gone, or only the folder it was to go to: looking for it tells
            }
            if !changedFields.isDisjoint(with: [.filename, .parentItemIdentifier]) { FilesSeen().touched(identifier.rawValue) }
            let now = try await FilesItem.find(identifier, with: nas)
            guard case .file(let id) = ref else { return (now, false) }
            // Saved the last time iOS asked, and only the answer was lost: the next save goes over this one, not beside it
            if let same, let newContents, let size = try? newContents.resourceValues(forKeys: [.fileSizeKey]).fileSize, now.documentSize?.intValue == size {
                FilesOpened().keep(same, for: id, as: now.itemVersion.contentVersion)
            }
            guard let saved else { return (now, false) }
            // Saved over: what iOS has is what's there now, to be saved over in turn. Otherwise it fetches the
            // original again, and its own is the file beside it
            guard let state = saved.state, now.documentSize?.int64Value == saved.size else { return (now, true) }
            FilesOpened().keep(state, for: id, as: now.itemVersion.contentVersion)
            return (now, false)
        }
    }

    /// The changed file of an app goes over the original, or beside it when that has changed meanwhile
    /// (`saveOver`). Answers the state it has now, nil where it went beside.
    private static func save(_ file: URL, over id: Int, had: Data, on nas: NAS, _ progress: Progress) async throws -> (state: String?, size: Int64?) {
        let cant = "Nasby can't replace a file from here. Save it under another name."
        guard nas.saves else { throw turnedDown(cant) }
        let size = try file.resourceValues(forKeys: [.fileSizeKey]).fileSize.map(Int64.init)
        do {
            let item = try await nas.client.item(id)
            let key = UploadKey.of("files over", String(id), had.base64EncodedString(), String(size ?? 0),
                                   String(try file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate?.timeIntervalSince1970 ?? 0))
            let came = try await nas.client.saveOver(item: id, state: FilesOpened().state(for: id, as: had), with: file, named: item.name,
                                                     in: item.folder, key: key) { progress.completedUnitCount = Int64($0 * 90) }
            if case .saved(let state) = came { return (state, size) }
            return (nil, size)
        } catch APIError.notFound {
            // As above: it stays here
            throw turnedDown(cant)
        } catch let refusal as APIError where refusal.isRefusal {
            throw turnedDown(refusal.localizedDescription)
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
                case .folder(let first):
                    var now: String? = first
                    while let path = now {
                        if !options.contains(.recursive) {
                            let there = try await nas.client.browse(path)
                            guard there.folders.isEmpty, there.files.isEmpty else { throw NSFileProviderError(.directoryNotEmpty) }
                        }
                        // Nothing was there, if a folder above it has got another name meanwhile
                        let isDone = try await nas.client.trash(folders: [path]).checked().trashed > 0
                        now = isDone ? nil : try await Turns.shared.between { FolderMarks.shared.path(of: Ref.mark(identifier), after: path) }
                    }
                    // `FilesSeen` keeps what was in it: iOS wants to be told that all of that is gone, too
                    FilesSeen().touched(identifier.rawValue)
                    FolderMarks.shared.forget(Ref.mark(identifier))
                case .root: throw APIError.notAllowed("Nasby itself can't be deleted.")
                case .other: break              // nothing the NAS ever had
                }
                await Turns.shared.passed()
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
        case .root, .folder: return FolderEnumerator(mark: Ref.mark(containerItemIdentifier), of: place)
        case .file: return FileEnumerator(containerItemIdentifier)
        case .other where containerItemIdentifier == .workingSet: return FolderEnumerator(mark: nil, of: place)
        case .other where containerItemIdentifier == .trashContainer: throw CocoaError(.featureUnsupported)
        default: throw NSFileProviderError(.noSuchItem)
        }
    }
}

/// What an identifier in Files stands for. A file is its Nasby number, which stays when it's
/// renamed or moved. A folder has a mark (`FolderMarks`), and is its path here.
enum Ref: Sendable {
    case root
    case folder(String)
    case file(Int)
    case other

    init(_ id: NSFileProviderItemIdentifier) {
        let raw = id.rawValue
        if id == .rootContainer { self = .root }
        else if raw.hasPrefix("d/"), let path = FolderMarks.shared.path(of: Self.mark(id)) { self = .folder(path) }
        else if raw.hasPrefix("f/"), let n = Int(raw.dropFirst(2)) { self = .file(n) }
        else { self = .other }
    }

    static func id(file number: Int) -> NSFileProviderItemIdentifier { NSFileProviderItemIdentifier("f/\(number)") }

    static func id(folder path: String) -> NSFileProviderItemIdentifier {
        path.isEmpty ? .rootContainer : NSFileProviderItemIdentifier("d/" + FolderMarks.shared.mark(of: path))
    }

    /// A folder's; empty for Nasby itself.
    static func mark(_ folder: NSFileProviderItemIdentifier) -> String {
        folder == .rootContainer ? "" : String(folder.rawValue.dropFirst(2))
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

    /// `folder` is what it's in, where that's known.
    init(_ item: Item, in folder: NSFileProviderItemIdentifier? = nil, me: Me, saves: Bool) {
        itemIdentifier = Ref.id(file: item.id)
        parentItemIdentifier = folder ?? Ref.id(folder: item.folder)
        filename = item.name
        contentType = UTType(filenameExtension: item.type) ?? .data
        // A file's `locked` says that its details were edited by hand. What's in a locked folder isn't listed
        capabilities = Self.shown(me.filesPowers(file: item.path, savesOver: saves))
        documentSize = item.size.map { NSNumber(value: $0) }
        childItemCount = nil
        contentModificationDate = item.mtime
        itemVersion = .init(contentVersion: Data("\(item.size ?? 0)-\(item.mtime?.timeIntervalSince1970 ?? 0)".utf8),
                            metadataVersion: capabilities.version(at: item.path))
    }

    #if targetEnvironment(simulator)
    /// iOS marks what can't be written to as read-only on the disk. In a simulator its own service can't get
    /// at such a file either: fetched, it counts as failed, and nothing can be tried. So the mark is left out
    /// there. What's offered in Files goes by `capabilities`, here as on an iPhone.
    var fileSystemFlags: NSFileProviderFileSystemFlags { contentType == .folder ? [.userReadable, .userWritable, .userExecutable] : [.userReadable, .userWritable] }
    #endif

    /// What can't be written to, moved or called something else iOS locks on the disk as well. A simulator's service can't make that one at
    /// all, and it's missing in Files: every file that somebody may only read, and "Users" with their own folder in it. So there it can be
    /// written to. For a file Files offers nothing more by that, and what's added to such a folder the NAS turns down.
    private static func shown(_ powers: NSFileProviderItemCapabilities) -> NSFileProviderItemCapabilities {
        #if targetEnvironment(simulator)
        if powers.isDisjoint(with: [.allowsWriting, .allowsReparenting, .allowsRenaming]) { return powers.union(.allowsWriting) }
        #endif
        return powers
    }

    init(folder path: String, files: Int?, mtime: Date?, locked: Bool?, shared: [String] = [], me: Me) {
        itemIdentifier = Ref.id(folder: path)
        let above = (path as NSString).deletingLastPathComponent
        parentItemIdentifier = Ref.id(folder: above)
        filename = (path as NSString).lastPathComponent
        contentType = .folder
        capabilities = Self.shown(me.filesPowers(folder: path, locked: locked, shared: shared))
        documentSize = nil
        childItemCount = files.map { NSNumber(value: $0) }
        contentModificationDate = mtime
        itemVersion = .init(contentVersion: Data("0".utf8), metadataVersion: capabilities.version(at: path))
    }

    static let root: FilesItem = {
        FilesItem(rootNamed: "Nasby")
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
        try await Turns.shared.between {
            switch Ref(identifier) {
            case .root: return .root
            case .file(let id): return FilesItem(try await nas.client.item(id), me: nas.me, saves: nas.saves)
            case .folder(let path):
                guard let folder = try await folder(at: path, on: nas) else { throw NSFileProviderError(.noSuchItem) }
                return folder
            case .other: throw NSFileProviderError(.noSuchItem)
            }
        }
    }

    /// Nil when there's no such folder.
    static func folder(at path: String, on nas: FileProviderExtension.NAS) async throws -> FilesItem? {
        let above = (path as NSString).deletingLastPathComponent, name = (path as NSString).lastPathComponent
        guard let there = try await nas.client.browse(above).folders.first(where: { $0.name == name }) else { return nil }
        let shared = await FoldersShared.shared.paths(for: [there], in: above, as: nas.me, by: nas.client)
        return FilesItem(folder: path, files: there.files, mtime: there.mtime, locked: there.locked, shared: shared, me: nas.me)
    }

    /// Everything directly inside a folder, unless there's more than the NAS lists (`isCut`). Files that iOS is
    /// still adding are left out (`hasWaiting`): it gets to know of them as it's told that they've come. One that it
    /// knows stays in: where a file was being added that has gone again since, there can be another by now.
    static func children(of mark: String, with nas: FileProviderExtension.NAS) async throws -> (items: [FilesItem], isCut: Bool, hasWaiting: Bool) {
        try await Turns.shared.between {
            guard let path = FolderMarks.shared.path(of: mark) else { throw APIError.notFound("") }
            let here = Ref.id(folder: path), there = try await nas.client.browse(path), waiting = FilesSent().waiting()
            let known = waiting.isEmpty ? [] : FilesSeen().ids(in: mark)
            let files = there.files.filter { !waiting.contains($0.path) || known.contains(Ref.id(file: $0.id).rawValue) }
            let shared = await FoldersShared.shared.paths(for: there.folders, in: path, as: nas.me, by: nas.client)
            let folders = there.folders.map {
                FilesItem(folder: path.isEmpty ? $0.name : "\(path)/\($0.name)", files: $0.files, mtime: $0.mtime, locked: $0.locked, shared: shared, me: nas.me)
            }
            return (folders + files.map { FilesItem($0, in: here, me: nas.me, saves: nas.saves) }, there.mayBeCut, files.count < there.files.count)
        }
    }
}

extension FilesItem: FilesEntry {
    var key: String { itemIdentifier.rawValue }
    var place: String { Ref.mark(parentItemIdentifier) }
    var looks: String {
        [place, filename, itemVersion.contentVersion.base64EncodedString(), itemVersion.metadataVersion.base64EncodedString(), "\(capabilities.rawValue)",
         childItemCount?.stringValue ?? "", "\(contentModificationDate?.timeIntervalSince1970 ?? 0)"].joined(separator: "|")
    }
}

/// Lists one folder; with no mark, it's the "working set", through which Files asks what changed.
final class FolderEnumerator: NSObject, NSFileProviderEnumerator, Sendable {
    let mark: String?
    private let watch: Task<Void, Never>?
    /// The asking that's under way. What it finds is written down as told or called off, one or the other.
    private let look = OSAllocatedUnfairLock<Task<Void, Never>?>(initialState: nil)

    /// iOS has one of a folder for as long as that's open in Files.
    init(mark: String?, of place: NSFileProviderDomain) {
        self.mark = mark
        nonisolated(unsafe) let place = place
        watch = mark.map { mark in Task { await Self.follow(mark, in: place) } }
    }

    deinit { watch?.cancel() }

    func invalidate() {
        watch?.cancel()
        look.withLock { $0?.cancel() }
    }

    static func anchor() -> NSFileProviderSyncAnchor {
        NSFileProviderSyncAnchor(Data(String(Date().timeIntervalSince1970).utf8))
    }

    func enumerateItems(for observer: NSFileProviderEnumerationObserver, startingAt page: NSFileProviderPage) {
        guard let mark else { return observer.finishEnumerating(upTo: nil) }
        nonisolated(unsafe) let observer = observer
        Task {
            do {
                let now = try await FilesItem.children(of: mark, with: FileProviderExtension.nas())
                FilesSeen().opened(mark, now.items, isCut: now.isCut)
                observer.didEnumerate(now.items)
                observer.finishEnumerating(upTo: nil)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
    }

    func enumerateChanges(for observer: NSFileProviderChangeObserver, from syncAnchor: NSFileProviderSyncAnchor) {
        nonisolated(unsafe) let observer = observer
        let seen = FilesSeen(), point = syncAnchor.rawValue
        let some = mark.map { [$0] } ?? (FilesTold().isAskedAgain(from: point, seen) ? nil : FoldersOpen.shared.take())
        let task = Task {
            do {
                let nas = try await FileProviderExtension.nas(), most = 40
                let folders = some ?? seen.folders(atMost: most)
                let round = try await Turns.shared.between {
                    try await FilesRound<FilesItem>.look(at: folders, isAll: some == nil && folders.count < most, seen: seen) {
                        let now = try await FilesItem.children(of: $0, with: nas)
                        return (now.items, now.isCut)
                    } find: {
                        do {
                            return try await FilesItem.find(NSFileProviderItemIdentifier($0), with: nas)
                        } catch APIError.notFound, NSFileProviderError.noSuchItem {
                            return nil
                        }
                    }
                }
                // Before it's told: if that doesn't get there, iOS asks from the same point again
                try look.withLock { _ in
                    try Task.checkCancellation()
                    round.writeDown(in: seen, .shared, from: mark == nil ? point : nil)
                }
                if !round.changed.isEmpty { observer.didUpdate(round.changed) }
                if !round.gone.isEmpty { observer.didDeleteItems(withIdentifiers: round.gone.map { NSFileProviderItemIdentifier($0) }) }
                observer.finishEnumeratingChanges(upTo: Self.anchor(), moreComing: round.isMore)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
        look.withLock { $0 = task }
    }

    func currentSyncAnchor(completionHandler: @escaping (NSFileProviderSyncAnchor?) -> Void) {
        completionHandler(Self.anchor())
    }

    /// Whether the NAS has this folder no more. It lists one that's gone as an empty one; no answer isn't a no.
    private static func isGone(_ mark: String, on nas: FileProviderExtension.NAS) async -> Bool {
        guard !mark.isEmpty, let path = FolderMarks.shared.path(of: mark) else { return false }
        do { return try await FilesItem.folder(at: path, on: nas) == nil } catch { return false }
    }

    /// iOS shows a folder it knows as it was at the last look, and asks what has changed only when it's told
    /// that something has. The NAS can't tell it (that would take Apple's push service), so as long as a folder
    /// is open, it's looked at every so often.
    private static func follow(_ mark: String, in place: NSFileProviderDomain) async {
        guard let manager = NSFileProviderManager(for: place) else { return }
        var wasAway = false, hasSaidSo = false, hasSaidGone = false
        try? await Task.sleep(for: .milliseconds(300))          // a folder that's new to iOS is being listed just now
        while !Task.isCancelled {
            do {
                let nas = try await FileProviderExtension.nas()
                let now = try await NasbyClient.byItself { try await FilesItem.children(of: mark, with: nas) }
                // What had to wait can go on: iOS waits longer each time before it tries again by itself
                if wasAway || now.hasWaiting { try? await manager.signalErrorResolved(NSFileProviderError(.serverUnreachable)) }
                // iOS may have ended the extension before that could say so (`askAgain`)
                if FoldersUnnamed().isTime() { try? await manager.signalErrorResolved(NSFileProviderError(.excludedFromSync)) }
                (wasAway, hasSaidSo) = (false, false)
                if FilesSeen().isNews(now.items, in: mark) {
                    FoldersOpen.shared.hasChanged(mark)
                    try? await manager.signalEnumerator(for: .workingSet)
                } else if now.items.isEmpty, !hasSaidGone, await isGone(mark, on: nas) {
                    // An empty folder that's deleted on the NAS lists as it did before, which is no news. iOS is
                    // to ask all the same: the look round asks for the folder by itself, and tells that it's gone
                    hasSaidGone = true
                    FoldersOpen.shared.hasChanged(mark)
                    try? await manager.signalEnumerator(for: .workingSet)
                }
            } catch {
                wasAway = true
                // Somebody has to sign in again: Files says so, once it hears it for itself
                if !hasSaidSo, (FileProviderExtension.filesError(error) as? NSFileProviderError)?.code == .notAuthenticated {
                    hasSaidSo = true
                    try? await manager.signalEnumerator(for: .workingSet)
                }
            }
            try? await Task.sleep(for: .seconds(20))
        }
    }
}

/// For a file that's open in an app. iOS wants to hear of that one alone, and takes a refusal for the news that
/// it's gone.
final class FileEnumerator: NSObject, NSFileProviderEnumerator, Sendable {
    private let id: NSFileProviderItemIdentifier

    init(_ id: NSFileProviderItemIdentifier) { self.id = id }

    func invalidate() {}

    func enumerateItems(for observer: NSFileProviderEnumerationObserver, startingAt page: NSFileProviderPage) {
        nonisolated(unsafe) let observer = observer
        Task {
            do {
                observer.didEnumerate([try await FilesItem.find(id, with: FileProviderExtension.nas())])
                observer.finishEnumerating(upTo: nil)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
    }

    func enumerateChanges(for observer: NSFileProviderChangeObserver, from syncAnchor: NSFileProviderSyncAnchor) {
        nonisolated(unsafe) let observer = observer
        Task {
            do {
                observer.didUpdate([try await FilesItem.find(id, with: FileProviderExtension.nas())])
                observer.finishEnumeratingChanges(upTo: FolderEnumerator.anchor(), moreComing: false)
            } catch {
                observer.finishEnumeratingWithError(FileProviderExtension.filesError(error))
            }
        }
    }

    func currentSyncAnchor(completionHandler: @escaping (NSFileProviderSyncAnchor?) -> Void) {
        completionHandler(FolderEnumerator.anchor())
    }
}
