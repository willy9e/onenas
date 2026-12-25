import SwiftUI

/// Files with the very same contents, as the web app's Duplicates: how much room the extra copies
/// take, the folders that hold the same files, and each set of copies with the one OneNAS would
/// keep picked already. The others go to the Trash, where they can be put back. For the owner and
/// editors.
struct DuplicatesView: View {
    @Environment(Session.self) private var session
    @State private var found: Loaded<Found> = .waiting
    @State private var round = Round()
    /// Folders with the same files. The page doesn't wait for them, and does without if it must.
    @State private var pairs: [DuplicatePair] = []
    @State private var allPairs = false
    /// The copy to keep, where it isn't the one OneNAS picked: by set.
    @State private var chosen: [String: Int] = [:]
    /// Sets on their way to the Trash.
    @State private var busy: Set<String> = []
    /// The pair of folders whose copies are. Its files are in the sets too, so meanwhile no set
    /// may move: the two could send every copy of a file to the Trash between them.
    @State private var pairing: String?
    @State private var asking = false
    /// Going through every set on the page.
    @State private var run: Run?
    /// Goes up as copies are set aside: what the NAS was asked before that is out of date.
    @State private var changes = 0
    /// The page's sets are all dealt with, and there are more to come.
    @State private var fetching = false
    /// The page is on screen: not under another, and not left.
    @State private var here = true
    /// Tells what was asked for here from what was on another page, see `Tidy.Underway`.
    @State private var page = UUID()
    @State private var said: Said?
    @State private var problem: String?

    /// A set of copies, and the one to keep.
    struct Copies: Identifiable {
        var group: DuplicateSet
        /// How many the NAS counts: more than are here when some are in folders that don't count.
        var counted: Int
        var pick: Tidy.Pick
        /// The NAS marked one of them sensitive, and this account blurs those. They're all one picture.
        var veiled: Bool
        var id: String { group.id }
    }

    /// What the NAS found, as this account's options leave it.
    struct Found {
        var sets: [Copies]
        /// Of every set there is, not only the ones here.
        var total: Int
        var wasted: Int64
        /// Sets that come after these in the NAS's list, which starts with the ones that waste the most.
        var beyond: Int
        /// How many come before them. None of those counts: the next reading starts where they end.
        var before: Int
        /// None counted of all that were looked through for this.
        var noneCounts: Bool
        /// How many days the Trash keeps what's set aside, if the NAS says.
        var trashDays: Int?
        var options: Tidy.Choices

        /// `reply` is the sets `from` one place in the NAS's list `to` another.
        init(_ reply: DuplicateSets, from: Int = 0, to: Int = 100, veil: Tidy.Veil, options: Tidy.Choices) {
            let counted = Dictionary(reply.groups.map { ($0.hash, $0.copies) }, uniquingKeysWith: { a, _ in a })
            sets = Tidy.counted(reply.groups, without: options.exclude).compactMap { group in
                Tidy.pick(from: group.files, keep: options.keep).map { pick in
                    Copies(group: group, counted: counted[group.hash] ?? group.copies, pick: pick,
                           veiled: group.files.contains { veil.covers($0.id, kind: $0.kind) })
                }
            }
            total = reply.totalGroups
            wasted = reply.totalWasted
            trashDays = reply.trashDays
            beyond = max(0, reply.totalGroups - to)
            noneCounts = sets.isEmpty
            // Through to the end without one, it starts over: there may be new ones by then
            before = !noneCounts ? from : beyond > 0 ? to : 0
            self.options = options
        }
    }

    /// How far going through the sets has got.
    private struct Run: Equatable {
        var done = 0
        var of: Int
        /// Told to stop. It does after the set it's on: the NAS sees that one through either way.
        var stops = false
    }

    /// What another page is at. Its files are in the sets here as well: they wait till it's done.
    private var others: [Tidy.Underway.Work] { Tidy.Underway.shared.works(besides: page, on: session.client) }

    var body: some View {
        LoadedView(state: found, retry: { await load() }) { found in
            Upkeep.Scroll {
                Tidy.Waiting(works: others)
                if found.sets.isEmpty, found.total == 0 {
                    nothing("No duplicates found", "Files are hashed as they're processed, so copies show here once OneNAS has been through them.")
                } else {
                    top(found)
                    if !pairs.isEmpty { folders }
                    if !found.sets.isEmpty {
                        if !pairs.isEmpty { SectionHeading("Each set of copies") }
                        sets(found)
                    } else if fetching {
                        ProgressView().frame(maxWidth: .infinity).padding(.vertical, 60)
                    } else if more(found) > 0 {
                        further(found)
                    } else {
                        // The totals count every copy on the NAS, whoever may see it
                        nothing("No duplicates to sort out", found.options.exclude.isEmpty
                                ? "The other copies are in folders your account can't open."
                                : "The other copies are in folders you said never count. You can change that in Options.")
                    }
                }
            }
            .pulledDown { await load(afresh: true) }
        }
        .navigationTitle("Duplicates")
        .navigationBarTitleDisplayMode(.inline)
        .tidyOptions("duplicatesOptions")
        .said($said)
        .problem($problem)
        .sharesTidying(page, problem: $problem) { await load() }
        // Asked again when an option changes: which copy is picked and which folders count are options
        .task(id: Tidy.Choices(session.config)) { await load() }
        .onAppear { here = true }
        .onDisappear {
            here = false
            // Set by set, it could go on for minutes: it ends when the page is left, as on the web
            run?.stops = true
        }
    }

    // ---------------------------------------------------------------- the top

    private func nothing(_ title: String, _ words: String) -> some View {
        EmptyNote(icon: "doc.on.doc", title: title, text: words).padding(.vertical, 32)
    }

    /// An owner who leaves no folder out: every set the NAS has counts.
    private func seesAll(_ found: Found) -> Bool { found.options.exclude.isEmpty && session.config?.me.owner == true }

    /// How many sets there still are when none is left on the page.
    private func more(_ found: Found) -> Int { seesAll(found) ? found.total : found.beyond }

    /// Nothing here to sort out, and more to come: either the next ones couldn't be read, or none
    /// counts of the many that were looked through.
    private func further(_ found: Found) -> some View {
        let n = more(found), lookedOn = found.noneCounts && !seesAll(found)
        let places = found.options.exclude.isEmpty ? "folders your account can't open" : "folders you said never count"
        return Tidy.Further(title: Upkeep.count(n, "more set", "more sets"), icon: "doc.on.doc",
                            text: lookedOn ? "In the first \(found.before.formatted()) the other copies are in \(places)."
                                : n == 1 ? "It couldn't be read." : "They couldn't be read.",
                            button: lookedOn ? "Look further" : "Try again") { Task { await next() } }
    }

    /// The room the extra copies take, what happens to them, and one button for every set below.
    private func top(_ found: Found) -> some View {
        Tidy.Top(value: Words.size(found.wasted) ?? "0 B",
                 words: "reclaimable in \(Upkeep.count(found.total, "set", "sets")) of identical files",
                 note: Self.note(trashDays: found.trashDays, owner: session.config?.me.owner == true)) {
            if let run {
                HStack(spacing: 12) {
                    ProgressView().controlSize(.small)
                    Text(run.stops ? "Stopping after this set…" : "Setting copies aside: \(run.done.formatted()) of \(Upkeep.count(run.of, "set", "sets"))")
                        .font(.subheadline).foregroundStyle(Theme.ink).monospacedDigit()
                    if !run.stops {
                        Button { self.run?.stops = true } label: {
                            Text("Stop").font(.subheadline.weight(.medium)).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                        }
                        .buttonStyle(.borderless)
                        .tint(Theme.shared.accent)
                        .accessibilityIdentifier("duplicatesStop")
                    }
                }
                .frame(minHeight: 44)
            } else if session.canEdit, found.sets.count > 1 {
                Button { asking = true } label: {
                    Text("Keep \(found.options.keep.label) in every set below").multilineTextAlignment(.leading)
                }
                .buttonStyle(.quiet)
                .disabled(!busy.isEmpty || pairing != nil || !others.isEmpty)
                .accessibilityIdentifier("duplicatesAll")
                .confirmationDialog("Keep \(found.options.keep.label) in \(Upkeep.count(found.sets.count, "set", "sets")) and move the rest to the Trash?",
                                    isPresented: $asking, titleVisibility: .visible) {
                    Button("Move to Trash", role: .destructive) { resolveAll(found.sets) }
                } message: {
                    Text(extras(found.sets))
                }
            }
        }
    }

    /// Where the extra copies go, and for how long, in the web app's words. An older NAS doesn't say how long
    /// here: the Trash's own page does.
    nonisolated static func note(trashDays days: Int?, owner: Bool) -> String {
        let back = "Extra copies go to the Trash, a _to_delete folder in your share. Put them back from there, or undo from History."
        guard let days else { return "\(back) How long they stay there is on the Trash's page." }
        guard days > 0 else { return "\(back) Nothing is deleted until \(owner ? "you empty" : "the owner empties") the Trash." }
        return "\(back) Each is deleted for good \(Upkeep.count(days, "day", "days")) after it went in\(owner ? " (change it in \(TrashView.place))" : "")."
    }

    /// How much "the rest" is, and that a copy picked by hand is the one kept in its set.
    private func extras(_ sets: [Copies]) -> String {
        let n = sets.reduce(0) { $0 + $1.group.copies - 1 }, bytes = sets.reduce(Int64(0)) { $0 + $1.group.wasted }
        let mine = sets.filter { kept($0) != $0.pick.id }.count
        return "That's \(Upkeep.count(n, "extra copy", "extra copies")), \(Words.size(bytes) ?? "")."
            + (mine > 0 ? " In \(Upkeep.count(mine, "set", "sets")) the copy you picked is kept instead." : "")
    }

    // ---------------------------------------------------------------- folders with the same files

    /// The first two pairs, or all of them: a dozen are a long way to scroll before the first set.
    @ViewBuilder private var folders: some View {
        SectionHeading("Folders with the same files")
        Text("Pairs of folders holding identical files, across drives too. Setting copies aside moves only the files the other folder also has to the Trash; anything only that folder has stays.")
            .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 14, alignment: .top)], spacing: 14) {
            ForEach(allPairs ? pairs : Array(pairs.prefix(2))) { pair in
                DuplicatePairCard(pair: pair, canEdit: session.canEdit, busy: pairing == pair.id,
                                  waits: run != nil || pairing != nil || !busy.isEmpty || !others.isEmpty) { keep, remove in
                    resolve(pair, keep: keep, remove: remove)
                }
            }
        }
        if pairs.count > 2 { Upkeep.More(total: pairs.count, open: $allPairs).padding(.horizontal, 4) }
    }

    private func resolve(_ pair: DuplicatePair, keep: String, remove: String) {
        guard run == nil, pairing == nil, busy.isEmpty, others.isEmpty else { return }
        pairing = pair.id
        Task {
            await Tidy.Underway.shared.during("Setting aside copies in \(remove.isEmpty ? "the top folder" : "“\(remove)”")…", by: page, on: session.client) {
                var all: (result: DuplicateResult, unlisted: Int, trouble: (any Error)?)?
                let failed = await session.attempt {
                    all = await $0.resolveDuplicateFolders(pair, keep: keep, remove: remove)
                    if let trouble = all?.trouble { throw trouble }
                }
                guard let all else { return failed }
                changes += 1
                if !all.result.moved.isEmpty {
                    said = Said("Set aside \(Upkeep.count(all.result.moved.count, "copy", "copies"))", see: .trash, me: session.config?.me)
                }
                // Some may be in the Trash by now: a set at a time, from further down this page
                let rest = all.trouble == nil && all.unlisted > 0 ? "OneNAS doesn't list \(all.unlisted.formatted()) of them as copies any more, so nothing was done with \(all.unlisted == 1 ? "it" : "those")." : nil
                let words = [stuck(all.result.failed.count, all.result.failed.first?.error), rest, failed].compactMap { $0 }
                if words.isEmpty, all.trouble == nil { withAnimation(.snappy) { pairs.removeAll { $0.id == pair.id } } }
                return words.isEmpty ? nil : words.joined(separator: "\n")
            }
            // The sets have changed with it, so they wait until they've been read again. Not for the
            // folders as well: those take the NAS longer.
            await loadSets()
            pairing = nil
            await loadPairs()
        }
    }

    // ---------------------------------------------------------------- each set of copies

    @ViewBuilder private func sets(_ found: Found) -> some View {
        // One card to a set, side by side where there's room: each is its own decision.
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 14, alignment: .top)], spacing: 14) {
            ForEach(found.sets) { copies in
                DuplicateSetCard(copies: copies, kept: kept(copies), canEdit: session.canEdit, busy: busy.contains(copies.id),
                                 waits: run != nil || pairing != nil || busy.contains(copies.id) || !others.isEmpty,
                                 pick: { chosen[copies.id] = $0 },
                                 resolve: { resolve(copies) })
            }
        }
        if found.beyond > 0 {
            Tidy.Rest(text: "These take the most room. \(found.beyond.formatted()) more \(found.beyond == 1 ? "shows" : "show") once these are sorted out.")
        }
    }

    /// The copy a set keeps: the one picked here, or else OneNAS's pick.
    private func kept(_ copies: Copies) -> Int {
        guard let mine = chosen[copies.id], copies.group.files.contains(where: { $0.id == mine }) else { return copies.pick.id }
        return mine
    }

    /// Sends one set's extra copies to the Trash.
    private func resolve(_ copies: Copies) {
        guard run == nil, pairing == nil, !busy.contains(copies.id), others.isEmpty else { return }
        busy.insert(copies.id)
        Task {
            let trouble = await Tidy.Underway.shared.during("Moving extra copies to the Trash…", by: page, on: session.client) {
                let (result, failed, _) = await setAside(copies)
                guard let result else { return failed }
                if !result.moved.isEmpty {
                    said = Said("Moved \(Upkeep.count(result.moved.count, "file", "files")) to the Trash", see: .trash, me: session.config?.me)
                }
                return stuck(result.failed.count, result.failed.first?.error)
            }
            // What went wrong may be that the files have changed since the page was read
            if found.value?.sets.isEmpty == true { await next() } else if trouble != nil { await load() }
        }
    }

    /// Goes through the sets one after another, as the web app does, until they're done, the NAS
    /// stops answering, or it's told to stop.
    private func resolveAll(_ sets: [Copies]) {
        guard run == nil, pairing == nil, busy.isEmpty, others.isEmpty else { return }
        run = Run(of: sets.count)
        Task {
            var moved = 0
            await Tidy.Underway.shared.during("Moving extra copies to the Trash…", by: page, on: session.client) {
                var left = 0
                var why: String?, end: String?
                for copies in sets {
                    if run?.stops != false { break }
                    let (result, failed, isOne) = await setAside(copies)
                    if let result {
                        moved += result.moved.count
                        left += result.failed.count
                        why = why ?? result.failed.first?.error
                    } else if let failed, !isOne, !session.away {
                        // Not this one: the others may be fine
                        left += copies.group.copies - 1
                        why = why ?? failed
                    } else {
                        // Signed out, nothing answers, or its list has one file for two: it's no use, or
                        // no good, to ask for the next
                        end = failed
                        break
                    }
                    run?.done += 1
                }
                let words = [stuck(left, why), end].compactMap { $0 }
                return words.isEmpty ? nil : words.joined(separator: "\n")
            }
            run = nil
            if moved > 0 { said = Said("Moved \(Upkeep.count(moved, "extra copy", "extra copies")) to the Trash", see: .trash, me: session.config?.me) }
            // Left meanwhile, it's read when it's next opened
            if here { await next() }
        }
    }

    /// One set: keeps its copy, sends the others to the Trash, and takes the set off the page.
    /// `isOne`: they were one file, listed twice.
    private func setAside(_ copies: Copies) async -> (result: DuplicateResult?, failed: String?, isOne: Bool) {
        busy.insert(copies.id)
        var result: DuplicateResult?, isOne = false
        let failed = await session.attempt {
            do {
                result = try await $0.resolveDuplicates(copies.group, keep: kept(copies))
            } catch let twice as Tidy.ListedTwice {
                isOne = true
                throw twice
            }
        }
        busy.remove(copies.id)
        // When none would move the set stays, to be tried again
        if let result, !result.moved.isEmpty || result.failed.isEmpty, var now = found.value {
            changes += 1
            let stays = Set([kept(copies)] + result.failed.map(\.id))
            Asking.Talk.shared.drop(Set(copies.group.files.map(\.id)).subtracting(stays))
            now.sets.removeAll { $0.id == copies.id }
            now.wasted = max(0, now.wasted - Int64(result.moved.count) * copies.group.size)
            // Copies in folders that don't count are still copies to the NAS
            if copies.counted - result.moved.count <= 1 { now.total = max(0, now.total - 1) }
            chosen[copies.id] = nil
            withAnimation(.snappy) { found = .here(now) }
        }
        return (result, failed, isOne)
    }

    /// "2 copies couldn't be moved: …", with the NAS's reason for the first.
    private func stuck(_ n: Int, _ why: String?) -> String? {
        guard n > 0 else { return nil }
        return "\(Upkeep.count(n, "copy", "copies")) couldn't be moved" + (why.map { ": \($0)" } ?? ".")
    }

    // ---------------------------------------------------------------- loading

    /// The sets first, then the folders, as on the web: folders take the NAS longer to work out.
    private func load(afresh: Bool = false) async {
        await loadSets(afresh: afresh)
        await loadPairs()
    }

    /// Reads the sets, from where the ones on the page start, or from the top when that's wanted or
    /// the options have changed what counts. Going through every set reads them itself once it's done.
    private func loadSets(afresh: Bool = false) async {
        guard run == nil else { return }
        let options = Tidy.Choices(session.config), mode = session.config?.sensitiveMode ?? .blur
        let start = afresh || found.value?.options != options ? 0 : found.value?.before ?? 0
        await session.load($found, round: $round) { client in
            while true {
                let before = changes
                async let veil = client.veil(for: mode)
                let (reply, from, to) = try await client.duplicates(from: start, without: options.exclude)
                let made = Found(reply, from: from, to: to, veil: await veil, options: options)
                if run != nil { throw CancellationError() }
                // Copies set aside while the NAS was answering are still in what it said
                if changes == before { return made }
            }
        }
    }

    /// Reads the folders with the same files. What was here stays when they can't be had, and when
    /// copies were set aside while the NAS was working them out it's asked again.
    private func loadPairs() async {
        while run == nil, found.value != nil, !session.away, !Task.isCancelled {
            let before = changes
            var got: DuplicateFolders?
            _ = await session.attempt { got = try await $0.duplicateFolders() }
            guard let got, !Task.isCancelled else { return }
            if changes == before { return withAnimation(.snappy) { pairs = Array(got.pairs.prefix(12)) } }
        }
    }

    /// Reads the page again after its sets were dealt with, for the ones that come next.
    private func next() async {
        fetching = true
        await loadSets()
        fetching = false
        await loadPairs()
    }
}

// MARK: - One set of copies

/// Files that are all the same: how many and how big, where each one is, and which is kept.
private struct DuplicateSetCard: View {
    var copies: DuplicatesView.Copies
    var kept: Int
    var canEdit: Bool
    /// This set is on its way to the Trash.
    var busy: Bool
    /// Something is, this set or all of them: nothing here can be tapped until it's done.
    var waits: Bool
    var pick: (Int) -> Void
    var resolve: () -> Void
    /// How many copies are listed: a set can have thousands.
    @State private var most = 5

    var body: some View {
        let group = copies.group
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                // They're all the same picture: one is enough
                if let file = group.files.first(where: { $0.id == copies.pick.id }) { ItemThumb(item: item(file), size: 48) }
                VStack(alignment: .leading, spacing: 2) {
                    Text(Upkeep.count(group.copies, "copy", "copies")).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                    Text("\(Words.size(group.size) ?? "") each · frees \(Words.size(group.wasted) ?? "")")
                        .font(.footnote).foregroundStyle(Theme.muted)
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
            }
            VStack(spacing: 0) {
                ForEach(shown) { file in
                    CardDivider()
                    row(file)
                }
            }
            if shown.count < group.files.count {
                TextButton(group.files.count - shown.count > 50 ? "Show 50 more of \(group.files.count.formatted())" : "Show all \(group.files.count.formatted())",
                           small: true) {
                    withAnimation(.snappy) { most += 50 }
                }
            }
            if canEdit {
                CardDivider()
                VStack(alignment: .leading, spacing: 10) {
                    Text("The selected copy is kept.").font(.footnote).foregroundStyle(Theme.muted)
                    Button(action: resolve) {
                        HStack(spacing: 8) {
                            if busy { ProgressView().controlSize(.small) }
                            Text(group.copies == 2 ? "Move the extra to the Trash" : "Move \((group.copies - 1).formatted()) extras to the Trash")
                        }
                    }
                    .buttonStyle(.quiet)
                    .disabled(waits)
                    .accessibilityIdentifier("duplicatesResolve")
                }
            }
        }
        .card(padding: 14)
    }

    /// The first few copies, and always the one that's kept.
    private var shown: [DuplicateFile] {
        let files = copies.group.files
        guard files.count > most + 1 else { return files }
        let first = files.prefix(most)
        guard !first.contains(where: { $0.id == kept }), let keeper = files.first(where: { $0.id == kept }) else { return Array(first) }
        return first.dropLast() + [keeper]
    }

    private func item(_ file: DuplicateFile) -> Item {
        Item(id: file.id, path: file.path, name: Upkeep.name(file.path), ext: file.ext, kind: file.kind, size: copies.group.size, mtime: file.mtime,
             sensitive: copies.veiled)
    }

    @ViewBuilder private func row(_ file: DuplicateFile) -> some View {
        let one = item(file)
        HStack(spacing: 4) {
            if canEdit {
                Button { pick(file.id) } label: {
                    HStack(alignment: .top, spacing: 10) {
                        PickMark(picked: file.id == kept ? .yes : .no, oneOnly: true)
                        facts(file, one)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(waits)
                .accessibilityAddTraits(file.id == kept ? .isSelected : [])
                .accessibilityHint(file.id == kept ? "" : "Keeps this one")
            } else {
                facts(file, one).accessibilityElement(children: .combine)
            }
            Tidy.Look(title: "View", item: one)
        }
        .padding(.vertical, 8)
    }

    /// What a copy is called, where it is and from when. OneNAS's pick says why it's the one.
    private func facts(_ file: DuplicateFile, _ item: Item) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(item.name).foregroundStyle(Theme.ink).lineLimit(2).truncationMode(.middle)
            // The folder is what tells copies apart: it's never cut to a line
            Text(Upkeep.place(item.folder)).font(.footnote).foregroundStyle(Theme.muted)
            Flow(spacing: 8, lineSpacing: 5) {
                if let day = Words.day(file.mtime) { Text(day).font(.footnote).foregroundStyle(Theme.muted) }
                if file.id == copies.pick.id {
                    if file.id == kept { Chip(text: copies.pick.why) } else { OutlineChip(text: copies.pick.why) }
                }
            }
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Two folders with the same files

/// A pair of folders that hold some of the same files, and the two ways to have them once.
private struct DuplicatePairCard: View {
    var pair: DuplicatePair
    var canEdit: Bool
    /// One of the two is on its way to the Trash.
    var busy: Bool
    var waits: Bool
    var resolve: (_ keep: String, _ remove: String) -> Void
    @State private var keepingFirst = false
    @State private var keepingSecond = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(Upkeep.count(pair.files, "file", "files")) in both").font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                    Text("\(Words.size(pair.bytes) ?? "") · \(Tidy.relation(pair))").font(.footnote).foregroundStyle(Theme.muted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                if busy { ProgressView().controlSize(.small) }
            }
            VStack(spacing: 0) {
                folder(pair.a, files: pair.aFiles)
                CardDivider(inset: 12)
                folder(pair.b, files: pair.bFiles)
            }
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            if canEdit {
                VStack(alignment: .leading, spacing: 0) {
                    way("Keep the first; set aside the second's copies", asking: $keepingFirst, keep: pair.a, remove: pair.b)
                    CardDivider()
                    way("Keep the second; set aside the first's copies", asking: $keepingSecond, keep: pair.b, remove: pair.a)
                }
                .padding(.bottom, -8)
            }
        }
        .card(padding: 14)
    }

    private func folder(_ path: String, files: Int) -> some View {
        NavigationLink(value: Route.folder(path)) {
            HStack(spacing: 10) {
                Image(systemName: "folder").font(.subheadline).foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(path.isEmpty ? "(top folder)" : path).font(.subheadline).foregroundStyle(Theme.ink)
                    Text(Upkeep.count(files, "file", "files")).font(.footnote).foregroundStyle(Theme.muted)
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 4)
                Chevron()
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
    }

    private func way(_ title: String, asking: Binding<Bool>, keep: String, remove: String) -> some View {
        Button { asking.wrappedValue = true } label: {
            Text(title)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(Theme.shared.accent)
                .multilineTextAlignment(.leading)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(waits)
        .opacity(waits ? 0.45 : 1)
        .confirmationDialog("Move the files in “\(remove.isEmpty ? "the top folder" : remove)” that “\(keep.isEmpty ? "the top folder" : keep)” also has to the Trash? Files only it has stay.",
                            isPresented: asking, titleVisibility: .visible) {
            Button("Move to Trash", role: .destructive) { resolve(keep, remove) }
        }
    }
}
