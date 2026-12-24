import QuickLook
import SwiftUI

/// A locked folder, which only the owner is shown: a door that asks for the password, then the
/// folders and files inside, read off the disk as the web app's locked view reads them (nothing
/// in there is indexed, so there are no pictures, details or search). OneNAS keeps locked folders
/// open for ten minutes for this sign-in. The app holds no "open" of its own: it asks the NAS each
/// time the page shows and when the app is come back to, and what it can't ask about it doesn't
/// show. When the ten minutes are up it shuts without asking. It never keeps the password.
struct LockedFolderView: View {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var scenePhase
    var path: String
    @State private var inside: Loaded<FilesExtra.LockedState> = .waiting
    /// Which asking counts: an answer that comes after the folder was shut can't open it again.
    @State private var round = Round()
    @State private var problem: String?
    /// The file being fetched to look at, and how far that has got.
    @State private var wanted: FilesExtra.LockedFile?
    @State private var progress: Double?
    /// The fetched file, while it's being looked at.
    @State private var preview: URL?
    /// The narrowest a folder's tile may be, as in Files.
    @ScaledMetric(relativeTo: .subheadline) private var tileWidth: CGFloat = 158

    private var name: String { (path as NSString).lastPathComponent }

    private var isOpen: Bool {
        if case .here(.open) = inside { return true }
        return false
    }

    private var isAtDoor: Bool {
        if case .here(.shut) = inside { return true }
        return false
    }

    var body: some View {
        LoadedView(state: inside, retry: load) { state in
            switch state {
            case .shut:
                FilesExtra.LockedGate(name: name) { await load() }
            case .open(let listing):
                contents(listing)
            }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle(name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if isOpen {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Lock now") { lockNow() }
                        .accessibilityIdentifier("lockedLockNow")
                }
            }
        }
        .problem($problem)
        .quickLookPreview($preview)
        .onChange(of: preview) { was, now in
            // The preview closed: its file goes with it
            if now == nil, let was { FilesExtra.forgetLockedCopy(was) }
        }
        .task {
            // Nothing of a locked folder lies about from an earlier look
            if preview == nil { FilesExtra.forgetLockedCopies() }
            await look()
        }
        .task(id: wanted) { await fetch() }
        // The app is put away. Nothing of the folder is in the picture iOS takes of the app then, nor
        // there for whoever opens the app next, until the NAS has said that the folder is still open.
        // The door stays as it is: the password may be on its way from another app.
        .onReceive(NotificationCenter.default.publisher(for: UIScene.didEnterBackgroundNotification)) { note in
            if isAtDoor { return }
            if let scene = note.object as? UIWindowScene { FilesExtra.Curtain.shared.draw(over: scene) }
            var still = Transaction()
            still.disablesAnimations = true
            withTransaction(still) { cover() }
        }
        .onChange(of: scenePhase) { _, now in
            if now == .active, !isAtDoor { Task { await look() } }
        }
        // The ten minutes are up in front of whoever is looking, at the list or at a file from it. Or
        // it was locked again from a folder inside this one.
        .onChange(of: FilesExtra.LockedTime.shared.ends) { _, ends in
            guard ends == nil, isOpen else { return }
            if FilesExtra.LockedTime.shared.isSure { cover(with: .here(.shut)) } else { Task { await load() } }
        }
        // Left while a file was on its way: it isn't fetched again when the page comes back
        .onDisappear { wanted = nil }
    }

    // ---------------------------------------------------------------- what's inside

    private func contents(_ listing: FilesExtra.LockedListing) -> some View {
        Upkeep.Scroll {
            Text(listing.summary)
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .padding(.horizontal, 4)
                .accessibilityIdentifier("lockedSummary")
            if !listing.folders.isEmpty {
                // Tiles as Files draws a folder's, without the counts: OneNAS doesn't look inside
                TileGrid(least: tileWidth, spacing: 10) {
                    ForEach(listing.folders) { folder in
                        PageLink {
                            LockedFolderView(path: "\(path)/\(folder.name)")
                        } label: {
                            FolderTile(folder: BrowseFolder(name: folder.name, files: 0, bytes: 0), sizes: false)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            if !listing.files.isEmpty {
                Upkeep.Rows(items: listing.files, inset: 70) { file in row(file) }
            } else if listing.folders.isEmpty {
                VStack(spacing: 10) {
                    IconTile(icon: "folder", size: 52)
                    Text("Nothing here.").font(.headline).foregroundStyle(Theme.ink)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 28)
                .accessibilityElement(children: .combine)
            }
        }
        .refreshable { await load() }
    }

    /// A file: its ending on a tile, where a file OneNAS knows has its picture, then its name,
    /// its size and the day it last changed. A tap fetches it and shows it.
    private func row(_ file: FilesExtra.LockedFile) -> some View {
        let fetching = wanted?.id == file.id
        // A big file takes a while: a second tap on it stops it coming
        return Button { wanted = fetching ? nil : file } label: {
            HStack(spacing: 12) {
                Text(file.badge)
                    .font(.system(size: 11, weight: .bold))
                    .tracking(0.3)
                    .lineLimit(1)
                    .minimumScaleFactor(0.6)
                    .foregroundStyle(Theme.shared.accent)
                    .padding(.horizontal, 3)
                    .frame(width: 44, height: 44)
                    .background(Theme.shared.chip, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Theme.line.opacity(0.8)))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(file.name).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
                    Text([Words.size(file.size), Words.day(file.changed)].compactMap { $0 }.joined(separator: " · "))
                        .font(.footnote).foregroundStyle(Theme.muted).lineLimit(1)
                }
                Spacer(minLength: 8)
                if fetching {
                    HStack(spacing: 8) {
                        if let progress {
                            Text("\(Int((progress * 100).rounded()))%").font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                        } else {
                            ProgressView().controlSize(.small)
                        }
                        Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.muted)
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("Fetching the file")
                }
            }
            .cardRow()
        }
        .buttonStyle(.plain)
        .accessibilityHint(fetching ? "Stops fetching it" : "Fetches the file and shows it")
    }

    // ---------------------------------------------------------------- asking the NAS

    /// Shows what the folder is now. Unless that's open, the file that's being looked at or fetched
    /// goes with the list.
    private func show(_ now: Loaded<FilesExtra.LockedState>) {
        if case .here(.open) = now {
            FilesExtra.LockedTime.shared.wasOpen()
        } else {
            preview = nil
            wanted = nil
        }
        inside = now
    }

    /// Takes the list away, whatever answer is still on its way: until the NAS has been asked again,
    /// or for the door.
    private func cover(with now: Loaded<FilesExtra.LockedState> = .waiting) {
        _ = round.ask()
        show(now)
    }

    /// Coming back to the page: a list whose time is up doesn't wait on the screen for the answer.
    private func look() async {
        if isOpen, FilesExtra.LockedTime.shared.isUp { cover() }
        await load()
    }

    /// Asks what's inside. A NAS that says the folder is shut is an answer, not a failure: the page
    /// shows its door. Other pages keep what they had when the NAS can't be asked. This one doesn't:
    /// only the NAS knows whether it's still open.
    private func load() async {
        guard let client = session.client else { return }
        let mine = round.ask(), time = FilesExtra.LockedTime.shared, counting = time.isSure && !time.isUp
        var now: Loaded<FilesExtra.LockedState>
        do {
            guard await session.isBack() else {
                try Task.checkCancellation()
                throw APIError.unreachable("Your OneNAS isn't answering.")
            }
            now = .here(.open(try await client.lockedList(path)))
            // Said just before the time was up, and heard just after
            if counting, time.isUp { now = .here(.shut) }
        } catch is CancellationError {
            return round.takeBack(mine)
        } catch APIError.notSignedIn {
            preview = nil
            return session.ended(for: client)
        } catch {
            if case APIError.unreachable = error, session.client === client { session.wentQuiet() }
            now = Self.instead(of: error, name: name)
        }
        if round.isLast(mine) { show(now) }
    }

    /// What the page shows when the list couldn't be read: the door, or why there's nothing to show.
    nonisolated static func instead(of error: Error, name: String) -> Loaded<FilesExtra.LockedState> {
        if FilesExtra.isShut(error) { return .here(.shut) }
        if case APIError.notFound = error { return .failed("\(name) isn't there, or isn't locked any more.") }
        return .failed(error.localizedDescription)
    }

    /// Shuts the locked folders for this sign-in, as the web's "Lock now". The page shuts at once: it
    /// doesn't stay open for a NAS that takes its time, or isn't there.
    private func lockNow() {
        cover(with: .here(.shut))
        FilesExtra.LockedTime.shared.stop()
        FilesExtra.forgetLockedCopies()
        Task {
            guard let failed = await session.attempt({ try await $0.closeLocked() }) else { return }
            problem = "\(failed) Until the 10 minutes are up, locked folders can still be opened on this iPhone without a password."
        }
    }

    /// Fetches the file that was tapped, to show it. It lies in this iPhone's temporary folder
    /// only while it's looked at, and the work stops if the page goes away first.
    private func fetch() async {
        guard let file = wanted else { return }
        progress = nil
        var gone = false
        let failed = await session.attempt { client in
            do {
                let fetched = try await client.download(client.lockedFileURL(file.path), expecting: file.size, into: FilesExtra.roomForLockedLooks()) { progress = $0 }
                // Another file was tapped, or the page shut, just as it finished: it isn't shown then
                guard !Task.isCancelled, wanted == file else {
                    try? FileManager.default.removeItem(at: fetched)
                    throw CancellationError()
                }
                preview = try FilesExtra.lockedCopy(of: fetched, named: file.name)
            } catch where FilesExtra.isShut(error) {
                // The ten minutes ran out while the page was open
                cover(with: .here(.shut))
            } catch APIError.notFound {
                gone = true
                throw APIError.notFound("\(file.name) isn't there any more.")
            }
        }
        // It may be the whole folder that has gone, or that isn't locked any more: the page says so
        if gone { await load() }
        // `wanted` is somebody else's to set by now
        if Task.isCancelled || wanted != file { return }
        problem = failed
        // The last thing done: it ends this very task
        wanted = nil
    }
}

extension FilesExtra {
    /// The ten minutes, counted here too: a locked folder shuts when they're up, whatever lies over
    /// it and whether or not the NAS can be asked just then.
    @MainActor @Observable
    final class LockedTime {
        static let shared = LockedTime()
        /// When they're up. Nil once they are, and while no locked folder is open here.
        private(set) var ends: ContinuousClock.Instant?
        /// The NAS said when. If not, `ends` is only when to ask it again.
        private(set) var isSure = false
        @ObservationIgnored private var task: Task<Void, Never>?

        var isUp: Bool { ends.map { $0 <= .now } ?? true }

        /// The NAS opened the locked folders, for this long.
        func start(_ seconds: Double) { count(seconds, sure: true) }

        /// The NAS says they're open. When they were opened before the app was started, nobody here
        /// knows for how much longer: it's asked again every quarter of a minute.
        func wasOpen() {
            if isUp { count(15, sure: false) }
        }

        /// They were locked again from here.
        func stop() {
            task?.cancel()
            isSure = true
            ends = nil
        }

        private func count(_ seconds: Double, sure: Bool) {
            let end = ContinuousClock.now + .seconds(seconds)
            isSure = sure
            ends = end
            task?.cancel()
            task = Task {
                try? await Task.sleep(until: end)
                if !Task.isCancelled { ends = nil }
            }
        }
    }

    /// A locked folder's door: the web's words, a password field and Open. The password goes to
    /// the NAS and is forgotten at once; it's the NAS that remembers, for ten minutes, that this
    /// sign-in may look.
    struct LockedGate: View {
        @Environment(Session.self) private var session
        /// The folder's name, for the page's first line.
        var name: String
        /// Run once the NAS has opened the locked folders: the page reads the folder again.
        var opened: () async -> Void
        @State private var password = ""
        @State private var busy = false
        /// What the NAS said about the password that was tried.
        @State private var refused: String?
        @FocusState private var typing: Bool

        var body: some View {
            // It scrolls: a phone on its side with the keyboard up has little height left
            ScrollView {
                VStack(spacing: 18) {
                    VStack(spacing: 10) {
                        IconTile(icon: "lock.fill", size: 52)
                        Text("\(name) is locked")
                            .font(.title3.weight(.semibold))
                            .foregroundStyle(Theme.ink)
                            .multilineTextAlignment(.center)
                        Text("Enter your password to open locked folders on this iPhone for 10 minutes. What's inside isn't indexed, searched or shared.")
                            .font(.subheadline)
                            .foregroundStyle(Theme.muted)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                    VStack(alignment: .leading, spacing: 16) {
                        DoorField(label: "Password", focused: typing, focus: { typing = true }) {
                            SecureField("", text: $password)
                                .textContentType(.password)
                                .focused($typing)
                                .submitLabel(.go)
                                .onSubmit(open)
                                .accessibilityIdentifier("lockedPassword")
                        }
                        if let refused {
                            DoorNote(icon: "exclamationmark.triangle.fill", text: refused)
                        }
                        DoorButton(title: "Open", busy: busy, action: open)
                            .disabled(busy || password.isEmpty)
                            .accessibilityIdentifier("lockedOpen")
                    }
                    .card(padding: 20)
                }
                .frame(maxWidth: 420)
                .padding(.horizontal, 16)
                .padding(.top, 28)
                .padding(.bottom, 20)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .animation(.snappy(duration: 0.25), value: refused)
            .onDisappear { password = "" }
        }

        private func open() {
            // The password leaves for the NAS and the field is emptied in the same breath: it's
            // held nowhere after this function's own request
            let typed = password
            guard !typed.isEmpty, !busy else { return }
            password = ""
            busy = true
            refused = nil
            Task {
                let failed = await session.attempt { LockedTime.shared.start(try await $0.openLocked(password: typed)) }
                busy = false
                if let failed {
                    refused = failed
                    typing = true
                } else {
                    await opened()
                }
            }
        }
    }
}
