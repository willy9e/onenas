import SwiftUI

// PDFs that open only with a password, where the web app speaks of them: on Home, those that wait for
// it, and on such a file's own page, the field to type it in.

enum LockedPdfs {
    /// On Home, for an account that may change files: the PDFs that wait for a password. Each opens its
    /// own page, where it's typed. Or all of them are left as they are.
    struct HomeNotice: View {
        var files: [LockedPdf]
        /// They're being skipped.
        var busy: Bool
        var skip: () -> Void

        /// As many as the web's names. The rest are only counted.
        static let most = 5

        var body: some View {
            Upkeep.Notice(icon: "lock.doc", title: LockedPdfs.title(files.count), text: LockedPdfs.lead(files.count)) {
                Upkeep.Lines(leading: true) {
                    ForEach(files.prefix(Self.most)) { file in
                        NavigationLink(value: Route.item(LockedPdfs.item(for: file))) {
                            HStack(spacing: 10) {
                                Text(file.name).font(.subheadline).foregroundStyle(Theme.ink)
                                    .lineLimit(2).truncationMode(.middle).multilineTextAlignment(.leading)
                                Spacer(minLength: 6)
                                Chevron()
                            }
                            // The room around a row is part of it: by itself, one line is little to hit
                            .padding(.vertical, 12)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .padding(.vertical, -10)
                        .accessibilityHint("Shows the file, where its password can be typed")
                    }
                    if files.count > Self.most {
                        Text("and \((files.count - Self.most).formatted()) more").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                .padding(.bottom, 10)
                button
                    .buttonStyle(.quiet)
                    .controlSize(.small)
                    .disabled(busy)
                    .accessibilityIdentifier("lockedPdfsSkip")
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("lockedPdfs")
        }

        /// The web skips them all at once. Here the button is under a thumb that scrolls the page, and
        /// nothing lists them again afterwards.
        @ViewBuilder private var button: some View {
            if files.count == 1 {
                Button("Skip it", action: skip).accessibilityLabel("Skip \(files[0].name)")
            } else {
                AskingButton("Skip all", question: LockedPdfs.question(files.count), detail: LockedPdfs.skippedStay, yes: "Skip all", action: skip)
                    .accessibilityLabel("Skip all of them")
            }
        }
    }

    /// On the page of a PDF that has a password: the field to type it in, or how it was settled.
    struct FileCard: View {
        @Environment(Session.self) private var session
        var file: Item
        var lock: PdfLock
        /// It was tried: with what there is to say when it worked. The page reads the file again.
        var tried: (Said?) -> Void
        @State private var password = ""
        /// Why it wasn't read, in the NAS's words.
        @State private var refused: String?
        @State private var working: Work?
        @FocusState private var typing: Bool

        enum Work { case reading, skipping }

        var body: some View {
            if lock == .open {
                note("lock.open", LockedPdfs.wasRead)
            } else if !session.canEdit {
                note("lock", LockedPdfs.filedByName)
            } else {
                form
            }
        }

        private func note(_ icon: String, _ words: String) -> some View {
            SoftNote(icon: icon) { Text(words) }.accessibilityElement(children: .combine)
        }

        private var form: some View {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .top, spacing: 12) {
                    Image(systemName: "lock.doc").font(.body.weight(.medium)).foregroundStyle(Theme.shared.accent)
                        .iconColumn(24).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 3) {
                        Text("This PDF needs a password").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        Text(lock == .skip ? LockedPdfs.wasSkipped : LockedPdfs.typeIt).font(.footnote).foregroundStyle(Theme.muted)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                DoorField(label: "The PDF's password", focused: typing, focus: { typing = true }) {
                    SecureField("", text: $password)
                        .focused($typing)
                        .submitLabel(.go)
                        .onSubmit(read)
                        .accessibilityIdentifier("pdfPassword")
                        .onChange(of: password) {
                            refused = nil
                            password = LockedPdfs.fitting(password)
                        }
                }
                if let refused { DoorNote(icon: "exclamationmark.triangle.fill", text: refused) }
                Flow(spacing: 12) {
                    Button("Read it", action: read)
                        .buttonStyle(.primary)
                        .controlSize(.small)
                        .disabled(password.isEmpty || working != nil)
                        .accessibilityIdentifier("pdfPasswordRead")
                    if lock == .ask {
                        Button("Skip", action: skip)
                            .buttonStyle(.quiet)
                            .controlSize(.small)
                            .disabled(working != nil)
                            .accessibilityHint("Leaves the file filed by its name")
                            .accessibilityIdentifier("pdfPasswordSkip")
                    }
                    if let working { ProgressView().accessibilityLabel(working == .reading ? "Reading the file" : "Skipping") }
                }
                Text(LockedPdfs.usedOnce).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
            .card(padding: 16)
            .animation(.snappy(duration: 0.25), value: refused)
        }

        /// Has the NAS read the file with what's typed. That goes on if the page is left meanwhile.
        private func read() {
            guard !password.isEmpty, working == nil else { return }
            let typed = password
            typing = false
            refused = nil
            working = .reading
            Task {
                var brought: PdfRead?
                let why = await session.attempt { brought = try await $0.readLockedPdf(item: file.id, password: typed) }
                working = nil
                refused = why
                if let brought {
                    // Used once: it isn't left standing in the field
                    password = ""
                    tried(Said(LockedPdfs.read(brought)))
                } else {
                    tried(nil)
                }
            }
        }

        private func skip() {
            guard working == nil else { return }
            typing = false
            refused = nil
            working = .skipping
            Task {
                var isSkipped = false
                let why = await session.attempt {
                    try await $0.skipLockedPdf(item: file.id)
                    isSkipped = true
                }
                working = nil
                refused = why
                tried(isSkipped ? Said(LockedPdfs.skipped(1)) : nil)
            }
        }
    }

    // ---------------------------------------------------------------- the web app's words

    /// "12 PDFs need a password"
    nonisolated static func title(_ n: Int) -> String {
        if n == 1 { return "1 PDF needs a password" }
        return "\(n.formatted())\(n >= OneNASClient.mostLockedPdfs ? " or more" : "") PDFs need a password"
    }

    nonisolated static func lead(_ n: Int) -> String {
        n == 1 ? "Open it to type the password, or skip it to leave it filed by its name."
               : "Open one to type its password, or skip them to leave them filed by their names."
    }

    /// Before all of them are skipped. The NAS skips every one that waits, also those it had no room to list.
    nonisolated static func question(_ n: Int) -> String {
        n >= OneNASClient.mostLockedPdfs ? "Skip all of them?" : "Skip all \(n.formatted())?"
    }

    nonisolated static let skippedStay = "They stay filed by their names, and OneNAS doesn't ask about them again. You can still type a file's password on its own page."

    nonisolated static func skipped(_ n: Int) -> String {
        n == 1 ? "Skipped: it stays filed by its name" : "Skipped \(n.formatted()): they stay filed by their names"
    }

    nonisolated static let typeIt = "Type it to have the file read and filed, or skip it to leave it filed by its name."
    nonisolated static let wasSkipped = "It was skipped, so it's filed by its name. You can still type the password."
    nonisolated static let usedOnce = "The password is used once and not saved. The file stays locked; its words are kept in OneNAS so Search finds them."
    nonisolated static let wasRead = "This PDF has a password. OneNAS read it with the one that was typed, which wasn't saved."
    /// For an account that can't do anything about it.
    nonisolated static let filedByName = "This PDF needs a password, so it's filed by its name."

    /// After the password opened it. Other files with the very same contents are read along with it.
    nonisolated static func read(_ read: PdfRead) -> String {
        var words = read.words > 0 ? "Read. It's filed again in a moment." : "It opened, but there are no words in it to read."
        if read.copies > 0 {
            words += " Its \(read.copies == 1 ? "identical copy was" : "\(read.copies.formatted()) identical copies were") read too."
        }
        return words
    }

    /// As much of what was typed as the NAS takes for a password.
    nonisolated static func fitting(_ typed: String) -> String {
        typed.unicodeScalars.count > 1024 ? String(String.UnicodeScalarView(typed.unicodeScalars.prefix(1024))) : typed
    }

    /// Enough of the file to open its page, which fetches the rest.
    nonisolated static func item(for file: LockedPdf) -> Item {
        Item(id: file.id, path: file.path, name: file.name, ext: ".pdf", kind: "pdf")
    }
}
