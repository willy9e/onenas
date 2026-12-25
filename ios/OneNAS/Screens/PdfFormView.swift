import SwiftUI

/// A PDF's form, to fill in: the web app's Fill in form. As a list, every box is something an
/// iPhone can type in, tick or choose from; on the page, the answers are seen where they go, and
/// that's where signatures are laid. A phone shows the list first, as the web does on one: a box
/// on a page drawn to a phone's width is a few points tall. So on the page a tap opens the box by
/// itself, with the part of the page around it big enough to read.
/// Answers stay on this iPhone while the app is open, until they're saved into the PDF.
struct PdfFormView: View {
    @Environment(Session.self) private var session
    /// The tab's pages, to go on to the copy that was just made.
    @Environment(Router.self) private var router: Router?
    @Environment(\.horizontalSizeClass) private var across
    private var item: Item
    @State private var form: Loaded<PdfTools.Form> = .waiting
    @State private var round = Round()
    /// How often the NAS came back while this page was open.
    @State private var again = 0
    /// Which reading of the PDF its pictures are from.
    @State private var read = 0
    /// What sort of words each box asks for, by its name.
    @State private var wants: [String: UITextContentType] = [:]
    /// As a list, or on the page. Nil until there's a form to choose for.
    @State private var asList: Bool?
    /// The page to go to when the pages come up.
    @State private var goTo: Int?
    /// The box in the list that was just gone on to, by its name, until it's sure to be there.
    @State private var goOn: String?
    /// The box that's open by itself.
    @State private var close: PdfTools.Field?
    @State private var signing: Signing?
    /// A signature waiting for a tap on the page it goes on.
    @State private var placing: (image: String, ratio: Double)?
    /// The signature that was tapped to be moved, and the page it's on.
    @State private var moving: Moving?
    @State private var telling: Telling?
    @State private var saves = false
    @State private var asksClear = false
    @State private var said: PdfTools.Said?
    @State private var problem: String?
    /// The answers were just written into this PDF for good, which leaves it no boxes.
    @State private var isLocked = false
    /// This page is the one being looked at.
    @State private var here = false
    @FocusState private var focus: String?

    /// Where a signature goes once it's drawn: in a box made for it, or where the next tap says.
    private enum Signing: Identifiable {
        case anywhere
        case box(page: Int, rect: [Double])

        var id: String {
            switch self {
            case .anywhere: "anywhere"
            case .box(let page, let rect): "\(page) \(rect)"
            }
        }
    }

    private struct Moving: Identifiable {
        var id: PdfTools.PageMark.ID
        var leaf: PdfTools.Leaf
    }

    /// Why the person's own details are open: a form can't be filled in with none, or to change them.
    private enum Telling: Int, Identifiable {
        case first, change

        var id: Int { rawValue }
    }

    init(item: Item) { self.item = item }

    var body: some View {
        LoadedView(state: form, retry: load, catchesUp: false) { form in
            Group { if form.fields.isEmpty { nothing } else { content(form) } }
                .whenBack { again += 1 }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { foot }
        .navigationTitle("Fill in form")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if session.canEdit, form.value?.fields.isEmpty == false {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Save") {
                        focus = nil
                        saves = true
                    }
                    .disabled(answers.isEmpty || working != nil)
                    .accessibilityIdentifier("pdfFormSave")
                }
            }
        }
        .sheet(item: $close) { field in
            if let form = form.value {
                PdfTools.BoxSheet(form: form, read: read, key: key, wants: wants, details: details, start: field)
            }
        }
        .sheet(isPresented: $saves) {
            if let form = form.value {
                PdfTools.FormSaveSheet(form: form, empty: missing(form).map(\.label), signed: answers.isSigned) { save(form, as: $0, locked: $1) }
            }
        }
        .sheet(item: $telling) { why in
            PdfTools.AboutYou(why: why == .first ? "Fill in your details first. They're kept for next time." : nil) { kept in
                if why == .first, let form = form.value { fill(form, with: kept) }
            }
        }
        .fullScreenCover(item: $signing) { place in
            PdfTools.SignaturePad(keep: PdfTools.signatureKey(session)) { image, ratio in sign(place, image, ratio) }
        }
        .fullScreenCover(item: $moving) { at in
            PdfTools.PageEditor(leaf: at.leaf, title: "Page \(at.leaf.page + 1)", tools: [.sign], keep: PdfTools.signatureKey(session), picked: at.id) { done in
                if let form = form.value { PdfTools.Drafts.shared[key].sign(done.page, done.marks, on: form) }
            }
        }
        .problem($problem)
        .task(id: "\(isFree) \(again)") { if isFree { await load() } }
        .onAppear { here = true }
        .onDisappear { here = false }
    }

    /// What the NAS is doing with this PDF, here or on another page of it: this one waits for that.
    private var working: String? { PdfTools.Busy.shared[key] }

    /// Nothing is on its way with this form, and nothing is open over it that was opened on it as it is.
    private var isFree: Bool { working == nil && close == nil && signing == nil && moving == nil && !saves }

    // ---------------------------------------------------------------- the answers

    /// What they're kept under: this form, for this account on this NAS.
    private var key: String { "\(PdfTools.account(session)).\(item.id)" }

    private var answers: PdfTools.Answers { PdfTools.Drafts.shared[key] }

    private var details: PdfTools.Details { PdfTools.Details(config: session.config) }

    private var listed: Bool { asList ?? true }

    private func answer(_ field: PdfTools.Field) -> Binding<String> {
        let key = key
        return Binding { PdfTools.Drafts.shared[key][field] } set: { put($0, in: field) }
    }

    private func put(_ value: String, in field: PdfTools.Field) {
        if said != nil { said = nil }
        PdfTools.Drafts.shared[key][field] = value
    }

    /// The boxes the form says it needs that are still empty.
    private func missing(_ form: PdfTools.Form) -> [PdfTools.Field] {
        let answers = answers
        return form.open.filter { $0.required && answers[$0].isEmpty }
    }

    // ---------------------------------------------------------------- the page

    private var nothing: some View {
        EmptyNote(icon: isLocked ? "lock" : "checklist",
                  title: isLocked ? "The answers are locked in" : "This PDF has no boxes to fill in",
                  text: isLocked ? "Nobody can change them in the form now. The empty one stays under Earlier versions." : nil) {
            NavigationLink("Type on its pages instead", value: Route.pdfPages([item]))
                .buttonStyle(.quiet).accessibilityIdentifier("pdfFormPages")
        }
        .padding(.horizontal)
        .frame(maxHeight: .infinity)
    }

    /// What the web's form page says of a form with more boxes than the NAS lists.
    static func moreNote(_ listed: Int) -> String {
        "This form has more boxes than can be shown here: only the first \(listed.formatted()) are. Fill in the others in Adobe Reader."
    }

    private func content(_ form: PdfTools.Form) -> some View {
        ScrollViewReader { scroll in
            Upkeep.Scroll(most: listed ? 720 : 932) {
                header(form)
                tools(form)
                if form.sums == true {
                    SoftNote(icon: "sum") {
                        Text("This form adds things up by itself in Adobe Reader. Here it doesn't, so check the totals and type them in.")
                    }
                }
                if form.more == true {
                    SoftNote(icon: "rectangle.stack.badge.plus") { Text(Self.moreNote(form.fields.count)) }
                }
                if listed { list(form) } else { pages(form) }
            }
            .scrollDismissesKeyboard(.interactively)
            .disabled(working != nil)
            .onChange(of: goTo) { _, page in
                guard let page else { return }
                goTo = nil
                Task {
                    // The pages take the list's place first
                    try? await Task.sleep(for: .milliseconds(80))
                    withAnimation(.snappy) { scroll.scrollTo(page, anchor: .top) }
                }
            }
            .onChange(of: focus) { _, name in
                guard let name, listed else { return }
                Task {
                    // The person's details come up at the foot with it, and with a keyboard of its own (a Mac's, or one
                    // over Bluetooth) nothing else moves: the box would stay behind them
                    try? await Task.sleep(for: .milliseconds(350))
                    guard focus == name else { return }
                    withAnimation(.snappy) { scroll.scrollTo(PdfTools.FormRow.Box(name: name)) }
                }
            }
            .onChange(of: goOn) { _, name in
                guard let name else { return }
                goOn = nil
                Task {
                    // A box far down the list isn't made until it's near the screen, and one that
                    // isn't there can't be typed in: it's brought into sight and asked once more
                    try? await Task.sleep(for: .milliseconds(80))
                    guard focus == nil, listed else { return }
                    scroll.scrollTo(name, anchor: .center)
                    try? await Task.sleep(for: .milliseconds(80))
                    if focus == nil { focus = name }
                }
            }
        }
    }

    /// The form's name, how many boxes it has, and where the filling in stands.
    private func header(_ form: PdfTools.Form) -> some View {
        let empty = missing(form).count
        return VStack(alignment: .leading, spacing: 6) {
            Text(form.name)
                .font(.title3.weight(.semibold)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Flow {
                Text(Upkeep.count(form.open.count, "box", "boxes") + (empty > 0 ? ", \(empty.formatted()) needed \(empty == 1 ? "one is" : "ones are") empty" : ""))
                    .font(.subheadline).foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(minHeight: 22)           // the chip's: nothing under it moves when that comes
                    .accessibilityIdentifier("pdfFormCount")
                if !answers.isEmpty { ToneChip(text: "Not saved yet", tone: .soon).accessibilityIdentifier("pdfFormUnsaved") }
            }
            // Said from the start: coming with the first answer, it would move the page under the finger
            Text("What you fill in stays here until you save it, or until the app is closed.")
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 4)
        .padding(.top, 4)
    }

    private func tools(_ form: PdfTools.Form) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Picker("Show", selection: Binding { listed } set: { show($0) }) {
                Text("On the page").tag(false)
                Text("As a list").tag(true)
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 420)
            .accessibilityIdentifier("pdfFormShows")
            Flow {
                Button { mine(form) } label: { Label("Use my details", systemImage: "person.text.rectangle") }
                    .buttonStyle(.quiet).accessibilityIdentifier("pdfFormMine")
                Button {
                    focus = nil
                    signing = .anywhere
                } label: {
                    Label("Sign", systemImage: "signature")
                }
                .buttonStyle(.quiet).accessibilityIdentifier("pdfFormSign")
                Button("Your details…") { telling = .change }
                    .buttonStyle(.quiet).accessibilityIdentifier("pdfFormDetails")
                if !answers.isEmpty {
                    Button("Start over…") { asksClear = true }
                        .buttonStyle(.quiet).accessibilityIdentifier("pdfFormClear")
                        .confirmationDialog("Start over?", isPresented: $asksClear, titleVisibility: .visible) {
                            Button("Take my answers out", role: .destructive) { PdfTools.Drafts.shared[key] = PdfTools.Answers() }
                        } message: {
                            Text("What you filled in here and haven't saved goes. The PDF stays as it is.")
                        }
                }
            }
            Text(listed ? "Tap \(Image(systemName: "viewfinder")) to see a box where it is on the page." : "Tap a box to fill it in, or a signature to move it.")
                // The sign in the words is on a button beside each box, which says what it does by itself
                .accessibilityLabel(listed ? "The button beside a box shows where it is on the page." : "Tap a box to fill it in, or a signature to move it.")
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
        }
    }

    /// Every box as something to type in, tick or choose from, under the page it's on.
    @ViewBuilder private func list(_ form: PdfTools.Form) -> some View {
        ForEach(form.parts) { part in
            pageRow(part, of: form)
            Upkeep.Rows(items: part.fields) { field in
                PdfTools.FormRow(field: field, value: answer(field), focus: $focus, wants: wants[field.name], next: next(after: field, in: form)) {
                    focus = nil
                    close = field
                }
                .padding(14)
            }
        }
        if form.fields.contains(where: { $0.kind == "sign" }) || answers.isSigned {
            Text("Signatures go on the page: switch to “On the page” to see them.")
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
        }
    }

    /// Which page the boxes under it are on: its picture, with those boxes tinted.
    private func pageRow(_ part: PdfTools.Form.Part, of form: PdfTools.Form) -> some View {
        Button {
            show(false)
            goTo = part.page
        } label: {
            HStack(spacing: 12) {
                PdfTools.Face(leaf: form.leaf(part.page, read: read), width: PdfTools.Face.small,
                              tinted: part.fields.flatMap(\.boxes).filter { $0.page == part.page }.map(\.rect))
                    .frame(width: 56, height: 72)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Page \(part.page + 1)").font(.body).foregroundStyle(Theme.ink)
                    Text(Upkeep.count(part.fields.count, "box", "boxes")).font(.footnote).foregroundStyle(Theme.muted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Chevron()
            }
            .padding(.horizontal, 4)
            .padding(.top, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Shows the page")
        .accessibilityIdentifier("pdfFormPage\(part.page + 1)")
    }

    /// The return key goes on to the next box that's typed in.
    private func next(after field: PdfTools.Field, in form: PdfTools.Form) -> (() -> Void)? {
        let fields = form.open
        guard let at = fields.firstIndex(where: { $0.name == field.name }), let next = fields[(at + 1)...].first(where: \.isTyped) else { return nil }
        return {
            focus = next.name
            goOn = next.name
        }
    }

    /// The pages themselves, with the answers drawn in their boxes.
    private func pages(_ form: PdfTools.Form) -> some View {
        LazyVStack(alignment: .leading, spacing: 14) {
            ForEach(form.pages.indices, id: \.self) { page in
                VStack(alignment: .leading, spacing: 8) {
                    if form.pages.count > 1 { SectionHeading("Page \(page + 1)") }
                    PdfTools.FormPage(form: form, page: page, read: read, answers: answers) { act($0, page: page, of: form) }
                        // While a signature waits for its page, VoiceOver finds the pages and not their boxes
                        .accessibilityHidden(placing != nil)
                        .pdfTaps { point, size in tapped(point, in: size, page: page, of: form) }
                        .overlay {
                            if placing != nil {
                                Color.clear.allowsHitTesting(false)
                                    .accessibilityElement()
                                    .accessibilityLabel("Put your signature on page \(page + 1)")
                                    .accessibilityHint("You can move it afterwards")
                                    .accessibilityAddTraits(.isButton)
                                    .accessibilityAction { tapped(CGPoint(x: 0.5, y: 0.5), in: CGSize(width: 1, height: 1), page: page, of: form) }
                                    .accessibilityIdentifier("pdfFormPlace\(page + 1)")
                            }
                        }
                }
                .id(page)
            }
        }
    }

    // ---------------------------------------------------------------- what's at the foot of it

    /// That the NAS is at work, what was done, what a waiting signature needs, or the person's
    /// details over the keyboard.
    private var foot: some View {
        VStack(spacing: 0) {
            if let working {
                PdfTools.WorkingFoot(words: working)
            } else {
                PdfTools.SaidFoot(said: $said)
                if placing != nil {
                    waiting
                } else if listed, let focus, let field = form.value?.open.first(where: { $0.name == focus }) {
                    tray(field)
                }
            }
        }
    }

    private var waiting: some View {
        let words = "Tap the page where your signature should go. You can move it afterwards."
        return PdfTools.Foot {
            HStack(spacing: 12) {
                Text(words)
                    .font(.footnote).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Button("Cancel") { placing = nil }
                    .font(.subheadline.weight(.medium))
                    .buttonStyle(PdfTools.BarLook())
                    .accessibilityIdentifier("pdfFormPlaceCancel")
            }
            .padding(.vertical, 4)
        }
        // Said as well, like all that comes up at the foot: whoever isn't looking there would sign again
        .onAppear { AccessibilityNotification.Announcement(words).post() }
    }

    /// The person's own details, to tap into the box being typed in.
    private func tray(_ field: PdfTools.Field) -> some View {
        HStack(spacing: 0) {
            PdfTools.DetailChips(details: details, inLine: true) { words in
                if let fits = PdfTools.fit(field, words) {
                    put(fits, in: field)
                } else {
                    said = PdfTools.Said(words: "That doesn't fit in this box", warn: true)
                }
            }
            Button { focus = nil } label: {
                Image(systemName: "keyboard.chevron.compact.down").foregroundStyle(Theme.shared.accent)
                    .frame(width: 52, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Put the keyboard away")
            .accessibilityIdentifier("pdfFormKeyboardDown")
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .background(Theme.card)
        .overlay(alignment: .top) { CardDivider() }
    }

    // ---------------------------------------------------------------- filling it in

    private func show(_ list: Bool) {
        focus = nil
        asList = list
        if list { placing = nil }
    }

    /// The person's own details in the empty boxes that ask for them.
    private func mine(_ form: PdfTools.Form) {
        focus = nil
        if details.isEmpty { telling = .first } else { fill(form, with: details) }
    }

    private func fill(_ form: PdfTools.Form, with details: PdfTools.Details) {
        let hasCity = PdfTools.hasCity(form.open)
        var now = answers, filled = 0
        for field in form.open where now[field].isEmpty {
            guard let words = PdfTools.fit(field, PdfTools.guess(field, hasCity: hasCity, details: details)) else { continue }
            now[field] = words
            filled += 1
        }
        PdfTools.Drafts.shared[key] = now
        said = filled > 0
            ? PdfTools.Said(words: "Filled in \(Upkeep.count(filled, "box", "boxes")). Check \(filled == 1 ? "it's" : "they're") right.")
            : PdfTools.Said(words: "None of the empty boxes match your details. Tap a box, then one of your details.", warn: true)
    }

    /// A tap on a page: where the signature goes while one is waiting, else what's under the finger.
    private func tapped(_ point: CGPoint, in size: CGSize, page: Int, of form: PdfTools.Form) {
        if let placing {
            self.placing = nil
            let at = (x: Double(point.x / max(size.width, 1)), y: Double(point.y / max(size.height, 1)))
            let paper = form.leaf(page, read: read)
            if let mark = PdfTools.signed(at: at, page: [paper.w, paper.h], image: placing.image, ratio: placing.ratio) { lay(mark, on: page) }
        } else if let touch = PdfTools.touch(point, in: size, spots: form.spots(on: page, answers), stamps: answers.stamps[page] ?? []) {
            act(touch, page: page, of: form)
        }
    }

    private func act(_ touch: PdfTools.Touch, page: Int, of form: PdfTools.Form) {
        switch touch {
        case .stamp(let mark): moving = Moving(id: mark, leaf: form.leaf(page, read: read, marks: answers.stamps[page] ?? []))
        case .box(let field, let box):
            if field.kind == "sign" {
                signing = .box(page: box.page, rect: box.rect)
            } else if field.isTicked {
                put(answers[field] == box.on ? "" : box.on, in: field)
            } else {
                close = field
            }
        }
    }

    private func sign(_ place: Signing, _ image: String, _ ratio: Double) {
        switch place {
        case .anywhere:
            asList = false
            placing = (image, ratio)
        case .box(let page, let rect):
            guard let paper = form.value?.leaf(page, read: read),
                  let mark = PdfTools.signed(in: rect, page: [paper.w, paper.h], image: image, ratio: ratio) else { return }
            lay(mark, on: page)
        }
    }

    private func lay(_ mark: PdfTools.PageMark, on page: Int) {
        guard let form = form.value else { return }
        said = nil
        PdfTools.Drafts.shared[key].sign(page, (answers.stamps[page] ?? []) + [mark], on: form)
    }

    // ---------------------------------------------------------------- the NAS

    /// Writes the answers into the PDF: a copy with this name, or the PDF itself when there's none.
    private func save(_ form: PdfTools.Form, as name: String?, locked: Bool) {
        let filled = answers, key = key
        guard PdfTools.Busy.shared[key] == nil else { return }
        PdfTools.Busy.shared[key] = "Saving…"
        said = nil
        placing = nil
        Task {
            var saved: PdfTools.Saved?
            problem = await session.attempt { client in
                // A signature goes on a page by its number: on the one it was put on here, or on none
                guard try await client.pdfState(form.id) == form.state else { throw PdfTools.Changed(name: form.name) }
                saved = try await client.pdfFill(form.id, asRead: form.asRead, values: filled.values, stamps: filled.stamps, lock: locked, name: name)
            }
            if let saved {
                PdfTools.Drafts.shared[key] = PdfTools.Answers()
                said = PdfTools.Said(words: "Saved \(saved.path)", to: saved.item.map(Route.item))
                if name == nil {
                    // The same PDF with other pages now: what was kept of the old ones is out of date
                    Pictures.shared.clear()
                    Offline.shared.changed(form.id, for: session)
                    isLocked = locked
                    self.form = .waiting
                } else if here, let copy = saved.item {
                    // On to the copy, as the web app opens it. The empty form is under it to come back to.
                    router?.push(.item(copy))
                }
            }
            // However it went, the form is looked at again now: the NAS may have done what it wasn't heard to
            // have done
            PdfTools.Busy.shared[key] = nil
        }
    }

    private func load() async {
        let before = form.value
        await session.load($form, round: $round) { client in
            if let before, !before.state.isEmpty, try await client.pdfState(before.id) == before.state { return before }
            return try await client.pdfForm(item.id)
        }
        guard let now = form.value else { return }
        // Coming back to the same form keeps its pictures. One that changed meanwhile gets new ones.
        if read == 0 || now != before {
            read = PdfTools.reading()
            wants = PdfTools.wants(now.open)
            if PdfTools.Drafts.shared[key].follow(now) {
                said = PdfTools.Said(words: "This PDF has changed on the NAS since you signed it here. If your signature isn't on the page, put it there again.", warn: true)
            }
        }
        // A form with nothing but signature boxes has no list
        if asList == nil { asList = !now.open.isEmpty && across != .regular }
    }
}

// MARK: - The answers

extension PdfTools {
    /// What's been put in a form and isn't in its PDF yet.
    struct Answers: Sendable, Equatable {
        /// By the field's name, and only what was changed here.
        private(set) var values: [String: String] = [:]
        /// The signatures on each page, by its number from 0.
        private(set) var stamps: [Int: [PageMark]] = [:]
        /// What the PDF was when they were put there (`Form.state`).
        private var signedOn = ""

        var isSigned: Bool { stamps.values.contains { !$0.isEmpty } }
        var isEmpty: Bool { values.isEmpty && !isSigned }

        /// The signatures that are on a page now.
        mutating func sign(_ page: Int, _ marks: [PageMark], on form: Form) {
            stamps[page] = marks
            signedOn = form.state
        }

        /// Goes on with the form as it is now. Answers the PDF holds by this time are no longer changes.
        /// Signatures put on what it was before come off: they may be in it already, and the pages may
        /// have other numbers. Says whether any did.
        mutating func follow(_ form: Form) -> Bool {
            let holds = Dictionary(form.fields.map { ($0.name, $0.value) }) { first, _ in first }
            values = values.filter { holds[$0.key] != $0.value }
            guard isSigned, signedOn != form.state else { return false }
            stamps = [:]
            return true
        }

        /// A field's answer: what was put in here, else what the PDF holds. Put back to what the
        /// PDF holds, it's no change.
        subscript(field: Field) -> String {
            get { values[field.name] ?? field.value }
            set { values[field.name] = newValue == field.value ? nil : newValue }
        }
    }

    /// Answers that aren't in their PDF yet. The web app keeps them in its tab; here they last
    /// while the app is open, so leaving the page to look something up loses nothing.
    @MainActor @Observable
    final class Drafts {
        static let shared = Drafts()
        private var all: [String: Answers] = [:]

        subscript(key: String) -> Answers {
            get { all[key] ?? Answers() }
            set { all[key] = newValue.isEmpty ? nil : newValue }
        }
    }

    /// What sort of words each box asks for, by the rules "Use my details" goes by: it picks the
    /// keyboard, and lets the iPhone offer what it knows of the person.
    static func wants(_ fields: [Field]) -> [String: UITextContentType] {
        var words = Details()
        words.name = "First Last"
        (words.email, words.phone, words.street, words.city, words.state, words.zip) = ("Email", "Phone", "Street", "City", "State", "Zip")
        let kinds: [String: UITextContentType] = [
            "First Last": .name, "First": .givenName, "Last": .familyName, "Email": .emailAddress, "Phone": .telephoneNumber,
            "Street": .streetAddressLine1, "Street, City, State Zip": .fullStreetAddress, "City": .addressCity, "State": .addressState,
            "City, State Zip": .addressCityAndState, "Zip": .postalCode,
        ]
        let hasCity = hasCity(fields)
        return fields.reduce(into: [:]) { all, field in
            if field.kind == "text" { all[field.name] = kinds[guess(field, hasCity: hasCity, details: words)] }
        }
    }
}

extension PdfTools.Field {
    /// Typed: words, or a choice that also takes words of one's own.
    var isTyped: Bool { kind == "text" || (kind == "choice" && edit) }
    var isTicked: Bool { kind == "check" || kind == "radio" }
    /// What ticking its boxes sets it to, each once. A form can show one box on several pages.
    var ticks: [PdfTools.Box] {
        var seen: Set<String> = []
        return boxes.filter { seen.insert($0.on).inserted }
    }
    /// One thing to tick or not. Several boxes under one name are a choice among them.
    var isSwitch: Bool { kind == "check" && ticks.count == 1 }

    /// An answer as the form shows it: a choice keeps one word and shows another.
    func shown(_ value: String) -> String {
        guard kind == "choice" else { return value }
        return options.first { $0.first == value }?.last ?? value
    }

    /// Where it is on the first page it's on: its box, or the room its boxes to tick take together.
    var rect: [Double] {
        guard let first = boxes.first, first.rect.count == 4 else { return [0, 0, 1, 0.1] }
        guard isTicked else { return first.rect }
        let all = boxes.filter { $0.page == first.page && $0.rect.count == 4 }.map(\.rect)
        let x = all.map { $0[0] }.min() ?? 0, y = all.map { $0[1] }.min() ?? 0
        return [x, y, (all.map { $0[0] + $0[2] }.max() ?? 1) - x, (all.map { $0[1] + $0[3] }.max() ?? 1) - y]
    }
}

extension PdfTools.Form {
    /// The boxes to fill in that are on one page. One that's on several is under the first.
    struct Part: Identifiable {
        var page: Int
        var fields: [PdfTools.Field]
        var id: Int { page }
    }

    var parts: [Part] {
        Dictionary(grouping: open) { $0.boxes.first?.page ?? 0 }.map { Part(page: $0.key, fields: $0.value) }.sorted { $0.page < $1.page }
    }

    /// One of its pages, for the pieces that draw pages.
    func leaf(_ page: Int, read: Int, marks: [PdfTools.PageMark] = []) -> PdfTools.Leaf {
        let size = pages.indices.contains(page) && pages[page].count == 2 ? pages[page] : [612, 792]
        return PdfTools.Leaf(id: page, item: id, page: page, marks: marks, w: size[0], h: size[1], read: read)
    }

    /// What there is to fill in on a page, box by box. A signature's box is one until it's signed;
    /// a box the form keeps to itself is in the page's picture already.
    func spots(on page: Int, _ answers: PdfTools.Answers) -> [PdfTools.Spot] {
        let stamps = answers.stamps[page] ?? []
        return fields.flatMap { field in
            field.boxes.enumerated().compactMap { index, box in
                guard box.page == page, box.rect.count == 4 else { return nil }
                if field.kind == "sign" {
                    if stamps.contains(where: { PdfTools.covers($0, box.rect) }) { return nil }
                } else if field.readonly {
                    return nil
                }
                return PdfTools.Spot(id: "\(field.name)#\(index)", field: field, box: box)
            }
        }
    }
}

// MARK: - One box, to answer

extension PdfTools {
    /// One box of a form: what it asks, and the kind of answer it takes.
    struct FormRow: View {
        var field: Field
        @Binding var value: String
        var focus: FocusState<String?>.Binding
        var wants: UITextContentType?
        /// What the return key does. Nil puts the keyboard away.
        var next: (() -> Void)?
        /// Shows the box where it is on the page. Nil where it's shown already.
        var look: (() -> Void)?

        var body: some View {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 10) {
                    // Whatever answers it carries these words for VoiceOver, so they're read once
                    Text("\(field.label)\(Text(field.required ? " *" : "").foregroundStyle(Theme.warn))")
                        .font(.subheadline).foregroundStyle(Theme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityHidden(true)
                    if let look {
                        Button(action: look) {
                            Image(systemName: "viewfinder").font(.subheadline).foregroundStyle(Theme.muted)
                                .padding(12).contentShape(Rectangle()).padding(-12)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Show \(field.label) on the page")
                    }
                    if field.isSwitch {
                        Toggle(spoken, isOn: Binding { !value.isEmpty } set: { value = $0 ? field.ticks[0].on : "" })
                            .labelsHidden()
                            .tint(Theme.shared.track)
                            .accessibilityIdentifier("pdfBox-\(field.name)")
                    }
                }
                if field.isTyped {
                    typed
                } else if field.kind == "choice" {
                    menu
                } else if !field.isSwitch {
                    ticks
                }
            }
        }

        private var spoken: String { field.required ? "\(field.label), needed" : field.label }

        private var isFocused: Bool { focus.wrappedValue == field.name }

        /// What a list scrolls to for the box itself, without the words above it.
        struct Box: Hashable { var name: String }

        private var typed: some View {
            HStack(spacing: 4) {
                TextField(field.label, text: $value, prompt: Text(verbatim: ""), axis: field.multiline ? .vertical : .horizontal)
                    .lineLimit(field.multiline ? 3...8 : 1...1)
                    .focused(focus, equals: field.name)
                    .textContentType(wants)
                    .keyboardType(keys)
                    .textInputAutocapitalization(wants == .emailAddress ? TextInputAutocapitalization.never : wants == nil ? .sentences : .words)
                    .autocorrectionDisabled(!field.multiline)
                    // Where an answer may have several lines, return starts a new one
                    .submitLabel(field.multiline ? .return : next == nil ? .done : .next)
                    .onSubmit { next?() }
                    .onChange(of: value) { _, now in
                        // No more than the box takes, counted as the NAS counts
                        if let max = field.max, now.unicodeScalars.count > max {
                            value = String(String.UnicodeScalarView(now.unicodeScalars.prefix(max)))
                        }
                    }
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel(spoken)
                    .accessibilityIdentifier("pdfBox-\(field.name)")
                if field.kind == "choice", !field.options.isEmpty {
                    Menu {
                        ForEach(Array(field.options.enumerated()), id: \.offset) { _, option in
                            Button(option.last ?? "") { value = option.last ?? "" }
                        }
                    } label: {
                        Image(systemName: "chevron.up.chevron.down").font(.footnote.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                            .padding(.horizontal, 6).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                    }
                    .padding(.trailing, -12)
                    .accessibilityLabel("Choices for \(field.label)")
                }
            }
            .padding(.vertical, field.multiline ? 10 : 0)
            .typingWell(on: isFocused) { focus.wrappedValue = field.name }
            .id(Box(name: field.name))
        }

        private var keys: UIKeyboardType {
            switch wants {
            case .some(.emailAddress): .emailAddress
            // Figures first, with the letters a key away: a box for a phone number may want words too
            case .some(.telephoneNumber), .some(.postalCode): .numbersAndPunctuation
            default: .default
            }
        }

        private var menu: some View {
            Menu {
                Picker(field.label, selection: $value) {
                    Text("Leave it empty").tag("")
                    ForEach(Array(field.options.enumerated()), id: \.offset) { _, option in
                        if let keeps = option.first, !keeps.isEmpty { Text(option.last ?? keeps).tag(keeps) }
                    }
                }
            } label: {
                HStack(spacing: 8) {
                    Text(value.isEmpty ? "Choose" : field.shown(value))
                        .foregroundStyle(value.isEmpty ? Theme.muted : Theme.ink)
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Image(systemName: "chevron.up.chevron.down").font(.footnote.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                }
                .padding(.vertical, 10)
                .typingWell(on: false)
            }
            .accessibilityLabel(spoken)
            .accessibilityValue(value.isEmpty ? "Empty" : field.shown(value))
            .accessibilityIdentifier("pdfBox-\(field.name)")
        }

        /// One of several, as chips. The chosen one tapped again is taken back.
        private var ticks: some View {
            Flow(spacing: 8, lineSpacing: 8) {
                ForEach(Array(field.ticks.enumerated()), id: \.offset) { index, box in
                    let on = value == box.on
                    Button { value = on ? "" : box.on } label: { SearchChip(text: PdfTools.choiceName(box, at: index), on: on) }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(field.label): \(PdfTools.choiceName(box, at: index))")
                        .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("pdfBox-\(field.name)")
        }
    }

    /// One box of a form at a time, with the part of the page it's on big enough to read what's
    /// printed around it, and the way to the box before and the one after.
    struct BoxSheet: View {
        var form: Form
        var read: Int
        /// What the form's answers are kept under.
        var key: String
        var wants: [String: UITextContentType]
        var details: Details
        private let fields: [Field]
        @State private var at: Int
        @State private var note: String?
        @FocusState private var focus: String?
        @Environment(\.dismiss) private var dismiss
        @Environment(\.verticalSizeClass) private var tall

        init(form: Form, read: Int, key: String, wants: [String: UITextContentType], details: Details, start: Field) {
            self.form = form
            self.read = read
            self.key = key
            self.wants = wants
            self.details = details
            fields = form.open
            _at = State(initialValue: form.open.firstIndex { $0.name == start.name } ?? 0)
        }

        var body: some View {
            NavigationStack {
                ScrollView {
                    if fields.indices.contains(at) { one(fields[at]) }
                }
                .scrollDismissesKeyboard(.interactively)
                .safeAreaInset(edge: .bottom, spacing: 0) { steps }
                .background(Theme.bg.ignoresSafeArea())
                .navigationTitle(fields.indices.contains(at) ? "Page \((fields[at].boxes.first?.page ?? 0) + 1)" : "")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() }.accessibilityIdentifier("pdfBoxDone") }
                }
                .onAppear { go(at) }
            }
            .presentationDetents([.medium, .large])
        }

        private func one(_ field: Field) -> some View {
            VStack(alignment: .leading, spacing: 14) {
                Closeup(form: form, read: read, answers: Drafts.shared[key], field: field, act: act)
                    .frame(height: tall == .compact ? 110 : 170)
                FormRow(field: field, value: Binding { Drafts.shared[key][field] } set: { put($0, in: field) }, focus: $focus,
                        wants: wants[field.name], next: at + 1 < fields.count ? { go(at + 1) } : nil)
                if field.kind == "text" || field.kind == "choice" {
                    DetailChips(details: details) { words in
                        if let fits = PdfTools.fit(field, words) { put(fits, in: field) } else { note = "That doesn't fit in this box" }
                    }
                }
                if let note { Text(note).font(.footnote).foregroundStyle(Theme.warn) }
            }
            .padding(16)
            .frame(maxWidth: 640)
            .frame(maxWidth: .infinity)
        }

        private var steps: some View {
            HStack {
                Button { go(at - 1) } label: { Label("Previous", systemImage: "chevron.left") }
                    .disabled(at <= 0).accessibilityIdentifier("pdfBoxPrevious")
                Spacer(minLength: 8)
                Text("\((at + 1).formatted()) of \(fields.count.formatted())").font(.footnote.monospacedDigit()).foregroundStyle(Theme.muted)
                Spacer(minLength: 8)
                Button { go(at + 1) } label: { Label("Next", systemImage: "chevron.right").labelStyle(TrailingIcon()) }
                    .disabled(at + 1 >= fields.count).accessibilityIdentifier("pdfBoxNext")
            }
            .font(.subheadline.weight(.medium))
            .buttonStyle(BarLook())
            // One line, as the bars at the top and the bottom of the screen are
            .dynamicTypeSize(...DynamicTypeSize.accessibility1)
            .padding(.horizontal, 16)
            .frame(maxWidth: 640)
            .frame(maxWidth: .infinity)
            .background(Theme.card)
            .overlay(alignment: .top) { CardDivider() }
        }

        private func put(_ value: String, in field: Field) {
            note = nil
            Drafts.shared[key][field] = value
        }

        /// A tap on the page above: it ticks what can be ticked, and goes to any other box.
        private func act(_ touch: Touch) {
            guard case .box(let field, let box) = touch, let there = fields.firstIndex(where: { $0.name == field.name }) else { return }
            if field.isTicked { put(Drafts.shared[key][field] == box.on ? "" : box.on, in: field) }
            if there != at { go(there) }
        }

        private func go(_ to: Int) {
            guard fields.indices.contains(to) else { return }
            at = to
            note = nil
            let name = fields[to].isTyped ? fields[to].name : nil
            focus = name
            // A field that's only now being made can't be typed in yet: asked once more when it's there
            Task {
                try? await Task.sleep(for: .milliseconds(80))
                if at == to { focus = name }
            }
        }
    }

    /// Words with their arrow after them: "Next ›".
    private struct TrailingIcon: LabelStyle {
        func makeBody(configuration: Configuration) -> some View {
            HStack(spacing: 6) {
                configuration.title
                configuration.icon
            }
        }
    }
}

// MARK: - A form's page

extension PdfTools {
    /// One box on a page.
    struct Spot: Identifiable {
        var id: String
        var field: Field
        var box: Box
    }

    /// What a finger on a form's page means.
    enum Touch {
        case box(Field, Box)
        /// A signature, to move it.
        case stamp(PageMark.ID)
    }

    /// What's under a finger: a signature, a box, or the nearest box within a fingertip of it.
    /// On a page drawn to a phone's width the boxes are smaller than a finger.
    static func touch(_ point: CGPoint, in size: CGSize, spots: [Spot], stamps: [PageMark], reach: Double = 22) -> Touch? {
        func far(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> Double {
            hypot(max(x * size.width - point.x, 0, point.x - (x + w) * size.width), max(y * size.height - point.y, 0, point.y - (y + h) * size.height))
        }
        // The one on top, where two lie over each other
        if let mark = stamps.last(where: { far($0.x, $0.y, $0.w, $0.h) == 0 }) { return .stamp(mark.id) }
        var best: (spot: Spot, far: Double, area: Double)?
        for spot in spots {
            let rect = spot.box.rect
            guard rect.count == 4 else { continue }
            let away = far(rect[0], rect[1], rect[2], rect[3]), area = rect[2] * rect[3]
            guard away <= reach else { continue }
            if let have = best, (have.far, have.area) <= (away, area) { continue }
            best = (spot, away, area)
        }
        return best.map { .box($0.spot.field, $0.spot.box) }
    }

    /// Where a page goes behind a window of this size for a box on it to be read: how big the page
    /// is drawn, and how far it's moved. What a box is called is printed to its left or above it,
    /// so there's more room on those sides.
    static func closeup(of rect: [Double], page: [Double], scale: Double, in room: CGSize) -> CGRect {
        guard rect.count == 4, page.count == 2, page[0] > 0, page[1] > 0, room.width > 0, room.height > 0 else { return CGRect(origin: .zero, size: room) }
        // Never narrower than the window: there'd be nothing beside it
        let by = max(scale, room.width / page[0])
        let size = CGSize(width: page[0] * by, height: page[1] * by)
        let box = CGRect(x: rect[0] * size.width, y: rect[1] * size.height, width: rect[2] * size.width, height: rect[3] * size.height)
        let before = min(room.width * 0.4, max(56, room.width - box.width - 16))
        let above = max(40, min(room.height * 0.6, room.height * 0.6 - box.height / 2))
        let x = min(max(0, box.minX - before), max(0, size.width - room.width))
        let y = min(max(0, box.minY - above), max(0, size.height - room.height))
        return CGRect(x: -x, y: -y, width: size.width, height: size.height)
    }

    /// A page of a form as it will be: its picture, with the answers drawn in their boxes.
    struct FormPage: View {
        var form: Form
        var page: Int
        var read: Int
        var answers: Answers
        /// The box being answered.
        var current: String?
        /// For whoever goes from box to box without seeing the page. Fingers are read by `pdfTaps`.
        var act: (Touch) -> Void = { _ in }

        var body: some View {
            let leaf = form.leaf(page, read: read, marks: answers.stamps[page] ?? [])
            Face(leaf: leaf, width: Face.sharp, showsMarks: false)
                .overlay {
                    GeometryReader { paper in
                        let size = paper.size
                        ForEach(form.spots(on: page, answers)) { spot in
                            let rect = spot.box.rect
                            BoxFace(field: spot.field, box: spot.box, value: answers[spot.field], scale: size.width / max(leaf.w, 1),
                                    tall: rect[3] * leaf.h, current: spot.field.name == current)
                                .frame(width: max(2, rect[2] * size.width), height: max(2, rect[3] * size.height))
                                .offset(x: rect[0] * size.width, y: rect[1] * size.height)
                                .accessibilityAction { act(.box(spot.field, spot.box)) }
                        }
                        ForEach(leaf.marks) { mark in
                            MarkPicture(mark: mark)
                                .frame(width: max(1, mark.w * size.width), height: max(1, mark.h * size.height))
                                .offset(x: mark.x * size.width, y: mark.y * size.height)
                                .accessibilityElement()
                                .accessibilityLabel(mark.label ?? "Signature")
                                .accessibilityAddTraits(.isButton)
                                .accessibilityAction { act(.stamp(mark.id)) }
                        }
                    }
                    // The paper is white in a dark app too, so what's on it takes the light app's colors
                    .environment(\.colorScheme, .light)
                }
        }
    }

    /// A box on its page with its answer in it, in letters the size they'll be printed.
    struct BoxFace: View {
        var field: Field
        var box: Box
        var value: String
        /// How big a point on the paper is on the screen.
        var scale: Double
        /// The box's height on the paper, in points.
        var tall: Double
        var current = false

        private var isOn: Bool { !value.isEmpty && value == box.on }
        /// Round buttons share a name, so each says which answer it is, as in the list.
        private var name: String {
            guard field.kind == "radio", let index = field.boxes.firstIndex(of: box) else { return field.label }
            return "\(field.label): \(PdfTools.choiceName(box, at: index))"
        }

        var body: some View {
            face
                .accessibilityElement()
                .accessibilityLabel(field.required ? "\(name), needed" : name)
                .accessibilityValue(field.kind == "sign" ? "Sign here" : field.isTicked ? (isOn ? "Ticked" : "Not ticked")
                                    : value.isEmpty ? "Empty" : field.shown(value))
                .accessibilityAddTraits(.isButton)
                .accessibilityIdentifier("pdfSpot-\(field.name)")
        }

        @ViewBuilder private var face: some View {
            let edge = current ? Theme.shared.accent : field.required && value.isEmpty ? Theme.warn : Theme.shared.accent.opacity(0.35)
            let line: CGFloat = current ? 2 : 1
            if field.kind == "sign" {
                Text("Sign here").font(.custom("Helvetica", fixedSize: min(12, tall * 0.68) * scale)).foregroundStyle(Tone.soon.ink)
                    .lineLimit(1).minimumScaleFactor(0.4)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Tone.soon.back)
                    .overlay(Rectangle().strokeBorder(Tone.soon.ink.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
            } else if field.isTicked {
                let shape = RoundedRectangle(cornerRadius: field.kind == "radio" ? 100 : 1.5, style: .continuous)
                shape.fill(Color.white)
                    .overlay(shape.strokeBorder(edge, lineWidth: line))
                    .overlay {
                        if isOn {
                            Image(systemName: field.kind == "radio" ? "circle.fill" : "checkmark").resizable().scaledToFit()
                                .fontWeight(.bold)
                                .foregroundStyle(Theme.shared.accent)
                                .padding(tall * scale * (field.kind == "radio" ? 0.24 : 0.16))
                        }
                    }
            } else {
                // Three quarters of a line, and 12 points at most: how the NAS writes them in
                let points = field.multiline ? min(11, tall * 0.75) : min(12, tall * 0.68)
                Text(field.shown(value)).font(.custom("Helvetica", fixedSize: max(1, points * scale))).foregroundStyle(Color(hex: PdfTools.typeInk))
                    .lineLimit(field.multiline ? nil : 1).minimumScaleFactor(0.35)
                    .padding(.horizontal, 2 * scale)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: field.multiline ? .topLeading : .leading)
                    // Not see-through: the page's picture has the answer the PDF already holds
                    .background(Theme.shared.chip)
                    .clipped()
                    .overlay(Rectangle().strokeBorder(edge, lineWidth: line))
            }
        }
    }

    /// The part of a page around one box, big enough to read what's printed there. It glides from
    /// one box to the next.
    struct Closeup: View {
        var form: Form
        var read: Int
        var answers: Answers
        var field: Field
        var act: (Touch) -> Void
        /// How big a point on the paper is drawn: small print comes out the size of the app's own.
        @ScaledMetric(relativeTo: .footnote) private var scale = 1.35

        var body: some View {
            let page = field.boxes.first?.page ?? 0
            let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
            GeometryReader { room in
                let at = place(page, in: room.size)
                FormPage(form: form, page: page, read: read, answers: answers, current: field.name)
                    .frame(width: at.width, height: at.height)
                    .offset(x: at.minX, y: at.minY)
                    .animation(.snappy, value: field.name)
            }
            // Read on the window, not on the page: the page is bigger, and would take the taps meant
            // for what's under the window as well
            .pdfTaps { point, window in
                let at = place(page, in: window)
                let there = CGPoint(x: point.x - at.minX, y: point.y - at.minY)
                if let touch = PdfTools.touch(there, in: at.size, spots: form.spots(on: page, answers), stamps: []) { act(touch) }
            }
            .background(Theme.field)
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.line))
            // The box and its answer are under it, for whoever can't see the page
            .accessibilityHidden(true)
        }

        private func place(_ page: Int, in room: CGSize) -> CGRect {
            let leaf = form.leaf(page, read: read)
            return PdfTools.closeup(of: field.rect, page: [leaf.w, leaf.h], scale: scale, in: room)
        }
    }

    /// How the answers go into the PDF: the web app's "Save the form".
    struct FormSaveSheet: View {
        var form: Form
        /// What the form asks for that's still empty, by name.
        var empty: [String]
        /// The copy's name, or nil for the PDF itself, and whether nobody may change the answers.
        var save: (_ name: String?, _ locked: Bool) -> Void
        @Environment(\.dismiss) private var dismiss
        @State private var copies: Bool
        @State private var name: String
        @State private var locked: Bool

        init(form: Form, empty: [String], signed: Bool, save: @escaping (_ name: String?, _ locked: Bool) -> Void) {
            self.form = form
            self.empty = empty
            self.save = save
            _copies = State(initialValue: !form.folder.isEmpty)
            _name = State(initialValue: PdfTools.stem(of: form.name) + " (filled in)")
            // A signed form is a finished one
            _locked = State(initialValue: signed && Self.canLock(form))
        }

        /// Locking closes every box of the form, those that aren't listed here as well: the NAS doesn't do it then.
        static func canLock(_ form: Form) -> Bool { form.more != true }

        private var trimmed: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

        var body: some View {
            NavigationStack {
                CardForm {
                    if !empty.isEmpty {
                        Text("Still empty, and the form asks for \(empty.count == 1 ? "it" : "them"): \(empty.prefix(5).joined(separator: ", "))\(empty.count > 5 ? " and \(empty.count - 5) more" : "").")
                            .font(.subheadline).foregroundStyle(Theme.warn)
                            .fixedSize(horizontal: false, vertical: true)
                            .listRowBackground(Color.clear)
                    }
                    Section {
                        if form.folder.isEmpty {
                            // The NAS makes no files at the top, and puts a copy nowhere but beside the form
                            Text("This fills in this PDF itself. The empty one stays under Earlier versions.")
                                .foregroundStyle(Theme.ink)
                        } else {
                            Picker("Save", selection: $copies) {
                                Text("Save a filled-in copy, and keep the empty form").tag(true)
                                Text("Fill in this PDF itself (the empty one stays under Earlier versions)").tag(false)
                            }
                            .pickerStyle(.inline)
                            .labelsHidden()
                            .accessibilityIdentifier("pdfFormSaveAs")
                        }
                    } footer: {
                        if form.folder.isEmpty { Text("To save a filled-in copy, move the form into a folder first: OneNAS can't put new files in its top folder.") }
                    }
                    if copies {
                        Section {
                            TextField("Name", text: $name)
                                .submitLabel(.done)
                                .onChange(of: name) { _, now in if now.count > 180 { name = String(now.prefix(180)) } }
                                .accessibilityIdentifier("pdfFormSaveName")
                        } header: {
                            Text("Name")
                        } footer: {
                            Text("In \(form.folder)")
                        }
                    }
                    if Self.canLock(form) {
                        Section {
                            Toggle("Lock the answers, so nobody can change them in the form", isOn: $locked)
                                .tint(Theme.shared.track)
                                .accessibilityIdentifier("pdfFormSaveLock")
                        }
                    } else {
                        Text("The answers can't be locked here: this form has more boxes than are shown, and locking would close those too.")
                            .font(.subheadline).foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .listRowBackground(Color.clear)
                    }
                }
                .navigationTitle("Save the form")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") {
                            save(copies ? trimmed : nil, locked)
                            dismiss()
                        }
                        .disabled(copies && trimmed.isEmpty)
                        .accessibilityIdentifier("pdfFormSaveGo")
                    }
                }
            }
        }
    }
}

private extension View {
    /// Reads a finger's tap on a page, with the size the page is shown at. The page itself takes no
    /// touches: one reader decides which box a tap was for.
    func pdfTaps(_ tap: @escaping (_ point: CGPoint, _ size: CGSize) -> Void) -> some View {
        allowsHitTesting(false).overlay {
            GeometryReader { room in
                Color.clear.contentShape(Rectangle()).onTapGesture { tap($0, room.size) }
            }
            .accessibilityHidden(true)
        }
    }
}
