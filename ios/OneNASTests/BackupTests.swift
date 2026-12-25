import XCTest
@testable import OneNAS

/// The photo backup: whose it is, what counts as sent already, and what comes of a refusal.
final class BackupTests: XCTestCase {
    private func emptyDefaults(_ name: String = #function) throws -> UserDefaults {
        let suite = "backup-tests-" + name
        UserDefaults.standard.removePersistentDomain(forName: suite)
        addTeardownBlock { UserDefaults.standard.removePersistentDomain(forName: suite) }
        return try XCTUnwrap(UserDefaults(suiteName: suite))
    }

    // Whose it is

    /// It once was the app's: whoever signed in next had this iPhone's photos sent to their NAS.
    func testEachAccountHasABackupOfItsOwn() throws {
        let choices = PhotoBackup.Choices(defaults: try emptyDefaults())
        XCTAssertEqual(choices.belong(to: "NAS-A owner", by: "one"), .init())
        choices["NAS-A owner"] = .init(isOn: true, folder: "Photos/Phone", videos: false, mobileData: true)

        XCTAssertEqual(choices.belong(to: nil, by: nil), .init(), "signed out")
        XCTAssertNil(choices.who)
        for other in ["NAS-B owner", "NAS-A account Ben"] {
            XCTAssertEqual(choices.belong(to: other, by: "two"), .init(), "\(other) starts with it off")
            _ = choices.belong(to: nil, by: nil)
        }
        XCTAssertEqual(choices.belong(to: "NAS-A owner", by: "three"), .init(isOn: true, folder: "Photos/Phone", videos: false, mobileData: true),
                       "and it's as it was when they're back")
        XCTAssertEqual(choices.who, "NAS-A owner")
    }

    func testABackupGoesWithAnAccountThatIsRenamed() throws {
        let choices = PhotoBackup.Choices(defaults: try emptyDefaults())
        _ = choices.belong(to: "NAS-A account Ben", by: "one")
        choices["NAS-A account Ben"] = .init(isOn: true, folder: "Photos/Ben")
        XCTAssertEqual(choices.belong(to: "NAS-A account Benjamin", by: "one").folder, "Photos/Ben", "the same sign-in under another name")
        XCTAssertFalse(choices["NAS-A account Ben"].isOn)
        // Another sign-in is another person's, whatever the name was before
        XCTAssertEqual(choices.belong(to: "NAS-A account Cleo", by: "two"), .init())
        XCTAssertTrue(choices["NAS-A account Benjamin"].isOn)
    }

    func testTheOneBackupOfEarlierVersionsGoesToWhoeverIsSignedIn() throws {
        let defaults = try emptyDefaults()
        defaults.set(true, forKey: "backup.on")
        defaults.set("Photos/iPhone", forKey: "backup.folder")
        defaults.set(false, forKey: "backup.videos")
        let choices = PhotoBackup.Choices(defaults: defaults)
        XCTAssertEqual(choices.belong(to: "NAS-A owner", by: "one"), .init(isOn: true, folder: "Photos/iPhone", videos: false))
        XCTAssertNil(defaults.object(forKey: "backup.on"))
        _ = choices.belong(to: nil, by: nil)
        XCTAssertEqual(choices.belong(to: "NAS-B owner", by: "two"), .init(), "and to nobody after")
    }

    // What has been sent

    func testAListIsForOneFolderOnOneNAS() {
        let name = PhotoBackup.listName(nas: "A", folder: "Photos/Phone backup")
        XCTAssertEqual(name, PhotoBackup.listName(nas: "A", folder: "Photos/Phone backup"))
        // These two had one list once, and what was in the one folder never went to the other
        XCTAssertNotEqual(name, PhotoBackup.listName(nas: "A", folder: "Photos/Phone-backup"))
        XCTAssertNotEqual(name, PhotoBackup.listName(nas: "B", folder: "Photos/Phone backup"))
        XCTAssertEqual(PhotoBackup.oldListName(host: "192.168.1.10", folder: "Photos/Phone"), "backup-192_168_1_10_Photos_Phone.txt")
        XCTAssertEqual(PhotoBackup.nas(of: "1F0C-22 account Mary Ann"), "1F0C-22")
    }

    func testAPhotoThatIsThereUnderAnotherNumberIsntSentAgain() {
        let there: [String: Int64] = ["IMG_0001.HEIC": 10, "IMG_0001 (2).HEIC": 20, "IMG_0002 (x).HEIC": 30, "IMG_0003": 40, "IMG_0003 (12)": 50]
        XCTAssertTrue(PhotoBackup.has(there, "IMG_0001.HEIC", 10))
        XCTAssertTrue(PhotoBackup.has(there, "IMG_0001.HEIC", 20), "the NAS numbered it")
        XCTAssertFalse(PhotoBackup.has(there, "IMG_0001.HEIC", 30), "another photo of that name")
        XCTAssertFalse(PhotoBackup.has(there, "IMG_0002.HEIC", 30))
        XCTAssertTrue(PhotoBackup.has(there, "IMG_0003", 50))
        XCTAssertFalse(PhotoBackup.has(there, "IMG_0004.HEIC", 10))
        XCTAssertFalse(PhotoBackup.has([:], "IMG_0001.HEIC", 10))
    }

    func testAnUploadSaysWhatItWasForToAnAppStartedAgain() throws {
        let ticket = PhotoBackup.Ticket(asset: "A1/L0/001", file: "copy", folder: "Photos/2026/2026-12", name: "a\nb.heic", size: 12, list: "backup-1.txt")
        XCTAssertEqual(PhotoBackup.Ticket(ticket.text), ticket)
        // One that an earlier version lined up
        let old = try XCTUnwrap(PhotoBackup.Ticket("A1/L0/001\n/var/tmp/backup/X-IMG_1.HEIC\nPhotos/2026/2026-12\nIMG_1.HEIC\n77"))
        XCTAssertEqual(old.name, "IMG_1.HEIC")
        XCTAssertEqual(old.size, 77)
        XCTAssertNil(old.list)
        XCTAssertNil(PhotoBackup.Ticket("something else"))
    }

    func testNamesTheNASTakes() {
        XCTAssertEqual(PhotoBackup.nameOnNAS("IMG_0001.HEIC"), "IMG_0001.HEIC")
        XCTAssertEqual(PhotoBackup.nameOnNAS("Screen Shot 2026-01-02 at 10:15:00.png"), "Screen Shot 2026-01-02 at 10-15-00.png")
        XCTAssertEqual(PhotoBackup.nameOnNAS("a/b\\c?.jpg"), "a-b-c-.jpg")
        XCTAssertEqual(PhotoBackup.nameOnNAS(".jpg"), "Photo")
        XCTAssertEqual(PhotoBackup.nameOnNAS("  "), "Photo")
        let long = PhotoBackup.nameOnNAS(String(repeating: "x", count: 400) + ".jpeg")
        XCTAssertLessThanOrEqual(long.count, 200)
        XCTAssertTrue(long.hasSuffix("x.jpeg"))
        let day = DateComponents(calendar: .init(identifier: .gregorian), year: 2026, month: 3, day: 9).date!
        XCTAssertEqual(PhotoBackup.month(of: day, in: "Photos/Phone"), "Photos/Phone/2026/2026-03")
    }

    // How much at a time, and what comes of an answer

    func testMoreAreLinedUpWhileTheAppIsPutAway() {
        XCTAssertTrue(PhotoBackup.isRoom(1, bytes: 9_000_000_000, putAway: false))
        XCTAssertFalse(PhotoBackup.isRoom(2, bytes: 0, putAway: false))
        XCTAssertTrue(PhotoBackup.isRoom(2, bytes: 5_000_000, putAway: true))
        XCTAssertFalse(PhotoBackup.isRoom(2, bytes: 900_000_000, putAway: true), "copies of videos fill an iPhone")
        XCTAssertFalse(PhotoBackup.isRoom(20, bytes: 0, putAway: true))
    }

    func testWhatTheNASSaysToAnUpload() throws {
        func answer(_ status: Int, _ body: String = "") throws -> BackupWire.Outcome {
            let url = try XCTUnwrap(URL(string: "http://nas.local/api/fs/upload"))
            return BackupWire.outcome(HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil), Data(body.utf8), nil)
        }
        XCTAssertEqual(try answer(200, #"{"path": "Photos/a.heic", "bytes": 3}"#), .sent(3))
        XCTAssertEqual(try answer(200, "<html>Welcome to our Wi-Fi</html>"), .refused(.notOneNAS), "not the NAS's words, so not sent")
        XCTAssertEqual(try answer(404, "<html>Not here</html>"), .refused(.unreachable("Something else answered at your OneNAS's address.")))
        XCTAssertEqual(try answer(400, #"{"detail": "Upload into an existing folder"}"#), .refused(.server(status: 400, message: "Upload into an existing folder")))
        XCTAssertEqual(try answer(403, #"{"detail": "No"}"#), .refused(.notAllowed("No")))
        XCTAssertEqual(try answer(401, #"{"detail": "Sign in"}"#), .refused(.notSignedIn))
        XCTAssertEqual(try answer(500, "Internal Server Error"), .refused(.server(status: 500, message: "OneNAS had a problem (500).")))
        // What the NAS won't look at at all it refuses with a list, an entry for each thing that's wrong
        XCTAssertEqual(try answer(422, #"{"detail": [{"type": "string_too_long", "loc": ["query", "q"], "msg": "String should have at most 500 characters", "input": "a", "ctx": {"max_length": 500}}]}"#),
                       .refused(.server(status: 422, message: "That's too long. Use 500 characters at most.")))
        XCTAssertEqual(try answer(422, #"{"detail": [{"type": "int_parsing", "loc": ["query", "limit"], "msg": "Input should be a valid integer", "input": "x"}, {"type": "missing", "msg": "Field required"}]}"#),
                       .refused(.server(status: 422, message: "Input should be a valid integer")))
        XCTAssertEqual(try answer(422, #"{"detail": []}"#), .refused(.server(status: 422, message: "OneNAS had a problem (422).")))
        XCTAssertEqual(BackupWire.outcome(nil, Data(), URLError(.cancelled)), .cancelled)
        XCTAssertEqual(BackupWire.outcome(nil, Data(), nil), .lost("Your OneNAS didn't answer."))
    }
}
