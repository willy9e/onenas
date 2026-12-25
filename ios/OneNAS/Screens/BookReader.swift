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

    /// How large a comic's or a PDF's page is shown: whole, unless that leaves more than half the
    /// room's width empty, as it does with the iPhone on its side, where the words would be too
    /// small to read. Then it's as wide as the room, and scrolled down.
    nonisolated static func fitted(_ page: CGSize, in room: CGSize) -> CGSize {
        guard page.width > 0, page.height > 0, room.width > 0, room.height > 0 else { return room }
        let across = room.width / page.width
        let whole = min(across, room.height / page.height)
        let scale = page.width * whole < room.width / 2 ? across : whole
        return CGSize(width: page.width * scale, height: page.height * scale)
    }
}

/// Sees that the NAS hears how far a book has been read: once the page has held still for a moment,
/// one place at a time and in order, so the place said last is the one that's kept. One that
/// couldn't be sent is still owed: it goes with the next, or as the book closes.
@MainActor
final class Bookmark {
    /// How far through the book, 0 to 1, and the place in the reader's own words.
    struct Place: Equatable, Sendable {
        var share: Double
        var words: String
    }

    /// Where the reader is now.
    private var here: Place?
    /// The place the NAS has, or is being told.
    private var told: Place?
    private let pause: Double
    private let send: @MainActor (Place) async throws -> Void
    /// The wait before telling it, and the telling.
    private var later: Task<Void, Never>?
    private var telling: Task<Void, Never>?

    init(pause: Double, send: @escaping @MainActor (Place) async throws -> Void) {
        self.pause = pause
        self.send = send
    }

    convenience init(book id: Int, on client: OneNASClient, pause: Double, heard: @escaping @MainActor (Error) -> Void) {
        self.init(pause: pause) { place in
            do {
                try await client.reading(id, position: place.share, place: place.words)
            } catch {
                heard(error)
                throw error
            }
        }
    }

    private var isKept: Bool { telling == nil && here == told }

    /// The reader is here now.
    func mark(_ place: Place) {
        guard place != here else { return }
        here = place
        later?.cancel()
        later = Task { [weak self, pause] in
            try? await Task.sleep(for: .seconds(pause))
            if !Task.isCancelled { await self?.tell() }
        }
    }

    private func tell() async {
        while let telling { await telling.value }
        // Scrolled on and straight back, say: the NAS has this one already
        guard let place = here, place != told else { return }
        told = place
        let work = Task {
            do { try await send(place) } catch { told = nil }
            telling = nil
        }
        telling = work
        await work.value
    }

    /// The book is being closed: what the NAS hasn't heard goes to it now, and once more if that
    /// fails. It's waited for, so that the page behind the book says the same, but not for long: a
    /// NAS that has gone quiet doesn't hold a book open. What's on its way by then still goes.
    /// Gives back where the book was left, and whether the NAS has that.
    func close(waiting seconds: Double = 3) async -> (place: Place, kept: Bool)? {
        later?.cancel()
        let (ended, end) = AsyncStream.makeStream(of: Void.self)
        Task {
            await tell()
            if !isKept { await tell() }
            end.finish()
        }
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            end.finish()
        }
        for await _ in ended {}
        return here.map { ($0, isKept) }
    }
}

private extension Session {
    /// What a request says of the sign-in and of the NAS by failing, for those made out of sight of
    /// any screen's own loading.
    func heard(_ error: Error, from client: OneNASClient) {
        guard self.client === client else { return }
        if case APIError.notSignedIn = error { ended() }
        if case APIError.unreachable = error { wentQuiet() }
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
    /// Told, as the book closes, where it was left and whether the NAS has that.
    var onLeave: (Bookmark.Place, Bool) -> Void = { _, _ in }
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
        @Bindable var pages = pages
        return WebPage(web: pages.web)
            .opacity(pages.settled && pages.problem == nil ? 1 : 0)
            .accessibilityHidden(!pages.settled || pages.problem != nil)          // the chapter before is still in there
            .background(Color(hex: look.paper).ignoresSafeArea())
            .overlay {
                if let problem = pages.problem {
                    VStack(spacing: 12) {
                        Text(problem).font(.subheadline).foregroundStyle(Color(hex: look.ink)).multilineTextAlignment(.center)
                        Button("Try again", action: pages.retry).buttonStyle(.quiet)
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
                        .disabled(!pages.turns(-1))
                    Spacer()
                    if pages.aside {
                        Button("Back to the text", action: pages.comeBack).disabled(!pages.settled)
                    } else {
                        Text("\(Int((pages.share * 100).rounded()))%")
                            .font(.footnote.monospacedDigit())
                            .foregroundStyle(Theme.muted)
                            .accessibilityLabel("\(Int((pages.share * 100).rounded())) percent read")
                    }
                    Spacer()
                    Button { pages.turn(1) } label: { Label("Next", systemImage: "chevron.right") }
                        .disabled(!pages.turns(1))
                }
            }
            .onChange(of: look.style(size: size)) { _, style in pages.dress(style, paper: look.paper) }
            .sheet(isPresented: $contents) {
                BookContents(marks: book.toc, chapter: pages.chapter) { pages.open($0) }
                    .preferredColorScheme(chrome)
            }
            .problem($pages.missed)
    }

    private func load() async {
        await session.load($book) { c in
            let book = try await c.epub(file.id)
            guard !book.chapters.isEmpty else { throw APIError.server(status: 400, message: "There's nothing to read in that book.") }
            return book
        }
        if pages == nil, let book = book.value, let client = session.client {
            let heard: @MainActor (Error) -> Void = { [session] in session.heard($0, from: client) }
            pages = EpubPages(book: book, file: file, fetcher: BookFetcher(client: client, book: file.id, heard: heard),
                              bookmark: Bookmark(book: file.id, on: client, pause: 1.5, heard: heard),
                              style: look.style(size: size), paper: look.paper)
        }
    }

    /// The place goes to the NAS before the book closes, so the page behind it says the same.
    private func leave() {
        guard !leaving else { return }
        leaving = true
        Task {
            if let left = await pages?.leave() { onLeave(left.place, left.kept) }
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
    private let bookmark: Bookmark
    /// The chapters' paths as the web view reports them, to tell which one a link in the book went to.
    private let paths: [String]

    private(set) var chapter: Int
    /// How far through the whole book, 0 to 1.
    private(set) var share = 0.0
    /// The chapter is laid out and at its place. Until then it's kept out of sight.
    private(set) var settled = false
    private(set) var problem: String?
    /// The chapter was asked for and isn't to be had: the NAS said no, or sent what can't be shown.
    /// It would be the same again, so the pages turn past it. One that couldn't be asked for is
    /// waited for instead: nobody is moved on through a book while the NAS is away.
    private(set) var refused = false
    /// What to say of a link in the book that led nowhere. The page it's on is still there.
    var missed: String?

    /// A link went to a page of the book that isn't one of its chapters, such as a note: there's no
    /// saying where in the book that is, so the place stays the one it was followed from.
    private(set) var aside = false

    /// The load whose page shows, or will.
    @ObservationIgnored private var loading: WKNavigation?
    /// How far down the chapter to come to rest once it's laid out. Below nought, wherever the
    /// link that was followed points.
    @ObservationIgnored private var landing: Double
    /// How far down the chapter the reader was last seen.
    @ObservationIgnored private var held = 0.0
    /// How many times in a row iOS took the page before it had shown.
    @ObservationIgnored private var taken = 0
    @ObservationIgnored private var settling: Task<Void, Never>?

    init(book: EpubBook, file: LibFile, fetcher: BookFetcher, bookmark: Bookmark, style: String, paper: UInt32) {
        self.book = book
        self.bookmark = bookmark
        paths = book.chapters.map { $0.removingPercentEncoding ?? $0 }
        let spot = Reading.spot(file.done ? "" : file.place ?? "", chapters: book.chapters.count)
        chapter = spot.chapter
        landing = spot.part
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
        refused = false
        aside = false
        loading = web.load(URLRequest(url: url))
    }

    /// Asks again for a chapter that couldn't be had, to open where it would have.
    func retry() { open(chapter, at: resting) }

    /// From a note, back to the line whose link was followed.
    func comeBack() { open(chapter, at: held) }

    /// Whether the pages turn that way now: once the chapter shows, or past one the NAS won't give.
    func turns(_ way: Int) -> Bool {
        problem == nil ? settled : refused && book.chapters.indices.contains(chapter + way)
    }

    /// A screen on, or back: at the foot of a chapter the next one opens, at its head the one before.
    func turn(_ way: Int) {
        guard turns(way) else { return }
        if problem != nil { return open(chapter + way, at: way > 0 ? 0 : 0.9999) }
        let scroll = web.scrollView
        let tall = scroll.contentSize.height, seen = scroll.bounds.height, top = scroll.contentOffset.y
        let step = max(40, seen - 60)
        if way > 0 {
            if top + seen >= tall - 4 {
                if aside { comeBack() } else if chapter < book.chapters.count - 1 { open(chapter + 1) } else { mark() }
            } else {
                scroll.setContentOffset(CGPoint(x: 0, y: min(top + step, max(0, tall - seen))), animated: true)
            }
        } else if top < 4 {
            if aside { comeBack() } else if chapter > 0 { open(chapter - 1, at: 0.9999) }
        } else {
            scroll.setContentOffset(CGPoint(x: 0, y: max(0, top - step)), animated: true)
        }
    }

    /// New colors or a new size of letters: the chapter is fetched again in them, and comes back
    /// to the line it was at.
    func dress(_ style: String, paper: UInt32) {
        fetcher.style = style
        paint(paper)
        open(chapter, at: resting)
    }

    /// The book is being closed: the NAS is told where, now, and that is waited for (not for long).
    func leave() async -> (place: Bookmark.Place, kept: Bool)? {
        mark()
        settling?.cancel()
        web.scrollView.delegate = nil           // a page that's still gliding was left here, not where it stops
        return await bookmark.close()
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

    /// Where the chapter opens when it has to be fetched again: where the reader is in it, or where
    /// one that isn't here yet was going.
    private var resting: Double { aside || settled && problem == nil ? held : max(0, landing) }

    /// Works out where the reader is, and sees that the NAS hears of it once the page holds still.
    private func mark() {
        guard settled, problem == nil, !aside else { return }
        held = part
        share = Reading.share(sizes: book.sizes, chapter: chapter, part: held, atEnd: atEnd)
        bookmark.mark(.init(share: share, words: Reading.words(chapter: chapter, part: held)))
    }

    /// Brings a chapter that's in to its place, and shows it once it's there. The page is asked to
    /// go there itself, as the web reader does it: it knows how long it is. The web view hears of a
    /// new page's length and place a moment later and goes by the page before's until then, so a
    /// chapter put in its place from out here came up at another one, and that was then kept.
    private func settle() {
        settling?.cancel()
        settling = Task { [weak self] in
            var agreed = 0, tries = 0
            while agreed < 2 {
                guard let self, !Task.isCancelled else { return }
                let go = self.landing < 0 ? "" : "scrollTo(0, \(self.landing) * all.scrollHeight); "
                let ask = "{ const all = document.scrollingElement || document.documentElement; \(go)[all.scrollHeight, scrollY] }"
                let page = try? await self.web.evaluateJavaScript(ask, contentWorld: .defaultClient) as? [Double]
                guard !Task.isCancelled else { return }
                let scroll = self.web.scrollView
                let tall = scroll.contentSize.height, top = scroll.contentOffset.y, scale = scroll.zoomScale
                let same = page.map { $0.count == 2 && abs($0[0] * scale - tall) < 2 && abs($0[1] * scale - top) < 2 } ?? false
                agreed = same && tall > 0 ? agreed + 1 : 0
                tries += 1
                // The two never quite agree: by now the web view has the new length, so it goes by that
                if tries > 40, tall > 0 {
                    if self.landing >= 0 { scroll.contentOffset.y = min(self.landing * tall, max(0, tall - scroll.bounds.height)) }
                    break
                }
                try? await Task.sleep(for: .milliseconds(20))
            }
            guard let self, !Task.isCancelled else { return }
            self.landing = -1
            self.taken = 0
            self.settled = true
            self.mark()
        }
    }

    private func failed(_ navigation: WKNavigation?, _ error: Error) {
        let e = error as NSError
        // One load taking another's place isn't a failure
        if e.domain == NSURLErrorDomain, e.code == NSURLErrorCancelled { return }
        guard navigation === loading else {
            // Nor is a link this reader doesn't follow
            if e.domain != "WebKitErrorDomain" || e.code != 102 { missed = "That part of the book couldn't be opened." }
            return
        }
        stop(refused: e.domain != NSURLErrorDomain || e.code != BookFetcher.unanswered.errorCode)
    }

    private func stop(refused: Bool) {
        settling?.cancel()
        self.refused = refused
        problem = "This part of the book couldn't be opened."
        settled = true
    }

    // MARK: The web view's news

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        // The book's own pieces and nothing else: no page of the wide world opens in here
        action.request.url?.scheme == BookFetcher.scheme ? .allow : .cancel
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        guard navigation !== loading else { return }
        // A link inside the book: where it went is where the reader is now
        settling?.cancel()
        loading = navigation
        landing = -1
        settled = false
        let n = webView.url.flatMap { paths.firstIndex(of: $0.path(percentEncoded: false)) }
        aside = n == nil
        if let n { chapter = n }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { settle() }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(navigation, error) }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed(navigation, error) }

    /// iOS takes a page's memory when it needs it, and the page with it: it's opened again where it
    /// was. One that keeps going before it has even shown is more than this iPhone can hold, and
    /// isn't tried for ever.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard problem == nil else { return }
        taken += 1
        if taken > 3 { stop(refused: true) } else { open(chapter, at: resting) }
    }

    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        // In a moment and not at once: a page that iOS has taken goes back to its head just before
        // the news of it, and that isn't a place anybody read to
        Task { mark() }
    }
}

/// Fetches a book's pieces for the web view. The web view asks for them under a name of its own
/// and each is fetched from the NAS with this iPhone's sign-in: the page never holds the sign-in,
/// and can ask for nothing but this book.
@MainActor
final class BookFetcher: NSObject, WKURLSchemeHandler {
    nonisolated static let scheme = "onenas-book"
    /// Nothing from anywhere but the book, and nothing that runs.
    private nonisolated static let policy = "default-src 'none'; img-src \(scheme): data:; style-src \(scheme): 'unsafe-inline'; font-src \(scheme): data:; media-src \(scheme):"

    /// What the web view is told when the NAS says no, and when it says nothing. Of an error it
    /// passes on this much and no more.
    private nonisolated static let refused = URLError(.badServerResponse)
    nonisolated static let unanswered = URLError(.cannotConnectToHost)

    private let client: OneNASClient
    private let prefix: String
    private let heard: @MainActor (Error) -> Void
    /// Set into each chapter's head: the page's color, its ink and the size of its letters.
    var style = ""
    /// What's being fetched. Once the web view calls a fetch off, it may not be told another word.
    private var running: [ObjectIdentifier: Task<Void, Never>] = [:]

    /// `heard` is told of each request that failed.
    init(client: OneNASClient, book id: Int, heard: @escaping @MainActor (Error) -> Void) {
        self.client = client
        self.heard = heard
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
            do {
                let (data, http) = try await self.client.send(self.client.authorized(source))
                // A refusal has to fail here: under a name of its own the web view passes a reply on
                // without its status, and what the NAS said would be shown as a page of the book
                try OneNASClient.check(http, data)
                answer = .success((data, http))
            } catch {
                answer = .failure(error)
            }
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
                self.heard(error)
                if case APIError.unreachable = error { task.didFailWithError(Self.unanswered) } else { task.didFailWithError(Self.refused) }
            }
        }
    }

    func webView(_ webView: WKWebView, stop task: any WKURLSchemeTask) {
        running.removeValue(forKey: ObjectIdentifier(task))?.cancel()
    }
}

// MARK: - Comics and PDFs

/// Reads a comic or a PDF a page at a time: swipe to turn, pinch or tap twice for a closer look.
/// The NAS draws a PDF's pages as pictures, as wide as they're shown.
struct PageReader: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var file: LibFile
    /// Told, as the book closes, where it was left and whether the NAS has that.
    var onLeave: (Bookmark.Place, Bool) -> Void = { _, _ in }
    /// The pages, each with its size where the NAS gives one: it does for a PDF.
    @State private var sizes: Loaded<[CGSize?]> = .waiting
    @State private var page = 0
    @State private var bookmark: Bookmark?
    @State private var leaving = false
    /// Manga reads the other way. Kept for the next comic, as the web reader keeps it.
    @AppStorage("reader.rtl") private var rightToLeft = false

    private var isPDF: Bool { file.type == "pdf" }

    var body: some View {
        NavigationStack {
            LoadedView(state: sizes, retry: load, onItsOwn: true) { sizes in
                Leaves(sizes: sizes, rightToLeft: rightToLeft && !isPDF, page: $page, picture: picture)
                    .ignoresSafeArea(.container, edges: .bottom)        // a page that's zoomed into goes on under the home bar
                    .background(.black)
                    .navigationTitle("Page \(page + 1) of \(sizes.count)")
                    .onChange(of: page) { _, now in say(now, of: sizes.count) }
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

    /// A page's picture. A PDF's is drawn `dots` across, in line with the thumbnails the NAS draws
    /// from PDFs: it may not be able to do two at once (`Pictures.image`).
    private func picture(_ page: Int, _ dots: Int) async -> UIImage? {
        guard let client = session.client else { return nil }
        let url = isPDF ? client.pdfPageURL(file.id, page: page, width: dots) : client.comicPageURL(file.id, page: page)
        return await Pictures.shared.image(url, from: client, oneAtATime: isPDF)
    }

    private func load() async {
        await session.load($sizes) { c in
            let sizes = try await isPDF ? c.pdfPages(file.id).sizes : Array(repeating: nil, count: c.comic(file.id).pages)
            guard !sizes.isEmpty else { throw APIError.server(status: 400, message: "There are no pages in that book.") }
            // Before the pages show, so they open on the right one
            if bookmark == nil { page = Reading.page(place: file.place, position: file.position, done: file.done, of: sizes.count) }
            return sizes
        }
        if bookmark == nil, let sizes = sizes.value, let client = session.client {
            // The NAS hears of each page shown, as from the web reader, once a flick through has come to rest
            bookmark = Bookmark(book: file.id, on: client, pause: 0.4) { [session] in session.heard($0, from: client) }
            say(page, of: sizes.count)
        }
    }

    private func say(_ page: Int, of count: Int) {
        bookmark?.mark(.init(share: Reading.share(page: page, of: count), words: String(page)))
    }

    /// The last page goes to the NAS before the book closes, so the page behind it says the same.
    private func leave() {
        guard !leaving else { return }
        leaving = true
        Task {
            if let left = await bookmark?.close() { onLeave(left.place, left.kept) }
            dismiss()
        }
    }
}

/// The pages side by side, turned with a finger.
private struct Leaves: UIViewControllerRepresentable {
    var sizes: [CGSize?]
    var rightToLeft: Bool
    @Binding var page: Int
    var picture: Leaf.Picture

    func makeUIViewController(context: Context) -> Turner {
        Turner(sizes, at: page, rightToLeft: rightToLeft, picture: picture) { page = $0 }
    }

    func updateUIViewController(_ turner: Turner, context: Context) { turner.rightToLeft = rightToLeft }
}

/// UIKit's own page turner. It stays on its page when the iPhone is turned, and holds the page that
/// shows and the one on each side of it, no more: a page can take 20 MB once it's unpacked.
private final class Turner: UIPageViewController, UIPageViewControllerDataSource, UIPageViewControllerDelegate {
    var rightToLeft: Bool {
        didSet {
            guard rightToLeft != oldValue else { return }
            // Given its source again it lets go of the pages it has at hand, which are on the wrong sides now
            dataSource = nil
            dataSource = self
        }
    }
    private let sizes: [CGSize?]
    private let picture: Leaf.Picture
    private let turned: (Int) -> Void
    private var page: Int
    /// The page that shows and the ones beside it.
    private var near: [Int: Leaf] = [:]

    init(_ sizes: [CGSize?], at page: Int, rightToLeft: Bool, picture: @escaping Leaf.Picture, turned: @escaping (Int) -> Void) {
        self.sizes = sizes
        self.page = page
        self.rightToLeft = rightToLeft
        self.picture = picture
        self.turned = turned
        super.init(transitionStyle: .scroll, navigationOrientation: .horizontal, options: [.interPageSpacing: 16])
        dataSource = self
        delegate = self
        setViewControllers([leaf(page)], direction: .forward, animated: false)
    }

    required init?(coder: NSCoder) { nil }

    override func viewDidLoad() {
        super.viewDidLoad()
        // Which side the next page is on goes by the book, whatever language the iPhone is in
        view.semanticContentAttribute = .forceLeftToRight
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        prepare()
    }

    /// Has the page that shows fetch its picture, then the next one and the one before, so that
    /// those are there by the time they're turned to. UIKit asks for them only as a turn begins.
    private func prepare() {
        near = near.filter { abs($0.key - page) < 2 }
        for n in [page, page + 1, page - 1] where sizes.indices.contains(n) { leaf(n).lay(in: view.bounds.size) }
    }

    private func leaf(_ n: Int) -> Leaf {
        if let leaf = near[n] { return leaf }
        let leaf = Leaf(n, size: sizes[n], picture: picture)
        near[n] = leaf
        return leaf
    }

    private func beside(_ leaf: UIViewController, _ way: Int) -> UIViewController? {
        guard let leaf = leaf as? Leaf else { return nil }
        let n = leaf.number + (rightToLeft ? -way : way)
        return sizes.indices.contains(n) ? self.leaf(n) : nil
    }

    func pageViewController(_ pager: UIPageViewController, viewControllerBefore leaf: UIViewController) -> UIViewController? { beside(leaf, -1) }

    func pageViewController(_ pager: UIPageViewController, viewControllerAfter leaf: UIViewController) -> UIViewController? { beside(leaf, 1) }

    func pageViewController(_ pager: UIPageViewController, didFinishAnimating finished: Bool,
                            previousViewControllers: [UIViewController], transitionCompleted completed: Bool) {
        // A turn that was let go of half way comes to rest on the page it began on
        guard let leaf = viewControllers?.first as? Leaf, leaf.number != page else { return }
        page = leaf.number
        near[page] = leaf
        turned(page)
        prepare()
    }
}

/// One page of a comic or a PDF: whole, or as wide as the screen with the iPhone on its side. It can
/// be pinched, tapped twice and moved about, and is back as it was once it's turned away from.
private final class Leaf: UIViewController, UIScrollViewDelegate {
    /// The picture of a page, so many dots across; nil when it can't be had.
    typealias Picture = @MainActor (_ page: Int, _ dots: Int) async -> UIImage?

    let number: Int
    /// The page's size, for one the NAS draws as wide as it's asked to. Nil for a picture that is
    /// what it is: how large that's shown is known once it's here.
    private let size: CGSize?
    private let picture: Picture
    private let scroll = UIScrollView()
    private let sheet = UIImageView()
    /// The room the page was last laid out in.
    private var room = CGSize.zero
    /// How many dots across the picture that's here, or on its way, was asked for.
    private var asked = 0
    private var fetching: Task<Void, Never>?

    init(_ number: Int, size: CGSize?, picture: @escaping Picture) {
        self.number = number
        self.size = size
        self.picture = picture
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { nil }

    deinit { fetching?.cancel() }

    override func viewDidLoad() {
        super.viewDidLoad()
        scroll.delegate = self
        scroll.maximumZoomScale = 5
        scroll.contentInsetAdjustmentBehavior = .never
        scroll.showsHorizontalScrollIndicator = false
        scroll.indicatorStyle = .white
        view.addSubview(scroll)
        sheet.contentMode = .scaleAspectFit
        sheet.isAccessibilityElement = true
        sheet.accessibilityLabel = "Page \(number + 1)"
        sheet.accessibilityTraits = .image
        scroll.addSubview(sheet)
        let twice = UITapGestureRecognizer(target: self, action: #selector(tappedTwice))
        twice.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(twice)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        lay(in: view.bounds.size)
        center()
    }

    /// The home bar's room can come or go with the page as big as it was: a page laid out before it's
    /// turned to has none yet.
    override func viewSafeAreaInsetsDidChange() {
        super.viewSafeAreaInsetsDidChange()
        view.setNeedsLayout()
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        // It couldn't be had while the page beside it was read: asked again now that it's wanted
        if room != .zero { ask() }
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        fit()
    }

    /// Lays the page out in a room, which it may only come into later, and sees to its picture.
    func lay(in room: CGSize) {
        guard room != self.room, room.width > 0, room.height > 0 else { return }
        loadViewIfNeeded()
        self.room = room
        fit()
        ask()
    }

    /// The page as it opens: not zoomed, and at its top.
    private func fit() {
        scroll.zoomScale = 1
        scroll.frame = CGRect(origin: .zero, size: room)
        sheet.frame = CGRect(origin: .zero, size: Reading.fitted(size ?? sheet.image?.size ?? room, in: room))
        scroll.contentSize = sheet.frame.size
        center()
        scroll.contentOffset = CGPoint(x: -scroll.contentInset.left, y: -scroll.contentInset.top)
    }

    /// A page smaller than the room lies in the middle of it. The foot of a larger one can be moved
    /// clear of the home bar.
    private func center() {
        let side = max(0, (room.width - scroll.contentSize.width) / 2), above = (room.height - scroll.contentSize.height) / 2
        scroll.contentInset = UIEdgeInsets(top: max(0, above), left: side, bottom: above < 0 ? view.safeAreaInsets.bottom : above, right: side)
    }

    /// Asks for the picture as wide as it's shown, and again when it's shown a good deal wider:
    /// zoomed into, or with the iPhone on its side. The one that's here stays until then.
    private func ask() {
        guard sheet.image == nil || size != nil else { return }
        let dots = Int(min(2000, sheet.frame.width * traitCollection.displayScale))         // the most the NAS draws
        guard Double(dots) > Double(asked) * 1.2 else { return }
        asked = dots
        if sheet.image == nil { contentUnavailableConfiguration = UIHostingConfiguration { ProgressView().tint(.white) } }
        fetching?.cancel()
        fetching = Task { [weak self, picture, number] in
            let got = await picture(number, dots)
            guard let self, !Task.isCancelled else { return }
            show(got)
        }
    }

    private func show(_ got: UIImage?) {
        if let got {
            let first = sheet.image == nil
            sheet.image = got
            contentUnavailableConfiguration = nil
            if first { fit() }
        } else {
            asked = 0
            guard sheet.image == nil else { return }
            contentUnavailableConfiguration = UIHostingConfiguration {
                VStack(spacing: 12) {
                    Text("This page couldn't be loaded").font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.center)
                    Button("Try again") { [weak self] in self?.ask() }.buttonStyle(.quiet)
                }
            }
        }
    }

    @objc private func tappedTwice(_ tap: UITapGestureRecognizer) {
        guard sheet.image != nil else { return }
        if scroll.zoomScale > 1.01 { return scroll.setZoomScale(1, animated: true) }
        // The spot that was tapped comes to the middle, as near as the page's edges let it
        let at = tap.location(in: sheet), seen = CGSize(width: room.width / 2.5, height: room.height / 2.5)
        scroll.zoom(to: CGRect(x: at.x - seen.width / 2, y: at.y - seen.height / 2, width: seen.width, height: seen.height), animated: true)
    }

    func viewForZooming(in scrollView: UIScrollView) -> UIView? { sheet.image == nil ? nil : sheet }

    func scrollViewDidZoom(_ scrollView: UIScrollView) { center() }

    func scrollViewDidEndZooming(_ scrollView: UIScrollView, with view: UIView?, atScale scale: CGFloat) { ask() }
}
