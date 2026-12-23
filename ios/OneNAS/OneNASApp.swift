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

/// The signed-in app: its tabs.
struct MainView: View {
    var body: some View {
        TabView {
            Tab("Home", systemImage: "house") {
                NavigationStack { HomeView().withRoutes() }.withMiniPlayer()
            }
            Tab("Photos", systemImage: "photo.on.rectangle") {
                NavigationStack { PhotosView().withRoutes() }.withMiniPlayer()
            }
            Tab("Music", systemImage: "music.note") {
                NavigationStack { MusicView().withRoutes() }.withMiniPlayer()
            }
            Tab("Browse", systemImage: "folder") {
                NavigationStack { BrowseView(path: "").withRoutes() }.withMiniPlayer()
            }
            Tab("Search", systemImage: "magnifyingglass", role: .search) {
                NavigationStack { SearchView().withRoutes() }.withMiniPlayer()
            }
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
        navigationDestination(for: Route.self) { route in
            switch route {
            case .folder(let path): BrowseView(path: path)
            case .item(let item): ItemView(item: item)
            case .search(let q): SearchView(start: q)
            case .settings: SettingsView()
            case .offline: OfflineView()
            case .page(let page): PageView(page: page)
            }
        }
    }
}
