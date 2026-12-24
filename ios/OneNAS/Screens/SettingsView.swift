import SwiftUI

/// The app's own settings: who is signed in, how the app looks and is laid out, photo backup,
/// sending from other apps, and the way to the NAS's own settings and upkeep.
struct SettingsView: View {
    @Environment(Session.self) private var session
    @State private var backup = PhotoBackup.shared
    @State private var choosing = false
    @State private var asking = false
    @State private var readdressing = false

    private var me: Me? { session.config?.me }
    private var owner: Bool { me?.owner == true }

    var body: some View {
        @Bindable var backup = backup
        @Bindable var prefs = Prefs.shared
        CardForm {
            Section {
                profile
                Button { readdressing = true } label: {
                    SettingsValue(title: "NAS address", icon: "network", value: session.shortAddress, leads: true)
                }
                .accessibilityIdentifier("nasAddress")
                if session.warnsAboutHTTP {
                    SettingsWarning(text: "This address isn't encrypted and isn't on your home network. Use Tailscale or https away from home.")
                }
                Button(role: .destructive) { asking = true } label: {
                    Label("Sign out", systemImage: "rectangle.portrait.and.arrow.right")
                }
            }

            Section {
                NavigationLink { AppearanceView() } label: { SettingsLabel(title: "Appearance", icon: "paintpalette") }
                    .accessibilityIdentifier("appearance")
                NavigationLink { HomeCardsView() } label: { SettingsLabel(title: "Home", icon: "house") }
                    .accessibilityIdentifier("customizeHome")
                NavigationLink { TabsView() } label: { SettingsLabel(title: "Tabs", icon: "dock.rectangle") }
                    .accessibilityIdentifier("customizeTabs")
                Toggle(isOn: $prefs.grid) { SettingsLabel(title: "Files as a grid", icon: "square.grid.2x2") }
                Toggle(isOn: $prefs.compact) { SettingsLabel(title: "Compact rows", icon: "rectangle.compress.vertical") }
            } header: {
                Text("Look and layout")
            } footer: {
                Text("Kept on this iPhone. The web app's own look and layout aren't changed.")
            }

            // Backing up adds files, which a look-only account can't. One that had it on before it was
            // made look-only keeps the section, so there is somewhere to turn it off.
            if session.canEdit || backup.isOn {
            Section {
                Toggle(isOn: Binding(get: { backup.isOn }, set: { on in
                    if on {
                        Task {
                            guard await backup.askForAccess() else { return backup.isOn = false }
                            if backup.folder.isEmpty { choosing = true }
                            backup.isOn = true
                        }
                    } else {
                        backup.isOn = false
                    }
                })) {
                    SettingsLabel(title: "Back up photos", icon: "photo.on.rectangle.angled")
                }
                Button { choosing = true } label: {
                    SettingsValue(title: "Folder on the NAS", icon: "folder", value: backup.folder.isEmpty ? "Choose" : backup.folder, leads: true)
                }
                if backup.isOn {
                    Toggle(isOn: $backup.videos) { SettingsLabel(title: "Include videos", icon: "video") }
                    Toggle(isOn: $backup.mobileData) { SettingsLabel(title: "Use mobile data", icon: "antenna.radiowaves.left.and.right") }
                    Label {
                        Text(backup.words).font(.footnote).foregroundStyle(Theme.muted)
                    } icon: {
                        backupMark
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
                SettingsValue(title: "Lands in", icon: "tray.and.arrow.down", value: SharedStore().sending?.folder ?? session.config?.inbox ?? "Inbox")
            } header: {
                Text("Sharing from other apps")
            } footer: {
                Text("In any app, tap Share and choose OneNAS to send a file, photo, link or text to your NAS.")
            }

            Section {
                // The owner's is the web app's Settings; anyone else's is its "Your account".
                NavigationLink { NASSettingsView() } label: {
                    SettingsLabel(title: owner ? "NAS settings" : "Your account", icon: owner ? "server.rack" : "person.crop.circle")
                }
                ForEach(Page.upkeep.filter { $0.isOpen(to: session.config?.me) }) { page in
                    NavigationLink(value: page.route) { SettingsLabel(title: page.title, icon: page.icon) }
                }
            } header: {
                Text("Your NAS")
            } footer: {
                Text(owner
                     ? "NAS settings holds what the web app's Settings does, under the same names: connections, rules, security, people and sharing, updates and backups. Add-ons are there too."
                     : "Your account holds your password. The rest of the NAS's settings are the owner's.")
            }

            Section("About") {
                SettingsValue(title: "App", icon: "iphone", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
                SettingsValue(title: "OneNAS on the NAS", icon: "externaldrive", value: session.config?.version ?? "")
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

    /// Who is signed in, as the web app's "Your account" says it: the name, and what the account is.
    /// The owner gets the NAS's own mark; anyone else, their initial.
    private var profile: some View {
        let name = me?.name ?? "You"
        let what = me.map { AccountWords.what($0) }
        return HStack(spacing: 14) {
            AccountAvatar(name: name, owner: me?.owner ?? true, size: 52)
            VStack(alignment: .leading, spacing: 3) {
                Text(name).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(2)
                if let what {
                    Text(what).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Signed in as \(name)" + (what.map { ", \($0)" } ?? ""))
    }

    /// How the backup is going, as a mark before its words: turning while it works, a tick when it
    /// has caught up, a warning when something has to be done first.
    @ViewBuilder private var backupMark: some View {
        switch backup.status {
        case .checking, .sending: ProgressView()
        case .upToDate: Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.good).accessibilityHidden(true)
        case .needsAccess, .needsFolder, .signedOut, .stopped:
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.caution).accessibilityHidden(true)
        case .off: Image(systemName: "pause.circle").foregroundStyle(Theme.muted).accessibilityHidden(true)
        }
    }
}
