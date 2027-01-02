# A film strip while you look for a place, and a video bar that keeps playing

1 January 2027. Chosen by the owner from six sketches: the film strip ("B") and the bar at the bottom ("2").

## Why

Two things are slow in Nasby's video player today.

- **Finding a place.** Dragging the time bar shows only a time. You let go, wait, see you're wrong, and drag again.
- **Doing anything else.** The player covers the whole page, and leaving the page ends the video. Music has a bar that keeps
  playing while you browse; video has nothing like it.

## What the person gets

### The film strip

- Pointing at the time bar with a mouse, or dragging it with a mouse or a finger, shows a row of small frames just above the
  bar: five on a wide screen, three at phone width. The middle one is the place you'd land on. It's larger and carries the
  time, and the chapter's name if the movie has chapters. The others show what's about ten seconds before and after.
- Letting go seeks, as today. Moving away from the bar hides the strip.
- The arrow keys and the 10 and 30 second buttons don't show it.
- While a video has no frames yet, or the NAS can't make them, the row shows the time alone. Nothing waits, nothing spins.

### The video bar

- The player gets one new button at its top left, **Keep playing in a bar**. The browser's Back does the same. The video
  shrinks into a bar where Music's bar sits, and goes on playing while the person browses.
- The bar holds, in one line: the moving picture (small, 16:9), the title and time, a slim time bar, play or pause, back 10,
  forward 30, **Full size**, and **Close**. A tap on the picture or title is Full size too. At phone width it's the picture,
  the title, play or pause and Close, above the tab bar.
- **Close** (in the bar or in the player) ends the video and saves the place, as closing does today.
- One bar at a time. A video pauses music, as today. While the video bar is there, Music's bar is hidden; when the video is
  closed, Music's bar is back, paused.
- The player's keys (space, arrows, F, M) work only at full size, so typing in a search field never pauses a movie.
- Reloading or leaving Nasby ends the video; the place was saved.

## Not in this

- Play buttons on posters, and a Watch page: shown to the owner, not chosen.
- The page of a shared link keeps its player as it is. Frames there would need an address of their own that's open to the
  public, and that is a decision of its own.
- Videos played inside the preview of a file (not from the Library) keep playing in place, without a bar.
- Nothing is sent outside the network, and no AI is involved.

## It would be a failure if

- a frame of a video showed to anyone who may not play that video: a sensitive one, one in a locked folder, one outside an
  account's folders. That includes the frames left in the cache;
- making frames slowed down a video that's playing, or the first scan of a big NAS;
- the bar took a band of the page for itself when nothing plays.

## How it's built

### Frames

- **One sheet per video.** About one frame every 10 seconds, at most 240 per video (a long film spreads them wider), each 160
  px wide, all in one WebP picture laid out in a grid, with a small note beside it: how many, how far apart, how big.
  Roughly 1 MB for a two-hour film.
- **Where.** `$CACHE_DIR/strips/{id}-{mtime}-v1.webp`, like thumbnails: by item and the file's date, so a changed file gets new
  frames. The worker can write there.
- **When.** The worker makes them in the background after a video is indexed, one video at a time, behind thumbnails and
  never while a video is being converted for playing. Playing a video that has none puts it at the front of that line.
  Two requests for the same video make it once.
- **Reading only key frames** (`-skip_frame nokey`) keeps a two-hour film to well under a minute on a NAS. To be measured on
  the test NAS before it's settled; if it's slower, fewer frames.
- **Addresses.** `GET /api/play/{id}/strip` (the note, or "not yet") and `GET /api/play/{id}/strip.webp`. Both go through
  `library._file`, the same check as playing, so scope, locks and the sensitive mark hold. Both are added to `rights.TABLE`.
  The picture is sent with `delivery.file_reply` and isn't kept by the browser longer than the session.
- **Clean-up.** When an item is gone from the index for good, its sheet goes. A drive that's away deletes nothing.
- The player's reply (`/api/play/{id}`) says whether the NAS can make frames at all, so the apps know what to offer.

### Web

- The strip is drawn by the player above `#vpk`, from the one sheet, by position. No request per frame.
- Shrinking doesn't rebuild the player. The same `<video>` and the same playing session stay; only the frame around it
  changes from the full-screen layer to the bar. So nothing re-buffers, and the heartbeat to the NAS goes on.
- The bar uses Music's `.player` look and place, and `body.hasplayer` for the room under the page. No second style.
- The change to what Back does: today a change of page closes the player. After this, it shrinks it.
- This is written in the page's TypeScript as it stands. The player hasn't moved to Svelte; when it does, this moves with it.

### iPhone, iPad and Mac (second stage)

- The app's own time bar gets the same strip, from the same sheet.
- iPhone and iPad already have picture in picture for leaving the player; the bar is added where Music's small player sits,
  for staying in the app. The Mac gets the bar as on the web.
- Offered only when the NAS says it can make frames.

## Stages

1. The NAS and the web page: one release. Starts after the open change to the player's subtitles is merged, as both touch
   the same files.
2. The apps: one release of the app.

## Ways considered

**Looking for a place**
- *One picture above the bar.* What most players do; least on screen. Recommended, not chosen.
- *Film strip.* Chosen: it shows what's before and after, so one look is enough. Costs a band of the picture while dragging.
- *The whole screen follows.* Nothing extra to draw, but over a slow line the big picture lags behind the finger.

**Where frames come from**
- *One sheet made ahead.* Chosen: one download, instant while dragging, no load on the NAS during playing.
- *A frame made on request for each place.* No storage, but each costs the NAS a second, which is too slow to drag by.
- *Frames read in the browser from the video.* Doesn't work for videos the NAS converts while playing.

**Keeping it playing**
- *A bar like Music's.* Chosen.
- *The browser's own picture in picture.* Free, but it floats outside the page, has no title or time bar, and Firefox has no
  way to start it from a page.

## Tests that must exist

- The two addresses as owner, Admin, Editor and an account kept to one folder, with a locked folder present; a sensitive
  video; a video that was moved out of an account's folders while its sheet is in the cache.
- Two requests at once make one sheet. A drive that's away: no sheet, "not yet", nothing deleted.
- A changed file gets a new sheet; a deleted item's sheet goes.
- In the browser: shrink and grow keep the place and the sound; Back shrinks; Close saves the place; music returns paused;
  space in a search field doesn't pause.

## Left to the builder

The exact sizes of the frames on screen, the icons, and the wording of the two new buttons' hints, after the drawing the
owner has seen.
