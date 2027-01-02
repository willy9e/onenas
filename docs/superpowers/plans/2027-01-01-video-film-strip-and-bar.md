# Film strip and video bar: NAS and web — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dragging the web player's time bar shows a row of frames, and the player shrinks into a bar that keeps playing while the person browses.

**Architecture:** A new server module makes one sheet of small frames per video into the cache (ahead of time in the worker, or when first asked for), served through the same check as playing. The web player draws the strip from that one picture, and turns into the bar by a change of class on the same element, so the `<video>` and its session are never rebuilt.

**Tech Stack:** Python 3.12, FastAPI, ffmpeg, Pillow; strict TypeScript without a framework; one stylesheet.

**Spec:** `docs/superpowers/specs/2027-01-01-video-film-strip-and-bar-design.md`. The apps are a second plan.

## Global Constraints

- Read the repository's `AGENTS.md`, above all "What must never break" and "On the owner's Mac". Server tests run only through the queue given there; never plain `pytest`.
- A frame is never sent to anyone who may not play the video: both addresses go through `library._file`.
- About one frame every 10 seconds, at most 240 per video, each 160 px wide; no sheet for a video under 60 seconds.
- Sheets live in `$CACHE_DIR/strips/`; a drive that's away deletes nothing.
- No `any`, `@ts-ignore`, `@ts-nocheck`. CSS uses the type and corner variables at the top of `app.css`; things to tap are at least 44 px on touch.
- The name is Nasby. Nothing private in code, tests or commits. Commit as the author of the last commit on `origin/main`.
- Names, everywhere: "film strip" (the row of frames), "video bar" (the shrunk player). Button hints: "Keep playing in a bar", "Full size", "Close".

## Review Focus

- A video with few key frames (one every 30 s or more): the sheet still has `count` cells; neighbours may repeat, none is missing or black.
- A portrait or very wide video: cell height follows the picture's shape (display aspect), capped so a cell is never taller than 160 px.
- The file changes or disappears while its sheet is being made: no half sheet is left, the state is "none" or "making", never "ready".
- Music is started while the video bar is up: the video closes and saves its place; two sounds never play.
- The page is left (Back, another menu entry) during the "Next in 8" countdown: the countdown goes on in the bar and the next episode starts there.

---

### Task 0: The reply says whether frames can be made (done by the coordinator before the others start)

**Files:** Modify `app/nasby/schemas.py` (`PlayInfo`: `strip: bool`; new `PlayStrip`), run `python app/web/tools/gen_api_types.py`.

**Produces:**
```python
class PlayStrip(TypedDict):
    state: str            # "ready" | "making" | "none"
    step: float           # seconds between frames (0 unless ready)
    count: int            # frames in the sheet
    cols: int             # frames per row
    w: int                # one frame, px
    h: int
```

### Task 1: Making a sheet (`app/nasby/strips.py`)

**Files:** Create `app/nasby/strips.py`, `tests/test_strips.py`.

**Produces:**
- `DIR = os.path.join(CACHE_DIR, "strips")`, `VERSION = "v1"`, `MOST = 240`, `STEP = 10`, `WIDTH = 160`, `COLS = 16`, `SHORTEST = 60`
- `can(item: dict, duration: float | None) -> bool` — a video, not a DVD in pieces (`dvd.source` gives another path), `duration >= SHORTEST`, ffmpeg present.
- `paths(item) -> tuple[str, str]` — `{DIR}/{id}-{int(mtime)}-{VERSION}.webp` and the same with `.json`.
- `layout(duration: float, width: int, height: int) -> dict` — `step = max(STEP, ceil(duration / MOST))`, `count = int(duration // step)`, `cols = min(COLS, count)`, `w = WIDTH`, `h` = even, from the display shape, at most 160.
- `state(item) -> PlayStrip` — "ready" with the note's numbers when both files exist; "making" while its lock file is younger than 30 minutes; else "none". Makes nothing.
- `make(item) -> bool` — one ffmpeg pass: `-skip_frame nokey`, `fps=1/step`, `scale=w:h`, `tile=colsxrows`, one JPEG into a temp file in `DIR`, then to WebP as `thumbs._to_webp` does, the note written last, both with `os.replace`. Takes the lock with `O_EXCL` (`...webp.making`); returns False if someone else holds it. Removes older sheets of the same id. A failure writes `.none` with the reason, as thumbnails do, and isn't tried again for `thumbs.NONE_FOR`. Timeout 900 s. Checks `mtime` of the file again before the final rename.
- `ask(item) -> PlayStrip` — `state`; if "none" and not failed lately, starts `make` in one background thread (one at a time per process) and answers "making".
- `sweep(conn) -> int` — removes sheets whose id is no longer in `items`; returns how many.

- [ ] Tests first, in `tests/test_strips.py`, with a video made by ffmpeg in the test (`testsrc`, 90 s, 320x180, and one with `-g 900`): `layout(7200, 1920, 1080) == {"step": 30, "count": 240, "cols": 16, "w": 160, "h": 90}`; `layout(90, 1080, 1920)["h"] == 160`; `make` gives a WebP of `cols*w` by `rows*h` and a note with `count == 9`; a second `make` while the lock is held returns False and makes nothing; after the file's mtime changes `state` is "none" and a new `make` removes the old sheet; `sweep` removes only the sheet of a deleted item; a source that vanishes mid-way leaves no `.webp`.
- [ ] Run them through the queue and see them fail; implement; see them pass; `mypy` in `app/`; commit.

### Task 2: The two addresses

**Files:** Modify `app/nasby/player.py`, `app/nasby/rights.py` (line with `/api/play/(\d+(/subs/\w+)?|s/.+)` becomes `/api/play/(\d+(/subs/\w+|/strip(\.webp)?)?|s/.+)`), test `tests/test_strips_rights.py`.

**Consumes:** Task 1. **Produces:**
- `GET /api/play/{item_id}/strip -> PlayStrip` — `library._file`, then `strips.ask`; "none" when `strips.can` is false.
- `GET /api/play/{item_id}/strip.webp` — `library._file`; 404 unless ready; `delivery.file_reply` with `Cache-Control: private, no-store`.
- `info()` gains `"strip": strips.can(it, duration)`.

- [ ] Tests first, following how the newest `tests/test_round*.py` sets up accounts: owner, Admin and Editor get 200; an account kept to another folder gets 404 on both addresses, also with the sheet already in the cache; a video marked sensitive is refused to an account that may not see sensitive items exactly as `/api/play/{id}` refuses it; a video in a locked folder gives 404 to the Admin; the picture's reply has `no-store` and the type `image/webp`; an item that isn't a video gives state "none".
- [ ] Fail, implement, pass, `mypy`, commit.

### Task 3: Ahead of time, and cleaning up

**Files:** Modify `app/nasby/background.py` (beside the thumbnails' pass; follow its `thumbs_ahead_*` pattern with state keys `strips_ahead_top` / `strips_ahead_low`, one video per turn), tests in `tests/test_strips.py`.

- Skip the turn while `os.listdir(player.DIR)` is not empty (a video is being converted for playing), and while thumbnails still have a batch to do.
- `strips.sweep` once a day (state key `strips_swept`).
- [ ] Tests: a turn makes the newest video's sheet and moves the mark; a folder in `hls/` makes the turn do nothing; an item whose drive is away (row there, file missing) keeps its sheet after `sweep`.
- [ ] Fail, implement, pass, `mypy`, commit.

### Task 4: The film strip on the web

**Files:** Create `app/web/src/player-strip.ts`; modify `app/web/src/player.ts`, `app/nasby/static/app.css`.

**Consumes:** `PlayStrip`, `PlayInfo.strip` from `api-types.ts`.
**Produces (`player-strip.ts`):**
- `loadStrip(id: number, alive: () => boolean): Promise<Strip | null>` — asks `/api/play/{id}/strip`; while "making" asks again every 5 s for at most 3 minutes and only while `alive()`; when ready fetches the picture as a blob and returns `{ ...note, url }` (an object URL). Never throws.
- `dropStrip(s: Strip | null): void` — revokes the URL.
- `cell(s: Strip, t: number): { x: number; y: number }` — frame `min(count - 1, floor(t / step))`, its place in the sheet in px.
- `paintStrip(el: HTMLElement, s: Strip | null, t: number, total: number, label: string, at: number): void` — fills `el` with five frames (three when `innerWidth <= 820`) at `t - 2*step … t + 2*step`, leaving out those before 0 or after the end, the middle one 1.5 times the size with the time and `label` (the chapter's name); with `s` null, the time alone. `at` is 0..1 along the bar: the row is centred on it and kept inside the player.

In `player.ts`: a `<div class="vpstrip" id="vpstrip" hidden>` inside `.vpbot` above `#vpk`. Shown on `pointermove` over `#vpk` (mouse only, place from the pointer's x) and during `oninput`; hidden on `pointerleave` and after `onchange`. The strip is loaded in `openPlayer` when `info.strip`, kept on `P`, dropped in `closePlayer` and when another video opens. The chapter's label is the last of `info.chapters` at or before `t`. The arrow keys must not show it: `oninput` shows it only between `pointerdown` and `pointerup`/`touchend` on `#vpk`.

- [ ] Implement. Type check as `AGENTS.md` says and compare with the same run on `main`; commit.

### Task 5: The video bar on the web

**Files:** Modify `app/web/src/player.ts`, `app/web/src/music.ts`, `app/nasby/static/app.css`.

**Produces (`player.ts`):** `shrinkPlayer(): void`, `growPlayer(): void`, `export const playingVideo = (): boolean`.

- `draw()`: `.vptop` becomes: `#vpm` (icon: a chevron down; add one to the icon set if there is none; hint and label "Keep playing in a bar"), the title, then `#vpx` at the right with the icon for closing (label "Close"). A new `<div class="vpbar">` holds what only the bar shows: title and time (`#vpbt`, `#vpbc`), a slim time bar (`#vpbk`, range like `#vpk`, seeks on change), back 10, play or pause, ahead 30, `#vpbg` "Full size", `#vpbx` "Close".
- `shrinkPlayer`: leaves the browser's full screen, adds `mini` to `#vp`, swaps `body.playing` for `body.vmini`, hides the strip. `growPlayer` is the reverse. A click on the small picture or the title grows it (the click on the video toggles play only at full size).
- `hashchange`: `shrinkPlayer()` in place of `closePlayer()`. `openPlayer` on a shrunk player grows it first.
- `keys()` does nothing while shrunk. `show()`'s hiding of the controls applies only at full size.
- `tick()` also fills the bar's clock, time bar and play icon.
- CSS: `.vp.mini` takes `.player`'s place and look by joining its selectors (`.player,.vp.mini{…}` and the same inside the 820 px rule), with `color:var(--ink)`; its video is 78x44 (64x36 at phone width) with `--r-s` corners; `.vp.mini .vptop,.vp.mini .vpbot,.vp.mini .vpup:not([hidden])` placement: top and bottom bars hidden, `.vpup` shown above the bar; `.vp:not(.mini) .vpbar{display:none}`. `body.vmini .content` gets the padding `body.hasplayer` gives; `body.vmini #player{display:none}`. At phone width the bar shows the picture, the title, play or pause and Close only. Buttons are 44 px on touch.
- `music.ts`: `playQueue` calls `closePlayer()` first when `playingVideo()`, so starting music ends the video and saves its place.

- [ ] Implement. Type check as above; commit.

### Task 6: Said and seen (coordinator)

- [ ] `CHANGELOG.md` under `## Unreleased`; the README where it describes the player.
- [ ] Build with `build_web.py`, run a test NAS of its own, and look: strip with mouse and touch, a video with no sheet yet, shrink/grow/Back/Close, music after video, video after music, Next-in-8 in the bar, a search field's space key; light and dark, desktop and phone width; as owner and as an account kept to one folder.
- [ ] Measure `strips.make` on a two-hour film; fewer frames if it's over a minute.
- [ ] Pull request, all checks, release as `AGENTS.md` "Shipping" says.
