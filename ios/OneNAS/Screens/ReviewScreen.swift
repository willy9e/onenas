import SwiftUI

/// Where OneNAS would like to file things: say yes, no, or somewhere else.
struct ReviewScreen: View {
    @Environment(Session.self) private var session
    @State private var rows: Loaded<[QueueRow]> = .waiting
    @State private var problem: String?
    @State private var elsewhere: QueueRow?
    @State private var asking = false

    var body: some View {
        LoadedView(state: rows, retry: load) { rows in
            List {
                if rows.isEmpty {
                    ContentUnavailableView("Nothing to review", systemImage: "checkmark.circle",
                                           description: Text("When OneNAS isn't sure where a file belongs, it asks here."))
                }
                ForEach(rows) { row in
                    VStack(alignment: .leading, spacing: 8) {
                        NavigationLink(value: Route.item(Item(id: row.itemId, path: row.fromPath, name: (row.fromPath as NSString).lastPathComponent, ext: row.ext, kind: row.kind, size: row.size))) {
                            VStack(alignment: .leading, spacing: 3) {
                                Text((row.fromPath as NSString).lastPathComponent).font(.headline)
                                Text("in \((row.fromPath as NSString).deletingLastPathComponent)").font(.footnote).foregroundStyle(.secondary)
                            }
                        }
                        Label {
                            Text(row.toPath)
                        } icon: {
                            Image(systemName: "arrow.turn.down.right")
                        }
                        .font(.subheadline)
                        if let reason = row.reason, !reason.isEmpty {
                            Text("\(reason) · \(Int((row.confidence * 100).rounded()))% sure").font(.footnote).foregroundStyle(.secondary)
                        }
                        HStack {
                            Button("Move it") { decide(row) { try await $0.approve(row.id, to: row.toPath) } }
                                .buttonStyle(.borderedProminent)
                            Button("Somewhere else") { elsewhere = row }
                                .buttonStyle(.bordered)
                            Spacer()
                            Button("Leave it") { decide(row) { try await $0.reject(row.id) } }
                                .buttonStyle(.bordered)
                        }
                        .font(.subheadline)
                    }
                    .padding(.vertical, 4)
                }
            }
            .refreshable { await load() }
            .toolbar {
                if rows.count > 1 {
                    Button("Move all") { asking = true }
                }
            }
            .confirmationDialog("Move all \(rows.count) files where OneNAS suggests?", isPresented: $asking, titleVisibility: .visible) {
                Button("Move all") {
                    Task {
                        problem = await session.attempt { c in
                            let r = try await c.bulk("approve", ids: rows.map(\.id))
                            if let f = r.failed.first { throw APIError.server(status: 400, message: "\(r.failed.count) couldn't be moved: \(f.error)") }
                        }
                        await load()
                    }
                }
            }
        }
        .navigationTitle("Review")
        .sheet(item: $elsewhere) { row in
            FolderPicker(title: "Move to", action: "Move here") { folder in
                decide(row) { try await $0.approve(row.id, to: folder + "/" + (row.toPath as NSString).lastPathComponent) }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    private func decide(_ row: QueueRow, _ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($rows) { try await $0.suggestions().filter { $0.status == "pending" } }
    }
}
