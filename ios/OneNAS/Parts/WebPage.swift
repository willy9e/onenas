import SwiftUI
import WebKit

// A page of the web app, shown inside this one. Some of OneNAS is only ever a web page: an add-on
// brings its own, written in JavaScript, and a few of the owner's settings are rare and long. They
// open here signed in already, in the app's colors, with the app's own bars around them.
//
// The web view holds this account's session, so it's kept on a short lead:
//   - it has a store of its own that is never written to disk and goes when the page does;
//   - the session is put in that store for the NAS's own host, out of reach of any script;
//   - only the NAS's own address loads in it. Everything else goes to the browser, or nowhere;
//   - nothing is handed to the page but how it should look, and nothing it says is run.

/// One page of the NAS's own web app, by what follows "#/" in its address:
/// `WebPageView(route: "settings/cloud", title: "Cloud drives")`. It works on any of the app's stacks.
struct WebPageView: View {
    @Environment(Session.self) private var session
    var route: String
    var title: String
    @State private var page = WebPages.Shown()
    /// How large the iPhone's text is set, in percent: the web app's words are drawn that much larger.
    @ScaledMetric(relativeTo: .body) private var letters = 100.0

    var body: some View {
        let look = WebPages.Look(mode: Theme.shared.mode, pick: Theme.shared.pick, letters: Int(letters.rounded()),
                                 tames: session.config?.isAtLeast("0.23.18") == false)
        WebPages.Host(web: page.web, page: page)
            // The web view makes room for the keyboard itself; made twice, the page would jump
            .ignoresSafeArea(.keyboard)
            .opacity(page.stage == .shown ? 1 : 0)
            .accessibilityHidden(page.stage != .shown)
            .overlay {
                if case .failed(let words) = page.stage {
                    LoadedView(state: Loaded<Bool>.failed(words), retry: page.again, showsWayOut: false) { _ in EmptyView() }
                }
            }
            .overlay(alignment: .top) { WebPages.ProgressLine(share: page.progress) }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                VStack(spacing: 0) {
                    if !page.unsaved.isEmpty {
                        WebPages.UnsavedFiles(files: page.unsaved, save: page.save, look: page.lookAtUnsaved, drop: page.dropUnsaved)
                    }
                    if let file = page.coming { WebPages.ComingFile(file: file, stop: page.stopFile) }
                }
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        if page.canGoBack {
                            Button("Back a page", systemImage: "chevron.backward", action: page.back)
                        }
                        Button("Reload", systemImage: "arrow.clockwise", action: page.reload)
                            .accessibilityIdentifier("webPageReload")
                        Button("Print", systemImage: "printer", action: page.printOut)
                            .disabled(page.stage != .shown)
                        Divider()
                        Button("Open in browser", systemImage: "safari", action: page.openInBrowser)
                            .accessibilityIdentifier("webPageBrowser")
                    } label: {
                        Label("More", systemImage: "ellipsis.circle")
                    }
                    .accessibilityIdentifier("webPageMenu")
                }
            }
            .quickLookPreview($page.file)
            .problem($page.problem)
            .onAppear {
                page.open(route, title: title, in: session, look: look)
                page.isOnScreen = true
            }
            .onDisappear { page.isOnScreen = false }
            .onChange(of: look) { _, now in page.dress(now) }
            // The same NAS at another address (home Wi-Fi, then Tailscale) is another place to the
            // web view: the page is opened there afresh, with a store of its own
            .onChange(of: session.client?.base) { page.open(route, title: title, in: session, look: look) }
            .onChange(of: route) { page.open(route, title: title, in: session, look: look) }
            .onChange(of: session.phase) { _, now in if now != .signedIn { page.close() } }
    }
}

// MARK: - The rules

extension WebPages {
    /// What becomes of an address the page wants to go to.
    enum Way: Equatable, Sendable {
        /// OneNAS's own page: it opens in this view.
        case here
        /// One of the NAS's files: it's fetched, and shown as a file.
        case file
        /// OneNAS wants a sign-in: the session in the web view has ended.
        case signIn
        /// Another site, a phone number, an email address: the iPhone opens it, never this view.
        case outside
        /// The page asks to be printed (see `printing`).
        case printer
        /// Nothing this view follows.
        case nowhere
    }

    /// Where an address leads. `inFrame` is for a frame inside the page, which may show the NAS's
    /// own things (a PDF in a preview) and nothing else.
    nonisolated static func way(to url: URL, on base: URL, inFrame: Bool = false) -> Way {
        switch url.scheme?.lowercased() {
        case "http", "https":
            guard isSameOrigin(url, base) else { return inFrame ? .nowhere : .outside }
            let path = url.path(percentEncoded: false)
            if path == "/login" { return .signIn }
            // Somebody's file is never opened as a page of OneNAS's, where it could act as one
            let isFile = path.hasPrefix("/api/file/") || path.hasSuffix("/file") || path.contains("/file/")
            return isFile && !inFrame ? .file : .here
        case "blob":
            // A file the page put together itself: "blob:http://192.168.1.10:8484/…"
            guard let made = URL(string: String(url.absoluteString.dropFirst("blob:".count))), isSameOrigin(made, base) else { return .nowhere }
            return inFrame ? .here : .file
        case "about":
            return inFrame ? .here : .nowhere
        case "mailto", "tel", "sms":
            return inFrame ? .nowhere : .outside
        case "onenas-app":
            return inFrame ? .nowhere : .printer
        default:
            return .nowhere
        }
    }

    /// The same scheme, host and port. Another port on the NAS's host is another program's.
    nonisolated static func isSameOrigin(_ a: URL, _ b: URL) -> Bool {
        func port(_ url: URL) -> Int? { url.port ?? ["http": 80, "https": 443][url.scheme?.lowercased() ?? ""] }
        guard let host = a.host()?.lowercased(), !host.isEmpty else { return false }
        return host == b.host()?.lowercased() && a.scheme?.lowercased() == b.scheme?.lowercased() && port(a) == port(b)
    }

    /// Whether a file the page hands over is one to keep, which a browser would put among its
    /// downloads, and not one to look at. Its link says so (`asked`), or its address does.
    nonisolated static func isToKeep(_ url: URL?, asked: Bool) -> Bool {
        if asked { return true }
        guard let url else { return false }
        // What the page put together itself, and the backup that goes to a new NAS
        if url.scheme?.lowercased() == "blob" || url.path() == "/api/move/file" { return true }
        let parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
        return parts?.queryItems?.contains { $0.name == "download" && ["true", "1"].contains($0.value) } ?? false
    }

    /// Whether the page's question is for a password. The web app has only the browser's plain box to
    /// ask for it in: "Turn on two-step sign-in\n\nType your OneNAS password:".
    nonisolated static func wantsPassword(_ question: String) -> Bool {
        question.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().hasSuffix("password:")
    }

    /// The session as the NAS sets it in a browser (set_cookie in app/onenas/auth.py): for that one
    /// host and no other, out of reach of the page's scripts, not sent along with what another site
    /// asks for, and only over https where that's how the NAS is reached. Nil for anything that
    /// isn't a token the NAS makes, so nothing else can be written into the cookie's line.
    nonisolated static func cookie(token: String, for base: URL) -> HTTPCookie? {
        guard !token.isEmpty, token.utf8.allSatisfy({ byte in
            (UInt8(ascii: "a")...UInt8(ascii: "z")).contains(byte) || (UInt8(ascii: "A")...UInt8(ascii: "Z")).contains(byte)
                || (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(byte) || byte == UInt8(ascii: "-") || byte == UInt8(ascii: "_")
        }) else { return nil }
        let secure = base.scheme?.lowercased() == "https"
        let line = "\(OneNASClient.cookieName)=\(token); Path=/; HttpOnly; SameSite=Strict\(secure ? "; Secure" : "")"
        return HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": line], for: base).first
    }

    /// Whether the web app sent the account away from the page it asked for: it shows Home, or
    /// Browse, to one that doesn't get the page (render() in app/web/src/router.ts).
    nonisolated static func wasSentAway(from route: String, to fragment: String?) -> Bool {
        func first(_ text: String) -> String { String(text.drop { $0 == "/" }.prefix { $0 != "/" && $0 != "?" }) }
        guard let fragment else { return false }
        return ["home", "browse"].contains(first(fragment)) && first(fragment) != first(route)
    }

    /// Whether the web app has drawn its page: it starts as an empty frame, and fills it once the
    /// NAS has told it what's on it, or says in a line at the foot why it can't. A page that isn't
    /// the web app's has nothing to wait for.
    nonisolated static let hasDrawn = "!document.getElementById('view')||!!document.querySelector('#view>*,.toast')"

    /// A page's own Print button (Family & pets has one) does nothing in a web view. This has it ask
    /// to go to an address of no site, which is taken to mean "print this" and goes nowhere. It
    /// tells the page nothing.
    nonisolated static let printing = "window.print=function(){location.href='onenas-app:print'}"

    /// How the web app looks in here: dark or light and the accent as chosen in this app, and its
    /// words as large as the iPhone's text is set.
    struct Look: Equatable, Sendable {
        var mode: Theme.Mode
        var pick: UInt32
        /// In percent.
        var letters: Int
        /// The NAS's web app is from before 0.23.18: it tames every color, also one of the person's own.
        var tames = false

        /// Puts the look where the web app keeps its own (appearance.ts and theme-early.ts: the
        /// browser's storage, and the marks on the page's root), and takes away its menu and its
        /// top bar, which this app's own bars stand in for. Everything in it is written here or is
        /// a number: no word of any page goes into it.
        nonisolated var script: String {
            let name = switch mode {
            case .dark: "dark"
            case .light: "light"
            case .system: "auto"
            }
            let paints = tames ? Theme.Paints(tamed: pick) : Theme.Paints(pick)
            func colors(_ paint: Theme.Paint) -> String {
                "{ fill: \"\(Theme.hex(paint.fill))\", ink: \"\(Theme.hex(paint.ink))\", text: \"\(Theme.hex(paint.text))\" }"
            }
            return """
            (function () {
              if (location.pathname !== "/") return;
              var root = document.documentElement, mode = "\(name)";
              var accent = { light: \(colors(paints.light)), dark: \(colors(paints.dark)) };
              try {
                localStorage.setItem("onenas.mode", mode);
                localStorage.setItem("onenas.accent", "\(Theme.hex(pick))");
                localStorage.setItem("onenas.accentCss", JSON.stringify(\(tames ? "{ light: accent.light.text, dark: accent.dark.text }" : "accent")));
              } catch (e) {}
              if (mode === "auto") mode = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
              root.dataset.mode = mode;
              root.dataset.ink = accent[mode].ink === "\(Theme.hex(Theme.Paint.white))" ? "light" : "dark";
              root.style.setProperty("--accent", accent[mode].text);
              root.style.setProperty("--fill", accent[mode].fill);
              root.style.setProperty("--accent-ink", accent[mode].ink);
              var sheet = document.getElementById("onenas-in-app") || document.createElement("style");
              sheet.id = "onenas-in-app";
              sheet.textContent = `\(styles)`;
              if (!sheet.parentNode) root.appendChild(sheet);
              \(growing)
            })();
            """
        }

        /// Enlarges the page's words as far as the iPhone's text is enlarged: every size in its
        /// stylesheets, once, and what takes its size from around it follows. WebKit's own way
        /// (`-webkit-text-size-adjust`) enlarges a second time whatever has a rule about its letters
        /// that names no size, such as bold words, every button and field, or all of a page whose
        /// letters are spaced. Sizes stay as they are where the iPhone's text is, and where the page
        /// works them out itself (words typed onto a PDF). The rows of buttons don't wrap, so the
        /// words stop growing at 160 percent. What was found is kept beside the page, in a world its
        /// own scripts can't see, for when the size is changed while it's open.
        private nonisolated var growing: String {
            """
            var by = \(min(160, max(100, letters))) / 100, kept = window.onenasSizes;
              if (!kept && by === 1) return;
              if (!kept) {
                kept = window.onenasSizes = { by: by, seen: new Set(), found: [] };
                var gather = function (rules) {
                  for (var rule of rules) {
                    var size = rule.style && rule.style.fontSize;
                    if (size && /^[0-9.]+px$/.test(size)) kept.found.push([rule.style, parseFloat(size), rule.style.getPropertyPriority("font-size")]);
                    if (rule.cssRules) gather(rule.cssRules);
                  }
                };
                kept.grow = function () {
                  for (var each of document.styleSheets) {
                    if (kept.seen.has(each) || each.ownerNode === sheet) continue;
                    try { gather(each.cssRules); kept.seen.add(each); } catch (e) {}
                  }
                  for (var one of kept.found) one[0].setProperty("font-size", one[1] * kept.by + "px", one[2]);
                };
                document.addEventListener("load", function (e) { if (e.target.tagName === "LINK") kept.grow(); }, true);
                document.addEventListener("DOMContentLoaded", kept.grow);
              }
              kept.by = by;
              kept.grow();
            """
        }

        /// This app's own colors under the web app's names for them, so a page is no other shade than the
        /// bars around it, whichever OneNAS the NAS runs. What the web lies its pages on is behind them here.
        private nonisolated static func bases(dark: Bool) -> String {
            let all = Theme.bases
            return [("bg", all.bg), ("canvas", all.bg), ("card", all.card), ("ink", all.ink), ("muted", all.muted), ("line", all.line), ("field", all.field)]
                .map { "--\($0.0):\(Theme.hex(dark ? $0.1.dark : $0.1.light))!important" }.joined(separator: ";")
        }

        /// The web app's own names for its frame, from app/onenas/static/index.html and app.css. What
        /// it leaves room for (its top bar, its tabs) isn't there, so what kept clear of them moves up
        /// or down. Its page is the color of this app's, and its cards lie on it as this app's do. A
        /// field with letters under 16 points makes iOS zoom the page in when it's tapped, and leave
        /// it there. The list of settings pages and the box that finds a setting are the app's own to
        /// show. So are the password and the passkeys on the web's Security page: a password changed
        /// there ends the app's own session, and no passkey can be added in a web view. The document
        /// editor's Back has nothing to go back to in here. The panel for a file waits just outside the
        /// page, where its shadow would show along the edge.
        private nonisolated var styles: String {
            """
            html{-webkit-text-size-adjust:100%}
            html[data-mode="light"]{\(Self.bases(dark: false))}
            html[data-mode="dark"]{\(Self.bases(dark: true))}
            .app>.side,.main>.top,.navfold,#tabbar,#mergetabs,.setnav,.setfind{display:none!important}
            #ws-password,#ws-passkeys,.setjump a[href="#/settings/password"],.setjump a[href="#/settings/passkeys"]{display:none!important}
            .toolbar [onclick="history.back()"]{display:none!important}
            .app,.setwrap{grid-template-columns:minmax(0,1fr)!important}
            .app{padding:0!important}
            .main{margin:0!important;border-radius:0!important;box-shadow:none!important;min-height:100vh!important;background:var(--bg)!important}
            .content{padding:12px 16px 32px!important}
            .tip{margin:10px 16px 0!important}
            .card{border-radius:\(Int(Theme.corner))px!important}
            .setjump a,.whobar{background:var(--card)!important}
            .facets{top:12px!important}
            .fmbar{top:0!important}
            .wsec{scroll-margin-top:12px!important}
            .pv:not(.open){box-shadow:none!important}
            .toast{bottom:24px!important}
            .bulkbar,.askbar{bottom:12px!important}
            input,select,textarea{font-size:max(16px,1em)!important}
            """
        }
    }
}

// MARK: - The web view

extension WebPages {
    /// A page being shown: its web view, how far it has come, and what it hands over. The web view
    /// is made when the page opens and let go of when it closes, with everything it was told.
    @MainActor @Observable
    final class Shown: NSObject {
        enum Stage: Equatable {
            case opening, shown
            case failed(String)
        }

        /// A file on its way here from the page.
        struct Coming: Equatable {
            var name = ""
            /// How far it has come, once the NAS has said how big it is.
            var share: Double?
        }

        private(set) var web: WKWebView?
        private(set) var stage = Stage.opening
        /// How far a load has come, from 0 to 1. Nil when nothing is on its way.
        private(set) var progress: Double?
        private(set) var canGoBack = false
        private(set) var coming: Coming?
        /// The file being looked at, for Quick Look.
        var file: URL?
        /// Files the page had for keeping, until they're saved somewhere or turned down.
        private(set) var unsaved: [URL] = []
        var problem: String?
        /// A file that came while another tab was open is shown when this page is back.
        @ObservationIgnored var isOnScreen = false { didSet { if isOnScreen { showWhatCame() } } }

        @ObservationIgnored private weak var session: Session?
        @ObservationIgnored private var base: URL?
        @ObservationIgnored private var route = ""
        @ObservationIgnored private var title = ""
        @ObservationIgnored private var look = Look(mode: .dark, pick: 0, letters: 100)
        @ObservationIgnored private var watching: [NSKeyValueObservation] = []
        @ObservationIgnored private var loading: Task<Void, Never>?
        @ObservationIgnored private var settling: Task<Void, Never>?
        /// When a page that had been signed out was last signed in again.
        @ObservationIgnored private var signedInAgain = Date.distantPast
        /// When iOS last took the page away, or it broke down.
        @ObservationIgnored private var lost = Date.distantPast
        /// The question the page is waiting on, and the way to answer it.
        @ObservationIgnored private var asking: (alert: UIAlertController, answer: CheckedContinuation<String?, Never>)?
        @ObservationIgnored private var download: WKDownload?
        @ObservationIgnored private var downloading: NSKeyValueObservation?
        @ObservationIgnored private var saved: URL?
        /// What's on its way is to be kept, not only looked at.
        @ObservationIgnored private var keeps = false
        @ObservationIgnored private var came: URL?
        /// The iPhone's own page for where to save, while it's open, and what it was opened for.
        @ObservationIgnored private weak var picker: UIDocumentPickerViewController?
        @ObservationIgnored private var offered: [URL] = []
        /// The folders files were saved in, to be cleared away with the page.
        @ObservationIgnored private var folders: [URL] = []

        // ------------------------------------------------------------ opening and closing

        /// Opens a page of the web app. The same page, open already on the same NAS, is left as it is.
        func open(_ route: String, title: String, in session: Session, look: Look) {
            guard let client = session.client, client.token != nil,
                  web == nil || base != client.base || self.route != route else { return }
            // The same page at the NAS's other address: the files it brought are still there to save
            if self.route == route { letGo() } else { close() }
            stage = .opening
            self.session = session
            self.route = route
            self.title = title
            self.look = look
            base = client.base
            begin(at: InBrowserRow.url(base: client.base.absoluteString, page: route))
        }

        /// The page has gone, or the account has signed out: the web view goes with it, and so does
        /// its store, with the session that was put there. Nothing carries on: not a load, not a
        /// file on its way, not a question nobody will answer.
        func close() {
            letGo()
            picker?.dismiss(animated: false)
            came = nil
            unsaved = []
            for folder in folders { try? FileManager.default.removeItem(at: folder) }
            folders = []
        }

        /// Lets go of the web view and of what's on its way there. The files it has brought stay.
        private func letGo() {
            loading?.cancel()
            settling?.cancel()
            stopFile()
            asking?.alert.dismiss(animated: false)
            answer(nil)
            watching = []
            progress = nil
            canGoBack = false
            guard let web else { return }
            self.web = nil
            web.stopLoading()
            web.navigationDelegate = nil
            web.uiDelegate = nil
            web.configuration.userContentController.removeAllUserScripts()
            web.removeFromSuperview()
            // This page's own store, and never the one the app's other web views would share
            let store = web.configuration.websiteDataStore
            guard !store.isPersistent else { return }
            Task { await store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) }
        }

        /// Opens it once more after it couldn't be, and returns when that has worked out or hasn't.
        func again() async {
            openAfresh(at: nil)
            while progress != nil, !Task.isCancelled { try? await Task.sleep(for: .milliseconds(100)) }
        }

        /// The same page in a new web view, signed in with the session the app has now.
        private func openAfresh(at place: URL?) {
            guard let base else { return }
            // What was wrong stays in view until this has worked out. A page that was shown is gone
            // with its web view, so if the next one doesn't come, that has to be said.
            let was = stage
            letGo()
            stage = was == .shown ? .opening : was
            begin(at: place ?? InBrowserRow.url(base: base.absoluteString, page: route))
        }

        private func begin(at address: URL?) {
            guard let address, let base else { return }
            let setup = WKWebViewConfiguration()
            setup.websiteDataStore = .nonPersistent()
            // "Mobile" is what an iPhone's browser says, and what a document editor looks for
            setup.applicationNameForUserAgent = "Mobile/15E148 \(OneNASClient.userAgent)"
            setup.allowsInlineMediaPlayback = true
            // The page is asked for just where the app finds the NAS: http at home stays http
            setup.upgradeKnownHostsToHTTPS = false
            let web = WKWebView(frame: .zero, configuration: setup)
            web.navigationDelegate = self
            web.uiDelegate = self
            // Swiping from the edge goes back a page of the web app; on its first page there's
            // nothing to go back to, and the swipe is the app's own (see Holder)
            web.allowsBackForwardNavigationGestures = true
            web.allowsLinkPreview = false
            web.accessibilityIdentifier = "webPage"
            web.scrollView.alwaysBounceVertical = true
            let pull = UIRefreshControl(frame: .zero, primaryAction: UIAction { [weak self] _ in self?.reload() })
            pull.tintColor = UIColor(Theme.muted)
            web.scrollView.refreshControl = pull
            self.web = web
            dress(look)
            watching = [
                web.observe(\.estimatedProgress) { [weak self] _, _ in MainActor.assumeIsolated { self?.follow() } },
                web.observe(\.canGoBack) { [weak self] _, _ in MainActor.assumeIsolated { self?.follow() } },
            ]
            progress = 0.05
            loading = Task { [weak self] in
                // A NAS that went quiet is asked for a few seconds whether it's there, as every
                // screen asks, before a page is waited for
                guard let session = self?.session else { return }
                let isThere = await session.isBack()
                guard !Task.isCancelled else { return }
                guard isThere else { self?.failed("Your OneNAS isn't answering."); return }
                guard let client = session.client, client.base == base, let token = client.token,
                      let cookie = WebPages.cookie(token: token, for: base) else {
                    self?.failed("This page couldn't be signed in.")
                    return
                }
                // The session first and the page after it: the page is only ever asked for signed in
                await web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie)
                guard !Task.isCancelled else { return }
                web.load(URLRequest(url: address, timeoutInterval: 20))
            }
        }

        // ------------------------------------------------------------ what the person can do

        /// Takes on the app's look, now and for every page after this one.
        func dress(_ look: Look) {
            self.look = look
            guard let web else { return }
            let scripts = web.configuration.userContentController
            scripts.removeAllUserScripts()
            scripts.addUserScript(WKUserScript(source: look.script, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient))
            scripts.addUserScript(WKUserScript(source: WebPages.printing, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .page))
            if web.url != nil { web.evaluateJavaScript(look.script, in: nil, in: .defaultClient) }
        }

        func reload() {
            // Nothing came the last time, so there's nothing to load again: it's opened from the start
            guard let web, web.url != nil, stage == .shown else { return openAfresh(at: nil) }
            web.reload()
        }

        func back() { web?.goBack() }

        func printOut() {
            guard let web, stage == .shown, isOnScreen else { return }
            let info = UIPrintInfo(dictionary: nil)
            info.jobName = title
            info.outputType = .general
            let printer = UIPrintInteractionController.shared
            printer.printInfo = info
            printer.printFormatter = web.viewPrintFormatter()
            printer.present(animated: true)
        }

        /// The browser opens where the person has got to, not where they started.
        func openInBrowser() {
            guard let base, let url = place ?? InBrowserRow.url(base: base.absoluteString, page: route) else { return }
            UIApplication.shared.open(url)
        }

        /// The page of the web app that's open now.
        private var place: URL? {
            guard let base, let url = web?.url, WebPages.way(to: url, on: base) == .here else { return nil }
            return url
        }

        // ------------------------------------------------------------ how a load is going

        private func follow() {
            guard let web else { return }
            canGoBack = web.canGoBack
            // The last stretch is the web app drawing its page, which only `settle` sees the end of
            if web.isLoading { progress = min(0.9, max(progress ?? 0, web.estimatedProgress)) }
        }

        /// The page is here. It's shown once it has something on it, which a NAS with its drives
        /// asleep can take a while over: it gets as long as any of the app's own requests.
        private func settle() {
            settling?.cancel()
            settling = Task { [weak self] in
                // Counted, not timed: the clock runs on while the app sleeps in the background
                for _ in 0..<300 {
                    guard let web = self?.web, !Task.isCancelled else { return }
                    let drawn = try? await web.evaluateJavaScript(WebPages.hasDrawn, in: nil, contentWorld: .defaultClient) as? Bool
                    guard !Task.isCancelled else { return }
                    if drawn == true { self?.show(); return }
                    try? await Task.sleep(for: .milliseconds(100))
                }
                if !Task.isCancelled { self?.gone("The page came, but nothing was on it.") }
            }
        }

        private func show() {
            guard let web else { return }
            if stage != .shown, session?.config?.me.owner == false, WebPages.wasSentAway(from: route, to: web.url?.fragment()) {
                return failed("Your account can't open this page. Ask the owner.")
            }
            stage = .shown
            ended()
        }

        /// A page that couldn't be had. One that's on screen already stays there: a refresh that
        /// didn't work takes nothing away.
        private func failed(_ words: String) {
            if stage == .shown { ended() } else { gone(words) }
        }

        /// There's no page to look at any more, or yet: what went wrong takes its place.
        private func gone(_ words: String) {
            settling?.cancel()
            stage = .failed(words)
            ended()
        }

        private func ended() {
            progress = nil
            web?.scrollView.refreshControl?.endRefreshing()
        }

        private func failed(_ error: Error) {
            let e = error as NSError
            // One load taking another's place, or one that was turned away here (a file, another
            // site), isn't a failure. With nothing loading in its stead, the page is as it was.
            if e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled || e.domain == "WebKitErrorDomain" && [102, 204].contains(e.code) {
                if stage == .shown, web?.isLoading != true { ended() }
                return
            }
            // Only what says the NAS isn't there counts as that. Anything else (a certificate, say)
            // would have every screen asking after a NAS that answers.
            let quiet = [NSURLErrorTimedOut, NSURLErrorCannotFindHost, NSURLErrorCannotConnectToHost, NSURLErrorDNSLookupFailed,
                         NSURLErrorNetworkConnectionLost, NSURLErrorNotConnectedToInternet]
            if e.domain == NSURLErrorDomain, quiet.contains(e.code) { session?.wentQuiet() }
            failed(e.localizedDescription)
        }

        /// The web app asked for a sign-in. Its session has ended, or the app has been given a new
        /// one since (the owner's password was changed here): the NAS is asked with the app's own,
        /// which either ends for the whole app or opens the page again.
        private func signInAgain() {
            let at = place
            settling?.cancel()
            loading?.cancel()
            loading = Task { [weak self] in
                guard let session = self?.session else { return }
                let words = await session.attempt { _ = try await $0.config() }
                guard let self, !Task.isCancelled, session.phase == .signedIn else { return }
                // Signed in a moment ago and asked again: this NAS won't have it, whatever the reason
                guard words == nil, Date.now.timeIntervalSince(signedInAgain) > 30 else {
                    return gone(words ?? "This page couldn't be signed in. Open it in a browser instead.")
                }
                signedInAgain = .now
                openAfresh(at: at)
            }
        }

        // ------------------------------------------------------------ files the page hands over

        /// One file at a time: a second tap on the same link doesn't fetch it twice, and a tap on
        /// another is told to wait.
        private func take(_ new: WKDownload, toKeep: Bool) {
            if let download {
                if new.originalRequest?.url != download.originalRequest?.url { problem = "One file at a time. Tap it again once the first one is here." }
                new.cancel()
                return
            }
            new.delegate = self
            download = new
            keeps = toKeep
            coming = Coming()
            downloading = new.progress.observe(\.fractionCompleted) { [weak self] progress, _ in
                let share = progress.totalUnitCount > 0 ? progress.fractionCompleted : nil
                Task { @MainActor in
                    guard let self, self.coming != nil else { return }
                    self.coming?.share = share
                }
            }
            ended()
        }

        /// Stops a file that's on its way.
        func stopFile() {
            download?.delegate = nil
            download?.cancel()
            forgetFile()
        }

        private func forgetFile() {
            download = nil
            downloading = nil
            coming = nil
            saved = nil
        }

        private func showWhatCame() {
            guard isOnScreen, let ready = came else { return }
            came = nil
            guard unsaved.contains(ready) else { return file = ready }
            // Not over something that was opened meanwhile: the strip at the foot offers it as well
            if let front, web?.isDescendant(of: front.view) == true { save() }
        }

        /// Asks where to save what isn't saved yet: on this iPhone, in iCloud Drive or in another app.
        func save() {
            guard !unsaved.isEmpty, let front else { return }
            let picker = UIDocumentPickerViewController(forExporting: unsaved, asCopy: true)
            picker.shouldShowFileExtensions = true
            picker.delegate = self
            self.picker = picker
            offered = unsaved
            front.present(picker, animated: true)
        }

        func lookAtUnsaved() { file = unsaved.last }

        /// They aren't wanted after all.
        func dropUnsaved() {
            for file in unsaved { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
            unsaved = []
        }

        /// What's in front of everything else, to show something over it.
        private var front: UIViewController? {
            var front = web?.window?.rootViewController
            while let over = front?.presentedViewController, !over.isBeingDismissed { front = over }
            return front
        }

        // ------------------------------------------------------------ questions the page asks

        /// Puts the page's own question in an alert and waits for the answer: what was typed, ""
        /// for a plain OK, nil for Cancel. The page stands still until it has one, so it always
        /// gets one: with nobody looking at it, that's Cancel.
        private func ask(_ words: String, canCancel: Bool, field: String? = nil) async -> String? {
            guard isOnScreen, asking == nil, let host = front else { return nil }
            let alert = UIAlertController(title: title, message: words, preferredStyle: .alert)
            if let field {
                alert.addTextField { box in
                    box.text = field
                    // It's a name more often than not, and those aren't in the keyboard's dictionary
                    box.autocorrectionType = .no
                    box.spellCheckingType = .no
                    guard WebPages.wantsPassword(words) else { return }
                    box.isSecureTextEntry = true
                    box.textContentType = .password
                    box.autocapitalizationType = .none
                }
            }
            // The web app's questions say what "OK" and "Cancel" will do, so those are the words
            if canCancel { alert.addAction(UIAlertAction(title: "Cancel", style: .cancel) { [weak self] _ in self?.answer(nil) }) }
            alert.addAction(UIAlertAction(title: "OK", style: .default) { [weak self, weak alert] _ in
                self?.answer(alert?.textFields?.first?.text ?? "")
            })
            return await withCheckedContinuation { answer in
                asking = (alert, answer)
                host.present(alert, animated: true)
                // Something else can be in its way, and then it never shows
                Task { [weak self, weak alert] in
                    try? await Task.sleep(for: .seconds(1))
                    if let self, let alert, asking?.alert === alert, alert.presentingViewController == nil { self.answer(nil) }
                }
            }
        }

        private func answer(_ said: String?) {
            let waiting = asking
            asking = nil
            waiting?.answer.resume(returning: said)
        }
    }
}

extension WebPages.Shown: WKNavigationDelegate, WKUIDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        // A page that has been replaced meanwhile has no more say
        guard webView === web, let url = action.request.url, let base else { return .cancel }
        let inFrame = action.targetFrame?.isMainFrame == false
        switch WebPages.way(to: url, on: base, inFrame: inFrame) {
        case .here:
            if action.shouldPerformDownload { return .download }
            // A link that asks for a window of its own gets this one: going back leads back
            guard action.targetFrame != nil else {
                webView.load(action.request)
                return .cancel
            }
            return .allow
        case .file:
            return .download
        case .signIn:
            if !inFrame { signInAgain() }
            return .cancel
        case .outside:
            if stage == .shown { leave(for: url) } else { sentElsewhere(url) }
            return .cancel
        case .printer:
            printOut()
            return .cancel
        case .nowhere:
            if stage != .shown, !inFrame { sentElsewhere(url) }
            return .cancel
        }
    }

    /// Another site, a phone number, an email address. It's turned away here first: this runs once
    /// that's been said. Nothing opens over what the person has gone on to meanwhile.
    private func leave(for url: URL) {
        guard isOnScreen else { return }
        Task { if await !UIApplication.shared.open(url) { problem = "Nothing on this iPhone opens that link." } }
    }

    /// Before anything has been shown, it isn't a link that was tapped: the NAS answers from another
    /// address (a sign-in put in front of it, or https), and this view doesn't follow it there.
    private func sentElsewhere(_ url: URL) {
        failed("OneNAS answered from another address, \(url.host() ?? url.absoluteString), so this page can't be shown here. Open it in a browser instead.")
    }

    func webView(_ webView: WKWebView, decidePolicyFor reply: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard webView === web else { return .cancel }
        let http = reply.response as? HTTPURLResponse
        // What the NAS says to save is never shown: it says so of somebody's HTML file, which would
        // act as a page of OneNAS's
        let toSave = isToSave(reply.response)
        guard reply.isForMainFrame else { return toSave ? .download : reply.canShowMIMEType ? .allow : .cancel }
        if let http, !(200..<300).contains(http.statusCode) {
            if http.statusCode == 401 {
                signInAgain()
                return .cancel
            }
            let words = http.statusCode == 404 ? "That isn't there any more." : "OneNAS had a problem (\(http.statusCode))."
            if stage == .shown { problem = words } else { failed(words) }
            return .cancel
        }
        // A page is shown. Anything else the NAS sends is a file, unless it came in the page's place
        if reply.response.mimeType == "text/html", !toSave { return .allow }
        guard stage == .shown else {
            failed("What answered there isn't OneNAS's web app.")
            return .cancel
        }
        return .download
    }

    private func isToSave(_ reply: URLResponse) -> Bool {
        (reply as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") ?? false
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        take(download, toKeep: WebPages.isToKeep(navigationAction.request.url, asked: navigationAction.shouldPerformDownload))
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        take(download, toKeep: isToSave(navigationResponse.response))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { settle() }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed(error) }

    /// iOS took the page's memory back while the app was away: what's left is a blank, so it's
    /// loaded again. One that breaks down as soon as it's back isn't loaded for ever.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard Date.now.timeIntervalSince(lost) > 10 else { return gone("This page stopped working. Try it in a browser instead.") }
        lost = .now
        stage = .opening
        webView.reload()
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo) async {
        _ = await ask(message, canCancel: false)
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo) async -> Bool {
        await ask(message, canCancel: true) != nil
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo) async -> String? {
        await ask(prompt, canCancel: true, field: defaultText ?? "")
    }
}

extension WebPages.Shown: WKDownloadDelegate {
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String) async -> URL? {
        guard download === self.download else { return nil }
        if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            forgetFile()
            switch http.statusCode {
            case 401: signInAgain()
            case 404: problem = "That file isn't there any more."
            default: problem = "OneNAS couldn't send that file (\(http.statusCode))."
            }
            return nil
        }
        // The name is the page's to give, the place isn't: only its last piece counts, in a folder of its own
        let given = (suggestedFilename as NSString).lastPathComponent
        let name = ["", ".", "..", "/"].contains(given) ? "File" : given
        let folder = FileManager.default.temporaryDirectory.appending(path: "WebPage-\(UUID().uuidString)", directoryHint: .isDirectory)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        } catch {
            problem = error.localizedDescription
            forgetFile()
            return nil
        }
        folders.append(folder)
        coming?.name = name
        let file = folder.appending(path: name, directoryHint: .notDirectory)
        saved = file
        return file
    }

    /// A file comes from the NAS itself and from nowhere it points to.
    func download(_ download: WKDownload, decidedPolicyForHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest) async -> WKDownload.RedirectPolicy {
        guard let base, let url = request.url, WebPages.isSameOrigin(url, base) else { return .cancel }
        return .allow
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard download === self.download else { return }
        if keeps, let saved { unsaved.append(saved) }
        came = saved
        forgetFile()
        showWhatCame()
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard download === self.download else { return }
        forgetFile()
        let e = error as NSError
        if e.domain == NSURLErrorDomain, e.code == NSURLErrorCancelled { return }
        problem = "That file couldn't be fetched. \(e.localizedDescription)"
    }
}

extension WebPages.Shown: UIDocumentPickerDelegate {
    func documentPicker(_ picker: UIDocumentPickerViewController, didPickDocumentsAt places: [URL]) {
        unsaved.removeAll { offered.contains($0) }
    }
}

// MARK: - The web view among the app's own views

extension WebPages {
    /// Holds the page's web view. When this goes from the screen for good, the page is closed.
    struct Host: UIViewRepresentable {
        let web: WKWebView?
        let page: Shown

        func makeCoordinator() -> Shown { page }
        func makeUIView(context: Context) -> Holder { Holder() }
        func updateUIView(_ holder: Holder, context: Context) { holder.hold(web) }
        static func dismantleUIView(_ holder: Holder, coordinator: Shown) {
            holder.hold(nil)
            coordinator.close()
        }
    }

    /// Settles whose a swipe from the edge is. The web view and the app's stack both take one to
    /// mean "back", and the stack would win: while the web page has somewhere to go back to, the
    /// stack leaves it alone.
    final class Holder: UIView {
        private weak var web: WKWebView?
        private weak var stack: UINavigationController?
        private var watching: NSKeyValueObservation?

        func hold(_ new: WKWebView?) {
            guard web !== new else { return }
            web?.removeFromSuperview()
            web = new
            watching = new?.observe(\.canGoBack) { [weak self] _, _ in MainActor.assumeIsolated { self?.shareSwipes() } }
            if let new {
                new.frame = bounds
                new.autoresizingMask = [.flexibleWidth, .flexibleHeight]
                addSubview(new)
            }
            shareSwipes()
        }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            shareSwipes()
        }

        /// The page is covered, closed, or on a tab that isn't open: the stack has its swipe back.
        override func willMove(toWindow new: UIWindow?) {
            super.willMove(toWindow: new)
            if new == nil { giveSwipes(toStack: true) }
        }

        private func shareSwipes() {
            guard window != nil else { return }
            if stack == nil {
                var next: UIResponder? = self
                while let one = next, stack == nil {
                    stack = (one as? UIViewController)?.navigationController
                    next = one.next
                }
            }
            giveSwipes(toStack: web?.canGoBack != true)
        }

        private func giveSwipes(toStack: Bool) {
            stack?.interactivePopGestureRecognizer?.isEnabled = toStack
            if #available(iOS 26.0, *) { stack?.interactiveContentPopGestureRecognizer?.isEnabled = toStack }
        }
    }

    /// The thin line under the title bar while a page is on its way.
    struct ProgressLine: View {
        var share: Double?

        var body: some View {
            GeometryReader { box in
                if let share {
                    Rectangle().fill(Theme.shared.fill).frame(width: box.size.width * share).transition(.opacity)
                }
            }
            .frame(height: 2)
            .animation(.easeOut(duration: 0.25), value: share)
            .allowsHitTesting(false)
            .accessibilityElement()
            .accessibilityLabel("Loading")
            .accessibilityHidden(share == nil)
        }
    }

    /// A file on its way from the page, at the foot of it: which, how far, and a way to stop it.
    struct ComingFile: View {
        var file: Shown.Coming
        var stop: () -> Void

        var body: some View {
            HStack(spacing: 12) {
                IconTile(icon: "arrow.down.doc", size: 36)
                VStack(alignment: .leading, spacing: 6) {
                    Text(file.name.isEmpty ? "Fetching the file…" : file.name)
                        .font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(1).truncationMode(.middle)
                    if let share = file.share { Meter(share: share, warns: false) } else { ProgressView().controlSize(.small) }
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(file.name.isEmpty ? "Fetching the file" : "Fetching \(file.name)")
                .accessibilityValue(file.share.map { "\(Int(($0 * 100).rounded())) percent" } ?? "")
                Button(action: stop) { Text("Stop").font(.subheadline.weight(.medium)).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle()) }
                    .buttonStyle(.borderless)
                    .tint(Theme.shared.accent)
                    .accessibilityIdentifier("webPageStopFile")
            }
            .atTheFoot()
        }
    }

    /// Files the page had for keeping, at the foot of it until they're saved or turned down. The page
    /// has said "Downloaded" by then, which is true in a browser; in here they go when it does.
    struct UnsavedFiles: View {
        var files: [URL]
        var save: () -> Void
        var look: () -> Void
        var drop: () -> Void

        private var one: Bool { files.count == 1 }

        var body: some View {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 12) {
                    IconTile(icon: "arrow.down.doc", size: 36)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(one ? files[0].lastPathComponent : Upkeep.count(files.count, "file", "files"))
                            .font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(1).truncationMode(.middle)
                        Text("Not saved yet. \(one ? "It goes" : "They go") when you leave this page.")
                            .font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                    Button(action: drop) {
                        Image(systemName: "xmark").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                            .padding(.horizontal, 6).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(one ? "Don't keep it" : "Don't keep them")
                    .accessibilityIdentifier("webPageDropFiles")
                }
                Flow(spacing: 10) {
                    Button("Save to Files", action: save).buttonStyle(.primary).accessibilityIdentifier("webPageSaveFiles")
                    if one { Button("Look at it", action: look).buttonStyle(.quiet) }
                }
            }
            .atTheFoot()
        }
    }
}

private extension View {
    /// On a card of its own at the foot of the page, as wide as reads well.
    func atTheFoot() -> some View {
        card(padding: 12)
            .frame(maxWidth: 560)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity)
            .background(Theme.bg)
    }
}
