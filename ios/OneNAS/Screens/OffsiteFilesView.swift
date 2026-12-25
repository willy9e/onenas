import SwiftUI

extension Offsite {
    /// A folder that's being put back from there. An older NAS says nothing of one until it's done with it,
    /// so the app keeps in mind that it asked.
    struct PutBack: Equatable, Identifiable, Sendable {
        let id = UUID()
        var folder: String
        /// "current" for the latest copy, or the night whose earlier versions it is.
        var night: String
        /// Where on the NAS it's being copied to.
        var to: String
        /// What the NAS said of the folder put back last, and when it wrote that down, right before it
        /// was asked for this one: word of this one is what's different.
        var before: FilesOffsite.Restored?
        var beforeAt: String?
        var since = Date.now

        /// The NAS gives the storage a day for one folder. It has written down how that went by then.
        static let longest: TimeInterval = 24 * 3600 + 600

        /// How it went, once what the NAS says of the folder put back last is about this one. Nil until then.
        func outcome(in status: FilesOffsite.Status?) -> FilesOffsite.Restored? {
            guard let restored = status?.restored, restored.folder == folder, restored.night == night,
                  restored != before || status?.at != beforeAt else { return nil }
            // One that worked says where it went, and each asking has a place of its own
            return restored.ok != true || to.isEmpty || restored.to == to ? restored : nil
        }
    }

    /// The folders being put back, for as long as the app runs: putting one back takes the NAS minutes or
    /// hours, and the page that asked for it may be left and opened again meanwhile. They're the
    /// sign-in's that asked: after another one, there are none. A NAS that isn't an older one says itself which
    /// there are, whoever asked.
    @MainActor @Observable
    final class PutBacks {
        static let shared = PutBacks()

        private var all: [PutBack] = []
        @ObservationIgnored private weak var client: OneNASClient?

        /// What's being put back as far as this sign-in knows, the first asked for first.
        func underWay(for client: OneNASClient?) -> [PutBack] { client != nil && client === self.client ? all : [] }

        func began(_ one: PutBack, for client: OneNASClient) {
            if self.client !== client {
                self.client = client
                all = []
            }
            // Pressed twice: the NAS names the place of the one it's at already
            guard one.to.isEmpty || !all.contains(where: { $0.to == one.to }) else { return }
            all.append(one)
        }

        /// Takes off the list what the NAS, by what it says now, is done with, and what it has long given
        /// up on. `going` is what it says it's at, which is then the list. Returns how each one that it's
        /// done with went, as far as it says: it keeps word of the last one only.
        @discardableResult
        func heard(_ status: FilesOffsite.Status?, going: [FilesOffsite.PuttingBack]? = nil, from client: OneNASClient,
                   now: Date = .now) -> [FilesOffsite.Restored] {
            if let going {
                let mine = client === self.client ? all : []
                let now = going.map { one in
                    mine.first { $0.to == one.to } ?? PutBack(folder: one.folder ?? "", night: one.night ?? "", to: one.to ?? "",
                                                              since: one.at.flatMap(Dates.parse) ?? now)
                }
                self.client = client
                if now != all { all = now }
                let ended = status?.restored
                return mine.contains { $0.to == ended?.to && !now.contains($0) } ? [ended].compactMap { $0 } : []
            }
            guard client === self.client else { return [] }
            let ended = all.compactMap { $0.outcome(in: status) }
            let left = all.filter { $0.outcome(in: status) == nil && now.timeIntervalSince($0.since) < PutBack.longest }
            if left != all { all = left }
            return ended
        }
    }

    /// What "Put a folder back…" has to choose from, and what's chosen.
    struct PutBackChoice: Equatable, Sendable {
        /// The NAS's word for the latest copy, where a night would stand.
        static let latest = "current"

        /// "" until one is picked: the first of the folders then, as on the web.
        var folder = ""
        var night = latest
        /// The nights whose changed and deleted files are still kept there, the newest first.
        var nights: [String]
    }
}

/// How copying the chosen folders somewhere else went, with a way to copy them now and to put one back
/// as it was on an earlier night: what the web app has around its "Your files off-site" settings. Which
/// folders, and for how many days, are settings and stay in their form. For the owner.
struct OffsiteFilesView: View {
    @Environment(Session.self) private var session
    @State private var state: Loaded<Offsite.Found<FilesOffsite>> = .waiting
    /// The page asks again by itself while something runs, and may be pulled down meanwhile.
    @State private var round = Round()
    @State private var starting = false
    @State private var lettingGo = false
    /// "Copy now" was asked for, and the NAS hasn't said yet that it has begun.
    @State private var expecting: Offsite.Expecting<FilesOffsite.Status>?
    /// The NAS is asking the storage which nights it keeps, which can take it minutes.
    @State private var seeking: Task<Void, Never>?
    @State private var seekRound = Round()
    /// "Put a folder back…" is open.
    @State private var choice: Offsite.PutBackChoice?
    /// The NAS is being asked to put the folder back.
    @State private var asking = false
    @State private var problem: String?
    @State private var said: Said?

    nonisolated static let intro = "Send the folders you choose there too, every night, encrypted with the same passphrase. File and folder names are encrypted as well. Changed and deleted files are kept as they were for the days you set, so one you changed by mistake, or ransomware got to, can be put back."
    /// The web's words, but for "above" and "here": on the web the folders are chosen on this very page.
    nonisolated static let unready = "Set up Off-site copy first (where copies go, and a passphrase). Then choose folders to send there too."
    nonisolated static let firstCopy = "The first copy sends everything and can take a long time; after that only what changed goes, at night. Storage companies charge for what's stored: check your plan."
    nonisolated static let intoRestored = "It's copied into _restored on the NAS; nothing of yours is overwritten. Take what you need from there."
    nonisolated static let copying = "Copying in the background. It's on this page when it's done."
    private static let choiceID = "putBack"

    var body: some View {
        Offsite.OwnersPage(state: state, retry: load) { off in
            ScrollViewReader { reader in
                Upkeep.Scroll(most: 760) {
                    if off.destinationReady == false { setUpFirst } else { page(off) }
                }
                // The nights come after a wait, and what's to be chosen then may be below the screen's edge
                .onChange(of: choice != nil) { _, open in
                    if open { withAnimation(.snappy) { reader.scrollTo(Self.choiceID, anchor: .bottom) } }
                }
            }
            .pulledDown { await load() }
            .keepsCurrent(every: 5, while: isBusy(off), load)
        }
        .navigationTitle("Off-site files")
        .problem($problem)
        .said($said)
        .task { await load() }
    }

    // ---------------------------------------------------------------- words

    /// "Today 3:12 AM · 3 files read back and matched"
    nonisolated static func details(_ status: FilesOffsite.Status) -> String {
        [Offsite.when(status.at), status.check.map { checked($0) }].compactMap { $0 }.joined(separator: " · ")
    }

    /// What came of reading a few files back from there after the copy, as the web says it.
    nonisolated static func checked(_ check: FilesOffsite.Check) -> String {
        "\(Upkeep.count(check.checked ?? 0, "file", "files")) read back \(check.ok == true ? "and matched" : "and didn't match")"
    }

    /// What became of the folder that was put back last, as the web says it.
    nonisolated static func words(for restored: FilesOffsite.Restored) -> String {
        let folder = restored.folder ?? ""
        if restored.ok == true {
            let to = restored.to ?? ""
            return "Put back \(folder)" + (to.isEmpty ? "" : " into \(to)")
        }
        let why = restored.error ?? ""
        return "Putting back \(folder) failed" + (why.isEmpty ? "" : ": \(why)")
    }

    /// The web's words once the NAS has begun to put a folder back.
    nonisolated static func words(began to: String) -> String {
        "Putting it back" + (to.isEmpty ? "" : " into \(to)") + ". Big folders take a while."
    }

    /// The same for the page, where it stands for as long as the NAS is at it.
    nonisolated static func words(underWay one: Offsite.PutBack) -> String {
        "Putting \(one.folder) back" + (one.to.isEmpty ? "" : " into \(one.to)") + ". Big folders take a while."
    }

    /// "Not on the NAS: Photos/Family, Taxes"
    nonisolated static func missing(_ folders: [String]) -> String? {
        folders.isEmpty ? nil : "Not on the NAS: " + folders.joined(separator: ", ")
    }

    /// Why the copy of some volumes is only added to, in the web's words. After a copy that went well
    /// the NAS's own message says all of it, and what's left is what to ask the owner.
    nonisolated static func otherDisk(_ volumes: [String], in status: FilesOffsite.Status?) -> String {
        let names = volumes.joined(separator: ", "), isOne = volumes.count == 1
        if Offsite.Stage(status?.state) == .done {
            return isOne ? "Is \(names) another disk now, and is what was copied of it before not needed any more?"
                         : "Are \(names) other disks now, and is what was copied of them before not needed any more?"
        }
        return isOne
            ? "\(names) may be another disk now: when OneNAS looked, not all of what was copied of it before was on it. So nothing is cleared out of its copy, and what's there now is added to it."
            : "\(names) may be other disks now: when OneNAS looked, not all of what was copied of them before was on them. So nothing is cleared out of their copies, and what's there now is added to them."
    }

    nonisolated static func lettingGo(_ volumes: [String]) -> String {
        "Let what isn't on \(volumes.joined(separator: ", ")) any more go from the copy there?"
    }

    nonisolated static func whatGoes(keptFor days: Int) -> String {
        "From the next copy on, the copy is as the disk is now. What goes is kept with that night's deleted files for \(Upkeep.count(days, "day", "days")), and is gone after that. "
            + "The nights that were kept for longer because of this go with the next copy. If you still need something of it, put the folder back first."
    }

    /// A night to bring a folder back from, as the web names it.
    nonisolated static func night(_ night: String) -> String {
        night == Offsite.PutBackChoice.latest ? "Last night (the latest copy)" : "Changed or deleted on \(Dates.day(night)?.asDay ?? night)"
    }

    /// The folder to put back: the one that was picked, while it's still among those copied, or else
    /// the first of them. The NAS turns down any other.
    nonisolated static func folder(_ picked: String, among folders: [String]) -> String {
        folders.contains(picked) ? picked : folders.first ?? ""
    }

    // ---------------------------------------------------------------- the page

    @ViewBuilder private func page(_ off: FilesOffsite) -> some View {
        Offsite.Intro(Self.intro)
        if let status = off.status { standing(status) }
        if let volumes = off.otherDisk, !volumes.isEmpty { oldFiles(of: volumes, in: off) }
        ForEach(Offsite.PutBacks.shared.underWay(for: session.client)) { underWay($0) }
        folders(off)
        if let choice, off.configured == true { choosing(choice, in: off).id(Self.choiceID) }
    }

    /// Nowhere to send anything yet: what to set up first, and the way to it.
    private var setUpFirst: some View {
        Upkeep.Notice(icon: "externaldrive.badge.icloud", text: Self.unready) {
            TextLink("Off-site copy", to: .setting("offsite"), small: true)
        }
    }

    @ViewBuilder private func standing(_ status: FilesOffsite.Status) -> some View {
        let stage = Offsite.Stage(status.state), message = status.message ?? ""
        if stage == .other, message.isEmpty {
            // A folder was put back before anything was ever copied: that's all the NAS has to tell
            if let restored = status.restored {
                Offsite.StandingCard(stage: restored.ok == true ? .done : .failed, message: Self.words(for: restored),
                                     details: Offsite.when(restored.at ?? status.at) ?? "") { EmptyView() }
            }
        } else {
            Offsite.StandingCard(stage: stage, message: message, details: Self.details(status)) {
                if stage == .held { TextLink("What changed", to: Page.activity.route, small: true) }
                if let restored = status.restored {
                    // The place can be copied from here, to look for it in Files. The copy's own time stands above
                    Text([Self.words(for: restored), Offsite.when(restored.at)].compactMap { $0 }.joined(separator: " · "))
                        .font(.footnote).foregroundStyle(restored.ok == true ? Theme.ink : Theme.warn)
                        .textSelection(.enabled)
                }
            }
        }
    }

    /// What was copied of a volume and isn't on it now may be all that's left of the disk that was there
    /// before. Only the owner knows.
    private func oldFiles(of volumes: [String], in off: FilesOffsite) -> some View {
        Upkeep.Notice(icon: "externaldrive.badge.questionmark", text: Self.otherDisk(volumes, in: off.status)) {
            AskingButton("The old files may go", question: Self.lettingGo(volumes), detail: Self.whatGoes(keptFor: off.days ?? 30), yes: "Let them go") {
                letGo(of: volumes)
            }
            .buttonStyle(.quiet)
            .controlSize(.small)
            .disabled(lettingGo)
            .accessibilityIdentifier("offsiteOldMayGo")
        }
    }

    private func underWay(_ one: Offsite.PutBack) -> some View {
        HStack(alignment: .top, spacing: 12) {
            ProgressView().iconColumn(24).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(Self.words(underWay: one)).font(.subheadline).foregroundStyle(Theme.ink)
                if let since = Upkeep.dayTime(one.since, inLine: true) {
                    Text("Since \(since)").font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .wordsColumn()
            Spacer(minLength: 0)
        }
        .card(padding: 14)
        .accessibilityElement(children: .combine)
    }

    private func folders(_ off: FilesOffsite) -> some View {
        let chosen = off.folders ?? []
        return TitledCard(title: "Folders to copy") {
            if chosen.isEmpty {
                Text("No folders are chosen yet.").font(.subheadline).foregroundStyle(Theme.ink)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(Array(chosen.enumerated()), id: \.offset) { _, folder in
                        Label {
                            Text(folder).foregroundStyle(Theme.ink)
                        } icon: {
                            Image(systemName: "folder").foregroundStyle(Theme.muted)
                        }
                        .font(.subheadline)
                    }
                }
                if let missing = Self.missing(off.missing ?? []) {
                    Text(missing).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
                }
                if let days = off.days {
                    Upkeep.Fact(label: "Keep earlier versions and deleted files for", value: Upkeep.count(days, "day", "days"))
                }
            }
            Offsite.Small(Self.firstCopy)
            // Only once folders are chosen and there's somewhere to send them: the NAS refuses both until then
            if off.configured == true { starters(off) }
            TextLink(chosen.isEmpty ? "Choose folders" : "Change the folders or the days", to: .setting("offfiles"), small: true)
        }
    }

    @ViewBuilder private func starters(_ off: FilesOffsite) -> some View {
        Flow {
            // Not held back while a copy is said to run: the NAS starts no second one, and one that
            // was cut short by a restart is still said to run
            Button("Copy now") { copyNow(after: off.status) }
                .disabled(starting)
                .accessibilityIdentifier("offsiteCopyNow")
            Button("Put a folder back…", action: seek)
                .disabled(seeking != nil || choice != nil)
                .accessibilityIdentifier("offsitePutBackOpen")
        }
        .buttonStyle(.quiet)
        if seeking != nil {
            Upkeep.SideBySide(spacing: 12) {
                Offsite.Waiting("Asking which nights are kept there…")
                TextButton("Stop", small: true, action: stopSeeking)
            }
        }
    }

    private func choosing(_ chosen: Offsite.PutBackChoice, in off: FilesOffsite) -> some View {
        let folders = off.folders ?? []
        let folder = Binding(get: { Self.folder(chosen.folder, among: folders) }, set: { choice?.folder = $0 })
        let night = Binding(get: { chosen.night }, set: { choice?.night = $0 })
        return TitledCard(title: "Put a folder back") {
            field("Folder") {
                Upkeep.Choice(name: "Folder", value: folder, options: folders.map { (value: $0, label: $0) }, bare: true)
            }
            field("As it was") {
                Upkeep.Choice(name: "As it was", value: night,
                              options: ([Offsite.PutBackChoice.latest] + chosen.nights).map { (value: $0, label: Self.night($0)) }, bare: true)
            }
            // Said before it starts: nothing is asked first, because nothing of theirs is written over
            Offsite.Small(Self.intoRestored)
            Flow {
                Button("Put it back") { putBack(chosen, in: off) }
                    .buttonStyle(.primary)
                    .disabled(asking)
                    .accessibilityIdentifier("offsitePutBack")
                // Not while the NAS is being asked: the folder would be put back all the same
                Button("Cancel") { choice = nil }
                    .buttonStyle(.quiet)
                    .disabled(asking)
            }
        }
        // It comes when the storage has answered, which may be minutes after the tap, with VoiceOver
        // still on the button that asked
        .aloud("Put a folder back")
    }

    /// A choice with its name above it, as the web labels its own.
    private func field(_ name: String, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            // The choice itself says its name to VoiceOver
            Text(name).font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
            content()
        }
    }

    // ---------------------------------------------------------------- doing it

    /// Something runs on the NAS, or may be about to, that the page will have news of.
    private func isBusy(_ off: FilesOffsite) -> Bool {
        Offsite.Stage(off.status?.state) == .running || expecting != nil || !Offsite.PutBacks.shared.underWay(for: session.client).isEmpty
    }

    private func load() async {
        guard Offsite.Shut.before(asking: session.config?.me) == nil else { return }
        let asked = session.client
        // What the NAS says to this asking. When it doesn't answer, the page goes on showing what it said
        // before, and that's no word of a folder asked for since: one that failed last time, and is tried
        // again, would be said to have failed again
        var told: FilesOffsite?
        await session.loadOwners($state, round: $round) {
            told = try await $0.filesOffsite()
            return told
        }
        // Word of a folder put back is the sign-in's that asked for it
        guard let asked, session.client === asked else { return }
        if let waited = expecting { expecting = waited.after(state.value?.value?.status) }
        // Not answered: the ones it was at are waited for until it has long given up on them
        if let ended = Offsite.PutBacks.shared.heard(told?.status, going: told?.puttingBack, from: asked).last { said = Said(Self.words(for: ended)) }
    }

    private func copyNow(after before: FilesOffsite.Status?) {
        starting = true
        Task {
            defer { starting = false }
            var began = false
            problem = Offsite.plain(await session.attempt(inDoubt: "It may be copying all the same: look again in a while.") {
                try await $0.copyFilesOffsite()
                began = true
            })
            if began {
                expecting = Offsite.Expecting(before: before)
                said = Said(Self.copying)
            }
            await load()
        }
    }

    private func letGo(of volumes: [String]) {
        lettingGo = true
        Task {
            defer { lettingGo = false }
            var went = false
            problem = Offsite.plain(await session.attempt {
                try await $0.letOldFilesGo(of: volumes)
                went = true
            })
            if went { said = Said("From the next copy on, the copy is as the disk is now.") }
            await load()
        }
    }

    private func seek() {
        guard let asked = session.client else { return }
        let mine = seekRound.ask()
        seeking = Task {
            var nights: [String]?
            let why = await session.attempt { nights = try await $0.offsiteNights() }
            // Stopped meanwhile: nobody is waiting for it
            guard seekRound.isLast(mine) else { return }
            seeking = nil
            // Another sign-in's nights are nobody's either
            guard session.client === asked else { return }
            problem = Offsite.plain(why)
            if let nights { choice = Offsite.PutBackChoice(nights: nights) }
        }
    }

    private func stopSeeking() {
        _ = seekRound.ask()
        seeking?.cancel()
        seeking = nil
    }

    private func putBack(_ chosen: Offsite.PutBackChoice, in off: FilesOffsite) {
        // Once: the NAS takes every asking, and a second one in the same minute copies the folder into
        // the same place again
        guard !asking, let asked = session.client else { return }
        let folder = Self.folder(chosen.folder, among: off.folders ?? [])
        asking = true
        Task {
            defer { asking = false }
            // What the NAS says of the last one as it stands this moment, to know word of this one from it
            var before: FilesOffsite.Status?, looked = false
            problem = await session.attempt {
                before = try await $0.filesOffsite()?.status
                looked = true
            }
            guard looked else { return }
            var to: String?
            problem = Offsite.plain(await session.attempt(inDoubt: "It may be putting it back all the same: this page says so when it's done.") {
                to = try await $0.putBack(folder: folder, night: chosen.night)
            })
            guard let to, session.client === asked else { return }
            Offsite.PutBacks.shared.began(Offsite.PutBack(folder: folder, night: chosen.night, to: to, before: before?.restored, beforeAt: before?.at), for: asked)
            choice = nil
            said = Said(Self.words(began: to))
            await load()
        }
    }
}
