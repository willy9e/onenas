import PhotosUI
import SwiftUI
import VisionKit

/// A scan that's being looked over, between the camera and "Save PDF": what the web's Scan page keeps. Each
/// page is written down as it comes in, and what's done to it as it's done, so that a scan isn't lost with
/// the app: it's found again when that's next opened (`Uploads.unsaved`).
@MainActor @Observable
final class ScanDesk: Identifiable {
    /// What it comes up with.
    enum Start { case camera, photos, pages }

    let start: Start
    private(set) var scan: Scans.Scan
    /// The page that's being looked at.
    private(set) var at: UUID?
    /// How many photos are still being read.
    private(set) var reading = 0
    /// What the camera found is still being kept. It's nowhere else until then.
    private(set) var isTaking = false
    /// The PDF is being made.
    private(set) var isSaving = false
    @ObservationIgnored private let session: Session
    @ObservationIgnored private let scans: Scans
    @ObservationIgnored private let uploads: Uploads
    /// The pages as they were last drawn, so that going back to one doesn't draw it again.
    @ObservationIgnored private let drawn: NSCache<NSString, UIImage> = {
        let drawn = NSCache<NSString, UIImage>()
        drawn.totalCostLimit = 60 << 20
        return drawn
    }()
    /// Every page once more, small, to have something to show at once.
    @ObservationIgnored private var glimpses: [UUID: UIImage] = [:]
    /// It has been closed: a photo that's still on its way isn't wanted any more.
    @ObservationIgnored private var isOver = false

    nonisolated var id: ObjectIdentifier { ObjectIdentifier(self) }

    /// A new one. `folder` is the one it was started in, nil when it wasn't started in any.
    init(_ start: Start, in folder: String?, with session: Session, scans: Scans = Scans(), uploads: Uploads = .shared) {
        (self.start, self.session, self.scans, self.uploads) = (start, session, scans, uploads)
        scan = Scans.Scan(name: "", folder: folder, who: PhotoBackup.shared.who, signIn: session.client?.token.map(Offline.mark), draft: ScanDraft())
    }

    /// One that was begun before.
    init(_ scan: Scans.Scan, with session: Session, scans: Scans = Scans(), uploads: Uploads = .shared) {
        (start, self.scan, self.session, self.scans, self.uploads) = (.pages, scan, session, scans, uploads)
        at = scan.draft?.pages.first?.id
    }

    // ------------------------------------------------------------ what was chosen, and what holds without

    private var draft: ScanDraft {
        get { scan.draft ?? ScanDraft() }
        set {
            // The name's field may say once more what's in it as it goes: a scan that was deleted isn't
            // written down again for that
            guard !isOver else { return }
            scan.draft = newValue
            // Nothing is written for one that has no pages: there would be nothing to come back to
            if newValue.pages.isEmpty { scans.remove(scan) } else { try? scans.keep(scan) }
        }
    }

    var isBusy: Bool { reading > 0 || isTaking || isSaving }

    var pages: [ScanDraft.Page] { draft.pages }
    var page: ScanDraft.Page? { pages.first { $0.id == at } ?? pages.first }
    /// Where that one comes, counted from 1.
    var number: Int { (pages.firstIndex { $0.id == page?.id } ?? 0) + 1 }

    var look: ScanLook {
        get { draft.look ?? session.option("scan.color") }
        set { draft.look = newValue }
    }

    /// The name as it's typed.
    var name: String {
        get { draft.name ?? (pattern.isEmpty ? "" : ScanDraft.name(nil, pattern: pattern, made: scan.made)) }
        set { draft.name = newValue }
    }
    /// What it's called when no name is typed.
    var usualName: String { ScanDraft.name("", pattern: "", made: scan.made) }
    private var pattern: String { session.option("scan.name") }

    var place: ScanDraft.Place {
        get { known(draft.place ?? scan.folder.map(ScanDraft.Place.folder) ?? usualPlace) }
        set { draft.place = newValue }
    }
    private var usualPlace: ScanDraft.Place { ScanDraft.place(folder: session.option("scan.folder"), isFiled: session.option("scan.review")) }
    /// The ones to choose from without going through the NAS's folders.
    var places: [ScanDraft.Place] { [scan.folder.map(ScanDraft.Place.folder), usualPlace, .inbox, place].compactMap(\.self).map(known).uniqued() }

    /// The inbox is a folder too, and may have been come upon as one.
    private func known(_ place: ScanDraft.Place) -> ScanDraft.Place { place == .folder(folder(.inbox)) ? .inbox : place }

    func folder(_ place: ScanDraft.Place) -> String {
        switch place {
        case .inbox: session.config?.inbox ?? "Scans"
        case .folder(let folder): folder
        }
    }

    // ------------------------------------------------------------ its pages

    /// As many as the NAS puts in one PDF.
    static let most = 60

    /// Takes in what the camera found.
    func take(_ taken: VNDocumentCameraScan) async throws {
        try await take(taken.pageCount) { taken.imageOfPage(at: $0) }
    }

    /// One page at a time: twenty of them at once are more than the app may hold. One that can't be kept
    /// doesn't take the others with it.
    func take(_ count: Int, picture: (Int) -> UIImage) async throws {
        let hold = Hold(), before = pages.count
        isTaking = true
        defer {
            isTaking = false
            hold.end()
        }
        var trouble: Error?
        for number in 0..<count {
            let page = ScanDraft.Page(isCutOut: true), picture = picture(number)
            do {
                try await put(page) { file in
                    guard let jpeg = picture.jpegData(compressionQuality: 0.9) else { throw ScanPicture.Unreadable() }
                    try jpeg.write(to: file)
                    return page
                }
                // The first of the new ones is where looking them over begins
                if pages.count == before + 1 { at = page.id }
            } catch {
                trouble = trouble ?? error
            }
        }
        if let trouble { throw trouble }
    }

    /// Takes in photos of pages, and looks for the paper in each, unless this account wants its photos whole.
    func take(_ photos: [PhotosPickerItem]) async throws {
        let hold = Hold(), findsEdges: Bool = session.option("scan.enhance"), before = pages.count
        reading += photos.count
        defer { hold.end() }
        var trouble: Error?
        for photo in photos where !isOver {
            do {
                guard let copy = try? await photo.loadTransferable(type: PickedPhoto.self) else { throw ScanPicture.Unreadable() }
                defer { try? FileManager.default.removeItem(at: copy.url.deletingLastPathComponent()) }
                let page = try await take(photo: copy.url, findingEdges: findsEdges)
                if pages.count == before + 1 { at = page }
            } catch {
                trouble = trouble ?? error
            }
            reading -= 1
        }
        if let trouble, !isOver { throw trouble }
    }

    /// Answers which page it became.
    @discardableResult
    func take(photo: URL, findingEdges: Bool) async throws -> UUID {
        let page = ScanDraft.Page()
        try await put(page) { file in
            try ScanPicture.keep(photo, at: file)
            guard findingEdges else { return page }
            var page = page
            if let edges = ScanPicture.edges(in: file) { page.corners = edges } else { page.isLost = true }
            return page
        }
        return page.id
    }

    /// Puts a page's picture where it's kept, and then the page behind the others.
    private func put(_ page: ScanDraft.Page, _ write: @escaping @Sendable (URL) throws -> ScanDraft.Page) async throws {
        let file = scans.picture(page.id, of: scan.id)
        if pages.isEmpty { try scans.keep(scan) }
        do {
            let page = try await Task.detached(priority: .userInitiated) { try write(file) }.value
            if isOver { throw CancellationError() }
            draft.pages.append(page)
        } catch {
            if pages.isEmpty { scans.remove(scan) } else { try? FileManager.default.removeItem(at: file) }
            throw error
        }
    }

    func show(_ page: ScanDraft.Page) { at = page.id }

    private func change(_ page: ScanDraft.Page, _ how: (inout ScanDraft.Page) -> Void) {
        guard let index = pages.firstIndex(where: { $0.id == page.id }) else { return }
        how(&draft.pages[index])
    }

    /// A quarter clockwise.
    func turn(_ page: ScanDraft.Page) { change(page) { $0.turned = ($0.turned + 90) % 360 } }

    /// The paper is between these corners.
    func cut(_ page: ScanDraft.Page, _ corners: [CGPoint]) {
        change(page) { ($0.corners, $0.isLost) = (corners, false) }
    }

    /// The next one comes in its place, else the one before.
    func remove(_ page: ScanDraft.Page) {
        guard let index = pages.firstIndex(where: { $0.id == page.id }) else { return }
        var left = pages
        left.remove(at: index)
        at = left.isEmpty ? nil : left[min(index, left.count - 1)].id
        draft.pages = left
        try? FileManager.default.removeItem(at: scans.picture(page.id, of: scan.id))
    }

    // ------------------------------------------------------------ looking at them

    /// A page as it will be in the PDF. Its longer side is at most `side` pixels.
    func picture(of page: ScanDraft.Page, look: ScanLook, side: Int) async -> UIImage? {
        let picture = await draw("\(page) \(look) \(side)") { [file = scans.picture(page.id, of: scan.id)] in
            try? ScanPicture.page(file, corners: page.corners, turned: page.turned, look: look, side: side)
        }
        if side == Self.small { glimpses[page.id] = picture }
        return picture
    }

    /// How big a page is among the others, in pixels.
    static let small = 240

    /// A page as it was drawn among the others, for the moment until it's drawn large.
    func glimpse(of page: ScanDraft.Page) -> UIImage? { glimpses[page.id] }

    /// The photo a page is cut from, turned as the page is.
    func photo(of page: ScanDraft.Page, side: Int) async -> UIImage? {
        await draw("\(page.id) \(page.turned) \(side)") { [file = scans.picture(page.id, of: scan.id)] in
            try? ScanPicture.page(file, turned: page.turned, side: side)
        }
    }

    private func draw(_ what: String, _ work: @escaping @Sendable () -> CGImage?) async -> UIImage? {
        if let picture = drawn.object(forKey: what as NSString) { return picture }
        guard let picture = await Task.detached(priority: .userInitiated, operation: work).value.map({ UIImage(cgImage: $0) }) else { return nil }
        drawn.setObject(picture, forKey: what as NSString, cost: Int(picture.size.width * picture.size.height * 4))
        return picture
    }

    /// Looks for the paper once more. Nil when there's none to be found.
    func edges(of page: ScanDraft.Page) async -> [CGPoint]? {
        let file = scans.picture(page.id, of: scan.id)
        return await Task.detached(priority: .userInitiated) { ScanPicture.edges(in: file) }.value
    }

    /// A page as a picture of its own, to be looked at up close. It's kept with the scan, and goes with it.
    func closeUp(_ page: ScanDraft.Page) async -> URL? {
        let file = scans.picture(page.id, of: scan.id), look = look
        let there = file.deletingLastPathComponent().appendingPathComponent("Page \(number).jpg")
        return await Task.detached(priority: .userInitiated) { () -> URL? in
            guard let picture = try? ScanPicture.page(file, corners: page.corners, turned: page.turned, look: look),
                  (try? ScanPicture.write(picture, to: there, quality: 0.8)) != nil else { return nil }
            return there
        }.value
    }

    // ------------------------------------------------------------ what becomes of it

    /// It's on the screen: nothing has to remind of it meanwhile.
    func open() { uploads.opened(scan) }

    /// Makes the PDF, which then goes to the NAS by itself, now or when that's there. Answers whether it's on
    /// its way: a scan that was closed meanwhile, for later or for good, isn't sent after all.
    @discardableResult
    func save() async throws -> Bool {
        guard !isSaving, !isOver, !pages.isEmpty else { return false }
        isSaving = true
        let hold = Hold()
        defer {
            isSaving = false
            hold.end()
        }
        let pages = pages, look = look, scan = scan, scans = scans
        let made = try await Task.detached(priority: .userInitiated) {
            try DocumentScanner.Coordinator.pdf(of: pages.count, at: scan.made) { number in
                let page = pages[number]
                return UIImage(cgImage: try ScanPicture.page(scans.picture(page.id, of: scan.id), corners: page.corners, turned: page.turned, look: look))
            }
        }.value
        guard !isOver else {
            try? FileManager.default.removeItem(at: made.deletingLastPathComponent())
            return false
        }
        let named = made.deletingLastPathComponent().appendingPathComponent(ScanDraft.name(name, pattern: "", made: scan.made) + ".pdf")
        if named != made { try FileManager.default.moveItem(at: made, to: named) }
        // Its pages can go once its PDF is kept as they were
        let folder: String? = if case .folder(let folder) = place { folder } else { nil }
        if uploads.send(scan: named, to: folder, pages: pages.count, of: scan, with: session) { throwAway() }
        return true
    }

    /// Nobody wants it any more, or there's nothing left to want.
    func throwAway() {
        isOver = true
        scans.remove(scan)
        uploads.closed(scan, isLeft: false)
    }

    /// It's closed as it is, for another time.
    func leave() {
        isOver = true
        uploads.closed(scan, isLeft: !pages.isEmpty)
    }
}

extension ScanLook: OptionValue {}

/// A photo picked from the library, as a file in a folder of its own: by that `Leftovers` knows it, when the
/// app is ended before it's deleted.
private struct PickedPhoto: Transferable {
    var url: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .image) { received in
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let copy = dir.appendingPathComponent(received.file.lastPathComponent)
            try FileManager.default.copyItem(at: received.file, to: copy)
            return PickedPhoto(url: copy)
        }
    }
}
