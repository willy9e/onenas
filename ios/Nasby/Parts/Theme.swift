import SwiftUI

/// How much is left empty around things. An iPhone Duo's screens, and an iPhone on its side, are for what's on the NAS: there
/// it's less.
@MainActor @Observable
final class Space {
    static let shared = Space()
    /// Said by the row of tabs, which knows the screen.
    var isTight = false
    /// The screen is wider than it's high.
    var isAcross = false
    /// How wide a page is: what lays itself out by that has it right from the start.
    var width: CGFloat = 0
    /// How far a page's bar runs at the top, before the clock.
    var bar: CGFloat = 0

    /// The most a page is wide: all of an iPad on its side but for a little. What's there to be read keeps narrower than that.
    nonisolated static let widest: CGFloat = 1400

    /// How wide each of the lists is that a page has beside each other.
    func column(least: CGFloat = ListColumns.least) -> CGFloat { width / CGFloat(max(1, min(2, ListColumns.count(in: width, least: least)))) }

    /// From a page's cards to the screen's sides, and from a card's edge to what's on it.
    static var edge: CGFloat { shared.isTight ? 12 : 16 }
    /// Between two cards.
    static var gap: CGFloat { shared.isTight ? 10 : 14 }
    /// Between two lists that each have a page's margin at both sides, for one gap between their cards: less than nothing.
    static var meeting: CGFloat { gap - 2 * edge }
}

// MARK: - The pieces every screen is built from

extension View {
    /// The app's colors on the whole window: dark or light as chosen, and the accent on every control.
    func themed() -> some View { modifier(Themed()) }

    /// A List or Form on the app's own background, with rows the color of cards.
    func themedList() -> some View { listLook().background(Theme.bg.ignoresSafeArea()) }

    /// The same without that background, for one that stands on it already.
    fileprivate func listLook() -> some View { scrollContentBackground(.hidden).toggleStyle(FilledSwitch()).modifier(CloseSections()) }

    /// A list that has a page to itself, or one of those that stand beside each other on it. They keep their margin at both sides,
    /// for cards of one width. Where two meet one gap is enough, so they lie over one another there (`Space.meeting`).
    fileprivate func column(of count: Int = 1) -> some View {
        readableWidth(count > 1 ? .infinity : 720, margin: count > 1 || Space.shared.isTight ? Space.edge : nil)
    }

    /// With room to spare (an iPhone on its side, a folding iPhone opened), a list's rows keep to a
    /// width that reads comfortably, in the middle. The list itself still scrolls from edge to edge.
    /// `margin` is what they have at the sides otherwise; nil is a list's usual.
    func readableWidth(_ most: CGFloat = 720, margin: CGFloat? = nil) -> some View { modifier(ReadableWidth(most: most, margin: margin)) }

    /// What a page shows, in the middle of a wide screen. It stands at the top of that room: how high a long grid is, SwiftUI
    /// only guesses until all of it was seen, and in the middle of a height that was guessed too great the page would begin
    /// further down, or with its first row half out of sight where the guess was too small.
    func pageWidth(_ most: CGFloat = Space.widest) -> some View {
        frame(maxWidth: most, alignment: .top).frame(maxWidth: .infinity, alignment: .top)
    }

    /// For a bar over a picture that fills the screen: a little off the screen's top edge where iOS has
    /// nothing there to be kept clear of, as on an iPhone on its side or one with its bars down the side.
    func offTheTopEdge() -> some View { modifier(OffTheTopEdge()) }
}

/// Where room counts, a list's sections stand as close as cards do.
private struct CloseSections: ViewModifier {
    func body(content: Content) -> some View {
        content.listSectionSpacing(Space.shared.isTight ? .custom(Space.gap) : .default)
    }
}

private struct OffTheTopEdge: ViewModifier {
    @State private var gap: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .padding(.top, gap)
            .onGeometryChange(for: CGFloat.self) { ReadableRoom.gap(under: $0.safeAreaInsets.top) } action: { gap = $0 }
    }
}

private struct ReadableWidth: ViewModifier {
    var most: CGFloat
    var margin: CGFloat?
    @State private var room = Room()

    /// The width between the safe area's edges, and how far those are from the list's own.
    private struct Room: Equatable {
        var width: CGFloat = 0
        var leading: CGFloat = 0
        var trailing: CGFloat = 0
    }

    func body(content: Content) -> some View {
        #if os(macOS)
        // A Mac's list takes no margin for what it scrolls: the list itself keeps clear of the sides
        content
            .padding(.horizontal, ReadableRoom.margin(in: room.width, most: most, inset: 0) ?? margin ?? 0)
            .onGeometryChange(for: Room.self) { Room(width: $0.size.width) } action: { room = $0 }
        #else
        // A list takes the larger of its margin and the safe area at each side, not both together. With
        // iOS's bars down one side, a margin that leaves those out was lost to them there, and the cards
        // ran up to the bars with their corners cut off.
        content
            .contentMargins(.leading, ReadableRoom.margin(in: room.width, most: most, inset: room.leading) ?? margin.map { $0 + room.leading }, for: .scrollContent)
            .contentMargins(.trailing, ReadableRoom.margin(in: room.width, most: most, inset: room.trailing) ?? margin.map { $0 + room.trailing }, for: .scrollContent)
            .onGeometryChange(for: Room.self) {
                Room(width: $0.size.width, leading: $0.safeAreaInsets.leading, trailing: $0.safeAreaInsets.trailing)
            } action: { room = $0 }
        #endif
    }
}

enum ReadableRoom {
    /// The margin at one side of a list whose rows are at most so wide, from the list's own edge.
    /// `inset` is the safe area at that side. Nil when there's no room to spare, and the usual one will do.
    nonisolated static func margin(in width: CGFloat, most: CGFloat, inset: CGFloat) -> CGFloat? {
        width > most + 40 ? (width - most) / 2 + inset : nil
    }

    /// How far a strip in a column that stands in the middle of a wide page runs on past what the column
    /// holds, to end at the page's own edges as it does on a narrow one. `edge` is the column's padding.
    nonisolated static func bleed(in width: CGFloat, most: CGFloat, edge: CGFloat) -> CGFloat {
        edge + max(0, (width - most) / 2)
    }

    /// How far a bar keeps from the safe area's top, when that much of the screen is kept clear already.
    nonisolated static func gap(under inset: CGFloat) -> CGFloat { max(0, 14 - inset) }
}

/// A list's switches: one that's on is filled with the accent, as a button is, where iOS would take the
/// shade of it that words have. It isn't set for the whole app: in a menu, iOS grays out what can be ticked
/// when it has a style of its own. A switch outside a list is given the color where it stands.
private struct FilledSwitch: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        Toggle(configuration).toggleStyle(.switch).tint(Theme.shared.track)
    }
}

/// SwiftUI's sheets and covers, without scroll bars: what's on one doesn't take that on from the page it opens over. The app
/// opens all of them with these.
extension View {
#if os(iOS)
    func bareSheet<Content: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> Content) -> some View {
        sheet(isPresented: isPresented, onDismiss: onDismiss) { content().scrollIndicators(.never).modifier(OnACover()) }
    }

    func bareSheet<Item: Identifiable, Content: View>(item: Binding<Item?>, onDismiss: (() -> Void)? = nil,
                                                      @ViewBuilder content: @escaping (Item) -> Content) -> some View {
        sheet(item: item, onDismiss: onDismiss) { content($0).scrollIndicators(.never).modifier(OnACover()) }
    }

    func bareCover<Content: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> Content) -> some View {
        fullScreenCover(isPresented: isPresented, onDismiss: onDismiss) { content().scrollIndicators(.never).modifier(OnACover()) }
    }

    func bareCover<Item: Identifiable, Content: View>(item: Binding<Item?>, onDismiss: (() -> Void)? = nil,
                                                      @ViewBuilder content: @escaping (Item) -> Content) -> some View {
        fullScreenCover(item: item, onDismiss: onDismiss) { content($0).scrollIndicators(.never).modifier(OnACover()) }
    }
#else
    func bareSheet<Content: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> Content) -> some View {
        sheet(isPresented: isPresented, onDismiss: onDismiss) { MacSheet { content() }.modifier(OnACover()) }
    }

    func bareSheet<Item: Identifiable, Content: View>(item: Binding<Item?>, onDismiss: (() -> Void)? = nil,
                                                      @ViewBuilder content: @escaping (Item) -> Content) -> some View {
        sheet(item: item, onDismiss: onDismiss) { one in MacSheet { content(one) }.modifier(OnACover()) }
    }

    func bareCover<Content: View>(isPresented: Binding<Bool>, onDismiss: (() -> Void)? = nil, @ViewBuilder content: @escaping () -> Content) -> some View {
        sheet(isPresented: isPresented, onDismiss: onDismiss) { MacCover { content() }.modifier(OnACover()) }
    }

    func bareCover<Item: Identifiable, Content: View>(item: Binding<Item?>, onDismiss: (() -> Void)? = nil,
                                                      @ViewBuilder content: @escaping (Item) -> Content) -> some View {
        sheet(item: item, onDismiss: onDismiss) { one in MacCover { content(one) }.modifier(OnACover()) }
    }
#endif
}

#if os(iOS)
extension UIScrollView {
    /// What `themed` does for the rest of the app, for what UIKit scrolls by itself: books, comics, web pages and logs.
    func hidesScrollBars() {
        showsVerticalScrollIndicator = false
        showsHorizontalScrollIndicator = false
    }
}
#endif

extension EnvironmentValues {
    /// How many sheets and covers a view is on: 0 on a page itself. What stands at a page's foot, like the
    /// video bar, is hidden behind every one of them.
    @Entry var coverDepth = 0
}

private struct OnACover: ViewModifier {
    @Environment(\.coverDepth) private var depth

    func body(content: Content) -> some View { content.environment(\.coverDepth, depth + 1) }
}

private struct Themed: ViewModifier {
    @State private var theme = Theme.shared

    func body(content: Content) -> some View {
        content
            .tint(theme.accent)
            // No scroll bars anywhere: every page and list has this from here, and a sheet from `bareSheet`
            .scrollIndicators(.never)
            .preferredColorScheme(theme.mode.scheme)
            .onChange(of: theme.pick, initial: true) { paintWindows() }
            .onChange(of: theme.mode) { paintWindows() }
    }

    /// Alerts, menus and sheets take their colors from the window, not from SwiftUI's tint. The
    /// window is told light or dark as well: going back to "System" by handing SwiftUI no
    /// preference has left apps in the old look until they were opened again.
    private func paintWindows() {
        theme.tellExtensions()
        #if os(iOS)
        let accent = UIColor(theme.accent), style = theme.mode.style
        for scene in UIApplication.shared.connectedScenes {
            guard let scene = scene as? UIWindowScene else { continue }
            for window in scene.windows {
                window.tintColor = accent
                window.overrideUserInterfaceStyle = style
            }
        }
        #else
        NSApplication.shared.appearance = theme.mode.appearance
        #endif
    }
}

/// A List whose rows are cards on the app's background. Use it wherever a List was.
struct CardList<Content: View>: View {
    /// The most columns it's laid out in, where a page is wide enough.
    var most = 2
    /// Its sections are long: one may begin in one column and go on in the next.
    var flows = false
    @ViewBuilder var content: Content

    var body: some View { SideBySide(isForm: false, most: most, flows: flows, content: content) }
}

/// A Form, the same way.
struct CardForm<Content: View>: View {
    /// Its rows are all of a kind: a section may begin in one column and go on in the next.
    var flows = false
    @ViewBuilder var content: Content

    var body: some View { SideBySide(isForm: true, flows: flows, content: content) }
}

extension ContainerValues {
    /// A section of a list that isn't what the page is about: it only says what that's for, or leads elsewhere.
    @Entry var isAside = false
    /// A section's own gap to its neighbors. Nil is a list's usual.
    @Entry var gap: CGFloat?
}

/// A list's sections one under the other or, where a page is wide enough for two iPhones held upright, in two lists beside
/// each other: twice as many rows are on the screen then, each with its value near its name.
private struct SideBySide<Content: View>: View {
    var isForm: Bool
    var most = 2
    var flows = false
    var content: Content
    @State private var width = Space.shared.width
    /// What each column after the first begins with. It keeps its place while sections come and go, so that nothing jumps
    /// across from under a finger.
    @State private var starts: [ListColumns.Start] = []
    /// How a page that's one list stands beside itself, for as long as it's on the screen. Nil where there's one column.
    @State private var stood: ListColumns.Stood?
    /// From this width on there are two columns. Larger type needs more for it.
    @ScaledMetric(relativeTo: .body) private var least = ListColumns.least

    #if os(macOS)
    @Environment(\.settingsCards) private var isCards
    #endif

    var body: some View {
        #if os(macOS)
        if isCards { MacCards(content: content).background(Theme.bg) } else { columns }
        #else
        columns
        #endif
    }

    private var columns: some View {
        // The rows' own style has to be put on them where they're written: taken apart and put on a list, they don't get the list's
        Group(sections: content.modifier(RowShapes())) { sections in
            // What a page is for is said under what it's for
            let main = sections.filter { !$0.containerValues.isAside }
            let last = sections.filter(\.containerValues.isAside)
            let shapes = main.map { section in
                let rows = section.content.count
                return ListColumns.Shape(id: section.id, rows: rows, hasHeader: !section.header.isEmpty, hasFooter: !section.footer.isEmpty,
                                         names: rows <= 2 * ListColumns.mostInSight ? section.content.map { AnyHashable($0.id) } : [])
            }
            let room = min(most, ListColumns.count(in: width, least: least))
            let divides = flows || (!isForm && ListColumns.divides(shapes, stood: stood))
            let starts = ListColumns.starts(shapes, columns: room, flows: divides, kept: starts)
            let columns = ListColumns.parts(shapes, from: starts)
            HStack(spacing: Space.meeting) {
                ForEach(Array(columns.enumerated()), id: \.offset) { n, parts in
                    styled {
                        ForEach(parts) { some($0, of: main[$0.at], isAlone: main.count == 1) }
                        if n == columns.count - 1 { ForEach(last) { all($0) } }
                    }
                    .column(of: columns.count)
                }
            }
            .onChange(of: starts, initial: true) { _, now in self.starts = now }
            .onChange(of: room < 2 ? nil : ListColumns.Stood(isDivided: divides, shapes), initial: true) { stood = $1 }
        }
        .modifier(ListRoom(width: $width))
        .background(Theme.bg.ignoresSafeArea())
    }

    private func all(_ section: SectionConfiguration) -> some View {
        // Row by row: put in as a whole, they lose what the page hung on them, such as that one can be taken away, or the
        // color of a button that fills its row
        Section {
            ForEach(section.content) { $0 }
            #if os(macOS)
            footerRow(of: section)
            #endif
        } header: {
            section.header.modifier(CloseHeading())
        } footer: {
            #if os(iOS)
            section.footer
            #endif
        }
            .modifier(OwnGap(gap: section.containerValues.gap))
    }

    /// A section, or those of its rows that are in this column.
    private func some(_ part: ListColumns.Part, of section: SectionConfiguration, isAlone: Bool) -> some View {
        let rows = part.rows ?? 0..<section.content.count
        return Section {
            ForEach(section.content[rows]) { $0 }
            #if os(macOS)
            if rows.upperBound == section.content.count { footerRow(of: section) }
            #endif
        } header: {
            if rows.lowerBound == 0 {
                section.header.modifier(CloseHeading())
            } else if !section.header.isEmpty {
                // Among others, what goes on in the next column says once more what it belongs to. The rows of a page's only
                // list just begin level with those beside them, under a heading as high.
                section.header.modifier(CloseHeading()).opacity(isAlone ? 0 : 1).allowsHitTesting(!isAlone).accessibilityHidden(true)
            }
        } footer: {
            #if os(iOS)
            if rows.upperBound == section.content.count { section.footer }
            #endif
        }
        .modifier(OwnGap(gap: section.containerValues.gap))
    }

    #if os(macOS)
    /// What's said under a section, as a row of its own: a Mac's list gives a footer one line and cuts off the rest.
    @ViewBuilder private func footerRow(of section: SectionConfiguration) -> some View {
        if !section.footer.isEmpty {
            VStack(alignment: .leading) { section.footer }
                .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                .listRowBackground(Color.clear).listRowSeparator(.hidden)
        }
    }
    #endif

    private func styled(@ViewBuilder _ part: () -> some View) -> some View { CardRows(isForm: isForm, rows: part) }
}

/// A section is put together anew for its column, and the gap it asked for doesn't come along by itself.
private struct OwnGap: ViewModifier {
    var gap: CGFloat?

    func body(content: Content) -> some View {
        if let gap { content.listSectionSpacing(gap) } else { content }
    }
}

/// How wide a page is, for how many of its lists stand beside each other. That waits while something is open over the page or
/// somebody types on it: a row that goes to another list is made anew, and with the old one would go the question it asks, the
/// folder that's being looked for, or the keyboard.
private struct ListRoom: ViewModifier {
    @Binding var width: CGFloat
    @State private var room: CGFloat?
    @State private var spot = ViewSpot()

    func body(content: Content) -> some View {
        content
            .background { ViewFinder(spot: spot).accessibilityHidden(true) }
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { now in
                room = now
                // What has only just come has no rows yet that could be lost: a search that finds something as it's typed
                if width == 0 || !spot.isBusy { width = now }
            }
            .task(id: room) {
                while let room, room != width {
                    do { try await Task.sleep(for: .milliseconds(250)) } catch { return }
                    if !spot.isBusy { width = room }
                }
            }
    }
}

extension View {
    /// How wide this is, for how many things stand beside each other in it, told only once nothing is open over the page.
    func listRoom(_ width: Binding<CGFloat>) -> some View { modifier(ListRoom(width: width)) }

    /// For a grid with as many columns as this width has room for: there's nothing of it until that's known. One that began with a
    /// single column kept the height its rows had across the whole page. Beside each other they often take a line more, and the
    /// last of them was cut off.
    @ViewBuilder func once(measured width: CGFloat) -> some View {
        if width > 0 { self } else { Color.clear.frame(height: 0) }
    }
}

/// One list of rows on cards. It leaves the background to its page: one of its own would cover the edge of the cards beside it.
private struct CardRows<Rows: View>: View {
    var isForm = false
    @ViewBuilder var rows: Rows
    @Environment(\.defaultMinListRowHeight) private var usualRow

    var body: some View {
        list(Group { rows }.listRowBackground(Theme.card).listRowSeparatorTint(Theme.line).closeRows().modifier(RowShapes()))
            .listLook()
            .contentMargins(.top, Space.shared.isTight ? 4 : 10, for: .scrollContent)
            .environment(\.defaultMinListRowHeight, Space.shared.isTight ? 44 : usualRow)
    }

    @ViewBuilder private func list(_ rows: some View) -> some View {
        if isForm { Form { rows } } else { List { rows } }
    }
}

/// A page with rows that are put in order by hand, which iOS does within one list only. What's arranged is in one and the
/// rest in another beside it, where a page is wide enough; elsewhere it's all one list.
struct CardPair<Arranged: View, Others: View, Last: View>: View {
    /// How many times a row has joined those that are arranged. One that joins a list that's already being arranged comes
    /// without its handles (iOS 27.3), so that list is made afresh then. The other stays as far down as it is.
    var made = 0
    @ViewBuilder var arranged: Arranged
    @ViewBuilder var others: Others
    /// What the page ends with: under the first of the two where they're beside each other.
    @ViewBuilder var last: Last
    @State private var width = Space.shared.width
    @ScaledMetric(relativeTo: .body) private var least = ListColumns.least

    var body: some View {
        let isPair = width >= least
        // What's arranged stays where it is, and how far down, however many there are
        HStack(spacing: Space.meeting) {
            CardRows {
                arranged
                if !isPair { others }
                last
            }
            .id(made)
            .column(of: isPair ? 2 : 1)
            if isPair { CardRows { others }.column(of: 2) }
        }
        .modifier(ListRoom(width: $width))
        .background(Theme.bg.ignoresSafeArea())
    }
}

/// A section's name close over its rows.
private struct CloseHeading: ViewModifier {
    func body(content: Content) -> some View {
        if Space.shared.isTight {
            content.font(.subheadline.weight(.semibold)).listRowInsets(EdgeInsets(top: 2, leading: 16, bottom: 5, trailing: 16))
        } else {
            content
        }
    }
}

private extension View {
    /// Where room counts, rows as high as a finger needs, and no higher. They stay the same rows when an iPhone is turned:
    /// made anew, the one that's typed in would lose the keyboard.
    @ViewBuilder func closeRows() -> some View {
        if #available(iOS 26.0, macOS 26.0, *) { listRowInsets(Space.shared.isTight ? .vertical : [], 7) } else { self }
    }
}

/// How a list's sections are shared out among columns.
enum ListColumns {
    /// From this width on they stand in two, and from a good half as much again in three, on a page that has use for them. A
    /// sheet on a folded iPhone Duo on its side is just as wide.
    nonisolated static let least: CGFloat = 576
    /// The most rows of a page that's one list that are put in columns. Each column scrolls by itself: of a list with
    /// hundreds, one would be read to the end before the next is begun.
    nonisolated static let mostInSight = 32

    nonisolated static func count(in width: CGFloat, least: CGFloat) -> Int { width >= least * 1.56 ? 3 : width >= least ? 2 : 1 }

    /// A section, as far as it matters here.
    struct Shape {
        var id: AnyHashable
        var rows: Int
        var hasHeader = false
        var hasFooter = false
        /// What its rows are called, so that one a column begins with is found again.
        var names: [AnyHashable] = []

        /// A heading and a note are counted as a row each.
        var size: Int { rows + (hasHeader ? 1 : 0) + (hasFooter ? 1 : 0) }
    }

    /// What a column begins with: a section, or one of its rows.
    struct Start: Hashable {
        var section: AnyHashable
        var row = 0
        /// What that row is called. Its number is another once one above it has gone.
        var name: AnyHashable?
    }

    /// Whether a page is one list, all of it in sight in columns. A row or two may stand before or after it, like how many
    /// there are, or the way to one more: beside those alone, the list would keep to one half of the screen.
    nonisolated static func isOneList(_ sections: [Shape]) -> Bool {
        let all = sections.reduce(0) { $0 + $1.rows }
        return all <= mostInSight && (sections.count == 1 || sections.contains { $0.rows >= 8 && $0.rows * 3 >= all * 2 })
    }

    /// How a page's list was put in the columns.
    struct Stood: Equatable {
        var isDivided: Bool
        /// Those of its longest section.
        var rows: Int
        /// What all of its rows were called.
        var names: Set<AnyHashable>

        init(isDivided: Bool, _ sections: [Shape]) {
            self.isDivided = isDivided
            rows = sections.map(\.rows).max() ?? 0
            names = Set(sections.flatMap(\.names))
        }

        /// Whether it's still about the same list: half of its rows are in that one, or half of that one's were in it.
        func isAbout(_ sections: [Shape]) -> Bool {
            let now = Set(sections.flatMap(\.names)), few = min(now.count, names.count)
            return few > 0 && now.intersection(names).count * 2 >= few
        }
    }

    /// Whether a page's list goes on from one column into the next. One that's on the screen stays as it is while rows come and go:
    /// by how many there are alone, one more or one less would send half of them across from under a finger. Another list in its
    /// place, such as what a search has found, is looked at anew.
    nonisolated static func divides(_ sections: [Shape], stood: Stood?) -> Bool {
        guard let stood, stood.rows >= 4, stood.isAbout(sections) else { return isOneList(sections) }
        return stood.isDivided && sections.reduce(0) { $0 + $1.rows } <= 2 * mostInSight
    }

    /// A section in the column it stands in.
    struct Part: Identifiable {
        /// Which of the page's sections it is.
        var at: Int
        var id: AnyHashable
        /// Those of its rows that are in this column. Nil is all of them.
        var rows: Range<Int>?
    }

    /// Where the columns after the first begin, so that all are about as long. `kept` is where they began until now: they
    /// go on beginning there, unless one has become a good deal longer than it has to be.
    nonisolated static func starts(_ sections: [Shape], columns: Int, flows: Bool = false, kept: [Start] = []) -> [Start] {
        var places: [(start: Start, before: Int)] = [], all = 0
        // One row of a section doesn't stand apart from the rest
        let few = sections.count == 1 ? 1 : 2
        for section in sections {
            if all > 0 { places.append((Start(section: section.id), all)) }
            if flows, section.rows >= 2 * few {
                for row in few...(section.rows - few) {
                    let name = section.names.indices.contains(row) ? section.names[row] : nil
                    places.append((Start(section: section.id, row: row, name: name), all + (section.hasHeader ? 1 : 0) + row))
                }
            }
            all += section.size
        }
        let columns = min(columns, places.count + 1)
        guard columns > 1 else { return [] }
        func longest(_ chosen: [Int]) -> Int {
            var before = 0, most = 0
            for at in chosen { (most, before) = (max(most, places[at].before - before), places[at].before) }
            return max(most, all - before)
        }
        let ways = columns == 2 ? places.indices.map { [$0] } : places.indices.flatMap { first in places.indices[(first + 1)...].map { [first, $0] } }
        // Of two ways that are as good, the one with the longer first column
        var best: (way: [Int], longest: Int) = ([], .max)
        for way in ways { if case let now = longest(way), now <= best.longest { best = (way, now) } }
        /// Where a column begins now that began with `one`: with the same row, however far up that has come. With so few left
        /// above it that they'd stand alone, it takes them along, and with it gone, as in a section that was folded, what
        /// comes next comes first.
        func place(of one: Start) -> Int? {
            guard let at = sections.firstIndex(where: { $0.id == one.section }) else { return nil }
            let row = one.name.flatMap(sections[at].names.firstIndex) ?? one.row
            func begins(_ section: Int, _ row: Int) -> Int? { places.firstIndex { $0.start.section == sections[section].id && $0.start.row == row } }
            return begins(at, row) ?? (row < few ? begins(at, 0) : at + 1 < sections.count ? begins(at + 1, 0) : nil)
        }
        let held = kept.compactMap(place)
        if held.count == columns - 1, held.count == kept.count, zip(held, held.dropFirst()).allSatisfy(<),
           longest(held) <= best.longest + max(3, best.longest / 3) { return held.map { places[$0].start } }
        return best.way.map { places[$0].start }
    }

    /// What stands in each column, by what they begin with.
    nonisolated static func parts(_ sections: [Shape], from starts: [Start]) -> [[Part]] {
        var columns: [[Part]] = [[]], next = starts[...]
        for (at, section) in sections.enumerated() {
            var row = 0
            while let start = next.first, start.section == section.id {
                if start.row > row { columns[columns.count - 1].append(Part(at: at, id: section.id, rows: row..<start.row)) }
                columns.append([])
                (row, next) = (start.row, next.dropFirst())
            }
            columns[columns.count - 1].append(Part(at: at, id: section.id, rows: row == 0 ? nil : row..<section.rows))
        }
        return columns
    }
}

extension View {
    /// The filled button as a row of a list. The row itself is filled: a list cuts what stands in a row
    /// to the row's own round ends, and with it the corners of a button drawn inside.
    func filledRow(enabled: Bool) -> some View {
        buttonStyle(.plain)
            .font(.body.weight(.semibold))
            .foregroundStyle(Theme.shared.accentInk)
            .listRowBackground(Theme.shared.fill.opacity(enabled ? 1 : 0.45))
            .disabled(!enabled)
    }
}

/// A small label: tags, kinds, counts. It's quiet, so that the accent is left for what can be tapped or was chosen; `filled` is
/// the one that was.
struct Chip: View {
    @Environment(\.isTicked) private var isTicked
    var text: String
    var filled = false

    var body: some View {
        let theme = Theme.shared
        Text(text)
            .foregroundStyle(filled ? theme.accentInk : Theme.ink.opacity(0.85))
            .modifier(ChipGround(back: filled ? theme.fill : isTicked ? Theme.card : Theme.field))
    }
}

extension View {
    /// What a swipe on a row shows. A Mac has it in the row's right-click menu too.
    func rowActions(@ViewBuilder _ actions: () -> some View) -> some View {
        let actions = actions()
        #if os(macOS)
        return swipeActions { actions }.contextMenu { actions }
        #else
        return swipeActions { actions }
        #endif
    }
}

extension View {
    /// For looking at a Debug build on a Mac: does what a click would, when the app was started asking for this sheet.
    func tryOut(_ sheet: String, _ act: @escaping @MainActor () -> Void) -> some View {
        #if os(macOS) && DEBUG
        task {
            guard TryOut.sheet == sheet else { return }
            try? await Task.sleep(for: .seconds(2))
            act()
        }
        #else
        self
        #endif
    }
}

extension View {
    /// For a menu whose label is more than a word: a Mac cuts it down to one, unless the menu is a plain button.
    func wholeLabel() -> some View {
        #if os(macOS)
        buttonStyle(.plain)
        #else
        self
        #endif
    }
}

#if os(macOS) && DEBUG
/// The same for a page that only a click leads to.
struct TryOutPage<Page: View>: ViewModifier {
    var sheet: String
    @ViewBuilder var page: Page
    @State private var isOpen = false

    func body(content: Content) -> some View {
        content.tryOut(sheet) { isOpen = true }.navigationDestination(isPresented: $isOpen) { page }
    }
}
#endif
