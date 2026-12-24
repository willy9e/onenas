import SwiftUI

/// Pick an album for a file, or for many, or name a new one: the web's "Add to album".
/// Only albums this account may add to are offered: its own, and ones shared with it whose
/// owner lets others add.
struct AlbumChooser: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var items: [Int]
    /// Told what happened, in the web's words, once the files are in.
    var done: (String) -> Void
    @State private var albums: Loaded<[FileAlbum]> = .waiting
    @State private var name = ""
    @State private var busy = false
    @State private var problem: String?

    private var newName: String { name.trimmingCharacters(in: .whitespaces) }

    var body: some View {
        NavigationStack {
            LoadedView(state: albums, retry: load, onItsOwn: true) { all in
                let open = all.filter(\.takesFiles)
                CardList {
                    Section {
                        if open.isEmpty {
                            CardEmpty(icon: "rectangle.stack", text: "No albums to add to yet. Name one below and \(items.count == 1 ? "this file starts" : "these files start") it.")
                        }
                        ForEach(open) { album in
                            Button { add(to: album) } label: { row(album) }
                        }
                    }
                    Section("New album") {
                        TextField("New album's name", text: $name)
                            .accessibilityIdentifier("bulkAlbumName")
                        Button("Create and add") { create() }
                            .disabled(newName.isEmpty)
                            .accessibilityIdentifier("bulkAlbumCreate")
                    }
                }
                .disabled(busy)
            }
            .navigationTitle(items.count == 1 ? "Add to album" : "Add \(items.count.formatted()) to an album")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .problem($problem)
            .task { await load() }
        }
    }

    /// An album as Albums lists it: its cover, its name, and how much is in it.
    private func row(_ album: FileAlbum) -> some View {
        HStack(spacing: 12) {
            AlbumChooserCover(album: album)
            VStack(alignment: .leading, spacing: 2) {
                Text(album.name).foregroundStyle(Theme.ink)
                Text([FilesExtra.files(album.files), album.sharedBy.map { "Shared by \($0)" }].compactMap { $0 }.joined(separator: " · "))
                    .font(.footnote).foregroundStyle(Theme.muted)
            }
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
    }

    private func add(to album: FileAlbum) {
        send { client in
            let added = try await client.bulkAdd(items, toAlbum: album.id)
            return "Added \(added.formatted()) to \(album.name)"
        }
    }

    private func create() {
        let name = newName
        guard !name.isEmpty else { return }
        send { client in
            try await client.newAlbum(name, items: items)
            return "Made the album \(name)"
        }
    }

    /// Sends one of the two, once. The sheet goes when the NAS has taken it.
    private func send(_ work: @escaping (OneNASClient) async throws -> String) {
        guard !busy else { return }
        busy = true
        Task {
            var words: String?
            problem = await session.attempt { words = try await work($0) }
            busy = false
            if let words {
                done(words)
                dismiss()
            }
        }
    }

    private func load() async {
        await session.load($albums) { try await $0.photoAlbums() }
    }
}

/// An album's cover on a chooser's row, by the Albums page's rule: for an account that blurs
/// sensitive pictures nothing is drawn until the NAS has said whether this is one, and one it
/// won't answer for isn't shown.
private struct AlbumChooserCover: View {
    @Environment(Session.self) private var session
    var album: FileAlbum
    /// What the NAS said about the picture. Nil until it has, and when it wouldn't.
    @State private var sensitive: Bool?
    @State private var asked = false

    var body: some View {
        let blurs = album.cover != nil && (session.config?.sensitiveMode ?? .blur) == .blur
        PhotoTile(url: blurs && asked && sensitive == nil ? nil : url, veiled: blurs && sensitive == true, tapShows: false,
                  held: blurs && !asked, icon: "rectangle.stack", corner: 8)
            .frame(width: 44, height: 44)
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Theme.line.opacity(0.8)))
            .accessibilityHidden(true)
            .task {
                guard blurs, !asked, let cover = album.cover, let client = session.client else { return }
                let answer = await client.isSensitive(item: cover, in: album.id, mine: album.mine)
                if Task.isCancelled { return }
                sensitive = answer
                asked = true
            }
    }

    /// One that was shared is asked for through its album, which is the permission: the file may
    /// be in a folder this account can't open.
    private var url: URL? {
        guard let client = session.client, let cover = album.cover else { return nil }
        return album.mine ? client.thumbURL(cover) : client.albumThumbURL(album.id, item: cover)
    }
}
