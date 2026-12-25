import SwiftUI

// What can be done with many selected files beyond the web's own bar over a listing: their details on one
// form, copies of them for other apps, and what a file's page has the NAS do with that one file.

// MARK: - Words and small values

extension FilesExtra {
    /// What came of asking for something file by file: how many it was done for, which ones it wasn't, and why
    /// the first of those wasn't.
    struct EachResult: Equatable, Sendable {
        var done = 0
        var left: [Int] = []
        var why: String?
    }

    /// Asks the NAS something about each of many files, one after another, for what it takes a file at a time.
    /// One that it won't do it for, or that has gone, doesn't keep the others from their turn. When that's all
    /// of them it's a failure, and says why. A NAS that stops answering half way isn't asked about the rest,
    /// and how far it came is told all the same.
    @MainActor static func each(_ ids: [Int], _ ask: @MainActor (Int) async throws -> Void) async throws -> EachResult {
        var came = EachResult(), trouble: APIError?
        for (index, id) in ids.enumerated() {
            do {
                try await ask(id)
                came.done += 1
            } catch let refusal as APIError where refusal.isRefusal || refusal.isGone {
                came.left.append(id)
                trouble = trouble ?? refusal
            } catch let end as APIError where came.done > 0 && end != .notSignedIn {
                came.left += ids[index...]
                came.why = end.localizedDescription
                return came
            }
        }
        if came.done == 0, let trouble { throw trouble }
        came.why = trouble.map { $0.isGone ? "Some of them aren't there any more." : $0.localizedDescription }
        return came
    }

    /// What's said when the NAS will see to files by and by. `then` is what becomes of them, or of the only one.
    static func queued(_ came: EachResult, one: String, then: String) -> BulkResult {
        guard let why = came.why else { return BulkResult(words: "Queued \(files(came.done)). \(came.done == 1 ? one : then)") }
        return BulkResult(words: "Queued \(came.done.formatted()) of \((came.done + came.left.count).formatted())", why: why, left: came.left)
    }

    /// What's said once pictures are marked sensitive, or not: what becomes of them goes by this account's own
    /// choice for such pictures.
    static func marked(_ n: Int, sensitive: Bool, _ mode: SensitiveMode) -> String {
        guard sensitive else { return "Marked \(files(n)) as not sensitive" }
        let what = "Marked \(files(n)) as sensitive: \(n == 1 ? "it's" : "they're")"
        return switch mode {
        case .show: "\(what) still shown, by your Photos options"
        case .blur: "\(what) blurred now"
        case .hide: "\(what) hidden now"
        }
    }

    /// The tags that any of these files has, those that most of them have first.
    static func tags(of files: [Item]) -> [String] {
        let counts = files.reduce(into: [String: Int]()) { counts, file in
            for tag in Set(file.tags ?? []) { counts[tag, default: 0] += 1 }
        }
        return counts.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }.map(\.key)
    }
}

private extension APIError {
    var isGone: Bool { if case .notFound = self { true } else { false } }
}

// MARK: - The rest of the bar

extension FilesExtra {
    /// What was picked from the bar's More, for all the selected files or for those it names.
    enum BulkWish {
        case tag(BulkTagging), category(String), details, copies, rename, pages
        case sensitive([Item], Bool), searchable([Item]), vision([Item])
    }

    /// The rest of the web's bulk bar, and what a file's page can do that's as good for many: the same over a
    /// folder and over what a search found.
    struct BulkMore: View {
        @Environment(Session.self) private var session
        /// The selected ones.
        var files: [Item]
        var wish: (BulkWish) -> Void
        @State private var asksToRead = false

        var body: some View {
            let isOwner = session.config?.me.owner == true
            let pictures = files.filter { $0.kind == "image" || $0.kind == "video" }
            let pdfs = files.filter { $0.type == "pdf" }, pages = files.filter { $0.kind == "pdf" || $0.kind == "image" }
            Menu {
                Button("Add tag", systemImage: "tag") { wish(.tag(.add)) }
                Button("Remove tag", systemImage: "tag.slash") { wish(.tag(.remove)) }
                Menu("Set category", systemImage: "square.grid.2x2") {
                    Button("(none)") { wish(.category("")) }
                    ForEach(session.config?.categories ?? [], id: \.self) { name in
                        Button(name) { wish(.category(name)) }
                    }
                }
                Button("Edit details…", systemImage: "square.and.pencil") { wish(.details) }
                Section {
                    Button("Share or save copies", systemImage: "square.and.arrow.up") { wish(.copies) }
                    Button("Rename…", systemImage: "pencil") { wish(.rename) }
                    if FilesExtra.arePages(files) {
                        Button(files.count > 1 ? "Combine into a PDF" : "Edit pages", systemImage: "doc.on.doc") { wish(.pages) }
                    }
                }
                Section {
                    if !pictures.isEmpty {
                        let on = !pictures.allSatisfy { $0.sensitive == true }
                        Button(words(on ? "Mark as sensitive" : "Not sensitive", pictures), systemImage: on ? "eye.slash" : "eye") { wish(.sensitive(pictures, on)) }
                    }
                    if isOwner, !pdfs.isEmpty {
                        Button(words("Make searchable", pdfs), systemImage: "doc.text.magnifyingglass") { wish(.searchable(pdfs)) }
                    }
                    if isOwner, !pages.isEmpty, session.config?.has(addon: "ai") == true {
                        Button(words("Read with AI vision", pages), systemImage: "text.viewfinder") { asksToRead = true }
                    }
                }
            } label: {
                BulkLabel(title: "More", icon: "ellipsis.circle")
            }
            .accessibilityLabel("More for the selected files")
            .confirmationDialog("Read \(FilesExtra.files(pages.count)) with AI vision?", isPresented: $asksToRead, titleVisibility: .visible) {
                Button("Read with AI vision") { wish(.vision(pages)) }
            } message: {
                Text(pages.count == 1 ? "The AI looks at each page of it." : "The AI looks at each page, one file after another. Many can take it a while.")
            }
        }

        /// What's for some of the selected files only says for how many.
        private func words(_ title: String, _ some: [Item]) -> String {
            some.count == files.count ? title : "\(title) (\(some.count.formatted()) of \(files.count.formatted()))"
        }
    }

    @MainActor static func mark(_ ids: [Int], sensitive: Bool, _ mode: SensitiveMode, on client: OneNASClient) async throws -> BulkResult {
        let came = try await each(ids) { try await client.markSensitive(item: $0, on: sensitive) }
        Marks.shared.mark(ids.filter { !came.left.contains($0) }, sensitive)
        return BulkResult(words: marked(came.done, sensitive: sensitive, mode), why: came.why, left: came.left)
    }

    @MainActor static func makeSearchable(_ ids: [Int], on client: OneNASClient) async throws -> BulkResult {
        queued(try await each(ids) { try await client.makeSearchable(item: $0) },
               one: "It'll be a searchable PDF in a minute or two.", then: "OneNAS makes them searchable one after another.")
    }

    @MainActor static func readWithAI(_ ids: [Int], on client: OneNASClient) async throws -> BulkResult {
        queued(try await each(ids) { try await client.readWithAI(item: $0) }, one: "The AI will read it next.", then: "The AI will read them next.")
    }
}

// MARK: - The details of many files

extension FilesExtra {
    /// What's to be changed about many files' details. What's nil or empty stays as each file has it.
    struct BulkDetails: Equatable, Sendable {
        enum Day: Equatable, Sendable { case off, on(Date) }

        /// "" takes it off, as for the category.
        var docType: String?
        var from = ""
        var category: String?
        var dated: Day?
        var due: Day?
        var adding: [String] = []
        var removing: Set<String> = []

        /// What the NAS changes for all of them at once, under its own names. Nil when none of that is wanted.
        func together(_ ids: [Int]) -> J? {
            var body: [String: J] = [:]
            if !adding.isEmpty { body["add_tags"] = .strings(adding) }
            let removing = removing.subtracting(adding)
            if !removing.isEmpty { body["remove_tags"] = .strings(removing.sorted()) }
            if let category { body["category"] = .s(category) }
            guard !body.isEmpty else { return nil }
            body["ids"] = .ints(ids)
            return .o(body)
        }

        /// What it only takes a file at a time.
        var apart: [String: J] {
            var changes: [String: J] = [:]
            if let docType { changes["doc_type"] = .s(docType) }
            let from = from.trimmingCharacters(in: .whitespacesAndNewlines)
            if !from.isEmpty { changes["correspondent"] = .s(from) }
            for (name, day) in [("doc_date", dated), ("expires", due)] {
                switch day {
                case .on(let date): changes[name] = DetailsEditor.day(date)
                case .off: changes[name] = .null
                case nil: break
                }
            }
            return changes
        }

        var isEmpty: Bool { apart.isEmpty && together([]) == nil }
    }

    @MainActor static func edit(_ ids: [Int], _ details: BulkDetails, on client: OneNASClient) async throws -> BulkResult {
        if let together = details.together(ids) { try await client.act("/api/items/bulk", together) }
        let apart = details.apart
        guard !apart.isEmpty else { return BulkResult(words: "Updated \(files(ids.count))") }
        let came = try await each(ids) { _ = try await client.edit(item: $0, apart) }
        return BulkResult(words: "Updated \(files(came.done))", why: came.why, left: came.left)
    }

    /// The form for them, with the names a file's own form has.
    struct BulkDetailsSheet: View {
        var files: [Item]
        var save: (BulkDetails) -> Void
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var details: BulkDetails
        /// A tag that's being typed and isn't on the list yet.
        @State private var newTag = ""
        @FocusState private var isTagging: Bool

        /// `details` is what to begin with: what was filled in before and didn't get to the NAS.
        init(files: [Item], details: BulkDetails = BulkDetails(), save: @escaping (BulkDetails) -> Void) {
            (self.files, self.save) = (files, save)
            _details = State(initialValue: details)
        }

        /// The days the NAS takes for a document.
        private static let days = (Dates.day("1990-01-01") ?? .distantPast)...(Dates.day("2100-12-31") ?? .distantFuture)

        /// With the tag that's still in the box: saving shouldn't lose it for want of a Return.
        private var all: BulkDetails {
            var all = details
            all.adding = DetailsEditor.adding(newTag, to: all.adding)
            return all
        }

        var body: some View {
            NavigationStack {
                CardForm {
                    Section {
                        Picker("Document type", selection: $details.docType) {
                            Text("Leave as is").tag(String?.none)
                            Text("(none)").tag(String?.some(""))
                            DocTypeChoices(types: session.config?.docTypes ?? [], config: session.config) { String?.some($0) }
                        }
                        LabeledContent("From") {
                            TextField("From", text: $details.from, prompt: .standIn("Leave as is")).multilineTextAlignment(.trailing)
                        }
                        choice("Category", session.config?.categories ?? [], $details.category) { $0 }
                    } footer: {
                        Text("What's left as is stays the way each file has it.")
                    }
                    Section {
                        day("Document date", $details.dated)
                        day("Ends / due", $details.due)
                    }
                    Section {
                        if !details.adding.isEmpty {
                            Flow {
                                ForEach(details.adding, id: \.self) { tag in
                                    Button { details.adding.removeAll { $0 == tag } } label: { SearchChip(text: tag, removes: true) }
                                        .buttonStyle(.plain)
                                        .accessibilityLabel("Don't add \(tag)")
                                }
                            }
                            .padding(.vertical, 4)
                            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }
                        }
                        TextField("Add a tag", text: $newTag)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($isTagging)
                            .onSubmit {
                                // Return adds the tag and stays for the next. On an empty line it's done
                                let more = !newTag.trimmingCharacters(in: .whitespaces).isEmpty
                                addTags()
                                isTagging = more
                            }
                            .onChange(of: newTag) { _, now in if now.contains(",") { addTags() } }
                    } header: {
                        Text("Add tags")
                    } footer: {
                        Text("A comma or Return adds a tag.")
                    }
                    theirTags
                }
                .navigationTitle("Details of \(FilesExtra.files(files.count))")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Filing.CancelButton(changed: !all.isEmpty) { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") {
                            save(all)
                            dismiss()
                        }
                        .disabled(all.isEmpty)
                        .accessibilityIdentifier("bulkDetailsSave")
                    }
                }
            }
            .interactiveDismissDisabled(!all.isEmpty)
        }

        /// The tags they have between them, to take off all of them.
        @ViewBuilder private var theirTags: some View {
            let tags = FilesExtra.tags(of: files)
            if !tags.isEmpty {
                Section {
                    Flow {
                        // More than anyone would look through isn't shown: Remove tag takes off any by its name
                        ForEach(tags.prefix(60), id: \.self) { tag in
                            let goes = details.removing.contains(tag)
                            Button { if goes { details.removing.remove(tag) } else { details.removing.insert(tag) } } label: {
                                SearchChip(text: tag, icon: goes ? "tag.slash" : nil, removes: !goes).strikethrough(goes)
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(goes ? "Leave \(tag) on" : "Take \(tag) off")
                        }
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("Their tags")
                } footer: {
                    Text("Tap one to take it off all of them.")
                }
            }
        }

        private func choice(_ name: String, _ list: [String], _ now: Binding<String?>, _ words: @escaping (String) -> String) -> some View {
            Picker(name, selection: now) {
                Text("Leave as is").tag(String?.none)
                Text("(none)").tag(String?.some(""))
                ForEach(list, id: \.self) { Text(words($0)).tag(String?.some($0)) }
            }
        }

        /// A date for all of them, or none for any.
        @ViewBuilder private func day(_ name: String, _ day: Binding<BulkDetails.Day?>) -> some View {
            Menu {
                Button("Leave as is") { day.wrappedValue = nil }
                Button("(none)") { day.wrappedValue = .off }
                Button("Pick a day") { day.wrappedValue = .on(.now) }
            } label: {
                LabeledContent(name) {
                    HStack(spacing: 6) {
                        Text(day.wrappedValue.map { $0 == .off ? "(none)" : "This day" } ?? "Leave as is")
                        Image(systemName: "chevron.up.chevron.down").font(.footnote.weight(.semibold)).accessibilityHidden(true)
                    }
                    .foregroundStyle(Theme.shared.accent)
                }
                .foregroundStyle(Theme.ink)
                .contentShape(Rectangle())
            }
            if case .on(let date) = day.wrappedValue {
                DatePicker(name, selection: Binding(get: { date }, set: { day.wrappedValue = .on($0) }), in: Self.days, displayedComponents: .date)
                    .labelsHidden()
                    .frame(maxWidth: .infinity, alignment: .trailing)
            }
        }

        private func addTags() {
            details.adding = DetailsEditor.adding(newTag, to: details.adding)
            newTag = ""
        }
    }
}

// MARK: - Copies of many files

extension FilesExtra {
    /// Copies of many files for another app, or to save: the web's Download, for all that's selected. They're
    /// brought here one after another, and then the system's share sheet has them all.
    struct BulkCopiesSheet: View {
        var files: [Item]
        /// They've gone where they were to go.
        var shared: @MainActor () -> Void
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var copies: [URL] = []
        /// Those of them that this account has blurred.
        @State private var veiled: Set<URL> = []
        @State private var done = 0
        /// How much of the one it's at is here, 0 to 1.
        @State private var part = 0.0
        /// Why the first that couldn't be fetched wasn't.
        @State private var why: String?
        @State private var isOver = false
        @State private var shares = false
        @State private var again = 0

        var body: some View {
            Group {
                if shares {
                    ShareSheet(files: copies, veiled: veiled, shared: shared).ignoresSafeArea()
                } else {
                    NavigationStack {
                        ScrollView {
                            Group { if isOver { short } else { coming } }.padding(.horizontal, 20).padding(.top, 24)
                        }
                        .background(Theme.bg.ignoresSafeArea())
                        .navigationTitle("Share or save copies")
                        .navigationBarTitleDisplayMode(.inline)
                        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
                    }
                    .task(id: again) { await bring() }
                }
            }
            .presentationDetents([.medium, .large])
        }

        private var coming: some View {
            let size = files.reduce(Int64(0)) { $0 + ($1.size ?? 0) }
            return VStack(alignment: .leading, spacing: 12) {
                Text(files.count == 1 ? "Getting 1 file…" : "Getting \(min(done + 1, files.count).formatted()) of \(files.count.formatted())…")
                    .font(.headline).foregroundStyle(Theme.ink)
                ProgressView(value: min(Double(done) + part, Double(files.count)), total: Double(max(files.count, 1))).tint(Theme.shared.fill)
                Text([size > 0 ? Words.size(size) : nil, "Then you choose where they go."].compactMap(\.self).joined(separator: ". "))
                    .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
        }

        /// Some of them couldn't be had.
        private var short: some View {
            let missing = files.count - copies.count
            return EmptyNote(icon: "exclamationmark.triangle", title: "\(FilesExtra.files(missing)) couldn't be fetched", text: why) {
                VStack(spacing: 10) {
                    Button("Try again") { again += 1 }.buttonStyle(.primary)
                    if !copies.isEmpty {
                        Button("Share the other \(copies.count == 1 ? "one" : copies.count.formatted())") { shares = true }.buttonStyle(.quiet)
                    }
                }
            }
        }

        /// Fetches them, one after another. Those that came before, on this sheet or for their own page, are
        /// here already.
        private func bring() async {
            guard let client = session.client else { return }
            let hold = Hold()
            Awake.stay(true, for: "copies")
            defer {
                Awake.stay(false, for: "copies")
                hold.end()
            }
            (copies, veiled, done, part, why, isOver) = ([], [], 0, 0, nil, false)
            var waiting = files[...], triedAgain = false
            fetching: while let file = waiting.first {
                part = 0
                do {
                    let kept = Offline.shared.file(for: file)
                    let copy = if let kept { kept } else { try await Opened.shared.file(for: file, from: client) { part = $0 } }
                    copies.append(copy)
                    if (session.config?.sensitiveMode ?? .blur).veils(file.sensitive) { veiled.insert(copy) }
                    triedAgain = false
                } catch APIError.notSignedIn {
                    return session.ended(for: client)
                } catch APIError.unreachable(let words) {
                    // The app may only have been put away for a while: once more. Then the NAS is gone, and
                    // the rest would fail one after another, each after a long wait
                    guard triedAgain else {
                        triedAgain = true
                        try? await Task.sleep(for: .seconds(2))
                        guard !Task.isCancelled else { return }
                        continue
                    }
                    if session.client === client { session.wentQuiet() }
                    why = words
                    break fetching
                } catch let full as CocoaError where full.code == .fileWriteOutOfSpace {
                    why = "There's no room left on this iPhone."
                    break fetching
                } catch {
                    guard !Task.isCancelled else { return }
                    why = why ?? "\(file.name): \(error.localizedDescription)"
                }
                waiting.removeFirst()
                done += 1
            }
            guard !Task.isCancelled else { return }
            if copies.count == files.count { shares = true } else { isOver = true }
        }
    }
}
