import SwiftUI
import VisionKit

/// The camera that finds a page's edges and straightens it. Hands back a PDF of the pages in a folder of
/// its own, or why there is none; nil if it was cancelled.
struct DocumentScanner: UIViewControllerRepresentable {
    static var isAvailable: Bool { VNDocumentCameraViewController.isSupported }

    var done: (Result<URL, Error>?) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let c = VNDocumentCameraViewController()
        c.delegate = context.coordinator
        return c
    }

    func updateUIViewController(_ c: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        var done: (Result<URL, Error>?) -> Void

        init(done: @escaping (Result<URL, Error>?) -> Void) { self.done = done }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            guard scan.pageCount > 0 else { return done(nil) }
            done(Result { try Self.pdf(of: scan.pageCount, page: scan.imageOfPage) })
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { done(nil) }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) { done(.failure(error)) }

        /// One page per picture, each page the picture's own shape. Named for now: "Scan 2026-12-23 14.05.pdf".
        /// The pictures are asked for one at a time: twenty of them at once are more than the app may hold.
        static func pdf(of pages: Int, at date: Date = .now, page: (Int) -> UIImage) throws -> URL {
            let stamp = DateFormatter()
            stamp.locale = Locale(identifier: "en_US_POSIX")
            stamp.dateFormat = "yyyy-MM-dd HH.mm"
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent("Scan \(stamp.string(from: date)).pdf")
            let renderer = UIGraphicsPDFRenderer(bounds: CGRect(x: 0, y: 0, width: 612, height: 792))
            try renderer.writePDF(to: url) { context in
                for number in 0..<pages {
                    autoreleasepool {
                        let page = page(number)
                        // 72 points to the inch, taking the scan as 200 dots to the inch
                        let size = CGSize(width: page.size.width * page.scale * 72 / 200, height: page.size.height * page.scale * 72 / 200)
                        let box = CGRect(origin: .zero, size: size)
                        context.beginPage(withBounds: box, pageInfo: [:])
                        // JPEG inside the PDF keeps a ten-page scan to a few megabytes
                        (page.jpegData(compressionQuality: 0.7).flatMap(UIImage.init(data:)) ?? page).draw(in: box)
                    }
                }
            }
            return url
        }
    }
}
