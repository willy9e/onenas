import SwiftUI

/// Every file OneNAS moved or renamed, newest first under the day it happened, and the way to take
/// each back: the web app's History. A bulk rename is one row, undone in one go. Of folders the NAS
/// notes only those that went to the Trash or came back. Any account that sees every folder may
/// look; undoing is for the owner and editors, one row or as many as are ticked.
struct MovesView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @State private var past: Loaded<Past> = .waiting
    @State private var round = Round()
    @AccountOption("history.days") private var usualDays: Int
    /// The period that's chosen at the top of the page is for this visit.
    @State private var daysChoice: Int?
    /// Words the rows are kept to, as they're typed.
    @State private var typed = ""
    @State private var picks = Upkeep.Picks<Int>()
    @State private var problem: String?
    @State private var said: Said?
    @State private var fetching = false

    /// The most moves asked for: the web app's 300, or all the NAS sends once "Show older" is pressed.
    private static let few = 300, all = 2000

    /// The list as the page draws it.
    private struct Past {
        var rows: [Filing.Moved]
        /// How many days back it was asked for.
        var days: Int
        /// Files that have no page to open any more.
        var forgotten: Set<Int>
        /// The NAS sent as many as it was asked for: there may be older ones.
        var isFull: Bool
        /// The most it was asked for.
        var most: Int
        /// How much it had answered when it was asked, see `Filing.Underway`.
        var asOf: Int
    }

    private var me: Me? { session.config?.me }
    /// The rows being undone.
    private var underway: Filing.Underway { .of(.moves, session) }
    /// How many days back the list goes.
    private var days: Int { daysChoice ?? usualDays }
    private var words: String { typed.trimmingCharacters(in: .whitespaces) }

    /// The rows on the page: all of the list, or those with the words that are typed.
    private var rows: [Filing.Moved] { (past.value?.rows ?? []).filter { Filing.has(words, in: $0) } }

    /// The NAS is at it, by itself or among others, or done with it since the list was read.
    private func isHeld(_ row: Filing.Moved) -> Bool {
        underway.holds(row.id, asOf: past.value?.asOf ?? 0) || underway.atMany?.has(row.id, to: "") == true
    }

    var body: some View {
        let rows = rows, free = session.canEdit ? rows.filter { $0.open > 0 && !isHeld($0) } : []
        LoadedView(state: past, retry: load) { past in
            Upkeep.Scroll(most: 760) {
                choices.stepsBack(while: picks.isOn)
                Filing.TakesLong(underway: underway, words: "Undoing what you picked, one after another.")
                if past.rows.isEmpty {
                    // Of the days it was read for: the ones just chosen may still be on their way
                    EmptyNote(icon: "clock.arrow.circlepath", title: past.days >= 3650 ? "No files moved yet" : "No files moved in the last \(Filing.period(past.days))",
                                 text: "Files that are moved or renamed show here, and can be put back.") { EmptyView() }
                } else if rows.isEmpty {
                    // Until the longer list is here, or when it can't be had, that goes for the first ones only
                    let first = past.isFull && past.most < Self.all ? " among the newest \(past.most.formatted())" : ""
                    CardEmpty(icon: "magnifyingglass", text: "Nothing matches\(first).").card()
                }
                ForEach(Filing.days(of: rows)) { day in
                    SectionHeading(Words.day(day.id) ?? "")
                    Upkeep.Rows(items: day.rows, inset: 70) { row in
                        MoveRecordRow(row: row, forgotten: past.forgotten, busy: isHeld(row), picked: picks.isOn ? picks.has(row.id) : nil,
                                      pick: { picks.tap(row.id) }, undo: session.canEdit ? { undo(row) } : nil)
                    }
                }
                if past.isFull { older(than: past) }
            }
            .scrollDismissesKeyboard(.immediately)
            .pulledDown { await load() }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if !picks.isOn { ToolbarItem(placement: .topBarTrailing) { menu(free) } }
        }
        .said($said)
        .problem($problem)
        .picking($picks, from: free.map(\.id), title: "History", id: "moves") { bar(free.filter { picks.has($0.id) }) }
        // Words are looked for in all the NAS sends, and not only in what's listed to begin with
        .follows(underway, by: "\(days) \(!words.isEmpty)", problem: $problem, load: load)
    }

    private var choices: some View {
        VStack(alignment: .leading, spacing: 12) {
            Flow(spacing: 14) {
                Upkeep.Choice(name: "History goes back", value: Binding(get: { days }, set: { daysChoice = $0 }), options: Filing.periods(with: days))
                    .accessibilityIdentifier("movesPeriod")
                // The web app's button beside the page's name. What changed is the owner's page.
                if Page.activity.isOpen(to: me) {
                    NavigationLink("What changed on the NAS", value: Route.page(.activity))
                        .buttonStyle(.doorLink)
                        .padding(.horizontal, -10)
                        .accessibilityIdentifier("movesChanges")
                }
            }
            Filing.WordsField(prompt: "Filter by folder or name", name: "Filter History by folder or name", typed: $typed, id: "movesWords")
                .frame(maxWidth: 420)
        }
    }

    private func menu(_ free: [Filing.Moved]) -> some View {
        Menu {
            if session.canEdit {
                // In a section of its own, as in the other pages' menus: without one VoiceOver is told it's "selected"
                Section {
                    Button("Select", systemImage: "checkmark.circle") { picks.start() }
                        .disabled(free.isEmpty || underway.isBusy)
                        .accessibilityIdentifier("movesSelect")
                }
            }
            Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("history")) }
        } label: {
            Label("View", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("movesMenu")
    }

    private func bar(_ ticked: [Filing.Moved]) -> some View {
        AskingButton(question: Filing.undoQuestion(ticked), detail: "Files go back where they were, and renamed ones get their old names back.",
                     yes: "Undo") { undo(ticked) } label: {
            FilesExtra.BulkLabel(title: "Undo", icon: "arrow.uturn.backward")
        }
        .buttonStyle(FilesExtra.BulkPress())
        .disabled(ticked.isEmpty || underway.isBusy)
        .accessibilityIdentifier("movesPickUndo")
    }

    /// The rest of the period, as far as the NAS goes in one reply.
    @ViewBuilder private func older(than past: Past) -> some View {
        if past.most < Self.all {
            PagingButton(title: "Show older", busy: fetching) { showOlder() }.accessibilityIdentifier("movesOlder")
        } else {
            Text("Only the newest \(Self.all.formatted()) \(words.isEmpty ? "are listed" : "were looked through").").font(.footnote).foregroundStyle(Theme.muted)
                .frame(maxWidth: .infinity)
        }
    }

    /// The web app asks first only when it's many at once.
    private func undo(_ row: Filing.Moved) {
        let underway = underway
        Task {
            var words: String?
            await underway.one(row.id) { c in
                if let batch = row.move.batch, row.all != nil {
                    words = Filing.undone(try await c.undoMoveRecords(batch: batch), renames: row.renames)
                } else {
                    words = try await Filing.undo(row.move, on: c)
                }
            }
            if let words { said = Said(words) }
        }
    }

    /// The rows that are ticked, one after another as they're listed: the newest first, so a file that
    /// moved twice goes back the way it came. The NAS takes only one at a time, or one bulk rename.
    private func undo(_ rows: [Filing.Moved]) {
        let underway = underway
        picks.stop()
        Task {
            var moves = 0, skipped: [String] = []
            let went = await underway.many(.these(rows.map(\.id))) { c in
                let (result, stopped) = try await Filing.inTurn(rows.map(\.id)) { id in
                    guard let row = rows.first(where: { $0.id == id }) else { return }
                    if let batch = row.move.batch, row.all != nil {
                        let did = try await c.undoMoveRecords(batch: batch)
                        moves += did.done
                        skipped += did.skipped.map(\.reason)
                    } else {
                        _ = try await Filing.undo(row.move, on: c)
                        moves += 1
                    }
                }
                skipped += result.failed.map(\.error)
                return (result.done, stopped.map { moves == 0 ? $0 : "\(Filing.undone(moves, skipped: skipped)). \($0)" })
            }
            if went { said = Said(Filing.undone(moves, skipped: skipped)) }
        }
    }

    private func load() async {
        // As far back as the list goes already
        let days = days, most = words.isEmpty ? past.value?.most ?? Self.few : Self.all, asOf = underway.answers
        await session.load($past, round: $round) { try await Self.read($0, days: days, most: most, asOf: asOf) }
        picks.keep((past.value?.rows ?? []).filter { $0.open > 0 }.map(\.id))
    }

    /// The longer list takes the short one's place once it's here. Without it the short one stays,
    /// and so does the way to ask again.
    private func showOlder() {
        let days = days, asOf = underway.answers, mine = round.ask()
        fetching = true
        Task {
            var longer: Past?
            problem = await session.attempt { longer = try await Self.read($0, days: days, most: Self.all, asOf: asOf) }
            fetching = false
            guard let longer else { return round.takeBack(mine) }
            // Not when another period was chosen while these were on their way, or the list was read again
            if round.isLast(mine) { past = .here(longer) }
        }
    }

    private static func read(_ client: OneNASClient, days: Int, most: Int, asOf: Int) async throws -> Past {
        var most = most
        var moves = try await client.moveRecords(days: days, limit: most)
        // A list that stops in the middle of a bulk rename would count too few of its files
        // where it asks about undoing them all: such a list is asked for again, longer
        if moves.count >= most, most < all, moves.last?.batch?.isEmpty == false {
            most = all
            moves = try await client.moveRecords(days: days, limit: most)
        }
        let isFull = moves.count >= most
        return Past(rows: Filing.rows(of: moves, isFull: isFull), days: days, forgotten: Filing.forgotten(in: moves), isFull: isFull, most: most, asOf: asOf)
    }
}

/// A row of History: what moved, from where to where and when, and Undo. One that was undone
/// stays, and steps back. While several are being picked the whole row is for ticking.
private struct MoveRecordRow: View {
    var row: Filing.Moved
    /// Files that have no page to open any more.
    var forgotten: Set<Int>
    var busy = false
    /// Whether it's ticked. Nil while nothing is being picked.
    var picked: Bool?
    var pick: () -> Void = {}
    /// Nil for an account that may not, and where it isn't offered.
    var undo: (() -> Void)?
    @State private var asking = false
    @Environment(\.dynamicTypeSize) private var type

    private var move: Filing.Move { row.move }
    private var isOver: Bool { row.open == 0 }

    var body: some View {
        if let picked {
            Button(action: pick) { face.contentShape(Rectangle()) }
                .buttonStyle(.plain)
                .stepsBack(while: busy || isOver)
                .accessibilityAddTraits(picked ? .isSelected : [])
        } else {
            face
        }
    }

    private var face: some View {
        HStack(alignment: .top, spacing: 12) {
            if let picked { PickMark(picked: picked ? .yes : .no).padding(.top, 10) }
            picture
            VStack(alignment: .leading, spacing: 4) {
                words
                if isOver { Text(undone).font(.footnote).foregroundStyle(Theme.muted) }
                if picked == nil, row.all != nil || (!isOver && undo != nil) {
                    Filing.Buttons(busy: busy) {
                        if let all = row.all {
                            PageLink { MoveRecordsOfOneGo(row: row, forgotten: forgotten) } label: {
                                Text(all.count == 1 ? "Show it" : "Show \(row.isCut ? "the newest" : "all") \(all.count.formatted())")
                            }
                            .accessibilityIdentifier("movesShowAll")
                        }
                        if !isOver, let undo { button(undo) }
                    }
                }
            }
            .wordsColumn()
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
            if picked == nil {
                NavigationLink(value: Route.item(item)) { ItemThumb(item: item, asksMark: true).opacity(isOver ? 0.5 : 1) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open \(item.name)")
            } else {
                ItemThumb(item: item, asksMark: true)
            }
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
                    .lineLimit(3, large: nil)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(move.movedAt.asTime)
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
                Text(Filing.example(row)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(3, large: nil)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func place(_ words: String) -> some View {
        Text(words).foregroundStyle(isOver ? Theme.muted : Theme.ink).lineLimit(4, large: nil).truncationMode(.middle)
            // The grid keeps room for a second line, and without this may draw the path cut off on one
            .fixedSize(horizontal: false, vertical: true)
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
            let words = row.isCut ? "Undo all" : row.open == 1 ? "Undo" : "Undo all \(row.open.formatted())"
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
