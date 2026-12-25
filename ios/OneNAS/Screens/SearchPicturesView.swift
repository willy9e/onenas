import SwiftUI

/// Where photos that fit a search's words are looked for beside its files, as the web does over them.
enum PhotoFind: Hashable, Sendable {
    /// In Immich, by what's in them and by the captions the NAS wrote.
    case immich
    /// Among the NAS's own pictures and videos, by what they look like.
    case alike

    /// The web's headings.
    var title: String {
        switch self {
        case .immich: "Photos in Immich"
        case .alike: "Photos that look like this"
        }
    }

    /// What fits, best first, and why there's nothing when Immich couldn't be asked.
    func look(for words: String, on client: OneNASClient, most: Int, mode: SensitiveMode) async throws -> FoundPhotos {
        var seen = Set<String>()
        switch self {
        case .immich:
            let found = try await client.photoSearch(words, kind: "")
            return FoundPhotos(shots: PhotosView.fresh(found.results.map { client.shot($0) }, seen: &seen, mode: mode), note: found.error)
        case .alike:
            // The NAS takes no more words than this at a time
            let found = try await client.pictureSearch(String(words.prefix(300)), kind: "", limit: most)
            return FoundPhotos(shots: PhotosView.fresh(found.items.map { client.shot($0) }, seen: &seen, mode: mode))
        }
    }
}

struct FoundPhotos: Sendable {
    var shots: [Shot] = []
    var note: String?
}

/// The photos over a search's files and the one that's looked at large, kept by the page: hung on a strip,
/// inside what scrolls, SwiftUI makes the open photo anew when a folding iPhone is opened, and it's back
/// at the one that was tapped.
@MainActor @Observable
final class FoundDesk {
    fileprivate var found: [PhotoFind: FoundPhotos] = [:]
    /// The strip the photo was opened from: that's what swiping moves through.
    fileprivate var from: PhotoFind?
    fileprivate var viewing: LookedAt?
    /// Sensitive ones that were tapped to show.
    fileprivate var shown: Set<String> = []
}

extension View {
    /// Opens what's tapped in the `PhotoStrips` on this page. Outside the page's own search field.
    func looksAtFound(_ desk: FoundDesk) -> some View {
        modifier(LooksAtPhotos(shots: Binding(get: { desk.from.flatMap { desk.found[$0]?.shots } ?? [] },
                                              set: { if let from = desk.from { desk.found[from]?.shots = $0 } }),
                               viewing: Binding(get: { desk.viewing }, set: { desk.viewing = $0 }),
                               shown: Binding(get: { desk.shown }, set: { desk.shown = $0 })))
    }
}

/// The web's strips over the files a search found: photos in Immich that fit its words, and the
/// NAS's own that look like them. They're looked for once the files are there and come when they
/// come. Nothing waits for them, and when there are none, or nobody answers, nothing is said.
struct PhotoStrips: View {
    @Environment(Session.self) private var session
    var words: String
    /// Those to be had here.
    var finds: [PhotoFind]
    /// How often the page was pulled down: they're looked for again with it.
    var pulls: Int
    /// How far the page's own padding is: the strips run through it.
    var bleed: CGFloat
    /// The page's, which keeps what's found and opens what's tapped.
    var desk: FoundDesk
    /// What the desk has is this search's, and not left from one before it.
    @State private var isMine = false
    /// Which pull each of them was last looked for in, since the page was come to.
    @State private var asked: [PhotoFind: Int] = [:]

    /// As many as the web shows.
    private static let most = 12

    /// What there is to look for: again once the NAS is back, or when the owner has connected Immich.
    private struct Asking: Equatable {
        var finds: [PhotoFind]
        var pulls: Int
        var away: Bool
    }

    var body: some View {
        let mode = session.config?.sensitiveMode ?? .blur
        let shows = finds.filter { find in isMine && desk.found[find]?.shots.contains { !mode.leavesOut($0.sensitive) } == true }
        VStack(alignment: .leading, spacing: 14) {
            ForEach(shows, id: \.self) { find in
                PhotoStrip(find: find, words: words, bleed: bleed, most: Self.most, shots: desk.found[find]?.shots ?? [], desk: desk)
            }
            if !shows.isEmpty { SectionHeading("Files") }
        }
        // It brings the room under it along: with no photos there's none, and nothing to be seen of it
        .padding(.bottom, shows.isEmpty ? 0 : 14)
        .onAppear {
            guard !isMine else { return }
            (desk.found, desk.shown, isMine) = ([:], [], true)
        }
        .task(id: Asking(finds: finds, pulls: pulls, away: session.away)) {
            guard !session.away, let c = session.client else { return }
            // Side by side: one that takes its time doesn't hold up the other
            await withTaskGroup(of: Void.self) { group in
                for find in finds where asked[find] != pulls { group.addTask { await look(for: find, on: c, mode) } }
            }
        }
        // Come back to, they're looked for again, as the files are: on a page of its own a photo may have
        // been marked sensitive, moved or trashed
        .onDisappear { asked = [:] }
    }

    private func look(for find: PhotoFind, on c: OneNASClient, _ mode: SensitiveMode) async {
        do {
            let before = desk.found[find]?.shots
            let now = try await find.look(for: words, on: c, most: Self.most, mode: mode)
            // One that was marked here meanwhile would be shown as it was before
            guard session.client === c, !Task.isCancelled, desk.found[find]?.shots == before else { return }
            asked[find] = pulls
            withAnimation(.easeOut(duration: 0.2)) { desk.found[find] = now }
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch {}
    }
}

/// One of them: its name, which leads to the rest when there's more, and the first photos in a line.
private struct PhotoStrip: View {
    @Environment(Session.self) private var session
    var find: PhotoFind
    var words: String
    var bleed: CGFloat
    var most: Int
    var shots: [Shot]
    @Bindable var desk: FoundDesk

    var body: some View {
        let mode = session.config?.sensitiveMode ?? .blur
        let viewing = Binding(get: { desk.viewing }, set: { (desk.from, desk.viewing) = (find, $0) })
        VStack(alignment: .leading, spacing: 8) {
            // Immich sends all it found at once. The NAS was asked for no more than fit here.
            if find == .immich ? shots.count > most : shots.count >= most {
                PageLink { SearchPicturesView(find: find, words: words) } label: {
                    HStack(spacing: 2) {
                        SectionHeading(find.title)
                        Chevron().padding(.top, 6)
                    }
                    .padding(.vertical, 12)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.vertical, -12)
                .accessibilityHint("Shows all of them")
            } else {
                SectionHeading(find.title)
            }
            Strip(bleed: bleed) {
                ForEach(shots.filter { !mode.leavesOut($0.sensitive) }.prefix(most)) { shot in
                    FoundTile(shot: shot, viewing: viewing, shown: $desk.shown).frame(width: 96, height: 96)
                }
            }
        }
    }
}

/// All the photos that one of the strips over a search's files has the first of.
struct SearchPicturesView: View {
    @Environment(Session.self) private var session
    var find: PhotoFind
    var words: String
    @State private var found: Loaded<FoundPhotos> = .waiting
    @State private var round = Round()
    @State private var viewing: LookedAt?
    @State private var shown: Set<String> = []
    @State private var width: CGFloat = 0
    /// As big as they are in Photos.
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    var body: some View {
        LoadedView(state: found, retry: load) { now in
            let mode = session.config?.sensitiveMode ?? .blur
            let shots = now.shots.filter { !mode.leavesOut($0.sensitive) }
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if shots.isEmpty {
                        EmptyNote(icon: "photo.on.rectangle", title: "No photos found", text: now.note ?? "Try different words.")
                    } else {
                        Text("\(Upkeep.count(shots.count, "photo", "photos")) for “\(words)”")
                            .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                        LazyVGrid(columns: PhotoTile.columns(.nearest(tileChoice), in: width), spacing: PhotoTile.gap) {
                            ForEach(shots) { FoundTile(shot: $0, viewing: $viewing, shown: $shown) }
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .frame(maxWidth: 1180)
                .frame(maxWidth: .infinity)
            }
            .pulledDown { await load() }
            .modifier(LooksAtPhotos(shots: Binding(get: { found.value?.shots ?? [] }, set: {
                _ = round.ask()         // what's on its way would show them as they were before
                found = .here(FoundPhotos(shots: $0, note: found.value?.note))
            }), viewing: $viewing, shown: $shown))
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle(find.title)
        .navigationBarTitleDisplayMode(.inline)
        // Back from a photo they're read again: it may have been marked sensitive, moved or trashed
        .task { await load() }
    }

    private func load() async {
        let mode = session.config?.sensitiveMode ?? .blur
        await session.load($found, round: $round) { try await find.look(for: words, on: $0, most: 200, mode: mode) }
    }
}

/// A photo that's opened large, among the ones it was found with.
private struct LookedAt: Identifiable {
    var id: String
}

/// A photo a search found, as a tile. As in Photos, a tap opens it, and shows a blurred one first.
private struct FoundTile: View {
    @Environment(Session.self) private var session
    var shot: Shot
    @Binding var viewing: LookedAt?
    @Binding var shown: Set<String>

    var body: some View {
        let veiled = (session.config?.sensitiveMode ?? .blur).veils(shot.sensitive, tapped: shown.contains(shot.id))
        let live = shot.isLive && session.config?.showsLivePhotos != false
        Button {
            if veiled {
                withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(shot.id) }
            } else {
                viewing = LookedAt(id: shot.id)
            }
        } label: {
            PhotoTile(url: shot.thumb, video: shot.isVideo, length: shot.length, live: live, veiled: veiled)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(PhotoTile.spoken(video: shot.isVideo, length: shot.length, live: live, veiled: veiled, shot.taken?.asMoment ?? shot.name))
        .accessibilityHint(veiled ? "Shows it" : "")
    }
}

/// Opens the photos of a page large, one to swipe to after the other, and marks them sensitive or not
/// as Photos does.
private struct LooksAtPhotos: ViewModifier {
    @Environment(Session.self) private var session
    @Binding var shots: [Shot]
    @Binding var viewing: LookedAt?
    @Binding var shown: Set<String>
    @State private var pushed: Item?

    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }

    func body(content: Content) -> some View {
        // Read here, and not only once the viewer is up: it would show them as they were before
        let mode = mode, all = shots.filter { !mode.leavesOut($0.sensitive) }, showsLive = session.config?.showsLivePhotos ?? true
        return content
            .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
            .fullScreenCover(item: $viewing) { one in
                PhotoViewer(shots: all, start: one.id, mode: mode, shown: $shown, showsLive: showsLive,
                            onMark: session.canEdit ? { await mark($0, sensitive: $1) } : nil,
                            onFile: { file in
                                viewing = nil
                                pushed = file
                            })
            }
            .opens($pushed) { Route.item($0) }
    }

    private func mark(_ shot: Shot, sensitive on: Bool) async -> String? {
        let failed = await session.attempt { c in
            try await c.mark(shot, sensitive: on)
        }
        if let failed { return failed }
        // Hidden means gone, also from in front of whoever has just marked it
        if mode.leavesOut(on) { viewing = nil }
        if on { shown.remove(shot.id) }
        if let i = shots.firstIndex(where: { $0.id == shot.id }) { shots[i].sensitive = on }
        return nil
    }
}
