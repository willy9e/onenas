import BackgroundTasks
import Photos
import SwiftUI

/// Copies the iPhone's photos to a folder on the NAS, as `<folder>/2026/2026-12/IMG_0001.HEIC`.
///
/// Uploads go through a background `URLSession`, so they carry on with the app closed; iOS starts
/// the app again as each one finishes and the next ones are lined up then. What has been sent is
/// remembered on the phone, and before sending anything the NAS's folder is looked at too, so a
/// reinstalled app doesn't send everything again.
@MainActor @Observable
final class PhotoBackup {
    static let shared = PhotoBackup()
    static let taskID = (Bundle.main.bundleIdentifier ?? "app.onenas.ios") + ".backup"

    enum Status: Equatable {
        case off
        case needsAccess
        case needsFolder
        case signedOut
        case checking
        case sending(left: Int)
        case upToDate
        case stopped(String)
    }

    private(set) var status: Status = .off
    /// Sent since the app was opened.
    private(set) var sent = 0
    private(set) var failed = 0

    @ObservationIgnored private let defaults = UserDefaults.standard
    var isOn: Bool {
        get { access(keyPath: \.isOn); return defaults.bool(forKey: "backup.on") }
        set { withMutation(keyPath: \.isOn) { defaults.set(newValue, forKey: "backup.on") }; changed() }
    }
    var folder: String {
        get { access(keyPath: \.folder); return defaults.string(forKey: "backup.folder") ?? "" }
        set { withMutation(keyPath: \.folder) { defaults.set(newValue, forKey: "backup.folder") }; changed() }
    }
    var videos: Bool {
        get { access(keyPath: \.videos); return defaults.object(forKey: "backup.videos") as? Bool ?? true }
        set { withMutation(keyPath: \.videos) { defaults.set(newValue, forKey: "backup.videos") }; changed() }
    }
    var mobileData: Bool {
        get { access(keyPath: \.mobileData); return defaults.bool(forKey: "backup.cellular") }
        set { withMutation(keyPath: \.mobileData) { defaults.set(newValue, forKey: "backup.cellular") } }
    }

    @ObservationIgnored private var pending: [String]?
    @ObservationIgnored private var skipped: Set<String> = []
    @ObservationIgnored private var listings: [String: [String: Int64]] = [:]
    @ObservationIgnored private var made: Set<String> = []
    @ObservationIgnored private var pumping = false
    @ObservationIgnored private var again = false
    @ObservationIgnored private let wire = BackupWire()
    @ObservationIgnored private lazy var session: URLSession = {
        let c = URLSessionConfiguration.background(withIdentifier: Self.taskID)
        c.sessionSendsLaunchEvents = true
        c.isDiscretionary = false
        c.httpCookieStorage = nil
        c.httpShouldSetCookies = false
        return URLSession(configuration: c, delegate: wire, delegateQueue: nil)
    }()

    /// The app's own sign-in, read where `Session` keeps it: this also runs when iOS starts the app
    /// in the background with no screen.
    private var client: OneNASClient? {
        guard let text = defaults.string(forKey: Session.addressKey), let url = URL(string: text),
              let token = Keychain().get(Session.tokenKey) else { return nil }
        return OneNASClient(base: url, token: token)
    }

    // ------------------------------------------------------------ what's been sent

    private var doneFile: URL? {
        guard let host = defaults.string(forKey: Session.addressKey).flatMap(URL.init(string:))?.host,
              let dir = try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true) else { return nil }
        let safe = (host + "|" + folder).unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? String($0) : "_" }.joined()
        return dir.appendingPathComponent("backup-\(safe).txt")
    }
    @ObservationIgnored private var doneLoaded: URL?
    @ObservationIgnored private var done: Set<String> = []

    private func loadDone() {
        guard let file = doneFile, file != doneLoaded else { return }
        doneLoaded = file
        done = Set(((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init))
    }

    private func markDone(_ id: String) {
        guard done.insert(id).inserted, let file = doneFile else { return }
        let line = Data((id + "\n").utf8)
        if let h = try? FileHandle(forWritingTo: file) {
            _ = try? h.seekToEnd()
            try? h.write(contentsOf: line)
            try? h.close()
        } else {
            try? line.write(to: file)
        }
    }

    // ------------------------------------------------------------ running

    /// Call at launch, so uploads that finished while the app was closed are heard.
    func wake() {
        wire.onFinished.value = { [weak self] what, status, problem in
            Task { @MainActor in self?.finished(what, status: status, problem: problem) }
        }
        _ = session
        if isOn { run() }
    }

    private func changed() {
        pending = nil
        skipped = []
        listings = [:]
        if isOn { run() } else {
            session.getAllTasks { $0.forEach { $0.cancel() } }
            status = .off
        }
    }

    /// Asks for the photo library, the first time. Returns whether it may be read.
    func askForAccess() async -> Bool {
        let s = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        return s == .authorized || s == .limited
    }

    func run() {
        if pumping { again = true; return }
        pumping = true
        Task {
            repeat {
                again = false
                await pump()
            } while again
            pumping = false
        }
    }

    private func pump() async {
        guard isOn else { return status = .off }
        guard !folder.isEmpty else { return status = .needsFolder }
        let access = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        guard access == .authorized || access == .limited else { return status = .needsAccess }
        guard let client else { return status = .signedOut }
        // Away from home something else may be at the NAS's address: the sign-in is only for a OneNAS
        guard (try? await Session.within(8, { try await client.health() })) != nil else { return status = .stopped("Your OneNAS isn't answering.") }
        guard isOn else { return status = .off }
        loadDone()

        if pending == nil {
            status = .checking
            let options = PHFetchOptions()
            options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
            if !videos { options.predicate = NSPredicate(format: "mediaType == %d", PHAssetMediaType.image.rawValue) }
            let all = PHAsset.fetchAssets(with: options)
            var ids: [String] = []
            all.enumerateObjects { asset, _, _ in
                if asset.mediaType == .image || asset.mediaType == .video { ids.append(asset.localIdentifier) }
            }
            pending = ids.filter { !done.contains($0) && !skipped.contains($0) }
        }

        var flying = await session.allTasks.filter { $0.state == .running || $0.state == .suspended }
        let busy = Set(flying.compactMap { $0.taskDescription.flatMap(Ticket.init)?.asset })
        pending?.removeAll { busy.contains($0) }

        while flying.count < 2, let next = pending?.first {
            pending?.removeFirst()
            do {
                if let task = try await start(next, with: client) { flying.append(task) }
            } catch APIError.notSignedIn {
                pending = nil
                return status = .signedOut
            } catch APIError.unreachable(let words) {
                pending?.insert(next, at: 0)
                return status = .stopped(words)
            } catch APIError.notAllowed {
                // An account that may only look: one refusal is the answer for every photo
                pending?.insert(next, at: 0)
                return status = .stopped("This account can't add files to the NAS.")
            } catch {
                skipped.insert(next)
                failed += 1
            }
        }
        let left = (pending?.count ?? 0) + flying.count
        status = left > 0 ? .sending(left: left) : .upToDate
    }

    /// Lines one photo up for sending. Nil when the NAS has it already.
    private func start(_ id: String, with client: OneNASClient) async throws -> URLSessionTask? {
        guard let asset = PHAsset.fetchAssets(withLocalIdentifiers: [id], options: nil).firstObject else {
            markDone(id)        // deleted from the phone since
            return nil
        }
        let resources = PHAssetResource.assetResources(for: asset)
        let wanted: [PHAssetResourceType] = asset.mediaType == .video ? [.video, .fullSizeVideo] : [.photo, .fullSizePhoto]
        guard let resource = wanted.lazy.compactMap({ t in resources.first { $0.type == t } }).first ?? resources.first else {
            throw CocoaError(.fileNoSuchFile)
        }
        let name = resource.originalFilename
        let date = asset.creationDate ?? .now
        // By the calendar the NAS's folders are named in, whatever calendar the iPhone shows
        var gregorian = Calendar(identifier: .gregorian)
        gregorian.timeZone = .current
        let parts = gregorian.dateComponents([.year, .month], from: date)
        let year = String(format: "%04d", parts.year ?? 0)
        let month = "\(year)-" + String(format: "%02d", parts.month ?? 0)
        let to = "\(folder)/\(year)/\(month)"

        if listings[to] == nil {
            let there = try await client.browse(to)
            listings[to] = Dictionary(there.files.map { ($0.name, $0.size ?? -1) }, uniquingKeysWith: { a, _ in a })
        }

        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("backup", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let file = dir.appendingPathComponent(UUID().uuidString + "-" + name)
        let options = PHAssetResourceRequestOptions()
        options.isNetworkAccessAllowed = true      // a photo kept in iCloud is fetched first
        try await PHAssetResourceManager.default().writeData(for: resource, toFile: file, options: options)
        let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0

        if listings[to]?[name] == size {
            try? FileManager.default.removeItem(at: file)
            markDone(id)
            return nil
        }
        if !made.contains(to) {
            do {
                try await client.ensureFolder(to)
            } catch {
                try? FileManager.default.removeItem(at: file)       // nothing will send it: don't leave the copy behind
                throw error
            }
            made.insert(to)
        }
        var req = client.uploadRequest(name: name, to: to)
        req.allowsCellularAccess = mobileData
        req.allowsExpensiveNetworkAccess = mobileData
        let task = session.uploadTask(with: req, fromFile: file)
        task.taskDescription = Ticket(asset: id, file: file.path, folder: to, name: name, size: size).text
        task.resume()
        return task
    }

    private func finished(_ what: String, status code: Int, problem: String?) {
        guard let ticket = Ticket(what) else { return }
        try? FileManager.default.removeItem(atPath: ticket.file)
        switch code {
        case 200:
            loadDone()
            markDone(ticket.asset)
            listings[ticket.folder]?[ticket.name] = ticket.size
            sent += 1
        case 401:
            pending = nil
            status = .signedOut
            return
        case 0 where problem == "cancelled":
            return
        default:
            // Tried again the next time the app is opened
            skipped.insert(ticket.asset)
            failed += 1
        }
        run()
    }

    /// What an upload carries with it, so it can be finished off by an app that was started again.
    private struct Ticket {
        var asset, file, folder, name: String
        var size: Int64
        var text: String { [asset, file, folder, name, String(size)].joined(separator: "\n") }

        init(asset: String, file: String, folder: String, name: String, size: Int64) {
            (self.asset, self.file, self.folder, self.name, self.size) = (asset, file, folder, name, size)
        }

        init?(_ text: String) {
            let p = text.components(separatedBy: "\n")
            guard p.count == 5, let size = Int64(p[4]) else { return nil }
            self.init(asset: p[0], file: p[1], folder: p[2], name: p[3], size: size)
        }
    }

    // ------------------------------------------------------------ in the background

    /// iOS hands this over when it starts the app for finished uploads; calling it says "all heard".
    func backgroundEvents(_ done: @escaping @Sendable () -> Void) {
        wire.allHeard.value = done
        wake()
    }

    /// A nightly nudge from iOS (charging, on Wi-Fi) to look for new photos.
    static func registerNudge() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: taskID, using: nil) { task in
            Task { @MainActor in
                shared.wake()
                scheduleNudge()
                try? await Task.sleep(for: .seconds(20))      // long enough to line the next uploads up
                task.setTaskCompleted(success: true)
            }
        }
    }

    static func scheduleNudge() {
        guard UserDefaults.standard.bool(forKey: "backup.on") else { return }
        let r = BGProcessingTaskRequest(identifier: taskID)
        r.requiresNetworkConnectivity = true
        r.earliestBeginDate = Date(timeIntervalSinceNow: 4 * 3600)
        try? BGTaskScheduler.shared.submit(r)
    }

    var words: String {
        switch status {
        case .off: "Off"
        case .needsAccess: "OneNAS isn't allowed to see your photos. Allow it in the Settings app, under Privacy, Photos."
        case .needsFolder: "Choose a folder on the NAS first."
        case .signedOut: "Waiting for you to sign in again."
        case .checking: "Looking for new photos…"
        case .sending(let left): left == 1 ? "Sending 1 photo…" : "Sending \(left) photos…"
        case .upToDate: sent > 0 ? "Up to date. Sent \(sent) just now." : "Up to date."
        case .stopped(let why): "Waiting: \(why)"
        }
    }
}

/// Hears from the background session. Not on the main actor: iOS calls it on a queue of its own.
final class BackupWire: NSObject, URLSessionTaskDelegate, Sendable {
    let onFinished = Locked<(@Sendable (String, Int, String?) -> Void)?>(nil)
    let allHeard = Locked<(@Sendable () -> Void)?>(nil)

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let what = task.taskDescription else { return }
        let cancelled = (error as? URLError)?.code == .cancelled
        let code = error == nil ? (task.response as? HTTPURLResponse)?.statusCode ?? 0 : 0
        onFinished.value?(what, code, cancelled ? "cancelled" : error?.localizedDescription)
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        let done = allHeard.value
        allHeard.value = nil
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { done?() }     // after the next uploads are lined up
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        PhotoBackup.registerNudge()
        PhotoBackup.shared.wake()
        ExactWords.shared.begin()
        return true
    }

    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String, completionHandler: @escaping @Sendable () -> Void) {
        PhotoBackup.shared.backgroundEvents(completionHandler)
    }
}
