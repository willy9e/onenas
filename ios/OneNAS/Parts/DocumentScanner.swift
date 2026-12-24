import SwiftUI
import VisionKit

/// The camera that finds a page's edges and straightens it. Hands back the pages it took, or why there
/// are none; nil if it was cancelled.
struct DocumentScanner: UIViewControllerRepresentable {
    static var isAvailable: Bool { VNDocumentCameraViewController.isSupported }

    var done: (Result<VNDocumentCameraScan, Error>?) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let c = VNDocumentCameraViewController()
        c.delegate = context.coordinator
        return c
    }

    func updateUIViewController(_ c: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        var done: (Result<VNDocumentCameraScan, Error>?) -> Void

        init(done: @escaping (Result<VNDocumentCameraScan, Error>?) -> Void) { self.done = done }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            done(scan.pageCount > 0 ? .success(scan) : nil)
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { done(nil) }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) { done(.failure(error)) }

        /// One page per picture, each page the picture's own shape. Named for now: "Scan 2026-12-23 14.05.pdf".
        /// The pictures are asked for one at a time: twenty of them at once are more than the app may hold.
        static func pdf(of pages: Int, at date: Date = .now, page: (Int) throws -> UIImage) throws -> URL {
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent("Scan \(ScanDraft.stamp(date)).pdf")
            let renderer = UIGraphicsPDFRenderer(bounds: CGRect(x: 0, y: 0, width: 612, height: 792))
            var trouble: Error?, points: CGFloat?
            try renderer.writePDF(to: url) { context in
                for number in 0..<pages where trouble == nil {
                    autoreleasepool {
                        do {
                            let page = try page(number)
                            let across = page.size.width * page.scale, down = page.size.height * page.scale
                            // All of them by the first one's measure, as on the NAS: a small receipt among
                            // letters stays small
                            let each = points ?? 72 / dots(across)
                            points = each
                            let box = CGRect(x: 0, y: 0, width: across * each, height: down * each)
                            context.beginPage(withBounds: box, pageInfo: [:])
                            // JPEG inside the PDF keeps a ten-page scan to a few megabytes
                            (page.jpegData(compressionQuality: 0.7).flatMap(UIImage.init(data:)) ?? page).draw(in: box)
                        } catch {
                            trouble = error
                        }
                    }
                }
            }
            // On an iPhone that's full the file just ends somewhere, without a word. It's read once: the
            // pages it's made from are deleted on the strength of it
            if trouble == nil, CGPDFDocument(url as CFURL)?.numberOfPages != pages { trouble = CutShort() }
            if let trouble {
                try? FileManager.default.removeItem(at: folder)
                throw trouble
            }
            return url
        }

        private struct CutShort: LocalizedError {
            var errorDescription: String? { "The PDF couldn't be written to its end. There may be no room left on this iPhone." }
        }

        /// How many dots of a page this wide go to the inch: the NAS takes a page to be about as wide as a letter.
        static func dots(_ across: CGFloat) -> CGFloat { min(400, max(150, (across / 8.5).rounded(.down))) }
    }
}
