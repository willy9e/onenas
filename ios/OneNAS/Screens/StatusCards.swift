import SwiftUI

// Four of the cards on Status: how files come in by themselves, the key details of documents, the
// categories, and the pools of drives. What's asked of the NAS from them goes through the page,
// which also keeps the words that stand on a card while the NAS is at it.

/// How files come in by themselves, as the web app's Inbox card has it: the inbox folder, email, and
/// scans that are made into PDFs that can be searched.
struct StatusInboxCard: View {
    @Environment(Session.self) private var session
    var intake: Insight.Intake
    /// What the page says while email is being checked, and once the PDFs are queued: it stands where
    /// the button was.
    var mailWords: String?
    var scanWords: String?
    /// One of them is on its way to the NAS.
    var isAsking: (mail: Bool, scans: Bool)
    var checkMail: () -> Void
    var checkScans: () -> Void
    @State private var showsUnmade = false

    var body: some View {
        TitledCard(title: "Inbox", warn: intake.isTroubled) {
            if !intake.online {
                VStack(alignment: .leading, spacing: 8) {
                    warning("OneNAS's intake container isn't running, so nothing comes in by itself. It may be restarting; if this stays, look at Apps.")
                    TextLink("Open Apps", to: Page.apps.route, small: true)
                }
            }
            Upkeep.Lines(leading: !intake.online) {
                folder
                email
                scans
            }
            if intake.inbox.isEmpty || !intake.mailEnabled {
                TextLink("Set up the inbox and email", to: .setting("inbox"), small: true)
            }
        }
    }

    /// The inbox folder leads to what's in it.
    @ViewBuilder private var folder: some View {
        if intake.inbox.isEmpty {
            Upkeep.Fact(label: "Inbox folder", value: "Off")
        } else {
            NavigationLink(value: Route.folder(intake.inbox)) {
                HStack(spacing: 8) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(intake.inbox).font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                        Insight.Note(Self.waiting(intake))
                    }
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Chevron()
                }
                .padding(.vertical, 8)
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            .padding(.vertical, -8)
            .accessibilityIdentifier("statusInbox")
        }
    }

    private var email: some View {
        VStack(alignment: .leading, spacing: 8) {
            Upkeep.Fact(label: "Email", value: intake.mailEnabled ? Self.mail(intake) : "Off")
            if intake.mailEnabled {
                Insight.Note(Upkeep.dayTime(Upkeep.moment(intake.mailLast), inLine: true).map { "Checked \($0)." } ?? "Not checked yet.")
                if let error = intake.mailError { warning(error) }
                if let mailWords {
                    Insight.Note(mailWords)
                } else {
                    Button("Check now", action: checkMail)
                        .buttonStyle(.quiet)
                        .disabled(isAsking.mail)
                        .accessibilityLabel("Check email now")
                        .accessibilityIdentifier("statusMailCheck")
                }
            }
        }
    }

    private var scans: some View {
        VStack(alignment: .leading, spacing: 8) {
            Upkeep.Fact(label: "Searchable PDFs", value: "\((intake.ocr["done"] ?? 0).formatted()) made")
            if let queued = intake.ocr["queued"], queued > 0 { Insight.Note("\(queued.formatted()) in line.") }
            if let those = intake.unmade {
                if !those.isEmpty { unmade(those) }
            } else if let failed = intake.ocr["failed"], failed > 0 {
                warning("\(failed.formatted()) failed.")
            }
            if let scanWords {
                Insight.Note(scanWords)
            } else if intake.pdfUnchecked > 0 {
                AskingButton("Check \(Upkeep.count(intake.pdfUnchecked, "PDF", "PDFs")) for scans",
                             question: "Check every PDF and turn scans into searchable PDFs?",
                             detail: "Files that already have text are left alone. Each original is kept in _originals/. This runs in the background and can take hours on a big NAS.",
                             yes: "Check every PDF", action: checkScans)
                    .buttonStyle(.quiet)
                    .disabled(isAsking.scans)
                    .accessibilityIdentifier("statusScans")
            }
        }
    }

    private func warning(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
    }

    /// The PDFs that couldn't be made searchable: how many and why, then which ones.
    @ViewBuilder private func unmade(_ those: [Insight.Intake.Unmade]) -> some View {
        let (locked, broken) = Self.unmade(those)
        if let locked { Insight.Note(locked) }
        if let broken { warning(broken) }
        DisclosureGroup(isExpanded: $showsUnmade) {
            VStack(alignment: .leading, spacing: 0) {
                if locked != nil {
                    Insight.Note("OneNAS can't open one with a password to add searchable text. The files themselves are fine."
                                 + (session.canEdit ? " Open one to type its password, or to skip it." : ""))
                        .padding(.vertical, 8)
                }
                ForEach(those) { one in
                    PageLink { AskFileView(id: one.id) } label: {
                        HStack(spacing: 8) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(one.name).font(.footnote).foregroundStyle(Theme.ink)
                                if let reason = one.reason { Text(reason).font(.caption).foregroundStyle(one.lock == nil ? Theme.warn : Theme.muted) }
                            }
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            Chevron()
                        }
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                        .accessibilityElement(children: .combine)
                    }
                    .buttonStyle(.plain)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            Text(those.count == 1 ? "Which one, and why" : "Which ones, and why").font(.subheadline).foregroundStyle(Theme.ink)
        }
        .tint(Theme.shared.accent)
        .accessibilityIdentifier("statusUnmade")
    }

    /// "7 need a password.", and "2 couldn't be converted."
    nonisolated static func unmade(_ those: [Insight.Intake.Unmade]) -> (locked: String?, broken: String?) {
        let locked = those.count { $0.lock != nil }, broken = those.count - locked
        return (locked > 0 ? "\(locked.formatted()) \(locked == 1 ? "needs" : "need") a password." : nil,
                broken > 0 ? "\(broken.formatted()) couldn't be converted." : nil)
    }

    /// "3 files waiting · auto-filing on"
    nonisolated static func waiting(_ intake: Insight.Intake) -> String {
        Upkeep.count(intake.inInbox, "file", "files") + " waiting" + (intake.autoFile ? " · auto-filing on" : "")
    }

    /// "41 attachments from 12 emails"
    nonisolated static func mail(_ intake: Insight.Intake) -> String {
        "\(Upkeep.count(intake.mailFiles, "attachment", "attachments")) from \(Upkeep.count(intake.mailEmails, "email", "emails"))"
    }
}

/// What the AI has taken out of the documents, and what it hasn't yet: documents from before there
/// were key details, and files that couldn't be read, can be queued for it from here.
struct StatusDetailsCard: View {
    var numbers: Insight.Counts
    /// What stands where each button was, once its files are queued.
    var detailWords: String?
    var errorWords: String?
    var isAsking: (details: Bool, errors: Bool)
    var extract: () -> Void
    var retry: () -> Void

    var body: some View {
        TitledCard(title: "Key details") {
            Insight.Note("Title, type, sender, amount and dates.")
            if numbers.dueSoon > 0 {
                NavigationLink(value: Page.due.route) {
                    HStack(spacing: 8) {
                        Text(Self.soon(numbers.dueSoon)).font(.subheadline).foregroundStyle(Theme.ink)
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Chevron()
                    }
                    .padding(.vertical, 12)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -12)
                .accessibilityIdentifier("statusDueSoon")
            }
            // Once they're queued the NAS counts none that lack them, long before the AI has got to them
            Text(detailWords ?? Self.missing(numbers.missingDetails)).font(.subheadline).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            if let errorWords { Insight.Note(errorWords) }
            if offersDetails || offersErrors {
                Flow {
                    if offersDetails {
                        Button("Extract them now", action: extract)
                            .disabled(isAsking.details)
                            .accessibilityHint("Queues the documents that have no key details")
                            .accessibilityIdentifier("statusExtract")
                    }
                    if offersErrors {
                        Button("Retry \(Upkeep.count(numbers.stats.unreadable, "error", "errors"))", action: retry)
                            .disabled(isAsking.errors)
                            .accessibilityIdentifier("statusRetry")
                    }
                }
                .buttonStyle(.quiet)
            }
        }
    }

    private var offersDetails: Bool { numbers.missingDetails > 0 && detailWords == nil }
    private var offersErrors: Bool { numbers.stats.unreadable > 0 && errorWords == nil }

    /// "12 things due or ending in the next 30 days"
    nonisolated static func soon(_ count: Int) -> String { "\(Upkeep.count(count, "thing", "things")) due or ending in the next 30 days" }

    nonisolated static func missing(_ count: Int) -> String {
        count > 0 ? "\(Upkeep.count(count, "document was", "documents were")) read before key details existed." : "All documents have key details."
    }

    /// The web app's word for it once they're in line.
    nonisolated static func queued(_ count: Int) -> String { "Queued \(Upkeep.count(count, "file", "files"))." }
}

extension Stats {
    /// Files OneNAS couldn't read.
    var unreadable: Int { status?.first { $0.status == "error" }?.n ?? 0 }
}

/// How many files are filed under each category, each leading to them.
struct StatusCategoriesCard: View {
    var categories: [Insight.Counts.Category]
    @State private var isOpen = false

    var body: some View {
        TitledCard(title: "Categories") {
            Upkeep.Lines {
                ForEach(isOpen ? categories : Array(categories.prefix(8))) { category in
                    NavigationLink(value: Route.search(Self.search(category))) {
                        HStack(spacing: 8) {
                            NameAndAmount(spacing: 22) {
                                // Search's own word for the files that have none
                                Text(category.name.isEmpty ? "Uncategorized" : category.name).font(.subheadline).foregroundStyle(Theme.ink)
                                    .multilineTextAlignment(.leading)
                            } amount: {
                                Text(category.files.formatted()).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                            }
                            Chevron()
                        }
                        .padding(.vertical, 12)
                        .contentShape(Rectangle())
                        .accessibilityElement(children: .combine)
                    }
                    .buttonStyle(.plain)
                    .padding(.vertical, -12)
                }
            }
            if categories.count > 8 { Upkeep.More(total: categories.count, open: $isOpen) }
        }
    }

    /// The search that finds a category's files.
    nonisolated static func search(_ category: Insight.Counts.Category) -> SearchQuery {
        SearchQuery(category: category.name.isEmpty ? "__none__" : category.name, sort: .newest)
    }
}

/// How the RAID arrays and pools are doing, and the way to their page, which has the rest: the drives
/// in each, and the volumes on them.
struct StatusPoolsCard: View {
    /// Nil on a NAS that hasn't said, or doesn't say.
    var storage: Insight.Storage?

    /// The most that are listed here.
    private static let most = 6

    var body: some View {
        let pools = Self.ordered(storage?.pools ?? [])
        TitledCard(title: "Storage pools", to: Page.pools.route, warn: pools.contains(where: StoragePoolsView.isTrouble)) {
            if let storage, storage.available {
                if pools.isEmpty {
                    Insight.Note("No RAID arrays or pools found: \(storage.disks.count > 1 ? "each volume is on drives of its own, without a second copy" : "the volume is on one drive"). "
                        + "A drive failure would lose what's on it, so keep a backup (Settings, NAS settings, Backups, Your files off-site).")
                } else {
                    Upkeep.Lines {
                        ForEach(pools.prefix(Self.most)) { row($0) }
                    }
                    if pools.count > Self.most { Insight.Note("And \((pools.count - Self.most).formatted()) more.") }
                    Insight.Note("A degraded pool sends an alert if “Disk” alerts are on.")
                }
            } else {
                Insight.Note("The RAID arrays, the volumes on them, and what to do when a drive goes missing.")
            }
        }
    }

    /// The ones that need a look come first, so cutting the list short never hides them.
    nonisolated static func ordered(_ pools: [Insight.Storage.Pool]) -> [Insight.Storage.Pool] {
        pools.filter(StoragePoolsView.isTrouble) + pools.filter { !StoragePoolsView.isTrouble($0) }
    }

    private func row(_ pool: Insight.Storage.Pool) -> some View {
        let state = StoragePoolsView.state(pool)
        return HStack(alignment: .top, spacing: 10) {
            Upkeep.StandingMark(standing: state.standing)
            VStack(alignment: .leading, spacing: 4) {
                Upkeep.NameAndChips {
                    Text(pool.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                } chips: {
                    if let tone = state.tone { ToneChip(text: state.words, tone: tone) } else { Chip(text: state.words) }
                }
                Insight.Note([pool.level ?? "", StoragePoolsView.line(pool)].filter { !$0.isEmpty }.joined(separator: " · "))
                if let work = StoragePoolsView.work(pool) {
                    Meter(share: (pool.progress ?? 0) / 100, warns: false)
                    Insight.Note(work).monospacedDigit()
                }
                if let missing = StoragePoolsView.missing(pool) { warning(missing) }
                if let errors = pool.errors?.whole, errors > 0 { warning("\(errors.formatted()) read or write errors recorded by btrfs.") }
            }
            .wordsColumn()
        }
        .accessibilityElement(children: .combine)
    }

    private func warning(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
    }
}
