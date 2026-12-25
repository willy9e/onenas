import XCTest
@testable import OneNAS

/// Ask, where it goes other than hoped: a change kept to one folder, one whose answer got lost, one
/// that could be taken back only in part, and an AI that gives no answer. No server needed.
final class AskFixTests: XCTestCase {
    /// As the NAS sends it: the numbers of all the files, and where the first of them are.
    private func plan(_ kind: String = "move", _ target: String = "Taxes", tooMany: Bool = false) throws -> Asking.Plan {
        try OneNASClient.decoder.decode(Asking.Plan.self, from: Data(#"""
        {"kind":"\#(kind)","what":"2024 bills","target":"\#(target)","count":4,"too_many":\#(tooMany),"ids":[1,2,3,4],
         "items":[{"id":1,"path":"Bills/Duke/a.pdf","to":"Taxes/a.pdf"},{"id":2,"path":"Bills/Water/b.pdf","to":"Taxes/b.pdf"}]}
        """#.utf8))
    }

    func testAChangeKeepsToTheFolderThePageIsAbout() throws {
        XCTAssertNil(try plan().folder)
        let paths = [1: "Bills/Duke/a.pdf", 2: "Bills/Water/b.pdf", 3: "Bills/Duke Energy/c.pdf", 4: "Bills/Duke/2024/d.pdf"]
        let kept = try plan().kept(to: "Bills/Duke", paths: paths)
        XCTAssertEqual(kept.folder, "Bills/Duke")
        XCTAssertEqual(kept.ids, [1, 4])
        XCTAssertEqual(kept.count, 2)
        XCTAssertEqual(kept.items.map(\.path), ["Bills/Duke/a.pdf", "Bills/Duke/2024/d.pdf"])
        XCTAssertEqual(kept.items.map(\.to), ["Taxes/a.pdf", "Taxes/d.pdf"])
        // A file that nobody could place is left alone
        let tagged = try plan("tag", "paid").kept(to: "Bills/Duke", paths: [4: "Bills/Duke/2024/d.pdf"])
        XCTAssertEqual(tagged.ids, [4])
        XCTAssertEqual(tagged.items.map(\.to), ["paid"])
    }

    /// A question for photos brings them in a line of their own, ahead of the words. An older NAS has no
    /// such line, and one that can't be read leaves the words to read.
    func testAQuestionForPhotosBringsThem() throws {
        func line(_ text: String) throws -> Asking.Line { try OneNASClient.decoder.decode(Asking.Line.self, from: Data(text.utf8)) }
        let found = try line(#"{"photos":[{"id":7,"name":"IMG_1.jpg","kind":"image","sensitive":true},{"id":9,"name":"Clip.mov","kind":"video"}]}"#)
        XCTAssertEqual(found.photos, [.init(id: 7, name: "IMG_1.jpg", kind: "image", sensitive: true), .init(id: 9, name: "Clip.mov", kind: "video")])
        XCTAssertNil(found.t)
        XCTAssertEqual(try line(#"{"photos":[]}"#).photos, [])
        XCTAssertNil(try line(#"{"photos":"none","t":"Here"}"#).photos)
        XCTAssertEqual(try line(#"{"photos":"none","t":"Here"}"#).t, "Here")
        XCTAssertNil(try line(#"{"t":"Here"}"#).photos)

        let nas = OneNASClient(base: URL(string: "http://nas.test:8000")!, token: "t")
        let photo = nas.shot(found.photos![0]), clip = nas.shot(found.photos![1])
        XCTAssertEqual(photo.id, "n7")
        XCTAssertTrue(photo.sensitive)
        XCTAssertFalse(photo.isVideo)
        XCTAssertTrue(clip.isVideo)
        XCTAssertFalse(clip.sensitive)
        // It comes without its folder and its day. Until the NAS has said them, neither is made up.
        XCTAssertFalse(PhotoDetails.facts(for: photo).contains { $0.icon == "folder" || $0.icon == "calendar" })
        XCTAssertEqual(PhotoDetails.facts(for: photo, extra: PhotoFacts()).first?.text, "Undated")
        var facts = PhotoFacts()
        facts.path = "Photos/2024/IMG_1.jpg"
        facts.mtime = try XCTUnwrap(ISO8601DateFormatter().date(from: "2024-05-04T10:00:00Z"))
        let known = PhotoDetails.facts(for: photo, extra: facts)
        XCTAssertEqual(known.first { $0.icon == "folder" }?.text, "Photos/2024")
        XCTAssertEqual(known.first?.text, facts.mtime?.asLongMoment)
        XCTAssertEqual(photo.file(knowing: facts)?.path, "Photos/2024/IMG_1.jpg")

        // A photo that was sent to the NAS has a file from that day, and says itself when it was taken
        for (key, said) in [("DateTimeOriginal", "2019-05-03T18:20:00"), ("exif:DateTimeOriginal", "2019-05-03T18:20:00"), ("DateTimeOriginal", "2019:05:03 18:20:00")] {
            facts.meta = [key: .text(said)]
            XCTAssertEqual(facts.taken, Dates.parse("2019-05-03T18:20:00"), said)
            XCTAssertEqual(PhotoDetails.facts(for: photo, extra: facts).first?.text, facts.taken?.asLongMoment)
        }
        facts.meta = ["DateTimeOriginal": .text("0000:00:00 00:00:00")]
        XCTAssertNil(facts.taken)
        XCTAssertEqual(PhotoDetails.facts(for: photo, extra: facts).first?.text, facts.mtime?.asLongMoment)
    }

    /// The same photo can be in several answers, and is marked or put in the Trash on a page of its own.
    @MainActor func testEveryAnswerKnowsWhatBecameOfAPhoto() throws {
        func answer(_ photos: String) throws -> Asking.Exchange {
            let one = Asking.Exchange("Show me photos of a dog")
            one.hear(try OneNASClient.decoder.decode(Asking.Line.self, from: Data(#"{"photos": [\#(photos)]}"#.utf8)), isOwner: true)
            return one
        }
        let first = #"{"id": 7, "name": "a.jpg", "kind": "image", "sensitive": false}, {"id": 8, "name": "b.jpg", "kind": "image"}"#
        let talk = Asking.Talk([try answer(first), try answer(#"{"id": 7, "name": "a.jpg", "kind": "image"}"#)])
        talk.mark([7], true)
        XCTAssertEqual(talk.exchanges.map { $0.pictures.map(\.sensitive) }, [[true, nil], [true]])
        talk.mark([7, 8], false)
        XCTAssertEqual(talk.exchanges.map { $0.pictures.map(\.sensitive) }, [[false, nil], [false]])
        talk.drop([7])
        XCTAssertEqual(talk.exchanges.map { $0.pictures.map(\.id) }, [[8], []])
    }

    /// How far a change has come whose answer got lost is seen by asking what is left of it to do.
    func testWhatIsLeftOfAChange() throws {
        var now = try plan()
        now.ids = [2, 4, 9]
        now.count = 3
        now.items = [.init(id: 2, path: "Bills/Water/b.pdf", to: "Taxes/b.pdf"), .init(id: 9, path: "Inbox/new.pdf", to: "Taxes/new.pdf")]
        let left = try plan().left(by: now)
        XCTAssertEqual(left.ids, [2, 4])                    // the ninth came in since: nobody said yes to it
        XCTAssertEqual(left.count, 2)
        XCTAssertEqual(left.items.map(\.id), [2])
    }

    func testWhenAChangeMayHaveBeenMadeAllTheSame() {
        for error in [APIError.unreachable("gone"), .notOneNAS, .server(status: 502, message: "Bad gateway")] {
            XCTAssertTrue(Asking.mayBeDone(after: error), "\(error)")
        }
        for error in [APIError.notSignedIn, .notAllowed("no"), .notFound("no"), .server(status: 400, message: "no")] {
            XCTAssertFalse(Asking.mayBeDone(after: error), "\(error)")
        }
    }

    func testWhyThereIsNothingToChange() throws {
        XCTAssertEqual(Asking.nothing(try plan()), "Nothing to change: no files match “2024 bills” outside Taxes.")
        XCTAssertEqual(Asking.nothing(try plan("tag", "paid")), "Nothing to change: no files match “2024 bills”, or they all have that tag.")
        XCTAssertEqual(Asking.nothing(try plan("category", "Bills")), "Nothing to change: no files match “2024 bills”, or they're all in that category.")
        XCTAssertEqual(Asking.nothing(try plan().kept(to: "Bills/Duke", paths: [:])), "Nothing to change in Bills/Duke: no files match “2024 bills” outside Taxes.")
        // The NAS stopped looking after two thousand, so there may be more that do
        XCTAssertFalse(Asking.nothing(try plan("tag", "paid", tooMany: true)).contains("no files match"))
    }

    func testWhatIsSaidOfAChange() throws {
        func applied(_ done: Int, couldnt: Int = 0) -> Asking.Applied {
            .init(done: done, errors: Array(repeating: "a.pdf: no", count: couldnt), actionId: done > 0 ? 7 : nil, message: "Moved \(done) file(s) into Taxes")
        }
        XCTAssertEqual(Asking.said(applied(1)), "Moved 1 file into Taxes.")
        XCTAssertEqual(Asking.said(applied(4)), "Moved 4 files into Taxes.")
        XCTAssertEqual(Asking.said(applied(0)), "Nothing was left to do: the files are as you asked.")
        XCTAssertEqual(Asking.said(applied(0, couldnt: 2)), "Moved 0 files into Taxes.")
        // The NAS names twenty at most, however many it couldn't
        var many = try plan()
        many.count = 320
        XCTAssertEqual(Asking.failed(applied(20, couldnt: 20), of: many), 300)
        XCTAssertEqual(Asking.failed(applied(315, couldnt: 5), of: many), 5)
    }

    func testWhatCameOfTakingAChangeBack() {
        func undone(_ done: Int, left: Int = 0) -> String {
            Asking.undone(.init(done: done, skipped: (0..<left).map { .init(id: $0, reason: "it's taken") }),
                          of: .init(done: done + left, errors: [], actionId: 7, batch: "ask-1", message: ""))
        }
        XCTAssertEqual(undone(12), "Undone. Put back 12 files.")
        XCTAssertEqual(undone(1), "Undone. Put back 1 file.")
        XCTAssertEqual(undone(0), "That was undone already.")
        XCTAssertEqual(undone(10, left: 2), "10 of 12 put back. The other 2 couldn't be: it's taken.")
        XCTAssertEqual(undone(11, left: 1), "11 of 12 put back. The other one couldn't be: it's taken.")
        XCTAssertEqual(undone(0, left: 12), "None of the 12 files could be put back: it's taken.")
        XCTAssertEqual(undone(0, left: 1), "The file couldn't be put back: it's taken.")
        // A tag or a category that was changed by hand since stays, and the NAS counts what it took back
        func back(_ done: Int, of all: Int) -> String {
            Asking.undone(.init(done: done, skipped: []), of: .init(done: all, errors: [], actionId: 7, message: ""))
        }
        XCTAssertEqual(back(4, of: 4), "Undone. Put back 4 files.")
        XCTAssertEqual(back(3, of: 4), "Undone. Put back 3 files. One was changed since and stays as it is.")
        XCTAssertEqual(back(1, of: 4), "Undone. Put back 1 file. 3 were changed since and stay as they are.")
        XCTAssertEqual(back(0, of: 1), "Nothing was put back: the file was changed since and stays as it is.")
        XCTAssertEqual(back(0, of: 4), "Nothing was put back: the 4 files were changed since and stay as they are.")
    }

    /// The NAS ends its words with its program's own name for what went wrong.
    func testAnAIThatGivesNoAnswerIsToldOfInPlainWords() {
        let start = "The AI stopped answering: "
        XCTAssertEqual(Asking.trouble(start + "MissingSchema", begun: false, isOwner: true), "No AI is set up yet.")
        XCTAssertEqual(Asking.trouble(start + "MissingSchema", begun: false, isOwner: false), "No AI is set up yet. The owner of this NAS can choose one.")
        XCTAssertEqual(Asking.trouble(start + "ConnectionError", begun: false, isOwner: true), "The AI isn't answering right now.")
        XCTAssertEqual(Asking.trouble(start + "ChunkedEncodingError", begun: true, isOwner: true), "The AI stopped answering.")
        // What was written for people stays as it is
        for words in ["The AI (Ollama) isn't reachable right now.", start + "it ran out of memory"] {
            XCTAssertEqual(Asking.trouble(words, begun: false, isOwner: true), words)
        }
    }

    /// The last change can be taken back after its card has gone, by whoever made it and for a day.
    func testTheLastChangeIsKept() throws {
        let name = "AskFixTests", defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defaults.removePersistentDomain(forName: name)
        defer { defaults.removePersistentDomain(forName: name) }
        let me = Asking.Owner(nas: "home", account: "owner")
        let made = Asking.Made(owner: me, question: "tag all 2024 bills as paid", plan: try plan("tag", "paid"),
                               applied: .init(done: 4, errors: [], actionId: 7, message: "Tagged 4 file(s) “paid”"))
        made.keep(in: defaults)

        let kept = try XCTUnwrap(Asking.Made.kept(for: me, in: defaults))
        XCTAssertEqual(kept.question, made.question)
        XCTAssertEqual(kept.applied, made.applied)
        XCTAssertEqual(kept.plan.count, 4)
        XCTAssertEqual(kept.plan.ids, [])                   // which files they were isn't written down
        XCTAssertEqual(kept.plan.items, [])
        for other in [Asking.Owner(nas: "home", account: "account Sam"), .init(nas: "work", account: "owner"), .init(nas: "home", account: nil)] {
            XCTAssertNil(Asking.Made.kept(for: other, in: defaults), "\(other)")
        }
        XCTAssertNotNil(Asking.Made.kept(for: me, now: made.at + 23 * 3600, in: defaults))
        XCTAssertNil(Asking.Made.kept(for: me, now: made.at + 25 * 3600, in: defaults))
        Asking.Made.forget(in: defaults)
        XCTAssertNil(Asking.Made.kept(for: me, in: defaults))
    }
}
