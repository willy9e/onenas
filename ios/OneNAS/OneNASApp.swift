import SwiftUI

@main
struct OneNASApp: App {
    @State private var session = Session()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .task { await session.start() }
        }
    }
}

struct RootView: View {
    @Environment(Session.self) private var session

    var body: some View {
        switch session.phase {
        case .starting: ProgressView()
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
                NavigationStack { HomeView().withRoutes() }
            }
            Tab("Browse", systemImage: "folder") {
                NavigationStack { BrowseView(path: "").withRoutes() }
            }
            Tab("Search", systemImage: "magnifyingglass", role: .search) {
                NavigationStack { SearchView().withRoutes() }
            }
        }
    }
}

/// Where a tap can lead from any list.
enum Route: Hashable {
    case folder(String)
    case item(Item)
    case search(SearchQuery)
}

extension View {
    func withRoutes() -> some View {
        navigationDestination(for: Route.self) { route in
            switch route {
            case .folder(let path): BrowseView(path: path)
            case .item(let item): ItemView(item: item)
            case .search(let q): SearchView(start: q)
            }
        }
    }
}
