import SwiftUI
import CoreImage.CIFilterBuiltins

/// Two-step sign-in, and where the NAS is signed in.
struct SecurityView: View {
    @Environment(Session.self) private var session
    @State private var security: Loaded<Security> = .waiting
    @State private var problem: String?
    @State private var asking: Ask?
    @State private var password = ""
    @State private var setup: TwoStepSetup?
    @State private var codes: [String]?

    enum Ask: String, Identifiable {
        case on, off, codes
        var id: String { rawValue }
        var title: String {
            switch self {
            case .on: "Turn on two-step sign-in"
            case .off: "Turn off two-step sign-in"
            case .codes: "Make new recovery codes"
            }
        }
    }

    var body: some View {
        LoadedView(state: security, retry: load) { s in
            CardList {
                Section {
                    LabeledContent("Two-step sign-in", value: s.twofa ? "On" : "Off")
                    if s.twofa {
                        LabeledContent("Recovery codes left", value: "\(s.recoveryLeft)")
                        Button("Make new recovery codes") { asking = .codes }
                        Button("Turn off", role: .destructive) { asking = .off }
                    } else {
                        Button("Turn on") { asking = .on }
                    }
                } footer: {
                    Text("With it on, signing in as the owner takes the password and a six-digit code from an authenticator app.")
                }
                Section {
                    ForEach(s.sessions) { row in
                        VStack(alignment: .leading, spacing: 3) {
                            Text(Self.device(row.agent) + (row.current ? " (this iPhone)" : ""))
                            Text([row.ip, row.lastSeen.map { "last used " + $0.formatted(.relative(presentation: .named)) }]
                                .compactMap { $0 }.joined(separator: " · "))
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                        .swipeActions {
                            if !row.current {
                                Button("Sign out", role: .destructive) { change { try await $0.endSession(row.id) } }
                            }
                        }
                    }
                    if s.sessions.count > 1 {
                        Button("Sign out everywhere else", role: .destructive) { change { try await $0.endOtherSessions() } }
                    }
                } header: {
                    Text("Signed in")
                } footer: {
                    Text("Swipe a row to sign that device out.")
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Security")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
        .alert(asking?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil; password = "" } })) {
            SecureField("Your NAS password", text: $password)
            Button("Continue") { confirmed() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Type your OneNAS password to go on.")
        }
        .sheet(item: Binding(get: { setup.map(SetupSheet.init) }, set: { if $0 == nil { setup = nil } })) { sheet in
            TwoStepSetupView(setup: sheet.setup) { made in
                setup = nil
                codes = made
                Task { await load() }
            }
        }
        .sheet(isPresented: Binding(get: { codes != nil }, set: { if !$0 { codes = nil } })) {
            RecoveryCodesView(codes: codes ?? [])
        }
    }

    private struct SetupSheet: Identifiable {
        var setup: TwoStepSetup
        var id: String { setup.secret }
    }

    /// "OneNAS-iOS/0.1.0" or a browser's long name, in a word or two.
    static func device(_ agent: String?) -> String {
        guard let agent, !agent.isEmpty else { return "A device" }
        if agent.hasPrefix("OneNAS-iOS") { return "OneNAS on an iPhone" }
        for (mark, name) in [("iPhone", "A browser on an iPhone"), ("iPad", "A browser on an iPad"), ("Android", "A browser on Android"),
                             ("Macintosh", "A browser on a Mac"), ("Windows", "A browser on Windows"), ("Linux", "A browser on Linux")] where agent.contains(mark) {
            return name
        }
        return String(agent.prefix(40))
    }

    private func confirmed() {
        guard let what = asking else { return }
        let typed = password
        password = ""
        asking = nil
        Task {
            problem = await session.attempt { c in
                switch what {
                case .on: setup = try await c.twoStepStart(password: typed)
                case .off: try await c.twoStepOff(password: typed)
                case .codes: codes = try await c.twoStepNewCodes(password: typed).recoveryCodes
                }
            }
            await load()
        }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($security) { try await $0.security() }
    }
}

/// Add the NAS to an authenticator app, then type the code it shows.
struct TwoStepSetupView: View {
    var setup: TwoStepSetup
    var done: ([String]) -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var code = ""
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            CardForm {
                Section {
                    if let url = URL(string: setup.uri) {
                        Button("Add to an authenticator app on this iPhone") { openURL(url) }
                    }
                    if let image = Self.qr(setup.uri) {
                        Image(uiImage: image).interpolation(.none).resizable().scaledToFit().frame(maxWidth: 220)
                            .frame(maxWidth: .infinity).accessibilityLabel("QR code to scan with another phone")
                    }
                    LabeledContent("Or type this key") {
                        Text(setup.secret).font(.footnote.monospaced()).textSelection(.enabled)
                    }
                } header: { Text("1. Add OneNAS to your authenticator") }
                Section {
                    TextField("123456", text: $code).keyboardType(.numberPad).textContentType(.oneTimeCode)
                    Button("Turn on") { confirm() }.disabled(code.count < 6)
                } header: { Text("2. Type the code it shows") }
            }
            .navigationTitle("Two-step sign-in")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .problem($problem)
        }
    }

    static func qr(_ text: String) -> UIImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        guard let out = filter.outputImage?.transformed(by: .init(scaleX: 8, y: 8)),
              let cg = CIContext().createCGImage(out, from: out.extent) else { return nil }
        return UIImage(cgImage: cg)
    }

    private func confirm() {
        Task {
            var made: [String]?
            problem = await session.attempt { made = try await $0.twoStepConfirm(code: code).recoveryCodes }
            if let made { done(made) }
        }
    }
}

/// Shown once: the codes that get you in without the authenticator.
struct RecoveryCodesView: View {
    var codes: [String]
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            CardList {
                Section {
                    ForEach(codes, id: \.self) { Text($0).font(.body.monospaced()).textSelection(.enabled) }
                } footer: {
                    Text("Each code signs you in once if you lose your authenticator. Keep them somewhere safe: they aren't shown again.")
                }
                Section {
                    ShareLink("Save or print them", item: codes.joined(separator: "\n"))
                }
            }
            .navigationTitle("Recovery codes")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}

/// The people who can sign in besides the owner.
struct AccountsView: View {
    @Environment(Session.self) private var session
    @State private var accounts: Loaded<[Account]> = .waiting
    @State private var problem: String?
    @State private var adding = false
    @State private var removing: Account?

    var body: some View {
        LoadedView(state: accounts, retry: load) { list in
            CardList {
                if list.isEmpty {
                    ContentUnavailableView("Only you", systemImage: "person", description: Text("Add an account for someone else, with the folders they may see."))
                }
                ForEach(list) { account in
                    NavigationLink { AccountEditor(account: account) { await load() } } label: {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(account.name)
                            Text([account.disabled == true ? "Turned off" : nil, account.role == "editor" ? "Can change files" : "Can look",
                                  (account.folders ?? []).isEmpty ? "home folder only" : (account.folders ?? []).joined(separator: ", ")]
                                .compactMap { $0 }.joined(separator: " · "))
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                    .swipeActions { Button("Delete", role: .destructive) { removing = account } }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Accounts")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Add", systemImage: "plus") { adding = true } }
        .sheet(isPresented: $adding, onDismiss: { Task { await load() } }) {
            NavigationStack { AccountEditor(account: nil) { await load() } }
        }
        .confirmationDialog("Delete \(removing?.name ?? "this account")? Their files stay on the NAS.", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible) {
            Button("Delete the account", role: .destructive) {
                guard let r = removing else { return }
                Task {
                    problem = await session.attempt { try await $0.deleteAccount(r.id) }
                    await load()
                }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    private func load() async {
        await session.load($accounts) { try await $0.accounts() }
    }
}

/// A new account, or changes to one.
struct AccountEditor: View {
    var account: Account?
    var changed: () async -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var password = ""
    @State private var editor = false
    @State private var off = false
    @State private var folders: [String] = []
    @State private var choosing = false
    @State private var problem: String?
    @State private var working = false

    var body: some View {
        CardForm {
            Section("Name") {
                TextField("Name", text: $name).textInputAutocapitalization(.words).autocorrectionDisabled()
            }
            Section {
                SecureField(account == nil ? "Password" : "New password (blank keeps it)", text: $password).textContentType(.newPassword)
            } footer: {
                Text("They can change it themselves after signing in.")
            }
            Section {
                Toggle("Can add, change and delete files", isOn: $editor)
                if account != nil { Toggle("Turned off (can't sign in)", isOn: $off) }
            }
            Section {
                ForEach(folders, id: \.self) { Text($0) }
                    .onDelete { folders.remove(atOffsets: $0) }
                Button("Add a folder") { choosing = true }
            } header: {
                Text("Folders they can open")
            } footer: {
                Text("Besides their own home folder.")
            }
        }
        .navigationTitle(account?.name ?? "New account")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if account == nil { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            ToolbarItem(placement: .confirmationAction) {
                Button(account == nil ? "Add" : "Save") { save() }
                    .disabled(working || name.trimmingCharacters(in: .whitespaces).isEmpty || (account == nil && password.isEmpty))
            }
        }
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "A folder they can open") { if !folders.contains($0) { folders.append($0) } }
        }
        .problem($problem)
        .onAppear {
            guard let account, name.isEmpty else { return }
            name = account.name
            editor = account.role == "editor"
            off = account.disabled == true
            folders = account.folders ?? []
        }
    }

    private func save() {
        working = true
        Task {
            defer { working = false }
            var done = false
            problem = await session.attempt { c in
                let role = editor ? "editor" : "viewer"
                if let account {
                    var changes: [String: J] = ["name": .s(name), "role": .s(role), "folders": .strings(folders), "disabled": .b(off)]
                    if !password.isEmpty { changes["password"] = .s(password) }
                    try await c.editAccount(account.id, changes)
                } else {
                    try await c.addAccount(name: name, password: password, role: role, folders: folders)
                }
                done = true
            }
            if done {
                await changed()
                dismiss()
            }
        }
    }
}

/// Links to files and folders that work without signing in, and links people send files through.
struct LinksView: View {
    @Environment(Session.self) private var session
    @State private var links: Loaded<([SharedLink], [UploadLink])> = .waiting
    @State private var problem: String?
    @State private var choosing = false

    var body: some View {
        LoadedView(state: links, retry: load) { shares, uploads in
            CardList {
                Section {
                    if shares.filter(\.live).isEmpty { Text("Nothing is shared.").foregroundStyle(.secondary) }
                    ForEach(shares.filter(\.live)) { link in
                        row(title: link.path, detail: [link.expiresAt.map { "until " + $0.formatted(date: .abbreviated, time: .omitted) } ?? "no end date",
                                                        "opened \(link.views ?? 0) times"].joined(separator: " · "), url: link.url)
                            .swipeActions { Button("End", role: .destructive) { change { try await $0.endShare(link.id) } } }
                    }
                } header: { Text("Shared with a link") } footer: {
                    Text("Share a file from its page (Actions, then Share a link). Swipe to end a link.")
                }
                Section {
                    ForEach(uploads.filter(\.live)) { link in
                        row(title: link.title ?? link.folder, detail: ["into " + link.folder, "\(link.files ?? 0) files so far",
                                                                      link.expiresAt.map { "until " + $0.formatted(date: .abbreviated, time: .omitted) }].compactMap { $0 }.joined(separator: " · "), url: link.url)
                            .swipeActions { Button("End", role: .destructive) { change { try await $0.endUploadLink(link.id) } } }
                    }
                    Button("New link for sending you files") { choosing = true }
                } header: { Text("Links people send files through") } footer: {
                    Text("Anyone with the link can add files to that folder for two weeks. They can't see what's in it.")
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Links")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "Where the files land") { folder in
                change { _ = try await $0.makeUploadLink(folder: folder, title: "Send files", days: 14) }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    private func row(title: String, detail: String, url: String?) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 3) {
                Text(title).lineLimit(2)
                Text(detail).font(.footnote).foregroundStyle(.secondary)
            }
            Spacer()
            if let url, let u = URL(string: url) {
                ShareLink(item: u) { Image(systemName: "square.and.arrow.up") }.accessibilityLabel("Send the link")
            }
        }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($links) { c in
            async let a = c.shares()
            async let b = c.uploadLinks()
            return try await (a, b)
        }
    }
}

/// Extras that can be added to OneNAS.
struct AddonsView: View {
    @Environment(Session.self) private var session
    @State private var addons: Loaded<Addons> = .waiting
    @State private var problem: String?
    @State private var busy: String?
    @State private var removing: Addon?

    var body: some View {
        LoadedView(state: addons, retry: load) { list in
            CardList {
                if let e = list.error, !e.isEmpty { Section { Text(e).foregroundStyle(.secondary) } }
                ForEach(list.addons) { addon in
                    Section {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(addon.name).font(.headline)
                            if let s = addon.summary { Text(s).font(.subheadline).foregroundStyle(.secondary) }
                            if let p = addon.problem, !p.isEmpty { Text(p).font(.footnote).foregroundStyle(.red) }
                        }
                        if busy == addon.id {
                            HStack { ProgressView(); Text("Working…").foregroundStyle(.secondary) }
                        } else if addon.installed {
                            Button("Remove", role: .destructive) { removing = addon }
                        } else {
                            Button("Add") { change(addon.id) { try await $0.addAddon(addon.id) } }
                        }
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Add-ons")
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("Remove \(removing?.name ?? "")?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible) {
            Button("Remove, and keep what it made") { if let r = removing { change(r.id) { try await $0.removeAddon(r.id, deleteData: false) } } }
            Button("Remove and delete what it made", role: .destructive) { if let r = removing { change(r.id) { try await $0.removeAddon(r.id, deleteData: true) } } }
        }
        .problem($problem)
        .task { await load() }
    }

    private func change(_ id: String, _ work: @escaping (OneNASClient) async throws -> Void) {
        busy = id
        Task {
            problem = await session.attempt(work)
            busy = nil
            await load()
        }
    }

    private func load() async {
        await session.load($addons) { try await $0.addons() }
    }
}
