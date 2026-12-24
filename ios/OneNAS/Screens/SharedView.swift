import SwiftUI

/// Shared: the folders and albums the accounts on this NAS share with each other, as the web
/// app's Shared page. Every account has it, one kept to some folders too. Sharing a folder starts
/// in Files, from the folder's menu; stopping it is here.
struct SharedView: View {
    @Environment(Session.self) private var session
    @State private var page: Loaded<FilesExtra.SharedPage> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    @State private var said: Said?
    /// The shares being stopped, so none is asked for twice.
    @State private var stopping: Set<Int> = []

    var body: some View {
        LoadedView(state: page, retry: load) { shared in
            Upkeep.Scroll(most: 720) {
                Text(intro)
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 4)
                withYou(shared)
                byYou(shared.groups)
            }
            .refreshable { await load() }
        }
        .said($said)
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Shared")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        // The album's own page is Albums'
        .task { await load() }
    }

    /// The web's words for what the page is. How to reach someone without an account is for those
    /// the NAS lets make links: the owner and editors.
    private var intro: String {
        let words = "Folders and albums the accounts on this NAS share with each other. A shared folder shows in Files and search as if it were yours; a shared album shows here and in Albums."
        return session.canEdit ? words + " To send a link to someone without an account, use Share a link in the menu of a file or a folder." : words
    }

    // ---------------------------------------------------------------- the two lists

    /// What others share with this account: folders, then albums, each saying from whom.
    private func withYou(_ shared: FilesExtra.SharedPage) -> some View {
        TitledCard(title: "Shared with you") {
            if shared.folders.isEmpty && shared.albums.isEmpty {
                CardEmpty(icon: "tray", text: "Nothing shared with you yet.")
            } else {
                Upkeep.Lines {
                    ForEach(shared.folders) { folder in
                        NavigationLink(value: Route.folder(folder.path)) {
                            line(icon: "folder.fill", title: folder.path, detail: Self.from(folder.sharedBy))
                        }
                        .buttonStyle(.plain)
                    }
                    ForEach(shared.albums) { album in
                        NavigationLink(value: album) {
                            line(icon: "rectangle.stack.fill", title: album.name, detail: Self.from(album.sharedBy))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sharedWithYou")
    }

    /// What this account shares: each folder with whom, and a Stop for each of them.
    private func byYou(_ groups: [FilesExtra.SharedGroup]) -> some View {
        TitledCard(title: "You've shared") {
            if groups.isEmpty {
                CardEmpty(icon: "person.badge.plus", text: "You haven't shared a folder. Open one in Files and choose Share folder.")
            } else {
                Upkeep.Lines {
                    ForEach(groups) { group in
                        VStack(alignment: .leading, spacing: 2) {
                            NavigationLink(value: Route.folder(group.path)) {
                                line(icon: "folder.fill", title: group.path, detail: "with \(group.names)")
                            }
                            .buttonStyle(.plain)
                            // One share for each account: as many buttons as fit side by side
                            Flow(spacing: 18, lineSpacing: 0) {
                                ForEach(group.shares) { share in
                                    Button { stop(share) } label: {
                                        Text("Stop (\(share.userName ?? "account"))")
                                            .font(.subheadline.weight(.medium))
                                            .foregroundStyle(Theme.shared.accent)
                                            .lineLimit(1, large: nil)
                                            .multilineTextAlignment(.leading)
                                            .frame(minHeight: 44)
                                            .contentShape(Rectangle())
                                    }
                                    .buttonStyle(.plain)
                                    .opacity(stopping.contains(share.id) ? 0.45 : 1)
                                    .disabled(stopping.contains(share.id))
                                    .accessibilityLabel("Stop sharing \(group.path) with \(share.userName ?? "this account")")
                                    .accessibilityIdentifier("sharedStop")
                                }
                            }
                            .padding(.leading, 48)
                        }
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sharedByYou")
    }

    /// A row that leads somewhere: a folder or an album, and who it's from or with.
    private func line(icon: String, title: String, detail: String) -> some View {
        HStack(spacing: 12) {
            IconTile(icon: icon, size: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(Theme.ink).lineLimit(2, large: nil).truncationMode(.middle).multilineTextAlignment(.leading)
                if !detail.isEmpty {
                    Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(2, large: nil).multilineTextAlignment(.leading)
                }
            }
            Spacer(minLength: 8)
            Chevron()
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    /// "from Anna", or nothing when the NAS doesn't say.
    nonisolated static func from(_ who: String?) -> String {
        guard let who, !who.isEmpty else { return "" }
        return "from \(who)"
    }

    // ---------------------------------------------------------------- asking the NAS

    /// The web asks nothing before it stops a share: it's put back from the folder's menu.
    private func stop(_ share: FilesExtra.SharedOut) {
        guard stopping.insert(share.id).inserted else { return }
        Task {
            let failed = await session.attempt { try await $0.stopSharingFolder(share.id) }
            problem = failed
            if failed == nil { said = Said("Stopped sharing") }
            await load()
            // One that was stopped stays dimmed for as long as it's still listed
            if failed != nil { stopping.remove(share.id) }
        }
    }

    private func load() async {
        await session.load($page, round: $round) { try await $0.sharedPage() }
    }
}
