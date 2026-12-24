import SwiftUI

/// Shown at launch while the app looks for the NAS, and when the NAS doesn't answer: what can be
/// done instead of waiting.
struct ReachView: View {
    @Environment(Session.self) private var session
    var trying: Bool
    @State private var readdressing = false
    @State private var asking = false
    /// What signing out would lose.
    @State private var unsent: String?
    @Environment(\.verticalSizeClass) private var vertical
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Door {
            // Both are laid out and one shows, so the card is the same size looking as not: nothing
            // on the page moves when the looking gives up, or when "Try again" starts it over.
            ZStack {
                answer
                    .opacity(trying ? 0 : 1)
                    .disabled(trying)
                    .allowsHitTesting(!trying)
                    .accessibilityHidden(trying)
                if trying { looking }
            }
            .card(padding: 20)

            // One under another, or side by side on a phone held on its side, where it's height
            // that is short, unless the type is too large for that. The same buttons either way, so
            // turning doesn't close what one opened.
            let beside = vertical == .compact && !typeSize.isAccessibilitySize
            let choices = beside ? AnyLayout(HStackLayout(spacing: 0)) : AnyLayout(VStackLayout(spacing: 0))
            choices {
                Button("Change the address") { readdressing = true }
                Button(Offline.shared.items.isEmpty ? "Open the app anyway" : "Open the files kept on this iPhone") { session.carryOn() }
                Button("Sign out", role: .destructive) { asking = true }
                    // Asked from the button itself, so on a wide screen the question points at it.
                    .confirmationDialog("Sign out of OneNAS on this iPhone?", isPresented: $asking, titleVisibility: .visible) {
                        Button("Sign out", role: .destructive) { Task { await session.signOut() } }
                    } message: {
                        if let unsent { Text(unsent) }
                    }
                    .task { unsent = await FilesApp.unsent() }
            }
            .buttonStyle(.doorLink)
        }
        .sheet(isPresented: $readdressing) { AddressEditor() }
        // While it isn't answering, ask now and then: when the NAS is back the app goes in by
        // itself. Not from under the address sheet or the question, which going in would close.
        .task(id: trying) {
            guard !trying else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(10))
                if Task.isCancelled { return }
                if !readdressing, !asking, await session.isBack() {
                    // On its own, not as part of this: the check turns `trying`, which ends this
                    Task { await session.check() }
                    return
                }
            }
        }
        // Back in the app after a while (and perhaps home again): look at once
        .onChange(of: scenePhase) { _, now in
            if now == .active, !trying, !readdressing, !asking { Task { await session.check() } }
        }
    }

    private var looking: some View {
        VStack(spacing: 12) {
            ProgressView().accessibilityHidden(true)        // the words say it
            Text("Looking for your OneNAS at \(session.shortAddress)…")
                .font(.subheadline)
                .foregroundStyle(Theme.muted)
                .multilineTextAlignment(.center)
                .accessibilityIdentifier("reach")
        }
    }

    private var answer: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .top, spacing: 12) {
                IconTile(icon: "wifi.exclamationmark", color: Theme.warn)
                VStack(alignment: .leading, spacing: 4) {
                    Text("Your OneNAS at \(session.shortAddress) isn't answering.")
                        .font(.body.weight(.medium))
                        .foregroundStyle(Theme.ink)
                    Text("It may be off, or this iPhone may be away from home without Tailscale, or the NAS's address may have changed.")
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            // The words, once: the picture beside them says nothing more
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Your OneNAS at \(session.shortAddress) isn't answering. It may be off, or this iPhone may be away from home without Tailscale, or the NAS's address may have changed.")
            .accessibilityIdentifier("reach")
            DoorButton(title: "Try again") { Task { await session.check() } }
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
    /// The address is one where the sign-in could be read on the way: asks before it's sent there.
    @State private var exposed = false
    @State private var work: Task<Void, Never>?
    @FocusState private var typing: Bool

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    DoorField(label: "Your OneNAS's address",
                              hint: "If it's the same OneNAS at a new address, you stay signed in and the files kept on this iPhone come along. A different OneNAS asks for its password.",
                              focused: typing, focus: { typing = true }) {
                        TextField("Address", text: $address, prompt: .standIn("192.168.1.10:8484"))
                            .keyboardType(.URL)
                            .textContentType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .submitLabel(.go)
                            .focused($typing)
                            .onSubmit { save() }
                            .accessibilityIdentifier("newAddress")
                    }
                    if let problem {
                        DoorNote(icon: "exclamationmark.triangle.fill", text: problem)
                    }
                }
                .card(padding: 20)
                // The same width as the card this address was first typed into.
                .frame(maxWidth: 420)
                .padding(16)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Theme.bg.ignoresSafeArea())
            .animation(.snappy(duration: 0.25), value: problem)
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
        // While it's looking only Cancel leaves, which calls the looking off. Swiped away, it would
        // go on, and move the app to the new address after the person had thought better of it.
        .interactiveDismissDisabled(checking)
        .alert("Use this address?", isPresented: $exposed) {
            Button("Use it anyway") { save(inTheClear: true) }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("It isn't on your home network and doesn't use https, so your sign-in could be read on the way. Tailscale or https keeps it private.")
        }
        .onAppear { if address.isEmpty { address = session.shortAddress } }
    }

    private func save(inTheClear: Bool = false) {
        guard !checking else { return }
        problem = nil
        checking = true
        work = Task {
            defer { checking = false }
            do {
                try await session.changeAddress(to: address, inTheClear: inTheClear)
                dismiss()
            } catch is CancellationError {
            } catch is Session.InTheClear {
                exposed = !Task.isCancelled
            } catch {
                if !Task.isCancelled { problem = error.localizedDescription }
            }
        }
    }
}
