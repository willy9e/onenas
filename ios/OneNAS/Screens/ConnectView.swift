import SwiftUI

/// The first screen: where is your OneNAS?
struct ConnectView: View {
    @Environment(Session.self) private var session
    @State private var address = ""
    @State private var checking = false
    @State private var problem: String?
    @FocusState private var typing: Bool

    var body: some View {
        NavigationStack {
            CardForm {
                Section {
                    TextField("192.168.1.10:8484", text: $address)
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.go)
                        .focused($typing)
                        .onSubmit { Task { await check() } }
                        .accessibilityIdentifier("address")
                } header: {
                    Text("Your OneNAS's address")
                } footer: {
                    Text("The address you open OneNAS at in a browser, at home or over Tailscale.")
                }

                Section {
                    Button {
                        Task { await check() }
                    } label: {
                        HStack {
                            Text("Connect")
                            Spacer()
                            if checking { ProgressView() }
                        }
                    }
                    .disabled(checking || address.trimmingCharacters(in: .whitespaces).isEmpty)
                    .accessibilityIdentifier("connect")
                }

                if let problem {
                    Section {
                        Label(problem, systemImage: "exclamationmark.triangle.fill")
                            .foregroundStyle(.red)
                            .accessibilityIdentifier("problem")
                    }
                }
            }
            .navigationTitle("OneNAS")
        }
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
