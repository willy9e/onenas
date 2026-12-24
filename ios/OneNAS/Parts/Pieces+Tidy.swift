import ImageIO
import SwiftUI

// What Duplicates, Similar photos and Clean-up are built from, on top of Pieces.swift and
// Pieces+Upkeep.swift. Their rules are with the client, in OneNASClient+Tidy.swift.

// MARK: - What goes on a page

extension Tidy {
    /// The top of a page: the number the page is about, what it counts, and what the page does
    /// with it, in the web app's words. Buttons for all of it go under them.
    struct Top<Actions: View>: View {
        var value: String
        var words: String
        var note: String
        @ViewBuilder var actions: Actions

        var body: some View {
            VStack(alignment: .leading, spacing: 10) {
                VStack(alignment: .leading, spacing: 0) {
                    Text(value).font(.largeTitle.weight(.semibold)).tracking(-1).foregroundStyle(Theme.ink)
                    Text(words).font(.footnote).foregroundStyle(Theme.muted)
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                Text(note).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                actions
            }
            // The numbers go down as things are set aside, set after set: each would blur into the next
            .contentTransition(.identity)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, 4)
        }
    }

    /// The mark in front of something that can be picked: a circle, filled in the accent once it is.
    struct Tick: View {
        enum Picked: Sendable {
            case no, yes
            /// Some of what it stands for is picked, and some isn't.
            case some
        }
        var picked: Picked
        /// One of several, where picking another lets go of this one: the web's round buttons.
        var oneOnly = false

        var body: some View {
            Image(systemName: icon)
                .font(.title3)
                .foregroundStyle(picked == .no ? Theme.muted : Theme.shared.accent)
                .frame(minWidth: 24)
                .accessibilityHidden(true)
        }

        private var icon: String {
            switch picked {
            case .no: "circle"
            case .some: "minus.circle.fill"
            case .yes: oneOnly ? "largecircle.fill.circle" : "checkmark.circle.fill"
            }
        }
    }

    /// The way to a file's own page from a row whose tap does something else.
    struct Look: View {
        var title: String
        var item: Item

        var body: some View {
            NavigationLink(value: Route.item(item)) {
                Text(title)
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(Theme.shared.accent)
                    .frame(minWidth: 44, minHeight: 44, alignment: .trailing)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(title) \(item.name)")
        }
    }

    /// The end of a list the NAS cut short.
    struct Rest: View {
        var text: String

        var body: some View {
            Text(text).font(.footnote).foregroundStyle(Theme.muted)
                .frame(maxWidth: .infinity).multilineTextAlignment(.center).padding(.vertical, 6)
        }
    }
}

extension Tidy.Top where Actions == EmptyView {
    /// A top with nothing to tap in it.
    init(value: String, words: String, note: String) {
        self.init(value: value, words: words, note: note) { EmptyView() }
    }
}

// MARK: - What a change came to

extension Tidy {
    /// Something to say once, told apart from the same words said a moment before.
    struct Saying: Equatable {
        var words: String
        private let id = UUID()

        init(_ words: String) { self.words = words }
    }

    /// The web app's toast: what a change came to, at the foot of the page for a few seconds, with
    /// the way to where the files went.
    struct Said: ViewModifier {
        @Environment(Session.self) private var session
        @Binding var saying: Saying?

        func body(content: Content) -> some View {
            content
                .overlay(alignment: .bottom) {
                    if let saying { note(saying.words).transition(.opacity) }
                }
                .animation(.easeOut(duration: 0.2), value: saying)
                .task(id: saying) {
                    guard let saying else { return }
                    AccessibilityNotification.Announcement(saying.words).post()
                    try? await Task.sleep(for: .seconds(6))
                    if !Task.isCancelled { self.saying = nil }
                }
        }

        /// The page's own colors the other way round, as the web draws its toasts.
        private func note(_ words: String) -> some View {
            HStack(spacing: 14) {
                Text(words).font(.subheadline.weight(.medium)).fixedSize(horizontal: false, vertical: true).padding(.vertical, 10)
                if Page.trash.isOpen(to: session.config?.me) {
                    NavigationLink(value: Route.page(.trash)) {
                        HStack(spacing: 4) {
                            Text("Trash")
                            Image(systemName: "chevron.right").font(.caption.weight(.bold)).accessibilityHidden(true)
                        }
                        .font(.subheadline.weight(.bold))
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open the Trash")
                }
            }
            .foregroundStyle(Theme.bg)
            .padding(.horizontal, 16)
            .background(Theme.ink, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .frame(maxWidth: 480)
            .padding(.horizontal, 16)
            .padding(.bottom, 12)
        }
    }
}

extension View {
    /// Says what a change came to at the foot of the page, for a few seconds.
    func tidySaid(_ saying: Binding<Tidy.Saying?>) -> some View { modifier(Tidy.Said(saying: saying)) }
}

// MARK: - Pictures

extension Tidy {
    /// "12.2 MP · 3.4 MB": what there is to tell two photos that look alike apart by.
    static func facts(_ photo: SimilarPhoto) -> String {
        [megapixels(photo.px), Words.size(photo.size)].compactMap { $0 }.joined(separator: " · ")
    }

    /// A photo on a tile, drawn from the NAS's large picture and kept only as big as a tile needs.
    /// The small one is too soft to tell one shot of a burst from the next, and a page of bursts
    /// at the large one's 1600 pixels is more memory than an iPhone has.
    struct Photo: View {
        @Environment(Session.self) private var session
        var id: Int
        /// A sensitive one, for an account that blurs those: drawn as Photos draws it on a tile.
        var veiled = false
        @State private var image: UIImage?
        @State private var missed = false

        var body: some View {
            ZStack {
                if let image {
                    Image(uiImage: image).resizable().aspectRatio(contentMode: .fill)
                        .blur(radius: veiled ? 22 : 0, opaque: veiled)
                        .saturation(veiled ? 0.6 : 1)
                    if veiled { Image(systemName: "eye.slash.fill").font(.title3).foregroundStyle(.white.opacity(0.9)) }
                } else {
                    Theme.field
                    if missed { Image(systemName: "photo").font(.title2).foregroundStyle(Theme.muted) }
                }
            }
            .onAppear { if let url { image = Shrunk.shared.cached(url) } }
            .task(id: id) {
                guard image == nil, let url, let client = session.client else { return }
                let got = await Shrunk.shared.image(url, from: client)
                if Task.isCancelled { return }
                image = got
                missed = got == nil
            }
            // Out of sight it's let go: the last few seen are kept to scroll back to
            .onDisappear { image = nil }
            .accessibilityHidden(true)
        }

        private var url: URL? { session.client?.thumbURL(id, large: true) }
    }

    /// Pictures made smaller as they come in, with the last few kept in memory.
    @MainActor
    final class Shrunk {
        static let shared = Shrunk()
        /// The longer side, in pixels: enough for the largest tile on the sharpest screen.
        private nonisolated static let side = 900
        private let kept = NSCache<NSURL, UIImage>()

        init() { kept.totalCostLimit = 48 << 20 }

        func cached(_ url: URL) -> UIImage? { kept.object(forKey: url as NSURL) }

        func image(_ url: URL, from client: OneNASClient) async -> UIImage? {
            if let hit = cached(url) { return hit }
            guard let data = try? await client.data(url), let small = await Self.shrink(data) else { return nil }
            kept.setObject(small, forKey: url as NSURL, cost: Int(small.size.width * small.size.height * small.scale * small.scale * 4))
            return small
        }

        /// Reads a picture straight to the size it's needed at, away from the main thread and
        /// without ever holding it whole.
        private nonisolated static func shrink(_ data: Data) async -> UIImage? {
            await Task.detached(priority: .userInitiated) {
                let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                                                kCGImageSourceShouldCacheImmediately: true, kCGImageSourceThumbnailMaxPixelSize: side]
                guard let source = CGImageSourceCreateWithData(data as CFData, nil),
                      let small = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
                return UIImage(cgImage: small)
            }.value
        }
    }
}

// MARK: - The options these pages share

extension Tidy {
    /// How the account wants these pages to work, as the NAS keeps it: the web's "dupes." options.
    struct Choices: Equatable, Sendable {
        var keep = Keep.organized
        /// How alike photos have to be: "loose", "normal" or "strict".
        var strict = "normal"
        /// Folders whose files never count, backups mostly.
        var exclude: [String] = []

        init() {}

        /// What the NAS doesn't say is as it starts.
        init(_ config: ServerConfig?) {
            keep = Keep(rawValue: config?.option("dupes.keep")?.text ?? "") ?? .organized
            strict = config?.option("dupes.strict")?.text ?? "normal"
            exclude = config?.option("dupes.exclude")?.words ?? []
        }
    }

    /// The button for those options, at the top of each of these pages as on the web.
    struct OptionsButton: ViewModifier {
        var identifier: String
        @State private var open = false

        func body(content: Content) -> some View {
            content
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("Options", systemImage: "slider.horizontal.3") { open = true }.accessibilityIdentifier(identifier)
                    }
                }
                .sheet(isPresented: $open) { Options() }
        }
    }

    /// The options themselves. They're the account's own and kept on the NAS, so a browser follows
    /// them too. Each is sent as soon as it's changed, as on the web.
    struct Options: View {
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @State private var choices = Choices()
        @State private var filled = false
        @State private var choosing = false
        @State private var resetting = false
        @State private var problem: String?
        /// What was sent last: the next waits for it, or the NAS could keep only one of the two.
        @State private var sending: Task<Void, Never>?

        var body: some View {
            NavigationStack {
                CardForm {
                    Section {
                        Picker("Keep, by default", selection: Binding(get: { choices.keep }, set: { set(keep: $0) })) {
                            ForEach(Keep.allCases) { Text($0.title).tag($0) }
                        }
                        .accessibilityIdentifier("dupesKeep")
                    } footer: {
                        Text("The copy Duplicates picks for you. You can pick another before anything moves.")
                    }
                    Section {
                        Picker("Similar photos", selection: Binding(get: { choices.strict }, set: { set(strict: $0) })) {
                            Text("Loose: more groups").tag("loose")
                            Text("Normal").tag("normal")
                            Text("Strict: only near-identical").tag("strict")
                        }
                        .accessibilityIdentifier("dupesStrict")
                    }
                    Section {
                        ForEach(choices.exclude, id: \.self) { folder in
                            Label {
                                Text(folder).foregroundStyle(Theme.ink)
                            } icon: {
                                Image(systemName: "folder.fill").foregroundStyle(Theme.shared.accent)
                            }
                        }
                        .onDelete { gone in setFolders { $0.remove(atOffsets: gone) } }
                        Button { choosing = true } label: { SettingsLabel(title: "Add a folder", icon: "plus") }
                            .accessibilityIdentifier("dupesAddFolder")
                    } header: {
                        Text("Folders that never count (backups…)")
                    } footer: {
                        if !choices.exclude.isEmpty { Text("Swipe one to take it away.") }
                    }
                    Section {
                        Button("Back to the defaults") { resetting = true }
                            .confirmationDialog("Put this section's options back to the defaults?", isPresented: $resetting, titleVisibility: .visible) {
                                Button("Back to the defaults") { reset() }
                            }
                    } footer: {
                        Text("These are your own, on every device: the web app follows them too.")
                    }
                }
                .navigationTitle("Duplicates & similar photos")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                }
            }
            .sheet(isPresented: $choosing) {
                FolderPicker(title: "A folder that never counts") { folder in
                    setFolders { if !$0.contains(folder) { $0.append(folder) } }
                }
            }
            .problem($problem)
            .onAppear {
                if !filled { choices = Choices(session.config) }
                filled = true
            }
        }

        private func set(keep: Keep) {
            choices.keep = keep
            send { try await $0.setOption("dupes.keep", to: .s(keep.rawValue)) }
        }

        private func set(strict: String) {
            choices.strict = strict
            send { try await $0.setOption("dupes.strict", to: .s(strict)) }
        }

        private func setFolders(_ change: (inout [String]) -> Void) {
            change(&choices.exclude)
            let folders = choices.exclude
            send { try await $0.setOption("dupes.exclude", to: .strings(folders)) }
        }

        private func reset() {
            choices = Choices()
            send { try await $0.resetDuplicateOptions() }
        }

        /// Sends a change and reads the account's options back. The page underneath sees them change
        /// and asks the NAS again, whether or not this sheet is still up.
        private func send(_ work: @escaping (OneNASClient) async throws -> Void) {
            let before = sending
            sending = Task {
                await before?.value
                let failed = await session.attempt(work)
                await session.refreshConfig()
                if let failed {
                    // The NAS kept what it had, so that's what is shown
                    choices = Choices(session.config)
                    problem = failed
                }
            }
        }
    }
}

extension View {
    /// Puts the button for the options these pages share at the top of one of them.
    func tidyOptions(_ identifier: String) -> some View { modifier(Tidy.OptionsButton(identifier: identifier)) }
}
