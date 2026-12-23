import SwiftUI

/// What's coming up, what's new, and how the NAS is doing.
struct HomeView: View {
    @Environment(Session.self) private var session
    @State private var home: Loaded<Home> = .waiting
    @State private var adding: Adding?

    struct Home {
        var due: [Due]
        var recent: [Item]
        var sidebar: Sidebar?
        var review: Int
    }

    var body: some View {
        LoadedView(state: home, retry: load) { home in
            List {
                if !home.due.isEmpty {
                    Section("Coming up") {
                        ForEach(home.due.prefix(6), id: \.self) { due in
                            if let id = due.id {
                                NavigationLink(value: Route.item(Item(id: id, path: due.path, name: due.name, ext: due.ext, kind: due.kind, title: due.title))) { DueRow(due: due) }
                            } else {
                                DueRow(due: due)
                            }
                        }
                    }
                }

                if home.review > 0 {
                    Section {
                        Label {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(home.review == 1 ? "1 file is waiting for you in Review" : "\(home.review) files are waiting for you in Review")
                                Text("Open OneNAS in a browser to file them.").font(.footnote).foregroundStyle(.secondary)
                            }
                        } icon: {
                            Image(systemName: "tray.full")
                        }
                    }
                }

                if !Offline.shared.items.isEmpty {
                    Section {
                        NavigationLink(value: Route.offline) {
                            Label("On this iPhone", systemImage: "arrow.down.circle")
                                .badge(Offline.shared.items.count)
                        }
                    }
                }

                Section("New on your NAS") {
                    if home.recent.isEmpty {
                        Text("Nothing yet.").foregroundStyle(.secondary)
                    }
                    ForEach(home.recent) { item in
                        NavigationLink(value: Route.item(item)) { ItemRow(item: item, showsFolder: true) }
                    }
                }

                if let side = home.sidebar {
                    Section("Your NAS") {
                        if let disk = side.disk, disk.total > 0 {
                            VStack(alignment: .leading, spacing: 6) {
                                ProgressView(value: Double(disk.used), total: Double(disk.total))
                                    .tint(Double(disk.used) / Double(disk.total) > 0.9 ? .red : .accentColor)
                                Text("\(Words.size(disk.used) ?? "") used of \(Words.size(disk.total) ?? "")")
                                    .font(.footnote).foregroundStyle(.secondary)
                            }
                            .padding(.vertical, 2)
                            .accessibilityElement(children: .combine)
                        }
                        Label(side.backup.label, systemImage: side.backup.state == "ok" ? "checkmark.shield" : "shield.slash")
                            .foregroundStyle(side.backup.state == "ok" ? Color.primary : Color.secondary)
                        LabeledContent("OneNAS", value: side.version)
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Home")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Section("Add to \(session.config?.inbox ?? "your NAS")") { AddMenu(adding: $adding) }
                } label: {
                    Label("Add", systemImage: "plus")
                }
            }
            ToolbarItem(placement: .topBarTrailing) { AccountMenu() }
        }
        .addSheets($adding, folder: nil)
        .task { await load() }
    }

    private func load() async {
        await session.load($home) { c in
            async let due = c.deadlines(days: 60, past: 0)
            async let recent = c.recent(limit: 12)
            async let side = try? c.sidebar()
            async let groups = try? c.suggestionGroups()
            return try await Home(due: due, recent: recent, sidebar: side, review: groups?.total ?? 0)
        }
        if let c = session.client { await Offline.shared.refresh(from: c) }
    }
}

struct DueRow: View {
    var due: Due

    var body: some View {
        HStack(spacing: 12) {
            VStack(spacing: 0) {
                Text(due.expires.formatted(.dateTime.month(.abbreviated))).font(.caption2.weight(.semibold)).textCase(.uppercase)
                Text(due.expires.formatted(.dateTime.day())).font(.title3.weight(.semibold))
            }
            .foregroundStyle(soon ? Color.red : Color.accentColor)
            .frame(width: 44, height: 44)
            .background((soon ? Color.red : Color.accentColor).opacity(0.12), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(due.title?.isEmpty == false ? due.title! : due.name).lineLimit(2)
                Text([due.label, when].joined(separator: " · ")).font(.footnote).foregroundStyle(soon ? Color.red : Color.secondary)
            }
        }
    }

    private var soon: Bool { due.daysLeft <= 7 }

    private var when: String {
        switch due.daysLeft {
        case ..<0: "\(-due.daysLeft) days ago"
        case 0: "today"
        case 1: "tomorrow"
        default: "in \(due.daysLeft) days"
        }
    }
}

/// Who's signed in, and the way out.
struct AccountMenu: View {
    @Environment(Session.self) private var session
    @State private var asking = false

    var body: some View {
        Menu {
            Section("\(session.config?.me.name ?? "Signed in") on \(session.host)") {
                NavigationLink(value: Route.settings) { Label("Settings", systemImage: "gearshape") }
                Button("Sign out", systemImage: "rectangle.portrait.and.arrow.right", role: .destructive) { asking = true }
            }
        } label: {
            Label("Account", systemImage: "person.crop.circle")
        }
        .confirmationDialog("Sign out of OneNAS on this iPhone?", isPresented: $asking, titleVisibility: .visible) {
            Button("Sign out", role: .destructive) { Task { await session.signOut() } }
        }
    }
}
