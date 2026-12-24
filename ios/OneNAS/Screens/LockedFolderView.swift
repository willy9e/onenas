import QuickLook
import SwiftUI

/// A locked folder, which only the owner is shown: a door that asks for the password, then the
/// folders and files inside, read off the disk as the web app's locked view reads them (nothing
/// in there is indexed, so there are no pictures, details or search). OneNAS keeps locked folders
/// open for ten minutes for this sign-in. The app holds no "open" of its own: each time the page
/// shows, or the app is come back to, it asks the NAS, and it never keeps the password.
struct LockedFolderView: View {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var scenePhase
    var path: String
    @State private var inside: Loaded<FilesExtra.LockedState> = .waiting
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
            await load()
        }
        .task(id: wanted) { await fetch() }
        .onChange(of: scenePhase) { _, now in
            // The ten minutes may have run out while the app was away: the door is back then
            if now == .active, isOpen { Task { await load() } }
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
                        NavigationLink {
                            LockedFolderView(path: "\(path)/\(folder.name)").background(Theme.bg.ignoresSafeArea())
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

    /// Asks what's inside. A NAS that says the folder is shut is an answer, not a failure: the
    /// page shows its door.
    private func load() async {
        await session.load($inside) { client in
            do {
                let listing = try await client.lockedList(path)
                return .open(listing)
            } catch where FilesExtra.isShut(error) {
                return .shut
            } catch APIError.notFound {
                throw APIError.notFound("\(name) isn't there, or isn't locked any more.")
            }
        }
    }

    /// Shuts the locked folders for this sign-in, as the web's "Lock now".
    private func lockNow() {
        Task {
            problem = await session.attempt { try await $0.closeLocked() }
            if preview == nil { FilesExtra.forgetLockedCopies() }
            await load()
        }
    }

    /// Fetches the file that was tapped, to show it. It lies in this iPhone's temporary folder
    /// only while it's looked at, and the work stops if the page goes away first.
    private func fetch() async {
        guard let file = wanted, let client = session.client else { return }
        progress = nil
        do {
            let fetched = try await client.download(client.lockedFileURL(file.path), expecting: file.size) { progress = $0 }
            if Task.isCancelled {
                try? FileManager.default.removeItem(at: fetched)
                return
            }
            preview = try FilesExtra.lockedCopy(of: fetched, named: file.name)
        } catch is CancellationError {
            return      // another file was tapped, or the page went: `wanted` is theirs to set
        } catch APIError.notSignedIn {
            session.ended()
        } catch where FilesExtra.isShut(error) {
            // The ten minutes ran out while the page was open
            inside = .here(.shut)
        } catch {
            problem = error.localizedDescription
        }
        // The last thing done: it ends this very task
        wanted = nil
    }
}

extension FilesExtra {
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
                let failed = await session.attempt { try await $0.openLocked(password: typed) }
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
