import SwiftUI
import CoreImage.CIFilterBuiltins

// The owner's pages around the NAS's settings, each drawn as the web app's page of the same name:
// Security, People & sharing with what it holds (accounts, share links, upload links, phones),
// and Add-ons.

/// The web app's Security page: the password and how to reset it, two-step sign-in, passkeys, the
/// browsers and phones signed in, and the way to everything that happened.
struct SecurityView: View {
    @Environment(Session.self) private var session
    @State private var security: Loaded<Security> = .waiting
    /// One browser can be signed out while the page is still being read after another.
    @State private var round = Round()
    @State private var problem: String?
    @State private var asking: Ask?
    @State private var password = ""
    @State private var setup: TwoStepSetup?
    @State private var remaking = false
    @State private var endingOthers = false
    /// Everyone else is being signed out, one after another.
    @State private var signingOut = false
    @State private var said: Said?
    @State private var allSessions = false

    /// How many of the signed-in browsers are listed until the rest are asked for.
    private nonisolated static let few = 5

    enum Ask: String, Identifiable {
        case on, off
        var id: String { rawValue }
        var title: String {
            switch self {
            case .on: "Turn on two-step sign-in"
            case .off: "Turn off two-step sign-in"
            }
        }
        /// What the web app says the change does, before it asks for the password.
        var message: String {
            switch self {
            case .on: "Type your OneNAS password to go on."
            case .off: "Signing in will need only your password. Type your OneNAS password to go on."
            }
        }
    }

    var body: some View {
        LoadedView(state: security, retry: load, showsWayOut: false) { s in
            CardList {
                SettingsIntro(text: "Your password and how to reset it, two-step sign-in, passkeys, the browsers signed in, and everything that happened.")
                Section {
                    PageLink { PasswordView() } label: {
                        SettingsLabel(title: "Password", icon: "key", detail: Self.passwordLine(s))
                    }
                    PageLink { SettingsForm(part: .reset) } label: {
                        SettingsLabel(title: "Password reset by email", icon: "envelope", detail: "“Forgot password?” on the sign-in page emails a one-time code. This is the account that sends it.")
                    }
                }
                Section {
                    GlanceRow(icon: "lock.shield", title: "Two-step sign-in", detail: Self.twoStep(s)) {
                        if s.twofa { Chip(text: "On") } else { ToneChip(text: "Off") }
                    }
                    if s.twofa {
                        Button { remaking = true } label: { SettingsLabel(title: "New recovery codes", icon: "arrow.triangle.2.circlepath") }
                        Button("Turn off", role: .destructive) { asking = .off }
                    } else {
                        Button("Turn on two-step sign-in") { asking = .on }
                            .buttonStyle(.primary)
                            .padding(.vertical, 2)
                    }
                }
                Section {
                    InBrowserRow(title: "Passkeys", icon: "person.badge.key",
                                 detail: "Sign in with Face ID, Touch ID or a security key instead of typing your password. A passkey is added in a browser, on an https address.",
                                 page: "settings/passkeys")
                }
                Section {
                    let sessions = Self.latest(s.sessions)
                    ForEach(allSessions ? sessions : Array(sessions.prefix(Self.few))) { row in
                        GlanceRow(icon: Self.icon(row.agent), title: Self.device(row.agent), detail: Self.detail(row)) {
                            if row.current { Chip(text: "this iPhone") }
                        }
                        // Not the destructive role: the list would take the row away before the answer, and
                        // one that couldn't be signed out would look as if it were
                        .swipeActions {
                            if !row.current {
                                Button("Sign out") { signOut(row) }.tint(Theme.critical)
                            }
                        }
                    }
                    if sessions.count > Self.few { Upkeep.More(total: sessions.count, open: $allSessions) }
                    if sessions.count > 1 {
                        Button(role: .destructive) { endingOthers = true } label: {
                            HStack(spacing: 8) {
                                Text("Sign out everywhere else")
                                Spacer(minLength: 8)
                                if signingOut { ProgressView() }
                            }
                        }
                        .disabled(signingOut)
                        .confirmationDialog("Sign out every other browser and phone?", isPresented: $endingOthers, titleVisibility: .visible) {
                            Button("Sign out everywhere else", role: .destructive) { signOutOthers() }
                        } message: {
                            Text(Self.endingOthersMeans(s))
                        }
                    }
                } header: {
                    Text("Signed-in browsers")
                } footer: {
                    Text("Swipe a row to sign that browser or phone out.")
                }
                Section {
                    NavigationLink(value: Page.activity.route) {
                        SettingsLabel(title: Page.activity.title, icon: Page.activity.icon, detail: "Everything that happened: sign-ins, downloads, moves, deletions and changed settings. Kept for a year.")
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Security")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .said($said)
        .task { await load() }
        .alert(asking?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil; password = "" } })) {
            SecureField("Your NAS password", text: $password)
            Button("Continue") { confirmed() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(asking?.message ?? "Type your OneNAS password to go on.")
        }
        // However it was closed, the page looks again: it may be on although the answer never came
        .sheet(item: Binding(get: { setup.map(SetupSheet.init) }, set: { if $0 == nil { setup = nil } }), onDismiss: { Task { await load() } }) { sheet in
            TwoStepSetupView(setup: sheet.setup) { Task { await load() } }
        }
        .sheet(isPresented: $remaking, onDismiss: { Task { await load() } }) { NewCodesView() }
    }

    /// This iPhone first, then whichever was used last.
    nonisolated static func latest(_ rows: [Security.Row]) -> [Security.Row] {
        rows.sorted { a, b in
            if a.current != b.current { return a.current }
            return (a.lastSeen ?? .distantPast) > (b.lastSeen ?? .distantPast)
        }
    }

    private struct SetupSheet: Identifiable {
        var setup: TwoStepSetup
        var id: String { setup.secret }
    }

    /// What changing the password does besides, and what signing out everywhere else means, in the web app's
    /// words. Both sign out the family's phones as well, which nobody would guess.
    nonisolated static func passwordLine(_ s: Security) -> String {
        "A password protects OneNAS. Changing it signs out every other browser\(s.hasOthers ? ", the other accounts' too" : "")."
    }
    nonisolated static func endingOthersMeans(_ s: Security) -> String {
        (s.hasOthers ? "That signs out the other accounts too. " : "") + "They'll need the password again."
    }

    /// What two-step sign-in is doing or would do, in the web app's words.
    nonisolated static func twoStep(_ s: Security) -> String {
        s.twofa
            ? "Signing in needs your password and a code from your authenticator app. \(s.recoveryLeft) recovery code\(s.recoveryLeft == 1 ? "" : "s") left."
            : "Add a second step to signing in: a 6-digit code from an authenticator app on your phone (Google Authenticator, 1Password, Authy, Microsoft Authenticator…). Someone who learns your password still can't get in."
    }

    /// "OneNAS-iOS/0.1.0" or a browser's long name, in a word or two.
    nonisolated static func device(_ agent: String?) -> String {
        guard let agent, !agent.isEmpty else { return "A device" }
        if agent.hasPrefix("OneNAS-iOS") { return "OneNAS on an iPhone" }
        for (mark, name) in [("iPhone", "A browser on an iPhone"), ("iPad", "A browser on an iPad"), ("Android", "A browser on Android"),
                             ("Macintosh", "A browser on a Mac"), ("Windows", "A browser on Windows"), ("Linux", "A browser on Linux")] where agent.contains(mark) {
            return name
        }
        return String(agent.prefix(40))
    }

    /// A picture for the kind of device that is signed in.
    nonisolated static func icon(_ agent: String?) -> String {
        guard let agent, !agent.isEmpty else { return "globe" }
        if agent.hasPrefix("OneNAS-iOS") || agent.contains("iPhone") || agent.contains("Android") { return "iphone" }
        if agent.contains("iPad") { return "ipad" }
        if agent.contains("Macintosh") || agent.contains("Windows") || agent.contains("Linux") { return "laptopcomputer" }
        return "globe"
    }

    /// "192.168.1.20 · signed in Dec 3 · last used 2 hours ago", with the account's name first when it isn't the owner's.
    nonisolated static func detail(_ row: Security.Row) -> String {
        [row.who, row.ip, row.created.map { "signed in " + AccountWords.day($0) },
         row.lastSeen.map { "last used " + $0.formatted(.relative(presentation: .named)) }]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private func confirmed() {
        guard let what = asking else { return }
        let typed = password
        password = ""
        asking = nil
        // What comes up while the question is still going away may never be seen
        let gone = ContinuousClock.now + .milliseconds(600)
        Task {
            var start: TwoStepSetup?
            let why = await session.attempt { c in
                switch what {
                case .on: start = try await c.twoStepStart(password: typed)
                case .off: try await c.twoStepOff(password: typed)
                }
            }
            try? await Task.sleep(until: gone)
            problem = why
            setup = start
            await load()
        }
    }

    private func signOutOthers() {
        signingOut = true
        Task {
            defer { signingOut = false }
            var out: SignedOut?
            let why = await session.attempt { out = try await $0.endOtherSessions() }
            problem = why ?? out.flatMap { out in Self.stillIn(out).map { out.ended > 0 ? Problem.titled("Some are still signed in", $0) : $0 } }
            if let out, problem == nil { said = Said(Self.signedOut(out.ended)) }
            await load()
        }
    }

    /// "Signed out 3 other browsers and phones"
    nonisolated static func signedOut(_ n: Int) -> String {
        n == 0 ? "No other browser or phone was signed in" : "Signed out \(Upkeep.count(n, "other browser or phone", "other browsers and phones"))"
    }

    /// What to say when some couldn't be signed out: how many could, and why the rest couldn't.
    nonisolated static func stillIn(_ out: SignedOut) -> String? {
        guard out.left > 0, let why = out.why else { return nil }
        guard out.ended > 0 else { return why }
        return "Signed out \(out.ended.formatted()) of \((out.ended + out.left).formatted()) other browsers and phones. The rest couldn't be: \(why)"
    }

    private func signOut(_ row: Security.Row) {
        Task {
            var done = false
            problem = await session.attempt {
                try await $0.endSession(row.id)
                done = true
            }
            if done { said = Said("Signed out") }
            await load()
        }
    }

    private func load() async {
        await session.load($security, round: $round) { try await $0.security() }
    }
}

/// Add the NAS to an authenticator app, then type the code it shows. That turns it on, and the
/// recovery codes take the place of the steps: a sheet of their own, which would have to wait for
/// this one to close, might not come, and they are shown only once.
struct TwoStepSetupView: View {
    var setup: TwoStepSetup
    /// It's on: the page under this has that to show.
    var turnedOn: () -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var code = ""
    @State private var codes: [String]?
    @State private var problem: String?
    @State private var working = false

    var body: some View {
        if let codes { RecoveryCodesView(codes: codes).aloud("Two-step sign-in is on. Save your recovery codes.") } else { steps }
    }

    private var steps: some View {
        NavigationStack {
            CardForm {
                Section {
                    if let url = URL(string: setup.uri) {
                        Button { openURL(url) } label: {
                            SettingsLabel(title: "Add to an authenticator app on this iPhone", icon: "plus.app")
                        }
                    }
                    if let image = Self.qr(setup.uri) {
                        VStack(spacing: 8) {
                            // A code is read dark on light, whatever the app's look, with a clear edge around it.
                            Image(uiImage: image).interpolation(.none).resizable().scaledToFit().frame(maxWidth: 200)
                                .padding(10)
                                .background(Color.white, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                                .accessibilityLabel("QR code to scan with another phone")
                            Text("Or scan this with your authenticator app on another phone.")
                                .font(.footnote).foregroundStyle(Theme.muted).multilineTextAlignment(.center)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 6)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Can't scan? Add an account by hand with this key:").font(.footnote).foregroundStyle(Theme.muted)
                        Text(Self.grouped(setup.secret))
                            .font(.callout.monospaced())
                            .foregroundStyle(Theme.ink)
                            .textSelection(.enabled)
                            .padding(10)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    }
                    .padding(.vertical, 2)
                } header: { Text("1. Add OneNAS to your authenticator") }
                Section {
                    TextField("Code", text: $code, prompt: .standIn("123456")).keyboardType(.numberPad).textContentType(.oneTimeCode)
                        .font(.title3.monospacedDigit())
                        .foregroundStyle(Theme.ink)
                        .accessibilityLabel("The 6-digit code")
                    Button { confirm() } label: {
                        HStack(spacing: 8) {
                            if working { ProgressView().tint(Theme.shared.accentInk) }
                            Text("Turn on")
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.primary)
                    .disabled(working || code.count < 6)
                    .padding(.vertical, 2)
                } header: { Text("2. Then type the 6-digit code it shows") }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Two-step sign-in")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(working) } }
            .problem($problem)
        }
        // Closed now, it would be on all the same, with codes that nobody has seen
        .interactiveDismissDisabled(working)
    }

    static func qr(_ text: String) -> UIImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        guard let out = filter.outputImage?.transformed(by: .init(scaleX: 8, y: 8)),
              let cg = CIContext().createCGImage(out, from: out.extent) else { return nil }
        return UIImage(cgImage: cg)
    }

    /// The key in fours, as the web app shows it: easier to read across to another screen.
    nonisolated static func grouped(_ secret: String) -> String {
        var groups: [String] = []
        var rest = Substring(secret)
        while !rest.isEmpty {
            groups.append(String(rest.prefix(4)))
            rest = rest.dropFirst(4)
        }
        return groups.joined(separator: " ")
    }

    private func confirm() {
        working = true
        Task {
            defer { working = false }
            var made: [String]?, unheard = false
            var why = await session.attempt {
                do {
                    made = try await $0.twoStepConfirm(code: code).recoveryCodes
                } catch where OneNASClient.mayHaveDone(error) {
                    unheard = true
                    throw error
                }
            }
            var isOn = made != nil
            // The NAS may have turned it on, now or the time before, and its answer been lost on the way:
            // asked once more, it says no more than that the set-up has expired. So it's asked if it's on.
            if why != nil, await session.isBack(), let client = session.client, let now = try? await client.security() {
                unheard = false
                if now.twofa {
                    isOn = true
                    why = "Two-step sign-in is on, but its recovery codes were lost on the way here. Close this, then tap New recovery codes to make others."
                }
            }
            if unheard { why? += " It may be on all the same. Tap Turn on again once it answers." }
            codes = made
            problem = why
            if isOn { turnedOn() }
        }
    }
}

/// New recovery codes in place of the old ones, which stop working the moment the NAS has made others.
/// So the sheet that will show them is up before it's asked, and stays until it has answered: a page
/// that was left meanwhile would have nowhere to show them.
struct NewCodesView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var password = ""
    @State private var codes: [String]?
    @State private var problem: String?
    @State private var working = false
    @FocusState private var typing: Bool

    var body: some View {
        if let codes { RecoveryCodesView(codes: codes).aloud("Save your new recovery codes.") } else { question }
    }

    private var question: some View {
        NavigationStack {
            CardForm {
                Section {
                    SecureField("Your NAS password", text: $password)
                        .textContentType(.password)
                        .foregroundStyle(Theme.ink)
                        .focused($typing)
                        .submitLabel(.go)
                        .onSubmit(make)
                } footer: {
                    Text("The old ones stop working. Type your OneNAS password to go on.")
                }
                Section {
                    Button(action: make) {
                        HStack(spacing: 8) {
                            if working { ProgressView().tint(Theme.shared.accentInk) }
                            Text("Make new codes")
                        }
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                    }
                    .filledRow(enabled: !working && !password.isEmpty)
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("New recovery codes")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(working) } }
            .onAppear { typing = true }
            .problem($problem)
        }
        .interactiveDismissDisabled(working)
    }

    private func make() {
        let typed = password
        guard !typed.isEmpty, !working else { return }
        password = ""
        working = true
        Task {
            defer { working = false }
            var made: [String]?
            problem = await session.attempt(inDoubt: "It may have made new codes all the same, and then the old ones don't work any more. Make new ones once it answers.") {
                made = try await $0.twoStepNewCodes(password: typed).recoveryCodes
            }
            codes = made
        }
    }
}

/// Shown once: the codes that get you in without the authenticator.
struct RecoveryCodesView: View {
    var codes: [String]
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        NavigationStack {
            CardList {
                Section {
                    // One under the other in large text: copied from the screen, a code cut short is no code
                    LazyVGrid(columns: [type.isAccessibilitySize ? GridItem(.flexible()) : GridItem(.adaptive(minimum: 132), spacing: 8)], spacing: 8) {
                        ForEach(codes, id: \.self) { code in
                            Text(code)
                                .font(.callout.monospaced())
                                .foregroundStyle(Theme.ink)
                                .lineLimit(1).minimumScaleFactor(0.5)
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 9).padding(.horizontal, 6)
                                .background(Theme.field, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        }
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("Save your recovery codes")
                } footer: {
                    Text("If you lose your phone, each of these lets you sign in once. Keep them somewhere safe, like your password manager. They won't be shown again.")
                }
                Section {
                    ShareLink(item: codes.joined(separator: "\n")) { SettingsLabel(title: "Save or print them", icon: "square.and.arrow.up") }
                }
            }
            .navigationTitle("Recovery codes")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("I've saved them") { dismiss() } } }
        }
        // A swipe down on the way to the end of the list would be the last anybody sees of them
        .interactiveDismissDisabled()
    }
}

// MARK: - People & sharing

/// The web app's People & sharing page: accounts and their home folders, the links that share
/// something with anyone, and the phones that send files in. Each row says how many there are.
struct PeopleSharingView: View {
    @Environment(Session.self) private var session
    @State private var counts = Counts()

    /// How many of each there are. One the NAS didn't answer for is left out of its row.
    struct Counts {
        var accounts: Int?
        var shares: Int?
        var uploads: Int?
        var phones: Int?
    }

    var body: some View {
        CardList {
            SettingsIntro(text: "Accounts for family or friends, and links that share a file or folder with anyone.")
            Section {
                PageLink { AccountsView() } label: {
                    row("Accounts", "person.2", "Give family or a friend their own sign-in.", counts.accounts)
                }
                PageLink { SettingsForm(part: .homes) } label: {
                    row("Home folders", "house", "Each account's own folder, which other accounts can't see.", nil)
                }
            }
            Section {
                PageLink { LinksView() } label: {
                    row("Share links", "link", "Links that open one file or folder without signing in.", counts.shares)
                }
                PageLink { UploadLinksView() } label: {
                    row("Upload links", "tray.and.arrow.up", "Links someone without an account can use to put files into one folder.", counts.uploads)
                }
                PageLink { PhonesView() } label: {
                    row("Send from your phone", "iphone", "The phones that send photos and files in from their share menu.", counts.phones)
                }
            }
        }
        .navigationTitle("People & sharing")
        .navigationBarTitleDisplayMode(.inline)
        // Again each time the page shows: coming back from one of its pages may have changed a number.
        .task { await count() }
    }

    private func row(_ title: String, _ icon: String, _ detail: String, _ count: Int?) -> some View {
        HStack(spacing: 8) {
            SettingsLabel(title: title, icon: icon, detail: detail)
            Spacer(minLength: 8)
            if let count, count > 0 { Chip(text: count.formatted()) }
        }
    }

    private func count() async {
        guard let client = session.client else { return }
        async let accounts = try? client.accounts()
        async let shares = try? client.shares()
        async let uploads = try? client.uploadLinks()
        async let phones = try? client.phones()
        let (a, s, u, p) = await (accounts, shares, uploads, phones)
        // Leaving the page stops the requests; what the rows said then is left as it was.
        guard !Task.isCancelled else { return }
        counts = Counts(accounts: a?.count ?? counts.accounts, shares: s?.filter(\.live).count ?? counts.shares,
                        uploads: u?.filter(\.live).count ?? counts.uploads, phones: p?.devices.count ?? counts.phones)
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
        LoadedView(state: accounts, retry: load, showsWayOut: false) { list in
            CardList {
                SettingsIntro(text: "Give family or a friend their own sign-in. Everyone signs in at the same page with their name and password. Settings, security, updates, backups and the activity log stay yours.")
                if list.isEmpty {
                    Section { EmptyNote(icon: "person.2", title: "Only you", text: "Add an account for someone else, with the folders they may see.") }
                } else {
                    Section {
                        ForEach(list) { account in
                            PageLink { AccountEditor(account: account) { await load() } } label: {
                                GlanceRow(icon: "person", person: account.name, title: account.name, detail: Self.detail(account), quiet: account.disabled == true) {
                                    if account.disabled == true { ToneChip(text: "off") }
                                }
                            }
                            // Not the destructive role: the list would take the row away before the answer
                            .swipeActions { Button("Delete") { removing = account }.tint(Theme.critical) }
                            .confirmationDialog("Delete \(account.name)? Their files stay on the NAS.", isPresented: $removing.isAbout(account), titleVisibility: .visible) {
                                Button("Delete the account", role: .destructive) {
                                    Task {
                                        problem = await session.attempt { try await $0.deleteAccount(account.id) }
                                        await load()
                                    }
                                }
                            } message: {
                                Text("They're signed out everywhere. Their share links keep working until they end.")
                            }
                        }
                    }
                }
                Section {
                    Button { adding = true } label: { SettingsLabel(title: "Add an account", icon: "person.badge.plus") }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Accounts")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Add", systemImage: "plus") { adding = true } }
        .sheet(isPresented: $adding, onDismiss: { Task { await load() } }) {
            NavigationStack { AccountEditor(account: nil) { await load() } }
        }
        .problem($problem)
        .task { await load() }
    }

    /// "Can look and file · only Photos, Taxes · last signed in Dec 3", as the web app's row says it.
    nonisolated static func detail(_ account: Account) -> String {
        let folders = account.folders ?? []
        return [AccountWords.role(account.role),
                folders.isEmpty ? "every folder" : "only " + folders.joined(separator: ", "),
                account.lastLogin.map { "last signed in " + AccountWords.day($0) } ?? "hasn't signed in yet"]
            .joined(separator: " · ")
    }

    private func load() async {
        await session.load($accounts) { try await $0.accounts() }
    }
}

/// A new account, or changes to one: the web app's form, in its order and words.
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
    @State private var removing = false
    @State private var problem: String?
    @State private var working = false

    var body: some View {
        CardForm {
            Section("Name they sign in with") {
                TextField("Name", text: $name).textInputAutocapitalization(.words).autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
            }
            Section("What they can do") {
                can(false, "Look at everything, change nothing")
                can(true, "Look and file (Review, moves, renames, playlists)")
            }
            Section {
                ForEach(folders, id: \.self) { folder in
                    Label {
                        Text(folder).foregroundStyle(Theme.ink)
                    } icon: {
                        Image(systemName: "folder.fill").foregroundStyle(Theme.shared.accent)
                    }
                }
                .onDelete { folders.remove(atOffsets: $0) }
                Button { choosing = true } label: { SettingsLabel(title: "Add a folder", icon: "plus") }
            } header: {
                Text("Folders")
            } footer: {
                Text(folders.isEmpty
                     ? "Leave empty for every folder. With folders, they can only search, browse and open files inside them, besides their own home folder."
                     : "They can only search, browse and open files inside these, besides their own home folder. Swipe one to take it away.")
            }
            Section {
                SecureField("Password", text: $password, prompt: .standIn(account == nil ? "Password" : "New password (leave empty to keep it)"))
                    .textContentType(.newPassword)
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel(account == nil ? "Password" : "New password, leave empty to keep it")
            } header: {
                Text("Password")
            } footer: {
                Text("At least 12 characters. Give it to them in person or in a password manager; they can change it after signing in.")
            }
            if let account {
                Section {
                    PageLink { AccountOptionsView(account: account) } label: { SettingsLabel(title: "Menu & options", icon: "slider.horizontal.3") }
                        .accessibilityIdentifier("accountOptions")
                } footer: {
                    Text("How \(account.name) has the menu and each page, and what you lock for them.")
                }
                Section {
                    Toggle(isOn: $off) { Text("Turned off (can't sign in)").foregroundStyle(Theme.ink) }
                }
                Section {
                    Button("Delete account", role: .destructive) { removing = true }
                        .confirmationDialog("Delete \(account.name)? Their files stay on the NAS.", isPresented: $removing, titleVisibility: .visible) {
                            Button("Delete the account", role: .destructive) { remove(account) }
                        } message: {
                            Text("They're signed out everywhere. Their share links keep working until they end.")
                        }
                }
            }
        }
        .scrollDismissesKeyboard(.interactively)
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

    /// One of the two things an account can do, ticked when it's the one chosen. The web app's
    /// words for each run to a line or two, so they are rows and not a picker.
    private func can(_ files: Bool, _ words: String) -> some View {
        Button { editor = files } label: {
            HStack(spacing: 8) {
                Text(words).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                Spacer(minLength: 8)
                Image(systemName: "checkmark").font(.body.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                    .opacity(editor == files ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .accessibilityAddTraits(editor == files ? .isSelected : [])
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

    private func remove(_ account: Account) {
        working = true
        Task {
            defer { working = false }
            var done = false
            problem = await session.attempt {
                try await $0.deleteAccount(account.id)
                done = true
            }
            if done {
                await changed()
                dismiss()
            }
        }
    }
}

/// When a link stops working, as a chip: quiet while there's time, amber on its last day.
private struct EndsChip: View {
    var expires: Date?

    var body: some View {
        if let expires {
            ToneChip(text: "until " + AccountWords.day(expires), tone: Words.daysUntil(expires) <= 1 ? .soon : .quiet)
        } else {
            ToneChip(text: "no end date")
        }
    }
}

/// The button on a link's row that sends the link on.
private struct SendLink: View {
    var url: String?

    var body: some View {
        if let url, let link = URL(string: url) {
            ShareLink(item: link) {
                Image(systemName: "square.and.arrow.up").foregroundStyle(Theme.shared.accent).frame(width: 36, height: 36)
            }
            .accessibilityLabel("Send the link")
        }
    }
}

/// The web app's Share links: links to one file or folder that open without signing in. The ones
/// that work come first; the ended ones are folded away under them.
struct LinksView: View {
    @Environment(Session.self) private var session
    @State private var links: Loaded<[SharedLink]> = .waiting
    @State private var problem: String?
    @State private var showsEnded = false
    @State private var ending: SharedLink?

    var body: some View {
        LoadedView(state: links, retry: load, showsWayOut: false) { shares in
            let live = shares.filter(\.live), ended = shares.filter { !$0.live }
            CardList {
                SettingsIntro(text: "Links that open one file or folder without signing in. Anyone with the link can see what it points to until it ends.")
                if live.isEmpty {
                    Section { EmptyNote(icon: "link", title: "No links yet", text: "Share a file from its page: Actions, then Share a link.") }
                } else {
                    Section {
                        ForEach(live) { link in
                            GlanceRow(icon: link.isDir == true ? "folder.fill" : "link", title: Self.name(link), detail: Self.detail(link)) {
                                EndsChip(expires: link.expiresAt)
                            } accessory: {
                                SendLink(url: link.url)
                            }
                            .swipeActions { Button("Turn off") { ending = link }.tint(Theme.critical) }
                            // The web app asks first too: whoever has the link loses it at once.
                            .confirmationDialog("Turn off this link?", isPresented: $ending.isAbout(link), titleVisibility: .visible) {
                                Button("Turn off", role: .destructive) { change { try await $0.endShare(link.id) } }
                            } message: {
                                Text("The link to \(Self.file(link)) stops working right away.")
                            }
                        }
                    } footer: {
                        Text("Share a file from its page (Actions, then Share a link). Swipe a link to turn it off: it stops working right away.")
                    }
                }
                if !ended.isEmpty {
                    Section {
                        DisclosureGroup(isExpanded: $showsEnded) {
                            ForEach(ended.prefix(50)) { link in
                                GlanceRow(icon: link.isDir == true ? "folder.fill" : "link", title: Self.name(link), detail: Self.detail(link), quiet: true)
                            }
                        } label: {
                            Text("\(ended.count) ended").foregroundStyle(Theme.muted)
                        }
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Share links")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    /// The file's or folder's own name, without the folders it's in.
    nonisolated static func file(_ link: SharedLink) -> String {
        let last = link.path.split(separator: "/").last.map(String.init) ?? ""
        return last.isEmpty ? (link.path.isEmpty ? "the main folder" : link.path) : last
    }

    /// What a link shares, as its row's name: the file or folder, and the note beside it if it has one.
    nonisolated static func name(_ link: SharedLink) -> String {
        let file = link.path.isEmpty ? "The main folder" : Self.file(link)
        guard let note = link.note, !note.isEmpty else { return file }
        return "\(file) · \(note)"
    }

    /// "opened 3 times · view only · by Ann · Documents/Lease.pdf", with how it ended in front once it has.
    nonisolated static func detail(_ link: SharedLink) -> String {
        var parts: [String] = []
        if !link.live {
            parts.append(link.revokedAt.map { "turned off " + AccountWords.day($0) } ?? link.expiresAt.map { "ended " + AccountWords.day($0) } ?? "ended")
        }
        let views = link.views ?? 0
        parts.append("opened " + Upkeep.count(views, "time", "times"))
        if link.download == false { parts.append("view only") }
        if let by = link.createdBy, !by.isEmpty { parts.append("by \(by)") }
        if !link.path.isEmpty { parts.append(link.path) }
        return parts.joined(separator: " · ")
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($links) { try await $0.shares() }
    }
}

/// The web app's Upload links: links someone without an account can put files into one folder through.
struct UploadLinksView: View {
    @Environment(Session.self) private var session
    @State private var links: Loaded<[UploadLink]> = .waiting
    @State private var problem: String?
    @State private var choosing = false
    @State private var showsEnded = false

    var body: some View {
        LoadedView(state: links, retry: load, showsWayOut: false) { uploads in
            let live = uploads.filter(\.live), ended = uploads.filter { !$0.live }
            CardList {
                SettingsIntro(text: "A link someone without an account can use to put files into one folder: a tenant's move-in photos, a contractor's invoices, papers for a lender. They can add files and nothing else, and can't see what's already there.")
                Section {
                    ForEach(live) { link in
                        GlanceRow(icon: "tray.and.arrow.up", title: link.title ?? link.folder, detail: Self.detail(link)) {
                            EndsChip(expires: link.expiresAt)
                        } accessory: {
                            SendLink(url: link.url)
                        }
                        // Not the destructive role: the list would take the row away before the answer
                        .swipeActions { Button("Turn off") { change { try await $0.endUploadLink(link.id) } }.tint(Theme.critical) }
                    }
                    Button { choosing = true } label: { SettingsLabel(title: "New upload link", icon: "plus") }
                } footer: {
                    Text(live.isEmpty
                         ? "Choose the folder the files land in. The link works for two weeks."
                         : "A new link works for two weeks. Swipe a link to turn it off: it stops working right away.")
                }
                if !ended.isEmpty {
                    Section {
                        DisclosureGroup(isExpanded: $showsEnded) {
                            ForEach(ended.prefix(50)) { link in
                                GlanceRow(icon: "tray.and.arrow.up", title: link.title ?? link.folder, detail: Self.detail(link), quiet: true)
                            }
                        } label: {
                            Text("\(ended.count) ended").foregroundStyle(Theme.muted)
                        }
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Upload links")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "Where the files land") { folder in
                change { _ = try await $0.makeUploadLink(folder: folder, title: "Send files", days: 14) }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    /// "into Inbox/Tenants · 3 files, 4.2 MB, last Dec 3 at 2:10 PM", and when it ended once it has.
    nonisolated static func detail(_ link: UploadLink) -> String {
        var parts = ["into \(link.folder)"]
        if let files = link.files, files > 0 {
            parts.append([Upkeep.count(files, "file", "files"), Words.size(link.bytes),
                          link.lastUsed.map { "last " + $0.asMoment }]
                .compactMap { $0 }.joined(separator: ", "))
        } else {
            parts.append("nothing sent yet")
        }
        if !link.live { parts.append(link.expiresAt.map { "ended " + AccountWords.day($0) } ?? "ended") }
        return parts.joined(separator: " · ")
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($links) { try await $0.uploadLinks() }
    }
}

/// The web app's "Send from your phone": the keys this account's phones send files in with, from
/// their share menu. This iPhone made its own when it signed in; it goes when the app signs out.
struct PhonesView: View {
    @Environment(Session.self) private var session
    @State private var phones: Loaded<PhoneKeys> = .waiting
    @State private var problem: String?
    @State private var removing: PhoneKeys.Row?

    var body: some View {
        // This iPhone's own key, when the one it holds is for this NAS.
        let mine = SharedStore().sending.flatMap { $0.address == session.client?.base ? $0.keyID : nil }
        LoadedView(state: phones, retry: load, showsWayOut: false) { keys in
            CardList {
                SettingsIntro(text: "Send a photo, video or file to OneNAS from the iPhone's share menu, without opening it. Each phone gets its own key, which can only add files to one folder.")
                if keys.devices.isEmpty {
                    Section { EmptyNote(icon: "iphone", title: "No phones yet", text: "A phone shows here once it has a key to send with. This app makes its own when it signs in.") }
                } else {
                    Section {
                        ForEach(keys.devices) { phone in
                            GlanceRow(icon: "iphone", title: phone.name, detail: Self.detail(phone)) {
                                if phone.id == mine { Chip(text: "this iPhone") }
                            }
                            .swipeActions {
                                // This iPhone's own key is the app's to look after: signing out here turns it off.
                                if phone.id != mine {
                                    Button("Turn off") { removing = phone }.tint(Theme.critical)
                                }
                            }
                            .confirmationDialog("Turn off sending from \(phone.name)?", isPresented: $removing.isAbout(phone), titleVisibility: .visible) {
                                Button("Turn off", role: .destructive) {
                                    Task {
                                        problem = await session.attempt { try await $0.removeDeviceKey(phone.id) }
                                        await load()
                                    }
                                }
                            } message: {
                                Text("Its shortcut stops working.")
                            }
                        }
                    } footer: {
                        Text("Swipe another phone to turn off sending from it. Signing out of the app turns off this iPhone's.")
                    }
                }
                Section {
                    WebPageRow(title: "Add a phone", icon: "plus", detail: "Makes a key and a shortcut for a phone without this app.", page: "settings/phones")
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Send from your phone")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    /// "into Inbox/Phone · 12 sent, last Dec 3 at 2:10 PM"
    nonisolated static func detail(_ phone: PhoneKeys.Row) -> String {
        var parts: [String] = []
        if let folder = phone.folder, !folder.isEmpty { parts.append("into \(folder)") }
        if let files = phone.files, files > 0 {
            parts.append(["\(files.formatted()) sent", phone.lastUsed.map { "last " + $0.asMoment }]
                .compactMap { $0 }.joined(separator: ", "))
        } else {
            parts.append("nothing sent yet")
        }
        return parts.joined(separator: " · ")
    }

    private func load() async {
        await session.load($phones) { try await $0.phones() }
    }
}

// MARK: - Add-ons

/// The web app's Add-ons page: pages for particular jobs, each on a card that says whether it's added.
struct AddonsView: View {
    @Environment(Session.self) private var session
    @State private var addons: Loaded<Addons> = .waiting
    /// Two changes can end one right after the other.
    @State private var round = Round()
    @State private var problem: String?
    /// The add-ons being added or removed: the NAS takes a while over each, and another can be asked
    /// for meanwhile.
    @State private var busy: Set<String> = []
    @State private var removing: Addon?

    var body: some View {
        LoadedView(state: addons, retry: load, showsWayOut: false) { list in
            CardList {
                SettingsIntro(text: "OneNAS keeps to what everyone needs: files, photos, music, search and backups. Add-ons add pages for particular jobs. They come from the same place as OneNAS's updates and update with it. Removing one keeps its data unless you say otherwise.")
                if let e = list.error, !e.isEmpty { Section { SettingsWarning(text: e) } }
                if let pending = list.pending, !pending.isEmpty { Section { SettingsWarning(text: Self.waiting(pending)) } }
                if list.addons.isEmpty {
                    Section { EmptyNote(icon: "puzzlepiece.extension", title: "No add-ons listed", text: "Pull down to look again.") }
                }
                ForEach(list.addons) { addon in
                    Section {
                        GlanceRow(icon: "puzzlepiece.extension", title: addon.name, detail: addon.summary ?? "", quiet: false) {
                            if addon.installed {
                                if addon.running == false { ToneChip(text: "added, not running", tone: .soon) } else { Chip(text: "added") }
                            }
                        }
                        if let more = addon.description, !more.isEmpty, more != addon.summary {
                            Text(more).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        }
                        if let p = addon.problem, !p.isEmpty { SettingsWarning(text: p) }
                        // It does nothing before it's told which AI to ask
                        if addon.id == "ai", addon.installed {
                            NavigationLink(value: Route.setting("aiaddon")) { SettingsLabel(title: "Set up the AI", icon: "sparkles") }
                        }
                        if busy.contains(addon.id) {
                            HStack(spacing: 10) { ProgressView(); Text("Working…").foregroundStyle(Theme.muted) }
                        } else if addon.installed {
                            Button("Remove", role: .destructive) { removing = addon }
                                .confirmationDialog("Remove \(addon.name)?", isPresented: $removing.isAbout(addon), titleVisibility: .visible) {
                                    Button("Remove, and keep what you entered") { change(addon.id) { try await $0.removeAddon(addon.id, deleteData: false) } }
                                    Button("Remove and delete what you entered", role: .destructive) { change(addon.id) { try await $0.removeAddon(addon.id, deleteData: true) } }
                                } message: {
                                    Text("Its pages go away. What you entered stays, in case you add it back, unless you delete it here, which can't be undone. Your files on the NAS aren't touched either way.")
                                }
                        } else {
                            Button { change(addon.id) { try await $0.addAddon(addon.id) } } label: { SettingsLabel(title: "Add", icon: "plus") }
                        }
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Add-ons")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    /// The web app's note about add-ons this NAS has data for but couldn't download.
    nonisolated static func waiting(_ names: [String]) -> String {
        let one = names.count == 1
        return "This NAS has data for \(names.joined(separator: ", ")), but OneNAS couldn't download \(one ? "that add-on" : "those add-ons") yet. Add \(one ? "it" : "them") below to see that data again."
    }

    private func change(_ id: String, _ work: @escaping (OneNASClient) async throws -> Void) {
        busy.insert(id)
        Task {
            problem = await session.attempt(work)
            await load()
            busy.remove(id)
            await session.refreshConfig()       // the menu has its pages, or has them no more
        }
    }

    private func load() async {
        await session.load($addons, round: $round) { try await $0.addons() }
    }
}
