import SwiftUI

/// Importing a Google Takeout or iCloud export, as the web app's page does it: where to get one,
/// the exports OneNAS has found on the NAS with the ones to import ticked, any other by its path,
/// and how the import is going or went. The work is the NAS's own: it carries on when this page is
/// left, or the app is. The owner's: the NAS takes an import from no one else.
struct ImportView: View {
    @Environment(Session.self) private var session
    @State private var state: Loaded<Insight.ImportState> = .waiting
    /// The exports the last import was given, or the one that's running.
    @State private var sources: [String] = []
    @State private var problem: String?
    /// The exports that were unticked. One that's found later comes ticked, as they all do.
    @State private var unticked: Set<String> = []
    /// An export named by its path, typed or picked.
    @State private var path = ""
    @State private var picking = false
    /// A start is on its way to the NAS: a second tap would be told that one is running.
    @State private var sending = false
    /// An import was started, and the page is waiting for the NAS to say so.
    @State private var started: Insight.Asked?
    /// Stop was tapped, and the NAS hasn't got to it yet.
    @State private var stopping = false
    @FocusState private var typing: Bool

    private var running: Bool { state.value?.status?.state == "running" }

    /// The exports that have gone in full rounds, when there are more on the list after them.
    private var gone: Set<String> {
        guard let now = state.value, now.status?.state == "done" else { return [] }
        return Self.gone(from: now.candidates.map(\.path), last: sources)
    }

    var body: some View {
        LoadedView(state: state, retry: load) { s in
            Upkeep.Scroll {
                CardColumns(spacing: 14) {
                    if let status = s.status { progress(status) }
                    if !running || Self.isStuck(s.status) { exports(s) }
                    gettingOne
                    whereItGoes
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .refreshable { await load() }
        }
        .navigationTitle("Import from Google or iCloud")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .sheet(isPresented: $picking) {
            FolderPicker(title: "An unpacked export") { path = $0 }
        }
        // With a round done, the ticks are on what's left: here, and when the page is opened again
        .onChange(of: gone, initial: true) { _, gone in unticked.formUnion(gone) }
        .task { await load() }
        .task(id: started) {
            guard let started else { return }
            // The NAS answers before the import has begun: until it has, it still tells of the last one
            for _ in 0..<10 {
                await load()
                if Task.isCancelled { return }
                if let status = state.value?.status, status.at != started.before { break }
                try? await Task.sleep(for: .seconds(1))
                if Task.isCancelled { return }
            }
            self.started = nil
        }
        .task(id: running) {
            guard running else {
                stopping = false
                return
            }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(3))
                if Task.isCancelled { return }
                await load()
            }
        }
    }

    // ---------------------------------------------------------------- how it's going, or went

    /// What the card is called while an import runs and after: the web app's words.
    nonisolated static func title(_ status: Insight.ImportState.Status) -> String {
        switch status.state {
        case "running": "Importing"
        case "done": "Last import"
        case "cancelled": "Stopped"
        default: "Didn't finish"
        }
    }

    /// An import that hasn't been heard from in half an hour. The NAS writes down how far it is
    /// every 50 files; if OneNAS restarts in the middle, "running" is the last thing it wrote.
    nonisolated static func isStuck(_ status: Insight.ImportState.Status?, now: Date = .now) -> Bool {
        guard let status, status.state == "running", let at = Upkeep.moment(status.at) else { return false }
        return now.timeIntervalSince(at) > 1800
    }

    private func progress(_ status: Insight.ImportState.Status) -> some View {
        let done = status.done ?? 0, total = status.total ?? 0
        let imported = status.imported ?? 0
        return TitledCard(title: Self.title(status), warn: !["running", "done", "cancelled"].contains(status.state)) {
            if let message = status.message, !message.isEmpty {
                Text(message).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            }
            if running {
                Meter(share: total > 0 ? Double(done) / Double(total) : 0, warns: false)
            }
            VStack(alignment: .leading, spacing: 8) {
                Upkeep.Fact(label: "Looked at", value: "\(done.formatted()) of \(total.formatted()) files")
                Upkeep.Fact(label: "Imported", value: imported.formatted() + (Words.size(status.bytes?.whole).flatMap { imported > 0 ? " (\($0))" : nil } ?? ""))
                Upkeep.Fact(label: "Already here", value: (status.duplicates ?? 0).formatted())
                Upkeep.Fact(label: "Photo dates set", value: (status.dated ?? 0).formatted())
            }
            .monospacedDigit()
            if let folders = status.folders, !folders.isEmpty {
                Upkeep.Lines(leading: true) {
                    ForEach(folders, id: \.self) { folder in
                        NavigationLink(value: Route.folder(folder)) {
                            HStack(spacing: 10) {
                                Image(systemName: "folder.fill").foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
                                Text(folder).font(.subheadline).foregroundStyle(Theme.ink)
                                Spacer(minLength: 8)
                                Chevron()
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Into \(folder)")
                    }
                }
            }
            if let errors = status.errors, !errors.isEmpty { failures(errors) }
            if running { stop(status) }
        }
    }

    /// The files that couldn't be imported, each with why, behind their count.
    private func failures(_ errors: [String]) -> some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(errors.enumerated()), id: \.offset) { _, error in
                    Text(error).font(.caption.monospaced()).foregroundStyle(Theme.ink).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .padding(.top, 8)
        } label: {
            Text("\(Upkeep.count(errors.count, "file", "files")) couldn't be imported")
                .font(.footnote.weight(.medium)).foregroundStyle(Theme.warn).multilineTextAlignment(.leading)
        }
        .tint(Theme.shared.accent)
        .accessibilityIdentifier("importErrors")
    }

    @ViewBuilder
    private func stop(_ status: Insight.ImportState.Status) -> some View {
        if Self.isStuck(status) {
            Insight.Note("Nothing heard from it since \(Upkeep.dayTime(Upkeep.moment(status.at), inLine: true) ?? "it started"). If OneNAS restarted in the middle, start the import again: what's already here is skipped.")
        }
        if stopping {
            Insight.Note("Stopping. It finishes the files it's on first.")
        } else {
            Insight.TextButton("Stop") { stopNow() }
                .accessibilityHint("What was imported stays")
                .accessibilityIdentifier("importStop")
        }
    }

    // ---------------------------------------------------------------- the exports to import

    /// How many exports the NAS takes at a time. It leaves out the rest without saying so (start()
    /// in app/onenas/importer.py), so a longer list goes in rounds.
    nonisolated static let most = 50

    /// The words on the button: how much of the list goes.
    nonisolated static func starting(_ ticked: Int, of all: Int) -> String {
        if ticked > most { return "Import the first \(most) of \(ticked.formatted())" }
        if ticked < 2 { return "Import" }
        return ticked == all ? "Import all \(ticked.formatted())" : "Import the \(ticked.formatted()) ticked"
    }

    /// The exports that needn't go again: `round`, what the last import was given, when that was as
    /// many as go at a time and the list goes on after them; and what comes before them, which went
    /// in the rounds before that one. None once everything has gone: then the list starts over.
    nonisolated static func gone(from all: [String], last round: [String]) -> Set<String> {
        let went = Set(round)
        guard round.count >= most, let first = all.firstIndex(where: went.contains) else { return [] }
        let gone = went.intersection(all).union(all[..<first])
        return gone.count == all.count ? [] : gone
    }

    private func exports(_ s: Insight.ImportState) -> some View {
        let ticked = s.candidates.map(\.path).filter { !unticked.contains($0) }
        return TitledCard(title: "Exports on the NAS") {
            if s.candidates.isEmpty {
                Insight.Note("None found yet. OneNAS looks for files named takeout-….zip or iCloud ….zip, and folders called Takeout. They show up here after the next scan.")
            } else {
                Upkeep.Lines {
                    ForEach(s.candidates) { one in row(one) }
                }
                Button {
                    start(ticked)
                } label: {
                    Text(Self.starting(ticked.count, of: s.candidates.count)).frame(maxWidth: .infinity)
                }
                .buttonStyle(.primary)
                .disabled(ticked.isEmpty || sending || started != nil)
                .padding(.top, 6)
                .accessibilityIdentifier("importStart")
                if ticked.count > Self.most {
                    Insight.Note("OneNAS imports \(Self.most) at a time. When these are done, start the other \((ticked.count - Self.most).formatted()) here.")
                } else if !gone.isEmpty {
                    // Said before anybody deletes the lot, going by "Last import" alone
                    Insight.Note("\(Upkeep.count(s.candidates.count - gone.count, "export hasn't", "exports haven't")) been imported yet.")
                }
            }
            CardDivider()
            byPath
            Insight.Note(started == nil ? "Takes a while for a big export; you can leave this page." : "Import started.")
        }
    }

    private func row(_ one: Insight.ImportState.Candidate) -> some View {
        let ticked = !unticked.contains(one.path)
        return Button {
            if ticked { unticked.insert(one.path) } else { unticked.remove(one.path) }
        } label: {
            HStack(spacing: 12) {
                Image(systemName: ticked ? "checkmark.circle.fill" : "circle")
                    .font(.title3).foregroundStyle(ticked ? Theme.shared.accent : Theme.muted)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(Upkeep.name(one.path)).font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                    let folder = Upkeep.folder(one.path)
                    Insight.Note([one.folder == true ? "Unpacked folder" : Words.size(one.size?.whole), folder.isEmpty ? nil : "in \(folder)"]
                        .compactMap { $0 }.joined(separator: " · "))
                        .multilineTextAlignment(.leading)
                }
                Spacer(minLength: 8)
                Image(systemName: one.folder == true ? "folder" : "shippingbox").foregroundStyle(Theme.muted).accessibilityHidden(true)
            }
            .frame(minHeight: 34)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(ticked ? .isSelected : [])
    }

    /// Any other export: its path as the web app has it typed, or a folder picked.
    private var byPath: some View {
        let typed = path.trimmingCharacters(in: .whitespaces)
        return VStack(alignment: .leading, spacing: 10) {
            Insight.Note("Or name another: a .zip, .tgz or .tar file, or a folder one was unpacked into, by its path from the top of the NAS.")
            HStack(spacing: 8) {
                TextField("Downloads/takeout-001.zip", text: $path)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .focused($typing)
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel("Path of an export")
                    .accessibilityIdentifier("importPath")
                if !path.isEmpty {
                    Button {
                        path = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.muted)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Clear the path")
                }
            }
            .font(.subheadline)
            .padding(.horizontal, 12)
            .padding(.vertical, 11)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            Upkeep.Flow(spacing: 18, lineSpacing: 10) {
                Button("Import this one") { start([typed]) }
                    .buttonStyle(.quiet)
                    .disabled(typed.isEmpty || sending || started != nil)
                    .accessibilityIdentifier("importThis")
                Button("Choose a folder…") {
                    typing = false
                    picking = true
                }
                .buttonStyle(.quiet)
                .accessibilityIdentifier("importFolder")
            }
        }
    }

    // ---------------------------------------------------------------- what an import is

    private var gettingOne: some View {
        TitledCard(title: "Get your export") {
            Upkeep.Lines {
                source("Google", "Ask for your data at takeout.google.com, and choose .zip files.", page: "https://takeout.google.com")
                source("Apple", "At privacy.apple.com, choose Request a copy of your data. iCloud Photos' own download works too.", page: "https://privacy.apple.com")
            }
            Insight.Note("Put the files anywhere on the NAS (uploading them in Files works too), then pick them here.").padding(.top, 6)
        }
    }

    @ViewBuilder
    private func source(_ name: String, _ what: String, page: String) -> some View {
        if let url = URL(string: page) {
            Link(destination: url) {
                HStack(alignment: .top, spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        Insight.Note(what).multilineTextAlignment(.leading)
                    }
                    Spacer(minLength: 8)
                    Image(systemName: "arrow.up.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                        .padding(.top, 3).accessibilityHidden(true)
                }
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .accessibilityHint("Opens \(url.host() ?? "it") in a browser")
        }
    }

    /// Where each thing in an export ends up. Beside Google Drive's files the NAS makes a folder in
    /// Imports for each of the others: "Google Mail", "Google Keep" and so on.
    private var whereItGoes: some View {
        TitledCard(title: "Where everything goes") {
            Upkeep.Lines {
                place("photo.on.rectangle", "Photos and videos", "Photos/Imported/Google or …/iCloud, in a folder per year and month, with the date each was taken (from Google's and Apple's own records, then the photo itself).")
                place("folder", "Google Drive and iCloud Drive", "Imports, as they were organized there.")
                place("tray.full", "Everything else", "Mail, Keep, Contacts and the rest go to Imports too, in a folder each.")
                place("doc.on.doc", "What's already on the NAS", "Skipped. Importing again, or albums that repeat a photo, add nothing twice.")
                place("shippingbox", "The exports themselves", "They stay where they are: delete them when you're happy.")
            }
        }
    }

    private func place(_ icon: String, _ what: String, _ goes: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).font(.subheadline).foregroundStyle(Theme.muted).frame(width: 24).padding(.top, 1).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(what).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                Insight.Note(goes)
            }
        }
        .accessibilityElement(children: .combine)
    }

    // ---------------------------------------------------------------- asking and loading

    private func start(_ paths: [String]) {
        let paths = Array(paths.filter { !$0.isEmpty }.prefix(Self.most))
        guard !paths.isEmpty else { return }
        typing = false
        sending = true
        let before = state.value?.status?.at
        Task {
            let failed = await session.attempt { try await $0.startImport(paths) }
            sending = false
            problem = failed
            guard failed == nil else { return }
            if paths == [path.trimmingCharacters(in: .whitespaces)] { path = "" }
            stopping = false
            started = Insight.Asked(before: before)
        }
    }

    private func stopNow() {
        Task {
            let failed = await session.attempt { try await $0.stopImport() }
            problem = failed
            if failed == nil { stopping = true }
        }
    }

    private func load() async {
        await session.load($state) { c in
            let answer: Answer = try await c.get("/api/import")
            sources = answer.sources
            return answer.state
        }
    }

    /// What the NAS says about imports, and with it which exports the last one was given.
    struct Answer: Decodable, Sendable {
        var state: Insight.ImportState
        var sources: [String]

        private struct Status: Decodable { var sources: [String]? }
        private enum Keys: String, CodingKey { case status }

        init(from decoder: Decoder) throws {
            state = try Insight.ImportState(from: decoder)
            sources = (try? decoder.container(keyedBy: Keys.self).decodeIfPresent(Status.self, forKey: .status))?.sources ?? []
        }
    }
}
