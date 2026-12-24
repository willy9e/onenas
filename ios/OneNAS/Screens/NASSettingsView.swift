import SwiftUI

/// One setting of the NAS, as the form shows it.
struct SettingField: Identifiable {
    enum Kind {
        case text(String = "")
        case long
        case number(ClosedRange<Int>)
        /// 0 to 1 on the NAS, shown as a percentage.
        case percent
        case toggle
        case choice([(String, String)])
        /// One per line.
        case list
        case checks([(String, String)])
        case secret
    }

    var key: String
    var label: String
    var kind: Kind
    /// Shown only while another setting has one of these values.
    var when: (String, [String])?
    var id: String { key }

    init(_ key: String, _ label: String, _ kind: Kind = .text(), when: (String, [String])? = nil) {
        self.key = key; self.label = label; self.kind = kind; self.when = when
    }
}

/// A page of the NAS's settings.
struct SettingGroup: Identifiable, Hashable {
    var id: String
    var title: String
    var icon: String
    var note: String = ""
    var fields: [SettingField]

    static func == (a: Self, b: Self) -> Bool { a.id == b.id }
    func hash(into h: inout Hasher) { h.combine(id) }

    static let yesNo: SettingField.Kind = .toggle

    static let all: [SettingGroup] = [
        .init(id: "about", title: "About your files", icon: "text.quote",
              note: "Describe yourself and what's on this NAS. The AI add-on uses this to file things the way you think.",
              fields: [.init("about", "About", .long)]),
        .init(id: "folders", title: "Folders", icon: "folder", fields: [
            .init("inbox_folder", "Inbox folder"),
            .init("homes_folder", "Folder for everyone's home folders"),
            .init("photo_folders", "Photo folders (not read as documents)", .list),
            .init("music_folder", "Music folder"),
            .init("recordings_folder", "Recordings folder"),
            .init("exclude_folders", "Folders OneNAS doesn't index", .list),
            .init("exclude_patterns", "Skip files and folders with these names (* wildcards ok)", .list),
        ]),
        .init(id: "filing", title: "Reading and filing", icon: "tray.and.arrow.down", fields: [
            .init("categories", "Categories", .list),
            .init("suggest_min_confidence", "Only suggest moves when it's at least", .percent),
            .init("auto_file", "File inbox items without asking, when OneNAS is sure enough", .toggle),
            .init("auto_file_min", "…when it's at least", .percent, when: ("auto_file", ["true"])),
            .init("ocr_inbox", "Turn scans into searchable PDFs (original kept in _originals)", .toggle),
            .init("ocr_lang", "Language of scans", .text("eng")),
            .init("tidy_names", "Suggest tidy names like “2026-03 Duke Energy bill.pdf”", .toggle),
            .init("photo_text", "Read words in photos, so search finds receipts and signs", .toggle),
            .init("scan_interval_min", "Look for new files every (minutes)", .number(1...1440)),
            .init("extract_workers", "Files to read at once", .number(1...16)),
            .init("reader_rests", "Stop the document reader while there's nothing to read (saves memory)", .toggle),
            .init("trash_days", "Empty the Trash of things older than (days; 0 keeps everything)", .number(0...3650)),
        ]),
        .init(id: "media", title: "Photos, music and Library", icon: "photo.on.rectangle", fields: [
            .init("media_tabs", "Show photos and videos as", .choice([("separate", "Separate Photos and Videos tabs"), ("together", "One Photos tab with both")])),
            .init("faces", "Find faces in photos and group them by person", .toggle),
            .init("sensitive_check", "Check photos and videos for nudity, so accounts can blur or hide them", .toggle),
            .init("photo_captions", "Describe photos", .toggle),
            .init("music_menu", "Show Music in the menu", .toggle),
            .init("music_organize", "Suggest where music and recordings go, in Review", .toggle),
            .init("library_menu", "Show the Library in the menu", .toggle),
            .init("movie_folders", "Movies", .list),
            .init("tv_folders", "TV shows", .list),
            .init("book_folders", "Books and comics", .list),
            .init("audiobook_folders", "Audiobooks", .list),
            .init("tmdb_key", "TMDB key, for posters and descriptions (optional)", .secret),
            .init("video_hw", "Convert videos on the graphics chip when there is one (faster)", .toggle),
        ]),
        .init(id: "mail", title: "Email import", icon: "envelope", fields: [
            .init("mail_enabled", "Import email attachments", .toggle),
            .init("mail_host", "Mail server (IMAP)", .text("imap.example.com")),
            .init("mail_port", "Port", .number(1...65535)),
            .init("mail_user", "Email address / username"),
            .init("mail_password", "App password", .secret),
            .init("mail_folder", "Mail folder to read", .text("INBOX")),
            .init("mail_only_unread", "Unread only (off: everything from the last 30 days)", .toggle),
            .init("mail_from", "Only from these senders (optional)", .list),
            .init("mail_after", "After importing an email", .choice([("read", "Mark it read"), ("move", "Move it to a mail folder"), ("none", "Leave it as it is")])),
            .init("mail_move_to", "Folder to move it to", when: ("mail_after", ["move"])),
            .init("mail_interval_min", "Check every (minutes)", .number(1...1440)),
        ]),
        .init(id: "alerts", title: "Notifications", icon: "bell",
              note: "Get alerts on your phone, plus one short summary a day. Nothing is sent when there's nothing to say.", fields: [
            .init("notify_provider", "Send notifications with", .choice([("off", "Off"), ("ntfy", "ntfy (free phone app)"), ("pushover", "Pushover"), ("telegram", "Telegram"), ("webhook", "Webhook (Home Assistant, Discord, …)")])),
            .init("notify_url", "Topic or webhook URL", .text("https://ntfy.sh/my-nas-8f3k2"), when: ("notify_provider", ["ntfy", "webhook"])),
            .init("notify_token", "Token / API key", .secret, when: ("notify_provider", ["ntfy", "pushover", "telegram"])),
            .init("notify_user", "User key / chat id", when: ("notify_provider", ["pushover", "telegram"])),
            .init("notify_events", "Tell me about", .checks([("due", "Things coming due"), ("review", "Files waiting in Review or the inbox"), ("backup", "A backup is overdue"), ("disk", "The NAS is almost full"), ("update", "A OneNAS update is out"), ("signin", "Someone signs in from a new browser, or keeps typing a wrong password")])),
            .init("notify_digest_hour", "Daily summary at (hour, 0–23, NAS time)", .number(0...23)),
            .init("notify_due_days", "“Coming due” means within (days)", .number(1...90)),
            .init("onenas_url", "Address you open OneNAS at (for tap-to-open links)"),
            .init("notify_email", "Email address for alerts"),
            .init("weekly_email", "Send me the weekly email", .toggle),
            .init("weekly_email_to", "Send it to", when: ("weekly_email", ["true"])),
        ]),
        .init(id: "smtp", title: "Sending email", icon: "paperplane",
              note: "The account OneNAS sends its emails with.", fields: [
            .init("smtp_host", "Server", .text("smtp.example.com")),
            .init("smtp_port", "Port", .number(1...65535)),
            .init("smtp_user", "User name"),
            .init("smtp_password", "App password", .secret),
            .init("smtp_from", "Send as (optional)"),
        ]),
        .init(id: "safety", title: "Safety", icon: "shield.lefthalf.filled", fields: [
            .init("integrity_days", "Re-check every file's contents every (days; 0 turns it off)", .number(0...365)),
            .init("mass_change", "Alert when this many files change or disappear within an hour (0 turns it off)", .number(0...100000)),
            .init("hold_on_change", "When that happens, hold the off-site copy and clean-ups until I say", .toggle),
            .init("versions", "Keep earlier versions of PDFs and Office documents", .toggle),
            .init("versions_keep", "Versions to keep of each file", .number(1...100), when: ("versions", ["true"])),
            .init("versions_max_mb", "Leave out documents bigger than (MB)", .number(1...1000), when: ("versions", ["true"])),
            .init("backup_warn_days", "Flag scheduled backups older than (days)", .number(1...90)),
        ]),
        .init(id: "offsite", title: "Off-site backup", icon: "externaldrive.badge.icloud", fields: [
            .init("offsite_kind", "Send backups to", .choice([("", "Nowhere (off)"), ("s3", "S3-compatible storage (Backblaze B2, Wasabi, …)"), ("sftp", "Another computer, over SFTP")])),
            .init("offsite_endpoint", "Endpoint", .text("https://s3.us-west-002.backblazeb2.com"), when: ("offsite_kind", ["s3"])),
            .init("offsite_region", "Region", when: ("offsite_kind", ["s3"])),
            .init("offsite_bucket", "Bucket", when: ("offsite_kind", ["s3"])),
            .init("offsite_key_id", "Key ID", when: ("offsite_kind", ["s3"])),
            .init("offsite_host", "Host", when: ("offsite_kind", ["sftp"])),
            .init("offsite_port", "Port", .number(1...65535), when: ("offsite_kind", ["sftp"])),
            .init("offsite_user", "User name", when: ("offsite_kind", ["sftp"])),
            .init("offsite_secret", "Secret key or password", .secret, when: ("offsite_kind", ["s3", "sftp"])),
            .init("offsite_path", "Folder there", .text("onenas"), when: ("offsite_kind", ["s3", "sftp"])),
            .init("offsite_passphrase", "Encryption passphrase (10+ characters)", .secret, when: ("offsite_kind", ["s3", "sftp"])),
            .init("offsite_keep", "Copies to keep there", .number(1...365), when: ("offsite_kind", ["s3", "sftp"])),
            .init("files_offsite", "Folders of files to copy too", .list, when: ("offsite_kind", ["s3", "sftp"])),
            .init("files_offsite_days", "Keep earlier versions and deleted files for (days)", .number(0...3650), when: ("offsite_kind", ["s3", "sftp"])),
        ]),
        .init(id: "ai", title: "AI and transcription", icon: "sparkles",
              note: "Used by the AI add-on, and for turning recordings into text.", fields: [
            .init("ollama_url", "AI server address (Ollama)", .text("http://192.168.1.20:11434")),
            .init("ollama_model", "Model"),
            .init("embed_model", "Model for search by meaning"),
            .init("vision_model", "Model that looks at pictures"),
            .init("vision_mode", "Have it read", .choice([("scans", "Scans that are hard to read"), ("off", "Nothing")])),
            .init("transcribe_url", "Transcription server address (ending in /v1)"),
            .init("transcribe_model", "Transcription model"),
            .init("transcribe_key", "API key (if the server needs one)", .secret),
            .init("transcribe_scope", "Transcribe", .choice([("audio", "Audio recordings"), ("audio+video", "Audio and videos (not in photo folders)"), ("off", "Nothing")])),
            .init("transcribe_max_min", "Longest recording to transcribe (minutes)", .number(1...1440)),
        ]),
        .init(id: "updates", title: "Updates", icon: "arrow.down.circle", fields: [
            .init("update_check", "Check for updates automatically", .choice([("daily", "Once a day"), ("weekly", "Once a week"), ("monthly", "Once a month"), ("off", "Never")])),
            .init("github_token", "GitHub token (needed for a private repo)", .secret),
        ]),
    ]
}

/// The NAS's own settings: what the web app's Settings page holds. The owner's, except the password.
struct NASSettingsView: View {
    @Environment(Session.self) private var session

    var body: some View {
        CardList {
            Section {
                NavigationLink { PasswordView() } label: { Label("Password", systemImage: "key") }
                if owner {
                    NavigationLink { SecurityView() } label: { Label("Security and devices", systemImage: "lock.shield") }
                    NavigationLink { AccountsView() } label: { Label("Accounts", systemImage: "person.2") }
                    NavigationLink { LinksView() } label: { Label("Links you've shared", systemImage: "link") }
                    NavigationLink { AddonsView() } label: { Label("Add-ons", systemImage: "puzzlepiece.extension") }
                }
            }
            if owner {
                Section("How OneNAS works") {
                    ForEach(SettingGroup.all) { group in
                        NavigationLink { SettingsForm(group: group) } label: { Label(group.title, systemImage: group.icon) }
                    }
                }
            } else {
                Section {} footer: { Text("The rest of the NAS's settings are the owner's to change.") }
            }
        }
        .navigationTitle("NAS settings")
        .navigationBarTitleDisplayMode(.inline)
    }

    private var owner: Bool { session.config?.me.owner == true }
}

/// One page of settings. Nothing is sent until Save, and only what changed.
struct SettingsForm: View {
    var group: SettingGroup
    @Environment(Session.self) private var session
    @State private var loaded: Loaded<NasSettings> = .waiting
    @State private var edits: [String: J] = [:]
    @State private var problem: String?
    @State private var saving = false
    @State private var saved = false

    var body: some View {
        LoadedView(state: loaded, retry: load) { settings in
            CardForm {
                if !group.note.isEmpty { Section {} footer: { Text(group.note) } }
                ForEach(group.fields.filter { shown($0, settings) }) { field in
                    row(field, settings)
                }
            }
        }
        .navigationTitle(group.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if saving { ProgressView() } else {
                    Button(saved && edits.isEmpty ? "Saved" : "Save") { save() }.disabled(edits.isEmpty)
                }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    private func value(_ key: String, _ s: NasSettings) -> J { edits[key] ?? s.values[key] ?? .null }

    private func shown(_ f: SettingField, _ s: NasSettings) -> Bool {
        guard let (key, values) = f.when else { return true }
        return values.contains(value(key, s).text)
    }

    private func set(_ key: String, _ new: J, _ s: NasSettings) {
        saved = false
        if s.values[key] == new { edits[key] = nil } else { edits[key] = new }
    }

    @ViewBuilder private func row(_ f: SettingField, _ s: NasSettings) -> some View {
        let now = value(f.key, s)
        switch f.kind {
        case .toggle:
            Section { Toggle(f.label, isOn: Binding(get: { now.flag }, set: { set(f.key, .b($0), s) })) }
        case .text(let hint):
            Section(f.label) {
                TextField(hint.isEmpty ? f.label : hint, text: Binding(get: { now.text }, set: { set(f.key, .s($0), s) }))
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
            }
        case .long:
            Section {
                TextEditor(text: Binding(get: { now.text }, set: { set(f.key, .s($0), s) })).frame(minHeight: 160)
                    .accessibilityLabel(f.label)
            }
        case .secret:
            Section {
                SecureField(now.isSet || s.values[f.key]?.isSet == true ? "Saved. Leave blank to keep it" : "Not set",
                            text: Binding(get: { edits[f.key]?.text ?? "" }, set: { saved = false; edits[f.key] = $0.isEmpty ? nil : .s($0) }))
                    .textContentType(.password)
            } header: { Text(f.label) }
        case .number(let range):
            Section(f.label) {
                TextField("\(range.lowerBound) to \(range.upperBound)", text: Binding(get: { now.text }, set: { text in
                    if let n = Int(text) { set(f.key, .i(min(max(n, range.lowerBound), range.upperBound)), s) }
                }))
                .keyboardType(.numberPad)
            }
        case .percent:
            Section {
                Picker(f.label, selection: Binding(get: { Int((now.number * 20).rounded()) * 5 }, set: { set(f.key, .d(Double($0) / 100), s) })) {
                    ForEach(Array(stride(from: 50, through: 100, by: 5)), id: \.self) { Text("\($0)% sure").tag($0) }
                }
            }
        case .choice(let options):
            Section {
                Picker(f.label, selection: Binding(get: { now.text }, set: { set(f.key, .s($0), s) })) {
                    ForEach(options, id: \.0) { Text($0.1).tag($0.0) }
                }
                .pickerStyle(.inline)
            }
        case .list:
            Section {
                TextEditor(text: Binding(get: { edits[f.key].map { $0.list.joined(separator: "\n") } ?? now.list.joined(separator: "\n") },
                                         set: { text in
                    let lines = text.components(separatedBy: "\n")
                    // What's typed is kept line for line while editing; blanks go when it's saved.
                    set(f.key, .strings(lines), s)
                }))
                .frame(minHeight: 110).textInputAutocapitalization(.never).autocorrectionDisabled()
                .accessibilityLabel(f.label)
            } header: { Text(f.label) } footer: { Text("One per line.") }
        case .checks(let options):
            Section(f.label) {
                ForEach(options, id: \.0) { option in
                    Toggle(option.1, isOn: Binding(get: { now.list.contains(option.0) }, set: { on in
                        var list = now.list.filter { $0 != option.0 }
                        if on { list.append(option.0) }
                        set(f.key, .strings(list), s)
                    }))
                }
            }
        }
    }

    private func save() {
        var changes = edits
        for (key, v) in changes {
            if case .a = v { changes[key] = .strings(v.list.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }) }
        }
        saving = true
        Task {
            defer { saving = false }
            var reply: NasSettings?
            problem = await session.attempt { reply = try await $0.save(settings: changes) }
            if let reply {
                loaded = .here(reply)
                edits = [:]
                saved = true
            }
        }
    }

    private func load() async {
        await session.load($loaded) { try await $0.nasSettings() }
    }
}

/// Your own password on the NAS.
struct PasswordView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var current = ""
    @State private var new = ""
    @State private var again = ""
    @State private var problem: String?
    @State private var working = false

    var body: some View {
        CardForm {
            Section {
                SecureField("Current password", text: $current).textContentType(.password)
            }
            Section {
                SecureField("New password", text: $new).textContentType(.newPassword)
                SecureField("New password again", text: $again).textContentType(.newPassword)
            } footer: {
                Text(session.config?.me.owner == true
                     ? "Changing it signs out every other device and browser. This iPhone stays signed in."
                     : "Changing it signs you out everywhere else.")
            }
            Section {
                Button("Change password") { change() }
                    .disabled(working || current.isEmpty || new.isEmpty || new != again)
            } footer: {
                if !again.isEmpty, new != again { Text("The new passwords don't match.").foregroundStyle(.red) }
            }
        }
        .navigationTitle("Password")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
    }

    private func change() {
        working = true
        let owner = session.config?.me.owner == true
        Task {
            defer { working = false }
            var done = false
            problem = await session.attempt {
                if owner { try await $0.changeOwnerPassword(current: current, new: new) }
                else { try await $0.changeMyPassword(current: current, new: new) }
                done = true
            }
            if done {
                await session.sessionRenewed()
                dismiss()
            }
        }
    }
}
