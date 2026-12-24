import SwiftUI

/// Files kept on this iPhone, to open with no connection. They stay until removed here.
@MainActor @Observable
final class Offline {
    static let shared = Offline()

    private(set) var items: [Item] = []
    private(set) var fetching: Set<Int> = []
    @ObservationIgnored private var shelf = ""

    private static var base: URL {
        let support = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        return support.appendingPathComponent("Offline", isDirectory: true)
    }
    private var root: URL { Self.base.appendingPathComponent(shelf.isEmpty ? "nas" : shelf, isDirectory: true) }
    private var index: URL { root.appendingPathComponent("index.json") }

    /// Each NAS has its own shelf, named by the app's own ID for that NAS, so the files stay put
    /// whichever address the NAS is reached at. `oldName` is where earlier versions kept them (by host).
    func use(shelf: String, oldName: String) {
        guard shelf != self.shelf else { return }
        self.shelf = shelf
        let old = Self.base.appendingPathComponent(oldName, isDirectory: true)
        if !oldName.isEmpty, !FileManager.default.fileExists(atPath: root.path), FileManager.default.fileExists(atPath: old.path) {
            try? FileManager.default.moveItem(at: old, to: root)
        }
        items = (try? JSONDecoder().decode([Item].self, from: Data(contentsOf: index))) ?? []
    }

    private func save() {
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        try? JSONEncoder().encode(items).write(to: index, options: .atomic)
    }

    private func place(_ item: Item) -> URL {
        root.appendingPathComponent(String(item.id), isDirectory: true).appendingPathComponent(item.name.replacingOccurrences(of: "/", with: "_"))
    }

    func has(_ id: Int) -> Bool { items.contains { $0.id == id } }

    /// The copy on this iPhone, when there is one.
    func file(for item: Item) -> URL? {
        guard let kept = items.first(where: { $0.id == item.id }) else { return nil }
        let url = place(kept)
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    func keep(_ item: Item, from client: OneNASClient) async throws {
        fetching.insert(item.id)
        defer { fetching.remove(item.id) }
        let mine = shelf
        let tmp = try await client.download(client.fileURL(item.id), expecting: item.size)
        // The app has gone to another NAS meanwhile: this file isn't one of its
        guard shelf == mine else {
            try? FileManager.default.removeItem(at: tmp)
            throw CancellationError()
        }
        let dest = place(item)
        try? FileManager.default.removeItem(at: dest.deletingLastPathComponent())
        try FileManager.default.createDirectory(at: dest.deletingLastPathComponent(), withIntermediateDirectories: true)
        try FileManager.default.moveItem(at: tmp, to: dest)
        items.removeAll { $0.id == item.id }
        items.insert(item, at: 0)
        save()
    }

    func remove(_ item: Item) {
        try? FileManager.default.removeItem(at: place(item).deletingLastPathComponent())
        items.removeAll { $0.id == item.id }
        save()
    }

    /// Fetches again what changed on the NAS, and forgets what was deleted there.
    func refresh(for session: Session) async {
        // A NAS that went quiet is asked for a few seconds whether it's there, not for half a minute
        guard !items.isEmpty, await session.isBack(), let client = session.client else { return }
        let mine = shelf
        for kept in items {
            do {
                let now = try await client.item(kept.id)
                if now.size != kept.size || now.mtime != kept.mtime || now.name != kept.name {
                    try await keep(now, from: client)
                }
            } catch APIError.notFound {
                // Not a file of another NAS's that has the same number, if the app has gone to one since
                guard shelf == mine else { return }
                remove(kept)
            } catch {
                if case APIError.unreachable = error, session.client === client { session.wentQuiet() }
                return      // no connection: leave everything as it is
            }
        }
    }

    var bytes: Int64 { items.reduce(0) { $0 + ($1.size ?? 0) } }
}

/// The list of what's kept here: how much room it takes as the page's number, then the files as
/// Files shows them.
struct OfflineView: View {
    @Environment(Session.self) private var session
    @State private var offline = Offline.shared

    var body: some View {
        CardList {
            if offline.items.isEmpty {
                Section {
                    SettingsEmpty(icon: "arrow.down.circle", title: "Nothing kept on this iPhone",
                                  text: "Open a file and turn on Keep on this iPhone to have it with no connection.")
                }
                Section {
                    NavigationLink(value: Page.files.route) { SettingsLabel(title: "Look through your files", icon: Page.files.icon) }
                }
            } else {
                Section {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Words.size(offline.bytes) ?? "").font(.largeTitle.weight(.semibold)).foregroundStyle(Theme.ink)
                        Text(offline.items.count == 1 ? "1 file kept here, to open with no connection"
                                                      : "\(offline.items.count.formatted()) files kept here, to open with no connection")
                            .font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                    .accessibilityElement(children: .combine)
                }
                Section {
                    ForEach(offline.items) { item in
                        NavigationLink(value: Route.item(item)) { ItemRow(item: item, showsFolder: true, chips: true) }
                    }
                    .onDelete { rows in rows.map { offline.items[$0] }.forEach(offline.remove) }
                } footer: {
                    Text("Swipe a file to remove its copy here; it stays on the NAS. Pull down to fetch again what changed there.")
                }
            }
        }
        .navigationTitle("On this iPhone")
        .refreshable { await offline.refresh(for: session) }
    }
}
