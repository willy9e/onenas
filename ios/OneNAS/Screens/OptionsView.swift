import SwiftUI

/// Every page's options, a page of them each: the web app's Settings, Pages.
struct OptionsView: View {
    @Environment(Session.self) private var session

    var body: some View {
        CardForm {
            SettingsIntro(text: "How you like each page. These are your account's: the web app and your other devices go by them too.")
            Section {
                ForEach(Options.sections.filter { $0.isForAPage && $0.isOffered(by: session.config) }) { section in
                    NavigationLink(value: Route.options(section.id)) { SettingsLabel(title: section.title, icon: section.icon) }
                        .accessibilityIdentifier("options-\(section.id)")
                }
            }
        }
        .navigationTitle("Page options")
    }
}

/// One section's options, which hold as soon as they're changed, as on the web.
struct OptionsPage: View {
    var section: Options.Section
    /// Whose they are, when they're somebody else's and the owner is changing them.
    var others: AccountOptions?
    @Environment(Session.self) private var session
    @FocusState private var typing: String?
    @State private var said: Said?

    private var keeper: any OptionsKeeper { if let others { others } else { session } }
    private var fields: [Options.Field] {
        let me = others?.me ?? session.config?.me
        return section.fields.filter { !$0.isOwners || me?.owner != false }.filter { !$0.isEditors || me?.canEdit != false }
    }

    var body: some View {
        // The menu is arranged in a list of its pages: that has a page of its own
        if section.id == "menu" { MenuOptionsView(others: others) } else { form }
    }

    private var form: some View {
        let here = fields.filter { !$0.onlyWeb }, apart = fields.filter(\.onlyWeb)
        // The rows first: a list has its own name over it, where these have what they are
        let web = apart.filter { !$0.isList } + apart.filter(\.isList)
        return CardForm {
            OptionsNote(others: others)
            OptionRows(fields: here, keeper: keeper, typing: $typing)
            if !web.isEmpty { OptionRows(fields: web, title: "Only in the web app", keeper: keeper, typing: $typing) }
            Section {
                AskingButton("Back to the defaults", question: "Put this section's options back to the defaults?", yes: "Back to the defaults") {
                    Task {
                        // What's being typed is chosen as the typing ends. That comes first, or it would stay
                        typing = nil
                        try? await Task.sleep(for: .milliseconds(50))
                        keeper.reset(fields)
                        said = Said("Back to the defaults")
                    }
                }
                .accessibilityIdentifier("optionsReset")
            }
        }
        .optionsTyping($typing)
        .navigationTitle(section.heading)
        .said($said)
    }
}

/// On top of a page of options: whose they are, when they're another account's, and that the NAS isn't
/// there to be told of a change.
struct OptionsNote: View {
    var others: AccountOptions?
    @Environment(Session.self) private var session

    var body: some View {
        if let others {
            SettingsIntro(text: "You're changing \(others.account.name)'s options, not your own.")
        } else if session.hasUnsentOptions, session.away {
            Section { SoftNote(icon: "clock") { Text("Your OneNAS isn't answering. What you change holds here, and is sent when it's back.") } }
        }
    }
}

extension View {
    /// For a page with options that are typed: the number pad has no key that says it's done.
    func optionsTyping(_ typing: FocusState<String?>.Binding) -> some View {
        scrollDismissesKeyboard(.interactively)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") { typing.wrappedValue = nil }
                }
            }
    }
}

/// Options one under the other: those that are a row in cards together, a list in a card of its own.
struct OptionRows: View {
    var fields: [Options.Field]
    /// Over the first card.
    var title: String?
    var keeper: any OptionsKeeper
    var typing: FocusState<String?>.Binding

    var body: some View {
        ForEach(runs, id: \.first?.key) { run in
            if let field = run.first, field.isList {
                OptionList(field: field, keeper: keeper, typing: typing)
            } else {
                Section { ForEach(run) { OptionRow(field: $0, keeper: keeper, typing: typing) } } header: {
                    if let title, run.first?.key == fields.first?.key { Text(title) }
                }
            }
        }
    }

    /// The fields in their order, those that can share a card together.
    private var runs: [[Options.Field]] {
        fields.reduce(into: []) { runs, field in
            if !field.isList, let last = runs.last?.last, !last.isList { runs[runs.count - 1].append(field) } else { runs.append([field]) }
        }
    }
}

/// One option on a row.
private struct OptionRow: View {
    var field: Options.Field
    var keeper: any OptionsKeeper
    var typing: FocusState<String?>.Binding
    @State private var choosing = false

    private var fixed: Bool { keeper.isFixed(field.key) }
    private var small: String {
        [fixed ? (keeper is AccountOptions ? "You locked this." : "Set by the owner.") : "", field.help].filter { !$0.isEmpty }.joined(separator: " ")
    }

    var body: some View {
        Group {
            switch field.kind {
            case .flag:
                Toggle(isOn: keeper.binding(field.key)) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(field.label).foregroundStyle(Theme.ink)
                        if !small.isEmpty { Text(small).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
                    }
                }
            case .pick(let choices):
                let now: String = keeper.option(field.key)
                named {
                    menu(choices.first { $0.value == now }?.words ?? now) {
                        Picker(field.label, selection: keeper.binding(field.key) as Binding<String>) {
                            ForEach(choices) { Text($0.words).tag($0.value) }
                        }
                    }
                }
            case .folder(let none):
                let now: String = keeper.option(field.key)
                named {
                    menu(now.isEmpty ? none : now) {
                        if !now.isEmpty { Button(none, systemImage: "xmark.circle") { keeper.choose(field.key, "") } }
                        Button("Choose a folder…", systemImage: "folder") { choosing = true }
                    }
                }
                .sheet(isPresented: $choosing) { FolderPicker(title: field.label) { keeper.choose(field.key, $0) } }
            case .number(let unit):
                named { OptionNumber(field: field, unit: unit, keeper: keeper, typing: typing) }
            case .words(let example):
                named { OptionWords(field: field, example: example, keeper: keeper, typing: typing) }
            case .folders, .names, .some:
                EmptyView()         // a card of its own, see OptionList
            }
        }
        .disabled(fixed)
        .accessibilityIdentifier("option-\(field.key)")
    }

    private func named(@ViewBuilder _ control: () -> some View) -> some View { NamedOption(name: field.label, small: small, control: control) }

    private func menu(_ now: String, @ViewBuilder _ choices: () -> some View) -> some View {
        ChoiceMenu(name: field.label, now: now, fixed: fixed, choices: choices)
    }
}

/// An option's name over it and its small print under it, as the NAS's own settings have theirs. What's
/// chosen says the name to VoiceOver itself.
struct NamedOption<Control: View>: View {
    var name: String
    var small = ""
    @ViewBuilder var control: Control

    init(name: String, small: String = "", @ViewBuilder control: () -> Control) { (self.name, self.small, self.control) = (name, small, control()) }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(name).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true).accessibilityHidden(true)
            control
            if !small.isEmpty { Text(small).font(.caption).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
        }
        .padding(.vertical, 2)
    }
}

/// An option that's a number, typed. One that can't be is never sent, nor moved into the range, which
/// would choose something nobody typed: the row says what would do.
private struct OptionNumber: View {
    var field: Options.Field
    var unit: String
    var keeper: any OptionsKeeper
    var typing: FocusState<String?>.Binding
    /// What was typed and isn't a number to go by yet.
    @State private var typed: String?

    var body: some View {
        let range = Options.ranges[field.key] ?? 0...100_000
        let now: Int = keeper.option(field.key)
        HStack(spacing: 8) {
            TextField(field.label, text: Binding(get: { typed ?? String(now) }, set: { typed = $0 == String(now) ? nil : $0 }),
                      prompt: .standIn("\(range.lowerBound) to \(range.upperBound)"))
                .keyboardType(.numberPad)
                .foregroundStyle(Theme.ink)
                .focused(typing, equals: field.key)
                .accessibilityLabel("\(field.label), \(unit)")
            Text(unit).font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
        }
        .onChange(of: typing.wrappedValue == field.key) { _, isTyping in if !isTyping { settle(range) } }
        .onDisappear { settle(range) }
        if let typed, UnsavedSettings.number(typed, in: range) == nil {
            let wanted = "Type a number from \(range.lowerBound.formatted()) to \(range.upperBound.formatted())."
            Text(wanted).font(.caption).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true).aloud(wanted)
        }
    }

    private func settle(_ range: ClosedRange<Int>) {
        guard let typed, let number = UnsavedSettings.number(typed, in: range) else { return }
        keeper.choose(field.key, number)
        self.typed = nil
    }
}

/// An option that's a few words, typed. It's sent when the typing is over.
private struct OptionWords: View {
    var field: Options.Field
    var example: String
    var keeper: any OptionsKeeper
    var typing: FocusState<String?>.Binding
    @State private var typed: String?

    var body: some View {
        TextField(field.label, text: Binding(get: { typed ?? keeper.option(field.key) }, set: { typed = $0 }), prompt: .standIn(example))
            .foregroundStyle(Theme.ink)
            .autocorrectionDisabled()
            .submitLabel(.done)
            .focused(typing, equals: field.key)
            .accessibilityLabel(field.label)
            .onSubmit(settle)
            .onChange(of: typing.wrappedValue == field.key) { _, isTyping in if !isTyping { settle() } }
            .onDisappear(perform: settle)
    }

    private func settle() {
        guard let typed else { return }
        keeper.choose(field.key, typed.trimmingCharacters(in: .whitespaces))
        self.typed = nil
    }
}

/// An option that's a list: in a card of its own, under its name.
private struct OptionList: View {
    var field: Options.Field
    var keeper: any OptionsKeeper
    var typing: FocusState<String?>.Binding
    @Environment(Session.self) private var session
    @State private var choosing = false
    @State private var typed: String?

    var body: some View {
        let now: [String] = keeper.option(field.key)
        Section {
            switch field.kind {
            case .folders:
                ForEach(now, id: \.self) { folder in
                    Label { Text(folder).foregroundStyle(Theme.ink) } icon: { Image(systemName: "folder.fill").foregroundStyle(Theme.shared.accent) }
                }
                .onDelete { gone in
                    var left = now
                    left.remove(atOffsets: gone)
                    keeper.choose(field.key, left)
                }
                Button { choosing = true } label: { SettingsLabel(title: "Add a folder", icon: "plus") }
                    .accessibilityIdentifier("add-\(field.key)")
                    .sheet(isPresented: $choosing) {
                        FolderPicker(title: field.label) { folder in if !now.contains(folder) { keeper.choose(field.key, now + [folder]) } }
                    }
            case .names:
                WordsEditor(name: field.label, text: Binding(get: { typed ?? now.joined(separator: "\n") }, set: { typed = $0 }), hint: "One name per line.")
                    .autocorrectionDisabled().textInputAutocapitalization(.never)
                    .focused(typing, equals: field.key)
                    .onChange(of: typing.wrappedValue == field.key) { _, isTyping in if !isTyping { settle() } }
                    .onDisappear(perform: settle)
            case .some(let of, let hides):
                let all = Options.list(of, config: session.config)
                if all.isEmpty { Text("Nothing to choose from yet.").foregroundStyle(Theme.muted) }
                ForEach(all) { one in
                    Toggle(isOn: Binding(get: { now.contains(one.value) != hides }, set: { on in
                        keeper.choose(field.key, on != hides ? now.filter { $0 != one.value } + [one.value] : now.filter { $0 != one.value })
                    })) {
                        Text(one.words).foregroundStyle(Theme.ink)
                    }
                    .accessibilityIdentifier("\(field.key)-\(one.value)")
                }
            default: EmptyView()
            }
        } header: {
            Text(field.label)
        } footer: {
            let small = [field.help, isFolders && !now.isEmpty ? "Swipe one to take it away." : ""].filter { !$0.isEmpty }.joined(separator: " ")
            if !small.isEmpty { Text(small) }
        }
        .disabled(keeper.isFixed(field.key))
    }

    private var isFolders: Bool { if case .folders = field.kind { true } else { false } }

    private func settle() {
        guard let typed else { return }
        keeper.choose(field.key, typed.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty })
        self.typed = nil
    }
}

extension Options.Field {
    /// It needs a card of its own.
    var isList: Bool {
        switch kind {
        case .folders, .names, .some: true
        default: false
        }
    }
}

extension Options.Section {
    /// One page's options, for the list of those. What holds everywhere and the Menu have a row of
    /// their own in Settings.
    var isForAPage: Bool { id != "ui" && id != "menu" }

    /// Whether this account has the page these are for. An account that isn't the owner's isn't
    /// offered the options of the owner's pages.
    @MainActor func isOffered(by config: ServerConfig?) -> Bool {
        // Scanning adds a file, and a form is saved as one
        if id == "scan" || id == "me" { return config?.me.canEdit ?? true }
        let page: Page? = switch id {
        case "ask": .ask
        case "photos": .photos
        case "map": .map
        case "music": .music
        case "library": .library
        case "due": .due
        case "review": .review
        case "dupes": .dupes
        case "history": .moves
        case "analytics": .analytics
        case "status": .status
        case "apps": .apps
        default: nil
        }
        return page?.isOffered(by: config) ?? true
    }
}
