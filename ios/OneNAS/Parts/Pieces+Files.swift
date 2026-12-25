import SwiftUI

// What Files is built from beyond one folder's rows and tiles: the marks and the bar for selecting
// many files, the sheets that a selection and a folder's menu put up, and the strips that say how
// a change went. They share the name FilesExtra so none can collide with another page's.

// MARK: - Words and small values

extension FilesExtra {
    /// What's asked about the selected files on a sheet, with the files that were selected when it
    /// was: the sheet's words stay as they are while the selection is put away.
    struct BulkAsk: Identifiable {
        enum What { case move, album, details, copies }

        var what: What
        var files: [Item]
        /// For their details: what the form starts with.
        var details = BulkDetails()

        var id: What { what }
    }

    /// Which way the tag box is being used.
    enum BulkTagging: String, Identifiable {
        case add, remove

        var id: String { rawValue }
        var title: String { self == .add ? "Add tag" : "Remove tag" }
        /// The web's own question.
        var question: String { self == .add ? "Tag to add to the selected files:" : "Tag to remove from the selected files:" }
        var action: String { self == .add ? "Add" : "Remove" }
    }

    /// A way to share a folder, for the sheet that asks how: with the other accounts on this NAS,
    /// by a link that opens it, or by a link that puts files in it.
    enum SharedAsk: Identifiable, Hashable {
        case accounts(String), link(String), drop(String)

        var id: Self { self }
    }

    /// A folder's own name, without the folders it's in.
    static func name(_ path: String) -> String { path.split(separator: "/").last.map(String.init) ?? "Files" }

    /// A folder that's an option, as the rest of the app writes one. In a browser it's typed, and may well
    /// be "/Documents/". Nil is no folder: the top, or the usual one.
    static func folder(typed: String) -> String? {
        let pieces = typed.split(separator: "/").map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty && $0 != "." }
        return pieces.isEmpty || pieces.contains("..") ? nil : pieces.joined(separator: "/")
    }

    /// "1 file", "1,204 files"
    static func files(_ n: Int) -> String { Upkeep.count(n, "file", "files") }

    /// The title while files are being selected: how many are.
    static func selected(_ n: Int) -> String { n == 0 ? "Select files" : "\(n.formatted()) selected" }

    /// The web's question before many files go to the Trash.
    static func trashQuestion(_ n: Int) -> String { "Move \(files(n)) to the Trash?" }

    /// What came of a change to many files: the web's words for it and, when some of them
    /// wouldn't change, why the first one didn't.
    struct BulkResult: Equatable {
        var words: String
        var why: String?
        /// Where it can be seen, or taken back.
        var page: Page?
        /// The files it wasn't done for, where the NAS says which.
        var left: [Int]?
    }

    /// Files moved to another folder. When none of them would, that's a failure, and says why.
    static func moved(_ reply: MoveReply) throws -> BulkResult {
        if reply.moved == 0 {
            try reply.checked()
            throw gone
        }
        let words = "Moved \(reply.moved.formatted())"
        guard let why = reply.errors.first else { return BulkResult(words: words, page: .moves) }
        return BulkResult(words: "\(words); \(left(reply.errors)) couldn't move", why: why)
    }

    /// Files moved to the Trash, told the same way.
    static func trashed(_ reply: TrashReply) throws -> BulkResult {
        if reply.trashed == 0 {
            try reply.checked()
            throw gone
        }
        let words = "\(reply.trashed.formatted()) in the Trash"
        guard let why = reply.errors.first else { return BulkResult(words: words, page: .trash) }
        return BulkResult(words: "\(words); \(left(reply.errors)) couldn't go there", why: why)
    }

    /// Puts files in the Trash, and takes them out of Ask's answers. When some of them wouldn't go, the NAS
    /// doesn't say which by their numbers: then the answers keep them all.
    static func trash(_ ids: [Int], with client: OneNASClient) async throws -> BulkResult {
        let result = try trashed(await client.trash(items: ids))
        if result.why == nil { await Asking.Talk.shared.drop(Set(ids)) }
        return result
    }

    /// What those an album is shared with may do in it, once its owner lets them.
    static func othersMay(on nas: ServerConfig?) -> String {
        nas?.isAtLeast("0.23.18") == false ? "add and take out files" : "add files, and take out their own"
    }

    /// What to say of files that were taken out of an album. How many it had before and after is known for one
    /// that somebody else shared: there, what others put in stays.
    static func takenOut(_ n: Int, before: Int?, after: Int?) -> BulkResult {
        guard let before, let after, case let out = min(n, max(0, before - after)), out < n else {
            return BulkResult(words: "Took out \(n.formatted())")
        }
        let stay = n - out
        return BulkResult(words: out == 0 ? "Nothing was taken out" : "Took out \(out.formatted())",
                          why: "\(files(stay)) \(stay == 1 ? "stays" : "stay") in the album: only the album's owner, or whoever put it there, can take a file out.")
    }

    /// The NAS passes over what isn't there without a word: it went already, from here or from
    /// another device. When that's all there was, this is what to say, and not "Moved 0".
    private static let gone = APIError.notFound("That isn't there any more.")

    /// How many wouldn't. The NAS names twenty of them at most, however many there were.
    private static func left(_ errors: [String]) -> String {
        errors.count < 20 ? errors.count.formatted() : "20 or more"
    }

    /// What the web says once copies are on the device: all of them, or how many of how many.
    static func kept(_ kept: Int, of all: Int) -> String {
        kept == all ? "Kept \(kept.formatted()) on this iPhone" : "Kept \(kept.formatted()) of \(all.formatted()) on this iPhone"
    }

    /// Where OneNAS is told its public address, which links are made with: in the owner's settings.
    static func setAddress(owner: Bool) -> String {
        "\(owner ? "set it" : "the owner can set it") in NAS settings, under Alerts: “Address you open OneNAS at”"
    }

    /// Whether these can be the pages of one PDF, by the web's rule: every one a PDF or a picture.
    static func arePages(_ items: [Item]) -> Bool {
        !items.isEmpty && items.allSatisfy { $0.kind == "pdf" || $0.kind == "image" }
    }
}

// MARK: - A locked folder's file, while it's looked at

extension FilesExtra {
    /// Where a locked folder's file lies while it's being looked at: this iPhone's temporary
    /// folder. Nothing stays there: a file goes when its preview closes, and all of them when a
    /// locked folder is next opened or is locked again, when the session ends and when the app starts.
    private static var lockedLooks: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("LockedLooks", isDirectory: true)
    }

    /// The same, made if it isn't there. iOS keeps what is made in it unreadable while the iPhone is
    /// locked, from the first byte on.
    static func roomForLockedLooks() throws -> URL {
        try FileManager.default.createDirectory(at: lockedLooks, withIntermediateDirectories: true,
                                                attributes: [.protectionKey: FileProtectionType.complete])
        return lockedLooks
    }

    /// Gives a fetched file its own name back, in a folder of its own, so the preview knows what
    /// kind of file it is.
    static func lockedCopy(of fetched: URL, named name: String) throws -> URL {
        let folder = lockedLooks.appendingPathComponent(UUID().uuidString, isDirectory: true)
        let place = folder.appendingPathComponent(name.replacingOccurrences(of: "/", with: "_"))
        do {
            _ = try roomForLockedLooks()
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try FileManager.default.moveItem(at: fetched, to: place)
        } catch {
            try? FileManager.default.removeItem(at: fetched)
            try? FileManager.default.removeItem(at: folder)
            throw error
        }
        // It may have been fetched somewhere else, and has the protection of where it was made
        try? FileManager.default.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: place.path)
        return place
    }

    /// Deletes one such copy, with the folder made for it. Anything that isn't one is left alone.
    static func forgetLockedCopy(_ file: URL) {
        let folder = file.deletingLastPathComponent()
        guard folder.deletingLastPathComponent().lastPathComponent == lockedLooks.lastPathComponent else { return }
        try? FileManager.default.removeItem(at: folder)
    }

    /// Deletes every copy there is.
    static func forgetLockedCopies() {
        try? FileManager.default.removeItem(at: lockedLooks)
    }

    /// OneNAS's mark on a plain page, over the whole app while it's put away. iOS takes a picture of
    /// the app for the app switcher as it goes, and a preview that's open can't be closed in time to
    /// be out of it. A window of its own is over every sheet and preview at once. It goes by itself
    /// when the app is come back to.
    @MainActor
    final class Curtain {
        static let shared = Curtain()
        private var window: UIWindow?
        private var back: (any NSObjectProtocol)?

        func draw(over scene: UIWindowScene) {
            guard window == nil else { return }
            let new = UIWindow(windowScene: scene)
            new.windowLevel = .alert + 1
            new.overrideUserInterfaceStyle = scene.windows.first?.overrideUserInterfaceStyle ?? .unspecified
            new.rootViewController = UIHostingController(rootView: ZStack {
                Theme.bg.ignoresSafeArea()
                Mark(size: 72)
            })
            new.isHidden = false
            new.layoutIfNeeded()
            window = new
            back = NotificationCenter.default.addObserver(forName: UIScene.didActivateNotification, object: scene, queue: .main) { _ in
                MainActor.assumeIsolated { Curtain.shared.open() }
            }
        }

        func open() {
            if let back { NotificationCenter.default.removeObserver(back) }
            back = nil
            window?.isHidden = true
            window = nil
        }
    }
}

// MARK: - Changes the NAS is still at

extension FilesExtra {
    /// What Files has asked the NAS to do and not heard back about. From one drive to another it
    /// copies, and it answers only when all of it is done: that can take minutes. So this is the
    /// app's to know and not one page's: a folder that's left and opened again meanwhile still shows
    /// what's on its way, and nobody asks for it a second time.
    @MainActor @Observable
    final class Underway {
        static let shared = Underway()

        struct Change: Identifiable {
            let id = UUID()
            /// "Moving 12 files…"
            var words: String
            /// The folders it can be seen in: the one it was asked for in, and the one things go to.
            var places: [String]
            /// What it's about, files by their number and folders by their whole path.
            var files: Set<Int> = []
            var folders: Set<String> = []
            /// The NAS that's at it: on another one the same numbers are other files.
            var client: OneNASClient?
            /// It's taking long enough to say so. Most are done before anyone could read it.
            var shows = false
        }

        private var changes: [Change] = []

        /// The ones to be seen in a folder.
        func changes(in folder: String, on client: OneNASClient?) -> [Change] {
            changes.filter { $0.places.contains(folder) && $0.client === client }
        }

        /// Counts a change as going on for as long as `work` takes.
        func during(_ change: Change, _ work: () async -> Void) async {
            let id = change.id, words = change.words
            changes.append(change)
            let telling = Task {
                try await Task.sleep(for: .milliseconds(600))
                guard let at = changes.firstIndex(where: { $0.id == id }) else { return }
                changes[at].shows = true
                AccessibilityNotification.Announcement(words).post()
            }
            await work()
            telling.cancel()
            changes.removeAll { $0.id == id }
        }
    }

    /// Says at the foot of a folder what the NAS is doing with what's in it.
    struct UnderwayStrip: View {
        var changes: [Underway.Change]

        var body: some View {
            HStack(spacing: 10) {
                ProgressView().controlSize(.small)
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(changes) { change in
                        Text(change.words).lineLimit(2).truncationMode(.middle)
                    }
                }
                .font(.subheadline).foregroundStyle(Theme.ink)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, 14).padding(.vertical, 12)
            .footStrip()
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("browseUnderway")
        }
    }
}

// MARK: - Selecting many

extension FilesExtra {
    /// The bar that stands above the tab bar while files are being selected, holding what can be
    /// done with them: the web app's bulk bar, as a strip like the playing song's. What goes on it
    /// is a `BulkButton`, or a menu whose label is a `BulkLabel`; they share the bar's width.
    struct BulkBar<Content: View>: View {
        @ViewBuilder var content: Content

        var body: some View {
            HStack(spacing: 0) { content }
                .padding(.horizontal, 6)
                // No taller than a row at any text size: on its side an iPhone has little height to give
                .frame(height: 54)
                .dynamicTypeSize(...DynamicTypeSize.xxLarge)
                .footStrip()
                .accessibilityElement(children: .contain)
        }
    }

    /// How one thing on the bar looks: its icon over a word.
    struct BulkLabel: View {
        @Environment(\.isEnabled) private var enabled
        var title: String
        var icon: String
        /// It throws something away: drawn in the warning color.
        var warns = false

        var body: some View {
            VStack(spacing: 3) {
                // A symbol with a tick in it would call its button "Selected"
                Image(systemName: icon).font(.system(size: 19, weight: .medium)).frame(height: 22).accessibilityHidden(true)
                Text(title).font(.caption2.weight(.medium)).lineLimit(1).minimumScaleFactor(0.75)
            }
            .foregroundStyle(warns ? Theme.warn : Theme.shared.accent)
            .opacity(enabled ? 1 : 0.35)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            // As the tab bar does for large type: held, it shows itself big in the middle of the screen
            .accessibilityShowsLargeContentViewer { Label(title, systemImage: icon) }
        }
    }

    /// One thing the bar does at a tap.
    struct BulkButton: View {
        var title: String
        var icon: String
        /// What VoiceOver says, where the word under the icon is short for it.
        var says: String?
        var warns = false
        var action: () -> Void

        var body: some View {
            Button(action: action) { BulkLabel(title: title, icon: icon, warns: warns) }
                .buttonStyle(BulkPress())
                .accessibilityLabel(says ?? title)
        }
    }

    /// The bar's buttons dim while they're pressed.
    struct BulkPress: ButtonStyle {
        func makeBody(configuration: Configuration) -> some View {
            configuration.label.opacity(configuration.isPressed ? 0.5 : 1)
        }
    }
}

// MARK: - Keeping many files on this iPhone

extension FilesExtra {
    /// Copies of many files on their way to this iPhone, one after another: the web's Keep offline
    /// for a selection. As with files on their way to the NAS, this is the app's work and not one
    /// page's. It carries on while other pages are looked at; every page of Files shows how far it
    /// has got and can stop it, and it ends with the sign-in.
    @MainActor @Observable
    final class BulkKeeper {
        static let shared = BulkKeeper()

        /// What came of it, in the web's words.
        struct Outcome: Equatable {
            var words: String
            /// Some of them aren't here: the words stay until they've been read.
            var short: Bool
            /// Because somebody stopped it, who knows that.
            var stopped: Bool
        }

        /// How many files were asked for since it was last idle, and how many of those it's done with.
        private(set) var total = 0
        private(set) var done = 0
        /// How much of the one it's at is here, 0 to 1.
        private(set) var part = 0.0
        private(set) var busy = false
        private(set) var outcome: Outcome?
        /// Whose files these are: nobody else is told what came of them.
        @ObservationIgnored private(set) weak var client: OneNASClient?
        @ObservationIgnored private var waiting: [Item] = []
        @ObservationIgnored private var kept = 0
        /// Why the last file that couldn't be fetched wasn't.
        @ObservationIgnored private var why: String?
        @ObservationIgnored private var task: Task<Void, Never>?

        /// Fetches a copy of each. More can be added while it's at work.
        func keep(_ items: [Item], with session: Session) {
            guard !items.isEmpty, let client = session.client else { return }
            if !busy {
                total = 0
                done = 0
                kept = 0
                why = nil
                outcome = nil
            }
            self.client = client
            total += items.count
            waiting += items
            guard !busy else { return }
            busy = true
            let work = Task { await run(session, client) }
            task = work
            Task {
                // It ends with the sign-in, in the middle of a file too: a big one would go on
                // coming for whoever is next, and could land among another NAS's files
                while busy, session.client === client, client.token != nil { try? await Task.sleep(for: .seconds(1)) }
                work.cancel()
            }
        }

        func stop() {
            waiting = []
            task?.cancel()
        }

        func dismiss() { outcome = nil }

        /// A copy that's here, and is still the file as it is on the NAS, isn't fetched again.
        private static func isHere(_ item: Item) -> Bool {
            guard let kept = Offline.shared.items.first(where: { $0.id == item.id }) else { return false }
            return kept.size == item.size && kept.mtime == item.mtime && kept.name == item.name && Offline.shared.file(for: item) != nil
        }

        private func run(_ session: Session, _ client: OneNASClient) async {
            var triedAgain = false
            // Signed out, or on another NAS since: what's left was the last account's to fetch
            while session.client === client, client.token != nil, !Task.isCancelled, !waiting.isEmpty {
                let file = waiting.removeFirst()
                do {
                    part = 0
                    if !Self.isHere(file) { try await Offline.shared.keep(file, from: client) { [weak self] in self?.part = $0 } }
                    kept += 1
                    triedAgain = false
                } catch is CancellationError {
                    break
                } catch APIError.notSignedIn {
                    session.ended(for: client)
                    break
                } catch APIError.unreachable(let words) {
                    // The app may only have been put away for a while: once more. Then the NAS is
                    // gone, and the rest would fail one after another, each after a long wait.
                    why = words
                    if triedAgain {
                        if session.client === client { session.wentQuiet() }
                        break
                    }
                    triedAgain = true
                    waiting.insert(file, at: 0)
                    try? await Task.sleep(for: .seconds(2))
                    continue
                } catch let full as CocoaError where full.code == .fileWriteOutOfSpace {
                    why = "There's no room left on this iPhone."
                    break
                } catch {
                    why = "\(file.name): \(error.localizedDescription)"
                }
                done += 1
                part = 0
            }
            waiting = []
            busy = false
            task = nil
            guard session.client === client, client.token != nil else { return }
            finish(stopped: Task.isCancelled)
        }

        private func finish(stopped: Bool) {
            let stopped = stopped && kept < total
            var words = FilesExtra.kept(kept, of: total)
            if stopped {
                words = kept == 0 ? "Stopped" : "Stopped. \(words)"
            } else if kept < total, let why {
                words += ". \(why)"
            }
            let now = Outcome(words: words, short: !stopped && kept < total, stopped: stopped)
            outcome = now
            // VoiceOver is somewhere else by now
            AccessibilityNotification.Announcement(words).post()
            guard !now.short else { return }
            Task {
                try? await Task.sleep(for: .seconds(4))
                if outcome == now { outcome = nil }
            }
        }
    }

    /// How far the copies have got, with a way to stop them, then what came of it: a strip like the
    /// one for files on their way to the NAS.
    struct BulkKeepBar: View {
        @Environment(Session.self) private var session

        var body: some View {
            let keeper = BulkKeeper.shared
            if keeper.busy {
                strip(tall: false) {
                    ProgressView(value: min(Double(keeper.done) + keeper.part, Double(keeper.total)), total: Double(max(keeper.total, 1)))
                        .tint(Theme.shared.fill).frame(width: 60)
                    words(keeper.total == 1 ? "Keeping 1 file on this iPhone…"
                                            : "Keeping \(min(keeper.done + 1, keeper.total).formatted()) of \(keeper.total.formatted()) on this iPhone…")
                    button("Stop") { keeper.stop() }
                        .accessibilityLabel("Stop keeping files on this iPhone")
                        .accessibilityIdentifier("browseKeepStop")
                }
            } else if let outcome = keeper.outcome, keeper.client === session.client {
                strip(tall: !outcome.short) {
                    Image(systemName: outcome.stopped ? "stop.circle.fill" : outcome.short ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                        .foregroundStyle(outcome.stopped ? Theme.muted : outcome.short ? Theme.warn : Theme.shared.accent)
                        .accessibilityHidden(true)
                    words(outcome.words)
                    if outcome.short { button("OK") { keeper.dismiss() } }
                }
            }
        }

        private func words(_ text: String) -> some View {
            Text(text).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(3)
                .frame(maxWidth: .infinity, alignment: .leading)
        }

        private func button(_ title: String, _ action: @escaping () -> Void) -> some View {
            Button(action: action) {
                // The room is inside the button: outside it only the word itself would take the tap
                Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
        }

        /// `tall` gives a strip with no button on it the height of one that has.
        private func strip(tall: Bool, @ViewBuilder _ content: () -> some View) -> some View {
            HStack(spacing: 10) { content() }
                .padding(.horizontal, 14).padding(.vertical, tall ? 12 : 3)
                .footStrip()
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("browseKeeping")
        }
    }
}

// MARK: - Where a folder is

extension FilesExtra {
    /// The folders a folder is in, each a way there: the web's line over a listing. For one that's
    /// a few folders down, or was opened from somewhere other than the folder it's in.
    struct Crumbs: View {
        /// One folder on the way down: its name and its path.
        struct Step: Identifiable, Equatable, Sendable {
            var name: String
            var path: String

            var id: String { path }
        }

        var path: String
        var open: (String) -> Void

        /// From the top down to the folder this one is in.
        nonisolated static func above(_ path: String) -> [Step] {
            let names = path.split(separator: "/").map(String.init)
            return [Step(name: "Files", path: "")] + names.indices.dropLast().map { i in
                Step(name: names[i], path: names[...i].joined(separator: "/"))
            }
        }

        var body: some View {
            Flow(spacing: 6, lineSpacing: 0) {
                ForEach(Self.above(path)) { step in
                    HStack(spacing: 6) {
                        Button { open(step.path) } label: {
                            Text(step.name)
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(Theme.shared.accent)
                                .lineLimit(1)
                                .frame(minHeight: 44)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Go to \(step.name)")
                        Text("/").font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
                    }
                }
                Text(FilesExtra.name(path)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
                    .accessibilityHidden(true)      // the page's title says it
            }
        }
    }
}

// MARK: - Sharing a folder with other accounts

extension FilesExtra {
    /// Who else on this NAS sees a folder: the web's "Share folder". It adds accounts to whoever
    /// has the folder already; stopping a share is on the Shared page.
    struct SharedFolderSheet: View {
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        var path: String
        /// Told what happened, in the web's word, once the folder is shared.
        var done: (String) -> Void
        @State private var page: Loaded<SharedPage> = .waiting
        @State private var chosen: Set<Int> = []
        @State private var busy = false
        @State private var problem: String?

        var body: some View {
            NavigationStack {
                LoadedView(state: page, retry: load, onItsOwn: true) { shared in
                    let has = Set(shared.shares(of: path).compactMap(\.userId))
                    CardList {
                        Section {
                            SettingsNote(text: "They'll see this folder (and what's inside it) in Files and search. What they can change depends on their account.")
                        }
                        if shared.users.isEmpty {
                            Section {
                                EmptyNote(icon: "person.2", title: "No other accounts yet",
                                              text: "There are no other accounts on this NAS yet. The owner adds them in NAS settings, under People & sharing.")
                            }
                        } else {
                            Section {
                                ForEach(shared.users) { account in
                                    if has.contains(account.id) {
                                        row(account, detail: "Sees this folder already") { Image(systemName: "checkmark").foregroundStyle(Theme.muted).accessibilityHidden(true) }
                                            .accessibilityElement(children: .combine)
                                    } else {
                                        Button { pick(account.id) } label: { row(account) { PickMark(picked: chosen.contains(account.id) ? .yes : .no) } }
                                            .accessibilityAddTraits(chosen.contains(account.id) ? .isSelected : [])
                                    }
                                }
                            } footer: {
                                if !has.isEmpty { Text("To stop sharing it with someone, open Shared at the top of Files.") }
                            }
                        }
                    }
                    .disabled(busy)
                }
                .navigationTitle("Share “\(FilesExtra.name(path))”")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    if page.value?.users.isEmpty == false {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Save") { save() }
                                .disabled(chosen.isEmpty || busy)
                                .accessibilityIdentifier("sharedFolderSave")
                        }
                    }
                }
                .problem($problem)
                .task { await load() }
            }
        }

        /// An account to share with: who it is, and at the end whether it's picked or has the folder.
        private func row(_ account: SharedAccount, detail: String? = nil, @ViewBuilder mark: () -> some View) -> some View {
            HStack(spacing: 12) {
                AccountAvatar(name: account.name, size: 40)
                VStack(alignment: .leading, spacing: 2) {
                    Text(account.name).foregroundStyle(Theme.ink)
                    if let detail { Text(detail).font(.footnote).foregroundStyle(Theme.muted) }
                }
                // The line under a row starts at its name
                .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
                Spacer(minLength: 8)
                mark()
            }
            .contentShape(Rectangle())
        }

        private func pick(_ id: Int) {
            if chosen.contains(id) { chosen.remove(id) } else { chosen.insert(id) }
        }

        private func save() {
            let accounts = chosen.sorted()
            guard !accounts.isEmpty, !busy else { return }
            busy = true
            Task {
                let failed = await session.attempt { try await $0.shareFolder(path, with: accounts) }
                busy = false
                problem = failed
                if failed == nil {
                    done("Shared")
                    dismiss()
                }
            }
        }

        private func load() async {
            await session.load($page) { try await $0.sharedPage() }
        }
    }
}

// MARK: - Sharing a folder with people who have no account

private extension View {
    /// Holds a field to the length the NAS keeps: it would cut the rest off without a word.
    func atMost(_ most: Int, _ text: Binding<String>) -> some View {
        onChange(of: text.wrappedValue) { _, now in
            if now.count > most { text.wrappedValue = String(now.prefix(most)) }
        }
    }
}

extension FilesExtra {
    /// A link that opens a folder for anyone who has it, until it ends: the web's Share. Made here
    /// and sent on from here; the owner sees every link, and turns one off, in NAS settings.
    struct SharedLinkSheet: View {
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        var to: SharedLinkTarget
        @State private var terms = SharedLinkTerms()
        @State private var made: SharedLinkMade?
        @State private var busy = false
        @State private var problem: String?

        private var owner: Bool { session.config?.me.owner == true }

        var body: some View {
            NavigationStack {
                CardForm {
                    SharedLinkHead(name: to.name, words: made.map(works) ?? "Anyone with the link can see \(to.words) without signing in, until the link ends. \(owner ? "You" : "The owner") can turn it off any time in NAS settings, under People & sharing.")
                    if let made {
                        SharedLinkRows(made: made)
                    } else {
                        Section {
                            Picker("Link works for", selection: $terms.days) {
                                Text("1 day").tag(Int?.some(1))
                                Text("7 days").tag(Int?.some(7))
                                Text("30 days").tag(Int?.some(30))
                                Text("1 year").tag(Int?.some(365))
                                if owner { Text("No end date").tag(Int?.none) }
                            }
                            Picker("They can", selection: $terms.downloads) {
                                Text("View and download").tag(true)
                                Text("View only").tag(false)
                            }
                        }
                        Section("Note for them (optional)") {
                            TextField("Note", text: $terms.note, prompt: .standIn("Receipts for the driveway job"))
                                .accessibilityLabel("Note for them")
                                .atMost(200, $terms.note)
                                .accessibilityIdentifier("sharedLinkNote")
                        }
                    }
                }
                .contentMargins(.top, 4, for: .scrollContent)
                .disabled(busy)
                // Closed while the NAS makes it, there'd be a link that nobody was told of
                .interactiveDismissDisabled(busy)
                .navigationTitle("Share a link")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    if made == nil {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(busy) }
                        ToolbarItem(placement: .confirmationAction) {
                            if busy { ProgressView() } else {
                                Button("Make link") { make() }
                                    .accessibilityIdentifier("sharedLinkMake")
                            }
                        }
                    } else {
                        ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                    }
                }
                .problem($problem)
            }
        }

        /// How long it works and, for a NAS with no address of its own on the internet, for whom.
        private func works(_ made: SharedLinkMade) -> String {
            let until = made.expiresAt.map { "Works until \($0.asMoment)." } ?? "Works until you turn it off."
            guard made.isPrivate else { return until }
            return until + " This address only works for people on your Tailscale network or home network. If OneNAS has a public address, \(FilesExtra.setAddress(owner: owner))."
        }

        private func make() {
            guard !busy else { return }
            busy = true
            Task {
                var link: SharedLinkMade?
                problem = await session.attempt { link = try await $0.shareLink(to: to, terms) }
                busy = false
                if let link { made = link }
            }
        }
    }

    /// A link that lets anyone put files into a folder and see nothing of it: the web's "Get files
    /// from someone".
    struct SharedDropSheet: View {
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        var path: String
        @State private var terms = SharedDropTerms()
        @State private var made: SharedLinkMade?
        @State private var busy = false
        @State private var problem: String?

        private var title: String { terms.title.trimmingCharacters(in: .whitespacesAndNewlines) }

        var body: some View {
            NavigationStack {
                CardForm {
                    SharedLinkHead(name: made == nil ? path : title,
                                   words: made.map(works) ?? "Files go into this folder. They only see a page to send files, never what's in the folder.")
                    if let made {
                        SharedLinkRows(made: made, heading: "Send them this")
                    } else {
                        Section("What it's for (they see this)") {
                            TextField("Title", text: $terms.title, prompt: .standIn("Move-in photos for 12 Oak St"))
                                .accessibilityLabel("What it's for")
                                .atMost(120, $terms.title)
                                .accessibilityIdentifier("sharedDropTitle")
                        }
                        Section("A note for them (optional)") {
                            TextField("Note", text: $terms.note)
                                .atMost(500, $terms.note)
                                .accessibilityLabel("A note for them")
                        }
                        Section {
                            Picker("Works for", selection: $terms.days) {
                                Text("1 day").tag(1)
                                Text("7 days").tag(7)
                                Text("2 weeks").tag(14)
                                Text("30 days").tag(30)
                                Text("1 year").tag(365)
                            }
                            Picker("Takes up to", selection: $terms.most) {
                                Text("500 MB").tag(500)
                                Text("5 GB").tag(5120)
                                Text("50 GB").tag(51200)
                            }
                            Toggle("Ask their name, and give each person a folder of their own", isOn: $terms.asksName)
                        }
                    }
                }
                .contentMargins(.top, 4, for: .scrollContent)
                .disabled(busy)
                // As with a link to share: it isn't closed before the link is here to be seen
                .interactiveDismissDisabled(busy)
                .navigationTitle("Get files")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    if made == nil {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(busy) }
                        ToolbarItem(placement: .confirmationAction) {
                            if busy { ProgressView() } else {
                                Button("Make link") { make() }
                                    .disabled(title.isEmpty)
                                    .accessibilityIdentifier("sharedDropMake")
                            }
                        }
                    } else {
                        ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                    }
                }
                .problem($problem)
            }
        }

        private func works(_ made: SharedLinkMade) -> String {
            let until = made.expiresAt.map { "Works until \($0.asMoment)." } ?? ""
            guard made.isPrivate else { return until }
            return until + " This address only works on your home network or Tailscale. For someone outside, OneNAS needs a public address: \(FilesExtra.setAddress(owner: session.config?.me.owner == true))."
        }

        private func make() {
            guard !busy, !title.isEmpty else { return }
            busy = true
            Task {
                var link: SharedLinkMade?
                problem = await session.attempt { link = try await $0.dropLink(into: path, terms) }
                busy = false
                if let link { made = link }
            }
        }
    }

    /// What a link is to, in full, over what it lets people do; once it's made, how long it works
    /// and for whom. At the top, where a sheet of half the screen's height shows it too.
    struct SharedLinkHead: View {
        var name: String
        var words: String

        var body: some View {
            Section {
                VStack(alignment: .leading, spacing: 4) {
                    Text(name).font(.headline).foregroundStyle(Theme.ink)
                    Text(words).font(.subheadline).foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .listRowInsets(EdgeInsets(top: 0, leading: 20, bottom: 0, trailing: 20))
                .listRowBackground(Color.clear)
                .listRowSeparator(.hidden)
            }
            .listSectionSpacing(14)
        }
    }

    /// The link the NAS made, to read and to send on.
    struct SharedLinkRows: View {
        var made: SharedLinkMade
        var heading = "Link"
        @State private var copied = false

        var body: some View {
            Section {
                // In a well, since it's long and all of it matters
                Text(made.url)
                    .font(.footnote.monospaced())
                    .foregroundStyle(Theme.ink)
                    .textSelection(.enabled)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                if let link = URL(string: made.url) {
                    ShareLink(item: link) { SettingsLabel(title: "Send the link", icon: "square.and.arrow.up") }
                }
                Button {
                    UIPasteboard.general.string = made.url
                    copied = true
                } label: {
                    SettingsLabel(title: copied ? "Copied" : "Copy the link", icon: copied ? "checkmark" : "doc.on.doc")
                }
                .accessibilityIdentifier("sharedLinkCopy")
            } header: {
                Text(heading)
            }
        }
    }
}

extension FilesExtra.SharedLinkMade {
    /// Its address is one only this network, or Tailscale, can reach.
    @MainActor var isPrivate: Bool { URL(string: url)?.host.map { Session.isPrivate($0.lowercased()) } ?? false }
}
