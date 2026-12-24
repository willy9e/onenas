import QuickLook
import SwiftUI

// What a file's page is built from beyond its own cards.

enum ItemPieces {
    /// What the Document editor add-on opens, as its own page in the web app has it.
    private static let editable: Set<String> = [
        "docx", "doc", "docm", "dotx", "dot", "odt", "ott", "rtf", "txt", "epub",
        "xlsx", "xls", "xlsm", "xltx", "xlt", "ods", "ots", "csv",
        "pptx", "ppt", "pptm", "potx", "pot", "odp", "otp", "ppsx", "pps",
        "pdf", "djvu", "xps", "oxps",
    ]

    static func editorOpens(_ ending: String?) -> Bool {
        guard let ending else { return false }
        return editable.contains(ending.trimmingCharacters(in: ["."]).lowercased())
    }

    /// What's said once a picture is marked sensitive: what becomes of it goes by this account's
    /// own choice for such pictures.
    static func marked(_ mode: SensitiveMode) -> String {
        switch mode {
        case .show: "Marked as sensitive: it's still shown, by your Photos options"
        case .blur: "Marked as sensitive: it's blurred now"
        case .hide: "Marked as sensitive: it's hidden now"
        }
    }
}

/// A file's earlier versions, as the web app lists them in the file's details: a copy from each
/// time it was saved, to look at or to put back.
struct VersionsView: View {
    var item: Item
    @Environment(Session.self) private var session
    @State private var versions: Loaded<[FileVersion]> = .waiting
    /// The version being fetched to look at, or being put back.
    @State private var busy: Int?
    @State private var fetching: Task<Void, Never>?
    @State private var preview: URL?
    @State private var problem: String?
    @State private var said: Said?

    var body: some View {
        LoadedView(state: versions, retry: load) { all in
            CardList {
                Section {
                    ForEach(all) { version in row(version) }
                    if all.isEmpty {
                        SettingsEmpty(icon: "clock.arrow.circlepath", title: "No earlier versions",
                                      text: "A copy is kept each time a document is saved, when that's on in NAS settings, under Backups.")
                    }
                } header: {
                    Text(item.displayName).textCase(nil)
                } footer: {
                    if session.canEdit, all.contains(where: { !$0.current }) {
                        Text("Putting one back keeps the file as it is now as a version too, so it can be undone.")
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Earlier versions")
        .navigationBarTitleDisplayMode(.inline)
        .quickLookPreview($preview)
        .problem($problem)
        .said($said)
        .task { await load() }
        .onDisappear { if preview == nil { fetching?.cancel() } }
    }

    private func row(_ version: FileVersion) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            SettingsLabel(title: version.current ? "Now" : "Saved \(version.savedAt.map(Self.moment) ?? "earlier")",
                          icon: version.current ? "doc" : "clock.arrow.circlepath",
                          detail: [Words.size(version.size), version.mtime.map { "dated \(Self.moment($0))" }].compactMap { $0 }.joined(separator: " · "))
                .accessibilityElement(children: .combine)
            if !version.current {
                Filing.Buttons(busy: busy == version.id) {
                    Button("Open") { open(version) }
                    if session.canEdit {
                        AskingButton("Put back", question: "Put this version back?",
                                     detail: "The file as it is now is kept as a version too, so you can undo it.", yes: "Put it back") { putBack(version) }
                    }
                }
                .disabled(busy != nil)
                .padding(.leading, 39)          // under the words, past the icon
            }
        }
    }

    nonisolated static func moment(_ date: Date) -> String { date.formatted(date: .abbreviated, time: .shortened) }

    private func open(_ version: FileVersion) {
        guard busy == nil, let client = session.client else { return }
        busy = version.id
        fetching = Task {
            defer { busy = nil }
            do {
                preview = try await Opened.shared.version(version.id, of: item, from: client)
            } catch is CancellationError {
            } catch APIError.notSignedIn {
                session.ended(for: client)
            } catch {
                if case APIError.unreachable = error, session.client === client { session.wentQuiet() }
                problem = error.localizedDescription
            }
        }
    }

    private func putBack(_ version: FileVersion) {
        guard busy == nil else { return }
        busy = version.id
        Task {
            var taken = false
            problem = await session.attempt {
                try await $0.putBack(version: version.id, of: item.id)
                taken = true
            }
            if taken {
                said = Said("Put back")
                Offline.shared.changed(item.id, for: session)
            }
            busy = nil
            await load()
        }
    }

    private func load() async {
        await session.load($versions) { try await $0.versions(of: item.id) }
    }
}
