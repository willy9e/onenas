import SwiftUI
import UniformTypeIdentifiers

/// The settings file: one file with the NAS's settings and what was made in it (filing rules, saved
/// searches, Review views, properties, playlists), to keep somewhere or to load into a OneNAS. It's the
/// web app's Settings, Backups, "Settings file": the file goes to Files or to the share sheet from here,
/// and one to load is picked from Files. Before a file is loaded the NAS says what that would change,
/// and nothing is changed without the account's password. For the owner.
struct SettingsFileView: View {
    @Environment(Session.self) private var session
    /// The file is to have the passwords and keys in it too.
    @State private var secrets = false
    @State private var phrase = ""
    @State private var again = ""
    @FocusState private var focus: Field?
    /// Why the passphrase won't do, once the download was asked for with it.
    @State private var hint: String?
    @State private var making = false
    /// The file as it came from the NAS, until it's saved somewhere.
    @State private var made: Made?
    @State private var saving = false
    @State private var sharing: Shared?
    @State private var picking = false
    /// The file that was picked is being read, and the NAS asked what it would change: its name.
    @State private var reading: String?
    /// Another file may be picked, or another way to load it, before the NAS has answered for the last.
    @State private var planRound = Round()
    @State private var picked: Picked?
    /// The NAS is being asked again about the file that's picked.
    @State private var replanning = false
    /// The passphrase being typed for the file's passwords and keys.
    @State private var opening = ""
    @State private var openNote: OpenNote?
    /// Why the file can't be loaded, or the NAS couldn't be asked about it.
    @State private var trouble: String?
    @State private var loading = false
    /// What the password is being asked for, and what has been typed of it.
    @State private var question: Question?
    @State private var password = ""
    /// The NAS has no settings files: it's from before them.
    @State private var tooOld = false
    @State private var problem: String?
    @State private var said: Said?

    enum Field: Hashable, Sendable { case phrase, again, opening }

    /// The web's words, but for two things that aren't so here: how OneNAS looks is a browser's own, and
    /// isn't in a file made on an iPhone, and no backups stand above on this page.
    nonisolated static let intro = "One file with your settings, filing rules, saved searches, Review views, properties and playlists: to keep somewhere safe, or to load into a new or rebuilt OneNAS. It has no files and no history (the backups have those). Every backup also keeps one of these, without passwords and keys."
    nonisolated static let noLook = "How OneNAS looks in a browser isn't in a file made here. Download it in that browser to keep that too."
    nonisolated static let secretsLabel = "Include passwords and keys (mail, Immich, GitHub, calendar link…), locked with a passphrase"
    nonisolated static let phraseLabel = "Passphrase for this file (8+ characters; you'll need it to load them)"
    nonisolated static let lockedLabel = "This file has passwords and keys. Its passphrase, to load them too (optional):"
    nonisolated static let keepPhrase = "Keep the passphrase with it, somewhere else."
    nonisolated static let tooBig = "That file is too big to be a OneNAS settings file"
    nonisolated static let unreadable = "This iPhone couldn't read that file. If it's in iCloud, that needs an internet connection."
    /// The NAS took the passphrase, and found nothing locked with it.
    nonisolated static let nothingLocked = "That passphrase opens it, but there are no passwords or keys in it."
    nonisolated static let merges = "Add the file's rules, searches, properties and playlists to the ones here"
    nonisolated static let replaces = "Replace rules, searches, properties and playlists with the file's"
    /// The two ways are about the rest: each setting in the file goes over the one here with both.
    nonisolated static let settingsGo = "Settings come from the file either way."
    /// The most a settings file can be, as the web and the NAS have it.
    nonisolated static let most = 5_000_000
    /// The longest passphrase the NAS takes.
    nonisolated static let longest = 256

    /// Why there's nothing to do here: the account isn't the owner's, or the NAS has turned out to be
    /// too old. The page asks the NAS for nothing until something is pressed, so that shows only then.
    private var shut: Offsite.Shut? {
        if let known = Offsite.Shut.before(asking: session.config?.me) { return known }
        return tooOld ? .tooOld : nil
    }

    var body: some View {
        ZStack {
            if let shut {
                Offsite.ShutNote(why: shut)
            } else {
                Upkeep.Scroll(most: 760) {
                    Offsite.Intro(Self.intro)
                    // Each card has its own of iOS's file pickers: of two on one view, only one opens
                    VStack(alignment: .leading, spacing: 12) { keeping }
                        .card()
                        .fileMover(isPresented: $saving, file: made?.copy.file) { result in
                            switch result {
                            case .success: saved()
                            case .failure(let error): problem = error.localizedDescription
                            }
                        }
                    VStack(alignment: .leading, spacing: 12) { bringing }
                        .card()
                        .fileImporter(isPresented: $picking, allowedContentTypes: [.json]) { result in
                            switch result {
                            case .success(let file): read(file)
                            case .failure(let error): problem = error.localizedDescription
                            }
                        }
                }
                .scrollDismissesKeyboard(.interactively)
            }
        }
        .navigationTitle("Settings file")
        .problem($problem)
        .said($said)
        .sheet(item: $sharing) { shared in
            ShareSheet(files: [shared.file]) { handed(shared) }.presentationDetents([.medium, .large])
        }
        .alert(question?.title ?? "", isPresented: Binding(get: { question != nil }, set: { if !$0 { question = nil } }), presenting: question) { what in
            SecureField("Your OneNAS password", text: $password)
            Button(what.yes, role: what.replaces ? .destructive : nil) { confirmed(what) }.disabled(password.isEmpty)
            Button("Cancel", role: .cancel) { password = "" }
        } message: { what in
            Text(what.text)
        }
    }

    // ---------------------------------------------------------------- a file to keep

    /// The file as it came from the NAS, in a folder of its own on this iPhone until it's saved somewhere.
    /// It goes with the page: with passwords and keys in it, it isn't to stay behind.
    struct Made {
        let copy: BackupCopy
        var hasSecrets: Bool
        /// It was handed to another app or another device with the share sheet.
        var handed = false
    }

    /// The file that the share sheet is open for.
    private struct Shared: Identifiable {
        let id = UUID()
        var file: URL
        var hasSecrets: Bool
    }

    @ViewBuilder private var keeping: some View {
        if let made {
            unsaved(made)
        } else {
            Toggle(isOn: $secrets) {
                Text(Self.secretsLabel).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            }
            .tint(Theme.shared.track)
            .disabled(making)
            .accessibilityIdentifier("settingsFileSecrets")
            .onChange(of: secrets) { _, on in
                hint = nil
                // A passphrase that's no longer wanted isn't left lying in a field nobody sees
                if !on { (phrase, again) = ("", "") }
            }
            if secrets {
                DoorField(label: Self.phraseLabel, focused: focus == .phrase, focus: { focus = .phrase }) {
                    SecureField("", text: $phrase)
                        .focused($focus, equals: .phrase)
                        .submitLabel(.next)
                        .onSubmit { focus = .again }
                        .accessibilityIdentifier("settingsFilePhrase")
                        // As on the web: saying yes to passwords and keys leads straight to the passphrase
                        .onAppear { focus = .phrase }
                        .onChange(of: phrase) {
                            hint = nil
                            phrase = Self.fitting(phrase)
                        }
                }
                DoorField(label: "Type it again", focused: focus == .again, focus: { focus = .again }) {
                    SecureField("", text: $again)
                        .focused($focus, equals: .again)
                        .submitLabel(.done)
                        .accessibilityIdentifier("settingsFilePhraseAgain")
                        .onChange(of: again) {
                            hint = nil
                            again = Self.fitting(again)
                        }
                }
                if let hint { DoorNote(icon: "exclamationmark.circle", text: hint) }
            }
            Button(action: download) { Label("Download settings file", systemImage: "arrow.down.circle") }
                .buttonStyle(.primary)
                .disabled(making)
                .accessibilityIdentifier("settingsFileDownload")
            if making { Offsite.Waiting("Downloading…") }
            Offsite.Small(Self.noLook)
        }
    }

    @ViewBuilder private func unsaved(_ made: Made) -> some View {
        let name = made.copy.file.lastPathComponent, note = Self.note(handed: made.handed)
        VStack(alignment: .leading, spacing: 3) {
            Text(name).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
            Text(note).font(.footnote).foregroundStyle(made.handed ? Theme.muted : Theme.warn)
            if made.hasSecrets { Text(Self.keepPhrase).font(.footnote).foregroundStyle(Theme.muted) }
        }
        .wordsColumn()
        .accessibilityElement(children: .combine)
        .aloud("\(name). \(note)")
        Flow {
            Button("Save it…") { saving = true }
                .buttonStyle(.primary)
                .accessibilityIdentifier("settingsFileSave")
            Button("Share…") { sharing = Shared(file: made.copy.file, hasSecrets: made.hasSecrets) }
                .buttonStyle(.quiet)
                .accessibilityIdentifier("settingsFileShare")
            if made.handed {
                Button("Don't keep it") { self.made = nil }
                    .buttonStyle(.quiet)
            } else {
                // Nothing else has it yet: asked first, as before anything is removed
                AskingButton("Don't keep it", question: Self.unkept(name).question, detail: Self.unkept(name).detail, yes: "Remove it", role: .destructive) {
                    self.made = nil
                }
                .buttonStyle(.quiet)
            }
        }
    }

    /// What's asked before a file that was fetched, and is nowhere else yet, is let go of.
    nonisolated static func unkept(_ name: String) -> (question: String, detail: String) {
        ("Remove \(name) from this iPhone?", "It hasn't been saved anywhere yet.")
    }

    /// Under the name of the file that was fetched: what becomes of it.
    nonisolated static func note(handed: Bool) -> String {
        handed ? "Shared. The copy on this iPhone goes when you leave this page." : "Not saved yet. It goes when you leave this page."
    }

    /// What's said once the file is somewhere: one with passwords and keys is no use without its passphrase.
    nonisolated static func kept(_ how: String, hasSecrets: Bool) -> String { hasSecrets ? "\(how). \(keepPhrase)" : how }

    /// Why a passphrase won't do for the file, in the web's words, and the field to go back to. The NAS
    /// counts the way this does, and turns a shorter one down.
    nonisolated static func trouble(with phrase: String, again: String) -> (words: String, field: Field)? {
        if phrase.unicodeScalars.count < 8 { return ("Use a passphrase of at least 8 characters", .phrase) }
        if phrase != again { return ("The passphrases don't match", .again) }
        return nil
    }

    /// As much of what was typed as the NAS takes for a passphrase: a longer one it turns down as too short.
    nonisolated static func fitting(_ typed: String) -> String {
        typed.unicodeScalars.count > longest ? String(String.UnicodeScalarView(typed.unicodeScalars.prefix(longest))) : typed
    }

    // ---------------------------------------------------------------- a file to load

    /// The file that was picked, with what the NAS says loading it would change.
    struct Picked: Equatable {
        var name: String
        var text: String
        /// Swap what's here for the file's, and not only add what's missing.
        var replace: Bool
        /// The passphrase that opens the file's passwords and keys, once one did.
        var phrase: String
        var plan: SettingsFilePlan
    }

    /// One line of what would change: a kind of thing, how many of it the file has, and what becomes of them.
    struct Row: Equatable {
        var label: String
        var inFile: String
        var note: String
    }

    /// Under the field for the file's passphrase: why it wasn't opened, or what else there is to know.
    struct OpenNote: Equatable {
        var words: String
        var warns: Bool
    }

    /// What reading the picked file came to.
    enum Read: Equatable, Sendable {
        case text(String)
        case tooBig, unreadable
    }

    /// What the NAS is asked about a file for: a file just picked, its passphrase, or the other way to load it.
    private enum Asking { case first, unlock, way }

    @ViewBuilder private var bringing: some View {
        Button { picking = true } label: { Label("Load a settings file…", systemImage: "arrow.up.circle") }
            .buttonStyle(.quiet)
            .disabled(reading != nil || replanning || loading)
            .accessibilityIdentifier("settingsFilePick")
        if let reading {
            Offsite.Waiting("Reading \(reading)…")
        } else if let picked {
            plan(picked)
        } else if let trouble {
            DoorNote(icon: "exclamationmark.triangle", text: trouble)
        }
    }

    @ViewBuilder private func plan(_ file: Picked) -> some View {
        CardDivider()
        Offsite.Small(Self.summary(of: file.name, file.plan))
        Upkeep.Lines {
            ForEach(Self.rows(of: file.plan, replace: file.replace), id: \.label) { line($0) }
        }
        if let found = Self.found(file.plan) { Offsite.Small(found) }
        locked(file)
        VStack(alignment: .leading, spacing: 0) {
            way(Self.merges, replace: false, of: file)
            way(Self.replaces, replace: true, of: file)
        }
        if (file.plan.settings?.inFile ?? 0) > 0 { Offsite.Small(Self.settingsGo) }
        if replanning { Offsite.Waiting("Asking again what would change…") }
        if let trouble { DoorNote(icon: "exclamationmark.triangle", text: trouble) }
        Flow {
            Button("Load it") { confirm(.load(replace: file.replace, properties: file.replace && (file.plan.properties?.here ?? 0) > 0)) }
                .buttonStyle(.primary)
                .disabled(replanning || loading)
                .accessibilityIdentifier("settingsFileLoad")
            Button("Cancel", action: forget)
                .buttonStyle(.quiet)
                .disabled(loading)
        }
        if loading { Offsite.Waiting("Loading…") }
    }

    private func line(_ row: Row) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            NameAndAmount {
                Text(row.label).font(.subheadline).foregroundStyle(Theme.ink)
            } amount: {
                if !row.inFile.isEmpty { Text("\(row.inFile) in file").font(.footnote).foregroundStyle(Theme.muted) }
            }
            Text(row.note).font(.footnote).foregroundStyle(Theme.muted)
        }
        .wordsColumn()
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder private func locked(_ file: Picked) -> some View {
        if file.plan.hasSecrets == true {
            if file.plan.secretsOpened == true {
                Label("Passwords and keys will be loaded too.", systemImage: "lock.open")
                    .font(.footnote).foregroundStyle(Theme.ink)
            } else {
                DoorField(label: Self.lockedLabel, focused: focus == .opening, focus: { focus = .opening }) {
                    SecureField("", text: $opening)
                        .focused($focus, equals: .opening)
                        .submitLabel(.go)
                        .onSubmit { unlock(file) }
                        .accessibilityIdentifier("settingsFileOpen")
                }
                if let openNote {
                    // Trouble reads itself out. What's only news is said too: it's the answer to "Unlock"
                    DoorNote(icon: openNote.warns ? "exclamationmark.circle" : "info.circle", text: openNote.words, warns: openNote.warns)
                        .aloud(openNote.warns ? "" : openNote.words)
                }
                Button("Unlock") { unlock(file) }
                    .buttonStyle(.quiet)
                    .controlSize(.small)
                    .disabled(opening.isEmpty || replanning || loading)
                    .accessibilityIdentifier("settingsFileUnlock")
            }
        }
    }

    /// One of the two ways to load the file: the web's round buttons. The NAS is asked again what the
    /// other way would change, so the lines above always go with the one that's chosen.
    private func way(_ words: String, replace: Bool, of file: Picked) -> some View {
        let on = file.replace == replace
        return Button {
            if !on { ask(name: file.name, text: file.text, replace: replace, phrase: file.phrase, for: .way) }
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                PickMark(picked: on ? .yes : .no, oneOnly: true)
                Text(words).font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(replanning || loading)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// "onenas-settings-2026-12-24.json · made today 3:04 PM by OneNAS 0.24.0"
    nonisolated static func summary(of name: String, _ plan: SettingsFilePlan) -> String {
        let made = Upkeep.dayTime(Upkeep.moment(plan.made?.text), inLine: true) ?? "?"
        let version = plan.onenas?.text ?? ""
        return "\(name) · made \(made)" + (version.isEmpty ? "" : " by OneNAS \(version)")
    }

    /// What loading the file would change, kind by kind, in the web's words. The settings are always
    /// there; of the rest, what the file has none of is left out, unless what's here of it goes.
    nonisolated static func rows(of plan: SettingsFilePlan, replace: Bool) -> [Row] {
        var rows: [Row] = []
        if let settings = plan.settings {
            let changing = settings.change?.count ?? 0, unused = settings.skipped?.count ?? 0
            var note = (settings.inFile ?? 0) == 0 ? "none chosen (defaults)" : changing > 0 ? "\(changing.formatted()) will change" : "same as now"
            if unused > 0 { note += ", \(unused.formatted()) not used here" }
            rows.append(Row(label: "Settings", inFile: settings.inFile.map { $0.formatted() } ?? "", note: note))
        }
        // Places in long audio are only ever added, whichever way it's loaded
        let kinds: [(String, SettingsFilePlan.Count?, Bool)] = [
            ("Filing rules", plan.rules, replace), ("Saved searches", plan.savedSearches, replace), ("Properties", plan.properties, replace),
            ("Playlists", plan.playlists, replace), ("Review views", plan.reviewViews, replace),
            ("Places in audiobooks and podcasts", plan.playPositions, false),
        ]
        for (label, count, replace) in kinds {
            guard let count else { continue }
            let inFile = count.inFile ?? 0, here = replace ? count.here ?? 0 : 0
            guard inFile > 0 || here > 0 else { continue }
            rows.append(Row(label: label, inFile: inFile.formatted(), note: note(count, inFile: inFile, here: here, replace: replace)))
        }
        // The web loads it into the browser it's open in. There's none here, and the app has a look of its own
        if plan.browser == true { rows.append(Row(label: "Look and feel", inFile: "", note: "a browser's: not loaded here")) }
        return rows
    }

    /// What happens to one kind. Replacing takes away what's here of it, also when the file has none to put
    /// in its place: a NAS that says how many are here is told of in the web's words.
    nonisolated private static func note(_ count: SettingsFilePlan.Count, inFile: Int, here: Int, replace: Bool) -> String {
        if let addon = count.needs { return "needs the \(addon) add-on: not loaded" }
        if here > 0 {
            let those = here == 1 ? "the one here" : "the \(here.formatted()) here"
            guard inFile > 0 else { return "\(those) \(here == 1 ? "is" : "are") removed" }
            let add = count.add ?? 0
            return "\(add > 0 ? "\(add.formatted()) " : "")replace\(add == 1 ? "s" : "") \(those)"
        }
        guard let add = count.add else { return replace ? "replace what's here" : "added if missing" }
        // Where the NAS says that there are none of the kind here, the file's are simply new
        return add > 0 ? "\(add.formatted()) \(replace && count.here == nil ? "replace what's here" : "new")" : "already here"
    }

    /// What to say after loading, where something in the file has no place on this NAS: "loaded" would be
    /// taken for all of it.
    nonisolated static func left(out kinds: [String: String]) -> String? {
        let names = ["settings": "settings", "rules": "filing rules", "saved_searches": "saved searches", "properties": "properties", "playlists": "playlists",
                     "review_views": "review views", "play_positions": "places in audiobooks and podcasts"]
        guard !kinds.isEmpty else { return nil }
        return (["Settings loaded."] + kinds.sorted { $0.key < $1.key }.map { kind, addon in
            "The file's \(names[kind] ?? kind) weren't loaded: they need the \(addon) add-on. Add it in Add-ons, then load the file again."
        }).joined(separator: " ")
    }

    /// "12 of 40 songs in playlists and audiobooks are on this NAS; the rest are skipped."
    nonisolated static func found(_ plan: SettingsFilePlan) -> String? {
        guard let of = plan.filesFound?.of, of > 0 else { return nil }
        return "\((plan.filesFound?.found ?? 0).formatted()) of \(of.formatted()) songs in playlists and audiobooks are on this NAS; the rest are skipped."
    }

    /// The text of a file that was picked. What isn't text is still handed on: the NAS turns it down in
    /// its own words.
    nonisolated static func text(of file: URL) async -> Read {
        // Away from the screen: one that's in iCloud is fetched to be read
        await Task.detached {
            // By its size first: a film picked by mistake isn't read to learn that it's none
            if let size = try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize, size > most { return Read.tooBig }
            guard let data = try? Data(contentsOf: file) else { return .unreadable }
            if data.count > most { return .tooBig }
            // Without the mark some editors put before a file's first letter. A browser leaves it out as
            // it reads, and with it the NAS says of a good settings file that it isn't JSON
            return .text(String(decoding: data.starts(with: [0xEF, 0xBB, 0xBF]) ? data.dropFirst(3) : data, as: UTF8.self))
        }.value
    }

    // ---------------------------------------------------------------- the password

    /// What the password is asked for.
    enum Question: Equatable {
        /// A file with the passwords and keys in it.
        case make
        /// `properties`: there are properties here that would make way for the file's.
        case load(replace: Bool, properties: Bool = false)

        /// The web's words for what would go, asked before the password is.
        static let swaps = "Replace your filing rules, saved searches, properties, playlists and Review views with the ones in this file?"
        /// Units and tenants aren't in the file: those of a property that it has too stay.
        static let tenants = "A property that isn't in the file goes, with its units and tenants."
        static let sure = "Type your OneNAS password to go on."

        var title: String { self == .make ? "Include passwords and keys in the file" : "Load this settings file" }

        var text: String {
            guard case .load(true, let properties) = self else { return Self.sure }
            return "\(Self.swaps)\(properties ? " \(Self.tenants)" : "")\n\n\(Self.sure)"
        }

        var yes: String {
            switch self {
            case .make: "Download"
            case .load(let replace, _): replace ? "Replace and load" : "Load it"
            }
        }

        /// What's here makes way for the file's.
        var replaces: Bool { if case .load(true, _) = self { true } else { false } }
    }

    /// Asks for the password, in a field that has nothing left in it from the time before.
    private func confirm(_ what: Question) {
        (password, question) = ("", what)
    }

    private func confirmed(_ what: Question) {
        let typed = password
        (question, password) = (nil, "")
        // What comes up while the question is still going away may never be seen
        let gone = ContinuousClock.now + .milliseconds(600)
        switch what {
        case .make: make(phrase: phrase, password: typed, after: gone)
        case .load: load(password: typed, after: gone)
        }
    }

    // ---------------------------------------------------------------- doing it

    private func download() {
        guard secrets else { return make() }
        if let wrong = Self.trouble(with: phrase, again: again) {
            hint = wrong.words
            focus = wrong.field
            return
        }
        hint = nil
        focus = nil
        confirm(.make)
    }

    private func make(phrase: String? = nil, password: String = "", after gone: ContinuousClock.Instant? = nil) {
        making = true
        Task {
            defer { making = false }
            var got: Made?
            let why = await session.attempt { client in
                do {
                    let file = try await client.settingsFile(passphrase: phrase, password: password)
                    let copy = try BackupCopy(named: file.name)
                    try file.data.write(to: copy.file)
                    got = Made(copy: copy, hasSecrets: phrase != nil)
                } catch APIError.notFound {
                    tooOld = true
                }
            }
            if let gone { try? await Task.sleep(until: gone) }
            problem = why
            guard let got else { return }
            made = got
            // The passphrase has done its work, and the page is as it was at first for the next file
            (self.phrase, again, hint, secrets) = ("", "", nil, false)
            // Where to keep it is asked at once, as a browser asks where a download goes
            saving = true
        }
    }

    private func saved() {
        let hadSecrets = made?.hasSecrets == true
        made = nil
        said = Said(Self.kept("Saved", hasSecrets: hadSecrets))
    }

    private func handed(_ shared: Shared) {
        if made?.copy.file == shared.file { made?.handed = true }
        said = Said(Self.kept("Shared", hasSecrets: shared.hasSecrets))
    }

    private func read(_ file: URL) {
        let name = file.lastPathComponent, mine = planRound.ask()
        (reading, picked, replanning, trouble, opening, openNote) = (name, nil, false, nil, "", nil)
        Task {
            // A file picked from another app is only lent
            let isLent = file.startAccessingSecurityScopedResource()
            let got = await Self.text(of: file)
            if isLent { file.stopAccessingSecurityScopedResource() }
            guard planRound.isLast(mine) else { return }
            switch got {
            case .text(let text): ask(name: name, text: text, replace: false, phrase: "", for: .first)
            case .tooBig: (reading, trouble) = (nil, Self.tooBig)
            case .unreadable: (reading, trouble) = (nil, Self.unreadable)
            }
        }
    }

    /// Asks the NAS what loading the file would change: nothing is changed by that. What's on the page
    /// stays as it is unless the NAS answers, so it always shows what was last heard.
    private func ask(name: String, text: String, replace: Bool, phrase: String, for what: Asking) {
        let asked = session.client, mine = planRound.ask()
        if what == .first { reading = name } else { replanning = true }
        (trouble, openNote) = (nil, nil)
        Task {
            var plan: SettingsFilePlan?
            let why = await session.attempt { client in
                do {
                    plan = try await client.settingsFilePlan(text, replace: replace, passphrase: phrase)
                } catch APIError.notFound {
                    tooOld = true
                }
            }
            // Another file was picked meanwhile: nobody is waiting for this
            guard planRound.isLast(mine) else { return }
            (reading, replanning) = (nil, false)
            // What one NAS would change says nothing of the one that's signed in to now
            guard session.client === asked else { return }
            if let plan {
                let opened = plan.secretsOpened == true
                picked = Picked(name: name, text: text, replace: replace, phrase: opened ? phrase : "", plan: plan)
                guard what == .unlock else { return }
                opening = ""
                if !opened { openNote = OpenNote(words: Self.nothingLocked, warns: false) }
            } else if let why {
                if what == .unlock {
                    // As on the web: a passphrase that didn't open it isn't kept for another try
                    (opening, openNote) = ("", OpenNote(words: why, warns: true))
                } else {
                    trouble = why
                }
            }
        }
    }

    private func unlock(_ file: Picked) {
        guard !opening.isEmpty, !replanning, !loading else { return }
        focus = nil
        ask(name: file.name, text: file.text, replace: file.replace, phrase: opening, for: .unlock)
    }

    private func forget() {
        _ = planRound.ask()
        (picked, reading, replanning, trouble, opening, openNote) = (nil, nil, false, nil, "", nil)
    }

    private func load(password: String, after gone: ContinuousClock.Instant) {
        guard let file = picked, let asked = session.client else { return }
        loading = true
        Task {
            defer { loading = false }
            var done = false, left: [String: String] = [:]
            let why = await session.attempt(inDoubt: "It may be loaded all the same: look at your settings before you load it again.") { client in
                do {
                    left = try await client.loadSettingsFile(file.text, replace: file.replace, passphrase: file.phrase, password: password)
                    done = true
                } catch APIError.notFound {
                    tooOld = true
                }
            }
            // The web app loads itself anew here: which pages there are, and what they're called, may be the file's now
            if done { await session.refreshConfig() }
            try? await Task.sleep(until: gone)
            problem = why
            guard done, session.client === asked else { return }
            forget()
            if let left = Self.left(out: left) { problem = left } else { said = Said("Settings loaded") }
        }
    }
}
