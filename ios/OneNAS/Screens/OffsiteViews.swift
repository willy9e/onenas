import SwiftUI

// The owner's pages for copies kept somewhere that isn't the NAS, as the web app has them in Settings
// under Backups. Where the copies go, which folders and for how many days are settings, and stay in
// the settings' own form: these pages lead to it, and have what the form doesn't, which is how the
// last copy went and the buttons that start one.

/// What those pages share, and the settings file's with them: the words that stand in a page's place
/// when it isn't this account's or isn't on this NAS yet, and how a copy's standing is drawn.
enum Offsite {
    /// Why a page has nothing of its own to show.
    enum Shut: Equatable, Sendable {
        /// Another account than the owner's: the NAS turns it away at every one of these.
        case notOwner
        /// A OneNAS from before it had the page.
        case tooOld

        var icon: String { self == .notOwner ? "lock" : "arrow.down.circle" }

        var title: String {
            switch self {
            case .notOwner: "For the owner"
            case .tooOld: "Your OneNAS doesn't have this yet"
            }
        }

        var text: String {
            switch self {
            case .notOwner: "Your account can't open this page. Ask the owner."
            case .tooOld: "It comes with an update."
            }
        }

        /// What's known before the NAS is asked for anything: it has said who this is, and it isn't the
        /// owner. Nothing is held back until it has said.
        static func before(asking me: Me?) -> Shut? { me?.owner == false ? .notOwner : nil }
    }

    /// What a page got when it asked the NAS for itself.
    enum Found<Value> {
        case here(Value)
        case shut(Shut)

        var value: Value? {
            if case .here(let value) = self { return value }
            return nil
        }
    }

    /// Asks for a page of the owner's that a OneNAS may be too old to have: `work` gives nil then.
    /// Neither that nor being turned away is a fault to show in the page's place, and the page says
    /// each in plain words. Anything else that goes wrong is thrown on.
    @MainActor static func found<T>(_ work: () async throws -> T?) async throws -> Found<T> {
        do {
            guard let value = try await work() else { return .shut(.tooOld) }
            return .here(value)
        } catch APIError.notAllowed {
            return .shut(.notOwner)
        }
    }

    /// How a copy stands, by the NAS's word for it.
    enum Stage: Equatable, Sendable {
        case done, failed, running
        /// Off-site copies wait for the owner's word, because a lot of files changed at once.
        case held
        /// No word at all, or one a newer OneNAS has.
        case other

        init(_ state: String?) {
            switch state {
            case "done": self = .done
            case "failed": self = .failed
            case "running": self = .running
            case "held": self = .held
            default: self = .other
            }
        }

        /// What the web says with a tick, a cross or three dots, for VoiceOver, which has no mark to go by.
        var spoken: String {
            switch self {
            case .done: "Done"
            case .failed: "Failed"
            case .running: "Under way"
            case .held: "On hold"
            case .other: ""
            }
        }

        var standing: Upkeep.Standing {
            switch self {
            case .done: .good
            case .failed: .critical
            case .held: .caution
            case .running, .other: .unknown
            }
        }
    }

    /// How something that was just tried went, in words.
    struct Outcome: Equatable {
        var words: String
        var ok: Bool
    }

    /// Something was asked for that the NAS only starts on once it has answered. Until what it says
    /// has changed, or it has been asked a few more times, there may be something to come, and the
    /// page goes on looking.
    struct Expecting<Status: Equatable>: Equatable {
        /// What the NAS said before it was asked.
        var before: Status?
        /// How often it has been asked since.
        var looks = 0

        /// A NAS that hasn't begun after this many looks, a few seconds apart, isn't going to.
        static var most: Int { 6 }

        /// What's left to wait for now that the NAS says `now`: nothing once that's news.
        func after(_ now: Status?) -> Expecting? {
            now == before && looks + 1 < Self.most ? Expecting(before: before, looks: looks + 1) : nil
        }
    }

    /// Why something didn't work, for a person. A OneNAS from before it could do what's asked answers
    /// with its framework's own "Not Found", which says nothing to anybody: in its place, what the
    /// pages say of such a OneNAS.
    static func plain(_ why: String?) -> String? {
        why == "Not Found" ? "\(Shut.tooOld.title). \(Shut.tooOld.text)" : why
    }

    /// When the NAS wrote something down, as the app writes a moment: "Today 3:01 AM", "Dec 21 3:01 AM".
    static func when(_ at: String?) -> String? { Upkeep.dayTime(Upkeep.moment(at)) }

    /// A copy's standing in one breath, for VoiceOver: "Failed. That bucket doesn't exist. Today 3:01 AM".
    /// The NAS's own words may begin with how it stands, and then that isn't said twice.
    static func spoken(_ stage: Stage, _ message: String, _ details: String) -> String {
        let first = message.lowercased().hasPrefix(stage.spoken.lowercased()) ? "" : stage.spoken
        return [first, message, details].filter { !$0.isEmpty }.joined(separator: ". ")
    }
}

extension Offsite.Found: Equatable where Value: Equatable {}

extension Session {
    /// `load`, for a page of the owner's: see `Offsite.found`.
    func loadOwners<T>(_ into: Binding<Loaded<Offsite.Found<T>>>, round: Binding<Round>, _ work: (OneNASClient) async throws -> T?) async {
        await load(into, round: round) { client in
            try await Offsite.found { try await work(client) }
        }
    }
}

// MARK: - What the pages are made of

extension Offsite {
    /// One of these pages around what it loads. For another account than the owner's, and on a OneNAS
    /// from before it had the page, a few plain words stand in its place: there are no buttons then
    /// that the NAS would only refuse.
    struct OwnersPage<Value, Content: View>: View {
        @Environment(Session.self) private var session
        var state: Loaded<Found<Value>>
        var retry: () async -> Void
        @ViewBuilder var content: (Value) -> Content

        var body: some View {
            if let shut = Shut.before(asking: session.config?.me) {
                ShutNote(why: shut)
            } else {
                LoadedView(state: state, retry: retry, showsWayOut: false) { found in
                    switch found {
                    case .here(let value): content(value)
                    case .shut(let why): ShutNote(why: why)
                    }
                }
            }
        }
    }

    /// In a page's place: why there's nothing of it, and for a OneNAS that's too old, the way to a newer one.
    struct ShutNote: View {
        var why: Shut

        var body: some View {
            ScrollView {
                EmptyNote(icon: why.icon, title: why.title, text: why.text) {
                    if why == .tooOld { TextLink("Updates", to: .setting("updates")) }
                }
                .padding(.horizontal, 16)
            }
        }
    }

    /// What a page is for, above its cards: the web's quiet paragraph over each part of its settings.
    struct Intro: View {
        var text: String

        init(_ text: String) { self.text = text }

        var body: some View {
            Text(text).font(.subheadline).foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
        }
    }

    /// Small print on a card.
    struct Small: View {
        var text: String

        init(_ text: String) { self.text = text }

        var body: some View {
            Text(text).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        }
    }

    /// How a copy went or is going: the NAS's own words beside a mark for it, when it wrote them under
    /// that, and then what else there is to say. The mark is the web's tick, cross or three dots; a
    /// copy that failed has the card's edge say so too.
    struct StandingCard<More: View>: View {
        var stage: Stage
        var message: String
        /// Quietly under the message: when, and how many.
        var details: String
        @ViewBuilder var more: More

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: Theme.corner, style: .continuous)
            HStack(alignment: .top, spacing: 12) {
                if stage == .running {
                    ProgressView().iconColumn(24).accessibilityHidden(true)
                } else {
                    Upkeep.StandingMark(standing: stage.standing)
                }
                VStack(alignment: .leading, spacing: 10) {
                    VStack(alignment: .leading, spacing: 3) {
                        // What the storage answered, or where a folder went, may be wanted somewhere else
                        Text(message).font(.subheadline).foregroundStyle(Theme.ink).textSelection(.enabled)
                        if !details.isEmpty { Text(details).font(.footnote).foregroundStyle(Theme.muted) }
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(Offsite.spoken(stage, message, details))
                    .accessibilityIdentifier("offsiteStanding")
                    more
                }
                .wordsColumn()
                Spacer(minLength: 0)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(stage == .failed ? Theme.warn.opacity(0.5) : Theme.line.opacity(0.7)))
        }
    }

    /// How a try went, under the button that started it. It's read out when it comes: it may be minutes
    /// after the tap, with VoiceOver somewhere else on the page.
    struct OutcomeLine: View {
        var outcome: Outcome

        var body: some View {
            Label {
                Text(outcome.words).font(.footnote).foregroundStyle(outcome.ok ? Theme.ink : Theme.warn)
                    .fixedSize(horizontal: false, vertical: true)
            } icon: {
                Image(systemName: outcome.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(outcome.ok ? Theme.good : Theme.caution)
            }
            .aloud(outcome.words)
        }
    }

    /// Something the NAS is being asked for, while the answer is on its way.
    struct Waiting: View {
        var words: String

        init(_ words: String) { self.words = words }

        var body: some View {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                ProgressView().controlSize(.small).accessibilityHidden(true)
                Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
        }
    }
}

// MARK: - Off-site backup

/// How sending OneNAS's own backups somewhere else went, with a way to try the storage and to send the
/// newest backup now: what the web app has around its Off-site copy settings. For the owner.
struct OffsiteBackupView: View {
    @Environment(Session.self) private var session
    @State private var state: Loaded<Offsite.Found<OffsiteState>> = .waiting
    /// The page asks again by itself while a backup is on its way, and may be pulled down meanwhile.
    @State private var round = Round()
    /// The storage is being tried, which takes the NAS up to a few minutes.
    @State private var testing = false
    /// How the last try went, for as long as the page is looked at.
    @State private var tested: Offsite.Outcome?
    @State private var sending = false
    /// "Send now" was asked for, and the NAS hasn't said yet that it has begun.
    @State private var expecting: Offsite.Expecting<OffsiteState.Status>?
    @State private var problem: String?
    @State private var said: Said?

    nonisolated static let intro = "Also send each night's backup somewhere that isn't this NAS, so a fire, theft or a failed array doesn't take the backups with it. Everything is encrypted with your passphrase before it leaves, so the storage company can't read it."
    /// What the web says when the storage took the test file and gave it back.
    nonisolated static let works = "It works: OneNAS wrote, read back and deleted a test file there, encrypted."
    /// What the NAS itself answers to the page's two buttons while there's nowhere to send a backup.
    nonisolated static let unready = (title: "Off-site backup isn't set up", text: "Fill in where to send backups, and a passphrase of at least 10 characters.")
    nonisolated static let sendingNow = "Sending. This page shows how it went when it's done."

    var body: some View {
        Offsite.OwnersPage(state: state, retry: load) { off in
            Upkeep.Scroll(most: 760) {
                Offsite.Intro(Self.intro)
                if let status = off.status {
                    Offsite.StandingCard(stage: Offsite.Stage(status.state), message: status.message ?? "", details: Self.details(status)) { EmptyView() }
                }
                if off.configured == true { ready(off) } else { setUpFirst }
            }
            .pulledDown { await load() }
            .keepsCurrent(every: 3, while: Offsite.Stage(off.status?.state) == .running || expecting != nil, load)
        }
        .navigationTitle("Off-site backup")
        .problem($problem)
        .said($said)
        .task { await load() }
        // A try was of the settings as they were. Back from changing them, the page doesn't go on
        // saying that the storage works, or that it doesn't
        .onDisappear { tested = nil }
    }

    /// "Today 3:01 AM · 14 kept there"
    nonisolated static func details(_ status: OffsiteState.Status) -> String {
        let kept = status.kept ?? 0
        return [Offsite.when(status.at), kept > 0 ? "\(kept.formatted()) kept there" : nil].compactMap { $0 }.joined(separator: " · ")
    }

    /// Where the backups go, in the NAS's own name for the kind of place.
    nonisolated static func place(_ off: OffsiteState) -> String? {
        guard let kind = off.kind, !kind.isEmpty else { return nil }
        return off.kinds?[kind] ?? kind
    }

    // ---------------------------------------------------------------- the page

    private func ready(_ off: OffsiteState) -> some View {
        TitledCard(title: "Off-site copy") {
            if let place = Self.place(off) { Upkeep.Fact(label: "Send backups to", value: place) }
            if off.status == nil { Offsite.Small("Nothing has been sent there yet.") }
            Flow {
                Button("Test it", action: test)
                    .disabled(testing)
                    .accessibilityIdentifier("offsiteTest")
                // Without a backup the NAS has nothing to send, and says so to whoever asks
                if off.newestLocal != nil {
                    Button("Send the newest backup now") { send(after: off.status) }
                        .disabled(sending)
                        .accessibilityIdentifier("offsiteSend")
                }
            }
            .buttonStyle(.quiet)
            if testing {
                Offsite.Waiting("Testing…")
            } else if let tested {
                Offsite.OutcomeLine(outcome: tested).accessibilityIdentifier("offsiteTested")
            }
            if off.newestLocal == nil {
                VStack(alignment: .leading, spacing: 4) {
                    Text("There's no backup to send yet.").font(.footnote).foregroundStyle(Theme.ink)
                    TextLink("Backups", to: Page.status.route, small: true)
                }
            }
            TextLink("Off-site copy settings", to: .setting("offsite"), small: true)
        }
    }

    /// Nowhere to send them yet: the way to where that's filled in, in place of two buttons that
    /// the NAS would only refuse.
    private var setUpFirst: some View {
        Upkeep.Notice(icon: "externaldrive.badge.icloud", title: Self.unready.title, text: Self.unready.text) {
            TextLink("Set it up", to: .setting("offsite"), small: true).accessibilityIdentifier("offsiteSetUp")
        }
    }

    // ---------------------------------------------------------------- doing it

    private func load() async {
        guard Offsite.Shut.before(asking: session.config?.me) == nil else { return }
        await session.loadOwners($state, round: $round) { try await $0.offsite() }
        if let waited = expecting { expecting = waited.after(state.value?.value?.status) }
    }

    private func test() {
        guard let asked = session.client else { return }
        testing = true
        tested = nil
        Task {
            var worked = false
            let why = await session.attempt {
                try await $0.testOffsite()
                worked = true
            }
            testing = false
            // Minutes may have gone by: an answer to what another sign-in asked is nobody's
            guard session.client === asked else { return }
            if worked {
                tested = Offsite.Outcome(words: Self.works, ok: true)
            } else if let why = Offsite.plain(why) {
                tested = Offsite.Outcome(words: why, ok: false)
            }
        }
    }

    private func send(after before: OffsiteState.Status?) {
        sending = true
        Task {
            defer { sending = false }
            var began = false
            problem = Offsite.plain(await session.attempt(inDoubt: "It may be sending all the same: look again in a while.") {
                try await $0.sendBackupOffsite()
                began = true
            })
            if began {
                expecting = Offsite.Expecting(before: before)
                said = Said(Self.sendingNow)
            }
            await load()
        }
    }
}
