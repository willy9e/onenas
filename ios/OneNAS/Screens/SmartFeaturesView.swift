import SwiftUI

/// Search by meaning, and photo search and tags: the two rows at the top of the web app's Settings,
/// Smart features. Each needs a model, which the NAS downloads once the owner turns it on; then it
/// goes through the files or photos that are there already. The owner's to change. The rest of that
/// page of the web's (faces, the check for nudity, the photo folders) is in NAS settings, under
/// Smart features.
struct SmartFeaturesView: View {
    @Environment(Session.self) private var session
    @State private var both: Loaded<Both> = .waiting
    /// The page asks again by itself and after every change, and the answers can come in any order.
    @State private var round = Round()
    /// The ones being turned on or off, until the NAS has said how they stand now.
    @State private var changing: Set<SmartFeature> = []
    /// The NAS is being told to try the graphics chip, or to do without it.
    @State private var changingChip = false
    /// The ones seen downloading from this page: when one is through, the page says how it ended.
    @State private var watched: Set<SmartFeature> = []
    /// Whether photo search was on when the rest of the app was last told to ask about it.
    @State private var toldOthers: Bool?
    @State private var problem: String?
    @State private var said: Said?

    var body: some View {
        LoadedView(state: both, retry: load, showsWayOut: false) { both in
            let owner = Self.isOwners(session.config?.me.owner, both)
            Upkeep.Scroll(most: 760) {
                quiet(Self.intro).padding(.horizontal, 4)
                if !owner { Upkeep.Notice(icon: "lock", text: Self.ownersWords) }
                ForEach(SmartFeature.allCases) { card($0, in: both, owner: owner) }
                if owner { aboutAI }
            }
            .animation(.snappy, value: both)
            .pulledDown { await load() }
            .keepsCurrent(every: Self.pace(both) ?? 0, while: Self.pace(both) != nil, load)
        }
        .navigationTitle("Smart features")
        .problem($problem)
        .said($said)
        .task { await load() }
    }

    // ---------------------------------------------------------------- a feature

    /// One of the two: what it does in the web's words, how it stands, and what can be done about it.
    private func card(_ feature: SmartFeature, in both: Both, owner: Bool) -> some View {
        let heard = both[feature]
        return VStack(alignment: .leading, spacing: 12) {
            head(feature, heard.state)
            if let state = heard.state {
                if state.downloading { download(state) }
                if let step = Self.step(for: state, owner: owner) { button(step, feature, state) }
            }
            if let note = Self.note(for: heard, owner: owner) { quiet(note) }
            // An update is the owner's to install
            if heard == .missing, owner { TextLink("Updates", to: .setting("updates"), small: true) }
            if both.behind.contains(feature) { quiet(Self.behindWords) }
            if feature == .pictures, owner, let chip = both.chip {
                CardDivider()
                self.chip(chip)
            }
        }
        .card(padding: 16)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(Self.id("smart", feature))
    }

    /// Its name, with the web's chip beside it once it works, what it does, and what went wrong
    /// with its download in the NAS's own words.
    private func head(_ feature: SmartFeature, _ state: SmartState?) -> some View {
        let name = Text(feature.name).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
        return VStack(alignment: .leading, spacing: 4) {
            Group {
                if let chip = state.flatMap({ Self.chip(for: $0) }) {
                    Upkeep.NameAndChips { name } chips: { Chip(text: chip) }
                } else {
                    name
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            Text(feature.what).font(.footnote).foregroundStyle(Theme.muted)
            if let trouble = state.flatMap({ Self.trouble($0) }) {
                Text(trouble).font(.footnote).foregroundStyle(Theme.warn)
            }
        }
        .wordsColumn()
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// How far the model is on its way to the NAS, and that nobody has to stay for it.
    private func download(_ state: SmartState) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(Self.progress(state)).font(.subheadline).monospacedDigit().foregroundStyle(Theme.ink)
            ProgressView(value: Self.share(state)).tint(Theme.shared.accent).accessibilityHidden(true)
            quiet(Self.goesOn)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.updatesFrequently)
    }

    /// The owner's button. It can't be tapped again while the NAS is being told, and has a wheel
    /// beside it meanwhile: a slow NAS takes its time to answer.
    private func button(_ step: Step, _ feature: SmartFeature, _ state: SmartState) -> some View {
        let busy = changing.contains(feature)
        return HStack(spacing: 10) {
            switch step {
            case .turnOn:
                // After a download that went wrong this is the way to try again, as on the web
                Button(Self.turnOn(state)) { turn(feature, on: true) }
                    .buttonStyle(.primary)
                    .disabled(busy)
                    .accessibilityLabel(Self.turnOnSpoken(feature, state))
                    .accessibilityIdentifier(Self.id("smartOn", feature))
            case .turnOff:
                // The web turns it off at once. Here the button is under a thumb that scrolls the
                // page, and it's everybody's search that a slip would turn off
                AskingButton("Turn off", question: Self.question(feature), detail: Self.staysWords, yes: "Turn off") { turn(feature, on: false) }
                    .buttonStyle(.quiet)
                    .controlSize(.small)
                    .disabled(busy)
                    .accessibilityLabel("Turn off \(feature.inLine)")
                    .accessibilityIdentifier(Self.id("smartOff", feature))
            }
            if busy { ProgressView().accessibilityLabel("Working…") }
        }
    }

    /// Under photo search once that works, on a NAS with an Intel graphics chip: trying it, how it
    /// measured, and doing without it.
    private func chip(_ chip: PictureChip) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Upkeep.NameAndChips {
                    Text("Photo search on the graphics chip").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                } chips: {
                    Chip(text: "Intel, optional")
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    if chip.isMoving { ProgressView().controlSize(.small).accessibilityHidden(true) }
                    Text(Self.words(for: chip)).font(.footnote).foregroundStyle(Self.isTrouble(chip) ? Theme.warn : Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
            }
            if Self.isTrouble(chip) { TextLink("Updates", to: .setting("updates"), small: true) }
            if !chip.building {
                HStack(spacing: 10) {
                    AskingButton(chip.on ? "Turn off" : "Try it", question: chip.on ? Self.chipOffQuestion : Self.chipQuestion,
                                 detail: chip.on ? Self.chipOffWords : Self.chipTryWords, yes: chip.on ? "Turn off" : "Try it") { useChip(!chip.on) }
                        .buttonStyle(.quiet)
                        .controlSize(.small)
                        .disabled(changingChip)
                        .accessibilityLabel(chip.on ? "Turn off photo search on the graphics chip" : "Try photo search on the graphics chip")
                        .accessibilityIdentifier("smartChip")
                    if changingChip { ProgressView().accessibilityLabel("Working…") }
                }
            }
        }
        .wordsColumn()
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The web page's note at its foot: what the AI add-on does on top of this, and the way to it.
    @ViewBuilder private var aboutAI: some View {
        let added = session.has(addon: "ai")
        Upkeep.Notice(icon: "sparkles", text: Self.aiWords(added: added)) {
            if added {
                TextLink("Its settings", to: .setting("aiaddon"), small: true)
                    .accessibilityLabel("The AI add-on's settings")
            } else {
                PageLink { AddonsView() } label: {
                    // A line of small type is too little to hit: a finger may land above or below it
                    Text("Add-ons").font(.footnote.weight(.medium)).foregroundStyle(Theme.shared.accent)
                        .padding(.vertical, 13).contentShape(Rectangle())
                }
                .buttonStyle(.borderless)
                .padding(.vertical, -13)
            }
        }
    }

    private func quiet(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }

    // ---------------------------------------------------------------- what the NAS said

    /// What the NAS said of one of the two.
    enum Heard: Equatable, Sendable {
        case said(SmartState)
        /// An older OneNAS, which hasn't got it yet: there's nothing at its address.
        case missing
        /// Not for this account to see. The NAS tells the owner, and of photo search every account
        /// that isn't kept to some folders.
        case refused
        /// No answer that could be read, and none from before either.
        case unread

        var state: SmartState? { if case .said(let state) = self { state } else { nil } }
    }

    /// How both stand, as far as the NAS said.
    struct Both: Equatable, Sendable {
        var meaning = Heard.unread
        var pictures = Heard.unread
        /// The ones the NAS didn't answer for this time: what the page has of them is from before.
        var behind: Set<SmartFeature> = []
        /// Photo search on the graphics chip, where the NAS has one and photo search works.
        var chip: PictureChip?

        subscript(feature: SmartFeature) -> Heard {
            get { feature == .meaning ? meaning : pictures }
            set { if feature == .meaning { meaning = newValue } else { pictures = newValue } }
        }
    }

    /// What came of asking about one of them: how it stands, or why that couldn't be had.
    typealias Answer = Result<SmartState, any Error>

    /// The same of the graphics chip. Nil when it wasn't asked about.
    typealias ChipAnswer = Result<PictureChip, any Error>

    /// Asks the NAS about both at once: the page waits as long as the slower of the two takes, and
    /// not for one after the other. What went wrong with either comes back with it. Once photo search
    /// works, it's asked about the graphics chip as well, as on the web.
    nonisolated static func ask(_ client: OneNASClient) async -> (meaning: Answer, pictures: Answer, chip: ChipAnswer?) {
        async let meaning = answer { try await client.state(of: .meaning) }
        let pictures = await answer { try await client.state(of: .pictures) }
        var chip: ChipAnswer?
        if case .success(let state) = pictures, state.works { chip = await answer { try await client.pictureChip() } }
        return (await meaning, pictures, chip)
    }

    private nonisolated static func answer<T: Sendable>(_ ask: @Sendable () async throws -> T) async -> Result<T, any Error> {
        do { return .success(try await ask()) } catch { return .failure(error) }
    }

    /// What the page has after both were asked for. The web leaves out the row of one that didn't
    /// answer; here each says why it isn't there: an older OneNAS hasn't got it (404), or it isn't for
    /// this account (403). One that couldn't be read this time stays as it was `before`. With no word
    /// of either there's no page to show, and when the NAS isn't answering at all, that is what's said.
    nonisolated static func take(meaning: Answer, pictures: Answer, chip: ChipAnswer? = nil, over before: Both?) throws -> Both {
        var now = Both()
        var failed: [any Error] = []
        for (feature, answer) in [(SmartFeature.meaning, meaning), (.pictures, pictures)] {
            switch answer {
            case .success(let state): now[feature] = .said(state)
            case .failure(APIError.notSignedIn): throw APIError.notSignedIn
            case .failure(APIError.notFound): now[feature] = .missing
            case .failure(APIError.notAllowed): now[feature] = .refused
            case .failure(let error):
                // Called off: that says nothing of the NAS, and nothing on the page changes for it
                if error is CancellationError { throw error }
                failed.append(error)
                if let was = before?[feature], was != .unread {
                    now[feature] = was
                    now.behind.insert(feature)
                }
            }
        }
        if failed.count == SmartFeature.allCases.count {
            if let gone = failed.first(where: { if case APIError.unreachable = $0 { true } else { false } }) { throw gone }
            if now.behind.isEmpty { throw failed[0] }
        }
        now.chip = try take(chip, over: before?.chip, behind: now.behind.contains(.pictures))
        return now
    }

    /// What the page has of the graphics chip. Nothing where there's none to try, nor on a OneNAS that
    /// doesn't know of it (404). One that couldn't be read this time stays as it was `before`.
    private nonisolated static func take(_ chip: ChipAnswer?, over before: PictureChip?, behind: Bool) throws -> PictureChip? {
        switch chip {
        case .success(let now)?: return now.isOffered ? now : nil
        case .failure(APIError.notSignedIn)?: throw APIError.notSignedIn
        case .failure(APIError.notFound)?, .failure(APIError.notAllowed)?: return nil
        case .failure(let error)?:
            if error is CancellationError { throw error }
            return before
        // Not asked, for photo search itself couldn't be read, or is off
        case nil: return behind ? before : nil
        }
    }

    /// How often the page asks again, in seconds. Nil when there's nothing to wait for.
    ///
    /// While a model is on its way: every other second, about as the web does. While the graphics chip
    /// is made ready or measured: every five seconds, also as the web does. While the NAS goes
    /// through the files or photos: twice a minute. It does that only "while nobody's using OneNAS",
    /// and whatever this page asks counts as somebody using it for the next 20 seconds
    /// (app/onenas/background.py). Asked every few seconds, it would get through one batch a minute,
    /// and the number would hardly move for being watched.
    nonisolated static func pace(_ both: Both) -> Double? {
        let states = SmartFeature.allCases.compactMap { both[$0].state }
        if states.contains(where: \.downloading) { return 2 }
        if both.chip?.isMoving == true { return 5 }
        if states.contains(where: { $0.works && ($0.left ?? 0) > 0 }) { return 30 }
        return nil
    }

    /// Whether the buttons are offered. Until the NAS has said whose account this is, they are,
    /// unless it has just refused what it only tells the owner.
    nonisolated static func isOwners(_ owner: Bool?, _ both: Both) -> Bool {
        owner ?? (both.meaning != .refused)
    }

    /// What can be done about one of them from this page.
    enum Step: Equatable, Sendable {
        case turnOn, turnOff
    }

    /// The button on a card. None for an account that isn't the owner's, which the NAS would
    /// refuse, and none while a model is on its way: the NAS has no way to call that off.
    nonisolated static func step(for state: SmartState, owner: Bool) -> Step? {
        guard owner, !state.downloading else { return nil }
        return state.works ? .turnOff : .turnOn
    }

    /// The quiet line on a card: why the NAS said nothing of it, or that it's off, for an account
    /// that has no button to see that by. Nil when the card says how it stands some other way.
    nonisolated static func note(for heard: Heard, owner: Bool) -> String? {
        switch heard {
        case .missing: missingWords
        case .refused: refusedWords
        case .unread: unreadWords
        case .said(let state): owner || state.downloading || state.works ? nil : offWords
        }
    }

    /// What went wrong with its download, in the NAS's own words. Not over one that works all the
    /// same, where Photos' own note leaves them out too.
    nonisolated static func trouble(_ state: SmartState) -> String? {
        guard let error = state.error, !error.isEmpty, !state.works, !state.downloading else { return nil }
        return error
    }

    // ---------------------------------------------------------------- the words

    nonisolated static let intro = "These run on the NAS itself, on any processor, while nobody's using OneNAS. Nothing leaves your network."
    nonisolated static let ownersWords = "Smart features are the owner's to turn on and off."
    nonisolated static let offWords = "Off. The owner can turn it on."
    nonisolated static let missingWords = "Your OneNAS doesn't have this yet. It comes with an update."
    nonisolated static let refusedWords = "This account can't see whether it's on. The owner can."
    nonisolated static let unreadWords = "Couldn't be read just now. Pull down to try again."
    nonisolated static let behindWords = "Couldn't be read just now: this is from before. Pull down to try again."
    /// Under a download: it's the NAS that downloads, so nobody has to stay and watch.
    nonisolated static let goesOn = "You can leave this page: the NAS goes on downloading."
    /// Before one is turned off: what that doesn't undo.
    nonisolated static let staysWords = "It's off for everyone on this NAS then. What the NAS downloaded and has learned so far stays, so turning it on again needs no new download."

    /// The web's chip on one that works: "On", and how many files or photos the NAS hasn't got to yet.
    nonisolated static func chip(for state: SmartState) -> String? {
        guard state.works, !state.downloading else { return nil }
        guard let left = state.left, left > 0 else { return "On" }
        return "On, \(left.formatted()) to go"
    }

    /// How much the NAS has to download before it works, as the web writes sizes. Nil when the model
    /// is there already, or the NAS didn't say.
    nonisolated static func toDownload(_ state: SmartState) -> String? {
        guard !state.ready, let bytes = state.bytes, bytes > 0 else { return nil }
        return Words.size(bytes)
    }

    /// The web's button: "Turn on (131.2 MB)". The size is on it, so it's read before anything starts.
    nonisolated static func turnOn(_ state: SmartState) -> String {
        "Turn on" + (toDownload(state).map { " (\($0))" } ?? "")
    }

    /// The same for VoiceOver, which reads a button by itself: which of the two it turns on.
    nonisolated static func turnOnSpoken(_ feature: SmartFeature, _ state: SmartState) -> String {
        "Turn on \(feature.inLine)" + (toDownload(state).map { ", \($0) to download" } ?? "")
    }

    /// How much of the model is on the NAS, from 0 to 100. The NAS may not have counted yet.
    nonisolated static func percent(_ state: SmartState) -> Int { min(100, max(0, state.percent ?? 0)) }

    /// The same for the bar, from 0 to 1.
    nonisolated static func share(_ state: SmartState) -> Double { Double(percent(state)) / 100 }

    /// Over the bar. The web has a wheel and the number alone, at the end of the row that says what it's
    /// about; here they're on a line of their own, which VoiceOver also reads by itself.
    nonisolated static func progress(_ state: SmartState) -> String { "Downloading… \(percent(state))%" }

    /// What's asked before one is turned off.
    nonisolated static func question(_ feature: SmartFeature) -> String { "Turn off \(feature.inLine)?" }

    /// What's said after a tap on Turn on or Turn off, once the NAS has said how it stands now.
    /// Nothing when nothing came of it. Nothing either while the NAS looks over a model it has
    /// already: that's no download, and `ended` says in a moment that it's on.
    nonisolated static func done(_ feature: SmartFeature, on: Bool, _ now: SmartState) -> String? {
        if !on { return now.works || now.downloading ? nil : "\(feature.name) is off" }
        if now.downloading { return now.ready ? nil : "Download started" }
        if now.works { return "\(feature.name) is on" }
        // A NAS with no way out to the internet is through with the download before the page can
        // look. The NAS forgets what went wrong before as it starts, so these words are about now
        return trouble(now) == nil ? nil : ended(feature, now)
    }

    /// How a download that was watched from this page ended. The page may not have looked for days,
    /// in a tab nobody went back to, and the web app can have turned it off again since: with the
    /// model on the NAS and nothing gone wrong, the download did finish.
    nonisolated static func ended(_ feature: SmartFeature, _ now: SmartState) -> String {
        if now.works { return "\(feature.name) is on" }
        if now.ready, trouble(now) == nil { return "\(feature.name) is off" }
        return "\(feature.name): the download didn't finish"
    }

    /// The web's note about the AI add-on, for a NAS that has it and for one that hasn't.
    nonisolated static func aiWords(added: Bool) -> String {
        added ? "The AI add-on writes summaries, reads hard scans and answers questions in Ask."
              : "OneNAS reads common bills, receipts and statements by rules. For summaries, messy scans, better filing and Ask (questions answered from your files), add the AI add-on: it runs on this NAS or on another computer."
    }

    nonisolated static let chipQuestion = "Try photo search on the graphics chip?"
    nonisolated static let chipTryWords = "OneNAS rebuilds its worker (a few minutes; background work pauses meanwhile), then measures the chip against the processor and only uses it if it's faster. You can turn it off again here."
    nonisolated static let chipOffQuestion = "Turn off photo search on the graphics chip?"
    nonisolated static let chipOffWords = "OneNAS rebuilds its worker without it, which takes a few minutes. Photos are searched all the same, on the processor."

    /// The worker couldn't be built for the chip.
    nonisolated static func isTrouble(_ chip: PictureChip) -> Bool { chip.failed && !chip.building }

    /// How it stands with the graphics chip, in the web's words.
    nonisolated static func words(for chip: PictureChip) -> String {
        if chip.building { return "Rebuilding the worker for it. This takes a few minutes; photo search carries on afterwards." }
        if isTrouble(chip) { return "The worker couldn't be built for it, so nothing changed. The end of the update log, under Updates, says why." }
        if !chip.on {
            return "Makes photos searchable faster on a big library. OneNAS rebuilds its worker for it (a few minutes, about 750 MB more on the drive with the model the chip uses, more memory while it runs), measures the chip against the processor on this NAS, and only uses it if it's clearly faster."
        }
        guard let test = chip.test else { return "On. Measuring it against the processor…" }
        // The NAS ends some of its reasons with a stop, and some not
        let why = (test.why ?? "").trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        if test.waiting == true { return "On. \(why.isEmpty ? "" : why + ". ")Photos are learned on the processor meanwhile." }
        var times = ""
        if let slow = test.cpuMs, let fast = test.chipMs {
            times = " (8 photos: \(thousandths(slow)) on the processor, \(thousandths(fast)) on the chip)"
        }
        guard test.use else { return "Built, but not used\(why.isEmpty ? "" : ". " + why)\(times)." }
        guard let slow = test.cpuMs, let fast = test.chipMs else { return "In use." }
        return "In use: about \((slow / max(1, fast)).formatted(.number.precision(.fractionLength(1))))× as fast as the processor here\(times)."
    }

    /// "812.4 ms"
    private nonisolated static func thousandths(_ ms: Double) -> String { "\(ms.formatted(.number.precision(.fractionLength(0...1)))) ms" }

    /// "smartOnMeaning": what a test finds a card or its button by.
    nonisolated static func id(_ what: String, _ feature: SmartFeature) -> String { what + feature.rawValue.capitalized }

    // ---------------------------------------------------------------- doing it

    private func load() async { _ = await look() }

    /// Asks the NAS how both stand, and puts that on the page. It gives back what this very asking
    /// brought, nil when that was nothing: after a change that's how things stood once it was made,
    /// also when the page asked again meanwhile and shows that later answer.
    private func look() async -> Both? {
        var brought: Both?
        await session.load($both, round: $round) { client in
            let heard = await Self.ask(client)
            // The app went to another NAS meanwhile: these are the old one's answers
            guard session.client === client else { throw CancellationError() }
            let now = try Self.take(meaning: heard.meaning, pictures: heard.pictures, chip: heard.chip, over: both.value)
            brought = now
            return now
        }
        if let now = both.value { tell(now) }
        return brought
    }

    /// After the page was read. A download that was watched here says how it ended, also to somebody
    /// who doesn't see the bar. And the rest of the app hears that photo search came or went: Photos
    /// and Search have a box for it. That's asked for by itself, and not waited for: the page's own
    /// asking again may be called off as soon as what it brought is on the page.
    private func tell(_ now: Both) {
        var news: [String] = []
        for feature in SmartFeature.allCases where !now.behind.contains(feature) {
            guard let state = now[feature].state else { continue }
            if state.downloading {
                watched.insert(feature)
            } else if watched.remove(feature) != nil {
                news.append(Self.ended(feature, state))
            }
        }
        // Both can be through between one look and the next
        if !news.isEmpty { said = Said(news.joined(separator: ". ")) }
        guard let pictures = now.pictures.state, !now.behind.contains(.pictures) else { return }
        if pictures.on != (session.config?.pictures == true), toldOthers != pictures.on {
            toldOthers = pictures.on
            Task { await session.refreshConfig() }
        }
    }

    /// Has the NAS try the graphics chip, or do without it. The NAS says why when it can't.
    private func useChip(_ on: Bool) {
        guard !changingChip else { return }
        changingChip = true
        Task {
            problem = await session.attempt { try await $0.usePictureChip(on) }
            await load()
            changingChip = false
        }
    }

    /// Tells the NAS, and reads the page again. It goes on if the page is left meanwhile: the NAS
    /// has been told by then, and a page that's come back to should say what came of it.
    private func turn(_ feature: SmartFeature, on: Bool) {
        guard !changing.contains(feature) else { return }
        changing.insert(feature)
        Task {
            let why = await session.attempt { client in
                if on { try await client.turnOn(feature) } else { try await client.turnOff(feature) }
            }
            // Whatever came of it, the page shows how it stands now
            let after = await look()
            changing.remove(feature)
            if let why {
                problem = why
            } else if let after, !after.behind.contains(feature), let now = after[feature].state, let words = Self.done(feature, on: on, now) {
                said = Said(words)
            }
        }
    }
}

extension SmartFeature {
    /// The web's name for it.
    var name: String {
        switch self {
        case .meaning: "Search by meaning"
        case .pictures: "Photo search and tags"
        }
    }

    /// The name in the middle of a line.
    var inLine: String {
        switch self {
        case .meaning: "search by meaning"
        case .pictures: "photo search and tags"
        }
    }

    /// What it does, in the web's words.
    var what: String {
        switch self {
        case .meaning: "Finds “what I paid the roofer” even if the file never says roofer, and suggests folders from where files like it already are."
        case .pictures: "Search photos by what's in them, like “dog on the beach”, and tag the clear ones: beach, dog, birthday, food."
        }
    }
}
