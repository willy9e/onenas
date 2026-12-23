import XCTest

final class ConnectUITests: XCTestCase {
    @MainActor
    func testAnAddressThatIsNotOne() {
        let app = XCUIApplication()
        app.launchArguments = ["-reset"]
        app.launch()
        let field = app.textFields["address"]
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("my nas")
        app.buttons["connect"].tap()
        XCTAssertTrue(app.staticTexts["problem"].waitForExistence(timeout: 5) || app.otherElements["problem"].waitForExistence(timeout: 2))
    }
}
