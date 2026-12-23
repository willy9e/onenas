import SwiftUI

/// The first screen: where is your OneNAS? Sign-in follows once one answers.
struct ConnectView: View {
    @AppStorage("server") private var saved = ""
    @State private var address = ""
    @State private var checking = false
    @State private var found: Found?
    @State private var problem: String?
    @FocusState private var typing: Bool

    struct Found: Equatable {
        var url: URL
        var version: String
        var needsPassword: Bool
        var accounts: Bool
    }

    var body: some View {
        NavigationStack {
            Form {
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

                if let found {
                    Section {
                        Label {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Found OneNAS \(found.version)")
                                Text(found.url.absoluteString).font(.footnote).foregroundStyle(.secondary)
                            }
                        } icon: {
                            Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                        }
                        .accessibilityIdentifier("found")
                        if found.needsPassword {
                            Text("This OneNAS is new. Open it in a browser to create its password first.")
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                    }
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
        .onAppear { if address.isEmpty { address = saved } }
    }

    private func check() async {
        typing = false
        found = nil
        problem = nil
        guard let url = OneNASClient.address(from: address) else {
            problem = "That doesn't look like an address. Try something like 192.168.1.10:8484"
            return
        }
        checking = true
        defer { checking = false }
        let client = OneNASClient(base: url)
        do {
            let health = try await client.health()
            let state = try await client.authState()
            found = Found(url: url, version: health.version, needsPassword: state.needsPassword, accounts: state.accounts ?? false)
            saved = url.absoluteString
        } catch {
            problem = error.localizedDescription
        }
    }
}

#Preview {
    ConnectView()
}
