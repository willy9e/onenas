import SwiftUI

/// The cloud drives OneNAS copies onto the NAS: the web app's Settings, Connections, Cloud drives.
/// Each says how its last copy went, and is tested or removed here; all of them are copied now, or
/// every so many hours. One is added with a token that rclone makes on a computer, which is the one
/// step of it a phone can't do: the page says how, in the web app's words. The owner's.
struct CloudDrivesView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var answer: Loaded<Answer> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    @State private var said: Said?
    /// The drives the NAS is looking into, by name. It gives each a minute, and another can be asked
    /// about meanwhile.
    @State private var testing: Set<String> = []
    /// How each one's test went, for as long as the page is up.
    @State private var tested: [String: Tested] = [:]
    @State private var removing: Set<String> = []
    /// "Copy now" is on its way to the NAS.
    @State private var asking = false
    /// When a copy was last asked for here. The NAS starts within the minute: the page looks on
    /// until it has, and then until it's done.
    @State private var copyAsked: Date?
    /// The hours between copies as they're typed, until they're saved.
    @State private var hours: String?
    @State private var savingHours = false
    /// The drive that's being put together in the form.
    @State private var new = CloudDrives.New()
    @State private var adding = false

    /// What the NAS said when it was asked for its cloud drives.
    enum Answer: Equatable, Sendable {
        case here(Shown)
        /// It's a OneNAS from before it had any.
        case missing
        /// Not for this account, in the NAS's words.
        case refused(String)
    }

    struct Shown: Equatable, Sendable {
        var standing: CloudDrives.Standing
        /// How many hours pass between one copy and the next. Nil when the NAS didn't say: then
        /// there's nothing here to change it from.
        var hours: Int?
    }

    /// Until the NAS has said who this is, assume so: it refuses everyone else by itself.
    private var owner: Bool { session.config?.me.owner ?? true }
    private var isCopying: Bool {
        if case .here(let shown)? = answer.value, shown.standing.cloudRunning == true { true } else { copyAsked != nil }
    }

    var body: some View {
        LoadedView(state: owner ? answer : .here(.refused(Self.ownersOnly)), retry: load, showsWayOut: false) { answer in
            switch answer {
            case .here(let shown): page(shown)
            case .missing: lacking
            case .refused(let words): others(words)
            }
        }
        .navigationTitle("Cloud drives")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .said($said)
        .task { await load() }
        // While a copy is under way or about to be, what the list says is changing
        .keepsCurrent(every: 5, while: isCopying) { await load() }
        .task(id: copyAsked) {
            guard copyAsked != nil else { return }
            // The NAS looks once a minute for what was asked of it. One that never starts isn't waited for longer
            try? await Task.sleep(for: .seconds(120))
            if !Task.isCancelled { copyAsked = nil }
        }
    }

    private func page(_ shown: Shown) -> some View {
        let drives = shown.standing.cloud ?? []
        return CardForm {
            SettingsIntro(text: Self.intro)
            if shown.standing.hasRclone != true {
                Section {
                    SettingsWarning(text: "rclone isn't in this OneNAS image yet. Update OneNAS, then come back.")
                    NavigationLink(value: Route.setting("updates")) { SettingsLabel(title: "Updates", icon: "arrow.down.circle") }
                }
            }
            if drives.isEmpty {
                Section { SettingsNote(text: "No cloud drives yet.") }
            } else {
                ForEach(drives) { drive in
                    Section { rows(drive) }
                }
                Section { copying(shown) }
            }
            Section { form } header: { Text("Add a cloud drive") }
        }
        .scrollDismissesKeyboard(.interactively)
        .pulledDown { await load() }
    }

    // ---------------------------------------------------------------- for an older NAS, or another account

    nonisolated static let intro = "Copy Google Drive, Dropbox or OneDrive onto the NAS so it's searched, filed and backed up with everything else. It's one-way: files are added and updated on the NAS, and nothing is ever deleted (on the NAS or in the cloud). Google Drive is connected read-only."
    nonisolated static let ownersOnly = "Your account can't do that. Ask the owner."

    private var lacking: some View {
        Upkeep.Scroll(most: 760) {
            EmptyNote(icon: "icloud", title: "Your OneNAS doesn't have this yet", text: "Cloud drives come with an update of OneNAS.") {
                TextLink("Updates", to: .setting("updates"))
            }
        }
        .pulledDown { await load() }
    }

    private func others(_ words: String) -> some View {
        Upkeep.Scroll(most: 760) {
            EmptyNote(icon: "lock", title: "Only the owner can set up cloud drives", text: words)
        }
    }

    // ---------------------------------------------------------------- a drive

    /// The service, the one folder of it that's copied if it isn't all of it, and where on the NAS it lands.
    nonisolated static func line(_ drive: CloudDrives.Drive) -> String {
        let service = drive.label ?? CloudDrives.kinds.first { $0.id == drive.type }?.name ?? drive.type ?? ""
        let folder = drive.folder ?? "", dest = drive.dest ?? ""
        let from = folder.isEmpty ? service : "\(service) · /\(folder)"
        return dest.isEmpty ? from : "\(from) → \(dest)"
    }

    /// What becomes of a drive's files when it's removed. Up to 0.23.19 a file that was on its way stayed there cut off, under
    /// its own name, and nothing said so: a newer OneNAS puts it in the Trash and writes down which it was.
    nonisolated static func staying(copying: Bool, on nas: ServerConfig?) -> String {
        "Files already copied stay on the NAS." + (copying && nas?.isAtLeast("0.23.20") == true
            ? " A copy is running now: a file that's on its way goes to the Trash as far as it has come, and Activity, under Security, says which. Look there before you delete anything in the cloud." : "")
    }

    /// How a drive's last copy went, in the web app's words, and whether it went wrong.
    nonisolated static func status(_ status: CloudDrives.Status?, now: Date = .now) -> (words: String, failed: Bool) {
        guard let status else { return ("Not copied yet", false) }
        if status.cut == true {
            return ("The last copy was cut short when OneNAS was restarted, and begins again by itself. Until that one is through, a file that was on its way can be here only in part", false)
        }
        guard status.ok else { return ("Last copy failed: \(status.error ?? "")", true) }
        let files = Upkeep.count(status.copied, "new or changed file", "new or changed files")
        // The NAS always says when. Without that, "never" as on the web would be wrong: it did copy
        let part = status.part ?? []
        let rest = (status.more == true ? ". That isn't all of it yet: the next copy goes on with the rest" : "")
            + (part.isEmpty ? "" : ". Only a part of \(part.joined(separator: ", ")) is here until then")
        guard let at = Upkeep.moment(status.at) else { return ("Last copy: \(files)\(rest)", false) }
        return ("Last copy \(Upkeep.ago(at, now: now)): \(files)\(rest)", false)
    }

    /// What the NAS found when it looked into a drive.
    nonisolated static func words(for tested: Tested) -> String {
        let message = tested.message ?? ""
        if tested.ok { return message.isEmpty ? "Connected" : message }
        return message.isEmpty ? "Failed" : "Failed: \(message)"
    }

    @ViewBuilder private func rows(_ drive: CloudDrives.Drive) -> some View {
        let status = Self.status(drive.status)
        GlanceRow(icon: "icloud", title: drive.name, detail: Self.line(drive))
        if status.failed {
            SettingsWarning(text: status.words)
        } else {
            Text(status.words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
        if removing.contains(drive.name) {
            HStack(spacing: 10) { ProgressView(); Text("Working…").foregroundStyle(Theme.muted) }
        } else {
            let busy = testing.contains(drive.name)
            Button { test(drive) } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: "Test", icon: "checkmark.circle")
                    Spacer(minLength: 8)
                    if busy { ProgressView() }
                }
            }
            .disabled(busy)
            .accessibilityLabel("Test \(drive.name)")
            .accessibilityIdentifier("cloudTest")
            if let result = tested[drive.name] { outcome(Self.words(for: result), ok: result.ok) }
            AskingButton("Remove", question: "Stop copying \(drive.name)?", detail: Self.staying(copying: isCopying, on: session.config),
                         yes: "Stop copying", role: .destructive) { remove(drive) }
                .disabled(busy)
                .accessibilityLabel("Remove \(drive.name)")
                .accessibilityIdentifier("cloudRemove")
        }
    }

    /// How a test went, in the NAS's words. On the web it's said in passing; here it stays to be read.
    private func outcome(_ words: String, ok: Bool) -> some View {
        Label {
            Text(words).font(.footnote).foregroundStyle(ok ? Theme.ink : Theme.warn).fixedSize(horizontal: false, vertical: true)
        } icon: {
            Image(systemName: ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundStyle(ok ? Theme.good : Theme.caution)
        }
        .aloud(words)
    }

    private func test(_ drive: CloudDrives.Drive) {
        let asked = session.client
        testing.insert(drive.name)
        tested[drive.name] = nil
        Task {
            var result: Tested?
            let why = await session.attempt { result = try await $0.testCloudDrive(drive.name) }
            testing.remove(drive.name)
            // An answer for a NAS that's been left meanwhile is nobody's
            guard session.client === asked else { return }
            tested[drive.name] = result
            if let why { problem = why }
        }
    }

    private func remove(_ drive: CloudDrives.Drive) {
        let asked = session.client
        removing.insert(drive.name)
        Task {
            let why = await session.attempt(inDoubt: "It may be removed all the same: look at the list.") { try await $0.removeCloudDrive(drive.name) }
            if session.client === asked {
                if let why { problem = why }
                tested[drive.name] = nil
                await load()
            }
            removing.remove(drive.name)
        }
    }

    // ---------------------------------------------------------------- copying

    nonisolated static let hourRange = 1...168

    /// What's in the field of hours can't be saved, or not yet: nothing, or no number the NAS takes.
    nonisolated static func isUnfinished(_ typed: String?) -> Bool {
        guard let typed else { return false }
        return UnsavedSettings.number(typed, in: hourRange) == nil
    }

    /// The hours to save: what was typed, once it's a number the NAS takes and another than it has.
    nonisolated static func hoursToSave(_ typed: String?, now: Int) -> Int? {
        guard let typed, let number = UnsavedSettings.number(typed, in: hourRange), number != now else { return nil }
        return number
    }

    @ViewBuilder private func copying(_ shown: Shown) -> some View {
        let running = shown.standing.cloudRunning == true
        Button { copyNow() } label: {
            HStack(spacing: 8) {
                SettingsLabel(title: running ? "Copying…" : "Copy now", icon: "arrow.triangle.2.circlepath")
                Spacer(minLength: 8)
                if running || asking { ProgressView() }
            }
        }
        .disabled(running || asking)
        .accessibilityIdentifier("cloudCopyNow")
        if let now = shown.hours { every(now) }
    }

    /// "Copies every 6 hours", with the number to type over. On the web it's saved with the rest of
    /// the page; here it has a Save of its own, which shows once there's another number to save.
    @ViewBuilder private func every(_ now: Int) -> some View {
        let large = typeSize.isAccessibilitySize
        VStack(alignment: .leading, spacing: 5) {
            if large { Text("Copies every").foregroundStyle(Theme.ink).accessibilityHidden(true) }
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if !large { Text("Copies every").foregroundStyle(Theme.ink).accessibilityHidden(true) }
                TextField("Hours", text: Binding(get: { hours ?? String(now) }, set: { text in
                    // A field gives what it holds again when it's tapped or left: nothing was typed
                    if text != (hours ?? String(now)) { hours = text }
                }), prompt: .standIn("1 to 168"))
                .keyboardType(.numberPad)
                .multilineTextAlignment(large ? .leading : .trailing)
                .foregroundStyle(Theme.ink)
                .accessibilityLabel("Hours between one copy and the next")
                Text("hours").foregroundStyle(Theme.muted).accessibilityHidden(true)
            }
            if Self.isUnfinished(hours) {
                let wanted = "Type a number from \(Self.hourRange.lowerBound) to \(Self.hourRange.upperBound)."
                Text(wanted).font(.caption).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true).aloud(wanted)
            }
        }
        .padding(.vertical, 2)
        .disabled(savingHours)
        if let wanted = Self.hoursToSave(hours, now: now) {
            Button { save(hours: wanted) } label: {
                HStack(spacing: 8) {
                    if savingHours { ProgressView().tint(Theme.shared.accentInk) }
                    Text("Save")
                }
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
            }
            .filledRow(enabled: !savingHours)
            .accessibilityIdentifier("cloudSaveHours")
        }
    }

    private func copyNow() {
        let asked = session.client
        asking = true
        Task {
            var went = false
            let why = await session.attempt {
                try await $0.copyCloudDrivesNow()
                went = true
            }
            asking = false
            guard session.client === asked else { return }
            if let why { problem = why }
            if went {
                said = Said("Copying in the background. New files show up as they arrive.")
                copyAsked = .now
            }
            await load()
        }
    }

    private func save(hours wanted: Int) {
        let asked = session.client
        savingHours = true
        Task {
            var went = false
            let why = await session.attempt {
                try await $0.copyCloudDrives(everyHours: wanted)
                went = true
            }
            if session.client === asked {
                if let why { problem = why }
                await load()
                if went {
                    hours = nil
                    said = Said("Saved")
                }
            }
            savingHours = false
        }
    }

    // ---------------------------------------------------------------- adding one

    /// Where a new drive lands when nothing else is said: what stands in the empty field.
    nonisolated static func landing(_ new: CloudDrives.New) -> String { "Cloud/\(new.called.isEmpty ? "<name>" : new.called)" }

    /// Whether there's enough in the form to ask the NAS with. What's wrong with a name or a token
    /// the NAS says in its own words.
    nonisolated static func canAdd(_ new: CloudDrives.New) -> Bool {
        !new.called.isEmpty && !new.token.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// What's said once a drive is added, by how the look into it went: the web app's words. With no
    /// answer to that from the NAS, `error` says why not.
    nonisolated static func added(_ tested: Tested?, error: String? = nil) -> (words: String, ok: Bool) {
        let message = tested?.message ?? error ?? ""
        guard tested?.ok == true else { return (message.isEmpty ? "Added, but the test failed." : "Added, but the test failed: \(message)", false) }
        return (message.isEmpty ? "Added. Starting the first copy." : "Added. \(message). Starting the first copy.", true)
    }

    /// Under the field for the token: a phone can't make one, and there are two ways round that.
    nonisolated static let tokenNote = "It's made on a computer, as the steps above say. Copied on a Mac that's signed in with your Apple Account, it can be pasted here. Or add the drive on that computer, in OneNAS in its browser."

    /// The drive is there and answers, and the NAS couldn't be asked to copy it for the first time.
    nonisolated static func added(butNotCopied why: String) -> String {
        "Added, but the first copy didn't start: \(why) Tap Copy now to start it."
    }

    @ViewBuilder private var form: some View {
        steps
        if let install = URL(string: "https://rclone.org/install/") {
            Link(destination: install) {
                HStack(spacing: 8) {
                    SettingsLabel(title: "How to install rclone", icon: "safari", detail: "rclone.org/install")
                    Spacer(minLength: 8)
                    Image(systemName: "arrow.up.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted.opacity(0.7))
                        .accessibilityHidden(true)
                }
                .contentShape(Rectangle())
            }
            .accessibilityHint("Opens in a browser")
        }
        Group {
            field("Name") {
                TextField("Name", text: $new.name, prompt: .standIn("Google Drive"))
                    .autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel("Name")
                    .accessibilityIdentifier("cloudName")
            }
            field("Service") {
                ChoiceMenu(name: "Service", now: CloudDrives.kinds.first { $0.id == new.type }?.name ?? new.type) {
                    Picker("Service", selection: $new.type) {
                        ForEach(CloudDrives.kinds, id: \.id) { Text($0.name).tag($0.id) }
                    }
                }
            }
            field("Only this folder in the cloud (optional)") {
                TextField("Only this folder in the cloud", text: $new.folder, prompt: .standIn("everything"))
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel("Only this folder in the cloud (optional)")
            }
            field("Into this NAS folder") {
                TextField("Into this NAS folder", text: $new.dest, prompt: .standIn(Self.landing(new)))
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel("Into this NAS folder")
            }
            field("Token from rclone", note: Self.tokenNote) {
                WordsEditor(name: "Token from rclone", text: $new.token, hint: "{\"access_token\":\"…\",\"token_type\":\"Bearer\",…}", least: 90)
                    .font(.footnote.monospaced())
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .accessibilityIdentifier("cloudToken")
            }
        }
        .disabled(adding)
        Button { add() } label: {
            HStack(spacing: 8) {
                if adding { ProgressView().tint(Theme.shared.accentInk) }
                Text(adding ? "Checking…" : "Add cloud drive")
            }
            .frame(maxWidth: .infinity)
            .contentShape(Rectangle())
        }
        .filledRow(enabled: !adding && Self.canAdd(new))
        .accessibilityIdentifier("cloudAdd")
    }

    /// The web app's three steps to a token. They're for a computer: rclone opens a browser to sign
    /// in to the cloud drive with, and prints the token in a terminal.
    private var steps: some View {
        VStack(alignment: .leading, spacing: 8) {
            step(1, Text("On any computer with a web browser, install rclone (Mac: \(code("brew install rclone")); Windows: \(code("winget install Rclone.Rclone")))."))
            step(2, Text("In a terminal run \(code("rclone authorize \"drive\"")) (or \(code("\"dropbox\"")), or \(code("\"onedrive\""))) and sign in when the browser opens."))
            step(3, Text("Copy the token it prints (it starts with \(code("{"))) and paste it below."))
        }
        .padding(.vertical, 2)
    }

    private func step(_ number: Int, _ words: Text) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(number).").monospacedDigit().foregroundStyle(Theme.muted)
            words.foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
        }
        .font(.footnote)
        .accessibilityElement(children: .combine)
    }

    /// Something to type on the computer, letter for letter.
    private func code(_ text: String) -> Text { Text(text).font(.footnote.monospaced()) }

    /// A field with its name over it, as the web app's form has them, and its small print under.
    private func field(_ label: String, note: String = "", @ViewBuilder _ control: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            control()
            if !note.isEmpty { Text(note).font(.caption).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
        }
        .padding(.vertical, 2)
    }

    /// Adds the drive in the form, then does what the web app does next: has the NAS look into it,
    /// and starts the first copy when that went well.
    private func add() {
        let asked = session.client, new = self.new
        adding = true
        Task {
            defer { adding = false }
            var isAdded = false
            let why = await session.attempt(inDoubt: "It may have been added all the same: look at the list before you try again.") {
                try await $0.addCloudDrive(new)
                isAdded = true
            }
            // An answer for a NAS that's been left meanwhile is nobody's
            guard session.client === asked else { return }
            guard isAdded else {
                if let why { problem = why }
                return await load()
            }
            var result: Tested?
            let untested = await session.attempt { result = try await $0.testCloudDrive(new.called) }
            guard session.client === asked else { return }
            let outcome = Self.added(result, error: untested)
            var unasked: String?
            if outcome.ok { unasked = await session.attempt { try await $0.copyCloudDrivesNow() } }
            guard session.client === asked else { return }
            await load()
            self.new = CloudDrives.New()
            tested[new.called] = result
            if let unasked {
                problem = Self.added(butNotCopied: unasked)
            } else if outcome.ok {
                said = Said(outcome.words)
                copyAsked = .now
            } else {
                // Not in passing: the drive is there, and what's wrong with it is to be read
                problem = outcome.words
            }
        }
    }

    // ---------------------------------------------------------------- loading

    /// The hours between copies among the NAS's settings. Nil when it isn't there, or is no number of
    /// hours the NAS would take back: then there's nothing to show, or to save another beside.
    nonisolated static func hours(in settings: [String: J]) -> Int? {
        guard let number = settings["cloud_interval_hours"]?.number,
              number >= Double(hourRange.lowerBound), number <= Double(hourRange.upperBound) else { return nil }
        return Int(number)
    }

    /// The drives, and with them how often they're copied, which is one of the NAS's settings: the
    /// page does without it when those can't be read.
    nonisolated static func read(from client: OneNASClient) async throws -> Answer {
        do {
            async let settings = client.nasSettings()
            let standing = try await client.cloudDrives()
            guard standing.cloud != nil else { return .missing }
            return .here(Shown(standing: standing, hours: hours(in: (try? await settings)?.values ?? [:])))
        } catch APIError.notAllowed(let words) {
            return .refused(words)
        } catch where Volumes.isLacking(error) {
            return .missing
        }
    }

    private func load() async {
        guard owner else { return }
        await session.load($answer, round: $round) { try await Self.read(from: $0) }
    }
}
