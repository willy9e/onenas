import SwiftUI

/// Every place in the app besides Home and Search. The sections can be tabs (Settings chooses
/// which); the rest are upkeep, reached from Settings.
enum Page: String, Hashable, CaseIterable, Identifiable, Sendable {
    case files, photos, library, music, review, due, albums, offline, trash, tasks, status, activity, settings

    var id: String { rawValue }

    /// What can be a tab, and is a shortcut on Home when it isn't.
    static let sections: [Page] = [.files, .photos, .library, .music, .review, .due, .albums, .offline]
    /// Looking after the NAS.
    static let upkeep: [Page] = [.status, .tasks, .activity, .trash]

    var canBeTab: Bool { Self.sections.contains(self) }

    /// Whether this account gets the page, by the web app's own rule for its menu: an account kept
    /// to some folders has its files, albums and the library; a viewer everything but Review, Trash
    /// and the upkeep; the upkeep is the owner's. The NAS refuses the rest whatever the app shows.
    /// Before the NAS has said who this is, nothing is held back.
    func isOpen(to me: Me?) -> Bool {
        guard let me, !me.owner else { return true }
        switch self {
        case .files, .library, .albums, .offline, .settings: return true
        case .photos, .music, .due: return !me.isLimited
        case .review, .trash: return me.canEdit
        case .tasks, .status, .activity: return false
        }
    }

    var title: String {
        switch self {
        case .files: "Files"
        case .photos: "Photos"
        case .library: "Library"
        case .music: "Music"
        case .review: "Review"
        case .due: "Coming up"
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
        case .files: "folder"
        case .photos: "photo.on.rectangle"
        case .library: "books.vertical"
        case .music: "music.note"
        case .review: "tray.full"
        case .due: "calendar"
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
        case .files: BrowseView(path: "")
        case .photos: PhotosView()
        case .library: LibraryView()
        case .music: MusicView()
        case .review: ReviewScreen()
        case .due: DueView()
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
            CardList {
                ForEach(a.rows) { row in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(row.detail)
                        Text([row.at?.formatted(date: .abbreviated, time: .shortened), row.who?.isEmpty == false ? row.who : nil]
                            .compactMap { $0 }.joined(separator: " · "))
                            .font(.footnote).foregroundStyle(.secondary)
                    }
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
