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
    @State private var problem: String?
    @State private var elsewhere: QueueRow?
    /// Suggestions whose answer is on its way to the NAS: their buttons wait.
    @State private var busy: Set<Int> = []
    /// A whole folder's worth is being decided.
    @State private var working = false
    @State private var allGroups = false

    struct Review {
        var rows: [QueueRow]
        /// Nil when the NAS didn't say: the page still works from the rows.
        var groups: SuggestionGroups?
    }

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
                    if let group { folderHeader(group, review) } else { header(total) }
                    if group == nil, let groups = review.groups, !groups.groups.isEmpty { groupsCard(groups) }
                    if !review.rows.isEmpty {
                        let most = group == nil ? total : waiting(in: group ?? "", review)
                        Upkeep.Heading(text: most > review.rows.count ? "Most confident first (top \(review.rows.count.formatted()))" : "Most confident first")
                        // One card to a suggestion, side by side where there's room: each is its own decision.
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 14, alignment: .top)], spacing: 14) {
                            ForEach(review.rows) { row in
                                SuggestionCard(row: row, canEdit: session.canEdit, busy: working || busy.contains(row.id),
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
            if working {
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
        .task { await load() }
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
    private func header(_ total: Int) -> some View {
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
                button("Approve all \(total.formatted())", asks: .everything(total))
                    .buttonStyle(.bordered)
                    .disabled(working)
                    .accessibilityIdentifier("reviewApproveAll")
            }
        }
        .padding(.bottom, 4)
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
                Upkeep.Flow(spacing: 18) {
                    button("Approve \(n.formatted())", asks: .folder(key, n: n, approve: true))
                        .buttonStyle(.primary)
                    button("Reject", asks: .folder(key, n: n, approve: false))
                        .buttonStyle(.borderless)
                        .tint(Theme.shared.accent)
                }
                .disabled(working)
            }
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

    private func groupsCard(_ groups: SuggestionGroups) -> some View {
        let all = groups.groups
        return TitledCard(title: "Where they'd go", note: Upkeep.count(all.count, "folder", "folders")) {
            Upkeep.Lines(leading: false) {
                ForEach(allGroups ? all : Array(all.prefix(6)), id: \.self) { one in groupRow(one) }
            }
            if all.count > 6 { Upkeep.More(total: all.count, open: $allGroups) }
            if all.count >= 200 {
                Text("Showing the 200 biggest groups.").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
    }

    private func groupRow(_ one: SuggestionGroup) -> some View {
        let key = one.key ?? ""
        return VStack(alignment: .leading, spacing: 8) {
            NavigationLink {
                ReviewScreen(group: key)
            } label: {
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
                Upkeep.Flow(spacing: 16) {
                    button("Approve \(one.n.formatted())", asks: .folder(key, n: one.n, approve: true))
                        .buttonStyle(.bordered)
                    button("Reject", asks: .folder(key, n: one.n, approve: false))
                        .buttonStyle(.borderless)
                        .tint(Theme.shared.accent)
                }
                .font(.subheadline)
                .controlSize(.small)
                .disabled(working)
            }
        }
    }

    // ---------------------------------------------------------------- deciding

    /// A button that decides many files at once, once its question is answered.
    private func button(_ title: String, asks ask: Ask) -> some View {
        let yes = switch ask {
        case .everything(let n): "Approve all \(n.formatted())"
        case .folder(_, let n, let approve): approve ? "Approve \(n.formatted())" : "Reject \(n.formatted())"
        }
        return AskingButton(title, question: question(ask), yes: yes) { answer(ask) }
    }

    /// The web app's questions, word for word but for the quotes.
    private func question(_ ask: Ask) -> String {
        switch ask {
        case .everything(let n):
            "Move all \(n.formatted()) files to their suggested locations? You can undo each move in History."
        case .folder(let key, let n, let approve):
            approve ? "Move \(Upkeep.count(n, "file", "files")) in “\(Self.label(key))” to their suggested locations? You can undo each move in History."
                    : "Reject the suggestions for \(Upkeep.count(n, "file", "files")) in “\(Self.label(key))”?"
        }
    }

    private func answer(_ ask: Ask) {
        switch ask {
        case .everything:
            // Without the NAS's own count, "all" is the ones on the page: no more than was asked about
            if let shown = review.value, shown.groups == nil {
                let ids = shown.rows.map(\.id)
                decideMany(approve: true) { try await $0.bulk("approve", ids: ids) }
            } else {
                decideMany(approve: true) { try await $0.bulkAll("approve") }
            }
        case .folder(let key, _, let approve):
            decideMany(approve: approve) { try await $0.bulk(approve ? "approve" : "reject", group: key) }
        }
    }

    /// A whole group at once. On one folder's own page there's nothing left to show after it, so
    /// the page goes back where it came from.
    private func decideMany(approve: Bool, _ work: @escaping (OneNASClient) async throws -> BulkResult) {
        Task {
            working = true
            problem = await session.attempt { c in
                let r = try await work(c)
                if let f = r.failed.first {
                    throw APIError.server(status: 400, message: "\(r.failed.count) couldn't be \(approve ? "moved" : "rejected"): \(f.error)")
                }
            }
            working = false
            if group != nil, problem == nil { dismiss() } else { await load() }
        }
    }

    private func decide(_ row: QueueRow, _ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            busy.insert(row.id)
            problem = await session.attempt(work)
            await load()
            busy.remove(row.id)
        }
    }

    /// The groups come with the rows, as the web app asks for both. The rows are what the page
    /// can't do without.
    private func load() async {
        let group = group
        await session.load($review) { c in
            async let groups = try? c.suggestionGroups()
            let rows = try await c.suggestions(limit: group == nil ? 200 : 500, group: group).filter { $0.status == "pending" }
            return await Review(rows: rows, groups: groups)
        }
    }
}

// MARK: - One suggestion

/// A file OneNAS would move: what it is, where it would go and why, and the three answers.
private struct SuggestionCard: View {
    @Environment(Session.self) private var session
    var row: QueueRow
    var canEdit: Bool
    var busy: Bool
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
                    Chevron()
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
                Upkeep.Flow(spacing: 18) {
                    Button("Approve", action: approve).buttonStyle(.primary)
                    Button("Somewhere else", action: elsewhere)
                    Button("Reject", action: reject)
                }
                .buttonStyle(.borderless)
                .tint(Theme.shared.accent)
                .disabled(busy)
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
    @State private var history: Loaded<ReviewHistory> = .waiting
    /// "approved", "rejected" or "failed"; "" shows every decision.
    @State private var status = ""
    @State private var problem: String?
    @State private var busy: Set<Int> = []
    /// The last hundred came back full: there may be older ones.
    @State private var more = false
    @State private var fetching = false

    var body: some View {
        LoadedView(state: history, retry: load) { shown in
            Upkeep.Scroll(most: 760) {
                Text("Undo an approval to move the file back; undo a rejection to see the suggestion again.")
                    .font(.footnote).foregroundStyle(Theme.muted)
                Upkeep.Choice(name: "Show", value: $status, options: Self.options(shown.counts))
                if shown.rows.isEmpty {
                    CardEmpty(icon: "clock.arrow.circlepath", text: status.isEmpty ? "No decisions yet." : "Nothing matches.").card()
                } else {
                    Upkeep.Rows(items: shown.rows, inset: 70) { row in
                        DecisionRow(row: row, canEdit: session.canEdit, busy: busy.contains(row.id)) { undo(row) }
                    }
                    if more {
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
        .task(id: status) { await load() }
    }

    /// The web app's filter, each choice with how many there are.
    nonisolated static func options(_ counts: [String: Int]) -> [(value: String, label: String)] {
        func n(_ status: String) -> String { (counts[status] ?? 0).formatted() }
        return [("", "All (\(counts.values.reduce(0, +).formatted()))"), ("approved", "Approved (\(n("approved")))"),
                ("rejected", "Rejected (\(n("rejected")))"), ("failed", "Failed (\(n("failed")))")]
    }

    private func undo(_ row: ReviewDecision) {
        Task {
            busy.insert(row.id)
            problem = await session.attempt { try await $0.undoDecision(row.id) }
            await load()
            busy.remove(row.id)
        }
    }

    private func load() async {
        let status = status
        await session.load($history) { try await $0.decisions(status: status) }
        more = history.value?.rows.count == 100
    }

    /// The next hundred, under the ones already here.
    private func older() async {
        guard let now = history.value else { return }
        fetching = true
        let status = status
        var next: ReviewHistory?
        problem = await session.attempt { next = try await $0.decisions(status: status, offset: now.rows.count) }
        // Another choice was made meanwhile: these aren't rows of the list that's showing now
        if let next, status == self.status {
            let have = Set(now.rows.map(\.id))
            history = .here(ReviewHistory(rows: now.rows + next.rows.filter { !have.contains($0.id) }, counts: next.counts, total: next.total))
            more = next.rows.count == 100
        }
        fetching = false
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
                    Group {
                        // Only a move is asked about first, as on the web
                        if moved {
                            AskingButton("Undo move", question: "Move this file back where it was and put the suggestion back in Review?",
                                         yes: "Undo move", action: undo)
                        } else {
                            Button("Back to Review", action: undo)
                        }
                    }
                        .font(.subheadline.weight(.medium))
                        .buttonStyle(.borderless)
                        .tint(Theme.shared.accent)
                        .disabled(busy)
                        .padding(.top, 2)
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
