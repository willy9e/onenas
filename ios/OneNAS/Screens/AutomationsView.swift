import SwiftUI

/// The automations, as the web app's Automations page has them: each with what it does when a file
/// arrives, in a sentence, and what it has done so far. All of it is the owner's: the NAS doesn't
/// so much as show the list to anyone else.
struct AutomationsView: View {
    @Environment(Session.self) private var session
    @State private var automations: Loaded<[Filing.Automation]> = .waiting
    @State private var round = Round()
    /// The automation in the form: one of the list, a new one, or one of the ideas.
    @State private var editing: Filing.Automation?
    @State private var problem: String?
    @State private var said: Said?
    /// Automations with something on its way to the NAS.
    @State private var busy: Set<Int> = []

    var body: some View {
        LoadedView(state: automations, retry: load) { list in
            Upkeep.Scroll(most: 760) {
                VStack(alignment: .leading, spacing: 0) {
                    Text("When a file arrives, OneNAS does these by itself, once its text has been read. Unlike filing rules, they don't wait for the AI. Moves are in History, where you can undo them.")
                        .font(.footnote).foregroundStyle(Theme.muted)
                    // The web app's menu has History beside this page; here it's a step from it
                    NavigationLink("Open History", value: Page.moves.route)
                        .buttonStyle(.doorLink)
                        .padding(.leading, -10)
                        .accessibilityIdentifier("automationsHistory")
                }
                .padding(.horizontal, 4)
                if list.isEmpty { ideas }
                ForEach(list) { automation in
                    AutomationCard(automation: automation, busy: busy.contains(automation.id),
                                   turn: { await turn(automation, on: $0) }, edit: { editing = automation },
                                   count: { await count(automation) }, run: { run(automation) }, delete: { delete(automation) })
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Automations")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if automations.value != nil {
                ToolbarItem(placement: .primaryAction) {
                    Button("New automation", systemImage: "plus") { editing = Filing.Automation(id: 0, name: "") }
                        .accessibilityIdentifier("automationsNew")
                }
            }
        }
        .sheet(item: $editing) { automation in
            AutomationEditor(automation: automation) {
                said = Said("Saved")
                Task { await load() }
            }
        }
        .said($said)
        .problem($problem)
        .task { await load() }
    }

    /// With none made yet: the web app's three ideas, each of which opens the form filled in.
    private var ideas: some View {
        EmptyNote(icon: "wand.and.stars", title: "None yet", text: "Some ideas:") {
            VStack(spacing: 10) {
                ForEach(Filing.Automation.ideas, id: \.name) { idea in
                    Button { editing = idea } label: {
                        Text(idea.name).multilineTextAlignment(.center).frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("automationsIdea")
                }
            }
        }
    }

    private func turn(_ automation: Filing.Automation, on: Bool) async {
        await change(automation) { c in
            // The NAS takes an automation whole. It's read again first, so what was changed on the
            // web since this page opened is kept
            guard var now = try await c.automations().first(where: { $0.id == automation.id }) else {
                throw APIError.notFound("That automation isn't there any more.")
            }
            now.enabled = on
            try await c.changeAutomation(now)
            return now
        }
    }

    private func delete(_ automation: Filing.Automation) {
        Task {
            await change(automation) {
                try await $0.deleteAutomation(automation.id)
                return nil
            }
        }
    }

    /// Changes one automation, then reads the list again: the NAS has the last word on it. `work`
    /// gives the automation as it is now, or nil for one that's gone, and the page shows that before
    /// the list is in: it's left out when another was changed before it came.
    private func change(_ automation: Filing.Automation, _ work: (OneNASClient) async throws -> Filing.Automation?) async {
        busy.insert(automation.id)
        problem = await session.attempt {
            let now = try await work($0)
            if let list = automations.value { automations = .here(list.compactMap { $0.id == automation.id ? now : $0 }) }
        }
        await load()
        busy.remove(automation.id)
    }

    /// How many files here it would do its work on. Nil when there are none, or when the NAS
    /// couldn't say: the page has said so, and there's nothing to ask about.
    private func count(_ automation: Filing.Automation) async -> Int? {
        busy.insert(automation.id)
        defer { busy.remove(automation.id) }
        var found: Filing.Matches?
        problem = await session.attempt { found = try await $0.testAutomation(automation) }
        guard let found else { return nil }
        if found.matched == 0 {
            said = Said("No files here match it")
            return nil
        }
        return found.matched
    }

    private func run(_ automation: Filing.Automation) {
        Task {
            busy.insert(automation.id)
            var started = false
            problem = await session.attempt {
                try await $0.runAutomationOnExisting(automation.id)
                started = true
            }
            busy.remove(automation.id)
            if started { said = Said("Started. It works through them in the background.") }
        }
    }

    private func load() async {
        await session.load($automations, round: $round) { try await $0.automations() }
    }
}

/// An automation on its card: its name and whether it's on, what it does in the web app's
/// sentence, the last files it was done for, and the three buttons.
private struct AutomationCard: View {
    var automation: Filing.Automation
    var busy: Bool
    /// Done once the list has been read again.
    var turn: (Bool) async -> Void
    var edit: () -> Void
    /// How many files already here it matches, or nil when there's nothing to ask about.
    var count: () async -> Int?
    var run: () -> Void
    var delete: () -> Void
    /// What the switch was just turned to. It moves at once, and goes back if the NAS says no.
    @State private var turned: Bool?
    @State private var open = false
    /// The files it was found to match, and the question about them.
    @State private var matched = 0
    @State private var askingToRun = false
    @State private var askingToDelete = false

    private var on: Bool { turned ?? automation.enabled }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Filing.NameAndSwitch(name: automation.name, on: on, turn: { flip($0) }, id: "automationsToggle")
                .disabled(busy)
            Filing.Sentence(phrases: Filing.sentence(automation), quiet: !on)
            done
            CardDivider()
            buttons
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

    /// How often it was done and when last, which opens to the files; or that it hasn't run.
    @ViewBuilder private var done: some View {
        if let ran = Filing.ran(automation) {
            if automation.recent.isEmpty {
                Text(ran).font(.footnote).foregroundStyle(Theme.muted)
            } else {
                Button { withAnimation(.snappy) { open.toggle() } } label: {
                    HStack(spacing: 6) {
                        Text(ran).multilineTextAlignment(.leading)
                        Image(systemName: "chevron.down").font(.caption2.weight(.semibold))
                            .rotationEffect(.degrees(open ? 180 : 0))
                            .accessibilityHidden(true)
                    }
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
                    .padding(.vertical, 13)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -13)
                .accessibilityHint(open ? "Hides the files" : "Shows the last files")
                .accessibilityIdentifier("automationsDone")
                if open {
                    Upkeep.Lines(leading: true) {
                        ForEach(automation.recent) { run in row(run) }
                    }
                }
            }
        } else {
            Text("Hasn't run yet.").font(.footnote).foregroundStyle(Theme.muted)
        }
    }

    /// A file it was done for, which opens, and what was done to it in the NAS's words.
    private func row(_ run: Filing.Automation.Run) -> some View {
        NavigationLink(value: Route.item(Filing.file(run.id, at: run.name))) {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(run.name).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2, large: nil).truncationMode(.middle)
                    Text(run.said).font(.footnote).foregroundStyle(Theme.muted)
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                Chevron()
            }
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
    }

    private var buttons: some View {
        Filing.Buttons(busy: busy) {
            Button("Run on files already here") {
                Task {
                    guard let n = await count() else { return }
                    matched = n
                    askingToRun = true
                }
            }
            // The NAS takes the order for one that's off too, and then never does it
            .disabled(!on)
            .opacity(on ? 1 : 0.45)
            .accessibilityHint(on ? "" : "Turn it on first")
            .accessibilityIdentifier("automationsRun")
            .confirmationDialog(Filing.runQuestion(automation, matched: matched), isPresented: $askingToRun, titleVisibility: .visible) {
                Button("Run on files already here", action: run)
            }
            Button("Edit", action: edit)
                .accessibilityIdentifier("automationsEdit")
            Button("Delete", role: .destructive) { askingToDelete = true }
                .accessibilityIdentifier("automationsDelete")
                .confirmationDialog("Delete “\(automation.name)”? What it already did stays.", isPresented: $askingToDelete, titleVisibility: .visible) {
                    Button("Delete", role: .destructive, action: delete)
                }
        }
    }
}

/// The web app's form for an automation, field for field: which files it's for, tried on the ones
/// already here as it's typed, and what to do with one that arrives.
private struct AutomationEditor: View {
    var automation: Filing.Automation
    var saved: () -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var draft: Filing.Automation
    /// The tags and the two counts of days as they're typed.
    @State private var tags: String
    @State private var before: String
    @State private var after: String
    @State private var trial = Filing.Trial.idle
    /// Which of the two folders is being picked from the NAS's own.
    @State private var choosing: Which?
    @State private var working = false
    @State private var problem: String?

    private enum Which: String, Identifiable {
        case isIn, goesTo

        var id: String { rawValue }
    }

    init(automation: Filing.Automation, saved: @escaping () -> Void) {
        self.automation = automation
        self.saved = saved
        _draft = State(initialValue: automation)
        _tags = State(initialValue: (automation.actions.addTags ?? []).joined(separator: ", "))
        _before = State(initialValue: automation.actions.remindBefore.map(String.init) ?? "")
        _after = State(initialValue: automation.actions.remindAfter.map(String.init) ?? "")
    }

    /// The automation as the form has it now.
    private var typed: Filing.Automation {
        var automation = draft
        let list = Filing.tags(from: tags)
        automation.actions.addTags = list.isEmpty ? nil : list
        automation.actions.remindBefore = Filing.number(from: before)
        automation.actions.remindAfter = Filing.number(from: after)
        return automation
    }

    /// Something the NAS would be sent differs from what the form opened with.
    private var changed: Bool { typed.body != automation.body }

    /// Whether the form says which files it's for: words, a folder or a category will do.
    private var says: Bool {
        !draft.match.pattern.trimmingCharacters(in: .whitespaces).isEmpty
            || !draft.match.folder.trimmingCharacters(in: .whitespaces).isEmpty || !draft.match.category.isEmpty
    }

    var body: some View {
        NavigationStack {
            CardForm {
                Section {
                    Filing.TextRow(label: "Name", prompt: "Leases", text: $draft.name, most: 100, id: "automationsName")
                }
                Section {
                    Filing.ChoiceRow(label: "Look in its", value: $draft.match.field,
                                     options: Filing.choices(Filing.automationFields, with: draft.match.field), id: "automationsField")
                    Filing.ChoiceRow(label: "Match", value: $draft.match.matchType,
                                     options: Filing.choices(Filing.automationMatches, with: draft.match.matchType), id: "automationsMatch")
                    Filing.TextRow(label: "Words (or types, like pdf, docx)", prompt: "lease agreement", text: $draft.match.pattern,
                                   asTyped: true, id: "automationsPattern")
                    Filing.FolderRow(label: "And is in this folder (optional)", prompt: "Inbox", text: $draft.match.folder,
                                     id: "automationsWhere") { choosing = .isIn }
                    Filing.ChoiceRow(label: "And the AI says it's (optional)", value: $draft.match.category,
                                     options: Filing.categories(session.config, none: "Anything", with: draft.match.category), id: "automationsIs")
                } header: {
                    Text("When a file arrives that…").textCase(nil)
                }
                Section {
                    Filing.TestNote(trial: trial, waiting: "Say which files it's for.") { Filing.matching(automation: $0) }
                        .accessibilityIdentifier("automationsTest")
                }
                Section {
                    Filing.FolderRow(label: "Move it to", prompt: "Leave it where it is", text: Filing.filled($draft.actions.folder),
                                     help: "{year} and {month} in the folder become the document's date.", id: "automationsFolder") { choosing = .goesTo }
                    Filing.ChoiceRow(label: "How", value: Binding(get: { draft.actions.review == true }, set: { draft.actions.review = $0 }),
                                     options: [(false, "Move it right away"), (true, "Ask me first, in Review")], id: "automationsHow")
                    Filing.ChoiceRow(label: "Set its category", value: Filing.filled($draft.actions.category),
                                     options: Filing.categories(session.config, none: "Leave as is", with: draft.actions.category), id: "automationsCategory")
                    Filing.TextRow(label: "Add tags (comma separated)", text: $tags, asTyped: true, id: "automationsTags")
                } header: {
                    Text("Do this").textCase(nil)
                }
                Section {
                    Filing.TextRow(label: "Remind me this many days before it ends", prompt: "No reminder", text: $before,
                                   number: true, most: 4, id: "automationsBefore")
                    Filing.TextRow(label: "Remind me this many days after it arrives", prompt: "No reminder", text: $after,
                                   number: true, most: 4, id: "automationsAfter")
                    Filing.TextRow(label: "What the reminder or alert says (optional)", prompt: "Send the renewal letter",
                                   text: Filing.filled($draft.actions.note), most: 200, id: "automationsNote")
                    Toggle(isOn: Binding(get: { draft.actions.notify == true }, set: { draft.actions.notify = $0 ? true : nil })) {
                        Text("Send me an alert when it happens").foregroundStyle(Theme.ink)
                    }
                    .accessibilityIdentifier("automationsNotify")
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle(automation.isNew ? "New automation" : "Edit automation")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Filing.CancelButton(changed: changed) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { save() }
                        .disabled(working || draft.name.trimmingCharacters(in: .whitespaces).isEmpty)
                        .accessibilityIdentifier("automationsSave")
                }
            }
            .sheet(item: $choosing) { which in
                FolderPicker(title: which == .goesTo ? "Move it to" : "In this folder") { folder in
                    if which == .goesTo { draft.actions.folder = folder } else { draft.match.folder = folder }
                }
            }
            .problem($problem)
            .task(id: draft.match) { await test() }
        }
        .interactiveDismissDisabled(changed)
    }

    private func test() async {
        guard says else { return trial = .idle }
        let automation = typed
        if let went = await Filing.trial(session, { try await $0.testAutomation(automation) }) { trial = went }
    }

    /// What's missing (which files, something to do) the NAS says in its own words, as on the web.
    private func save() {
        let automation = typed
        working = true
        Task {
            defer { working = false }
            var kept = false
            problem = await session.attempt {
                if automation.isNew { try await $0.makeAutomation(automation) } else { try await $0.changeAutomation(automation) }
                kept = true
            }
            if kept {
                saved()
                dismiss()
            }
        }
    }
}
