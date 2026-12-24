import SwiftUI

/// On Home of a new OneNAS, for its owner: the web app's first steps, which it opens by itself until
/// they're done, and the way to bring everything over from another NAS. Nothing at all once they are.
struct SetUpCard: View {
    @Environment(Session.self) private var session

    var body: some View {
        if Self.isNew(session.config) {
            TitledCard(title: "Set up OneNAS") {
                Text("A few quick steps. You can change any of this later in Settings.")
                    .font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                Flow(spacing: 16) {
                    NavigationLink("Start", value: Route.web(route: "setup", title: "Set up OneNAS")).buttonStyle(.primary)
                    PageLink { MoveInView(isNew: true) } label: {
                        Text("Moving from another NAS?").font(.subheadline.weight(.medium)).foregroundStyle(Theme.shared.accent)
                            .frame(minHeight: 44).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            .accessibilityIdentifier("setUpCard")
            // Come back to from the steps, it asks whether they're done
            .onAppear { Task { await session.refreshConfig() } }
        }
    }

    nonisolated static func isNew(_ config: ServerConfig?) -> Bool { config?.setupDone == false && config?.me.owner == true }
}
