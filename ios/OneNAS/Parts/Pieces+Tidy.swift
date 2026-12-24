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
                BigNumber(value: value, words: words)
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

    /// In place of a list when nothing on it is left to sort out, though there's more that isn't
    /// here: how much, why, and a button that asks for it. After a NAS that was quiet it asks by itself.
    struct Further: View {
        var title: String
        var icon: String
        var text: String
        var button = "Try again"
        var ask: () -> Void

        var body: some View {
            EmptyNote(icon: icon, title: title, text: text) {
                Button(button, action: ask)
                    .buttonStyle(.quiet)
                    .accessibilityIdentifier("tidyFurther")
            }
            .padding(.vertical, 32)
            .whenBack(ask)
        }
    }

    /// At the top of a page while something else is at work on the same files: why nothing on this
    /// one can be tapped.
    struct Waiting: View {
        var works: [Underway.Work]

        var body: some View {
            if !works.isEmpty {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    ProgressView().controlSize(.small)
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(works) { Text($0.words).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink) }
                        Text("You can go on here once that's done.").font(.footnote).foregroundStyle(Theme.muted)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .card(padding: 14)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("tidyWaiting")
            }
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

// MARK: - One at a time

extension Tidy {
    /// What these pages and the Trash have sent off and not heard back about. Duplicates, Similar
    /// photos and Clean-up list the same files, and each keeps one without a look at the others: two
    /// at it at once could send every copy of a photo to the Trash between them. So what one is at,
    /// the others wait for. That's the app's to know and not a page's: a page can be left meanwhile,
    /// or be open in two tabs.
    @MainActor @Observable
    final class Underway {
        static let shared = Underway()

        struct Work: Identifiable {
            let id = UUID()
            /// "Moving extra copies to the Trash…"
            var words: String
            /// The page it was asked for on. That one shows it itself, and knows what goes with it.
            var page: UUID
            /// The one thing in the Trash it's about, when it is: no page has to wait for that.
            var path: String?
            /// The NAS that's at it: on another one they're other files.
            var client: OneNASClient?
        }

        private var works: [Work] = []
        /// How much is done, by the page it was asked for on.
        private var done: [UUID: Int] = [:]
        /// What went wrong, until a page has said it.
        private var troubles: [(words: String, client: OneNASClient?)] = []

        /// What everybody waits for, or everybody but `page`.
        func works(besides page: UUID? = nil, on client: OneNASClient?) -> [Work] {
            works.filter { $0.page != page && $0.path == nil && $0.client === client }
        }

        /// What's being done with one thing in the Trash.
        func work(with path: String, on client: OneNASClient?) -> Work? { works.first { $0.path == path && $0.client === client } }

        /// Nothing at all is being done, not even with one thing in the Trash.
        func isIdle(on client: OneNASClient?) -> Bool { !works.contains { $0.client === client } }

        /// How much was done that `page` didn't ask for: its list is older than that.
        func done(besides page: UUID) -> Int { done.reduce(0) { $0 + ($1.key == page ? 0 : $1.value) } }

        var hasTrouble: Bool { !troubles.isEmpty }

        /// Counts something as going on for as long as `work` takes. The iPhone stays awake for it:
        /// it asks the NAS set by set, and would stop halfway. What `work` gives back is what went
        /// wrong. A page that's in sight says it: this one, or the next that's opened.
        @discardableResult
        func during(_ words: String, with path: String? = nil, by page: UUID, on client: OneNASClient?, _ work: () async -> String?) async -> String? {
            let one = Work(words: words, page: page, path: path, client: client)
            works.append(one)
            Awake.stay(true, for: "tidying up")
            let trouble = await work()
            works.removeAll { $0.id == one.id }
            Awake.stay(!works.isEmpty, for: "tidying up")
            done[page, default: 0] += 1
            if let trouble, !troubles.contains(where: { $0.words == trouble }) { troubles.append((trouble, client)) }
            return trouble
        }

        /// What went wrong since this was last asked, for the page that says it.
        func takeTrouble(on client: OneNASClient?) -> String? {
            defer { troubles = [] }
            let words = troubles.filter { $0.client === client }.map(\.words)
            return words.isEmpty ? nil : words.joined(separator: "\n")
        }

        /// Whoever signs in next may be somebody else.
        func forget() { (works, troubles) = ([], []) }
    }

    fileprivate struct Sharing: ViewModifier {
        @Environment(Session.self) private var session
        var page: UUID
        @Binding var problem: String?
        var load: () async -> Void
        @State private var onScreen = false

        func body(content: Content) -> some View {
            let underway = Underway.shared
            content
                .onAppear {
                    onScreen = true
                    say()
                }
                .onDisappear { onScreen = false }
                .onChange(of: underway.hasTrouble) { say() }
                .onChange(of: underway.done(besides: page)) {
                    // Out of sight it needn't: it's read again when it comes back
                    if onScreen, underway.works(besides: page, on: session.client).isEmpty { Task { await load() } }
                }
        }

        private func say() {
            if onScreen, let why = Underway.shared.takeTrouble(on: session.client) { problem = why }
        }
    }
}

extension View {
    /// For a page that works on files others list as well: it's read again (`load`) once another one
    /// has done something with them, and says what went wrong with what was asked for anywhere.
    func sharesTidying(_ page: UUID, problem: Binding<String?>, load: @escaping () async -> Void) -> some View {
        modifier(Tidy.Sharing(page: page, problem: problem, load: load))
    }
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
        /// Whoever signs in next may be somebody else.
        func clear() { kept.removeAllObjects() }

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
