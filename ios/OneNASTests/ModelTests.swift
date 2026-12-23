import XCTest
@testable import OneNAS

/// Reading OneNAS's replies and building its addresses. No server needed.
final class ModelTests: XCTestCase {
    func decode<T: Decodable>(_ json: String) throws -> T {
        try OneNASClient.decoder.decode(T.self, from: Data(json.utf8))
    }

    func testAddressFromWhatPeopleType() {
        XCTAssertEqual(OneNASClient.address(from: "192.168.1.10:8484")?.absoluteString, "http://192.168.1.10:8484")
        XCTAssertEqual(OneNASClient.address(from: "  nas.local ")?.absoluteString, "http://nas.local")
        XCTAssertEqual(OneNASClient.address(from: "https://nas.example.com/login?x=1")?.absoluteString, "https://nas.example.com")
        XCTAssertEqual(OneNASClient.address(from: "HTTP://nas:8484/")?.host, "nas")
        XCTAssertNil(OneNASClient.address(from: ""))
        XCTAssertNil(OneNASClient.address(from: "my nas"))
        XCTAssertNil(OneNASClient.address(from: "ftp://nas"))
    }

    func testAddressesEscapeNames() {
        let c = OneNASClient(base: URL(string: "http://nas:8484")!)
        XCTAssertEqual(c.url("/api/browse", ["path": "Documents/Home & garden #1", "sort": "name"]).absoluteString,
                       "http://nas:8484/api/browse?path=Documents%2FHome%20%26%20garden%20%231&sort=name")
        XCTAssertEqual(c.url("/api/fs/upload", ["name": "a+b.txt"]).query, "name=a%2Bb.txt")
        XCTAssertEqual(c.thumbURL(7, large: true).absoluteString, "http://nas:8484/api/thumb/7?size=large")
        XCTAssertEqual(c.fileURL(7).absoluteString, "http://nas:8484/api/file/7")
    }

    func testTheSessionGoesAsACookieAndNothingElse() {
        let c = OneNASClient(base: URL(string: "http://nas:8484")!, token: "abc")
        let req = c.authorized(c.fileURL(1))
        XCTAssertEqual(req.value(forHTTPHeaderField: "Cookie"), "onenas_session=abc")
        XCTAssertNil(req.value(forHTTPHeaderField: "Origin"))
        XCTAssertEqual(c.sessionCookie?.value, "abc")
    }

    func testReadsTheTokenFromSignIn() {
        let http = HTTPURLResponse(url: URL(string: "http://nas:8484/api/login")!, statusCode: 200, httpVersion: nil,
                                   headerFields: ["Set-Cookie": "onenas_session=tok123; HttpOnly; Max-Age=2592000; Path=/; SameSite=strict"])!
        XCTAssertEqual(OneNASClient.sessionToken(in: http), "tok123")
    }

    func testDates() {
        XCTAssertNotNil(Dates.parse("2026-03-28"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00+00:00"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00.123456+00:00"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00Z"))
        XCTAssertNotNil(Dates.parse("2026-06-20T09:00:00"))
        XCTAssertNil(Dates.parse("soon"))
        XCTAssertEqual(Dates.parse("2026-06-20T09:00:00+02:00"), Dates.parse("2026-06-20T07:00:00Z"))
    }

    func testItem() throws {
        let it: Item = try decode("""
        {"id": 4, "path": "Bills/Utilities/Northwind Electric March 2026.pdf", "name": "Northwind Electric March 2026.pdf",
         "ext": ".pdf", "kind": "pdf", "size": 1893, "mtime": "2026-12-23T10:11:12.345678+00:00", "title": "Northwind Electric bill",
         "tags": ["bill", "electric"], "amount": 128.4, "expires": "2026-12-27", "doc_type": "bill", "has_thumb": true,
         "year": 2024, "something_new": {"a": 1}}
        """)
        XCTAssertEqual(it.folder, "Bills/Utilities")
        XCTAssertEqual(it.displayName, "Northwind Electric bill")
        XCTAssertEqual(it.docType, "bill")
        XCTAssertEqual(it.type, "pdf")
        XCTAssertEqual(it.hasThumb, true)
        XCTAssertEqual(it.year?.description, "2024")
        XCTAssertNotNil(it.mtime)
        XCTAssertNotNil(it.expires)
        let song: Item = try decode(#"{"id": 1, "path": "a.m4a", "name": "a.m4a", "year": "2024", "title": ""}"#)
        XCTAssertEqual(song.year?.description, "2024")
        XCTAssertEqual(song.folder, "")
        XCTAssertEqual(song.displayName, "a.m4a")
    }

    func testBrowseAndDue() throws {
        let b: BrowseResult = try decode("""
        {"path": "", "folders": [{"name": "Bills", "files": 2, "bytes": 3786, "mtime": null}, {"name": "Private", "files": 0, "bytes": 0, "mtime": null, "locked": true}], "files": []}
        """)
        XCTAssertEqual(b.folders.map(\.name), ["Bills", "Private"])
        XCTAssertEqual(b.folders[1].locked, true)
        let due: [Due] = try decode("""
        [{"id": null, "name": "Dishwasher warranty", "path": "", "expires": "2027-01-10", "source": "inventory", "what": "warranty",
          "label": "Warranty ends", "warn_days": 30, "days_left": 18, "link": "/inventory/3"}]
        """)
        XCTAssertNil(due[0].id)
        XCTAssertEqual(due[0].daysLeft, 18)
    }
}
