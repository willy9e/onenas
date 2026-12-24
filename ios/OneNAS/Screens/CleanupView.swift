import SwiftUI

/// What could go to free space, as the web app's Clean-up: extra copies, all but the best of
/// similar photos, big old videos, old installers, and files computers leave behind. Tick some and
/// they go to the Trash. Nothing is ticked to begin with. The owner's: the NAS answers nobody else.
struct CleanupView: View {
    @Environment(Session.self) private var session
    @State private var plan: Loaded<CleanupPlan> = .waiting
    @State private var round = Round()
    /// The files that are ticked. One can be in two sections: it's ticked in both, and counts once.
    @State private var picked: Set<Int> = []
    /// Which sections are open, by key.
    @State private var open: [String: Bool] = [:]
    @State private var asking = false
    @State private var moving = false
    @State private var outcome: Outcome?
    @State private var problem: String?
    @State private var position = ScrollPosition(edge: .top)

    /// What the last clean-up came to, all of it in one sum.
    private struct Outcome {
        var result = CleanupResult(trashed: 0, bytes: 0, errors: [])
        /// How many the NAS was asked to move.
        var asked = 0
        /// Ticked, and not asked for: they weren't on the list any more by then.
        var passed = 0
        var stuck: Int { max(0, asked - result.trashed) }

        mutating func add(_ lot: CleanupResult, of asked: Int) {
            result.trashed += lot.trashed
            result.bytes += lot.bytes
            result.errors += lot.errors
            self.asked += asked
        }
    }

    var body: some View {
        LoadedView(state: plan, retry: load) { plan in
            let files = ticked(in: plan)
            Upkeep.Scroll {
                top(plan)
                if let outcome { said(outcome) }
                if plan.groups.isEmpty {
                    ContentUnavailableView("Nothing obvious to clear", systemImage: "checkmark.circle",
                                           description: Text("Duplicates, similar photos, old installers and big old videos show here when there are some."))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 40)
                } else {
                    ForEach(plan.groups) { group in
                        CleanupSection(group: group, picked: $picked, open: isOpen(group, in: plan))
                            .disabled(moving)
                    }
                }
            }
            .scrollPosition($position)
            .refreshable {
                outcome = nil
                await load()
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                VStack(spacing: 0) {
                    if !files.isEmpty { bar(files, days: plan.trashDays).transition(.move(edge: .bottom).combined(with: .opacity)) }
                }
                .animation(.snappy, value: files.isEmpty)
            }
        }
        .navigationTitle(Page.cleanup.title)
        .navigationBarTitleDisplayMode(.inline)
        .tidyOptions("cleanupOptions")
        .problem($problem)
        .task { await load() }
    }

    // ---------------------------------------------------------------- the top

    private func leads(_ words: String, to page: Page) -> some View {
        NavigationLink(value: page.route) {
            HStack(spacing: 6) {
                Text(words)
                Chevron()
            }
            .font(.subheadline.weight(.medium))
            .foregroundStyle(Theme.shared.accent)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    /// How much could be freed, what ticking does, and the Trash: emptying it is what frees the room.
    private func top(_ plan: CleanupPlan) -> some View {
        Tidy.Top(value: Words.size(plan.bytes) ?? "0 B", words: "could be freed",
                 note: "Tick what to clear. It goes to the Trash, not deleted: you can put it back for \(plan.trashDays > 0 ? Upkeep.count(plan.trashDays, "day", "days") : "as long as you keep it there"). Nothing here is chosen for you.") {
            Upkeep.Flow(spacing: 20, lineSpacing: 0) {
                leads("Trash (\(Words.size(plan.trash.bytes) ?? "0 B"))", to: .trash).accessibilityIdentifier("cleanupTrashLink")
                leads(Page.analytics.title, to: .analytics)
            }
        }
    }

    /// What was moved, what wouldn't move and why, and what was left where it is.
    @ViewBuilder private func said(_ outcome: Outcome) -> some View {
        let result = outcome.result
        if result.trashed > 0 {
            Upkeep.Notice(icon: "checkmark.circle", title: "Moved \(result.trashed.formatted()) to the Trash",
                          text: "\(Words.size(result.bytes) ?? "0 B") freed when it's emptied.")
                .accessibilityIdentifier("cleanupDone")
        }
        if outcome.stuck > 0 {
            // The NAS names the first twenty that failed, and passes over what's gone without a word
            let unsaid = outcome.stuck - result.errors.count
            let rest = unsaid <= 0 ? [] : [result.errors.isEmpty ? "They may be gone already, or part of an app's library." : "And \(unsaid.formatted()) more."]
            Upkeep.Notice(icon: "exclamationmark.triangle", title: "\(outcome.stuck.formatted()) couldn't move",
                          text: (result.errors + rest).joined(separator: "\n"), warn: true)
        }
        if outcome.passed > 0 {
            Upkeep.Notice(icon: "info.circle", title: outcome.passed == 1 ? "1 wasn't moved" : "\(outcome.passed.formatted()) weren't moved",
                          text: outcome.passed == 1 ? "With the others gone it's the one to keep, or it has gone already."
                                                    : "With the others gone they're the ones to keep, or they have gone already.")
                .accessibilityIdentifier("cleanupPassed")
        }
    }

    /// Open from the start when there are only one or two, as on the web.
    private func isOpen(_ group: CleanupGroup, in plan: CleanupPlan) -> Binding<Bool> {
        Binding(get: { open[group.key] ?? (plan.groups.count <= 2) }, set: { open[group.key] = $0 })
    }

    // ---------------------------------------------------------------- what's ticked

    /// The files that are ticked, each once, in the order they stand on the page.
    private func ticked(in plan: CleanupPlan) -> [Item] {
        guard !picked.isEmpty else { return [] }
        var seen: Set<Int> = []
        return plan.groups.flatMap(\.items).filter { picked.contains($0.id) && seen.insert($0.id).inserted }
    }

    /// At the foot of the page while something is ticked: how much, and the button that moves it.
    /// The same strip as the playing song's, which it sits above.
    private func bar(_ files: [Item], days: Int) -> some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        let count = Upkeep.count(files.count, "file", "files")
        let size = Words.size(files.reduce(Int64(0)) { $0 + ($1.size ?? 0) }) ?? "0 B"
        return HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 1) {
                Text(count).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                Text(size).font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("cleanupPicked")
            Spacer(minLength: 8)
            Button { asking = true } label: {
                HStack(spacing: 8) {
                    if moving { ProgressView().controlSize(.small).tint(Theme.shared.accentInk) }
                    Text(moving ? "Moving…" : "Move to Trash")
                }
            }
            .buttonStyle(.primary)
            .disabled(moving)
            .accessibilityIdentifier("cleanupMove")
            .confirmationDialog("Move \(count) to the Trash?", isPresented: $asking, titleVisibility: .visible) {
                Button("Move to Trash", role: .destructive) { trash(files) }
            } message: {
                Text("\(size), freed when the Trash is emptied. You can put them back \(days > 0 ? "for \(Upkeep.count(days, "day", "days"))" : "until then").")
            }
        }
        .padding(.leading, 14)
        .padding(.trailing, 8)
        .padding(.vertical, 8)
        .background(Theme.card, in: shape)
        .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
        .frame(maxWidth: 560)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 12)
        .padding(.bottom, 6)
    }

    /// Sends what's ticked to the Trash. The plan is read again just before, and once more before
    /// what can't go along with the rest: see `Tidy.lots`.
    private func trash(_ files: [Item]) {
        guard !moving, !files.isEmpty, let shown = plan.value else { return }
        moving = true
        Task {
            var done = Outcome()
            problem = await session.attempt { client in
                var waiting = files.map(\.id), seen = shown
                while !waiting.isEmpty {
                    let now = try await client.cleanupPlan()
                    let lots = Tidy.lots(of: waiting, shown: seen, now: now)
                    let last = try await client.lastOnes(among: lots.next, of: now)
                    let next = lots.next.filter { !last.contains($0) }
                    if !next.isEmpty { done.add(try await client.cleanupTrash(next), of: next.count) }
                    done.passed += waiting.count - next.count - lots.later.count
                    picked.subtract(Set(waiting).subtracting(lots.later))
                    waiting = lots.later
                    seen = now
                }
            }
            if done.asked + done.passed > 0 {
                outcome = done
                let moved = done.result.trashed
                AccessibilityNotification.Announcement(moved > 0 ? "Moved \(moved.formatted()) to the Trash" : "Nothing was moved").post()
                withAnimation { position.scrollTo(edge: .top) }
            }
            // Until the plan has been read again, the files just moved are still in it
            await load()
            moving = false
        }
    }

    // ---------------------------------------------------------------- loading

    private func load() async {
        let mode = session.config?.sensitiveMode ?? .blur
        await session.load($plan, round: $round) { client in
            async let veil = client.veil(for: mode)
            var plan = try await client.cleanupPlan()
            let covered = await veil
            for group in plan.groups.indices {
                for file in plan.groups[group].items.indices {
                    let item = plan.groups[group].items[file]
                    plan.groups[group].items[file].sensitive = covered.covers(item.id, kind: item.kind)
                }
            }
            return plan
        }
        guard let plan = plan.value else { return }
        // A look at a file and back keeps the ticks; what has gone from the plan loses its tick
        picked.formIntersection(plan.groups.flatMap(\.items).map(\.id))
        // Closed at first stays closed, though clearing one section leaves only two
        for group in plan.groups where open[group.key] == nil { open[group.key] = plan.groups.count <= 2 }
    }
}

// MARK: - One section

/// Files that could go for the same reason: all of them can be ticked at once, or one by one.
private struct CleanupSection: View {
    var group: CleanupGroup
    @Binding var picked: Set<Int>
    @Binding var open: Bool

    var body: some View {
        let ticked = group.items.count { picked.contains($0.id) }
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 0) {
                Button { all(ticked < group.items.count) } label: {
                    Tidy.Tick(picked: ticked == 0 ? .no : ticked == group.items.count ? .yes : .some)
                        .padding(.horizontal, 10)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("All of \(group.label)")
                .accessibilityValue(ticked == 0 ? "None ticked" : "\(ticked.formatted()) of \(group.items.count.formatted()) ticked")
                .accessibilityIdentifier("cleanupAll-\(group.key)")
                Button { withAnimation(.snappy) { open.toggle() } } label: {
                    HStack(spacing: 10) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(group.label).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                            Text("\(Upkeep.count(group.files, "file", "files")) · \(Words.size(group.bytes) ?? "")")
                                .font(.footnote).foregroundStyle(Theme.muted)
                        }
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        Image(systemName: "chevron.down")
                            .font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                            .rotationEffect(.degrees(open ? 180 : 0))
                            .accessibilityHidden(true)
                    }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(.isHeader)
                .accessibilityHint(open ? "Folds the list away" : "Shows the files")
                .accessibilityIdentifier("cleanupSection-\(group.key)")
            }
            .padding(.leading, -10)
            Text(group.why + (group.files > group.items.count ? " Showing the \(group.items.count.formatted()) largest." : ""))
                .font(.footnote).foregroundStyle(Theme.muted)
                .padding(.top, 6)
            if open {
                // Up to three hundred of them: made as they come into sight
                LazyVStack(spacing: 0) {
                    ForEach(group.items) { item in
                        CardDivider()
                        row(item)
                    }
                }
                .padding(.top, 10)
                .padding(.bottom, -8)
            }
        }
        .card(padding: 14)
    }

    private func all(_ on: Bool) {
        let ids = group.items.map(\.id)
        if on { picked.formUnion(ids) } else { picked.subtract(ids) }
    }

    private func row(_ item: Item) -> some View {
        let on = picked.contains(item.id)
        return HStack(spacing: 4) {
            Button { if on { picked.remove(item.id) } else { picked.insert(item.id) } } label: {
                HStack(spacing: 10) {
                    Tidy.Tick(picked: on ? .yes : .no)
                    ItemThumb(item: item, size: 40)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.name).foregroundStyle(Theme.ink).lineLimit(2).truncationMode(.middle)
                        // Size and date have a line of their own: after a long folder they'd be cut off
                        Group {
                            Text(item.folder.isEmpty ? "Top folder" : item.folder).lineLimit(2).truncationMode(.middle)
                            Text([Words.size(item.size), Words.day(item.mtime)].compactMap { $0 }.joined(separator: " · "))
                        }
                        .font(.footnote).foregroundStyle(Theme.muted)
                    }
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(on ? .isSelected : [])
            .accessibilityIdentifier("cleanupFile")
            Tidy.Look(title: "Look", item: item)
        }
        .padding(.vertical, 8)
    }
}
