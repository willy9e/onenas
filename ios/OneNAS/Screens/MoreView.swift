import SwiftUI

/// The pages that don't have a tab of their own.
enum Page: String, Hashable, CaseIterable {
    case review, library, albums, offline, trash, tasks, status, activity, settings

    var title: String {
        switch self {
        case .review: "Review"
        case .library: "Library"
        case .albums: "Albums"
        case .offline: "On this iPhone"
        case .trash: "Trash"
        case .tasks: "Tasks"
        case .status: "Status"
        case .activity: "Activity"
        case .settings: "Settings"
        }
    }

    var icon: String {
        switch self {
        case .review: "tray.full"
        case .library: "books.vertical"
        case .albums: "rectangle.stack"
        case .offline: "arrow.down.circle"
        case .trash: "trash"
        case .tasks: "gearshape.2"
        case .status: "waveform.path.ecg"
        case .activity: "clock.arrow.circlepath"
        case .settings: "gearshape"
        }
    }

    var route: Route {
        switch self {
        case .offline: .offline
        case .settings: .settings
        default: .page(self)
        }
    }
}

struct PageView: View {
    var page: Page

    var body: some View {
        switch page {
        case .review: ReviewScreen()
        case .library: LibraryView()
        case .albums: PhotoAlbumsView()
        case .trash: TrashView()
        case .tasks: TasksView()
        case .status: StatusView()
        case .activity: ActivityView()
        case .offline: OfflineView()
        case .settings: SettingsView()
        }
    }
}

/// The links to those pages, as rows for Home.
struct PageLinks: View {
    var review = 0

    var body: some View {
        ForEach(Page.allCases, id: \.self) { page in
            NavigationLink(value: page.route) {
                Label(page.title, systemImage: page.icon)
                    .badge(page == .review ? review : page == .offline ? Offline.shared.items.count : 0)
            }
        }
    }
}

/// A list that changes things on the NAS: shows what went wrong in an alert.
struct Problem: ViewModifier {
    @Binding var text: String?

    func body(content: Content) -> some View {
        content.alert("That didn't work", isPresented: Binding(get: { text != nil }, set: { if !$0 { text = nil } })) {
            Button("OK") {}
        } message: {
            Text(text ?? "")
        }
    }
}

extension View {
    func problem(_ text: Binding<String?>) -> some View { modifier(Problem(text: text)) }
}

/// What's been done on the NAS lately, and by whom.
struct ActivityView: View {
    @Environment(Session.self) private var session
    @State private var activity: Loaded<Activity> = .waiting

    var body: some View {
        LoadedView(state: activity, retry: load) { a in
            List(a.rows) { row in
                VStack(alignment: .leading, spacing: 3) {
                    Text(row.detail)
                    Text([row.at?.formatted(date: .abbreviated, time: .shortened), row.who?.isEmpty == false ? row.who : nil]
                        .compactMap { $0 }.joined(separator: " · "))
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Activity")
        .task { await load() }
    }

    private func load() async {
        await session.load($activity) { try await $0.activity() }
    }
}
