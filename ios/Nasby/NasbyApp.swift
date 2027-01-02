import SwiftUI

#if os(iOS)
@main
struct NasbyApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @Environment(\.scenePhase) private var scenePhase
    @State private var session = Session()
    /// When the app was put away.
    @State private var leftAt = Date.now
    private static let began = Date.now

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .themed()
                .barsAcross()
                .writesItsWay()
                .task {
                    // The app may have been closed over an open file from a locked folder, or over
                    // something on its way to the NAS
                    FilesExtra.forgetLockedCopies()
                    let began = Self.began
                    Task.detached(priority: .utility) { Leftovers.sweep(before: began) }
                    await session.start()
                }
                .onChange(of: scenePhase) { _, now in
                    if now == .active {
                        PhotoBackup.shared.look()
                        FilesApp.refresh()
                        let isOld = Date.now.timeIntervalSince(leftAt) > 300
                        Task { await session.comeToFront(isOld: isOld) }
                    }
                    if now == .background {
                        leftAt = .now
                        PhotoBackup.shared.putAway()
                    }
                }
                // Midnight, on an iPhone that's left open: what's due today is another thing now
                .onReceive(NotificationCenter.default.publisher(for: UIApplication.significantTimeChangeNotification)) { _ in
                    if scenePhase == .active { session.lookAfresh() }
                }
        }
    }
}
#endif

struct RootView: View {
    @Environment(Session.self) private var session

    var body: some View {
        switch session.phase {
        case .starting where session.client?.token == nil:
            // The moment before anything is known, on the app's own background: the system's would flash. Also before
            // the sign-in page, since what can be done instead of waiting is for somebody who's signed in
            PageSquid().background(Theme.bg.ignoresSafeArea())
        case .starting, .unreachable:
            // One screen for looking and for giving up, so a sheet or a question opened on it stays
            // open when the looking ends, and its card changes where it stands
            ReachView(trying: session.phase == .starting)
        case .connect: ConnectView()
        case .signIn: SignInView()
        case .signedIn:
            // Before any page, as on the web
            if session.isAskingProfile { FinishAccountView(of: session.config?.me) } else { MainView() }
        }
    }
}

#if os(iOS)
/// The signed-in app: Home, the sections chosen as tabs in Settings, and Search.
struct MainView: View {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var scenePhase
    @State private var prefs = Prefs.shared
    @State private var tab = Prefs.shared.opensOn
    /// Each tab's own pages. The app can open a step into Home's, on the files kept on this iPhone, and the open tab
    /// tapped once more goes back to its first.
    @State private var routers: Routers
    @State private var row = TabRowState()
    /// Another tab than Home has been open since the app came in: something may be picked or typed there.
    @State private var hasLeftHome = false
    @State private var spot = ViewSpot()

    /// The keepers are given only by the tests.
    init(routers: Routers = Routers()) { _routers = State(initialValue: routers) }

    /// The chosen sections, less any this account doesn't get.
    private var tabs: [Page] { prefs.tabs.filter { $0.isOffered(by: session.config) } }

    var body: some View {
        @Bindable var session = session
        @Bindable var row = row
        // iOS keeps each tab's pages as they were left. Its own bar stays away: the row at the foot is the app's.
        TabView(selection: $tab) {
            Tab("Home", systemImage: "house", value: "home") {
                TabPages(router: routers["home"]) { HomeView() }.toolbarVisibility(.hidden, for: .tabBar)
            }
            ForEach(tabs) { page in
                Tab(page.title, systemImage: page.icon, value: page.rawValue) {
                    TabPages(router: routers[page.rawValue]) { PageView(page: page) }.toolbarVisibility(.hidden, for: .tabBar)
                }
            }
            Tab("Search", systemImage: "magnifyingglass", value: "search") {
                TabPages(router: routers["search"]) { SearchView() }.toolbarVisibility(.hidden, for: .tabBar)
            }
        }
        .environment(\.tabRow, row.isHidden ? nil : row.place)
        .environment(row)
        .overlay { TabFoot(items: items, open: tab, isHidden: row.isHidden, back: back, place: $row.place, pick: pick) }
        .background { TopEdge(isFree: row.place.isFreeAtTop) }
        .background { Color.clear.onGeometryChange(for: CGFloat.self) { $0.size.width } action: { Space.shared.width = $0 } }
        .background { ViewFinder(spot: spot).accessibilityHidden(true) }
        .onChange(of: row.place, initial: true) { _, now in
            (Space.shared.isTight, Space.shared.isAcross, Space.shared.bar) = (now.isSlim, now.isAcross, now.bar)
        }
        .problem($session.optionTrouble)
        // A video grown out of the bar: one place for it, whatever page is open
        .bareCover(item: Bindable(Watching.Now.shared).grown) { VideoScreen(what: $0.what, existing: $0.deck) }
        .problem(Bindable(Watching.Now.shared).trouble)
        // After sign-in, when the app comes to the front, and once the NAS has said it sends notifications
        .task(id: PushCue(token: session.client?.token, offered: session.config?.push == true, isActive: scenePhase == .active)) {
            await session.pushes.follow(session)
        }
        .onChange(of: session.pushes.pending, initial: true) { followTap() }
        .task(id: scenePhase == .active ? tabs : []) { await MenuCounts.shared.follow(session, tabs: scenePhase == .active ? tabs : []) }
        .onChange(of: tabs, initial: true) {
            // The tab that was open, or the one to open on, may not be in the bar (any more).
            if tab != "home", tab != "search", !tabs.contains(where: { $0.rawValue == tab }) { tab = "home" }
        }
        .onChange(of: tab, initial: true) { if tab != "home" { hasLeftHome = true } }
        // What's asked of an owner without a name takes the place of all this, and after it these pages start anew. So it may only where nobody
        // has begun anything: no page or sheet is open, nobody types, and nothing that was tapped still waits for the NAS
        .onChange(of: session.fronts) { if !hasLeftHome, routers.areAtFirst, !spot.isBusy, session.atWork == 0 { session.askProfile() } }
        .onAppear {
            // "Open the files kept on this iPhone", with the NAS not answering: straight to them,
            // whatever tab the app usually opens on. Back from there is Home, which can try again.
            if session.takeOfflineStart() {
                tab = "home"
                if !Offline.shared.items.isEmpty { routers["home"].push(.offline) }
            }
        }
    }

    private struct PushCue: Equatable {
        var token: String?
        var offered, isActive: Bool
    }

    /// To what a tapped notification is about, on the open tab.
    private func followTap() {
        guard let place = session.pushes.take() else { return }
        let pages = routers[tab]
        switch place {
        case .setting(let name): pages.push(.setting(name))
        case .web(let route, let title): pages.push(.web(route: route, title: title))
        case .item(let id):
            Task {
                session.optionTrouble = await session.attempt { pages.push(.item(try await $0.item(id))) }
            }
        }
    }

    private var items: [TabRow.Item] {
        [TabRow.Item(id: "home", title: "Home", icon: "house")]
            + tabs.map { TabRow.Item(id: $0.rawValue, title: $0.title, icon: $0.icon, count: MenuCounts.shared.count($0, in: session)) }
            + [TabRow.Item(id: "search", title: "Search", icon: "magnifyingglass")]
    }

    /// Back a page, when the open tab has one to go back to and lets it be left.
    private var back: (() -> Void)? {
        let pages = routers[tab]
        guard !pages.path.isEmpty, !row.hidesBack else { return nil }
        return { pages.back(to: pages.path.count - 1) }
    }

    /// To a tab, as it was left. The one that's open goes back to its first page, and from there to the top of it.
    private func pick(_ id: String) {
        guard id == tab else { return tab = id }
        let pages = routers[id], to = pages.wayBack
        if to < pages.path.count { pages.back(to: to) } else { ToTop.go() }
    }
}
#endif

/// The keepers of the tabs' pages, each made when it's first asked for.
@MainActor
final class Routers {
    private var all: [String: Router] = [:]

    subscript(tab: String) -> Router {
        if let one = all[tab] { return one }
        let one = Router()
        all[tab] = one
        return one
    }

    /// No tab has a page open over its first.
    var areAtFirst: Bool { all.values.allSatisfy(\.path.isEmpty) }
}

/// One tab's stack of pages. Most things lead on with a NavigationLink; a tile that can't be one
/// (a List draws each as a row with an arrow, and gives the whole row's tap to it) pushes here.
@MainActor @Observable
final class Router {
    var path = NavigationPath() {
        // What was gone back from isn't on the way any more
        didSet {
            folders = folders.filter { $0.key <= path.count }
            held = held.filter { $0 <= path.count }
        }
    }
    #if os(macOS)
    /// A page of the window's stack: what's opened in it has the window's search field and account button.
    @ObservationIgnored var hasTopBar = false
    #endif
    /// The folders among the open pages, by how many pages lie under each.
    @ObservationIgnored var folders: [Int: String] = [:]
    /// The open pages that mustn't be left unasked, told the same way: something on them would be lost.
    @ObservationIgnored private var held: Set<Int> = []
    #if os(iOS)
    /// iOS's own keeper of the pages, once it has some to keep.
    @ObservationIgnored fileprivate(set) weak var stack: UINavigationController?
    #endif

    func push(_ route: Route) { path.append(route) }
    /// To a page that isn't one of the routes: a title in the Library.
    func push<Place: Hashable>(_ place: Place) { path.append(place) }

    /// To a folder on the way to this one: back to its page when that's among those open, as Back
    /// would get there, else on to a new one.
    func go(to folder: String) {
        if let depth = folders.filter({ $0.key < path.count && $0.value == folder }).keys.max() {
            back(to: depth)
        } else {
            push(.folder(folder))
        }
    }

    func hold(_ holds: Bool, at depth: Int) { if holds { held.insert(depth) } else { held.remove(depth) } }

    /// How far back the open tab leads when it's tapped once more: to its first page, or to the last one that mustn't be left.
    var wayBack: Int { held.max() ?? 0 }

    /// Back to the page that has so many under it. iOS is asked to go there, as its own Back does. Told by the path alone, it
    /// gives the bar of the page it comes to no more room than the bar asks for: a name was cut short, and a field was a stub.
    func back(to depth: Int) {
        guard 0..<path.count ~= depth else { return }
        #if os(iOS)
        if let stack, stack.viewControllers.count == path.count + 1 {
            return _ = stack.popToViewController(stack.viewControllers[depth], animated: true)
        }
        #endif
        path.removeLast(path.count - depth)
    }
}

#if os(iOS)
/// Tells a tab's keeper of iOS's own.
private struct StackFinder: UIViewControllerRepresentable {
    var router: Router

    func makeUIViewController(context: Context) -> Finder { Finder(router) }
    func updateUIViewController(_ finder: Finder, context: Context) {}

    final class Finder: UIViewController {
        private let router: Router

        init(_ router: Router) {
            self.router = router
            super.init(nibName: nil, bundle: nil)
        }

        required init?(coder: NSCoder) { nil }

        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            router.stack = navigationController
        }
    }
}
#endif

/// A page that isn't one of the routes, on its way onto a tab's stack. Every page is pushed as a
/// value, this kind too: SwiftUI puts a value that's pushed from a page which was itself pushed as
/// a view (what `NavigationLink { … }` and `navigationDestination(item:)` do) under that page, where
/// nobody sees it, so every link further in would look dead. Only a sheet, whose stack is its own,
/// can use those.
struct Pushed: Hashable {
    private let id = UUID()
    let page: @MainActor () -> AnyView

    init(@ViewBuilder _ page: @escaping @MainActor () -> some View) { self.page = { AnyView(page()) } }

    nonisolated static func == (a: Pushed, b: Pushed) -> Bool { a.id == b.id }
    nonisolated func hash(into hasher: inout Hasher) { hasher.combine(id) }
}

/// A link to a page that isn't one of the routes.
struct PageLink<Destination: View, Label: View>: View {
    @ViewBuilder var page: @MainActor () -> Destination
    @ViewBuilder var label: Label

    var body: some View { NavigationLink(value: Pushed(page)) { LinkFace { label } } }
}

/// What a link shows. In a Mac's cards, which aren't a list, it says for itself that it leads on.
struct LinkFace<Label: View>: View {
    @ViewBuilder var label: Label
    #if os(macOS)
    @Environment(\.settingsCards) private var isCards
    /// The words have an arrow of their own.
    @State private var hasOne = false
    #endif

    var body: some View {
        #if os(macOS)
        if isCards {
            HStack(spacing: 8) {
                label.onPreferenceChange(DrawsChevron.self) { hasOne = $0 }
                Spacer(minLength: 0)
                if !hasOne { Chevron() }
            }
        } else {
            label
        }
        #else
        label
        #endif
    }
}

private struct Opens<Picked: Equatable, Place: Hashable>: ViewModifier {
    @Environment(Router.self) private var router: Router?
    @Binding var picked: Picked?
    var place: (Picked) -> Place

    func body(content: Content) -> some View {
        content.onChange(of: picked) { _, now in
            guard let now else { return }
            picked = nil
            router?.push(place(now))
        }
    }
}

/// A tab: its own stack of pages with the app's routes, and the player's strip above the row of tabs.
struct TabPages<Root: View>: View {
    @State private var own = Router()
    /// The stack's keeper, when something outside the tab has a say in it.
    var router: Router?
    @ViewBuilder var root: Root
    /// How much of a page the strips take right now, with the row of tabs under them. Below nothing: so much lower than
    /// iOS's safe area may something stand.
    @State private var strips: CGFloat = 0
    /// Where the screen ends, under the bars and the keyboard.
    @State private var foot: CGFloat = 0
    #if os(macOS)
    /// The stack is on the screen. A Mac's has to come up at its first page: given pages that were left open, it looks
    /// into them before they've been told anything, and the app stops there.
    @State private var isUp = false
    #endif

    var body: some View {
        @Bindable var pages = router ?? own
        #if os(macOS)
        let path = isUp ? $pages.path : .constant(NavigationPath())
        #else
        let path = $pages.path
        #endif
        NavigationStack(path: path) {
            #if os(iOS)
            root.withRoutes().background { StackFinder(router: pages) }
            #else
            root.withRoutes(pages)
            #endif
        }
            .environment(pages)
            #if os(macOS)
            .task { isUp = true }
            #endif
            // iOS brings the keyboard back with a page that had it, and leaves no room for what's under it
            .onChange(of: pages.path.count) { Keyboard.away() }
            #if os(iOS)
            // Over the pages, and each page leaves them room at its foot itself: a stack doesn't pass
            // on to its pages what's inset around it, and the last rows stayed under the strips.
            .environment(\.stripsRoom, strips)
            .overlay(alignment: .bottom) {
                Strips(foot: foot, takes: $strips)
            }
            #endif
            .background {
                // Measured inside what ignores the bars: around it, it's the room they leave
                Color.clear
                    .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).maxY } action: { foot = $0 }
                    .ignoresSafeArea()
            }
    }
}

/// Where a tap can lead from any list.
enum Route: Hashable {
    case folder(String)
    /// A folder the owner has locked: its door, then what's in it.
    case locked(String)
    case item(Item)
    /// What a file was on the days the NAS kept a copy of it.
    case versions(Item)
    case search(SearchQuery)
    /// A search with all that its page can ask for, under the name it was saved by when it has one.
    case asking(FullSearch, name: String? = nil)
    case settings
    /// The photo backup's page.
    case photoBackup
    /// One page of the NAS's settings, by the web app's name for it: "backups", "immich".
    case setting(String)
    /// One page's options, by the first part of their names: "photos", "search".
    case options(String)
    case offline
    case page(Page)
    /// What's waiting in Review for one folder ("" is the top folder).
    case reviewGroup(String)
    /// Ask, kept to one folder or with a question to ask at once.
    case ask(folder: String? = nil, question: String? = nil)
    /// The pages of a PDF, or of several PDFs and pictures to put together as one.
    case pdfPages([Item])
    /// A PDF's boxes, to fill in.
    case pdfForm(Item)
    /// Many files, renamed by one pattern.
    case rename([Item])
    /// Somebody in the NAS's photos, by the number it has for them.
    case person(Int, name: String? = nil, face: Int? = nil)
    /// The map, looking at where a file was made.
    case place(MapPin)
    /// A page of the web app's own, by what follows "#/" in its address: "settings/cloud".
    case web(route: String, title: String)
}

/// The strips above the row of tabs: that the NAS isn't answering, what's being sent, what's being kept on
/// this iPhone, and the song that's playing. They make way for the keyboard: riding on it, they'd take
/// the few rows there are to see while typing.
struct Strips: View {
    /// Where the screen ends, whatever stands at its foot.
    var foot: CGFloat
    /// What they take of a page, with the row under them.
    @Binding var takes: CGFloat
    /// How high they are themselves.
    @State private var tall: CGFloat = 0
    /// The row of tabs under them. It stays behind the keyboard, which leaves the pages no room to keep for it.
    @Environment(\.tabRow) private var row
    /// Where the keyboard is, or is about to be. Nil while there's none.
    @State private var keyboard: CGRect?

    /// iOS says "the keyboard comes" also when it only turns one that's put away along with the
    /// iPhone: that one stands below the screen, and nobody is typing. It's most of a keyboard that
    /// counts: while an iPhone is unfolded the page may have its old height for a moment longer.
    nonisolated static func isTyping(keyboard: CGRect?, foot: CGFloat) -> Bool {
        guard let keyboard else { return false }
        return min(keyboard.maxY, foot) - keyboard.minY > keyboard.height / 2
    }

    var body: some View {
        let typing = Self.isTyping(keyboard: keyboard, foot: foot), below = typing ? 0 : row?.room ?? 0
        VStack(spacing: 0) {
            BehindBar()
            UploadBar()
            FilesExtra.BulkKeepBar()
            // One bar, one sound: while a video is in its bar, Music's isn't there
            if Watching.Now.shared.inBar { VideoBar() } else { MiniPlayer() }
        }
        // Folded away rather than taken out: the open player's sheet hangs on its strip
        .frame(height: typing ? 0 : nil)
        .opacity(typing ? 0 : 1)
        .allowsHitTesting(!typing)
        .accessibilityHidden(typing)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { tall = $0 }
        .padding(typing ? EdgeInsets() : row?.beside ?? EdgeInsets())
        .padding(.bottom, below)
        .onChange(of: tall + below, initial: true) { _, now in takes = now }
        #if os(iOS)      // on a Mac nothing comes up over the foot of the page
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { note in
            keyboard = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboard = nil }
        #endif
    }
}

extension EnvironmentValues {
    /// The height of the strips and the row of tabs, which lie over the foot of a tab's pages. Below nothing where the row
    /// stands lower than iOS's safe area.
    @Entry fileprivate var stripsRoom: CGFloat = 0
}

/// A page whose last rows scroll clear of the strips, and whose own buttons at the foot stand above them.
private struct AboveStrips: ViewModifier {
    @Environment(\.stripsRoom) private var room

    func body(content: Content) -> some View { content.safeAreaPadding(.bottom, max(0, room)) }
}

/// A page's own buttons at its foot. Beside a camera that looks through the foot of the screen they go down as far as the row
/// of tabs lets them, while what the page ends with stays above it.
private struct StandsLow: ViewModifier {
    @Environment(\.stripsRoom) private var room
    @Environment(\.tabRow) private var row

    func body(content: Content) -> some View {
        content.padding(room < 0 ? row?.beside ?? EdgeInsets() : EdgeInsets()).padding(.bottom, min(0, room))
    }
}

extension View {
    /// Opens a page for what's picked, as soon as something is: for what can't be a link itself,
    /// like a picture that opens large first.
    func opens<Picked: Equatable, Place: Hashable>(_ picked: Binding<Picked?>, _ place: @escaping (Picked) -> Place) -> some View {
        modifier(Opens(picked: picked, place: place))
    }

    /// What stands at the foot of a tab's page, above the strips and the row of tabs, and keeps the page's last rows above it.
    func footBar(@ViewBuilder _ bar: () -> some View) -> some View {
        safeAreaInset(edge: .bottom, spacing: 0) { bar().modifier(StandsLow()) }
    }

    /// The stack's keeper is given where one looks: a Mac looks into a stack that comes back with pages open before it has told them.
    func withRoutes(_ router: Router? = nil) -> some View {
        // The app's own background behind every page, whatever the page is made of. The routes hang on
        // that and not on the page: around a tab's first page, they had SwiftUI make whatever was open
        // over it anew when a folding iPhone was opened, and a film started over, a sheet lost its text.
        // A page's name is small, in the bar: which tab is open, the row at the foot says as well. How many things are picked
        // stands at the left, as it does on a page that was opened.
        modifier(AboveStrips()).navigationBarTitleDisplayMode(.inline).toolbarRole(.editor).barMakesWay()
            .background { RoutesHere(given: router) }
    }

    fileprivate func routes(_ router: Router?) -> some View {
        navigationDestination(for: Route.self) { route in
            RouteView(route: route)
            .opened(router)
        }
        // A title in the Library opens from Home's "Carry on" as well as from the Library itself,
        // and an album from the Library's Music shelf as well as from Music.
        .navigationDestination(for: LibTab.self) { LibraryListView(tab: $0).opened(router) }
        .navigationDestination(for: LibRef.self) { LibraryOneView(ref: $0).opened(router) }
        .navigationDestination(for: Album.self) { AlbumView(album: $0).opened(router) }
        .navigationDestination(for: FileAlbum.self) { PhotoAlbumView(album: $0).opened(router) }
        .navigationDestination(for: Pushed.self) { $0.page().opened(router) }
    }

    /// A page opened from another, on the app's own background, with its title in the bar: unless it's
    /// told, that's as big as the title of the page it was opened from.
    private func opened(_ router: Router?) -> some View {
        // Its name stands right beside Back, as it does where a page's bar has more in it: iOS would have it in the middle.
        modifier(AboveStrips()).background(Theme.bg.ignoresSafeArea()).navigationBarTitleDisplayMode(.inline).toolbarRole(.editor)
            .placesBack().barMakesWay()
            #if os(macOS)
            .modifier(MacTopBar(isOn: router?.hasTopBar == true))
            #endif
            // A Mac doesn't hand a page that was opened what its stack was told
            .environment(router)
    }
}

/// Where a tap leads from the pages of a stack, told behind its first one.
private struct RoutesHere: View {
    var given: Router?
    @Environment(Router.self) private var router: Router?

    var body: some View { Theme.bg.ignoresSafeArea().routes(given ?? router) }
}

/// The page a route leads to. The Mac opens some of them from its sidebar, with nothing under them.
struct RouteView: View {
    var route: Route

    var body: some View {
        switch route {
        case .folder(let path): BrowseView(path: path)
        case .locked(let path): LockedFolderView(path: path)
        case .item(let item): ItemView(item: item)
        case .versions(let item): VersionsView(item: item)
        case .search(let q): SearchView(start: q)
        case .asking(let search, let name): SearchView(asking: search, named: name)
        #if os(macOS)
        case .settings: MacSettingsLink()
        #else
        case .settings: SettingsView()
        #endif
        #if os(macOS)     // the Mac has no page for it
        case .photoBackup: MacSettingsLink()
        #else
        case .photoBackup: PhotoBackupView()
        #endif
        case .setting(let name): SettingPageView(name: name)
        case .options(let name): if let section = Options.section(name) { OptionsPage(section: section) }
        case .offline: OfflineView()
        case .page(let page): PageView(page: page)
        case .reviewGroup(let folder): ReviewScreen(group: folder)
        case .ask(let folder, let question): AskView(folder: folder, question: question)
        case .pdfPages(let items): PdfPagesView(items: items)
        case .pdfForm(let item): PdfFormView(item: item)
        case .rename(let items): RenameView(items: items)
        case .person(let id, let name, let face): PersonView(id: id, name: name, face: face)
        case .place(let pin): MapView(from: pin)
        // Some of the web app's pages that are pages here as well, whatever leads to them
        case .web("settings/move", _): MoveInView()
        case .web("check", _): CheckView()
        case .web("settings/reset", _): RecoveryEmailView()
        case .web("settings/phones", _): AddPhoneView()
        case .web("settings/ai", _): SmartFeaturesView()
        case .web("settings/drives", _): IndexedVolumesView()
        case .web("settings/cloud", _): CloudDrivesView()
        case .web("settings/offsite", _): OffsiteBackupView()
        case .web("settings/offfiles", _): OffsiteFilesView()
        case .web("settings/cfgfile", _): SettingsFileView()
        case .web("recycle", _): RecycleBinView()
        case .web(let route, let title): WebPageView(route: route, title: title)
        }
    }
}
