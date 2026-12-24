import SwiftUI

/// On Home of a new OneNAS, for its owner: the web app's first steps, which it opens by itself until
/// they're done, the way to bring everything over from another NAS, and the way to do without the
/// steps. Nothing at all once they're done.
struct SetUpCard: View {
    @Environment(Session.self) private var session
    @State private var leaving = false
    @State private var problem: String?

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
                    AskingButton(question: "Leave out the set-up steps?", detail: "Everything in them is in Settings too.", yes: "Leave them out", action: leave) {
                        Text("Not now").font(.subheadline.weight(.medium)).foregroundStyle(Theme.shared.accent)
                            .frame(minHeight: 44).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(leaving)
                    .accessibilityIdentifier("setUpNotNow")
                }
            }
            .problem($problem)
            .accessibilityIdentifier("setUpCard")
            // Come back to from the steps, it asks whether they're done
            .onAppear { Task { await session.refreshConfig() } }
        }
    }

    /// Counts the steps as done, as the web's "Not now" does, and asks the NAS again who's here and how
    /// far it is, which takes the card away.
    private func leave() {
        leaving = true
        Task {
            problem = await session.attempt { try await $0.finishSetUp() }
            await session.refreshConfig()
            leaving = false
        }
    }

    nonisolated static func isNew(_ config: ServerConfig?) -> Bool { config?.setupDone == false && config?.me.owner == true }
}
