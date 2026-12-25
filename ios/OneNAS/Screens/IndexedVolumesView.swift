import SwiftUI

/// Which of the NAS's volumes OneNAS indexes besides its main folder: the list of volumes on the web
/// app's Settings, Drives & folders. Each says how big it is, what it's on and whether it's indexed;
/// one that can be is ticked and given the name of its folder, and the list goes to the NAS whole,
/// which restarts OneNAS to mount it. The drives and pools of the same web page are on Storage pools.
/// The owner's: the NAS tells no one else how it's put together.
struct IndexedVolumesView: View {
    @Environment(Session.self) private var session
    @State private var answer: Loaded<Answer> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    @State private var said: Said?
    /// The volumes ticked or unticked here and not sent yet, by where each is mounted. The list is
    /// read again and again while OneNAS restarts, and none of this is to go with what was there.
    @State private var ticks: [String: Bool] = [:]
    /// The folder names typed here and not sent yet.
    @State private var names: [String: String] = [:]
    /// The volume whose folder is being named.
    @FocusState private var naming: String?
    /// A change that's asked about first, while it is.
    @State private var asking: Change?
    /// The list is on its way to the NAS.
    @State private var sending = false
    @State private var showsSystem = false
    @State private var opensAdvanced = false
    /// The NAS was asked to look at its drives again, and the page is waiting to see that it has.
    @State private var asked: Insight.Asked?
    /// What came of the last button pressed under the list: the details are copied, or the NAS never
    /// looked at its drives.
    @State private var outcome: String?
    /// The folder that's being left out.
    @State private var leaving: String?
    @State private var allFolders = false

    /// What the NAS said when it was asked for its volumes.
    enum Answer: Equatable, Sendable {
        /// Its volumes, and the folders at the top of the main folder.
        case here(Volumes.Layout, folders: [String])
        /// It's a OneNAS from before it listed them.
        case missing
        /// Not for this account, in the NAS's words.
        case refused(String)
    }

    /// Until the NAS has said who this is, assume so: it refuses everyone else by itself.
    private var owner: Bool { session.config?.me.owner ?? true }
    private var wait: VolumesWait { .shared }
    private var layout: Volumes.Layout? {
        if case .here(let layout, _)? = answer.value { layout } else { nil }
    }

    var body: some View {
        LoadedView(state: owner ? answer : .here(.refused(Self.ownersOnly)), retry: load, showsWayOut: false) { answer in
            switch answer {
            case .here(let layout, let folders): page(layout, folders)
            case .missing: lacking
            case .refused(let words): others(words)
            }
        }
        .navigationTitle("Drives and volumes")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .said($said)
        .task { await load() }
        .task(id: asked) {
            guard let asked else { return }
            // The drive health service wakes twice a minute, and looks for whoever asked
            for _ in 0..<10 {
                try? await Task.sleep(for: .seconds(5))
                if Task.isCancelled { return }
                await OneNASClient.byItself(load)
                if layout?.checked != asked.before {
                    self.asked = nil
                    return
                }
            }
            self.asked = nil
            tell("The NAS hasn't looked at its drives yet. It does by itself every few minutes, as long as OneNAS's drive health service is running.")
        }
        // The wait for OneNAS to restart goes on wherever the app is: this is the page hearing of it
        .onChange(of: wait.news) { Task { await load() } }
        .onChange(of: wait.end(for: session.client), initial: true) { _, end in
            guard let end else { return }
            said = Said(end.words)
            wait.wasHeard()
        }
    }

    private func page(_ s: Volumes.Layout, _ folders: [String]) -> some View {
        Upkeep.Scroll(most: 760) {
            if s.available {
                notices(s)
                volumes(s)
            } else {
                notReported(s)
            }
            leftOut(s, folders)
            elsewhere
        }
        .scrollDismissesKeyboard(.interactively)
        .pulledDown { await load() }
    }

    // ---------------------------------------------------------------- for an older NAS, or another account

    nonisolated static let ownersOnly = "Your account can't do that. Ask the owner."

    private var lacking: some View {
        Upkeep.Scroll(most: 760) {
            EmptyNote(icon: "externaldrive", title: "Your OneNAS doesn't have this yet",
                      text: "Choosing the volumes it indexes comes with an update of OneNAS.") {
                TextLink("Updates", to: .setting("updates"))
            }
        }
        .pulledDown { await load() }
    }

    private func others(_ words: String) -> some View {
        Upkeep.Scroll(most: 760) {
            EmptyNote(icon: "lock", title: "Only the owner can change drives", text: words)
        }
    }

    // ---------------------------------------------------------------- what's going on

    /// What the notice says while a choice waits for OneNAS to restart with it.
    nonisolated static func applying(updater: Bool, looking: Bool) -> String {
        "OneNAS restarts once to mount them. " + (!updater ? "This needs OneNAS's updater service, which isn't running: run install.sh on the NAS once."
            : looking ? "This page looks again by itself." : "It's taking longer than it should. Pull down to look again, or ask once more with the button under the list.")
    }

    /// The volumes on the NAS's list that it can't see right now: unplugged, or not mounted. They
    /// have no row among the volumes to say so on.
    nonisolated static func unplugged(_ s: Volumes.Layout) -> [Volumes.Choice] {
        let here = Set(s.volumes.map(\.path))
        return s.drives.filter { !here.contains($0.path) }
    }

    /// Those on it that can't be a folder of their own any more: the main folder was moved since they were
    /// added, and is around them now, or on them. The NAS takes no list that one of them is on.
    nonisolated static func stuck(_ s: Volumes.Layout) -> [Volumes.Choice] {
        let there = Set(s.volumes.filter { !$0.canBeChosen }.map(\.path))
        return s.drives.filter { there.contains($0.path) }
    }

    nonisolated static func about(stuck: [Volumes.Choice]) -> String {
        "\(listed(stuck.map(\.name))) \(stuck.count == 1 ? "is" : "are") on the list since before the main folder was moved, "
            + "and can't be indexed as \(stuck.count == 1 ? "a folder of its own" : "folders of their own") any more."
    }

    /// The NAS's list without either.
    nonisolated static func connected(_ s: Volumes.Layout) -> [Volumes.Choice] {
        let away = Set(unplugged(s) + stuck(s))
        return s.drives.filter { !away.contains($0) }
    }

    /// Everything that goes off the list when these do, by name.
    nonisolated static func leaving(with away: [Volumes.Choice], from s: Volumes.Layout) -> [String] { (away + stuck(s)).map(\.name) }

    @ViewBuilder private func notices(_ s: Volumes.Layout) -> some View {
        if s.pending, let error = s.error {
            Volumes.CouldntStart(error: error) {
                Text("Press “Index the ticked volumes” to try again. \(Volumes.moreInTheLog)")
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
        } else if s.pending {
            Upkeep.Notice(icon: "arrow.triangle.2.circlepath", title: "Applying your choice of drives",
                          text: Self.applying(updater: s.updater, looking: wait.isOn(for: session.client)), warn: !s.updater)
        }
        let stuck = Self.stuck(s), away = Self.unplugged(s).map(\.name)
        if !stuck.isEmpty {
            Upkeep.Notice(icon: "externaldrive.badge.exclamationmark", title: "Not a folder of its own any more", text: Self.about(stuck: stuck), warn: true) {
                // It has no box to untick among the volumes below
                AskingButton("Take \(stuck.count == 1 ? "it" : "them") off the list", question: "Stop indexing \(Self.listed(stuck.map(\.name)))?",
                             detail: "\(Self.forgetting(stuck.count)) OneNAS restarts for a moment.", yes: "Stop indexing", role: .destructive) {
                    let left = Self.connected(s)
                    send(Change(want: left, staying: Self.staying(beside: left, from: s)), from: s, keepsEdits: true)
                }
                .buttonStyle(.quiet)
                .controlSize(.small)
                .disabled(sending)
                .accessibilityIdentifier("volumesStopStuck")
            }
        }
        if !away.isEmpty {
            let leaving = Self.leaving(with: Self.unplugged(s), from: s)
            Upkeep.Notice(icon: "externaldrive.badge.xmark", title: "Not connected",
                          text: "Added to OneNAS, but not there right now: \(away.joined(separator: ", ")). The files on \(away.count == 1 ? "it" : "them") stay in search instead of counting as deleted.",
                          warn: true) {
                // The rows below are the drives that are there: this is the way to take one off that isn't
                AskingButton("Stop indexing \(Self.listed(leaving))", question: "Stop indexing \(Self.listed(leaving))?",
                             detail: "\(Self.forgetting(leaving.count)) OneNAS restarts for a moment.", yes: "Stop indexing", role: .destructive) {
                    send(Change(want: Self.connected(s)), from: s, keepsEdits: true)
                }
                .buttonStyle(.quiet)
                .controlSize(.small)
                .disabled(sending)
                .accessibilityIdentifier("volumesStopUnplugged")
            }
        }
    }

    // ---------------------------------------------------------------- the volumes

    /// How many volumes the NAS takes besides the main folder (set_drives in app/onenas/storage.py). An
    /// older one leaves out the rest without saying so, and what it leaves out it stops indexing.
    nonisolated static let most = 16

    /// Whether a volume is ticked: as it was changed here, or else as the NAS has it.
    nonisolated static func isTicked(_ volume: Volumes.Volume, _ ticks: [String: Bool]) -> Bool {
        ticks[volume.path] ?? (volume.indexed == "added")
    }

    /// What the button sends: the ticked volumes, each with the name of its folder, in the list's order.
    nonisolated static func wanted(in s: Volumes.Layout, ticks: [String: Bool], names: [String: String]) -> [Volumes.Choice] {
        s.volumes.filter { $0.canBeChosen && isTicked($0, ticks) }
            .map { Volumes.Choice(path: $0.path, name: (names[$0.path] ?? $0.name ?? "").trimmingCharacters(in: .whitespaces)) }
    }

    /// The volumes that go along with them so that they stay on the NAS's list: the ones it can't see
    /// right now, under the names they have. Not one whose folder is another volume's now, which is asked
    /// about: that can be the same drive, mounted somewhere else since it was plugged in again.
    nonisolated static func staying(beside want: [Volumes.Choice], from s: Volumes.Layout) -> [Volumes.Choice] {
        let names = Set(want.map(\.name))
        return unplugged(s).filter { !names.contains($0.name) }
    }

    /// Whether that's another list than the NAS has. What it can't see right now isn't counted: it has
    /// no row here to untick, and stays as it is.
    nonisolated static func isChanged(_ want: [Volumes.Choice], from s: Volumes.Layout) -> Bool {
        Set(want) != Set(connected(s))
    }

    /// What's used of a volume, in words and as a share. Nil when the NAS couldn't measure it.
    nonisolated static func space(_ volume: Volumes.Volume) -> (used: String, total: String, share: Double)? {
        guard let total = volume.total?.whole, total > 0, let free = volume.free?.whole else { return nil }
        let used = max(0, total - free)
        return (Words.size(used) ?? "", Words.size(total) ?? "", Double(used) / Double(total))
    }

    /// Whether OneNAS indexes it, where else it's mounted, what it's on.
    nonisolated static func line(_ volume: Volumes.Volume) -> String {
        let also = volume.also ?? [], disks = volume.disks ?? []
        return [volume.isSystem ? "System volume. \(volume.system ?? "")" : nil, volume.how, also.isEmpty ? nil : "also at \(also.prefix(3).joined(separator: ", "))",
                disks.isEmpty ? nil : "on \(disks.joined(separator: ", "))", volume.fstype]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// All a row says besides the volume's name, for VoiceOver: a row that can be ticked is read as one thing.
    nonisolated static func spoken(_ volume: Volumes.Volume, away: Bool) -> String {
        [volume.label, volume.removable == true ? "USB" : nil, away ? "not connected" : nil, line(volume), space(volume).map { "\($0.used) of \($0.total)" }]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
    }

    nonisolated static func systemWarning(_ paths: [String]) -> String {
        "These hold the NAS's own system, not your files: \(paths.prefix(6).joined(separator: ", "))\(paths.count > 6 ? "…" : ""). "
            + "Indexing one fills search with thousands of system files, and moving, renaming or deleting them from OneNAS can stop the NAS from starting. Leave them alone unless you know you need one."
    }

    private func volumes(_ s: Volumes.Layout) -> some View {
        let system = s.volumes.filter(\.isSystem)
        let shown = s.volumes.filter { showsSystem || !$0.isSystem }
        return TitledCard(title: "Volumes") {
            Insight.Note("The main folder is \(s.main) (NAS_ROOT in .env). Tick another volume to index it too: it appears in Browse as a folder of that name at the top, and moving files between it and the rest works like any other move. Changing which volumes are indexed restarts OneNAS for a moment.")
            if shown.isEmpty {
                Insight.Note("No volumes found.")
            } else {
                Upkeep.Lines(leading: true) {
                    ForEach(shown) { volume in row(volume, in: s) }
                }
            }
            apply(s)
            reading(s)
            if !system.isEmpty { advanced(system) }
        }
    }

    @ViewBuilder private func row(_ volume: Volumes.Volume, in s: Volumes.Layout) -> some View {
        if volume.canBeChosen {
            let ticked = Self.isTicked(volume, ticks)
            let away = volume.indexed == "added" && s.offline.contains(volume.name ?? "")
            VStack(alignment: .leading, spacing: 10) {
                Button { tick(volume, !ticked) } label: {
                    HStack(alignment: .top, spacing: 12) {
                        PickMark(picked: ticked ? .yes : .no)
                        facts(volume, away: away)
                    }
                    // The room around a row is part of it
                    .padding(.vertical, 5)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -5)
                .disabled(sending)
                .accessibilityLabel("Index \(volume.path)")
                .accessibilityValue(Self.spoken(volume, away: away))
                .accessibilityAddTraits(ticked ? .isSelected : [])
                if ticked { name(volume) }
                if volume.other == true {
                    // Under the words, as the folder's name is
                    HStack(alignment: .top, spacing: 12) {
                        PickMark(picked: .no).hidden()
                        theNewOne(volume, in: s)
                    }
                }
            }
        } else {
            HStack(alignment: .top, spacing: 12) {
                // Indexed anyway, and not for a tap: the web app's plain tick
                PickMark(picked: .no).hidden()
                    .overlay {
                        if volume.indexed == "main" || volume.indexed == "inside" {
                            Image(systemName: "checkmark").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.muted).accessibilityHidden(true)
                        }
                    }
                VStack(alignment: .leading, spacing: 8) {
                    facts(volume, away: false).accessibilityElement(children: .combine)
                    if volume.indexed == "inside", let folder = volume.rel, !folder.isEmpty {
                        leavesOut(folder, isOut: Volumes.isLeftOut(folder, in: s.excludeFolders))
                    }
                }
            }
        }
    }

    private func facts(_ volume: Volumes.Volume, away: Bool) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Upkeep.NameAndChips {
                Upkeep.SideBySide(spacing: 6) {
                    Text(volume.path).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    if let label = volume.label, !label.isEmpty { Text(label).font(.footnote).foregroundStyle(Theme.muted) }
                }
            } chips: {
                if volume.removable == true { Chip(text: "USB") }
                if away { ToneChip(text: "not connected", tone: .over) }
                if volume.isSystem { ToneChip(text: "System", tone: .soon) }
            }
            Insight.Note(Self.line(volume)).multilineTextAlignment(.leading)
            if let space = Self.space(volume) {
                Meter(share: space.share).padding(.top, 2)
                Insight.Note("\(space.used) of \(space.total)").monospacedDigit()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .wordsColumn()
    }

    /// The folder a ticked volume shows as in Browse. The NAS takes up to 48 letters, as the web app's field does.
    private func name(_ volume: Volumes.Volume) -> some View {
        HStack(alignment: .top, spacing: 12) {
            PickMark(picked: .no).hidden()
            VStack(alignment: .leading, spacing: 5) {
                Text("Folder name").font(.footnote).foregroundStyle(Theme.muted)
                TextField("Folder name", text: Binding(get: { names[volume.path] ?? volume.name ?? "" }, set: { names[volume.path] = String($0.prefix(48)) }),
                          prompt: .standIn("Folder name"))
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .focused($naming, equals: volume.path)
                    .font(.subheadline)
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel("Folder name for \(volume.path)")
                    .typingWell(on: naming == volume.path) { naming = volume.path }
            }
        }
        .disabled(sending)
    }

    private func apply(_ s: Volumes.Layout) -> some View {
        let want = Self.wanted(in: s, ticks: ticks, names: names)
        // A choice that's stuck can be sent again as it is, once nothing is waiting for it any more
        let can = Self.isChanged(want, from: s) || (s.pending && !wait.isOn(for: session.client))
        return Button { ask(want, s) } label: {
            HStack(spacing: 8) {
                if sending { ProgressView().tint(Theme.shared.accentInk) }
                Text("Index the ticked volumes")
            }
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(.primary)
        .disabled(sending || !can)
        .padding(.top, 6)
        // Hung on the button, which it's about, with what it asks handed to it: read from the page,
        // that would still be the question before this one the first time it's shown
        .confirmationDialog(asking.flatMap { Self.question(for: $0) }?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
                            titleVisibility: .visible, presenting: asking) { change in
            if let question = Self.question(for: change) {
                Button(question.yes, role: question.forgets ? .destructive : nil) { send(change, from: s) }
            }
        } message: { change in
            Text(Self.question(for: change)?.detail ?? "")
        }
        .accessibilityIdentifier("volumesApply")
    }

    private func reading(_ s: Volumes.Layout) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Flow(spacing: 18, lineSpacing: 14) {
                if asked != nil {
                    Insight.Note("Looking at the drives…")
                } else {
                    TextButton("Look again") { lookAgain() }
                        .accessibilityIdentifier("volumesLookAgain")
                }
                TextButton("Copy details") { copyDetails() }
                    .accessibilityHint("For a bug report when a volume is missing or looks wrong: mount points, device names and sizes. No file names.")
                    .accessibilityIdentifier("volumesCopyDetails")
            }
            if let outcome { Insight.Note(outcome) }
            if let checked = Upkeep.dayTime(Upkeep.moment(s.checked), inLine: true) { Insight.Note("Checked \(checked).") }
        }
    }

    /// The volumes the list leaves out by itself, behind the web app's warning about them.
    private func advanced(_ system: [Volumes.Volume]) -> some View {
        DisclosureGroup(isExpanded: $opensAdvanced) {
            VStack(alignment: .leading, spacing: 10) {
                Text(Self.systemWarning(system.map(\.path)))
                    .font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
                Button(showsSystem ? "Hide them again" : "Show them in the list anyway") { show(!showsSystem, system) }
                    .buttonStyle(.quiet)
                    .controlSize(.small)
                    .accessibilityIdentifier("volumesSystem")
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            Text("Advanced: \(Upkeep.count(system.count, "system volume", "system volumes")) \(showsSystem ? "shown in the list" : "not shown")")
                .font(.footnote.weight(.medium)).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                // One line of small type is too little to hit
                .padding(.vertical, 13)
                .contentShape(Rectangle())
        }
        .tint(Theme.shared.accent)
        .padding(.top, -13)
        .padding(.bottom, opensAdvanced ? 0 : -13)
    }

    /// Nothing to show yet: the list of volumes comes from a service of OneNAS's own that hasn't
    /// said anything so far.
    private func notReported(_ s: Volumes.Layout) -> some View {
        TitledCard(title: "Volumes") {
            Insight.Note("The list of drives comes from OneNAS's drive health service, which hasn't reported yet (or is turned off with DRIVE_HEALTH=off). If you just installed or updated, give it a minute. If it's still empty, run install.sh on the NAS once to add the service.")
            if !s.main.isEmpty { Insight.Note("The main folder is \(s.main).") }
            if asked != nil {
                Insight.Note("Looking at the drives…")
            } else {
                TextButton("Check again") { lookAgain() }
                    .accessibilityIdentifier("volumesLookAgain")
                if let outcome { Insight.Note(outcome) }
            }
        }
    }

    // ---------------------------------------------------------------- a change, and what it asks first

    /// What sending a list does on the NAS, besides indexing what's on it. The NAS goes by the
    /// folders' names: one that's on its list and not on the new one it forgets at once, with every
    /// file in it (set_drives in app/onenas/storage.py), whatever became of the volume. One that
    /// another volume has now keeps what's known of its files, until the next scan doesn't find them there.
    struct Change: Equatable, Sendable {
        var want: [Volumes.Choice]
        /// The ones that go along with them because the NAS can't see them right now, and that stay as they are.
        var staying: [Volumes.Choice] = []
        /// The volumes on it that aren't on the NAS's list yet, by where they're mounted.
        var added: [String] = []
        /// Those of them that look like the NAS's own system.
        var risky: [String] = []
        /// The folders it forgets because their volume was unticked.
        var removed: [String] = []
        /// The folders it forgets because their volume gets another name.
        var renamed: [Renamed] = []
        /// The folders that go on with another volume under their name.
        var moved: [Moved] = []
        /// The folders it forgets because it can't see their volume: an older NAS refuses a list with
        /// one of them on it, so any other list is one without them.
        var unplugged: [String] = []
        /// Where one of them is mounted whose place holds another disk now: that's the one to go on with.
        var newDisk: String?
    }

    struct Renamed: Equatable, Sendable {
        var from: String
        var to: String
    }

    struct Moved: Equatable, Sendable {
        var name: String
        /// Where the NAS's list has the volume mounted, and where the one is that has the name now.
        var from: String
        var to: String
    }

    /// What's asked before a change is sent.
    struct Question: Equatable, Sendable {
        var title: String
        var detail: String
        var yes: String
        /// With a yes, OneNAS forgets files it has indexed.
        var forgets: Bool
    }

    nonisolated static func change(to want: [Volumes.Choice], staying: [Volumes.Choice] = [], newDisk: String? = nil, from s: Volumes.Layout) -> Change {
        let rows = Dictionary(s.volumes.map { ($0.path, $0) }, uniquingKeysWith: { first, _ in first })
        let listed = Set(s.drives.map(\.path)), list = want + staying
        var change = Change(want: want, staying: staying, newDisk: newDisk)
        change.added = want.map(\.path).filter { !listed.contains($0) }
        change.risky = change.added.filter { rows[$0]?.isSystem == true }
        for drive in s.drives {
            if let now = list.first(where: { $0.path == drive.path }) {
                if now.name != drive.name { change.renamed.append(Renamed(from: drive.name, to: now.name)) }
            } else if let other = list.first(where: { $0.name == drive.name }) {
                change.moved.append(Moved(name: drive.name, from: drive.path, to: other.path))
            } else if rows[drive.path] != nil {
                change.removed.append(drive.name)
            } else {
                change.unplugged.append(drive.name)
            }
        }
        return change
    }

    /// "Media", "Media and Films", "Media, Films and T7"
    nonisolated static func listed(_ names: [String]) -> String {
        names.count < 2 ? names.joined() : names.dropLast().joined(separator: ", ") + " and " + names[names.count - 1]
    }

    /// What a yes means for the files of volumes that go off the list: the NAS takes them out of its
    /// index at once, with all that hangs on them there.
    nonisolated static func forgetting(_ count: Int) -> String {
        "OneNAS forgets the files on \(count == 1 ? "it" : "them") at once: they leave search and Browse, with their tags and what else OneNAS knows about them. "
            + "Nothing on the \(count == 1 ? "drive itself" : "drives themselves") changes."
    }

    /// The question a change asks first, as the web app does: about system volumes, and about whatever
    /// makes OneNAS forget files. Nil when it only adds volumes that hold files: that goes at once.
    nonisolated static func question(for change: Change) -> Question? {
        let leaving = change.removed + change.unplugged
        let system = change.risky.isEmpty ? nil
            : "\(change.risky.joined(separator: ", ")) \(change.risky.count == 1 ? "looks like a system volume" : "look like system volumes")"
        let why = "Indexing system files can't help you find anything, and changing them from OneNAS can stop the NAS from starting."
        // Two drives can have the same name on them, and only the person knows whether it's that one
        let moved = change.moved.map {
            "Is \($0.to) the drive that was at \($0.from)? Then it goes on as \($0.name), and its files keep their tags.\n\n"
                + "If it's another one, cancel and give its folder another name: OneNAS would forget the files it knows as \($0.name), with their tags."
        }
        guard !leaving.isEmpty || !change.renamed.isEmpty else {
            guard let first = change.moved.first else {
                return system.map { Question(title: $0, detail: "\(why) Index anyway?", yes: "Index anyway", forgets: false) }
            }
            return Question(title: change.moved.count == 1 ? "Go on with \(first.name) on another volume?" : "Go on with \(change.moved.count) folders on other volumes?",
                            detail: (moved + (system.map { ["\($0). \(why)"] } ?? [])).joined(separator: "\n\n"),
                            yes: change.moved.count == 1 ? "It's the same drive" : "They're the same drives", forgets: false)
        }
        var parts: [String] = []
        if !change.unplugged.isEmpty {
            let one = change.unplugged.count == 1
            parts.append("\(listed(change.unplugged)) \(one ? "isn't" : "aren't") connected right now, and this version of OneNAS only takes a list of volumes it can see: "
                + "with this change \(one ? "it goes" : "they go") off the list too. To keep \(one ? "it" : "them"), connect \(one ? "it" : "them") and look again first, or update OneNAS.")
        }
        if !leaving.isEmpty { parts.append(forgetting(leaving.count)) }
        for name in change.renamed {
            parts.append("The files on \(name.from) are read in again as \(name.to), and their tags and what else OneNAS knew about them under the old name are lost.")
        }
        parts += moved
        if let system { parts.append("\(system). \(why)") }
        let title = !leaving.isEmpty ? "Stop indexing \(listed(leaving))?"
            : change.renamed.count == 1 ? "Rename \(change.renamed[0].from) to \(change.renamed[0].to)?" : "Rename \(change.renamed.count) folders?"
        let yes = !change.added.isEmpty || (!leaving.isEmpty && !change.renamed.isEmpty) ? "Index only the ticked volumes"
            : leaving.isEmpty ? "Rename" : "Stop indexing"
        return Question(title: title, detail: parts.joined(separator: "\n\n"), yes: yes, forgets: true)
    }

    /// What can't be sent at all, in words. Nil when it can.
    nonisolated static func refusal(of want: [Volumes.Choice]) -> String? {
        if let nameless = want.first(where: { $0.name.isEmpty }) { return "Give \(nameless.path) a folder name" }
        if want.count > most {
            return "OneNAS indexes up to \(most) volumes besides the main folder. Untick \(Upkeep.count(want.count - most, "volume", "volumes"))."
        }
        return nil
    }

    nonisolated static let doubt = "The NAS may have taken your choice all the same: look at the list before you try again."
    nonisolated static let changedElsewhere = "The volumes were changed somewhere else meanwhile. Check the list as it is now, then try again."

    private func tick(_ volume: Volumes.Volume, _ on: Bool) {
        // Back as the NAS has it is no change
        ticks[volume.path] = on == (volume.indexed == "added") ? nil : on
        if !on, naming == volume.path { naming = nil }
    }

    private func show(_ shown: Bool, _ system: [Volumes.Volume]) {
        withAnimation(.snappy) { showsSystem = shown }
        // What isn't in the list isn't sent, as on the web: a tick on one that's hidden again is taken back
        if !shown {
            for volume in system { (ticks[volume.path], names[volume.path]) = (nil, nil) }
        }
    }

    /// Another disk is where a volume on the list was (a stick that was replaced, or formatted anew). It's left alone
    /// until this says that it's the one to go on with.
    private func theNewOne(_ volume: Volumes.Volume, in s: Volumes.Layout) -> some View {
        let name = s.drives.first { $0.path == volume.path }?.name ?? volume.name ?? volume.path
        return AskingButton("It's the new “\(name)”", question: "Go on with the disk that's at \(volume.path) now as \(name)?",
                            detail: Self.newDiskWords, yes: "It's the new one", role: .destructive) {
            // The NAS takes no list with one of those on it, and it isn't for this button to take it off
            if let stuck = Self.stuck(s).first { return problem = "\(stuck.name) can't be indexed as a folder of its own any more. Take it off the list first." }
            send(Self.goingOn(withTheDiskAt: volume.path, in: s), from: s, keepsEdits: true)
        }
        .buttonStyle(.quiet)
        .controlSize(.small)
        .disabled(sending)
        .accessibilityIdentifier("volumesNewDisk")
    }

    nonisolated static let newDiskWords = """
        OneNAS reads it in under that name. What it knows of the files that aren't on this disk is forgotten, with their tags. \
        Nothing on either disk changes. OneNAS restarts for a moment.

        If the other one is only away for now, cancel: its files stay in search and Browse until it's back.
        """

    /// The NAS's list as it is, and the disk that's in one's place now is the new one.
    nonisolated static func goingOn(withTheDiskAt path: String, in s: Volumes.Layout) -> Change {
        let list = connected(s)
        return Change(want: list, staying: staying(beside: list, from: s), newDisk: path)
    }

    private func ask(_ want: [Volumes.Choice], _ s: Volumes.Layout) {
        naming = nil
        let staying = Self.staying(beside: want, from: s)
        if let refusal = Self.refusal(of: want + staying) { return problem = refusal }
        let change = Self.change(to: want, staying: staying, from: s)
        if Self.question(for: change) == nil { send(change, from: s) } else { asking = change }
    }

    /// Gives the NAS its new list, if it still has the one that was asked about: a volume that was added
    /// with the web app meanwhile is on neither, and the NAS would forget its files again. A NAS too old
    /// to keep a drive that's unplugged on its list has changed nothing then, and what the change means
    /// there is asked about first. `keepsEdits` is for a list that isn't the one ticked together here.
    private func send(_ change: Change, from s: Volumes.Layout, keepsEdits: Bool = false) {
        let asked = session.client
        sending = true
        Task {
            var went = false, tooOld = false, same: Bool?
            var why = await session.attempt { same = try await $0.lists(s.drives, or: change.want + change.staying) }
            if same == true {
                why = await session.attempt(inDoubt: Self.doubt) {
                    went = try await $0.index(volumes: change.want, keeping: change.staying, newDisk: change.newDisk)
                    tooOld = !went
                }
            } else if same == false {
                why = Self.changedElsewhere
            }
            sending = false
            // An answer for a NAS that's been left meanwhile is nobody's, and nothing is waited for there
            guard session.client === asked else { return }
            if let why { problem = why }
            if tooOld { asking = Self.change(to: change.want, newDisk: change.newDisk, from: s) }
            if went {
                if !keepsEdits { (ticks, names) = ([:], [:]) }
                said = Said("Restarting OneNAS to mount the drives…")
                wait.start(in: session)
            }
            await load()
        }
    }

    // ---------------------------------------------------------------- folders to leave out

    nonisolated static let leavingOutWords = "Files already indexed in a folder you leave out drop out of search and Browse at the next scan. Nothing on the disk changes."
    /// How many of the main folder's folders are offered before "Show all".
    nonisolated static let fewFolders = 12

    /// A volume mounted inside the main folder is indexed with it, unless its folder is left out.
    @ViewBuilder private func leavesOut(_ folder: String, isOut: Bool) -> some View {
        if isOut {
            Insight.Note("Left out")
        } else {
            leaveOutButton("Leave it out", folder)
        }
    }

    @ViewBuilder private func leaveOutButton(_ title: String, _ folder: String) -> some View {
        if leaving == folder {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Insight.Note("Leaving \(folder) out…")
            }
            .accessibilityElement(children: .combine)
        } else {
            // On the web a tap adds it to the list and Save sends that; here it's asked about and sent
            AskingButton(title, question: "Leave \(folder) out?", detail: Self.leavingOutWords, yes: "Leave it out") { leave(out: folder) }
                .buttonStyle(.quiet)
                .controlSize(.small)
                .disabled(leaving != nil)
                .accessibilityLabel("Leave \(folder) out")
        }
    }

    /// The web app's shortcut under its list of folders to leave out: the folders at the top of the
    /// main folder, each left out with a tap. The list itself is with the settings this page is among.
    @ViewBuilder private func leftOut(_ s: Volumes.Layout, _ folders: [String]) -> some View {
        let offered = folders.filter { !Volumes.isLeftOut($0, in: s.excludeFolders) }
        if !offered.isEmpty || !s.excludeFolders.isEmpty {
            TitledCard(title: "Folders to leave out") {
                Insight.Note("\(Self.leavingOutWords) To skip names wherever they are (like node_modules), use Rules, Organizing.")
                if !s.excludeFolders.isEmpty { Insight.Note("Left out now: \(s.excludeFolders.joined(separator: ", ")).") }
                if !offered.isEmpty {
                    Insight.Note("Tap a folder to leave it out:")
                    // Far enough apart that a finger meant for one doesn't land on its neighbor
                    Flow(spacing: 14, lineSpacing: 14) {
                        ForEach(allFolders ? offered : Array(offered.prefix(Self.fewFolders)), id: \.self) { leaveOutButton("+ \($0)", $0) }
                    }
                    if offered.count > Self.fewFolders { Upkeep.More(total: offered.count, open: $allFolders) }
                }
                TextLink("Edit the list in Drives & folders", to: .setting("drives"), small: true)
            }
        }
    }

    private func leave(out folder: String) {
        let asked = session.client
        leaving = folder
        Task {
            var went = false
            let why = await session.attempt(inDoubt: "It may be left out all the same: look at the list.") {
                try await $0.leaveOut(folder: folder)
                went = true
            }
            leaving = nil
            guard session.client === asked else { return }
            if let why { problem = why }
            if went { said = Said("Saved") }
            await load()
        }
    }

    // ---------------------------------------------------------------- the rest of the web's page

    private var elsewhere: some View {
        VStack(alignment: .leading, spacing: 4) {
            Insight.Note("OneNAS reads how the drives are set up; it doesn't create or change RAID. Do that in your NAS's own storage manager.")
            TextLink("The drives, and the RAID arrays and pools they're in", to: Page.pools.route, small: true)
        }
        .padding(.horizontal, 4)
    }

    // ---------------------------------------------------------------- asking and loading

    /// Has the drive health service look at the drives now, not in a few minutes.
    private func lookAgain() {
        let client = session.client
        outcome = nil
        Task {
            var went = false
            let why = await session.attempt {
                try await $0.lookAtStorageAgain()
                went = true
            }
            guard session.client === client else { return }
            if let why { problem = why }
            if went { asked = Insight.Asked(before: layout?.checked) }
        }
    }

    /// The web app's text for a bug report, onto the clipboard.
    private func copyDetails() {
        let client = session.client
        Task {
            var text: String?
            let why = await session.attempt { text = try await $0.volumesDetails() }
            guard session.client === client else { return }
            if let why { problem = why }
            guard let text else { return }
            UIPasteboard.general.string = text
            tell("Copied. Paste it into an issue on GitHub if a volume is missing or looks wrong.")
        }
    }

    /// Says what came of it, on the page and to VoiceOver.
    private func tell(_ words: String) {
        outcome = words
        AccessibilityNotification.Announcement(words).post()
    }

    /// The volumes, and with them the folders at the top of the main folder, which the page does
    /// without when the NAS doesn't say.
    nonisolated static func read(from client: OneNASClient) async throws -> Answer {
        do {
            async let folders = client.topFolders()
            let layout = try await client.volumesLayout()
            return .here(layout, folders: (try? await folders) ?? [])
        } catch APIError.notAllowed(let words) {
            return .refused(words)
        } catch where Volumes.isLacking(error) {
            return .missing
        }
    }

    private func load() async {
        guard owner else { return }
        await session.load($answer, round: $round) { try await Self.read(from: $0) }
        // A choice that's still being applied is waited for, whoever made it and when
        if let layout { wait.follow(pending: layout.pending && layout.updater && layout.error == nil, in: session) }
    }
}
