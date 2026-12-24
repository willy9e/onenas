import SwiftUI

/// Change what OneNAS knows about a file, under the names the web app's form gives each detail
/// and in its order: the title, the kind of document, who it's from, an amount, its dates, the
/// summary, a category and tags.
struct DetailsEditor: View {
    var item: Item
    var saved: (Item) -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var title = ""
    @State private var summary = ""
    @State private var from = ""
    @State private var category = ""
    @State private var docType = ""
    @State private var amount = ""
    @State private var tags: [String] = []
    /// A tag that's being typed and isn't on the list yet.
    @State private var newTag = ""
    @State private var dated: Date?
    @State private var due: Date?
    @State private var problem: String?
    @State private var working = false
    /// The file as it was when the form was filled from it. Save sends what differs from this, and
    /// not from whatever the page behind has learned since: a form filled before the NAS had said
    /// everything about the file would otherwise wipe what it didn't know.
    @State private var base: Item?
    /// The amount as the form first showed it, to tell one that was changed from one left alone.
    @State private var amountWas = ""
    @State private var discarding = false
    @FocusState private var typingTag: Bool

    /// The days the NAS takes for a document: it keeps dates from 1990 to 2100.
    private static let days: ClosedRange<Date> = (Dates.day("1990-01-01") ?? .distantPast)...(Dates.day("2100-12-31") ?? .distantFuture)

    var body: some View {
        NavigationStack {
            CardForm {
                Section("Title") {
                    TextField("Title", text: $title, prompt: Text(item.name))
                }
                Section {
                    Picker("Document type", selection: $docType) {
                        Text("(none)").tag("")
                        ForEach(options(session.config?.docTypes ?? [], docType), id: \.self) { Text($0.capitalized).tag($0) }
                    }
                    LabeledContent("From") { TextField("From", text: $from, prompt: Text("Company or person")).multilineTextAlignment(.trailing) }
                    LabeledContent("Amount") { TextField("Amount", text: $amount, prompt: Text("0.00")).keyboardType(.decimalPad).multilineTextAlignment(.trailing) }
                }
                Section {
                    day("Document date", $dated)
                    day("Ends / due", $due, counts: true)
                } footer: {
                    Text("A file with a due date shows under Coming up on Home.")
                }
                Section {
                    TextEditor(text: $summary)
                        .frame(minHeight: 90)
                        .accessibilityLabel("Summary")
                        .overlay(alignment: .topLeading) {
                            // The web form's hint, where the first line would start
                            if summary.isEmpty {
                                Text("No summary yet").foregroundStyle(Theme.muted).padding(.top, 8).padding(.leading, 5)
                                    .allowsHitTesting(false)
                                    .accessibilityHidden(true)
                            }
                        }
                } header: {
                    Text(item.locked == true ? "Summary · edited" : "Summary")
                }
                Section {
                    Picker("Category", selection: $category) {
                        Text("(none)").tag("")
                        ForEach(options(session.config?.categories ?? [], category), id: \.self) { Text($0).tag($0) }
                    }
                }
                Section {
                    if !tags.isEmpty {
                        Flow(spacing: 8, lineSpacing: 8) {
                            ForEach(tags, id: \.self) { tag in
                                Button { tags.removeAll { $0 == tag } } label: { SearchChip(text: tag, removes: true) }
                                    .buttonStyle(.plain)
                                    .accessibilityLabel("Remove tag \(tag)")
                            }
                        }
                        .padding(.vertical, 4)
                    }
                    TextField("Add a tag", text: $newTag)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($typingTag)
                        .onSubmit {
                            // Return adds the tag and stays for the next. On an empty line it's done.
                            let more = !newTag.trimmingCharacters(in: .whitespaces).isEmpty
                            addTags()
                            typingTag = more
                        }
                        .onChange(of: newTag) { _, now in
                            if now.contains(",") { addTags() }
                        }
                } header: {
                    Text("Tags")
                } footer: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("A comma or Return adds a tag. Tap one to take it off.")
                        if item.locked == true {
                            Text("You've edited this file, so the AI won't overwrite its tags or category.")
                        }
                    }
                }
            }
            .navigationTitle("Details")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    // Cancel, like a swipe down, doesn't throw away what was typed without asking
                    Button("Cancel") { if changed { discarding = true } else { dismiss() } }
                        // On the button itself: iOS draws the question beside what it's attached to
                        .confirmationDialog("Discard your changes?", isPresented: $discarding, titleVisibility: .visible) {
                            Button("Discard changes", role: .destructive) { dismiss() }
                            Button("Keep editing", role: .cancel) {}
                        }
                }
                ToolbarItem(placement: .confirmationAction) { Button("Save") { save() }.disabled(working) }
            }
            .problem($problem)
            .onAppear(perform: fill)
        }
        .interactiveDismissDisabled(changed)
    }

    /// The NAS's list, plus what the file already has if the list has since lost it.
    private func options(_ list: [String], _ now: String) -> [String] {
        now.isEmpty || list.contains(now) ? list : list + [now]
    }

    /// A date the file may not have: a switch, and the day once it's on. The due date also says
    /// how soon that is, as the web's form does beside its own.
    @ViewBuilder private func day(_ label: String, _ date: Binding<Date?>, counts: Bool = false) -> some View {
        Toggle(label, isOn: Binding(get: { date.wrappedValue != nil }, set: { date.wrappedValue = $0 ? Date() : nil }))
        if let picked = date.wrappedValue {
            // How soon it is stands under the day where the type is too large for one line
            let under = typeSize.isAccessibilitySize
            let line = under ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 10))
            line {
                DatePicker(label, selection: Binding(get: { date.wrappedValue ?? picked }, set: { date.wrappedValue = $0 }), in: Self.days,
                           displayedComponents: .date)
                    .labelsHidden()
                if counts {
                    DueChip(expires: picked, daysLeft: Words.daysUntil(picked)).frame(maxWidth: .infinity, alignment: under ? .leading : .trailing)
                }
            }
        }
    }

    private func fill() {
        guard base == nil else { return }
        base = item
        title = item.title ?? ""
        summary = item.summary ?? ""
        from = item.correspondent ?? ""
        category = item.category ?? ""
        docType = item.docType ?? ""
        amount = Self.shown(item.amount)
        amountWas = amount
        tags = (item.tags ?? []).uniqued()
        dated = item.docDate
        due = item.expires
    }

    /// An amount as the field shows it: this iPhone's digits and decimal mark, nothing between the
    /// thousands, and cents only when there are some.
    nonisolated static func shown(_ amount: Double?, locale: Locale = .current) -> String {
        guard let amount else { return "" }
        let cents = amount == amount.rounded() ? 0 : 2
        return amount.formatted(.number.grouping(.never).precision(.fractionLength(cents)).locale(locale))
    }

    /// What was typed for an amount, as the NAS takes one ("1234.56"). Nil when it isn't a number.
    /// It reads what a person types or pastes: any script's digits, a comma or a point before the
    /// cents, and whatever stands between the thousands ("1,234.56", "1.234,56", "1 234,56").
    nonisolated static func amount(_ typed: String, locale: Locale = .current) -> String? {
        var text = "", negative = false
        for ch in typed {
            if let digit = ch.wholeNumberValue, (0...9).contains(digit) {
                text.append(String(digit))
            } else if ch == "," || ch == "." {
                text.append(ch)
            } else if ch == "\u{066B}" {                  // the Arabic decimal mark
                text.append("d")
            } else if ch == "-" || ch == "\u{2212}" {
                guard text.isEmpty, !negative else { return nil }
                negative = true
            } else if ch.isWhitespace || ch == "'" || ch == "\u{2019}" || ch == "\u{066C}"
                        || ch.unicodeScalars.allSatisfy({ $0.properties.generalCategory == .currencySymbol }) {
                continue                                    // between the thousands, or the currency's own sign
            } else {
                return nil
            }
        }
        let commas = text.filter { $0 == "," }.count, points = text.filter { $0 == "." }.count
        var mark: Character?
        if text.contains("d") {
            guard text.filter({ $0 == "d" }).count == 1 else { return nil }
            mark = "d"
        } else if commas > 0, points > 0 {
            // Both kinds: the one that comes last is before the cents, the other between the thousands
            guard let comma = text.lastIndex(of: ","), let point = text.lastIndex(of: ".") else { return nil }
            mark = comma > point ? "," : "."
            if text.filter({ $0 == mark }).count > 1 { return nil }
        } else if commas + points == 1 {
            // One alone is the decimal mark when it's this iPhone's own, and also when what follows
            // isn't three digits or what's before is nothing much: "12,5", "0.125". Else it's "1,234".
            let one: Character = commas == 1 ? "," : "."
            if let at = text.firstIndex(of: one) {
                let before = text[..<at], after = text[text.index(after: at)...]
                if String(one) == (locale.decimalSeparator ?? ".") || after.count != 3 || before.isEmpty || before.allSatisfy({ $0 == "0" }) {
                    mark = one
                }
            }
        }
        let halves = mark.map { text.split(separator: $0, maxSplits: 1, omittingEmptySubsequences: false) } ?? [Substring(text)]
        let cents = halves.count > 1 ? String(halves[1]) : ""
        guard cents.allSatisfy(\.isNumber) else { return nil }
        // What's left before the cents stands between thousands, so it has to sit like that: "12.50."
        // is a slip of the finger, not 1250. India groups by two after the first three: "1,00,000".
        let groups = halves[0].split(omittingEmptySubsequences: false) { $0 == "," || $0 == "." || $0 == "d" }
        if groups.count > 1 {
            guard (1...3).contains(groups[0].count), groups.last?.count == 3,
                  groups.dropFirst().dropLast().allSatisfy({ (2...3).contains($0.count) }) else { return nil }
        }
        let whole = groups.joined()
        guard !(whole.isEmpty && cents.isEmpty) else { return nil }
        let number = (negative ? "-" : "") + (whole.isEmpty ? "0" : whole) + (cents.isEmpty ? "" : "." + cents)
        // The NAS keeps amounts under a hundred billion; more than that it wouldn't take as a number
        guard let value = Double(number), value.isFinite, abs(value) < 1e11 else { return nil }
        return number
    }

    /// The list with what's typed added to it: small letters, as OneNAS keeps tags, and each one once.
    nonisolated static func adding(_ typed: String, to list: [String]) -> [String] {
        typed.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces).lowercased() }.filter { !$0.isEmpty }
            .reduce(into: list) { all, tag in
                if !all.contains(tag) { all.append(tag) }
            }
    }

    private func addTags() {
        tags = Self.adding(newTag, to: tags)
        newTag = ""
    }

    /// A day as the NAS takes one, by its calendar and not the one this iPhone shows.
    nonisolated static func day(_ date: Date?) -> J {
        guard let date else { return .null }
        return .s(Dates.dayText(date))
    }

    /// What Save would send: only what differs from the file the form was filled from, so a detail
    /// that wasn't touched stays as OneNAS read it. And whether the amount typed can't be read.
    private var edits: (changes: [String: J], badAmount: Bool) {
        guard let base else { return ([:], false) }
        var changes: [String: J] = [:]
        if title != (base.title ?? "") { changes["title"] = .s(title) }
        if summary != (base.summary ?? "") { changes["summary"] = .s(summary) }
        if from != (base.correspondent ?? "") { changes["correspondent"] = .s(from) }
        if category != (base.category ?? "") { changes["category"] = .s(category) }
        if docType != (base.docType ?? "") { changes["doc_type"] = .s(docType) }
        // A tag still in the box counts: Save shouldn't lose it for want of a Return
        let list = Self.adding(newTag, to: tags)
        if Set(list) != Set(base.tags ?? []) { changes["tags"] = .strings(list) }
        // The amount goes by what was typed: text that isn't a number is said, never quietly dropped
        var badAmount = false
        let typed = amount.trimmingCharacters(in: .whitespaces)
        if typed != amountWas {
            if typed.isEmpty {
                if base.amount != nil { changes["amount"] = .null }
            } else if let number = Self.amount(typed) {
                if Double(number) != base.amount { changes["amount"] = .s(number) }
            } else {
                badAmount = true
            }
        }
        if Self.day(dated) != Self.day(base.docDate) { changes["doc_date"] = Self.day(dated) }
        if Self.day(due) != Self.day(base.expires) { changes["expires"] = Self.day(due) }
        return (changes, badAmount)
    }

    /// Something on the form differs from the file: closing it would lose that.
    private var changed: Bool {
        let now = edits
        return !now.changes.isEmpty || now.badAmount
    }

    private func save() {
        let (changes, badAmount) = edits
        if badAmount { return problem = "That amount isn't a number. Type it like \(Self.shown(128.4))." }
        guard !changes.isEmpty else { return dismiss() }
        working = true
        Task {
            defer { working = false }
            var now: Item?
            problem = await session.attempt { now = try await $0.edit(item: item.id, changes) }
            if let now {
                saved(now)
                dismiss()
            }
        }
    }
}
