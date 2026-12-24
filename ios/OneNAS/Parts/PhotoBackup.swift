import BackgroundTasks
import CryptoKit
import Network
import Photos
import SwiftUI

/// Copies the iPhone's photos to a folder on the NAS, as `<folder>/2026/2026-12/IMG_0001.HEIC`.
///
/// Uploads go through a background `URLSession`, so they carry on with the app closed; iOS starts
/// the app again as each one finishes and the next ones are lined up then. What has been sent is
/// remembered on the phone, and before sending anything the NAS's folder is looked at too, so a
/// reinstalled app doesn't send everything again.
///
/// Whether to back up, and where to, is one account's choice on one NAS. Somebody else who signs in
/// on this iPhone starts with it off: nobody's photos go where another sign-in happens to lead.
@MainActor @Observable
final class PhotoBackup {
    static let shared = PhotoBackup()
    nonisolated static let taskID = (Bundle.main.bundleIdentifier ?? "app.onenas.ios") + ".backup"

    enum Status: Equatable {
        case off
        case needsAccess
        case needsFolder
        case signedOut
        case checking
        case sending(left: Int)
        /// Lined up, and held back until the iPhone is on Wi-Fi.
        case waitingForWiFi(left: Int)
        case upToDate
        /// These couldn't be sent. All the others are there.
        case missed(Int, why: String)
        case stopped(String)
    }

    private(set) var status: Status = .off
    /// Sent since the library was last looked through.
    private(set) var sent = 0
    /// iOS lets the app see only the photos that were picked for it.
    private(set) var isLimited = false

    /// The account that's signed in, and its NAS (`Session.account`). Nil until the NAS has said.
    private(set) var who: String?
    private var choice = Choice()
    @ObservationIgnored private var choices = Choices()

    var isOn: Bool {
        get { choice.isOn }
        set { choice.isOn = newValue; changed() }
    }
    var folder: String {
        get { choice.folder }
        set { choice.folder = newValue; changed() }
    }
    var videos: Bool {
        get { choice.videos }
        set { choice.videos = newValue; changed() }
    }
    var mobileData: Bool {
        get { choice.mobileData }
        set { choice.mobileData = newValue; changed() }
    }

    /// Not sent yet, the next one first. Nil when the library is to be looked through (again).
    @ObservationIgnored private var pending: [String]?
    /// Their originals are in iCloud, and that waits for Wi-Fi.
    @ObservationIgnored private var held: [String] = []
    /// Couldn't be sent. They're tried again, after the others, at the next look through the library.
    @ObservationIgnored private var skipped: [String] = []
    @ObservationIgnored private var tries: [String: Int] = [:]
    /// What was said to the last one that couldn't be sent, and how many in a row the NAS didn't take.
    @ObservationIgnored private var why = ""
    @ObservationIgnored private var refused = 0
    @ObservationIgnored private var listings: [String: [String: Int64]] = [:]
    @ObservationIgnored private var made: Set<String> = []
    @ObservationIgnored private var asking = false
    @ObservationIgnored private var pumping = false
    @ObservationIgnored private var again = false
    @ObservationIgnored private let defaults = UserDefaults.standard
    @ObservationIgnored private let wire = BackupWire()
    @ObservationIgnored private lazy var session: URLSession = {
        let c = URLSessionConfiguration.background(withIdentifier: Self.taskID)
        c.sessionSendsLaunchEvents = true
        c.isDiscretionary = false
        c.httpCookieStorage = nil
        c.httpShouldSetCookies = false
        return URLSession(configuration: c, delegate: wire, delegateQueue: nil)
    }()
    /// On mobile data, or on somebody's hotspot.
    @ObservationIgnored private var costs = false
    @ObservationIgnored private let network = NWPathMonitor()
    /// The little while iOS lets the app run on after it was put away.
    @ObservationIgnored private var overtime = UIBackgroundTaskIdentifier.invalid
    /// One connection for all of it, for as long as the address and the sign-in stay the same.
    @ObservationIgnored private var line: OneNASClient?
    /// Asks now and then whether the NAS is back.
    @ObservationIgnored private var knocking: Task<Void, Never>?

    init() {
        // As it was left: iOS starts the app for this with no screen, and nobody asks the NAS who it is
        who = choices.who
        choice = who.map { choices[$0] } ?? Choice()
    }

    // ------------------------------------------------------------ whose, and what they chose

    /// Somebody has signed in, or out (nil). `token` tells an account that was given another name
    /// from another account.
    func belong(to account: String?, by token: String?) {
        let chosen = choices.belong(to: account, by: token)
        guard account != who else { return }
        who = account
        choice = chosen
        startOver()
        look()
    }

    /// The same NAS is at another address now: what's on its way goes to the old one.
    func moved() {
        startOver()
        look()
    }

    private func changed() {
        guard let who else { return }
        choices[who] = choice
        startOver()
        look()
    }

    /// Lets go of what's on its way and of what was known of the NAS's folders.
    private func startOver() {
        session.getAllTasks { $0.forEach { $0.cancel() } }
        (sent, status, skipped, why) = (0, .off, [], "")
    }

    /// Turns it on, and asks for the photo library the first time. When that's refused it stays on
    /// all the same, so that its row can say what it needs. Returns whether the photos may be read.
    @discardableResult
    func turnOn() async -> Bool {
        asking = true
        isOn = true
        let access = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        asking = false
        look()
        return access == .authorized || access == .limited
    }

    /// iOS asks for the library only once: after that it's a matter for the Settings app.
    var canAsk: Bool { PHPhotoLibrary.authorizationStatus(for: .readWrite) == .notDetermined }

    // ------------------------------------------------------------ what's been sent

    /// The list of what's been sent to the folder. It goes by the app's own ID for the NAS, so it
    /// still holds when that NAS is reached at another address.
    private var list: String? { who.map { Self.listName(nas: Self.nas(of: $0), folder: folder) } }
    @ObservationIgnored private var doneList: String?
    @ObservationIgnored private var done: Set<String> = []

    private static var shelf: URL? {
        try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
    }

    private func loadDone() {
        guard let list, list != doneList, let shelf = Self.shelf else { return }
        let file = shelf.appendingPathComponent(list)
        // Earlier versions named it by the address, and began a new one at every new address
        if let host = defaults.string(forKey: Session.addressKey).flatMap(URL.init(string:))?.host, !FileManager.default.fileExists(atPath: file.path) {
            try? FileManager.default.moveItem(at: shelf.appendingPathComponent(Self.oldListName(host: host, folder: folder)), to: file)
        }
        doneList = list
        done = Set(((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init))
    }

    private func markDone(_ id: String, on list: String?) {
        guard let list, let file = Self.shelf?.appendingPathComponent(list) else { return }
        if list == doneList, !done.insert(id).inserted { return }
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
        wire.onFinished.value = { [weak self] what, outcome in
            Task { @MainActor in self?.finished(what, outcome) }
        }
        _ = session
        if network.pathUpdateHandler == nil {
            network.pathUpdateHandler = { @Sendable [weak self] path in
                let costs = path.isExpensive
                Task { @MainActor in self?.nowOn(costly: costs) }
            }
            network.start(queue: .global(qos: .utility))
        }
        if isOn { run() }
    }

    private func nowOn(costly: Bool) {
        guard costly != costs else { return }
        costs = costly
        if isOn { run() }
    }

    /// Looks through the library for what isn't on the NAS yet, and sends it: each time the app is
    /// opened, each night, and when something else was chosen.
    func look() {
        if !isBusy { sent = 0 }
        pending = nil
        run()
    }

    /// Lines up the next ones.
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

    /// Something is being looked for or sent right now.
    private var isBusy: Bool {
        if pumping { return true }
        return switch status {
        case .checking, .sending: true
        default: false
        }
    }

    /// Who the photos are sent for, and where to. When any of it changes, what was begun is over.
    private struct Aim: Equatable {
        var who: String
        var base: URL
        var token: String
        var choice: Choice
    }

    /// The app's own sign-in is read where `Session` keeps it: this also runs when iOS starts the
    /// app in the background with no screen.
    private var aim: Aim? {
        guard let who, isOn, let text = defaults.string(forKey: Session.addressKey), let base = URL(string: text),
              let token = Keychain().get(Session.tokenKey) else { return nil }
        return Aim(who: who, base: base, token: token, choice: choice)
    }

    /// Whether it's still for the same account, NAS and folder. If not, it's begun again for the new ones.
    private func stands(_ mine: Aim) -> Bool {
        if aim == mine { return true }
        again = true
        return false
    }

    private func pump() async {
        guard isOn else { return status = .off }
        let access = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        isLimited = access == .limited
        guard access == .authorized || access == .limited else { return status = asking ? .checking : .needsAccess }
        guard !folder.isEmpty else { return status = .needsFolder }
        guard let mine = aim else { return status = .signedOut }
        let client = connection(for: mine)
        if pending == nil { status = .checking }
        // Away from home something else may be at the NAS's address: the sign-in is only for a OneNAS
        let there = (try? await Session.within(8) { try await client.health() }) != nil
        guard stands(mine) else { return }
        guard there else { return wait(for: mine, with: client, "Your OneNAS isn't answering.") }
        loadDone()

        if pending == nil {
            // Those that couldn't be sent before go last, so they don't hold up the rest every time
            let last = Set(skipped)
            (skipped, held, tries, refused, listings, made) = ([], [], [:], 0, [:], [])
            Self.sweep(except: await session.allTasks.compactMap { $0.taskDescription.flatMap(Ticket.init) })
            let missing = await Self.library(videos: mine.choice.videos, without: done)
            guard stands(mine) else { return }
            pending = missing.filter { !last.contains($0) } + missing.filter(last.contains)
        }
        if !costs, !held.isEmpty {
            pending = held + (pending ?? [])
            held = []
        }
        // One refusal can be about one photo. This many in a row are about the NAS.
        guard refused < 3 else { return status = .stopped(why) }

        let tasks = await session.allTasks
        guard stands(mine) else { return }
        let tickets = tasks.compactMap { $0.taskDescription.flatMap(Ticket.init) }
        let busy = Set(tickets.map(\.asset))
        pending?.removeAll { busy.contains($0) }
        var flying = tasks.filter { $0.state == .running || $0.state == .suspended }.count
        var bytes = tickets.reduce(0) { $0 + $1.size }

        while Self.isRoom(flying, bytes: bytes, putAway: UIApplication.shared.applicationState == .background), let next = pending?.first {
            pending?.removeFirst()
            guard !done.contains(next) else { continue }        // heard of only now
            do {
                if let size = try await start(next, for: mine, with: client) { (flying, bytes) = (flying + 1, bytes + size) }
            } catch is CancellationError {
                return
            } catch APIError.notSignedIn {
                pending = nil
                return status = .signedOut
            } catch APIError.unreachable(let words) {
                pending?.insert(next, at: 0)
                return wait(for: mine, with: client, words)
            } catch APIError.notAllowed {
                // An account that may only look: one refusal is the answer for every photo
                pending?.insert(next, at: 0)
                return status = .stopped("This account can't add files to the NAS.")
            } catch let e as PHPhotosError where e.code == .networkAccessRequired {
                held.append(next)
            } catch let e as APIError {
                turnedDown(next, e.localizedDescription)
                if refused >= 3 { return status = .stopped(why) }
            } catch let e as CocoaError where e.code == .fileWriteOutOfSpace {
                pending?.insert(next, at: 0)
                return status = .stopped("This iPhone has no room left for the copy that's sent.")
            } catch {
                skipped.append(next)
                why = "This iPhone couldn't read it from the library, or fetch it from iCloud."
            }
            guard stands(mine) else { return }
        }
        let left = (pending?.count ?? 0) + held.count + flying
        status = if left > 0 { costs && !mine.choice.mobileData ? .waitingForWiFi(left: left) : .sending(left: left) }
            else if skipped.isEmpty { .upToDate }
            else { .missed(skipped.count, why: why) }
    }

    private func connection(for mine: Aim) -> OneNASClient {
        if let line, line.base == mine.base, line.token == mine.token { return line }
        let new = OneNASClient(base: mine.base, token: mine.token)
        line = new
        return new
    }

    /// The NAS isn't answering. While the app is open it's asked now and then, as the pages do, and
    /// the backup goes on by itself when it's back.
    private func wait(for mine: Aim, with client: OneNASClient, _ words: String) {
        status = .stopped(words)
        knocking?.cancel()
        knocking = Task {
            while UIApplication.shared.applicationState != .background {
                try? await Task.sleep(for: .seconds(10))
                guard !Task.isCancelled, case .stopped = status, aim == mine else { return }
                if (try? await Session.within(8) { try await client.health() }) != nil, !Task.isCancelled { return run() }
            }
        }
    }

    /// The NAS didn't take one. It's tried once more, after the others.
    private func turnedDown(_ id: String, _ words: String) {
        why = words
        refused += 1
        tries[id, default: 0] += 1
        if tries[id] == 1 { pending?.append(id) } else { skipped.append(id) }
    }

    /// Every photo in the library that isn't on the list, the newest first. Not on the main actor:
    /// there can be tens of thousands.
    private nonisolated static func library(videos: Bool, without done: Set<String>) async -> [String] {
        let options = PHFetchOptions()
        options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
        if !videos { options.predicate = NSPredicate(format: "mediaType == %d", PHAssetMediaType.image.rawValue) }
        var ids: [String] = []
        PHAsset.fetchAssets(with: options).enumerateObjects { asset, _, _ in
            if asset.mediaType == .image || asset.mediaType == .video, !done.contains(asset.localIdentifier) { ids.append(asset.localIdentifier) }
        }
        return ids
    }

    /// Two at a time while the app is open. More are lined up while it's put away, because iOS lets
    /// it run only now and then; but each is a copy on this iPhone until it's sent, and a few videos
    /// are gigabytes.
    nonisolated static func isRoom(_ flying: Int, bytes: Int64, putAway: Bool) -> Bool {
        flying < 2 || (putAway && flying < 20 && bytes < 300_000_000)
    }

    /// Lines one photo up for sending, and answers how big it is. Nil when there's nothing to send.
    private func start(_ id: String, for mine: Aim, with client: OneNASClient) async throws -> Int64? {
        // Deleted from the phone since, or not one of those iOS lets the app see
        guard let asset = PHAsset.fetchAssets(withLocalIdentifiers: [id], options: nil).firstObject else { return nil }
        let resources = PHAssetResource.assetResources(for: asset)
        let wanted: [PHAssetResourceType] = asset.mediaType == .video ? [.video, .fullSizeVideo] : [.photo, .fullSizePhoto]
        guard let resource = wanted.lazy.compactMap({ t in resources.first { $0.type == t } }).first ?? resources.first else {
            throw CocoaError(.fileNoSuchFile)
        }
        let name = Self.nameOnNAS(resource.originalFilename)
        let to = Self.month(of: asset.creationDate ?? .now, in: mine.choice.folder)
        let list = Self.listName(nas: Self.nas(of: mine.who), folder: mine.choice.folder)

        if listings[to] == nil {
            let there = try await client.browse(to)
            listings[to] = Dictionary(there.files.map { ($0.name, $0.size ?? -1) }, uniquingKeysWith: { a, _ in a })
        }

        try FileManager.default.createDirectory(at: Self.copies, withIntermediateDirectories: true)
        let file = Self.copies.appendingPathComponent(UUID().uuidString)
        var isSent = false
        defer { if !isSent { try? FileManager.default.removeItem(at: file) } }      // nothing will send it: don't leave the copy behind
        let options = PHAssetResourceRequestOptions()
        options.isNetworkAccessAllowed = mine.choice.mobileData || !costs       // a photo kept in iCloud is fetched first
        try await PHAssetResourceManager.default().writeData(for: resource, toFile: file, options: options)
        let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0

        if Self.has(listings[to] ?? [:], name, size) {
            markDone(id, on: list)
            return nil
        }
        if !made.contains(to) {
            try await client.ensureFolder(to)
            made.insert(to)
        }
        guard stands(mine) else { throw CancellationError() }
        var req = client.uploadRequest(name: name, to: to)
        req.allowsCellularAccess = mine.choice.mobileData
        req.allowsExpensiveNetworkAccess = mine.choice.mobileData
        let task = session.uploadTask(with: req, fromFile: file)
        task.taskDescription = Ticket(asset: id, file: file.lastPathComponent, folder: to, name: name, size: size, list: list).text
        task.resume()
        isSent = true
        return size
    }

    private func finished(_ what: String, _ outcome: BackupWire.Outcome) {
        guard let ticket = Ticket(what) else { return }
        try? FileManager.default.removeItem(at: Self.copies.appendingPathComponent((ticket.file as NSString).lastPathComponent))
        loadDone()
        // One lined up by an earlier version doesn't say which list: it had only the one
        let on = ticket.list ?? list
        switch outcome {
        case .sent(let bytes) where bytes != ticket.size:
            turnedDown(ticket.asset, "It didn't arrive whole.")
        case .sent:
            markDone(ticket.asset, on: on)
            guard on == list else { break }
            listings[ticket.folder]?[ticket.name] = ticket.size
            tries[ticket.asset] = nil
            (sent, refused) = (sent + 1, 0)
        case _ where on != list:
            break                       // somebody else's: it isn't sent for whoever is signed in now
        case .cancelled:
            pending = nil               // by `startOver`, or by iOS when the app was swiped away
        case .refused(.notSignedIn):
            // The session ended, or it's a new one since the password was changed. The next question
            // to the NAS tells which.
            (pending, listings) = (nil, [:])
        case .refused(.notAllowed):
            (why, refused) = ("This account can't add files to the NAS.", 3)
            pending?.insert(ticket.asset, at: 0)
        case .refused(.server(status: 413, let words)):
            skipped.append(ticket.asset)
            why = words
        case .refused(let e):
            // The month's folder may have been moved or renamed on the NAS meanwhile: it's made again
            made.remove(ticket.folder)
            listings[ticket.folder] = nil
            turnedDown(ticket.asset, e.localizedDescription)
        case .lost(let words):
            turnedDown(ticket.asset, words)
        }
        run()
    }

    // ------------------------------------------------------------ in the background

    /// iOS hands this over when it starts the app for finished uploads; calling it says "all heard".
    func backgroundEvents(_ done: @escaping @Sendable () -> Void) {
        wire.onAllHeard.value = { [weak self] in
            Task { @MainActor in
                await self?.linedUp(within: 20)
                done()
            }
        }
        wake()
    }

    /// The app is put away. iOS lets it run for a little while yet: long enough to line up a good few,
    /// which then go with the app closed.
    func putAway() {
        Self.scheduleNudge()
        guard isOn, isBusy, overtime == .invalid else { return }
        overtime = UIApplication.shared.beginBackgroundTask(withName: "photo backup") { [weak self] in self?.timeIsUp() }
        run()
        Task {
            await linedUp(within: 25)
            timeIsUp()
        }
    }

    private func timeIsUp() {
        guard overtime != .invalid else { return }
        UIApplication.shared.endBackgroundTask(overtime)
        overtime = .invalid
    }

    /// Waits until the next ones are lined up, but no longer than that.
    private func linedUp(within seconds: Double) async {
        let end = ContinuousClock.now + .seconds(seconds)
        while pumping, .now < end { try? await Task.sleep(for: .milliseconds(200)) }
    }

    /// A nightly nudge from iOS (charging, on Wi-Fi) to look for new photos. Heard on the main queue:
    /// this belongs to the main actor, and Swift ends an app that calls it from anywhere else.
    static func registerNudge() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: taskID, using: .main) { task in shared.nudged(by: task) }
    }

    private func nudged(by task: BGTask) {
        Self.scheduleNudge()
        wake()
        look()
        nonisolated(unsafe) let task = task
        // For as long as iOS allows: as the ones before them arrive, the next are lined up
        let work = Task {
            while isBusy, !Task.isCancelled { try? await Task.sleep(for: .seconds(1)) }
            task.setTaskCompleted(success: !Task.isCancelled)
        }
        task.expirationHandler = { @Sendable in work.cancel() }
    }

    static func scheduleNudge() {
        guard shared.isOn else { return }
        let r = BGProcessingTaskRequest(identifier: taskID)
        r.requiresNetworkConnectivity = true
        r.earliestBeginDate = Date(timeIntervalSinceNow: 4 * 3600)
        try? BGTaskScheduler.shared.submit(r)
    }

    var words: String {
        switch status {
        case .off: "Off"
        case .needsAccess: "OneNAS isn't allowed to see your photos."
        case .needsFolder: "Choose a folder on the NAS first."
        case .signedOut: "Waiting for you to sign in again."
        case .checking: "Looking for new photos…"
        case .sending(let left): left == 1 ? "Sending 1 photo…" : "Sending \(left.formatted()) photos…"
        case .waitingForWiFi(let left): left == 1 ? "1 photo is waiting for Wi-Fi." : "\(left.formatted()) photos are waiting for Wi-Fi."
        case .upToDate:
            (isLimited ? "Up to date with the photos you've picked for OneNAS." : "Up to date.") + (sent > 0 ? " Sent \(sent.formatted()) just now." : "")
        case .missed(let n, let why):
            (n == 1 ? "1 photo couldn't be sent. " : "\(n.formatted()) photos couldn't be sent. ") + why + (why.last.map { ".!?".contains($0) } == true ? "" : ".")
        case .stopped(let why): "Waiting: \(why)"
        }
    }
}

// ---------------------------------------------------------------- what's kept, and how things are named

extension PhotoBackup {
    /// What an account has chosen for its backup.
    struct Choice: Codable, Equatable {
        var isOn = false
        var folder = ""
        var videos = true
        var mobileData = false
    }

    /// Every account's choice, as it's kept on this iPhone, and which of them is signed in.
    struct Choices {
        var defaults = UserDefaults.standard
        private static let key = "backup.choices", whoKey = "backup.who", signInKey = "backup.signIn"
        /// Where earlier versions kept the one choice there was for the whole app.
        private static let old = ["backup.on", "backup.folder", "backup.videos", "backup.cellular"]

        init(defaults: UserDefaults = .standard) { self.defaults = defaults }

        var who: String? { defaults.string(forKey: Self.whoKey) }

        private var all: [String: Choice] {
            get { defaults.data(forKey: Self.key).flatMap { try? JSONDecoder().decode([String: Choice].self, from: $0) } ?? [:] }
            nonmutating set { defaults.set(try? JSONEncoder().encode(newValue), forKey: Self.key) }
        }

        subscript(account: String) -> Choice {
            get { all[account] ?? Choice() }
            nonmutating set { all[account] = newValue }
        }

        /// Somebody has signed in, or out (nil). Answers what they've chosen.
        func belong(to account: String?, by token: String?) -> Choice {
            let mark = token.map(Offline.mark), before = (who: who, mark: defaults.string(forKey: Self.signInKey))
            defaults.set(account, forKey: Self.whoKey)
            defaults.set(account == nil ? nil : mark, forKey: Self.signInKey)
            guard let account else { return Choice() }
            if let was = before.who, was != account, mark != nil, mark == before.mark {
                // The same sign-in under another name: the owner has renamed the account
                var every = all
                every[account] = every.removeValue(forKey: was)
                all = every
            } else if defaults.object(forKey: Self.old[0]) != nil {
                // It was the app's, and nobody's in particular: it goes to the first to be signed in
                if all[account] == nil {
                    self[account] = Choice(isOn: defaults.bool(forKey: Self.old[0]), folder: defaults.string(forKey: Self.old[1]) ?? "",
                                           videos: defaults.object(forKey: Self.old[2]) as? Bool ?? true, mobileData: defaults.bool(forKey: Self.old[3]))
                }
                Self.old.forEach(defaults.removeObject)
            }
            return self[account]
        }
    }

    /// What an upload carries with it, so it can be finished off by an app that was started again.
    struct Ticket: Codable, Equatable {
        /// The photo, and the copy of it that's being sent.
        var asset, file: String
        var folder, name: String
        var size: Int64
        /// The list it goes on once it's there. Earlier versions didn't say.
        var list: String?

        var text: String { (try? JSONEncoder().encode(self)).map { String(decoding: $0, as: UTF8.self) } ?? "" }
    }

    /// The NAS an account is on: the first part of its name (`Session.account`).
    nonisolated static func nas(of account: String) -> String { String(account.prefix { $0 != " " }) }

    /// The list of what's been sent to a folder on a NAS, one photo a line.
    nonisolated static func listName(nas: String, folder: String) -> String {
        "backup-" + SHA256.hash(data: Data("\(nas)|\(folder)".utf8)).prefix(12).map { String(format: "%02x", $0) }.joined() + ".txt"
    }

    nonisolated static func oldListName(host: String, folder: String) -> String {
        "backup-" + "\(host)|\(folder)".unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? String($0) : "_" }.joined() + ".txt"
    }

    /// Where a photo goes: `<folder>/2026/2026-12`, by the calendar the NAS's folders are named in,
    /// whatever calendar the iPhone shows.
    nonisolated static func month(of date: Date, in folder: String) -> String {
        let day = Dates.dayText(date)
        return "\(folder)/\(day.prefix(4))/\(day.prefix(7))"
    }

    /// The photo's own name, less what the NAS doesn't take in one. A picture saved from another app
    /// can be called anything.
    nonisolated static func nameOnNAS(_ name: String) -> String {
        let plain = String(name.map { "\\/:*?\"<>|\n\r".contains($0) ? "-" : $0 }).trimmingCharacters(in: .whitespaces)
        let ending = (plain as NSString).pathExtension, stem = (plain as NSString).deletingPathExtension
        let room = 180 - ending.count
        if stem.isEmpty || plain.hasPrefix(".") { return "Photo" + (ending.isEmpty ? "" : ".\(ending)") }
        return stem.count <= room ? plain : String(stem.prefix(max(1, room))) + (ending.isEmpty ? "" : ".\(ending)")
    }

    /// Whether a folder on the NAS has this file: under its own name, or as the "IMG_0001 (2).HEIC"
    /// the NAS made of it because another photo had the name already.
    nonisolated static func has(_ listing: [String: Int64], _ name: String, _ size: Int64) -> Bool {
        if listing[name] == size { return true }
        let ending = (name as NSString).pathExtension, front = (name as NSString).deletingPathExtension + " (", back = ending.isEmpty ? ")" : ").\(ending)"
        return listing.contains { other, bytes in
            bytes == size && other.count > front.count + back.count && other.hasPrefix(front) && other.hasSuffix(back)
                && other.dropFirst(front.count).dropLast(back.count).allSatisfy { $0.isASCII && $0.isNumber }
        }
    }

    /// The copies being sent.
    nonisolated static var copies: URL { FileManager.default.temporaryDirectory.appendingPathComponent("backup", isDirectory: true) }

    /// Deletes the copies no upload carries: iOS stopped the app between making one and sending it.
    nonisolated static func sweep(except tickets: [Ticket]) {
        let wanted = Set(tickets.map { ($0.file as NSString).lastPathComponent })
        for file in (try? FileManager.default.contentsOfDirectory(atPath: copies.path)) ?? [] where !wanted.contains(file) {
            try? FileManager.default.removeItem(at: copies.appendingPathComponent(file))
        }
    }
}

extension PhotoBackup.Ticket {
    init?(_ text: String) {
        if let ticket = try? JSONDecoder().decode(Self.self, from: Data(text.utf8)) {
            self = ticket
            return
        }
        // One lined up by an earlier version
        let p = text.components(separatedBy: "\n")
        guard p.count == 5, let size = Int64(p[4]) else { return nil }
        self.init(asset: p[0], file: p[1], folder: p[2], name: p[3], size: size)
    }
}

/// Hears from the background session. Not on the main actor: iOS calls it on a queue of its own.
final class BackupWire: NSObject, URLSessionDataDelegate, Sendable {
    enum Outcome: Sendable, Equatable {
        /// The NAS has it, this many bytes of it.
        case sent(Int64)
        case cancelled
        /// The NAS said no, and why.
        case refused(APIError)
        /// It never got an answer.
        case lost(String)
    }

    /// What the NAS answers when it has put an upload where it goes.
    private struct Landed: Decodable { var bytes: Int64 }

    let onFinished = Locked<(@Sendable (String, Outcome) -> Void)?>(nil)
    let onAllHeard = Locked<(@Sendable () -> Void)?>(nil)
    /// What the NAS says to each upload, by the upload's number. Only this session's own queue is here.
    private let said = Locked<[Int: Data]>([:])

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard said.value[dataTask.taskIdentifier, default: Data()].count < 65_536 else { return }
        said.value[dataTask.taskIdentifier, default: Data()].append(data)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        let body = said.value.removeValue(forKey: task.taskIdentifier) ?? Data()
        guard let what = task.taskDescription else { return }
        onFinished.value?(what, Self.outcome(task.response as? HTTPURLResponse, body, error))
    }

    static func outcome(_ answer: HTTPURLResponse?, _ body: Data, _ error: Error?) -> Outcome {
        if let error { return (error as? URLError)?.code == .cancelled ? .cancelled : .lost(error.localizedDescription) }
        guard let answer else { return .lost("Your OneNAS didn't answer.") }
        do {
            try OneNASClient.check(answer, body)
            // It goes when iOS lets it, on whatever network the iPhone is on by then, and the sign-in
            // page of a hotel's Wi-Fi says "200" too
            return .sent(try (OneNASClient.decode(body) as Landed).bytes)
        } catch {
            return .refused(error as? APIError ?? .notOneNAS)
        }
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        let done = onAllHeard.value
        onAllHeard.value = nil
        done?()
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
