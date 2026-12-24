import SwiftUI

@main
struct OneNASApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @Environment(\.scenePhase) private var scenePhase
    @State private var session = Session()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .themed()
                .task { await session.start() }
                .onChange(of: scenePhase) { _, now in
                    if now == .active { PhotoBackup.shared.run(); FilesApp.refresh() }
                    if now == .background { PhotoBackup.scheduleNudge() }
                }
        }
    }
}

struct RootView: View {
    @Environment(Session.self) private var session

    var body: some View {
        switch session.phase {
        case .starting:
            if session.client == nil { ProgressView() } else { ReachView(trying: true) }
        case .unreachable: ReachView(trying: false)
        case .connect: ConnectView()
        case .signIn: SignInView()
        case .signedIn: MainView()
        }
    }
}

/// The signed-in app: Home, the sections chosen as tabs in Settings, and Search.
struct MainView: View {
    @Environment(Session.self) private var session
    @State private var prefs = Prefs.shared
    @State private var tab = Prefs.shared.opensOn

    /// The chosen sections, less any this account doesn't get.
    private var tabs: [Page] { prefs.tabs.filter { $0.isOpen(to: session.config?.me) } }

    var body: some View {
        TabView(selection: $tab) {
            Tab("Home", systemImage: "house", value: "home") {
                NavigationStack { HomeView().withRoutes() }.withMiniPlayer()
            }
            ForEach(tabs) { page in
                Tab(page.title, systemImage: page.icon, value: page.rawValue) {
                    NavigationStack { PageView(page: page).withRoutes() }.withMiniPlayer()
                }
            }
            Tab("Search", systemImage: "magnifyingglass", value: "search", role: .search) {
                NavigationStack { SearchView().withRoutes() }.withMiniPlayer()
            }
        }
        .onChange(of: tabs, initial: true) {
            // The tab that was open, or the one to open on, may not be in the bar (any more).
            if tab != "home", tab != "search", !tabs.contains(where: { $0.rawValue == tab }) { tab = "home" }
        }
    }
}

/// Where a tap can lead from any list.
enum Route: Hashable {
    case folder(String)
    case item(Item)
    case search(SearchQuery)
    case settings
    case offline
    case page(Page)
}

extension View {
    /// The playing song's strip, above the tab bar.
    func withMiniPlayer() -> some View {
        safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                UploadBar()
                MiniPlayer()
            }
        }
    }

    func withRoutes() -> some View {
        // The app's own background behind every page, whatever the page is made of
        background(Theme.bg.ignoresSafeArea())
        .navigationDestination(for: Route.self) { route in
            Group {
                switch route {
                case .folder(let path): BrowseView(path: path)
                case .item(let item): ItemView(item: item)
                case .search(let q): SearchView(start: q)
                case .settings: SettingsView()
                case .offline: OfflineView()
                case .page(let page): PageView(page: page)
                }
            }
            .background(Theme.bg.ignoresSafeArea())
        }
        // A title in the Library opens from Home's "Carry on" as well as from the Library itself,
        // and an album from the Library's Music shelf as well as from Music.
        .navigationDestination(for: LibTab.self) { LibraryListView(tab: $0).background(Theme.bg.ignoresSafeArea()) }
        .navigationDestination(for: LibRef.self) { LibraryOneView(ref: $0).background(Theme.bg.ignoresSafeArea()) }
        .navigationDestination(for: Album.self) { AlbumView(album: $0).background(Theme.bg.ignoresSafeArea()) }
    }
}
