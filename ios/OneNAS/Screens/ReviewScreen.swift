import SwiftUI

/// Where OneNAS would like to file things, as the web app's Review: how many are waiting, the
/// folders they'd go to, and each suggestion with its reason and how sure OneNAS is. Say yes, no,
/// or somewhere else, to one file or to a whole folder's worth. Opened on one folder (as Home's
/// card opens it on the web), it shows that folder's suggestions alone.
struct ReviewScreen: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// The folder the suggestions shown would go to ("" is the top folder). Nil is everything.
    var group: String? = nil
    @State private var review: Loaded<Review> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    @State private var elsewhere: QueueRow?
    @State private var allGroups = false
    /// This is the page that's looked at: nothing has been opened over it.
    @State private var onScreen = false
    /// The NAS has been at many files for a moment now, so the page says why its buttons wait. Not
    /// sooner: with a few files it answers at once, and the words would only make the page jump.
    @State private var takesLong = false

    struct Review {
        var rows: [QueueRow]
        /// Nil when the NAS didn't say: the page still works from the rows.
        var groups: SuggestionGroups?
        /// How much the NAS had answered when this was asked for, see `Filing.Underway`.
        var asOf: Int
    }

    /// What's being decided, on whichever of Review's pages it was asked for: those buttons wait.
    private var underway: Filing.Underway { .of(.review, session) }

    /// Something that decides many files at once, waiting for a yes.
    private enum Ask: Hashable {
        case everything(Int)
        case folder(String, n: Int, approve: Bool)
    }

    var body: some View {
        LoadedView(state: review, retry: load) { review in
            let total = group == nil ? (review.groups?.total ?? review.rows.count) : review.rows.count
            Upkeep.Scroll {
                if review.rows.isEmpty && total == 0 {
                    nothing
                } else {
                    if let group { folderHeader(group, review) } else { header(total, review) }
                    if group == nil, let groups = review.groups, !groups.groups.isEmpty { groupsCard(groups, review) }
                    if !review.rows.isEmpty {
                        let most = group == nil ? total : waiting(in: group ?? "", review)
                        Upkeep.Heading(text: most > review.rows.count ? "Most confident first (top \(review.rows.count.formatted()))" : "Most confident first")
                        // One card to a suggestion, side by side where there's room: each is its own decision.
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 14, alignment: .top)], spacing: 14) {
                            ForEach(review.rows) { row in
                                SuggestionCard(row: row, canEdit: session.canEdit, busy: underway.holds(row.id, asOf: review.asOf),
                                               waits: underway.atMany?.has(row.id, to: Upkeep.folder(row.toPath)) == true,
                                               approve: { decide(row) { try await $0.approve(row.id, to: row.toPath) } },
                                               elsewhere: { elsewhere = row },
                                               reject: { decide(row) { try await $0.reject(row.id) } })
                            }
                        }
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Review")
        .toolbar {
            if underway.atMany != nil {
                ToolbarItem(placement: .topBarTrailing) { ProgressView() }
            }
            ToolbarItem(placement: .topBarTrailing) {
                NavigationLink("History") { ReviewHistoryView() }
                    .accessibilityIdentifier("reviewHistory")
            }
        }
        .sheet(item: $elsewhere) { row in
            FolderPicker(title: "Move to", action: "Move here") { folder in
                decide(row) { try await $0.approve(row.id, to: folder + "/" + (row.toPath as NSString).lastPathComponent) }
            }
        }
        .problem($problem)
        .follows(underway, problem: $problem, load: load)
        .onAppear { onScreen = true }
        .onDisappear { onScreen = false }
        .task(id: underway.atMany) {
            takesLong = false
            guard underway.atMany != nil else { return }
            try? await Task.sleep(for: .seconds(1))
            if !Task.isCancelled { takesLong = true }
        }
    }

    // ---------------------------------------------------------------- the headings

    private var nothing: some View {
        ContentUnavailableView("Nothing to review", systemImage: "checkmark.circle",
                               description: Text(group == nil ? "When OneNAS isn't sure where a file belongs, it asks here."
                                                              : "Nothing is waiting to go to this folder now."))
            .frame(maxWidth: .infinity)
            .padding(.vertical, 60)
    }

    /// Everything that's waiting: the number, the web app's promise, and one button for all of it.
    private func header(_ total: Int, _ review: Review) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 0) {
                Text(total.formatted()).font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                Text(total == 1 ? "filing suggestion waiting" : "filing suggestions waiting")
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("reviewTotal")
            Text("Nothing moves until you approve it, and every move can be undone in History.")
                .font(.footnote).foregroundStyle(Theme.muted)
            if session.canEdit, total > 1 {
                button("Approve all \(total.formatted())", asks: .everything(total), about: review)
                    .buttonStyle(.bordered)
                    .disabled(underway.isBusy)
                    .accessibilityIdentifier("reviewApproveAll")
            }
            if takesLong, underway.atMany != nil { goingThrough }
        }
        .padding(.bottom, 4)
    }

    /// Why those buttons wait: with a thousand files that can be many minutes.
    private var goingThrough: some View {
        Text("Going through the files you decided on. With many or big ones this takes a while, and it goes on if you leave this page.")
            .font(.footnote).foregroundStyle(Theme.muted)
    }

    /// One folder's worth: where they'd go, how many and how sure, and yes or no to all of them.
    private func folderHeader(_ key: String, _ review: Review) -> some View {
        let n = waiting(in: key, review)
        let sure = review.groups?.groups.first { ($0.key ?? "") == key }?.avgConf
        return VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text("Where they'd go").font(.footnote).foregroundStyle(Theme.muted)
                Text(Self.label(key)).font(.title2.weight(.bold)).foregroundStyle(Theme.ink).lineLimit(3)
                Text([Upkeep.count(n, "file", "files"), sure.map { "\(Int(($0 * 100).rounded()))% sure" }].compactMap { $0 }.joined(separator: " · "))
                    .font(.subheadline).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            if session.canEdit {
                Upkeep.Flow(spacing: 8, lineSpacing: 0) {
                    button("Approve \(n.formatted())", asks: .folder(key, n: n, approve: true), about: review)
                        .buttonStyle(.primary)
                    button("Reject", asks: .folder(key, n: n, approve: false), about: review)
                        .buttonStyle(.doorLink)
                        .opacity(underway.isBusy ? 0.45 : 1)
                }
                .disabled(underway.isBusy)
            }
            if takesLong, underway.atMany != nil { goingThrough }
        }
        .padding(.bottom, 4)
    }

    /// How many are waiting to go to a folder: what the NAS counted, or else what it sent.
    private func waiting(in key: String, _ review: Review) -> Int {
        review.groups?.groups.first { ($0.key ?? "") == key }?.n ?? review.rows.count
    }

    /// A folder's name where suggestions are grouped by it: the top folder has none of its own.
    nonisolated static func label(_ key: String?) -> String {
        guard let key, !key.isEmpty else { return "(top folder)" }
        return key
    }

    // ---------------------------------------------------------------- by where they'd go

    private func groupsCard(_ groups: SuggestionGroups, _ review: Review) -> some View {
        let all = groups.groups
        return TitledCard(title: "Where they'd go", note: Upkeep.count(all.count, "folder", "folders")) {
            Upkeep.Lines(leading: false) {
                ForEach(allGroups ? all : Array(all.prefix(6)), id: \.self) { one in groupRow(one, review) }
            }
            if all.count > 6 { Upkeep.More(total: all.count, open: $allGroups) }
            if all.count >= 200 {
                Text("Showing the 200 biggest groups.").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
    }

    private func groupRow(_ one: SuggestionGroup, _ review: Review) -> some View {
        let key = one.key ?? ""
        return VStack(alignment: .leading, spacing: 8) {
            NavigationLink(value: Route.reviewGroup(key)) {
                HStack(alignment: .top, spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Self.label(one.key)).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                            .lineLimit(2).truncationMode(.middle).multilineTextAlignment(.leading)
                        if !one.examples.isEmpty {
                            Text(one.examples.joined(separator: ", ")).font(.footnote).foregroundStyle(Theme.muted)
                                .lineLimit(1).truncationMode(.middle)
                        }
                    }
                    Spacer(minLength: 6)
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(Upkeep.count(one.n, "file", "files")).font(.subheadline).foregroundStyle(Theme.ink)
                        if let sure = one.avgConf {
                            Text("\(Int((sure * 100).rounded()))% sure").font(.footnote).foregroundStyle(Theme.muted)
                        }
                    }
                    .lineLimit(1)
                    .layoutPriority(1)
                    Chevron().padding(.top, 3)
                }
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            if session.canEdit {
                Upkeep.Flow(spacing: 6, lineSpacing: 0) {
                    button("Approve \(one.n.formatted())", asks: .folder(key, n: one.n, approve: true), about: review)
                        .buttonStyle(.bordered)
                    button("Reject", asks: .folder(key, n: one.n, approve: false), about: review)
                        .buttonStyle(.doorLink)
                        .opacity(underway.isBusy ? 0.45 : 1)
                }
                .font(.subheadline)
                .controlSize(.small)
                .disabled(underway.isBusy)
                // The finger's room around Reject is taken from the spacing around the row
                .padding(.vertical, -7)
            }
        }
    }

    // ---------------------------------------------------------------- deciding

    /// A button that decides many files at once, once its question is answered. The answer is about
    /// `review`, what the page listed when it asked.
    private func button(_ title: String, asks ask: Ask, about review: Review) -> some View {
        let yes = switch ask {
        case .everything(let n): "Approve all \(n.formatted())"
        case .folder(_, let n, let approve): approve ? "Approve \(n.formatted())" : "Reject \(n.formatted())"
        }
        return AskingButton(title, question: question(ask), yes: yes) { answer(ask, about: review) }
    }

    /// The web app's questions, word for word but for the quotes and for a single file.
    private func question(_ ask: Ask) -> String {
        switch ask {
        case .everything(let n):
            "Move all \(n.formatted()) files to their suggested locations? You can undo each move in History."
        case .folder(let key, let n, let approve):
            switch (approve, n) {
            case (true, 1): "Move 1 file in “\(Self.label(key))” to its suggested location? You can undo the move in History."
            case (true, _): "Move \(n.formatted()) files in “\(Self.label(key))” to their suggested locations? You can undo each move in History."
            case (false, 1): "Reject the suggestion for 1 file in “\(Self.label(key))”?"
            case (false, _): "Reject the suggestions for \(n.formatted()) files in “\(Self.label(key))”?"
            }
        }
    }

    private func answer(_ ask: Ask, about review: Review) {
        switch ask {
        case .everything(let n): decide(Self.asked(about: n, to: nil, in: review.rows), approve: true)
        case .folder(let key, let n, let approve): decide(Self.asked(about: n, to: key, in: review.rows), approve: approve)
        }
    }

    /// Many at once. On one folder's own page there's nothing left to show after it, so the page
    /// goes back where it came from.
    private func decide(_ which: Filing.Underway.Many, approve: Bool) {
        let underway = underway, action = approve ? "approve" : "reject"
        Task {
            let went = await underway.many(which) { c in
                let result = switch which {
                case .these(let ids): try await c.bulk(action, ids: ids)
                case .folder(let folder): try await c.bulk(action, group: folder)
                case .everything: try await c.bulkAll(action)
                }
                return (result.done, Self.trouble(result, approve: approve))
            }
            // By now a file may have been opened over the page, and that's not to be closed with it
            if went, group != nil, onScreen { dismiss() }
        }
    }

    /// What a question about `n` files was about. When the page lists every one of them it's those,
    /// and nothing that came in since is moved unseen. When there are more than the page lists, the
    /// NAS goes by what's waiting when it's asked, as for the web app.
    nonisolated static func asked(about n: Int, to folder: String?, in rows: [QueueRow]) -> Filing.Underway.Many {
        let these = rows.filter { folder == nil || Upkeep.folder($0.toPath) == folder }
        if these.count >= n { return .these(these.map(\.id)) }
        return folder.map { .folder($0) } ?? .everything
    }

    /// What to say about the files of many that nothing came of. One that was decided already, on the
    /// web or by a go before this one, isn't among them.
    nonisolated static func trouble(_ result: BulkResult, approve: Bool) -> String? {
        let failed = result.failed.filter { $0.error != "suggestion not pending" }
        return failed.first.map { "\(failed.count) couldn't be \(approve ? "moved" : "rejected"): \($0.error)" }
    }

    private func decide(_ row: QueueRow, _ work: @escaping (OneNASClient) async throws -> Void) {
        let underway = underway
        Task { await underway.one(row.id, work) }
    }

    /// The groups come with the rows, as the web app asks for both. The rows are what the page
    /// can't do without.
    private func load() async {
        let group = group, asOf = underway.answers
        await session.load($review, round: $round) { c in
            async let groups = try? c.suggestionGroups()
            let rows = try await c.suggestions(limit: group == nil ? 200 : 500, group: group).filter { $0.status == "pending" }
            return await Review(rows: rows, groups: groups, asOf: asOf)
        }
    }
}

// MARK: - One suggestion

/// A file OneNAS would move: what it is, where it would go and why, and the three answers.
private struct SuggestionCard: View {
    @Environment(Session.self) private var session
    var row: QueueRow
    var canEdit: Bool
    /// Its answer is on its way to the NAS.
    var busy: Bool
    /// It's one of many the NAS is at.
    var waits: Bool
    var approve: () -> Void
    var elsewhere: () -> Void
    var reject: () -> Void

    var body: some View {
        let folder = Upkeep.folder(row.fromPath)
        let item = Item(id: row.itemId, path: row.fromPath, name: Upkeep.name(row.fromPath), ext: row.ext, kind: row.kind, size: row.size)
        VStack(alignment: .leading, spacing: 12) {
            NavigationLink(value: Route.item(item)) {
                HStack(spacing: 12) {
                    ItemThumb(item: item, size: 48)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Upkeep.name(row.fromPath)).foregroundStyle(Theme.ink).lineLimit(2).multilineTextAlignment(.leading)
                        Text("From \(folder.isEmpty ? "the top folder" : folder)").font(.footnote).foregroundStyle(Theme.muted)
                            .lineLimit(1).truncationMode(.middle)
                    }
                    Spacer(minLength: 0)
                    // A big file can take the NAS minutes. The spinner stands in for the arrow, so nothing shifts.
                    Chevron().opacity(busy ? 0 : 1)
                        .overlay { if busy { ProgressView().controlSize(.small) } }
                }
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            if let summary = row.summary, !summary.isEmpty {
                Text(summary).font(.footnote).foregroundStyle(Theme.ink).lineLimit(3)
            }
            // Where it would go, set into the card as the web app's field is
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("To").font(.footnote).foregroundStyle(Theme.muted)
                Text(row.toPath).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2).truncationMode(.middle)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .accessibilityElement(children: .combine)
            why
            if canEdit {
                // The plain words keep a finger's room around them, the last one's in the card's edge:
                // so all three fit on one line of a small iPhone. Approve dims by itself.
                Upkeep.Flow(spacing: 4, lineSpacing: 0) {
                    Button("Approve", action: approve).buttonStyle(.primary)
                    Group {
                        Button("Somewhere else", action: elsewhere)
                        Button("Reject", action: reject)
                    }
                    .opacity(busy || waits ? 0.45 : 1)
                }
                .buttonStyle(.doorLink)
                .disabled(busy || waits)
                .padding(.trailing, -10)
            }
        }
        .card()
    }

    /// A filing rule's suggestion leads to the rules, for whoever may see them.
    private var leadsToRules: Bool { Self.source(row.reason) == "Rule" && Page.rules.isOpen(to: session.config?.me) }

    @ViewBuilder private var why: some View {
        if leadsToRules {
            NavigationLink(value: Page.rules.route) { reasons.frame(minHeight: 32).contentShape(Rectangle()) }
                .buttonStyle(.plain)
                .accessibilityHint("Opens the rules")
        } else {
            reasons
        }
    }

    /// Why OneNAS thinks so, and how sure it is: under 70% is said in the warning color, as on the web.
    private var reasons: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            switch Self.source(row.reason) ?? "" {
            case "Rule": Chip(text: "Rule")
            case "Match": ToneChip(text: "Match")
            default: EmptyView()
            }
            reason.font(.footnote).lineLimit(4)
            Spacer(minLength: 6)
            Text("\(Int((row.confidence * 100).rounded()))% sure")
                .font(.footnote.weight(.medium))
                .foregroundStyle(row.confidence < 0.7 ? Theme.warn : Theme.muted)
                .lineLimit(1)
                .layoutPriority(1)
        }
        .accessibilityElement(children: .combine)
    }

    /// The reason, with who the document is from and what it is after it, quieter.
    private var reason: Text {
        if leadsToRules {
            return Text("Matched rule \(Text(Self.words(row.reason).dropFirst("Matched rule ".count)).foregroundStyle(Theme.shared.accent))")
                .foregroundStyle(Theme.ink)
        }
        let words = Text(Self.words(row.reason)).foregroundStyle(Theme.ink)
        let facts = [row.correspondent, row.docType].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
        guard !facts.isEmpty, Self.source(row.reason) != "Rule" else { return words }
        return Text("\(words) \(Text("(\(facts))").foregroundStyle(Theme.muted))")
    }

    /// Where a suggestion came from, when its reason says so: a filing rule, or where files like it are.
    nonisolated static func source(_ reason: String?) -> String? {
        guard let reason else { return nil }
        if reason.hasPrefix("Rule: ") { return "Rule" }
        if reason.contains("files like this one are in") { return "Match" }
        return nil
    }

    nonisolated static func words(_ reason: String?) -> String {
        guard let reason, !reason.isEmpty else { return "No reason given" }
        return reason.hasPrefix("Rule: ") ? "Matched rule " + reason.dropFirst(6) : reason
    }
}

// MARK: - History

/// What was decided in Review, newest first, and a way to take a decision back: the web app's
/// History tab.
private struct ReviewHistoryView: View {
    @Environment(Session.self) private var session
    @State private var history: Loaded<Shown> = .waiting
    @State private var round = Round()
    /// "approved", "rejected" or "failed"; "" shows every decision.
    @State private var status = ""
    @State private var problem: String?
    @State private var fetching = false

    /// The decisions as the page lists them.
    private struct Shown {
        var list: ReviewHistory
        /// The choice they were asked for with.
        var status: String
        /// The last hundred came back full: there may be older ones.
        var more: Bool
        /// How much the NAS had answered when they were asked for, see `Filing.Underway`.
        var asOf: Int
    }

    private var underway: Filing.Underway { .of(.review, session) }

    var body: some View {
        LoadedView(state: history, retry: load) { shown in
            Upkeep.Scroll(most: 760) {
                Text("Undo an approval to move the file back; undo a rejection to see the suggestion again.")
                    .font(.footnote).foregroundStyle(Theme.muted)
                Upkeep.Choice(name: "Show", value: $status, options: Self.options(shown.list.counts))
                if shown.list.rows.isEmpty {
                    CardEmpty(icon: "clock.arrow.circlepath", text: status.isEmpty ? "No decisions yet." : "Nothing matches.").card()
                } else {
                    Upkeep.Rows(items: shown.list.rows, inset: 70) { row in
                        DecisionRow(row: row, canEdit: session.canEdit, busy: underway.holds(row.id, asOf: shown.asOf)) { undo(row) }
                    }
                    if shown.more {
                        Button("Show more") { Task { await older() } }
                            .buttonStyle(.bordered)
                            .disabled(fetching)
                            .frame(maxWidth: .infinity)
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("History")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .follows(underway, by: status, problem: $problem, load: load)
    }

    /// The web app's filter, each choice with how many there are.
    nonisolated static func options(_ counts: [String: Int]) -> [(value: String, label: String)] {
        func n(_ status: String) -> String { (counts[status] ?? 0).formatted() }
        return [("", "All (\(counts.values.reduce(0, +).formatted()))"), ("approved", "Approved (\(n("approved")))"),
                ("rejected", "Rejected (\(n("rejected")))"), ("failed", "Failed (\(n("failed")))")]
    }

    private func undo(_ row: ReviewDecision) {
        let underway = underway
        Task { await underway.one(row.id) { try await $0.undoDecision(row.id) } }
    }

    private func load() async {
        let status = status, asOf = underway.answers
        await session.load($history, round: $round) {
            let list = try await $0.decisions(status: status)
            return Shown(list: list, status: status, more: list.rows.count == 100, asOf: asOf)
        }
    }

    /// The next hundred, under the ones already here.
    private func older() async {
        // Another choice was made, and its list is on its way: this one won't be here to add to
        guard let was = history.value, was.status == status else { return }
        let have = was.list.rows.map(\.id)
        fetching = true
        var next: ReviewHistory?
        problem = await session.attempt { next = try await $0.decisions(status: was.status, offset: have.count) }
        fetching = false
        // They go under the rows they were asked for. The list may have been read again since
        guard let next, var now = history.value, now.status == was.status, now.list.rows.map(\.id) == have else { return }
        now.list = ReviewHistory(rows: now.list.rows + next.rows.filter { !have.contains($0.id) }, counts: next.counts, total: next.total)
        now.more = next.rows.count == 100
        history = .here(now)
    }
}

/// One decision: the file, what was decided and when, where it went, and the way back.
private struct DecisionRow: View {
    var row: ReviewDecision
    var canEdit: Bool
    var busy: Bool
    var undo: () -> Void

    /// The file is where Review sent it.
    private var moved: Bool { row.status == "approved" && row.undoneAt == nil }
    private var path: String { moved ? row.toPath : row.fromPath }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            if let id = row.itemId {
                let item = Item(id: id, path: path, name: Upkeep.name(path), ext: row.ext, kind: row.kind)
                NavigationLink(value: Route.item(item)) { ItemThumb(item: item) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open \(Upkeep.name(path))")
            } else {
                IconTile(icon: "doc", size: 44, color: Theme.muted)
            }
            VStack(alignment: .leading, spacing: 5) {
                Text(Upkeep.name(path)).foregroundStyle(Theme.ink).lineLimit(2)
                Upkeep.Flow(spacing: 6, lineSpacing: 4) {
                    ToneChip(text: Self.word(row.status), tone: row.status == "failed" ? .over : .quiet)
                    if let when = Upkeep.dayTime(row.decidedAt) {
                        Text(when).font(.footnote).foregroundStyle(Theme.muted)
                    }
                    if let back = Upkeep.dayTime(row.undoneAt) {
                        Text("· moved back \(back)").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                Text("\(row.fromPath) → \(row.toPath)").font(.footnote).foregroundStyle(Theme.muted)
                    .lineLimit(3).truncationMode(.middle)
                if let error = row.error, !error.isEmpty {
                    Text(error).font(.footnote).foregroundStyle(Theme.warn)
                }
                if row.canUndo == true, canEdit {
                    Filing.Buttons(busy: busy) {
                        // Only a move is asked about first, as on the web
                        if moved {
                            AskingButton("Undo move", question: "Move this file back where it was and put the suggestion back in Review?",
                                         yes: "Undo move", action: undo)
                        } else {
                            Button("Back to Review", action: undo)
                        }
                    }
                } else if row.hasPending == true {
                    Text("Has a newer suggestion").font(.footnote).foregroundStyle(Theme.muted)
                }
            }
        }
        .cardRow()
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
