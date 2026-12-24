import SwiftUI

/// One folder: the folders in it, then its files. Files can be selected, many at once, for what
/// the web app's bulk bar does with them. A folder's menu shares it with the other accounts on
/// the NAS or by a link and, for the owner, locks it; a locked folder has a page of its own.
struct BrowseView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router
    var path: String
    /// It's Files being opened, and not a way back up to the top: it goes on to the folder this account
    /// starts in. A tab's own first page does either way.
    var starts = false
    /// How many pages lie under this one, known from the first time it came up.
    @State private var depth: Int?
    /// The folder it went on to last, and whether it was then left for another tab from the top itself.
    @State private var startedIn: String?
    @State private var setAside = false
    @State private var listing: Loaded<Listing> = .waiting
    @State private var round = Round()
    @AccountOption("browse.layout") private var layout: BrowseLayout
    @AccountOption("browse.sort") private var sort: BrowseSort
    @AccountOption("browse.sizes") private var showsSizes: Bool
    @AccountOption("browse.hidden") private var showsHidden: Bool
    @AccountOption("browse.start") private var startsIn: String
    @AccountOption("browse.drives") private var otherDrives: OtherDrives
    @State private var naming: Naming?
    @State private var newName = ""
    @State private var trashing: Trashing?
    @State private var problem: String?
    @State private var adding: Adding?
    @State private var moving: Naming?
    @State private var prefs = Prefs.shared
    @State private var width: CGFloat = 0
    /// Files are being selected: a tap picks a file, and the bar of what to do with them is up.
    @State private var selecting = false
    @State private var picked: Set<Int> = []
    /// The files as they were when Rename was opened on them, until it's known what came of it.
    @State private var sentToRename: [Item] = []
    @State private var asking: FilesExtra.BulkAsk?
    @State private var asksToRead = false
    /// Details filled in for some files that the NAS hasn't taken yet: nobody should have to type them twice.
    @State private var unsaved: (files: Set<Int>, details: FilesExtra.BulkDetails)?
    @State private var trashingPicked = false
    @State private var tagging: FilesExtra.BulkTagging?
    @State private var tag = ""
    /// The changes asked for here, until the folder has been read again after them: up to then
    /// what has gone is still listed.
    @State private var underway: [FilesExtra.Underway.Change] = []
    /// What the last change did, in the web's words, for a few seconds.
    @State private var said: Said?
    @State private var sharing: FilesExtra.SharedAsk?
    @State private var locking: String?
    @State private var unlocking: String?
    /// Typed before a folder stops being locked. Emptied as it's sent.
    @State private var password = ""
    /// The narrowest a folder's tile may be: bigger type gets fewer across, down to one.
    @ScaledMetric(relativeTo: .subheadline) private var tileWidth: CGFloat = 158
    /// The same for a file's picture in the grid, whose name stands under it, and in the compact look.
    @ScaledMetric(relativeTo: .caption) private var pictureWidth: CGFloat = 104
    @ScaledMetric(relativeTo: .caption) private var compactWidth: CGFloat = 84
    private let edge: CGFloat = 16
    private var me: Me? { session.config?.me }

    /// A folder as the NAS gives it, and what's asked along with it.
    private struct Listing {
        let id = UUID()
        var here: BrowseResult
        /// This folder is a locked one, or is inside one.
        var locked = false
    }

    /// Where the folders that are other drives go, at the top of the NAS.
    private enum OtherDrives: String, OptionValue {
        /// With the other folders.
        case mixed
        /// In their own row at the top.
        case group
    }

    enum Naming: Identifiable {
        case newFolder
        case file(Item)
        case folder(String)

        var id: String {
            switch self {
            case .newFolder: "new"
            case .file(let i): "f\(i.id)"
            case .folder(let n): "d\(n)"
            }
        }

        /// What it's called now.
        var name: String {
            switch self {
            case .newFolder: ""
            case .file(let i): i.name
            case .folder(let n): n
            }
        }

        /// A file is known by its number, a folder by its name.
        var file: Int? { if case .file(let i) = self { i.id } else { nil } }
        var folder: String? { if case .folder(let n) = self { n } else { nil } }

        /// What's said once it has been changed. A new folder says it by being there, and only a
        /// file's changes are in the web's History: the NAS keeps no note of a folder's.
        func changed(_ words: String, me: Me?) -> Said? {
            switch self {
            case .newFolder: nil
            case .file: Said(words, see: .moves, me: me)
            case .folder: Said(words)
            }
        }
    }

    enum Trashing: Identifiable {
        case file(Item)
        case folder(String)

        var id: String {
            switch self {
            case .file(let i): "f\(i.id)"
            case .folder(let n): "d\(n)"
            }
        }

        var name: String {
            switch self {
            case .file(let i): i.name
            case .folder(let n): n
            }
        }

        /// A file is known by its number, a folder by its name.
        var file: Int? { if case .file(let i) = self { i.id } else { nil } }
        var folder: String? { if case .folder(let n) = self { n } else { nil } }

        /// The web's question: with a folder goes all that's in it, and it says so.
        var question: String {
            switch self {
            case .file(let i): "Move “\(i.name)” to the Trash?"
            case .folder(let n): "Move the folder “\(n)” and everything in it to the Trash?"
            }
        }
    }

    var body: some View {
        Group {
            // The NAS lists nothing of a locked folder here. One that was reached by its path (from
            // Shared, or a link) is shown as what it is, not as an empty folder.
            if listing.value?.locked == true { LockedFolderView(path: path) } else { sheets }
        }
        // Loaded again when how it's sorted or what it shows changes
        .onAppear {
            let mine = depth ?? router.path.count
            depth = mine
            router.folders[mine] = path
            if path.isEmpty, starts || mine == 0 { goToStart() }
        }
        // Gone for another tab, and not under a page opened from here
        .onDisappear { setAside = router.path.count == depth }
        .task(id: "\(sort.rawValue) \(showsHidden)") { await load() }
        .task(id: Uploads.shared.landed[path]) {
            // What was sent shows once the NAS has looked at the folder again: ask a few times
            guard Uploads.shared.landed[path] != nil else { return }
            for _ in 0..<5 {
                try? await Task.sleep(for: .seconds(2))
                if Task.isCancelled { return }
                await load()
            }
        }
        // After its own changes a page is read again as it is. This is for one asked for on another
        // page: this folder's, before it was left and opened again, or that of where things come from.
        .onChange(of: going.map(\.id)) { before, now in
            let done = Set(before).subtracting(now)
            if !done.isSubset(of: underway.map(\.id)) { Task { await load() } }
        }
    }

    /// The folder itself, with its bars.
    private var page: some View {
        LoadedView(state: listing, retry: load) { now in
            Group {
                // Rows that swipe are a list's; a grid of pictures is a page that scrolls. Which one
                // shows is the reader's choice in the View menu, never the size of the screen.
                if prefs.grid { tiles(now.here) } else { list(now.here) }
            }
            .refreshable { await load() }
        }
        .said($said)
        // Above the tab bar, and above the playing song's strip when there is one
        .safeAreaInset(edge: .bottom, spacing: 0) {
            let long = going.filter(\.shows)
            VStack(spacing: 0) {
                if !long.isEmpty { FilesExtra.UnderwayStrip(changes: long).transition(.opacity) }
                if selecting { bar.transition(.opacity) }
            }
            .animation(.easeOut(duration: 0.2), value: selecting)
            .animation(.easeOut(duration: 0.2), value: long.map(\.id))
        }
        .background(Theme.bg.ignoresSafeArea())
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .navigationTitle(selecting ? FilesExtra.selected(picked.count) : FilesExtra.name(path))
        .navigationBarTitleDisplayMode(path.isEmpty ? .large : .inline)
        // While files are being selected the way back is Done, as in the system's own lists
        .navigationBarBackButtonHidden(selecting)
        .toolbar { bars }
    }

    /// The questions and sheets the folder puts up. What asks about the Trash hangs on the row, the
    /// tile or the button it's about.
    private var sheets: some View {
        page
            .modifier(NameBox(naming: $naming, name: $newName, rename: rename))
            .modifier(BulkTagBox(tagging: $tagging, tag: $tag, apply: applyTag))
            .modifier(LockedBoxes(locking: $locking, unlocking: $unlocking, password: $password, lock: lock, stopLocking: stopLocking))
            .problem($problem)
            .addSheets($adding, folder: path)
            .sheet(item: $moving) { what in
                FolderPicker(title: "Move to", action: "Move here", hidden: { if case .folder(let n) = what { [join(n)] } else { [] } }()) { to in
                    Task { await move(what, to: to) }
                }
            }
            .sheet(item: $asking) { ask in
                switch ask.what {
                case .move:
                    FolderPicker(title: "Move \(FilesExtra.files(ask.files.count)) to", action: "Move here") { to in move(ask.files, to: to) }
                case .album:
                    AlbumChooser(items: ask.files.map(\.id)) { words in
                        said = Said(words)
                        stopSelecting()
                    }
                case .details:
                    FilesExtra.BulkDetailsSheet(files: ask.files, details: ask.details) { edit(ask.files, $0) }
                case .copies:
                    FilesExtra.BulkCopiesSheet(files: ask.files, shared: stopSelecting)
                }
            }
            .sheet(item: $sharing) { how in
                switch how {
                case .accounts(let folder):
                    FilesExtra.SharedFolderSheet(path: folder) { said = Said($0) }.presentationDetents([.medium, .large])
                case .link(let folder):
                    FilesExtra.SharedLinkSheet(to: .folder(folder)).presentationDetents([.medium, .large])
                case .drop(let folder):
                    FilesExtra.SharedDropSheet(path: folder)
                }
            }
    }

    // ---------------------------------------------------------------- the bars

    @ToolbarContentBuilder private var bars: some ToolbarContent {
        if selecting {
            ToolbarItem(placement: .topBarLeading) {
                Button(allPicked ? "Deselect all" : "Select all") { picked = allPicked ? [] : Set(free.map(\.id)) }
                    .accessibilityIdentifier("browseSelectAll")
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button("Done") { stopSelecting() }
                    .fontWeight(.semibold)
                    .accessibilityIdentifier("browseSelectDone")
            }
        } else {
            if !path.isEmpty, session.canEdit {       // OneNAS's top folders are its own: things are added inside them
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        AddMenu(adding: $adding)
                        Divider()
                        Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = .newFolder }
                    } label: {
                        Label("Add", systemImage: "plus")
                    }
                    .accessibilityIdentifier("addHere")
                }
            }
            ToolbarItem(placement: .topBarTrailing) { viewMenu }
        }
    }

    /// How the folder is shown, and what the web's bar over a listing does with the folder itself,
    /// in the web's order.
    private var viewMenu: some View {
        Menu {
            Button("Select", systemImage: "checkmark.circle") { select() }
                .disabled(files.isEmpty)
                .accessibilityIdentifier("browseSelect")
            Picker("Show as", selection: $layout) {
                Label("List", systemImage: "list.bullet").tag(BrowseLayout.list)
                Label("Grid", systemImage: "square.grid.2x2").tag(BrowseLayout.grid)
            }
            Section {
                Picker("Sort by", selection: $sort) {
                    Text("Name").tag(BrowseSort.name)
                    Text("Newest first").tag(BrowseSort.newest)
                    Text("Oldest first").tag(BrowseSort.oldest)
                    Text("Largest first").tag(BrowseSort.largest)
                }
                .pickerStyle(.menu)
                // The web's two Browse options, under its names for them
                Toggle("Folder sizes and file counts", isOn: $showsSizes)
                Toggle("Hidden folders", isOn: $showsHidden)
                Button("More options…", systemImage: "slider.horizontal.3") { router.push(.options("browse")) }
            }
            if path.isEmpty {
                if isOwner {
                    Section { Button("Import", systemImage: "square.and.arrow.down.on.square") { router.push(.page(.importing)) } }
                }
            } else {
                Section {
                    Button("Search here", systemImage: "magnifyingglass") { router.push(.search(SearchQuery(folder: path, sort: .newest))) }
                    // The top of the NAS can't be shared
                    if maySharePage { Button("Share folder", systemImage: "person.badge.plus") { sharing = .accounts(path) } }
                    if asksHere { Button("Ask", systemImage: "sparkles") { router.push(.ask(folder: path)) } }
                    if session.canEdit {
                        Button("Share a link…", systemImage: "link") { sharing = .link(path) }
                        Button("Get files…", systemImage: "tray.and.arrow.down") { sharing = .drop(path) }
                    }
                }
            }
        } label: {
            Label("View", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("viewOptions")
    }

    /// What can be done with the selected files, above the tab bar. An account that only looks
    /// gets what it may do: an album, and a copy on this iPhone.
    private var bar: some View {
        FilesExtra.BulkBar {
            if session.canEdit {
                FilesExtra.BulkButton(title: "Move", icon: "folder") { ask(.move) }
                    .accessibilityIdentifier("browseBulkMove")
            }
            FilesExtra.BulkButton(title: "Album", icon: "rectangle.stack.badge.plus", says: "Add to album") { ask(.album) }
                .accessibilityIdentifier("browseBulkAlbum")
            FilesExtra.BulkButton(title: "Keep", icon: "arrow.down.circle", says: "Keep on this iPhone") {
                FilesExtra.BulkKeeper.shared.keep(chosen, with: session)
                stopSelecting()
            }
            .accessibilityIdentifier("browseBulkKeep")
            // For an account that may do more, it's in More
            if !session.canEdit {
                FilesExtra.BulkButton(title: "Share", icon: "square.and.arrow.up", says: "Share or save copies") { ask(.copies) }
                    .accessibilityIdentifier("browseBulkShare")
            }
            if session.canEdit {
                FilesExtra.BulkButton(title: "Trash", icon: "trash", says: "Move to Trash", warns: true) { trashingPicked = true }
                    .accessibilityIdentifier("browseBulkTrash")
                    .confirmationDialog(FilesExtra.trashQuestion(picked.count), isPresented: $trashingPicked, titleVisibility: .visible) {
                        Button("Move to Trash", role: .destructive, action: trashPicked)
                    } message: {
                        Text(picked.count == 1 ? "You can put it back from the Trash." : "You can put them back from the Trash.")
                    }
                more
            }
        }
        .disabled(picked.isEmpty || held.contains { !$0.files.isDisjoint(with: picked) })
    }

    /// The rest of the web's bulk bar, and what a file's page can do that's as good for many.
    private var more: some View {
        let all = chosen
        let pictures = all.filter { $0.kind == "image" || $0.kind == "video" }
        let pdfs = all.filter { $0.type == "pdf" }, pages = all.filter { $0.kind == "pdf" || $0.kind == "image" }
        // What's for some of the selected files only says for how many
        func words(_ title: String, _ some: [Item]) -> String {
            some.count == all.count ? title : "\(title) (\(some.count.formatted()) of \(all.count.formatted()))"
        }
        return Menu {
            Button("Add tag", systemImage: "tag") { tag = ""; tagging = .add }
            Button("Remove tag", systemImage: "tag.slash") { tag = ""; tagging = .remove }
            Menu("Set category", systemImage: "square.grid.2x2") {
                Button("(none)") { edit(.category("")) }
                ForEach(session.config?.categories ?? [], id: \.self) { name in
                    Button(name) { edit(.category(name)) }
                }
            }
            Button("Edit details…", systemImage: "square.and.pencil") { ask(.details) }
            Section {
                Button("Share or save copies", systemImage: "square.and.arrow.up") { ask(.copies) }
                Button("Rename…", systemImage: "pencil") {
                    sentToRename = all
                    router.push(.rename(all))
                }
                if FilesExtra.arePages(all) {
                    Button(all.count > 1 ? "Combine into a PDF" : "Edit pages", systemImage: "doc.on.doc") { router.push(.pdfPages(all)) }
                }
            }
            Section {
                if !pictures.isEmpty {
                    let on = !pictures.allSatisfy { $0.sensitive == true }
                    Button(words(on ? "Mark as sensitive" : "Not sensitive", pictures), systemImage: on ? "eye.slash" : "eye") { mark(pictures, sensitive: on) }
                }
                if isOwner, !pdfs.isEmpty {
                    Button(words("Make searchable", pdfs), systemImage: "doc.text.magnifyingglass") { makeSearchable(pdfs) }
                }
                if isOwner, !pages.isEmpty, session.config?.has(addon: "ai") == true {
                    Button(words("Read with AI vision", pages), systemImage: "text.viewfinder") { asksToRead = true }
                }
            }
        } label: {
            FilesExtra.BulkLabel(title: "More", icon: "ellipsis.circle")
        }
        .accessibilityLabel("More for the selected files")
        .accessibilityIdentifier("browseBulkMore")
        .confirmationDialog("Read \(FilesExtra.files(pages.count)) with AI vision?", isPresented: $asksToRead, titleVisibility: .visible) {
            Button("Read with AI vision") { readWithAI(pages) }
        } message: {
            Text(pages.count == 1 ? "The AI looks at each page of it." : "The AI looks at each page, one file after another. Many can take it a while.")
        }
    }

    // ---------------------------------------------------------------- folders, then files

    /// The screen's width, before it has been measured: an iPhone's.
    private var across: CGFloat { width > 0 ? width : 390 }

    /// A list's rows keep to a comfortable width, in the middle of a wide screen.
    private var listMargin: CGFloat { max(edge, (across - 720) / 2) }

    /// The folders as tiles, then the files as rows: each swipes, and holds a menu.
    private func list(_ here: BrowseResult) -> some View {
        List {
            if hasHead {
                Section {
                    head
                        .listRowInsets(EdgeInsets())
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                }
            }
            ForEach(groups(here.folders)) { group in
                Section {
                    // The list rounds off its sections' corners more than a tile's own: the first
                    // and last rows stand clear of that, so no tile's corner is shaved
                    folderRows(group.folders, in: across - listMargin * 2, clear: 7)
                        .listRowInsets(EdgeInsets(top: 5, leading: 0, bottom: 5, trailing: 0))
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                } header: {
                    if let title = group.title { Text(title) }
                }
            }
            if !here.files.isEmpty {
                Section {
                    ForEach(here.files) { item in
                        let away = isOnItsWay(item.id)
                        fileRow(item)
                            .modifier(StepsBack(away: away))
                            .modifier(TrashQuestion(what: .file(item), trashing: $trashing, trash: trash))
                            .listRowInsets(EdgeInsets(top: prefs.compact ? 6 : 9, leading: 14, bottom: prefs.compact ? 6 : 9, trailing: 14))
                            .listRowBackground(selecting && picked.contains(item.id) ? Theme.shared.soft : Theme.card)
                            .contextMenu { if !selecting, !away { fileMenu(item) } }
                            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                                // Trash asks first, so the row stays where it is until the answer
                                if session.canEdit, !selecting, !away {
                                    Button("Trash", systemImage: "trash") { trashing = .file(item) }.tint(Theme.critical)
                                    Button("Move", systemImage: "folder") { moving = .file(item) }.tint(Theme.shared.underWhite)
                                }
                            }
                    }
                } header: {
                    if !here.folders.isEmpty, showsSizes { Text(FilesExtra.files(here.files.count)) }
                } footer: {
                    if here.files.count >= 3000 { Text(Self.cutOff) }
                }
            }
            if here.folders.isEmpty, here.files.isEmpty { Section { nothing } }
        }
        .themedList()
        .contentMargins(.horizontal, listMargin, for: .scrollContent)
        .contentMargins(.top, 6, for: .scrollContent)
        .listSectionSpacing(.compact)
    }

    /// A file's row: it leads to the file, or, while files are being selected, a tap picks it.
    @ViewBuilder
    private func fileRow(_ item: Item) -> some View {
        if selecting {
            let on = picked.contains(item.id)
            Button { pick(item.id) } label: {
                HStack(spacing: 12) {
                    PickMark(picked: on ? .yes : .no)
                    ItemRow(item: item, chips: true)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(on ? .isSelected : [])
        } else {
            NavigationLink(value: Route.item(item)) { ItemRow(item: item, chips: true) }
        }
    }

    /// The folders as tiles, then the files as a grid of pictures.
    private func tiles(_ here: BrowseResult) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if hasHead { head }
                ForEach(groups(here.folders)) { group in
                    if let title = group.title { SectionHeading(title) }
                    LazyVStack(spacing: 10) { folderRows(group.folders, in: min(across, 1180) - edge * 2) }
                }
                if !here.files.isEmpty {
                    if !here.folders.isEmpty, showsSizes { SectionHeading(FilesExtra.files(here.files.count)) }
                    grid(here.files)
                    if here.files.count >= 3000 {
                        Text(Self.cutOff).font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                    }
                }
                if here.folders.isEmpty, here.files.isEmpty { nothing }
            }
            .padding(.horizontal, edge)
            .padding(.top, 8)
            .padding(.bottom, 28)
            .frame(maxWidth: 1180)
            .frame(maxWidth: .infinity)
        }
    }

    private static let cutOff = "Showing the first 3,000 files. Search to find the rest."

    // What stands over the folders. At the top of the NAS it's the web's other tabs of this page:
    // Shared, and what's kept on this device. A few folders down it's the way back up.

    private var isDeep: Bool { path.contains("/") }
    private var hasHead: Bool { path.isEmpty || isDeep }

    private var head: some View {
        Group {
            if isDeep {
                // Words stand in from the cards' edge, as the headings do; a chip has an edge of its own
                FilesExtra.Crumbs(path: path) { router.go(to: $0) }.padding(.horizontal, 4)
            } else {
                Flow(spacing: 8, lineSpacing: 8) {
                    Button { router.push(.page(.shared)) } label: { SearchChip(text: "Shared", icon: "person.2") }
                        .accessibilityIdentifier("browseShared")
                    Button { router.push(.offline) } label: { SearchChip(text: Page.offline.title, icon: Page.offline.icon) }
                        .accessibilityIdentifier("browseOffline")
                }
                .buttonStyle(.plain)
            }
        }
        .modifier(StepsBack(away: selecting))
    }

    /// A folder with nothing in it: the web's words, and what can be done about it from here.
    private var nothing: some View {
        EmptyNote(icon: "folder", title: "Nothing here yet",
                      text: session.canEdit && !path.isEmpty ? "Tap + to add photos, files or a scan." : "Files show here once OneNAS has indexed them.")
    }

    /// Folders that are shown together. All of them are, unless this account wants the other drives
    /// in a row of their own above the rest: then each has its name over it.
    private struct FolderGroup: Identifiable {
        var title: String?
        var folders: [BrowseFolder]

        var id: String { title ?? "" }
    }

    /// The folders here that are other drives, when those are wanted apart.
    private var drives: Set<String> { path.isEmpty && otherDrives == .group ? Set(session.config?.drives ?? []) : [] }

    private func groups(_ folders: [BrowseFolder]) -> [FolderGroup] {
        let drives = drives
        let apart = folders.filter { drives.contains($0.name) }, rest = folders.filter { !drives.contains($0.name) }
        let all = apart.isEmpty ? [FolderGroup(folders: rest)]
                                : [FolderGroup(title: "Drives", folders: apart), FolderGroup(title: "Folders", folders: rest)]
        return all.filter { !$0.folders.isEmpty }
    }

    /// Folders as tiles, as the web app shows them: as many across as fit, which is two on most
    /// iPhones and one with large type or on a narrow screen. Each row's tiles are as tall as its
    /// tallest, so a long name doesn't leave the row ragged. A row is built as it scrolls in: a
    /// music or photo folder can hold hundreds.
    private func folderRows(_ all: [BrowseFolder], in room: CGFloat, clear: CGFloat = 0) -> some View {
        let per = CardColumns.count(in: room, least: tileWidth, spacing: 10)
        let rows = stride(from: 0, to: all.count, by: per).map { Array(all[$0..<min($0 + per, all.count)]) }
        return ForEach(rows.indices, id: \.self) { row in
            HStack(alignment: .top, spacing: 10) {
                ForEach(rows[row], id: \.name) { folder in folderTile(folder) }
                ForEach(0..<(per - rows[row].count), id: \.self) { _ in Color.clear.frame(maxWidth: .infinity).frame(height: 1) }
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, row == 0 ? clear : 0)
            .padding(.bottom, row == rows.count - 1 ? clear : 0)
            .modifier(StepsBack(away: selecting))
        }
    }

    /// One folder's tile. Two things a tile can't be here. A NavigationLink: in a list's row each
    /// gets the row's arrow and the whole row's tap. And a view with a contextMenu: the list gives
    /// the row one menu, the first tile's, whichever tile is held. So a tile is a button that
    /// opens the folder, and one that holds a menu of its own.
    @ViewBuilder
    private func folderTile(_ folder: BrowseFolder) -> some View {
        let full = join(folder.name), away = held.contains { $0.folders.contains(full) }
        let tile = FolderTile(folder: folder, top: path.isEmpty, sizes: showsSizes, drive: drives.contains(folder.name))
        if folder.locked == true {
            // Only the owner is shown a locked folder. It isn't one of OneNAS's folders any more:
            // it opens on a page of its own, after the password, and can only stop being locked.
            Menu {
                Button("Open", systemImage: "lock.open") { router.push(.locked(full)) }
                if isOwner {
                    Button("Stop locking", systemImage: "lock.slash") { password = ""; unlocking = full }
                }
            } label: {
                tile
            } primaryAction: {
                router.push(.locked(full))
            }
            .buttonStyle(.plain)
            .modifier(StepsBack(away: away))
        } else if !session.canEdit, !mayShare(folder) {
            Button { router.push(.folder(full)) } label: { tile }
                .buttonStyle(.plain)
        } else {
            Menu {
                folderMenu(folder, at: full)
            } label: {
                tile
            } primaryAction: {
                router.push(.folder(full))
            }
            .buttonStyle(.plain)
            .modifier(StepsBack(away: away))
            .modifier(TrashQuestion(what: .folder(folder.name), trashing: $trashing, trash: trash))
        }
    }

    /// The web's menu for a folder, in its order. An account that only looks has the one thing in
    /// it that the web keeps on the folder's own page: sharing it with the other accounts.
    @ViewBuilder
    private func folderMenu(_ folder: BrowseFolder, at full: String) -> some View {
        if session.canEdit {
            Button("Rename", systemImage: "pencil") { newName = folder.name; naming = .folder(folder.name) }
            if !path.isEmpty { Button("Move", systemImage: "folder") { moving = .folder(folder.name) } }
        }
        if mayShare(folder) { Button("Share folder", systemImage: "person.badge.plus") { sharing = .accounts(full) } }
        if session.canEdit {
            Button("Share a link…", systemImage: "link") { sharing = .link(full) }
        }
        if asksHere { Button("Ask about it", systemImage: "sparkles") { router.push(.ask(folder: full)) } }
        if isOwner {
            Button("Lock folder…", systemImage: "lock") { locking = full }
        }
        if session.canEdit {
            Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = .folder(folder.name) }.tint(.red)
        }
    }

    @ViewBuilder
    private func fileMenu(_ item: Item) -> some View {
        Button("Select", systemImage: "checkmark.circle") { select(item.id) }
        if session.canEdit {
            Button("Rename", systemImage: "pencil") { newName = item.name; naming = .file(item) }
            Button("Move", systemImage: "folder") { moving = .file(item) }
            Button("Move to Trash", systemImage: "trash", role: .destructive) { trashing = .file(item) }.tint(.red)
        }
    }

    private func grid(_ files: [Item]) -> some View {
        // No wider than the Library's covers get: on a narrow screen one has to fit
        let least = min(prefs.compact ? compactWidth : pictureWidth, LibPoster.widest)
        return LazyVGrid(columns: [GridItem(.adaptive(minimum: least), spacing: 10, alignment: .top)], spacing: 14) {
            ForEach(files) { item in
                let away = isOnItsWay(item.id)
                if selecting {
                    let on = picked.contains(item.id)
                    Button { pick(item.id) } label: {
                        ItemTile(item: item)
                            .overlay(alignment: .topLeading) { PickMark(picked: on ? .yes : .no, overPicture: true).padding(6) }
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(on ? .isSelected : [])
                    .modifier(StepsBack(away: away))
                } else {
                    NavigationLink(value: Route.item(item)) { ItemTile(item: item) }
                        .buttonStyle(.plain)
                        .modifier(StepsBack(away: away))
                        .contextMenu { if !away { fileMenu(item) } }
                        .modifier(TrashQuestion(what: .file(item), trashing: $trashing, trash: trash))
                }
            }
        }
    }

    private func join(_ name: String) -> String { path.isEmpty ? name : "\(path)/\(name)" }

    /// Locking is the owner's: the NAS answers anyone else as if there were no such thing.
    private var isOwner: Bool { session.config?.me.owner == true }

    /// Every account may share the folders it has with the others. One that's kept to some folders
    /// also sees the ones above those, only as the way down to them, and the NAS won't have these
    /// shared. It lists them without saying whether they're locked, which tells them from the rest.
    private func mayShare(_ folder: BrowseFolder) -> Bool {
        guard folder.locked == nil, let me = session.config?.me, me.isLimited else { return true }
        return FilesExtra.isWithin(join(folder.name), (me.folders ?? []) + [me.home].compactMap { $0 })
    }

    /// The same for the folder this page shows.
    private var maySharePage: Bool {
        guard session.config?.me.isLimited == true, let here = listing.value?.here else { return true }
        return !here.folders.contains { $0.locked == nil }
    }

    /// Asking about a folder is for every account that isn't kept to some folders.
    private var asksHere: Bool { Page.ask.isOffered(by: session.config) }

    /// Files opens in the folder this account chose for it, with the top one step back. Once: who goes
    /// up from there is at the top and stays there, until another folder is chosen.
    private func goToStart() {
        guard startedIn == nil || setAside, startsIn != startedIn else { return }
        startedIn = startsIn
        guard let start = FilesExtra.folder(typed: startsIn) else { return }
        // It's where the tab opens, not a page somebody went to: it's simply there
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) { router.push(.folder(start)) }
    }

    private func load() async {
        let last = listing.value?.id
        await session.load($listing, round: $round) { client in
            var now = Listing(here: try await client.browse(path, sort: sort, hidden: showsHidden))
            if !path.isEmpty, session.config?.me.owner != false, now.here.files.isEmpty, now.here.folders.allSatisfy({ $0.locked == true }) {
                // To the owner a locked folder answers as one with nothing in it, or nothing but locked folders
                now.locked = FilesExtra.isWithin(path, (try? await client.lockedFolders()) ?? [])
            }
            return now
        }
        // Still the one from before when the NAS couldn't be asked, or was asked again since
        guard selecting, let now = listing.value, now.id != last else { return }
        // A file that has gone can't stay picked
        picked.formIntersection(now.here.files.map(\.id))
        // Renamed: that was what they were selected for
        if !sentToRename.isEmpty {
            let names = Dictionary(now.here.files.map { ($0.id, $0.name) }, uniquingKeysWith: { a, _ in a })
            if sentToRename.contains(where: { names[$0.id] != $0.name }) { stopSelecting() }
            sentToRename = []
        }
    }

    private func rename(_ what: Naming) async {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name != what.name else { return }
        let doing = what.id == "new" ? "Making “\(name)”…" : "Renaming “\(what.name)”…"
        await changeOne(what.changed("Renamed", me: me), doing, file: what.file, folder: what.folder) { c in
            switch what {
            case .newFolder: try await c.newFolder(in: path, name: name)
            case .file(let item): try await c.rename(item: item.id, to: name)
            case .folder(let old): try await c.rename(folder: join(old), to: name)
            }
        }
    }

    private func move(_ what: Naming, to folder: String) async {
        // Where it is now. The NAS would leave a file be, but give a folder a second name.
        guard folder != path else { return said = Said("It's in this folder already") }
        await changeOne(what.changed("Moved", me: me), "Moving “\(what.name)”…", file: what.file, folder: what.folder, to: folder) { c in
            switch what {
            case .file(let item): _ = try FilesExtra.moved(await c.move(items: [item.id], to: folder))
            case .folder(let name): _ = try FilesExtra.moved(await c.move(folders: [join(name)], to: folder))
            case .newFolder: break
            }
        }
    }

    private func trash(_ what: Trashing) async {
        await changeOne(Said("Moved to the Trash", see: .trash, me: me), "Moving “\(what.name)” to the Trash…", file: what.file, folder: what.folder) { c in
            switch what {
            case .file(let item): _ = try FilesExtra.trashed(await c.trash(items: [item.id]))
            case .folder(let name): _ = try FilesExtra.trashed(await c.trash(folders: [join(name)]))
            }
        }
    }

    /// Makes a change to one file or folder. When the NAS has taken it, it's said in the web's
    /// words; either way the folder is read again.
    private func changeOne(_ words: Said?, _ doing: String, file: Int? = nil, folder: String? = nil, to: String? = nil,
                           _ work: (OneNASClient) async throws -> Void) async {
        await during(doing, files: [file].compactMap { $0 }, folders: [folder].compactMap { $0 }, to: to) {
            var taken = false
            problem = await session.attempt {
                try await work($0)
                taken = true
            }
            if taken { said = words }
        }
    }

    // ---------------------------------------------------------------- while the NAS is at it

    /// What can be seen here of the changes the NAS is at, whichever page asked for them.
    private var going: [FilesExtra.Underway.Change] { FilesExtra.Underway.shared.changes(in: path, on: session.client) }

    /// Those, and the ones that are done and still listed as they were.
    private var held: [FilesExtra.Underway.Change] { going + underway }

    private func isOnItsWay(_ file: Int) -> Bool { held.contains { $0.files.contains(file) } }

    /// Makes a change, and reads the folder again after it, whatever came of it. Until then what it's
    /// about can't be changed a second time: it may take the NAS minutes. `folders` are names in here.
    private func during(_ words: String, files: [Int] = [], folders: [String] = [], to: String? = nil, _ change: () async -> Void) async {
        let this = FilesExtra.Underway.Change(words: words, places: [path, to].compactMap { $0 }, files: Set(files), folders: Set(folders.map(join)),
                                              client: session.client)
        underway.append(this)
        await FilesExtra.Underway.shared.during(this, change)
        await load()
        underway.removeAll { $0.id == this.id }
    }

    // ---------------------------------------------------------------- selecting many

    private var files: [Item] { listing.value?.here.files ?? [] }
    /// The ones that can be picked: not those that are on their way somewhere already.
    private var free: [Item] {
        let away = held.reduce(into: Set<Int>()) { $0.formUnion($1.files) }
        return files.filter { !away.contains($0.id) }
    }
    private var allPicked: Bool { !free.isEmpty && free.allSatisfy { picked.contains($0.id) } }
    /// The selected files, in the folder's order.
    private var chosen: [Item] { files.filter { picked.contains($0.id) } }

    /// Starts selecting, with one file picked already when it was started from that file's menu.
    private func select(_ first: Int? = nil) {
        picked = first.map { Set([$0]) } ?? []
        selecting = true
    }

    private func stopSelecting() {
        selecting = false
        picked = []
    }

    private func pick(_ id: Int) {
        if picked.contains(id) { picked.remove(id) } else { picked.insert(id) }
    }

    /// Puts up a sheet about the files that are selected now.
    private func ask(_ what: FilesExtra.BulkAsk.What) {
        guard !chosen.isEmpty else { return }
        asking = FilesExtra.BulkAsk(what: what, files: chosen)
        if let unsaved, unsaved.files.isSuperset(of: chosen.map(\.id)) { asking?.details = unsaved.details }
    }

    /// Makes one change to many files. When the NAS has taken it, what it did is said in the web's
    /// words, the selection is put away and the folder is read again. When some of them wouldn't
    /// change it says why, and those are the ones still selected once the folder has been read.
    private func change(_ items: [Item], _ doing: String, to folder: String? = nil,
                        _ work: @escaping (OneNASClient, [Int]) async throws -> FilesExtra.BulkResult) {
        let ids = items.map(\.id)
        guard !ids.isEmpty else { return }
        Task {
            await during(doing, files: ids, to: folder) {
                var result: FilesExtra.BulkResult?, asked = false
                problem = await session.attempt {
                    asked = true
                    result = try await work($0, ids)
                }
                if let result {
                    if let why = result.why {
                        problem = "\(result.words). \(why)"
                        if let left = result.left { picked.subtract(Set(ids).subtracting(left)) }
                    } else {
                        said = result.page.map { Said(result.words, see: $0, me: me) } ?? Said(result.words)
                        putAway(ids)
                    }
                } else if asked, session.away {
                    // It went off and wasn't heard of again: the NAS may do it all the same, and one
                    // more tap would ask for it twice
                    putAway(ids)
                }
            }
        }
    }

    /// The files a change was about aren't selected any more. Others picked since then still are.
    private func putAway(_ ids: [Int]) {
        picked.subtract(ids)
        if picked.isEmpty { stopSelecting() }
    }

    private func move(_ items: [Item], to folder: String) {
        guard folder != path else { return said = Said("They're in this folder already") }
        change(items, "Moving \(FilesExtra.files(items.count))…", to: folder) { client, ids in try FilesExtra.moved(await client.move(items: ids, to: folder)) }
    }

    private func trashPicked() {
        change(chosen, "Moving \(FilesExtra.files(chosen.count)) to the Trash…") { client, ids in try FilesExtra.trashed(await client.trash(items: ids)) }
    }

    private func edit(_ what: FilesExtra.BulkChange) {
        change(chosen, "Updating \(FilesExtra.files(chosen.count))…") { client, ids in
            let updated = try await client.bulkEdit(ids, what)
            return FilesExtra.BulkResult(words: "Updated \(FilesExtra.files(updated))")
        }
    }

    private func edit(_ items: [Item], _ details: FilesExtra.BulkDetails) {
        unsaved = (Set(items.map(\.id)), details)
        change(items, "Updating \(FilesExtra.files(items.count))…") { client, ids in
            let result = try await FilesExtra.edit(ids, details, on: client)
            if result.why == nil { unsaved = nil }
            return result
        }
    }

    private func mark(_ items: [Item], sensitive: Bool) {
        let mode = session.config?.sensitiveMode ?? .blur
        change(items, "Updating \(FilesExtra.files(items.count))…") { client, ids in
            let came = try await FilesExtra.each(ids) { try await client.markSensitive(item: $0, on: sensitive) }
            return FilesExtra.BulkResult(words: FilesExtra.marked(came.done, sensitive: sensitive, mode), why: came.why, left: came.left)
        }
    }

    private func makeSearchable(_ items: [Item]) {
        change(items, "Queuing \(FilesExtra.files(items.count))…") { client, ids in
            FilesExtra.queued(try await FilesExtra.each(ids) { try await client.makeSearchable(item: $0) },
                              one: "It'll be a searchable PDF in a minute or two.", then: "OneNAS makes them searchable one after another.")
        }
    }

    private func readWithAI(_ items: [Item]) {
        change(items, "Queuing \(FilesExtra.files(items.count))…") { client, ids in
            FilesExtra.queued(try await FilesExtra.each(ids) { try await client.readWithAI(item: $0) },
                              one: "The AI will read it next.", then: "The AI will read them next.")
        }
    }

    private func applyTag(_ which: FilesExtra.BulkTagging) {
        let name = tag.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        edit(which == .add ? .addTag(name) : .removeTag(name))
    }

    // ---------------------------------------------------------------- locking

    private func lock(_ folder: String) {
        let name = FilesExtra.name(folder)
        Task {
            await during("Locking “\(name)”…", folders: [name]) {
                var reply: FilesExtra.LockedReply?
                problem = await session.attempt { reply = try await $0.lockFolder(folder) }
                if let reply { said = Said(reply.words) }
            }
        }
    }

    private func stopLocking(_ folder: String) {
        // The password goes to the NAS and the box is emptied in the same breath: it's kept nowhere
        let typed = password
        password = ""
        guard !typed.isEmpty else { return }
        let name = FilesExtra.name(folder)
        // The folder's tile says "Empty" until OneNAS has been through it: the words say why
        Task {
            await changeOne(Said("OneNAS will index it again. That can take a while."), "Unlocking “\(name)”…", folder: name) {
                try await $0.stopLocking(folder, password: typed)
            }
        }
    }
}

/// Asks before something goes to the Trash. It hangs on the row or the tile it's about: iOS draws
/// the question beside the view it's attached to.
private struct TrashQuestion: ViewModifier {
    var what: BrowseView.Trashing
    /// What's being asked about, if anything is.
    @Binding var trashing: BrowseView.Trashing?
    var trash: (BrowseView.Trashing) async -> Void

    func body(content: Content) -> some View {
        content.confirmationDialog(what.question, isPresented: Binding(get: { trashing?.id == what.id }, set: { if !$0 { trashing = nil } }),
                                   titleVisibility: .visible) {
            Button("Move to Trash", role: .destructive) { Task { await trash(what) } }
        } message: {
            Text("It stays in OneNAS's Trash for a while, where it can be put back.")
        }
    }
}

/// What can't be used now steps back until it can: the folders while files are being selected, and
/// what's on its way somewhere else.
private struct StepsBack: ViewModifier {
    var away: Bool

    func body(content: Content) -> some View {
        content.disabled(away).opacity(away ? 0.45 : 1)
    }
}

/// The box a new name is typed in, for a file, a folder or a new folder.
private struct NameBox: ViewModifier {
    @Binding var naming: BrowseView.Naming?
    @Binding var name: String
    var rename: (BrowseView.Naming) async -> Void

    func body(content: Content) -> some View {
        let isNaming = Binding(get: { naming != nil }, set: { if !$0 { naming = nil } })
        let isNew = naming?.id == "new"
        return content
            .alert(isNew ? "New folder" : "Rename", isPresented: isNaming, presenting: naming) { what in
                TextField("Name", text: $name)
                Button("Cancel", role: .cancel) {}
                Button(isNew ? "Create" : "Rename") { Task { await rename(what) } }
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
    }
}

/// The box a tag is typed in, to put on the selected files or take off them.
private struct BulkTagBox: ViewModifier {
    @Binding var tagging: FilesExtra.BulkTagging?
    @Binding var tag: String
    var apply: (FilesExtra.BulkTagging) -> Void

    func body(content: Content) -> some View {
        let isTagging = Binding(get: { tagging != nil }, set: { if !$0 { tagging = nil } })
        return content
            .alert(tagging?.title ?? "", isPresented: isTagging, presenting: tagging) { which in
                TextField("Tag", text: $tag)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                Button("Cancel", role: .cancel) {}
                Button(which.action) { apply(which) }
                    .disabled(tag.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            } message: { which in
                Text(which.question)
            }
    }
}

/// What locking asks: the web's words before a folder is locked, and the owner's password before
/// one stops being locked.
private struct LockedBoxes: ViewModifier {
    @Binding var locking: String?
    @Binding var unlocking: String?
    @Binding var password: String
    var lock: (String) -> Void
    var stopLocking: (String) -> Void

    func body(content: Content) -> some View {
        let isLocking = Binding(get: { locking != nil }, set: { if !$0 { locking = nil } })
        let isUnlocking = Binding(get: { unlocking != nil }, set: { if !$0 { unlocking = nil } })
        let lockQuestion: String = locking.map { "Lock \($0)?" } ?? ""
        let unlockQuestion: String = unlocking.map { "Stop locking \($0)?" } ?? ""
        return content
            .alert(lockQuestion, isPresented: isLocking, presenting: locking) { folder in
                Button("Cancel", role: .cancel) {}
                Button("Lock folder") { lock(folder) }
            } message: { _ in
                Text("OneNAS will forget everything it indexed inside it (it won't be in search, Ask, Home or alerts), turn off its share links, and ask for your password to open it. The files themselves don't change.")
            }
            .alert(unlockQuestion, isPresented: isUnlocking, presenting: unlocking) { folder in
                SecureField("Your OneNAS password", text: $password)
                    .textContentType(.password)
                Button("Cancel", role: .cancel) { password = "" }
                Button("Stop locking") { stopLocking(folder) }.disabled(password.isEmpty)
            } message: { _ in
                Text("OneNAS will index it again. Type your OneNAS password.")
            }
    }
}

/// A folder, as a tile: its icon, its name, and how much is in it.
struct FolderTile: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var folder: BrowseFolder
    /// One of the NAS's own top folders: the well-known ones get an icon of their own.
    var top = false
    /// How much is in it, under its name: the web's "Folder sizes and file counts". A locked
    /// folder says it's locked either way.
    var sizes = true
    /// Another drive's folder, in the row the drives have to themselves.
    var drive = false

    var body: some View {
        let locked = folder.locked == true
        HStack(spacing: 10) {
            IconTile(icon: locked ? "lock.fill" : drive ? "externaldrive.fill" : top ? Self.icon(for: folder.name) : "folder.fill", size: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text(folder.name).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                    .lineLimit(typeSize.isAccessibilitySize ? 4 : 2).multilineTextAlignment(.leading)
                if !facts.isEmpty {
                    Group {
                        if facts.count == 2 {
                            // "12,845 files · 128.4 GB" on one line where there's room, else the size
                            // under the count: a big folder's size is never cut short
                            ViewThatFits(in: .horizontal) {
                                Text(detail).lineLimit(1)
                                VStack(alignment: .leading, spacing: 0) { ForEach(facts, id: \.self) { Text($0) } }
                            }
                        } else {
                            Text(detail)
                        }
                    }
                    .font(.caption).foregroundStyle(Theme.muted).multilineTextAlignment(.leading)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, minHeight: 60, maxHeight: .infinity, alignment: .leading)
        .card(padding: 0)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityLabel([folder.name, locked ? "locked folder" : "folder", locked ? "" : detail].filter { !$0.isEmpty }.joined(separator: ", "))
    }

    /// How many files, and how big they are together.
    private var facts: [String] {
        if folder.locked == true { return ["Locked"] }
        if !sizes { return [] }
        if folder.files == 0 { return ["Empty"] }
        return [Upkeep.count(folder.files, "file", "files"), Words.size(folder.bytes)].compactMap { $0 }
    }

    private var detail: String { facts.joined(separator: " · ") }

    /// An icon for the folders most NAS's have at the top. Any other is a folder.
    static func icon(for name: String) -> String {
        switch name.lowercased() {
        case "inbox": "tray.and.arrow.down.fill"
        case "scans": "doc.viewfinder.fill"
        case "documents", "docs", "paperwork": "doc.text.fill"
        case "bills", "receipts", "invoices", "finance", "finances", "taxes": "creditcard.fill"
        case "photos", "pictures", "images": "photo.fill.on.rectangle.fill"
        case "movies", "films", "videos": "film.fill"
        case "shows", "tv", "tv shows", "series": "tv.fill"
        case "music": "music.note"
        case "books", "ebooks": "book.fill"
        case "audiobooks": "headphones"
        case "recipes": "fork.knife"
        case "users", "people", "family", "home": "person.2.fill"
        case "backups", "backup": "externaldrive.fill"
        case "downloads": "arrow.down.circle.fill"
        default: "folder.fill"
        }
    }
}
