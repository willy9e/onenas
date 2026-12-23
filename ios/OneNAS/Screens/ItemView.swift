import QuickLook
import SwiftUI

/// One file: what it is, what OneNAS knows about it, and opening it.
struct ItemView: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    /// What the list that led here knew. The rest is fetched.
    var item: Item
    @State private var full: Item?
    @State private var opening = false
    @State private var progress: Double?
    @State private var preview: URL?
    @State private var problem: String?
    @State private var playing: Playable?
    @State private var offline = Offline.shared

    private var it: Item { full ?? item }

    var body: some View {
        List {
            Section {
                VStack(spacing: 12) {
                    RemoteImage(url: bigThumb, fill: false, oneAtATime: Kind.isDrawn(it.kind)) {
                        Image(systemName: Kind.icon(it.kind, type: it.type))
                            .font(.system(size: 56))
                            .foregroundStyle(Kind.color(it.kind))
                            .frame(maxWidth: .infinity, minHeight: 140)
                    }
                    .frame(maxWidth: .infinity, maxHeight: 320)
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .accessibilityHidden(true)

                    Text(it.displayName).font(.headline).multilineTextAlignment(.center)
                    if let s = it.summary, !s.isEmpty {
                        Text(s).font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 6)
                .listRowBackground(Color.clear)
            }

            Section {
                if it.kind == "video", it.locked != true {
                    Button { playing = .file(it) } label: { Label("Play", systemImage: "play.fill") }
                        .accessibilityIdentifier("play")
                }
                if it.kind == "audio", it.locked != true {
                    Button {
                        if let c = session.client { MusicPlayer.shared.play([it], at: 0, from: c) }
                    } label: {
                        Label("Play", systemImage: "play.fill")
                    }
                    .accessibilityIdentifier("play")
                }
                Button {
                    Task { await open() }
                } label: {
                    HStack {
                        Label(it.kind == "video" || it.kind == "audio" ? "Download and open" : "Open", systemImage: "eye")
                        Spacer()
                        if opening {
                            if let progress { ProgressView(value: progress).frame(width: 80) } else { ProgressView() }
                        }
                    }
                }
                .disabled(opening || it.locked == true)
                .accessibilityIdentifier("open")
                if it.locked != true {
                    Toggle(isOn: Binding(get: { offline.has(it.id) }, set: { on in
                        if on {
                            Task {
                                guard let c = session.client else { return }
                                do { try await offline.keep(it, from: c) } catch { problem = error.localizedDescription }
                            }
                        } else {
                            offline.remove(it)
                        }
                    })) {
                        HStack {
                            Label("Keep on this iPhone", systemImage: "arrow.down.circle")
                            if offline.fetching.contains(it.id) { ProgressView() }
                        }
                    }
                    .disabled(offline.fetching.contains(it.id))
                }
                if it.locked == true {
                    Text("This file is in a locked folder. Unlock it in OneNAS in a browser.").font(.footnote).foregroundStyle(.secondary)
                }
            }

            Section("About") {
                if it.title?.isEmpty == false { LabeledContent("File name", value: it.name) }
                NavigationLink(value: Route.folder(it.folder)) {
                    LabeledContent("Folder", value: it.folder.isEmpty ? "Top folder" : it.folder)
                }
                if let v = Words.size(it.size) { LabeledContent("Size", value: v) }
                if let d = it.mtime { LabeledContent("Changed", value: d.formatted(date: .abbreviated, time: .shortened)) }
                if let v = it.correspondent, !v.isEmpty { LabeledContent("From", value: v) }
                if let v = it.docType, !v.isEmpty { LabeledContent("Type", value: v.capitalized) }
                if let v = Words.money(it.amount) { LabeledContent("Amount", value: v) }
                if let d = it.docDate { LabeledContent("Dated", value: d.formatted(date: .abbreviated, time: .omitted)) }
                if let d = it.expires { LabeledContent("Due or ends", value: d.formatted(date: .abbreviated, time: .omitted)) }
                if let v = it.category, !v.isEmpty { LabeledContent("Category", value: v) }
                if let v = it.artist, !v.isEmpty { LabeledContent("Artist", value: v) }
                if let v = it.album, !v.isEmpty { LabeledContent("Album", value: v) }
            }

            if let tags = it.tags, !tags.isEmpty {
                Section("Tags") {
                    ForEach(tags, id: \.self) { tag in
                        NavigationLink(value: Route.search(SearchQuery(tag: tag, sort: .newest))) {
                            Label(tag, systemImage: "tag")
                        }
                    }
                }
            }

            if let text = it.textPreview?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty {
                Section("What it says") {
                    Text(text).font(.footnote).lineLimit(12)
                }
            }
        }
        .navigationTitle(it.name)
        .navigationBarTitleDisplayMode(.inline)
        .quickLookPreview($preview)
        .fullScreenCover(item: $playing) { VideoScreen(what: $0) }
        .alert("Couldn't open this", isPresented: Binding(get: { problem != nil }, set: { if !$0 { problem = nil } })) {
            Button("OK") {}
        } message: {
            Text(problem ?? "")
        }
        .task {
            guard let c = session.client else { return }
            do {
                full = try await c.item(item.id)
            } catch APIError.notSignedIn {
                session.ended()
            } catch APIError.notFound {
                problem = "This file isn't on the NAS any more."
            } catch {}
        }
    }

    private var bigThumb: URL? {
        guard it.locked != true, let ext = it.ext?.lowercased(), let c = session.client,
              it.hasThumb == true || session.config?.thumbExts.contains(ext) == true else { return nil }
        return c.thumbURL(it.id, large: true)
    }

    private func open() async {
        if let here = offline.file(for: it) { return preview = here }
        guard let c = session.client else { return }
        opening = true
        progress = nil
        defer { opening = false }
        do {
            preview = try await Opened.shared.file(for: it, from: c) { progress = $0 }
        } catch APIError.notSignedIn {
            session.ended()
        } catch is CancellationError {
        } catch {
            problem = error.localizedDescription
        }
    }
}

/// Files fetched to look at. They live in the caches folder, which iOS may empty when space is short.
actor Opened {
    static let shared = Opened()

    private var folder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("Opened", isDirectory: true)
    }

    /// The file on this iPhone, fetched if it isn't here or has changed on the NAS since.
    func file(for item: Item, from client: OneNASClient, progress: @MainActor @Sendable @escaping (Double) -> Void) async throws -> URL {
        let stamp = Int(item.mtime?.timeIntervalSince1970 ?? 0)
        let dir = folder.appendingPathComponent("\(client.base.host ?? "nas")-\(item.id)-\(stamp)-\(item.size ?? 0)", isDirectory: true)
        let dest = dir.appendingPathComponent(item.name.replacingOccurrences(of: "/", with: "_"))
        if FileManager.default.fileExists(atPath: dest.path) { return dest }
        let tmp = try await client.download(client.fileURL(item.id), expecting: item.size, progress: progress)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: tmp, to: dest)
        return dest
    }
}
