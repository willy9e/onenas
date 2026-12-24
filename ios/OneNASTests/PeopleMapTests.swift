import MapKit
import XCTest
@testable import OneNAS

/// The Map's pins and the words about them, and what the NAS says about people and places.
final class PeopleMapTests: XCTestCase {
    /// The same numbers each time, so a test that fails fails again.
    private struct Dice: RandomNumberGenerator {
        var state: UInt64
        mutating func next() -> UInt64 {
            state &+= 0x9E37_79B9_7F4A_7C15
            var z = state
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return z ^ (z >> 31)
        }
    }

    private func spots(_ count: Int, wide: Double = 10_000) -> [MapGroups.Spot] {
        var dice = Dice(state: 7)
        return (0..<count).map { _ in MapGroups.Spot(x: .random(in: 0...wide, using: &dice), y: .random(in: 0...wide, using: &dice)) }
    }

    // ---------------------------------------------------------------- the pins

    func testEveryPinIsInOneGroup() {
        let spots = spots(3000)
        for reach in [0, 1, 40, 700, 50_000] as [Double] {
            let groups = MapGroups.groups(of: spots, within: reach)
            XCTAssertEqual(groups.flatMap(\.members).sorted(), Array(spots.indices), "within \(reach)")
            for group in groups {
                XCTAssertEqual(group.members, group.members.sorted())
                // The first one left took in what's near it
                let first = spots[group.members[0]]
                for member in group.members { XCTAssertLessThanOrEqual(hypot(spots[member].x - first.x, spots[member].y - first.y), reach + 0.001) }
                XCTAssertEqual(group.x, group.members.map { spots[$0].x }.reduce(0, +) / Double(group.members.count), accuracy: 0.001)
            }
        }
        XCTAssertEqual(MapGroups.groups(of: [], within: 40), [])
    }

    func testWhatIsNearGoesTogether() {
        let near = [MapGroups.Spot(x: 99, y: 100), .init(x: 101, y: 100), .init(x: 500, y: 100), .init(x: 100, y: 139)]
        let groups = MapGroups.groups(of: near, within: 40)
        XCTAssertEqual(groups.map(\.members), [[0, 1, 3], [2]])
        XCTAssertEqual(groups[1].x, 500)
        // On the very same spot they stay one, however near the map is looked at
        XCTAssertEqual(MapGroups.groups(of: [.init(x: 5, y: 5), .init(x: 5, y: 5)], within: 0.0001).map(\.members), [[0, 1]])
    }

    /// A life's photos, at a step where most stand alone and at one where few do.
    func testManyPinsDoNotTakeLong() {
        let spots = spots(50_000, wide: 1_000_000)
        let start = ContinuousClock.now
        for reach in [500, 200_000] as [Double] { XCTAssertFalse(MapGroups.groups(of: spots, within: reach).isEmpty) }
        XCTAssertLessThan(ContinuousClock.now - start, .seconds(8))
    }

    /// At every zoom a pin reaches as far as it's wide, and up to half as far again.
    func testStepsFollowTheZoom() {
        for scale in [0.2, 1, 3, 32, 1000, 700_000] as [Double] {
            let reach = MapGroups.reach(at: MapGroups.step(at: scale), points: 56)
            XCTAssertGreaterThanOrEqual(reach, 56 * scale * 0.999)
            XCTAssertLessThan(reach, 56 * scale * 1.42)
        }
        XCTAssertLessThan(MapGroups.step(at: 10), MapGroups.step(at: 100))
    }

    func testBounds() {
        XCTAssertNil(MapGroups.bounds(of: []))
        let rect = MapGroups.bounds(of: [.init(x: 10, y: 40), .init(x: 4, y: 90), .init(x: 7, y: 5)])
        XCTAssertEqual(rect?.origin.x, 4)
        XCTAssertEqual(rect?.origin.y, 5)
        XCTAssertEqual(rect?.width, 6)
        XCTAssertEqual(rect?.height, 85)
        // The poles aren't on a flat map: a pin there is still somewhere
        XCTAssertTrue(MapGroups.Spot(lat: 90, lon: 0).y.isFinite)
        XCTAssertTrue(MapGroups.Spot(lat: -90, lon: 200).x.isFinite)
    }

    func testCountsOnPins() {
        XCTAssertEqual([1, 240, 999, 1000, 1240, 1951, 12_000, 12_340].map(MapGroups.short), ["1", "240", "999", "1k", "1.2k", "2k", "12k", "12.3k"])
    }

    func testDistanceToATrack() {
        typealias Spot = MapGroups.Spot
        func far(_ p: Spot, _ a: Spot, _ b: Spot) -> Double { PinMap.Keeper.distance(from: p, to: a, b) }
        XCTAssertEqual(far(.init(x: 5, y: 3), .init(x: 0, y: 0), .init(x: 10, y: 0)), 3, accuracy: 0.0001)
        // Past its end it's the end that counts
        XCTAssertEqual(far(.init(x: 13, y: 4), .init(x: 0, y: 0), .init(x: 10, y: 0)), 5, accuracy: 0.0001)
        XCTAssertEqual(far(.init(x: 3, y: 4), .init(x: 0, y: 0), .init(x: 0, y: 0)), 5, accuracy: 0.0001)
    }

    // ---------------------------------------------------------------- the words

    private func photo(_ place: String) -> MapPin { MapPin(home: .immich(place + "x"), lat: 0, lon: 0, place: place) }
    private func file(_ name: String, in folder: String, kind: String = "track") -> MapPin {
        MapPin(home: .file(name.count), lat: 0, lon: 0, name: name, folder: folder, kind: kind)
    }

    func testWhatIsThere() {
        XCTAssertEqual(PlaceWords.count([photo("A")]), "1 photo or video")
        XCTAssertEqual(PlaceWords.count([photo("A"), photo("B"), file("a.gpx", in: "Hikes")]), "2 photos and videos · 1 file")
        XCTAssertEqual(PlaceWords.count([file("a.gpx", in: "Hikes"), file("bb.gpx", in: "Hikes")]), "2 files")
        // A picture on the NAS is a photo here, wherever it's kept
        XCTAssertEqual(PlaceWords.count([file("a.jpg", in: "Trip", kind: "image"), file("b.mov", in: "Trip", kind: "video")]), "2 photos and videos")
    }

    func testWhereItIs() {
        let asheville = photo("Asheville, North Carolina, USA"), raleigh = photo("Raleigh, North Carolina, USA"), lisbon = photo("Lisbon, Portugal")
        XCTAssertEqual(PlaceWords.place([asheville, asheville, photo("")]), "Asheville, North Carolina, USA")
        XCTAssertEqual(PlaceWords.place([asheville, raleigh]), "North Carolina, USA")
        XCTAssertEqual(PlaceWords.place([asheville, raleigh, lisbon]), "")
        XCTAssertEqual(PlaceWords.place([file("a.gpx", in: "Hikes/2026"), file("bb.gpx", in: "Hikes/2026")]), "Hikes/2026")
        XCTAssertEqual(PlaceWords.place([file("a.gpx", in: "Hikes"), file("bb.gpx", in: "Rides")]), "")
        XCTAssertEqual(PlaceWords.title([asheville]), "Asheville")
        XCTAssertEqual(PlaceWords.title([file("a.gpx", in: "Hikes/2026")]), "2026")
        XCTAssertEqual(PlaceWords.title([asheville, lisbon]), "On the map")
    }

    func testWhatVoiceOverSays() {
        XCTAssertEqual(PlaceWords.spoken([photo("Lisbon, Portugal")]), "Photo, Lisbon, Portugal")
        XCTAssertEqual(PlaceWords.spoken([file("Ridge walk.gpx", in: "Hikes")]), "Ridge walk.gpx")
        var hidden = file("a.jpg", in: "Trip", kind: "image")
        hidden.sensitive = true
        XCTAssertEqual(PlaceWords.spoken([hidden]), "Sensitive photo or video, a.jpg")
        XCTAssertEqual(PlaceWords.spoken([photo("Lisbon, Portugal"), photo("Lisbon, Portugal")]), "2 photos and videos, Lisbon, Portugal")
    }

    func testSortsPinsByWhatTheyAre() {
        let places = MapView.Places([photo("A"), file("a.gpx", in: "Hikes"), file("b.jpg", in: "Trip", kind: "image")], trouble: nil)
        XCTAssertEqual(places.pins(.all).count, 3)
        XCTAssertEqual(places.pins(.media).count, 2)
        XCTAssertEqual(places.pins(.files).map(\.name), ["a.gpx"])
        XCTAssertEqual(places, MapView.Places(places.all))
        XCTAssertNotEqual(places, MapView.Places(places.all, trouble: "Couldn't ask Immich"))
        XCTAssertEqual(places.all[2].file?.path, "Trip/b.jpg")
        XCTAssertEqual(places.all.map(\.id), ["iAx", "n5", "n5"])
    }

    // ---------------------------------------------------------------- what the NAS says

    private func read<T: Decodable>(_ text: String) throws -> T { try OneNASClient.decode(Data(text.utf8)) }

    func testReadsPeople() throws {
        let list: PeopleList = try read(#"""
        {"people": [{"id": 1, "name": "Mira", "hidden": false, "photos": 14, "cover": 9}, {"id": 3, "name": null, "hidden": true, "photos": 1, "cover": null}],
         "available": true, "on": true, "left": 32, "faces": 38}
        """#)
        XCTAssertEqual(list.people.map(\.isNamed), [true, false])
        XCTAssertEqual(list.people.map { Person.count($0.photos ?? 0) }, ["14 photos", "1 photo"])
        let page: PersonPage = try read(#"""
        {"person": {"id": 1, "name": "Mira", "hidden": false},
         "photos": [{"id": 33, "name": "IMG_1000.jpg", "path": "Photos/2026/IMG_1000.jpg", "mtime": "2026-06-20T09:00:00-04:00", "kind": "image", "face": 9}], "total": 14}
        """#)
        XCTAssertEqual(page.photos.first?.face, 9)
        XCTAssertNotNil(page.photos.first?.mtime)
        let faces: [FoundFace] = try read(#"[{"id": 9, "box": [0.2, 0.3, 0.1, 0.2], "person_id": 1, "name": "Mira"}, {"id": 10, "box": [0.5, 0.3, 0.1, 0.2], "person_id": 4, "name": null}, {"id": 11, "box": [0.5, 0.3, 0.1, 0.2], "person_id": null, "name": null}]"#)
        XCTAssertEqual(faces.map(\.isNamed), [true, false, false])
    }

    /// Two hundred come at a time, and those that are showing are all read again.
    func testAPersonsNextPhotosAreJoinedOn() {
        func page(_ ids: ClosedRange<Int>, of total: Int) -> PersonPage {
            PersonPage(person: Person(id: 1, name: "Mira", hidden: false),
                       photos: ids.map { .init(id: $0, name: "\($0).jpg", path: "\($0).jpg", face: $0) }, total: total)
        }
        let some = PersonView.joined(page(1...3, of: 6), with: page(3...5, of: 6))
        XCTAssertEqual(some.photos.map(\.id), [1, 2, 3, 4, 5])
        XCTAssertEqual(some.total, 6)
        // Nothing new came: there are no more, whatever the count says
        let all = PersonView.joined(some, with: page(4...5, of: 6))
        XCTAssertEqual(all.photos.count, 5)
        XCTAssertEqual(all.total, 5)
    }

    func testReadsPlaces() throws {
        let points: MapPoints = try read(#"""
        {"immich": [{"id": "a-1", "lat": 35.5, "lon": -82.5, "place": "Asheville, North Carolina, USA"}, {"id": "a-2", "lat": 35, "lon": -82, "place": null}],
         "files": [{"id": 7, "lat": 35.7, "lon": -82.3, "name": "Ridge walk.gpx", "kind": "track", "folder": "Hikes", "track": [[35.7, -82.3], [35.8, -82.2]]},
                   {"id": 8, "lat": 35.7, "lon": -82.3, "name": "a.jpg", "kind": "image", "folder": "", "sensitive": true}],
         "immich_error": null}
        """#)
        XCTAssertEqual(points.immich.map(\.place), ["Asheville, North Carolina, USA", nil])
        XCTAssertEqual(points.files[0].track?.count, 2)
        XCTAssertNil(points.files[1].track)
        // Later NASes may say it with each: then it needn't be asked for
        XCTAssertEqual(points.files.map(\.sensitive), [nil, true])
    }

    /// "Search within" somebody's photos.
    func testSearchesOnePersonsPhotos() {
        let query = SearchQuery(text: "beach", person: 7, personName: "Mira")
        XCTAssertEqual(query.params["person"], "7")
        XCTAssertEqual(query.params["q"], "beach")
        XCTAssertNil(query.params["personName"])
        XCTAssertNil(SearchQuery(text: "beach").params["person"])
    }

    /// Words typed among one person's photos look among those, and so does every other filter that's on.
    func testOtherWordsKeepWhatASearchIsNarrowedTo() {
        let hers = SearchQuery(tag: "beach", person: 3, personName: "Mira", sort: .oldest, offset: 60)
        let found = hers.looking(for: "sunset")
        XCTAssertEqual(found, SearchQuery(text: "sunset", tag: "beach", person: 3, personName: "Mira", sort: .relevance))
        XCTAssertEqual(found.params["person"], "3")
        // The field was emptied: everything there is of hers again, the newest first
        XCTAssertEqual(found.looking(for: ""), SearchQuery(tag: "beach", person: 3, personName: "Mira", sort: .newest))
    }

    func testAPersonIsAFilterThatCanBeTakenOff() {
        var query = SearchQuery(kind: "image", person: 3, personName: "Mira")
        XCTAssertEqual(SearchFilter.person.values(in: query), ["3"])
        XCTAssertEqual(SearchFilter.person.chip("3", in: query), "Mira's photos")
        SearchFilter.person.remove("3", from: &query)
        XCTAssertEqual(query, SearchQuery(kind: "image"))
        XCTAssertEqual(SearchFilter.person.values(in: query), [])
        XCTAssertEqual(SearchFilter.person.chip("8", in: SearchQuery(person: 8)), "Photos of one person")
    }

    func testSuggestsPeopleWhereTheNASKnowsThem() throws {
        let now: Suggestions = try OneNASClient.decode(Data(#"{"files": [], "folders": [], "categories": [], "senders": [], "people": [{"id": 3, "name": "Mira"}]}"#.utf8))
        XCTAssertEqual(now.people, [SuggestPerson(id: 3, name: "Mira")])
        let older: Suggestions = try OneNASClient.decode(Data(#"{"files": [], "folders": [], "categories": [], "senders": []}"#.utf8))
        XCTAssertNil(older.people)
    }

    /// A file says where it was made by the rule the NAS's own map goes by.
    func testAFilesPlace() {
        func place(_ meta: [String: String]) -> String? {
            var extras = ItemExtras()
            extras.meta = meta
            return extras.place.map { "\($0.lat) \($0.lon)" }
        }
        XCTAssertEqual(place(["geo:lat": "35.5951", "geo:long": "-82.5515"]), "35.5951 -82.5515")
        XCTAssertNil(place([:]))
        XCTAssertNil(place(["geo:lat": "35.5951"]))
        XCTAssertNil(place(["geo:lat": "0", "geo:long": "0.0"]))
        XCTAssertNil(place(["geo:lat": "91", "geo:long": "10"]))
        XCTAssertNil(place(["geo:lat": "north", "geo:long": "10"]))
        XCTAssertNotNil(place(["geo:lat": "0", "geo:long": "10"]))
    }

    func testTheMapFindsTheFileItWasOpenedFor() {
        let photo = MapPin(home: .file(7), lat: 35.59512, lon: -82.55149, name: "IMG_7.jpg", folder: "Photos/2026", kind: "image")
        let other = MapPin(home: .file(8), lat: 35.59512, lon: -82.55149, name: "IMG_8.jpg", folder: "Trips", kind: "image")
        XCTAssertEqual(PlaceWords.same(as: photo, in: [other, photo]), [photo])
        // Left to Immich, which has the same picture at the same spot
        let twin = MapPin(home: .immich("a"), lat: 35.5951, lon: -82.5515), far = MapPin(home: .immich("b"), lat: 35.6, lon: -82.5515)
        XCTAssertEqual(PlaceWords.same(as: photo, in: [other, far, twin]), [twin])
        // Neither has it: the map takes the file's own word for where it is
        XCTAssertEqual(PlaceWords.same(as: photo, in: [other, far]), [])
        let track = MapPin(home: .file(9), lat: 35.5951, lon: -82.5515, name: "Walk.gpx", kind: "track")
        XCTAssertEqual(PlaceWords.same(as: track, in: [twin]), [])
    }

    func testOnlyThePlaceLeadsToTheMap() {
        let pin = MapPin(home: .file(7), lat: 35.5951, lon: -82.5515)
        let facts = FormatFacts.camera(["Make": "Canon", "Model": "EOS R5", "geo:lat": "35.5951", "geo:long": "-82.5515"], to: .place(pin))
        XCTAssertEqual(facts.map(\.label), ["Camera", "GPS"])
        XCTAssertEqual(facts.map(\.to), [nil, .place(pin)])
        XCTAssertNil(FormatFacts.camera(["geo:lat": "35.5951", "geo:long": "-82.5515"]).first?.to)
    }

    /// Who the NAS found in a photo of its own goes where Immich's names stand for one of Immich's.
    func testTheNamesInAPhotosDetails() {
        let faces = [FoundFace(id: 1, personId: 3, name: "Mira"), FoundFace(id: 2, personId: nil, name: nil), FoundFace(id: 3, personId: 4, name: ""),
                     FoundFace(id: 4, personId: 5, name: "Jonah"), FoundFace(id: 5, personId: 3, name: "Mira")]
        XCTAssertEqual(FoundFace.names(in: faces), ["Mira", "Jonah"])
        let picture = URL(string: "http://nas.test/a")!
        var shot = Shot(id: "n7", home: .nas(7), name: "IMG_7.jpg", isVideo: false, thumb: picture, big: picture)
        func names(_ people: [String]) -> [String] { PhotoDetails.facts(for: shot, people: people).filter { $0.icon == "person.2" }.map(\.text) }
        XCTAssertEqual(names([]), [])
        XCTAssertEqual(names(["Mira", "Jonah"]), ["Mira, Jonah"])
        shot.people = ["Ada"]
        XCTAssertEqual(names(["Mira"]), ["Ada"])
    }

    func testASmartAlbumAboutSomebodyOpensAsASearch() {
        XCTAssertEqual(PhotoAlbumView.rules(["person": "3"]), ["person: someone"])
        let one = PhotoAlbumView.search(for: ["person": "3", "kind": "image"])
        XCTAssertEqual(one.person, 3)
        XCTAssertEqual(one.sort, .newest)                   // as the album has them, whatever the account's option
        XCTAssertTrue(PhotoAlbumView.search(for: ["person": "3,5"]).isAboutSeveral)
        let days = PhotoAlbumView.search(for: ["ext": ".jpg", "dateFrom": "2026-06-01", "sort": "name"])
        XCTAssertEqual([days.ext, days.from], ["jpg", "2026-06-01"])
        XCTAssertEqual(days.sort, .name)
    }
}
