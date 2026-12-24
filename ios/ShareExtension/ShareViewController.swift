import QuickLookThumbnailing
import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// "OneNAS" in any app's share sheet: sends what was shared to the NAS's inbox folder.
final class ShareViewController: UIViewController {
    private let model = ShareModel()
    private var sending: Task<Void, Never>?

    override func viewDidLoad() {
        super.viewDidLoad()
        // Looks like the app, not like the app it was opened from
        let theme = Theme.shared
        theme.readAgain()
        overrideUserInterfaceStyle = theme.mode.style
        view.tintColor = UIColor(theme.accent)
        view.backgroundColor = UIColor(Theme.bg)

        let page = ShareView(model: model, again: { [weak self] in self?.send() }, close: { [weak self] in self?.finish() })
        let host = UIHostingController(rootView: page)
        addChild(host)
        host.view.frame = view.bounds
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(host.view)
        host.didMove(toParent: self)

        model.take((extensionContext?.inputItems as? [NSExtensionItem]) ?? [])
        send()
        // An hour, and not everything: something else may be on its way from another app's sheet
        Task.detached(priority: .utility) { Leftovers.sweep(before: .now.addingTimeInterval(-3600)) }
    }

    private func send() {
        sending = Task { await model.send() }
    }

    private func finish() {
        sending?.cancel()
        extensionContext?.completeRequest(returningItems: nil)
    }
}

@MainActor @Observable
final class ShareModel {
    enum Stage: Equatable {
        case working
        case done(String)
        /// `again`: whether trying once more can help.
        case failed(String, again: Bool)
    }

    /// One of the things that were shared, for the page to show.
    struct Piece {
        var name: String
        var size: Int64?
        var icon: String
        var picture: UIImage?
    }

    private(set) var stage: Stage = .working
    private(set) var total = 0
    private(set) var sent = 0
    /// What's going now, or went last.
    private(set) var piece: Piece?
    /// Where it lands on the NAS.
    private(set) var folder = ""

    /// How much of what's going now has left, from 0 to 1.
    private var gone = 0.0
    /// Counts the pieces as they set out: what's heard late about one isn't about the next.
    private var turn = 0
    private var left: [NSItemProvider] = []
    private var title: String?

    /// How much of everything has left, from 0 to 1.
    var share: Double { total == 0 ? 0 : min(1, (Double(sent) + gone) / Double(total)) }

    func take(_ items: [NSExtensionItem]) {
        left = items.flatMap { $0.attachments ?? [] }
        title = items.compactMap { $0.attributedContentText?.string }.first { !$0.isEmpty }
        total = left.count
    }

    /// Sends what hasn't been yet: all of it, or after a failure the rest.
    func send() async {
        guard let sending = SharedStore().sending else {
            return stage = .failed("Open OneNAS and sign in first. After that, sharing to it works from here.", again: false)
        }
        guard total > 0 else { return stage = .failed("There was nothing to send.", again: false) }
        let isSecondTry = stage != .working
        stage = .working
        folder = sending.folder
        let client = OneNASClient(base: sending.address)
        var last = "", failures: [String] = [], stays: [NSItemProvider] = []
        pieces: while !left.isEmpty {
            let provider = left.removeFirst()
            do {
                let found = try await Self.find(in: provider, title: title)
                defer { try? FileManager.default.removeItem(at: found.file.deletingLastPathComponent()) }
                show(found)
                // Neither the key nor what's shared is for anything but a OneNAS, and on another network
                // something else can be at its address. When it isn't there, the rest needn't be tried
                guard await Self.isThere(client, again: isSecondTry || !failures.isEmpty) else {
                    failures.append(Self.notThere)
                    stays.append(provider)
                    break pieces
                }
                let mine = turn
                let reply = try await client.send(file: found.file, name: found.name, key: sending.key) { [weak self] share in
                    Task { @MainActor [weak self] in if self?.turn == mine { self?.gone = share } }
                }
                last = reply.message
                sent += 1
                turn += 1
                gone = 0
            } catch is CancellationError {
                return
            } catch APIError.notSignedIn {
                stays.append(provider)
                guard await Self.isThere(client, again: true) else {
                    failures.append(Self.notThere)
                    break pieces
                }
                // The key was removed on the NAS. The app makes a new one the next time it's opened, or has
                // while this was on its way: somebody else may have signed in.
                if SharedStore().sending?.key == sending.key { SharedStore().sending = nil }
                return stage = .failed("This iPhone's key for sending was removed on the NAS. Open OneNAS to set it up again.", again: false)
            } catch {
                stays.append(provider)
                failures.append(error.localizedDescription)
            }
        }
        left = stays + left
        guard !Task.isCancelled else { return }
        if failures.isEmpty {
            stage = .done(total == 1 ? last : "Saved \(sent.formatted()) files to \(sending.folder)")
        } else {
            stage = .failed(sent == 0 ? failures[0] : "Sent \(sent.formatted()) of \(total.formatted()). \(failures[0])", again: true)
        }
    }

    private static let notThere = "Your OneNAS isn't answering. It may be off, or this iPhone may be away from home without Tailscale."

    private static func isThere(_ client: OneNASClient, again: Bool) async -> Bool { (try? await client.knock(again: again)) != nil }

    /// Puts what's going now on the page. Its picture follows as soon as it's drawn.
    private func show(_ found: Found) {
        turn += 1
        gone = 0
        piece = Piece(name: found.name, size: (try? found.file.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init), icon: found.icon)
        guard found.isDrawn else { return }
        let mine = turn
        Task {
            guard let picture = await Self.picture(of: found.file), turn == mine || (turn == mine + 1 && left.isEmpty) else { return }
            piece?.picture = picture
        }
    }

    private nonisolated static func picture(of file: URL) async -> UIImage? {
        // Larger than the tile, which it fills: a wide picture is cut at its sides, not made small
        let request = QLThumbnailGenerator.Request(fileAt: file, size: CGSize(width: 120, height: 120), scale: 3, representationTypes: .thumbnail)
        return try? await QLThumbnailGenerator.shared.generateBestRepresentation(for: request).uiImage
    }

    /// What was shared, as a file in a folder of its own, with the name to give it on the NAS.
    struct Found: Sendable {
        var file: URL
        var name: String
        var icon: String
        /// Whether a picture of it says more than its icon: not for a note of a few words.
        var isDrawn = true
    }

    private static func find(in provider: NSItemProvider, title: String?) async throws -> Found {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let stamp = DateFormatter()
        stamp.locale = Locale(identifier: "en_US_POSIX")
        stamp.dateFormat = "yyyy-MM-dd HH.mm.ss"
        let now = stamp.string(from: .now)

        // A link or plain text becomes a small text file
        let isFile = provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier)
        if !isFile, provider.hasItemConformingToTypeIdentifier(UTType.url.identifier),
           let url = try await provider.loadItem(forTypeIdentifier: UTType.url.identifier) as? URL, !url.isFileURL {
            let name = clean(title ?? url.host ?? "Link") + ".txt"
            let out = dir.appendingPathComponent(name)
            try Data(((title.map { $0 + "\n" } ?? "") + url.absoluteString + "\n").utf8).write(to: out)
            return Found(file: out, name: name, icon: "link", isDrawn: false)
        }
        if !isFile, !provider.hasItemConformingToTypeIdentifier(UTType.data.identifier) || provider.registeredTypeIdentifiers == [UTType.plainText.identifier],
           let text = try await provider.loadItem(forTypeIdentifier: UTType.plainText.identifier) as? String {
            let name = "Note \(now).txt"
            let out = dir.appendingPathComponent(name)
            try Data(text.utf8).write(to: out)
            return Found(file: out, name: name, icon: "note.text", isDrawn: false)
        }

        // Anything else is a file: copy it out while the system still holds it open for us
        let type = provider.registeredTypeIdentifiers.first { UTType($0)?.conforms(to: .data) == true } ?? UTType.data.identifier
        let suggested = provider.suggestedName.map { clean($0) }
        let icon = icon(UTType(type))
        return try await withCheckedThrowingContinuation { done in
            _ = provider.loadFileRepresentation(forTypeIdentifier: type) { url, error in
                guard let url else { return done.resume(throwing: error ?? CocoaError(.fileReadUnknown)) }
                var name = suggested ?? url.lastPathComponent
                let ext = url.pathExtension
                if !ext.isEmpty, (name as NSString).pathExtension.lowercased() != ext.lowercased() { name += ".\(ext)" }
                let out = dir.appendingPathComponent(name)
                do {
                    try FileManager.default.copyItem(at: url, to: out)
                    done.resume(returning: Found(file: out, name: name, icon: icon))
                } catch {
                    done.resume(throwing: error)
                }
            }
        }
    }

    /// The app's own icons for the kinds of files there are.
    private nonisolated static func icon(_ type: UTType?) -> String {
        guard let type else { return "doc.text" }
        if type.conforms(to: .image) { return "photo" }
        if type.conforms(to: .audio) { return "music.note" }
        if type.conforms(to: .audiovisualContent) { return "film" }
        if type.conforms(to: .pdf) { return "doc.richtext" }
        if type.conforms(to: .archive) { return "archivebox" }
        if type.conforms(to: .spreadsheet) { return "tablecells" }
        if type.conforms(to: .presentation) { return "rectangle.on.rectangle" }
        return "doc.text"
    }

    private nonisolated static func clean(_ name: String) -> String {
        let bad = CharacterSet(charactersIn: "/\\:*?\"<>|\n\r\t")
        let s = name.components(separatedBy: bad).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        return String(s.prefix(120)).isEmpty ? "Shared" : String(s.prefix(120))
    }
}

struct ShareView: View {
    var model: ShareModel
    var again: () -> Void
    var close: () -> Void

    @Environment(\.dynamicTypeSize) private var textSize
    @ScaledMetric(relativeTo: .headline) private var tile = 60.0

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    if model.total > 0 { what }
                    how
                }
                .card(padding: 18)
                .padding(16)
                .frame(maxWidth: 560)
                .frame(maxWidth: .infinity)
            }
            .scrollBounceBehavior(.basedOnSize)
            .background(Theme.bg.ignoresSafeArea())
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    HStack(spacing: 8) {
                        Mark(size: 26)
                        Text("OneNAS").font(.headline).foregroundStyle(Theme.ink)
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(.isHeader)
                }
                ToolbarItem(placement: .cancellationAction) {
                    Button(model.stage == .working ? "Cancel" : "Close", action: close)
                }
            }
        }
        .tint(Theme.shared.accent)
        .animation(.snappy, value: model.stage)
        .onChange(of: model.stage) { _, now in
            switch now {
            case .working: break
            case .failed(let words, _): UIAccessibility.post(notification: .announcement, argument: words)
            case .done(let words):
                UIAccessibility.post(notification: .announcement, argument: words)
                Task {
                    // Long enough to be read, or to be heard
                    try? await Task.sleep(for: .seconds(UIAccessibility.isVoiceOverRunning ? 3 : 1.4))
                    close()
                }
            }
        }
    }

    /// What's being sent: its picture, its name, how big it is and where it goes.
    private var what: some View {
        let layout = textSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12)) : AnyLayout(HStackLayout(spacing: 14))
        return layout {
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.shared.soft)
                if let picture = model.piece?.picture {
                    Image(uiImage: picture).resizable().scaledToFill()
                } else if let icon = model.piece?.icon {
                    Image(systemName: icon).font(.title2).foregroundStyle(Theme.shared.accent)
                } else {
                    ProgressView()
                }
            }
            .frame(width: tile, height: tile)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Theme.line.opacity(0.7)))
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(model.piece?.name ?? "Getting it ready…")
                    .font(.headline).foregroundStyle(Theme.ink)
                    .lineLimit(textSize.isAccessibilitySize ? 4 : 2).truncationMode(.middle)
                if let facts { Text(facts).font(.subheadline).foregroundStyle(Theme.muted) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityElement(children: .combine)
    }

    private var facts: String? {
        guard let piece = model.piece else { return nil }
        let place = model.folder.isEmpty ? nil : "to \(model.folder)"
        return [Words.size(piece.size), place].compactMap { $0 }.joined(separator: " · ")
    }

    /// How it's going.
    @ViewBuilder private var how: some View {
        switch model.stage {
        case .working:
            VStack(alignment: .leading, spacing: 8) {
                Meter(share: model.share, warns: false).animation(.linear(duration: 0.2), value: model.share)
                HStack {
                    Text(model.total > 1 ? "Sending \(min(model.sent + 1, model.total).formatted()) of \(model.total.formatted())" : "Sending")
                    Spacer()
                    Text(model.share.formatted(.percent.precision(.fractionLength(0)))).monospacedDigit()
                }
                .font(.footnote).foregroundStyle(Theme.muted)
            }
            .accessibilityElement(children: .combine)
        case .done(let words):
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.good).accessibilityHidden(true)
                Text(words).foregroundStyle(Theme.ink)
            }
            .font(.headline)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("sent")
        case .failed(let words, let again):
            VStack(alignment: .leading, spacing: 16) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.warn).accessibilityHidden(true)
                    Text(words).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                }
                .font(.subheadline)
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { buttons(again) }
                    VStack(alignment: .leading, spacing: 10) { buttons(again) }
                }
            }
        }
    }

    @ViewBuilder private func buttons(_ again: Bool) -> some View {
        if again {
            Button("Try again", action: self.again).buttonStyle(.primary)
            Button("Close", action: close).buttonStyle(.quiet)
        } else {
            Button("Close", action: close).buttonStyle(.primary)
        }
    }
}
