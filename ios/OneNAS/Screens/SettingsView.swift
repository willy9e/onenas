import SwiftUI

/// The app's own settings: the account, how the app looks and is laid out, photo backup, sending
/// from other apps, and the way to the NAS's own settings and upkeep.
struct SettingsView: View {
    @Environment(Session.self) private var session
    @State private var backup = PhotoBackup.shared
    @State private var choosing = false
    @State private var asking = false
    @State private var readdressing = false

    var body: some View {
        @Bindable var backup = backup
        @Bindable var prefs = Prefs.shared
        CardForm {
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
                NavigationLink { AppearanceView() } label: { Label("Appearance", systemImage: "paintpalette") }
                    .accessibilityIdentifier("appearance")
                NavigationLink { HomeCardsView() } label: { Label("Home", systemImage: "house") }
                    .accessibilityIdentifier("customizeHome")
                NavigationLink { TabsView() } label: { Label("Tabs", systemImage: "dock.rectangle") }
                    .accessibilityIdentifier("customizeTabs")
                Toggle(isOn: $prefs.grid) { Label("Files as a grid", systemImage: "square.grid.2x2") }
                Toggle(isOn: $prefs.compact) { Label("Compact rows", systemImage: "rectangle.compress.vertical") }
            } header: {
                Text("Look and layout")
            } footer: {
                Text("Kept on this iPhone. The web app's own look and layout aren't changed.")
            }

            if session.canEdit {            // backing up adds files, which a look-only account can't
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
                ForEach(Page.upkeep.filter { $0.isOpen(to: session.config?.me) }) { page in
                    NavigationLink(value: page.route) { Label(page.title, systemImage: page.icon) }
                }
            } header: {
                Text("Your NAS")
            } footer: {
                Text("NAS settings holds your password, and for the owner: security, accounts, add-ons and how OneNAS works.")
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
