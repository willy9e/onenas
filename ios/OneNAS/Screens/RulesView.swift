import SwiftUI

/// The filing rules, as the web app's Rules page has them: each with what it looks for and what it
/// does, in the order they're tried. The owner makes them, changes them and applies them to the
/// files already here. The NAS lets other accounts that see every folder read them, so for those
/// the page only shows them.
struct RulesView: View {
    @Environment(Session.self) private var session
    @State private var rules: Loaded<[Filing.Rule]> = .waiting
    @State private var round = Round()
    /// The rule in the form: one of the list, or a new one.
    @State private var editing: Filing.Rule?
    @State private var problem: String?
    @State private var said: Said?
    /// Rules with something on its way to the NAS, and those of them being applied.
    @State private var busy: Set<Int> = []
    @State private var applying: Set<Int> = []
    /// What applying a rule did, on its card until it's applied again or changed.
    @State private var applied: [Int: Filing.Applied] = [:]

    /// Changing rules is the owner's: the NAS refuses anyone else. Until it has said who this is,
    /// nothing is held back.
    private var owner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        LoadedView(state: rules, retry: load) { list in
            Upkeep.Scroll(most: 760) {
                Text("Rules run before the AI and win over it. Moves still wait in Review.")
                    .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                if list.isEmpty {
                    Filing.Empty(icon: "list.bullet.rectangle", title: "No rules yet",
                                 text: "Example: if the text contains “electric company”, file into Bills/Utilities and tag #utility.") {
                        if owner {
                            Button("New rule") { editing = .blank }
                                .buttonStyle(.primary)
                                .accessibilityIdentifier("rulesFirst")
                        }
                    }
                }
                ForEach(list) { rule in
                    RuleCard(rule: rule, owner: owner, busy: busy.contains(rule.id), applying: applying.contains(rule.id),
                             applied: applied[rule.id], turn: { await turn(rule, on: $0) }, edit: { editing = rule },
                             apply: { apply(rule) }, delete: { delete(rule) })
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Filing rules")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if owner, rules.value != nil {
                ToolbarItem(placement: .primaryAction) {
                    Button("New rule", systemImage: "plus") { editing = .blank }
                        .accessibilityIdentifier("rulesNew")
                }
            }
        }
        .sheet(item: $editing) { rule in
            RuleEditor(rule: rule) { kept in
                applied[kept.id] = nil
                said = Said("Rule saved. It applies to newly tagged files; use Apply to run it on existing ones.")
                Task { await load() }
            }
        }
        .said($said)
        .problem($problem)
        .task { await load() }
    }

    private func turn(_ rule: Filing.Rule, on: Bool) async {
        await change(rule) { c in
            // The NAS takes a rule whole. It's read again first, so what was changed on the web
            // since this page opened is kept
            guard var now = try await c.filingRules().first(where: { $0.id == rule.id }) else {
                throw APIError.notFound("That rule isn't there any more.")
            }
            now.enabled = on
            return try await c.changeRule(now)
        }
    }

    private func delete(_ rule: Filing.Rule) {
        Task {
            await change(rule) {
                try await $0.deleteRule(rule.id)
                return nil
            }
        }
    }

    /// Changes one rule, then reads the list again: the NAS has the last word on it. `work` gives the
    /// rule as it is now, or nil for one that's gone, and the page shows that before the list is in:
    /// it's left out when another rule was changed before it came.
    private func change(_ rule: Filing.Rule, _ work: (OneNASClient) async throws -> Filing.Rule?) async {
        busy.insert(rule.id)
        problem = await session.attempt {
            let now = try await work($0)
            if let list = rules.value { rules = .here(list.compactMap { $0.id == rule.id ? now : $0 }) }
        }
        await load()
        busy.remove(rule.id)
    }

    private func apply(_ rule: Filing.Rule) {
        Task {
            applying.insert(rule.id)
            applied[rule.id] = nil
            var did: Filing.Applied?
            problem = await session.attempt { did = try await $0.applyRule(rule.id) }
            applying.remove(rule.id)
            guard let did else { return }
            applied[rule.id] = did
            AccessibilityNotification.Announcement(Filing.applied(did)).post()
        }
    }

    private func load() async {
        await session.load($rules, round: $round) { try await $0.filingRules() }
    }
}

/// A rule on its card: its name and whether it's on, what it does in the web app's sentence, and
/// the owner's three buttons.
private struct RuleCard: View {
    var rule: Filing.Rule
    var owner: Bool
    var busy: Bool
    var applying: Bool
    var applied: Filing.Applied?
    /// Done once the list has been read again.
    var turn: (Bool) async -> Void
    var edit: () -> Void
    var apply: () -> Void
    var delete: () -> Void
    /// What the switch was just turned to. It moves at once, and goes back if the NAS says no.
    @State private var turned: Bool?
    @State private var askingToApply = false
    @State private var askingToDelete = false

    private var on: Bool { turned ?? rule.enabled }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Filing.NameAndSwitch(name: rule.name, on: on, turn: owner ? { flip($0) } : nil, id: "rulesToggle")
                .disabled(busy)
            VStack(alignment: .leading, spacing: 4) {
                Filing.Sentence(phrases: Filing.sentence(rule), quiet: !on)
                Text("Priority \(rule.priority.formatted())").font(.footnote).foregroundStyle(Theme.muted)
            }
            if let applied { outcome(applied) }
            if owner {
                CardDivider()
                buttons
                if applying {
                    Text("Going through the files already here. On a big library this takes a few minutes.")
                        .font(.footnote).foregroundStyle(Theme.muted)
                }
            }
        }
        .card()
    }

    private func flip(_ now: Bool) {
        turned = now
        Task {
            await turn(now)
            turned = nil
        }
    }

    private var buttons: some View {
        Filing.Buttons(busy: busy || applying) {
            Button("Apply to existing files") { askingToApply = true }
                .accessibilityIdentifier("rulesApply")
                .confirmationDialog("Apply “\(rule.name)” to the files already here?", isPresented: $askingToApply, titleVisibility: .visible) {
                    Button("Apply to existing files", action: apply)
                } message: {
                    Text(Filing.consequence(rule))
                }
            Button("Edit", action: edit)
                .accessibilityIdentifier("rulesEdit")
            Button("Delete", role: .destructive) { askingToDelete = true }
                .accessibilityIdentifier("rulesDelete")
                .confirmationDialog("Delete this rule?", isPresented: $askingToDelete, titleVisibility: .visible) {
                    Button("Delete", role: .destructive, action: delete)
                }
        }
    }

    /// What applying it did. The moves wait in Review, so with some there it's the way to them.
    @ViewBuilder
    private func outcome(_ applied: Filing.Applied) -> some View {
        if applied.suggested > 0 {
            NavigationLink(value: Route.page(.review)) {
                SoftNote(icon: "checkmark.circle", leads: true) { Text(Filing.applied(applied)) }
            }
            .buttonStyle(.plain)
            .accessibilityHint("Opens Review")
        } else {
            SoftNote(icon: "checkmark.circle") { Text(Filing.applied(applied)) }
        }
    }
}

/// The web app's form for a rule, field for field: its name, where it looks and for what, what a
/// match gets, and its place in the order. What's typed is tried on the files already here as it's
/// typed.
private struct RuleEditor: View {
    var rule: Filing.Rule
    /// Given the rule as the NAS kept it.
    var saved: (Filing.Rule) -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var draft: Filing.Rule
    /// The tags and the priority as they're typed.
    @State private var tags: String
    @State private var priority: String
    @State private var trial = Filing.Trial.idle
    @State private var choosing = false
    @State private var working = false
    @State private var problem: String?

    init(rule: Filing.Rule, saved: @escaping (Filing.Rule) -> Void) {
        self.rule = rule
        self.saved = saved
        _draft = State(initialValue: rule)
        _tags = State(initialValue: rule.addTags.joined(separator: ", "))
        _priority = State(initialValue: String(rule.priority))
    }

    /// The rule as the form has it now.
    private var typed: Filing.Rule {
        var rule = draft
        rule.addTags = Filing.tags(from: tags)
        // With nothing typed it's what the web's form starts with
        rule.priority = Filing.number(from: priority) ?? 100
        return rule
    }

    /// Something the NAS would be sent differs from what the form opened with.
    private var changed: Bool { typed.body != rule.body }

    private var named: Bool { !draft.name.trimmingCharacters(in: .whitespaces).isEmpty }
    private var looksForSomething: Bool { !draft.pattern.trimmingCharacters(in: .whitespaces).isEmpty }

    /// What decides which files match: when any of it changes, the rule is tried again.
    private var looksFor: [String] { [draft.field, draft.matchType, draft.pattern] }

    var body: some View {
        NavigationStack {
            CardForm {
                Section {
                    Filing.TextRow(label: "Name", prompt: "Electric bills", text: $draft.name, most: 100, id: "rulesName")
                }
                Section {
                    Filing.ChoiceRow(label: "Look in", value: $draft.field, options: Filing.choices(Filing.ruleFields, with: draft.field), id: "rulesField")
                    Filing.ChoiceRow(label: "Match", value: $draft.matchType, options: Filing.choices(Filing.ruleMatches, with: draft.matchType), id: "rulesMatch")
                    Filing.TextRow(label: "Pattern", prompt: "power company   ·   or   pdf, docx", text: $draft.pattern, asTyped: true, id: "rulesPattern")
                }
                Section {
                    Filing.TestNote(trial: trial, waiting: "Type a pattern to see how many files match.") { Filing.matching(rule: $0) }
                        .accessibilityIdentifier("rulesTest")
                }
                Section {
                    Filing.ChoiceRow(label: "Set category", value: Filing.filled($draft.setCategory),
                                     options: Filing.categories(session.config, none: "(leave as is)", with: draft.setCategory), id: "rulesCategory")
                    Filing.TextRow(label: "Add tags (comma separated)", prompt: "utility, bills", text: $tags, asTyped: true, id: "rulesTags")
                    Filing.FolderRow(label: "File into folder (optional, goes to Review)", prompt: "Bills/Utilities",
                                     text: Filing.filled($draft.targetFolder), id: "rulesFolder") { choosing = true }
                }
                Section {
                    Filing.TextRow(label: "Priority (lower runs first)", prompt: "100", text: $priority, number: true, most: 6, id: "rulesPriority")
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle(rule.isNew ? "New rule" : "Edit rule")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Filing.CancelButton(changed: changed) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save rule") { save() }
                        .disabled(working || !named || !looksForSomething)
                        .accessibilityIdentifier("rulesSave")
                }
            }
            .sheet(isPresented: $choosing) { FolderPicker(title: "File into folder") { draft.targetFolder = $0 } }
            .problem($problem)
            .task(id: looksFor) { await test() }
        }
        .interactiveDismissDisabled(changed)
    }

    private func test() async {
        guard looksForSomething else { return trial = .idle }
        let rule = typed
        if let went = await Filing.trial(session, { try await $0.testRule(rule) }) { trial = went }
    }

    private func save() {
        let rule = typed
        working = true
        Task {
            defer { working = false }
            var kept: Filing.Rule?
            problem = await session.attempt { kept = rule.isNew ? try await $0.makeRule(rule) : try await $0.changeRule(rule) }
            if let kept {
                saved(kept)
                dismiss()
            }
        }
    }
}
