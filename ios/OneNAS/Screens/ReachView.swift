import SwiftUI

/// Shown at launch while the app looks for the NAS, and when the NAS doesn't answer: what can be
/// done instead of waiting.
struct ReachView: View {
    @Environment(Session.self) private var session
    var trying: Bool
    @State private var readdressing = false
    @State private var asking = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    if trying {
                        HStack(spacing: 12) {
                            ProgressView()
                            Text("Looking for your OneNAS at \(session.shortAddress)…")
                        }
                    } else {
                        Label("Your OneNAS at \(session.shortAddress) isn't answering.", systemImage: "wifi.exclamationmark")
                    }
                } footer: {
                    if !trying {
                        Text("It may be off, or this iPhone may be away from home without Tailscale, or the NAS's address may have changed.")
                    }
                }
                .accessibilityIdentifier("reach")

                Section {
                    if !trying {
                        Button("Try again", systemImage: "arrow.clockwise") { Task { await session.check() } }
                    }
                    Button("Change the address", systemImage: "pencil") { readdressing = true }
                    Button(Offline.shared.items.isEmpty ? "Open the app anyway" : "Open the files kept on this iPhone",
                           systemImage: "arrow.down.circle") { session.carryOn() }
                    Button("Sign out", systemImage: "rectangle.portrait.and.arrow.right", role: .destructive) { asking = true }
                }
            }
            .navigationTitle("OneNAS")
        }
        .sheet(isPresented: $readdressing) { AddressEditor() }
        .confirmationDialog("Sign out of OneNAS on this iPhone?", isPresented: $asking, titleVisibility: .visible) {
            Button("Sign out", role: .destructive) { Task { await session.signOut() } }
        }
    }
}

/// Type a new address for the NAS. The same NAS at a new address keeps you signed in.
struct AddressEditor: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @State private var checking = false
    @State private var problem: String?
    @State private var work: Task<Void, Never>?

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
                        .onSubmit { save() }
                        .accessibilityIdentifier("newAddress")
                } header: {
                    Text("Your OneNAS's address")
                } footer: {
                    Text("If it's the same OneNAS at a new address you stay signed in. A different OneNAS asks for its password. Files kept on this iPhone are listed per address.")
                }
                if let problem {
                    Section {
                        Label(problem, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle("NAS address")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { work?.cancel(); dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if checking { ProgressView() } else {
                        Button("Save") { save() }
                            .disabled(address.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
        .onAppear { if address.isEmpty { address = session.shortAddress } }
    }

    private func save() {
        guard !checking else { return }
        problem = nil
        checking = true
        work = Task {
            defer { checking = false }
            do {
                try await session.changeAddress(to: address)
                dismiss()
            } catch is CancellationError {
            } catch {
                if !Task.isCancelled { problem = error.localizedDescription }
            }
        }
    }
}
