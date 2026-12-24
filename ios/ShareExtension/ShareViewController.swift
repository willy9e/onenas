import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// "OneNAS" in any app's share sheet: sends what was shared to the NAS's inbox folder.
final class ShareViewController: UIViewController {
    private let model = ShareModel()

    override func viewDidLoad() {
        super.viewDidLoad()
        let host = UIHostingController(rootView: ShareView(model: model, close: { [weak self] in self?.finish() }))
        addChild(host)
        host.view.frame = view.bounds
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(host.view)
        host.didMove(toParent: self)
        let items = (extensionContext?.inputItems as? [NSExtensionItem]) ?? []
        Task { await model.send(items) }
    }

    private func finish() {
        extensionContext?.completeRequest(returningItems: nil)
    }
}

@MainActor @Observable
final class ShareModel {
    enum Stage: Equatable {
        case working
        case done(String)
        case failed(String)
    }

    var stage: Stage = .working
    var total = 0
    var sent = 0

    func send(_ items: [NSExtensionItem]) async {
        guard let sending = SharedStore().sending else {
            stage = .failed("Open OneNAS and sign in first. After that, sharing to it works from here.")
            return
        }
        let client = OneNASClient(base: sending.address)
        let providers = items.flatMap { $0.attachments ?? [] }
        let title = items.compactMap { $0.attributedContentText?.string }.first { !$0.isEmpty }
        total = providers.count
        guard total > 0 else { return stage = .failed("There was nothing to send.") }
        var last = ""
        var failures: [String] = []
        for provider in providers {
            do {
                let (file, name) = try await Self.file(from: provider, title: title)
                defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
                // Neither the key nor what's shared is for anything but a OneNAS, and on another network
                // something else can be at its address. When it isn't there, the rest needn't be tried
                guard await Self.isThere(client, again: !failures.isEmpty) else { failures.append(Self.notThere); break }
                let reply = try await client.send(file: file, name: name, key: sending.key)
                last = reply.message
                sent += 1
            } catch APIError.notSignedIn {
                guard await Self.isThere(client, again: true) else { failures.append(Self.notThere); break }
                // The key was removed on the NAS. The app makes a new one the next time it's opened, or has
                // while this was on its way: somebody else may have signed in.
                if SharedStore().sending?.key == sending.key { SharedStore().sending = nil }
                return stage = .failed("This iPhone's key for sending was removed on the NAS. Open OneNAS to set it up again.")
            } catch {
                failures.append(error.localizedDescription)
            }
        }
        if failures.isEmpty {
            stage = .done(total == 1 ? last : "Saved \(sent.formatted()) files to \(sending.folder)")
        } else if sent == 0 {
            stage = .failed(failures[0])
        } else {
            stage = .failed("Sent \(sent.formatted()) of \(total.formatted()). \(failures[0])")
        }
    }

    private static let notThere = "Your OneNAS isn't answering. It may be off, or this iPhone may be away from home without Tailscale."

    private static func isThere(_ client: OneNASClient, again: Bool) async -> Bool { (try? await client.knock(again: again)) != nil }

    /// What was shared, as a file in a folder of its own, and the name to give it on the NAS.
    private static func file(from provider: NSItemProvider, title: String?) async throws -> (URL, String) {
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
            return (out, name)
        }
        if !isFile, !provider.hasItemConformingToTypeIdentifier(UTType.data.identifier) || provider.registeredTypeIdentifiers == [UTType.plainText.identifier],
           let text = try await provider.loadItem(forTypeIdentifier: UTType.plainText.identifier) as? String {
            let name = "Note \(now).txt"
            let out = dir.appendingPathComponent(name)
            try Data(text.utf8).write(to: out)
            return (out, name)
        }

        // Anything else is a file: copy it out while the system still holds it open for us
        let type = provider.registeredTypeIdentifiers.first { UTType($0)?.conforms(to: .data) == true } ?? UTType.data.identifier
        let suggested = provider.suggestedName.map { clean($0) }
        return try await withCheckedThrowingContinuation { done in
            _ = provider.loadFileRepresentation(forTypeIdentifier: type) { url, error in
                guard let url else { return done.resume(throwing: error ?? CocoaError(.fileReadUnknown)) }
                var name = suggested ?? url.lastPathComponent
                let ext = url.pathExtension
                if !ext.isEmpty, (name as NSString).pathExtension.lowercased() != ext.lowercased() { name += ".\(ext)" }
                let out = dir.appendingPathComponent(name)
                do {
                    try FileManager.default.copyItem(at: url, to: out)
                    done.resume(returning: (out, name))
                } catch {
                    done.resume(throwing: error)
                }
            }
        }
    }

    private nonisolated static func clean(_ name: String) -> String {
        let bad = CharacterSet(charactersIn: "/\\:*?\"<>|\n\r\t")
        let s = name.components(separatedBy: bad).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        return String(s.prefix(120)).isEmpty ? "Shared" : String(s.prefix(120))
    }
}

struct ShareView: View {
    var model: ShareModel
    var close: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            switch model.stage {
            case .working:
                ProgressView(value: Double(model.sent), total: Double(max(model.total, 1)))
                    .progressViewStyle(.circular)
                    .controlSize(.large)
                Text(model.total > 1 ? "Sending \(min(model.sent + 1, model.total).formatted()) of \(model.total.formatted()) to OneNAS…" : "Sending to OneNAS…")
                    .font(.headline)
            case .done(let words):
                Image(systemName: "checkmark.circle.fill").font(.system(size: 52)).foregroundStyle(.green)
                Text(words).font(.headline).multilineTextAlignment(.center)
                    .accessibilityIdentifier("sent")
            case .failed(let words):
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 46)).foregroundStyle(.orange)
                Text(words).font(.subheadline).multilineTextAlignment(.center)
                Button("Close", action: close).buttonStyle(.borderedProminent)
            }
        }
        .padding(28)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(.systemBackground))
        .onChange(of: model.stage) { _, now in
            if case .done = now {
                Task {
                    try? await Task.sleep(for: .seconds(1.2))
                    close()
                }
            }
        }
    }
}
