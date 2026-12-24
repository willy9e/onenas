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
    @State private var stack = PdfTools.Stack()
    /// The page that's open up close.
    @State private var close: PdfTools.Leaf?
    @State private var adding = false
    @State private var naming: Naming?
    @State private var asksTurn = false
    @State private var asksReplace = false
    @State private var asksSplit = false
    @State private var each = ""
    /// What the NAS is doing: the page waits for it.
    @State private var working: String?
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
                ContentUnavailableView("No pages here", systemImage: "doc.on.doc",
                                       description: Text("Open a PDF's details and press Edit pages, or select several PDFs and pictures and press Combine into a PDF."))
                    .background(Theme.bg.ignoresSafeArea())
            } else {
                LoadedView(state: opened, retry: load) { _ in
                    Upkeep.Scroll {
                        header
                        notes
                        tools
                        grid
                    }
                    .disabled(working != nil)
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
                               folder: stack.folder(for: leaves), blacked: PdfTools.blacksOut(leaves)) { save(leaves, as: $0, all: which == .all) }
        }
        .problem($problem)
        .task { await load() }
    }

    // ---------------------------------------------------------------- the page

    /// What's being put together, how many pages it has, and whether the NAS has it yet.
    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(stack.names)
                .font(.title3.weight(.semibold)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Upkeep.Flow {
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
        if stack.files.count == 1, let file = stack.files.first, file.pdf, file.form > 0 {
            NavigationLink { PdfFormView(item: file.item) } label: {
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
            Upkeep.Flow {
                Button { adding = true } label: { Label("Add pages…", systemImage: "plus") }
                    .buttonStyle(.quiet).accessibilityIdentifier("pdfPagesAdd")
                Button(stack.allChosen ? "Select none" : "Select all") { stack.chooseAll(!stack.allChosen) }
                    .buttonStyle(.quiet).accessibilityIdentifier("pdfPagesAll")
                if session.canEdit, stack.canSplit {
                    Button("Split into files…") {
                        each = ""               // the field says 1, and takes a number without anything to delete first
                        asksSplit = true
                    }
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("pdfPagesSplit")
                    .alert("How many pages in each file?", isPresented: $asksSplit) {
                        TextField("1", text: $each).keyboardType(.numberPad)
                        Button("Cancel", role: .cancel) {}
                        Button("Split") { split() }
                    }
                }
            }
            Text("Tap a page to sign it, type on it or black something out. Drag pages to reorder them. Tick pages to turn them, remove them or save them apart.")
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
        }
    }

    private var grid: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: min(least, 300)), spacing: 12, alignment: .top)], spacing: 12) {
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
                if !stack.chosen.isEmpty { chosenBar }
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
                    Upkeep.Flow(spacing: 18, lineSpacing: 0) { acts }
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
            Button(stack.chosen.count == 1 ? "Save this page apart" : "Save these \(stack.chosen.count) apart") { naming = .chosen }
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
                .disabled(!stack.changed || working != nil)
                .accessibilityIdentifier("pdfPagesSave")
            }
        }
    }

    /// Something done to the pages. What the NAS said before is no longer what's being looked at.
    private func edit(_ change: (inout PdfTools.Stack) -> Void) {
        said = nil
        withAnimation(.snappy) { change(&stack) }
    }

    /// Has the NAS do something that takes it a while, and says how it went.
    private func run(_ words: String, _ work: @escaping (OneNASClient) async throws -> Void) {
        guard working == nil else { return }
        working = words
        said = nil
        Task {
            problem = await session.attempt(work)
            working = nil
        }
    }

    private func save(_ leaves: [PdfTools.Leaf], as name: String, all: Bool) {
        run("Saving…") { client in
            let saved = try await client.pdfSave(leaves, name: name)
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
        run("Saving…") { client in
            let saved = try await client.pdfReplace(file.id, with: stack.pages)
            // It's all in the file now. Carried on with later, it would be done to it twice.
            PdfTools.Left.shared[key] = nil
            said = PdfTools.Said(words: "Replaced \(saved.path)")
            // Pictures of the file as it was would be shown by every list until the app is opened again
            Pictures.shared.clear()
            // What the NAS has now, read afresh: the pages as they are in it
            stack = PdfTools.Stack()
            opened = .waiting
            await load()
        }
    }

    private func split() {
        guard let file = stack.files.first else { return }
        let every = max(1, Int(each.trimmingCharacters(in: .whitespaces)) ?? 1)
        run("Splitting…") { client in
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

    /// Reads the files once. Coming back to the page finds the pages as they were left.
    private func load() async {
        guard stack.files.isEmpty else { return }
        if let left = PdfTools.Left.shared[key] {
            opened = .here(left.files)
            stack = left
            said = PdfTools.Said(words: "Here are the changes you hadn't saved yet. To start over, leave this page and open it again.")
            return
        }
        await session.load($opened) { client in
            var files: [PdfTools.Info] = []
            for item in items { files.append(try await client.pdfInfo(item.id)) }
            return files
        }
        if stack.files.isEmpty, let files = opened.value { stack = PdfTools.Stack(files, read: PdfTools.reading()) }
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

        /// A PDF that is the only thing here can be replaced by what's made of it.
        var canReplace: Bool { files.count == 1 && files[0].pdf }
        /// Only as it came: it's the file on the NAS that's split, not what was made of it here.
        var canSplit: Bool { canReplace && pages.count > 1 && asOpened }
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
                    .frame(width: 40, height: 44)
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
        /// Where it's saved: beside the file its first page comes from. "" is the top folder.
        var folder: String
        /// Something on the pages is blacked out.
        var blacked: Bool
        var save: (String) -> Void
        @Environment(\.dismiss) private var dismiss
        @State private var name: String
        @FocusState private var typing: Bool

        init(title: String, start: String, folder: String, blacked: Bool, save: @escaping (String) -> Void) {
            self.title = title
            self.folder = folder
            self.blacked = blacked
            self.save = save
            _name = State(initialValue: start)
        }

        private var trimmed: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

        var body: some View {
            NavigationStack {
                CardForm {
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
                            Text("Saved in \(folder.isEmpty ? "the top folder" : folder)")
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
                        Button("Save", action: finish).disabled(trimmed.isEmpty).accessibilityIdentifier("pdfNameSave")
                    }
                }
                .onAppear { typing = true }
            }
            .presentationDetents([.medium, .large])
        }

        private func finish() {
            guard !trimmed.isEmpty else { return }
            save(trimmed)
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

        var body: some View {
            NavigationStack {
                CardList {
                    switch found {
                    case .waiting:
                        ProgressView().frame(maxWidth: .infinity).listRowBackground(Color.clear)
                    case .failed(let words):
                        SettingsNote(text: words)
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
                .task(id: text) {
                    // A moment's rest in the typing before the NAS is asked, as on the web
                    if found.value != nil { try? await Task.sleep(for: .milliseconds(250)) }
                    guard !Task.isCancelled else { return }
                    let words = text.trimmingCharacters(in: .whitespaces)
                    await session.load($found) { try await $0.pdfSources(named: words) }
                }
            }
        }
    }
}
