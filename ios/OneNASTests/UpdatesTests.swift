import XCTest
@testable import OneNAS

/// OneNAS's own updates: what an update's progress is read from, and the page's part in one, from the
/// button to the new version.
@MainActor
final class UpdatesTests: XCTestCase {
    /// A NAS that says what it's told to, one answer after another for each address. The last one stays.
    private final class Scripted: URLProtocol {
        /// Nil is a NAS that isn't there.
        static let script = Locked<[String: [String?]]>([:])
        static let asked = Locked<[String]>([])

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url = request.url else { return }
            let name = "\(request.httpMethod ?? "GET") \(url.path)"
            Self.asked.value.append(name)
            var body: String?? = .none
            if var lines = Self.script.value[name], let first = lines.first {
                body = .some(first)
                if lines.count > 1 { lines.removeFirst(); Self.script.value[name] = lines }
            }
            guard case .some(.some(let text)) = body else {
                if case .some(.none) = body { client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)); return }
                answer(url, 404, #"{"detail": "Not found"}"#)
                return
            }
            answer(url, 200, text)
        }

        private func answer(_ url: URL, _ status: Int, _ text: String) {
            guard let http = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"]) else { return }
            client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func session(_ script: [String: [String?]]) -> Session {
        Scripted.script.value = script.merging(["GET /api/health": [#"{"ok": true, "version": "0.23.4"}"#], "GET /api/config": [config("0.23.4")]]) { mine, _ in mine }
        Scripted.asked.value = []
        let setup = OneNASClient.configuration()
        setup.protocolClasses = [Scripted.self]
        return Session(signedInTo: OneNASClient(base: URL(string: "http://updates.test:8484")!, token: "abc", session: URLSession(configuration: setup)))
    }

    private func config(_ version: String) -> String {
        #"{"version": "\#(version)", "me": {"owner": true, "name": "Owner", "role": "owner"}, "immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "update_available": \#(version == "0.23.4"), "update_latest": "v0.24.0"}"#
    }

    private func answer(_ current: String, _ state: String? = nil, _ message: String = "", log: String = "") -> String {
        let status = state.map { #"{"state": "\#($0)", "message": "\#(message)", "tag": "v0.24.0"}"# } ?? "null"
        return #"{"current": "\#(current)", "latest": "v0.24.0", "available": \#(current != "0.24.0"), "notes": "", "checked": null, "error": "", "updater_online": true, "status": \#(status), "log": "\#(log)", "repo": "a/b", "branch": "main", "system": {"auto": true, "done": null, "state": null, "message": "", "at": null}}"#
    }

    private func update(_ state: String?, _ message: String = "", log: String = "") throws -> Updates {
        try OneNASClient.decode(Data(answer("0.23.4", state, message, log: log.replacingOccurrences(of: "\n", with: "\\n")).utf8))
    }

    /// The same numbers as the web app gets out of the same log (updates.ts).
    func testHowFarAnUpdateIs() throws {
        XCTAssertEqual(try update("queued").progress(), .init(percent: 3, stage: .download, words: "Waiting for the updater to start…"))
        XCTAssertEqual(try update("running", "Downloading v0.24.0").progress(), .init(percent: 8, stage: .download, words: "Downloading v0.24.0"))
        XCTAssertEqual(try update("running", "Rebuilding OneNAS").progress(), .init(percent: 12, stage: .build, words: "Building the new version"))
        // Nine of at least eighteen steps over: half way through the building
        let half = (1...9).map { "#\($0) [web \($0)/9] RUN something\n#\($0) \($0 % 2 == 0 ? "CACHED" : "DONE 3.1s")" }.joined(separator: "\n")
        XCTAssertEqual(try update("running", "Rebuilding", log: half).progress().percent, 47)
        XCTAssertEqual(try update("running", "Rebuilding", log: half + "\n#10 exporting to image").progress().percent, 84)
        // Twenty steps named, ten of them over
        let more = half + "\n#20 [web 9/9] COPY\n#20 DONE 0.1s\n#20 DONE 0.1s"
        XCTAssertEqual(try update("running", "Rebuilding", log: more).progress().percent, 47)
        let starting = try update("running", "Rebuilding", log: half + "\n Container onenas-web-1  Recreate").progress()
        XCTAssertEqual(starting, .init(percent: 88, stage: .restart, words: "Restarting OneNAS…"))
        XCTAssertEqual(try update("running", "", log: " Container a  Started\n Container b  Started").progress().percent, 94)
        XCTAssertEqual(try update("running", "", log: half).progress(offline: true).percent, 95)
        XCTAssertEqual(try update("done", "Updated to v0.24.0").progress(), .init(percent: 100, stage: .done, words: "Updated to v0.24.0"))
        XCTAssertEqual(try update("failed", "It didn't build", log: half).progress().stage, .build)
    }

    func testWhatsNewIsPutTogether() throws {
        var u = try update(nil)
        u.notes = "## 0.24.0 - 2026-12-30\n\n### New\n- **One** thing\n  that goes on\n- Another\n\nA line of its own\nand its end.\n\n## 0.23.5 - 2026-12-27\n- Last"
        XCTAssertEqual(u.news.map(\.kind), [.version, .heading, .bullet, .bullet, .text, .version, .bullet])
        XCTAssertEqual(u.news[2].text, "**One** thing that goes on")
        XCTAssertEqual(u.news[4].text, "A line of its own and its end.")
        XCTAssertEqual(String(UpdatePieces.News.marked(u.news[2].text).characters), "One thing that goes on")
        XCTAssertEqual(UpdatePieces.News.version("0.24.0 - 2026-12-30").0, "v0.24.0")
        XCTAssertNotNil(UpdatePieces.News.version("0.24.0 - 2026-12-30").1)
        XCTAssertEqual(UpdatePieces.News.version("Unreleased").0, "Unreleased")
        u.notes = ""
        XCTAssertTrue(u.news.isEmpty)
    }

    /// From the button to the new version: the download, the build, OneNAS away while it restarts, and
    /// back as another version.
    func testAnUpdateFromTheButtonToTheNewVersion() async throws {
        let s = session(["GET /api/updates": [answer("0.23.4"),
                                              answer("0.23.4", "running", "Downloading v0.24.0"),
                                              answer("0.23.4", "running", "Rebuilding OneNAS", log: "#1 a\\n#1 DONE 1s"),
                                              nil, nil,
                                              answer("0.24.0", "running", "Rebuilding OneNAS")],
                         "GET /api/config": [config("0.23.4"), config("0.24.0")],
                         "POST /api/updates/apply": [#"{"ok": true, "tag": "v0.24.0"}"#]])
        let u = Updating(pace: 0.01)
        await u.follow(s)
        XCTAssertEqual(u.now?.available, true)
        XCTAssertTrue(u.hasNews)
        XCTAssertFalse(u.isBusy)

        let round = u.round
        let problem = await u.install(s)
        XCTAssertNil(problem)
        XCTAssertTrue(Scripted.asked.value.contains("POST /api/updates/apply"))
        XCTAssertEqual(u.now?.status?.state, "queued")
        XCTAssertTrue(u.isBusy)
        XCTAssertNotNil(u.began)
        XCTAssertGreaterThan(u.round, round, "the page looks again")

        await u.follow(s)
        XCTAssertEqual(u.now?.status?.state, "done")
        XCTAssertEqual(u.now?.status?.message, "Updated to v0.24.0")
        XCTAssertEqual(u.furthest, 100)
        XCTAssertFalse(u.offline)
        XCTAssertFalse(u.isBusy)
        // The rest of the app hears of the new version, and that there isn't a newer one
        for _ in 0..<100 where s.config?.version != "0.24.0" { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(s.config?.version, "0.24.0")
        XCTAssertEqual(s.config?.updateAvailable, false)
    }

    /// One that fails stops where it got to, and can be tried again.
    func testAnUpdateThatFails() async throws {
        let log = (1...6).map { "#\($0) x\\n#\($0) DONE 1s" }.joined(separator: "\\n")
        let s = session(["GET /api/updates": [answer("0.23.4", "running", "Rebuilding OneNAS", log: log), answer("0.23.4", "failed", "It didn't build")]])
        let u = Updating(pace: 0.01)
        await u.follow(s)
        XCTAssertEqual(u.now?.status?.state, "failed")
        XCTAssertEqual(u.furthest, 35)
        XCTAssertFalse(u.isBusy)
        XCTAssertEqual(u.now?.available, true)
        XCTAssertNil(u.began, "nobody here started it")
    }

    /// A restart is over once OneNAS has been away and answers again.
    func testARestart() async throws {
        let well = #"{"ok": true, "version": "0.23.4"}"#
        let s = session(["GET /api/health": [well, well, nil, nil, well], "POST /api/updates/restart": [#"{"ok": true}"#], "GET /api/updates": [answer("0.23.4")]])
        let u = Updating(pace: 0.05)
        let problem = await u.restart(s)
        XCTAssertNil(problem)
        XCTAssertEqual(u.restart, .back)
        XCTAssertGreaterThanOrEqual(Scripted.asked.value.filter { $0 == "GET /api/health" }.count, 5)
        // Refused by the NAS: the reason, and no waiting
        Scripted.script.value["POST /api/updates/restart"] = nil
        let refused = await u.restart(s)
        XCTAssertEqual(refused, "Not found")
        XCTAssertNil(u.restart)
    }

    func testTheProgramsAreRefreshed() async throws {
        let tools = { (state: String, auto: Bool) in #"{"auto": \#(auto), "done": null, "state": "\#(state)", "message": "Fetching", "at": null}"# }
        let s = session(["GET /api/updates": [answer("0.23.4")], "POST /api/updates/system": [tools("done", false), tools("queued", false)]])
        let u = Updating(pace: 0.01)
        await u.follow(s)
        XCTAssertEqual(u.now?.system?.auto, true)
        var problem = await u.refreshTools(monthly: false, s)
        XCTAssertNil(problem)
        XCTAssertEqual(u.now?.system?.auto, false)
        problem = await u.refreshTools(s)
        XCTAssertNil(problem)
        XCTAssertEqual(u.now?.system?.isBusy, true)
        XCTAssertTrue(u.isBusy)
        // Not taken: it goes back to what it was
        Scripted.script.value["POST /api/updates/system"] = nil
        problem = await u.refreshTools(monthly: true, s)
        XCTAssertNotNil(problem)
        XCTAssertEqual(u.now?.system?.auto, false)
    }

    /// The cards of the page are found by what they're about.
    func testUpdatesAreFoundInSettings() {
        XCTAssertEqual(SettingHit.find("updates").first?.label, "Updates")
        XCTAssertEqual(SettingHit.find("restart").contains { $0.label == "Restart" }, true)
        XCTAssertEqual(SettingHit.find("system tools").first?.label, "System tools")
        let ids = SettingGroup.all.flatMap(\.parts).map { $0.blocks.map(\.id) }
        for blocks in ids { XCTAssertEqual(Set(blocks).count, blocks.count, "\(blocks)") }
    }
}
