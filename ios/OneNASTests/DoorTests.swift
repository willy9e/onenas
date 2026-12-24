import XCTest
@testable import OneNAS

/// Who gets to see the sign-in, and whose word ends it. No server needed: the replies are made here.
final class DoorTests: XCTestCase {
    /// Answers every request with the one reply it's given, and keeps what was asked.
    private final class Answering: URLProtocol {
        static let reply = Locked<(status: Int, body: String)>((200, ""))
        static let asked = Locked<[URLRequest]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            Self.asked.value.append(request)
            let reply = Self.reply.value
            guard let url = request.url,
                  let http = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(reply.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    /// A client that's signed in to whatever gives this reply.
    private func client(_ status: Int, _ body: String) -> OneNASClient {
        Answering.reply.value = (status, body)
        Answering.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Answering.self]
        return OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func problem(_ work: () async throws -> Void) async -> APIError? {
        do {
            try await work()
            return nil
        } catch {
            return error as? APIError
        }
    }

    /// Whether there's a OneNAS at an address is asked before anything is shown to it.
    func testLookingForTheNASDoesNotShowTheSession() async throws {
        let c = client(200, #"{"ok": true, "version": "0.23.9"}"#)
        _ = try await c.health()
        XCTAssertEqual(Answering.asked.value.map(\.url?.path), ["/api/health"])
        XCTAssertNil(Answering.asked.value.first?.value(forHTTPHeaderField: "Cookie"))
        // What's asked of a OneNAS after that does
        _ = await problem { _ = try await c.config() }
        XCTAssertEqual(Answering.asked.value.last?.value(forHTTPHeaderField: "Cookie"), "onenas_session=abc")
        // A router's own page, a missing one, one that wants a password
        for (status, body) in [(200, "<html></html>"), (404, ""), (401, "")] {
            let other = client(status, body)
            let why = await problem { _ = try await other.health() }
            XCTAssertEqual(why, .notOneNAS, "\(status)")
        }
    }

    private func isUnreachable(_ e: APIError?) -> Bool {
        if case .unreachable = e { true } else { false }
    }

    /// On somebody else's network the NAS's address can be another device's, which may ask for a
    /// password of its own: that doesn't end the session with the NAS.
    func testOnlyTheNASEndsTheSession() async {
        let nas = client(401, #"{"detail": "Please sign in", "needs_password": false}"#)
        var why = await problem { _ = try await nas.config() }
        XCTAssertEqual(why, .notSignedIn)
        for body in ["", "<html><title>Router</title></html>", #"{"error": "unauthorized"}"#] {
            let other = client(401, body)
            why = await problem { _ = try await other.config() }
            XCTAssertTrue(isUnreachable(why), "\(String(describing: why)) for \(body)")
        }
        // While it starts the NAS has no password to compare with, and tells nobody from anybody
        let starting = client(401, #"{"detail": "Create a password first", "needs_password": true}"#)
        why = await problem { _ = try await starting.config() }
        XCTAssertTrue(isUnreachable(why), "\(String(describing: why))")
    }

    /// A kept file is forgotten when the NAS says it's gone. A page that isn't there on something
    /// else doesn't say that.
    func testOnlyTheNASSaysAFileIsGone() async {
        let nas = client(404, #"{"detail": "Not Found"}"#)
        var why = await problem { _ = try await nas.item(7) }
        XCTAssertEqual(why, .notFound("Not Found"))
        let other = client(404, "<h1>404</h1>")
        why = await problem { _ = try await other.item(7) }
        XCTAssertTrue(isUnreachable(why), "\(String(describing: why))")
    }

    /// A download has the file for its reply, or the reason there is none.
    func testADownloadSaysWhyItCouldNot() async throws {
        let gone = client(404, #"{"detail": "no such file"}"#)
        var why = await problem { _ = try await gone.download(gone.fileURL(7)) }
        XCTAssertEqual(why, .notFound("no such file"))
        let over = client(401, #"{"detail": "Please sign in", "needs_password": false}"#)
        why = await problem { _ = try await over.download(over.fileURL(7)) }
        XCTAssertEqual(why, .notSignedIn)
        let c = client(200, "Hale Navy")
        let file = try await c.download(c.fileURL(7))
        defer { try? FileManager.default.removeItem(at: file) }
        XCTAssertEqual(try String(contentsOf: file, encoding: .utf8), "Hale Navy")
    }

    /// Where the password and the sign-in could be read on the way.
    func testWhichAddressesAreInTheClear() throws {
        for safe in ["http://192.168.1.10:8484", "http://10.0.0.5", "http://172.20.1.1", "http://100.101.102.103:8484", "http://169.254.3.4", "http://127.0.0.1:8484",
                     "http://nas:8484", "http://NAS.local", "http://nas.tail1234.ts.net", "http://localhost:8484",
                     "http://[::1]:8484", "http://[fe80::1]:8484", "http://[fd7a:115c:a1e0::1]:8484",
                     "https://nas.example.com", "https://8.8.8.8", "https://[2001:db8::1]:8484"] {
            XCTAssertFalse(Session.isExposed(try XCTUnwrap(OneNASClient.address(from: safe), safe)), safe)
        }
        for open in ["http://nas.example.com", "nas.example.com:8484", "http://8.8.8.8:8484", "http://172.32.1.1", "http://100.128.0.1",
                     "http://[2001:db8::1]:8484", "http://[2a00:1450::8]"] {
            XCTAssertTrue(Session.isExposed(try XCTUnwrap(OneNASClient.address(from: open), open)), open)
        }
    }

    /// A screen that asks twice shows what the last question brings, whichever is answered first.
    func testOnlyTheLastQuestionCounts() {
        var round = Round()
        let first = round.ask(), second = round.ask()
        XCTAssertFalse(round.isLast(first))
        XCTAssertTrue(round.isLast(second))
        // The last one called off: the one before it is the last again
        round.takeBack(second)
        XCTAssertTrue(round.isLast(first))
        // One called off after another was asked changes nothing
        let third = round.ask(), fourth = round.ask()
        round.takeBack(third)
        XCTAssertTrue(round.isLast(fourth))
    }

    // ---------------------------------------------------------------- work that takes its time

    /// A NAS that needs a moment for its work and says meanwhile that it's there, until it's gone.
    private final class Working: URLProtocol {
        static let gone = Locked(false)
        static let knocks = Locked(0)

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            let knock = request.url?.path == "/api/health"
            if knock { Self.knocks.value += 1 }
            guard !Self.gone.value, request.url?.path != "/api/never" else { return }      // never answered
            nonisolated(unsafe) let me = self                   // nothing else touches it once it's loading
            DispatchQueue.global().asyncAfter(deadline: .now() + (knock ? 0 : 0.5)) {
                guard let url = me.request.url,
                      let http = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: nil) else { return }
                me.client?.urlProtocol(me, didReceive: http, cacheStoragePolicy: .notAllowed)
                me.client?.urlProtocol(me, didLoad: Data("{}".utf8))
                me.client?.urlProtocolDidFinishLoading(me)
            }
        }
    }

    private func working(gone: Bool, limit: TimeInterval) -> (OneNASClient, URLRequest) {
        Working.gone.value = gone
        Working.knocks.value = 0
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Working.self]
        setup.timeoutIntervalForRequest = limit
        let client = OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup), patience: 0.2)
        return (client, URLRequest(url: URL(string: "http://nas:8484/api/fs/move")!))
    }

    func testAPageIsWaitedForWhileTheNASIsThere() async throws {
        let (client, page) = working(gone: false, limit: 30)
        let (_, reply) = try await client.read(page)
        XCTAssertEqual(reply.statusCode, 200)
        XCTAssertEqual(Working.knocks.value, 1)
    }

    func testAPageIsNotWaitedForWhenTheNASSaysNothing() async throws {
        let (client, page) = working(gone: true, limit: 30)
        let from = Date()
        let refused = await problem { _ = try await client.read(page) }
        XCTAssertEqual(refused, .unreachable("Your OneNAS isn't answering."))
        XCTAssertEqual(Working.knocks.value, 1)
        XCTAssertLessThan(Date().timeIntervalSince(from), 5)
    }

    /// The NAS is there, and this one question is never answered: it waits for something itself, a
    /// photo server that hangs. The app once took the whole NAS to be gone for that.
    func testAQuestionThatIsNeverAnsweredIsNotANASThatIsGone() async throws {
        let (client, _) = working(gone: false, limit: 1)
        let refused = await problem { _ = try await client.read(URLRequest(url: URL(string: "http://nas:8484/api/never")!)) }
        XCTAssertEqual(refused, .server(status: 504, message: "OneNAS took too long to answer."))
    }

    func testLongWorkIsWaitedForWhileTheNASIsThere() async throws {
        let (client, move) = working(gone: false, limit: 30)
        let (_, reply) = try await client.sendAndWait(move, atMost: 60, asking: .milliseconds(50))
        XCTAssertEqual(reply.statusCode, 200)
        XCTAssertGreaterThan(Working.knocks.value, 2)
    }

    func testLongWorkIsGivenUpOnceTheNASIsGone() async throws {
        let (client, move) = working(gone: true, limit: 30)
        let from = Date()
        let refused = await problem { _ = try await client.sendAndWait(move, atMost: 2, asking: .milliseconds(50)) }
        guard case .unreachable(let words) = refused else { return XCTFail("\(String(describing: refused))") }
        XCTAssertTrue(words.contains("may still be working on it"), words)      // it had been asked by then
        XCTAssertLessThan(Date().timeIntervalSince(from), 5)
    }
}
