import SwiftUI

/// Ask: a conversation about what's in the files on the NAS, as the web app's page has it. A
/// question, an answer that arrives a few words at a time, and the files it came from. Files can be
/// changed by asking as well ("move all 2024 Duke bills into Bills/Duke"): what would change is
/// shown first. The page comes with the AI add-on.
struct AskView: View {
    @Environment(Session.self) private var session
    /// Keeps the questions to a folder, for a page opened from that folder. Nil: as it was left.
    var folder: String?
    /// Asked as the page opens, for a question typed somewhere else in the app.
    var question: String?
    @State private var talk = Asking.Talk.shared
    @State private var check: Loaded<Bool> = .waiting
    /// The page has settled what it's about, which it does once.
    @State private var opened = false
    @State private var choosing = false
    @State private var showsOptions = false
    /// The file whose number was tapped in an answer.
    @State private var cited: Item?
    @State private var problem: String?
    /// How much of the page shows between its bars.
    @State private var room: CGFloat = 0
    /// The newest question is kept at the top of the page, until the page is scrolled by hand.
    @State private var holds = true
    /// The space under the last answer.
    private let foot: CGFloat = 8

    init(folder: String? = nil, question: String? = nil) {
        self.folder = folder
        self.question = question
    }

    private var me: Me? { session.config?.me }
    /// The NAS takes no questions from an account kept to some folders.
    private var limited: Bool { me?.isLimited == true }
    private var who: Asking.Owner {
        .init(nas: session.client.map { session.nasID(for: $0.base) } ?? "",
              account: me.map { $0.owner ? "owner" : "account \($0.name)" })
    }
    private var scope: String { talk.scope(session.config) }
    /// Whether files may be changed by asking: the NAS lets the owner and editors, unless they turned it off.
    private var mayChange: Bool { session.canEdit && session.config?.askChanges ?? true }

    var body: some View {
        Group {
            if limited {
                ScrollView { empty("Ask isn't open to this account", "It answers from all the files on the NAS, and this account is kept to some of its folders.") }
            } else if talk.isOf(who) {
                LoadedView(state: talk.hasAsk.map(Loaded.here) ?? check, retry: look, catchesUp: false) { here in
                    if here { conversation } else { missing }
                }
            } else {
                // Someone else's conversation, for the moment before it's cleared away
                Color.clear
            }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Ask")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if talk.hasAsk == true, !limited {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button("New conversation", systemImage: "square.and.pencil") { talk.startOver() }
                        .disabled(talk.exchanges.isEmpty)
                        .accessibilityIdentifier("askNew")
                    Menu("More", systemImage: "ellipsis.circle") {
                        folderChoices
                        // An older NAS keeps no options
                        if session.config?.ui != nil {
                            Section {
                                Button("Options…", systemImage: "gearshape") { showsOptions = true }.accessibilityIdentifier("askOptions")
                            }
                        }
                    }
                    .accessibilityIdentifier("askMore")
                }
            }
        }
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "Ask about which folder?") { talk.keep(to: $0, was: scope) }
        }
        .sheet(isPresented: $showsOptions) { AskOptionsView() }
        .opens($cited) { Route.item($0) }
        .problem($problem)
        .onChange(of: who, initial: true) { open() }
        .task { await look() }
        .onChange(of: talk.isAsking) { was, now in
            if was, !now, let last = talk.exchanges.last { AccessibilityNotification.Announcement(Self.spoken(last)).post() }
        }
    }

    /// Whose conversation it is, what it's about, and the question the page was opened with.
    private func open() {
        talk.belong(to: who)
        guard !opened, !limited else { return }
        opened = true
        if let folder {
            talk.keep(to: folder, was: scope)
        } else if session.config?.askKeeps == false, !talk.isAsking {
            talk.startOver()
        }
        if let question { talk.ask(question, in: session) }
    }

    /// Whether the NAS has Ask. Looked at again each time the page is come back to, until it does:
    /// the add-on may have been added meanwhile.
    private func look() async {
        guard talk.hasAsk != true, !limited else { return }
        await session.load($check) { try await $0.hasAsk() }
        if let now = check.value { talk.hasAsk = now }
    }

    /// What VoiceOver says when an answer has come: it came while something else was being read.
    private static func spoken(_ exchange: Asking.Exchange) -> String {
        if let trouble = exchange.trouble { return trouble }
        if exchange.stopped { return "Stopped" }
        guard let plan = exchange.plan else { return "The answer is here" }
        return plan.count == 0 ? "Nothing to change" : "Here is what would change"
    }

    // ---------------------------------------------------------------- the conversation

    private var conversation: some View {
        ScrollViewReader { page in
            ScrollView {
                VStack(alignment: .leading, spacing: 4) {
                    about
                    if talk.exchanges.isEmpty { welcome }
                    ForEach(talk.exchanges) { exchange in
                        let last = exchange.id == talk.exchanges.last?.id
                        Asking.Turn(talk: talk, exchange: exchange, last: last, problem: $problem)
                            // Part of it, so its question stands a little clear of the top when it's brought there
                            .padding(.vertical, 8)
                            // The last one takes a whole page, however short its answer is so far: that
                            // is what lets its question go to the top, with the answer growing under it
                            .frame(minHeight: last && talk.exchanges.count > 1 ? max(0, room - foot) : nil, alignment: .top)
                            .id(exchange.id)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 4)
                .padding(.bottom, foot)
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { room = $0 }
            .onScrollPhaseChange { _, now in if now == .interacting { holds = false } }
            .onChange(of: talk.exchanges.last?.id) {
                holds = true
                showLast(in: page, gently: true)
            }
            // The keyboard went, or the iPhone was turned: the question goes back to the top
            .onChange(of: room) { was, _ in if holds { showLast(in: page, gently: was > 0) } }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            Asking.Field(prompt: scope.isEmpty ? "Ask about your files…" : "Ask about \(Upkeep.name(scope))…", busy: talk.isAsking,
                         ask: { talk.ask($0, in: session) }, stop: { talk.stop() })
        }
        .environment(\.openURL, OpenURLAction { follow($0) })
    }

    /// Brings the newest question to the top of the page. The first one is there already.
    private func showLast(in page: ScrollViewProxy, gently: Bool) {
        guard talk.exchanges.count > 1, let last = talk.exchanges.last?.id else { return }
        // A moment later: the page's new height, which gives it somewhere to go, is only being worked out now
        Task { withAnimation(gently ? .snappy : nil) { page.scrollTo(last, anchor: .top) } }
    }

    /// A number tapped in an answer opens the file it stands for. Nothing else in one leads anywhere.
    private func follow(_ url: URL) -> OpenURLAction.Result {
        guard let id = Asking.file(at: url), let file = talk.exchanges.flatMap(\.sources).first(where: { $0.id == id }) else { return .discarded }
        cited = Asking.file(file.id, path: file.path, title: file.title)
        return .handled
    }

    // ---------------------------------------------------------------- what it's about

    /// The folder the questions are kept to, above the conversation as on the web.
    @ViewBuilder private var about: some View {
        if scope.isEmpty {
            Button { choosing = true } label: {
                Label("Ask about one folder…", systemImage: "folder").font(.footnote).foregroundStyle(Theme.muted)
                    .padding(.vertical, 12).frame(minHeight: 44).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.vertical, -5)
            .accessibilityIdentifier("askFolder")
        } else {
            Menu { folderChoices } label: {
                HStack(alignment: .firstTextBaseline, spacing: 7) {
                    Image(systemName: "folder")
                    Text("Only in \(Text(scope).fontWeight(.semibold))").multilineTextAlignment(.leading)
                    Image(systemName: "chevron.down").font(.caption2.weight(.semibold))
                }
                .font(.footnote.weight(.medium))
                .foregroundStyle(Theme.shared.accent)
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .background(Theme.shared.soft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                // Easier to hit than it looks, and no more room taken on the page for it
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .padding(.vertical, -1)
            .accessibilityLabel("Only in \(scope)")
            .accessibilityIdentifier("askFolder")
        }
    }

    @ViewBuilder private var folderChoices: some View {
        Button(scope.isEmpty ? "Ask about one folder…" : "Ask about another folder…", systemImage: "folder") { choosing = true }
        if !scope.isEmpty {
            Button("Ask about everything", systemImage: "square.stack.3d.up") { talk.keep(to: "", was: scope) }
        }
    }

    // ---------------------------------------------------------------- before a question

    /// The web's words for a page with nothing on it yet, and its examples, each a tap from being asked.
    private var welcome: some View {
        let examples = Asking.examples.filter { mayChange || !$0.changes }
        return VStack(spacing: 14) {
            EmptyNote(icon: "questionmark.bubble", title: "Ask your files",
                        text: "Answers come only from your own indexed files, with links to the sources.")
                .padding(.vertical, -10)
            VStack(spacing: 0) {
                ForEach(examples) { example in
                    if example.id != examples.first?.id { CardDivider(inset: 50) }
                    Button { talk.ask(example.text, in: session) } label: {
                        HStack(spacing: 12) {
                            Image(systemName: example.icon).foregroundStyle(Theme.shared.accent).iconColumn(24).accessibilityHidden(true)
                            Text(example.text).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                                .frame(maxWidth: .infinity, alignment: .leading)
                            Image(systemName: "arrow.up").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted.opacity(0.7))
                                .accessibilityHidden(true)
                        }
                        .cardRow()
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint("Asks this")
                }
            }
            .card(padding: 0)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("askExamples")
            if mayChange {
                SoftNote(icon: "lightbulb") {
                    Text("Ask can do things as well: try “move all 2024 bills into Taxes”. You see the list before anything moves.")
                }
            }
            if session.canEdit, let made = talk.made, let plan = made.plan {
                VStack(alignment: .leading, spacing: 8) {
                    SectionHeading("The last change you asked for")
                    Asking.Proposal(talk: talk, exchange: made, plan: plan, problem: $problem).card(padding: 14)
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("askLastChange")
            }
        }
        .frame(maxWidth: 560)
        .frame(maxWidth: .infinity)
    }

    /// The NAS has no AI add-on, and Ask is part of that. Only the owner can add it.
    private var missing: some View {
        ScrollView {
            VStack(spacing: 4) {
                empty("Ask needs the AI add-on",
                      "It answers questions from your own files, with links to them. "
                          + (me?.owner == true ? "It runs on this NAS or on another computer on your network. You add it in Settings, NAS settings, Add-ons."
                             : "The owner of this NAS can add it."))
                if me?.owner == true {
                    PageLink { AddonsView() } label: { Text("Open Add-ons") }
                        .buttonStyle(.primary)
                        .accessibilityIdentifier("askAddons")
                }
            }
            .padding(.bottom, 28)
        }
        .refreshable { await look() }
    }

    private func empty(_ title: String, _ text: String) -> some View {
        EmptyNote(icon: "questionmark.bubble", title: title, text: text).padding(.horizontal, 16)
    }
}

/// The page of a file that an answer knows only by its number: the NAS is asked for the rest first.
struct AskFileView: View {
    @Environment(Session.self) private var session
    var id: Int
    @State private var file: Loaded<Item> = .waiting

    var body: some View {
        LoadedView(state: file, retry: load) { ItemView(item: $0) }
            .navigationBarTitleDisplayMode(.inline)
            .task { await load() }
    }

    private func load() async {
        guard file.value == nil else { return }
        await session.load($file) { try await $0.item(id) }
    }
}

/// Ask's options, which the web has behind "Options" on its page, under the same names. They're the
/// account's own and kept on the NAS, so they hold in the web app and on every device.
struct AskOptionsView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// What was just chosen, shown while it's on its way to the NAS and back.
    @State private var said: [String: String] = [:]
    @State private var choosing = false
    @State private var resetting = false
    @State private var problem: String?

    private var config: ServerConfig? { session.config }
    private var scope: String { said["ask.scope"] ?? config?.askScope ?? "" }

    var body: some View {
        NavigationStack {
            CardForm {
                Section {
                    Button { choosing = true } label: {
                        SettingsValue(title: "Ask about", icon: "folder", value: scope.isEmpty ? "Everything" : scope, leads: true)
                    }
                    .accessibilityIdentifier("askOptionFolder")
                    if !scope.isEmpty {
                        Button { save("ask.scope", "") } label: { SettingsLabel(title: "Ask about everything", icon: "square.stack.3d.up") }
                    }
                } footer: {
                    Text("What Ask starts with. You can choose another folder for one conversation on its page.")
                }
                choice("Sources under each answer", "ask.sources", now: config?.askFoldsSources == true ? "folded" : "open",
                       [("open", "Shown"), ("folded", "Folded away")])
                choice("Answers", "ask.length", now: config?.askDetailed == true ? "detailed" : "short",
                       [("short", "Short"), ("detailed", "Detailed")])
                choice("The conversation", "ask.keep", now: config?.askKeeps == false ? "false" : "true",
                       [("true", "Keep it when you leave the page"), ("false", "Start fresh each time")])
                if session.canEdit {
                    choice("Changing files by asking (“move all 2024 bills into Taxes”)", "ask.changes", now: config?.askChanges == false ? "off" : "preview",
                           [("preview", "On, always shown first"), ("off", "Off: Ask only answers")])
                }
                Section {
                    Button("Back to the defaults") { resetting = true }
                        .confirmationDialog("Put this section's options back to the defaults?", isPresented: $resetting, titleVisibility: .visible) {
                            Button("Back to the defaults") { reset() }
                        }
                        .accessibilityIdentifier("askOptionsReset")
                }
            }
            .navigationTitle("Ask options")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .sheet(isPresented: $choosing) { FolderPicker(title: "Ask about which folder?") { save("ask.scope", $0) } }
            .problem($problem)
        }
    }

    /// One option with its choices written out: some are whole sentences, too long for a menu at the
    /// end of a row.
    private func choice(_ title: String, _ key: String, now: String, _ options: [(value: String, label: String)]) -> some View {
        Section {
            Picker(title, selection: Binding(get: { said[key] ?? now }, set: { save(key, $0) })) {
                ForEach(options, id: \.value) { Text($0.label).foregroundStyle(Theme.ink).tag($0.value) }
            }
            .pickerStyle(.inline)
            .labelsHidden()
            .accessibilityIdentifier("askOption" + key.dropFirst("ask.".count).capitalized)
        } header: {
            Text(title).textCase(nil)
        }
    }

    private func save(_ key: String, _ value: String) {
        said[key] = value
        let sent: J = value == "true" || value == "false" ? .b(value == "true") : .s(value)
        Task {
            problem = await session.attempt { try await $0.setOption(key, to: sent) }
            await session.refreshConfig()
            // Unless something else was chosen for it meanwhile, which is on its way itself
            if said[key] == value { said[key] = nil }
        }
    }

    private func reset() {
        Task {
            problem = await session.attempt { try await $0.resetAskOptions() }
            await session.refreshConfig()
        }
    }
}
