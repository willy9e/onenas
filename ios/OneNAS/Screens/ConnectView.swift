import SwiftUI

/// The first screen: where is your OneNAS?
struct ConnectView: View {
    @Environment(Session.self) private var session
    @State private var address = ""
    @State private var checking = false
    @State private var problem: String?
    @FocusState private var typing: Bool

    var body: some View {
        Door {
            VStack(alignment: .leading, spacing: 16) {
                DoorField(label: "Your OneNAS's address",
                          hint: "The address you open OneNAS at in a browser, at home or over Tailscale.",
                          focused: typing, focus: { typing = true }) {
                    TextField("Address", text: $address, prompt: .standIn("192.168.1.10:8484"))
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.go)
                        .focused($typing)
                        .onSubmit { Task { await check() } }
                        .accessibilityIdentifier("address")
                }
                if let problem {
                    DoorNote(icon: "exclamationmark.triangle.fill", text: problem)
                        .accessibilityIdentifier("problem")
                }
                DoorButton(title: "Connect", busy: checking) { Task { await check() } }
                    .disabled(checking || address.trimmingCharacters(in: .whitespaces).isEmpty)
                    .accessibilityIdentifier("connect")
            }
            .card(padding: 20)
        }
        // The card grows by a line when there's a problem to tell: the page makes room, not a jump.
        .animation(.snappy(duration: 0.25), value: problem)
        .onAppear { if address.isEmpty { address = session.address } }
    }

    private func check() async {
        typing = false
        problem = nil
        checking = true
        defer { checking = false }
        do {
            try await session.connect(to: address)
        } catch {
            problem = error.localizedDescription
        }
    }
}
