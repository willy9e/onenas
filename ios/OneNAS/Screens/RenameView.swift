import SwiftUI

/// Renames many files at once from a pattern like "{date} {from} {type}": the web app's Rename.
/// What each file would be called shows as the pattern is written, and nothing changes until
/// Rename is pressed. The whole rename can be taken back in one go.
struct RenameView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    private var items: [Item]
    /// Told when files have been renamed or put back, for the list they were picked in.
    private var done: (() -> Void)?
    @State private var pattern: String
    /// Where in the pattern a tapped token goes.
    @State private var cursor: TextSelection?
    @State private var plan: RenamePlan?
    /// The pattern the names on the page are for.
    @State private var planned: String?
    /// What the NAS says is wrong with the pattern, or why it didn't answer.
    @State private var wrong: String?
    /// How often the names were asked for again.
    @State private var again = 0
    @State private var explains = false
    @State private var working = false
    /// A rename that was sent off and wasn't heard of again, with its pattern. The NAS may have done it.
    @State private var sent: (plan: RenamePlan, pattern: String)?
    @State private var result: RenameDone?
    /// What putting the names back did.
    @State private var back: RenameDone?
    @State private var asksUndo = false
    @State private var problem: String?
    @FocusState private var typing: Bool

    /// As many names as the web app shows. The rename itself is of every file.
    private static let most = 200
    /// Where the pattern of the last rename is kept, which the next one starts from.
    private static let key = "renamePattern"

    init(items: [Item], done: (() -> Void)? = nil) {
        self.items = items
        self.done = done
        _pattern = State(initialValue: UserDefaults.standard.string(forKey: Self.key) ?? RenamePlan.presets[0])
    }

    var body: some View {
        Upkeep.Scroll(most: 820) {
            if let result {
                outcome(result)
            } else {
                patternCard
                names
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .bottom, spacing: 0) { if working { PdfTools.WorkingFoot(words: result == nil ? "Renaming…" : "Putting them back…") } }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Rename \(Upkeep.count(items.count, "file", "files"))")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if result == nil, session.canEdit {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(changes > 0 ? "Rename \(changes.formatted())" : "Rename", action: rename)
                        // The names on the page are what it does: not while others are being worked out
                        .disabled(changes == 0 || planned != pattern || working)
                        .accessibilityIdentifier("renameGo")
                }
            }
        }
        .problem($problem)
        .task(id: "\(again) \(pattern)") { await preview() }
        // The names it owes are asked for again
        .whenBack { again += 1 }
    }

    private var changes: Int { wrong == nil ? plan?.changes ?? 0 : 0 }

    // ---------------------------------------------------------------- the pattern

    private var patternCard: some View {
        TitledCard(title: "New name") {
            TextField("New name", text: $pattern, selection: $cursor, prompt: Text(verbatim: RenamePlan.presets[0]))
                .focused($typing)
                .font(.body.monospaced())
                .foregroundStyle(Theme.ink)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.done)
                .typingWell(on: typing, height: 48) { typing = true }
                .disabled(working)
                .accessibilityLabel("New name")
                .accessibilityIdentifier("renamePattern")
            Text("Files stay in their folders and keep their extension. Tap to add:")
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            if let tokens = (plan ?? sent?.plan)?.tokens.map(RenamePlan.list) {
                Flow(spacing: 8, lineSpacing: 8) {
                    ForEach(tokens) { token in
                        Button { insert(token) } label: { SearchChip(text: "{\(token.name)}") }
                            .buttonStyle(.plain)
                            .accessibilityLabel("Add \(token.name)")
                            .accessibilityHint(token.about)
                            .accessibilityIdentifier("renameToken-\(token.name)")
                    }
                }
                .fontDesign(.monospaced)
                DisclosureGroup(isExpanded: $explains) {
                    meanings(tokens).padding(.top, 10)
                } label: {
                    Text("What they stand for").font(.footnote.weight(.medium)).foregroundStyle(Theme.shared.accent)
                }
                .tint(Theme.shared.accent)
                .accessibilityIdentifier("renameExplain")
            }
            CardDivider()
            VStack(alignment: .leading, spacing: 4) {
                Text("Or start from:").font(.footnote).foregroundStyle(Theme.muted)
                Flow(spacing: 20, lineSpacing: 0) {
                    ForEach(RenamePlan.presets, id: \.self) { preset in
                        Button {
                            cursor = nil
                            pattern = preset
                        } label: {
                            Text(verbatim: preset).font(.footnote.monospaced())
                                .multilineTextAlignment(.leading)
                        }
                        .buttonStyle(PdfTools.BarLook())
                        .accessibilityIdentifier("renamePreset-\(preset)")
                    }
                }
            }
        }
        .disabled(working)
    }

    /// What each token stands for: beside it, or under it where the type is too large for two columns.
    @ViewBuilder private func meanings(_ tokens: [RenamePlan.Token]) -> some View {
        if typeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 12) {
                ForEach(tokens) { token in
                    VStack(alignment: .leading, spacing: 2) { meaning(token) }.accessibilityElement(children: .combine)
                }
            }
        } else {
            Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 12, verticalSpacing: 8) {
                ForEach(tokens) { token in
                    GridRow { meaning(token) }.accessibilityElement(children: .combine)
                }
            }
        }
    }

    @ViewBuilder private func meaning(_ token: RenamePlan.Token) -> some View {
        Text(verbatim: "{\(token.name)}").font(.footnote.monospaced()).foregroundStyle(Theme.ink)
            .fixedSize(horizontal: !typeSize.isAccessibilitySize, vertical: true)
        Text(token.about).font(.footnote).foregroundStyle(Theme.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Puts a token where the cursor is, or in place of what's selected. With the keyboard away it
    /// goes on the end.
    private func insert(_ token: RenamePlan.Token) {
        let words = "{\(token.name)}"
        guard typing, let cursor, case .selection(let place) = cursor.indices, place.upperBound <= pattern.endIndex else {
            // Set apart from a word or another token, but not from a dash or a bracket that's waiting for it
            pattern += (pattern.last.map { $0.isLetter || $0.isNumber || $0 == "}" } ?? false ? " " : "") + words
            return
        }
        let before = pattern.distance(from: pattern.startIndex, to: place.lowerBound)
        var now = pattern
        now.replaceSubrange(place, with: words)
        pattern = now
        self.cursor = TextSelection(insertionPoint: now.index(now.startIndex, offsetBy: before + words.count))
    }

    // ---------------------------------------------------------------- what it would do

    @ViewBuilder private var names: some View {
        if let wrong {
            SoftNote(icon: "exclamationmark.circle", warn: true) { Text(wrong) }
                .accessibilityIdentifier("renameWrong")
            Button("Try again") { again += 1 }.buttonStyle(.quiet)
        } else if let plan {
            Text(summary(plan))
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
                .accessibilityIdentifier("renameSummary")
            Upkeep.Rows(items: Array(plan.rows.prefix(Self.most))) { RenameRow(row: $0) }
                // Names for a pattern that has been changed since, until the new ones are here
                .opacity(planned == pattern ? 1 : 0.5)
            if plan.rows.count > Self.most {
                Text("…and \((plan.rows.count - Self.most).formatted()) more").font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
            }
        } else {
            HStack(spacing: 10) {
                ProgressView().controlSize(.small)
                Text(sent == nil ? "Working out the new names…" : "Checking whether they were renamed…").font(.footnote).foregroundStyle(Theme.muted)
            }
            .padding(.horizontal, 4)
        }
    }

    private func summary(_ plan: RenamePlan) -> AttributedString {
        var many = AttributedString(plan.changes.formatted())
        many.foregroundColor = Theme.ink
        many.font = .footnote.weight(.semibold)
        let skipped = plan.skipped > 0 ? ", \(plan.skipped.formatted()) skipped" : ""
        return many + AttributedString(" of \(plan.rows.count.formatted()) will change\(skipped). You can undo the whole rename afterwards.")
    }

    /// Asks the NAS what the pattern makes of these files, once the typing has rested a moment.
    private func preview() async {
        let asked = pattern
        // Coming back to the page finds the names it had
        guard result == nil, asked != planned else { return }
        if plan != nil || wrong != nil { try? await Task.sleep(for: .milliseconds(200)) }
        guard !Task.isCancelled else { return }
        let ids = items.map(\.id), sent = sent
        var got: RenamePlan?, did: RenameDone?
        let words = await session.attempt { client in
            var now = try await client.renamePreview(ids: ids, pattern: asked)
            if let sent, var seen = sent.plan.outcome(now: now) {
                // It's done after all, or being done, one file after another: over when no more follow
                while seen.done < sent.plan.changes {
                    try await Task.sleep(for: .seconds(2))
                    now = try await client.renamePreview(ids: ids, pattern: asked)
                    guard let more = sent.plan.outcome(now: now), more.done > seen.done else { break }
                    seen = more
                }
                seen.batch = try? await sent.plan.batch(in: client.moveRecords(days: 30, limit: 2000))
                did = seen
            }
            got = now
        }
        guard !Task.isCancelled, asked == pattern else { return }
        if let did, let sent {
            finish(did, with: sent.pattern)
        } else if let got {
            plan = got
            planned = asked
            wrong = nil
        } else if let words {
            wrong = words
            planned = nil
        }
    }

    // ---------------------------------------------------------------- doing it

    /// Has the NAS rename them. When it isn't heard to have done it, the names on the page may be the old
    /// ones, and what it would do to the new ones is another thing: they're read again first.
    private func rename() {
        guard !working, let plan, let planned, planned == pattern else { return }
        working = true
        typing = false
        Task {
            let ids = items.map(\.id)
            var got: RenameDone?, unheard = false
            problem = await session.attempt { client in
                // The one before this wasn't heard of either, and may have been done since these were read
                if let sent {
                    let now = try await client.renamePreview(ids: ids, pattern: planned)
                    guard sent.plan.outcome(now: now) == nil else { return unheard = true }
                }
                do {
                    got = try await client.renameApply(ids: ids, pattern: planned)
                } catch where OneNASClient.mayHaveDone(error) {
                    sent = (plan, planned)
                    unheard = true
                    throw error
                }
            }
            if let got {
                finish(got, with: planned)
            } else if unheard {
                self.plan = nil
                self.planned = nil
                again += 1
            }
            working = false
        }
    }

    private func finish(_ did: RenameDone, with pattern: String) {
        UserDefaults.standard.set(pattern, forKey: Self.key)
        sent = nil
        withAnimation(.snappy) { result = did }
        done?()
    }

    private func undo(_ batch: String) {
        guard !working else { return }
        working = true
        Task {
            var got: RenameDone?
            problem = await session.attempt { got = try await $0.renameUndo(batch) }
            if let got {
                withAnimation(.snappy) { back = got }
                done?()
            }
            working = false
        }
    }

    /// What was renamed, what wasn't and why, and the way back.
    private func outcome(_ result: RenameDone) -> some View {
        let shown = back ?? result
        let skipped = shown.skipped.isEmpty ? "" : ", \(shown.skipped.count.formatted()) skipped"
        return VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                IconTile(icon: shown.done == 0 ? "exclamationmark" : back == nil ? "checkmark" : "arrow.uturn.backward", color: shown.done == 0 ? Theme.warn : nil)
                VStack(alignment: .leading, spacing: 2) {
                    Text(back == nil ? "Renamed \(shown.done.formatted())\(skipped)" : "\(shown.done.formatted()) back to \(shown.done == 1 ? "its old name" : "their old names")\(skipped)")
                        .font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                    if back == nil, result.batch != nil {
                        Text("You can undo it here now, or later in History.").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("renameResult")
            if !shown.skipped.isEmpty {
                Upkeep.Lines(leading: true) {
                    ForEach(Array(shown.skipped.prefix(Self.most).enumerated()), id: \.offset) { _, skip in
                        VStack(alignment: .leading, spacing: 2) {
                            // Putting names back, the NAS says which move it was, not which file
                            if back == nil, let name = name(of: skip.id) { Text(name).font(.subheadline).foregroundStyle(Theme.ink) }
                            Text("skipped: \(skip.reason)").font(.footnote).foregroundStyle(Theme.muted)
                        }
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityElement(children: .combine)
                    }
                }
            }
            HStack(spacing: 10) {
                Button("Done") { dismiss() }.buttonStyle(.primary).accessibilityIdentifier("renameDone")
                if back == nil, let batch = result.batch {
                    Button("Undo") { asksUndo = true }
                        .buttonStyle(.quiet)
                        .accessibilityIdentifier("renameUndo")
                        .confirmationDialog("Put the \(result.done == 1 ? "renamed file back to its old name" : "\(result.done.formatted()) renamed files back to their old names")?",
                                            isPresented: $asksUndo, titleVisibility: .visible) {
                            Button("Put \(result.done == 1 ? "it" : "them") back") { undo(batch) }
                        }
                }
            }
            .disabled(working)
        }
        .card()
    }

    private func name(of id: Int) -> String? {
        plan?.rows.first { $0.id == id }.map { Upkeep.name($0.from) } ?? items.first { $0.id == id }?.name
    }
}

/// A file's name now, and what it would become or why it's left alone.
private struct RenameRow: View {
    var row: RenamePlan.Row

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(Upkeep.name(row.from)).font(.footnote).foregroundStyle(Theme.muted)
                .accessibilityLabel("Now: \(Upkeep.name(row.from))")
            Group {
                if let error = row.error {
                    Text("skipped: \(error)").foregroundStyle(Theme.muted)
                } else if row.same == true {
                    Text("no change").foregroundStyle(Theme.muted)
                } else {
                    Text(Upkeep.name(row.to ?? "")).fontWeight(.medium).foregroundStyle(Theme.ink)
                        .accessibilityLabel("Becomes: \(Upkeep.name(row.to ?? ""))")
                }
            }
            .font(.subheadline)
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .accessibilityElement(children: .combine)
    }
}
