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
    @AccountOption("browse.roomy") private var roomy: Bool
    @Environment(\.horizontalSizeClass) private var widthClass
    @Environment(\.verticalSizeClass) private var heightClass
    /// The file whose page is beside the list. It stays chosen when the iPhone is folded, and its page covers the list then.
    @State private var beside: Item?
    /// Counts the changes made from the list to that file: its page is read anew after one.
    @State private var besideRound = 0
    /// The width of the list and what's beside it.
    @State private var whole: CGFloat = 0
    /// How wide a list has to be for columns.
    @ScaledMetric(relativeTo: .body) private var wide = FileListRow.wide
    @State private var naming: Naming?
    @State private var newName = ""
    @State private var trashing: Trashing?
    /// The file whose details are asked for from its menu.
    @State private var editing: Item?
    @State private var problem: String?
    @State private var adding: Adding?
    @State private var moving: Naming?
    #if os(macOS)
    /// A file dragged onto a folder, until the question about it is answered.
    @State private var dropped: Dropped?
    private struct Dropped {
        var item: Item
        var folder: String
    }
    #endif
    @State private var prefs = Prefs.shared
    @State private var width: CGFloat = 0
    /// Files are being selected: a tap picks a file, and the bar of what to do with them is up.
    @State private var selecting = false
    @State private var picked: Set<Int> = []
    /// The files as they were when Rename was opened on them, until it's known what came of it.
    @State private var sentToRename: [Item] = []
    @State private var asking: FilesExtra.BulkAsk?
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
    /// The same for a file's row, where rows stand beside each other.
    @ScaledMetric(relativeTo: .body) private var fileWidth: CGFloat = 290
    /// How far down the page is, whether it's a list or tiles.
    @State private var place = KeptPlace<Spot>()
    private var edge: CGFloat { Space.edge }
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
            case .file(let i): FilesExtra.trashQuestion(i.name)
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
        #if os(macOS)
        .modifier(CountsAsBrowse())
        #endif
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
                // Rows or a grid of pictures is the reader's choice in the View menu. On a wide screen the rows stand
                // beside each other.
                // A Mac's rows stand on one rounded card however narrow the list is
                if prefs.grid || standBeside || ThisDevice.isMac { tiles(now.here) } else { list(now.here) }
            }
            .pulledDown { await load() }
        }
        .said($said)
        // Above the tab bar, and above the playing song's strip when there is one
        .footBar {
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
        #if os(macOS)
        .modifier(MacBrowse(files: files, folder: path, beside: $beside, selecting: $selecting, picked: $picked,
                            rename: { newName = $0.name; naming = .file($0) }, trash: { trashing = .file($0) },
                            trashPicked: { trashingPicked = true },
                            newFolder: powersHere.adds ? { newName = ""; naming = .newFolder } : nil,
                            upload: powersHere.adds ? { adding = .files } : nil))
        .modifier(MacDropTarget(send: powersHere.adds ? { MacDrop.send($0, to: path, with: session) } : nil))
        .confirmationDialog(dropped.map { "Move “\($0.item.name)” to “\(FilesExtra.name($0.folder))”?" } ?? "",
                            isPresented: Binding(get: { dropped != nil }, set: { if !$0 { dropped = nil } }), titleVisibility: .visible, presenting: dropped) { one in
            Button("Move") { Task { await move(.file(one.item), to: one.folder) } }
        }
        #endif
        .padding(.trailing, isSplit ? whole - SideFile.listWidth(in: whole) : 0)
        .accessibilityHidden(isCovered)
        .overlay(alignment: .trailing) { filePane }
        .background(Theme.bg.ignoresSafeArea())
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { whole = $0 }
        .navigationTitle(selecting ? FilesExtra.selected(picked.count) : isCovered ? beside?.name ?? "" : FilesExtra.name(path))
        .navigationBarTitleDisplayMode(.inline)
        #if os(iOS)
        .pageBar(search: nil, isOff: selecting || isCovered) { FolderHead(path: path) }
        #else
        // The window shows the folder's name already. Only the way down to a folder that lies deeper says more
        .folderBar(isOff: selecting || isCovered || !path.contains("/"), buttonsFollow: isSplit) { FolderHead(path: path) }
        #endif
        // While files are being selected the way back is Done, as in the system's own lists. Over the list, a file has a Back of its own
        .hidesBack(selecting || isCovered)
        .toolbar { bars }
    }

    // ---------------------------------------------------------------- a file beside the list

    private var canSplit: Bool { SideFile.fits(width: whole, across: widthClass, height: heightClass) }
    private var isSplit: Bool { canSplit && beside != nil }
    /// Folded with a file chosen: its page is over the list.
    private var isCovered: Bool { !canSplit && beside != nil }

    /// The chosen file's page. It's the same view folded and open, so nothing on it starts over.
    @ViewBuilder private var filePane: some View {
        if let file = beside {
            ItemView(item: file, pane: ItemPane(title: isSplit ? FilesExtra.name(path) : nil, trashed: {
                beside = nil
                Task { await load() }
            }, heard: { now in
                if let listed = files.first(where: { $0.id == now.id }), SideFile.isNews(now, to: listed) { Task { await load() } }
            }))
            .id([file.id, besideRound])
            .frame(width: isSplit ? whole - SideFile.listWidth(in: whole) : nil)
            .overlay(alignment: .leading) { if isSplit { Theme.line.frame(width: 0.5).ignoresSafeArea() } }
        }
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
            .editsDetails($editing, problem: $problem) { now in
                if beside?.id == now.id { besideRound += 1 }
                Task { await load() }
            }
            .bareSheet(item: $moving) { what in
                FolderPicker(title: "Move to", action: "Move here", hidden: { if case .folder(let n) = what { [join(n)] } else { [] } }(), needs: .organize) { to in
                    Task { await move(what, to: to) }
                }
            }
            .bareSheet(item: $asking) { ask in
                switch ask.what {
                case .move:
                    FolderPicker(title: "Move \(FilesExtra.files(ask.files.count)) to", action: "Move here", needs: .organize) { to in move(ask.files, to: to) }
                case .album:
                    AlbumChooser(files: ask.files) { words in
                        said = Said(words)
                        stopSelecting()
                    }
                case .details:
                    FilesExtra.BulkDetailsSheet(files: ask.files, details: ask.details) { edit(ask.files, $0) }
                case .copies:
                    FilesExtra.BulkCopiesSheet(files: ask.files, shared: stopSelecting)
                }
            }
            .bareSheet(item: $sharing) { how in
                switch how {
                case .accounts(let folder):
                    FilesExtra.SharedFolderSheet(path: folder) { said = Said($0) }.presentationDetents([.medium, .large])
                case .link(let folder):
                    FilesExtra.SharedLinkSheet(to: .folder(folder)).presentationDetents([.medium, .large])
                case .file(let id, let name):
                    FilesExtra.SharedLinkSheet(to: .file(id: id, name: name)).presentationDetents([.medium, .large])
                case .drop(let folder):
                    FilesExtra.SharedDropSheet(path: folder)
                }
            }
    }

    // ---------------------------------------------------------------- the bars

    @ToolbarContentBuilder private var bars: some ToolbarContent {
        #if os(macOS)
        // In a folder under another the path stands in the window's name's place, and nothing keeps the buttons at the end
        if path.contains("/"), !isSplit, !selecting, !isCovered { pushApart() }
        #endif
        if selecting {
            ToolbarItem(placement: .topBarLeading) {
                BarButton(allPicked ? "Deselect all" : "Select all") { picked = allPicked ? [] : Set(free.map(\.id)) }
                    .accessibilityIdentifier("browseSelectAll")
            }
            ToolbarItem(placement: .topBarTrailing) {
                BarButton("Done") { stopSelecting() }
                    .fontWeight(.semibold)
                    .accessibilityIdentifier("browseSelectDone")
            }
        } else if isCovered {
            ToolbarItem(placement: .topBarLeading) {
                Button("Back", systemImage: "chevron.backward") { beside = nil }
                    .accessibilityIdentifier("besideBack")
            }
        } else {
            #if os(iOS)
            if powersHere.adds {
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
            #else
            // In the web's order: its three dots, New folder, Upload
            ToolbarItem(placement: .automatic) { viewMenu }
            if powersHere.adds {
                ToolbarItem(placement: .automatic) {
                    Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = .newFolder }
                        .help("New folder")
                        .accessibilityIdentifier("newFolderHere")
                }
                ToolbarItem(placement: .automatic) {
                    Menu {
                        AddMenu(adding: $adding)
                    } label: {
                        Label("Upload", systemImage: "square.and.arrow.up")
                    } primaryAction: {
                        adding = .files
                    }
                    .help("Upload")
                    .accessibilityIdentifier("addHere")
                }
            }
            #endif
            if isSplit {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Close the file", systemImage: "xmark") { beside = nil }
                        .accessibilityIdentifier("besideClose")
                }
            }
        }
    }

    /// How the folder is shown, and what the web's bar over a listing does with the folder itself,
    /// in the web's order.
    private var viewMenu: some View {
        Menu {
            // In a section of its own: beside the picker below, VoiceOver was told it's "selected"
            Section {
                Button("Select", systemImage: "checkmark.circle") { select() }
                    .disabled(files.isEmpty)
                    .accessibilityIdentifier("browseSelect")
            }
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
                if session.config?.me.runsIt == true {
                    Section { Button("Import", systemImage: "square.and.arrow.down.on.square") { router.push(.page(.importing)) } }
                }
            } else {
                // On the short bar of a folded iPhone Duo there's room for the folder's name only
                if path.contains("/"), !PageBarRoom.holds(PageBarRoom.forAHeading) {
                    Section { Menu("Folders above it", systemImage: "arrow.turn.left.up") { FoldersAbove.Choices(path: path) } }
                }
                let can = powersHere
                Section {
                    Button("Search here", systemImage: "magnifyingglass") { router.push(.search(SearchQuery(folder: path, sort: .newest))) }
                    // The top of the NAS can't be shared
                    if can.gives { Button("Share with people…", systemImage: "person.badge.plus") { sharing = .accounts(path) } }
                    if asksHere { Button("Ask about it", systemImage: "sparkles") { router.push(.ask(folder: path)) } }
                    if can.links { Button("Share a link…", systemImage: "link") { sharing = .link(path) } }
                    if can.gets { Button("Get files…", systemImage: "tray.and.arrow.down") { sharing = .drop(path) } }
                }
            }
        } label: {
            // Beside a file, whose own menu has the three dots
            Label("View", systemImage: isSplit ? "list.bullet.circle" : "ellipsis.circle")
        }
        .accessibilityIdentifier("viewOptions")
    }

    /// What can be done with the selected files, above the tab bar. An account gets
    /// what it may do: always an album, and a copy on this iPhone.
    private var bar: some View {
        // The buttons are the folder's, and stay where they are; which of them do something is up to what's picked
        let page = FilesExtra.FilePowers.anywhere(in: files, me: session.config?.me), can = FilesExtra.FilePowers(chosen, me: session.config?.me)
        return FilesExtra.SelectionBar(page: page, can: can, chosen: chosen, id: "browseBulk", trashing: $trashingPicked, ask: ask,
                                       keep: {
                                           FilesExtra.BulkKeeper.shared.keep(chosen, with: session)
                                           stopSelecting()
                                       }, trash: trashPicked, wish: wished)
        .disabled(picked.isEmpty || held.contains { !$0.files.isDisjoint(with: picked) })
    }

    /// What was picked from the bar's More.
    private func wished(_ wish: FilesExtra.BulkWish) {
        switch wish {
        case .tag(let way): (tag, tagging) = ("", way)
        case .category(let name): edit(.category(name))
        case .details: ask(.details)
        case .rename:
            sentToRename = chosen
            router.push(.rename(chosen))
        case .pages: router.push(.pdfPages(chosen))
        case .sensitive(let pictures, let on): mark(pictures, sensitive: on)
        case .searchable(let pdfs):
            change(pdfs, "Queuing \(FilesExtra.files(pdfs.count))…") { client, ids in try await FilesExtra.makeSearchable(ids, on: client) }
        case .vision(let pages):
            change(pages, "Queuing \(FilesExtra.files(pages.count))…") { client, ids in try await FilesExtra.readWithAI(ids, on: client) }
        }
    }

    // ---------------------------------------------------------------- folders, then files

    /// The screen's width, before it has been measured: an iPhone's.
    private var across: CGFloat { width > 0 ? width : 390 }

    /// How wide a list's rows are: see `readableWidth`.
    private var rowsWidth: CGFloat { min(across - edge * 2, 720) }

    /// The folders as tiles, then the files as rows. Held down, each opens its menu.
    private func list(_ here: BrowseResult) -> some View {
        List {
            ForEach(groups(here.folders)) { group in
                Section {
                    // The list rounds off its sections' corners more than a tile's own: the first
                    // and last rows stand clear of that, so no tile's corner is shaved
                    folderRows(group, in: rowsWidth, clear: 7, tells: place)
                        .listRowInsets(EdgeInsets(top: 5, leading: 0, bottom: 5, trailing: 0))
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                } header: {
                    if let title = group.title { Text(title) }
                }
            }
            if !here.files.isEmpty {
                Section {
                    ForEach(here.files, id: \.spot) { item in
                        let away = isOnItsWay(item.id)
                        fileRow(item)
                            .tells(place, of: item.spot)
                            .modifier(StepsBack(away: away))
                            .modifier(TrashQuestion(what: .file(item), trashing: $trashing, trash: trash))
                            .listRowInsets(EdgeInsets(top: prefs.compact ? 6 : 9, leading: 14, bottom: prefs.compact ? 6 : 9, trailing: 14))
                            .listRowBackground(isMarked(item) ? Theme.shared.soft : Theme.card)
                            .contextMenu { if !selecting, !away { fileMenu(item) } }
                            .accessibilityActions { if !selecting, !away { fileChanges(item) } }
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
        .contentMargins(.top, 2, for: .scrollContent)
        .listSectionSpacing(.compact)
        .readableWidth(margin: edge)
        .begins(at: place) { spots(here) } row: { row(of: $0, in: rowsWidth) }
    }

    /// Picked among several, or the one whose page is beside the list.
    private func isMarked(_ item: Item) -> Bool { selecting ? picked.contains(item.id) : isSplit && beside?.id == item.id }

    /// Whether the list on the screen is wide enough for columns.
    private var hasColumns: Bool { (standBeside ? min(across, Space.widest) - edge * 2 : rowsWidth) >= wide }

    /// Two lines, or the fuller row with the account's "Roomy rows".
    @ViewBuilder private func rowFace(_ item: Item) -> some View {
        if roomy {
            ItemRow(item: item, chips: true, full: true)
        } else {
            FileListRow(item: item, columns: hasColumns)
        }
    }

    /// A file's row: it leads to the file or opens it beside the list, or, while files are being selected, a tap picks it.
    @ViewBuilder
    private func fileRow(_ item: Item) -> some View {
        if selecting {
            let on = picked.contains(item.id)
            Button { pick(item.id) } label: {
                HStack(spacing: 12) {
                    PickMark(picked: on ? .yes : .no)
                    rowFace(item)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
                .environment(\.isTicked, on)
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(on ? .isSelected : [])
        } else if canSplit {
            #if os(iOS)
            Button { beside = item } label: {
                HStack(spacing: 0) {
                    rowFace(item)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(beside?.id == item.id ? .isSelected : [])
            #else
            MacFileRow(item: item, isOpen: beside?.id == item.id) { rowFace(item) }
                .macDrags(item)
            #endif
        } else {
            NavigationLink(value: Route.item(item)) { rowFace(item) }
                #if os(macOS)
                .macDrags(item)
                #endif
        }
    }

    /// The folders as tiles, then the files as a grid of pictures.
    private func tiles(_ here: BrowseResult) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.gap) {
                ForEach(groups(here.folders)) { group in
                    if let title = group.title { SectionHeading(title) }
                    LazyVStack(spacing: 10) { folderRows(group, in: min(across, Space.widest) - edge * 2) }.scrollTargetLayout()
                }
                if !here.files.isEmpty {
                    if !here.folders.isEmpty, showsSizes { SectionHeading(FilesExtra.files(here.files.count)) }
                    if prefs.grid { grid(here.files) } else if roomy { rows(here.files) } else { lines(here.files) }
                    if here.files.count >= 3000 {
                        Text(Self.cutOff).font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                    }
                }
                if here.folders.isEmpty, here.files.isEmpty { nothing }
            }
            .padding(.horizontal, edge)
            .padding(.top, 2)
            .padding(.bottom, 28)
            .pageWidth()
        }
        .keepsPlace(place) { spots(here) } row: { top, across in row(of: top, in: min(across, Space.widest) - edge * 2) }
    }

    /// What can be on top of the page: a row of folders, by the first of them, or a file.
    fileprivate enum Spot: Hashable {
        case folders(String, Int)
        case file(Int)
    }

    /// All of them, in their order.
    private func spots(_ here: BrowseResult) -> [Spot] {
        groups(here.folders).flatMap { group in group.folders.indices.map { Spot.folders(group.id, $0) } } + here.files.map(\.spot)
    }

    /// The row a folder is in, with this much room for them. A file has one of its own.
    private func row(of spot: Spot, in room: CGFloat) -> Spot {
        guard case .folders(let group, let n) = spot else { return spot }
        return .folders(group, n - n % TileGrid.count(in: room, least: tileWidth, spacing: 10))
    }

    /// Wide enough for files to stand beside each other.
    private var standBeside: Bool { across >= 640 }

    /// The files' rows, as many beside each other as fit.
    private func rows(_ files: [Item]) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: min(fileWidth, across - edge * 2)), spacing: 10)], spacing: 8) {
            ForEach(files, id: \.spot) { item in
                let away = isOnItsWay(item.id), on = selecting && picked.contains(item.id)
                fileRow(item)
                    .buttonStyle(.plain)
                    .padding(.horizontal, 12)
                    .padding(.vertical, prefs.compact ? 6 : 8)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                    .background(on ? Theme.shared.soft : .clear)
                    .card(padding: 0)
                    .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
                    .contextMenu { if !selecting, !away { fileMenu(item) } }
                    .accessibilityActions { if !selecting, !away { fileChanges(item) } }
                    .modifier(StepsBack(away: away))
                    .modifier(TrashQuestion(what: .file(item), trashing: $trashing, trash: trash))
            }
        }
        .scrollTargetLayout()
    }

    /// The files' two-line rows, one under the other on one card.
    private func lines(_ files: [Item]) -> some View {
        LazyVStack(spacing: 0) {
            #if os(macOS)
            MacFileHeading().padding(.horizontal, 12)
            #endif
            ForEach(files, id: \.spot) { item in
                let away = isOnItsWay(item.id)
                fileRow(item)
                    .buttonStyle(.plain)
                    .padding(.horizontal, 12)
                    .padding(.vertical, ThisDevice.isMac ? 4 : prefs.compact ? 6 : 8)
                    .background(isMarked(item) ? Theme.shared.soft : .clear)
                    .overlay(alignment: .top) {
                        if ThisDevice.isMac || item.id != files.first?.id { CardDivider(inset: ThisDevice.isMac ? 40 : prefs.compact ? 56 : 64) }
                    }
                    .contextMenu { if !selecting, !away { fileMenu(item) } }
                    .accessibilityActions { if !selecting, !away { fileChanges(item) } }
                    .modifier(StepsBack(away: away))
                    .modifier(TrashQuestion(what: .file(item), trashing: $trashing, trash: trash))
            }
        }
        .scrollTargetLayout()
        .clipShape(RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .card(padding: 0)
    }

    private static let cutOff = "Showing the first 3,000 files. Search to find the rest."

    /// A folder with nothing in it, or one that's gone: the web's words, and what can be done about it from here.
    @ViewBuilder private var nothing: some View {
        if listing.value?.here.missing == true {
            EmptyNote(icon: "questionmark.folder", title: "This folder isn't on the NAS",
                      text: "It may have been moved, renamed or deleted.")
        } else {
            EmptyNote(icon: "folder", title: "Nothing here yet",
                      text: powersHere.adds ? "\(ThisDevice.Tap) + to add photos, files or a scan." : "Files show here once Nasby has indexed them.")
        }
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
    private func folderRows(_ group: FolderGroup, in room: CGFloat, clear: CGFloat = 0, tells place: KeptPlace<Spot>? = nil) -> some View {
        let all = group.folders, per = TileGrid.count(in: room, least: tileWidth, spacing: 10)
        let rows = stride(from: 0, to: all.count, by: per).map { FolderRow(id: .folders(group.id, $0), folders: all[$0..<min($0 + per, all.count)]) }
        return ForEach(rows) { row in
            HStack(alignment: .top, spacing: 10) {
                ForEach(row.folders, id: \.name.onDisk) { folder in
                    folderTile(folder)
                        #if os(macOS)
                        .modifier(takes(folder))
                        #endif
                }
                ForEach(0..<(per - row.folders.count), id: \.self) { _ in Color.clear.frame(maxWidth: .infinity).frame(height: 1) }
            }
            .fixedSize(horizontal: false, vertical: true)
            .tells(place, of: row.id)
            .padding(.top, row.folders.startIndex == 0 ? clear : 0)
            .padding(.bottom, row.folders.endIndex == all.count ? clear : 0)
            .modifier(StepsBack(away: selecting))
        }
    }

    #if os(macOS)
    /// What can be dropped on a folder's tile: files from outside, and one of the files listed here.
    private func takes(_ folder: BrowseFolder) -> MacDropTarget {
        let full = join(folder.name)
        let adds = folder.locked != true && !selecting && session.config?.me.mayAdd(to: full) != false
        return MacDropTarget(
            send: adds ? { MacDrop.send($0, to: full, with: session) } : nil,
            move: adds ? { id in
                if let item = files.first(where: { $0.id == id }), !isOnItsWay(id), session.may(.organize, at: [item.path]) {
                    dropped = Dropped(item: item, folder: full)
                }
            } : nil)
    }
    #endif

    private struct FolderRow: Identifiable {
        var id: Spot
        var folders: ArraySlice<BrowseFolder>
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
            // Only the owner is shown a locked folder. It isn't one of Nasby's folders any more:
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
        } else if !powers(of: folder).isAny {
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

    /// A folder's menu, with what this account may do. And with what the web keeps on the folder's own page:
    /// sharing it with the other accounts.
    private func folderMenu(_ folder: BrowseFolder, at full: String) -> some View {
        FileMenuView(rows: FileMenus.folder(powers(of: folder), asks: asksHere)) { row in
            switch row {
            case .rename: newName = folder.name; naming = .folder(folder.name)
            case .move: moving = .folder(folder.name)
            case .shareWithPeople: sharing = .accounts(full)
            case .shareLink: sharing = .link(full)
            case .ask: router.push(.ask(folder: full))
            case .lockFolder: locking = full
            case .trash: trashing = .folder(folder.name)
            default: break
            }
        }
    }

    private func fileRows(_ item: Item) -> [FileMenuRow] {
        FileMenus.file(item, me: session.config?.me, in: .browse, kept: Offline.shared.has(item.id))
    }

    private func fileMenu(_ item: Item) -> some View {
        FileMenuView(rows: fileRows(item)) { act($0, on: item) }
    }

    /// What can be done to a file from its folder, as VoiceOver has it among a row's actions: there's no holding down to find.
    private func fileChanges(_ item: Item) -> some View {
        FileMenuView(rows: fileRows(item).filter { $0 != .select }, isFlat: true) { act($0, on: item) }
    }

    private func act(_ row: FileMenuRow, on item: Item) {
        switch row {
        case .select: select(item.id)
        case .shareLink: sharing = .file(id: item.id, name: item.name)
        case .share: asking = FilesExtra.BulkAsk(what: .copies, files: [item])
        case .addToAlbum: asking = FilesExtra.BulkAsk(what: .album, files: [item])
        case .keepOffline: FilesExtra.BulkKeeper.shared.keep([item], with: session)
        case .rename: newName = item.name; naming = .file(item)
        case .move: moving = .file(item)
        case .editDetails: editing = item
        case .trash: trashing = .file(item)
        default: break
        }
    }

    private func grid(_ files: [Item]) -> some View {
        // No wider than the Library's covers get: on a narrow screen one has to fit
        let least = min(prefs.compact ? compactWidth : pictureWidth, LibPoster.widest)
        return LazyVGrid(columns: [GridItem(.adaptive(minimum: least), spacing: 10, alignment: .top)], spacing: 14) {
            ForEach(files, id: \.spot) { item in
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
                    Group {
                        if canSplit {
                            Button { beside = item } label: {
                                ItemTile(item: item)
                                    .background(isMarked(item) ? Theme.shared.soft : .clear, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
                            }
                        } else {
                            NavigationLink(value: Route.item(item)) { ItemTile(item: item) }
                        }
                    }
                        .buttonStyle(.plain)
                        .modifier(StepsBack(away: away))
                        #if os(macOS)
                        .macDrags(item)
                        #endif
                        .contextMenu { if !away { fileMenu(item) } }
                        .modifier(TrashQuestion(what: .file(item), trashing: $trashing, trash: trash))
                }
            }
        }
        .scrollTargetLayout()
    }

    private func join(_ name: String) -> String { path.isEmpty ? name : "\(path)/\(name)" }

    /// Locking is the owner's: the NAS answers anyone else as if there were no such thing.
    private var isOwner: Bool { session.config?.me.owner == true }

    /// What this account may do with a folder that's listed here, and with the one this page shows.
    private func powers(of folder: BrowseFolder) -> FilesExtra.FolderPowers { FilesExtra.FolderPowers(listed: folder, at: join(folder.name), me: session.config?.me) }
    private var powersHere: FilesExtra.FolderPowers { FilesExtra.FolderPowers(page: path, showing: listing.value?.here.folders ?? [], me: session.config?.me) }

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
        // The chosen file's row as it is now. One that isn't in the folder any more isn't beside it either
        if let chosen = beside, let now = listing.value, now.id != last { beside = now.here.files.first { $0.id == chosen.id } }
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
        guard let name = FilesExtra.newName(newName, was: what.name) else { return }
        let doing = what.id == "new" ? "Making “\(name)”…" : "Renaming “\(what.name)”…"
        await changeOne(what.changed("Renamed", me: me), doing, file: what.file, folder: what.folder) { c in
            switch what {
            case .newFolder: try await c.newFolder(in: path, name: name, there: true)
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
            case .file(let item): _ = try await FilesExtra.trash([item.id], with: c)
            case .folder(let name): _ = try FilesExtra.trashed(await c.trash(folders: [join(name)]))
            }
        }
    }

    /// Makes a change to one file or folder. When the NAS has taken it, it's said in the web's
    /// words; either way the folder is read again.
    private func changeOne(_ words: Said?, _ doing: String, file: Int? = nil, folder: String? = nil, to: String? = nil,
                           _ work: (NasbyClient) async throws -> Void) async {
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
        let changesBeside = beside.map { this.files.contains($0.id) } == true
        await FilesExtra.Underway.shared.during(this, change)
        await load()
        if changesBeside { besideRound += 1 }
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
        beside = nil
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
                        _ work: @escaping (NasbyClient, [Int]) async throws -> FilesExtra.BulkResult) {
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
                        problem = Problem.titled(result.words, why)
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
        change(chosen, "Moving \(FilesExtra.files(chosen.count)) to the Trash…") { client, ids in try await FilesExtra.trash(ids, with: client) }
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
            try await FilesExtra.mark(ids, sensitive: sensitive, mode, on: client)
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
                // Nothing of a locked folder's stays on this device. Which pictures were in it isn't known, so all go
                if reply != nil { Pictures.shared.clear() }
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
        // The folder's tile says "Empty" until Nasby has been through it: the words say why
        Task {
            await changeOne(Said("Nasby will index it again. That can take a while."), "Unlocking “\(name)”…", folder: name) {
                try await $0.stopLocking(folder, password: typed)
            }
        }
    }
}

private extension Item {
    var spot: BrowseView.Spot { .file(id) }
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
            Text(FilesExtra.trashNote(1))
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
                Text(FilesExtra.beforeLocking)
            }
            .alert(unlockQuestion, isPresented: isUnlocking, presenting: unlocking) { folder in
                SecureField("Your Nasby password", text: $password)
                    .textContentType(.password)
                Button("Cancel", role: .cancel) { password = "" }
                Button("Stop locking") { stopLocking(folder) }.disabled(password.isEmpty)
            } message: { _ in
                Text(FilesExtra.beforeUnlocking)
            }
    }
}

/// What stands for a folder's name in its bar. At the top of the NAS it's the web's other tabs of this page beside it: Shared,
/// and what's kept on this device. Further down it's the way back up: the folders above this one, or a menu of them where
/// there's room for the one name only.
private struct FolderHead: View {
    var path: String
    @Environment(Router.self) private var router

    var body: some View {
        if path.isEmpty {
            ViewThatFits(in: .horizontal) {
                top(isShort: false)
                top(isShort: true)
            }
        } else if path.contains("/") {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 7) {
                    ForEach(FilesExtra.Crumbs.above(path)) { step in
                        Button { router.go(to: step.path) } label: {
                            Text(step.name).font(.subheadline.weight(.medium)).foregroundStyle(Theme.shared.accent).frame(minHeight: 44).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Go to \(step.name)")
                        Image(systemName: "chevron.forward").font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.muted).accessibilityHidden(true)
                    }
                    BarName(name: FilesExtra.name(path))
                }
                .lineLimit(1)
                .fixedSize()
                Menu { FoldersAbove.Choices(path: path) } label: {
                    HStack(spacing: 5) {
                        Text(FilesExtra.name(path)).font(.headline).lineLimit(1).truncationMode(.middle)
                        Image(systemName: "chevron.down").font(.system(size: 11, weight: .bold)).foregroundStyle(Theme.muted)
                    }
                    .foregroundStyle(Theme.ink)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .accessibilityHint("Shows the folders above it")
                .accessibilityAddTraits(.isHeader)
            }
            .dynamicTypeSize(...DynamicTypeSize.xLarge)
        } else {
            BarName(name: FilesExtra.name(path))
        }
    }

    private func top(isShort: Bool) -> some View {
        HStack(spacing: isShort ? 8 : 10) {
            BarName(name: FilesExtra.name(path))
            // One piece of glass for the two, as iOS joins the buttons at the other end of the bar
            HStack(spacing: 0) {
                door("Shared", "person.2", id: "browseShared", isShort: isShort) { router.push(.page(.shared)) }
                door(Page.offline.title, Page.offline.icon, id: "browseOffline", isShort: isShort) { router.push(.offline) }
            }
            .modifier(BarGlass())
            .padding(.leading, isShort ? 2 : 6)
        }
        .fixedSize()
    }

    private func door(_ text: String, _ icon: String, id: String, isShort: Bool, go: @escaping () -> Void) -> some View {
        Button(action: go) {
            HStack(spacing: 6) {
                Image(systemName: icon).font(.system(size: 15, weight: .medium))
                if !isShort { Text(text).font(.subheadline.weight(.medium)) }
            }
            .foregroundStyle(Theme.shared.accent)
            .padding(.horizontal, isShort ? 0 : 13)
            .frame(width: isShort ? 44 : nil, height: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .dynamicTypeSize(...DynamicTypeSize.xLarge)
        .accessibilityLabel(text)
        .accessibilityShowsLargeContentViewer { Label(text, systemImage: icon) }
        .accessibilityIdentifier(id)
    }
}

/// What iOS puts its own bar buttons on: glass where it has it, else the ground of the bar's field.
private struct BarGlass: ViewModifier {
    func body(content: Content) -> some View {
        if #available(iOS 26.0, macOS 26.0, *) {
            content.glassEffect(.regular.interactive(), in: Capsule())
        } else {
            content.background(Theme.field, in: Capsule()).overlay { Capsule().stroke(Theme.line, lineWidth: 0.5) }
        }
    }
}

/// The folders above this one, for a menu: where a bar has no room for them.
private enum FoldersAbove {
    /// The nearest first.
    struct Choices: View {
        var path: String
        @Environment(Router.self) private var router

        var body: some View {
            ForEach(FilesExtra.Crumbs.above(path).reversed()) { step in
                Button(step.name, systemImage: step.path.isEmpty ? "folder.badge.gearshape" : "folder") { router.go(to: step.path) }
            }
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
