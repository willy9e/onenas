import CoreTransferable
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// Files on their way to the NAS from inside the app, one after another.
@MainActor @Observable
final class Uploads {
    static let shared = Uploads()

    private(set) var total = 0
    private(set) var done = 0
    private(set) var failed: [String] = []
    /// What the NAS said about the last one that failed.
    private(set) var why: String?
    /// The last folder something landed in, and how many times: screens showing it reload when this changes.
    private(set) var landed: [String: Int] = [:]
    private var waiting: [(file: URL, name: String, folder: String, temporary: Bool)] = []
    private var running = false

    var busy: Bool { running }
    var summary: String? {
        if running { return total == 1 ? "Sending 1 file…" : "Sending \(min(done + 1, total)) of \(total)…" }
        if !failed.isEmpty { return (failed.count == 1 ? "Couldn't send \(failed[0])" : "Couldn't send \(failed.count) files") + (why.map { ": \($0)" } ?? "") }
        return nil
    }

    /// `temporary` files are deleted once sent.
    func send(_ files: [(file: URL, name: String)], to folder: String, temporary: Bool, with session: Session) {
        guard !files.isEmpty else { return }
        if !running {
            total = 0
            done = 0
            failed = []
            why = nil
        }
        total += files.count
        waiting += files.map { ($0.file, $0.name, folder, temporary) }
        if !running { Task { await run(session) } }
    }

    func dismissFailures() { failed = [] }

    /// Signed out: what hasn't left yet isn't sent as whoever signs in next.
    func stop() {
        for job in waiting where job.temporary { try? FileManager.default.removeItem(at: job.file) }
        waiting = []
        failed = []
        why = nil
    }

    private func run(_ session: Session) async {
        running = true
        defer { running = false }
        var made: Set<String> = []
        while !waiting.isEmpty {
            let job = waiting.removeFirst()
            guard let client = session.client else { break }
            let scoped = job.file.startAccessingSecurityScopedResource()
            do {
                do {
                    try await client.upload(file: job.file, name: job.name, to: job.folder)
                } catch APIError.server(status: 400, _) where !made.contains(job.folder) {
                    // Most likely the folder isn't there yet: make it and try once more
                    made.insert(job.folder)
                    try await client.ensureFolder(job.folder)
                    try await client.upload(file: job.file, name: job.name, to: job.folder)
                }
                landed[job.folder, default: 0] += 1
            } catch APIError.notSignedIn {
                session.ended(for: client)
                failed.append(job.name)
            } catch {
                failed.append(job.name)
                why = error.localizedDescription
            }
            if scoped { job.file.stopAccessingSecurityScopedResource() }
            if job.temporary { try? FileManager.default.removeItem(at: job.file) }
            done += 1
        }
    }
}

extension OneNASClient {
    /// Makes the folder, and the ones above it, when they aren't there yet. OneNAS makes folders only
    /// inside one of its top folders, so the first piece has to be there already.
    func ensureFolder(_ path: String) async throws {
        let pieces = path.split(separator: "/").map(String.init)
        guard var above = pieces.first else { return }
        for piece in pieces.dropFirst() {
            do {
                try await newFolder(in: above, name: piece)
            } catch APIError.server(status: 409, _) {
                // it's there already
            }
            above += "/\(piece)"
        }
    }
}

/// A photo or video picked from the library, as a file with its own name.
struct PickedFile: Transferable {
    var url: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .item) { received in
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let copy = dir.appendingPathComponent(received.file.lastPathComponent)
            try FileManager.default.copyItem(at: received.file, to: copy)
            return PickedFile(url: copy)
        }
    }
}

/// The ways to add something to a folder.
enum Adding: String, Identifiable {
    case scan, photos, files
    var id: String { rawValue }
}

/// The menu's lines. They only say what was chosen: the pickers hang on the screen (`addSheets`),
/// because whatever is attached inside a menu goes away with the menu.
struct AddMenu: View {
    @Binding var adding: Adding?

    var body: some View {
        if DocumentScanner.isAvailable {
            Button("Scan a document", systemImage: "doc.viewfinder") { adding = .scan }
        }
        Button("Upload photos", systemImage: "photo.badge.plus") { adding = .photos }
        Button("Upload files", systemImage: "arrow.up.doc") { adding = .files }
    }
}

extension View {
    /// The file picker, photo picker and scanner for `AddMenu`. A nil folder means the NAS's inbox.
    func addSheets(_ adding: Binding<Adding?>, folder: String?) -> some View {
        modifier(AddSheets(adding: adding, folder: folder))
    }
}

private struct AddSheets: ViewModifier {
    @Environment(Session.self) private var session
    @Binding var adding: Adding?
    var folder: String?
    @State private var picked: [PhotosPickerItem] = []

    private var target: String { folder ?? session.config?.inbox ?? "Scans" }

    private func showing(_ what: Adding) -> Binding<Bool> {
        Binding(get: { adding == what }, set: { if !$0, adding == what { adding = nil } })
    }

    func body(content: Content) -> some View {
        content
            .fileImporter(isPresented: showing(.files), allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
                if case .success(let urls) = result {
                    Uploads.shared.send(urls.map { ($0, $0.lastPathComponent) }, to: target, temporary: false, with: session)
                }
            }
            .photosPicker(isPresented: showing(.photos), selection: $picked, maxSelectionCount: 50, photoLibrary: .shared())
            .onChange(of: picked) { _, items in
                guard !items.isEmpty else { return }
                picked = []
                let to = target
                Task {
                    for item in items {
                        if let file = try? await item.loadTransferable(type: PickedFile.self) {
                            Uploads.shared.send([(file.url, file.url.lastPathComponent)], to: to, temporary: true, with: session)
                        }
                    }
                }
            }
            .fullScreenCover(isPresented: showing(.scan)) {
                DocumentScanner { pdf in
                    adding = nil
                    if let pdf {
                        Uploads.shared.send([(pdf, pdf.lastPathComponent)], to: target, temporary: true, with: session)
                    }
                }
                .ignoresSafeArea()
            }
    }
}

/// "Sending 2 of 5…" along the bottom while files go up, and what didn't make it.
struct UploadBar: View {
    var body: some View {
        let uploads = Uploads.shared
        if let words = uploads.summary {
            // The same strip as the playing song's, which it sits above
            let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
            HStack(spacing: 10) {
                if uploads.busy {
                    ProgressView(value: Double(uploads.done), total: Double(max(uploads.total, 1)))
                        .tint(Theme.shared.accent).frame(width: 60)
                } else {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.warn)
                }
                Text(words).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
                Spacer(minLength: 0)
                if !uploads.busy {
                    Button("OK") { uploads.dismissFailures() }
                        .font(.subheadline.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                        .frame(minWidth: 44, minHeight: 44)
                }
            }
            .padding(.horizontal, 14).padding(.vertical, uploads.busy ? 12 : 3)
            .background(Theme.card, in: shape)
            .overlay(shape.strokeBorder(Theme.line.opacity(0.7)))
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 12).padding(.bottom, 6)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("uploads")
        }
    }
}
