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
        /// Goes with every try, so that the NAS stores it once (`UploadKey`).
        var key = UploadKey.new()
        /// Nil is the NAS's inbox.
        var folder: String?
        var name: String
        /// What a photo is called until it's fetched, and its name known.
        static let unnamed = "a photo"
        /// Its folder is made when it isn't there: a scan can be meant for a new one. What was picked was for one
        /// that was open on the screen, so that has been moved, renamed or deleted since.
        var makesFolder = false
        /// It was on its way before. The NAS may have had all of it, and only its answer was lost.
        var again = false
        /// How often it was cut off on its way.
        var cuts = 0
        /// How big it is, where that's known before it's its turn: a photo isn't fetched yet.
        var size: Int64?
        /// The date a big file is known by on the NAS, the same at every try: a photo fetched again has another.
        var stamp: Int64?
        /// Somebody's wish that it isn't sent.
        var stop = UploadStop()

        var scan: Scans.Scan? { if case .scan(let scan) = source { scan } else { nil } }
        /// It isn't sent before somebody has said so.
        var asksFirst: Bool { scan?.asksFirst == true }
    }

    private(set) var total = 0
    private(set) var done = 0
    /// What couldn't be sent, and why. It stays until it's sent after all, or somebody has seen it.
    private(set) var failed: [(job: Job, why: String)] = [] { didSet { follow() } }
    /// The NAS isn't answering: what's left goes when it does.
    private(set) var waits = false { didSet { follow() } }
    /// What was picked and hadn't arrived when the app was closed or they left, until somebody has seen it. The older first.
    private(set) var lost: [Picked] = []
    /// As much of that as VoiceOver has read out.
    @ObservationIgnored private var lostSaid: [Picked] = []
    /// How far what's on its way is. Nil until something is.
    private(set) var pace: UploadPace?
    /// How many of this batch the NAS has, and their bytes.
    @ObservationIgnored private var arrived = (files: 0, bytes: Int64(0))
    /// Each one of the batch had its size known when it was added, so how far it is can be said of all of them.
    @ObservationIgnored private var isAllKnown = true
    /// Where something went that was meant for elsewhere, said for a few seconds.
    private(set) var saved: String?
    /// The last folder something landed in, and how many times: screens showing it reload when this changes.
    private(set) var landed: [String: Int] = [:]
    /// Scans that were begun and are neither saved nor thrown away, the oldest first.
    private(set) var unsaved: [Scans.Scan] = []
    /// Those that nobody wants to be reminded of just now. The menus for adding something lead back to them.
    private(set) var later: [Scans.Scan] = []

    /// The first one is the one being sent.
    private var queue: [Job] = [] { didSet { follow() } }
    private var work: Task<Void, Never>?
    /// Goes up when what's on its way is let go of: what still comes of it is nobody's now.
    @ObservationIgnored private var round = 0
    /// What hadn't left when the session ended, for when the same account signs in again.
    @ObservationIgnored private var left: (who: String, jobs: [Job])?
    /// The unsaved scan that's open: nothing has to remind of it, nor lead back to it.
    @ObservationIgnored private var aside: Set<UUID> = []
    @ObservationIgnored private let scans: Scans
    @ObservationIgnored private let defaults: UserDefaults
    /// Who is signed in, once the NAS has said.
    @ObservationIgnored private let who: () -> String?
    /// And with which sign-in (`Offline.mark`).
    @ObservationIgnored private var signIn: String?

    init(scans: Scans = Scans(), defaults: UserDefaults = .standard, who: @escaping () -> String? = { PhotoBackup.shared.who }) {
        (self.scans, self.defaults, self.who) = (scans, defaults, who)
    }

    var busy: Bool { work != nil }
    /// The file that's on its way.
    var sendingName: String { queue.first?.name ?? "" }
    /// The folder it's going into. Nil is the NAS's inbox.
    var sendingFolder: String? { queue.first?.folder }
    var summary: String? {
        if busy { return waits ? Self.waiting(queue.count, isKept: isKept) : Self.sending(done + 1, of: total, isKept: isKept) }
        if !failed.isEmpty {
            let rest = failed.filter { !$0.job.asksFirst }, unsure = failed.map(\.job).filter(\.asksFirst).map(\.name)
            return [unsure.isEmpty ? nil : Self.unsure(unsure), rest.last.map { Self.unsent(rest.map(\.job.name), $0.why) }].compactMap(\.self).joined(separator: " ")
        }
        return saved
    }

    /// Scans are kept until they're sent (`isKept`). What was picked is forgotten when the app is closed.
    nonisolated static func sending(_ n: Int, of total: Int, isKept: Bool) -> String {
        (total == 1 ? "Sending 1 file…" : "Sending \(min(n, total).formatted()) of \(total.formatted())…") + (isKept ? "" : " Keep the app open.")
    }

    nonisolated static func waiting(_ n: Int, isKept: Bool) -> String {
        "\(n.formatted()) \(n == 1 ? "file" : "files") will be sent when your Nasby answers again." + (isKept ? "" : " Keep the app open until then.")
    }

    nonisolated static func unsent(_ names: [String], _ why: String) -> String { "Couldn't send \(what(names)): \(why)" }

    /// Scans that may have been made for another NAS.
    nonisolated static func unsure(_ names: [String]) -> String {
        what(names) + (names.count == 1
            ? " hasn't been sent. It may be for another Nasby that was at this address before. “Try again” sends it to this one."
            : " haven't been sent. They may be for another Nasby that was at this address before. “Try again” sends them to this one.")
    }

    /// The names, when there are few and each has its own.
    private nonisolated static func what(_ names: [String]) -> String {
        names.count > 3 || Set(names).count < names.count ? "\(names.count.formatted()) files" : names.formatted(.list(type: .and))
    }

    /// The web's words for a scan the NAS has. From the inbox it goes on.
    nonisolated static func saved(_ pages: Int, at path: String, isInbox: Bool) -> String {
        "Saved \(Upkeep.count(pages, "page", "pages")) to \(path)" + (isInbox ? ". Nasby will make it searchable and suggest where it goes." : "")
    }

    nonisolated static func unsaved(_ scans: Int, pages: Int) -> String {
        scans == 1 ? "A scan of \(Upkeep.count(pages, "page", "pages")) isn't saved yet." : "\(scans.formatted()) scans aren't saved yet."
    }

    // ------------------------------------------------------------ what's to be sent

    func send(files: [URL], to folder: String?, with session: Session) {
        add(files.map { Job(source: .file($0), folder: folder, name: $0.lastPathComponent) }, with: session)
    }

    func send(photos: [PhotosPickerItem], to folder: String?, with session: Session) {
        add(photos.map { Job(source: .photo($0), folder: folder, name: Job.unnamed) }, with: session)
    }

    /// Answers whether it's kept until the NAS has it, whatever becomes of the app meanwhile. `draft` is what
    /// it was made from. That takes a while, and the session can end over it: then it isn't for whoever is
    /// signed in by now, and waits for the account that scanned it.
    @discardableResult
    func send(scan pdf: URL, to folder: String?, pages: Int? = nil, of draft: Scans.Scan? = nil, with session: Session) -> Bool {
        var scan = Scans.Scan(name: pdf.lastPathComponent, folder: folder, who: who(), signIn: session.client?.token.map(Offline.mark), pages: pages)
        let isTheirs = draft?.isOf(scan.who, signIn: scan.signIn) ?? true
        if !isTheirs { (scan.who, scan.signIn) = (draft?.who, draft?.signIn) }
        let isKept = (try? scans.keep(pdf, as: scan)) != nil
        if isTheirs { add([Job(source: isKept ? .scan(scan) : .file(pdf), folder: folder, name: scan.name, makesFolder: true)], with: session) }
        return isKept
    }

    /// Somebody is signed in, and it's known who: what they had left to send goes on.
    func belong(to who: String, by token: String, with session: Session) {
        let jobs = left?.who == who ? left?.jobs ?? [] : [], sign = Offline.mark(token)
        (left, signIn) = (nil, sign)
        // The same sign-in under another name: the owner has renamed the account. Nothing stays for whoever gets the old one
        for was in notes.filter({ $0.key != who && $0.value.signIn == sign }).keys {
            let note = notes.removeValue(forKey: was)
            notes[who] = notes[who] ?? note
        }
        // What's written down as on its way isn't any more: the app was closed, or somebody else was signed in
        lost = (jobs.isEmpty && picked.count == 0 ? notes[who]?.all : notes[who]?.lost) ?? []
        let here = Set((queue + failed.map(\.job)).compactMap(\.scan?.id))
        let kept = scans.all(of: who, signIn: sign).filter { !here.contains($0.id) }
            .map { Job(source: .scan($0), folder: $0.folder, name: $0.name, makesFolder: true, again: true) }
        let begun = scans.drafts(of: who, signIn: sign).filter { !aside.contains($0.id) }, putOff = Set(later.map(\.id))
        (unsaved, later) = (begun.filter { !putOff.contains($0.id) }, begun.filter { putOff.contains($0.id) })
        // Those stand with what couldn't be sent: what can be done about it is the same
        let unsure = kept.filter(\.asksFirst)
        failed += unsure.map { ($0, "") }
        add(jobs + kept.filter { !$0.asksFirst }, with: session)
        follow()
        // Nothing was tapped, so VoiceOver hears of it here, once the page that has just come is still. While others are on
        // their way it's said when they've gone
        guard work == nil, !unsure.isEmpty else { return }
        Task {
            try? await Task.sleep(for: .milliseconds(700))
            announce()
        }
    }

    private func add(_ jobs: [Job], with session: Session) {
        guard !jobs.isEmpty else { return }
        if work == nil { (total, done, saved, pace, arrived, isAllKnown) = (0, 0, nil, nil, (0, 0), true) }
        let jobs = jobs.map { job in
            var job = job
            job.size = size(of: job.source)
            job.stop = UploadStop()
            return job
        }
        total += jobs.count
        isAllKnown = isAllKnown && jobs.allSatisfy { $0.size != nil }
        queue += jobs
        guard work == nil else { return }
        let mine = round
        work = Task {
            while mine == round, let job = queue.first { await send(job, with: session, mine) }
            if mine == round { finish() }
        }
    }

    private func size(of source: Job.Source) -> Int64? {
        let file: URL
        switch source {
        case .file(let url): file = url
        case .scan(let scan): file = scans.file(scan)
        case .photo: return nil
        }
        let scoped = file.startAccessingSecurityScopedResource()
        defer { if scoped { file.stopAccessingSecurityScopedResource() } }
        return (try? file.resourceValues(forKeys: [.fileSizeKey]))?.fileSize.map(Int64.init)
    }

    /// For a scan that asks first it's the yes to that, which holds when the app is closed before it's sent.
    func tryAgain(with session: Session) {
        var jobs = failed.map(\.job)
        for (at, job) in jobs.enumerated() where job.asksFirst {
            guard var scan = job.scan else { continue }
            scan.asksFirst = nil
            try? scans.keep(scan)
            jobs[at].source = .scan(scan)
        }
        failed = []
        add(jobs, with: session)
    }

    // ------------------------------------------------------------ what was picked

    /// What was picked and the NAS doesn't have.
    private var picked: Picked { Picked(in: failed.map(\.job) + queue) }
    /// What's left to go is all kept here until the NAS has it.
    private var isKept: Bool { queue.allSatisfy { $0.scan != nil } }

    /// The same by account, as it's written down for the next time the app is opened.
    private struct Note: Codable {
        /// The sign-in the account had last: it's known by that when it has got another name.
        var signIn: String?
        /// On its way.
        var picked: Picked?
        /// From before that, as `lost` has it.
        var lost: [Picked]

        /// Whoever reads that something wasn't sent uploads it again: the same twice is said once.
        var all: [Picked] { lost + [picked].compactMap(\.self).filter { !lost.contains($0) } }
    }

    private var notes: [String: Note] {
        get { defaults.data(forKey: Self.notesKey).flatMap { try? JSONDecoder().decode([String: Note].self, from: $0) } ?? [:] }
        set { defaults.set(try? JSONEncoder().encode(newValue), forKey: Self.notesKey) }
    }
    private static let notesKey = "uploads.picked"

    /// What was picked is cut off when the iPhone locks, and forgotten when the app is closed. So the iPhone doesn't
    /// lock by itself while it's being sent, and what hasn't arrived is written down.
    private func follow() {
        Awake.stay(!waits && !isKept, for: "uploads")
        // After the session has ended (`left`) that stays as it is
        guard left == nil, let who = self.who() else { return }
        let picked = picked.count > 0 ? picked : nil
        notes[who] = picked == nil && lost.isEmpty ? nil : Note(signIn: signIn, picked: picked, lost: lost)
    }

    /// Every tab has a strip of its own with `lost`: the first that's in sight has it read out for all of them. It's read
    /// again only when it's another note. Answers whether it was.
    @discardableResult
    func sayLost() -> Bool {
        guard lost != lostSaid, let words = Self.words(lost) else { return false }
        lostSaid = lost
        AccessibilityNotification.Announcement(words).post()
        return true
    }

    func sawLost() {
        (lost, lostSaid) = ([], [])
        follow()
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
        if isLeft, scan.who == who() { unsaved.append(scan) }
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
    /// What becomes of them when they're kept for later.
    var keeping: String {
        failed.contains { $0.job.asksFirst } ? "What you keep stays on this \(ThisDevice.name) and comes up again the next time you open Nasby."
            : "What you keep is sent the next time you open Nasby."
    }

    /// What's said before somebody signs out: their scans wait for them here, and what they picked doesn't. Nil when the
    /// NAS has it all. The kept scans are counted where they're kept: until the NAS has answered, none is taken up here.
    func staying(of who: String?, by token: String?) -> String? {
        let sign = token.map(Offline.mark)
        let kept = who.map { scans.all(of: $0, signIn: sign) + scans.drafts(of: $0, signIn: sign) } ?? []
        let scans = Set((kept + (queue + failed.map(\.job)).compactMap(\.scan) + unsaved + later).map(\.id)).count
        let words = [Self.staying(scans), parting(of: who)].compactMap(\.self)
        return words.isEmpty ? nil : words.joined(separator: " ")
    }

    /// Only the part about what was picked. Who goes to another Nasby leaves that behind, too.
    func parting(of who: String?) -> String? {
        let note = who.flatMap { notes[$0] }
        return Self.words(picked.count > 0 ? note?.lost : note?.all, picked.count > 0 ? picked.parting : nil)
    }

    /// What never arrived, and what else there's to say of it. Nil when that's nothing.
    static func words(_ lost: [Picked]?, _ more: String? = nil) -> String? {
        let words = (lost ?? []).map(\.words) + [more].compactMap(\.self)
        return words.isEmpty ? nil : words.joined(separator: " ")
    }

    nonisolated static func staying(_ scans: Int) -> String? {
        switch scans {
        case 0: nil
        case 1: "A scan that isn't on the NAS yet stays on this \(ThisDevice.name) until you sign in again."
        default: "\(scans.formatted()) scans that aren't on the NAS yet stay on this \(ThisDevice.name) until you sign in again."
        }
    }

    /// Seen. The scans are kept, and tried again when the app is next opened, unless they aren't wanted.
    func dismissFailures(deletingScans: Bool = false) {
        if deletingScans { failed.compactMap(\.job.scan).forEach(scans.remove) }
        failed = []
        sayBriefly()
    }

    /// Stops what's on its way: the files that have arrived stay, and the rest aren't sent. A scan isn't anywhere
    /// else, so it stays with what couldn't be sent.
    func stopSending() {
        guard busy, !waits, !queue.isEmpty else { return }
        let rest = Array(queue.dropFirst())
        queue.removeSubrange(1...)
        rest.forEach(setAside)
        pace?.isStopping = true
        queue[0].stop.stop()
    }

    private func setAside(_ job: Job) {
        if job.scan != nil { failed.append((job, Self.stoppedWhy)) }
    }

    nonisolated static let stoppedWhy = "You stopped it."

    /// The web's words. `half` names a file whose half the NAS still has.
    nonisolated static func stopped(_ arrived: Int, of total: Int, half: String?) -> String {
        "Upload stopped: \(arrived.formatted()) of \(total.formatted()) \(total == 1 ? "file" : "files") uploaded."
            + (half.map { " What had arrived of \($0) couldn't be taken away just now; the NAS clears it within a week." } ?? "")
    }

    /// Doesn't wait for the NAS any longer.
    func stopWaiting() {
        let rest = queue
        letGo()
        failed += rest.map { ($0, "Your Nasby isn't answering.") }
    }

    /// The session ended: what hasn't left yet isn't sent as whoever signs in next. It waits for the
    /// account it's from, also while they go to type another address; a scan does so where it's kept.
    func stop() {
        var rest = queue
        if !rest.isEmpty { rest[0].again = true }           // it may just have arrived
        rest = (rest + failed.map(\.job)).filter { $0.scan == nil }
        if let who = who() { left = (who, rest) }
        letGo()
        (failed, saved, lost) = ([], nil, [])
        (unsaved, later, aside) = ([], [], [])
    }

    /// Signed out for good: they aren't waited for. The scans stay.
    func forget(_ who: String) {
        notes[who] = nil
        if left?.who == who { left = nil }
    }

    /// Whether something that was picked is written down for an account on this NAS.
    func hasNotes(on nas: String) -> Bool { notes.keys.contains { PhotoBackup.nas(of: $0) == nas } }

    /// Two of the app's IDs are one NAS's, as somebody has said (`Session.handOn`): what's written down for an account under
    /// the `other` one is that account's here.
    func handOn(from other: String, to nas: String) {
        var all = notes
        for (was, note) in all where PhotoBackup.nas(of: was) == other {
            let now = nas + was.dropFirst(other.count)
            all[was] = nil
            guard var mine = all[now] else {
                all[now] = note
                continue
            }
            mine.lost += note.all.filter { !mine.all.contains($0) }
            all[now] = mine
        }
        notes = all
    }

    private func letGo() {
        round += 1
        work?.cancel()
        (work, queue, waits, pace) = (nil, [], false, nil)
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
        let stop = job.stop
        do {
            let picked = try await Self.fetch(job.source, from: scans)
            defer { if picked.isCopy { try? FileManager.default.removeItem(at: picked.url.deletingLastPathComponent()) } }
            guard mine == round else { return }
            queue[0].name = picked.url.lastPathComponent
            queue[0].size = size(of: .file(picked.url))
            queue[0].stamp = queue[0].stamp ?? UploadPieces.stamp(of: picked.url)
            try await client.knock()
            if stop.isStopped { throw UploadStopped() }
            begin(queue[0])
            isOnItsWay = true
            let there = try await deliver(picked.url, for: queue[0], client, session) { [weak self] news in
                Task { @MainActor [weak self] in self?.hear(news, of: stop) }
            }
            // The NAS has it, whoever is signed in here by now
            if let scan = job.scan { scans.remove(scan) }
            guard mine == round else { return }
            landed[there.folder, default: 0] += 1
            saved = there.says ?? saved
            arrived = (arrived.files + 1, arrived.bytes + (queue.removeFirst().size ?? 0))
            done += 1
            // It had all gone when they stopped
            if stop.isStopped { saved = Self.stopped(arrived.files, of: total, half: nil) }
        } catch let stopped as UploadStopped {
            guard mine == round else { return }
            let job = queue.removeFirst()
            setAside(job)
            saved = Self.stopped(arrived.files, of: total, half: stopped.half ? job.name : nil)
        } catch {
            guard mine == round else { return }
            // Whatever was said, it may have arrived: that's looked at before it's sent once more
            if isOnItsWay { queue[0].again = true }
            switch error {
            case APIError.notSignedIn where session.client === client:
                session.ended(for: client)
            case APIError.unreachable, APIError.notNasby, APIError.notSignedIn:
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
        pace?.isStopping = false
        failed.append((job, why))
        done += 1
    }

    /// What's shown from now on is about this one: of all of them where each one's size is known, else of it alone.
    private func begin(_ job: Job) {
        var now = pace ?? UploadPace()
        now.total = isAllKnown ? arrived.bytes + queue.compactMap(\.size).reduce(0, +) : job.size ?? 0
        now.isStopping = false
        now.heard(sent: isAllKnown ? arrived.bytes : 0)
        pace = now
    }

    /// News of the file that's on its way. What still comes of an earlier one is nobody's.
    private func hear(_ news: UploadNews, of stop: UploadStop) {
        guard queue.first?.stop === stop else { return }
        pace?.heard(sent: (isAllKnown ? arrived.bytes : 0) + news.sent, moved: news.moved, waiting: news.waiting)
    }

    /// All of it has gone, or couldn't.
    private func finish() {
        (work, pace) = (nil, nil)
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

        static let notFetched = Trouble(errorDescription: "This \(ThisDevice.name) couldn't fetch it from your photos. If it's in iCloud, that needs an internet connection.")
        static let notAFile = Trouble(errorDescription: "Nasby can't keep this kind of file.")
        static let notWhole = Trouble(errorDescription: "It didn't arrive whole.")
        static let noFolder = Trouble(errorDescription: "That folder isn't there any more. It may have been moved or renamed.")
    }

    /// Puts it on the NAS. Answers which folder it's in, and in the NAS's words when that's another one
    /// than was meant.
    private func deliver(_ file: URL, for job: Job, _ client: NasbyClient, _ session: Session,
                         told: @escaping @Sendable (UploadNews) -> Void) async throws -> (folder: String, says: String?) {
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
        // A scan is kept here when the app is closed, and is the same file then
        let key = job.scan.map { UploadKey.of("scan", $0.id.uuidString) } ?? job.key
        func upload() async throws -> PathReply {
            try await client.upload(file: file, name: name, to: place, key: key, modified: job.stamp, stop: job.stop, told: told)
        }
        let sent: PathReply
        do {
            sent = try await upload()
        } catch APIError.server(status: 400, _) where job.folder != nil && job.makesFolder {
            // Most likely the folder isn't there yet: make it and try once more, also for the next scan. One at
            // the top is only made with the scan that goes into it, and that may have been cut off
            try await client.ensureFolder(place)
            do {
                sent = try await upload()
            } catch APIError.server(status: 400, _) where job.scan != nil {
                sent = try await client.save(scan: file, in: place)
            }
        } catch APIError.server(status: 400, "Upload into an existing folder") where job.folder != nil {
            // The NAS's words for a folder that isn't there. Its other reasons can stand as they are
            throw Trouble.noFolder
        } catch let refusal as APIError where job.folder == nil && refusal.isRefusal {
            guard let elsewhere = try await sendWithKey(file, name, client, session) else { throw refusal }
            return elsewhere
        }
        guard sent.bytes ?? size == size else { throw Trouble.notWhole }
        return (place, job.scan?.pages.map { Self.saved($0, at: sent.path, isInbox: place == session.config?.inbox) })
    }

    /// Whether a file on the NAS is this one to the last byte. Another one can have its name and size, and a
    /// scan is deleted here on the strength of this.
    private nonisolated static func isSame(_ item: Item, as file: URL, on client: NasbyClient) async throws -> Bool {
        let copy = try await client.download(client.fileURL(item.id), expecting: item.size)
        defer { try? FileManager.default.removeItem(at: copy) }
        return FileManager.default.contentsEqual(atPath: copy.path, andPath: file.path)
    }

    /// The NAS names its inbox also when that's switched off, and then there's no such folder. With this
    /// iPhone's key it goes where the share sheet sends to: the NAS makes that folder, and says which it
    /// is. Nil when there's no key to be had for whoever is signed in: with another's it would be filed as
    /// theirs.
    private func sendWithKey(_ file: URL, _ name: String, _ client: NasbyClient, _ session: Session) async throws -> (folder: String, says: String?)? {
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

#if os(iOS)
/// The bar, how much of how much, and how fast. It looks again every second: the speed changes also when nothing goes.
private struct UploadFigures: View {
    var pace: UploadPace

    var body: some View {
        VStack(spacing: 5) {
            Meter(share: pace.share, warns: false)
            TimelineView(.periodic(from: .now, by: 1)) { time in
                let amounts = Text(pace.amounts), words = Text(pace.words(at: time.date))
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 12) { amounts; Spacer(minLength: 0); words }
                    VStack(alignment: .leading) { amounts; words }.frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
        }
        .accessibilityElement(children: .combine)
    }
}
#endif

extension Uploads {
    /// What was picked and the NAS doesn't have, by number and name. The files themselves aren't kept.
    struct Picked: Codable, Equatable {
        var count = 0
        /// Of the first few. A photo has none until it's fetched.
        var names: [String] = []
        var arePhotos = true

        /// "Lease.pdf", "47 photos", "5 files (a.pdf, b.pdf, c.pdf, and 2 more)"
        private var what: String {
            let number = count == 1 ? Job.unnamed : "\(count.formatted()) \(arePhotos ? "photos" : "files")", more = count - names.count
            if names.isEmpty { return number }
            let list = (names + (more > 0 ? ["\(more.formatted()) more"] : [])).formatted(.list(type: .and))
            return count > 3 ? "\(number) (\(list))" : list
        }

        /// When they're back: the app was closed, or the session ended and somebody else was signed in. The last one may
        /// have arrived, and only the NAS's answer was lost.
        var words: String {
            "The app didn't finish sending \(what). " + (count == 1 ? "If it isn't on your NAS, upload it again." : "If they aren't on your NAS, upload them again.")
        }

        /// Before somebody signs out.
        var parting: String { "If you sign out, \(what) won't be sent." }
    }
}

extension Uploads.Picked {
    init(in jobs: [Uploads.Job]) {
        for job in jobs where job.scan == nil {
            count += 1
            if names.count < 3, job.name != Uploads.Job.unnamed { names.append(job.name) }
            if case .photo = job.source { continue }
            arePhotos = false
        }
    }
}

extension NasbyClient {
    /// Makes the folder when it isn't there yet. The NAS makes the ones above it as well, and is asked for none of them:
    /// somebody who is kept to some folders isn't let at what's above those. Nasby makes folders only inside one of its
    /// top folders, so that one has to be there already.
    func ensureFolder(_ path: String) async throws {
        let pieces = path.split(separator: "/")
        guard pieces.count > 1, let name = pieces.last else { return }
        do {
            try await newFolder(in: pieces.dropLast().joined(separator: "/"), name: String(name))
        } catch APIError.server(status: 409, _) {
            // it's there already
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

    /// A picture or a film before anything else: a Live Photo is offered as a folder too, and the NAS takes files.
    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .image, importing: copy)
        FileRepresentation(importedContentType: .movie, importing: copy)
        FileRepresentation(importedContentType: .item, importing: copy)
    }

    @Sendable private static func copy(of received: ReceivedTransferredFile) throws -> PickedFile {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let copy = dir.appendingPathComponent(name(received.file.lastPathComponent))
        try FileManager.default.copyItem(at: received.file, to: copy)
        return PickedFile(url: copy)
    }

    /// What it's called in the library. While iOS's own copy of another picture with that name is still there, it
    /// hands this one over as "IMG_1-<a long code>.HEIC". On the NAS a name that's taken gets a "(2)".
    static func name(_ given: String) -> String {
        given.replacingOccurrences(of: #"(?<=.)-[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}(?=(\.[^.]*)?$)"#, with: "", options: .regularExpression)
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
            // As they are: otherwise iOS may hand over a JPEG it makes of each. As in Scan, it puts a white tick on
            // what's picked
            .background {
                Color.clear
                    .photosPicker(isPresented: showing(.photos), selection: $picked, maxSelectionCount: 50, preferredItemEncoding: .current, photoLibrary: .shared())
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
            .bareCover(item: $desk) { ScanView(desk: $0) }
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
    @State private var askingToStop = false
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
            if let words = Uploads.words(Uploads.shared.lost) { lost(words) }
            if let words = Uploads.shared.summary {
                if Uploads.shared.busy, !Uploads.shared.waits { going(words) } else { strip(words) }
            }
        }
        .confirmationDialog("Stop the upload?", isPresented: $askingToStop, titleVisibility: .visible) {
            Button("Stop the upload", role: .destructive) { Uploads.shared.stopSending() }
            Button("Keep sending", role: .cancel) {}
        } message: {
            Text("The files that have arrived stay. The rest aren't sent.")
        }
        .bareCover(item: $desk) { ScanView(desk: $0) }
        .bareSheet(item: $sharing) { ShareSheet(files: $0.files).presentationDetents([.medium, .large]) }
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
        note(Uploads.unsaved(Uploads.shared.unsaved.count, pages: scan.draft?.pages.count ?? 0), icon: "doc.viewfinder", tint: Theme.shared.accent) {
            TextButton("Look it over") { desk = ScanDesk(scan, with: session) }
            TextButton("Not now") { Uploads.shared.putOffUnsaved() }
        }
        .accessibilityIdentifier("unsavedScan")
    }

    /// What was on its way when the app was closed or they left.
    private func lost(_ words: String) -> some View {
        note(words, icon: "exclamationmark.triangle.fill", tint: Theme.warn, lone: true) {
            TextButton("OK") { Uploads.shared.sawLost() }
        }
        .accessibilityIdentifier("lostUploads")
        .aloud(words) { _ in Uploads.shared.sayLost() }
    }

    /// Words and what can be done about them. On a wide screen the buttons stand beside the words, as a `lone` one does
    /// anywhere, and the strip covers two lines of the page instead of four. It stays the same view when the iPhone is folded,
    /// or a question on one of its buttons would be gone.
    private func lines(lone: Bool = false, @ViewBuilder _ parts: () -> some View) -> some View {
        let isWide = Space.shared.isTight && Space.shared.width >= 640, beside = (isWide || lone) && !typeSize.isAccessibilitySize
        let layout = beside ? AnyLayout(HStackLayout(spacing: 24)) : AnyLayout(VStackLayout(alignment: .trailing, spacing: 14))
        return layout { parts() }
            .padding(.horizontal, 14).padding(.vertical, beside ? 9 : 12)
            .footStrip(beside ? 820 : 560)
            .accessibilityElement(children: .contain)
    }

    /// Something from before, and what can be done about it.
    private func note(_ words: String, icon: String, tint: Color, lone: Bool = false, @ViewBuilder buttons: () -> some View) -> some View {
        lines(lone: lone) {
            HStack(spacing: 10) {
                if !typeSize.isAccessibilitySize { Image(systemName: icon).foregroundStyle(tint).accessibilityHidden(true) }
                whole(words)
            }
            Flow(spacing: 24, lineSpacing: 24) { buttons() }.layoutPriority(1)
        }
    }

    /// In very large type a few lines are taller than the screen: they scroll then, and the buttons stay in sight.
    private func whole(_ words: String) -> some View {
        let text = Text(words)
            .font(.subheadline).foregroundStyle(Theme.ink)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
        return ViewThatFits(in: .vertical) {
            text
            ScrollView { text }
        }
    }

    /// While files go up: which, how far, how fast, and a way to stop. On a wide screen it's one line.
    @ViewBuilder private func going(_ words: String) -> some View {
        let uploads = Uploads.shared
        #if os(macOS)      // the web's card, which floats over the page (MacUploadCard)
        EmptyView()
        #else
        let beside = Space.shared.isTight && Space.shared.width >= 640 && !typeSize.isAccessibilitySize
        let head = HStack(spacing: 10) {
            if !typeSize.isAccessibilitySize { Image(systemName: "arrow.up").foregroundStyle(Theme.shared.accent).accessibilityHidden(true) }
            whole(words)
        }
        let cross = Button { askingToStop = true } label: {
            Image(systemName: "xmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted).frame(width: 44, height: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(uploads.pace?.isStopping == true)
        .accessibilityLabel("Stop the upload")
        Group {
            if beside {
                HStack(spacing: 16) {
                    head
                    if let pace = uploads.pace { UploadFigures(pace: pace).frame(width: 300) }
                    cross
                }
            } else {
                VStack(spacing: 0) {
                    HStack(spacing: 4) {
                        head
                        cross
                    }
                    if let pace = uploads.pace { UploadFigures(pace: pace).padding(.trailing, 10).padding(.bottom, 4) }
                }
            }
        }
        .padding(.leading, 14).padding(.trailing, 4).padding(.vertical, 4)
        .footStrip(beside ? 820 : 560)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("uploads")
        #endif
    }

    private func strip(_ words: String) -> some View {
        let uploads = Uploads.shared
        // What went wrong gets the whole width for its words, and the buttons a line of their own
        let hasFailed = !uploads.busy && !uploads.failed.isEmpty, under = hasFailed || typeSize.isAccessibilitySize
        return lines {
            HStack(spacing: 10) {
                mark
                whole(words)
                if uploads.waits, !under { stop }
            }
            if uploads.waits, under { stop }
            if hasFailed {
                Flow(spacing: 24, lineSpacing: 24) {
                    TextButton("Try again") { uploads.tryAgain(with: session) }
                    dismiss
                }
                .layoutPriority(1)
            }
        }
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
        .confirmationDialog(one ? "This scan is only on this \(ThisDevice.name)" : "These scans are only on this \(ThisDevice.name)", isPresented: $asking, titleVisibility: .visible) {
            Button("Keep for later") { uploads.dismissFailures() }
            // Where it's meant for may not take it any more: this is the way out then
            Button(one ? "Share or save a copy…" : "Share or save copies…") { sharing = Shared(files: uploads.unsentPDFs) }
            Button(one ? "Delete the scan" : "Delete the scans", role: .destructive) { uploads.dismissFailures(deletingScans: true) }
        } message: {
            Text(uploads.keeping)
        }
    }

    private var mark: some View {
        let uploads = Uploads.shared, isSaved = !uploads.busy && uploads.failed.isEmpty
        return Image(systemName: uploads.waits ? "wifi.exclamationmark" : isSaved ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
            .foregroundStyle(isSaved ? Theme.shared.accent : Theme.warn)
            .accessibilityHidden(true)
    }
}
