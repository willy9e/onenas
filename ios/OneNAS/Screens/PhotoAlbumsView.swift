import SwiftUI

/// Albums: sets of photos and files gathered by hand, or by a rule ("smart").
struct PhotoAlbumsView: View {
    @Environment(Session.self) private var session
    @State private var albums: Loaded<[FileAlbum]> = .waiting
    @State private var naming = false
    @State private var name = ""
    @State private var problem: String?

    var body: some View {
        LoadedView(state: albums, retry: load) { albums in
            CardList {
                if albums.isEmpty {
                    ContentUnavailableView("No albums yet", systemImage: "rectangle.stack",
                                           description: Text("Make one here, then add files to it from a file's page."))
                }
                ForEach(albums) { album in
                    NavigationLink(value: album) {
                        HStack(spacing: 12) {
                            RemoteImage(url: album.cover.flatMap { session.client?.thumbURL($0) }) {
                                ZStack { Color(.tertiarySystemFill); Image(systemName: "rectangle.stack").foregroundStyle(.secondary) }
                            }
                            .frame(width: 56, height: 56)
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(album.name)
                                Text([album.files == 1 ? "1 file" : "\(album.files) files", album.smart ? "Smart" : nil, album.sharedBy.map { "Shared by \($0)" }]
                                    .compactMap { $0 }.joined(separator: " · "))
                                    .font(.footnote).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .swipeActions {
                        if album.mine {
                            Button("Delete", role: .destructive) { change { try await $0.deleteAlbum(album.id) } }
                        }
                    }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Albums")
        .navigationDestination(for: FileAlbum.self) { PhotoAlbumView(album: $0) }
        .toolbar { Button("New album", systemImage: "plus") { name = ""; naming = true } }
        .alert("New album", isPresented: $naming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Create") { change { try await $0.newAlbum(name.trimmingCharacters(in: .whitespaces)) } }
        }
        .problem($problem)
        .task { await load() }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($albums) { try await $0.photoAlbums() }
    }
}

struct PhotoAlbumView: View {
    @Environment(Session.self) private var session
    var album: FileAlbum
    @State private var page: Loaded<AlbumPage> = .waiting
    @State private var problem: String?

    var body: some View {
        LoadedView(state: page, retry: load) { page in
            ScrollView {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 100), spacing: 2)], spacing: 2) {
                    ForEach(page.items) { item in
                        NavigationLink(value: Route.item(item)) {
                            Color(.tertiarySystemFill)
                                .aspectRatio(1, contentMode: .fit)
                                .overlay {
                                    RemoteImage(url: session.client?.thumbURL(item.id), oneAtATime: Kind.isDrawn(item.kind)) {
                                        Image(systemName: Kind.icon(item.kind, type: item.type)).font(.title2).foregroundStyle(.secondary)
                                    }
                                }
                                .clipped()
                                .accessibilityLabel(item.displayName)
                        }
                        .contextMenu {
                            if page.album.mine, page.album.smart == nil {
                                Button("Remove from album", systemImage: "minus.circle", role: .destructive) {
                                    Task {
                                        problem = await session.attempt { try await $0.removeFromAlbum(album.id, items: [item.id]) }
                                        await load()
                                    }
                                }
                            }
                        }
                    }
                }
                if page.items.isEmpty {
                    ContentUnavailableView("Nothing in this album", systemImage: "rectangle.stack",
                                           description: Text("Open a file and choose Add to album."))
                        .padding(.top, 60)
                } else if page.total > page.items.count {
                    Text("Showing the first \(page.items.count) of \(page.total)").font(.footnote).foregroundStyle(.secondary).padding()
                }
            }
        }
        .navigationTitle(album.name)
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    private func load() async {
        await session.load($page) { try await $0.photoAlbum(album.id) }
    }
}
