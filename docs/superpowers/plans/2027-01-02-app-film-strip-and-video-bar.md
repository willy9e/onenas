# Film strip and video bar: iPhone, iPad and Mac — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the apps, dragging the player's time bar shows a row of frames, and a video can shrink into a bar that keeps playing while the person uses the rest of the app.

**Architecture:** The strip is one picture from the NAS (`/api/play/{id}/strip`, `/strip.webp`), cut into frames on the device. For the bar, the player (`Watching.Deck`) stops belonging to its screen: an app-wide `Watching.Now` owns it and its loops, the screen and the bar are two views of it.

**Tech Stack:** SwiftUI, Swift 6, iOS 18, AVKit; the Mac target `NasbyMac` from the same code.

**Spec:** `docs/superpowers/specs/2027-01-01-video-film-strip-and-bar-design.md` (section "iPhone, iPad and Mac"). The NAS part is plan `2027-01-01-video-film-strip-and-bar.md`, released as 0.59.0.

## Global Constraints

- Read `AGENTS.md`: "The iPhone app" and "On the owner's Mac". `export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer`. Simulators by id, one test run per simulator, only one no other session uses.
- Only the iPhone 18 Pro Max, the iPhone Duo (folded and open), the iPad (Pro 13-inch, mini) and the Mac count.
- The Duo's screen is for content: the bar is one line, and takes no room when nothing plays.
- The Mac looks like the web portal: its bar is the web's bar (picture, title and time, slim time bar, back 10, play or pause, ahead 30, Full size, Close).
- A NAS that can't make frames (`PlayInfo.strip` missing or false) is offered no strip: the time alone, as today.
- Frames are never written to disk on the device, and are dropped when the account signs out or the NAS is switched.
- Names: "film strip", "video bar". Labels: "Keep playing in a bar", "Full size", "Close".
- iPhone-only code stands between `#if os(iOS)` and `#endif`; what only the Mac has goes in `ios/NasbyMac/`. Targets change only in `ios/dev/make_project.py`.

## Review Focus

- A phone call, or leaving the app, while the video is in the bar: picture in picture and the lock screen's controls still work, and coming back shows the bar.
- Signing out, or the NAS going away, while a video is in the bar: the video ends, the bar goes, nothing of it stays.
- A video opened from inside another cover (an album): no shrink button there, since the bar would be hidden behind that cover.
- Opening a second video while one is in the bar: the first saves its place and ends; only one plays.
- The open Duo and its fold: the strip and the bar's controls keep clear of the fold as the player's controls do.

---

### Task 1: A longer test film (`ios/dev/test_server.py`)

- [ ] Add `Movies/Night Ferry (2020).mp4`: 3 minutes, `testsrc` (it shows a running counter), with three chapters ("Leaving", "Open water", "The far shore") from a metadata file, as the audiobook's chapters are made. Run the server once (own database, `PORT`, `WORK`, `TIKA_PORT`, `IMMICH_PORT`; `CODE` unset) and check `/api/play/{id}` says `strip: true` with three chapters. Commit.

### Task 2: The film strip

**Files:** `ios/Shared/Models/Models.swift`, `ios/Shared/API/NasbyClient+Video.swift`, new `ios/Nasby/Media/FilmStrip.swift`, `ios/Nasby/Media/VideoScreen.swift`, `ios/Nasby/Parts/Pieces+Video.swift`, tests new `ios/NasbyTests/FilmStripTests.swift`.

**Produces:**
- `PlayInfo.strip: Bool?`; `struct PlayStrip: Codable, Sendable { state: String; step: Double; count, cols, w, h: Int }`.
- `NasbyClient.strip(of id: Int) async throws -> PlayStrip`; `NasbyClient.stripPicture(of id: Int) async throws -> Data` (through `data(_:)`; not through `Pictures`, so nothing is kept).
- `Watching.Strip` (a value: the `PlayStrip` and a `CGImage`): `static func index(at t: Double, step: Double, count: Int) -> Int` = `min(count - 1, max(0, Int(t / step)))`; `func frame(at t: Double) -> CGImage?` (cropped cell); `static func times(around t: Double, step: Double, length: Double, each: Int) -> [Double]` — `t + d*step` for `d` in `-each...each`, without those `< 0` or `>= length`; `static func each(forWidth w: CGFloat) -> Int` = `w >= 600 ? 2 : 1`; `static func chapter(at t: Double, in: [PlayChapter]) -> String?` — the last whose `at <= t`.
- `Deck.strip: Watching.Strip?`, filled by `Deck.findStrip()`: only when `film.info.strip == true`; while "making" asks again every 5 s for at most 3 minutes and stops when the deck is closed.
- `FilmStripRow` (a view): `strip`, `time`, `length`, `chapters`, `at` (0...1 along the bar), available width. Middle frame 1.5 times the others with the time and the chapter's name over its foot; without a strip, the time alone in the same place. Side frames 96 pt wide on wide screens, 72 pt where `each == 1`. The row is centred on `at` and kept inside the bar's width; on the open Duo it keeps clear of the fold by the player's existing rule (`fold` / `foldAcross`).
- `VideoScreen`: the row sits directly above `TimeBar` while `held != nil`. On the Mac it also shows while the pointer is over the `Scrubber` (`onContinuousHover`, in `ios/NasbyMac/` or under `#if os(macOS)`).

- [ ] Tests first (`FilmStripTests`, plain XCTest like `LayoutFixTests`): `index(at: 454, step: 10, count: 72) == 45`; `index(at: 9999, …) == 71`; `times(around: 5, step: 10, length: 720, each: 2) == [5, 15, 25]`; `each(forWidth: 430) == 1`, `each(forWidth: 744) == 2`; `chapter(at: 61, in: [0, 60, 120]) ==` the second; a `PlayInfo` without `strip` decodes and gives `nil`; a `PlayStrip` decodes from the NAS's JSON; `frame(at:)` of a made-up 320x180 sheet (2 cols, 2 rows) gives the 160x90 cell with the right colour.
- [ ] Fail, implement, pass on one simulator and in `NasbyMacTests`; `bash ios/dev/typecheck_mac.sh` shows nothing new; commit.

### Task 3: The player outlives its screen

**Files:** `ios/Nasby/Media/VideoScreen.swift`, new `ios/Nasby/Media/WatchingNow.swift`, `ios/Nasby/NasbyApp.swift`, `ios/NasbyMac/MacMain.swift`, `ios/Nasby/Session.swift`, `ios/Nasby/Media/MusicPlayer.swift`, tests new `ios/NasbyTests/VideoBarTests.swift`.

**Produces (`Watching.Now`, `@MainActor @Observable`, one per app, in the environment):**
- `private(set) var deck: Watching.Deck?`, `private(set) var what: Playable?`, `var isFull: Bool` (the screen is up), `var inBar: Bool { deck != nil && !isFull }`.
- `func take(_ deck: Deck, for what: Playable)` — called by `VideoScreen` when it starts: closes any other deck first (its place is saved), then owns this one and runs its `keepAlive` and `rememberNowAndThen` loops as tasks of its own (they move out of the view's `.task`s).
- `func shrink()` — `isFull = false`; the screen dismisses without closing the deck.
- `func grow()` — `isFull = true`; a root cover (one, in `NasbyApp` / `MacMain`) shows `VideoScreen` for the deck that's there.
- `func close()` — closes the deck once (`Deck.close()`), gives the sound back, clears `deck` and `what`.
- `VideoScreen` takes an existing deck or makes one; `onDisappear` closes only when `now.deck` isn't this deck or the person chose Close. New parameter `canShrink: Bool = true`; `PhotoAlbumsView`'s `AlbumPlayer` passes `false`.
- `Session.signOut()` and switching the NAS call `now.close()`. `MusicPlayer` starting to play calls `now.close()` (one bar, one sound).

- [ ] Tests first (`VideoBarTests`, with a deck that talks to no NAS, as `PhotosFixTests` hosts one): take then shrink keeps the deck open and `inBar`; grow sets `isFull`; close closes the deck exactly once and clears it; taking a second deck closes the first; starting music closes it; signing out closes it.
- [ ] Fail, implement, pass; existing `VideoFixTests`, `PhotosFixTests`, `MusicTests`, `TuneT6Tests` still pass; commit.

### Task 4: The video bar

**Files:** new `ios/Nasby/Media/VideoBar.swift`, `ios/Nasby/NasbyApp.swift` (`Strips`), `ios/Nasby/Media/VideoScreen.swift` (the button), `ios/NasbyMac/*` as needed, tests in `VideoBarTests`.

- `VideoBar`: height 50, `.footStrip()`, in `Strips` where `MiniPlayer` is; `MiniPlayer` isn't shown while `now.inBar`. Content: the moving picture (`Picture`, 16:9, 38 pt high, small corners), title and time in two lines, play or pause, Close. Where the bar is at least 500 pt wide (`static func isWide(_ w: CGFloat) -> Bool`): also a slim time bar, back 10, ahead 30 and Full size. A tap on the picture or the title grows it. Buttons are 44 pt to tap.
- `VideoScreen`: a button at the top left, before the title, chevron down, label "Keep playing in a bar", shown when `canShrink`; it calls `now.shrink()` and dismisses. The existing close button stays Close.
- Picture in picture and the lock screen keep working from the bar: `Pip.attach` rebinds to the bar's layer.
- [ ] Tests: `isWide(430) == false`, `isWide(744) == true`; `Strips` shows `VideoBar` and not `MiniPlayer` when `inBar` (hosted in a window, as `PhotosFixTests` does).
- [ ] Implement; tests pass on iOS and Mac; `typecheck_mac.sh` clean; commit.

### Task 5: Seen, said, shipped (coordinator)

- [ ] Run against a test NAS that has 0.59.0 and look: iPhone 18 Pro Max, iPhone Duo folded and open, iPad Pro 13-inch, iPad mini, the Mac; light and dark. Strip while dragging, shrink, browse, grow, close, music after video, leave the app and come back, an old NAS stand-in without `strip`.
- [ ] Raise the app's version in `ios/dev/make_project.py`; changelog line; pull request; checks (GitHub's Mac if free, else the same tests here); merge. The upload to TestFlight waits for the owner's yes.
