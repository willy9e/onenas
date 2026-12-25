import Foundation

/// Talks to one OneNAS. Safe to use from any task.
///
/// The session is a cookie on the web; here its token is kept by the app (in the Keychain) and sent
/// as a `Cookie` header. No `Origin` header is ever sent: OneNAS refuses changes that carry one from
/// another site.
final class OneNASClient: Sendable {
    static let cookieName = "onenas_session"

    let base: URL
    private let session: URLSession
    /// `session` was given, by a test that answers what's sent over it.
    private let isGiven: Bool
    /// How long a page's request goes unanswered before the NAS is asked whether it's there, and how
    /// long it's given to say so, in seconds.
    private let patience: TimeInterval
    private let tokenBox: Locked<String?>

    /// An option that was just changed is on its way to the NAS.
    let sendsOptions = Locked(false)

    /// The session token, once signed in. Save it in the Keychain to stay signed in.
    var token: String? {
        get { tokenBox.value }
        set { tokenBox.value = newValue }
    }

    init(base: URL, token: String? = nil, session: URLSession? = nil, patience: TimeInterval = 4) {
        self.base = base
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
        return "OneNAS-iOS/\(v)"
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

    // ---------------------------------------------------------------- signing in

    /// Whether there's a OneNAS at this address. Asked without the session: the address may be
    /// mistyped, or on another network somebody else's, and neither gets to see it.
    func health() async throws -> Health {
        let (data, http) = try await Self.inWords { try await self.askHealth(URLRequest(url: self.url("/api/health"))) }
        guard http.statusCode == 200 else { throw APIError.notOneNAS }
        return try Self.decode(data)
    }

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
        guard let t = Self.sessionToken(in: http) else { throw APIError.notOneNAS }
        token = t
    }

    func logout() async {
        let _: Ok? = try? await call("/api/logout", method: "POST", json: [String: String]())
        token = nil
    }

    static func sessionToken(in http: HTTPURLResponse) -> String? {
        guard let url = http.url, let fields = http.allHeaderFields as? [String: String] else { return nil }
        return HTTPCookie.cookies(withResponseHeaderFields: fields, for: url).first { $0.name == cookieName }?.value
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

    /// A request for one of this OneNAS's addresses, carrying the session. For images, downloads and
    /// anything else read as bytes.
    func authorized(_ url: URL) -> URLRequest {
        var req = URLRequest(url: url)
        if let token { req.setValue("\(Self.cookieName)=\(token)", forHTTPHeaderField: "Cookie") }
        return req
    }

    /// The session as a cookie, for `AVURLAsset`'s `AVURLAssetHTTPCookiesKey`.
    var sessionCookie: HTTPCookie? {
        guard let token, let host = base.host else { return nil }
        return HTTPCookie(properties: [.name: Self.cookieName, .value: token, .domain: host, .path: "/"])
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
        // One byte of it, and not the first: the NAS takes that for the file being opened, and says so
        // in its log.
        req.setValue("bytes=1-1", forHTTPHeaderField: "Range")
        do {
            let (bytes, reply) = try await session.bytes(for: req)
            // Something on the way may not know of parts, and send all of it
            defer { bytes.task.cancel() }
            guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
            guard http.statusCode != 416 else { return nil }
            if !(200..<300).contains(http.statusCode) {
                var why = Data()
                for try await byte in bytes.prefix(1 << 12) { why.append(byte) }
                try Self.check(http, why)
            }
            return http
        } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw APIError.unreachable(Self.words(for: e))
        }
    }

    /// Fetches to a temporary file, which the caller moves to where it should live. `sparing` is for
    /// what nobody has just asked for: it isn't fetched over mobile data, and says so with `WaitsForWiFi`.
    func download(_ url: URL, expecting size: Int64? = nil, into folder: URL? = nil, sparing: Bool = false,
                  progress: (@MainActor @Sendable (Double) -> Void)? = nil) async throws -> URL {
        do {
            var req = authorized(url)
            if sparing { (req.allowsExpensiveNetworkAccess, req.allowsConstrainedNetworkAccess) = (false, false) }
            let (bytes, reply) = try await session.bytes(for: req)
            guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
            if !(200..<300).contains(http.statusCode) {
                // Not the file but why there isn't one, in a few words
                var why = Data()
                for try await byte in bytes.prefix(1 << 12) { why.append(byte) }
                try Self.check(http, why)
            }
            let total = size ?? (http.expectedContentLength > 0 ? http.expectedContentLength : nil)
            let tmp = (folder ?? FileManager.default.temporaryDirectory).appendingPathComponent(UUID().uuidString)
            FileManager.default.createFile(atPath: tmp.path, contents: nil)
            let out = try FileHandle(forWritingTo: tmp)
            defer { try? out.close() }
            do {
                var buffer = Data(capacity: 1 << 16)
                var done: Int64 = 0
                var told = 0.0
                for try await byte in bytes {
                    buffer.append(byte)
                    if buffer.count >= 1 << 16 {
                        try out.write(contentsOf: buffer)
                        done += Int64(buffer.count)
                        buffer.removeAll(keepingCapacity: true)
                        if let total, total > 0, let progress, Double(done) / Double(total) - told >= 0.02 {
                            told = Double(done) / Double(total)
                            await progress(min(told, 1))
                        }
                    }
                }
                try out.write(contentsOf: buffer)
            } catch {
                try? FileManager.default.removeItem(at: tmp)
                throw error
            }
            return tmp
        } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            if sparing, e.networkUnavailableReason != nil { throw WaitsForWiFi() }
            throw APIError.unreachable(Self.words(for: e))
        }
    }

    /// There's a way to the NAS, but only over mobile data or in Low Data Mode.
    struct WaitsForWiFi: Error {}

    // ---------------------------------------------------------------- changing files

    @discardableResult
    func newFolder(in path: String, name: String) async throws -> PathReply {
        try await call("/api/fs/folder", method: "POST", json: ["path": path, "name": name])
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
    func upload(_ data: Data, name: String, to path: String) async throws -> PathReply {
        var req = request("/api/fs/upload", ["path": path, "name": Self.whole(name)], method: "POST")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        let (body, http) = try await send(req, upload: .data(data))
        try Self.check(http, body)
        return try Self.decode(body)
    }

    @discardableResult
    func upload(file: URL, name: String, to path: String) async throws -> PathReply {
        var req = request("/api/fs/upload", ["path": path, "name": Self.whole(name)], method: "POST")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        let (body, http) = try await send(req, upload: .file(file))
        try Self.check(http, body)
        return try Self.decode(body)
    }

    /// A file's address gives its name back taken apart, "ü" as a "u" and its dots. The NAS would keep it like
    /// that, and not find it by the name that's typed.
    private static func whole(_ name: String) -> String { name.precomposedStringWithCanonicalMapping }

    /// The request for an upload, for a background session to carry.
    func uploadRequest(name: String, to path: String) -> URLRequest {
        var req = request("/api/fs/upload", ["path": path, "name": Self.whole(name)], method: "POST")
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
    /// thumbnails, faces, photo search. A OneNAS that doesn't know the header pays it no heed.
    @TaskLocal private static var isAskedByItself = false

    /// Whatever `ask` reads from the NAS is asked by the page itself. A change is always somebody's.
    nonisolated(nonsending) static func byItself<T>(_ ask: nonisolated(nonsending) () async throws -> T) async rethrows -> T {
        try await $isAskedByItself.withValue(true, operation: ask)
    }

    func request(_ path: String, _ params: [String: String] = [:], method: String = "GET") -> URLRequest {
        var req = authorized(url(path, params))
        req.httpMethod = method
        if Self.isAskedByItself, method == "GET" { req.setValue("1", forHTTPHeaderField: "X-OneNAS-By-Itself") }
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

    /// `within` is for what the NAS answers only once it's done, see `act` in OneNASClient+Pages.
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
        try await Self.inWords { try await self.exchange(req, upload: upload, over: self.session, gone: gone) }
    }

    private static func inWords<T: Sendable>(_ work: () async throws -> T) async throws -> T {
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
        guard let http = reply as? HTTPURLResponse else { throw APIError.notOneNAS }
        return (data, http)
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
                try await Self.inWords {
                    do {
                        return try await self.exchange(req, over: self.session)
                    } catch let e as URLError where e.code == .timedOut && isThere.value {
                        throw APIError.server(status: 504, message: Self.words(for: e))
                    }
                }
            }
            group.addTask {
                try await Task.sleep(for: .seconds(self.patience))
                guard await self.isThere(within: self.patience) else { throw APIError.unreachable("Your OneNAS isn't answering.") }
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
                    default: throw APIError.unreachable(Self.words(for: e))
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
    private static let leftAtIt = APIError.unreachable("OneNAS took too long to answer. It may still be working on it, so look again in a while.")

    private static func words(for e: URLError) -> String {
        switch e.code {
        case .notConnectedToInternet, .dataNotAllowed: "This iPhone isn't connected to a network."
        case .timedOut: "OneNAS took too long to answer."
        case .cannotFindHost, .dnsLookupFailed: "Nothing was found at that address."
        case .cannotConnectToHost, .networkConnectionLost: "OneNAS didn't answer at that address."
        case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot:
            "A secure connection couldn't be made. If your OneNAS uses http, start the address with http://"
        default: e.localizedDescription
        }
    }

    private struct Refusal: Decodable {
        var detail: String?
        var needsCode: Bool?
        var needsPassword: Bool?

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
        }

        enum CodingKeys: String, CodingKey { case detail, needsCode, needsPassword }
    }

    static func check(_ http: HTTPURLResponse, _ data: Data) throws {
        guard !(200..<300).contains(http.statusCode) else { return }
        let said = (try? decoder.decode(Refusal.self, from: data)) ?? Refusal()
        let detail = said.detail
        switch http.statusCode {
        // OneNAS always says why. These two without a word are from something else at its address:
        // another device on somebody else's network, or a proxy in front of the NAS. A sign-in isn't
        // to be thrown away for that, nor a kept file.
        case 401 where detail == nil, 404 where detail == nil:
            throw APIError.unreachable("Something else answered at your OneNAS's address.")
        // It has no password to know anyone by: it's starting, and can't read its settings yet (or
        // it's brand new). That doesn't end a sign-in either.
        case 401 where said.needsPassword == true:
            throw APIError.unreachable("Your OneNAS isn't ready yet. Try again in a moment.")
        case 401: throw APIError.notSignedIn
        case 403: throw APIError.notAllowed(detail ?? "Your account can't do that.")
        case 404: throw APIError.notFound(detail ?? "That isn't there any more.")
        case 429: throw APIError.lockedOut(detail ?? "Too many tries. Wait a little.")
        default: throw APIError.server(status: http.statusCode, message: detail ?? "OneNAS had a problem (\(http.statusCode)).")
        }
    }

    static func decode<T: Decodable>(_ data: Data) throws -> T {
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            #if DEBUG
            print("OneNAS reply didn't fit \(T.self): \(error)")
            #endif
            throw APIError.notOneNAS
        }
    }
}

struct Ok: Codable, Sendable {
    var ok: Bool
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

    /// The tags or the senders in one line, as the NAS parts them (`_csv` in app/onenas/routes/common.py). One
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

/// The ways OneNAS writes a moment or a day.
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
    }
}
