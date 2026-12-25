import CoreTransferable
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// Files on their way to the NAS from inside the app, one after another. While the NAS isn't there they
/// wait, and go on by themselves when it's back.
@MainActor @Observable
final class Uploads {
    static let shared = Uploads()

    /// One thing to send.
    struct Job {
        enum Source {
            /// Picked with the file picker. It stays where it is.
            case file(URL)
            /// Fetched from the photo library when it's its turn: fifty copies at once are a lot of room,
            /// and one that's only in iCloud takes its time.
            case photo(PhotosPickerItem)
            /// Nowhere else but on this iPhone.
            case scan(Scans.Scan)
        }

        var source: Source
        /// Nil is the NAS's inbox.
        var folder: String?
        var name: String
        /// It was on its way before. The NAS may have had all of it, and only its answer was lost.
        var again = false
        /// How often it was cut off on its way.
        var cuts = 0

        var scan: Scans.Scan? { if case .scan(let scan) = source { scan } else { nil } }
    }

    private(set) var total = 0
    private(set) var done = 0
    /// What couldn't be sent, and why. It stays until it's sent after all, or somebody has seen it.
    private(set) var failed: [(job: Job, why: String)] = []
    /// The NAS isn't answering: what's left goes when it does.
    private(set) var waits = false
    /// Where something went that was meant for elsewhere, said for a few seconds.
    private(set) var saved: String?
    /// The last folder something landed in, and how many times: screens showing it reload when this changes.
    private(set) var landed: [String: Int] = [:]
    /// Scans that were begun and are neither saved nor thrown away, the oldest first.
    private(set) var unsaved: [Scans.Scan] = []
    /// Those that nobody wants to be reminded of just now. The menus for adding something lead back to them.
    private(set) var later: [Scans.Scan] = []

    /// The first one is the one being sent.
    private var queue: [Job] = []
    private var work: Task<Void, Never>?
    /// Goes up when what's on its way is let go of: what still comes of it is nobody's now.
    @ObservationIgnored private var round = 0
    /// What hadn't left when the session ended, for when the same account signs in again.
    @ObservationIgnored private var left: (who: String, jobs: [Job])?
    /// The folders made for this lot.
    @ObservationIgnored private var made: Set<String> = []
    /// The unsaved scan that's open: nothing has to remind of it, nor lead back to it.
    @ObservationIgnored private var aside: Set<UUID> = []
    @ObservationIgnored private let scans: Scans

    init(scans: Scans = Scans()) { self.scans = scans }

    var busy: Bool { work != nil }
    var summary: String? {
        if busy { return waits ? Self.waiting(queue.count, isKept: queue.allSatisfy { $0.scan != nil }) : Self.sending(done + 1, of: total) }
        if !failed.isEmpty { return Self.unsent(failed.map(\.job.name), failed.last?.why ?? "") }
        return saved
    }

    nonisolated static func sending(_ n: Int, of total: Int) -> String {
        total == 1 ? "Sending 1 file…" : "Sending \(min(n, total).formatted()) of \(total.formatted())…"
    }

    /// Scans are kept until they're sent (`isKept`). What was picked is forgotten when the app is closed.
    nonisolated static func waiting(_ n: Int, isKept: Bool) -> String {
        "\(n.formatted()) \(n == 1 ? "file" : "files") will be sent when your OneNAS answers again." + (isKept ? "" : " Keep the app open until then.")
    }

    /// With the names, when there are few and each has its own.
    nonisolated static func unsent(_ names: [String], _ why: String) -> String {
        let what = names.count > 3 || Set(names).count < names.count ? "\(names.count.formatted()) files" : names.formatted(.list(type: .and))
        return "Couldn't send \(what): \(why)"
    }

    /// The web's words for a scan the NAS has. From the inbox it goes on.
    nonisolated static func saved(_ pages: Int, at path: String, isInbox: Bool) -> String {
        "Saved \(Upkeep.count(pages, "page", "pages")) to \(path)" + (isInbox ? ". OneNAS will make it searchable and suggest where it goes." : "")
    }

    nonisolated static func unsaved(_ scans: Int, pages: Int) -> String {
        scans == 1 ? "A scan of \(Upkeep.count(pages, "page", "pages")) isn't saved yet." : "\(scans.formatted()) scans aren't saved yet."
    }

    // ------------------------------------------------------------ what's to be sent

    func send(files: [URL], to folder: String?, with session: Session) {
        add(files.map { Job(source: .file($0), folder: folder, name: $0.lastPathComponent) }, with: session)
    }

    func send(photos: [PhotosPickerItem], to folder: String?, with session: Session) {
        add(photos.map { Job(source: .photo($0), folder: folder, name: "a photo") }, with: session)
    }

    /// Answers whether it's kept until the NAS has it, whatever becomes of the app meanwhile. `draft` is what
    /// it was made from. That takes a while, and the session can end over it: then it isn't for whoever is
    /// signed in by now, and waits for the account that scanned it.
    @discardableResult
    func send(scan pdf: URL, to folder: String?, pages: Int? = nil, of draft: Scans.Scan? = nil, with session: Session) -> Bool {
        var scan = Scans.Scan(name: pdf.lastPathComponent, folder: folder, who: PhotoBackup.shared.who, signIn: session.client?.token.map(Offline.mark), pages: pages)
        let isTheirs = draft?.isOf(scan.who, signIn: scan.signIn) ?? true
        if !isTheirs { (scan.who, scan.signIn) = (draft?.who, draft?.signIn) }
        let isKept = (try? scans.keep(pdf, as: scan)) != nil
        if isTheirs { add([Job(source: isKept ? .scan(scan) : .file(pdf), folder: folder, name: scan.name)], with: session) }
        return isKept
    }

    /// Somebody is signed in, and it's known who: what they had left to send goes on.
    func belong(to who: String, by token: String, with session: Session) {
        let jobs = left?.who == who ? left?.jobs ?? [] : []
        left = nil
        let here = Set((queue + failed.map(\.job)).compactMap(\.scan?.id))
        let kept = scans.all(of: who, signIn: Offline.mark(token)).filter { !here.contains($0.id) }
        let begun = scans.drafts(of: who, signIn: Offline.mark(token)).filter { !aside.contains($0.id) }, putOff = Set(later.map(\.id))
        (unsaved, later) = (begun.filter { !putOff.contains($0.id) }, begun.filter { putOff.contains($0.id) })
        add(jobs + kept.map { Job(source: .scan($0), folder: $0.folder, name: $0.name, again: true) }, with: session)
    }

    private func add(_ jobs: [Job], with session: Session) {
        guard !jobs.isEmpty else { return }
        if work == nil { (total, done, saved, made) = (0, 0, nil, []) }
        total += jobs.count
        queue += jobs
        guard work == nil else { return }
        let mine = round
        work = Task {
            while mine == round, let job = queue.first { await send(job, with: session, mine) }
            if mine == round { finish() }
        }
    }

    func tryAgain(with session: Session) {
        let jobs = failed.map(\.job)
        failed = []
        add(jobs, with: session)
    }

    // ------------------------------------------------------------ scans that are still being looked over

    func opened(_ scan: Scans.Scan) {
        aside.insert(scan.id)
        letGo(of: scan)
    }

    /// `isLeft`: it's to be gone on with, by whoever made it.
    func closed(_ scan: Scans.Scan, isLeft: Bool) {
        aside.remove(scan.id)
        letGo(of: scan)
        if isLeft, scan.who == PhotoBackup.shared.who { unsaved.append(scan) }
    }

    private func letGo(of scan: Scans.Scan) {
        unsaved.removeAll { $0.id == scan.id }
        later.removeAll { $0.id == scan.id }
    }

    /// Not now. They're kept, and come up again when the app is next opened.
    func putOffUnsaved() { (later, unsaved) = (later + unsaved, []) }
    func appIsOpened() { (unsaved, later) = (later + unsaved, []) }

    // ------------------------------------------------------------ what's let go of

    /// The scans among what couldn't be sent.
    var unsentScans: Int { failed.count { $0.job.scan != nil } }
    var unsentPDFs: [URL] { failed.compactMap(\.job.scan).map(scans.file) }

    /// What's said before somebody signs out: their scans wait for them here. Nil when there are none.
    var staying: String? { Self.staying((queue + failed.map(\.job)).count { $0.scan != nil } + unsaved.count + later.count) }

    nonisolated static func staying(_ scans: Int) -> String? {
        switch scans {
        case 0: nil
        case 1: "A scan that isn't on the NAS yet stays on this iPhone until you sign in again."
        default: "\(scans.formatted()) scans that aren't on the NAS yet stay on this iPhone until you sign in again."
        }
    }

    /// Seen. The scans are kept, and tried again when the app is next opened, unless they aren't wanted.
    func dismissFailures(deletingScans: Bool = false) {
        if deletingScans { failed.compactMap(\.job.scan).forEach(scans.remove) }
        failed = []
        sayBriefly()
    }

    /// Doesn't wait for the NAS any longer.
    func stopWaiting() {
        let rest = queue
        letGo()
        failed += rest.map { ($0, "Your OneNAS isn't answering.") }
    }

    /// The session ended: what hasn't left yet isn't sent as whoever signs in next. It waits for the
    /// account it's from; a scan does so where it's kept.
    func stop() {
        var rest = queue
        if !rest.isEmpty { rest[0].again = true }           // it may just have arrived
        rest = (rest + failed.map(\.job)).filter { $0.scan == nil }
        left = PhotoBackup.shared.who.map { ($0, rest) }
        letGo()
        (failed, saved) = ([], nil)
        (unsaved, later, aside) = ([], [], [])
    }

    /// Signed out for good: nobody is waited for. The scans stay.
    func forget() { left = nil }

    private func letGo() {
        round += 1
        work?.cancel()
        (work, queue, waits) = (nil, [], false)
    }

    // ------------------------------------------------------------ sending

    /// Sends the first in the queue, or waits a little for the NAS. `mine` is the round it's for.
    private func send(_ job: Job, with session: Session, _ mine: Int) async {
        guard await session.isBack() else {
            guard mine == round, session.away else { return }
            if !waits {
                waits = true
                announce()
            }
            // Any screen may be the first to find that it's back
            for _ in 0..<10 where mine == round && session.away { try? await Task.sleep(for: .seconds(1)) }
            return
        }
        guard mine == round else { return }
        waits = false
        guard let client = session.client, client.token != nil else { return fail(APIError.notSignedIn.localizedDescription) }
        let hold = Hold()
        defer { hold.end() }
        var isOnItsWay = false
        do {
            let picked = try await Self.fetch(job.source, from: scans)
            defer { if picked.isCopy { try? FileManager.default.removeItem(at: picked.url.deletingLastPathComponent()) } }
            guard mine == round else { return }
            queue[0].name = picked.url.lastPathComponent
            try await client.knock()
            isOnItsWay = true
            let there = try await deliver(picked.url, for: job, client, session)
            // The NAS has it, whoever is signed in here by now
            if let scan = job.scan { scans.remove(scan) }
            guard mine == round else { return }
            landed[there.folder, default: 0] += 1
            saved = there.says ?? saved
            queue.removeFirst()
            done += 1
        } catch {
            guard mine == round else { return }
            // Whatever was said, it may have arrived: that's looked at before it's sent once more
            if isOnItsWay { queue[0].again = true }
            switch error {
            case APIError.notSignedIn where session.client === client:
                session.ended(for: client)
            case APIError.unreachable, APIError.notOneNAS, APIError.notSignedIn:
                // Before the next try it's asked for, and waited for if it isn't there. One that's cut off
                // again and again, with the NAS there each time, would go on for ever
                if session.client === client { session.wentQuiet() }
                guard isOnItsWay else { return }
                queue[0].cuts += 1
                if queue[0].cuts == 3 { fail(error.localizedDescription) }
            default:
                fail(error.localizedDescription)
            }
        }
    }

    private func fail(_ why: String) {
        var job = queue.removeFirst()
        job.cuts = 0
        failed.append((job, why))
        done += 1
    }

    /// All of it has gone, or couldn't.
    private func finish() {
        work = nil
        guard summary != nil else { return }
        announce()
        sayBriefly()
    }

    /// Where something went goes again by itself, once it's what is being said: what couldn't be sent comes first.
    private func sayBriefly() {
        guard work == nil, failed.isEmpty, let words = saved else { return }
        Task {
            try? await Task.sleep(for: .seconds(5))
            if saved == words { saved = nil }
        }
    }

    /// VoiceOver is somewhere else by now.
    private func announce() {
        if let summary { AccessibilityNotification.Announcement(summary).post() }
    }

    /// What to send, as a file, and whether that's a copy made for it.
    private static func fetch(_ source: Job.Source, from scans: Scans) async throws -> (url: URL, isCopy: Bool) {
        switch source {
        case .file(let url): return (url, false)
        case .scan(let scan): return (scans.file(scan), false)
        case .photo(let item):
            guard let file = try? await item.loadTransferable(type: PickedFile.self) else { throw Trouble.notFetched }
            return (file.url, true)
        }
    }

    /// What went wrong, where nobody else has the words for it.
    private struct Trouble: LocalizedError {
        var errorDescription: String?

        static let notFetched = Trouble(errorDescription: "This iPhone couldn't fetch it from your photos. If it's in iCloud, that needs an internet connection.")
        static let notAFile = Trouble(errorDescription: "OneNAS can't keep this kind of file.")
        static let notWhole = Trouble(errorDescription: "It didn't arrive whole.")
    }

    /// Puts it on the NAS. Answers which folder it's in, and in the NAS's words when that's another one
    /// than was meant.
    private func deliver(_ file: URL, for job: Job, _ client: OneNASClient, _ session: Session) async throws -> (folder: String, says: String?) {
        let scoped = file.startAccessingSecurityScopedResource()
        defer { if scoped { file.stopAccessingSecurityScopedResource() } }
        // A file that has gone since it was picked is found out here: on its way that would look as if the
        // NAS had gone
        guard let size = try file.resourceValues(forKeys: [.fileSizeKey]).fileSize.map(Int64.init) else { throw Trouble.notAFile }
        let name = file.lastPathComponent, place = job.folder ?? session.config?.inbox ?? "Scans"
        if job.again {
            for folder in [place, job.folder == nil ? SharedStore().sending?.folder : nil].compactMap(\.self) {
                if let twin = try? await client.browse(folder, sort: .newest).twin(of: name, size: size),
                   (try? await Self.isSame(twin, as: file, on: client)) == true { return (folder, nil) }
            }
        }
        let sent: PathReply
        do {
            sent = try await client.upload(file: file, name: name, to: place)
        } catch APIError.server(status: 400, _) where job.folder != nil && (job.scan != nil || !made.contains(place)) {
            // Most likely the folder isn't there yet: make it and try once more. A scan does so every time: one
            // at the top is only made with the scan that goes into it, and that may have been cut off
            try await client.ensureFolder(place)
            made.insert(place)
            do {
                sent = try await client.upload(file: file, name: name, to: place)
            } catch APIError.server(status: 400, _) where job.scan != nil {
                sent = try await client.save(scan: file, in: place)
            }
        } catch let refusal as APIError where job.folder == nil && refusal.isRefusal {
            guard let elsewhere = try await sendWithKey(file, name, client, session) else { throw refusal }
            return elsewhere
        }
        guard sent.bytes ?? size == size else { throw Trouble.notWhole }
        return (place, job.scan?.pages.map { Self.saved($0, at: sent.path, isInbox: place == session.config?.inbox) })
    }

    /// Whether a file on the NAS is this one to the last byte. Another one can have its name and size, and a
    /// scan is deleted here on the strength of this.
    private nonisolated static func isSame(_ item: Item, as file: URL, on client: OneNASClient) async throws -> Bool {
        let copy = try await client.download(client.fileURL(item.id), expecting: item.size)
        defer { try? FileManager.default.removeItem(at: copy) }
        return FileManager.default.contentsEqual(atPath: copy.path, andPath: file.path)
    }

    /// The NAS names its inbox also when that's switched off, and then there's no such folder. With this
    /// iPhone's key it goes where the share sheet sends to: the NAS makes that folder, and says which it
    /// is. Nil when there's no key to be had for whoever is signed in: with another's it would be filed as
    /// theirs.
    private func sendWithKey(_ file: URL, _ name: String, _ client: OneNASClient, _ session: Session) async throws -> (folder: String, says: String?)? {
        for _ in 0..<2 {
            await session.setUpSending()
            guard let key = SharedStore().sending, key.address == client.base, let who = PhotoBackup.shared.who, key.whose == who else { return nil }
            do {
                return (key.folder, try await client.send(file: file, name: name, key: key.key).message)
            } catch APIError.notSignedIn {
                // The key was turned off on the NAS: once more, with a new one
                if SharedStore().sending?.key == key.key { SharedStore().sending = nil }
            }
        }
        return nil
    }
}

extension OneNASClient {
    /// Makes the folder, and the ones above it, when they aren't there yet. OneNAS makes folders only
    /// inside one of its top folders, so the first piece has to be there already.
    func ensureFolder(_ path: String) async throws {
        let pieces = path.split(separator: "/").map(String.init)
        guard var above = pieces.first else { return }
        for piece in pieces.dropFirst() {
            do {
                try await newFolder(in: above, name: piece)
            } catch APIError.server(status: 409, _) {
                // it's there already
            }
            above += "/\(piece)"
        }
    }

    /// Saves a scan the way the web's Scan page does: a page at a time, and the NAS puts the PDF together
    /// again. For that it makes any folder there is to make, also at the top, where `newFolder` can't.
    func save(scan pdf: URL, in folder: String) async throws -> PathReply {
        struct Kept: Decodable { var id: String }
        var pages: [J] = []
        for number in 1...max(1, CGPDFDocument(pdf as CFURL)?.numberOfPages ?? 1) {
            let picture = try await Task.detached { try ScanPicture.page(number, of: pdf) }.value
            guard let jpeg = UIImage(cgImage: picture).jpegData(compressionQuality: 0.9) else { throw ScanPicture.Unreadable() }
            var req = request("/api/capture/page", method: "POST")
            req.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
            let (body, http) = try await send(req, upload: .data(jpeg))
            try Self.check(http, body)
            let kept: Kept = try Self.decode(body)
            // It's flat and upright, and has its look
            pages.append(["id": .s(kept.id), "corners": .a(ScanPicture.whole.map { .a([.d($0.x), .d($0.y)]) }), "rotate": 0])
        }
        return try await ask("/api/capture/save", ["pages": .a(pages), "name": .s(pdf.deletingPathExtension().lastPathComponent.precomposedStringWithCanonicalMapping),
                                                   "look": "color", "folder": .s(folder)], within: 300)
    }
}

/// A photo or video picked from the library, as a file with its own name.
struct PickedFile: Transferable {
    var url: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .item) { received in
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let copy = dir.appendingPathComponent(received.file.lastPathComponent)
            try FileManager.default.copyItem(at: received.file, to: copy)
            return PickedFile(url: copy)
        }
    }
}

/// The ways to add something to a folder.
enum Adding: String, Identifiable {
    case scan, scanPhotos, photos, files
    /// The scan that was put off last.
    case later
    var id: String { rawValue }
}

/// The menu's lines. They only say what was chosen: the pickers hang on the screen (`addSheets`),
/// because whatever is attached inside a menu goes away with the menu.
struct AddMenu: View {
    @Binding var adding: Adding?

    var body: some View {
        if let scan = Uploads.shared.later.last {
            Section {
                Button("Go on with your scan (\(Upkeep.count(scan.draft?.pages.count ?? 0, "page", "pages")))", systemImage: "arrow.uturn.forward") { adding = .later }
            }
        }
        if DocumentScanner.isAvailable {
            Button("Scan a document", systemImage: "doc.viewfinder") { adding = .scan }
        }
        Button("Scan from photos", systemImage: "doc.text.image") { adding = .scanPhotos }
        Button("Upload photos", systemImage: "photo.badge.plus") { adding = .photos }
        Button("Upload files", systemImage: "arrow.up.doc") { adding = .files }
    }
}

extension View {
    /// The file picker, photo picker and scanner for `AddMenu`. A nil folder means the NAS's inbox.
    func addSheets(_ adding: Binding<Adding?>, folder: String?) -> some View {
        modifier(AddSheets(adding: adding, folder: folder))
    }
}

private struct AddSheets: ViewModifier {
    @Environment(Session.self) private var session
    @Binding var adding: Adding?
    var folder: String?
    @State private var picked: [PhotosPickerItem] = []
    @State private var desk: ScanDesk?
    @State private var problem: String?

    private func showing(_ what: Adding) -> Binding<Bool> {
        Binding(get: { adding == what }, set: { if !$0, adding == what { adding = nil } })
    }

    func body(content: Content) -> some View {
        content
            .fileImporter(isPresented: showing(.files), allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
                switch result {
                case .success(let urls): Uploads.shared.send(files: urls, to: folder, with: session)
                case .failure(let e): problem = e.localizedDescription
                }
            }
            // As in Scan: iOS puts a white tick on what's picked
            .background {
                Color.clear
                    .photosPicker(isPresented: showing(.photos), selection: $picked, maxSelectionCount: 50, photoLibrary: .shared())
                    .tint(Theme.shared.underWhite)
            }
            .onChange(of: picked) { _, items in
                guard !items.isEmpty else { return }
                picked = []
                Uploads.shared.send(photos: items, to: folder, with: session)
            }
            .onChange(of: adding) { _, now in
                switch now {
                case .scan: desk = ScanDesk(.camera, in: folder, with: session)
                case .scanPhotos: desk = ScanDesk(.photos, in: folder, with: session)
                case .later: desk = Uploads.shared.later.last.map { ScanDesk($0, with: session) }
                case .photos, .files, nil: return
                }
                adding = nil
            }
            .fullScreenCover(item: $desk) { ScanView(desk: $0) }
            .problem($problem)
    }
}

/// "Sending 2 of 5…" along the bottom while files go up, that they wait for the NAS, and what didn't
/// make it.
struct UploadBar: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.scenePhase) private var scenePhase
    @State private var asking = false
    /// A scan that's taken up again.
    @State private var desk: ScanDesk?
    /// The scans the NAS wouldn't take, on their way somewhere else.
    @State private var sharing: Shared?

    private struct Shared: Identifiable {
        let id = UUID()
        var files: [URL]
    }

    var body: some View {
        VStack(spacing: 0) {
            if let scan = Uploads.shared.unsaved.last { unsaved(scan) }
            if let words = Uploads.shared.summary { strip(words) }
        }
        .fullScreenCover(item: $desk) { ScanView(desk: $0) }
        .sheet(item: $sharing) { ShareSheet(files: $0.files).presentationDetents([.medium, .large]) }
        // The app is opened again, or the NAS is back
        .onChange(of: scenePhase) { before, _ in
            guard before == .background else { return }
            Uploads.shared.appIsOpened()
            sendKept()
        }
        .onChange(of: session.freshness) { sendKept() }
    }

    /// The scans that were kept for later are tried again.
    private func sendKept() {
        guard let who = PhotoBackup.shared.who, let token = session.client?.token else { return }
        Uploads.shared.belong(to: who, by: token, with: session)
    }

    /// A scan that was being looked over when it was closed, or the app was.
    private func unsaved(_ scan: Scans.Scan) -> some View {
        VStack(alignment: .trailing, spacing: 14) {
            HStack(spacing: 10) {
                Image(systemName: "doc.viewfinder").foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
                Text(Uploads.unsaved(Uploads.shared.unsaved.count, pages: scan.draft?.pages.count ?? 0))
                    .font(.subheadline).foregroundStyle(Theme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Flow(spacing: 24, lineSpacing: 24) {
                TextButton("Look it over") { desk = ScanDesk(scan, with: session) }
                TextButton("Not now") { Uploads.shared.putOffUnsaved() }
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 12)
        .footStrip()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("unsavedScan")
    }

    private func strip(_ words: String) -> some View {
        let uploads = Uploads.shared
        // What went wrong gets the whole width for its words, and the buttons a line of their own
        let hasFailed = !uploads.busy && !uploads.failed.isEmpty, under = hasFailed || typeSize.isAccessibilitySize
        return VStack(alignment: .trailing, spacing: 14) {
            HStack(spacing: 10) {
                mark
                Text(words).font(.subheadline).foregroundStyle(Theme.ink)
                    .lineLimit(uploads.busy && !uploads.waits ? 2 : nil)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if uploads.waits, !under { stop }
            }
            if uploads.waits, under { stop }
            if hasFailed {
                Flow(spacing: 24, lineSpacing: 24) {
                    TextButton("Try again") { uploads.tryAgain(with: session) }
                    dismiss
                }
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 12)
        .footStrip()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("uploads")
    }

    private var stop: some View {
        TextButton("Stop") { Uploads.shared.stopWaiting() }.accessibilityLabel("Stop waiting to send")
    }

    /// A scan isn't anywhere else, so what becomes of it is asked.
    private var dismiss: some View {
        let uploads = Uploads.shared, one = uploads.unsentScans == 1
        return TextButton("OK") {
            if uploads.unsentScans > 0 { asking = true } else { uploads.dismissFailures() }
        }
        .confirmationDialog(one ? "This scan is only on this iPhone" : "These scans are only on this iPhone", isPresented: $asking, titleVisibility: .visible) {
            Button("Keep for later") { uploads.dismissFailures() }
            // Where it's meant for may not take it any more: this is the way out then
            Button(one ? "Share or save a copy…" : "Share or save copies…") { sharing = Shared(files: uploads.unsentPDFs) }
            Button(one ? "Delete the scan" : "Delete the scans", role: .destructive) { uploads.dismissFailures(deletingScans: true) }
        } message: {
            Text("What you keep is sent the next time you open OneNAS.")
        }
    }

    @ViewBuilder private var mark: some View {
        let uploads = Uploads.shared
        if uploads.busy, !uploads.waits {
            ProgressView(value: Double(uploads.done), total: Double(max(uploads.total, 1)))
                .tint(Theme.shared.fill).frame(width: 60)
        } else {
            let isSaved = !uploads.busy && uploads.failed.isEmpty
            Image(systemName: uploads.waits ? "wifi.exclamationmark" : isSaved ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                .foregroundStyle(isSaved ? Theme.shared.accent : Theme.warn)
                .accessibilityHidden(true)
        }
    }
}
