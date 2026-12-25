import QuickLook
import SwiftUI

/// One file, laid out as the web app's preview panel lays it out: the picture first, then its
/// name and where it is, what OneNAS read in it, the facts, and the text. What can be done to
/// the file is in the menu at the top.
struct ItemView: View {
    @Environment(Session.self) private var session
    /// The tab's stack of pages, which the menu opens pages on.
    @Environment(Router.self) private var router: Router?
    @Environment(\.dismiss) private var dismiss
    /// What the list that led here knew. The rest is fetched.
    var item: Item
    @State private var full: Item?
    /// What only this page is told: copies, a move waiting in Review, what the file's format says.
    @State private var extras = ItemExtras()
    /// How many earlier versions of the file the NAS keeps.
    @State private var earlier = 0
    /// The file's reminders, for an account that may set them.
    @State private var reminders: [Filing.Reminder] = []
    /// It's a PDF with boxes to fill in.
    @State private var hasForm = false
    /// The people the NAS found in the photo.
    @State private var faces: [FoundFace] = []
    /// The NAS has been asked about the file, and has answered.
    @State private var asked = false
    /// The NAS couldn't be asked about the file: the page says so, and can ask again.
    @State private var unread = false
    /// How often it has been asked again after that, with the picture along with it.
    @State private var retries = 0
    /// Counts the page's readings of the file, for `readFile`.
    @State private var round = Round()
    /// When the file was last read. Nil once the page has been covered by another, or something was
    /// done to the file, after that: it may have changed then.
    @State private var readAt: Date?
    /// The whole file on its way here, to open or to share.
    @State private var fetch = FileFetch()
    @State private var onScreen = false
    @State private var preview: URL?
    @State private var problem: String?
    @State private var said: Said?
    @State private var playing: Playable?
    @State private var offline = Offline.shared
    /// The switch for keeping the file was turned on, and the copy isn't here yet.
    @State private var wanted = false
    /// Whether to remove a copy that may be the last there is of the file.
    @State private var removing = false
    /// A copy that isn't the file any more, before it's handed over as if it were.
    @State private var older: OlderCopy?
    @State private var sharing: Shared?
    @State private var renaming = false
    @State private var newName = ""
    @State private var moving = false
    @State private var trashing = false
    @State private var choosingAlbum = false
    @State private var linking = false
    @State private var reminding = false
    /// It's being written down as something owned.
    @State private var owning = false
    /// The file as the form is to be filled from it: only once the NAS has said all it knows.
    @State private var editing: Item?
    /// How tall the page is, so the picture leaves room under it on a short screen.
    @State private var height: CGFloat = 0
    @State private var showsAllText = false
    /// How tall the text is as shown, and how tall all of it would be: more means some is cut.
    @State private var textHeight: CGFloat = 0
    @State private var wholeTextHeight: CGFloat = 0
    private let edge: CGFloat = 16
    private let gap: CGFloat = 14

    struct Shared: Identifiable { var url: URL; var id: URL { url } }
    private struct OlderCopy { var file: URL; var toShare: Bool; var words: String }

    private var it: Item { full ?? item }
    private var opening: Bool { fetch.on }
    /// The file was read a moment ago: what's shown of it is how it is on the NAS.
    private var isFresh: Bool { readAt.map { $0.timeIntervalSinceNow > -60 } ?? false }
    private var me: Me? { session.config?.me }

    var body: some View {
        ScrollView {
            // The same cards in one column or side by side: turning the iPhone, or opening one
            // that folds, moves them and nothing on the page starts over.
            FoldedCards(spacing: gap) {
                lead
                if let lock = extras.pdfLock {
                    LockedPdfs.FileCard(file: it, lock: lock) { words in
                        if let words { (said, readAt) = (words, nil) }
                        Task { await readAgain() }
                    }
                }
                if !faces.isEmpty { FacesCard(item: item.id, faces: $faces) }
                details
                about
                if let text = it.textPreview?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty {
                    words(text).spansColumns()
                }
            }
            .padding(.horizontal, edge)
            .padding(.top, 8)
            .padding(.bottom, 28)
            .frame(maxWidth: 1180)
            .frame(maxWidth: .infinity)
        }
        .background(Theme.bg.ignoresSafeArea())
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        .navigationTitle(it.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { menu }
        .coveredWhenPutAway(isBlurred)
        .sheet(item: $sharing) { ShareSheet(file: $0.url, isVeiled: isBlurred) }
        .sheet(isPresented: $moving) {
            FolderPicker(title: "Move to", action: "Move here") { to in
                guard to.onDisk != it.folder.onDisk else { return said = Said("It's in this folder already") }
                change(Said("Moved", see: .moves, me: me)) { try await $0.move(items: [it.id], to: to).checked() }
            }
        }
        .sheet(isPresented: $choosingAlbum) { AlbumChooser(items: [it.id]) { said = Said($0) } }
        .sheet(isPresented: $linking) {
            FilesExtra.SharedLinkSheet(to: .file(id: it.id, name: it.name)).presentationDetents([.medium, .large])
        }
        .sheet(isPresented: $reminding, onDismiss: { Task { await readReminders() } }) { Filing.RemindersSheet(item: it, adding: reminders.isEmpty) }
        .sheet(item: $editing) { DetailsEditor(item: $0) { saved($0) } }
        .sheet(isPresented: $owning) { ItemPieces.InventorySheet(item: it) { said = Said($0) } }
        .alert("Rename", isPresented: $renaming) {
            TextField("Name", text: $newName)
            Button("Cancel", role: .cancel) {}
            Button("Rename") {
                let name = newName.trimmingCharacters(in: .whitespaces)
                if !name.isEmpty, name != it.name { change(Said("Renamed", see: .moves, me: me)) { _ = try await $0.rename(item: it.id, to: name) } }
            }
        }
        .alert("This copy is older", isPresented: Binding(get: { older != nil }, set: { if !$0 { older = nil } }), presenting: older) { copy in
            Button(copy.toShare ? "Share the copy" : "Open the copy") { show(copy.file, toShare: copy.toShare) }
            Button("Cancel", role: .cancel) {}
        } message: { copy in
            Text(copy.words)
        }
        .quickLookPreview($preview)
        .fullScreenCover(item: $playing) { VideoScreen(what: $0) }
        .problem($problem)
        .said($said)
        .task { await load() }
        // A file that finished coming while the page was out of sight is shown when it's back. A page
        // opened over this one may have put another in its place, so it's read again too
        .onAppear { onScreen = true; readAt = nil; showWhatCame() }
        .onDisappear { onScreen = false }
        .onChange(of: fetch.came) { showWhatCame() }
    }

    /// Asks the NAS for all it knows about the file. A list knows only a little of it.
    private func load(again: Bool = false) async {
        guard let c = session.client else { return }
        // A NAS that went quiet is asked for a few seconds whether it's there, not for half a minute
        guard await session.isBack() else {
            if !Task.isCancelled { unread = true }
            return
        }
        // The picture couldn't be fetched either while the NAS wasn't answering
        let alsoThePicture = again || unread
        do {
            try await readFile(c)
            if alsoThePicture { retries += 1 }
            await readVersions(c)
            await readRest(c)
        } catch {
            couldNotRead(error, c)
        }
    }

    /// Reads the file from the NAS. Only what the last reading brings is shown: one from before a
    /// change can come in after it, with the name or the folder that the file had then.
    private func readFile(_ c: OneNASClient) async throws {
        let mine = round.ask()
        do {
            let page = try await c.itemPage(item.id)
            guard round.isLast(mine), session.client === c else { return }
            full = page.item
            extras = page.extras
            unread = false
            asked = true
            readAt = .now
            offline.heard(page.item)
            // Another file in its place by now: the copy kept here is fetched again
            if offline.kept(item.id)?.isOlder == true { offline.renew(for: session) }
        } catch let calledOff as CancellationError {
            round.takeBack(mine)
            throw calledOff
        } catch let error where error as? APIError != .notSignedIn && !round.isLast(mine) {
            // An earlier one that failed is old news too
        }
    }

    private func couldNotRead(_ error: any Error, _ c: OneNASClient) {
        switch error {
        case is CancellationError:
            break
        case APIError.notSignedIn:
            session.ended(for: c)
        case APIError.notFound:
            guard session.client === c else { return }
            asked = true
            offline.missed(item.id)
            // Where a copy is kept here, the page says so beside its switch
            if !offline.has(item.id) { problem = "This file isn't on the NAS any more." }
        default:
            // Not said as "No summary yet", which would be the NAS's answer: the page says it
            // couldn't ask, and offers to ask again
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            unread = true
        }
    }

    /// The file as the NAS has it once its details are saved. A reading from before that is out of date.
    private func saved(_ now: Item) {
        _ = round.ask()
        full = now
        offline.heard(now)
    }

    /// What the web asks for after the rest: who is in a photo and, for an account that may change files,
    /// whether a PDF has boxes to fill in, and the file's reminders. The page is whole without them.
    private func readRest(_ c: OneNASClient) async {
        if it.kind == "image", let now = try? await c.faces(in: item.id) { faces = now }
        guard session.canEdit else { return }
        await readReminders()
        if it.kind == "pdf", let form = try? await c.pdfForm(item.id) { hasForm = form.fields.contains { !$0.readonly } }
    }

    /// The NAS counts the file as it is now among its versions, but keeps that one only a minute or
    /// two after a change. Until then its count takes the newest earlier version for it, so they're read.
    private func readVersions(_ c: OneNASClient) async {
        guard extras.versions > 0 else { return earlier = 0 }
        earlier = (try? await c.versions(of: item.id))?.count { !$0.current } ?? extras.versions - 1
    }

    private func readReminders() async {
        guard session.canEdit, !session.away, let c = session.client, let now = try? await c.reminders(item: item.id) else { return }
        reminders = now
    }

    // ---------------------------------------------------------------- the menu

    /// What can be done with the file, and on this account's say: links and changes are for the
    /// owner and editors, having it read again for the owner, as on the web.
    private var menu: some View {
        Menu("Actions", systemImage: "ellipsis.circle") {
            Section {
                Button("Share or save a copy", systemImage: "square.and.arrow.up") { fetchFile(toShare: true) }
                    .disabled(opening)
                if session.canEdit { Button("Share a link…", systemImage: "link") { linking = true } }
                Button("Add to album", systemImage: "rectangle.stack.badge.plus") { choosingAlbum = true }
            }
            if session.canEdit {
                Section {
                    // The form is filled from what the NAS knows, so it waits for the NAS to have said it:
                    // filled from a list's few facts, saving would wipe the rest
                    Button("Edit details", systemImage: "square.and.pencil") { editing = full }
                        .disabled(full == nil)
                    Button("Rename", systemImage: "pencil") { newName = it.name; renaming = true }
                    Button("Move", systemImage: "folder") { moving = true }
                    Button("Remind me…", systemImage: "bell.badge") { reminding = true }
                    if it.kind == "image" || it.kind == "video" { sensitivity }
                }
            }
            Section { paperwork }
            Section { errands }
            if session.canEdit {
                Section { Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = true }.tint(.red) }
            }
        }
        .confirmationDialog("Move \(it.name) to the Trash?", isPresented: $trashing, titleVisibility: .visible) {
            Button("Move to Trash", role: .destructive) {
                Task {
                    problem = await session.attempt { try await $0.trash(items: [it.id]).checked() }
                    if problem == nil {
                        Asking.Talk.shared.drop([it.id])
                        dismiss()
                    }
                }
            }
        }
    }

    /// For a document: its pages, its boxes, the editor, and having its words read again.
    @ViewBuilder private var paperwork: some View {
        let pdf = it.kind == "pdf", owner = me?.owner == true
        if pdf, session.canEdit {
            Button("Edit pages", systemImage: "doc.on.doc") { router?.push(.pdfPages([it])) }
            if hasForm { Button("Fill in form", systemImage: "checklist") { router?.push(.pdfForm(it)) } }
        }
        if owner, session.config?.has(addon: "docedit") == true, session.config?.addons != nil, ItemPieces.editorOpens(it.ext) {
            Button("Edit", systemImage: "pencil.and.scribble") { router?.push(.web(route: "edit/\(it.id)", title: it.name)) }
        }
        // The AI can't look at one that opens only with a password
        if owner, pdf || it.kind == "image", extras.pdfLock == nil, session.config?.has(addon: "ai") == true {
            Button(extras.ocrSource == "vision" ? "Re-read with AI" : "Read with AI vision", systemImage: "text.viewfinder") {
                change(Said("Queued: the AI will read this file next.")) { try await $0.readWithAI(item: it.id) }
            }
        }
        if owner, asked, it.ext?.lowercased() == ".pdf", extras.pdfLock == nil, extras.conversion == nil, !["done", "skipped", "queued"].contains(extras.ocrState ?? "") {
            Button("Make searchable", systemImage: "doc.text.magnifyingglass") {
                change(Said("Queued: it'll be a searchable PDF in a minute or two.")) { try await $0.makeSearchable(item: it.id) }
            }
        }
    }

    /// What the add-ons do with a file like this one. An invoice's form is on the add-on's own page.
    private var errands: some View {
        ForEach(ItemPieces.errands(for: it, with: session.config), id: \.self) { errand in
            Button(errand.title, systemImage: errand.icon) {
                switch errand {
                case .invoice: router?.push(.web(route: "business?invoice_from=\(it.id)", title: "Business"))
                case .resume: change(Said("Added to Resumes")) { try await $0.addToResumes(item: it.id) }
                case .inventory: owning = true
                }
            }
        }
    }

    /// Says a picture is sensitive, or that it isn't, and what that does to it for this account.
    /// This account has it blurred. Neither the share sheet nor iOS's picture of the app is to show it sharp,
    /// also when it was tapped to show.
    private var isBlurred: Bool { (session.config?.sensitiveMode ?? .blur).veils(it.sensitive) }

    private var sensitivity: some View {
        let on = it.sensitive != true
        return Button(on ? "Mark as sensitive" : "Not sensitive", systemImage: on ? "eye.slash" : "eye") {
            change(Said(on ? ItemPieces.marked(session.config?.sensitiveMode ?? .blur) : "Marked as not sensitive")) {
                try await $0.markSensitive(item: it.id, on: on)
                Marks.shared.mark([it.id], on)
            }
        }
        .disabled(full == nil)
    }

    // ---------------------------------------------------------------- the picture, the name, and opening it

    /// The picture, the name and where the file is, then what's done with a file most: playing
    /// it, opening it, keeping it on the iPhone.
    private var lead: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
        return VStack(alignment: .leading, spacing: 0) {
            picture
            CardDivider()
            VStack(alignment: .leading, spacing: 14) {
                name
                actions
                CardDivider()
                keeping
            }
            .padding(16)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
    }

    /// The big preview, as tall as half the page at most. A tap on a picture does what the file
    /// is for: plays a film or a song, opens anything else.
    @ViewBuilder private var picture: some View {
        let streams = it.kind == "video" || it.kind == "audio"
        let big = FilePreview(item: it, url: bigThumb, retries: retries, most: height > 0 ? min(320, max(132, height * 0.5)) : 260)
        let tapped = {
            guard !opening else { return }
            if streams { play() } else { fetchFile(toShare: false) }
        }
        if it.kind == "image", let clip = it.liveId, bigThumb != nil {
            LivePicture(clip: clip, tap: tapped) { big }
        } else {
            Button(action: tapped) { big.contentShape(Rectangle()) }
                .buttonStyle(.plain)
                // A file with no picture has a button for opening it: a stray tap shouldn't fetch all of it
                .allowsHitTesting(streams || bigThumb != nil)
                .accessibilityHidden(true)
        }
    }

    private var name: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(it.displayName).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            // A title stands in for the file's name, which is still worth knowing
            if it.title?.isEmpty == false {
                Text(it.name).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("File name: \(it.name)")
            }
            NavigationLink(value: Route.folder(it.folder)) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: "folder").accessibilityHidden(true)
                    Text(Upkeep.place(it.folder)).multilineTextAlignment(.leading)
                    Image(systemName: "chevron.right").font(.caption2.weight(.semibold)).accessibilityHidden(true)
                }
                .font(.subheadline)
                .foregroundStyle(Theme.shared.accent)
                .frame(maxWidth: .infinity, alignment: .leading)
                // Easy to hit: the whole line and some way above and below it, though it looks no bigger
                .padding(.vertical, 12)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.vertical, -8)
            .accessibilityLabel("Folder: \(Upkeep.place(it.folder))")
        }
    }

    /// One filled button, for what the file is for. A film or a song plays, and fetching the
    /// whole file to open it is the quieter choice under that.
    private var actions: some View {
        VStack(spacing: 10) {
            if it.kind == "video" || it.kind == "audio" {
                Button { play() } label: { Label("Play", systemImage: "play.fill").frame(maxWidth: .infinity) }
                    .buttonStyle(.primary)
                    .accessibilityIdentifier("play")
                Button {
                    fetchFile(toShare: false)
                } label: {
                    Label(offline.file(for: it) == nil ? "Download and open" : "Open", systemImage: "eye")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.shared.accent)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -4)
                .disabled(opening)
                .accessibilityIdentifier("open")
            } else {
                Button {
                    fetchFile(toShare: false)
                } label: {
                    Label("Open", systemImage: "eye").frame(maxWidth: .infinity)
                }
                .buttonStyle(.primary)
                .disabled(opening)
                .accessibilityIdentifier("open")
            }
            // A file that's being fetched: how far it has come once the NAS has said how big it is,
            // and a way to stop it. A film can be gigabytes.
            if opening {
                HStack(spacing: 12) {
                    Group {
                        if let done = fetch.progress { ProgressView(value: done) } else { ProgressView().progressViewStyle(.linear) }
                    }
                    .tint(Theme.shared.fill)
                    .accessibilityLabel("Fetching the file")
                    TextButton("Cancel") { fetch.stop() }.accessibilityLabel("Stop fetching the file")
                }
                .padding(.vertical, 6)
            }
        }
    }

    private var keeping: some View {
        let copy = offline.kept(it.id), fetching = offline.fetching.contains(it.id)
        // While it's on its way the strip at the foot of the screen has the way to stop it
        let coming = copy == nil && (wanted || fetching)
        return VStack(alignment: .leading, spacing: 8) {
            Toggle(isOn: Binding(get: { copy != nil || coming }, set: { keep($0) })) {
                HStack(spacing: 10) {
                    Label {
                        Text("Keep on this iPhone").foregroundStyle(Theme.ink)
                    } icon: {
                        Image(systemName: "arrow.down.circle").foregroundStyle(Theme.shared.accent)
                    }
                    if coming { ProgressView().controlSize(.small) }
                }
            }
            .tint(Theme.shared.track)
            .disabled(coming)
            .confirmationDialog(CopyNote.question, isPresented: $removing, titleVisibility: .visible) {
                Button("Remove", role: .destructive) { offline.remove(it) }
            } message: {
                Text(CopyNote.last)
            }
            if let note = copy?.note { CopyNote(words: note, fetching: fetching) }
        }
        .onChange(of: FilesExtra.BulkKeeper.shared.busy) { _, busy in if !busy { wanted = false } }
    }

    /// The switch. What fetches the copy is what also keeps many files at once: it can be stopped, and
    /// it ends with the sign-in.
    private func keep(_ on: Bool) {
        wanted = on
        guard on else {
            if offline.kept(it.id)?.gone == true { removing = true } else { offline.remove(it) }
            return
        }
        Task {
            // A NAS that went quiet is asked for a few seconds whether it's there, not for half a minute
            if await session.isBack() {
                FilesExtra.BulkKeeper.shared.keep([it], with: session)
            } else {
                problem = "Your OneNAS isn't answering."
            }
            if !FilesExtra.BulkKeeper.shared.busy { wanted = false }
        }
    }

    // ---------------------------------------------------------------- what OneNAS read in it

    /// What OneNAS read in the file, under the web form's names and in its order. Changing any
    /// of it is Edit details, in the menu.
    private var details: some View {
        TitledCard(title: "Details") {
            VStack(alignment: .leading, spacing: 12) {
                if unread {
                    Button {
                        unread = false
                        Task { await load(again: true) }
                    } label: {
                        SoftNote(icon: "arrow.clockwise", warn: true) { Text("Couldn't load all of this file's details. Tap to try again.") }
                    }
                    .buttonStyle(.plain)
                }
                if let summary = it.summary, !summary.isEmpty {
                    Text(summary).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                } else if asked {
                    // Not said before the NAS has answered: a list may not have known the summary
                    Text("No summary yet").font(.subheadline).foregroundStyle(Theme.muted)
                }
                if hasRead {
                    VStack(alignment: .leading, spacing: 9) { read }
                }
                if let tags = it.tags, !tags.isEmpty { chips(tags) }
                if it.locked == true {
                    Label("You've edited this file, so the AI won't overwrite its tags or category.", systemImage: "lock")
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let next = reminders.first { reminder(next) }
                if let to = extras.suggestedMove, !to.isEmpty { suggestion(to) }
            }
        }
    }

    private var hasRead: Bool {
        it.docType?.isEmpty == false || it.correspondent?.isEmpty == false || it.amount != nil || it.docDate != nil
            || it.expires != nil || it.category?.isEmpty == false
    }

    @ViewBuilder
    private var read: some View {
        if let v = it.docType, !v.isEmpty {
            FileFactRow(label: "Document type") { others(DocType.name(v), SearchQuery(docType: v, sort: .newest)) }
        }
        if let v = it.correspondent, !v.isEmpty {
            FileFactRow(label: "From") { others(v, SearchQuery(correspondent: v, sort: .newest)) }
        }
        if let v = Words.money(it.amount) {
            FileFactRow(label: "Amount") { Text(v).monospacedDigit() }.accessibilityElement(children: .combine)
        }
        if let d = it.docDate {
            FileFactRow(label: "Document date") { Text(d.asDay) }
                .accessibilityElement(children: .combine)
        }
        if let d = it.expires {
            FileFactRow(label: "Ends / due") {
                // The date, and how soon that is, as the web's form says beside its own
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) { due(d) }
                    VStack(alignment: .leading, spacing: 4) { due(d) }
                }
            }
            .accessibilityElement(children: .combine)
        }
        if let v = it.category, !v.isEmpty {
            FileFactRow(label: "Category") { others(v, SearchQuery(category: v, sort: .newest)) }
        }
    }

    @ViewBuilder
    private func due(_ date: Date) -> some View {
        Text(date.asDay)
        DueChip(expires: date, daysLeft: Words.daysUntil(date))
    }

    /// A value that leads to the other files with the same one.
    private func others(_ words: String, _ query: SearchQuery) -> some View {
        FactLink(words: words, to: .search(query)).accessibilityHint("Shows the other files like it")
    }

    /// Tags as the web's chips. Each leads to the files that carry it.
    private func chips(_ tags: [String]) -> some View {
        Flow(spacing: 6, lineSpacing: 11) {
            ForEach(tags, id: \.self) { tag in
                NavigationLink(value: Route.search(SearchQuery(tag: tag, sort: .newest))) {
                    // Easier to hit than it looks: the gaps above and below a chip take the tap too
                    Chip(text: tag).padding(.vertical, 11).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -11)
                .accessibilityLabel("Tag: \(tag)")
            }
        }
    }

    /// The file's next reminder. All of them, and setting another, are a tap away.
    private func reminder(_ next: Filing.Reminder) -> some View {
        Button { reminding = true } label: {
            SoftNote(icon: "bell", leads: true) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(next.text.isEmpty ? "Reminder" : next.text)
                    Text(Filing.when(next) + (reminders.count > 1 ? " · and \(Upkeep.count(reminders.count - 1, "more", "more"))" : ""))
                        .foregroundStyle(Theme.muted)
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityHint("Shows the file's reminders")
    }

    /// The web's note on a file that Review has a move waiting for. It leads there for an account
    /// that has Review.
    @ViewBuilder
    private func suggestion(_ to: String) -> some View {
        let leads = Page.review.isOpen(to: me)
        let note = SoftNote(icon: "tray.full", leads: leads) {
            Text("Suggested move to \(Text(to).fontWeight(.semibold)), waiting in Review.")
        }
        if leads {
            NavigationLink(value: Page.review.route) { note }.buttonStyle(.plain)
        } else {
            note
        }
    }

    // ---------------------------------------------------------------- the facts

    private var about: some View {
        TitledCard(title: "About") {
            VStack(alignment: .leading, spacing: 12) {
                FileFactList(facts: facts)
                if extras.damaged { damaged }
                if extras.ocrState == "queued" {
                    SoftNote(icon: "text.viewfinder") { Text("Making this a searchable PDF… (a minute or two)") }
                }
                if extras.ocrState == "failed", extras.pdfLock == nil {
                    SoftNote(icon: "text.viewfinder", warn: true) { Text("Couldn't make it searchable: \(extras.ocrError ?? "")") }
                }
                if let original = extras.original, !original.isEmpty {
                    SoftNote(icon: "text.viewfinder") { Text("Searchable PDF made by OneNAS. The original is kept in \(original).") }
                    if me?.owner == true, let conversion = extras.conversion {
                        AskingButton("Restore original", question: "Put the original file back?", detail: "The searchable copy moves to the Trash.",
                                     yes: "Put it back") {
                            change(Said("Original restored")) {
                                try await $0.restoreOriginal(conversion: conversion)
                                offline.changed(item.id, for: session)
                            }
                        }
                        .buttonStyle(.doorLink)
                        .padding(.vertical, -10)
                    }
                }
                if earlier > 0 {
                    NavigationLink(value: Route.versions(it)) {
                        SoftNote(icon: "clock.arrow.circlepath", leads: true) {
                            Text(Upkeep.count(earlier, "earlier version is kept", "earlier versions are kept"))
                        }
                    }
                    .buttonStyle(.plain)
                }
                if !extras.copies.isEmpty { copies }
            }
        }
    }

    /// Where on the map the file was made, for an account that has the Map.
    private var spot: MapPin? {
        guard Page.map.isOpen(to: me), let place = extras.place else { return nil }
        return MapPin(home: .file(it.id), lat: place.lat, lon: place.lon, name: it.name, folder: it.folder, kind: it.kind ?? "",
                      sensitive: it.sensitive == true)
    }

    /// The web's facts, in its order: where the file is, what it is, then what its own format
    /// says (a photo's camera, a song's album), and how reading it went.
    private var facts: [FileFact] {
        var all = [FileFact("Location", it.path)]
        let type = [it.kind.map(SearchWords.kind), it.ext?.lowercased()].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " ")
        if !type.isEmpty { all.append(FileFact("Type", type)) }
        if let size = Words.size(it.size) { all.append(FileFact("Size", size)) }
        if let changed = it.mtime { all.append(FileFact("Modified", changed.asMoment)) }
        all += FormatFacts.camera(extras.meta, to: spot.map { .place($0) }) + FormatFacts.details(extras.meta)
        // A list of songs knows these before the file's own page has answered, and after it
        for (label, value) in [("Artist", it.artist ?? item.artist), ("Album", it.album ?? item.album)] {
            if let value, !value.isEmpty, !all.contains(where: { $0.label == label }) { all.append(FileFact(label, value)) }
        }
        let status = FormatFacts.status(it.status, byVision: extras.ocrSource == "vision")
        let error = extras.error?.isEmpty == false ? extras.error : nil
        if !status.isEmpty || error != nil { all.append(FileFact("Status", status, trouble: error)) }
        return all
    }

    /// The web's warning on a file the check for damage found. Status, where the rest is, is the owner's page.
    @ViewBuilder
    private var damaged: some View {
        let leads = Page.status.isOpen(to: me)
        let note = SoftNote(icon: "exclamationmark.shield", warn: true, leads: leads) {
            Text("The bit-rot check found this file changed without being saved, or couldn't read it: a sign of damage.\(leads ? " See Status." : "")")
        }
        if leads {
            NavigationLink(value: Page.status.route) { note }.buttonStyle(.plain)
        } else {
            note
        }
    }

    /// Other files with the very same contents. Each leads to its own page.
    private var copies: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Identical copies (\(extras.copies.count.formatted()))").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                .padding(.bottom, 2)
                .accessibilityAddTraits(.isHeader)
            ForEach(extras.copies) { copy in
                NavigationLink(value: Route.item(Self.item(for: copy))) {
                    Text(copy.path)
                        .font(.footnote)
                        .foregroundStyle(Theme.shared.accent)
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.vertical, 10)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -4)
            }
        }
    }

    /// Enough of a copy to open its page, which fetches the rest.
    nonisolated static func item(for copy: ItemExtras.Copy) -> Item {
        let name = Upkeep.name(copy.path)
        let ending = (name as NSString).pathExtension.lowercased()
        return Item(id: copy.id, path: copy.path, name: name, ext: ending.isEmpty ? nil : ".\(ending)")
    }

    // ---------------------------------------------------------------- the text

    /// The words OneNAS read from the file: the first of them, and the rest for the asking.
    private func words(_ text: String) -> some View {
        // The NAS sends the first 8,000 characters, and says when there were more
        let whole = (extras.textLen ?? 0) > 8000 ? text + "\n…" : text
        return TitledCard(title: "Extracted text") {
            VStack(alignment: .leading, spacing: 10) {
                Text(whole)
                    .lineLimit(showsAllText ? nil : 12)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { textHeight = $0 }
                    .background(alignment: .top) {
                        // All of it, unseen, at the same width: taller than what shows means some is cut
                        Text(whole)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { wholeTextHeight = $0 }
                            .hidden()
                            .accessibilityHidden(true)
                    }
                    .font(.footnote)
                    .foregroundStyle(Theme.ink)
                    .padding(12)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                if showsAllText || wholeTextHeight > textHeight + 1 {
                    TextButton(showsAllText ? "Show less" : "Show all of it", small: true) { showsAllText.toggle() }
                }
            }
        }
    }

    // ---------------------------------------------------------------- doing things

    /// The NAS's large picture of the file, when it has or can make one.
    private var bigThumb: URL? {
        guard let ext = it.ext?.lowercased(), let c = session.client,
              it.hasThumb == true || session.config?.thumbExts.contains(ext) == true else { return nil }
        // A list that didn't say when the file changed has the picture asked for once, not again when the NAS has
        return c.thumbURL(it.id, large: true, changed: item.mtime == nil ? nil : it.mtime)
    }

    /// Makes a change to this file, then reads it again. `words` are said once the NAS has taken it.
    private func change(_ words: Said? = nil, _ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            var taken = false
            problem = await session.attempt {
                try await work($0)
                taken = true
            }
            if taken { said = words; readAt = nil }
            await readAgain()
        }
    }

    /// Reads the file as it is after something was done to it.
    private func readAgain() async {
        guard !session.away, let c = session.client else { return }          // nobody there to read it from
        do {
            try await readFile(c)
            await readVersions(c)
        } catch {
            couldNotRead(error, c)
        }
    }

    /// Plays a film or a song. What's kept on this iPhone plays from here: the players see to that.
    private func play() {
        if it.kind == "video" { return playing = .file(it) }
        // A song with no NAS to play it from and an older copy here: that's said before it's opened
        let alone = session.away || offline.kept(it.id)?.gone == true
        if alone, offline.file(for: it) == nil, offline.copy(of: it.id) != nil { return fetchFile(toShare: false) }
        if let c = session.client { MusicPlayer.shared.play([it], at: 0, from: c) }
    }

    /// Brings the whole file here, to look at or to hand to another app.
    private func fetchFile(toShare: Bool) {
        // The copy kept on this iPhone will do once the NAS has said that it's still the file, and
        // while there's no NAS to say so, or no such file there any more
        let settled = isFresh || session.away || offline.kept(it.id)?.gone == true
        if settled, let here = offline.file(for: it) { return show(here, toShare: toShare) }
        guard let c = session.client else { return }
        let session = session
        fetch.start(it, toShare: toShare, from: c, settled: settled) { await session.isBack() }
    }

    /// Shows the copy kept on this iPhone when the NAS couldn't give the file. That it's an older one
    /// is said first. False when there's no copy, or something else was wrong.
    private func showCopy(instead error: any Error, toShare: Bool) -> Bool {
        let why: String
        switch error {
        case APIError.unreachable: why = "Your OneNAS isn't answering, and the file has changed there"
        case APIError.notFound: why = "The file is no longer found on the NAS, where it had changed"
        default: return false
        }
        guard let one = offline.kept(it.id), let here = offline.copy(of: it.id) else { return false }
        if one.isOlder {
            older = OlderCopy(file: here, toShare: toShare, words: "\(why) \(one.since).")
        } else {
            show(here, toShare: toShare)
        }
        return true
    }

    private func show(_ file: URL, toShare: Bool) {
        if toShare { sharing = Shared(url: file) } else { preview = file }
    }

    private func showWhatCame() {
        guard onScreen, let came = fetch.take() else { return }
        switch came.result {
        case .success(let file):
            show(file, toShare: came.toShare)
        case .failure(APIError.notSignedIn):
            session.ended(for: came.client)
        case .failure(let error):
            guard session.client === came.client else { return }
            if case APIError.unreachable = error { session.wentQuiet() }
            if case APIError.notFound = error { offline.missed(it.id) }
            if !showCopy(instead: error, toShare: came.toShare) { problem = error.localizedDescription }
        }
    }
}

/// A whole file on its way here from the NAS. One at a time. It goes on while its page is covered
/// (another tab, a page opened over this one) and stops when the page is closed, or by Cancel: a
/// film can be gigabytes.
@MainActor @Observable
final class FileFetch {
    /// What came of it, for the page to show once.
    struct Came: Equatable {
        let id = UUID()
        var toShare: Bool
        var result: Result<URL, Error>
        /// Whose word it was, for a sign-in that has ended.
        var client: OneNASClient
        static func == (a: Came, b: Came) -> Bool { a.id == b.id }
    }

    private(set) var on = false
    /// How far it has come, once the NAS has said how big it is.
    private(set) var progress: Double?
    private(set) var came: Came?
    @ObservationIgnored private var task: Task<Void, Never>?

    /// `settled` says that `item` is how the file is on the NAS, as far as can be known just now: a copy
    /// of that will do then, without asking. `isThere` looks for a NAS that went quiet before it's waited for.
    func start(_ item: Item, toShare: Bool, from client: OneNASClient, settled: Bool = false,
               isThere: @escaping @MainActor () async -> Bool = { true }) {
        guard !on else { return }
        on = true
        progress = nil
        // Held weakly: a page that's closed lets go of this, which stops the fetch
        task = Task { [weak self] in
            let result: Result<URL, Error>
            do {
                let file = try await Self.bring(item, settled: settled, from: client, isThere: isThere) { [weak self] in self?.progress = $0 }
                // Stopped just as it finished: what was asked not to come isn't shown
                try Task.checkCancellation()
                result = .success(file)
            } catch {
                result = .failure(error)
            }
            guard let self else { return }
            self.on = false
            self.task = nil
            if case .failure(let error) = result, error is CancellationError { return }
            self.came = Came(toShare: toShare, result: result, client: client)
        }
    }

    /// The file as the NAS has it now. One that's kept on this iPhone is opened from where it's kept,
    /// and the copy there is brought up to date first if it has to be.
    private static func bring(_ item: Item, settled: Bool, from client: OneNASClient, isThere: @MainActor () async -> Bool,
                              progress: @escaping @MainActor @Sendable (Double) -> Void) async throws -> URL {
        let offline = Offline.shared
        let before = await Opened.shared.copy(of: item, from: client)
        if settled, let before { return before }
        let now: Item
        do {
            let there = await isThere()
            try Task.checkCancellation()
            guard there else { throw APIError.unreachable("Your OneNAS isn't answering.") }
            // With a copy at hand, a NAS that says nothing isn't waited for longer than to see if it's there
            now = try await offline.has(item.id) || before != nil ? Session.within(4) { try await client.item(item.id) } : client.item(item.id)
        } catch APIError.unreachable(let why) {
            guard let before else { throw APIError.unreachable(why) }
            return before
        }
        if offline.has(item.id), let here = try await offline.keep(now, from: client, progress: progress) { return here }
        return try await Opened.shared.file(for: now, from: client, progress: progress)
    }

    /// What came, handed over once.
    func take() -> Came? {
        guard let ready = came else { return nil }
        came = nil
        return ready
    }

    func stop() { task?.cancel() }

    deinit { task?.cancel() }
}

/// The big picture at the top of a file's page: a real picture shown whole, a document's first
/// page as a sheet of paper, or the file's kind where the NAS has no picture of it.
private struct FilePreview: View {
    @Environment(Session.self) private var session
    var item: Item
    var url: URL?
    /// Goes up when the page has been loaded again after it couldn't be: the picture is asked for again too.
    var retries: Int
    /// The tallest it may be: less on a short screen, so what's under it still shows.
    var most: CGFloat
    @State private var picture: UIImage?
    /// The NAS has answered, with a picture or without.
    @State private var settled = false

    var body: some View {
        let drawn = Kind.isDrawn(item.kind)
        let shown = picture ?? url.flatMap { Pictures.shared.cached($0) }
        let coming = shown == nil && url != nil && !settled
        PictureBox(shape: shown.map { $0.size.width / max(1, $0.size.height) } ?? (coming ? guess : nil),
                   least: min(most, 150), most: most) {
            ZStack {
                Theme.field
                if let shown {
                    if drawn { sheet(shown) } else { Image(uiImage: shown).resizable().aspectRatio(contentMode: .fit) }
                    // A film's poster says it plays, as the app's thumbnails of films do
                    if item.kind == "video" {
                        Image(systemName: "play.fill").font(.title3).foregroundStyle(.white).padding(14)
                            .background(.black.opacity(0.55), in: Circle())
                    }
                } else if !coming {
                    // As the web app marks a file it has no picture of: its kind, and its ending
                    VStack(spacing: 8) {
                        Image(systemName: Kind.icon(item.kind, type: item.type)).font(.system(size: 40, weight: .light))
                        Text(ItemThumb.badge(for: item)).font(.caption.weight(.bold)).tracking(0.5)
                    }
                    .foregroundStyle(Theme.shared.accent)
                }
            }
        }
        .clipped()
        .task(id: Ask(url: url, retries: retries)) {
            settled = false
            guard let url, let client = session.client else { return picture = nil }
            // A page OneNAS draws is asked for one at a time, as lists ask for theirs. The picture of
            // the file as it was stays until the new one is here.
            let now = await Pictures.shared.image(url, from: client, oneAtATime: drawn)
            guard !Task.isCancelled else { return }
            picture = now
            settled = true
        }
    }

    private struct Ask: Equatable { var url: URL?; var retries: Int }

    /// The shape to hold while a picture is on its way, so the page moves little when it lands.
    private var guess: CGFloat {
        switch item.kind {
        case "image": 4.0 / 3
        case "video": 16.0 / 9
        case "audio": 1
        default: 0.75
        }
    }

    /// A page OneNAS drew, shown whole: a sheet of paper lying on the tile.
    private func sheet(_ page: UIImage) -> some View {
        let edge = RoundedRectangle(cornerRadius: 3, style: .continuous)
        return Image(uiImage: page).resizable().aspectRatio(contentMode: .fit)
            .clipShape(edge)
            .overlay(edge.strokeBorder(Theme.line))
            .padding(14)
    }
}

/// A box for a picture: as wide as there's room for, and as tall as the picture's shape asks at
/// that width, between a least and a most. So a wide photo isn't left with empty bands above and
/// below it, and a tall one doesn't push the rest of the page off the screen.
private struct PictureBox: Layout {
    /// Width over height. Nil when there's no picture: the box is as short as it may be.
    var shape: CGFloat?
    var least: CGFloat
    var most: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? 320
        guard let shape, shape > 0 else { return CGSize(width: width, height: least) }
        return CGSize(width: width, height: min(most, max(least, width / shape)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for view in subviews {
            view.place(at: bounds.origin, anchor: .topLeading, proposal: ProposedViewSize(width: bounds.width, height: bounds.height))
        }
    }
}

/// Files fetched to look at. They live in the caches folder, which iOS may empty when space is short,
/// and go when the session they were opened in ends.
actor Opened {
    static let shared = Opened()
    /// Goes up as they're forgotten: a file that was still on its way then isn't kept.
    private var round = 0

    private var folder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("Opened", isDirectory: true)
    }

    /// What all the folders for one file's contents are called to begin with.
    private func start(_ id: Int, _ client: OneNASClient) -> String { "\(client.base.host ?? "nas")-\(id)-" }

    /// Where a file goes that's as `item` has it.
    private func place(of item: Item, _ client: OneNASClient) -> URL {
        let stamp = Int(item.mtime?.timeIntervalSince1970 ?? 0)
        return folder.appendingPathComponent(start(item.id, client) + "\(stamp)-\(item.size ?? 0)", isDirectory: true)
            .appendingPathComponent(item.name.replacingOccurrences(of: "/", with: "_"))
    }

    /// The file as it was fetched before, when that's still it by what `item` says. Where that doesn't
    /// say when the file last changed, there's no telling.
    func copy(of item: Item, from client: OneNASClient) -> URL? {
        let file = place(of: item, client)
        return item.mtime != nil && FileManager.default.fileExists(atPath: file.path) ? file : nil
    }

    /// Another file has taken this one's place on the NAS: what was fetched of it isn't it any more.
    func forget(_ id: Int, from client: OneNASClient) {
        let start = start(id, client)
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [] where name.hasPrefix(start) {
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(name))
        }
    }

    /// The file on this iPhone, fetched if it isn't here or has changed on the NAS since.
    func file(for item: Item, from client: OneNASClient, progress: @MainActor @Sendable @escaping (Double) -> Void) async throws -> URL {
        if let here = copy(of: item, from: client) { return here }
        let dest = place(of: item, client), dir = dest.deletingLastPathComponent()
        let mine = round
        let tmp = try await client.download(client.fileURL(item.id), expecting: item.size, progress: progress)
        guard mine == round else {
            try? FileManager.default.removeItem(at: tmp)
            throw CancellationError()
        }
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: tmp, to: dest)
        return dest
    }

    /// One of a file's earlier versions, fetched to look at. Kept apart from the file as it is now.
    func version(_ version: Int, of item: Item, from client: OneNASClient) async throws -> URL {
        let dir = folder.appendingPathComponent(start(item.id, client) + "version-\(version)", isDirectory: true)
        let dest = dir.appendingPathComponent(item.name.replacingOccurrences(of: "/", with: "_"))
        if FileManager.default.fileExists(atPath: dest.path) { return dest }
        let mine = round
        let tmp = try await client.download(client.versionURL(version, of: item.id))
        guard mine == round, !Task.isCancelled else {
            try? FileManager.default.removeItem(at: tmp)
            throw CancellationError()
        }
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: tmp, to: dest)
        return dest
    }

    /// Whoever signs in next on this iPhone may be somebody else. What was kept on purpose
    /// (`Offline`) isn't here, and stays.
    func clear() {
        round += 1
        try? FileManager.default.removeItem(at: folder)
    }
}

/// The system's share sheet for a file, or for several: AirDrop, Save to Files, other apps.
struct ShareSheet: UIViewControllerRepresentable {
    var files: [URL]
    /// Those of them that this account has blurred.
    var veiled: Set<URL>
    /// They went somewhere: it wasn't just closed.
    var shared: @MainActor () -> Void

    init(files: [URL], veiled: Set<URL> = [], shared: @escaping @MainActor () -> Void = {}) {
        (self.files, self.veiled, self.shared) = (files, veiled, shared)
    }
    init(file: URL, isVeiled: Bool = false) { self.init(files: [file], veiled: isVeiled ? [file] : []) }

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let sheet = UIActivityViewController(activityItems: files.map { veiled.contains($0) ? VeiledCopy($0) : $0 as Any }, applicationActivities: nil)
        let shared = shared
        sheet.completionWithItemsHandler = { @Sendable _, went, _, _ in
            if went { Task { @MainActor in shared() } }
        }
        return sheet
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
