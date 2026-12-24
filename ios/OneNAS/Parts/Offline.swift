import CryptoKit
import SwiftUI

/// Files kept on this iPhone, to open with no connection. Each is the account's that kept it: no
/// other gets to see it, and it stays until that account removes it. What becomes of the file on the
/// NAS is noted beside the copy, and one that has changed there is fetched again.
@MainActor @Observable
final class Offline {
    static let shared = Offline()

    /// A file that's kept here.
    struct Kept: Codable, Equatable, Identifiable, Sendable {
        /// The file, as the NAS last described it.
        var item: Item
        /// What the copy is called, and how big the file was and when it had last changed as the copy
        /// was fetched: that's how a copy is told from the file as it is now.
        var name: String
        var size: Int64?
        var mtime: Date?
        /// When it was fetched, and the account that keeps it. Neither is known of a copy from before
        /// they were written down: such a one is there for whoever is signed in, as it always was,
        /// until the NAS shows its file to an account.
        var fetched: Date?
        var keeper: String?
        /// The folder the copy has to itself.
        var place: String
        /// The NAS was asked for the file, and there was none.
        var gone = false
        /// How often the file was changed on the NAS from this iPhone since the copy was fetched.
        var changes = 0

        var id: Int { item.id }
    }

    /// Everything kept from one NAS, as it's written down.
    struct Shelf: Codable, Sendable {
        /// The account that's signed in, so its files can be opened before the NAS has said who it is.
        var who: String?
        /// Which sign-in that was. See `belong`.
        var signIn: String?
        var files: [Kept]
    }

    private var kept: [Kept] = []
    private var who: String?
    private(set) var fetching: Set<Int> = []
    @ObservationIgnored private var signIn: String?
    @ObservationIgnored private var shelf = ""
    /// Goes up when the app leaves an account or a NAS: what was asked for before that isn't put here.
    @ObservationIgnored private var round = 0
    @ObservationIgnored private var unsaved = false
    @ObservationIgnored private var asking: Task<Void, Never>?
    @ObservationIgnored private var renewing: Task<Void, Never>?
    /// When the NAS was last asked about every one of them, and whether somebody has pulled down to
    /// have what changed fetched, whatever that costs.
    @ObservationIgnored private var askedAt: Date?
    @ObservationIgnored private var isWanted = false
    @ObservationIgnored private var loads: [Int: Task<URL, any Error>] = [:]

    private let base: URL
    private var root: URL { base.appendingPathComponent(shelf.isEmpty ? "nas" : shelf, isDirectory: true) }
    private var index: URL { root.appendingPathComponent("index.json") }

    /// `base` is another folder only in the tests.
    init(base: URL? = nil) {
        let support = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        self.base = base ?? support.appendingPathComponent("Offline", isDirectory: true)
    }

    // ---------------------------------------------------------------- whose files, and from which NAS

    /// Each NAS has its own shelf, named by the app's own ID for that NAS, so the files stay put
    /// whichever address the NAS is reached at. `oldName` is where earlier versions kept them (by host).
    func use(shelf: String, oldName: String) {
        guard shelf != self.shelf else { return }
        letGo()
        self.shelf = shelf
        let old = base.appendingPathComponent(oldName, isDirectory: true)
        if !oldName.isEmpty, !FileManager.default.fileExists(atPath: root.path), FileManager.default.fileExists(atPath: old.path) {
            try? FileManager.default.moveItem(at: old, to: root)
        }
        stayOutOfBackups()
        let list = (try? Data(contentsOf: index)).flatMap(Self.read) ?? Shelf(files: [])
        (who, signIn, kept) = (list.who, list.signIn, list.files)
    }

    /// Who is signed in, once the NAS has said, or nil when nobody is any more. `token` is the
    /// sign-in's own.
    func belong(to me: Me?, by token: String?) {
        let name = me.map { $0.owner ? "owner" : "account " + $0.name }
        let mark = me == nil ? nil : token.map(Self.mark)
        if name != who, mark != nil, mark == signIn {
            // The same sign-in under another name: the owner has renamed the account
            for i in kept.indices where kept[i].keeper == who { kept[i].keeper = name }
        } else if name == nil || (who != nil && name != who) {
            letGo()
        }
        guard name != who || mark != signIn else { return }
        (who, signIn) = (name, mark)
        if !kept.isEmpty { save() }
    }

    /// What's on its way was asked for by an account, or from a NAS, that the app has left.
    private func letGo() {
        round += 1
        asking?.cancel()
        renewing?.cancel()
        (asking, renewing, askedAt, isWanted) = (nil, nil, nil, false)
        loads.values.forEach { $0.cancel() }
    }

    /// A sign-in, so that it's known again without being written down here.
    nonisolated static func mark(_ token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Reads what was written down. Earlier versions wrote only the files, each as it was when it was
    /// fetched, and kept the copy in a folder named by the file's number.
    nonisolated static func read(_ data: Data) -> Shelf? {
        let decoder = JSONDecoder()
        if let shelf = try? decoder.decode(Shelf.self, from: data) { return shelf }
        guard let old = try? decoder.decode([Item].self, from: data) else { return nil }
        return Shelf(files: old.map { Kept(item: $0, name: $0.name, size: $0.size, mtime: $0.mtime, place: String($0.id)) })
    }

    @discardableResult
    private func save() -> Bool {
        unsaved = false
        guard let data = try? JSONEncoder().encode(Shelf(who: who, signIn: signIn, files: kept)) else { return false }
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        stayOutOfBackups()
        return (try? data.write(to: index, options: .atomic)) != nil
    }

    /// All of it can be fetched from the NAS again. In a backup, a few films would fill somebody's
    /// iCloud, and what's in the files would go there too.
    private func stayOutOfBackups() {
        var folder = base
        var leftOut = URLResourceValues()
        leftOut.isExcludedFromBackup = true
        try? folder.setResourceValues(leftOut)
    }

    // ---------------------------------------------------------------- what's here

    /// What the account that's signed in keeps here, the last one kept first.
    var list: [Kept] {
        let own = Set(kept.filter { $0.keeper == who }.map(\.id))
        return kept.filter { $0.keeper == who || ($0.keeper == nil && !own.contains($0.id)) }
    }

    var items: [Item] { list.map(\.item) }
    var bytes: Int64 { list.reduce(0) { $0 + ($1.size ?? 0) } }

    /// What accounts keep here that aren't signed in now. Nobody else is told what it is, only the
    /// room it takes: an account that was renamed or is no longer used wouldn't give that back.
    var others: [Kept] { who == nil ? [] : kept.filter { $0.keeper != nil && $0.keeper != who } }

    func removeOthers() {
        let gone = others
        kept.removeAll { $0.keeper != nil && $0.keeper != who }
        if save() { gone.forEach { try? FileManager.default.removeItem(at: folder($0)) } }
    }

    private func place(of id: Int) -> Int? {
        kept.firstIndex { $0.id == id && $0.keeper == who } ?? kept.firstIndex { $0.id == id && $0.keeper == nil }
    }

    private func folder(_ one: Kept) -> URL { root.appendingPathComponent(one.place, isDirectory: true) }
    private func file(_ one: Kept) -> URL { folder(one).appendingPathComponent(one.name.replacingOccurrences(of: "/", with: "_")) }

    func has(_ id: Int) -> Bool { place(of: id) != nil }
    func kept(_ id: Int) -> Kept? { place(of: id).map { kept[$0] } }

    /// The copy on this iPhone, when it's the file as `item` has it and nothing has been heard of a
    /// change since.
    func file(for item: Item) -> URL? {
        guard let one = kept(item.id), !one.isOlder, one.isCopy(of: item) else { return nil }
        return copy(of: item.id)
    }

    /// The copy on this iPhone whatever has become of the file, for when the NAS can't give it. See
    /// what `Kept` says of it before it's handed to anyone.
    func copy(of id: Int) -> URL? {
        guard let one = kept(id), FileManager.default.fileExists(atPath: file(one).path) else { return nil }
        return file(one)
    }

    // ---------------------------------------------------------------- keeping and removing

    /// Keeps a copy of a file here, or brings the one that's here up to date. Gives the copy, or nil
    /// when it was removed again before it had come. `sparing`: not over mobile data.
    @discardableResult
    func keep(_ item: Item, from client: OneNASClient, sparing: Bool = false, progress: (@MainActor @Sendable (Double) -> Void)? = nil) async throws -> URL? {
        let mine = round, had = has(item.id)
        // On its way already, to bring it up to date or for another page: once is enough
        while fetching.contains(item.id) { try await Task.sleep(for: .milliseconds(200)) }
        fetching.insert(item.id)
        defer { fetching.remove(item.id) }
        // Asked for anew: a list can be old, and some don't say how big a file is or when it changed
        let now = try await client.item(item.id)
        guard mine == round else { throw CancellationError() }
        heard(now)
        if let here = file(for: now) { return here }
        guard !had || has(now.id) else { return nil }
        let changes = kept(now.id)?.changes ?? 0
        let load = Task { try await client.download(client.fileURL(now.id), expecting: now.size, sparing: sparing, progress: progress) }
        loads[now.id] = load
        defer { loads[now.id] = nil }
        let came: URL
        do {
            came = try await withTaskCancellationHandler { try await load.value } onCancel: { load.cancel() }
        } catch is CancellationError where mine == round && !Task.isCancelled {
            return nil
        }
        // Signed out meanwhile, or gone to another NAS; or the copy this was to take the place of has
        // been removed, and isn't wanted back
        guard mine == round, !had || has(now.id) else {
            try? FileManager.default.removeItem(at: came)
            if mine == round { return nil }
            throw CancellationError()
        }
        return try put(came, as: now, after: changes)
    }

    /// Puts a file that was fetched on the shelf, in a folder of its own. The copy it takes the place
    /// of goes only once the new one is there and written down. `changes` are those the file had been
    /// through when it was asked for: one made since may not be in it.
    private func put(_ came: URL, as now: Item, after changes: Int) throws -> URL {
        let at = place(of: now.id), before = at.map { kept[$0] }
        let one = Kept(item: now, name: now.name, size: now.size, mtime: now.mtime, fetched: .now,
                       keeper: before?.keeper ?? who, place: UUID().uuidString, changes: (before?.changes ?? 0) - changes)
        do {
            try FileManager.default.createDirectory(at: folder(one), withIntermediateDirectories: true)
            try FileManager.default.moveItem(at: came, to: file(one))
        } catch {
            try? FileManager.default.removeItem(at: came)
            try? FileManager.default.removeItem(at: folder(one))
            throw error
        }
        if let at { kept[at] = one } else { kept.insert(one, at: 0) }
        if save(), let before { try? FileManager.default.removeItem(at: folder(before)) }
        return file(one)
    }

    func remove(_ item: Item) {
        loads[item.id]?.cancel()
        guard let at = place(of: item.id) else { return }
        try? FileManager.default.removeItem(at: folder(kept[at]))
        kept.remove(at: at)
        save()
    }

    // ---------------------------------------------------------------- what the NAS says of the files

    /// The NAS has just described a file, to whatever page asked. If a copy of it is kept here, what's
    /// known of that copy goes by it from now on.
    func heard(_ now: Item) {
        note(now)
        if unsaved { save() }
    }

    /// The NAS has no such file for this account. That needn't mean it was deleted: a file that was
    /// renamed or moved on the NAS without OneNAS is there under another number. So the copy stays.
    func missed(_ id: Int) {
        lose(id)
        if unsaved { save() }
    }

    /// The file at the place a lost one had: one that was put back, from the Trash or with the drive
    /// it's on, is known to the NAS by another number. It's taken for the same file when it's just
    /// what the copy is of; another one of that name leaves what may be the last copy alone.
    func back(_ now: Item, for id: Int) {
        guard let at = place(of: id), !has(now.id), kept[at].isCopy(of: now) else { return }
        kept[at].item = now
        kept[at].gone = false
        unsaved = true
        note(now)
        if unsaved { save() }
    }

    /// A file was just changed on the NAS from this iPhone, by a page that put another in its place.
    /// What's here of it isn't it any more, though the NAS hasn't described the new one yet: what was
    /// only opened goes, and a copy that's kept is fetched again.
    func changed(_ id: Int, for session: Session) {
        guard let client = session.client else { return }
        Task { await Opened.shared.forget(id, from: client) }
        guard let at = place(of: id) else { return }
        kept[at].changes += 1
        save()
        renew(for: session)
    }

    /// Gives back the number the copy goes by from now on when the NAS gives its own to another file:
    /// its database was made anew, or put back as it was at an earlier time. That file isn't to be
    /// fetched in the copy's place.
    @discardableResult
    private func note(_ now: Item) -> Int? {
        guard let at = place(of: now.id) else { return nil }
        var one = kept[at]
        guard one.isOf(now) else {
            one.item.id = min(0, kept.map(\.id).min() ?? 0) - 1        // no file on a NAS has one below nought
            one.gone = true
            kept[at] = one
            unsaved = true
            return one.id
        }
        one.item = now
        one.gone = false
        one.keeper = one.keeper ?? who
        // Renamed, and nothing more: the copy gets the name too, and isn't fetched again for that
        if one.name != now.name, !one.isOlder {
            let was = file(one)
            one.name = now.name
            if (try? FileManager.default.moveItem(at: was, to: file(one))) == nil { one.name = kept[at].name }
        }
        guard one != kept[at] else { return nil }
        let renamed = one.name != kept[at].name
        kept[at] = one
        unsaved = true
        if renamed { save() }           // the copy isn't where it was written down to be
        return nil
    }

    private func lose(_ id: Int) {
        guard let at = place(of: id), !kept[at].gone else { return }
        kept[at].gone = true
        unsaved = true
    }

    /// Asks the NAS about each file kept here, then fetches again those that have changed there. It
    /// goes on whichever page is open or closed meanwhile, and there's one of it at a time. What this
    /// gives back is over once the NAS has been asked about them all.
    @discardableResult
    func refresh(for session: Session) -> Task<Void, Never> {
        isWanted = true
        return look(for: session)
    }

    /// The same for a screen that's come back to all the time, with nobody asking for it: not again
    /// for a few minutes, and what changed waits for Wi-Fi.
    func refreshNowAndThen(for session: Session) {
        if let askedAt, Date.now.timeIntervalSince(askedAt) < 300 { return }
        look(for: session)
    }

    @discardableResult
    private func look(for session: Session) -> Task<Void, Never> {
        if let asking { return asking }
        let mine = round
        let work = Task {
            await ask(for: session)
            if mine == round { asking = nil }
        }
        asking = work
        return work
    }

    private func ask(for session: Session) async {
        let mine = round
        // A NAS that went quiet is asked for a few seconds whether it's there, not for half a minute
        guard !list.isEmpty, await session.isBack(), let client = session.client, mine == round else { return }
        defer { if mine == round, unsaved { save() } }
        var folders: [String: [Item]] = [:]
        for one in list where has(one.id) {
            var id = one.id
            do {
                let now = try await client.item(id)
                guard mine == round, session.client === client else { return }
                guard let other = note(now) else { continue }
                id = other
            } catch {
                guard mine == round, goesOn(after: error, about: id, session, client) else { return }
            }
            guard let lost = kept(id), lost.gone else { continue }
            // What's there now, asked once for each folder that something is missing from
            let place = lost.item.folder
            if folders[place] == nil { folders[place] = (try? await client.browse(place))?.files ?? [] }
            guard mine == round, session.client === client else { return }
            if let now = folders[place]?.first(where: { $0.name == lost.item.name }) { back(now, for: id) }
        }
        askedAt = .now
        renew(for: session)
    }

    /// Fetches the files that have changed on the NAS again, one after another.
    func renew(for session: Session) {
        // Where it's at work already it comes to every one of them by itself
        guard renewing == nil, let client = session.client else { return }
        let mine = round
        renewing = Task {
            var failed: Set<Int> = []
            while mine == round, session.client === client,
                  let next = list.first(where: { $0.isOlder && !$0.gone && !failed.contains($0.id) }) {
                do {
                    try await keep(next.item, from: client, sparing: !isWanted)
                } catch is OneNASClient.WaitsForWiFi {
                    if !isWanted { break }      // the others have to wait as well
                } catch {
                    guard mine == round, goesOn(after: error, about: next.id, session, client) else { break }
                    failed.insert(next.id)
                }
            }
            guard mine == round else { return }
            (renewing, isWanted) = (nil, false)
            if unsaved { save() }
        }
    }

    /// Whether there's any use in going on to the next file, after what came of asking for one.
    private func goesOn(after error: any Error, about id: Int, _ session: Session, _ client: OneNASClient) -> Bool {
        switch error {
        case is CancellationError:
            return !Task.isCancelled
        case APIError.notSignedIn:
            session.ended(for: client)
            return false
        case APIError.unreachable:
            if session.client === client { session.wentQuiet() }
            return false
        case APIError.notFound:
            lose(id)
        default:
            break
        }
        return true
    }
}

extension Offline.Kept {
    /// Whether the copy is the file as `now` has it. What `now` leaves out, as some lists do, says
    /// nothing against it.
    func isCopy(of now: Item) -> Bool {
        changes == 0 && (now.size == nil || now.size == size) && (now.mtime == nil || now.mtime == mtime)
    }

    /// Whether what the NAS has under the copy's number is the file it's a copy of: edited where it
    /// was, moved or renamed. Something with neither its place, its name nor its looks is another file.
    func isOf(_ now: Item) -> Bool {
        now.path == item.path || now.name == item.name || (now.size != nil && now.mtime != nil && isCopy(of: now))
    }

    /// The file has changed on the NAS since the copy was fetched.
    var isOlder: Bool { !isCopy(of: item) }

    /// "since this copy was fetched (Dec 24, 2026 at 3:14 PM)"
    var since: String {
        "since this copy was fetched" + (fetched.map { " (\($0.formatted(date: .abbreviated, time: .shortened)))" } ?? "")
    }

    /// What there is to know about a copy that isn't the file as the NAS has it. Nil for one that is.
    var note: String? {
        if gone { return "No longer found on the NAS" + (isOlder ? ", where it had changed \(since)" : "") }
        return isOlder ? "Changed on the NAS \(since)" : nil
    }
}

/// The list of what's kept here: how much room it takes as the page's number, then the files as
/// Files shows them.
struct OfflineView: View {
    @Environment(Session.self) private var session
    @State private var offline = Offline.shared
    /// A copy that may be the last there is of its file, while it's asked whether it should go.
    @State private var removing: Offline.Kept?

    var body: some View {
        let list = offline.list
        CardList {
            if list.isEmpty {
                Section {
                    SettingsEmpty(icon: "arrow.down.circle", title: "Nothing kept on this iPhone",
                                  text: "Open a file and turn on Keep on this iPhone to have it with no connection.")
                }
                Section {
                    NavigationLink(value: Page.files.route) { SettingsLabel(title: "Look through your files", icon: Page.files.icon) }
                }
            } else {
                Section {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Words.size(offline.bytes) ?? "").font(.largeTitle.weight(.semibold)).foregroundStyle(Theme.ink)
                        Text(list.count == 1 ? "1 file kept here, to open with no connection"
                                             : "\(list.count.formatted()) files kept here, to open with no connection")
                            .font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                    .accessibilityElement(children: .combine)
                }
                Section {
                    ForEach(list) { one in row(one) }
                } footer: {
                    Text("Swipe a file to remove its copy here; it stays on the NAS. Pull down to fetch again what changed there."
                         + (list.contains(where: \.gone) ? "\n\nA file that's no longer found there may have been deleted, or renamed or moved without OneNAS. Its copy stays until you remove it." : ""))
                }
            }
            if !offline.others.isEmpty { others }
        }
        .navigationTitle("On this iPhone")
        .refreshable { await offline.refresh(for: session).value }
    }

    private var others: some View {
        let some = offline.others, size = Words.size(some.reduce(0) { $0 + ($1.size ?? 0) }) ?? ""
        return Section {
            AskingButton(question: "Remove the files other accounts keep here?",
                         detail: "They stay on the NAS. Whoever kept them has to turn on Keep on this iPhone again to have them here.",
                         yes: "Remove", role: .destructive) { offline.removeOthers() } label: {
                SettingsLabel(title: "Remove their files", icon: "trash")
            }
        } header: {
            Text("Other accounts")
        } footer: {
            Text("Other accounts keep \(some.count == 1 ? "1 file" : "\(some.count.formatted()) files") (\(size)) on this iPhone, for when they sign in here again.")
        }
    }

    private func row(_ one: Offline.Kept) -> some View {
        NavigationLink(value: Route.item(one.item)) {
            VStack(alignment: .leading, spacing: 8) {
                ItemRow(item: one.item, showsFolder: true, chips: true)
                if let note = one.note { CopyNote(words: note, fetching: offline.fetching.contains(one.id)) }
            }
        }
        .swipeActions(edge: .trailing) {
            // Where it's asked first, not the destructive role: the list would take the row away before the answer
            Button("Remove", systemImage: "trash", role: one.gone ? nil : .destructive) {
                if one.gone { removing = one } else { offline.remove(one.item) }
            }
            .tint(Theme.critical)
        }
        .confirmationDialog(CopyNote.question, isPresented: $removing.isAbout(one), titleVisibility: .visible) {
            Button("Remove", role: .destructive) { offline.remove(one.item) }
        } message: {
            Text(CopyNote.last)
        }
    }
}

/// What's said of a copy that isn't the file as the NAS has it, under its row and on its file's page.
struct CopyNote: View {
    var words: String
    /// It's being fetched again just now.
    var fetching: Bool

    static let question = "Remove the copy on this iPhone?"
    static let last = "The file is no longer found on the NAS, so this may be the last copy of it."

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if fetching {
                ProgressView().controlSize(.mini)
            } else {
                Image(systemName: "exclamationmark.triangle").accessibilityHidden(true)
            }
            Text(fetching ? "\(words). Fetching it again…" : words)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(.footnote)
        .foregroundStyle(Theme.warn)
    }
}
