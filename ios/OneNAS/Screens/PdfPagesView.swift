import SwiftUI
import UniformTypeIdentifiers

/// A PDF's pages, to put in order, turn, take out, sign or black out: the web app's Edit pages.
/// Opened on several PDFs and pictures it puts them together, one after another, as the web's
/// "Combine into a PDF". Nothing changes on the NAS until it's saved, as a new file or in place
/// of the original.
struct PdfPagesView: View {
    @Environment(Session.self) private var session
    /// What it was opened on, in the order their pages go.
    private var items: [Item]
    @State private var opened: Loaded<[PdfTools.Info]> = .waiting
    @State private var round = Round()
    /// How often the NAS came back while these pages were open.
    @State private var again = 0
    @State private var stack = PdfTools.Stack()
    /// The page that's open up close.
    @State private var close: PdfTools.Leaf?
    @State private var adding = false
    @State private var naming: Naming?
    @State private var asksTurn = false
    @State private var asksReplace = false
    @State private var asksSplit = false
    @State private var each = ""
    @State private var said: PdfTools.Said?
    @State private var problem: String?
    /// The narrowest a page's card may be. Bigger type gets fewer of them side by side.
    @ScaledMetric(relativeTo: .body) private var least: CGFloat = 150

    /// Which pages a new file is being named for.
    private enum Naming: String, Identifiable {
        case all, chosen

        var id: String { rawValue }
    }

    init(item: Item) { items = [item] }

    init(items: [Item]) { self.items = items }

    var body: some View {
        Group {
            if items.isEmpty {
                EmptyNote(icon: "doc.on.doc", title: "No pages here",
                          text: "Open a PDF's details and press Edit pages, or select several PDFs and pictures and press Combine into a PDF.")
                    .padding(.horizontal, 16)
                    .frame(maxHeight: .infinity)
                    .background(Theme.bg.ignoresSafeArea())
            } else {
                LoadedView(state: opened, retry: load, catchesUp: false) { _ in
                    Upkeep.Scroll {
                        header
                        notes
                        tools
                        grid
                    }
                    .disabled(working != nil)
                    .whenBack { again += 1 }
                }
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { foot }
        .navigationTitle(items.count > 1 ? "Combine into a PDF" : "Edit pages")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { saving }
        .pdfAsksBeforeLeaving(stack.touched, words: "What you did to these pages hasn't been saved.") { PdfTools.Left.shared[key] = nil }
        .onChange(of: stack) { _, now in PdfTools.Left.shared[key] = now.touched ? now : nil }
        .fullScreenCover(item: $close) { leaf in
            PdfTools.PageEditor(leaf: leaf, title: "Page \(stack.number(of: leaf.id))", keep: PdfTools.signatureKey(session),
                                details: PdfTools.Details(config: session.config)) { done in edit { $0.put(done) } }
        }
        .sheet(isPresented: $adding) { PdfTools.FilePicker(pick: add) }
        .sheet(item: $naming) { which in
            let leaves = which == .all ? stack.pages : stack.picked
            PdfTools.NameSheet(title: which == .all ? "Save as a new file" : leaves.count == 1 ? "Save this page" : "Save these pages",
                               start: which == .all ? stack.newName : stack.pagesName,
                               folder: stack.folder(for: leaves), blacked: PdfTools.blacksOut(leaves)) { save(leaves, as: $0, in: $1, all: which == .all) }
        }
        .problem($problem)
        .task(id: "\(isFree) \(again)") { if isFree { await load() } }
    }

    /// What the NAS is doing with this PDF, here or on another page of it: this one waits for that.
    private var working: String? { PdfTools.Busy.shared[key] }

    /// Nothing is on its way with these pages, and nothing is open over them that was opened on them as
    /// they are: only then may others take their place.
    private var isFree: Bool {
        working == nil && close == nil && naming == nil && !asksTurn && !asksReplace && !asksSplit
    }

    // ---------------------------------------------------------------- the page

    /// What's being put together, how many pages it has, and whether the NAS has it yet.
    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(stack.names)
                .font(.title3.weight(.semibold)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Flow {
                Text(Upkeep.count(stack.pages.count, "page", "pages")).font(.subheadline).foregroundStyle(Theme.muted)
                    .frame(minHeight: 22)           // the chip's: nothing under it moves when that comes
                    .accessibilityIdentifier("pdfPagesCount")
                if stack.changed { ToneChip(text: "Not saved yet", tone: .soon).accessibilityIdentifier("pdfPagesUnsaved") }
            }
        }
        .padding(.horizontal, 4)
        .padding(.top, 4)
    }

    @ViewBuilder private var notes: some View {
        if stack.files.contains(where: \.signed) {
            SoftNote(icon: "signature") {
                Text("This PDF has a digital signature. Any change makes that signature invalid, so keep the original.")
            }
        }
        if let cut = stack.files.first(where: \.isCut) {
            SoftNote(icon: "exclamationmark.triangle", warn: true) {
                Text("Only the first \(PdfTools.mostPages.formatted()) pages of a PDF can be shown here. If \(cut.name) has more, they won't be in what you save\(stack.files.count == 1 ? ", so it can't replace the original" : "").")
            }
            .accessibilityIdentifier("pdfPagesCut")
        }
        if stack.files.count == 1, let file = stack.files.first, file.pdf, file.form > 0 {
            PageLink { PdfFormView(item: file.item) } label: {
                SoftNote(icon: "checklist", leads: true) {
                    Text("This is a form with \(Upkeep.count(file.form, "box", "boxes")) to fill in. \(Text("Fill it in").fontWeight(.semibold).foregroundStyle(Theme.shared.accent))")
                }
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("pdfPagesForm")
        }
    }

    private var tools: some View {
        VStack(alignment: .leading, spacing: 10) {
            Flow {
                Button { adding = true } label: { Label("Add pages…", systemImage: "plus") }
                    .buttonStyle(.quiet).accessibilityIdentifier("pdfPagesAdd")
                Button(stack.allChosen ? "Select none" : "Select all") { stack.chooseAll(!stack.allChosen) }
                    .buttonStyle(.quiet).accessibilityIdentifier("pdfPagesAll")
                if session.canEdit, stack.canSplit {
                    Button("Split into files…") {
                        guard stack.files.first?.folder != "" else {
                            return said = PdfTools.Said(words: "OneNAS can't put new files in its top folder, where this PDF is. Move it into a folder, then split it.", warn: true)
                        }
                        each = ""               // the field says 1, and takes a number without anything to delete first
                        asksSplit = true
                    }
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("pdfPagesSplit")
                    .alert("How many pages in each file?", isPresented: $asksSplit) {
                        TextField("1", text: $each).keyboardType(.numberPad)
                        Button("Cancel", role: .cancel) {}
                        Button("Split") { split() }.disabled(PdfTools.each(each) == nil)
                    }
                }
            }
            Text("Tap a page to sign it, type on it or black something out. Drag pages to reorder them. Tick pages to turn them, remove them or save them apart.")
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
        }
    }

    private var grid: some View {
        // 280 fits the page of the narrowest iPhone: a card asked to be wider would run off it
        LazyVGrid(columns: [GridItem(.adaptive(minimum: min(least, 280)), spacing: 12, alignment: .top)], spacing: 12) {
            ForEach(Array(stack.pages.enumerated()), id: \.element.id) { index, leaf in
                PdfTools.PageCard(leaf: leaf, stack: stack.key, number: index + 1, isLast: index == stack.pages.count - 1,
                                  chosen: stack.chosen.contains(leaf.id),
                                  open: { close = leaf },
                                  choose: { stack.choose(leaf.id) },
                                  move: { by in edit { $0.move(leaf.id, by: by) } },
                                  take: { other in edit { $0.move(other, to: leaf.id) } })
            }
        }
    }

    // ---------------------------------------------------------------- what's at the foot of it

    /// That the NAS is at work, what it did, and what can be done with the pages that are ticked.
    private var foot: some View {
        VStack(spacing: 0) {
            if let working {
                PdfTools.WorkingFoot(words: working)
            } else {
                PdfTools.SaidFoot(said: $said)
                if !stack.chosen.isEmpty, opened.value != nil { chosenBar }
            }
        }
    }

    private var chosenBar: some View {
        PdfTools.Foot {
            // One line where there's room for it: on its side an iPhone has little height to give
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 18) {
                    howMany.fixedSize()
                    Spacer(minLength: 0)
                    acts.fixedSize()
                    selectNone
                }
                VStack(alignment: .leading, spacing: 0) {
                    HStack {
                        howMany
                        Spacer(minLength: 8)
                        selectNone
                    }
                    Flow(spacing: 18, lineSpacing: 0) { acts }
                }
            }
            .font(.subheadline.weight(.medium))
            .buttonStyle(PdfTools.BarLook())
            .padding(.vertical, 2)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pdfPagesBar")
        // Asked by the strip: its buttons are drawn twice over to see which arrangement fits
        .confirmationDialog("Turn these pages?", isPresented: $asksTurn, titleVisibility: .visible) {
            Button("Turn", role: .destructive) { edit { $0.turn() } }
        } message: {
            Text("What you added to them comes off.")
        }
    }

    private var howMany: some View {
        Text("\(stack.chosen.count.formatted()) selected").foregroundStyle(Theme.muted)
    }

    private var selectNone: some View {
        Button("Select none") { stack.chooseAll(false) }
    }

    @ViewBuilder private var acts: some View {
        // Taking out every page would leave nothing, and saving every page apart is saving a new file
        let some = !stack.allChosen
        Button {
            if stack.picked.contains(where: { !$0.marks.isEmpty }) { asksTurn = true } else { edit { $0.turn() } }
        } label: {
            Label("Turn", systemImage: "rotate.right")
        }
        .accessibilityIdentifier("pdfPagesTurn")
        Button { edit { $0.remove() } } label: { Label("Remove", systemImage: "trash") }
            .disabled(!some)
            .accessibilityIdentifier("pdfPagesRemove")
        if session.canEdit {
            Button(stack.chosen.count == 1 ? "Save this page apart" : "Save these \(stack.chosen.count.formatted()) apart") { naming = .chosen }
                .disabled(!some)
                .accessibilityHint("Saves them as a file of their own")
                .accessibilityIdentifier("pdfPagesApart")
        }
    }

    // ---------------------------------------------------------------- saving

    @ToolbarContentBuilder private var saving: some ToolbarContent {
        // The NAS saves only for the owner and editors
        if session.canEdit {
            ToolbarItem(placement: .topBarTrailing) {
                Group {
                    if stack.canReplace {
                        Menu("Save") {
                            Button("Save as a new file", systemImage: "doc.badge.plus") { naming = .all }
                            Button("Replace the original", systemImage: "arrow.triangle.2.circlepath") { asksReplace = true }
                        }
                        .confirmationDialog("Replace \(stack.files.first?.name ?? "")?", isPresented: $asksReplace, titleVisibility: .visible) {
                            Button("Replace the original", role: .destructive, action: replace)
                        } message: {
                            Text("The one before is kept under its Earlier versions."
                                 + (PdfTools.blacksOut(stack.pages) ? " That earlier version still has what you blacked out." : ""))
                        }
                    } else {
                        Button("Save") { naming = .all }
                    }
                }
                .disabled(!stack.changed || working != nil || opened.value == nil)
                .accessibilityIdentifier("pdfPagesSave")
            }
        }
    }

    /// Something done to the pages. What the NAS said before is no longer what's being looked at.
    private func edit(_ change: (inout PdfTools.Stack) -> Void) {
        said = nil
        withAnimation(.snappy) { change(&stack) }
    }

    /// Has the NAS do something that takes it a while, and says how it went. What's made of `leaves`
    /// is only made while the files they're from are what they were when their pages were read: it's
    /// told which pages by their numbers, and what's blacked out has to be what was seen here.
    /// However it went, the files are looked at again after it, for the NAS may have done what it
    /// wasn't heard to have done.
    private func run(_ words: String, of leaves: [PdfTools.Leaf] = [], _ work: @escaping (OneNASClient) async throws -> Void) {
        let key = key
        guard PdfTools.Busy.shared[key] == nil else { return }
        PdfTools.Busy.shared[key] = words
        said = nil
        let files = stack.files.filter { file in leaves.contains { $0.item == file.id } }
        Task {
            problem = await session.attempt { client in
                if let changed = try await client.pdfChanged(files) { throw PdfTools.Changed(name: changed.name) }
                try await work(client)
            }
            PdfTools.Busy.shared[key] = nil
        }
    }

    private func save(_ leaves: [PdfTools.Leaf], as name: String, in folder: String?, all: Bool) {
        let key = key
        run("Saving…", of: leaves) { client in
            let saved = try await client.pdfSave(leaves, name: name, in: folder)
            if all {
                stack.saved()
                // Said here as well: with the page gone meanwhile, nothing sees the change above
                PdfTools.Left.shared[key] = nil
            }
            said = PdfTools.Said(words: "Saved \(saved.path)", to: saved.item.map(Route.item))
        }
    }

    private func replace() {
        guard let file = stack.files.first else { return }
        let key = key, pages = stack.pages
        run("Saving…", of: pages) { client in
            let saved = try await client.pdfReplace(file.id, with: pages)
            Offline.shared.changed(file.id, for: session)
            // It's all in the file now. Carried on with later, it would be done to it twice.
            PdfTools.Left.shared[key] = nil
            said = PdfTools.Said(words: "Replaced \(saved.path)")
            // Pictures of the file as it was would be shown by every list until the app is opened again
            Pictures.shared.clear()
            // What the NAS has now is read afresh once this is over: the pages as they are in it
            stack = PdfTools.Stack()
            opened = .waiting
        }
    }

    private func split() {
        guard let file = stack.files.first, let every = PdfTools.each(each) else { return }
        run("Splitting…", of: stack.pages) { client in
            let made = try await client.pdfSplit(file.id, every: every).made
            said = PdfTools.Said(words: "Made \(made.count.formatted()) files next to it", to: .folder(file.folder))
        }
    }

    private func add(_ item: Item) {
        run("Adding pages…") { client in
            let file = try await client.pdfInfo(item.id)
            withAnimation(.snappy) { stack.add(file, read: PdfTools.reading()) }
        }
    }

    /// What unsaved work on these files is kept under, for this account on this NAS.
    private var key: String { ([PdfTools.account(session)] + items.map { String($0.id) }).joined(separator: ".") }

    /// Reads the files. Coming back finds the pages as they were left, for as long as the files are what
    /// they were then: one that was changed since, by this app or any other way, has other pages under
    /// the same numbers, and what was done here isn't for those.
    private func load() async {
        let kept = stack.files.isEmpty ? PdfTools.Left.shared[key] : stack
        let shown = stack.key
        var changed: PdfTools.Info?
        await session.load($opened, round: $round) { client in
            if let kept {
                changed = try await client.pdfChanged(kept.files)
                guard changed != nil else { return kept.files }
                // They're not to be worked on any longer, even if the file can't be read now: it may be gone.
                // (Unless an answer that came sooner has put others in their place already.)
                if stack.key == shown { opened = .waiting }
            }
            var files: [PdfTools.Info] = []
            for item in items { files.append(try await client.pdfInfo(item.id)) }
            return files
        }
        guard stack.key == shown, let files = opened.value else { return }
        if let kept, changed == nil {
            guard stack.files.isEmpty else { return }
            stack = kept
            said = PdfTools.Said(words: "Here are the changes you hadn't saved yet. To start over, leave this page and open it again.")
        } else {
            let lost = stack.touched || kept?.touched == true
            stack = PdfTools.Stack(files, read: PdfTools.reading())
            if let changed, lost {
                said = PdfTools.Said(words: "\(changed.name) has changed on the NAS since you opened it here. These are the pages as they are now, without what you hadn't saved.", warn: true)
            }
        }
    }
}

// MARK: - The PDF being put together

extension PdfTools {
    /// Which reading of the files this is, for telling their pages' pictures from older ones.
    static func reading(_ now: Date = .now) -> Int { Int(now.timeIntervalSince1970 * 1000) }

    /// Whether anything is blacked out on these pages.
    static func blacksOut(_ leaves: [Leaf]) -> Bool { leaves.contains { $0.marks.contains { $0.kind == .black } } }

    /// The PDF being put together: its pages in order, the files they come from, and which pages
    /// are ticked. What each of the web page's buttons does to them is here, line for line.
    struct Stack: Sendable, Equatable {
        /// The files the pages come from: those it was opened on, and any added since.
        private(set) var files: [Info] = []
        private(set) var pages: [Leaf] = []
        private(set) var chosen: Set<Int> = []
        /// Saving would make something the NAS doesn't have.
        private(set) var changed = false
        /// Something was done here that leaving would lose. Files put together and left as they
        /// came can be put together again.
        private(set) var touched = false
        /// The pages are as they came, saved since or not.
        private var asOpened = true
        private var next = 1
        /// Tells this one's pages from those of another that's open at the same time.
        let key = UUID()

        init() {}

        init(_ files: [Info], read: Int) {
            for file in files { put(in: file, read: read) }
            changed = files.count > 1
        }

        /// It's all one PDF.
        private var isOnePDF: Bool { files.count == 1 && files[0].pdf }
        /// A PDF that is the only thing here can be replaced by what's made of it. Not one that may have
        /// more pages than are here: it would lose them.
        var canReplace: Bool { isOnePDF && !files[0].isCut }
        /// Only as it came: it's the file on the NAS that's split, all of it, not what was made of it here.
        var canSplit: Bool { isOnePDF && pages.count > 1 && asOpened }
        var allChosen: Bool { !pages.isEmpty && chosen.count == pages.count }
        var picked: [Leaf] { pages.filter { chosen.contains($0.id) } }

        /// The files the pages are from: "Boiler manual.pdf and Swim club.pdf", or "Boiler manual.pdf and 4 more".
        var names: String {
            guard files.count > 1 else { return files.first?.name ?? "" }
            return files[0].name + " and " + (files.count == 2 ? files[1].name : "\((files.count - 1).formatted()) more")
        }

        /// What the new file is called until somebody says otherwise.
        var newName: String { (files.first?.stem ?? "") + (files.count > 1 ? " (combined)" : " (edited)") }
        var pagesName: String { (files.first?.stem ?? "") + " (pages)" }

        /// Where the NAS puts a new file made of these pages: beside the file the first of them is
        /// from, which needn't be the first file once the pages have been moved about.
        func folder(for leaves: [Leaf]) -> String {
            (files.first { $0.id == leaves.first?.item } ?? files.first)?.folder ?? ""
        }

        /// A page's number as it's counted on the page, from 1.
        func number(of id: Int) -> Int { (pages.firstIndex { $0.id == id } ?? 0) + 1 }

        /// A file's pages after the ones there are.
        mutating func add(_ file: Info, read: Int) {
            put(in: file, read: read)
            touch()
        }

        private mutating func put(in file: Info, read: Int) {
            if !files.contains(where: { $0.id == file.id }) { files.append(file) }
            for (page, size) in file.pages.enumerated() where size.count == 2 {
                pages.append(Leaf(id: next, item: file.id, page: page, w: size[0], h: size[1], read: read))
                next += 1
            }
        }

        mutating func choose(_ id: Int) {
            if chosen.remove(id) == nil { chosen.insert(id) }
        }

        mutating func chooseAll(_ all: Bool) { chosen = all ? Set(pages.map(\.id)) : [] }

        /// A quarter turn to the right for every ticked page. What was laid on them comes off.
        mutating func turn() {
            for index in pages.indices where chosen.contains(pages[index].id) {
                pages[index].turn = (pages[index].turn + 90) % 360
                pages[index].marks = []
            }
            touch()
        }

        /// Takes the ticked pages out. A PDF keeps at least one.
        mutating func remove() {
            guard !allChosen else { return }
            pages.removeAll { chosen.contains($0.id) }
            chosen = []
            touch()
        }

        /// One place earlier (-1) or later (1).
        mutating func move(_ id: Int, by step: Int) {
            guard let from = pages.firstIndex(where: { $0.id == id }), pages.indices.contains(from + step) else { return }
            pages.swapAt(from, from + step)
            touch()
        }

        /// To where another page is, which makes room for it.
        mutating func move(_ id: Int, to other: Int) {
            guard id != other, let from = pages.firstIndex(where: { $0.id == id }), let to = pages.firstIndex(where: { $0.id == other }) else { return }
            pages.insert(pages.remove(at: from), at: to)
            touch()
        }

        /// A page as it came back from being looked at up close.
        mutating func put(_ leaf: Leaf) {
            guard let index = pages.firstIndex(where: { $0.id == leaf.id }), pages[index] != leaf else { return }
            pages[index] = leaf
            touch()
        }

        /// The NAS has it all in a file of its own.
        mutating func saved() {
            changed = false
            touched = false
        }

        private mutating func touch() {
            changed = true
            touched = true
            asOpened = false
        }
    }

    /// Work on pages that wasn't saved, while the app is open. The way back asks before it's lost,
    /// but a second tap on the tab's own icon goes to the tab's first page and asks nobody: opening
    /// the same files again carries on from here.
    @MainActor
    final class Left {
        static let shared = Left()
        private var all: [String: Stack] = [:]

        subscript(key: String) -> Stack? {
            get { all[key] }
            set { all[key] = newValue }
        }
    }

    /// A page being dragged. Only this app can read it, so a page can't be dropped into another one.
    struct Dragged: Codable, Sendable, Transferable {
        var id: Int
        /// Which PDF being put together it belongs to: another tab may have one of its own open.
        var stack: UUID

        static var transferRepresentation: some TransferRepresentation {
            CodableRepresentation(contentType: .json).visibility(.ownProcess)
        }
    }
}

// MARK: - What the page is made of

extension PdfTools {
    /// Words to tap in the strip at the foot of the page, easy to hit.
    struct BarLook: ButtonStyle {
        @Environment(\.isEnabled) private var enabled

        func makeBody(configuration: Configuration) -> some View {
            configuration.label
                .foregroundStyle(Theme.shared.accent)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
                .opacity(enabled ? (configuration.isPressed ? 0.6 : 1) : 0.4)
        }
    }

    /// One page on a card: its picture to tap, its number to tick, and the arrows that move it.
    struct PageCard: View {
        var leaf: Leaf
        /// The PDF being put together that it's a page of.
        var stack: UUID
        var number: Int
        var isLast: Bool
        var chosen: Bool
        var open: () -> Void
        var choose: () -> Void
        var move: (Int) -> Void
        /// Another page was dropped on this one.
        var take: (Int) -> Void
        @State private var over = false

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
            VStack(spacing: 4) {
                Button(action: open) {
                    Face(leaf: leaf, width: Face.small)
                        .frame(maxWidth: .infinity)
                        .frame(height: 190)
                        // The arrows under it run closer to the card's edge than the picture does
                        .padding(.trailing, 8)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Page \(number): sign, type or black out")
                .accessibilityValue(leaf.marks.isEmpty ? "" : Upkeep.count(leaf.marks.count, "thing added", "things added"))
                .accessibilityIdentifier("pdfPage\(number)")
                HStack(spacing: 0) {
                    Button(action: choose) {
                        HStack(spacing: 6) {
                            Image(systemName: chosen ? "checkmark.circle.fill" : "circle").font(.title3)
                                .foregroundStyle(chosen ? Theme.shared.accent : Theme.muted)
                            Text(number.formatted()).font(.subheadline.monospacedDigit()).foregroundStyle(Theme.ink)
                                .lineLimit(1).minimumScaleFactor(0.7)
                        }
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Select page \(number)")
                    .accessibilityAddTraits(chosen ? .isSelected : [])
                    .accessibilityIdentifier("pdfPageSelect\(number)")
                    arrow("chevron.left", "Earlier", by: -1).disabled(number == 1)
                    arrow("chevron.right", "Later", by: 1).disabled(isLast)
                }
            }
            .padding(EdgeInsets(top: 12, leading: 12, bottom: 4, trailing: 4))
            .background(Theme.card, in: shape)
            .overlay {
                if over {
                    shape.strokeBorder(Theme.shared.accent, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
                } else {
                    shape.strokeBorder(chosen ? Theme.shared.accent : Theme.line.opacity(0.7), lineWidth: chosen ? 2 : 1)
                }
            }
            .contentShape(.dragPreview, shape)
            .draggable(Dragged(id: leaf.id, stack: stack))
            .dropDestination(for: Dragged.self) { dropped, _ in
                guard let page = dropped.first, page.stack == stack else { return false }
                take(page.id)
                return true
            } isTargeted: { over = $0 }
        }

        private func arrow(_ icon: String, _ name: String, by step: Int) -> some View {
            Button { move(step) } label: {
                Image(systemName: icon).font(.subheadline.weight(.semibold))
                    .padding(.horizontal, 6)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(ArrowLook())
            .accessibilityLabel("\(name): page \(number)")
        }
    }

    private struct ArrowLook: ButtonStyle {
        @Environment(\.isEnabled) private var enabled

        func makeBody(configuration: Configuration) -> some View {
            configuration.label.foregroundStyle(Theme.muted)
                .opacity(enabled ? (configuration.isPressed ? 0.5 : 1) : 0.3)
        }
    }

    /// What the new file is to be called, and where it goes: the web app's box for a name.
    struct NameSheet: View {
        var title: String
        /// Where it's saved: beside the file its first page comes from. "" is the top folder, where the
        /// NAS makes no files, so it's asked for another one.
        var folder: String
        /// Something on the pages is blacked out.
        var blacked: Bool
        /// Takes the name, and the folder if it had to be asked for.
        var save: (String, String?) -> Void
        @Environment(\.dismiss) private var dismiss
        @State private var name: String
        @State private var place = ""
        @State private var choosing = false
        @FocusState private var typing: Bool

        init(title: String, start: String, folder: String, blacked: Bool, save: @escaping (String, String?) -> Void) {
            self.title = title
            self.folder = folder
            self.blacked = blacked
            self.save = save
            _name = State(initialValue: start)
        }

        private var trimmed: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
        private var ready: Bool { !trimmed.isEmpty && !(folder.isEmpty && place.isEmpty) }

        var body: some View {
            NavigationStack {
                CardForm {
                    if folder.isEmpty {
                        Section {
                            Button { choosing = true } label: {
                                SettingsValue(title: "Folder", icon: "folder", value: place.isEmpty ? "Choose" : place, leads: true)
                            }
                            .accessibilityIdentifier("pdfNameFolder")
                        } footer: {
                            Text("OneNAS can't put new files in its top folder, where these pages come from.")
                        }
                    }
                    Section {
                        TextField("Name", text: $name)
                            .focused($typing)
                            .submitLabel(.done)
                            .onSubmit(finish)
                            .onChange(of: name) { _, now in if now.count > 180 { name = String(now.prefix(180)) } }
                            .accessibilityIdentifier("pdfName")
                    } header: {
                        Text("Name")
                    } footer: {
                        VStack(alignment: .leading, spacing: 10) {
                            if !folder.isEmpty { Text("Saved in \(folder)") }
                            if blacked {
                                Text("What you blacked out is really gone from the new file. The original still has it, so share only the new one.")
                                    .foregroundStyle(Theme.ink)
                            }
                        }
                    }
                }
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save", action: finish).disabled(!ready).accessibilityIdentifier("pdfNameSave")
                    }
                }
                .sheet(isPresented: $choosing) { FolderPicker(title: "Save it in") { place = $0 } }
                // The keyboard would lie over the folder that's still to be chosen
                .onAppear { typing = !folder.isEmpty }
            }
            .presentationDetents([.medium, .large])
        }

        private func finish() {
            guard ready else { return }
            save(trimmed, folder.isEmpty ? place : nil)
            dismiss()
        }
    }

    /// Picks another PDF or picture by its name, to add its pages: the newest until something is typed.
    struct FilePicker: View {
        var pick: (Item) -> Void
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var text = ""
        @State private var found: Loaded<[Item]> = .waiting
        /// How often it was asked for once more after it couldn't be had.
        @State private var again = 0

        var body: some View {
            NavigationStack {
                CardList {
                    switch found {
                    case .waiting:
                        ProgressView().frame(maxWidth: .infinity).listRowBackground(Color.clear)
                    case .failed(let words):
                        SettingsNote(text: words)
                        Button("Try again", action: retry).buttonStyle(.quiet)
                            .listRowBackground(Color.clear).listRowSeparator(.hidden)
                            .accessibilityIdentifier("pdfPickAgain")
                    case .here(let files) where files.isEmpty:
                        SettingsNote(text: "Nothing by that name.")
                    case .here(let files):
                        ForEach(files) { file in
                            Button {
                                pick(file)
                                dismiss()
                            } label: {
                                ItemRow(item: file, showsFolder: true).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                .searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: "Type part of its name")
                .autocorrectionDisabled()
                .navigationTitle("Add a PDF or a picture")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                }
                .whenBack { if found.value == nil { retry() } }
                .task(id: "\(again) \(text)") {
                    // A moment's rest in the typing before the NAS is asked, as on the web
                    if found.value != nil { try? await Task.sleep(for: .milliseconds(250)) }
                    guard !Task.isCancelled else { return }
                    let words = text.trimmingCharacters(in: .whitespaces)
                    var files: [Item]?
                    let problem = await session.attempt { files = try await $0.pdfSources(named: words) }
                    guard !Task.isCancelled else { return }
                    // Files found by other words aren't left standing: they'd pass for what was asked for
                    if let files { found = .here(files) } else if let problem { found = .failed(problem) }
                }
            }
        }

        private func retry() {
            found = .waiting
            again += 1
        }
    }
}
