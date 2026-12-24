import Foundation

// What the NAS learns by itself once it has a model for it: what files are about, and what's in
// photos. The owner turns each on in Settings, Smart features, and the NAS downloads the model then.
// The routes are app/onenas/meaning.py and pictures.py, and they say the same things of both.

/// One of the smart features that need a download before they work.
enum SmartFeature: String, CaseIterable, Identifiable, Sendable {
    /// Search by meaning: files are found by what they're about, and filed where files like them are.
    case meaning
    /// Photo search and tags: photos are found by what's in them, and the clear ones get tags.
    case pictures

    var id: String { rawValue }

    /// The setting that says whether it's on (app/onenas/config.py). Off is set there; on is asked
    /// for at the feature's own address, which fetches the model first.
    var setting: String {
        switch self {
        case .meaning: "meaning_search"
        case .pictures: "picture_search"
        }
    }
}

/// How a smart feature stands. The NAS says of search by meaning what it says of photo search, so
/// both are read the same way. For search by meaning, `left` counts files.
typealias SmartState = PictureSearchState

/// Photo search on an Intel graphics chip: the owner's to try where the NAS has such a chip. OneNAS
/// rebuilds its worker for it, measures the chip against the processor, and uses it only when it's
/// clearly faster. A OneNAS from before 0.23.7 knows nothing of it.
struct PictureChip: Decodable, Equatable, Sendable {
    /// How the chip did against the processor.
    struct Test: Decodable, Equatable, Sendable {
        /// The chip is used: it was clearly faster, and gave the same answers.
        var use: Bool
        /// What eight photos took on the processor and on the chip, in thousandths of a second.
        var cpuMs: Double?
        var chipMs: Double?
        /// Why it isn't used, or how far the model that the chip needs has been downloaded.
        var why: String?
        /// It can't be measured yet.
        var waiting: Bool?
    }

    /// OneNAS sees an Intel graphics chip on the NAS.
    var there: Bool
    var on: Bool
    /// The worker is being rebuilt, for the chip or without it.
    var building: Bool
    /// The worker couldn't be built for it.
    var failed: Bool
    /// Nil until the chip has been measured.
    var test: Test?

    /// Whether there's anything to say of it on this NAS, by the web's rule.
    var isOffered: Bool { there || on || building }
    /// Something is still to come of it by itself.
    var isMoving: Bool { building || (on && (test == nil || test?.waiting == true)) }
}

extension OneNASClient {
    /// How one of them stands: whether it's on, whether its model is on the NAS or on its way, and
    /// how many files or photos are still to go through. Search by meaning is the owner's to ask about.
    func state(of feature: SmartFeature) async throws -> SmartState {
        switch feature {
        case .meaning: try await get("/api/meaning")
        case .pictures: try await pictureSearchState()
        }
    }

    /// Turns one on. The NAS answers at once and fetches the model afterwards, if it isn't there
    /// yet: `state(of:)` says how far that is. The owner's to do.
    func turnOn(_ feature: SmartFeature) async throws {
        switch feature {
        case .meaning: try await act("/api/meaning/setup")
        case .pictures: try await turnOnPictureSearch()
        }
    }

    /// Turns one off again, as the web app does: by its setting, and that setting alone. The model
    /// stays on the NAS, and so does what was learned with it. The NAS answers with all its settings,
    /// which nobody needs here: `state(of:)` says how the feature stands. The owner's to do.
    func turnOff(_ feature: SmartFeature) async throws {
        try await act("/api/settings", method: "PUT", .o([feature.setting: false]))
    }

    /// How photo search on the graphics chip stands. The owner's to ask about.
    func pictureChip() async throws -> PictureChip { try await get("/api/pictures/chip") }
    /// Has the worker rebuilt to try the chip, or rebuilt without it. The NAS says no while an update
    /// runs, and when there's nobody on it who can rebuild the worker.
    func usePictureChip(_ on: Bool) async throws { try await act("/api/pictures/chip", ["on": .b(on)]) }
}
