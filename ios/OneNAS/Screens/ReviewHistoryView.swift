import SwiftUI

/// What was decided in Review, newest first, and ways to take decisions back: one, those that are
/// ticked, or all that match. The web app's History tab.
struct ReviewHistoryView: View {
    @Environment(Session.self) private var session
    @State private var history: Loaded<Shown> = .waiting
    @State private var round = Round()
    @State private var query = Query()
    /// What was last asked for: a list for something else isn't shown while the new one is on its way.
    @State private var asked: Query?
    /// The filter as it's being typed.
    @State private var typed = ""
    /// How many decisions there are of each kind, as the NAS last said. They and the choices stay on
    /// the page while a list loads.
    @State private var counts: [String: Int]?
    @State private var picks = Upkeep.Picks<Int>()
    @State private var problem: String?
    @State private var said: Said?
    @State private var fetching = false

    /// Which decisions are listed.
    private struct Query: Hashable {
        /// "approved", "rejected" or "failed"; "" is every decision.
        var status = ""
        /// Words in the path a file had or was to get.
        var words = ""
    }

    /// The decisions as the page lists them.
    private struct Shown {
        var list: ReviewHistory
        /// The last hundred came back full: there may be older ones.
        var more: Bool
        /// How much the NAS had answered when they were asked for, see `Filing.Underway`.
        var asOf: Int
    }

    private var underway: Filing.Underway { .of(.review, session) }

    /// The page as a whole: there once the NAS has answered, whatever list is loaded after that.
    private var page: Loaded<[String: Int]> {
        if let counts { return .here(counts) }
        if case .failed(let why) = history { return .failed(why) }
        return .waiting
    }

    /// The list, but not under a choice it wasn't asked for with.
    private var listed: Loaded<Shown> { asked == query ? history : .waiting }

    /// What can be ticked: decisions that can be taken back, and that the NAS isn't at already.
    private var free: [ReviewDecision] {
        guard session.canEdit, let shown = listed.value else { return [] }
        return shown.list.rows.filter { $0.canUndo == true && !isHeld($0, shown) }
    }

    /// The NAS is taking it back, or has since the list was read.
    private func isHeld(_ row: ReviewDecision, _ shown: Shown) -> Bool {
        if underway.holds(row.id, asOf: shown.asOf) { return true }
        return switch underway.atMany {
        case .decided: true
        case .these(let ids): ids.contains(row.id)
        default: false
        }
    }

    var body: some View {
        LoadedView(state: page, retry: load) { counts in
            Upkeep.Scroll(most: 760) {
                choices(counts).stepsBack(while: picks.isOn)
                Filing.TakesLong(underway: underway, words: "Going through the decisions.")
                LoadedPart(state: listed, retry: load) { list($0) }
            }
            .scrollDismissesKeyboard(.immediately)
            .pulledDown { await load() }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if !picks.isOn, !free.isEmpty {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Select") { picks.start() }
                        .disabled(underway.isBusy)
                        .accessibilityIdentifier("reviewHistorySelect")
                }
            }
        }
        .problem($problem)
        .said($said)
        .picking($picks, from: free.map(\.id), title: "History", id: "reviewHistory") { bar }
        .follows(underway, by: "\(query)", problem: $problem, load: load)
    }

    private func choices(_ counts: [String: Int]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Undo an approval to move the file back; undo a rejection to see the suggestion again.")
                .font(.footnote).foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            Upkeep.Choice(name: "Show", value: $query.status, options: Self.options(counts))
                .accessibilityIdentifier("reviewHistoryShow")
            Filing.WordsField(prompt: "Filter by folder or name", name: "Filter History by folder or name", typed: $typed, most: 300,
                              id: "reviewHistoryWords") { query.words = typed.trimmingCharacters(in: .whitespaces) }
                .frame(maxWidth: 420)
        }
    }

    @ViewBuilder private func list(_ shown: Shown) -> some View {
        if shown.list.rows.isEmpty {
            CardEmpty(icon: "clock.arrow.circlepath", text: query == Query() ? "No decisions yet." : "Nothing matches.").card()
        } else {
            Upkeep.Rows(items: shown.list.rows, inset: 70) { row in
                DecisionRow(row: row, canEdit: session.canEdit, busy: isHeld(row, shown), picked: picks.isOn ? picks.has(row.id) : nil,
                            undo: { undo(row) }, pick: { picks.tap(row.id) })
            }
            if shown.more {
                PagingButton(busy: fetching) { Task { await older() } }
            }
        }
    }

    /// Those that are ticked, and all that the page would go on to list: the web's two buttons over
    /// the list, each with its question.
    private var bar: some View {
        let ticked = free.filter { picks.has($0.id) }, shown = listed.value, all = shown?.list.total ?? 0
        return Group {
            AskingButton(question: Filing.undoQuestion(decisions: ticked.count, moves: ticked.filter(\.isMoved).count),
                         yes: "Undo \(ticked.count.formatted())") { undo(ticked.map(\.id)) } label: {
                FilesExtra.BulkLabel(title: "Undo", icon: "arrow.uturn.backward")
            }
            .accessibilityLabel("Undo \(Upkeep.count(ticked.count, "decision", "decisions"))")
            .accessibilityIdentifier("reviewHistoryUndo")
            .disabled(ticked.isEmpty)
            // How many of them moved a file isn't known: only the kinds that have none are. It always
            // asks, and about what's listed now: that may be more by the time it's answered
            Upkeep.MayAskButton(asks: true, question: Filing.undoQuestion(decisions: all, moves: query.status.isEmpty || query.status == "approved" ? nil : 0),
                                yes: "Undo all \(all.formatted())") { undoAll(shown) } label: {
                FilesExtra.BulkLabel(title: "Undo all \(all.formatted())\(query.words.isEmpty ? "" : " matching")", icon: "arrow.uturn.backward.circle")
            }
            .accessibilityIdentifier("reviewHistoryUndoAll")
            .disabled(all == 0)
        }
        .buttonStyle(FilesExtra.BulkPress())
        .disabled(underway.isBusy)
    }

    /// The web app's filter, each choice with how many there are.
    nonisolated static func options(_ counts: [String: Int]) -> [(value: String, label: String)] {
        func n(_ status: String) -> String { (counts[status] ?? 0).formatted() }
        return [("", "All (\(counts.values.reduce(0, +).formatted()))"), ("approved", "Approved (\(n("approved")))"),
                ("rejected", "Rejected (\(n("rejected")))"), ("failed", "Failed (\(n("failed")))")]
    }

    // ---------------------------------------------------------------- taking back

    private func undo(_ row: ReviewDecision) {
        let underway = underway
        Task {
            var movedBack = false
            guard await underway.one(row.id, { movedBack = try await $0.reopen(row.id) }) else { return }
            said = Said(movedBack ? "Moved back. It's waiting in Review again." : "It's waiting in Review again.")
        }
    }

    private func undo(_ ids: [Int]) { undo(.these(ids), ids) { try await $0.reopen(ids) } }

    /// All that match. When the page lists every one of them it's those, and nothing that was decided since.
    private func undoAll(_ shown: Shown?) {
        if let shown, !shown.more { return undo(shown.list.rows.map(\.id)) }
        let query = query
        // The NAS says how many it was and not which: what's listed waits for the list as it is then
        undo(.decided, free.map(\.id)) { try await $0.reopen(status: query.status, words: query.words) }
    }

    /// Many at once. One that can't be taken back is passed over, and said.
    private func undo(_ which: Filing.Underway.Many, _ ids: [Int], _ work: @escaping (OneNASClient) async throws -> Filing.Reopened) {
        let underway = underway
        picks.stop()
        Task {
            var result: Filing.Reopened?
            _ = await underway.many(which) { c in
                result = try await work(c)
                return (ids, nil)
            }
            if let result { said = Said(Filing.reopened(result)) }
        }
    }

    // ---------------------------------------------------------------- loading

    private func load() async {
        let query = query, asOf = underway.answers
        if asked != query {
            if asked != nil { history = .waiting }
            asked = query
        }
        await session.load($history, round: $round) {
            let list = try await $0.decisions(status: query.status, words: query.words)
            // Something else was chosen meanwhile. Its own list may have been called off with the page,
            // and this one isn't to stand in for it
            guard asked == query else { throw CancellationError() }
            return Shown(list: list, more: list.rows.count == 100, asOf: asOf)
        }
        guard let now = history.value else { return }
        counts = now.list.counts
        picks.keep(free.map(\.id))
    }

    /// The next hundred, under the ones already here.
    private func older() async {
        // Another choice was made, and its list is on its way: this one won't be here to add to
        guard let was = listed.value else { return }
        let query = query, have = was.list.rows.map(\.id)
        fetching = true
        var next: ReviewHistory?
        problem = await session.attempt { next = try await $0.decisions(status: query.status, words: query.words, offset: have.count) }
        fetching = false
        // They go under the rows they were asked for. The list may have been read again since
        guard let next, query == self.query, var now = listed.value, now.list.rows.map(\.id) == have else { return }
        now.list = ReviewHistory(rows: now.list.rows + next.rows.filter { !have.contains($0.id) }, counts: next.counts, total: next.total)
        now.more = next.rows.count == 100
        history = .here(now)
    }
}

private extension ReviewDecision {
    /// The file is where Review sent it.
    var isMoved: Bool { status == "approved" && undoneAt == nil }
}

/// One decision: the file, what was decided and when, where it went, and the way back. While several
/// are being picked the whole row is for ticking.
private struct DecisionRow: View {
    var row: ReviewDecision
    var canEdit: Bool
    var busy: Bool
    /// Whether it's ticked. Nil while nothing is being picked.
    var picked: Bool?
    var undo: () -> Void
    var pick: () -> Void

    private var path: String { row.isMoved ? row.toPath : row.fromPath }

    var body: some View {
        if let picked {
            Button(action: pick) { face.contentShape(Rectangle()) }
                .buttonStyle(.plain)
                // One that can't be taken back can't be ticked
                .stepsBack(while: busy || row.canUndo != true)
                .accessibilityAddTraits(picked ? .isSelected : [])
        } else {
            face
        }
    }

    private var face: some View {
        HStack(alignment: .top, spacing: 12) {
            if let picked { PickMark(picked: picked ? .yes : .no).padding(.top, 10) }
            thumb
            VStack(alignment: .leading, spacing: 5) {
                Text(Upkeep.name(path)).foregroundStyle(Theme.ink).lineLimit(2, large: nil)
                Flow(spacing: 6, lineSpacing: 4) {
                    ToneChip(text: Self.word(row.status), tone: row.status == "failed" ? .over : .quiet)
                    if let when = Upkeep.dayTime(row.decidedAt) {
                        Text(when).font(.footnote).foregroundStyle(Theme.muted)
                    }
                    if let back = Upkeep.dayTime(row.undoneAt) {
                        Text("· moved back \(back)").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                Text("\(row.fromPath) → \(row.toPath)").font(.footnote).foregroundStyle(Theme.muted)
                    .lineLimit(3, large: nil).truncationMode(.middle)
                if let error = row.error, !error.isEmpty {
                    Text(error).font(.footnote).foregroundStyle(Theme.warn)
                }
                if row.canUndo == true, canEdit {
                    if picked == nil { back }
                } else if row.hasPending == true {
                    Text("Has a newer suggestion").font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .multilineTextAlignment(.leading)
            .wordsColumn()
        }
        .cardRow()
    }

    @ViewBuilder private var thumb: some View {
        if let id = row.itemId {
            let item = Item(id: id, path: path, name: Upkeep.name(path), ext: row.ext, kind: row.kind, sensitive: row.sensitive)
            if picked == nil {
                NavigationLink(value: Route.item(item)) { ItemThumb(item: item, asksMark: true) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open \(Upkeep.name(path))")
            } else {
                ItemThumb(item: item, asksMark: true)
            }
        } else {
            IconTile(icon: "doc", size: 44, color: Theme.muted)
        }
    }

    private var back: some View {
        Filing.Buttons(busy: busy) {
            // Only a move is asked about first, as on the web
            if row.isMoved {
                AskingButton("Undo move", question: "Move this file back where it was and put the suggestion back in Review?",
                             yes: "Undo move", action: undo)
            } else {
                Button("Back to Review", action: undo)
            }
        }
    }

    nonisolated static func word(_ status: String) -> String {
        switch status {
        case "approved": "Approved"
        case "rejected": "Rejected"
        case "failed": "Failed"
        default: status
        }
    }
}
