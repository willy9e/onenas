# OneNAS for iPhone: plan and notes

Where the iPhone app stands and what was decided, so work can continue from here.

**Where it stands** (2026-12-24): the app does what the web app does, page for page, in a look of its own. All
of it was run in the iPhone 18 Pro simulator (iOS 27.3) against `dev/test_server.py`; nothing below was tried on
a real iPhone since the rebuild, and the iPhone Duo layouts are still to do.

**The look.** Native SwiftUI, dark unless you choose otherwise (Settings, Appearance: Light, Dark or System, and
the web app's accent colors). The colors and the shared pieces (cards, buttons, chips, the mark) are in
`Shared/Look.swift` and `OneNAS/Parts/Theme.swift`, `Pieces*.swift`. It follows Increase Contrast and the
largest text sizes.

**How it's laid out.** Five tabs (Home, Files, Photos, Library, Search; which ones is yours to choose). Home is
cards: Review, Coming up, Carry on, Recent photos, Storage and backups, the add-ons' cards, Shortcuts, Recently
added. The button at its top left opens the web app's menu (Library, Organize, System, Add-ons), the gear opens
Settings. The tabs, shortcuts, Home's cards, the photo tile size, the appearance and the readers' looks belong to
the iPhone. Everything else that can be chosen is **the account's option, the same one the web app goes by**
(`GET/PUT /api/prefs`, `Parts/Options.swift`): the menu's order, hidden pages, headings and what's folded, each
page's options, spacing, dates, times and currency. A change on the phone shows on the web and the other way
round; it's kept while the NAS is away and sent later. The owner can set another account's menu and options and
lock some (People & sharing, Accounts).

**What's in it**
- Sign-in with a name, password and two-step code; "Forgot password?"; a new NAS's first password. An address that
  can be changed, and choices instead of a wait when the NAS doesn't answer (it's asked after 8 seconds).
- Search with every filter the web has, saved searches with alerts, smart albums, several results at once.
- Files: list or grid, sorting, several files at once (move, album, keep, trash, rename, combine into a PDF,
  make searchable, details, tags, category, sensitive), upload, new folder, sharing a folder with accounts, share
  links, upload links, locked folders, the Trash, History with undo.
- A file's page: open, share, details, rename, move, reminders, earlier versions; for a PDF: edit pages, split,
  fill in a form, sign, make searchable.
- Scanning: from the camera (a real iPhone only) or from photos; pages are cut out, turned and looked over before
  they're saved, and a scan is kept on the iPhone until the NAS has all of it.
- Photos (Immich's or the NAS's own folders), picking many, albums (shared and smart), People, Map, sensitive
  photos blurred or hidden everywhere, Live Photos.
- Library: movies and shows (the NAS converts what iOS can't play; subtitles, languages, quality, speed, next
  episode), books (EPUB and comics in the app's reader), audiobooks. Music with playlists, background playback,
  speed and a sleep timer.
- Review with filters, saved views, rules made from a suggestion, and its history; Rules; Automations; Coming up
  with a calendar; Duplicates, Similar photos and Free up space, which never let go of the last copy.
- Status, Storage pools, Tasks, Apps, Activity, Analytics, Import, Add-ons, a system check, Updates (also
  restarting OneNAS), Move to a new NAS.
- NAS settings: every group of the web's Settings under the same names, Security (password, two-step sign-in,
  signed-in browsers, the recovery email address), accounts and home folders, phones that send files, backups
  (the off-site copies with their state, "send now" and putting a folder back; the settings file), connections
  (Immich, inbox and email, alerts, the calendar's and Home Assistant's private links, cloud drives), the volumes
  OneNAS indexes, search by meaning and photo search. A connection can be tried before it's saved. "Find a
  setting" finds the NAS's settings and the account's own options.
- Ask, when the AI add-on is on (not tried: the test NAS has no add-ons).
- Outside the app: "OneNAS" in other apps' share sheet (`ShareExtension`), the NAS in Apple's Files app
  (`FilesExtension`: list, open, add, copy, rename, move and delete files; make, rename and delete folders; an
  open folder follows the NAS within about 20 seconds), files kept on the iPhone (`Parts/Offline.swift`, each
  account's own), and the photo backup (`Parts/PhotoBackup.swift`, each account's own choice).

**Not native, on purpose:** the steps that set up a new NAS and the add-ons' own pages (the AI add-on's "Run it
on this NAS" among them) open as the web's pages inside the app (`Parts/WebPage.swift`). **Not there:** passkeys
(Apple ties them to domains the app would have to list). What the NAS has no call for: replacing a file's contents
(so files opened from the Files app are read-only), sharing an album by a link, the originals of Immich's photos
(previews are shared), Live Photo marks in folder lists, renaming a saved search, moving something to the top of
the NAS (0.23.4 refuses it, also from the web's own "Top of the NAS", so the app's folder chooser leaves it out).

**Different from the web, on purpose:** the app asks before it deletes, replaces, restarts or signs something
out, whatever the account's "Ask 'are you sure?'" says (the web's usual setting asks only before deleting; the
option is listed under "Only in the web app"). The owner hasn't said which way they want it on a phone.

**Only on a real iPhone, so untried:** the document camera, the photo backup's nightly run and uploads that end
while the app is closed, the lock screen's playback buttons, AirPlay, waiting for Wi-Fi, the Files app there.
Also untried: add-ons' cards and pages and Ask (no add-ons on the test NAS), an iOS 18 simulator (only 27.3 is
installed; the app needs iOS 18).

**Tests:** `OneNASTests` (564 tests: most play the NAS's replies from a script, `ServerTests` talks to the test
server and expects its data as it is right after a start) and the UI test `OneNASUITests`.

The project file is written by `dev/make_project.py`: change targets and build settings there, not in Xcode.

To build and test from a shell (this Mac's selected tools are the command-line ones, so name Xcode):

    cd ios && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project OneNAS.xcodeproj \
      -scheme OneNAS -destination 'platform=iOS Simulator,name=iPhone 18 Pro' -derivedDataPath build test

The bundle ID, team ID and app group are in `Config/Base.xcconfig`. The bundle ID there is a stand-in.

## Decided

- **Fully native** SwiftUI. Web pages inside the app only for a new NAS's setup steps and the add-ons' own pages.
- **The look:** dark by default, and as much the person's own as the web app is (the owner, 2026-12-24).
- **Release:** TestFlight first, then the App Store. GitHub's Macs build and upload it (free for a public
  repo); the project must also open and run in Xcode as it is.
- **First version:** sign-in, home, search, browse, opening files, plus all of:
  1. Send to OneNAS: from any app's share menu, and scanning documents with the camera
  2. Automatic photo backup
  3. Photos, music and video
  4. Offline files, and the NAS inside Apple's Files app
- After that, everything else the web app does (the owner, 2026-12-23: "keep going until you achieve all the
  same functionality as the OneNAS webapp"). That's done; see the top of this file.
- It must work with the OneNAS people already run (0.23.4). Server changes are extras that the app does without
  when they're missing.

## Suggested layout

    ios/OneNAS.xcodeproj   folder-synchronized groups (Xcode 16+), so new files join their target by themselves
    ios/OneNAS/            the app
    ios/Shared/            API client, models, Keychain: compiled into the app and both extensions
    ios/ShareExtension/    "Send to OneNAS"
    ios/FilesExtension/    File Provider (NSFileProviderReplicatedExtension)
    ios/OneNASTests/  ios/OneNASUITests/
    ios/Config/            Info.plists, entitlements, .xcconfig (bundle ID, team ID, app group)

The app and extensions share an app group and a Keychain group. Accent `#4f5ca7`; the mark is
`app/onenas/static/brand/mark.svg`.

## The API, as the app needs it

Shapes: `app/onenas/schemas.py` (also as TypeScript in `app/web/src/api-types.ts`).

| What | Call |
|---|---|
| Is it OneNAS? | `GET /api/health` → `{ok, version}` (no sign-in) |
| Sign-in page's state | `GET /api/auth/state` → `needs_password`, `accounts`, `passkeys` |
| Sign in | `POST /api/login` `{password, name?, code?}`. 401 with `needs_code: true` asks for the two-step code; 429 is locked out |
| Who and what | `GET /api/config` → `me`, `immich`, `inbox`, `categories`, `thumb_exts` |
| Home | `/api/sidebar`, `/api/deadlines?days=&past=0`, `/api/suggestions/groups`, `/api/search?sort=newest&limit=` |
| Browse | `GET /api/browse?path=&sort=` → `folders` (some `locked`), `files` (3,000 at most) |
| Search | `/api/search`, `/api/facets`, `/api/suggest` (as you type) |
| A file | `/api/items/{id}`, `/api/file/{id}` (Range works), `/api/thumb/{id}?size=large` (WebP) |
| Change files | `POST /api/fs/folder`, `rename`, `move`, `trash` |
| Upload | `POST /api/fs/upload?path=&name=`, the file as the body. Never overwrites: a taken name gets (2) |
| Send with a device key | `POST /api/phone` makes a key; `POST /api/send` with `Authorization: Bearer on_…` |
| Photos | with Immich: `/api/photos/timeline?page=`, `/api/photos?q=`, `/api/immich/thumb/{id}?size=preview`, `/api/immich/video/{id}`; without: `/api/photos/nas?page=` |
| Music | `/api/music/albums`, `tracks`, `recent`, `playlists`; play from `/api/file/{id}` |
| Video | `GET /api/play/{id}` says what's in it. What iOS can't play as it is: `POST /api/play/{id}/start` → HLS; every 30 s `POST /api/play/s/{sid}` `{paused}`, and `{stop: true}` at the end |

## Things to know

- **Sessions are a cookie** (`onenas_session`, 30 days, renewed by use). Keep the token in the Keychain and send
  it as a `Cookie` header. For video, pass it to `AVURLAsset` with `AVURLAssetHTTPCookiesKey`. Send no `Origin`
  header, or changes are refused as cross-site.
- **The share extension suits a device key:** it can only add files, to one folder, doesn't expire, can be
  turned off alone, and its files are indexed at once. `/api/fs/upload` files show in Browse only after the
  worker's next scan.
- **Passkeys can't work in the app** at an address each person picks (Apple ties them to domains the app lists).
  Password and two-step code instead, with an optional Face ID lock on the app itself.
- **Plain http** is normal at home and over Tailscale, so the app needs `NSAllowsArbitraryLoads` with a reason
  for App Review, `NSLocalNetworkUsageDescription`, and a warning for http on a public address.
- **Photo backup:** upload into `<chosen folder>/2026/2026-12`, making folders first (409 means it's there). Compare
  name and size with `/api/browse` first, or reinstalling the app sends everything again as (2) copies. Use a
  background `URLSession` from files, plus `BGProcessingTask`. Say plainly that people who use Immich's own app
  don't need both.
- **App Review** needs a server to sign in to: plan a demo server or a built-in demo mode.

## Server changes worth making

- `/api/fs/upload` and `/api/send`: take the file's own date. Today an uploaded video is dated when it was sent.
- The original of an Immich photo through OneNAS. Today the app can only get the preview size.
- "OneNAS app on iPhone" in the activity log and the list of sign-ins (`activity.agent`).

## The test server

    python ios/dev/test_server.py        # http://localhost:8484, password Correct-Horse-42-Battery

It wipes the database it's pointed at (the name must have "test" in it) and `/tmp/onenas-ios`. Its stand-ins for
Tika and Immich listen on ports 19998 and 12283, not the usual 9998 and 2283, so the server's own tests (`tests/`)
can run beside it. It needs Postgres
with pgvector, ffmpeg, poppler, and `app/requirements.txt` plus `reportlab`. On a Mac (this is how this one
was set up; Homebrew's pgvector only fits Postgres 18 and 19, and Python 3.14 takes the requirements as they are):

    brew install postgresql@18 pgvector ffmpeg poppler && brew services start postgresql@18
    $(brew --prefix postgresql@18)/bin/psql postgres -c "CREATE ROLE onenas SUPERUSER LOGIN PASSWORD 'onenas'" -c "CREATE DATABASE onenas_test OWNER onenas"
    python3 -m venv ~/.venvs/onenas && ~/.venvs/onenas/bin/pip install -r app/requirements.txt -c app/constraints.txt reportlab
    PATH=/opt/homebrew/bin:$PATH ~/.venvs/onenas/bin/python ios/dev/test_server.py

Things the replies do that the shapes don't say: a file's `ext` has its dot (`.pdf`), and so do `thumb_exts`;
`kind` can be `pdf`; `/api/photos/nas` includes videos; `.m4a` files come as `audio/mp4a-latm`, which AVPlayer
won't open, so the app names the type itself (`AVURLAssetOverrideMIMETypeKey`). Up to 0.23.4 two PDF thumbnails
drawn at once can crash OneNAS, so the app asks for document thumbnails one at a time.

`NO_IMMICH=1` runs it without the stand-in Immich.

## Order of work

1. Xcode project, API client and models, with tests against the test server
2. Sign-in, home, search, browse, file viewing
3. Photos, music, video
4. Send, scan, photo backup
5. Offline files and the Files app
6. Every screen checked in the simulator (small and large iPhone, light and dark, large text), then on a real phone.
   Done in the simulator for the iPhone 18 Pro, dark, also at the largest text; the iPhone Duo and a real phone are next.
7. GitHub build and TestFlight upload, privacy details, App Store page. `.github/workflows/ios.yml` builds the
   app and runs the tests that need no server. Uploading to TestFlight needs the owner's Apple developer team,
   a real bundle ID in `Config/Base.xcconfig`, and an App Store Connect key as repository secrets.
