# OneNAS for iPhone: plan and notes

Where the iPhone app stands and what was decided, so work can continue from here.

**Done so far** (2026-12-23): steps 1 to 5 of the order of work below, and a first pass at the web app's other
pages. Everything here was run in the simulator against `dev/test_server.py` unless a line says otherwise.

- Sign-in, home, browse, search, a file's page (open, share, rename, move, trash, add to album, keep on the iPhone).
- Photos (Immich or the NAS's own), music with background playback, video (direct or HLS).
- Upload files and photos and scan documents from inside the app; "OneNAS" in other apps' share sheet
  (`ShareExtension`, with a device key the app makes at sign-in and removes at sign-out).
- Automatic photo backup (`Parts/PhotoBackup.swift`): background `URLSession`, `<folder>/YYYY/YYYY-MM`, checks
  name and size on the NAS so a reinstall sends nothing twice. Sends the original of each photo; a Live Photo's
  video half and edits aren't sent. Whether, where to and how is each account's own choice on each NAS; what's been
  sent is remembered per NAS and folder, whatever address the NAS is reached at. The library is looked through at
  every opening. The nightly `BGProcessingTask` nudge and uploads that end while the app is closed can only be tried
  on a real iPhone.
- Files kept on the iPhone (`Parts/Offline.swift`), and the NAS in the Files app (`FilesExtension`): list, open,
  add, copy, rename, move and delete files (to OneNAS's Trash); make, rename and delete folders. All of it was tried
  in the simulator's Files app, also with files of the same name in the way; none of it on a real iPhone yet.
  Not there: changing a file's contents in place (the NAS has no way to replace a file) and moving folders (to
  another drive that's a long copy, and iOS asks again meanwhile).
  iOS shows a folder it knows as it was when it last asked, and asks only when told that something has changed. So
  while a folder is open in Files the extension looks at it every 20 seconds (`FolderEnumerator.follow`), and all
  the folders Files has been shown are looked at when the app is opened (`Shared/FilesRound.swift`). A folder is
  known to iOS by the path it had at first (`FolderMarks`): the NAS has no numbers for folders.
- Review (move, move elsewhere, leave, move all), Library (movies, shows, audiobooks play; comics read page by
  page; other books open as files), Albums, Trash, Tasks (pause, night only, scan now), Status, Activity.
  Review, Status and Library were looked at; the others are covered by `ServerTests.testMorePages` only.
- Tests: 7 model tests and 14 against the test server pass, and the UI test. An app icon drawn from the mark.

- NAS settings (the app's Settings, then NAS settings): your password; for the owner, two-step sign-in and
  signed-in devices, accounts, share links and upload links, add-ons (add and remove), and ten pages of the
  NAS's settings written from one table in `Screens/NASSettingsView.swift` (`SettingGroup.all`), saved with
  `PUT /api/settings`, only what changed. A file's Actions menu makes a week-long share link.
  `ServerTests.testNASSettings` covers the calls; the settings form and the Security page were looked at.
  Turning two-step on, changing a password and the account editor weren't tried by hand.

- Edit a file's details (Actions, then Edit details): title, summary, category, type, from, amount, dates, tags.
  On a file, the NAS's `locked` means "details edited by hand", not "in a locked folder".

**Still to do for "everything the web app does":** in Settings: passkeys, the menu and per-account options,
search by meaning and photo search (they download models), "send a test" and "check now" buttons, rules and
automations, cloud accounts; the add-ons' own pages; People
and faces, the photo map, duplicates and cleanup, saved searches and search filters beyond kind, share links and
upload links, PDF tools, locked folders, an EPUB reader, resuming a video where it was left, playlists' editing.
Sign-in with a two-step code and with named
accounts is written but untried (the test server has neither). Not yet checked on a small iPhone or a real one.

The project file is written by `dev/make_project.py`: change targets and build settings there, not in Xcode.
The app needs iOS 18.

**The goal has grown** (the owner, 2026-12-23): after the first version's steps, keep going until the app does
everything the web app does: Review, Library, Albums, Tasks, Status, Settings and the add-ons' pages too.

To build and test from a shell (this Mac's selected tools are the command-line ones, so name Xcode):

    cd ios && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project OneNAS.xcodeproj \
      -scheme OneNAS -destination 'platform=iOS Simulator,name=iPhone 18 Pro' -derivedDataPath build test

The bundle ID, team ID and app group are in `Config/Base.xcconfig`. The bundle ID there is a stand-in.

## Decided

- **Fully native** SwiftUI. No web pages inside the app.
- **Release:** TestFlight first, then the App Store. GitHub's Macs build and upload it (free for a public
  repo); the project must also open and run in Xcode as it is.
- **First version:** sign-in, home, search, browse, opening files, plus all of:
  1. Send to OneNAS: from any app's share menu, and scanning documents with the camera
  2. Automatic photo backup
  3. Photos, music and video
  4. Offline files, and the NAS inside Apple's Files app
- Later versions: Review, Library, Albums, Tasks, Status, Settings and the add-ons' pages, also native.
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

It wipes the database it's pointed at (the name must have "test" in it) and `/tmp/onenas-ios`. It needs Postgres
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
6. Every screen checked in the simulator (small and large iPhone, light and dark, large text), then on a real phone
7. GitHub build and TestFlight upload, privacy details, App Store page. `.github/workflows/ios.yml` builds the
   app and runs the tests that need no server. Uploading to TestFlight needs the owner's Apple developer team,
   a real bundle ID in `Config/Base.xcconfig`, and an App Store Connect key as repository secrets.
