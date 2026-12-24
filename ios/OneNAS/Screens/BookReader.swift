import SwiftUI
import WebKit

// Reading books here, as the web app's reader does: an EPUB a chapter at a time, a comic or a
// PDF a page at a time. Where you are is saved to the NAS in the web reader's own terms, so a
// book opens at the same place on either.

/// Where a reader is in a book, in the words the NAS keeps: for an EPUB the chapter and how far
/// down it ("3:0.4210"), for a comic or a PDF the page ("12"). Both count from nought.
enum Reading {
    /// The books the NAS hands over to be read here, as the web app's `readable`.
    nonisolated static func reads(_ file: LibFile) -> Bool { ["epub", "cbz", "pdf"].contains(file.type) }

    /// An EPUB's place from its words. Anything that isn't one is the book's first line.
    nonisolated static func spot(_ words: String, chapters: Int) -> (chapter: Int, part: Double) {
        let pieces = words.split(separator: ":", omittingEmptySubsequences: false)
        let chapter = pieces.first.flatMap { Int($0) } ?? 0
        let part = pieces.count > 1 ? Double(pieces[1]) ?? 0 : 0
        return (min(max(0, chapter), max(0, chapters - 1)), part.isFinite ? min(max(0, part), 1) : 0)
    }

    nonisolated static func words(chapter: Int, part: Double) -> String {
        "\(chapter):\(String(format: "%.4f", locale: Locale(identifier: "en_US_POSIX"), part))"
    }

    /// How far through the whole book a place in a chapter is, 0 to 1: a chapter counts for its
    /// size, and the foot of the last one is the end of the book.
    nonisolated static func share(sizes: [Int], chapter: Int, part: Double, atEnd: Bool) -> Double {
        guard sizes.indices.contains(chapter) else { return 0 }
        if chapter == sizes.count - 1, atEnd { return 1 }
        let all = Double(max(1, sizes.reduce(0, +)))
        let before = Double(sizes.prefix(chapter).reduce(0, +))
        return min(1, max(0, (before + Double(sizes[chapter]) * part) / all))
    }

    /// The page a comic or a PDF opens at: the one the NAS was told, or failing that as far
    /// through as it says. A finished book starts over.
    nonisolated static func page(place: String?, position: Double, done: Bool, of count: Int) -> Int {
        guard count > 0, !done else { return 0 }
        let page = place.flatMap { Int($0) } ?? Int(max(0, min(1, position)) * Double(count))
        return min(max(0, page), count - 1)
    }

    /// How far through a book read a page at a time is, as the web app counts it: on the last
    /// page it's read.
    nonisolated static func share(page: Int, of count: Int) -> Double {
        count > 1 ? (page + 1 >= count ? 1 : Double(max(0, page)) / Double(count)) : 1
    }
}

/// The page colors the web reader offers, in its own values.
enum PageLook: String, CaseIterable, Identifiable {
    case light, sepia, dark

    var id: String { rawValue }

    var title: String {
        switch self {
        case .light: "White"
        case .sepia: "Sepia"
        case .dark: "Dark"
        }
    }

    var paper: UInt32 {
        switch self {
        case .light: 0xffffff
        case .sepia: 0xf6efdf
        case .dark: 0x141416
        }
    }

    var ink: UInt32 {
        switch self {
        case .light: 0x1c1c1e
        case .sepia: 0x3b3226
        case .dark: 0xd6d6da
        }
    }

    /// What goes into a chapter's head: the NAS's own reading styles take their colors and the
    /// size of their letters from these.
    func style(size: Double) -> String {
        let hex = { (c: UInt32) in String(format: "#%06x", c) }
        return ":root{--bg:\(hex(paper));--fg:\(hex(ink));--fs:\(Int(size.rounded()))px}html{background:\(hex(paper))}"
    }

    /// The look chosen in the reader, or with none chosen the one that goes with the app's.
    static func chosen(_ name: String, dark: Bool) -> PageLook {
        PageLook(rawValue: name) ?? (dark ? .dark : .light)
    }
}

// MARK: - EPUB

/// Reads an EPUB. The NAS hands each chapter over with its scripts and its ways out of the book
/// taken off and its own reading styles put in; this shows it, and keeps the place.
struct EpubReader: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var file: LibFile
    var title: String
    /// Whether the app behind the reader is dark: what a reader with no page color chosen goes by.
    /// Asked of the page that opened it, since the reader's own bars take the page's color.
    var appIsDark: Bool
    @State private var book: Loaded<EpubBook> = .waiting
    @State private var pages: EpubPages?
    @State private var contents = false
    @State private var leaving = false
    @AppStorage("reader.size") private var size = 18.0
    @AppStorage("reader.look") private var chosen = ""

    private var look: PageLook { .chosen(chosen, dark: appIsDark) }
    /// The bars and the sheets go with the page: dark words over white paper, light over dark.
    private var chrome: ColorScheme { look == .dark ? .dark : .light }

    var body: some View {
        NavigationStack {
            LoadedView(state: book, retry: load, onItsOwn: true) { book in
                if let pages { reader(book, pages) }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done", action: leave).disabled(leaving)
                }
            }
        }
        .preferredColorScheme(chrome)
        .task { await load() }
    }

    private func reader(_ book: EpubBook, _ pages: EpubPages) -> some View {
        WebPage(web: pages.web)
            .opacity(pages.settled && pages.problem == nil ? 1 : 0)
            .background(Color(hex: look.paper).ignoresSafeArea())
            .overlay {
                if let problem = pages.problem {
                    VStack(spacing: 12) {
                        Text(problem).font(.subheadline).foregroundStyle(Color(hex: look.ink)).multilineTextAlignment(.center)
                        Button("Try again") { pages.open(pages.chapter) }.buttonStyle(.quiet)
                    }
                    .padding(24)
                } else if !pages.settled {
                    ProgressView().tint(Color(hex: look.ink))
                }
            }
            .toolbar {
                ToolbarItemGroup(placement: .primaryAction) {
                    if !book.toc.isEmpty {
                        Button { contents = true } label: { Label("Contents", systemImage: "list.bullet") }
                    }
                    Menu {
                        ControlGroup {
                            Button { size = max(12, size - 2) } label: { Label("Smaller text", systemImage: "textformat.size.smaller") }
                                .disabled(size <= 12)
                            Button { size = min(34, size + 2) } label: { Label("Bigger text", systemImage: "textformat.size.larger") }
                                .disabled(size >= 34)
                        }
                        .menuActionDismissBehavior(.disabled)
                        Picker("Page color", selection: $chosen) {
                            Text("As the app").tag("")
                            ForEach(PageLook.allCases) { Text($0.title).tag($0.rawValue) }
                        }
                    } label: {
                        Label("Text and page", systemImage: "textformat.size")
                    }
                }
                ToolbarItemGroup(placement: .bottomBar) {
                    Button { pages.turn(-1) } label: { Label("Back", systemImage: "chevron.left") }
                        .disabled(!pages.settled)
                    Spacer()
                    Text("\(Int((pages.share * 100).rounded()))%")
                        .font(.footnote.monospacedDigit())
                        .foregroundStyle(Theme.muted)
                        .accessibilityLabel("\(Int((pages.share * 100).rounded())) percent read")
                    Spacer()
                    Button { pages.turn(1) } label: { Label("Next", systemImage: "chevron.right") }
                        .disabled(!pages.settled)
                }
            }
            .onChange(of: look.style(size: size)) { _, style in pages.dress(style, paper: look.paper) }
            .sheet(isPresented: $contents) {
                BookContents(marks: book.toc, chapter: pages.chapter) { pages.open($0) }
                    .preferredColorScheme(chrome)
            }
    }

    private func load() async {
        await session.load($book) { c in
            let book = try await c.epub(file.id)
            guard !book.chapters.isEmpty else { throw APIError.server(status: 400, message: "There's nothing to read in that book.") }
            return book
        }
        if pages == nil, let book = book.value, let client = session.client {
            pages = EpubPages(book: book, file: file, client: client, style: look.style(size: size), paper: look.paper)
        }
    }

    /// The place goes to the NAS before the book closes, so the page behind it says the same.
    private func leave() {
        guard !leaving else { return }
        leaving = true
        Task {
            await pages?.leave()
            dismiss()
        }
    }
}

/// A book's table of contents, with the part being read marked.
private struct BookContents: View {
    @Environment(\.dismiss) private var dismiss
    var marks: [EpubMark]
    var chapter: Int
    var open: (Int) -> Void

    /// The last line of the contents at or before where the reader is.
    private var here: Int? { marks.lastIndex { $0.chapter <= chapter } }

    var body: some View {
        NavigationStack {
            List {
                ForEach(Array(marks.enumerated()), id: \.offset) { n, mark in
                    Button {
                        open(mark.chapter)
                        dismiss()
                    } label: {
                        HStack(spacing: 12) {
                            Text(mark.label).foregroundStyle(Theme.ink).frame(maxWidth: .infinity, alignment: .leading)
                            if n == here {
                                Image(systemName: "bookmark.fill").font(.footnote).foregroundStyle(Theme.shared.accent)
                                    .accessibilityLabel("Reading here")
                            }
                        }
                    }
                    .listRowBackground(Theme.card)
                }
            }
            .themedList()
            .navigationTitle("Contents")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
        }
        .presentationDetents([.medium, .large])
    }
}

private struct WebPage: UIViewRepresentable {
    let web: WKWebView

    func makeUIView(context: Context) -> WKWebView { web }
    func updateUIView(_ view: WKWebView, context: Context) {}
}

/// The web view a book is read in, and where the reader is in it.
@MainActor @Observable
final class EpubPages: NSObject, WKNavigationDelegate, UIScrollViewDelegate {
    let web: WKWebView
    private let fetcher: BookFetcher
    private let book: EpubBook
    private let client: OneNASClient
    private let id: Int
    /// The chapters' paths as the web view reports them, to tell which one a link in the book went to.
    private let paths: [String]

    private(set) var chapter: Int
    /// How far through the whole book, 0 to 1.
    private(set) var share = 0.0
    /// The chapter is laid out and at its place. Until then it's kept out of sight.
    private(set) var settled = false
    private(set) var problem: String?

    /// How far down the chapter to come to rest once it's laid out. Below nought, wherever the
    /// link that was followed points.
    @ObservationIgnored private var landing: Double
    /// The place the NAS was last told, and the one it hasn't been told yet.
    @ObservationIgnored private var said = ""
    @ObservationIgnored private var unsaid: (share: Double, words: String)?
    @ObservationIgnored private var later: Task<Void, Never>?
    @ObservationIgnored private var settling: Task<Void, Never>?

    init(book: EpubBook, file: LibFile, client: OneNASClient, style: String, paper: UInt32) {
        self.book = book
        self.client = client
        id = file.id
        paths = book.chapters.map { $0.removingPercentEncoding ?? $0 }
        let spot = Reading.spot(file.done ? "" : file.place ?? "", chapters: book.chapters.count)
        chapter = spot.chapter
        landing = spot.part
        let fetcher = BookFetcher(client: client, book: file.id)
        fetcher.style = style
        self.fetcher = fetcher
        let setup = WKWebViewConfiguration()
        setup.setURLSchemeHandler(fetcher, forURLScheme: BookFetcher.scheme)
        // A book may hold anything. The NAS takes its scripts out; nothing left in it runs here either.
        setup.defaultWebpagePreferences.allowsContentJavaScript = false
        setup.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: setup)
        super.init()
        web.navigationDelegate = self
        web.scrollView.delegate = self
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.allowsBackForwardNavigationGestures = false
        web.allowsLinkPreview = false
        web.isOpaque = false
        paint(paper)
        open(chapter, at: landing)
    }

    /// Opens a chapter, at its head unless told how far down.
    func open(_ n: Int, at part: Double = 0) {
        guard book.chapters.indices.contains(n), let url = BookFetcher.address(book.chapters[n]) else { return }
        settling?.cancel()
        chapter = n
        landing = part
        settled = false
        problem = nil
        web.load(URLRequest(url: url))
    }

    /// A screen on, or back: at the foot of a chapter the next one opens, at its head the one before.
    func turn(_ way: Int) {
        guard settled, problem == nil else { return }
        let scroll = web.scrollView
        let tall = scroll.contentSize.height, seen = scroll.bounds.height, top = scroll.contentOffset.y
        let step = max(40, seen - 60)
        if way > 0 {
            if top + seen >= tall - 4 {
                if chapter < book.chapters.count - 1 { open(chapter + 1) } else { mark() }
            } else {
                scroll.setContentOffset(CGPoint(x: 0, y: min(top + step, max(0, tall - seen))), animated: true)
            }
        } else if top < 4 {
            if chapter > 0 { open(chapter - 1, at: 0.9999) }
        } else {
            scroll.setContentOffset(CGPoint(x: 0, y: max(0, top - step)), animated: true)
        }
    }

    /// New colors or a new size of letters: the chapter is fetched again in them, and comes back
    /// to the line it was at.
    func dress(_ style: String, paper: UInt32) {
        fetcher.style = style
        paint(paper)
        open(chapter, at: settled ? part : max(0, landing))
    }

    /// The book is being closed: the NAS is told where, now, and that is waited for (not for long).
    func leave() async {
        later?.cancel()
        settling?.cancel()
        await say()
    }

    private func paint(_ paper: UInt32) {
        web.backgroundColor = UIColor(hex: paper)
        web.scrollView.backgroundColor = UIColor(hex: paper)
    }

    /// How far down the chapter the top of the screen is, as the web reader measures it.
    private var part: Double {
        let scroll = web.scrollView
        let tall = scroll.contentSize.height
        return tall > scroll.bounds.height ? Double(max(0, scroll.contentOffset.y) / tall) : 0
    }

    private var atEnd: Bool {
        let scroll = web.scrollView
        return scroll.contentOffset.y + scroll.bounds.height >= scroll.contentSize.height - 4
    }

    /// Works out where the reader is, and sees that the NAS hears of it once the page holds still.
    private func mark() {
        guard settled, problem == nil else { return }
        let part = part
        share = Reading.share(sizes: book.sizes, chapter: chapter, part: part, atEnd: atEnd)
        let words = Reading.words(chapter: chapter, part: part)
        guard words != said, words != unsaid?.words else { return }
        unsaid = (share, words)
        later?.cancel()
        later = Task { [weak self] in
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled else { return }
            await self?.say()
        }
    }

    private func say() async {
        guard let place = unsaid, place.words != said else { return }
        unsaid = nil
        said = place.words
        let client = client, id = id
        // Bounded: closing a book doesn't hang on a NAS that has gone quiet
        _ = try? await Session.within(2) { try await client.reading(id, position: place.share, place: place.words) }
    }

    /// The page's length arrives a moment after the page. Once it holds still the chapter is put
    /// at its place and shown.
    private func settle() {
        settling?.cancel()
        settling = Task { [weak self] in
            var last: CGFloat = -1
            for _ in 0..<25 {
                guard let self, !Task.isCancelled else { return }
                let tall = self.web.scrollView.contentSize.height
                if tall > 0, tall == last { break }
                last = tall
                try? await Task.sleep(for: .milliseconds(60))
            }
            guard let self, !Task.isCancelled else { return }
            let scroll = self.web.scrollView
            if self.landing >= 0 {
                let most = max(0, scroll.contentSize.height - scroll.bounds.height)
                scroll.contentOffset = CGPoint(x: 0, y: min(most, self.landing * scroll.contentSize.height))
            }
            self.landing = -1
            self.settled = true
            self.mark()
        }
    }

    private func failed(_ error: Error) {
        let e = error as NSError
        // One load taking another's place, or a link this reader doesn't follow, isn't a failure
        if e.domain == NSURLErrorDomain, e.code == NSURLErrorCancelled { return }
        if e.domain == "WebKitErrorDomain", e.code == 102 { return }
        settling?.cancel()
        problem = "This part of the book couldn't be opened."
        settled = true
    }

    // MARK: The web view's news

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        // The book's own pieces and nothing else: no page of the wide world opens in here
        action.request.url?.scheme == BookFetcher.scheme ? .allow : .cancel
    }

    func webView(_ webView: WKWebView, decidePolicyFor reply: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        if reply.isForMainFrame, let http = reply.response as? HTTPURLResponse, http.statusCode != 200 {
            settling?.cancel()
            problem = "This part of the book couldn't be opened."
            settled = true
            return .cancel
        }
        return .allow
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        // A link inside the book went to another chapter: that's where the reader is now
        if let path = webView.url?.path(percentEncoded: false), let n = paths.firstIndex(of: path), n != chapter {
            chapter = n
            landing = -1
        }
        settle()
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(error) }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed(error) }

    func scrollViewDidScroll(_ scrollView: UIScrollView) { mark() }
}

/// Fetches a book's pieces for the web view. The web view asks for them under a name of its own
/// and each is fetched from the NAS with this iPhone's sign-in: the page never holds the sign-in,
/// and can ask for nothing but this book.
@MainActor
final class BookFetcher: NSObject, WKURLSchemeHandler {
    nonisolated static let scheme = "onenas-book"
    /// Nothing from anywhere but the book, and nothing that runs.
    private nonisolated static let policy = "default-src 'none'; img-src \(scheme): data:; style-src \(scheme): 'unsafe-inline'; font-src \(scheme): data:; media-src \(scheme):"

    private let client: OneNASClient
    private let prefix: String
    /// Set into each chapter's head: the page's color, its ink and the size of its letters.
    var style = ""
    /// What's being fetched. Once the web view calls a fetch off, it may not be told another word.
    private var running: [ObjectIdentifier: Task<Void, Never>] = [:]

    init(client: OneNASClient, book id: Int) {
        self.client = client
        prefix = "/api/library/epub/\(id)/part/"
    }

    /// The web view's name for a path on the NAS.
    nonisolated static func address(_ path: String) -> URL? { URL(string: "\(scheme)://book\(path)") }

    /// A chapter as the NAS sends it, with the phone's width and this reader's colors and size
    /// put in its head.
    nonisolated static func dressed(_ html: Data, style: String) -> Data {
        guard var text = String(data: html, encoding: .utf8) else { return html }
        let extra = "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><style>\(style)</style>"
        if let head = text.range(of: "</head>", options: .caseInsensitive) {
            text.insert(contentsOf: extra, at: head.lowerBound)
        } else {
            text = extra + text
        }
        return Data(text.utf8)
    }

    /// The NAS's own address for what the web view asked for, when that's a piece of this book.
    private func source(of asked: URL) -> URL? {
        guard let parts = URLComponents(url: asked, resolvingAgainstBaseURL: false), parts.percentEncodedPath.hasPrefix(prefix),
              var real = URLComponents(url: client.base, resolvingAgainstBaseURL: false) else { return nil }
        real.percentEncodedPath = parts.percentEncodedPath
        real.percentEncodedQuery = parts.percentEncodedQuery
        return real.url
    }

    func webView(_ webView: WKWebView, start task: any WKURLSchemeTask) {
        guard let asked = task.request.url, let source = source(of: asked) else {
            task.didFailWithError(URLError(.unsupportedURL))
            return
        }
        let key = ObjectIdentifier(task)
        running[key] = Task { [weak self] in
            guard let self else { return }
            let answer: Result<(Data, HTTPURLResponse), Error>
            do { answer = .success(try await self.client.send(self.client.authorized(source))) } catch { answer = .failure(error) }
            // Called off while it was on its way
            guard self.running.removeValue(forKey: key) != nil else { return }
            switch answer {
            case .success((let data, let http)):
                let kind = http.value(forHTTPHeaderField: "Content-Type") ?? "application/octet-stream"
                let page = kind.hasPrefix("text/html")
                var headers = ["Content-Type": kind, "Content-Security-Policy": Self.policy]
                headers["Cache-Control"] = page ? "no-store" : http.value(forHTTPHeaderField: "Cache-Control") ?? "no-store"
                guard let reply = HTTPURLResponse(url: asked, statusCode: http.statusCode, httpVersion: "HTTP/1.1", headerFields: headers) else {
                    task.didFailWithError(URLError(.badServerResponse))
                    return
                }
                task.didReceive(reply)
                task.didReceive(page ? Self.dressed(data, style: self.style) : data)
                task.didFinish()
            case .failure(let error):
                task.didFailWithError(error)
            }
        }
    }

    func webView(_ webView: WKWebView, stop task: any WKURLSchemeTask) {
        running.removeValue(forKey: ObjectIdentifier(task))?.cancel()
    }
}

// MARK: - Comics and PDFs

/// Reads a comic or a PDF a page at a time: swipe to turn. The NAS draws a PDF's pages as
/// pictures, as wide as this screen shows them.
struct PageReader: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.displayScale) private var scale
    var file: LibFile
    @State private var count: Loaded<Int> = .waiting
    @State private var page = 0
    @State private var opened = false
    /// The page the NAS hasn't been told yet, the wait before telling it, and the telling.
    @State private var unsaid: (page: Int, count: Int)?
    @State private var later: Task<Void, Never>?
    @State private var telling: Task<Void, Never>?
    @State private var leaving = false
    /// Manga reads the other way. Kept for the next comic, as the web reader keeps it.
    @AppStorage("reader.rtl") private var rightToLeft = false

    private var isPDF: Bool { file.type == "pdf" }

    var body: some View {
        NavigationStack {
            LoadedView(state: count, retry: load, onItsOwn: true) { count in
                GeometryReader { box in
                    TabView(selection: $page) {
                        ForEach(0..<count, id: \.self) { n in
                            RemoteImage(url: address(of: n, width: box.size.width), fill: false) { ProgressView().tint(.white) }
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                                .accessibilityLabel("Page \(n + 1)")
                                .tag(n)
                        }
                    }
                    .tabViewStyle(.page(indexDisplayMode: .never))
                    .environment(\.layoutDirection, rightToLeft && !isPDF ? .rightToLeft : .leftToRight)
                }
                .background(.black)
                .navigationTitle("Page \(page + 1) of \(count)")
                .onChange(of: page) { _, now in say(now, of: count) }
                .toolbar {
                    if !isPDF {
                        ToolbarItem(placement: .primaryAction) {
                            Menu {
                                Picker("Pages turn", selection: $rightToLeft) {
                                    Text("Left to right").tag(false)
                                    Text("Right to left").tag(true)
                                }
                            } label: {
                                Label("Which way the pages turn", systemImage: "arrow.left.arrow.right")
                            }
                        }
                    }
                }
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Done", action: leave).disabled(leaving) }
            }
        }
        // The pages lie on black whatever the app's look is, so the bar over them is the dark one:
        // in a light app its title was dark on black, and its buttons pale glass with dark words.
        .preferredColorScheme(.dark)
        .task { await load() }
    }

    private func address(of page: Int, width: CGFloat) -> URL? {
        guard let client = session.client else { return nil }
        guard isPDF else { return client.comicPageURL(file.id, page: page) }
        return client.pdfPageURL(file.id, page: page, width: Int((min(max(width, 200), 1200) * scale).rounded()))
    }

    private func load() async {
        await session.load($count) { c in
            let pages: Int
            if isPDF { pages = try await c.pdfPages(file.id).pages.count } else { pages = try await c.comic(file.id).pages }
            guard pages > 0 else { throw APIError.server(status: 400, message: "There are no pages in that book.") }
            // Before the pages show, so they open on the right one
            if !opened { page = Reading.page(place: file.place, position: file.position, done: file.done, of: pages) }
            return pages
        }
        if !opened, let pages = count.value {
            opened = true
            say(page, of: pages)
        }
    }

    /// The NAS hears of each page shown, as from the web reader, once a flick through has come to rest.
    private func say(_ page: Int, of count: Int) {
        unsaid = (page, count)
        later?.cancel()
        later = Task {
            try? await Task.sleep(for: .milliseconds(400))
            guard !Task.isCancelled else { return }
            await tell()
        }
    }

    /// One at a time and in order, so the page said last is the page kept. Each is given two
    /// seconds: a NAS that has gone quiet doesn't hold a book open.
    private func tell() async {
        await telling?.value
        guard let place = unsaid, let client = session.client else { return }
        unsaid = nil
        let id = file.id
        let work = Task {
            _ = try? await Session.within(2) {
                try await client.reading(id, position: Reading.share(page: place.page, of: place.count), place: String(place.page))
            }
        }
        telling = work
        await work.value
    }

    /// The last page goes to the NAS before the book closes, so the page behind it says the same.
    private func leave() {
        guard !leaving else { return }
        leaving = true
        later?.cancel()
        Task {
            await tell()
            dismiss()
        }
    }
}
