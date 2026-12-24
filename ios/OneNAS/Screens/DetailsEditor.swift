import SwiftUI

/// Change what OneNAS knows about a file: its title, where it's from, dates, category and tags.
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
    @State private var tags = ""
    @State private var dated: Date?
    @State private var due: Date?
    @State private var problem: String?
    @State private var working = false
    @State private var filled = false

    var body: some View {
        NavigationStack {
            CardForm {
                Section("Title") {
                    TextField(item.name, text: $title)
                }
                Section("Summary") {
                    TextEditor(text: $summary).frame(minHeight: 90).accessibilityLabel("Summary")
                }
                Section {
                    Picker("Category", selection: $category) {
                        Text("None").tag("")
                        ForEach(options(session.config?.categories ?? [], category), id: \.self) { Text($0).tag($0) }
                    }
                    Picker("Type", selection: $docType) {
                        Text("None").tag("")
                        ForEach(options(session.config?.docTypes ?? [], docType), id: \.self) { Text($0.capitalized).tag($0) }
                    }
                    LabeledContent("From") { TextField("Who sent it", text: $from).multilineTextAlignment(.trailing) }
                    LabeledContent("Amount") { TextField("None", text: $amount).keyboardType(.decimalPad).multilineTextAlignment(.trailing) }
                }
                Section {
                    day("Dated", $dated)
                    day("Due or ends", $due)
                } footer: {
                    Text("A file with a due date shows under Coming up on Home.")
                }
                Section {
                    TextField("bills, 2026, roof", text: $tags).textInputAutocapitalization(.never).autocorrectionDisabled()
                } header: { Text("Tags") } footer: { Text("Separated by commas.") }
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

    @ViewBuilder private func day(_ label: String, _ date: Binding<Date?>) -> some View {
        Toggle(label, isOn: Binding(get: { date.wrappedValue != nil }, set: { date.wrappedValue = $0 ? Date() : nil }))
        if date.wrappedValue != nil {
            DatePicker(label, selection: Binding(get: { date.wrappedValue ?? Date() }, set: { date.wrappedValue = $0 }), displayedComponents: .date)
                .labelsHidden()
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
        tags = (item.tags ?? []).joined(separator: ", ")
        dated = item.docDate
        due = item.expires
    }

    static func day(_ date: Date?) -> J {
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
        let list = tags.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces).lowercased() }.filter { !$0.isEmpty }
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
