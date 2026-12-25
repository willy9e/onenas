import SwiftUI

/// Photos that look alike without being the same file, as the web app's Similar photos: bursts,
/// retakes, an original and its edited copy. Each group is side by side with the sharpest marked.
/// Keep that one or another and the rest go to the Trash, or leave them all. For the owner and
/// editors.
struct SimilarPhotosView: View {
    @Environment(Session.self) private var session
    @State private var similar: Loaded<Found> = .waiting
    @State private var round = Round()
    /// The photo to keep, where it isn't the one OneNAS marked: by group.
    @State private var chosen: [Int: Int] = [:]
    /// Groups that are to stay as they are: out of the way until the page is pulled down.
    @State private var left: Set<Int> = []
    /// Groups on their way to the Trash.
    @State private var busy: Set<Int> = []
    /// Goes up as photos are set aside: what the NAS was asked before that is out of date.
    @State private var changes = 0
    /// The page's groups are all dealt with, and there are more to come.
    @State private var fetching = false
    @State private var looking: Looking?
    /// Sensitive photos that were opened: no longer blurred here, as in Photos.
    @State private var shown: Set<Int> = []
    /// The file whose own page the viewer left for.
    @State private var pushed: Item?
    /// Tells what was asked for here from what was on another page, see `Tidy.Underway`.
    @State private var page = UUID()
    @State private var said: Said?
    @State private var problem: String?

    /// What the NAS found.
    private struct Found {
        var groups: [SimilarSet]
        /// Of every group there is, not only the ones here.
        var total: Int
        /// Photos the NAS hasn't looked at yet.
        var stillChecking: Int
        /// Groups that aren't here: the NAS sends the ones that would free the most.
        var beyond: Int
        var veil: Tidy.Veil
    }

    /// The photo that's open in the viewer, and the group it's one of.
    private struct Looking: Identifiable {
        var group: SimilarSet
        var at: Int
        var veil: Tidy.Veil
        var id: Int { group.id }
    }

    /// What another page is at. These photos may be among its files: they wait till it's done.
    private var others: [Tidy.Underway.Work] { Tidy.Underway.shared.works(besides: page, on: session.client) }

    var body: some View {
        LoadedView(state: similar, retry: load) { found in
            let groups = found.groups.filter { !left.contains($0.id) }
            Upkeep.Scroll {
                Tidy.Waiting(works: others)
                if !groups.isEmpty {
                    top(found, total: found.total - (found.groups.count - groups.count))
                    // Wide enough for two photos side by side, and no wider than the narrowest screen has room for
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 280), spacing: 14, alignment: .top)], spacing: 14) {
                        ForEach(groups) { group in
                            SimilarSetCard(group: group, kept: kept(group), canEdit: session.canEdit, busy: busy.contains(group.id), waits: !others.isEmpty,
                                           veiled: { found.veil.covers($0, kind: "image") && !shown.contains($0) },
                                           look: { look(at: $0, of: group, veil: found.veil) },
                                           pick: { chosen[group.id] = $0 },
                                           keep: { keep(group) },
                                           leave: { leave(group) })
                        }
                    }
                    if found.beyond > 0 {
                        Tidy.Rest(text: "These would free the most. \(found.beyond.formatted()) more \(found.beyond == 1 ? "shows" : "show") once these are sorted out.")
                    }
                } else if fetching {
                    ProgressView().frame(maxWidth: .infinity).padding(.vertical, 60)
                } else if found.beyond > 0 {
                    // The next ones are asked for as the last one here is dealt with: that didn't work
                    Tidy.Further(title: Upkeep.count(found.beyond, "more group", "more groups"), icon: "square.on.square",
                                 text: found.beyond == 1 ? "It couldn't be read." : "They couldn't be read.") { Task { await next() } }
                } else {
                    nothing(found)
                }
            }
            .pulledDown {
                left = []
                await load()
            }
        }
        .navigationTitle("Similar photos")
        .navigationBarTitleDisplayMode(.inline)
        .tidyOptions("similarOptions")
        .fullScreenCover(item: $looking) { now in
            SimilarViewer(group: now.group, at: now.at, canEdit: session.canEdit, veil: now.veil,
                          kept: Binding(get: { kept(now.group) }, set: { chosen[now.group.id] = $0 }), shown: $shown,
                          open: { file in
                              looking = nil
                              pushed = file
                          })
        }
        .coveredWhenPutAway(!shown.isEmpty)
        .opens($pushed) { Route.item($0) }
        .said($said)
        .problem($problem)
        .sharesTidying(page, problem: $problem, load: load)
        // Asked again when an option changes: how alike is alike, and which folders count
        .task(id: Tidy.Choices(session.config)) { await load() }
    }

    // ---------------------------------------------------------------- the top

    /// How many groups there are, how many photos the NAS has yet to look at, and what keeping one does.
    private func top(_ found: Found, total: Int) -> some View {
        let yet = looks(found).map { " · still looking at \($0)" } ?? ""
        return Tidy.Top(value: total.formatted(),
                        words: (total == 1 ? "group of similar photos" : "groups of similar photos") + yet,
                        note: "Bursts and near-copies (not just identical files). The sharpest is marked; keeping it moves the others to the Trash, where you can put them back. Nothing happens unless you choose."
                            + (session.config?.immich == true ? " Immich drops moved photos on its next scan." : ""))
            .accessibilityIdentifier("similarTotal")
    }

    /// "26 photos", while there are some the NAS hasn't got to.
    private func looks(_ found: Found) -> String? {
        found.stillChecking > 0 ? Upkeep.count(found.stillChecking, "photo", "photos") : nil
    }

    /// Opens a photo larger, a sensitive one unblurred: that's what tapping it asked for.
    private func look(at photo: Int, of group: SimilarSet, veil: Tidy.Veil) {
        if veil.covers(photo, kind: "image") { shown.insert(photo) }
        looking = Looking(group: group, at: photo, veil: veil)
    }

    private func nothing(_ found: Found) -> some View {
        Group {
            if !found.groups.isEmpty {
                EmptyNote(icon: "checkmark.circle", title: "That's all of them", text: "Pull down to see the ones you left again.")
            } else if let looks = looks(found) {
                EmptyNote(icon: "square.on.square", title: "Still looking at your photos", text: "Check back in a while: \(looks) to go.")
            } else {
                EmptyNote(icon: "square.on.square", title: "No similar photos found", text: "Bursts and near-copies show here when there are some.")
            }
        }
        .padding(.vertical, 32)
    }

    // ---------------------------------------------------------------- keeping one

    /// The photo a group keeps: the one picked here, or else the one OneNAS marked.
    private func kept(_ group: SimilarSet) -> Int {
        guard let mine = chosen[group.id], group.photos.contains(where: { $0.id == mine }) else { return group.best }
        return mine
    }

    /// Keeps a group's marked photo and sends the others to the Trash. The web doesn't ask first
    /// either: the photos are in front of whoever taps, and the way to put them back comes up after.
    private func keep(_ group: SimilarSet) {
        guard !busy.contains(group.id), others.isEmpty else { return }
        let kept = kept(group)
        busy.insert(group.id)
        Task {
            var wentWell = false
            await Tidy.Underway.shared.during("Moving photos to the Trash…", by: page, on: session.client) {
                var all: (trashed: Int, left: [String], trouble: (any Error)?)?
                let failed = await session.attempt {
                    all = await $0.keepSimilar(kept, of: group)
                    if let trouble = all?.trouble { throw trouble }
                }
                guard let all else { return failed }
                changes += 1
                if all.trashed > 0 { said = Said("Kept one; \(all.trashed.formatted()) in the Trash", see: .trash, me: session.config?.me) }
                if all.trouble != nil { return failed }
                let stuck = group.photos.count - 1 - all.trashed
                wentWell = stuck <= 0
                return wentWell ? nil : "\(Upkeep.count(stuck, "photo", "photos")) couldn't be moved"
                    + (all.left.first.map { ": \($0)" } ?? ". They may be gone already, or part of an app's library.")
            }
            if wentWell {
                Asking.Talk.shared.drop(Set(group.photos.map(\.id)).subtracting([kept]))
                take(group)
                await next()
            } else {
                // What is left of the group, if anything is, the NAS says
                await load()
            }
            busy.remove(group.id)
        }
    }

    /// Takes a group that's been dealt with off the page.
    private func take(_ group: SimilarSet) {
        guard var now = similar.value else { return }
        now.groups.removeAll { $0.id == group.id }
        now.total = max(0, now.total - 1)
        chosen[group.id] = nil
        withAnimation(.snappy) { similar = .here(now) }
    }

    /// Leaves a group as it is, and out of the way.
    private func leave(_ group: SimilarSet) {
        withAnimation(.snappy) { _ = left.insert(group.id) }
        // From now on, and not from when the task gets its turn: the page would say till then that
        // the next ones couldn't be read
        fetching = wantsNext
        Task { await next() }
    }

    // ---------------------------------------------------------------- loading

    /// The groups on the page are all dealt with, and there are more.
    private var wantsNext: Bool {
        guard let found = similar.value else { return false }
        return found.beyond > 0 && found.groups.allSatisfy { left.contains($0.id) }
    }

    /// The next groups, once they're wanted.
    private func next() async {
        defer { fetching = false }
        guard wantsNext else { return }
        fetching = true
        await load()
    }

    /// As many as the web asks for, and one more for each that was left: they'd be sent again
    /// first, and nothing new would show under them.
    private func load() async {
        let mode = session.config?.sensitiveMode ?? .blur
        await session.load($similar, round: $round) { client in
            while true {
                let before = changes
                async let veil = client.veil(for: mode)
                var most = min(500, 60 + left.count), reply = try await client.similarPhotos(limit: most)
                // The first ones may all be in folders this account can't open. It's asked again for as
                // many as the NAS sends at all, and what's beyond those can't be had.
                if reply.groups.isEmpty, reply.total > most {
                    most = 500
                    reply = try await client.similarPhotos(limit: most)
                }
                let made = Found(groups: reply.groups, total: reply.total, stillChecking: reply.stillChecking,
                                 beyond: reply.groups.isEmpty ? 0 : max(0, reply.total - most), veil: await veil)
                // Photos set aside while the NAS was answering are still in what it said
                if changes == before { return made }
            }
        }
    }
}

// MARK: - One group

/// Photos that look alike, side by side: each opens larger, and one is kept.
private struct SimilarSetCard: View {
    @Environment(\.dynamicTypeSize) private var type
    var group: SimilarSet
    var kept: Int
    var canEdit: Bool
    var busy: Bool
    /// Another page is moving files: none of these may go until that's done.
    var waits: Bool
    var veiled: (Int) -> Bool
    var look: (Int) -> Void
    var pick: (Int) -> Void
    var keep: () -> Void
    var leave: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(Upkeep.count(group.photos.count, "photo", "photos")).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                Text("· frees \(Words.size(frees) ?? "")").font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(Upkeep.count(group.photos.count, "photo", "photos")), frees \(Words.size(frees) ?? "")")
            .accessibilityAddTraits(.isHeader)
            Strip(bleed: 14) {
                ForEach(group.photos) { photo in
                    SimilarTile(photo: photo, best: photo.id == group.best, kept: canEdit && photo.id == kept, veiled: veiled(photo.id),
                                look: { look(photo.id) }, pick: canEdit ? { pick(photo.id) } : nil)
                        .containerRelativeFrame(.horizontal) { [large = type.isAccessibilitySize] width, _ in Self.tile(in: width, large: large) }
                }
            }
            if canEdit {
                Flow(spacing: 14, lineSpacing: 12) {
                    Button(action: keep) {
                        HStack(spacing: 8) {
                            if busy { ProgressView().controlSize(.small).tint(Theme.shared.accentInk) }
                            Text("Keep the marked one")
                        }
                    }
                    .buttonStyle(.primary)
                    .disabled(waits)
                    .accessibilityIdentifier("similarKeep")
                    TextButton("Leave them", action: leave).accessibilityIdentifier("similarLeave")
                }
            }
        }
        .disabled(busy)
        .card(padding: 14)
    }

    /// What everything but the photo that's kept comes to.
    private var frees: Int64 { group.photos.reduce(0) { $0 + ($1.id == kept ? 0 : $1.size ?? 0) } }

    /// Two to a card on an iPhone held upright, and no larger than reads as a row on a wide one.
    /// Very large type gets one and the edge of the next, or no name would fit under it.
    nonisolated static func tile(in width: CGFloat, large: Bool) -> CGFloat {
        large ? min(300, max(140, width - 28 - 40)) : min(240, max(140, (width - 28 - 10) / 2))
    }
}

/// A photo of a group: the picture, which opens larger, and under it what it is, which picks it.
private struct SimilarTile: View {
    @Environment(\.dynamicTypeSize) private var type
    var photo: SimilarPhoto
    var best: Bool
    var kept: Bool
    var veiled: Bool
    var look: () -> Void
    /// Nil for an account that may not change anything: there's nothing to pick.
    var pick: (() -> Void)?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
        VStack(alignment: .leading, spacing: 4) {
            Button(action: look) {
                Color.clear
                    .aspectRatio(1, contentMode: .fit)
                    .overlay { Tidy.Photo(id: photo.id, veiled: veiled) }
                    .overlay(alignment: .topLeading) {
                        if best { Chip(text: "★ Best", filled: true).padding(8) }
                    }
                    .clipShape(shape)
                    .overlay(shape.strokeBorder(kept ? Theme.shared.accent : Theme.line.opacity(0.8), lineWidth: kept ? 3 : 1))
                    .contentShape(shape)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(photo.name + (best ? ", the sharpest" : "") + (veiled ? ", sensitive, blurred" : ""))
            .accessibilityHint("Shows it larger")
            .accessibilityIdentifier("similarLook")
            if let pick {
                Button(action: pick) {
                    HStack(alignment: .top, spacing: 6) {
                        PickMark(picked: kept ? .yes : .no, oneOnly: true)
                        facts
                    }
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .topLeading)
                    .padding(.top, 4)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(kept ? .isSelected : [])
                .accessibilityHint(kept ? "" : "Marks this one to keep")
                .accessibilityIdentifier("similarPick")
            } else {
                facts.padding(.top, 4).accessibilityElement(children: .combine)
            }
        }
    }

    /// As many lines on every tile, so a row of them is the same height all along.
    private var facts: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(photo.name).font(.footnote.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(1).truncationMode(.middle)
            Text(Tidy.facts(photo)).font(.caption).foregroundStyle(Theme.muted)
                .lineLimit(type.isAccessibilitySize ? 2 : 1, reservesSpace: true).minimumScaleFactor(0.8)
        }
        .multilineTextAlignment(.leading)
    }
}

// MARK: - A photo larger

/// A group's photos one at a time, as large as the screen and on black, as the app's other viewer
/// is. Zoomed in, stepping to the next stays on the same spot: that's how to tell which one of a
/// burst came out sharp.
private struct SimilarViewer: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.verticalSizeClass) private var height
    @Environment(\.dynamicTypeSize) private var type
    var group: SimilarSet
    @State var at: Int
    var canEdit: Bool
    var veil: Tidy.Veil
    /// The photo the group keeps, marked here as well as on the page.
    @Binding var kept: Int
    /// The sensitive photos tapped to show so far: the page behind keeps the same list.
    @Binding var shown: Set<Int>
    /// Leaves for the file's own page.
    var open: (Item) -> Void
    @State private var chrome = true
    @State private var scale: CGFloat = 1
    @State private var base: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var baseOffset: CGSize = .zero
    /// The room the photo has: the screen, as it is now.
    @State private var box: CGSize = .zero
    @State private var pinching = false
    @State private var finger: Finger?

    /// What a finger that came down is doing, settled as it starts to move.
    private struct Finger {
        enum Work { case moves, swipes, nothing }
        var from: CGPoint
        var work: Work
    }

    private var index: Int { group.photos.firstIndex { $0.id == at } ?? 0 }
    private var photo: SimilarPhoto { group.photos[index] }

    /// Sensitive, and not tapped yet. Coming to a photo by a swipe isn't asking to see it clear.
    private func isVeiled(_ id: Int) -> Bool { veil.covers(id, kind: "image") && !shown.contains(id) }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            picture.ignoresSafeArea()
        }
        .overlay(alignment: .top) { if chrome { bar.offTheTopEdge() } }
        .overlay(alignment: .bottom) { if chrome { foot } }
        // On black whatever the app's look, so what's drawn over it is the dark kind
        .environment(\.colorScheme, .dark)
        .statusBarHidden(!chrome)
        .sensoryFeedback(.selection, trigger: at)
        .onChange(of: at) { withAnimation(.snappy) { settle() } }
        // The ones on either side are fetched ahead, so going back and forth between two is instant
        .task(id: at) {
            guard let client = session.client else { return }
            for near in [index + 1, index - 1] where group.photos.indices.contains(near) {
                _ = await Pictures.shared.image(client.thumbURL(group.photos[near].id, large: true), from: client)
            }
        }
    }

    // ---------------------------------------------------------------- the photo

    private var picture: some View {
        let veiled = isVeiled(photo.id)
        return RemoteImage(url: session.client?.thumbURL(photo.id, large: true), fill: false) {
            RemoteImage(url: session.client?.thumbURL(photo.id), fill: false) {
                if let here {
                    Image(uiImage: here).resizable().aspectRatio(contentMode: .fit)
                } else {
                    ProgressView().tint(Theme.ink)
                }
            }
        }
        // A view of its own for each photo: the same one would go on drawing the photo before for a
        // moment, and that one may be blurred where this one isn't
        .id(photo.id)
        .blur(radius: veiled ? 40 : 0)
        .saturation(veiled ? 0.6 : 1)
        .scaleEffect(scale)
        .offset(offset)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .clipped()
        .contentShape(Rectangle())
        .onGeometryChange(for: CGSize.self) { $0.size } action: { size in
            // Turned or unfolded: what was inside the old edges may be past the new ones
            box = size
            settle()
        }
        .gesture(
            MagnifyGesture()
                .onChanged {
                    pinching = true
                    scale = min(max(base * $0.magnification, 1), 6)
                }
                .onEnded { _ in
                    pinching = false
                    base = scale
                    // A finger that's still down after a pinch is only on its way up
                    finger?.work = .nothing
                    withAnimation(.snappy) { settle() }
                }
        )
        // One finger moves a zoomed photo about; when it all fits, a swipe goes to the next
        .simultaneousGesture(
            DragGesture(minimumDistance: 10)
                .onChanged { drag in
                    if finger?.from != drag.startLocation {
                        finger = Finger(from: drag.startLocation, work: scale > 1 ? .moves : pinching ? .nothing : .swipes)
                    }
                    if finger?.work == .moves {
                        offset = inside(CGSize(width: baseOffset.width + drag.translation.width, height: baseOffset.height + drag.translation.height))
                    }
                }
                .onEnded { drag in
                    if finger?.work == .moves { baseOffset = offset }
                    if finger?.work == .swipes, !pinching, scale == 1, abs(drag.translation.width) > max(50, abs(drag.translation.height)) {
                        step(drag.translation.width < 0 ? 1 : -1)
                    }
                    finger = nil
                }
        )
        .onTapGesture(count: 2) { spot in
            guard !veiled else { return }
            withAnimation(.snappy) {
                if scale > 1 {
                    scale = 1
                } else {
                    // What was tapped stays under the finger
                    scale = 3
                    offset = CGSize(width: (box.width / 2 - spot.x) * 2, height: (box.height / 2 - spot.y) * 2)
                }
                base = scale
                settle()
            }
        }
        .onTapGesture { tap() }
        .overlay {
            if veiled {
                Label("Sensitive · tap to show", systemImage: "eye.slash.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.black.opacity(0.45), in: Capsule())
                    .allowsHitTesting(false)        // the whole photo takes the tap
            }
        }
        .accessibilityElement()
        .accessibilityLabel("Photo \(index + 1) of \(group.photos.count), \(photo.name)" + (veiled ? ", sensitive, blurred" : ""))
        .accessibilityHint(veiled ? "Shows it" : "")
        .accessibilityAddTraits(.isImage)
        .accessibilityAction { tap() }
        .accessibilityAdjustableAction { step($0 == .increment ? 1 : -1) }
    }

    /// Shows a blurred photo clear. Any other fills the screen, without the buttons, or gets them back.
    private func tap() {
        if isVeiled(at) {
            withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(at) }
        } else {
            withAnimation { chrome.toggle() }
        }
    }

    private func step(_ by: Int) {
        guard group.photos.indices.contains(index + by) else { return }
        at = group.photos[index + by].id
    }

    /// Back inside the edges: after a pinch, on another photo, and when the screen changes size.
    private func settle() {
        if scale <= 1.01 {
            scale = 1
            base = 1
        }
        offset = inside(offset)
        baseOffset = offset
    }

    /// How far a zoomed photo may be moved: until its edge meets the screen's. A side that still
    /// fits the screen stays in the middle.
    private func inside(_ wanted: CGSize) -> CGSize {
        guard scale > 1, box.width > 0, box.height > 0 else { return .zero }
        var fitted = box
        if let shape = here?.size, shape.width > 0, shape.height > 0 {
            let fit = min(box.width / shape.width, box.height / shape.height)
            fitted = CGSize(width: shape.width * fit, height: shape.height * fit)
        }
        let x = max(0, (fitted.width * scale - box.width) / 2), y = max(0, (fitted.height * scale - box.height) / 2)
        return CGSize(width: min(max(wanted.width, -x), x), height: min(max(wanted.height, -y), y))
    }

    /// As much of the photo as has arrived: the large picture, or the small one until then.
    private var here: UIImage? {
        guard let client = session.client else { return nil }
        return Pictures.shared.cached(client.thumbURL(photo.id, large: true)) ?? Pictures.shared.cached(client.thumbURL(photo.id))
    }

    // ---------------------------------------------------------------- what's over it

    private var bar: some View {
        HStack {
            knob("xmark", "Close") { dismiss() }
            Spacer()
            Text("\(index + 1) of \(group.photos.count)")
                .font(.subheadline.weight(.semibold)).monospacedDigit()
                .padding(.horizontal, 14).padding(.vertical, 6)
                .background(.ultraThinMaterial, in: Capsule())
            Spacer()
            knob("info", "The file's own page") {
                open(Item(id: photo.id, path: photo.path, name: photo.name, ext: Upkeep.ending(photo.path), kind: "image", size: photo.size))
            }
        }
        .foregroundStyle(Theme.ink)
        .padding(.horizontal)
    }

    private func knob(_ icon: String, _ name: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon).font(.headline).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
        }
        .accessibilityLabel(name)
    }

    /// The whole group small, to go from one to another; what this one is; and the button that
    /// marks it. On its side an iPhone has little height to give, so there it's all one row.
    private var foot: some View {
        let flat = height == .compact
        let layout = flat ? AnyLayout(HStackLayout(spacing: 16)) : AnyLayout(VStackLayout(spacing: 12))
        // In very large type the button would leave the name no room beside it
        let words = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 12))
        return layout {
            row
            words {
                VStack(alignment: .leading, spacing: 2) {
                    Text(photo.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1).truncationMode(.middle)
                    Text((photo.id == group.best ? "★ Best · " : "") + Tidy.facts(photo)).font(.footnote).foregroundStyle(Theme.muted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                if canEdit { mark }
            }
        }
        .padding(14)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .frame(maxWidth: flat ? 760 : 560)
        .padding(.horizontal)
        .padding(.bottom, 8)
    }

    /// Only marks it: nothing moves until "Keep the marked one" on the page.
    @ViewBuilder private var mark: some View {
        if photo.id == kept {
            Label("Marked", systemImage: "checkmark").font(.body.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                .frame(minHeight: 44)
        } else {
            Button("Mark this one") { kept = photo.id }
                .buttonStyle(.primary)
                .accessibilityIdentifier("similarMark")
        }
    }

    private var row: some View {
        ScrollViewReader { row in
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(group.photos) { small($0) }
                }
                .padding(.horizontal, 2)
            }
            // Centered above the words; beside them, from the left
            .defaultScrollAnchor(height == .compact ? .leading : .center, for: .alignment)
            .onChange(of: at, initial: true) { withAnimation { row.scrollTo(at) } }
        }
        .frame(height: 52)
    }

    private func small(_ one: SimilarPhoto) -> some View {
        let shape = RoundedRectangle(cornerRadius: 8, style: .continuous)
        let veiled = isVeiled(one.id)
        return Button { at = one.id } label: {
            RemoteImage(url: session.client?.thumbURL(one.id)) { Theme.field }
                .blur(radius: veiled ? 10 : 0, opaque: veiled)
                .frame(width: 48, height: 48)
                .clipShape(shape)
                .overlay(shape.strokeBorder(one.id == at ? Theme.ink : .clear, lineWidth: 2))
                .overlay(alignment: .bottomTrailing) {
                    if canEdit, one.id == kept {
                        Image(systemName: "checkmark.circle.fill").font(.caption)
                            .foregroundStyle(Theme.shared.accentInk, Theme.shared.fill).padding(3)
                    }
                }
                .contentShape(shape)
        }
        .buttonStyle(.plain)
        .id(one.id)
        .accessibilityLabel(one.name + (veiled ? ", sensitive, blurred" : ""))
        .accessibilityAddTraits(one.id == at ? .isSelected : [])
    }
}
