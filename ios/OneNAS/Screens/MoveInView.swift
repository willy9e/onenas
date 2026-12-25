import SwiftUI
import UniformTypeIdentifiers

/// Moving to a new NAS, and putting a backup back: the web app's Settings, Backups, "Move to a new
/// NAS". The old NAS gives one file with everything OneNAS knows. The new one takes it, and then waits
/// until the files themselves are there too, since a scan before that would forget every one it can't
/// find. For the owner.
struct MoveInView: View {
    @Environment(Session.self) private var session
    /// Opened while this NAS is being set up: it's the new one, with nothing yet to take elsewhere.
    var isNew = false
    @State private var move: Loaded<MoveState> = .waiting
    @State private var round = Round()
    /// What the password is being asked for, and what has been typed of it.
    @State private var question: Question?
    @State private var password = ""
    /// The backup on this iPhone, until it's saved somewhere.
    @State private var copy: BackupCopy?
    /// How much of a backup has come from the NAS, or gone to it, while one is on its way.
    @State private var fetched: Double?
    @State private var sent: Double?
    @State private var work: Task<Void, Never>?
    /// The file the NAS has been given on this visit, until it's put in place. Who thought better of it
    /// at the question for the password needn't send it all again.
    @State private var received: String?
    @State private var saving = false
    @State private var picking = false
    @State private var allBackups = false
    /// Where a folder of the old NAS's is now, by its old name.
    @State private var places: [String: String] = [:]
    /// The NAS is being told that the files are here.
    @State private var starting = false
    @State private var asksAnyway = false
    @State private var problem: String?
    @State private var said: Said?

    var body: some View {
        LoadedView(state: move, retry: load) { move in
            Upkeep.Scroll(most: 760) {
                standing(move)
                if move.waiting { files(of: move) }
                // Each card has its own of iOS's file pickers: of two on one view, only one opens
                if !isNew {
                    TitledCard(title: "1. On the old NAS") { leaving(move) }
                        .fileMover(isPresented: $saving, file: copy?.file) { result in
                            switch result {
                            case .success: (copy, said) = (nil, Said("Saved"))
                            case .failure(let error): problem = error.localizedDescription
                            }
                        }
                }
                TitledCard(title: isNew ? "Bring everything over" : "2. On the new NAS") { arriving(move) }
                    // Any file: iOS has no name for a backup's kind, and greys out what it doesn't know
                    .fileImporter(isPresented: $picking, allowedContentTypes: [.item]) { result in
                        switch result {
                        case .success(let file): send(file)
                        case .failure(let error): problem = error.localizedDescription
                        }
                    }
            }
            .pulledDown { await load() }
            .keepsCurrent(every: 3, while: move.isBusy, load)
        }
        .navigationTitle(isNew ? "Moving from another NAS" : "Move to a new NAS")
        .problem($problem)
        .said($said)
        .task { await load() }
        .alert(question?.title ?? "", isPresented: Binding(get: { question != nil }, set: { if !$0 { question = nil } }), presenting: question) { what in
            SecureField("Your OneNAS password", text: $password)
            Button(what.yes) { confirmed(what) }.disabled(password.isEmpty)
            Button("Cancel", role: .cancel) { password = "" }
        } message: { what in
            Text("\(what.text)\n\nType your OneNAS password, to be sure it's you.")
        }
    }

    // ---------------------------------------------------------------- how it stands

    @ViewBuilder private func standing(_ move: MoveState) -> some View {
        let words = move.status?.message ?? ""
        if move.status?.state == "failed" {
            Upkeep.Notice(icon: "exclamationmark.triangle.fill", text: words.isEmpty ? "The backup couldn't be restored." : words, warn: true) { EmptyView() }
        } else if move.isBusy {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                ProgressView().accessibilityHidden(true)
                Text("\(words.isEmpty ? "Restoring" : words)… When it's done, sign in with the password from \(Self.password(after: words)).")
                    .font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .card(padding: 16)
            .accessibilityElement(children: .combine)
        }
    }

    // ---------------------------------------------------------------- the files, after a restore

    /// The most folders in the list, as on the web.
    private static let most = 40

    private func files(of move: MoveState) -> some View {
        TitledCard(title: "Restored. Are your files on this NAS too?", warn: true) {
            quiet("OneNAS isn't scanning yet, because it would forget the tags of every file it can't find. About \(move.found)% of them are here now. Copy your files into the same folders as before (inside \(move.dataRoot)), then press the button.")
            Upkeep.Lines(leading: true) {
                ForEach(move.folders.prefix(Self.most)) { row($0, in: move) }
            }
            if move.folders.count > Self.most { quiet("And \(Upkeep.count(move.folders.count - Self.most, "more folder", "more folders")).") }
            Flow {
                Button("Look again") { Task { await load() } }
                    .buttonStyle(.quiet)
                Button(Self.startWords(found: move.found)) { ready() }
                    .buttonStyle(.primary)
                    .confirmationDialog("Only about \(move.found)% of the files are here. OneNAS forgets the others, with their tags. Go on?",
                                        isPresented: $asksAnyway, titleVisibility: .visible) {
                        Button("Start scanning anyway", role: .destructive) { Task { await start(anyway: true) } }
                    }
            }
            .disabled(starting)
        }
    }

    private func row(_ folder: MoveState.Folder, in move: MoveState) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(folder.folder.isEmpty ? "Files at the top" : folder.folder).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
            Text(Self.words(for: folder)).font(.footnote).foregroundStyle(folder.found < 50 ? Theme.warn : Theme.muted)
            if folder.isLost {
                Upkeep.SideBySide {
                    Text("Now in").font(.subheadline).foregroundStyle(Theme.muted)
                    Upkeep.Choice(name: "Where \(folder.folder) is now", value: Binding(get: { places[folder.folder] ?? "" }, set: { places[folder.folder] = $0 }),
                                  options: [(value: "", label: "the same place")] + move.here.map { (value: $0, label: $0) }, bare: true)
                }
            }
        }
        .wordsColumn()
    }

    /// "1,204 files · about 40% here"
    nonisolated static func words(for folder: MoveState.Folder) -> String {
        "\(Upkeep.count(folder.files, "file", "files")) · " + (folder.found >= 99 ? "here" : folder.found > 0 ? "about \(folder.found)% here" : "not found")
    }

    nonisolated static func startWords(found: Int) -> String { found >= 95 ? "They're here: start scanning" : "Start scanning anyway" }

    // ---------------------------------------------------------------- the old NAS

    @ViewBuilder private func leaving(_ move: MoveState) -> some View {
        quiet("Download one file with everything OneNAS knows: tags, albums, people, accounts, reminders and settings. It holds private details, so keep it somewhere safe. Your own files aren't in it: copy those to the new NAS yourself, in the same folders.")
        if let copy {
            VStack(alignment: .leading, spacing: 3) {
                Text(copy.file.lastPathComponent).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                Text("Not saved yet. It goes when you leave this page.").font(.footnote).foregroundStyle(Theme.warn)
            }
            .wordsColumn()
            .accessibilityElement(children: .combine)
            Flow {
                Button("Save it…") { saving = true }.buttonStyle(.primary)
                Button("Don't keep it") { self.copy = nil }.buttonStyle(.quiet)
            }
        } else if let fetched {
            onItsWay("Fetching", fetched)
        } else if let newest = move.backups.first {
            Button { question = .fetch } label: {
                Label("Download the backup from \(Self.when(newest, inLine: true)) (\(Words.size(newest.bytes) ?? ""))", systemImage: "arrow.down.circle")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.primary)
            .disabled(sent != nil)
            .accessibilityIdentifier("moveFetch")
        } else {
            Text("There's no backup yet. Press Back up now first.").font(.footnote).foregroundStyle(Theme.ink)
            TextLink("Backups", to: Page.status.route)
        }
    }

    // ---------------------------------------------------------------- the new NAS

    @ViewBuilder private func arriving(_ move: MoveState) -> some View {
        quiet(isNew ? "On the old NAS, open Settings → Backups → Move to a new NAS and download its backup (onenas-….dump). Choose that file here, then sign in with your old password."
              : "Install OneNAS there, then give it that file here, on this same page. It takes the place of what that OneNAS has now. Then sign in with your old password.")
        if !move.online {
            Text("The backup service isn't running on this NAS, and it does the restoring. Run install.sh once to add it.")
                .font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
        } else if let sent {
            onItsWay("Sending", sent)
        } else {
            Group {
                Button { picking = true } label: { Label("Choose the backup file…", systemImage: "arrow.up.circle") }
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("movePick")
                if let received, !move.isBusy {
                    TextButton("Restore from \(received)") { question = .restoreSent(name: received) }
                }
                if !move.backups.isEmpty { ownBackups(move.backups) }
            }
            .disabled(move.isBusy || fetched != nil)
            if let words = Self.wayBack(move) {
                VStack(alignment: .leading, spacing: 4) {
                    quiet(words)
                    let again = move.wentBack == true
                    TextButton(again ? "Go to it again" : "Go back to it") { question = .undo(again: again) }
                        .accessibilityLabel(again ? "Go to the restored backup again" : "Go back to what was here before")
                }
            }
        }
    }

    /// What's said beside "Go back to it", in the web's words, or nil where no way back is offered: while a
    /// backup is taking its place, and where nothing from before is kept. A newer NAS says whether it is. An
    /// older one keeps it right after a restore that worked, and says nothing of it later.
    nonisolated static func wayBack(_ move: MoveState) -> String? {
        let done = move.status?.state == "done", settling = move.isSettling && move.wentBack != nil
        guard !move.isBusy || settling, move.kept ?? done else { return nil }
        let again = move.wentBack == true
        // Its message is on the page already, in red
        if move.status?.stuck == true { return "\(again ? "The backup you restored" : "What was here before") is kept." }
        return done || settling ? "\(move.status?.message ?? "Restored"). \(again ? "The backup you restored" : "What was here before") is kept."
            : "\(again ? "The backup from" : "What was here before") an earlier restore is still kept."
    }

    /// Going back to what was here before a restore, it's the password from then. The NAS's words tell which it is.
    nonisolated static func password(after words: String) -> String {
        words.contains("what was here before") || words.contains("before the restore") ? "before the restore" : "the backup"
    }

    @ViewBuilder private func ownBackups(_ backups: [Backups.File]) -> some View {
        Button { withAnimation(.snappy) { allBackups.toggle() } } label: {
            HStack(spacing: 8) {
                Text(backups.count == 1 ? "Or put back the backup on this NAS" : "Or put back one of the \(backups.count.formatted()) backups on this NAS")
                    .font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                    .rotationEffect(.degrees(allBackups ? 90 : 0))
                    .accessibilityHidden(true)
            }
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.vertical, -12)
        .accessibilityValue(allBackups ? "Open" : "Closed")
        if allBackups {
            Upkeep.Lines(leading: true) {
                ForEach(backups, id: \.file) { one in
                    NameAndAmount {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(Self.when(one)).font(.subheadline).foregroundStyle(Theme.ink)
                            Text(Words.size(one.bytes) ?? "").font(.footnote).foregroundStyle(Theme.muted)
                        }
                        .accessibilityElement(children: .combine)
                    } amount: {
                        TextButton("Put back") { question = .putBack(one.file) }
                            .accessibilityLabel("Put back the backup from \(Self.when(one, inLine: true))")
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- pieces

    private func quiet(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }

    /// A backup on its way, how much of it is through, and a way to call it off.
    private func onItsWay(_ doing: String, _ share: Double) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            NameAndAmount {
                Text("\(doing) \(Int((share * 100).rounded()))%").font(.subheadline).monospacedDigit().foregroundStyle(Theme.ink)
            } amount: {
                TextButton("Stop") { work?.cancel() }
            }
            Meter(share: share, warns: false)
        }
    }

    /// "Today 3:00 AM", "Dec 3 3:00 AM". `inLine` is for the middle of a line: "today 3:00 AM".
    nonisolated static func when(_ backup: Backups.File, inLine: Bool = false) -> String {
        Upkeep.dayTime(Upkeep.moment("\(backup.day)T\(backup.time)"), inLine: inLine) ?? "\(backup.day) \(backup.time)"
    }

    /// What the password is asked for.
    enum Question: Equatable {
        case fetch
        /// One of this NAS's own backups, by its name.
        case putBack(String)
        case restoreSent(name: String)
        case undo(again: Bool)

        var title: String {
            switch self {
            case .fetch: "Download everything OneNAS knows"
            case .putBack: "Put this backup back?"
            case .restoreSent: "Restore from this file?"
            case .undo(let again): again ? "Go to the restored backup again?" : "Go back to what was here?"
            }
        }

        var text: String {
            switch self {
            case .fetch: "The file has your accounts and saved keys in it. Keep it private, and delete it once the new NAS is running."
            case .putBack: "OneNAS goes back to how it was then: tags, albums, settings and accounts from after it are gone from view, but kept, so you can go back. Your files aren't touched."
            case .restoreSent(let name): "Everything OneNAS on this NAS knows now is replaced by what's in \(name). What was here is kept, so you can go back. Your files aren't touched."
            case .undo(let again): again ? "The backup you restored takes the place of what OneNAS has now, which is kept, so you can go back to it."
                : "The backup you restored makes way for what OneNAS had before it."
            }
        }

        var yes: String { self == .fetch ? "Download" : "Put it back" }

        /// What the NAS calls it. Nothing for the download, which restores nothing.
        var asked: String? {
            switch self {
            case .fetch: nil
            case .putBack(let name): name
            case .restoreSent: "upload"
            case .undo: "undo"
            }
        }
    }

    // ---------------------------------------------------------------- doing it

    private func load() async {
        let isRestoring = move.value?.isBusy == true
        await session.load($move, round: $round) { try await $0.moveState() }
        // Every sign-in went with what was here, and this one too: the session has ended by itself. The password
        // went as well, and a few tries with that one would lock this iPhone out for a while
        if isRestoring, session.notice != nil { session.notice = "OneNAS is back as it was. Sign in with the password it had then." }
    }

    private func confirmed(_ what: Question) {
        let typed = password
        (question, password) = (nil, "")
        guard let asked = what.asked else { return fetch(with: typed) }
        // What comes up while the question is still going away may never be seen
        let gone = ContinuousClock.now + .milliseconds(600)
        Task {
            var started = false
            let why = await session.attempt {
                try await $0.restore(asked, password: typed)
                started = true
            }
            try? await Task.sleep(until: gone)
            problem = why
            if started { (said, received) = (Said("Started"), nil) }
            await load()
        }
    }

    private func fetch(with password: String) {
        let size = move.value?.backups.first?.bytes
        let gone = ContinuousClock.now + .milliseconds(600)
        fetched = 0
        work = Task {
            Awake.stay(true, for: "a backup")
            defer { Awake.stay(false, for: "a backup") }
            var got: BackupCopy?
            let why = await session.attempt { client in
                let backup = try await client.backupToFetch(password: password)
                let copy = try BackupCopy(named: backup.name)
                let part = try await client.download(backup.url, expecting: size, into: copy.folder) { fetched = $0 }
                try FileManager.default.moveItem(at: part, to: copy.file)
                got = copy
            }
            fetched = nil
            copy = got
            try? await Task.sleep(until: gone)
            problem = why
            if got != nil { saving = true }
        }
    }

    private func send(_ file: URL) {
        let gone = ContinuousClock.now + .milliseconds(600)
        sent = 0
        work = Task {
            Awake.stay(true, for: "a backup")
            defer { Awake.stay(false, for: "a backup") }
            // A file picked from another app is only lent
            let isLent = file.startAccessingSecurityScopedResource()
            defer { if isLent { file.stopAccessingSecurityScopedResource() } }
            var arrived = false
            var why: String?
            switch await Self.isBackup(file) {
            case true?:
                why = await session.attempt {
                    // Word of how far it is can come after the last of it has gone
                    try await $0.sendBackup(file) { share in if let now = sent { sent = max(now, share) } }
                    arrived = true
                }
            case false?: why = "That isn't a OneNAS backup. Pick the file named onenas-….dump"
            case nil: why = "This iPhone couldn't read that file. If it's in iCloud, that needs an internet connection."
            }
            sent = nil
            await load()
            try? await Task.sleep(until: gone)
            problem = why
            if arrived {
                received = file.lastPathComponent
                question = .restoreSent(name: file.lastPathComponent)
            }
        }
    }

    /// Whether a file begins as every backup does, or nil when it can't be read. The NAS looks too, but
    /// a film picked by mistake would be on its way to it for a while first.
    nonisolated static func isBackup(_ file: URL) async -> Bool? {
        // Away from the screen: one that's in iCloud is fetched to be read
        await Task.detached {
            guard let open = try? FileHandle(forReadingFrom: file) else { return nil }
            defer { try? open.close() }
            guard let start = try? open.read(upToCount: 5) ?? Data() else { return nil }
            return start == Data("PGDMP".utf8)
        }.value
    }

    /// The files are said to be here. First the NAS hears which folders have another name now, and looks again.
    private func ready() {
        starting = true
        Task {
            defer { starting = false }
            let (order, circle) = Self.inOrder(places, of: move.value?.folders ?? [])
            var stuck = false
            let why = await session.attempt { client in
                // What has been told isn't told again: it would take along what has since come to that name
                if order.count + circle.count > 1, try await client.movedFolders(order + circle) {
                    for one in order + circle { places[one.old] = nil }
                    return
                }
                guard circle.isEmpty else { stuck = true; return }
                for one in order {
                    try await client.movedFolder(one.old, isNow: one.new)
                    places[one.old] = nil
                }
            }
            await load()
            problem = why ?? (stuck ? Self.swapped(circle) : nil)
            guard problem == nil, let now = move.value, now.waiting else { return }
            if now.found < 95 { asksAnyway = true } else { await start(anyway: false) }
        }
    }

    /// A folder's name in the backup, and the one it has here.
    typealias Moved = (old: String, new: String)

    /// What the NAS is to hear of folders that have another name now. What was chosen for one whose files have
    /// come to their old place since doesn't hold any more, and isn't on the page either. One that has made
    /// room for another ("Pictures" is "Old pictures" now, and "Photos" is "Pictures") goes first, or the
    /// other's files would be taken for its own and go on with it. `circle` is what no order can tell, one
    /// at a time: folders that have taken each other's names, and those that wait for one of them.
    nonisolated static func inOrder(_ places: [String: String], of folders: [MoveState.Folder]) -> (order: [Moved], circle: [Moved]) {
        let lost = Set(folders.filter(\.isLost).map(\.folder))
        // Byte for byte: "ü" can be written in two ways that are the same to Swift, and a folder that was copied
        // by way of a Mac may have the other one now. To the NAS that's another name, and why it isn't found
        var left = places.filter { lost.contains($0.key) && !$0.value.isEmpty && !$0.key.utf8.elementsEqual($0.value.utf8) }
        var order: [Moved] = []
        while let next = left.keys.sorted().first(where: { left[$0] == $0 || left[left[$0] ?? ""] == nil }), let new = left.removeValue(forKey: next) {
            order.append((next, new))
        }
        return (order, left.sorted { $0.key < $1.key }.map { ($0.key, $0.value) })
    }

    /// Why a NAS that hears of one folder at a time isn't told of ones that have taken each other's names,
    /// and what to do about it.
    nonisolated static func swapped(_ circle: [Moved]) -> String {
        let places = Dictionary(circle.map { ($0.old, $0.new) }) { a, _ in a }
        // Going from each to the one whose name it has comes round, though maybe not to where it began
        var seen: [String] = [], at = circle.first?.old
        while let name = at, !seen.contains(name) {
            seen.append(name)
            at = places[name]
        }
        let ring = seen.drop { $0 != at }.map { "“\($0)” is now “\(places[$0] ?? "")”" }
        return "\(ring.joined(separator: ", ")): these folders have taken each other's names. Your OneNAS hears of one folder at a time, "
            + "and what it knows about their files would get mixed up, so nothing has been changed. Give one of them a new name, "
            + "from a computer or in the NAS's own file manager and not in OneNAS, then look again and choose that name for it here."
    }

    private func start(anyway: Bool) async {
        starting = true
        defer { starting = false }
        var started = false, tooFew = false
        problem = await session.attempt {
            do {
                try await $0.filesAreHere(anyway: anyway)
                started = true
            } catch APIError.server(status: 409, _) where !anyway {
                tooFew = true
            }
        }
        if started { said = Said("Scanning. Welcome to your new NAS.") }
        await load()
        // A little under 95% reads as 95 here and is too few for the NAS, which would say so for ever:
        // whether to go on all the same is for the person to say
        asksAnyway = tooFew
    }
}

/// A backup that was fetched from the NAS, in a folder of its own until it's saved somewhere. It holds
/// every account and key, so it doesn't stay behind on this iPhone: it's deleted when nothing holds it
/// any more, which is when the page closes.
final class BackupCopy: Sendable {
    let folder: URL
    let file: URL

    init(named name: String) throws {
        // Named as `Leftovers` knows the app's own: when the app is ended over it, it goes at the next
        // start, whether or not anybody opens this page again
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        file = folder.appendingPathComponent(name.isEmpty ? "onenas.dump" : name)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    deinit { try? FileManager.default.removeItem(at: folder) }
}
