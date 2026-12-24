import CoreImage
import CoreImage.CIFilterBuiltins
import ImageIO
import UniformTypeIdentifiers
import Vision

/// How a scan's pages come out: the web's three looks, in its words.
enum ScanLook: String, CaseIterable, Codable, Identifiable, Sendable {
    case bw, gray, color

    var id: String { rawValue }
    var title: String {
        switch self {
        case .bw: "Clean black and white (best for text)"
        case .gray: "Grayscale"
        case .color: "Color, as photographed"
        }
    }
}

/// What's done to a photographed page on its way into a PDF: its edges are found, it's laid flat, turned
/// upright and given its look. For the web's Scan the NAS does this (app/onenas/capture.py); here the
/// iPhone does, so that a page can be scanned with the NAS out of reach.
///
/// Corners are shares of a picture's width and height, counted from its top left: the top left one first,
/// then clockwise.
enum ScanPicture {
    /// The longest side a photo is kept at, in pixels: the NAS's own limit.
    static let longest = 3200
    /// The corners of the whole picture.
    static let whole = [CGPoint(x: 0, y: 0), CGPoint(x: 1, y: 0), CGPoint(x: 1, y: 1), CGPoint(x: 0, y: 1)]

    struct Unreadable: LocalizedError {
        var errorDescription: String? { "Couldn't read that photo" }
    }

    /// Keeps a photo as an upright JPEG, no bigger than a page needs.
    static func keep(_ photo: URL, at file: URL) throws {
        guard let picture = upright(photo, side: longest) else { throw Unreadable() }
        try write(picture, to: file, quality: 0.9)
    }

    /// A picture the right way up, its longer side at most `side` pixels.
    static func upright(_ file: URL, side: Int) -> CGImage? {
        guard let source = CGImageSourceCreateWithURL(file as CFURL, nil) else { return nil }
        return CGImageSourceCreateThumbnailAtIndex(source, 0, [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: side,
            kCGImageSourceShouldCacheImmediately: true,
        ] as CFDictionary)
    }

    static func write(_ picture: CGImage, to file: URL, quality: Double) throws {
        guard let there = CGImageDestinationCreateWithURL(file as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { throw CocoaError(.fileWriteUnknown) }
        CGImageDestinationAddImage(there, picture, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        guard CGImageDestinationFinalize(there) else { throw CocoaError(.fileWriteUnknown) }
    }

    /// A PDF's page as a picture again, as sharp as the NAS keeps one. Pages are counted from 1.
    static func page(_ number: Int, of pdf: URL) throws -> CGImage {
        guard let page = CGPDFDocument(pdf as CFURL)?.page(at: number) else { throw Unreadable() }
        let box = page.getBoxRect(.mediaBox), scale = CGFloat(longest) / max(box.width, box.height, 1)
        let size = CGSize(width: (box.width * scale).rounded(), height: (box.height * scale).rounded())
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let sheet = CGContext(data: nil, width: max(1, Int(size.width)), height: max(1, Int(size.height)), bitsPerComponent: 8, bytesPerRow: 0,
                                    space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { throw Unreadable() }
        sheet.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
        sheet.fill(CGRect(origin: .zero, size: size))
        sheet.interpolationQuality = .high
        sheet.scaleBy(x: scale, y: scale)
        sheet.translateBy(x: -box.minX, y: -box.minY)
        sheet.drawPDFPage(page)
        guard let picture = sheet.makeImage() else { throw Unreadable() }
        return picture
    }

    // ---------------------------------------------------------------- the page's edges

    /// Where the paper lies in a photo. Nil when no page stands out in it.
    static func edges(in file: URL) -> [CGPoint]? {
        let page = VNDetectDocumentSegmentationRequest(), shape = VNDetectRectanglesRequest()
        shape.minimumAspectRatio = 0.3
        shape.minimumSize = 0.3
        shape.quadratureTolerance = 30
        shape.maximumObservations = 1
        // The first knows paper when it sees it. The second only knows four straight lines, and is for
        // where the first can't run or doesn't see any.
        for request in [page, shape] as [VNImageBasedRequest] {
            guard (try? VNImageRequestHandler(url: file).perform([request])) != nil,
                  let found = (request.results as? [VNRectangleObservation])?.first, found.confidence >= 0.5 else { continue }
            let corners = [found.topLeft, found.topRight, found.bottomRight, found.bottomLeft]
                .map { CGPoint(x: min(1, max(0, $0.x)), y: min(1, max(0, 1 - $0.y))) }
            // As on the NAS, what takes up less than that is a picture or a box on the page
            if isPage(corners), share(corners) >= 0.15 { return corners }
        }
        return nil
    }

    /// How much of the picture lies between four corners.
    static func share(_ corners: [CGPoint]) -> Double {
        abs(corners.indices.reduce(0) { sum, i in
            let a = corners[i], b = corners[(i + 1) % corners.count]
            return sum + a.x * b.y - b.x * a.y
        }) / 2
    }

    /// Whether four corners make something that can be laid flat: none too close to the next one, and
    /// none pulled in between the others.
    static func isPage(_ corners: [CGPoint]) -> Bool {
        guard corners.count == 4 else { return false }
        return corners.indices.allSatisfy { i in
            let a = corners[i], b = corners[(i + 1) % 4], c = corners[(i + 2) % 4]
            let bend = (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x)
            return hypot(b.x - a.x, b.y - a.y) >= 0.05 && bend > 0.0005
        }
    }

    /// The corners with one of them put somewhere else. Where that wouldn't leave a page, it stays where it was.
    static func moving(_ corner: Int, of corners: [CGPoint], to place: CGPoint) -> [CGPoint] {
        var moved = corners
        moved[corner] = CGPoint(x: min(1, max(0, place.x)), y: min(1, max(0, place.y)))
        return isPage(moved) ? moved : corners
    }

    /// Where a place in a picture comes to be when that's turned clockwise by 90, 180 or 270 degrees.
    static func turning(_ place: CGPoint, by degrees: Int) -> CGPoint {
        switch degrees {
        case 90: CGPoint(x: 1 - place.y, y: place.x)
        case 180: CGPoint(x: 1 - place.x, y: 1 - place.y)
        case 270: CGPoint(x: place.y, y: 1 - place.x)
        default: place
        }
    }

    // ---------------------------------------------------------------- the page as it's wanted

    private static let context = CIContext(options: [.cacheIntermediates: false])

    /// A page as it goes into the PDF: laid flat, turned and with its look. `side` is for one that's only
    /// shown: how long its longer side may be, in pixels.
    static func page(_ file: URL, corners: [CGPoint] = whole, turned: Int = 0, look: ScanLook = .color, side: Int? = nil) throws -> CGImage {
        // The paper is only a part of the photo: that's read bigger than the page is to be
        guard let photo = upright(file, side: side.map { min($0 * 2, longest) } ?? 8192) else { throw Unreadable() }
        var page = CIImage(cgImage: photo)
        if corners != whole {
            let size = page.extent.size, places = corners.map { CGPoint(x: $0.x * size.width, y: (1 - $0.y) * size.height) }
            let flat = CIFilter.perspectiveCorrection()
            flat.inputImage = page
            (flat.topLeft, flat.topRight, flat.bottomRight, flat.bottomLeft) = (places[0], places[1], places[2], places[3])
            page = flat.outputImage ?? page
        }
        switch turned {
        case 90: page = page.oriented(.right)
        case 180: page = page.oriented(.down)
        case 270: page = page.oriented(.left)
        default: break
        }
        if look == .bw {
            // Evens out the light and the shadows on the paper, and darkens the ink
            let clean = CIFilter.documentEnhancer()
            clean.inputImage = page
            clean.amount = 1
            page = clean.outputImage ?? page
        }
        if look != .color {
            let gray = CIFilter.colorControls()
            gray.inputImage = page
            gray.saturation = 0
            page = gray.outputImage ?? page
        }
        if let side {
            let scale = CGFloat(side) / max(page.extent.width, page.extent.height)
            if scale < 1 { page = page.transformed(by: CGAffineTransform(scaleX: scale, y: scale)) }
        }
        // One channel for a page without color: the file is smaller for it
        let space = CGColorSpace(name: look == .color ? CGColorSpace.sRGB : CGColorSpace.genericGrayGamma2_2)
        guard let done = context.createCGImage(page, from: page.extent.integral, format: look == .color ? .RGBA8 : .L8, colorSpace: space) else { throw Unreadable() }
        return done
    }
}
