import Foundation

/// Talks to one Nasby. Safe to use from any task.
///
/// The session is a cookie on the web; here its token is kept by the app (in the Keychain) and sent
/// as a `Cookie` header. No `Origin` header is ever sent: Nasby refuses changes that carry one from
/// another site.
final class NasbyClient: Sendable {
    static let cookieName = "nasby_session"

    /// Another only once the NAS has sent on to https: see `answeringAddress`.
    var base: URL { baseBox.value }
    private let baseBox: Locked<URL>
    private let session: URLSession
    /// `session` was given, by a test that answers what's sent over it.
    private let isGiven: Bool
    /// How long a page's request goes unanswered before the NAS is asked whether it's there, and how
    /// long it's given to say so, in seconds.
    private let patience: TimeInterval
    private let tokenBox: Locked<String?>

    /// An option that was just changed is on its way to the NAS.
    let sendsOptions = Locked(false)
    /// The owner's new password is on its way to the NAS. For that it signs everybody out, this iPhone too, and only then answers with a new sign-in.
    let renews = Locked(false)

    /// The session token, once signed in. Save it in the Keychain to stay signed in.
    var token: String? {
        get { tokenBox.value }
        set { tokenBox.value = newValue }
    }

    init(base: URL, token: String? = nil, session: URLSession? = nil, patience: TimeInterval = 4) {
        self.baseBox = Locked(base)
        self.tokenBox = Locked(token)
        self.session = session ?? URLSession(configuration: Self.configuration())
        self.isGiven = session != nil
        self.patience = patience
    }

    /// iOS keeps a session, and what it has open, until it's told that no more will come over it.
    deinit { if !isGiven { session.finishTasksAndInvalidate() } }

    /// No cookie jar and no cache on disk: the token lives only where the app puts it. None in memory
    /// either. The NAS sends a file without saying how long it stays as it is, and iOS then takes one
    /// that hadn't been changed for a while to be good for some time yet: a file just changed on the
    /// NAS would be opened, or kept on this iPhone, as it was before. (Pictures have `Pictures`.)
    static func configuration() -> URLSessionConfiguration {
        let c = URLSessionConfiguration.ephemeral
        c.urlCache = nil
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.httpCookieStorage = nil
        c.httpShouldSetCookies = false
        c.httpCookieAcceptPolicy = .never
        c.timeoutIntervalForRequest = 30
        c.waitsForConnectivity = false
        c.httpAdditionalHeaders = ["User-Agent": userAgent]
        return c
    }

    static let userAgent: String = {
        let v = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
        return "Nasby-iOS/\(v)" + (ThisDevice.isPad ? " (iPad)" : ThisDevice.isMac ? " (Mac)" : "")
    }()

    /// Turns what a person types ("192.168.1.10:8484", "nas.local", "https://nas.example.com/") into
    /// an address. With no scheme it's http, the usual at home and over Tailscale.
    static func address(from text: String) -> URL? {
        var t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !t.contains(" ") else { return nil }
        if !t.lowercased().hasPrefix("http://") && !t.lowercased().hasPrefix("https://") {
            guard !t.contains("://") else { return nil }
            t = "http://" + t
        }
        guard var parts = URLComponents(string: t), let host = parts.host, !host.isEmpty,
              let scheme = parts.scheme?.lowercased(), scheme == "http" || scheme == "https" else { return nil }
        parts.scheme = scheme
        parts.path = ""
        parts.query = nil
        parts.fragment = nil
        return parts.url
    }

    /// Whether a name or a number is one at home, or on a network of one's own like Tailscale's.
    static func isPrivate(_ h: String) -> Bool {
        // An IPv6 address first: it has no dots either, and isn't a name on the home network for that
        if h.contains(":") { return h.hasPrefix("fe80") || h.hasPrefix("fd") || h.hasPrefix("fc") || h == "::1" }
        if h == "localhost" || !h.contains(".") { return true }
        if [".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".ts.net"].contains(where: h.hasSuffix) { return true }
        let p = h.split(separator: ".").compactMap { Int($0) }
        if p.count == 4, h.split(separator: ".").count == 4 {
            return p[0] == 10 || p[0] == 127 || (p[0] == 192 && p[1] == 168) || (p[0] == 172 && (16...31).contains(p[1]))
                || (p[0] == 100 && (64...127).contains(p[1])) || (p[0] == 169 && p[1] == 254)      // 100.64/10 is Tailscale
        }
        return false
    }

    /// Its address is in the home network itself. That's the one iOS asks about, whether the app may use it: not
    /// Tailscale's, and not this iPhone.
    var isAtHome: Bool {
        guard let h = base.host?.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]")) else { return false }
        return Self.isPrivate(h) && h != "localhost" && !h.hasSuffix(".ts.net") && !["127.", "::1", "100.", "fd7a:115c:a1e0:"].contains(where: h.hasPrefix)
    }

    // ---------------------------------------------------------------- signing in

    /// Whether there's a Nasby at this address. Asked without the session: the address may be
    /// mistyped, or on another network somebody else's, and neither gets to see it.
    func health() async throws -> Health { try await healthAndPlace().said }

    private func healthAndPlace() async throws -> (said: Health, at: URL?) {
        let (data, http) = try await inWords { try await self.askHealth(URLRequest(url: self.url("/api/health"))) }
        guard http.statusCode == 200 else { throw APIError.notNasby }
        return (try Self.decode(data), http.url)
    }

    /// `health`, for the address to go on with. A NAS with https may send whoever comes without it on to there, as
    /// its Tailscale add-on does. iOS follows, but asks with a GET whatever it was: everything can be looked at
    /// that way, and nobody can sign in or change anything.
    func answeringAddress() async throws -> URL { Self.goesOn(from: base, to: try await healthAndPlace().at) }

    /// `answeringAddress`, of a NAS the app is going to work with: one that's too old for it is turned down.
    func usableAddress() async throws -> URL {
        let (said, at) = try await healthAndPlace()
        guard ServerConfig.isAtLeast(said.version, ServerConfig.oldest) else { throw APIError.tooOld }
        return Self.goesOn(from: base, to: at)
    }

    /// Only from http to https on the very same host. Anything else that sends on may be a hotel's page for its
    /// Wi-Fi, or another machine: then the address stays as it is.
    static func goesOn(from base: URL, to answered: URL?) -> URL {
        guard let answered, base.scheme == "http", answered.scheme == "https", answered.path == "/api/health",
              let host = base.host, answered.host?.lowercased() == host.lowercased(),
              var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return base }
        (parts.scheme, parts.port) = ("https", answered.port)
        return parts.url ?? base
    }

    func goOn(at address: URL) { baseBox.value = address }

    func authState() async throws -> AuthState { try await get("/api/auth/state") }

    /// Signs in and keeps the session's token. Throws `.needsCode` when the two-step code is wanted:
    /// ask for it and call again with all three.
    func login(password: String, name: String? = nil, code: String? = nil) async throws {
        var body: [String: String] = ["password": password]
        if let name, !name.isEmpty { body["name"] = name }
        if let code, !code.isEmpty { body["code"] = code }
        var req = request("/api/login", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(body)
        let (data, http) = try await send(req)
        guard http.statusCode == 200 else {
            let said = (try? Self.decoder.decode(Refusal.self, from: data)) ?? Refusal()
            let message = said.detail ?? "Sign-in didn't work."
            switch http.statusCode {
            case 401: throw said.needsCode == true ? APIError.needsCode(message) : APIError.wrongPassword(message)
            case 429: throw APIError.lockedOut(message)
            default: throw APIError.server(status: http.statusCode, message: message)
            }
        }
        guard let t = Self.sessionToken(in: http) else { throw APIError.notNasby }
        token = t
    }

    func logout() async {
        let _: Ok? = try? await call("/api/logout", method: "POST", json: [String: String]())
        token = nil
    }

    static func sessionToken(in http: HTTPURLResponse) -> String? {
        guard let url = http.url, let fields = http.allHeaderFields as? [String: String] else { return nil }
        let cookies = HTTPCookie.cookies(withResponseHeaderFields: fields, for: url)
        return cookies.first { $0.name == cookieName }?.value
    }

    // ---------------------------------------------------------------- reading

    func config() async throws -> ServerConfig { try await get("/api/config") }
    func sidebar() async throws -> Sidebar { try await get("/api/sidebar") }
    func suggestionGroups() async throws -> SuggestionGroups { try await get("/api/suggestions/groups") }

    func deadlines(days: Int = 120, past: Int = 0) async throws -> [Due] {
        try await get("/api/deadlines", ["days": String(days), "past": String(past)])
    }

    func search(_ q: SearchQuery) async throws -> SearchResult { try await get("/api/search", q.params) }
    func facets(_ q: SearchQuery) async throws -> Facets { try await get("/api/facets", q.filterParams) }

    func suggest(_ text: String, limit: Int = 5) async throws -> Suggestions {
        try await get("/api/suggest", ["q": text, "limit": String(limit)])
    }

    func recent(limit: Int = 12) async throws -> [Item] {
        try await search(SearchQuery(sort: .newest, limit: limit)).results
    }

    func browse(_ path: String = "", sort: BrowseSort = .name) async throws -> BrowseResult {
        try await get("/api/browse", ["path": path, "sort": sort.rawValue])
    }

    func item(_ id: Int) async throws -> Item { try await get("/api/items/\(id)") }

    // ---------------------------------------------------------------- files' bytes

    func fileURL(_ id: Int) -> URL { url("/api/file/\(id)") }

    /// A file's picture. `changed` is when the file last changed, where that's known. The NAS pays it
    /// no heed; it makes the address of an edited file's picture a new one, so the picture kept from
    /// before isn't shown for it, whichever device the file was edited on.
    func thumbURL(_ id: Int, large: Bool = false, changed: Date? = nil) -> URL {
        var asks = large ? ["size": "large"] : [:]
        if let changed { asks["v"] = String(Int(changed.timeIntervalSince1970)) }
        return url("/api/thumb/\(id)", asks)
    }

    /// The same, for a list that says how big a file is and not when it changed.
    func thumbURL(_ id: Int, large: Bool = false, size: Int64?) -> URL {
        var asks = large ? ["size": "large"] : [:]
        if let size { asks["v"] = String(size) }
        return url("/api/thumb/\(id)", asks)
    }

    /// The picture of a photo that may have been edited. `edit` is how new the edit's picture is, where a NAS says it: then
    /// that goes into the address, for a later edit takes the earlier one's place under the same number.
    func thumbURL(_ id: Int, large: Bool = false, edit: Int?, changed: Date? = nil) -> URL {
        guard let edit else { return thumbURL(id, large: large, changed: changed) }
        return thumbURL(id, large: large, size: Int64(edit))
    }

    /// A request for one of this Nasby's addresses, carrying the session. For images, downloads and
    /// anything else read as bytes.
    func authorized(_ url: URL) -> URLRequest {
        var req = URLRequest(url: url)
        if let token { req.setValue("\(Self.cookieName)=\(token)", forHTTPHeaderField: "Cookie") }
        return req
    }

    /// The session as a cookie, for `AVURLAsset`'s `AVURLAssetHTTPCookiesKey`.
    var sessionCookies: [HTTPCookie] {
        guard let token, let host = base.host else { return [] }
        return [HTTPCookie(properties: [.name: Self.cookieName, .value: token, .domain: host, .path: "/"])].compactMap { $0 }
    }

    /// What the NAS says a file it sent was like, by which it tells whether it has changed since.
    static func state(in reply: HTTPURLResponse) -> String? {
        reply.value(forHTTPHeaderField: "X-Nasby-State")
    }

    func data(_ url: URL) async throws -> Data {
        let (data, http) = try await send(authorized(url))
        try Self.check(http, data)
        return data
    }

    /// What the NAS says of a file itself, which it opens on its drives for this: how big it is, and a
    /// mark that's another one after any change to it. All else it says of a file comes from its list,
    /// and one deleted or changed over the network stays in that as it was until the NAS next goes
    /// through its folders, up to an hour later. Nil: there's hardly anything in it.
    func fileItself(_ id: Int) async throws -> HTTPURLResponse? {
        var req = authorized(fileURL(id))
        // A byte is enough to hear that: this isn't somebody opening the file.
        req.setValue("bytes=1-1", forHTTPHeaderField: "Range")
        do {
            let (bytes, http) = try await bytes(for: req)
            // Something on the way may not know of parts, and send all of it
            defer { bytes.task.cancel() }
            guard http.statusCode != 416 else { return nil }
            if !(200..<300).contains(http.statusCode) {
                var why = Data()
                for try await byte in bytes.prefix(1 << 12) { why.append(byte) }
                try Self.check(http, why)
            }
            return http
        } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw APIError.unreachable(words(for: e))
        }
    }

    /// Fetches to a temporary file, which the caller moves to where it should live. `sparing` is for
    /// what nobody has just asked for: it isn't fetched over mobile data, and says so with `WaitsForWiFi`.
    func download(_ url: URL, expecting size: Int64? = nil, into folder: URL? = nil, sparing: Bool = false,
                  progress: (@MainActor @Sendable (Double) -> Void)? = nil,
                  answered: (@Sendable (HTTPURLResponse) -> Void)? = nil, asking: URLRequest? = nil) async throws -> URL {
        do {
            var req = asking ?? authorized(url)
            if sparing { (req.allowsExpensiveNetworkAccess, req.allowsConstrainedNetworkAccess) = (false, false) }
            return try await receive(req, expecting: size, into: folder, progress: progress, answered: answered)
        } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            if sparing, e.networkUnavailableReason != nil { throw WaitsForWiFi() }
            throw APIError.unreachable(words(for: e))
        }
    }

    /// `download`'s transfer. The answer is looked at first, and only then is what follows let through.
    private func receive(_ req: URLRequest, expecting size: Int64?, into folder: URL?, progress: (@MainActor @Sendable (Double) -> Void)?,
                         answered: (@Sendable (HTTPURLResponse) -> Void)?) async throws -> URL {
        let line = Receiver()
        let task = session.dataTask(with: req)
        task.delegate = line
        // Also when this is called off: there are no more events then, and the transfer is to stop at once
        defer { task.cancel() }
        var tmp: URL?, whole = false
        defer { if let tmp, !whole { try? FileManager.default.removeItem(at: tmp) } }
        var refused: HTTPURLResponse?, again: URLRequest?
        var events = line.events.makeAsyncIterator()
        task.resume()
        receiving: while let event = await events.next() {
            switch event {
            case .answer(let reply, let go):
                // Said on every way out: unanswered, the transfer would hang on to what it holds
                var verdict = URLSession.ResponseDisposition.cancel
                defer { go(verdict) }
                guard let http = reply as? HTTPURLResponse else { throw APIError.notNasby }
                if http.statusCode == 401 {
                    again = try await renewed(req)
                    if again != nil { break receiving }
                }
                if (200..<300).contains(http.statusCode) {
                    answered?(http)
                    let file = (folder ?? FileManager.default.temporaryDirectory).appendingPathComponent(UUID().uuidString)
                    FileManager.default.createFile(atPath: file.path, contents: nil)
                    tmp = file
                    line.write(to: try FileHandle(forWritingTo: file), of: size ?? (http.expectedContentLength > 0 ? http.expectedContentLength : nil))
                } else {
                    refused = http
                }
                verdict = .allow
            case .progress(let part):
                await progress?(part)
            case .ended(let error):
                // Not the file but why there isn't one, in a few words. Once there's enough of them the rest is cut off.
                if let error, refused == nil || line.why.count < Receiver.mostWhy { throw error }
                if let refused { try Self.check(refused, line.why) }
                guard let tmp else { throw APIError.notNasby }
                whole = true
                return tmp
            }
        }
        guard let again else { throw CancellationError() }
        task.cancel()
        return try await receive(again, expecting: size, into: folder, progress: progress, answered: answered)
    }

    /// Writes what a download brings into its file, a piece at a time as it comes. The write is done before the next
    /// piece is taken, so a slow disk holds the transfer back.
    private final class Receiver: NSObject, URLSessionDataDelegate {
        enum Event: Sendable {
            case answer(URLResponse, @Sendable (URLSession.ResponseDisposition) -> Void)
            case progress(Double)
            case ended(Error?)
        }

        private struct State: Sendable {
            var file: FileHandle?
            var total: Int64?
            var done: Int64 = 0
            var told = 0.0
            var why = Data()
            var failed: Error?
        }

        static let mostWhy = 1 << 12

        let events: AsyncStream<Event>
        private let tell: AsyncStream<Event>.Continuation
        private let state = Locked(State())

        override init() {
            (events, tell) = AsyncStream.makeStream()
        }

        /// The first of what was said instead of the file.
        var why: Data { state.value.why }

        func write(to file: FileHandle, of total: Int64?) {
            (state.value.file, state.value.total) = (file, total)
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                        completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void) {
            tell.yield(.answer(response, completionHandler))
        }

        // The session calls these one after another, so nothing changes the state in between
        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
            var now = state.value
            defer { state.value = now }
            guard let file = now.file else {
                now.why.append(data.prefix(Self.mostWhy - now.why.count))
                if now.why.count >= Self.mostWhy { dataTask.cancel() }
                return
            }
            guard now.failed == nil else { return }
            do {
                try file.write(contentsOf: data)
            } catch {
                now.failed = error
                return dataTask.cancel()
            }
            now.done += Int64(data.count)
            if let total = now.total, total > 0, Double(now.done) / Double(total) - now.told >= 0.02 {
                now.told = Double(now.done) / Double(total)
                tell.yield(.progress(min(now.told, 1)))
            }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
            try? state.value.file?.close()
            tell.yield(.ended(state.value.failed ?? error))
            tell.finish()
        }
    }

    /// There's a way to the NAS, but only over mobile data or in Low Data Mode.
    struct WaitsForWiFi: Error {}

    // ---------------------------------------------------------------- changing files

    /// `there` when somebody is looking at the folder it goes in: that one may have been moved or renamed since, and
    /// would be made again with nothing but the new one in it. The NAS says so then. Without it the ones above are made too.
    /// The NAS wants that said as well ("parents").
    @discardableResult
    func newFolder(in path: String, name: String, there: Bool = false) async throws -> PathReply {
        try await call("/api/fs/folder", method: "POST", json: NewFolder(path: path, name: name, there: there ? true : nil, parents: !there))
    }

    @discardableResult
    func rename(item id: Int, to name: String) async throws -> PathReply {
        try await call("/api/fs/rename", method: "POST", json: FileRename(itemId: id, path: nil, name: name))
    }

    @discardableResult
    func rename(folder path: String, to name: String) async throws -> PathReply {
        try await call("/api/fs/rename", method: "POST", json: FileRename(itemId: nil, path: path, name: name))
    }

    @discardableResult
    func move(items: [Int] = [], folders: [String] = [], to: String) async throws -> MoveReply {
        try await call("/api/fs/move", method: "POST", json: FileMove(itemIds: items, folders: folders, to: to), within: Self.movingFiles)
    }

    @discardableResult
    func trash(items: [Int] = [], folders: [String] = []) async throws -> TrashReply {
        try await call("/api/fs/trash", method: "POST", json: FileMove(itemIds: items, folders: folders, to: nil), within: Self.movingFiles)
    }

    /// Never overwrites: a taken name gets (2). The reply says where the file went.
    @discardableResult
    func upload(_ data: Data, name: String, to path: String, key: String? = nil) async throws -> PathReply {
        let req = uploadRequest(name: name, to: path, key: key)
        let (body, http) = try await send(req, upload: .data(data))
        try Self.check(http, body)
        return try Self.decode(body)
    }

    /// A big file goes in pieces to a NAS that takes them (`UploadPieces`). `modified` is the date it's known again by,
    /// where that isn't the file's own.
    @discardableResult
    func upload(file: URL, name: String, to path: String, key: String? = nil, modified: Int64? = nil, stop: UploadStop = UploadStop(),
                told: (@Sendable (UploadNews) -> Void)? = nil) async throws -> PathReply {
        let size = Int64((try? file.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0)
        do {
            if size > UploadPieces.over, UploadPieces.takes(size: size, version: try await stop.run({ try await self.health() }).version) {
                return try await uploadInPieces(file: file, name: name, to: path, size: size, modified: modified ?? UploadPieces.stamp(of: file),
                                                stop: stop, told: told)
            }
            let req = uploadRequest(name: name, to: path, key: key), gone = Self.counting(size, after: 0, stop: stop, told: told)
            let (body, http) = try await stop.run { try await self.send(req, upload: .file(file), gone: gone) }
            try Self.check(http, body)
            return try Self.decode(body)
        } catch is CancellationError where stop.isStopped {
            throw UploadStopped()
        }
    }

    /// A file's address gives its name back taken apart, "ü" as a "u" and its dots. The NAS would keep it like
    /// that, and not find it by the name that's typed.
    static func whole(_ name: String) -> String { name.precomposedStringWithCanonicalMapping }

    /// The request for an upload, for a background session to carry.
    func uploadRequest(name: String, to path: String, key: String? = nil) -> URLRequest {
        var query = ["path": path, "name": Self.whole(name)]
        query["key"] = key                  // one for each file, the same when it's tried again (`UploadKey`)
        var req = request("/api/fs/upload", query, method: "POST")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        return req
    }

    // ---------------------------------------------------------------- sending with a device key

    /// Makes a key that can only add files to one folder. It doesn't expire and can be turned off alone.
    func makeDeviceKey(name: String, folder: String? = nil) async throws -> DeviceKey {
        var body = ["name": name]
        if let folder { body["folder"] = folder }
        return try await call("/api/phone", method: "POST", json: body)
    }

    /// Just bytes. A name without an ending gets one there by what kind the file is said to be, and for the
    /// usual "application/octet-stream" that's ".bin": README would become README.bin.
    private static let bytes = "binary/octet-stream"

    /// Sends one file with a device key. Needs no session, so the share extension can use it.
    @discardableResult
    func send(_ data: Data, name: String, key: String) async throws -> SendReply {
        var req = URLRequest(url: url("/api/send", ["name": Self.whole(name)]))
        req.httpMethod = "POST"
        req.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        req.setValue(Self.bytes, forHTTPHeaderField: "Content-Type")
        let (body, http) = try await send(req, upload: .data(data))
        try Self.check(http, body)
        return try Self.decode(body)
    }

    /// The same from a file, so something big isn't held in memory (an extension has little).
    /// `gone` hears how much of it has left, from 0 to 1.
    @discardableResult
    func send(file: URL, name: String, key: String, gone: (@Sendable (Double) -> Void)? = nil) async throws -> SendReply {
        var req = URLRequest(url: url("/api/send", ["name": Self.whole(name)]))
        req.httpMethod = "POST"
        req.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        req.setValue(Self.bytes, forHTTPHeaderField: "Content-Type")
        let (body, http) = try await send(req, upload: .file(file), gone: gone)
        try Self.check(http, body)
        return try Self.decode(body)
    }

    /// Whether this NAS knows a device key, which only the NAS that made it does. It's asked by sending nothing with the key: a
    /// NAS that knows it says that nothing came, and one that doesn't says the key isn't valid. Nil when there's no telling.
    func knows(key: String) async -> Bool? {
        var req = URLRequest(url: url("/api/send"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        req.setValue(Self.bytes, forHTTPHeaderField: "Content-Type")
        do {
            let (body, http) = try await send(req, upload: .data(Data()))
            try Self.check(http, body)
            return nil                  // a NAS that takes nothing for a file isn't one this is known of
        } catch APIError.notSignedIn {
            return false
        } catch APIError.server(status: 400, _), APIError.notAllowed {
            return true                 // the key is looked at first, and what else is wrong only after
        } catch {
            return nil
        }
    }

    /// Follows one upload on its way.
    private final class Follower: NSObject, URLSessionTaskDelegate {
        let gone: @Sendable (Double) -> Void
        init(_ gone: @escaping @Sendable (Double) -> Void) { self.gone = gone }

        func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64, totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
            guard totalBytesExpectedToSend > 0 else { return }
            gone(min(1, Double(totalBytesSent) / Double(totalBytesExpectedToSend)))
        }
    }

    func removeDeviceKey(_ id: Int) async throws {
        let (body, http) = try await send(request("/api/phone/\(id)", method: "DELETE"))
        try Self.check(http, body)
    }

    // ---------------------------------------------------------------- photos

    func photoTimeline(page: Int = 1) async throws -> PhotoPage { try await get("/api/photos/timeline", ["page": String(page)]) }
    func photoSearch(_ text: String) async throws -> PhotoSearch { try await get("/api/photos", ["q": text]) }
    func nasPhotos(page: Int = 1) async throws -> NasPhotos { try await get("/api/photos/nas", ["page": String(page)]) }

    func immichThumbURL(_ id: String, preview: Bool = false) -> URL {
        url("/api/immich/thumb/\(id)", ["size": preview ? "preview" : "thumbnail"])
    }

    func immichVideoURL(_ id: String) -> URL { url("/api/immich/video/\(id)") }

    // ---------------------------------------------------------------- music

    func albums(artist: String = "") async throws -> Albums {
        try await get("/api/music/albums", artist.isEmpty ? [:] : ["artist": artist])
    }

    func recentAlbums(limit: Int = 24) async throws -> [Album] { try await get("/api/music/recent", ["limit": String(limit)]) }
    func playlists() async throws -> [Playlist] { try await get("/api/music/playlists") }

    func tracks(artist: String? = nil, album: String? = nil) async throws -> [Item] {
        var p: [String: String] = [:]
        if let artist { p["artist"] = artist }
        if let album { p["album"] = album }
        return try await get("/api/music/tracks", p)
    }

    // ---------------------------------------------------------------- video

    func playInfo(_ id: Int) async throws -> PlayInfo { try await get("/api/play/\(id)") }

    /// For what iOS can't play as it is: the NAS repackages or converts it, and `url` is the HLS playlist.
    func startPlay(_ id: Int, at: Double = 0, height: Int? = nil) async throws -> PlaySession {
        try await call("/api/play/\(id)/start", method: "POST", json: PlayStart(at: at, height: height))
    }

    /// Every 30 seconds while a session plays, and with `stop` at the end.
    func keepPlaying(_ session: String, paused: Bool = false, stop: Bool = false) async throws {
        let _: Ok = try await call("/api/play/s/\(session)", method: "POST", json: ["paused": paused, "stop": stop])
    }

    func playlistURL(_ session: PlaySession) -> URL {
        URL(string: session.url, relativeTo: base)?.absoluteURL ?? base
    }

    // ---------------------------------------------------------------- the plumbing

    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        d.dateDecodingStrategy = .custom { decoder in
            let text = try decoder.singleValueContainer().decode(String.self)
            guard let date = Dates.parse(text) else {
                throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Not a date: \(text)"))
            }
            return date
        }
        return d
    }()

    private static let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        return e
    }()

    func url(_ path: String, _ params: [String: String] = [:]) -> URL {
        var parts = URLComponents(url: base, resolvingAgainstBaseURL: false)!
        // Each piece of the path is escaped, so a # or ? in a name stays part of the name
        parts.percentEncodedPath = path.split(separator: "/", omittingEmptySubsequences: false)
            .map { $0.addingPercentEncoding(withAllowedCharacters: Self.pathPiece) ?? String($0) }.joined(separator: "/")
        if !params.isEmpty {
            parts.percentEncodedQuery = params.sorted { $0.key < $1.key }
                .map { "\($0.key)=\($0.value.addingPercentEncoding(withAllowedCharacters: Self.queryValue) ?? "")" }.joined(separator: "&")
        }
        return parts.url!
    }

    private static let pathPiece = CharacterSet.urlPathAllowed.subtracting(CharacterSet(charactersIn: "/;?#"))
    /// Letters, digits and -._~ only: a + or & in a file's name must not be read as a space or a new field.
    private static let queryValue = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-._~"))

    /// Whether it's a page that asks just now, as some do again and again while they're open, and not somebody
    /// who pressed something. Whatever somebody asks holds off what the NAS does in its quiet minutes:
    /// thumbnails, faces, photo search. A Nasby that doesn't know the header pays it no heed.
    @TaskLocal private static var isAskedByItself = false

    /// Whatever `ask` reads from the NAS is asked by the page itself. A change is always somebody's.
    nonisolated(nonsending) static func byItself<T>(_ ask: nonisolated(nonsending) () async throws -> T) async rethrows -> T {
        try await $isAskedByItself.withValue(true, operation: ask)
    }

    func request(_ path: String, _ params: [String: String] = [:], method: String = "GET") -> URLRequest {
        var req = authorized(url(path, params))
        req.httpMethod = method
        if Self.isAskedByItself, method == "GET" {
            req.setValue("1", forHTTPHeaderField: "X-Nasby-By-Itself")
        }
        return req
    }

    /// `within` is for what the NAS has to ask somebody else for, who may keep it waiting. It gives up
    /// on them by itself and says so, which is worth more than having given up on the NAS before.
    func get<T: Decodable>(_ path: String, _ params: [String: String] = [:], within seconds: TimeInterval? = nil) async throws -> T {
        var req = request(path, params)
        if let seconds { req.timeoutInterval = seconds }
        let (data, http) = try await read(req)
        try Self.check(http, data)
        return try Self.decode(data)
    }

    /// `within` is for what the NAS answers only once it's done, see `act` in NasbyClient+Pages.
    func call<T: Decodable>(_ path: String, method: String, json: some Encodable, within seconds: TimeInterval? = nil) async throws -> T {
        var req = request(path, method: method)
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try Self.encoder.encode(json)
        let (data, http) = if let seconds { try await sendAndWait(req, atMost: seconds) } else { try await send(req) }
        try Self.check(http, data)
        return try Self.decode(data)
    }

    enum Upload {
        case data(Data)
        case file(URL)
    }

    func send(_ req: URLRequest, upload: Upload? = nil, gone: (@Sendable (Double) -> Void)? = nil) async throws -> (Data, HTTPURLResponse) {
        try await inWords { try await self.exchange(req, upload: upload, over: self.session, gone: gone) }
    }

    private func inWords<T: Sendable>(_ work: () async throws -> T) async throws -> T {
        do {
            return try await work()
        } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw APIError.unreachable(words(for: e))
        }
    }

    private func exchange(_ req: URLRequest, upload: Upload? = nil, over line: URLSession,
                          gone: (@Sendable (Double) -> Void)? = nil) async throws -> (Data, HTTPURLResponse) {
        let (data, reply): (Data, URLResponse)
        switch upload {
        case .data(let d): (data, reply) = try await line.upload(for: req, from: d)
        case .file(let f): (data, reply) = try await line.upload(for: req, fromFile: f, delegate: gone.map(Follower.init))
        case nil: (data, reply) = try await line.data(for: req)
        }
        guard let http = reply as? HTTPURLResponse else { throw APIError.notNasby }
        if http.statusCode == 401, let again = try await renewed(req) { return try await exchange(again, upload: upload, over: line, gone: gone) }
        return (data, http)
    }

    /// An answer that's read as it comes.
    private func bytes(for req: URLRequest) async throws -> (URLSession.AsyncBytes, HTTPURLResponse) {
        let (bytes, reply) = try await session.bytes(for: req)
        guard let http = reply as? HTTPURLResponse else { throw APIError.notNasby }
        guard http.statusCode == 401, let again = try await renewed(req) else { return (bytes, http) }
        bytes.task.cancel()
        return try await self.bytes(for: again)
    }

    /// A request that the NAS turned down, with the sign-in this iPhone has got since. Whatever was asked while the owner's password was being
    /// changed would otherwise end a session that goes on. Nil when there's no other sign-in to ask with.
    private func renewed(_ req: URLRequest) async throws -> URLRequest? {
        guard let was = req.value(forHTTPHeaderField: "Cookie"), req.url?.path != Self.passwordPath else { return nil }
        while renews.value { try await Task.sleep(for: .milliseconds(40)) }
        guard let now = authorized(base).value(forHTTPHeaderField: "Cookie"), now != was else { return nil }
        var again = req
        again.setValue(now, forHTTPHeaderField: "Cookie")
        return again
    }

    /// `send`, for what somebody is waiting to see. A NAS that was switched off, or left behind with
    /// the Wi-Fi at home, says nothing at all, and the half minute a request is given is a long time
    /// to watch a wheel turn. So when there's no answer after a few seconds the NAS is asked whether
    /// it's there, which it says at once whatever else it's at: only then is it waited for. If the
    /// answer never comes after all, that's about this one question, and not a NAS that's gone.
    func read(_ req: URLRequest) async throws -> (Data, HTTPURLResponse) {
        try await letOptionsGoFirst(req)
        let isThere = Locked(false)
        return try await withThrowingTaskGroup(of: (Data, HTTPURLResponse)?.self) { group in
            defer { group.cancelAll() }
            group.addTask {
                try await self.inWords {
                    do {
                        return try await self.exchange(req, over: self.session)
                    } catch let e as URLError where e.code == .timedOut && isThere.value {
                        throw APIError.server(status: 504, message: self.words(for: e))
                    }
                }
            }
            group.addTask {
                try await Task.sleep(for: .seconds(self.patience))
                guard await self.isThere(within: self.patience) else { throw APIError.unreachable("Your Nasby isn't answering.") }
                isThere.value = true
                return nil
            }
            while let first = try await group.next() {
                if let first { return first }
            }
            throw CancellationError()
        }
    }

    /// `send`, for what the NAS only answers for once all of it is done: a thousand files moved one by
    /// one, from one drive to another by copying them. The half minute every other request is given
    /// would give up on work that's going well, and the NAS would go on with it all the same. While
    /// it's at it, it's asked now and then whether it's still there, which it answers at once: one
    /// that has been switched off, or left behind, is given up on within the minute.
    func sendAndWait(_ req: URLRequest, atMost seconds: TimeInterval, asking every: Duration = .seconds(15)) async throws -> (Data, HTTPURLResponse) {
        var req = req
        req.timeoutInterval = seconds           // a request's own limit counts for more than the session's
        let work = req
        return try await withThrowingTaskGroup(of: (Data, HTTPURLResponse).self) { group in
            defer { group.cancelAll() }
            group.addTask {
                do {
                    return try await self.exchange(work, over: self.session)
                } catch let e as URLError {
                    switch e.code {
                    case .cancelled: throw CancellationError()
                    case .timedOut, .networkConnectionLost: throw Self.leftAtIt
                    default: throw APIError.unreachable(self.words(for: e))
                    }
                }
            }
            group.addTask {
                var silent = 0
                while silent < 2 {
                    try await Task.sleep(for: every)
                    silent = await self.isThere(within: 10) ? 0 : silent + 1
                }
                throw Self.leftAtIt
            }
            guard let first = try await group.next() else { throw CancellationError() }
            return first
        }
    }

    /// A page reads again as soon as one of its options is changed, and some of them the NAS goes by
    /// itself (which pictures are hidden, how alike copies are). So what's read while a change is on
    /// its way waits for it, for a few seconds at most.
    private func letOptionsGoFirst(_ req: URLRequest) async throws {
        guard sendsOptions.value, req.url?.path != "/api/prefs" else { return }
        let most = ContinuousClock.now + .seconds(3)
        while sendsOptions.value, .now < most { try await Task.sleep(for: .milliseconds(40)) }
    }

    private func isThere(within seconds: TimeInterval) async -> Bool {
        var req = URLRequest(url: url("/api/health"))
        req.timeoutInterval = seconds
        return (try? await askHealth(req))?.1.statusCode == 200
    }

    /// Over a connection made for it. On one of the others the question would wait for what's being
    /// fetched there, or go nowhere: one can be dead since the iPhone changed from one network to another.
    private func askHealth(_ req: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let line = isGiven ? session : URLSession(configuration: Self.configuration())
        defer { if !isGiven { line.finishTasksAndInvalidate() } }
        return try await exchange(req, over: line)
    }

    /// The NAS had been asked and wasn't heard again: it may do it all the same.
    private static let leftAtIt = APIError.unreachable("Nasby took too long to answer. It may still be working on it, so look again in a while.")

    /// iOS finds no way to the NAS. It says the same when Nasby may not use the network at home: it asks about that
    /// once, and after a no it just lets nothing through.
    var noNetwork: String {
        "This \(ThisDevice.name) isn't connected to a network."
            + (isAtHome ? " If it is, allow Nasby in this \(ThisDevice.name)'s Settings → Apps → Nasby → Local Network." : "")
    }

    private func words(for e: URLError) -> String {
        switch e.code {
        case .notConnectedToInternet, .dataNotAllowed: noNetwork
        case .timedOut: "Nasby took too long to answer."
        case .cannotFindHost, .dnsLookupFailed: "Nothing was found at that address."
        case .cannotConnectToHost, .networkConnectionLost: "Nasby didn't answer at that address."
        case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot:
            "A secure connection couldn't be made. If your Nasby uses http, start the address with http://"
        default: e.localizedDescription
        }
    }

    private struct Refusal: Decodable {
        var detail: String?
        var needsCode: Bool?
        var needsPassword: Bool?
        /// Beside the 409 of the photo backup: see `APIError.backupFolder`.
        var gone: Bool?

        /// Of a value the NAS won't look at at all (a search that's too long, a number that isn't one): FastAPI
        /// refuses that itself, with a list of what's wrong.
        private struct Unfit: Decodable {
            struct Limits: Decodable { var maxLength: Int? }
            var type: String?
            var msg: String?
            var ctx: Limits?

            var words: String? {
                if type == "string_too_long", let most = ctx?.maxLength { return "That's too long. Use \(most.formatted()) characters at most." }
                return msg?.isEmpty == false ? msg : nil
            }
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            detail = (try? c.decode(String.self, forKey: .detail)) ?? (try? c.decode([Unfit].self, forKey: .detail))?.first?.words
            needsCode = try? c.decode(Bool.self, forKey: .needsCode)
            needsPassword = try? c.decode(Bool.self, forKey: .needsPassword)
            gone = try? c.decode(Bool.self, forKey: .gone)
        }

        enum CodingKeys: String, CodingKey { case detail, needsCode, needsPassword, gone }
    }

    static func check(_ http: HTTPURLResponse, _ data: Data) throws {
        guard !(200..<300).contains(http.statusCode) else { return }
        let said = (try? decoder.decode(Refusal.self, from: data)) ?? Refusal()
        let detail = said.detail
        switch http.statusCode {
        // Nasby always says why. These two without a word are from something else at its address:
        // another device on somebody else's network, or a proxy in front of the NAS. A sign-in isn't
        // to be thrown away for that, nor a kept file.
        case 401 where detail == nil, 404 where detail == nil:
            throw APIError.unreachable("Something else answered at your Nasby's address.")
        // It has no password to know anyone by: it's starting, and can't read its settings yet (or
        // it's brand new). That doesn't end a sign-in either.
        case 401 where said.needsPassword == true:
            throw APIError.unreachable("Your Nasby isn't ready yet. Try again in a moment.")
        case 401: throw APIError.notSignedIn
        case 403: throw APIError.notAllowed(detail ?? "Your account can't do that.")
        case 404: throw APIError.notFound(detail ?? "That isn't there any more.")
        // Nor is this the NAS's: a proxy or a tunnel in front of it has a limit of its own
        case 413 where detail == nil: throw APIError.server(status: 413, message: "Something on the way to your NAS doesn't let files this big through.")
        case 409 where said.gone != nil: throw APIError.backupFolder(isGone: said.gone == true, message: detail ?? "That folder isn't there any more.")
        case 429: throw APIError.lockedOut(detail ?? "Too many tries. Wait a little.")
        default: throw APIError.server(status: http.statusCode, message: detail ?? "Nasby had a problem (\(http.statusCode)).")
        }
    }

    static func decode<T: Decodable>(_ data: Data) throws -> T {
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            #if DEBUG
            print("Nasby reply didn't fit \(T.self): \(error)")
            #endif
            throw APIError.notNasby
        }
    }
}

struct Ok: Codable, Sendable {
    var ok: Bool
}

private struct NewFolder: Encodable {
    var path: String
    var name: String
    var there: Bool?
    var parents: Bool
}

private struct FileRename: Encodable {
    var itemId: Int?
    var path: String?
    var name: String
}

private struct FileMove: Encodable {
    var itemIds: [Int]
    var folders: [String]
    var to: String?
}

private struct PlayStart: Encodable {
    var at: Double
    var height: Int?
}

enum BrowseSort: String, Sendable, CaseIterable {
    case name, newest, oldest, largest
}

/// Files under each other, or as pictures beside each other.
enum BrowseLayout: String, Sendable { case list, grid }

/// What to search for. Empty fields are left out of the request.
struct SearchQuery: Sendable, Hashable {
    enum Sort: String, Sendable, Hashable {
        case relevance, newest, oldest, largest, smallest, name
    }

    var text = ""
    var kind = ""
    var category = ""
    var tag = ""
    var docType = ""
    var correspondent = ""
    var folder = ""
    /// Only photos with this person in them, whose name, when they have one, goes on the page.
    var person: Int?
    var personName = ""
    var sort: Sort = .relevance
    var limit = 60
    var offset = 0

    /// The tags a search is narrowed by, kept as the NAS takes them: one after another with commas.
    /// A file has to carry every one of them, which is also what the NAS's counts beside each tag mean.
    var tags: [String] {
        get { Self.names(in: tag) }
        set { tag = newValue.joined(separator: ",") }
    }

    /// The tags or the senders in one line, as the NAS parts them (`_csv` in app/nasby/routes/common.py). One
    /// can hold a comma of its own ("Acme, Inc."): a comma with a space after it, or nothing, is part of the
    /// name, and only a bare one stands between two. A long name is cut to fit when the NAS keeps it, and
    /// what's left can end in a space, so they stay just as they came.
    static func names(in line: String) -> [String] {
        let all = Array(line)
        var names: [String] = [], now = ""
        for (i, letter) in all.enumerated() {
            if letter == ",", i + 1 < all.count, all[i + 1] != " ", all[i + 1] != "," {
                names.append(now)
                now = ""
            } else {
                now.append(letter)
            }
        }
        return (names + [now]).filter { !$0.allSatisfy { $0 == "," || $0.isWhitespace } }
    }

    /// This search for other words, still narrowed to what it was. The best matches come first where
    /// there are words to match, the newest files where there are none.
    func looking(for words: String) -> SearchQuery {
        var q = self
        (q.text, q.sort, q.offset) = (words, words.isEmpty ? .newest : .relevance, 0)
        return q
    }

    var filterParams: [String: String] {
        ["q": text, "kind": kind, "category": category, "tag": tag, "doc_type": docType, "correspondent": correspondent,
         "folder": folder, "person": person.map(String.init) ?? ""].filter { !$0.value.isEmpty }
    }

    var params: [String: String] {
        var p = filterParams
        p["sort"] = sort.rawValue
        p["limit"] = String(limit)
        if offset > 0 { p["offset"] = String(offset) }
        return p
    }
}

/// The ways Nasby writes a moment or a day.
enum Dates {
    static func parse(_ text: String) -> Date? {
        if text.count == 10 { return day(text) }
        if let d = try? Date(text, strategy: withFraction) { return d }
        if let d = try? Date(text, strategy: plain) { return d }
        return clock(text)
    }

    /// A moment with no zone at all (a photo's own clock), as this iPhone's time. Worked out by the
    /// calendar, like `day`: when clocks go forward an hour is skipped, a formatter has no answer for
    /// a moment in it, and one photo with such a date would cost the whole reply.
    static func clock(_ text: String, in zone: TimeZone = .current) -> Date? {
        guard text.count >= 19, let mark = text.dropFirst(10).first, mark == "T" || mark == " ",
              let day = numbers(text.prefix(10), "-", [4, 2, 2]) else { return nil }
        let time = text.dropFirst(11).split(separator: ".", maxSplits: 1, omittingEmptySubsequences: false)
        guard let clock = numbers(time[0], ":", [2, 2, 2]), clock[0] < 24, clock[1] < 60, clock[2] < 60 else { return nil }
        var fraction = 0.0
        if time.count == 2 {
            guard !time[1].isEmpty, time[1].allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
            fraction = Double("0." + time[1]) ?? 0
        }
        return moment(day, clock, in: zone)?.addingTimeInterval(fraction)
    }

    /// "2026-09-06" as its three numbers, each written with as many digits as it should be.
    private static func numbers(_ text: Substring, _ mark: Character, _ digits: [Int]) -> [Int]? {
        let parts = text.split(separator: mark, omittingEmptySubsequences: false)
        guard parts.map(\.count) == digits, parts.allSatisfy({ $0.allSatisfy { $0.isASCII && $0.isNumber } }) else { return nil }
        return parts.compactMap { Int($0) }
    }

    private static func moment(_ day: [Int], _ clock: [Int], in zone: TimeZone) -> Date? {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        guard let date = calendar.date(from: DateComponents(year: day[0], month: day[1], day: day[2], hour: clock[0], minute: clock[1], second: clock[2])) else { return nil }
        // The calendar rolls "02-30" over into March: that isn't a day
        let got = calendar.dateComponents([.year, .month, .day], from: date)
        return [got.year, got.month, got.day] == day ? date : nil
    }

    private static let withFraction = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
    private static let plain = Date.ISO8601FormatStyle()

    /// A day ("2026-09-06") as the first moment of it on this iPhone. Worked out by the calendar and
    /// not by a formatter: a formatter has no answer for a day whose midnight doesn't exist (clocks
    /// go forward at 00:00 in Chile, Egypt and Lebanon), and one such date would cost the whole reply.
    static func day(_ text: String, in zone: TimeZone = .current) -> Date? {
        numbers(text[...], "-", [4, 2, 2]).flatMap { moment($0, [0, 0, 0], in: zone) }
    }

    /// A day as the NAS takes one, "2026-09-06": the day it is on this iPhone, by the calendar the
    /// NAS counts in whatever calendar the iPhone itself shows (Buddhist, Persian, Islamic).
    static func dayText(_ date: Date, in zone: TimeZone = .current) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        let c = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }
}

/// A value behind a lock, for the little state a Sendable class keeps.
final class Locked<Value: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: Value

    init(_ value: Value) { stored = value }

    var value: Value {
        get { lock.withLock { stored } }
        set { lock.withLock { stored = newValue } }
        // For a change in place, like `value.append(x)`: read and written back one after the other, another one in between would be lost
        _modify {
            lock.lock()
            defer { lock.unlock() }
            yield &stored
        }
    }
}
