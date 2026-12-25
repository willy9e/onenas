import SwiftUI

@main
struct OneNASApp: App {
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
                        // An option changed in a browser meanwhile (the currency, what's done with
                        // sensitive photos, which pages this account gets) holds here too. And after
                        // a while what's on the screen is last night's.
                        let isOld = Date.now.timeIntervalSince(leftAt) > 300
                        Task {
                            await session.refreshConfig()
                            if isOld { session.lookAfresh() }
                        }
                    }
                    if now == .background {
                        leftAt = .now
                        PhotoBackup.shared.putAway()
                    }
                }
        }
    }
}

struct RootView: View {
    @Environment(Session.self) private var session

    var body: some View {
        switch session.phase {
        case .starting where session.client == nil:
            // The moment before anything is known, on the app's own background: the system's would flash
            ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity).background(Theme.bg.ignoresSafeArea())
        case .starting, .unreachable:
            // One screen for looking and for giving up, so a sheet or a question opened on it stays
            // open when the looking ends, and its card changes where it stands
            ReachView(trying: session.phase == .starting)
        case .connect: ConnectView()
        case .signIn: SignInView()
        case .signedIn: MainView()
        }
    }
}

/// The signed-in app: Home, the sections chosen as tabs in Settings, and Search.
struct MainView: View {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var scenePhase
    @State private var prefs = Prefs.shared
    @State private var tab = Prefs.shared.opensOn
    /// Home's own pages: the app can open a step in, on the files kept on this iPhone.
    @State private var home = Router()

    /// The chosen sections, less any this account doesn't get.
    private var tabs: [Page] { prefs.tabs.filter { $0.isOffered(by: session.config) } }

    var body: some View {
        @Bindable var session = session
        TabView(selection: $tab) {
            Tab("Home", systemImage: "house", value: "home") {
                TabPages(router: home) { HomeView() }
            }
            ForEach(tabs) { page in
                Tab(page.title, systemImage: page.icon, value: page.rawValue) {
                    TabPages { PageView(page: page) }
                }
                .badge(MenuCounts.shared.count(page, in: session))
            }
            Tab("Search", systemImage: "magnifyingglass", value: "search", role: .search) {
                TabPages { SearchView() }
            }
        }
        .problem($session.optionTrouble)
        .task(id: scenePhase == .active ? tabs : []) { await MenuCounts.shared.follow(session, tabs: scenePhase == .active ? tabs : []) }
        .onChange(of: tabs, initial: true) {
            // The tab that was open, or the one to open on, may not be in the bar (any more).
            if tab != "home", tab != "search", !tabs.contains(where: { $0.rawValue == tab }) { tab = "home" }
        }
        .onAppear {
            // "Open the files kept on this iPhone", with the NAS not answering: straight to them,
            // whatever tab the app usually opens on. Back from there is Home, which can try again.
            if session.takeOfflineStart() {
                tab = "home"
                if !Offline.shared.items.isEmpty { home.push(.offline) }
            }
        }
    }
}

/// One tab's stack of pages. Most things lead on with a NavigationLink; a tile that can't be one
/// (a List draws each as a row with an arrow, and gives the whole row's tap to it) pushes here.
@MainActor @Observable
final class Router {
    var path = NavigationPath() {
        // What was gone back from isn't on the way any more
        didSet { folders = folders.filter { $0.key <= path.count } }
    }
    /// The folders among the open pages, by how many pages lie under each.
    @ObservationIgnored var folders: [Int: String] = [:]

    func push(_ route: Route) { path.append(route) }
    /// To a page that isn't one of the routes: a title in the Library.
    func push<Place: Hashable>(_ place: Place) { path.append(place) }

    /// To a folder on the way to this one: back to its page when that's among those open, as Back
    /// would get there, else on to a new one.
    func go(to folder: String) {
        if let depth = folders.filter({ $0.key < path.count && $0.value == folder }).keys.max() {
            path.removeLast(path.count - depth)
        } else {
            push(.folder(folder))
        }
    }
}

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

    var body: some View { NavigationLink(value: Pushed(page)) { label } }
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

/// A tab: its own stack of pages with the app's routes, and the player's strip above the tab bar.
struct TabPages<Root: View>: View {
    @State private var own = Router()
    /// The stack's keeper, when something outside the tab pushes onto it.
    var router: Router?
    @ViewBuilder var root: Root
    /// How high the strips stand right now.
    @State private var strips: CGFloat = 0
    /// Where the screen ends, under the bars and the keyboard.
    @State private var foot: CGFloat = 0

    var body: some View {
        @Bindable var pages = router ?? own
        NavigationStack(path: $pages.path) { root.withRoutes() }
            .environment(pages)
            // Over the pages, and each page leaves them room at its foot itself: a stack doesn't pass
            // on to its pages what's inset around it, and the last rows stayed under the strips.
            .environment(\.stripsRoom, strips)
            .overlay(alignment: .bottom) {
                Strips(foot: foot).onGeometryChange(for: CGFloat.self) { $0.size.height } action: { strips = $0 }
            }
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

/// The strips above the tab bar: that the NAS isn't answering, what's being sent, what's being kept on
/// this iPhone, and the song that's playing. They make way for the keyboard: riding on it, they'd take
/// the few rows there are to see while typing.
struct Strips: View {
    /// Where the screen ends, whatever stands at its foot.
    var foot: CGFloat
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
        let typing = Self.isTyping(keyboard: keyboard, foot: foot)
        VStack(spacing: 0) {
            BehindBar()
            UploadBar()
            FilesExtra.BulkKeepBar()
            MiniPlayer()
        }
        // Folded away rather than taken out: the open player's sheet hangs on its strip
        .frame(height: typing ? 0 : nil)
        .opacity(typing ? 0 : 1)
        .allowsHitTesting(!typing)
        .accessibilityHidden(typing)
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { note in
            keyboard = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboard = nil }
    }
}

extension EnvironmentValues {
    /// The height of the strips that lie over the foot of a tab's pages.
    @Entry fileprivate var stripsRoom: CGFloat = 0
}

/// A page whose last rows scroll clear of the strips, and whose own buttons at the foot stand above them.
private struct AboveStrips: ViewModifier {
    @Environment(\.stripsRoom) private var room

    func body(content: Content) -> some View { content.safeAreaPadding(.bottom, room) }
}

extension View {
    /// Opens a page for what's picked, as soon as something is: for what can't be a link itself,
    /// like a picture that opens large first.
    func opens<Picked: Equatable, Place: Hashable>(_ picked: Binding<Picked?>, _ place: @escaping (Picked) -> Place) -> some View {
        modifier(Opens(picked: picked, place: place))
    }

    func withRoutes() -> some View {
        // The app's own background behind every page, whatever the page is made of. The routes hang on
        // that and not on the page: around a tab's first page, they had SwiftUI make whatever was open
        // over it anew when a folding iPhone was opened, and a film started over, a sheet lost its text.
        modifier(AboveStrips()).background { Theme.bg.ignoresSafeArea().routes() }
    }

    private func routes() -> some View {
        navigationDestination(for: Route.self) { route in
            Group {
                switch route {
                case .folder(let path): BrowseView(path: path)
                case .locked(let path): LockedFolderView(path: path)
                case .item(let item): ItemView(item: item)
                case .versions(let item): VersionsView(item: item)
                case .search(let q): SearchView(start: q)
                case .asking(let search, let name): SearchView(asking: search, named: name)
                case .settings: SettingsView()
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
                case .web(let route, let title): WebPageView(route: route, title: title)
                }
            }
            .opened()
        }
        // A title in the Library opens from Home's "Carry on" as well as from the Library itself,
        // and an album from the Library's Music shelf as well as from Music.
        .navigationDestination(for: LibTab.self) { LibraryListView(tab: $0).opened() }
        .navigationDestination(for: LibRef.self) { LibraryOneView(ref: $0).opened() }
        .navigationDestination(for: Album.self) { AlbumView(album: $0).opened() }
        .navigationDestination(for: FileAlbum.self) { PhotoAlbumView(album: $0).opened() }
        .navigationDestination(for: Pushed.self) { $0.page().opened() }
    }

    /// A page opened from another, on the app's own background, with its title in the bar: unless it's
    /// told, that's as big as the title of the page it was opened from.
    private func opened() -> some View {
        modifier(AboveStrips()).background(Theme.bg.ignoresSafeArea()).navigationBarTitleDisplayMode(.inline)
    }
}
