import XCTest
@testable import OneNAS

/// Document types under the NAS's headings, and what a file that fits none of them is called.
final class DocTypeTests: XCTestCase {
    private let headings = [ServerConfig.DocTypeGroup(label: "Money", types: ["invoice", "receipt"]), .init(label: "Personal", types: ["pet"])]

    func testTypesStandUnderTheirHeadings() {
        XCTAssertEqual(DocType.grouped(["receipt", "other", "invoice", "legacy"], by: headings),
                       [.init(label: "Money", types: ["receipt", "invoice"]), .init(label: nil, types: ["other", "legacy"])])
        XCTAssertEqual(DocType.grouped(["pet"], by: headings), [.init(label: "Personal", types: ["pet"])])
    }

    func testAnOlderNASHasOneList() {
        XCTAssertEqual(DocType.grouped(["bill", "other"], by: nil), [.init(label: nil, types: ["bill", "other"])])
        XCTAssertEqual(DocType.grouped([], by: nil), [])
    }

    func testOtherIsUncategorized() {
        XCTAssertEqual(DocType.name("other"), "Uncategorized")
        XCTAssertEqual(DocType.name("business filing"), "Business Filing")
        XCTAssertEqual(SearchFilter.docType.name("other"), "Uncategorized")
        XCTAssertEqual(SearchFilter.docType.name("pet"), "pet")
        XCTAssertEqual(SearchFilter.kind.name("other"), "Other")
    }
}
