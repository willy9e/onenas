import SwiftUI

// Selecting several of the files a search found, and doing with them what the web's bulk bar does.
// It's what Files has, made of the same pieces: only that these files are in many folders.

/// Which of the files found are selected, and what's being done with them.
@MainActor @Observable
final class SearchPicks {
    /// Files are being selected: a tap picks one, and the bar of what to do with them is up.
    private(set) var isOn = false
    private(set) var ids: Set<Int> = []
    /// The changes asked for here, until the list has been read again after them: up to then what
    /// has gone is still in it.
    fileprivate var underway: [FilesExtra.Underway.Change] = []
    /// The files as they were when Rename was opened on them.
    fileprivate var sentToRename: [Item] = []

    /// Where a change asked for from a list of results can be seen, besides in the files' folders.
    /// No folder's path begins like this.
    static let place = "/search"

    /// Starts selecting, with one file picked already when it was started from that file's menu.
    func start(with first: Int? = nil) {
        ids = first.map { [$0] } ?? []
        isOn = true
    }

    func stop() {
        isOn = false
        ids = []
        sentToRename = []
    }

    func toggle(_ id: Int) {
        if ids.contains(id) { ids.remove(id) } else { ids.insert(id) }
    }

    fileprivate func pick(_ all: [Item]) { ids = Set(all.map(\.id)) }

    /// The files a change was about aren't selected any more. Others picked since then still are.
    fileprivate func putAway(_ done: [Int]) {
        ids.subtract(done)
        if ids.isEmpty { stop() }
    }

    /// The list was read again, or is another one now: a file that isn't in it can't stay picked.
    /// Files that were selected to be renamed, and have been, are done with.
    func follow(_ files: [Item]) {
        guard isOn else { return }
        ids.formIntersection(files.map(\.id))
        guard !sentToRename.isEmpty else { return }
        let names = Dictionary(files.map { ($0.id, $0.name) }) { a, _ in a }
        if sentToRename.contains(where: { names[$0.id] != $0.name }) { stop() }
        sentToRename = []
    }

    /// Whether the NAS is still at a change to this file, whichever page asked for it. Until it's
    /// done nothing else can be done with it: across drives that can take minutes.
    func isOnItsWay(_ item: Item, on client: OneNASClient?) -> Bool {
        (FilesExtra.Underway.shared.changes(in: item.folder, on: client) + underway).contains { $0.files.contains(item.id) }
    }
}

/// The bars over and under a list of results while files are selected in it, and what they ask.
struct SearchPicking: ViewModifier {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router
    var picks: SearchPicks
    /// All that's listed so far.
    var files: [Item]
    @Binding var said: Said?
    @Binding var problem: String?
    /// Reads the list again, after a change.
    var reload: () async -> Void
    @State private var asking: Asking?
    @State private var trashing = false
    @State private var tagging: FilesExtra.BulkTagging?
    @State private var tag = ""

    /// What's to be done with the selected files, waiting for the answer to where.
    private struct Asking: Identifiable {
        let id = UUID()
        /// The folder to move them to, and otherwise the album to put them in.
        var moves: Bool
        var files: [Item]
    }

    /// The ones that can be picked: not those that are on their way somewhere already.
    private var free: [Item] { files.filter { !picks.isOnItsWay($0, on: session.client) } }
    /// The selected files, in the list's order.
    private var chosen: [Item] { files.filter { picks.ids.contains($0.id) } }

    func body(content: Content) -> some View {
        let long = FilesExtra.Underway.shared.changes(in: SearchPicks.place, on: session.client).filter(\.shows)
        content
            .safeAreaInset(edge: .bottom, spacing: 0) {
                VStack(spacing: 0) {
                    if !long.isEmpty { FilesExtra.UnderwayStrip(changes: long).transition(.opacity) }
                    if picks.isOn { bar.transition(.opacity) }
                }
                .animation(.easeOut(duration: 0.2), value: picks.isOn)
                .animation(.easeOut(duration: 0.2), value: long.map(\.id))
            }
            // While files are being selected the way back is Done, as in the system's own lists
            .navigationBarBackButtonHidden(picks.isOn)
            .toolbar { if picks.isOn { ends } }
            .alert(tagging?.title ?? "", isPresented: Binding(get: { tagging != nil }, set: { if !$0 { tagging = nil } }), presenting: tagging) { which in
                TextField("Tag", text: $tag)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                Button("Cancel", role: .cancel) {}
                Button(which.action) { apply(which) }.disabled(tag.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            } message: {
                Text($0.question)
            }
            .sheet(item: $asking) { ask in
                if ask.moves {
                    FolderPicker(title: "Move \(FilesExtra.files(ask.files.count)) to", action: "Move here") { move(ask.files, to: $0) }
                } else {
                    AlbumChooser(items: ask.files.map(\.id)) { words in
                        said = Said(words)
                        picks.stop()
                    }
                }
            }
    }

    @ToolbarContentBuilder private var ends: some ToolbarContent {
        let free = free, all = !free.isEmpty && free.allSatisfy { picks.ids.contains($0.id) }
        ToolbarItem(placement: .topBarLeading) {
            Button(all ? "Deselect all" : "Select all") { picks.pick(all ? [] : free) }
                .accessibilityIdentifier("searchSelectAll")
        }
        ToolbarItem(placement: .topBarTrailing) {
            Button("Done") { picks.stop() }
                .fontWeight(.semibold)
                .accessibilityIdentifier("searchSelectDone")
        }
    }

    /// What can be done with the selected files. An account that only looks gets what it may do: an
    /// album, and a copy on this iPhone.
    private var bar: some View {
        let chosen = chosen
        return FilesExtra.BulkBar {
            if session.canEdit {
                FilesExtra.BulkButton(title: "Move", icon: "folder") { asking = Asking(moves: true, files: chosen) }
                    .accessibilityIdentifier("searchBulkMove")
            }
            FilesExtra.BulkButton(title: "Album", icon: "rectangle.stack.badge.plus", says: "Add to album") { asking = Asking(moves: false, files: chosen) }
                .accessibilityIdentifier("searchBulkAlbum")
            FilesExtra.BulkButton(title: "Keep", icon: "arrow.down.circle", says: "Keep on this iPhone") {
                FilesExtra.BulkKeeper.shared.keep(chosen, with: session)
                picks.stop()
            }
            .accessibilityIdentifier("searchBulkKeep")
            if session.canEdit {
                FilesExtra.BulkButton(title: "Trash", icon: "trash", says: "Move to Trash", warns: true) { trashing = true }
                    .accessibilityIdentifier("searchBulkTrash")
                    .confirmationDialog(FilesExtra.trashQuestion(chosen.count), isPresented: $trashing, titleVisibility: .visible) {
                        Button("Move to Trash", role: .destructive) { trash(chosen) }
                    } message: {
                        Text(chosen.count == 1 ? "You can put it back from the Trash." : "You can put them back from the Trash.")
                    }
                more(chosen)
            }
        }
        .disabled(chosen.isEmpty || chosen.contains { picks.isOnItsWay($0, on: session.client) })
    }

    /// The rest of the web's bulk bar.
    private func more(_ chosen: [Item]) -> some View {
        Menu {
            Button("Add tag", systemImage: "tag") { tag = ""; tagging = .add }
            Button("Remove tag", systemImage: "tag.slash") { tag = ""; tagging = .remove }
            Menu("Set category", systemImage: "square.grid.2x2") {
                Button("(none)") { edit(.category("")) }
                ForEach(session.config?.categories ?? [], id: \.self) { name in
                    Button(name) { edit(.category(name)) }
                }
            }
            Button("Rename…", systemImage: "pencil") {
                picks.sentToRename = chosen
                router.push(.rename(chosen))
            }
            if FilesExtra.arePages(chosen) {
                Button(chosen.count > 1 ? "Combine into a PDF" : "Edit pages", systemImage: "doc.on.doc") { router.push(.pdfPages(chosen)) }
            }
        } label: {
            FilesExtra.BulkLabel(title: "More", icon: "ellipsis.circle")
        }
        .accessibilityLabel("More for the selected files")
        .accessibilityIdentifier("searchBulkMore")
    }

    // ---------------------------------------------------------------- changing them

    /// Files that one search found are from anywhere, and some can be in that folder already.
    private func move(_ items: [Item], to folder: String) {
        let going = items.filter { $0.folder != folder }
        picks.putAway(items.filter { $0.folder == folder }.map(\.id))
        guard !going.isEmpty else { return said = Said(items.count == 1 ? "It's in that folder already" : "They're in that folder already") }
        change(going, "Moving \(FilesExtra.files(going.count))…", to: folder) { client, ids in try FilesExtra.moved(await client.move(items: ids, to: folder)) }
    }

    private func trash(_ items: [Item]) {
        change(items, "Moving \(FilesExtra.files(items.count)) to the Trash…") { client, ids in try FilesExtra.trashed(await client.trash(items: ids)) }
    }

    private func edit(_ what: FilesExtra.BulkChange) {
        change(chosen, "Updating \(FilesExtra.files(chosen.count))…") { client, ids in
            let updated = try await client.bulkEdit(ids, what)
            return FilesExtra.BulkResult(words: "Updated \(FilesExtra.files(updated))")
        }
    }

    private func apply(_ which: FilesExtra.BulkTagging) {
        let name = tag.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        edit(which == .add ? .addTag(name) : .removeTag(name))
    }

    /// Makes one change to many files, as Files does. When the NAS has taken it, what it did is said
    /// in the web's words, the selection is put away and the list is read again. When some of them
    /// wouldn't change it says why, and those are the ones still selected once the list has been read.
    private func change(_ items: [Item], _ doing: String, to folder: String? = nil,
                        _ work: @escaping (OneNASClient, [Int]) async throws -> FilesExtra.BulkResult) {
        let ids = items.map(\.id)
        guard !ids.isEmpty else { return }
        // Their own folders' pages show it too, and are read again after it
        let places = Set(items.map(\.folder) + [folder].compactMap { $0 })
        let this = FilesExtra.Underway.Change(words: doing, places: [SearchPicks.place] + places, files: Set(ids), client: session.client)
        picks.underway.append(this)
        Task {
            await FilesExtra.Underway.shared.during(this) {
                var result: FilesExtra.BulkResult?, asked = false
                problem = await session.attempt {
                    asked = true
                    result = try await work($0, ids)
                }
                if let result {
                    if let why = result.why {
                        problem = "\(result.words). \(why)"
                    } else {
                        said = result.page.map { Said(result.words, see: $0, me: session.config?.me) } ?? Said(result.words)
                        picks.putAway(ids)
                    }
                } else if asked, session.away {
                    // It went off and wasn't heard of again: the NAS may do it all the same, and one
                    // more tap would ask for it twice
                    picks.putAway(ids)
                }
            }
            await reload()
            picks.underway.removeAll { $0.id == this.id }
        }
    }
}
