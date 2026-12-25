import SwiftUI

// What Edit pages, Fill in form and Rename are built from, on top of Pieces.swift: a page's picture
// turned the way it will be, the page up close to sign or black out, the signature pad, a person's
// own details, and the strip that says what the NAS just did. They share PdfTools' name so none
// can collide with another page's pieces.

// MARK: - Stamps

extension PdfTools {
    /// Ink on paper. A stamp is drawn into the document, on a white page, so these are the web
    /// app's own two inks and the same in a dark app as in a light one.
    static let penInk: UInt32 = 0x14213d
    static let typeInk: UInt32 = 0x101010

    @MainActor private static let pictures = NSCache<NSString, UIImage>()

    /// A stamp's picture, read once from its "data:image/png;base64,…" and kept while the app runs.
    @MainActor static func picture(_ image: String?) -> UIImage? {
        guard let image else { return nil }
        if let hit = pictures.object(forKey: image as NSString) { return hit }
        guard let comma = image.firstIndex(of: ","), let data = Data(base64Encoded: String(image[image.index(after: comma)...])),
              let made = UIImage(data: data) else { return nil }
        pictures.setObject(made, forKey: image as NSString)
        return made
    }

    /// How every stamp is drawn: on nothing, in plain 8-bit color, which is what the NAS reads.
    @MainActor private static func clear(scale: CGFloat) -> UIGraphicsImageRendererFormat {
        let format = UIGraphicsImageRendererFormat.preferred()
        format.scale = scale
        format.opaque = false
        format.preferredRange = .standard
        return format
    }

    private static func stamp(_ picture: UIImage) -> String? {
        picture.pngData().map { "data:image/png;base64," + $0.base64EncodedString() }
    }

    /// Words as a picture with a clear background, the way the web app draws them: Helvetica,
    /// `points` tall, four dots to the point. Its size is in points.
    @MainActor static func words(_ text: String, points: Double) -> (image: String, w: Double, h: Double)? {
        let font = UIFont(name: "Helvetica", size: points) ?? .systemFont(ofSize: points)
        let look: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: UIColor(hex: typeInk)]
        let line = text as NSString
        let w = ceil(line.size(withAttributes: look).width) + 4, h = ceil(points * 1.3)
        guard w > 4, h > 0 else { return nil }
        // Fewer dots for a long line in big letters: the NAS takes no picture past twenty million
        let scale = min(4, (4_000_000 / (w * h)).squareRoot())
        let picture = UIGraphicsImageRenderer(size: CGSize(width: w, height: h), format: clear(scale: scale)).image { _ in
            line.draw(at: CGPoint(x: 2, y: (h - font.lineHeight) / 2), withAttributes: look)
        }
        return stamp(picture).map { ($0, w, h) }
    }

    /// The parts of these strokes that lie on a pad of this size. A finger that runs off it is still
    /// followed, and ink nobody saw would go on the page and make the rest of the name small.
    static func onPad(_ strokes: [[CGPoint]], _ size: CGSize) -> [[CGPoint]] {
        /// The part of one line between two points, from where it comes onto the pad to where it leaves it.
        func cut(_ a: CGPoint, _ b: CGPoint) -> (CGPoint, CGPoint)? {
            var from: CGFloat = 0, to: CGFloat = 1
            for (start, way, most) in [(a.x, b.x - a.x, size.width), (a.y, b.y - a.y, size.height)] {
                if way == 0 {
                    guard start >= 0, start <= most else { return nil }
                } else {
                    let one = -start / way, other = (most - start) / way
                    from = max(from, min(one, other))
                    to = min(to, max(one, other))
                }
            }
            guard from <= to else { return nil }
            func at(_ part: CGFloat) -> CGPoint { part == 1 ? b : CGPoint(x: a.x + (b.x - a.x) * part, y: a.y + (b.y - a.y) * part) }
            return (at(from), at(to))
        }
        var all: [[CGPoint]] = []
        for stroke in strokes {
            guard let first = stroke.first else { continue }
            var part: [CGPoint] = []
            // A dot is a line from a point to itself
            for (a, b) in zip(stroke, stroke.count == 1 ? [first] : Array(stroke.dropFirst())) {
                guard let (from, to) = cut(a, b) else { continue }
                if part.last != from {
                    if !part.isEmpty { all.append(part) }
                    part = [from]
                }
                if to != from { part.append(to) }
            }
            if !part.isEmpty { all.append(part) }
        }
        return all
    }

    /// A signature as a picture with a clear background, cut to what was drawn with a little room
    /// around it. `ratio` is its width over its height.
    @MainActor static func signature(_ strokes: [[CGPoint]], line: CGFloat) -> (image: String, ratio: Double)? {
        let points = strokes.flatMap { $0 }
        guard let left = points.map(\.x).min(), let right = points.map(\.x).max(),
              let top = points.map(\.y).min(), let bottom = points.map(\.y).max() else { return nil }
        let room = line / 2 + 3
        let box = CGRect(x: left - room, y: top - room, width: right - left + 2 * room, height: bottom - top + 2 * room)
        // The pad is some 350 points across where the web's is 1040 dots: three dots to the point
        let picture = UIGraphicsImageRenderer(size: box.size, format: clear(scale: 3)).image { context in
            let pen = context.cgContext
            pen.translateBy(x: -box.minX, y: -box.minY)
            pen.setStrokeColor(UIColor(hex: penInk).cgColor)
            pen.setLineWidth(line)
            pen.setLineCap(.round)
            pen.setLineJoin(.round)
            for stroke in strokes {
                guard let first = stroke.first else { continue }
                pen.move(to: first)
                // A tap is a dot
                if stroke.count == 1 { pen.addLine(to: first) }
                for point in stroke.dropFirst() { pen.addLine(to: point) }
            }
            pen.strokePath()
        }
        return stamp(picture).map { ($0, box.width / box.height) }
    }

    /// This account on this NAS: what a person's own things are kept under on this iPhone, so
    /// whoever signs in next isn't shown somebody else's.
    @MainActor static func account(_ session: Session) -> String {
        "\(session.client.map { session.nasID(for: $0.base) } ?? "").\(session.config.map { whose($0.me) } ?? "")"
    }

    /// The NAS calls its owner "Owner", and lets an account have that name as well.
    static func whose(_ me: Me) -> String { me.owner ? me.name : "account " + me.name }

    /// What a remembered signature is kept under.
    @MainActor static func signatureKey(_ session: Session) -> String { "pdf.signature." + account(session) }
}

// MARK: - A page's picture

extension PdfTools {
    /// A page on its white paper, turned the way it will be, with what's been laid on it. Paper is
    /// white in a dark app too, so what's drawn on it takes the light app's colors.
    struct Face: View {
        /// How many dots across a page among others is asked for, and one that fills the screen.
        static let small = 400, sharp = 1400

        /// How it stands with a page's picture: on its way, there to be seen, or not to be had.
        enum Sight {
            case coming, here, missed
        }

        @Environment(Session.self) private var session
        var leaf: Leaf
        /// How many dots across to ask the NAS for.
        var width: Int
        var showsMarks = true
        /// Boxes to tint on the page, in fractions of it: a form's own, on a small picture of it.
        var tinted: [[Double]] = []
        /// Another number asks once more for a picture that couldn't be had.
        var again = 0
        /// Told whether there's a page to be seen. Whoever asks says it itself when there isn't.
        var sight: Binding<Sight>?
        /// The picture, with the address it came from: a page that was read again has another one.
        @State private var got: (url: URL, picture: UIImage)?
        @State private var missed = false
        /// How often the NAS came back with the picture still to be had.
        @State private var tries = 0

        var body: some View {
            let shown = leaf.shown
            let url = session.client?.pdfPictureURL(leaf, width: width)
            let picture = picture(url)
            Color.white
                .aspectRatio(max(shown.w, 1) / max(shown.h, 1), contentMode: .fit)
                .overlay {
                    GeometryReader { box in
                        let side = leaf.turn % 180 != 0
                        Group {
                            if let picture {
                                Image(uiImage: picture).resizable()
                            } else if missed, sight == nil {
                                // Only a page the NAS couldn't draw says so. The paper of one that's on its way is bare.
                                Image(systemName: "exclamationmark.triangle").font(.title3).foregroundStyle(Color.black.opacity(0.35))
                            }
                        }
                        // The picture comes unturned: it's given its own shape and turned inside the page's
                        .frame(width: side ? box.size.height : box.size.width, height: side ? box.size.width : box.size.height)
                        .rotationEffect(.degrees(Double(leaf.turn)))
                        .position(x: box.size.width / 2, y: box.size.height / 2)
                        ForEach(Array(tinted.enumerated()), id: \.offset) { _, rect in
                            if rect.count == 4 {
                                Theme.shared.accent.opacity(0.35)
                                    .frame(width: max(2, rect[2] * box.size.width), height: max(2, rect[3] * box.size.height))
                                    .offset(x: rect[0] * box.size.width, y: rect[1] * box.size.height)
                            }
                        }
                        if showsMarks {
                            ForEach(PdfTools.laid(leaf.marks)) { mark in
                                MarkPicture(mark: mark)
                                    .frame(width: max(1, mark.w * box.size.width), height: max(1, mark.h * box.size.height))
                                    .offset(x: mark.x * box.size.width, y: mark.y * box.size.height)
                            }
                        }
                    }
                }
                .overlay(Rectangle().strokeBorder(Theme.line))
                .environment(\.colorScheme, .light)
                .accessibilityHidden(true)
                .task(id: "\(again) \(tries) \(url?.absoluteString ?? "")") { await fetch(url) }
                .onChange(of: session.away) { was, now in if was, !now, missed { tries += 1 } }
                .onChange(of: picture != nil ? Sight.here : missed ? .missed : .coming, initial: true) { _, now in sight?.wrappedValue = now }
        }

        /// What there is of the page by now: its picture, or the small one while the NAS draws that.
        private func picture(_ url: URL?) -> UIImage? {
            guard let url, let client = session.client else { return nil }
            if let got, got.url == url { return got.picture }
            return Pictures.shared.cached(url) ?? Pictures.shared.cached(client.pdfPictureURL(leaf, width: Self.small))
        }

        private func fetch(_ url: URL?) async {
            guard let url, let client = session.client, got?.url != url else { return }
            missed = false
            if Pictures.shared.cached(url) == nil {
                // The NAS draws one page at a time, so a page flicked past isn't asked for: the one stopped
                // at would have to wait for them all
                try? await Task.sleep(for: .milliseconds(120))
                guard !Task.isCancelled else { return }
            }
            for chance in 1...2 {
                let picture = await Pictures.shared.image(url, from: client, oneAtATime: true)
                guard !Task.isCancelled else { return }
                if let picture { return got = (url, picture) }
                // There's no knowing from that why there is none. A NAS that was only gone for a moment is
                // asked once more. Of one that's still gone the rest of the app hears: it's looked for then,
                // and this picture is asked for again when it's back.
                guard chance == 1, !session.away else { break }
                let isThere = (try? await Session.within(4) { try await client.health() }) != nil
                guard !Task.isCancelled, session.client === client else { return }
                guard isThere else {
                    session.wentQuiet()
                    break
                }
            }
            missed = true
        }
    }

    /// Marks in the order they come to lie on the page. The NAS blacks out first and stamps after,
    /// whichever was put there first: what's stamped where it's black is seen, on the page and here.
    static func laid(_ marks: [PageMark]) -> [PageMark] {
        marks.filter { $0.kind == .black } + marks.filter { $0.kind != .black }
    }

    /// A mark as it will be on the page: a black box, or a stamp's picture.
    struct MarkPicture: View {
        var mark: PageMark

        var body: some View {
            if mark.kind == .black {
                Color.black
            } else if let picture = PdfTools.picture(mark.image) {
                Image(uiImage: picture).resizable()
            } else {
                Color.clear
            }
        }
    }
}

// MARK: - A page up close

extension PdfTools {
    /// A tool that stays on while it's in use, as Black out does: the quiet button, filled with
    /// the accent while it's on.
    struct ToolLook: ButtonStyle {
        var on = false
        @Environment(\.isEnabled) private var enabled
        /// The same height for all of them: some icons are taller than the words beside them.
        @ScaledMetric(relativeTo: .subheadline) private var height = 37.0

        func makeBody(configuration: Configuration) -> some View {
            let theme = Theme.shared
            let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
            configuration.label
                .font(.subheadline.weight(.medium))
                .padding(.horizontal, 14)
                .padding(.vertical, 7)
                .frame(minHeight: height)
                .foregroundStyle(on ? theme.accentInk : Theme.ink)
                .background(on ? theme.accent : Theme.card, in: shape)
                .overlay(shape.strokeBorder(on ? theme.accent : Theme.line))
                .contentShape(Rectangle())
                .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.45)
        }
    }

    /// One page up close, to sign it, type on it or black something out: the web app's "Page 3"
    /// box. It works on a copy, which `done` is handed when the person is finished and Cancel drops.
    /// The page is fitted to the screen and never scrolls, so a finger on it always moves a mark or
    /// draws one.
    struct PageEditor: View {
        /// What can be done to the page. Edit pages offers all of it; a form takes only stamps.
        enum Tool: Hashable, Sendable {
            case type, date, sign, black, turn
        }

        var title: String
        var tools: [Tool]
        /// What a signature is remembered under.
        var keep: String
        /// The person's own details, a tap away when typing.
        var details: Details?
        var done: (Leaf) -> Void
        /// The page as it was opened.
        private let start: Leaf
        @Environment(\.dismiss) private var dismiss
        @State private var leaf: Leaf
        @State private var picked: UUID?
        @State private var blacking = false
        /// A mark as it was when a finger took hold of it, to move or stretch it from there, and
        /// where the finger went down. The next touch is told from this one by where it starts: one
        /// the system takes away (for Control Center, say) never says that it ended.
        @State private var hold: (mark: PageMark, from: CGPoint)?
        /// The black box being drawn, where the finger went down, and how big the page is shown.
        @State private var box: (id: UUID, from: CGPoint, on: CGSize)?
        /// Whether a finger is drawing one now. It goes back by itself however the touch ends.
        @GestureState private var drawing = false
        @State private var typing = false
        @State private var signing = false
        @State private var asksTurn = false
        @State private var asksCancel = false
        @State private var points = 14.0
        @State private var room = CGSize.zero
        /// Where the fold runs, while the iPhone is held half open.
        @State private var fold: ClosedRange<CGFloat>?
        /// Whether the page can be seen. Until it can, nothing is put on it or moved about on it.
        @State private var sight = Face.Sight.coming
        /// How often its picture was asked for again.
        @State private var again = 0

        /// The room kept around the page for the cross and the corner of a mark at its edge.
        private static let edge: CGFloat = 22

        /// `picked` is the mark it's opened for, which starts with its cross and its corner showing.
        init(leaf: Leaf, title: String, tools: [Tool] = [.type, .date, .sign, .black, .turn], keep: String, details: Details? = nil,
             picked: UUID? = nil, done: @escaping (Leaf) -> Void) {
            _leaf = State(initialValue: leaf)
            _picked = State(initialValue: picked)
            start = leaf
            self.title = title
            self.tools = tools
            self.keep = keep
            self.details = details
            self.done = done
        }

        var body: some View {
            NavigationStack {
                // On its side the tools go beside the page, which then has the screen's whole height
                let wide = room.width > room.height * 1.3
                let layout = wide ? AnyLayout(HStackLayout(alignment: .top, spacing: 16)) : AnyLayout(VStackLayout(spacing: 8))
                layout {
                    // With very large type the tools scroll in their half, and the page keeps its own
                    ViewThatFits(in: .vertical) {
                        palette
                        ScrollView { palette }
                    }
                    .frame(maxWidth: wide ? 250 : .infinity, alignment: .leading)
                    // Held half open, the tools have the half before the fold and the page the one after it
                    .frame(width: wide ? fold.map { max(0, $0.upperBound - 32) } : nil, alignment: .leading)
                    // Asked by the tools together: they're drawn twice over to see which way fits
                    .confirmationDialog("Turn the page?", isPresented: $asksTurn, titleVisibility: .visible) {
                        Button("Turn", role: .destructive, action: turn)
                    } message: {
                        Text("What you added to it comes off.")
                    }
                    GeometryReader { box in face(in: box.size) }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
                .onGeometryChange(for: CGSize.self) { $0.size } action: { room = $0 }
                .onGeometryChange(for: ClosedRange<CGFloat>?.self) { $0.fold } action: { fold = $0 }
                .background(Theme.bg.ignoresSafeArea())
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Cancel") { if leaf == start { dismiss() } else { asksCancel = true } }
                            .accessibilityIdentifier("pdfPageCancel")
                            .confirmationDialog("Leave the page as it was?", isPresented: $asksCancel, titleVisibility: .visible) {
                                Button("Leave it as it was", role: .destructive) { dismiss() }
                            } message: {
                                Text("What you just did to it is undone.")
                            }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") {
                            done(leaf)
                            dismiss()
                        }
                        .accessibilityIdentifier("pdfPageDone")
                    }
                }
                .onChange(of: drawing) { _, now in if !now { settle() } }
                .whenBack { again += 1 }
                .sheet(isPresented: $typing) {
                    TypeSheet(points: points, details: details) { text, size in
                        points = size
                        write(text)
                    }
                }
                .fullScreenCover(isPresented: $signing) {
                    SignaturePad(keep: keep) { image, ratio in stamp(image, ratio: ratio, width: 0.28, label: "Signature") }
                }
            }
        }

        private var palette: some View {
            VStack(alignment: .leading, spacing: 8) {
                Flow { buttons }.disabled(sight != .here)
                Text(hint).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }

        private var hint: String {
            blacking
                ? "Drag over what should go. Tap a box to change it. When you save, this page becomes a picture, so what's underneath is really gone (and its text can't be searched)."
                : "Drag what you add to move it, or its corner to resize it. Tap × to take it off."
        }

        @ViewBuilder private var buttons: some View {
            if tools.contains(.type) {
                Button { typing = true } label: { Label("Type", systemImage: "textformat") }
                    .buttonStyle(ToolLook()).accessibilityIdentifier("pdfPageType")
            }
            if tools.contains(.date) {
                Button("Today's date") { write(PdfTools.today()) }
                    .buttonStyle(ToolLook()).accessibilityIdentifier("pdfPageDate")
            }
            if tools.contains(.sign) {
                Button { signing = true } label: { Label("Sign", systemImage: "signature") }
                    .buttonStyle(ToolLook()).accessibilityIdentifier("pdfPageSign")
            }
            if tools.contains(.black) {
                Button("Black out") {
                    blacking.toggle()
                    picked = nil
                }
                .buttonStyle(ToolLook(on: blacking))
                .accessibilityAddTraits(blacking ? .isSelected : [])
                .accessibilityIdentifier("pdfPageBlackOut")
            }
            if tools.contains(.turn) {
                Button {
                    if leaf.marks.isEmpty { turn() } else { asksTurn = true }
                } label: {
                    Label("Turn", systemImage: "rotate.right")
                }
                .buttonStyle(ToolLook()).accessibilityIdentifier("pdfPageTurn")
            }
        }

        /// The page as big as the room allows, with its marks as things to take hold of.
        @ViewBuilder private func face(in room: CGSize) -> some View {
            let shown = leaf.shown
            let scale = max(0.01, min((room.width - 2 * Self.edge) / max(shown.w, 1), (room.height - 2 * Self.edge) / max(shown.h, 1)))
            let size = CGSize(width: shown.w * scale, height: shown.h * scale)
            ZStack(alignment: .topLeading) {
                Face(leaf: leaf, width: Face.sharp, showsMarks: false, again: again, sight: $sight)
                    .frame(width: size.width, height: size.height)
                    .contentShape(Rectangle())
                    .onTapGesture { picked = nil }
                ForEach(PdfTools.laid(leaf.marks)) { mark in live(mark, in: size).accessibilityHidden(sight != .here) }
                if blacking {
                    // Over the marks: a finger is wider than a line of print, and one that means the next line
                    // mustn't take hold of the box over this one and pull it off what it covers
                    Color.clear
                        .frame(width: size.width, height: size.height)
                        .contentShape(Rectangle())
                        .gesture(draw(in: size))
                }
                if sight != .here {
                    unseen.frame(width: size.width, height: size.height)
                } else if !drawing, let mark = leaf.marks.first(where: { $0.id == picked }) {
                    handles(mark, in: size)
                }
            }
            .frame(width: size.width, height: size.height, alignment: .topLeading)
            // On paper, so in the light app's colors: a dark app's accent is too pale to see on white
            .environment(\.colorScheme, .light)
            .position(x: room.width / 2, y: room.height / 2)
        }

        /// In the page's place until it can be seen: that it's on its way, or that it couldn't be had.
        private var unseen: some View {
            VStack(spacing: 12) {
                if sight == .missed {
                    Text("This page couldn't be loaded").font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.center)
                    Button("Try again") { again += 1 }.buttonStyle(.quiet).accessibilityIdentifier("pdfPageAgain")
                } else {
                    ProgressView()
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.white)
            .overlay(Rectangle().strokeBorder(Theme.line))
        }

        /// A mark on the page, to drag about. Its edge is dashed, as the web app's, so it can be
        /// told from what the page already had.
        private func live(_ mark: PageMark, in size: CGSize) -> some View {
            let w = max(1, mark.w * size.width), h = max(1, mark.h * size.height)
            // A line of typed words is too thin to take hold of: the room around it counts as it
            let grow = max(0, (32 - min(w, h)) / 2)
            return MarkPicture(mark: mark)
                .frame(width: w, height: h)
                .overlay(Rectangle().strokeBorder(Theme.shared.accent, style: StrokeStyle(lineWidth: mark.id == picked ? 2 : 1, dash: [4, 3])))
                .padding(grow)
                .contentShape(Rectangle())
                .offset(x: mark.x * size.width - grow, y: mark.y * size.height - grow)
                .gesture(
                    // Measured on the screen, not on the mark, which moves under the finger
                    DragGesture(minimumDistance: 0, coordinateSpace: .global)
                        .onChanged { drag in
                            let was = held(mark, by: drag)
                            picked = mark.id
                            change(mark.id) {
                                $0.x = min(max(0, was.x + drag.translation.width / size.width), max(0, 1 - was.w))
                                $0.y = min(max(0, was.y + drag.translation.height / size.height), max(0, 1 - was.h))
                            }
                        }
                        .onEnded { _ in hold = nil }
                )
                .accessibilityElement()
                .accessibilityLabel(mark.kind == .black ? "Blacked out" : (mark.label ?? "Stamp"))
                .accessibilityAddTraits(mark.id == picked ? .isSelected : [])
                // A finger's drags, for whoever can't make them
                .accessibilityAction { picked = mark.id }
                .accessibilityAction(named: "Take it off") { takeOff(mark.id) }
                .accessibilityAction(named: "Up") { nudge(mark.id, x: 0, y: -0.02) }
                .accessibilityAction(named: "Down") { nudge(mark.id, x: 0, y: 0.02) }
                .accessibilityAction(named: "Left") { nudge(mark.id, x: -0.02, y: 0) }
                .accessibilityAction(named: "Right") { nudge(mark.id, x: 0.02, y: 0) }
        }

        /// The mark as it was when this touch took hold of it.
        private func held(_ mark: PageMark, by drag: DragGesture.Value) -> PageMark {
            if let hold, hold.mark.id == mark.id, hold.from == drag.startLocation { return hold.mark }
            hold = (mark, drag.startLocation)
            return mark
        }

        private func takeOff(_ id: UUID) {
            leaf.marks.removeAll { $0.id == id }
            picked = nil
        }

        private func nudge(_ id: UUID, x: Double, y: Double) {
            change(id) {
                $0.x = min(max(0, $0.x + x), max(0, 1 - $0.w))
                $0.y = min(max(0, $0.y + y), max(0, 1 - $0.h))
            }
        }

        /// The cross that takes the chosen mark off, and the corner that resizes it. They sit
        /// outside the mark's own corners, so they can be hit however small the mark is, and what
        /// there is to hit around them reaches away from it: the mark is under a finger already.
        @ViewBuilder private func handles(_ mark: PageMark, in size: CGSize) -> some View {
            let theme = Theme.shared
            let right = (mark.x + mark.w) * size.width, top = mark.y * size.height, bottom = (mark.y + mark.h) * size.height
            Button {
                takeOff(mark.id)
            } label: {
                Image(systemName: "xmark").font(.caption2.weight(.bold)).foregroundStyle(theme.accentInk)
                    .frame(width: 20, height: 20)
                    .background(theme.accent, in: Circle())
                    .padding(6)
                    .frame(width: 44, height: 44, alignment: .bottomLeading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Take it off")
            .accessibilityIdentifier("pdfPageTakeOff")
            .position(x: right + 18, y: top - 18)
            RoundedRectangle(cornerRadius: 3, style: .continuous).fill(theme.accent)
                .frame(width: 14, height: 14)
                .padding(9)
                .frame(width: 44, height: 44, alignment: .topLeading)
                .contentShape(Rectangle())
                .gesture(
                    DragGesture(minimumDistance: 0, coordinateSpace: .global)
                        .onChanged { drag in
                            let was = held(mark, by: drag)
                            change(mark.id) {
                                var w = min(max(0.01, was.w + drag.translation.width / size.width), max(0.01, 1 - was.x))
                                if was.image != nil, was.w > 0, was.h > 0 {
                                    // A picture keeps its shape, so it stops growing where it would leave the page
                                    w = min(w, (1 - was.y) * was.w / was.h)
                                    $0.h = w * was.h / was.w
                                } else {
                                    $0.h = min(max(0.005, was.h + drag.translation.height / size.height), max(0.005, 1 - was.y))
                                }
                                $0.w = w
                            }
                        }
                        .onEnded { _ in hold = nil }
                )
                .accessibilityElement()
                .accessibilityLabel("Resize")
                .accessibilityIdentifier("pdfPageResize")
                .position(x: right + 18, y: bottom + 18)
        }

        /// A finger dragged over the page while Black out is on draws a box from where it went down.
        private func draw(in size: CGSize) -> some Gesture {
            DragGesture(minimumDistance: 0)
                .updating($drawing) { _, on, _ in on = true }
                .onChanged { drag in
                    func part(_ point: CGPoint) -> (x: Double, y: Double) {
                        (min(max(0, point.x / size.width), 1), min(max(0, point.y / size.height), 1))
                    }
                    let from = part(drag.startLocation), to = part(drag.location)
                    let x = min(from.x, to.x), y = min(from.y, to.y), w = abs(from.x - to.x), h = abs(from.y - to.y)
                    if let box, box.from == drag.startLocation {
                        change(box.id) {
                            $0.x = x
                            $0.y = y
                            $0.w = w
                            $0.h = h
                        }
                    } else {
                        let mark = PageMark(kind: .black, x: x, y: y, w: w, h: h)
                        box = (mark.id, drag.startLocation, size)
                        picked = nil
                        leaf.marks.append(mark)
                    }
                }
        }

        /// The finger that was drawing a black box has gone. A box it drew isn't chosen: its cross and
        /// its corner would lie on the next line, which is often what's blacked out next. A tap chooses
        /// the mark it was meant for.
        private func settle() {
            guard let box, let mark = leaf.marks.first(where: { $0.id == box.id }) else { return }
            self.box = nil
            let tapped = PdfTools.isTap(mark, on: box.on)
            guard tapped || mark.w < 0.004 || mark.h < 0.002 else { return }
            leaf.marks.removeAll { $0.id == box.id }
            if tapped { picked = PdfTools.mark(at: box.from, on: box.on, of: leaf.marks) }
        }

        private func change(_ id: UUID, _ edit: (inout PageMark) -> Void) {
            guard let index = leaf.marks.firstIndex(where: { $0.id == id }) else { return }
            edit(&leaf.marks[index])
        }

        /// A picture in the middle of the page, `width` of the page across, to be dragged to its place.
        private func stamp(_ image: String, ratio: Double, width: Double, label: String) {
            guard ratio > 0 else { return }
            let shown = leaf.shown
            let w = min(0.9, width), h = min(0.9, w * shown.w / max(shown.h, 1) / ratio)
            let mark = PageMark(kind: .stamp, x: 0.5 - w / 2, y: min(0.45, 1 - h), w: w, h: h, image: image, label: label)
            leaf.marks.append(mark)
            picked = mark.id
            blacking = false
        }

        private func write(_ text: String) {
            guard let made = PdfTools.words(text, points: points) else { return }
            stamp(made.image, ratio: made.w / made.h, width: made.w / max(leaf.shown.w, 1), label: text)
        }

        private func turn() {
            leaf.marks = []
            picked = nil
            leaf.turn = (leaf.turn + 90) % 360
        }
    }

    /// Whether the finger that drew this box on a page shown at this size only meant to tap: it slides
    /// a little then, too.
    static func isTap(_ box: PageMark, on size: CGSize) -> Bool {
        max(box.w * size.width, box.h * size.height) < 6
    }

    /// The mark a tap on a page shown at this size is for: the nearest within a fingertip, and the one on
    /// top where it's on several. A box over a line of print is thinner than a finger.
    static func mark(at point: CGPoint, on size: CGSize, of marks: [PageMark], reach: Double = 22) -> PageMark.ID? {
        var best: (id: PageMark.ID, far: Double)?
        for mark in laid(marks) {
            let far = hypot(max(mark.x * size.width - point.x, 0, point.x - (mark.x + mark.w) * size.width),
                            max(mark.y * size.height - point.y, 0, point.y - (mark.y + mark.h) * size.height))
            if far <= best?.far ?? reach { best = (mark.id, far) }
        }
        return best?.id
    }

    /// What to type on the page, and how big: the web app's "Type on the page".
    struct TypeSheet: View {
        var details: Details?
        var add: (_ text: String, _ points: Double) -> Void
        @Environment(\.dismiss) private var dismiss
        @State private var text = ""
        @State private var points: Double
        @FocusState private var typing: Bool

        init(points: Double, details: Details?, add: @escaping (_ text: String, _ points: Double) -> Void) {
            _points = State(initialValue: points)
            self.details = details
            self.add = add
        }

        var body: some View {
            NavigationStack {
                CardForm {
                    Section {
                        TextField("Text", text: $text)
                            .focused($typing)
                            .autocorrectionDisabled()
                            .onChange(of: text) { _, now in
                                if now.count > 300 { text = String(now.prefix(300)) }
                            }
                            .accessibilityIdentifier("pdfPageTypeText")
                        // Today's date at the least, and the person's own details once the NAS has them
                        DetailChips(details: details ?? Details()) { chip in
                            text = "\(text) \(chip)".trimmingCharacters(in: .whitespaces)
                        }
                        .padding(.vertical, 4)
                    }
                    Section {
                        Stepper("Size (points): \(Int(points))", value: $points, in: 6...72, step: 1)
                    }
                }
                .navigationTitle("Type on the page")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Add it") {
                            add(text.trimmingCharacters(in: .whitespaces), points)
                            dismiss()
                        }
                        .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty)
                        .accessibilityIdentifier("pdfPageTypeAdd")
                    }
                }
                .onAppear { typing = true }
            }
            .presentationDetents([.medium, .large])
        }
    }
}

// MARK: - Signing

extension PdfTools {
    /// Draw a signature with a finger: the web app's "Your signature". It fills the screen and
    /// nothing in it scrolls under the pad, so a stroke is never taken for a swipe.
    struct SignaturePad: View {
        /// What the signature is remembered under on this iPhone.
        var keep: String
        /// The signature as a picture, and its width over its height.
        var done: (_ image: String, _ ratio: Double) -> Void
        @Environment(\.dismiss) private var dismiss
        @State private var strokes: [[CGPoint]] = []
        /// Where the stroke being drawn began. A touch the system took away never says it ended, and
        /// the next one, which begins somewhere else, mustn't carry on from it with a line across.
        @State private var began: CGPoint?
        @State private var size = CGSize.zero
        @State private var remembers = false
        @State private var saved: String?
        @State private var asked = false

        /// As thick for the pad as the web app's pen is for its own.
        private var line: CGFloat { max(1.5, size.width * 7 / 1040) }

        var body: some View {
            NavigationStack {
                VStack(spacing: 14) {
                    // The pad first gets the room it wants
                    pad.padding(.horizontal, 16).layoutPriority(1)
                    // Only what's under the pad scrolls, when the type is large or the screen short
                    ScrollView {
                        VStack(alignment: .leading, spacing: 12) {
                            Toggle(isOn: $remembers) {
                                Text("Remember it on this iPhone (never sent anywhere except onto pages you sign)")
                                    .font(.footnote).foregroundStyle(Theme.ink)
                            }
                            .tint(Theme.shared.accent)
                            .accessibilityIdentifier("pdfSignRemember")
                            Flow {
                                if saved != nil {
                                    Button("Use my saved one", action: useSaved)
                                        .buttonStyle(.quiet).accessibilityIdentifier("pdfSignSaved")
                                }
                                Button("Clear") { strokes = [] }
                                    .buttonStyle(.quiet).disabled(strokes.isEmpty).accessibilityIdentifier("pdfSignClear")
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 16)
                    }
                }
                .padding(.top, 12)
                .frame(maxWidth: 592)
                .frame(maxWidth: .infinity)
                .background(Theme.bg.ignoresSafeArea())
                .navigationTitle("Your signature")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Cancel") { dismiss() }.accessibilityIdentifier("pdfSignCancel")
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Use it", action: use).disabled(strokes.isEmpty).accessibilityIdentifier("pdfSignUse")
                    }
                }
            }
            .onAppear {
                guard !asked else { return }
                asked = true
                saved = Keychain().get(keep)
                remembers = saved != nil
            }
        }

        private var pad: some View {
            // Read here: the drawing itself may be done off the main thread
            let strokes = strokes, line = line
            return Canvas { context, _ in
                var path = Path()
                for stroke in strokes {
                    guard let first = stroke.first else { continue }
                    path.move(to: first)
                    if stroke.count == 1 { path.addLine(to: first) }
                    for point in stroke.dropFirst() { path.addLine(to: point) }
                }
                context.stroke(path, with: .color(Color(hex: PdfTools.penInk)), style: StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round))
            }
            // Paper, in a dark app too: the ink is the color it will be on the page
            .background(Color.white)
            .overlay {
                if strokes.isEmpty {
                    Text("Draw your signature here").font(.footnote).foregroundStyle(Color.black.opacity(0.4)).allowsHitTesting(false)
                }
            }
            // No frame around this one: a finger is followed in the paper's own measures
            .aspectRatio(1040.0 / 360.0, contentMode: .fit)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Theme.line))
            .contentShape(Rectangle())
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { drag in
                        if began == drag.startLocation, !self.strokes.isEmpty {
                            self.strokes[self.strokes.count - 1].append(drag.location)
                        } else {
                            began = drag.startLocation
                            self.strokes.append([drag.startLocation])
                        }
                    }
                    .onEnded { _ in began = nil }
            )
            // Turning the iPhone resizes the pad: what's drawn is resized with it
            .onGeometryChange(for: CGSize.self) { $0.size } action: { was, now in
                if was.width > 0, now.width > 0, was.width != now.width {
                    let by = now.width / was.width
                    self.strokes = self.strokes.map { $0.map { CGPoint(x: $0.x * by, y: $0.y * by) } }
                }
                size = now
            }
            .accessibilityElement()
            .accessibilityLabel("Draw your signature here")
            .accessibilityValue(strokes.isEmpty ? "Empty" : "Signed")
            .accessibilityHint("Activate it, then draw with one finger")
            // With VoiceOver a finger explores the screen. On the pad it draws, once it's meant to.
            .accessibilityDirectTouch(options: .requiresActivation)
            .accessibilityIdentifier("pdfSignPad")
        }

        private func use() {
            guard let made = PdfTools.signature(PdfTools.onPad(strokes, size), line: line) else { return }
            // Switched off, the one remembered before is forgotten too, as on the web
            Keychain().set(remembers ? made.image : nil, for: keep)
            done(made.image, made.ratio)
            dismiss()
        }

        private func useSaved() {
            guard let saved, let picture = PdfTools.picture(saved), picture.size.height > 0 else { return }
            // Switched off: used this once more, then forgotten
            if !remembers { Keychain().set(nil, for: keep) }
            done(saved, picture.size.width / picture.size.height)
            dismiss()
        }
    }
}

// MARK: - A person's own details

extension PdfTools {
    /// A person's details as chips to tap, and today's date: the web app's tray.
    struct DetailChips: View {
        var details: Details
        /// All on one line that scrolls sideways, where there's only room for one: over the keyboard.
        var inLine = false
        /// Handed the words of the chip that was tapped.
        var tap: (String) -> Void

        var body: some View {
            if inLine {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) { chips }.padding(.horizontal, 16).padding(.vertical, 5)
                }
            } else {
                Flow(spacing: 8, lineSpacing: 8) { chips }
            }
        }

        private var chips: some View {
            ForEach(details.chips(today: PdfTools.today())) { chip in
                Button { tap(chip.text) } label: { SearchChip(text: chip.label) }
                    .buttonStyle(.plain)
                    .accessibilityHint(chip.text)
            }
        }
    }

    /// The person's own details, to change: the web app's "PDF forms: your details". There each
    /// box is kept as it's left; here they're kept together, with Save.
    struct AboutYou: View {
        /// Said above the boxes, when they were opened because something needs them.
        var why: String?
        var saved: (Details) -> Void
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var details = Details()
        @State private var filled = false
        @State private var working = false
        @State private var problem: String?

        var body: some View {
            NavigationStack {
                CardForm {
                    if let why { SettingsNote(text: why) }
                    Section {
                        line("Full name", $details.name, .name)
                    } footer: {
                        Text("Kept on the NAS for this account. “Use my details” puts them in the matching boxes of a form.")
                    }
                    Section {
                        line("Email", $details.email, .emailAddress, keys: .emailAddress)
                        line("Phone", $details.phone, .telephoneNumber, keys: .phonePad)
                    }
                    Section {
                        line("Street address", $details.street, .streetAddressLine1)
                        line("City", $details.city, .addressCity)
                        line("State (2 letters works best)", $details.state, .addressState)
                        line("ZIP code", $details.zip, .postalCode, keys: .numbersAndPunctuation)
                    }
                }
                .navigationTitle("Your details")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save", action: save).disabled(working).accessibilityIdentifier("pdfFormDetailsSave")
                    }
                }
                .problem($problem)
                .onAppear {
                    guard !filled else { return }
                    filled = true
                    details = Details(config: session.config)
                }
            }
            // A swipe down doesn't throw away what was typed
            .interactiveDismissDisabled(filled && details != Details(config: session.config))
        }

        private func line(_ label: String, _ text: Binding<String>, _ content: UITextContentType, keys: UIKeyboardType = .default) -> some View {
            LabeledContent(label) {
                TextField(label, text: text, prompt: Text(verbatim: ""))
                    .textContentType(content)
                    .keyboardType(keys)
                    .textInputAutocapitalization(keys == .emailAddress ? TextInputAutocapitalization.never : TextInputAutocapitalization.words)
                    .autocorrectionDisabled()
                    .multilineTextAlignment(.trailing)
            }
        }

        private func save() {
            working = true
            Task {
                var kept: Details?
                problem = await session.attempt { kept = try await $0.pdfSave(details: details) }
                // The rest of the app reads them with everything else about the account
                if kept != nil { await session.refreshConfig() }
                working = false
                if let kept {
                    saved(kept)
                    dismiss()
                }
            }
        }
    }
}

// MARK: - What a page says and asks

extension PdfTools {
    /// What the NAS just did, where the web app shows a toast: "Saved Taxes/2026 (edited).pdf",
    /// and where to go to see it.
    struct Said: Equatable {
        var words: String
        var to: Route?
        /// It's a no, not a yes: "Nothing filled in yet".
        var warn = false
    }

    /// What the NAS is doing to a PDF, in words, by what that PDF's unsaved work is kept under. A page
    /// that's left meanwhile, by a second tap on the tab's icon, and opened again shows it and waits for
    /// it too: the work it finds there is on its way already. Edit pages and Fill in form share a PDF's.
    @MainActor @Observable
    final class Busy {
        static let shared = Busy()
        private var all: [String: String] = [:]

        subscript(key: String) -> String? {
            get { all[key] }
            set { all[key] = newValue }
        }
    }

    /// A strip above the tab bar, drawn as the playing song's is: what can be done with the pages
    /// that are chosen, that the NAS is at work, what it just did. It's in sight however far the
    /// page behind it is scrolled.
    struct Foot<Content: View>: View {
        @ViewBuilder var content: Content

        var body: some View {
            content
                // It covers what's behind it, so its words stop growing where those of the bars do
                .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                .padding(.horizontal, 14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .footStrip()
        }
    }

    /// The strip while the NAS is at work: "Saving…".
    struct WorkingFoot: View {
        var words: String

        var body: some View {
            Foot {
                HStack(spacing: 12) {
                    ProgressView().controlSize(.small)
                    Text(words).font(.subheadline).foregroundStyle(Theme.ink)
                }
                .padding(.vertical, 13)
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// The strip that says what the NAS did. It stays until it's closed or something else is done:
    /// a toast that goes by itself takes the way to the new file with it.
    struct SaidFoot: View {
        @Binding var said: Said?

        var body: some View {
            if let now = said {
                Foot {
                    HStack(spacing: 4) {
                        if let to = now.to {
                            NavigationLink(value: to) { words(now, leads: true) }.buttonStyle(.plain)
                        } else {
                            words(now, leads: false)
                        }
                        Button { said = nil } label: {
                            Image(systemName: "xmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                                .frame(width: 44, height: 44).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .padding(.trailing, -12)
                        .accessibilityLabel("Close")
                    }
                    .frame(minHeight: 48)
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("pdfSaid")
                // Words that come up at the foot of the screen are said to whoever isn't looking there
                .onChange(of: now, initial: true) { AccessibilityNotification.Announcement(now.words).post() }
            }
        }

        private func words(_ now: Said, leads: Bool) -> some View {
            HStack(spacing: 10) {
                Image(systemName: now.warn ? "exclamationmark.circle" : "checkmark.circle")
                    .foregroundStyle(now.warn ? Theme.warn : Theme.shared.accent)
                    .accessibilityHidden(true)
                Text(now.words).font(.footnote).foregroundStyle(Theme.ink)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if leads { Chevron() }
            }
            .padding(.vertical, 10)
            .contentShape(Rectangle())
        }
    }
}

extension View {
    /// On a page with changes that haven't been saved: its way back asks first, and the swipe back
    /// is off. `words` say what would be lost, and `leave` is told when the answer is to lose it.
    func pdfAsksBeforeLeaving(_ unsaved: Bool, words: String, leave: @escaping () -> Void) -> some View {
        modifier(PdfLeaveGuard(unsaved: unsaved, words: words, leave: leave))
    }
}

private struct PdfLeaveGuard: ViewModifier {
    var unsaved: Bool
    var words: String
    var leave: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var asking = false

    func body(content: Content) -> some View {
        content
            .navigationBarBackButtonHidden(unsaved)
            .toolbar {
                if unsaved {
                    ToolbarItem(placement: .topBarLeading) {
                        Button { asking = true } label: { Label("Back", systemImage: "chevron.backward") }
                            // As the system's own arrow, which it stands in for
                            .tint(Theme.ink)
                            .accessibilityIdentifier("pdfLeave")
                            .confirmationDialog("Leave without saving?", isPresented: $asking, titleVisibility: .visible) {
                                Button("Leave", role: .destructive) {
                                    leave()
                                    dismiss()
                                }
                                Button("Stay", role: .cancel) {}
                            } message: {
                                Text(words)
                            }
                    }
                }
            }
    }
}
