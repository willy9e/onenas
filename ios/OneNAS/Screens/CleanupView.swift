import SwiftUI

/// What could go to free space, as the web app's Clean-up: extra copies, all but the best of
/// similar photos, big old videos, old installers, and files computers leave behind. Tick some and
/// they go to the Trash. Nothing is ticked to begin with. The owner's: the NAS answers nobody else.
struct CleanupView: View {
    @Environment(Session.self) private var session
    @State private var plan: Loaded<CleanupPlan> = .waiting
    @State private var round = Round()
    /// The files that are ticked, and the sections they were ticked in. One can be in two: it shows
    /// ticked in both, and counts once. But ticked as an extra copy, it isn't to go for being an old
    /// video as well when no other copy is left.
    @State private var picked: [Int: Set<String>] = [:]
    /// Which sections are open, by key.
    @State private var open: [String: Bool] = [:]
    @State private var asking = false
    @State private var moving = false
    /// What the last clean-up came to.
    @State private var outcome: CleanupOutcome?
    /// Tells what was asked for here from what was on another page, see `Tidy.Underway`.
    @State private var page = UUID()
    @State private var problem: String?
    @State private var position = ScrollPosition(edge: .top)

    /// What another page is at. Its files may be among these: they wait till it's done.
    private var others: [Tidy.Underway.Work] { Tidy.Underway.shared.works(besides: page, on: session.client) }

    var body: some View {
        LoadedView(state: plan, retry: load) { plan in
            let files = ticked(in: plan)
            Upkeep.Scroll {
                Tidy.Waiting(works: others)
                top(plan)
                if let outcome { said(outcome) }
                if plan.groups.isEmpty {
                    EmptyNote(icon: "checkmark.circle", title: "Nothing obvious to clear",
                              text: "Duplicates, similar photos, old installers and big old videos show here when there are some.")
                        .padding(.vertical, 12)
                } else {
                    ForEach(plan.groups) { group in
                        CleanupSection(group: group, picked: $picked, open: isOpen(group, in: plan))
                            .disabled(moving)
                    }
                }
            }
            .scrollPosition($position)
            .pulledDown {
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
        .sharesTidying(page, problem: $problem, load: load)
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
            Flow(spacing: 20, lineSpacing: 0) {
                leads("Trash (\(Words.size(plan.trash.bytes) ?? "0 B"))", to: .trash).accessibilityIdentifier("cleanupTrashLink")
                leads(Page.analytics.title, to: .analytics)
            }
        }
    }

    /// What was moved, what wouldn't move and why, and what was left where it is.
    @ViewBuilder private func said(_ outcome: CleanupOutcome) -> some View {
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
        ForEach(Tidy.Snag.allCases.filter { outcome.held[$0] != nil }, id: \.self) { why in
            let n = outcome.held[why]?.count ?? 0
            Upkeep.Notice(icon: "info.circle", title: n == 1 ? "1 wasn't moved" : "\(n.formatted()) weren't moved",
                          text: Self.words(for: why, many: n > 1, options: Tidy.Choices(session.config)))
                .accessibilityIdentifier("cleanupPassed")
        }
    }

    /// Why files that were ticked are still where they were.
    nonisolated static func words(for why: Tidy.Snag, many: Bool, options: Tidy.Choices) -> String {
        switch why {
        case .gone: return many ? "With the others gone they're the ones to keep, or they have gone already."
                                : "With the others gone it's the one to keep, or it has gone already."
        case .changed: return many ? "They have changed since OneNAS last read them." : "It has changed since OneNAS last read it."
        case .hidden: return "This account hides what's marked sensitive, so it couldn't be checked that one stays."
        case .damaged: return "The bit-rot check found the \(many ? "ones" : "one") to keep changed without being saved, a sign of damage."
        case .unsure:
            // The plan has the usual options, whatever this account's are
            let usual = options.strict == Tidy.Choices().strict && options.exclude.isEmpty
            return "It couldn't be checked that another photo like \(many ? "them" : "it") stays."
                + (usual ? "" : " This page goes by “Normal” for similar photos and leaves no folder out, whatever your Options say.")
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
        return plan.groups.flatMap(\.items).filter { picked[$0.id] != nil && seen.insert($0.id).inserted }
    }

    /// At the foot of the page while something is ticked: how much, and the button that moves it.
    private func bar(_ files: [Item], days: Int) -> some View {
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
            .disabled(moving || !others.isEmpty)
            .accessibilityIdentifier("cleanupMove")
            .confirmationDialog("Move \(count) to the Trash?", isPresented: $asking, titleVisibility: .visible) {
                Button("Move to Trash", role: .destructive) { trash(files) }
            } message: {
                Text("\(size), freed when the Trash is emptied. You can put \(files.count == 1 ? "it" : "them") back \(days > 0 ? "for \(Upkeep.count(days, "day", "days"))" : "until then").")
            }
        }
        // It covers what's behind it, so its words stop growing where those of the bars do
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .padding(.leading, 14)
        .padding(.trailing, 8)
        .padding(.vertical, 8)
        .footStrip()
    }

    /// Sends what's ticked to the Trash. What wasn't got to stays ticked.
    private func trash(_ files: [Item]) {
        guard !moving, others.isEmpty, !files.isEmpty else { return }
        moving = true
        Task {
            await Tidy.Underway.shared.during("Moving \(Upkeep.count(files.count, "file", "files")) to the Trash…", by: page, on: session.client) {
                var done: CleanupOutcome?
                let options = Tidy.Choices(session.config)
                let failed = await session.attempt {
                    let (outcome, trouble) = await $0.cleanUp(files.map(\.id), ticked: picked, loose: options.strict == "loose", leavesOut: !options.exclude.isEmpty)
                    done = outcome
                    if let trouble { throw trouble }
                }
                if let done, done.asked > 0 || !done.held.isEmpty {
                    outcome = done
                    for file in files where !done.waiting.contains(file.id) { picked[file.id] = nil }
                    let moved = done.result.trashed
                    if done.stuck == 0 { Asking.Talk.shared.drop(Set(files.map(\.id)).subtracting(done.waiting + done.held.values.joined())) }
                    AccessibilityNotification.Announcement(moved > 0 ? "Moved \(moved.formatted()) to the Trash" : "Nothing was moved").post()
                    withAnimation { position.scrollTo(edge: .top) }
                }
                return failed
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
        // A look at a file and back keeps the ticks. What has gone from the section it was ticked in loses its tick
        let listed = plan.reasons
        picked = picked.reduce(into: [:]) { ticks, tick in
            let still = tick.value.intersection(listed[tick.key, default: []])
            if !still.isEmpty { ticks[tick.key] = still }
        }
        // Closed at first stays closed, though clearing one section leaves only two
        for group in plan.groups where open[group.key] == nil { open[group.key] = plan.groups.count <= 2 }
    }
}

// MARK: - One section

/// Files that could go for the same reason: all of them can be ticked at once, or one by one.
private struct CleanupSection: View {
    var group: CleanupGroup
    @Binding var picked: [Int: Set<String>]
    @Binding var open: Bool

    var body: some View {
        let ticked = group.items.count { picked[$0.id] != nil }
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 0) {
                Button { all(ticked < group.items.count) } label: {
                    PickMark(picked: ticked == 0 ? .no : ticked == group.items.count ? .yes : .some)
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
        var now = picked
        for item in group.items { tick(item, on, in: &now) }
        picked = now
    }

    private func tick(_ item: Item, _ on: Bool, in picked: inout [Int: Set<String>]) {
        if on { picked[item.id, default: []].insert(group.key) } else { picked[item.id] = nil }
    }

    private func row(_ item: Item) -> some View {
        let on = picked[item.id] != nil
        return HStack(spacing: 4) {
            Button { tick(item, !on, in: &picked) } label: {
                HStack(spacing: 10) {
                    PickMark(picked: on ? .yes : .no)
                    ItemThumb(item: item, size: 40)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.name).foregroundStyle(Theme.ink).lineLimit(2).truncationMode(.middle)
                        // Size and date have a line of their own: after a long folder they'd be cut off
                        Group {
                            Text(Upkeep.place(item.folder)).lineLimit(2).truncationMode(.middle)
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
