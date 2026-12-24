import SwiftUI

/// A photo or video in the grid, from Immich or from the NAS's own folders.
struct Shot: Identifiable, Hashable {
    var id: String
    var name: String
    var taken: Date?
    var isVideo: Bool
    var length: String?
    var thumb: URL
    var big: URL
    var play: Playable?
    /// Lines for the details panel.
    var facts: [String]
}

extension OneNASClient {
    func shot(_ p: Photo) -> Shot {
        Shot(id: "i\(p.id)", name: p.name ?? "", taken: p.taken.flatMap(Dates.parse), isVideo: p.isVideo, length: p.duration,
             thumb: immichThumbURL(p.id), big: immichThumbURL(p.id, preview: true),
             play: p.isVideo ? .immich(id: p.id, name: p.name ?? "") : nil,
             facts: [p.place, p.camera, p.lens, p.settings, p.dims, Words.size(p.bytes), p.people?.joined(separator: ", "), p.caption]
                .compactMap { $0 }.filter { !$0.isEmpty })
    }

    func shot(_ p: NasPhoto) -> Shot {
        let video = p.kind == "video"
        return Shot(id: "n\(p.id)", name: p.name, taken: p.taken, isVideo: video, length: nil,
                    thumb: thumbURL(p.id), big: thumbURL(p.id, large: true),
                    play: video ? .file(Item(id: p.id, path: p.path, name: p.name, kind: p.kind)) : nil,
                    facts: [p.path, Words.size(p.size)].compactMap { $0 })
    }
}

/// Every photo, newest first: from Immich when the NAS has it, else the pictures in the NAS's folders.
struct PhotosView: View {
    @Environment(Session.self) private var session
    @State private var shots: [Shot] = []
    @State private var next: Int? = 1
    @State private var loading = false
    @State private var problem: String?
    @State private var text = ""
    @State private var found: [Shot]?
    @State private var searching = false
    @State private var viewing: Viewing?

    struct Viewing: Identifiable {
        var id: String
        var all: [Shot]
    }

    private let columns = [GridItem(.adaptive(minimum: 110), spacing: 2)]
    private var immich: Bool { session.config?.immich == true }

    var body: some View {
        ScrollView {
            if let found {
                if found.isEmpty && !searching { ContentUnavailableView.search(text: text).padding(.top, 60) }
                grid(found, all: found)
            } else {
                LazyVGrid(columns: columns, spacing: 2, pinnedViews: .sectionHeaders) {
                    ForEach(months, id: \.title) { month in
                        Section {
                            ForEach(month.shots) { shot in cell(shot, all: shots) }
                        } header: {
                            Text(month.title).font(.headline)
                                .padding(.horizontal, 12).padding(.vertical, 6)
                                .background(.regularMaterial, in: Capsule())
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 8).padding(.vertical, 6)
                        }
                    }
                }
                if next != nil {
                    ProgressView().padding(30).task(id: next) { await more() }
                } else if shots.isEmpty, problem == nil {
                    ContentUnavailableView("No photos yet", systemImage: "photo.on.rectangle",
                                           description: Text("Pictures and videos on your NAS show up here."))
                        .padding(.top, 80)
                }
                if let problem {
                    ContentUnavailableView {
                        Label("Couldn't load photos", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(problem)
                    } actions: {
                        Button("Try again") { Task { await reload() } }
                    }
                }
            }
        }
        .navigationTitle("Photos")
        .modifier(PhotoSearchBox(on: immich, text: $text))
        .onSubmit(of: .search) { Task { await search() } }
        .onChange(of: text) { _, now in if now.isEmpty { found = nil } }
        .refreshable { await reload() }
        .fullScreenCover(item: $viewing) { v in
            PhotoViewer(shots: v.all, start: v.id)
        }
    }

    private func grid(_ list: [Shot], all: [Shot]) -> some View {
        LazyVGrid(columns: columns, spacing: 2) {
            ForEach(list) { shot in cell(shot, all: all) }
        }
    }

    private func cell(_ shot: Shot, all: [Shot]) -> some View {
        Button {
            viewing = Viewing(id: shot.id, all: all)
        } label: {
            Color(.secondarySystemFill)
                .aspectRatio(1, contentMode: .fit)
                .overlay { RemoteImage(url: shot.thumb) { Color.clear } }
                .overlay(alignment: .bottomTrailing) {
                    if shot.isVideo {
                        Label(shot.length ?? "", systemImage: "play.fill")
                            .labelStyle(.titleAndIcon)
                            .font(.caption2.weight(.semibold)).foregroundStyle(.white)
                            .shadow(radius: 2).padding(5)
                    }
                }
                .clipped()
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel([shot.isVideo ? "Video" : "Photo", shot.taken?.formatted(date: .abbreviated, time: .shortened)].compactMap { $0 }.joined(separator: ", "))
    }

    private var months: [(title: String, shots: [Shot])] {
        var out: [(title: String, shots: [Shot])] = []
        for s in shots {
            let title = s.taken?.formatted(.dateTime.month(.wide).year()) ?? "No date"
            if out.last?.title == title { out[out.count - 1].shots.append(s) } else { out.append((title, [s])) }
        }
        return out
    }

    private func more() async {
        guard !loading, let page = next, let c = session.client else { return }
        loading = true
        defer { loading = false }
        do {
            let (new, after): ([Shot], Int?)
            if immich {
                let p = try await c.photoTimeline(page: page)
                if let e = p.error, p.items.isEmpty { throw APIError.server(status: 502, message: e) }
                (new, after) = (p.items.map(c.shot), p.next)
            } else {
                let p = try await c.nasPhotos(page: page)
                (new, after) = (p.items.map(c.shot), p.next)
            }
            let have = Set(shots.map(\.id))
            shots += new.filter { !have.contains($0.id) }
            next = new.isEmpty ? nil : after
            problem = nil
        } catch APIError.notSignedIn {
            session.ended()
        } catch is CancellationError {
        } catch {
            problem = error.localizedDescription
            next = nil
        }
    }

    private func reload() async {
        problem = nil
        shots = []
        next = nil
        next = 1
    }

    private func search() async {
        let q = text.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty, let c = session.client else { return }
        searching = true
        found = found ?? []
        defer { searching = false }
        if let r = try? await c.photoSearch(q) { found = r.results.map(c.shot) }
    }
}

/// Searching photos by what's in them is Immich's doing, so the box is there only with Immich.
private struct PhotoSearchBox: ViewModifier {
    var on: Bool
    @Binding var text: String

    func body(content: Content) -> some View {
        if on {
            content.searchable(text: $text, prompt: "Beach, dog, birthday…")
        } else {
            content
        }
    }
}

/// One photo at a time, swiping between them.
struct PhotoViewer: View {
    @Environment(\.dismiss) private var dismiss
    var shots: [Shot]
    var start: String
    @State private var at: String?
    @State private var chrome = true
    @State private var details = false
    @State private var playing: Playable?

    private var shot: Shot? { shots.first { $0.id == at } }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            ScrollView(.horizontal) {
                LazyHStack(spacing: 0) {
                    ForEach(shots) { shot in
                        ZoomablePhoto(shot: shot, onTap: { withAnimation { chrome.toggle() } }, onPlay: { playing = shot.play })
                            .containerRelativeFrame([.horizontal, .vertical])
                            .id(shot.id)
                    }
                }
                .scrollTargetLayout()
            }
            .scrollTargetBehavior(.paging)
            .scrollPosition(id: $at)
            .scrollIndicators(.hidden)
            .ignoresSafeArea()
        }
        .overlay(alignment: .top) {
            if chrome {
                HStack {
                    Button { dismiss() } label: {
                        Image(systemName: "xmark").font(.headline).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
                    }
                    .accessibilityLabel("Close")
                    Spacer()
                    if let d = shot?.taken {
                        VStack(spacing: 0) {
                            Text(d.formatted(date: .abbreviated, time: .omitted)).font(.subheadline.weight(.semibold))
                            Text(d.formatted(date: .omitted, time: .shortened)).font(.caption)
                        }
                        .padding(.horizontal, 14).padding(.vertical, 6).background(.ultraThinMaterial, in: Capsule())
                    }
                    Spacer()
                    Button { details = true } label: {
                        Image(systemName: "info").font(.headline).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
                    }
                    .accessibilityLabel("Details")
                }
                .foregroundStyle(.white)
                .padding(.horizontal)
            }
        }
        .statusBarHidden(!chrome)
        .onAppear { if at == nil { at = start } }
        .sheet(isPresented: $details) {
            NavigationStack {
                CardList {
                    if let shot {
                        if !shot.name.isEmpty { LabeledContent("Name", value: shot.name) }
                        if let d = shot.taken { LabeledContent("Taken", value: d.formatted(date: .long, time: .shortened)) }
                        ForEach(shot.facts, id: \.self) { Text($0) }
                    }
                }
                .navigationTitle("Details")
                .navigationBarTitleDisplayMode(.inline)
            }
            .presentationDetents([.medium])
        }
        .fullScreenCover(item: $playing) { VideoScreen(what: $0) }
    }
}

/// A photo that can be pinched and double-tapped to zoom. A video shows its still with a play button.
struct ZoomablePhoto: View {
    var shot: Shot
    var onTap: () -> Void
    var onPlay: () -> Void
    @State private var scale: CGFloat = 1
    @State private var base: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var baseOffset: CGSize = .zero

    var body: some View {
        RemoteImage(url: shot.big, fill: false) {
            RemoteImage(url: shot.thumb, fill: false) { ProgressView().tint(.white) }
        }
        .scaleEffect(scale)
        .offset(offset)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(Rectangle())
        .gesture(
            MagnifyGesture()
                .onChanged { scale = min(max(base * $0.magnification, 1), 5) }
                .onEnded { _ in
                    base = scale
                    if scale <= 1.01 { reset() }
                }
        )
        .simultaneousGesture(
            // Dragging moves a zoomed photo. Unzoomed, the drag is left to the swipe between photos.
            DragGesture(minimumDistance: scale > 1 ? 0 : .infinity)
                .onChanged { offset = CGSize(width: baseOffset.width + $0.translation.width, height: baseOffset.height + $0.translation.height) }
                .onEnded { _ in baseOffset = offset }
        )
        .onTapGesture(count: 2) {
            withAnimation(.snappy) {
                if scale > 1 { reset() } else { scale = 2.5; base = 2.5 }
            }
        }
        .onTapGesture { onTap() }
        .overlay {
            if shot.isVideo {
                Button(action: onPlay) {
                    Image(systemName: "play.fill").font(.system(size: 34)).foregroundStyle(.white)
                        .frame(width: 84, height: 84).background(.ultraThinMaterial, in: Circle())
                }
                .accessibilityLabel("Play video")
            }
        }
        .accessibilityLabel(shot.isVideo ? "Video" : "Photo")
    }

    private func reset() {
        scale = 1
        base = 1
        offset = .zero
        baseOffset = .zero
    }
}
