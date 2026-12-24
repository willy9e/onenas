import SwiftUI

/// What takes the space on the NAS, card for card the web app's Analytics: when it will be full,
/// how much is used and by what, the backups found on it, where space could be freed, and what
/// OneNAS has indexed by kind, folder, ending, age and camera, with the largest files. Which
/// cards show is chosen from the menu at the top, as in the web app's Customize.
struct AnalyticsView: View {
    @Environment(Session.self) private var session
    @State private var analytics: Loaded<Insight.Analytics> = .waiting
    @State private var problem: String?
    /// What was just asked for, in the web app's words, until the measuring it started is over.
    @State private var said: String?
    @State private var allLargest = false
    /// A search shows the installers, see `OneNASClient.findsInstallers`.
    @State private var findsInstallers = false
    @AccountOption("analytics.hidden") private var hidden: [String]
    @Environment(Router.self) private var router: Router?

    /// Measuring is the owner's to ask for: the NAS refuses anyone else.
    private var owner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        LoadedView(state: analytics, retry: load) { a in
            Upkeep.Scroll {
                if shows(.forecast), let forecast = a.forecast, forecast.used != nil { forecastCard(forecast) }
                if shows(.hero) { hero(a) }
                if shows(.tiles) { tiles(a) }
                // A card to each thing, side by side where there's room, as the web app's grid
                CardColumns(spacing: 14) {
                    // Only a volume that has been walked says what backups are on it
                    if shows(.backups), let found = a.volume?.backups { backups(found, warnDays: a.backupWarnDays ?? 3) }
                    if shows(.cleanup) { cleanup(a) }
                    if shows(.types) { types(a.index) }
                    if shows(.folders) { folders(a) }
                    if shows(.exts) { endings(a.index) }
                    if shows(.age), !a.index.years.isEmpty { age(a.index) }
                    if shows(.history) { history(a.index) }
                    if shows(.cameras), !a.index.cameras.isEmpty { cameras(a.index) }
                    if shows(.largest) { largest(a.index.largest) }
                }
                if Insight.AnalyticsPart.allCases.allSatisfy({ !shows($0) }) {
                    CardEmpty(icon: "slider.horizontal.3", text: "Every part of this page is switched off. Choose what it shows from the menu at the top.").card()
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Analytics")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { partsMenu }
        }
        .problem($problem)
        .task { await load() }
        // While the NAS measures, look again every 15 seconds, as the web page does
        .keepsCurrent(every: 15, while: analytics.value?.running == true, load)
    }

    private func shows(_ part: Insight.AnalyticsPart) -> Bool { !hidden.contains(part.rawValue) }

    /// The web app's "Parts to hide", said the other way round: a tick is a card that shows.
    private var partsMenu: some View {
        Menu {
            Section("Show") {
                ForEach(Insight.AnalyticsPart.allCases) { part in
                    Toggle(part.title, isOn: Binding(get: { shows(part) }, set: { on in hidden = hidden.filter { $0 != part.rawValue } + (on ? [] : [part.rawValue]) }))
                }
            }
            .menuActionDismissBehavior(.disabled)
            Section {
                Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("analytics")) }
            }
        } label: {
            Label("What this page shows", systemImage: "slider.horizontal.3")
        }
        .accessibilityIdentifier("analyticsParts")
    }

    private var nothingIndexed: some View {
        CardEmpty(icon: "folder", text: "Nothing indexed yet. OneNAS looks for new files every few minutes.")
    }

    // ---------------------------------------------------------------- when it will be full

    private func forecastCard(_ forecast: Insight.Analytics.Forecast) -> some View {
        let words = Self.forecast(forecast)
        return Upkeep.Notice(icon: Upkeep.icon("chart"), title: words.title, text: words.note)
            .accessibilityIdentifier("analyticsForecast")
    }

    /// The web app's words for when the NAS fills: the headline, and what it rests on.
    nonisolated static func forecast(_ f: Insight.Analytics.Forecast) -> (title: String, note: String) {
        let days = f.days ?? 0
        var title = "When will it be full?"
        if let left = f.daysLeft {
            title = "At this rate the NAS is full in about \(Upkeep.count(left, "day", "days"))"
            if let day = f.fullOn.flatMap(Dates.parse) { title += " (around \(DueChip.date(day)))" }
        } else if f.perDay != nil {
            title = "The NAS isn't filling up noticeably"
        }
        var note = "Needs two weeks of daily measurements (\(days) so far)."
        if let perDay = f.perDay {
            note = "Growing about \(Words.size(max(0, perDay.whole)) ?? "") a day, over the last \(days) daily measurements."
        }
        if let left = f.daysLeft, left < 60 { note += " Time to free up space or add a drive: Free up space and Duplicates can help." }
        return (title, note)
    }

    // ---------------------------------------------------------------- space used

    /// How full the NAS is and what by, once it has been measured; before that, that it's being measured.
    @ViewBuilder
    private func hero(_ a: Insight.Analytics) -> some View {
        let running = a.running == true
        if let volume = a.volume, let disk = volume.disk, let total = disk.total?.whole, total > 0, let used = disk.used?.whole {
            measured(volume, used: used, total: total, free: disk.free?.whole ?? max(0, total - used), running: running)
        } else {
            VStack(alignment: .leading, spacing: 10) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Measuring your NAS…").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    Insight.Note("The first full measurement runs in the background and can take a while on a big NAS. Indexed files are shown below in the meantime.")
                }
                .accessibilityElement(children: .combine)
                if owner { measureButton(running ? "Measuring…" : "Measure now", running: running) }
                if let said { Insight.Note(said) }
            }
            .card()
        }
    }

    private func measured(_ volume: Insight.Analytics.Volume, used: Int64, total: Int64, free: Int64, running: Bool) -> some View {
        let share = Double(used) / Double(total)
        let parts = Insight.parts(volume.groups ?? [], total: total)
        return VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 10) {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Used on this NAS").font(.footnote).foregroundStyle(Theme.muted)
                    Text(Words.size(used) ?? "").font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                    Text("of \(Words.size(total) ?? "") · \(Text(Words.size(free) ?? "").fontWeight(.semibold).foregroundStyle(Theme.ink)) free")
                        .font(.footnote).foregroundStyle(Theme.muted)
                }
                Meter(share: share)
                if share > 0.8 {
                    // Said twice over: a mark in the step's color, and the words
                    HStack(spacing: 6) {
                        Upkeep.StandingMark(standing: share > 0.9 ? .serious : .caution)
                        ToneChip(text: share > 0.9 ? "Almost full" : "Getting full", tone: share > 0.9 ? .over : .soon)
                    }
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(Self.spoken(used: used, total: total, free: free))
            Flow(spacing: 14) {
                if let words = running ? "Measuring now…" : Self.measured(volume) { Insight.Note(words) }
                if owner { measureButton("Measure again", running: running) }
            }
            if let said { Insight.Note(said) }
            // Before anything is measured the bar would say all of it is free
            if parts.contains(where: { !$0.free }) { split(parts, total: total) }
            if volume.wholeVolume == false {
                Insight.Note("Only your OneNAS folder is measured. Update OneNAS (it adds a read-only view of the whole volume) to include Immich, apps and backups stored elsewhere.")
            }
            if volume.truncated == true {
                Insight.Note("The volume is very large, so this measurement stopped early; numbers are a lower bound.")
            }
        }
        .card()
    }

    /// "Storage: 6.7 TB used of 14.6 TB, 7.8 TB free. Almost full."
    nonisolated static func spoken(used: Int64, total: Int64, free: Int64) -> String {
        let share = total > 0 ? Double(used) / Double(total) : 0
        return "Used on this NAS: \(Words.size(used) ?? "") of \(Words.size(total) ?? ""), \(Words.size(free) ?? "") free."
            + (share > 0.9 ? " Almost full." : share > 0.8 ? " Getting full." : "")
    }

    /// "Measured 3 h ago in 12 min". Nil for a measurement that doesn't say when it was made.
    nonisolated static func measured(_ volume: Insight.Analytics.Volume, now: Date = .now) -> String? {
        guard let at = Upkeep.moment(volume.at) else { return nil }
        var words = "Measured \(Upkeep.ago(at, now: now))"
        if let seconds = volume.seconds, seconds > 0 {
            let minutes = Int((seconds / 60).rounded())
            words += " in \(minutes == 0 ? "<1" : String(minutes)) min"
        }
        return words
    }

    private func measureButton(_ title: String, running: Bool) -> some View {
        TextButton(title) { measure() }
            .disabled(running)
            .accessibilityIdentifier("analyticsMeasure")
    }

    /// What's using the space: one bar split into the NAS's groups, and each group with its amount under it.
    private func split(_ parts: [Insight.Part], total: Int64) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("What's using the space").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                .accessibilityAddTraits(.isHeader)
            Insight.SpaceBar(parts: parts, spoken: "What's using the space: " + parts.map { "\($0.name) \(Words.size($0.bytes) ?? "")" }.joined(separator: ", "))
            VStack(alignment: .leading, spacing: 8) {
                ForEach(parts) { part in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        RoundedRectangle(cornerRadius: 3, style: .continuous).fill(Insight.color(part)).frame(width: 10, height: 10)
                            .accessibilityHidden(true)
                        NameAndAmount(spacing: 22) {
                            Text(part.name).font(.subheadline).foregroundStyle(Theme.ink)
                        } amount: {
                            Text("\(Words.size(part.bytes) ?? "") · \(Upkeep.percent(Double(part.bytes) / Double(max(1, total)) * 100))")
                                .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1, large: nil)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        }
        .accessibilityIdentifier("analyticsSplit")
    }

    // ---------------------------------------------------------------- the four numbers

    private func tiles(_ a: Insight.Analytics) -> some View {
        let copies = a.index.cleanup?.duplicates
        let found = a.volume?.backups
        return Upkeep.Figures {
            Upkeep.Figure(label: "Indexed files", value: a.index.totals.count.formatted(), note: Words.size(a.index.totals.size) ?? "")
            let extra = copies?.count ?? 0
            let duplicates = Upkeep.Figure(label: "Duplicates", value: Words.size(copies?.size ?? 0) ?? "", note: Upkeep.count(extra, "extra copy", "extra copies"),
                                           leads: extra > 0)
            if extra > 0 {
                NavigationLink(value: Page.dupes.route) { duplicates }.buttonStyle(.plain).accessibilityIdentifier("analyticsDuplicates")
            } else {
                duplicates
            }
            Upkeep.Figure(label: "Recycle bin", value: Words.size(a.volume?.recycle?.whole) ?? "–", note: "deleted, not yet emptied")
            Upkeep.Figure(label: "Backups", value: found.map { $0.count.formatted() } ?? "–",
                          note: found?.isEmpty == false ? Words.size(found?.reduce(0) { $0 + ($1.bytes?.whole ?? 0) }) ?? "" : "none found")
        }
    }

    // ---------------------------------------------------------------- backups

    private func backups(_ found: [Insight.Analytics.Backup], warnDays: Int) -> some View {
        TitledCard(title: "Backups") {
            if found.isEmpty {
                Insight.Note("No backups found on this NAS. Mac Time Machine, Windows File History, iPhone backups and folders named “Backup” show up here automatically. To back up a Mac: on the NAS, turn on Time Machine for a shared folder; on the Mac, System Settings → General → Time Machine → Add Backup Disk.")
            } else {
                Insight.Note("Found on the NAS. Scheduled backups older than \(warnDays) days are flagged.")
                Upkeep.Lines(leading: true) {
                    ForEach(Array(found.enumerated()), id: \.offset) { _, backup in backupRow(backup) }
                }
            }
        }
    }

    private func backupRow(_ backup: Insight.Analytics.Backup) -> some View {
        let kind = backup.kind ?? "Folder backup"
        return HStack(alignment: .top, spacing: 12) {
            IconTile(icon: Self.icon(backup: kind), size: 36)
            VStack(alignment: .leading, spacing: 3) {
                NameAndAmount(spacing: 22) {
                    Text(backup.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        .lineLimit(2, large: nil).truncationMode(.middle)
                } amount: {
                    Text(Words.size(backup.bytes?.whole ?? 0) ?? "").font(.subheadline.weight(.semibold)).monospacedDigit()
                        .foregroundStyle(Theme.ink).lineLimit(1)
                }
                Insight.Note(kind + (backup.snapshots.map { $0 > 0 ? " · \(Upkeep.count($0, "backup", "backups")) kept" : "" } ?? ""))
                if let path = backup.path, !path.isEmpty {
                    Text(path).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1, large: nil).truncationMode(.middle)
                }
                let state = Self.standing(backup)
                if let standing = state.standing {
                    HStack(spacing: 6) {
                        Image(systemName: standing.icon).font(.footnote).foregroundStyle(standing.color).accessibilityHidden(true)
                        Text(state.words).font(.footnote).foregroundStyle(Theme.ink)
                    }
                } else {
                    Insight.Note(state.words)
                }
            }
            .wordsColumn()
        }
        .accessibilityElement(children: .combine)
    }

    /// A symbol for each kind of backup the NAS knows how to find.
    nonisolated static func icon(backup kind: String) -> String {
        switch kind {
        case "Time Machine": "clock.arrow.circlepath"
        case "Windows File History", "Windows system image": "pc"
        case "iPhone / iPad": "iphone"
        case "Carbon Copy Cloner": "externaldrive"
        default: "folder"
        }
    }

    /// How old a backup is, in the web app's words. One that runs on a schedule has a standing
    /// ("Up to date · last 3 h ago"); a plain folder only says when it last changed.
    nonisolated static func standing(_ backup: Insight.Analytics.Backup, now: Date = .now) -> (standing: Upkeep.Standing?, words: String) {
        let ago = backup.last.map { Upkeep.ago(Date(timeIntervalSince1970: $0), now: now) } ?? "never"
        switch backup.status {
        case "good": return (.good, "Up to date · last \(ago)")
        case "warning": return (.caution, "Getting old · last \(ago)")
        case "serious": return (.serious, "Overdue · last \(ago)")
        default: return (nil, "changed \(ago)")
        }
    }

    // ---------------------------------------------------------------- where space could be freed

    /// Something that takes room and could go, with where to look at it.
    struct Idea: Identifiable {
        var bytes: Int64
        var title: String
        var note: String
        /// A search that shows them.
        var search: FullSearch?
        /// The page for it, with the words that lead there.
        var page: (title: String, to: Route)?

        var id: String { title }
    }

    /// The web app's six ideas, less the ones that would free nothing, the biggest first. `finds` is that a
    /// search shows the installers: then it leads there, and otherwise to the old ones among them, which are
    /// listed where they can go.
    nonisolated static func ideas(_ a: Insight.Analytics, finds: Bool = false) -> [Idea] {
        let c = a.index.cleanup
        func count(_ sum: Insight.Analytics.Sum?, _ one: String, _ many: String) -> String { Upkeep.count(sum?.count ?? 0, one, many) }
        return [
            Idea(bytes: c?.duplicates?.size ?? 0, title: "Duplicate files", note: "\(count(c?.duplicates, "extra copy", "extra copies")) of files you already have",
                 page: ("Review duplicates", Page.dupes.route)),
            Idea(bytes: a.volume?.recycle?.whole ?? 0, title: "Recycle bin", note: "Files deleted over the network but still taking space"),
            Idea(bytes: c?.installers?.size ?? 0, title: "Installers and disk images", note: count(c?.installers, ".dmg, .exe, .iso or similar file", ".dmg, .exe, .iso and similar files"),
                 search: finds ? FullSearch(saved: ["ext": Insight.installers, "sort": "largest"]) : nil,
                 page: finds ? nil : ("Show the old ones", Page.cleanup.route)),
            Idea(bytes: c?.bigVideos?.size ?? 0, title: "Large videos (over 1 GB)", note: count(c?.bigVideos, "video", "videos"),
                 search: FullSearch(saved: ["kind": "video", "size_min": "1024", "sort": "largest"])),
            Idea(bytes: c?.old?.size ?? 0, title: "Not changed in 5+ years", note: "\(count(c?.old, "file: a good candidate", "files: good candidates")) for an archive drive",
                 search: FullSearch(saved: ["date_to": Self.years(5, before: .now), "sort": "largest"])),
            Idea(bytes: a.volume?.thumbCache?.whole ?? 0, title: "Thumbnail caches", note: "Made by the NAS's own apps; safe, rebuilt if removed"),
        ]
        .filter { $0.bytes > 0 }
        .sorted { $0.bytes > $1.bytes }
    }

    /// The day it was some years ago, as the NAS writes one.
    nonisolated static func years(_ years: Int, before day: Date) -> String {
        Dates.dayText(Calendar(identifier: .gregorian).date(byAdding: .year, value: -years, to: day) ?? day)
    }

    @ViewBuilder
    private func cleanup(_ a: Insight.Analytics) -> some View {
        let ideas = Self.ideas(a, finds: findsInstallers)
        if !ideas.isEmpty {
            TitledCard(title: "Where you could free space") {
                Insight.Note("Nothing is deleted from here; this just points the way.")
                TextLink("Make a clean-up plan", to: Page.cleanup.route, small: true)
                    .accessibilityIdentifier("analyticsCleanupPlan")
                Upkeep.Lines(leading: true) {
                    ForEach(ideas) { idea in
                        if let search = idea.search {
                            NavigationLink(value: Route.asking(search)) { ideaRow(idea, leads: true) }
                                .buttonStyle(.plain)
                        } else {
                            ideaRow(idea, leads: false)
                        }
                    }
                }
            }
        }
    }

    private func ideaRow(_ idea: Idea, leads: Bool) -> some View {
        HStack(alignment: .top, spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                NameAndAmount(spacing: 28) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(idea.title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        Insight.Note(idea.note)
                        if leads { Text("Show them").font(.footnote.weight(.medium)).foregroundStyle(Theme.shared.accent) }
                    }
                    .multilineTextAlignment(.leading)
                } amount: {
                    Text(Words.size(idea.bytes) ?? "").font(.subheadline.weight(.semibold)).monospacedDigit().foregroundStyle(Theme.ink)
                        .lineLimit(1)
                }
                .accessibilityElement(children: .combine)
                if let page = idea.page { TextLink(page.title, to: page.to, small: true) }
            }
            .wordsColumn()
            if leads { Chevron() }
        }
        .contentShape(Rectangle())
    }

    // ---------------------------------------------------------------- what's indexed, in bars

    private func types(_ index: Insight.Analytics.Index) -> some View {
        let rows = Self.kinds(index)
        return TitledCard(title: "By file type") {
            Insight.Note("Space used by each kind of file OneNAS has indexed")
            if rows.isEmpty { nothingIndexed } else { Insight.Bars(rows: rows) }
        }
    }

    /// The kinds that take any room, biggest first. Each leads to a search for that kind.
    nonisolated static func kinds(_ index: Insight.Analytics.Index) -> [Insight.Bar] {
        index.kinds.filter { ($0.bytes?.whole ?? 0) > 0 }.enumerated().map { at, kind in
            let name = Upkeep.kind(kind.kind), size = Words.size(kind.bytes?.whole) ?? ""
            let files = Upkeep.count(kind.files?.count ?? 0, "file", "files")
            return Insight.Bar(id: at, label: name, value: Double(kind.bytes?.whole ?? 0), text: size, count: files,
                               spoken: "\(name): \(size) in \(files)",
                               to: kind.kind?.isEmpty == false ? .search(SearchQuery(kind: kind.kind ?? "")) : nil)
        }
    }

    private func folders(_ a: Insight.Analytics) -> some View {
        let biggest = Self.folders(a)
        return TitledCard(title: "Biggest folders") {
            Insight.Note(biggest.whole ? "Across the whole NAS" : "In your OneNAS folder")
            if biggest.rows.isEmpty { nothingIndexed } else { Insight.Bars(rows: biggest.rows) }
        }
    }

    /// The 15 biggest folders: across the whole NAS once it has been measured, till then in the
    /// OneNAS folder as the index has it.
    nonisolated static func folders(_ a: Insight.Analytics) -> (whole: Bool, rows: [Insight.Bar]) {
        let measured = a.volume?.folders
        let list = measured.map { Array($0.prefix(15)) } ?? a.index.subfolders
        return (measured != nil, list.enumerated().map { at, folder in
            let size = Words.size(folder.bytes?.whole) ?? "", files = Upkeep.count(folder.files?.count ?? 0, "file", "files")
            return Insight.Bar(id: at, label: folder.path, value: Double(folder.bytes?.whole ?? 0), text: size, count: files,
                               spoken: "\(folder.path): \(size), \(files)")
        })
    }

    private func endings(_ index: Insight.Analytics.Index) -> some View {
        let rows = index.exts.enumerated().map { at, one in
            let name = one.ext?.isEmpty == false ? one.ext ?? "" : "(none)", size = Words.size(one.bytes?.whole) ?? ""
            let files = Upkeep.count(one.files?.count ?? 0, "file", "files")
            return Insight.Bar(id: at, label: name, value: Double(one.bytes?.whole ?? 0), text: size, count: files,
                               spoken: "\(name): \(size) in \(files)")
        }
        return TitledCard(title: "By file extension") {
            Insight.Note("Top 15 by size")
            if rows.isEmpty { nothingIndexed } else { Insight.Bars(rows: rows) }
        }
    }

    private func cameras(_ index: Insight.Analytics.Index) -> some View {
        TitledCard(title: "Cameras") {
            Insight.Note("Photos with camera details, by camera")
            Insight.Bars(rows: Self.cameras(index))
        }
    }

    /// Each camera by how many photos it took; said in full with how many are RAW and their size.
    nonisolated static func cameras(_ index: Insight.Analytics.Index) -> [Insight.Bar] {
        index.cameras.enumerated().map { at, one in
            let name = one.camera?.isEmpty == false ? one.camera ?? "" : "Unknown"
            let photos = one.files?.count ?? 0, raw = one.raw?.count ?? 0
            return Insight.Bar(id: at, label: name, value: Double(photos), text: Upkeep.count(photos, "photo", "photos"),
                               note: [raw > 0 ? "\(raw.formatted()) RAW" : nil, Words.size(one.bytes?.whole)].compactMap { $0 }.joined(separator: " · "),
                               spoken: "\(name): \(Upkeep.count(photos, "photo", "photos"))" + (raw > 0 ? " (\(raw.formatted()) RAW)" : "")
                                   + ", \(Words.size(one.bytes?.whole) ?? "")")
        }
    }

    // ---------------------------------------------------------------- by age, and over time

    private func age(_ index: Insight.Analytics.Index) -> some View {
        let rows = Self.years(index)
        let most = rows.max { $0.value < $1.value }
        return TitledCard(title: "By age") {
            Insight.Note("Size of files by the year they were last changed")
            Insight.Columns(rows: rows, reading: most.map { rows.count > 1 ? "Most in \($0.spoken)" : $0.spoken } ?? "",
                            spoken: "By age: " + rows.map { "\($0.label) \($0.text)" }.joined(separator: ", "))
            Insight.Numbers(columns: ["Year", "Size"], rows: rows.map { [$0.label, $0.text] })
        }
    }

    /// A column to each year files were last changed in, oldest first.
    nonisolated static func years(_ index: Insight.Analytics.Index) -> [Insight.Bar] {
        index.years.enumerated().map { at, one in
            let name = one.year.map { String($0) } ?? "?", size = Words.size(one.bytes?.whole) ?? ""
            return Insight.Bar(id: at, label: name, value: Double(one.bytes?.whole ?? 0), text: size,
                               spoken: "\(name): \(size) in \(Upkeep.count(one.files?.count ?? 0, "file", "files"))")
        }
    }

    private func history(_ index: Insight.Analytics.Index) -> some View {
        let points = Self.days(index)
        return TitledCard(title: "Used space over time") {
            if points.count >= 2, let first = points.first, let last = points.last {
                let reading = "\(Self.size(first)) on \(Insight.shortDay(first.date)) · \(Self.size(last)) on \(Insight.shortDay(last.date))"
                Insight.Note("\(DueChip.date(first.date)) to today")
                Insight.UsedLine(points: points, reading: reading, spoken: "Used space over time: \(reading)")
            } else {
                Insight.Note("Builds up as OneNAS measures once a day")
                Insight.Note("Check back tomorrow: the line starts once there are two days of measurements.")
            }
            if !points.isEmpty {
                // The newest day first: that's the one looked for, and a year of days is a long way down
                Insight.Numbers(columns: ["Day", "Used"], rows: points.reversed().map { [DueChip.date($0.date), Self.size($0)] })
            }
        }
    }

    /// The daily measurements that can be drawn: the ones with a day that reads as one, and an amount.
    nonisolated static func days(_ index: Insight.Analytics.Index) -> [Insight.DayValue] {
        index.history.compactMap { row in
            guard let date = row.date, let used = row.used else { return nil }
            return Insight.DayValue(date: date, value: Double(used.whole))
        }
    }

    private nonisolated static func size(_ point: Insight.DayValue) -> String {
        Words.size(Insight.Amount.nearest(point.value)) ?? ""
    }

    // ---------------------------------------------------------------- the largest files

    private func largest(_ files: [Item]) -> some View {
        TitledCard(title: "Largest files") {
            if files.isEmpty {
                nothingIndexed
            } else {
                Upkeep.Lines {
                    ForEach(allLargest ? files : Array(files.prefix(10))) { file in
                        NavigationLink(value: Route.item(Self.whole(file))) {
                            HStack(alignment: .firstTextBaseline, spacing: 10) {
                                NameAndAmount(spacing: 26) {
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(file.name).font(.subheadline).foregroundStyle(Theme.ink)
                                            .lineLimit(2, large: nil).truncationMode(.middle)
                                        Text(Upkeep.place(file.folder)).font(.footnote).foregroundStyle(Theme.muted)
                                            .lineLimit(1, large: nil).truncationMode(.middle)
                                    }
                                    .multilineTextAlignment(.leading)
                                } amount: {
                                    Text(Words.size(file.size) ?? "").font(.subheadline.weight(.semibold)).monospacedDigit()
                                        .foregroundStyle(Theme.ink).lineLimit(1)
                                }
                                Chevron()
                            }
                            .contentShape(Rectangle())
                            .accessibilityElement(children: .combine)
                        }
                        .buttonStyle(.plain)
                    }
                }
                if files.count > 10 { Upkeep.More(total: files.count, open: $allLargest) }
            }
        }
    }

    /// A file from the list of the largest, with the ending its path gives it: the list itself
    /// sends only the id, path, name, kind and size.
    nonisolated static func whole(_ file: Item) -> Item {
        var file = file
        if file.ext == nil { file.ext = Upkeep.ending(file.path) }
        return file
    }

    // ---------------------------------------------------------------- asking and loading

    /// Asks for the whole volume to be measured again. The NAS does it in the background; the page
    /// says so, and looks again until it's done.
    private func measure() {
        Task {
            let failed = await session.attempt { try await $0.measureStorage() }
            problem = failed
            if failed == nil { said = "Measuring the NAS in the background. This page updates when it's done." }
            await load()
        }
    }

    private func load() async {
        await session.load($analytics) { c in
            var a = try await c.analytics()
            // An OneNAS that doesn't put the forecast in this answer may still have it on its own
            if a.forecast == nil { a.forecast = try? await c.storageForecast() }
            return a
        }
        if analytics.value?.running != true { said = nil }
        if !findsInstallers, analytics.value?.index.cleanup?.installers?.count ?? 0 > 0, let client = session.client {
            findsInstallers = (try? await client.findsInstallers()) ?? false
        }
    }
}
