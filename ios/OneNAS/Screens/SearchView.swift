import SwiftUI

/// Search everything on the NAS: suggestions as you type, then results that can be narrowed by kind.
struct SearchView: View {
    @Environment(Session.self) private var session
    var start: SearchQuery?
    @State private var text = ""
    @State private var query: SearchQuery?
    @State private var results: Loaded<SearchResult> = .waiting
    @State private var kinds: [FacetRow] = []
    @State private var offered: Suggestions?
    @State private var loadingMore = false

    var body: some View {
        Group {
            if let query {
                LoadedView(state: results, retry: { await run(query) }) { found in
                    CardList {
                        if !kinds.isEmpty {
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack {
                                    ForEach(kinds, id: \.v) { row in
                                        let on = query.kind == row.v
                                        Button {
                                            var q = query
                                            q.kind = on ? "" : row.v
                                            q.offset = 0
                                            self.query = q
                                        } label: {
                                            Text("\(Kind.name(row.v)) \(row.n.formatted())")
                                                .font(.subheadline)
                                                .padding(.horizontal, 12).padding(.vertical, 6)
                                                .background(on ? Theme.shared.accent : Theme.field, in: Capsule())
                                                .foregroundStyle(on ? Theme.shared.accentInk : Theme.ink)
                                        }
                                        .buttonStyle(.plain)
                                        .accessibilityAddTraits(on ? .isSelected : [])
                                    }
                                }
                                .padding(.horizontal)
                            }
                            .listRowInsets(EdgeInsets())
                            .listRowBackground(Color.clear)
                        }
                        Section {
                            ForEach(found.results) { item in
                                NavigationLink(value: Route.item(item)) { ItemRow(item: item, showsFolder: true) }
                            }
                            if found.results.count < found.total {
                                HStack { Spacer(); ProgressView(); Spacer() }
                                    .task { await more() }
                            }
                        } header: {
                            if let fixed = found.corrected, !fixed.isEmpty {
                                Text("Showing results for “\(fixed)”")
                            } else {
                                Text(found.total == 1 ? "1 file" : "\(found.total.formatted()) files")
                            }
                        }
                    }
                    .overlay {
                        if found.results.isEmpty {
                            ContentUnavailableView.search(text: query.text)
                        }
                    }
                }
            } else if let offered, !text.isEmpty {
                CardList {
                    if !offered.files.isEmpty {
                        Section("Files") {
                            ForEach(offered.files) { item in
                                NavigationLink(value: Route.item(item)) { ItemRow(item: item, showsFolder: true) }
                            }
                        }
                    }
                    if !offered.folders.isEmpty {
                        Section("Folders") {
                            ForEach(offered.folders, id: \.path) { folder in
                                NavigationLink(value: Route.folder(folder.path)) {
                                    Label(folder.path, systemImage: "folder")
                                }
                            }
                        }
                    }
                    if !offered.categories.isEmpty {
                        Section("Categories") {
                            ForEach(offered.categories, id: \.self) { name in
                                NavigationLink(value: Route.search(SearchQuery(category: name, sort: .newest))) {
                                    Label(name, systemImage: "tag")
                                }
                            }
                        }
                    }
                }
            } else {
                ContentUnavailableView("Search your NAS", systemImage: "magnifyingglass",
                                       description: Text("Words in a document, a name, a sender, or what a file is about."))
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(start == nil ? .large : .inline)
        .searchable(text: $text, prompt: "Files, words, senders")
        .autocorrectionDisabled()
        .onSubmit(of: .search) {
            let t = text.trimmingCharacters(in: .whitespaces)
            if !t.isEmpty { query = SearchQuery(text: t) }
        }
        .onChange(of: text) { _, now in
            if now.isEmpty, start == nil { query = nil }
            if let q = query, q.text != now.trimmingCharacters(in: .whitespaces), start == nil { query = nil }
        }
        .task(id: text) {
            // As you type: wait for a pause, then ask
            let t = text.trimmingCharacters(in: .whitespaces)
            guard query == nil, t.count >= 2 else { return offered = nil }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled, let c = session.client else { return }
            if let s = try? await c.suggest(t, limit: 6), !Task.isCancelled { offered = s }
        }
        .task(id: query) {
            if let query { await run(query) }
        }
        .onAppear {
            if query == nil, let start {
                query = start
                text = start.text
            }
        }
    }

    private var title: String {
        guard let start else { return "Search" }
        return [start.category, start.tag, start.correspondent, start.text].first { !$0.isEmpty } ?? "Search"
    }

    private func run(_ q: SearchQuery) async {
        if results.value == nil || q.offset == 0 { results = .waiting }
        await session.load($results) { try await $0.search(q) }
        var all = q
        all.kind = ""
        if let f = try? await session.client?.facets(all) { kinds = f.kind.filter { $0.n > 0 } }
    }

    private func more() async {
        guard !loadingMore, var q = query, case .here(var found) = results, let c = session.client else { return }
        loadingMore = true
        defer { loadingMore = false }
        q.offset = found.results.count
        guard let next = try? await c.search(q), !next.results.isEmpty, q.text == query?.text, q.kind == query?.kind else {
            found.total = found.results.count
            return results = .here(found)
        }
        let have = Set(found.results.map(\.id))
        found.results += next.results.filter { !have.contains($0.id) }
        results = .here(found)
    }
}
