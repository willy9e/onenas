import SwiftUI
import VisionKit

/// The camera that finds a page's edges and straightens it. Hands back a PDF of the pages, or nil if cancelled.
struct DocumentScanner: UIViewControllerRepresentable {
    static var isAvailable: Bool { VNDocumentCameraViewController.isSupported }

    var done: (URL?) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let c = VNDocumentCameraViewController()
        c.delegate = context.coordinator
        return c
    }

    func updateUIViewController(_ c: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        var done: (URL?) -> Void

        init(done: @escaping (URL?) -> Void) { self.done = done }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            let pages = (0..<scan.pageCount).map { scan.imageOfPage(at: $0) }
            done(Self.pdf(of: pages))
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { done(nil) }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) { done(nil) }

        /// One page per picture, each page the picture's own shape. Named for now: "Scan 2026-12-23 14.05.pdf".
        static func pdf(of pages: [UIImage], at date: Date = .now) -> URL? {
            guard !pages.isEmpty else { return nil }
            let stamp = DateFormatter()
            stamp.locale = Locale(identifier: "en_US_POSIX")
            stamp.dateFormat = "yyyy-MM-dd HH.mm"
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("Scan \(stamp.string(from: date)).pdf")
            let renderer = UIGraphicsPDFRenderer(bounds: CGRect(x: 0, y: 0, width: 612, height: 792))
            do {
                try renderer.writePDF(to: url) { context in
                    for page in pages {
                        // 72 points to the inch, taking the scan as 200 dots to the inch
                        let size = CGSize(width: page.size.width * page.scale * 72 / 200, height: page.size.height * page.scale * 72 / 200)
                        let box = CGRect(origin: .zero, size: size)
                        context.beginPage(withBounds: box, pageInfo: [:])
                        // JPEG inside the PDF keeps a ten-page scan to a few megabytes
                        (page.jpegData(compressionQuality: 0.7).flatMap(UIImage.init(data:)) ?? page).draw(in: box)
                    }
                }
                return url
            } catch {
                return nil
            }
        }
    }
}
