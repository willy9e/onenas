import SwiftUI

// What the add-ons put on a file's page: a document counted among the invoices or the resumes, and
// something you own written down from its receipt.

extension ItemPieces {
    /// Something an add-on does with a file. Which files it's offered on goes by the web's rules.
    enum Errand: CaseIterable, Sendable {
        case invoice, resume, inventory

        /// The add-on it comes with.
        var addon: String {
            switch self {
            case .invoice: "business"
            case .resume: "resumes"
            case .inventory: "household"
            }
        }

        var title: String {
            switch self {
            case .invoice: "Add as an invoice I sent"
            case .resume: "Add to Resumes"
            case .inventory: "Add to inventory"
            }
        }

        var icon: String { self == .inventory ? "shippingbox" : "briefcase" }

        /// The inventory is for everyone who may change files. The other two add-ons are the owner's.
        func isOffered(to me: Me) -> Bool { self == .inventory ? me.canEdit : me.owner }

        /// An invoice with an amount; what reads like a resume and isn't called one, which OneNAS found
        /// already; whatever was paid for.
        func suits(_ item: Item) -> Bool {
            func says(_ words: [String?], _ pattern: String) -> Bool {
                words.compactMap(\.self).joined(separator: " ").range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
            }
            let costs = (item.amount ?? 0) != 0
            return switch self {
            case .invoice:
                costs && says([item.docType], "invoice")
            case .resume:
                ["pdf", "document"].contains(item.kind) && !says([item.title, item.name], #"resume|résumé|\bcv\b|curriculum|cover letter"#)
                    && says([item.summary], "resume|résumé|curriculum|work history|professional experience|cover letter|job application")
            case .inventory:
                costs || says([item.docType, item.title], "receipt|invoice|order")
            }
        }
    }

    /// What the add-ons that are on do with this file, for this account.
    static func errands(for item: Item, with config: ServerConfig?) -> [Errand] {
        guard let config, config.addons != nil else { return [] }
        return Errand.allCases.filter { config.has(addon: $0.addon) && $0.isOffered(to: config.me) && $0.suits(item) }
    }

    // ---------------------------------------------------------------- something you own

    /// An entry for the home inventory while it's being filled in.
    struct Owned: Equatable, Sendable {
        var name = "", category = "", brand = "", model = "", serial = "", room = "", price = "", notes = ""
        var bought: Date?, warranty: Date?

        init(_ read: InventoryEntry = InventoryEntry()) {
            (name, brand, model, serial) = (read.name ?? "", read.brand ?? "", read.model ?? "", read.serial ?? "")
            price = DetailsEditor.shown(read.price)
            (bought, warranty) = (read.purchased, read.warrantyUntil)
        }

        /// As the NAS takes it, with the file it's from. Nil when the price isn't a number.
        func body(from file: Int) -> J? {
            func tidy(_ text: String) -> J { .s(text.trimmingCharacters(in: .whitespacesAndNewlines)) }
            let cost = DetailsEditor.amount(price)
            guard cost != nil || price.allSatisfy(\.isWhitespace) else { return nil }
            return ["name": tidy(name), "category": .s(category), "brand": tidy(brand), "model": tidy(model), "serial": tidy(serial),
                    "room": tidy(room), "price": cost.map(J.s) ?? .null, "purchased": DetailsEditor.day(bought),
                    "warranty_until": DetailsEditor.day(warranty), "notes": tidy(notes), "files": .ints([file])]
        }
    }

    /// The web's "Add to inventory" on a receipt: what OneNAS read off it, filled in, to look over, add to
    /// and save.
    struct InventorySheet: View {
        var item: Item
        /// Told what to say once it's in.
        var saved: (String) -> Void
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var start: Loaded<Start> = .waiting

        fileprivate struct Start: Sendable {
            var entry: Owned
            var categories: [String]
        }

        var body: some View {
            NavigationStack {
                LoadedView(state: start, retry: load, onItsOwn: true) { InventoryForm(item: item, start: $0, saved: saved, close: { dismiss() }) }
                    .navigationTitle("Add to the inventory")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        if start.value == nil {
                            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                        }
                    }
                    .task { await load() }
            }
        }

        private func load() async {
            await session.load($start) { client in
                async let read = client.inventoryEntry(from: item.id)
                async let categories = client.inventoryCategories()
                return try await Start(entry: Owned(read), categories: categories)
            }
        }
    }

    private struct InventoryForm: View {
        var item: Item
        var start: InventorySheet.Start
        var saved: (String) -> Void
        var close: () -> Void
        @Environment(Session.self) private var session
        @State private var entry: Owned
        @State private var working = false
        @State private var problem: String?

        init(item: Item, start: InventorySheet.Start, saved: @escaping (String) -> Void, close: @escaping () -> Void) {
            (self.item, self.start, self.saved, self.close) = (item, start, saved, close)
            _entry = State(initialValue: start.entry)
        }

        private var name: String { entry.name.trimmingCharacters(in: .whitespacesAndNewlines) }

        var body: some View {
            CardForm {
                Section("What it is") {
                    TextField("What it is", text: $entry.name).accessibilityIdentifier("inventoryName")
                }
                Section {
                    Picker("Category", selection: $entry.category) {
                        Text("(none)").tag("")
                        ForEach(start.categories, id: \.self) { Text($0).tag($0) }
                    }
                    field("Brand or store", $entry.brand)
                    field("Model", $entry.model)
                    field("Serial number", $entry.serial)
                    field("Room", $entry.room, hint: "Garage, office…")
                }
                Section {
                    day("Bought", $entry.bought)
                    field("Price", $entry.price, hint: "0.00").keyboardType(.decimalPad)
                    day("Warranty until", $entry.warranty)
                }
                Section("Notes") {
                    WordsEditor(name: "Notes", text: $entry.notes).padding(.horizontal, -5)
                }
                Section {
                    SettingsLabel(title: item.displayName, icon: Kind.icon(item.kind, type: item.type))
                } header: {
                    Text("Receipts, photos, manuals")
                } footer: {
                    Text("It stays where it is. The inventory's claim pack has a copy of it.")
                }
            }
            .disabled(working)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Filing.CancelButton(changed: entry != start.entry, close: close).disabled(working) }
                ToolbarItem(placement: .confirmationAction) {
                    if working { ProgressView() } else {
                        Button("Save", action: save).disabled(name.isEmpty).accessibilityIdentifier("inventorySave")
                    }
                }
            }
            .problem($problem)
            // Closed while the NAS is at it, nobody would know whether it's in
            .interactiveDismissDisabled(working || entry != start.entry)
        }

        private func field(_ label: String, _ text: Binding<String>, hint: String = "") -> some View {
            LabeledContent(label) {
                TextField(label, text: text, prompt: hint.isEmpty ? nil : .standIn(hint)).multilineTextAlignment(.trailing)
                    .accessibilityLabel(label)
            }
        }

        /// A day there may not be: a switch, and the day once it's on.
        @ViewBuilder private func day(_ label: String, _ date: Binding<Date?>) -> some View {
            Toggle(label, isOn: Binding(get: { date.wrappedValue != nil }, set: { date.wrappedValue = $0 ? .now : nil }))
            if let picked = date.wrappedValue {
                DatePicker(label, selection: Binding(get: { picked }, set: { date.wrappedValue = $0 }), displayedComponents: .date).labelsHidden()
            }
        }

        private func save() {
            guard let body = entry.body(from: item.id) else {
                return problem = "That price isn't a number. Type it like \(DetailsEditor.shown(128.4))."
            }
            let words = "Added \(name) to the inventory"
            working = true
            Task {
                defer { working = false }
                var isIn = false
                problem = await session.attempt {
                    try await $0.addToInventory(body)
                    isIn = true
                }
                if isIn {
                    saved(words)
                    close()
                }
            }
        }
    }
}
