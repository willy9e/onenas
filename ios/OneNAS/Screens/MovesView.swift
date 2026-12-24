import SwiftUI

/// Every file OneNAS moved or renamed, newest first under the day it happened, and the way to take
/// each back: the web app's History. A bulk rename is one row, undone in one go. Of folders the NAS
/// notes only those that went to the Trash or came back. Any account that sees every folder may
/// look; undoing is for the owner and editors.
struct MovesView: View {
    @Environment(Session.self) private var session
    @State private var past: Loaded<Past> = .waiting
    /// How many days back the list goes, once it's chosen here. Until then it's what this account
    /// chose in the web app's options.
    @State private var chosen: Int?
    /// The most moves asked for: the web app's 300, or all the NAS sends once "Show older" is pressed.
    @State private var most = Self.few
    @State private var problem: String?
    @State private var said: Filing.Said?
    /// Rows being undone.
    @State private var busy: Set<Int> = []
    @State private var fetching = false

    private static let few = 300, all = 2000

    /// The list as the page draws it.
    private struct Past {
        var days: [Filing.MovedDay]
        /// Files that have no page to open any more.
        var forgotten: Set<Int>
        /// The NAS sent as many as it was asked for: there may be older ones.
        var isFull: Bool
    }

    private var days: Int { chosen ?? Filing.historyDays(session.config) }
    private var me: Me? { session.config?.me }

    var body: some View {
        LoadedView(state: past, retry: load) { past in
            Upkeep.Scroll(most: 760) {
                Upkeep.Flow(spacing: 14) {
                    Upkeep.Choice(name: "History goes back", value: Binding(get: { days }, set: { choose($0) }), options: Filing.periods(with: days))
                        .accessibilityIdentifier("movesPeriod")
                    // The web app's button beside the page's name. What changed is the owner's page.
                    if Page.activity.isOpen(to: me) {
                        NavigationLink("What changed on the NAS", value: Route.page(.activity))
                            .buttonStyle(.doorLink)
                            .padding(.horizontal, -10)
                            .accessibilityIdentifier("movesChanges")
                    }
                }
                if past.days.isEmpty {
                    Filing.Empty(icon: "clock.arrow.circlepath", title: days >= 3650 ? "No files moved yet" : "No files moved in the last \(Filing.period(days))",
                                 text: "Files that are moved or renamed show here, and can be put back.") { EmptyView() }
                }
                ForEach(past.days) { day in
                    Upkeep.Heading(text: Words.day(day.id) ?? "")
                    Upkeep.Rows(items: day.rows, inset: 70) { row in
                        MoveRecordRow(row: row, forgotten: past.forgotten, busy: busy.contains(row.id),
                                      undo: session.canEdit ? { undo(row) } : nil)
                    }
                }
                if past.isFull { older }
            }
            .refreshable { await load() }
        }
        .navigationTitle("History")
        .navigationBarTitleDisplayMode(.inline)
        .modifier(Filing.Toast(said: $said))
        .problem($problem)
        .task(id: days) { await load() }
    }

    /// The rest of the period, as far as the NAS goes in one reply.
    @ViewBuilder private var older: some View {
        if most < Self.all {
            Button("Show older") {
                Task {
                    fetching = true
                    most = Self.all
                    await load()
                    fetching = false
                }
            }
            .buttonStyle(.bordered)
            .disabled(fetching)
            .frame(maxWidth: .infinity)
            .accessibilityIdentifier("movesOlder")
        } else {
            Text("Only the newest \(Self.all.formatted()) are listed.").font(.footnote).foregroundStyle(Theme.muted)
                .frame(maxWidth: .infinity)
        }
    }

    /// How far back History goes is one of the account's options on the NAS, as on the web: every
    /// device that signs in to it follows.
    private func choose(_ new: Int) {
        guard new != days else { return }
        chosen = new
        Task {
            problem = await session.attempt { try await $0.setOption("history.days", to: .i(new)) }
            await session.refreshConfig()
        }
    }

    /// The web app asks first only when it's many at once.
    private func undo(_ row: Filing.Moved) {
        Task {
            busy.insert(row.id)
            defer { busy.remove(row.id) }
            if let batch = row.move.batch, row.all != nil {
                var did: Filing.BatchUndone?
                problem = await session.attempt { did = try await $0.undoMoveRecords(batch: batch) }
                if let did { said = Filing.Said(Filing.undone(did, renames: row.renames)) }
            } else {
                var done = false
                problem = await session.attempt {
                    try await $0.undoMoveRecord(row.id)
                    done = true
                }
                if done { said = Filing.Said("Undone") }
            }
            await load()
        }
    }

    private func load() async {
        let days = days, most = most
        await session.load($past) { client in
            var asked = most
            var moves = try await client.moveRecords(days: days, limit: asked)
            // A list that stops in the middle of a bulk rename would count too few of its files
            // where it asks about undoing them all: such a list is asked for again, longer
            if moves.count >= asked, asked < Self.all, moves.last?.batch?.isEmpty == false {
                asked = Self.all
                moves = try await client.moveRecords(days: days, limit: asked)
            }
            // Another period was chosen, or older ones asked for, while these were on their way
            if days != self.days || most != self.most { throw CancellationError() }
            return Past(days: Filing.days(of: Filing.rows(of: moves)), forgotten: Filing.forgotten(in: moves), isFull: moves.count >= asked)
        }
    }
}

/// A row of History: what moved, from where to where and when, and Undo. One that was undone
/// stays, and steps back.
private struct MoveRecordRow: View {
    var row: Filing.Moved
    /// Files that have no page to open any more.
    var forgotten: Set<Int>
    var busy = false
    /// Nil for an account that may not, and where it isn't offered.
    var undo: (() -> Void)?
    @State private var asking = false
    @Environment(\.dynamicTypeSize) private var type

    private var move: Filing.Move { row.move }
    private var isOver: Bool { row.open == 0 }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            picture
            VStack(alignment: .leading, spacing: 4) {
                words
                if let all = row.all {
                    NavigationLink(all.count == 1 ? "Show it" : "Show all \(all.count.formatted())") { MoveRecordsOfOneGo(row: row, forgotten: forgotten) }
                        .buttonStyle(.doorLink)
                        .padding(.leading, -10)
                        .padding(.vertical, -10)
                        .accessibilityIdentifier("movesShowAll")
                }
                if isOver {
                    Text(undone).font(.footnote).foregroundStyle(Theme.muted)
                } else if let undo {
                    Filing.Buttons(busy: busy) { button(undo) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .cardRow()
    }

    /// The file's picture, which opens it. A bulk rename has an icon, and so does what has no page.
    @ViewBuilder private var picture: some View {
        if row.all != nil {
            IconTile(icon: row.renames ? "character.cursor.ibeam" : "folder", size: 44, color: isOver ? Theme.muted : nil)
        } else if let id = move.itemId, !forgotten.contains(id) {
            let item = Filing.file(id, at: isOver ? move.fromPath : move.toPath)
            NavigationLink(value: Route.item(item)) { ItemThumb(item: item).opacity(isOver ? 0.5 : 1) }
                .buttonStyle(.plain)
                .accessibilityLabel("Open \(item.name)")
        } else {
            // A folder's move names no file, and neither does something put back from the Trash
            IconTile(icon: Filing.icon(at: move.toPath), size: 44, color: Theme.muted)
        }
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 3) {
            // The time goes under the name when the type is too large for both on a line
            let line = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
                                                : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 8))
            line {
                Text(row.all == nil ? Filing.told(move).name : Filing.title(row))
                    .foregroundStyle(isOver ? Theme.muted : Theme.ink)
                    .lineLimit(3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(move.movedAt.formatted(date: .omitted, time: .shortened))
                    .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                    .fixedSize()
            }
            if row.all == nil {
                let told = Filing.told(move)
                Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 8, verticalSpacing: 2) {
                    GridRow {
                        Text("From").foregroundStyle(Theme.muted)
                        place(told.from)
                    }
                    GridRow {
                        Text("To").foregroundStyle(Theme.muted)
                        place(told.to)
                    }
                }
                .font(.footnote)
            } else {
                Text(Filing.example(row)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(3)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func place(_ words: String) -> some View {
        Text(words).foregroundStyle(isOver ? Theme.muted : Theme.ink).lineLimit(4).truncationMode(.middle)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// "Undone today 3:04 PM"
    private var undone: String {
        let when = (row.all ?? [move]).compactMap(\.undoneAt).max()
        return "Undone" + (Upkeep.dayTime(when, inLine: true).map { " " + $0 } ?? "")
    }

    @ViewBuilder
    private func button(_ undo: @escaping () -> Void) -> some View {
        if row.all == nil {
            Button("Undo", action: undo)
                .accessibilityIdentifier("movesUndo")
        } else {
            let words = row.open == 1 ? "Undo" : "Undo all \(row.open.formatted())"
            Button(words) { asking = true }
                .accessibilityIdentifier("movesUndoAll")
                .confirmationDialog(Filing.undoQuestion(row), isPresented: $asking, titleVisibility: .visible) {
                    Button(words, action: undo)
                }
        }
    }
}

/// Every file of one bulk rename: what the web app shows under the row's "show all".
private struct MoveRecordsOfOneGo: View {
    var row: Filing.Moved
    var forgotten: Set<Int>

    var body: some View {
        Upkeep.Scroll(most: 760) {
            Upkeep.Rows(items: (row.all ?? []).map { Filing.Moved(move: $0) }, inset: 70) { MoveRecordRow(row: $0, forgotten: forgotten) }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle(Filing.title(row))
        .navigationBarTitleDisplayMode(.inline)
    }
}
