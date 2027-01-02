import Foundation

// Watching a film or an episode: what the web app's player (app/web/src/player.ts) asks the NAS for.

/// The video player's own names. The screen is `VideoScreen`; what works it and what it's drawn
/// with are in Pieces+Video.
enum Watching {
    /// What the NAS says about playing one file: `PlayInfo`, and the one thing that leaves out.
    struct Film: Sendable {
        var info: PlayInfo
        /// The tallest picture this NAS converts to: 2160 with a graphics chip that works, else 1080.
        var most: Int
    }

    /// The part of GET /api/play/{id} that `PlayInfo` doesn't read.
    fileprivate struct Ceiling: Decodable {
        var most: Int?
    }
}

extension NasbyClient {
    /// What's in a file, for the player. One request, read twice: as `PlayInfo`, and for how
    /// tall a picture the NAS will convert to. A NAS too old to say is taken to stop at 1080.
    func videoInfo(_ id: Int) async throws -> Watching.Film {
        let (data, http) = try await read(request("/api/play/\(id)"))
        try Self.check(http, data)
        let info: PlayInfo = try Self.decode(data)
        let ceiling = try? Self.decoder.decode(Watching.Ceiling.self, from: data)
        return Watching.Film(info: info, most: ceiling?.most ?? 1080)
    }

    /// Begins a session the way the web's player asks for one. `height` is 0 for the picture as it
    /// is (or as tall as the NAS converts), else 480, 720, 1080 or 2160; `audio` is one of
    /// `PlayInfo.audio`'s ids, nil for the first; `replaces` is the session this one takes over
    /// from, which the NAS stops.
    ///
    /// The NAS answers once there's something to play. Reading a big film and trying the graphics
    /// chip before the processor can take it more than a minute, so this waits longer than most.
    func videoStart(_ id: Int, at: Double, height: Int = 0, audio: Int? = nil, replaces: String? = nil) async throws -> PlaySession {
        var body: [String: J] = ["at": .d(at.isFinite ? max(0, at) : 0), "height": .i(height)]
        if let audio { body["audio"] = .i(audio) }
        if let replaces { body["replaces"] = .s(replaces) }
        var req = request("/api/play/\(id)/start", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(J.o(body))
        let (data, http) = try await sendAndWait(req, atMost: 130)
        try Self.check(http, data)
        return try Self.decode(data)
    }

    /// A file's subtitles as WebVTT, timed from the start of the film. `key` is one of
    /// `PlayInfo.subs`' ids. A track kept inside the file is read out of it the first time it's
    /// asked for, which takes a while on a long film, so this waits too.
    func videoSubtitles(_ id: Int, _ key: String) async throws -> String {
        let (data, http) = try await sendAndWait(request("/api/play/\(id)/subs/\(key)"), atMost: 300)
        try Self.check(http, data)
        return String(decoding: data, as: UTF8.self)
    }

    /// The note on a video's film strip. Asking about one that has none has the NAS make it.
    func strip(of id: Int) async throws -> PlayStrip { try await get("/api/play/\(id)/strip") }

    /// The strip's one picture. Not through `Pictures`: frames of a video are never kept on this device.
    func stripPicture(of id: Int) async throws -> Data { try await data(url("/api/play/\(id)/strip.webp")) }

    /// Marks a film or an episode as watched to its end, as the web's player does when one finishes.
    func videoFinished(_ id: Int) async throws {
        try await act("/api/library/progress/\(id)", method: "PUT", ["done": true])
    }

    /// The film or the show a file belongs to, found the way the web's player finds it when it's
    /// given a file alone: among the films first, then among the shows. Nil when it's in neither.
    func videoTitle(_ id: Int) async throws -> LibOne? {
        for tab in ["movies", "shows"] {
            do {
                return try await libraryOne(tab, id: id)
            } catch APIError.notFound {
                continue
            }
        }
        return nil
    }
}
