import SwiftUI

/// The signed-in app: the sidebar, and beside it the open page with its own way further in.
struct MainView: View {
    @Environment(Session.self) private var session
    @State private var open = SidePlace.home
    @State private var columns = NavigationSplitViewVisibility.automatic
    /// Each page's own way further in, kept while another is open.
    @State private var routers = Routers()
    /// What the iPhone's row of tabs tells a page. Here it's only how wide the page is.
    @State private var row = TabRowState()
    @State private var menu = SideMenu()
    @State private var spot = ViewSpot()
    /// Another page than Home has been open since the app came in: something may be picked or typed there.
    @State private var hasLeftHome = false
    /// The two things the account's menu puts up here.
    @State private var showsAppearance = false
    @State private var signingOut = SigningOut()
    @AccountOption("menu.saved") private var savedGo: MenuView.SavedGo
    /// What was open before Settings was: Back leads there.
    @State private var before = SidePlace.home

    private var split: some View {
        NavigationSplitView(columnVisibility: $columns) {
            MacSidebar(open: open, go: go, menu: menu)
                .navigationSplitViewColumnWidth(min: MacWeb.side, ideal: MacWeb.side, max: 300)
        } detail: {
            detail
                // The web app's bar is the page's own color, with no line under it
                .toolbarBackground(.hidden, for: .windowToolbar)
                // Under the account's button, which is where both were asked for
                .overlay(alignment: .topTrailing) {
                    Color.clear.frame(width: 1, height: 1).padding(.trailing, 24).allowsHitTesting(false)
                        .popover(isPresented: $showsAppearance, arrowEdge: .bottom) { AppearanceView().frame(width: 420, height: 520) }
                }
                .modifier(AsksToSignOut(signingOut: signingOut))
                .id(open.key)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { measured($0) }
        }
    }

    private var isInSettings: Bool { open == .page(.settings) }

    @ViewBuilder private var detail: some View {
        if isInSettings {
            // Its list stays beside the pages opened in it, which have their own way further in
            MacSettingsPage(routers: routers)
        } else {
            TabPages(router: pages(of: open)) {
                // Home puts its own beside what's added there
                root.modifier(MacTopBar(isOn: open != .home))
            }
        }
    }

    /// A page's stack. The pages opened in it carry the search field and the account's button too.
    private func pages(of place: SidePlace) -> Router {
        let pages = routers[place.key]
        pages.hasTopBar = true
        return pages
    }

    /// The pages of what's open: in Settings, those of the part that's chosen there.
    private var openPages: Router { routers[isInSettings ? MacSettingsPlace.shared.spot.key : open.key] }

    private var back: MacAction? {
        let pages = openPages
        if !pages.path.isEmpty { return MacAction { pages.back(to: pages.path.count - 1) } }
        return isInSettings ? MacAction { go(before) } : nil
    }

    var body: some View {
        @Bindable var session = session
        // The strips stand under the whole window: a Mac's sidebar and pages are views of their own, which cover what's
        // laid over them
        VStack(spacing: 0) {
            split
                .overlay(alignment: .bottom) { MacUploadCard() }
                // So the last rows of a page scroll clear of the card
                .contentMargins(.bottom, MacUploadCard.isShown ? 110 : nil, for: .scrollContent)
            Strips(foot: .infinity, takes: .constant(0))
                .environment(openPages)
        }
        .background(Theme.bg.ignoresSafeArea())
        .onChange(of: columns, initial: true) { MacUploadPlace.shared.isSidebarShown = columns != .detailOnly }
        // What the menu bar can do from any page
        .focusedSceneValue(\.macBack, back)
        .focusedSceneValue(\.macSettings, MacAction { MacSettingsPlace.shared.ask() })
        .focusedSceneValue(\.macSearchNAS, MacAction { MacFind.shared.isWanted = true; open = .search; hasLeftHome = true })
        .focusedSceneValue(\.macPlaces, places)
        .focusedSceneValue(\.macPlayPause, MusicPlayer.shared.current == nil ? nil : MacAction { MusicPlayer.shared.toggle() })
        .focusedSceneValue(\.macNext, MusicPlayer.shared.hasNext ? MacAction { MusicPlayer.shared.next() } : nil)
        .focusedSceneValue(\.macPrevious, MusicPlayer.shared.current == nil ? nil : MacAction { MusicPlayer.shared.previous() })
        .environment(row)
        // A Mac has no size classes of its own, and pages that ask have a whole window's room
        .environment(\.horizontalSizeClass, .regular)
        .environment(\.verticalSizeClass, .regular)
        .background { ViewFinder(spot: spot).accessibilityHidden(true) }
        .problem($session.optionTrouble)
        .problem(Bindable(MacDrop.shared).problem)
        .problem($menu.problem)
        .said($menu.said)
        .task { await MenuCounts.shared.follow(session, tabs: [.review, .due]) }
        .task(id: savedGo == .hide) { await menu.load(session) }
        // Asked for from the menu bar, a page or the sidebar
        .onChange(of: MacSettingsPlace.shared.asks, initial: true) {
            if MacSettingsPlace.shared.take() { showSettings() }
        }
        .onChange(of: MacTop.shared.asked) { _, ask in
            guard let ask else { return }
            MacTop.shared.asked = nil
            answer(ask)
        }
        .onChange(of: session.fronts) {
            // What's asked of an owner without a name takes the place of all this: only where nobody has begun anything
            if !hasLeftHome, routers.areAtFirst, !spot.isBusy, session.atWork == 0 { session.askProfile() }
        }
        .onAppear {
            // An account kept to some folders has no Home, as on the web
            if open == .home, session.config?.me.isLimited == true { open = .page(.files) }
            #if DEBUG
            if let spot = TryOut.settings {
                MacSettingsPlace.shared.spot = spot
                go(.page(.settings))
            } else if let place = TryOut.place {
                go(place)
                if let folder = TryOut.folder { routers[open.key].push(.folder(folder)) }
                if TryOut.comesBack {
                    Task {
                        try? await Task.sleep(for: .seconds(1.5))
                        go(.home)
                        try? await Task.sleep(for: .seconds(1.5))
                        go(place)
                    }
                }
            }
            #endif
            // "Open the files kept on this Mac", with the NAS not answering: straight to them
            if session.takeOfflineStart() {
                go(.home)
                if !Offline.shared.items.isEmpty { routers["home"].push(.offline) }
            }
        }
    }

    /// What the top bar of a page asked for.
    private func answer(_ ask: MacTop.Ask) {
        switch ask {
        case .search(let words):
            if words.isEmpty { MacFind.shared.isWanted = true } else { MacFind.shared.words = words }
            routers["search"].back(to: 0)
            (open, hasLeftHome) = (.search, true)
        case .appearance: showsAppearance = true
        case .signOut: signingOut.ask { await SigningOut.look(session) }
        case .folder(let folder): show(folder)
        }
    }

    /// The sidebar's pages in its order, for Go and ⌘1 to ⌘9.
    private var places: [MacPlaceAction] {
        let rows = MacSidebar.parts(MenuPlan(session), session, added: menu.asked).flatMap(\.rows)
        var pages = rows.map { ($0.place, $0.title) }
        pages.insert((.search, "Search"), at: min(1, pages.count))
        return pages.map { place, title in MacPlaceAction(id: place.key, title: title, go: MacAction { go(place) }) }
    }

    private func show(_ folder: String) {
        let files = SidePlace.page(.files)
        if open != files { go(files) }
        Task {
            // The stack has to be on the screen first, and Browse has gone to where it starts
            try? await Task.sleep(for: .milliseconds(200))
            let pages = routers[files.key]
            pages.back(to: 0)
            pages.push(.folder(folder))
        }
    }

    private func showSettings() {
        go(.page(.settings))
        if let route = MacSettingsPlace.shared.further() {
            Task {
                // The stack has to be on the screen first
                try? await Task.sleep(for: .milliseconds(200))
                openPages.back(to: 0)
                openPages.push(route)
            }
        }
    }

    private func go(_ place: SidePlace) {
        // The open page, clicked once more, goes back to its first
        if place == open {
            let pages = openPages
            return pages.back(to: pages.wayBack)
        }
        if place == .page(.settings) { before = open }
        open = place
        if place != .home { hasLeftHome = true }
    }

    private func measured(_ width: CGFloat) {
        (Space.shared.isTight, Space.shared.isAcross, Space.shared.width, Space.shared.bar) = (true, true, width, width)
        row.place.bar = width
    }

    @ViewBuilder private var root: some View {
        switch open {
        case .home: HomeView()
        case .search: SearchView()
        case .page(.files): BrowseView(path: "", starts: true)
        case .page(let page): RouteView(route: page.route)
        case .addon(let route, let title): RouteView(route: .web(route: route, title: title))
        case .saved(let search): SearchView(asking: search.search, named: search.name)
        }
    }
}
