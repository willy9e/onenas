import SwiftUI

// What Files is built from beyond one folder's rows and tiles: the marks and the bar for selecting
// many files, the sheets that a selection and a folder's menu put up, and the strips that say how
// a change went. They share the name FilesExtra so none can collide with another page's.

// MARK: - Words and small values

extension FilesExtra {
    /// What's asked about the selected files on a sheet, with the files that were selected when it
    /// was: the sheet's words stay as they are while the selection is put away.
    struct BulkAsk: Identifiable {
        enum What { case move, album }

        var what: What
        var files: [Item]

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

    /// A page Files leads to that isn't one of the app's routes. It goes on the stack's path as
    /// they do. A page that's opened by a flag instead is dropped from the stack once another is
    /// pushed from it: from a shared folder, Back would skip the Shared page.
    enum Place: Hashable {
        case shared
        case locked(String)
        /// Pages other writers make: see HOOKS.
        case rename([Item]), combine([Item]), editPages(Item), ask(String), importing
    }

    /// How a folder was sorted before the choice moved to the web's name for it ("browse.sort"):
    /// what that starts as, so nobody's choice is lost.
    static var sortBefore: BrowseSort {
        BrowseSort(rawValue: UserDefaults.standard.string(forKey: "browseSort") ?? "") ?? .name
    }

    /// A folder's own name, without the folders it's in.
    static func name(_ path: String) -> String { path.split(separator: "/").last.map(String.init) ?? "Files" }

    /// "1 file", "1,204 files"
    static func files(_ n: Int) -> String { "\(n.formatted()) \(n == 1 ? "file" : "files")" }

    /// The title while files are being selected: how many are.
    static func selected(_ n: Int) -> String { n == 0 ? "Select files" : "\(n.formatted()) selected" }

    /// The web's question before many files go to the Trash.
    static func trashQuestion(_ n: Int) -> String { "Move \(files(n)) to the Trash?" }

    /// What came of a change to many files: the web's words for it and, when some of them
    /// wouldn't change, why the first one didn't.
    struct BulkResult: Equatable {
        var words: String
        var why: String?
    }

    /// Files moved to another folder. When none of them would, that's a failure, and says why.
    static func moved(_ reply: MoveReply) throws -> BulkResult {
        if reply.moved == 0 { try reply.checked() }
        let words = "Moved \(reply.moved.formatted())"
        guard let why = reply.errors.first else { return BulkResult(words: undoable(words)) }
        return BulkResult(words: "\(words); \(left(reply.errors)) couldn't move", why: why)
    }

    /// Files moved to the Trash, told the same way.
    static func trashed(_ reply: TrashReply) throws -> BulkResult {
        if reply.trashed == 0 { try reply.checked() }
        let words = "\(reply.trashed.formatted()) in the Trash"
        guard let why = reply.errors.first else { return BulkResult(words: words) }
        return BulkResult(words: "\(words); \(left(reply.errors)) couldn't go there", why: why)
    }

    /// How many wouldn't. The NAS names twenty of them at most, however many there were.
    private static func left(_ errors: [String]) -> String {
        errors.count < 20 ? errors.count.formatted() : "20 or more"
    }

    /// The web adds where a move or a new name can be undone, once the app has that page.
    static func undoable(_ words: String) -> String { hasMovesPage ? words + ". Undo it from History." : words }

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

// MARK: - HOOKS: pages other writers make

@MainActor
extension FilesExtra {
    // Files leads to a few pages that aren't its own. Each stays out of the menus while its hook
    // is nil. To wire one in, put what the comment beside it says in place of nil. They open over
    // the folder, on its stack, and the folder is read again when they're left.

    /// "Rename…": the selected files, renamed by a pattern. For accounts that may change files.
    static let renameMany: (@MainActor ([Item]) -> AnyView)? = nil      // { AnyView(RenameView(items: $0)) }

    /// "Combine into a PDF": two or more selected PDFs and pictures, as the pages of one. For
    /// accounts that may change files.
    static let combinePages: (@MainActor ([Item]) -> AnyView)? = nil    // { AnyView(PdfPagesView(items: $0)) }

    /// "Edit pages": the one PDF or picture that's selected. For accounts that may change files.
    static let editPages: (@MainActor (Item) -> AnyView)? = nil         // { AnyView(PdfPagesView(item: $0)) }

    /// "Ask": questions about one folder, by its path. For accounts that aren't kept to some folders.
    static let askAbout: (@MainActor (String) -> AnyView)? = nil        // { AnyView(AskView(folder: $0)) }

    /// "Import": a Google Takeout or an iCloud export, from the top of Files. The owner's.
    static let importHere: (@MainActor () -> AnyView)? = nil            // { AnyView(ImportView()) }
}

extension FilesExtra {
    /// The page at a place.
    struct PlaceView: View {
        var place: Place

        var body: some View {
            Group {
                switch place {
                case .shared: SharedView()
                case .locked(let path): LockedFolderView(path: path)
                case .rename(let files): FilesExtra.renameMany?(files)
                case .combine(let files): FilesExtra.combinePages?(files)
                case .editPages(let file): FilesExtra.editPages?(file)
                case .ask(let folder): FilesExtra.askAbout?(folder)
                case .importing: FilesExtra.importHere?()
                }
            }
            // As the app's own routes have it: behind every page, whatever the page is made of
            .background(Theme.bg.ignoresSafeArea())
        }
    }

    /// Whether the app has the web's History of moves, where a move is undone. Turn it on with that
    /// page, and what's said after a move or a new name ends as the web's does: "Undo it from History."
    static let hasMovesPage = false
}

// MARK: - A locked folder's file, while it's looked at

extension FilesExtra {
    /// Where a locked folder's file lies while it's being looked at: this iPhone's temporary
    /// folder. Nothing stays there: a file goes when its preview closes, and all of them when a
    /// locked folder is next opened or is locked again.
    private static var lockedLooks: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("LockedLooks", isDirectory: true)
    }

    /// Gives a fetched file its own name back, in a folder of its own, so the preview knows what
    /// kind of file it is. iOS keeps it unreadable while the iPhone is locked.
    static func lockedCopy(of fetched: URL, named name: String) throws -> URL {
        let folder = lockedLooks.appendingPathComponent(UUID().uuidString, isDirectory: true)
        let place = folder.appendingPathComponent(name.replacingOccurrences(of: "/", with: "_"))
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try FileManager.default.moveItem(at: fetched, to: place)
        } catch {
            try? FileManager.default.removeItem(at: fetched)
            try? FileManager.default.removeItem(at: folder)
            throw error
        }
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
}

// MARK: - Strips at the foot of a page

private extension View {
    /// The strip the playing song and the files being sent have above the tab bar: a card with a
    /// hairline edge, no wider than reads well.
    func footStrip() -> some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        return background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 12).padding(.bottom, 6)
    }
}

extension FilesExtra {
    /// What the web app says in a toast after a change ("3 in the Trash", "Shared"): a line of
    /// words on a strip at the foot of the page.
    struct BulkNote: View {
        var words: String

        var body: some View {
            Text(words)
                .font(.subheadline)
                .foregroundStyle(Theme.ink)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 14).padding(.vertical, 11)
                .footStrip()
                .accessibilityAddTraits(.isStaticText)
        }
    }

    /// Shows the words at the foot of a page for a few seconds, reads them out, then clears them.
    struct BulkNoteHolder: ViewModifier {
        @Binding var words: String?

        func body(content: Content) -> some View {
            content
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    ZStack {
                        if let words { BulkNote(words: words).transition(.opacity) }
                    }
                    .animation(.easeOut(duration: 0.2), value: words)
                }
                .task(id: words) {
                    guard let said = words else { return }
                    // VoiceOver is on the button that was pressed, and wouldn't otherwise say that anything came of it
                    AccessibilityNotification.Announcement(said).post()
                    try? await Task.sleep(for: .seconds(4))
                    // Clearing them is the last thing done: it ends this very wait
                    if !Task.isCancelled { words = nil }
                }
        }
    }
}

extension View {
    /// What a change did, said at the foot of this page for a few seconds: the web app's toast.
    func bulkNote(_ words: Binding<String?>) -> some View { modifier(FilesExtra.BulkNoteHolder(words: words)) }
}

// MARK: - Selecting many

extension FilesExtra {
    /// The mark on a file while files are being selected: a ring, filled with a tick once the
    /// file is picked.
    struct BulkMark: View {
        var on: Bool
        /// It lies on a picture (a grid's tile), and gets a backing so it shows on any picture.
        var overPicture = false

        var body: some View {
            let ring = overPicture ? Theme.ink.opacity(0.55) : Theme.muted.opacity(0.7)
            Image(systemName: on ? "checkmark.circle.fill" : "circle")
                .font(.system(size: 22))
                .symbolRenderingMode(.palette)
                .foregroundStyle(on ? Theme.shared.accentInk : ring, on ? Theme.shared.accent : ring)
                .background {
                    if overPicture { Circle().fill(Theme.card.opacity(0.85)).padding(1) }
                }
                .accessibilityHidden(true)
        }
    }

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
                Image(systemName: icon).font(.system(size: 19, weight: .medium)).frame(height: 22)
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
        }

        /// How many files were asked for since it was last idle, and how many of those it's done with.
        private(set) var total = 0
        private(set) var done = 0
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
                    if !Self.isHere(file) { try await Offline.shared.keep(file, from: client) }
                    kept += 1
                    triedAgain = false
                } catch is CancellationError {
                    break
                } catch APIError.notSignedIn {
                    if session.client === client { session.ended() }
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
            }
            waiting = []
            busy = false
            task = nil
            guard session.client === client, client.token != nil else { return }
            finish(stopped: Task.isCancelled)
        }

        private func finish(stopped: Bool) {
            var words = FilesExtra.kept(kept, of: total)
            if !stopped, kept < total, let why { words += ". \(why)" }
            let now = Outcome(words: words, short: !stopped && kept < total)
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
                    ProgressView(value: Double(keeper.done), total: Double(max(keeper.total, 1)))
                        .tint(Theme.shared.accent).frame(width: 60)
                    words(keeper.total == 1 ? "Keeping 1 file on this iPhone…"
                                            : "Keeping \(min(keeper.done + 1, keeper.total).formatted()) of \(keeper.total.formatted()) on this iPhone…")
                    button("Stop") { keeper.stop() }
                        .accessibilityLabel("Stop keeping files on this iPhone")
                        .accessibilityIdentifier("browseKeepStop")
                }
            } else if let outcome = keeper.outcome, keeper.client === session.client {
                strip(tall: !outcome.short) {
                    Image(systemName: outcome.short ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                        .foregroundStyle(outcome.short ? Theme.warn : Theme.shared.accent)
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
            Button(title, action: action)
                .font(.subheadline.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                .frame(minWidth: 44, minHeight: 44)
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
            Upkeep.Flow(spacing: 6, lineSpacing: 0) {
                ForEach(Self.above(path)) { step in
                    HStack(spacing: 6) {
                        Button { open(step.path) } label: {
                            Text(step.name)
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(Theme.shared.accent)
                                .lineLimit(1)
                                .frame(minHeight: 36)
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

// MARK: - Adding many files to an album

extension FilesExtra {
    /// Pick an album for the selected files, or name a new one: the web's "Add N to an album".
    /// Only albums this account may add to are offered: its own, and ones shared with it whose
    /// owner lets others add.
    struct BulkAlbumChooser: View {
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        var items: [Int]
        /// Told what happened, in the web's words, once the files are in.
        var done: (String) -> Void
        @State private var albums: Loaded<[FileAlbum]> = .waiting
        @State private var name = ""
        @State private var busy = false
        @State private var problem: String?

        private var newName: String { name.trimmingCharacters(in: .whitespaces) }

        var body: some View {
            NavigationStack {
                LoadedView(state: albums, retry: load, onItsOwn: true) { all in
                    let open = all.filter(\.takesFiles)
                    CardList {
                        Section {
                            if open.isEmpty {
                                CardEmpty(icon: "rectangle.stack", text: "No albums to add to yet. Name one below and these files start it.")
                            }
                            ForEach(open) { album in
                                Button { add(to: album) } label: { row(album) }
                            }
                        }
                        Section("New album") {
                            TextField("New album's name", text: $name)
                                .accessibilityIdentifier("bulkAlbumName")
                            Button("Create and add") { create() }
                                .disabled(newName.isEmpty)
                                .accessibilityIdentifier("bulkAlbumCreate")
                        }
                    }
                    .disabled(busy)
                }
                .navigationTitle("Add \(items.count.formatted()) to an album")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
                .problem($problem)
                .task { await load() }
            }
        }

        /// An album as Albums lists it: its cover, its name, and how much is in it.
        private func row(_ album: FileAlbum) -> some View {
            HStack(spacing: 12) {
                BulkAlbumCover(album: album)
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.name).foregroundStyle(Theme.ink)
                    Text([FilesExtra.files(album.files), album.sharedBy.map { "Shared by \($0)" }].compactMap { $0 }.joined(separator: " · "))
                        .font(.footnote).foregroundStyle(Theme.muted)
                }
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }

        private func add(to album: FileAlbum) {
            send { client in
                let added = try await client.bulkAdd(items, toAlbum: album.id)
                return "Added \(added.formatted()) to \(album.name)"
            }
        }

        private func create() {
            let name = newName
            guard !name.isEmpty else { return }
            send { client in
                try await client.newAlbum(name, items: items)
                return "Made the album \(name)"
            }
        }

        /// Sends one of the two, once. The sheet goes when the NAS has taken it.
        private func send(_ work: @escaping (OneNASClient) async throws -> String) {
            guard !busy else { return }
            busy = true
            Task {
                var words: String?
                problem = await session.attempt { words = try await work($0) }
                busy = false
                if let words {
                    done(words)
                    dismiss()
                }
            }
        }

        private func load() async {
            await session.load($albums) { try await $0.photoAlbums() }
        }
    }

    /// An album's cover on a chooser's row, by the Albums page's rule: for an account that blurs
    /// sensitive pictures nothing is drawn until the NAS has said whether this is one, and one it
    /// won't answer for isn't shown.
    struct BulkAlbumCover: View {
        @Environment(Session.self) private var session
        var album: FileAlbum
        /// What the NAS said about the picture. Nil until it has, and when it wouldn't.
        @State private var sensitive: Bool?
        @State private var asked = false

        var body: some View {
            let blurs = album.cover != nil && (session.config?.sensitiveMode ?? .blur) == .blur
            PhotoTile(url: blurs && asked && sensitive == nil ? nil : url, veiled: blurs && sensitive == true, tapShows: false,
                      held: blurs && !asked, icon: "rectangle.stack", corner: 8)
                .frame(width: 44, height: 44)
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Theme.line.opacity(0.8)))
                .accessibilityHidden(true)
                .task {
                    guard blurs, !asked, let cover = album.cover, let client = session.client else { return }
                    let answer = await client.isSensitive(item: cover, in: album.id, mine: album.mine)
                    if Task.isCancelled { return }
                    sensitive = answer
                    asked = true
                }
        }

        /// One that was shared is asked for through its album, which is the permission: the file may
        /// be in a folder this account can't open.
        private var url: URL? {
            guard let client = session.client, let cover = album.cover else { return nil }
            return album.mine ? client.thumbURL(cover) : client.albumThumbURL(album.id, item: cover)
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
                                SettingsEmpty(icon: "person.2", title: "No other accounts yet",
                                              text: "There are no other accounts on this NAS yet. The owner adds them in NAS settings, under People & sharing.")
                            }
                        } else {
                            Section {
                                ForEach(shared.users) { account in
                                    if has.contains(account.id) {
                                        row(account, detail: "Sees this folder already") { Image(systemName: "checkmark").foregroundStyle(Theme.muted).accessibilityHidden(true) }
                                            .accessibilityElement(children: .combine)
                                    } else {
                                        Button { pick(account.id) } label: { row(account) { BulkMark(on: chosen.contains(account.id)) } }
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
        var path: String
        @State private var terms = SharedLinkTerms()
        @State private var made: SharedLinkMade?
        @State private var busy = false
        @State private var problem: String?

        private var owner: Bool { session.config?.me.owner == true }

        var body: some View {
            NavigationStack {
                CardForm {
                    Section {
                        SettingsNote(text: "Anyone with the link can see the files in this folder (and its folders) without signing in, until the link ends. \(owner ? "You" : "The owner") can turn it off any time in NAS settings, under People & sharing.")
                    }
                    if let made {
                        SharedLinkRows(made: made, words: works(made))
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
                            TextField("Receipts for the driveway job", text: $terms.note)
                                .atMost(200, $terms.note)
                                .accessibilityIdentifier("sharedLinkNote")
                        }
                    }
                }
                .disabled(busy)
                .navigationTitle("Share “\(FilesExtra.name(path))”")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    if made == nil {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Make link") { make() }
                                .disabled(busy)
                                .accessibilityIdentifier("sharedLinkMake")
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
            let until = made.expiresAt.map { "Works until \($0.formatted(date: .abbreviated, time: .shortened))." } ?? "Works until you turn it off."
            guard made.isPrivate else { return until }
            return until + " This address only works for people on your Tailscale network or home network. If OneNAS has a public address, \(FilesExtra.setAddress(owner: owner))."
        }

        private func make() {
            guard !busy else { return }
            busy = true
            Task {
                var link: SharedLinkMade?
                problem = await session.attempt { link = try await $0.shareLink(to: path, terms) }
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
                    Section {
                        SettingsNote(text: "Files go into \(path). They only see a page to send files, never what's in the folder.")
                    }
                    if let made {
                        SharedLinkRows(made: made, heading: "Send them this", words: works(made))
                    } else {
                        Section("What it's for (they see this)") {
                            TextField("Move-in photos for 12 Oak St", text: $terms.title)
                                .atMost(120, $terms.title)
                                .accessibilityIdentifier("sharedDropTitle")
                        }
                        Section("A note for them (optional)") {
                            TextField("Note", text: $terms.note)
                                .atMost(500, $terms.note)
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
                .disabled(busy)
                .navigationTitle("Get files from someone")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    if made == nil {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Make link") { make() }
                                .disabled(busy || title.isEmpty)
                                .accessibilityIdentifier("sharedDropMake")
                        }
                    } else {
                        ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                    }
                }
                .problem($problem)
            }
        }

        private func works(_ made: SharedLinkMade) -> String {
            let until = made.expiresAt.map { "Works until \($0.formatted(date: .abbreviated, time: .shortened))." } ?? ""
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

    /// The link the NAS made, to read and to send on.
    struct SharedLinkRows: View {
        var made: SharedLinkMade
        var heading = "Link"
        /// Under it: how long it works, and for whom.
        var words: String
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
            } footer: {
                Text(words)
            }
        }
    }
}

extension FilesExtra.SharedLinkMade {
    /// Its address is one only this network, or Tailscale, can reach.
    @MainActor var isPrivate: Bool { URL(string: url)?.host.map { Session.isPrivate($0.lowercased()) } ?? false }
}
