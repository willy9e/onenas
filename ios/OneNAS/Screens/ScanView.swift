import PhotosUI
import QuickLook
import SwiftUI
import VisionKit

/// Scanning, with the camera or from photos, as on the web's Scan page: the pages are looked over, turned,
/// cut out again or left out, and go to the NAS together as one PDF.
struct ScanView: View {
    @Bindable var desk: ScanDesk
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// The camera is up.
    @State private var isTaking: Bool
    @State private var isPicking = false
    @State private var picked: [PhotosPickerItem] = []
    /// The photo picker has come up by itself, which it does once.
    @State private var hasAsked = false
    /// The page whose corners are being put right.
    @State private var cutting: ScanDraft.Page?
    @State private var isChoosing = false
    @State private var showsOptions = false
    @State private var isLeaving = false
    /// A page that's looked at up close.
    @State private var closeUp: URL?
    @State private var problem: String?
    @State private var room = CGSize.zero
    @FocusState private var isNaming: Bool

    init(desk: ScanDesk) {
        _desk = Bindable(desk)
        _isTaking = State(initialValue: desk.start == .camera)
    }

    /// This account wants its scans saved without looking them over. One that was kept for later is there to
    /// be looked over.
    private var savesAtOnce: Bool { desk.start != .pages && session.option("scan.multipage") == false }

    var body: some View {
        Group {
            if isTaking {
                DocumentScanner(done: taken).ignoresSafeArea()
            } else {
                NavigationStack {
                    content
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background {
                            // The keyboard takes room too. For that nothing is laid out anew under whoever is typing
                            Color.clear.onGeometryChange(for: CGSize.self) { $0.size } action: { room = $0 }.ignoresSafeArea(.keyboard)
                        }
                        .background(Theme.bg.ignoresSafeArea())
                        .navigationTitle("Scan")
                        .navigationBarTitleDisplayMode(.inline)
                        .toolbar { bars }
                        .navigationDestination(isPresented: $showsOptions) {
                            if let options = Options.section("scan") { OptionsPage(section: options) }
                        }
                }
                // Numbered as they're tapped: that's the order of the pages. iOS writes the numbers in white, so they
                // need a color that carries it. That tint isn't for the rest of the page.
                .background {
                    Color.clear
                        .photosPicker(isPresented: $isPicking, selection: $picked, maxSelectionCount: max(1, ScanDesk.most - desk.pages.count),
                                      selectionBehavior: .ordered, matching: .images, photoLibrary: .shared())
                        .tint(Theme.shared.underWhite)
                }
                .onChange(of: picked) { _, photos in
                    guard !photos.isEmpty else { return }
                    picked = []
                    take { try await desk.take(photos) }
                }
                .fullScreenCover(item: $cutting) { ScanCorners(desk: desk, page: $0) }
                .sheet(isPresented: $isChoosing) { FolderPicker(title: "Save in") { desk.place = .folder($0) } }
                .quickLookPreview($closeUp)
                .problem($problem)
                .task {
                    guard desk.start == .photos, !hasAsked else { return }
                    hasAsked = true
                    // Once this page has come to rest: nothing can be put over it on its way in
                    try? await Task.sleep(for: .milliseconds(600))
                    isPicking = true
                }
            }
        }
        .onAppear(perform: desk.open)
    }

    // ---------------------------------------------------------------- pages coming in

    private func taken(_ scan: Result<VNDocumentCameraScan, Error>?) {
        switch scan {
        case .success(let scan):
            take { try await desk.take(scan) }
        case .failure(let e):
            isTaking = false
            problem = "The document wasn't scanned: \(e.localizedDescription)"
        case nil:
            // With nothing scanned the camera goes as it is: there's no page to show behind it
            if desk.pages.isEmpty { close() } else { isTaking = false }
        }
    }

    private func take(_ work: @escaping @MainActor () async throws -> Void) {
        Task {
            // Together with the beginning of the work: before that there'd be nothing to show in the camera's place
            isTaking = false
            do {
                try await work()
                if savesAtOnce { try await save() }
            } catch {
                problem = error.localizedDescription
            }
        }
    }

    private func save() async throws {
        isNaming = false
        if try await desk.save() { dismiss() }
    }

    /// Nothing was scanned.
    private func close() {
        desk.leave()
        dismiss()
    }

    // ---------------------------------------------------------------- the page

    @ToolbarContentBuilder private var bars: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button("Cancel") { if desk.pages.isEmpty { close() } else { isLeaving = true } }
                // What the camera found is on its way to being kept, or all of it to the NAS
                .disabled(desk.isTaking || desk.isSaving)
                .accessibilityIdentifier("scanCancel")
                .confirmationDialog("This scan isn't saved yet", isPresented: $isLeaving, titleVisibility: .visible) {
                    Button("Keep for later", action: close)
                    Button("Delete the scan", role: .destructive) {
                        desk.throwAway()
                        dismiss()
                    }
                } message: {
                    Text("What you keep stays on this iPhone, and you can go on with it later.")
                }
        }
        ToolbarItem(placement: .confirmationAction) {
            Button(desk.isSaving ? "Saving…" : "Save PDF") {
                Task {
                    do { try await save() } catch { problem = error.localizedDescription }
                }
            }
            .disabled(desk.pages.isEmpty || desk.isBusy)
            .accessibilityIdentifier("scanSave")
        }
    }

    @ViewBuilder private var content: some View {
        if desk.isBusy, desk.pages.isEmpty || savesAtOnce {
            VStack(spacing: 12) {
                ProgressView()
                Text(underway).font(.subheadline).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .aloud(underway)
        } else if let page = desk.page {
            if room.width > room.height * 1.3 {
                HStack(spacing: 0) {
                    stage(page, height: room.height - 60).padding(.leading, 16).frame(width: room.width * 0.45)
                    CardForm { rows(page) }
                }
            } else {
                CardForm {
                    Section {
                        stage(page, height: min(560, max(240, room.height * 0.46)))
                            .listRowInsets(EdgeInsets())
                            .listRowBackground(Color.clear)
                    }
                    rows(page)
                }
                .scrollDismissesKeyboard(.interactively)
            }
        } else {
            ScrollView { empty.padding(.horizontal, 16) }
        }
    }

    private var underway: String {
        desk.isSaving ? "Saving…" : desk.isTaking ? "Reading the pages…" : desk.reading == 1 ? "Reading the photo…" : "Reading photos…"
    }

    private var empty: some View {
        EmptyNote(icon: "doc.viewfinder", title: "Nothing scanned yet",
                  text: "Lay the page on a darker surface, fill the screen with it, and take the photo straight on. OneNAS finds the edges and flattens it.") {
            Flow(spacing: 12) {
                if DocumentScanner.isAvailable {
                    Button("Take a photo") { isTaking = true }.buttonStyle(.primary)
                    Button("Choose photos") { isPicking = true }.buttonStyle(.quiet)
                } else {
                    Button("Choose photos") { isPicking = true }.buttonStyle(.primary)
                }
            }
        }
    }

    /// The page that's being looked at, as it will be in the PDF.
    private func stage(_ page: ScanDraft.Page, height: CGFloat) -> some View {
        let count = desk.pages.count
        return VStack(spacing: 8) {
            ScanSheet(desk: desk, page: page, look: desk.look, side: 1600)
                .id(page.id)
                .transition(.opacity)
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .contentShape(Rectangle())
                .onTapGesture { lookCloser(page) }
                // Beside the form's own scrolling, never in its place
                .simultaneousGesture(
                    DragGesture(minimumDistance: 24).onEnded { drag in
                        let across = drag.translation.width
                        if abs(across) > 50, abs(across) > abs(drag.translation.height) * 1.5 { go(across < 0 ? 1 : -1) }
                    }
                )
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Page \(desk.number) of \(count)")
                .accessibilityAddTraits([.isImage, .isButton])
                .accessibilityHint("Looks at it up close")
                .accessibilityAction { lookCloser(page) }
                .accessibilityAdjustableAction { go($0 == .increment ? 1 : -1) }
                .accessibilityIdentifier("scanPage")
            if count > 1 {
                Text("Page \(desk.number.formatted()) of \(count.formatted())").font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
            }
        }
    }

    private func go(_ by: Int) {
        let next = desk.number - 1 + by
        guard desk.pages.indices.contains(next) else { return }
        withAnimation(.easeOut(duration: 0.2)) { desk.show(desk.pages[next]) }
    }

    private func lookCloser(_ page: ScanDraft.Page) { Task { closeUp = await desk.closeUp(page) } }

    @ViewBuilder private func rows(_ page: ScanDraft.Page) -> some View {
        Section {
            VStack(alignment: .leading, spacing: 14) {
                if page.isLost {
                    Button { cutting = page } label: {
                        SoftNote(icon: "exclamationmark.triangle", warn: true, leads: true) { Text("Couldn't find the page's edges. Tap to drag the corners onto them.") }
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("scanLost")
                }
                tools(page)
                if desk.isBusy {
                    HStack(spacing: 10) {
                        ProgressView()
                        Text(underway).font(.footnote).foregroundStyle(Theme.muted)
                    }
                    .accessibilityElement(children: .combine)
                    .aloud(underway)
                }
                if desk.pages.count > 1 { strip }
            }
            .padding(.vertical, 4)
        }
        Section {
            named("Name") {
                TextField("Name", text: $desk.name, prompt: .standIn(desk.usualName))
                    .foregroundStyle(Theme.ink)
                    .submitLabel(.done)
                    .focused($isNaming)
                    .accessibilityLabel("Name")
                    .accessibilityIdentifier("scanName")
            }
            named("Look") {
                ChoiceMenu(name: "Look", now: desk.look.title) {
                    Picker("Look", selection: $desk.look) { ForEach(ScanLook.allCases) { Text($0.title).tag($0) } }
                }
                .accessibilityIdentifier("scanLook")
            }
            named("Save in") {
                ChoiceMenu(name: "Save in", now: desk.folder(desk.place)) {
                    Picker("Save in", selection: $desk.place) { ForEach(desk.places, id: \.self) { Text(desk.folder($0)).tag($0) } }
                    Button("Choose a folder…", systemImage: "folder") { isChoosing = true }
                }
                .accessibilityIdentifier("scanPlace")
            }
        } footer: {
            if desk.place == .inbox { Text("OneNAS will make it searchable and suggest where it goes.") }
        }
        Section {
            Button { showsOptions = true } label: { SettingsLabel(title: "More options…", icon: "slider.horizontal.3") }
                .accessibilityIdentifier("scanOptions")
        }
    }

    /// A row's name over what it's set to, as on the page of options.
    private func named(_ name: String, @ViewBuilder _ control: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(name).font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
            control()
        }
        .padding(.vertical, 2)
    }

    // ---------------------------------------------------------------- what's done to a page

    private func tools(_ page: ScanDraft.Page) -> some View {
        Flow {
            Button { desk.turn(page) } label: { Label("Turn", systemImage: "rotate.right") }
                .accessibilityIdentifier("scanTurn")
            if !page.isCutOut {
                Button { cutting = page } label: { Label("Edges", systemImage: "crop") }
                    .accessibilityLabel("Put the page's edges right")
                    .accessibilityIdentifier("scanEdges")
            }
            AskingButton(question: "Remove this page?", detail: page.isCutOut ? "It isn't kept anywhere else." : "The photo stays in your library.",
                         yes: "Remove page", role: .destructive) {
                withAnimation(.easeOut(duration: 0.2)) { desk.remove(page) }
            } label: {
                Label("Remove page", systemImage: "trash")
            }
            .accessibilityIdentifier("scanRemove")
            add
        }
        .buttonStyle(.quiet)
        .controlSize(.small)
        // The folder the pages are kept in goes with the last of them, and more are on their way into it
        .disabled(desk.isBusy)
    }

    @ViewBuilder private var add: some View {
        Group {
            if DocumentScanner.isAvailable {
                Menu {
                    Button("Take a photo", systemImage: "camera") { isTaking = true }
                    Button("Choose photos", systemImage: "photo.on.rectangle") { isPicking = true }
                } label: {
                    Label("Add a page", systemImage: "plus")
                }
                .menuStyle(.button)
            } else {
                Button { isPicking = true } label: { Label("Add a page", systemImage: "plus") }
            }
        }
        .disabled(desk.pages.count >= ScanDesk.most)
        .accessibilityIdentifier("scanAdd")
    }

    /// All the pages, small, to go to one.
    private var strip: some View {
        ScrollViewReader { row in
            Strip(bleed: 16) {
                ForEach(Array(desk.pages.enumerated()), id: \.element.id) { index, page in
                    let isOn = page.id == desk.page?.id
                    Button { withAnimation(.easeOut(duration: 0.2)) { desk.show(page) } } label: {
                        VStack(spacing: 4) {
                            ScanSheet(desk: desk, page: page, look: .color, side: ScanDesk.small)
                                .frame(width: 58, height: 74)
                                .padding(4)
                                .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).strokeBorder(isOn ? Theme.shared.accent : .clear, lineWidth: 2))
                            Text((index + 1).formatted()).font(.caption.weight(isOn ? .semibold : .regular)).foregroundStyle(isOn ? Theme.shared.accent : Theme.muted)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Page \(index + 1)")
                    .accessibilityAddTraits(isOn ? .isSelected : [])
                }
            }
            .onChange(of: desk.at) { _, now in if let now { withAnimation { row.scrollTo(now) } } }
        }
        .accessibilityIdentifier("scanStrip")
    }
}

/// A page as it will be in the PDF, as big as there's room for.
private struct ScanSheet: View {
    let desk: ScanDesk
    var page: ScanDraft.Page
    var look: ScanLook
    /// How sharp, in pixels along its longer side.
    var side: Int
    @State private var picture: UIImage?
    @State private var isMissing = false

    /// What it's drawn again for.
    private struct Wanted: Equatable {
        var page: ScanDraft.Page
        var look: ScanLook
    }

    var body: some View {
        ZStack {
            if let shown = picture ?? desk.glimpse(of: page) {
                let shape = RoundedRectangle(cornerRadius: 4, style: .continuous)
                Image(uiImage: shown).resizable().scaledToFit().clipShape(shape).overlay(shape.strokeBorder(Theme.line))
            } else if isMissing {
                Image(systemName: "photo").font(.title2).foregroundStyle(Theme.muted)
            } else {
                ProgressView()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: Wanted(page: page, look: look)) {
            let drawn = await desk.picture(of: page, look: look, side: side)
            guard !Task.isCancelled else { return }
            (picture, isMissing) = (drawn ?? picture, drawn == nil)
        }
    }
}

/// Where the paper lies in a photo, to be put right by hand: its four corners, each to drag onto the page's.
/// The photo is fitted to the screen and never scrolls, so a finger on a corner always moves that.
private struct ScanCorners: View {
    let desk: ScanDesk
    let page: ScanDraft.Page
    /// The corners as they were, on the photo turned as the page is, like all of them here.
    private let start: [CGPoint]
    @Environment(\.dismiss) private var dismiss
    @State private var corners: [CGPoint]
    @State private var isLost: Bool
    @State private var photo: UIImage?
    @State private var isMissing = false
    @State private var isLooking = false
    /// A corner as it was when a finger took hold of it, and where the finger went down. The next touch is
    /// told from this one by where it starts: one the system takes away never says that it ended.
    @State private var hold: (corner: Int, was: CGPoint, from: CGPoint)?
    /// Whether a finger is on one now. It goes back by itself however the touch ends.
    @GestureState private var isHeld = false
    @State private var asksCancel = false

    /// The room kept around the photo for a corner at its edge.
    private static let edge: CGFloat = 26

    init(desk: ScanDesk, page: ScanDraft.Page) {
        (self.desk, self.page) = (desk, page)
        start = page.corners.map { ScanPicture.turning($0, by: page.turned) }
        _corners = State(initialValue: start)
        _isLost = State(initialValue: page.isLost)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 10) {
                GeometryReader { box in face(in: box.size) }
                Text(isLost ? "Couldn't find the page's edges: drag the corners onto them." : "Drag the corners if they're not on the page's edges.")
                    .font(.footnote)
                    .foregroundStyle(isLost ? Theme.warn : Theme.muted)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                Flow {
                    Button { Task { await look() } } label: { Label(isLooking ? "Looking…" : "Find the edges", systemImage: "viewfinder") }
                        .disabled(isLooking)
                        .accessibilityIdentifier("scanFindEdges")
                    Button("Whole photo") { place(ScanPicture.whole) }
                        .accessibilityIdentifier("scanWhole")
                }
                .buttonStyle(.quiet)
                .controlSize(.small)
                .disabled(photo == nil)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Edges")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { if corners == start { dismiss() } else { asksCancel = true } }
                        .accessibilityIdentifier("scanEdgesCancel")
                        .confirmationDialog("Leave the page as it was?", isPresented: $asksCancel, titleVisibility: .visible) {
                            Button("Leave it as it was", role: .destructive) { dismiss() }
                        }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        desk.cut(page, corners.map { ScanPicture.turning($0, by: (360 - page.turned) % 360) })
                        dismiss()
                    }
                    .disabled(photo == nil)
                    .accessibilityIdentifier("scanEdgesDone")
                }
            }
            .task {
                photo = await desk.photo(of: page, side: 2000)
                isMissing = photo == nil
            }
        }
    }

    /// Puts all four somewhere else, given as they are on the photo as it was taken.
    private func place(_ found: [CGPoint]) {
        withAnimation(.easeOut(duration: 0.2)) { corners = found.map { ScanPicture.turning($0, by: page.turned) } }
        isLost = false
    }

    private func look() async {
        isLooking = true
        defer { isLooking = false }
        if let found = await desk.edges(of: page) {
            place(found)
        } else {
            isLost = true
            AccessibilityNotification.Announcement("Couldn't find the page's edges").post()
        }
    }

    @ViewBuilder private func face(in room: CGSize) -> some View {
        if let photo {
            let scale = max(0.01, min((room.width - 2 * Self.edge) / photo.size.width, (room.height - 2 * Self.edge) / photo.size.height))
            let size = CGSize(width: photo.size.width * scale, height: photo.size.height * scale)
            ZStack(alignment: .topLeading) {
                Image(uiImage: photo).resizable().frame(width: size.width, height: size.height).accessibilityHidden(true)
                // What isn't the page is darker
                Paper(corners: corners, isAround: true).fill(.black.opacity(0.5), style: FillStyle(eoFill: true)).allowsHitTesting(false)
                Paper(corners: corners).stroke(.white, lineWidth: 4).allowsHitTesting(false)
                Paper(corners: corners).stroke(Theme.shared.accent, lineWidth: 2).allowsHitTesting(false)
                ForEach(0..<4, id: \.self) { corner($0, in: size) }
                if isHeld, let hold { loupe(on: corners[hold.corner], photo, size) }
            }
            .frame(width: size.width, height: size.height, alignment: .topLeading)
            // On a photo of paper, so in the light app's colors: a dark app's accent is too pale to see on white
            .environment(\.colorScheme, .light)
            .position(x: room.width / 2, y: room.height / 2)
        } else {
            Group {
                if isMissing { Text("Couldn't read that photo").font(.subheadline).foregroundStyle(Theme.muted) } else { ProgressView() }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private func corner(_ index: Int, in size: CGSize) -> some View {
        let place = corners[index], step = 0.02
        return Circle().fill(.white)
            .overlay(Circle().strokeBorder(Theme.shared.accent, lineWidth: 4))
            .frame(width: 24, height: 24)
            .frame(width: 52, height: 52)
            .contentShape(Rectangle())
            .gesture(
                // Measured on the screen, not on the corner, which moves under the finger
                DragGesture(minimumDistance: 0, coordinateSpace: .global)
                    .updating($isHeld) { _, isHeld, _ in isHeld = true }
                    .onChanged { drag in
                        if hold?.corner != index || hold?.from != drag.startLocation { hold = (index, corners[index], drag.startLocation) }
                        guard let was = hold?.was else { return }
                        move(index, to: CGPoint(x: was.x + drag.translation.width / size.width, y: was.y + drag.translation.height / size.height))
                    }
            )
            .accessibilityElement()
            .accessibilityLabel(Self.name(index, turned: page.turned))
            .accessibilityValue("\(Int((place.x * 100).rounded()))% across, \(Int((place.y * 100).rounded()))% down")
            // A finger's drags, for whoever can't make them
            .accessibilityAction(named: "Up") { move(index, to: CGPoint(x: place.x, y: place.y - step)) }
            .accessibilityAction(named: "Down") { move(index, to: CGPoint(x: place.x, y: place.y + step)) }
            .accessibilityAction(named: "Left") { move(index, to: CGPoint(x: place.x - step, y: place.y)) }
            .accessibilityAction(named: "Right") { move(index, to: CGPoint(x: place.x + step, y: place.y)) }
            .accessibilityIdentifier("scanCorner\(index)")
            .position(x: place.x * size.width, y: place.y * size.height)
    }

    private func move(_ corner: Int, to place: CGPoint) { corners = ScanPicture.moving(corner, of: corners, to: place) }

    /// Which corner it is on the photo as it's shown.
    private static func name(_ corner: Int, turned: Int) -> String {
        ["Top left corner", "Top right corner", "Bottom right corner", "Bottom left corner"][(corner + turned / 90) % 4]
    }

    /// What's under the finger, larger, in the upper corner that's farther from it.
    private func loupe(on place: CGPoint, _ photo: UIImage, _ size: CGSize) -> some View {
        let zoom = 2.5, wide = 116.0, isLeft = place.x > 0.5
        return Image(uiImage: photo).resizable()
            .frame(width: size.width * zoom, height: size.height * zoom)
            .offset(x: (0.5 - place.x) * size.width * zoom, y: (0.5 - place.y) * size.height * zoom)
            .frame(width: wide, height: wide)
            .background(.black)
            .clipShape(Circle())
            .overlay(Circle().strokeBorder(.white, lineWidth: 3))
            .overlay(Image(systemName: "plus").font(.title3.weight(.light)).foregroundStyle(Theme.shared.accent))
            .position(x: isLeft ? wide / 2 : size.width - wide / 2, y: wide / 2)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }

    /// The paper's outline, and with `isAround` the photo's own as well: between the two is what's cut away.
    private struct Paper: Shape {
        var corners: [CGPoint]
        var isAround = false

        var animatableData: AnimatablePair<AnimatablePair<CGPoint.AnimatableData, CGPoint.AnimatableData>, AnimatablePair<CGPoint.AnimatableData, CGPoint.AnimatableData>> {
            get { .init(.init(corners[0].animatableData, corners[1].animatableData), .init(corners[2].animatableData, corners[3].animatableData)) }
            set {
                corners[0].animatableData = newValue.first.first
                corners[1].animatableData = newValue.first.second
                corners[2].animatableData = newValue.second.first
                corners[3].animatableData = newValue.second.second
            }
        }

        func path(in box: CGRect) -> Path {
            var path = Path()
            if isAround { path.addRect(box) }
            path.addLines(corners.map { CGPoint(x: box.minX + $0.x * box.width, y: box.minY + $0.y * box.height) })
            path.closeSubpath()
            return path
        }
    }
}
