import SwiftUI

/// The app's own settings: the account, photo backup, sending from other apps.
struct SettingsView: View {
    @Environment(Session.self) private var session
    @State private var backup = PhotoBackup.shared
    @State private var choosing = false
    @State private var asking = false
    @State private var readdressing = false

    var body: some View {
        @Bindable var backup = backup
        Form {
            Section("Account") {
                LabeledContent("Signed in as", value: session.config?.me.name ?? "You")
                Button { readdressing = true } label: {
                    LabeledContent("NAS address", value: session.shortAddress)
                }
                .tint(.primary)
                .accessibilityIdentifier("nasAddress")
                if session.warnsAboutHTTP {
                    Label("This address isn't encrypted and isn't on your home network. Use Tailscale or https away from home.", systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(.orange)
                }
                Button("Sign out", role: .destructive) { asking = true }
            }

            Section {
                Toggle("Back up photos", isOn: Binding(get: { backup.isOn }, set: { on in
                    if on {
                        Task {
                            guard await backup.askForAccess() else { return backup.isOn = false }
                            if backup.folder.isEmpty { choosing = true }
                            backup.isOn = true
                        }
                    } else {
                        backup.isOn = false
                    }
                }))
                Button { choosing = true } label: {
                    LabeledContent("Folder on the NAS", value: backup.folder.isEmpty ? "Choose" : backup.folder)
                }
                .tint(.primary)
                if backup.isOn {
                    Toggle("Include videos", isOn: $backup.videos)
                    Toggle("Use mobile data", isOn: $backup.mobileData)
                    HStack(spacing: 10) {
                        if case .sending = backup.status { ProgressView() }
                        if case .checking = backup.status { ProgressView() }
                        Text(backup.words).font(.footnote).foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("backupStatus")
                }
            } header: {
                Text("Photo backup")
            } footer: {
                Text("Copies this iPhone's photos to the folder, sorted by year and month. Nothing is removed from the iPhone, and a photo you delete here stays on the NAS."
                     + (session.config?.immich == true ? " If you already back up with the Immich app, you don't need this as well." : ""))
            }

            Section {
                LabeledContent("Lands in", value: SharedStore().sending?.folder ?? session.config?.inbox ?? "Inbox")
            } header: {
                Text("Sharing from other apps")
            } footer: {
                Text("In any app, tap Share and choose OneNAS to send a file, photo, link or text to your NAS.")
            }

            Section {
                NavigationLink { NASSettingsView() } label: { Label("NAS settings", systemImage: "server.rack") }
            } footer: {
                Text("Your password, and for the owner: security, accounts, add-ons and how OneNAS works.")
            }

            Section("About") {
                LabeledContent("App", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
                LabeledContent("OneNAS on the NAS", value: session.config?.version ?? "")
            }
        }
        .navigationTitle("Settings")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $readdressing) { AddressEditor() }
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "Where photos go") { backup.folder = $0 }
        }
        .confirmationDialog("Sign out of OneNAS on this iPhone?", isPresented: $asking, titleVisibility: .visible) {
            Button("Sign out", role: .destructive) { Task { await session.signOut() } }
        }
    }
}
