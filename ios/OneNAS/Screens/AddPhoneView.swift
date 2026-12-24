import SwiftUI

/// A key for a phone that doesn't have this app, so it can send photos and files in from its share menu:
/// the web app's "Add a phone" (Settings, People & sharing, Send from your phone). First a name and the
/// folder its files go into. Then the key, which is shown this once, with the web's steps for the
/// shortcut that sends with it. Every account can add phones of its own.
struct AddPhoneView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var type
    /// What the NAS says to start from, or that there's no adding a phone here.
    @State private var start: Loaded<Start> = .waiting
    @State private var round = Round()
    @State private var name = "iPhone"
    @State private var folder = ""
    /// The folder has been set to the one the NAS suggests. What's chosen after that stays.
    @State private var prefilled = false
    @State private var choosing = false
    @State private var working = false
    /// The key that was made, for as long as this page is open. It's nowhere else.
    @State private var made: Made?
    /// The key has been copied, or the steps sent on: closing the page doesn't lose it.
    @State private var kept = false
    /// The steps as words, while iOS's share sheet has them.
    @State private var sharing: Steps?
    @State private var problem: String?
    @State private var said: Said?

    /// A key the NAS has just made, and the name it goes by in the list of phones.
    struct Made {
        var key: DeviceKey
        var name: String
    }

    private struct Steps: Identifiable {
        let id = UUID()
        var words: String
    }

    var body: some View {
        // One holder for both, so that a sheet, a question or what's said doesn't hang on the half that goes
        ZStack {
            if let made {
                keyPage(made)
            } else {
                LoadedView(state: start, retry: load, showsWayOut: false) { start in
                    if let note = Self.note(for: start) {
                        CardList {
                            Section { EmptyNote(icon: note.icon, title: note.title, text: note.text) }
                        }
                        .pulledDown { await load() }
                    } else {
                        form
                    }
                }
            }
        }
        .navigationTitle("Add a phone")
        .navigationBarTitleDisplayMode(.inline)
        // The way back would be the end of a key nobody has yet: Done asks. While the NAS is making one
        // there's none either: the key, or word that there may be one, would come to a page that has gone
        .navigationBarBackButtonHidden(made != nil || working)
        // The tab's own icon, tapped again, is a way back too: it would take the page and its key away
        .toolbar(made != nil || working ? .hidden : .automatic, for: .tabBar)
        .toolbar {
            if let made {
                ToolbarItem(placement: .confirmationAction) { done(made) }
            }
        }
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "Files go into") { pick($0) }
        }
        .sheet(item: $sharing) { steps in
            StepsSheet(words: steps.words) { kept = true }.presentationDetents([.medium, .large])
        }
        .problem($problem)
        .said($said)
        .task { await load() }
    }

    // ---------------------------------------------------------------- a name and a folder

    private var form: some View {
        CardForm {
            SettingsIntro(text: Self.about)
            Section {
                TextField("Name", text: $name, prompt: .standIn("iPhone"))
                    .textInputAutocapitalization(.words)
                    .autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
                    .onChange(of: name) { if name.count > Self.longest { name = String(name.prefix(Self.longest)) } }
                    .accessibilityLabel("Name")
                    .accessibilityIdentifier("phoneName")
            } header: {
                Text("Name")
            }
            // An empty footer would still take its room
            if let words = Self.ownOnly(session.config?.me) {
                Section { place } header: { Text("Files go into") } footer: { Text(words) }
            } else {
                Section { place } header: { Text("Files go into") }
            }
            Section {
                Button { add() } label: {
                    HStack(spacing: 8) {
                        if working { ProgressView().tint(Theme.shared.accentInk) }
                        Text("Next")
                    }
                    .frame(maxWidth: .infinity)
                    .contentShape(Rectangle())
                }
                .filledRow(enabled: Self.canAdd(name: name, folder: folder) && !working)
                .accessibilityIdentifier("phoneNext")
            } footer: {
                Text("Next makes the key and shows how to set the phone up. The key is shown only then.")
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .pulledDown { await load() }
        .aloud(working ? "Making the key" : "")
    }

    /// Where the files go, and the way to another folder.
    private var place: some View {
        Button { choosing = true } label: {
            SettingsValue(title: "Folder on the NAS", icon: "folder", value: folder.isEmpty ? "Choose" : folder, leads: true)
        }
        .disabled(working)
        .accessibilityIdentifier("phoneFolder")
    }

    // ---------------------------------------------------------------- the key, and what to do with it

    private func keyPage(_ made: Made) -> some View {
        let url = made.key.url, key = made.key.key
        return CardList {
            Section {
                HStack(alignment: .top, spacing: 12) {
                    IconTile(icon: "key", size: 40)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(verbatim: "The key for \(made.name)").font(.headline).foregroundStyle(Theme.ink)
                        Text(verbatim: Self.limits(name: made.name, folder: made.key.folder)).font(.subheadline).foregroundStyle(Theme.muted)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding(.vertical, 4)
                .accessibilityElement(children: .combine)
                well(key)
                Button { copy(key) } label: { SettingsLabel(title: "Copy the key", icon: "doc.on.doc") }
                    .accessibilityIdentifier("copyKey")
                Button { sharing = Steps(words: Self.instructions(name: made.name, folder: made.key.folder, url: url, key: key)) } label: {
                    SettingsLabel(title: "Send these steps to the phone", icon: "square.and.arrow.up",
                                  detail: "The key is in them: send them to that phone only.")
                }
                .accessibilityIdentifier("phoneShare")
            } footer: {
                Text(Self.easiest)
            }
            Section {
                if Self.cantReach(url) { SettingsWarning(text: Self.unreachable(url)) }
                ForEach(Array(Self.steps(url: url, key: key).enumerated()), id: \.offset) { at, step in
                    row(at + 1, step)
                }
                words(Self.then)
            } header: {
                Text("Set it up on the iPhone")
            }
            Section {
                words(Self.android)
            } header: {
                Text("On Android")
            }
        }
        .aloud("The key for \(made.name) is made. It's shown only now.")
    }

    /// The web's "Done". With the key neither copied nor sent on, it asks first: there's no way back to it.
    @ViewBuilder private func done(_ made: Made) -> some View {
        if kept {
            Button("Done") { dismiss() }.accessibilityIdentifier("phoneDone")
        } else {
            AskingButton("Done", question: "Close without the key?", detail: Self.unkept(made.name), yes: "Close without it") { dismiss() }
                .accessibilityIdentifier("phoneDone")
        }
    }

    /// One of the web's steps: its number, its words, and what's to be pasted with a button that copies it.
    /// In large type the number goes into the words: a column for it would be room they need.
    private func row(_ number: Int, _ step: [Piece]) -> some View {
        let large = type.isAccessibilitySize
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            if !large {
                Text(verbatim: "\(number).").font(.subheadline.monospacedDigit()).foregroundStyle(Theme.muted).accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(step.enumerated()), id: \.offset) { at, piece in
                    switch piece {
                    case .words(let said):
                        let spoken = at == 0 ? "Step \(number). \(Self.plain(said))" : Self.plain(said)
                        words(large && at == 0 ? "\(number). \(said)" : said).accessibilityLabel(spoken)
                    case .paste(let value, let name, let id):
                        pasting(value, name, id)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 2)
    }

    private func words(_ marked: String) -> some View {
        Text(Self.marked(marked)).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
    }

    /// Something long of which every letter counts: all of it, and it can be selected.
    private func well(_ value: String) -> some View {
        Text(verbatim: value)
            .font(.callout.monospaced())
            .foregroundStyle(Theme.ink)
            .textSelection(.enabled)
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    /// Something to paste in on the phone, with the button that copies it: beside it, or under it in
    /// large type.
    private func pasting(_ value: String, _ name: String, _ id: String) -> some View {
        let layout = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
                                              : AnyLayout(HStackLayout(alignment: .center, spacing: 8))
        return layout {
            well(value)
            Button("Copy") { copy(value) }
                .buttonStyle(.quiet)
                .controlSize(.small)
                .accessibilityLabel("Copy \(name)")
                .accessibilityIdentifier(id)
        }
    }

    // ---------------------------------------------------------------- what the page says

    /// What the page starts from.
    enum Start: Equatable {
        /// A OneNAS from before phones could send.
        case missing
        /// The NAS won't have this account add a phone, and says why.
        case refused(String)
        /// Where the files go unless another folder is chosen, and how many phones the account has.
        case ready(PhoneSetup)
    }

    /// Asks the NAS what to start from. What it refuses, or doesn't know of yet, is a way of starting and
    /// no failure: the page says so in its own words.
    nonisolated static func start(at client: OneNASClient) async throws -> Start {
        do {
            guard let setup = try await client.phoneSetup() else { return .missing }
            return .ready(setup)
        } catch APIError.notAllowed(let why) {
            return .refused(why)
        }
    }

    /// What stands in the form's place when no phone can be added: for want of a OneNAS that takes
    /// files from one, of leave, or of room for another key.
    nonisolated static func note(for start: Start) -> (icon: String, title: String, text: String)? {
        switch start {
        case .missing: ("iphone.slash", "Not on this OneNAS yet", OneNASClient.noPhonesYet)
        case .refused(let why): ("person.crop.circle", "Not for this account", why)
        case .ready(let setup): setup.isFull ? ("iphone", "No room for another phone", full) : nil
        }
    }

    /// The web's line about sending from a phone, for one that isn't this one.
    nonisolated static let about = "For a phone that doesn't have this app. It sends a photo, video or file to OneNAS from its share menu, without opening OneNAS. Each phone gets its own key, which can only add files to one folder."

    /// The NAS's own words for it, and where to do that.
    nonisolated static let full = "This account has \(PhoneSetup.most) phones, as many as it can have. Remove a device you don't use first: swipe it in the list of phones."

    /// As long as a name gets on the NAS.
    nonisolated static let longest = 60

    /// What's typed for a name, as the NAS takes it.
    nonisolated static func named(_ typed: String) -> String {
        String(typed.trimmingCharacters(in: .whitespacesAndNewlines).prefix(longest))
    }

    nonisolated static func canAdd(name: String, folder: String) -> Bool { !named(name).isEmpty && !folder.isEmpty }

    /// The one folder an account's phones can send into, with what's in it: its own, for an account that
    /// only looks or is kept to some folders. Nil for the owner and for one that files everywhere, who
    /// choose (phone.py).
    nonisolated static func ownFolder(_ me: Me?) -> String? {
        guard let me, !me.owner, me.role != "editor" || me.isLimited, let home = me.home, !home.isEmpty else { return nil }
        return home
    }

    /// Whether this account's phones may send into `folder`. Byte for byte, as the NAS compares.
    nonisolated static func mayUse(_ folder: String, me: Me?) -> Bool {
        guard let home = ownFolder(me) else { return true }
        return folder.onDisk == home.onDisk || folder.onDisk.starts(with: (home + "/").onDisk)
    }

    /// What the NAS would answer for another folder, said before anybody picks one.
    nonisolated static func ownOnly(_ me: Me?) -> String? {
        ownFolder(me).map { "Your account can send into your own folder, \($0), or a folder inside it." }
    }

    /// The clear line about what the key is good for, and how it's taken back.
    nonisolated static func limits(name: String, folder: String) -> String {
        "It can add files to \(folder) and nothing else. To take it back, turn \(name) off in the list of phones: its shortcut stops working."
    }

    /// The web says to open its page on the iPhone itself. Here the steps go there.
    nonisolated static let easiest = "Easiest is to send these steps to the phone itself, so you can copy and paste there. The key is shown only now."

    /// What Done asks when the key would be gone with the page.
    nonisolated static func unkept(_ name: String) -> String {
        "It's shown only now, and it hasn't been copied or sent on. To get another one, turn \(name) off in the list of phones and add it again."
    }

    /// Said after what went wrong when the NAS may have made a key all the same: its answer never came.
    nonisolated static func mayHaveMade(_ name: String) -> String {
        "It may have made a key all the same, one that nobody has: if \(name) is in the list of phones now, turn it off there."
    }

    /// The NAS names an address that only the computer it runs on can use, as the web checks for it.
    nonisolated static func cantReach(_ url: String) -> Bool {
        for start in ["http://", "https://"] where url.hasPrefix(start) {
            let rest = url.dropFirst(start.count)
            return rest.hasPrefix("localhost") || rest.hasPrefix("127.")
        }
        return false
    }

    nonisolated static func unreachable(_ url: String) -> String {
        "The phone can't reach \(url). Open OneNAS by the address the phone uses, then add the phone again."
    }

    /// A piece of one of the web's steps.
    enum Piece: Equatable, Sendable {
        /// Its words, with ** around what the web has in bold.
        case words(String)
        /// Something to paste in on the phone, what VoiceOver calls the button that copies it, and what
        /// the UI tests know that button by.
        case paste(String, name: String, id: String)
    }

    /// What the header is called, and what goes into it: the key with a word before it.
    nonisolated static let header = "Authorization"
    nonisolated static func value(with key: String) -> String { "Bearer " + key }

    /// The web's seven steps for the shortcut, in its words, with the address the phone sends to and the key.
    nonisolated static func steps(url: String, key: String) -> [[Piece]] {
        [
            [.words("Open the **Shortcuts** app and tap **+**. Name it **Send to OneNAS**.")],
            [.words("Tap the **ⓘ** and turn on **Show in Share Sheet**.")],
            [.words("Add the action **Repeat with Each**. It fills in **Shortcut Input**.")],
            [.words("Inside the repeat, add **Get Contents of URL**, and paste this as the URL:"),
             .paste(url, name: "the address", id: "copyAddress")],
            [.words("Tap the arrow to show more. Set **Method** to **POST**.")],
            [.words("Under **Headers**, add one named"), .paste(header, name: "the header's name", id: "copyHeader"),
             .words("with the value"), .paste(value(with: key), name: "the header's value, with the key", id: "copyValue")],
            [.words("Set **Request Body** to **Form**. Tap **Add new field**, choose **File**, type `file` as its key, and pick **Repeat Item** as its value.")],
        ]
    }

    /// The web's words under its steps.
    nonisolated static let then = "Then in Photos or Files: **Share → Send to OneNAS**. iPhone asks once whether it may connect. Away from home, the phone needs a way in, like Tailscale (the Remote access add-on)."

    /// The web has steps for an iPhone only. This is what the NAS takes from anything that can send to it
    /// (phone.py), which is all there is to say for every Android app at once.
    nonisolated static let android = "Android has no Shortcuts app. An app that can send what's shared with it as a web request does the same there: a **POST** to the address in step 4, with the header and its value from step 6, and the file as a form's field named `file`."

    /// The bold and the code of the web's words.
    nonisolated static func marked(_ words: String) -> AttributedString {
        (try? AttributedString(markdown: words, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(words)
    }

    /// The same as plain words, for what's sent on and for VoiceOver. What's to be typed letter for
    /// letter stands in quotes there.
    nonisolated static func plain(_ words: String) -> String {
        let marked = marked(words)
        return marked.runs.map { run in
            let piece = String(marked[run.range].characters)
            return run.inlinePresentationIntent?.contains(.code) == true ? "“\(piece)”" : piece
        }.joined()
    }

    /// All of it as plain words, to send to the phone that's being set up: there the address and the key
    /// are pasted in, not typed off another screen. Each of them has a line to itself, to be picked up whole.
    nonisolated static func instructions(name: String, folder: String, url: String, key: String) -> String {
        var lines = ["Send to OneNAS from the share menu: setting up \(name)", "",
                     "The key in step 6 can only add files to \(folder). Whoever has it can do that, so keep these steps to yourself.", ""]
        if cantReach(url) { lines += [unreachable(url), ""] }
        lines.append("On an iPhone:")
        for (at, step) in steps(url: url, key: key).enumerated() {
            for (part, piece) in step.enumerated() {
                switch piece {
                case .words(let said): lines.append(part == 0 ? "\(at + 1). \(plain(said))" : plain(said))
                case .paste(let value, _, _): lines.append(value)
                }
            }
        }
        lines += ["", plain(then), "", "On Android:", plain(android)]
        return lines.joined(separator: "\n")
    }

    // ---------------------------------------------------------------- doing it

    private func load() async {
        // With a key on the page there's nothing to start from any more
        guard made == nil else { return }
        await session.load($start, round: $round) { try await Self.start(at: $0) }
        if !prefilled, case .ready(let setup)? = start.value {
            prefilled = true
            folder = setup.folder
        }
    }

    /// A folder was chosen. One this account's phones can't send into isn't taken, and why is said once the
    /// sheet has gone: what comes up while it's still closing may never be seen.
    private func pick(_ picked: String) {
        let me = session.config?.me
        guard !Self.mayUse(picked, me: me) else { return folder = picked }
        Task {
            try? await Task.sleep(for: .milliseconds(600))
            problem = Self.ownOnly(me)
        }
    }

    private func add() {
        guard Self.canAdd(name: name, folder: folder), !working else { return }
        let named = Self.named(name), into = folder, asked = session.client
        working = true
        Task {
            var key: DeviceKey?
            let why = await session.attempt(inDoubt: Self.mayHaveMade(named)) {
                key = try await $0.addPhone(named: named, into: into)
            }
            working = false
            // Signed out meanwhile, or in to another NAS: a key of that one's isn't this page's
            guard session.client === asked else { return }
            problem = why
            if let key {
                made = Made(key: key, name: named)
            } else {
                // It may have said that there are too many now
                await load()
            }
        }
    }

    private func copy(_ value: String) {
        UIPasteboard.general.string = value
        if let made, value.contains(made.key.key) { kept = true }
        said = Said("Copied")
    }
}

/// iOS's share sheet for the steps as plain words: Messages, Mail, AirDrop, Notes. It says whether they
/// went anywhere, which a ShareLink doesn't.
private struct StepsSheet: UIViewControllerRepresentable {
    var words: String
    /// They went somewhere: the sheet wasn't just closed.
    var sent: @MainActor () -> Void

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let sheet = UIActivityViewController(activityItems: [words], applicationActivities: nil)
        let sent = sent
        sheet.completionWithItemsHandler = { @Sendable _, went, _, _ in
            if went { Task { @MainActor in sent() } }
        }
        return sheet
    }

    func updateUIViewController(_ sheet: UIActivityViewController, context: Context) {}
}
