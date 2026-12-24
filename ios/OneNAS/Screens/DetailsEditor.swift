import SwiftUI

/// Change what OneNAS knows about a file, under the names the web app's form gives each detail
/// and in its order: the title, the kind of document, who it's from, an amount, its dates, the
/// summary, a category and tags.
struct DetailsEditor: View {
    var item: Item
    var saved: (Item) -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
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
    @State private var filled = false
    @FocusState private var typingTag: Bool

    var body: some View {
        NavigationStack {
            CardForm {
                Section("Title") {
                    TextField(item.name, text: $title)
                }
                Section {
                    Picker("Document type", selection: $docType) {
                        Text("(none)").tag("")
                        ForEach(options(session.config?.docTypes ?? [], docType), id: \.self) { Text($0.capitalized).tag($0) }
                    }
                    LabeledContent("From") { TextField("Company or person", text: $from).multilineTextAlignment(.trailing) }
                    LabeledContent("Amount") { TextField("0.00", text: $amount).keyboardType(.decimalPad).multilineTextAlignment(.trailing) }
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
                        ChipFlow(spacing: 8, lineSpacing: 8) {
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
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Save") { save() }.disabled(working) }
            }
            .problem($problem)
            .onAppear(perform: fill)
        }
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
            HStack(spacing: 10) {
                DatePicker(label, selection: Binding(get: { date.wrappedValue ?? picked }, set: { date.wrappedValue = $0 }), displayedComponents: .date)
                    .labelsHidden()
                Spacer(minLength: 0)
                if counts { DueChip(expires: picked, daysLeft: Words.daysUntil(picked)) }
            }
        }
    }

    private func fill() {
        guard !filled else { return }
        filled = true
        title = item.title ?? ""
        summary = item.summary ?? ""
        from = item.correspondent ?? ""
        category = item.category ?? ""
        docType = item.docType ?? ""
        amount = item.amount.map { $0.formatted(.number.grouping(.never).precision(.fractionLength(0...2)).locale(Locale(identifier: "en_US_POSIX"))) } ?? ""
        tags = (item.tags ?? []).uniqued()
        dated = item.docDate
        due = item.expires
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

    nonisolated static func day(_ date: Date?) -> J {
        guard let date else { return .null }
        let c = Calendar.current.dateComponents([.year, .month, .day], from: date)
        return .s(String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0))
    }

    private func save() {
        // Only what changed goes, so a detail that wasn't touched stays as OneNAS read it.
        var changes: [String: J] = [:]
        if title != (item.title ?? "") { changes["title"] = .s(title) }
        if summary != (item.summary ?? "") { changes["summary"] = .s(summary) }
        if from != (item.correspondent ?? "") { changes["correspondent"] = .s(from) }
        if category != (item.category ?? "") { changes["category"] = .s(category) }
        if docType != (item.docType ?? "") { changes["doc_type"] = .s(docType) }
        // A tag still in the box counts: Save shouldn't lose it for want of a Return
        let list = Self.adding(newTag, to: tags)
        if Set(list) != Set(item.tags ?? []) { changes["tags"] = .strings(list) }
        let typed = amount.replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces)
        if Double(typed) != item.amount { changes["amount"] = typed.isEmpty ? .null : .s(typed) }
        if Self.day(dated) != Self.day(item.docDate) { changes["doc_date"] = Self.day(dated) }
        if Self.day(due) != Self.day(item.expires) { changes["expires"] = Self.day(due) }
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
