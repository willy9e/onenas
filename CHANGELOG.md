# Changelog

All notable changes. Versions follow [semver](https://semver.org): MAJOR for breaking changes
to setup or data, MINOR for new features, PATCH for fixes.

## Unreleased

## 0.61.0 - 2027-01-02

### New

- **Looking for a place in a movie shows you what's there.** Point at the player's time bar, or drag it, and a row of
  small frames appears above it: the place you'd land on in the middle, with its time and chapter, and what comes just
  before and after beside it. Nasby makes the frames once per video, in the background or when you first play it; until
  they're there you see the time alone. Videos under a minute, and DVDs kept as folders, have none.
- **A video keeps playing while you browse.** The new button at the player's top left, or your browser's Back, shrinks the
  video into a bar at the bottom, where Music's bar sits: picture, title, time bar, play and pause, and a button back to
  full size. Starting music ends the video and remembers where you were.

### Fixed

- The player's time bar no longer has a thin frame around it.

## 0.60.2 - 2027-01-02

### Fixed
- An upload that a tunnel or proxy turns away says why: “couldn't upload 1 (film.mkv: )” ended without a reason. A file too big for what's between the browser and the NAS is now said to be that (Cloudflare's tunnel stops at 100 MB), and so is a NAS that didn't answer the tunnel, each with the error's number. The same holds wherever else the page got a no without words, and on the page behind a link for getting files.

## 0.60.1 - 2027-01-02

### Fixed
- Subtitles kept inside a movie: the first time you pick one, Nasby reads all of the movie's subtitle tracks in one go, so the next language is there at once. Asking twice no longer starts two reads that got in each other's way.
- The player says what's happening with subtitles, on the web and in the apps: that it's reading them out of the video (a long one takes a few minutes the first time), that a track has no lines, and “No subtitles” when a video has none, where the menu used to be missing.
- On the web, subtitle and sound tracks are named by their language (“English”, not “eng”), as in the apps.

## 0.60.0 - 2027-01-02

### New
- Shared links show who used them, on the web and in the iPhone, iPad and Mac apps: each link says how often it was opened and downloaded from and by how many visitors. Press a link for the last 14 days, how much was sent, where the visitors were, where they came from, what they opened it on and the files downloaded most. Only whoever can see the link in the list can see its numbers.
- Where a visitor is comes from a list of countries inside Nasby, so nothing leaves your network. Settings → Sharing can have the city looked up at ipwho.is instead: it says first that this sends each visitor's internet address there, and switching back to Country stops it at once. An address of your own network or Tailscale is never sent.
- A link's numbers keep only the front part of a visitor's internet address. What's known of each visit goes after 90 days, or the 30, 180 or 365 you choose in Settings → Sharing; the totals stay. The Activity log is as it was: it notes the whole address when a file is opened through a link, for a year.

### Changed
- A link's opens are visits: looking around in a shared folder is one open, not one per page, and the little preview a chat app makes of a pasted link isn't an open at all. A link made before this version keeps the count it had and says "opened N times" until it's downloaded from.

## 0.58.1 - 2027-01-02

### Fixed
- A photo marked as sensitive is no longer named to somebody who hides such photos: not in Settings → Security's activity list, and not in What changed, History, the Trash, shared links, damaged files, the Diagnostics report or the weekly email's preview, nor in reminders, alerts, the calendar feed, rule tests, family records or the binder. “Empty Trash” leaves what it didn't show.
- An account the owner made hide sensitive photos no longer sees their names in Review.
- An Admin who opens Set up is now taken to Settings with a note, since only the owner can finish Set up.

## 0.58.0 - 2027-01-01

### New
- Analytics shows what Nasby itself sends and receives, on the web and in the iPhone, iPad and Mac apps: the speed just now, and totals over a day, week, month or year by reason (streaming, downloads, uploads, shared links and more), at home or outside. Only totals are kept, never which file or who, and counting starts with this version.

## 0.56.3 - 2027-01-01

### Fixed
- A Live Photo whose moving half is named like `IMG_0001_HEVC.MOV`, as a library copied out of iCloud has it, is one photo: the clip was listed as a video of its own, in Photos and everywhere else that shows photos.
- Search's count of videos, and its filter for them, leave out the few seconds that belong to a Live Photo. Asked for by its name or its ending, such a clip is still found.

## 0.56.2 - 2027-01-01

### Fixed
- A shared movie's page shows the player at its full size with the movie's picture, also while the movie loads or when the browser can't play it: its buttons were piled up in a small box. For a kind of movie that not every browser plays, such as .mkv, the page says so.

## 0.56.1 - 2027-01-01

### Fixed
- Settings → Alerts: picking another service for alerts now shows how to set it up.
- On a PDF form, “Use my details” now opens the box for your details when you haven't filled them in yet.

## 0.56.0 - 2027-01-01

### New
- Bring your library over from Immich, on the web and in the iPhone, iPad and Mac apps: on the Import page beside Google and iCloud, or from Settings → Photos & media → Immich. Nasby counts first what's there, what you have already and what won't come, and then copies each original into your own folders, checked against Immich's checksum, a Live Photo with its moving half and an edit beside its photo. Stop it and go on whenever you like; after a restart it goes on by itself. Run it again later for what's new. Immich is only read, never changed.
- The iPhone, iPad and Mac apps have the web's menu: hold a file or folder (right-click on the Mac) for the same list in the same order everywhere, with Move to Trash last, and choosing several files shows the same bar on every page.
- Mac app: the account button opens the web's menu (Settings, Your account, Appearance, Sign out) and is always the last thing in the top bar, with the search field beside it on every page. Open, Quick Look, Rename… and Move to Trash in the menu bar work wherever one file is chosen or open, not only in Browse. The extra Videos row is gone: Photos has the Photos and Videos switch instead.

## 0.55.1 - 2027-01-01

### Changed
- The part that reads the text out of your files is called Text extraction (Tika) on Apps, in Settings and in System check, so it isn't mistaken for the Document editor.

## 0.55.0 - 2027-01-01

### New
- Every page and add-on page has the same top line: its name as in the menu, and at the right three dots for the page's options and at most one button. What used to be extra buttons (New folder, New smart album, Analytics, Empty Trash, Print, Spreadsheet and the like) is in the three dots under the same name.
- One search box: the one at the top searches the page that's open on Music, Movies & books, Review, Recipes and Bank, and says so ("Search Music…"). Their own boxes are gone. Search in the menu, or Ctrl/Cmd+K, still searches everything.
- On a phone the three dots and the page's button stand beside the page's name, and the button shows its icon only.

## 0.54.1 - 2027-01-01

### Repaired
- Privacy: a link made from the Photos page or an album to an edited photo opens the edit. It opened the original, with everything that had been cropped away. The iPhone, iPad and Mac apps get the same with a coming version.
- Approving a photo's move in Review, or by an automation, takes all of its files along: its RAW, its Live Photo clip and its edit. They stayed behind, and one photo became several. Undo brings them all back.
- A photo that's put back from the Trash keeps its RAW when another file has taken the RAW's name meanwhile.
- Big files that one account only announced, and never sent, no longer stop everybody else's photo backup.
- A RAW, a clip or an edit that arrives beside a photo marked sensitive is hidden at once, and not up to a minute later.
- Undo in the photo viewer finds a photo that got another name when it was moved.
- Choosing another filter while Photos is still updating no longer shows the numbers of the one before.

### Changed
- Changing or removing a photo's place says that the file itself keeps the camera's: that's what whoever you share it with gets.
- A hard drive that's asleep is no longer woken every hour to ask how it's doing. Its last report is shown, with the date it was read; "Check now" still asks every drive.
- Nasby leaves the disk alone when there's nothing new to read, rename, compare or add to Movies & books.
- Searching for a common word is quicker, and so are the filters beside the results. Similar photos opens at once when no file has changed since your last visit.

## 0.54.0 - 2027-01-01

### New
- A file has one menu wherever you meet it on the web: three dots on its row or a right-click, in Browse, Search, Home, Photos and albums, with the same lines in the same order as in its details and the photo viewer. Folders have the same kind of menu, with icons.
- Several files selected get one bar on every page: Move, Album, Offline, Share, Trash, and More for the rest.

## 0.53.0 - 2027-01-01

### New
- One name per thing, on the web and in the apps: "Move to Trash" for what goes to the Trash, "Move to…", "Share a link…" for a link anyone can open and "Share with people…" for other accounts, "Offline", "What changed", and "Decisions" for what you approved in Review. Add-on forms have Cancel before Save, and Delete at the left.
- The iPhone, iPad and Mac apps have the same stars, date and place, for one photo or many, with Undo, the same filter, and show people's ages and birthdays.

## 0.52.0 - 2026-12-31

### New
- Photos can be filtered by stars, place, camera and lens, together with All, Photos, Videos, Favorites, the archive and the search: on the web with the funnel beside the size slider (on a phone under ⋯). The filter stays in the address, so Back, a reload and a link keep it.
- Put right when and where a photo or video was taken, and give it stars, for one or for many at once: a camera's clock that was an hour off is moved for all of them in one go. Your files aren't touched, all files of a photo go along, and you can undo it or go back to what the camera said.
- Photos that carry a position show their town and country, and search finds them by town, region or country ("Lisbon"), and bigger towns by their other names ("München"). Turn on Place names in Settings → AI → Smart features: the names are downloaded once, and no position ever leaves the NAS.
- Give a person a birthday, and a photo's details show how old they were in it ("Emma, 7"). Mark a face that Nasby missed with “+”.
- Search finds the words in iPhone photos (HEIC) too, and in AVIF, JPEG XL and camera RAW photos. The ones you have are read in the background. Faces are now found in RAW photos that have no JPEG or HEIC beside them.

## 0.51.0 - 2026-12-31

### New
- Nasby sizes itself to your NAS: a small one isn't pushed as hard, and a big one reads more files at once. Tasks and Settings say Automatic, and a choice of your own still stays.

## 0.50.1 - 2026-12-31

### Changed
- Nasby takes less memory: the database keeps 128 MB for itself in place of 256 MB, and the pages, the background work and the inbox start a little lighter. For a big library Nasby gives the database more by itself, by the library's size and the NAS's memory, each time it's updated. `DB_MEMORY` in `.env` still sets your own size.

### Fixed
- On a NAS with much memory, Nasby's share of the memory bar in Tasks was drawn wider than it is. Now it's always its true width, in one color when its parts are too thin to tell apart.

## 0.50.0 - 2026-12-31

### New
- Sign in with another service, beside your password and passkeys: Google, or one of your own that speaks OpenID Connect (Authentik, Authelia, Pocket ID). The owner sets it up and tests it, and everybody who has an account connects their own after typing their Nasby password. Having an account at the service opens nothing by itself, and two-step sign-in is asked for as before. Turning it off, or disconnecting, signs out whoever came in by it. A new password disconnects too, and before an app is let in this way, Nasby asks on a page of its own. The keys with which phones send files to Nasby aren't touched by any of it: remove those one by one in Settings. The iPhone, iPad and Mac apps have it too: their sign-in page shows the same button.

### Repaired
- One two-step code or recovery code of the owner's lets one browser in, also when several try it at the same moment.
- The Map opens faster with thousands of photos on it, the first time after files have changed.
- After resetting the owner's password on the NAS itself, the old one is refused at once, and the new one works at once. It could take ten seconds.

## 0.49.1 - 2026-12-31

### Changed
- Tasks shows one bar for all of the NAS's memory, with Nasby's parts in it, in place of a bar for each part. The old bars compared the parts with the biggest one, so the top one always looked full.

## 0.49.0 - 2026-12-31

### New
- iPhone and iPad app: the photo backup sends whole photos to a NAS that takes them: the original with its Live Photo clip, its RAW and its edit. It asks first what's there by content, so what was copied another way isn't sent again, and a big video goes on where it stopped, also after the app was closed.
- iPhone and iPad app: the photo backup has a page of its own. It shows how far it is and the file that's going up, lets you back up only some albums, choose how the folders on the NAS are named, and see what couldn't be sent, try it again or leave it out. A photo you edited shows as edited, and its details name the files it consists of.

### Repaired
- iPhone and iPad app: when the backup's folder was renamed or moved on the NAS, the backup says that it's gone and offers to choose a folder or send everything again, instead of only "Try now". A drive that isn't connected is waited for.
- A photo or video that has just arrived from a phone isn't asked for a second time when the phone asks at that very moment.
- A photo that was edited again shows the new edit at once, on the web and in the apps, and not the earlier one for up to a week.
- iPhone app: on an iPhone Duo, Photos fits the screen again after folding it or coming back from another app, and doesn't stand shifted to the side.

## 0.48.0 - 2026-12-31

### New
- For the phone apps' photo backup: Nasby says by content which photos are missing, takes big videos in pieces that go on where they stopped, and shows a photo only when all of it has arrived: the photo, its Live Photo clip, its RAW and its edit. What was copied to the NAS another way isn't sent again. The apps start using it with their next version.

### Changed
- A photo that lies on the NAS as several files is one photo: in Photos, albums, People, the map and similar photos you see it once, as you edited it, and its original, RAW and Live Photo motion are in its details. Moving, renaming, archiving or deleting it, putting it back and marking it sensitive take all of them along. Browse goes on listing every file.

## 0.47.0 - 2026-12-31

### New
- Favorites: press the heart on a photo or video, one by one or many at once, and Photos shows them by themselves. On the web, and in the iPhone, iPad and Mac apps.
- Archive: photos you don't want to scroll past leave Photos, and stay in their folder, in albums and in Search. The archive is in Photos' menu, and from there they go back.
- Both are each account's own: nobody else's Photos changes, and nobody sees what you marked. They stay with a photo when it's moved, renamed, or put back from the Trash.

### Repaired
- A photo that somebody else added to your album showed as an empty tile when you can't open its folder. Now it's there, as the album's picture too.

## 0.46.3 - 2026-12-31

### Changed
- The iPhone, iPad and Mac app works with Nasby 0.40.0 and later. On a NAS with an older one it says so, and asks you to update the NAS.

## 0.46.2 - 2026-12-30

- Settings → Updates no longer asks for a GitHub token: Nasby's repository is public. A token saved earlier is deleted on updating. A fork that updates come from has to be public too.

## 0.46.1 - 2026-12-30

### Repaired
- Privacy: a shared album no longer tells the other account which folder a photo is in, nor its tags, category and summary, unless that account can open the photo itself.

## 0.46.0 - 2026-12-30

### New
- A photo or video opens full screen with its details beside it: zoom, swipe, a strip of neighbors, Live Photos, a slideshow, and Move to Trash with Undo. It's the same in albums, on a person's page and in Photos.
- A video this browser can't play itself (often HEVC from an iPhone) is converted and plays in place, in the viewer and in Browse's and Search's file panel.

### Changed
- Photos is one timeline of photos and videos, month by month, with each picture in its own shape. A strip of years at the side jumps to any date, and it stays smooth with a very large library.
- Videos is a filter on Photos rather than a page of its own.
- On Photos the search box at the top searches your photos.
- Photos can be selected on the page, a whole month at once too: add to an album, share, download, move or Trash with Undo.
- A photo counts by the day it was taken everywhere: in Photos, albums, on a person's page, and in Search's dates and years. Before, albums and Search went by the date of the file, which for photos copied in one go is the day of the copy.
- Photos opens much faster with a large library: with 200,000 photos the first page takes 0.04 seconds instead of 0.7. The first start after the update takes a second or two longer, for the index that does it.
- The iPhone, iPad and Mac apps show Photos month by month, the whole library at once: drag the handle at the edge to jump to any month (on the Mac, years run down the edge). Each day's first photo carries its date, videos show their length, zooming in shows the full quality of a photo of the NAS's own, and small pictures stay on the device for a week so the page opens at once. None is kept of a sensitive one, and all go at sign-out. A NAS that hasn't been updated shows Photos as before, without the jump.

## 0.45.0 - 2026-12-30

- What an earlier version left in a browser, and no page shows any more, is cleared: offline files after updating, recent searches and a saved signature on signing out.
- Recovery codes for two-step sign-in that were made before 29 December 2026 no longer work. Make new ones in Settings → Accounts.
- Updating to this version, and the iPhone app, need 0.40.0 or later on the NAS.

### Repaired
- What `.env` says for `UPDATE_REPO`, `UPDATE_BRANCH` and `TZ` reaches the updater with every update. Until now it kept what it had been started with.

## 0.44.2 - 2026-12-30

### Repaired
- When the relay or Apple turns a notification down, Settings > Notifications says why in a sentence, without brackets and quotes around it.
- The relay's instructions say which kind of key Apple has to be asked for: one for "Sandbox & Production".

## 0.44.1 - 2026-12-30

### Repaired
- Privacy: only the owner is told that a folder is locked. For Admins and everybody else a share link, an upload link, a move, an upload, a rule or an automation answers as if that folder weren't there. Sharing a folder that isn't there with accounts is refused now, for the owner too.
- Putting a backup back, or going back from one, no longer lets anyone in whose access has ended since: everyone signs in again, links that were turned off stay off, and Shortcuts that send files from a phone and assistants have to be added again. Nasby says so before and after.
- Wrong passwords tried slowly, one every few minutes or hours, raise an alert too: one for each run of tries on an account, at the third.
- The relay for app notifications takes 120 messages a minute from one address and 20 for one phone, so nobody can keep a phone ringing.
- iPhone and iPad app: an iPad has an iPad's icon among the devices that get notifications.

## 0.44.0 - 2026-12-29

- Notifications in your browser: Nasby asks once, and only on an https address (Remote access gives one). They arrive even with the tab closed.
- Notifications on the iPhone and iPad app, from its next version. They need the relay at push.nasby.app to be running.
- Settings has a Notifications tab with everything about alerts, moved there from Connections. The owner gets every alert. Other accounts get only new sign-ins and wrong passwords on their own account, and files sent to their own upload links.
- Alerts to browsers and the app are encrypted, so neither the relay nor Apple, Google or Mozilla can read them. ntfy, Pushover, Telegram, webhooks and email work as before.
- The Mac app has the Notifications page too, but gets no push notifications of its own yet.

## 0.43.0 - 2026-12-29

- Nasby is a Mac app too: the same pages as on the iPhone and iPad in a window with a sidebar, laid out like the web page, with a menu bar and keyboard shortcuts, Settings as a page like the web's, and files you can drag in from the Finder and out to it. For now you build it yourself with Xcode (`ios/PLAN.md`).
- iPhone and iPad app: "Sign out" reacts wherever you tap its row, in Settings and in Your account. Only its words and its icon did.

## 0.42.1 - 2026-12-29

### Repaired
- Privacy: an Ask conversation in a second browser tab could be shown to the next person who signed in there. Now it's shown only to the account that had it. A conversation a tab holds from before this version is dropped.
- Privacy: signing out or in now empties your other open tabs at once, stops what they were doing and sends them back to their start page. Before, an upload or a video in a tab left open could carry on under the next person's sign-in.
- Privacy: signing in on a sign-in page that was left open starts the browser clean: the next person no longer gets your recent searches, saved signature or offline files.

## 0.42.0 - 2026-12-29

- Nasby has a privacy policy: what stays with you, and what goes to others and when. It's linked in Settings, in Your account, in the iPhone app's Settings under About, and stands at [nasby.app/privacy](https://nasby.app/privacy).

## 0.41.1 - 2026-12-29

### Repaired
- Small business: a client can be corrected or removed on its page. Removing one keeps its invoices.
- The AI page keeps what Test and Measure speed found while the AI is being set up.
- Status keeps a card on the screen when it can't be refreshed, and says from when it is.
- When an email is refused, Nasby no longer repeats the mailbox or the person's name from the addresses it was about.
- Movies & books offers every genre to filter by, not only the 30 most common.

## 0.40.2 - 2026-12-29

- The map in the browser is back. OpenStreetMap showed "Access blocked" in place of its map, because Nasby didn't say who was asking. Now it does, with Nasby's address and nothing else.
- The map's Dark style is the same map, darkened: the one it used before needs a key now. It's also dark when Nasby itself is, where it was turned light.
- Satellite is gone from the map in the browser, as its maker asks for a key now. The iPhone app still has it, on Apple's map.
- Posters and descriptions from TMDB are fetched again after five months, because TMDB lets nobody keep them longer than six. What stands in your own files stays as it is.
- Movies & books shows TMDB's logo and its current wording, in the browser and in the iPhone app.
- The README lists what Nasby asks the internet for by itself, and how to stop it. It said that nothing leaves your network, which wasn't true of the map and the look for updates.
- The iPhone app is an iPad app too: full screen, held any way or in a window beside another app, with the same pages in more columns. It calls the iPad an iPad, also in the list of where you're signed in.

## 0.40.1 - 2026-12-29

### Faster
- Movies & books opens at once, however big the library is, and lists every title: it stopped at 5,000. Back from a film or a book, you're where you left the list.
- Home shows sooner, on the web and in the iPhone app.
- The iPhone app no longer keeps the processor busy while it fetches a file, so big ones come faster. Pictures of documents and books come several at a time.
- Restarting Nasby no longer measures the whole NAS again when that was done within the last day.
- Old versions of Nasby's own files no longer pile up in your browser.

### Repaired
- Pages that update by themselves keep doing so after an answer that didn't come or a while in a hidden tab, and Analytics stays on the screen while the NAS is measured.
- Files sent from a phone or through an upload link, and PDFs made with the PDF tools, show in What changed.
- A shared folder with more than 2,000 files shows the rest too, page by page.
- When the email server refuses a message, Nasby says what it answered.
- In the iPhone app, music and audiobooks go on by themselves after a call or an alarm.
- An address with a bare % in it opens instead of leaving the page before it standing.

## 0.40.0 - 2026-12-29

- Installing needs Docker Compose 2.3 or newer, and says so when yours is older.
- With iOS's Button Shapes on, the iPhone app's buttons and menus fit the rows and pages they stand on, and "Save" and "Done" in the bar have room round the word.

## 0.39.0 - 2026-12-28

- The Cloudflare choice for sending email has a step-by-step guide: with small drawings on the settings page, and in words in the README.
- A photo you upload from the iPhone app keeps its own name. When two had the same one, the second could arrive with a long code in it.

## 0.38.0 - 2026-12-28

- The iPhone app's Review says which assistant made a suggestion, and no longer "0% sure" beside it.

### Email from your own domain
- In Settings, under Accounts, the Sending email card has a "Send with" choice: any email account, or Cloudflare with your own domain. With Cloudflare, Nasby fills in the server, port and user name itself; you paste a token from Cloudflare and type the address to send from, which must be at your domain. Password reset codes, alerts and the weekly email go out that way.
- On Cloudflare's free plan, mail only reaches the addresses you have confirmed there as destinations. The iPhone app doesn't have this choice; its settings page names the values to type.

## 0.37.0 - 2026-12-28

### The squid shows that something is loading
- While a page loads, Nasby's squid swims back and forth instead of a spinning circle or nothing at all. A quick page opens without it, and one that takes long says so and offers to try again.
- A page that can't be opened says why, on the page itself. When the NAS isn't answering, it opens by itself as soon as the NAS is back.
- In the iPhone app the squid also comes out when you pull a list down. With Reduce Motion on it stands still.

### iPhone app
- The pages are calmer and show more at once: each explains itself once, in fewer words, and nothing is said in two places. Home shows storage as one bar and has one card for what needs you.
- Movies, TV, books and music stand on shelves right on the page, and a title's page takes its colors from its cover.
- Status shows what needs attention in a card of its own with how to fix it, and Duplicates and Settings use plainer words.
- There are no scroll bars any more, on any page, list or sheet. Only Apple's own file viewer still shows its own.

## 0.36.0 - 2026-12-28

- **Assistants**, a new add-on: connect Claude, Claude Code, Ollama or another AI app that speaks MCP. It can search your files, read their text, see what's due, and suggest a folder or a better name. Its suggestions wait in Review, marked "Assistant": nothing moves until you approve it, also with automatic filing on.
- Each assistant sees all files or only the folders you pick, and never locked folders, other people's private folders or pictures marked sensitive. Its page lists what it has read, and you can turn off each one by itself. Changing or resetting your password turns off all of them.
- The page says where the text goes before you connect: to Anthropic with Claude, and nowhere with a model that runs on your own computer.

## 0.35.0 - 2026-12-28

### iPhone app
- There is now a native iPhone app for Nasby, built from `ios/` with Xcode. It isn't in the App Store yet.
- It offers what your account may do, and can manage accounts, look inside compressed files and unpack them, and share links.

### For apps
- An app can save a changed file over the original. The original is kept as an earlier version, and nothing is written if the file changed on the NAS meanwhile.
- An upload that is sent again after a lost answer no longer has to leave a second copy, when the app gives each file a key of its own.
- A new folder is no longer made inside one that has been renamed or deleted, unless the app asks for that. Photo backup works as before.
- Each folder has a number of its own in the list, which stays when you rename or move it in Nasby.

### Safety of your files
- A file that's moved, or a folder that's moved or renamed, can no longer land in a folder that's left out in Settings, where its tags and earlier versions were forgotten. Nasby says why.
- A drive that isn't connected, an encrypted folder that isn't unlocked, or a folder that's missing for a moment during a scan no longer loses its tags, albums, people and earlier versions.
- With a drive unplugged, or another stick in its socket, nothing new is saved in its place: new folders, imports, the inbox, email attachments and cloud drives wait for your own drive. The off-site copy keeps what belongs to it.
- Before a second copy goes to the Trash, the copy that stays is read from start to end. A drive on which nothing can be read is reported once, as a whole.
- Folders that end with a space are told apart from their neighbours, and a folder with a comma in its name stays one folder. Photo, movie, TV, book and audiobook folders now go one per line.
- Folders keep what Settings says about them (copied off-site, Library, left out) when they're renamed or moved, or when a volume's folder gets another name.
- Restores and backups from another NAS keep your files, tags and volume list, and say what's wrong when they can't go on.
- A folder, drive or link to a drive can't be renamed or moved by a roundabout way, and nothing can be moved into another app's library.
- Live Photos move, go to the Trash and are renamed together with their short video.

### Privacy and accounts
- Locked folders stay locked when they're renamed or moved outside Nasby, put back from the Trash under another name, shown at a second place, or on a drive that's also a folder of another one. A new settings file remembers which are locked.
- Locked folders and drives stay out of the AI's reading, search, Analytics, the Recycle bin page and alerts, and nothing new lands in them unnoticed.
- Accounts that are made to hide sensitive pictures are kept to that in History, the Trash, Undo and the document editor.
- A new account can't take the name of a removed one while its files are still there, and a change that names no folder no longer opens every shared folder.
- Turning off an account, or taking away its right to share, closes what it had shared until you give it back.
- The limit of five wrong passwords now holds everywhere your password is asked for.
- The activity log notes more of what was read, including in shared albums and through share links.
- An account that's kept to some folders is only offered what it can do, and finds what's inside its folders.
- Remote access tells an Admin that the owner has to turn on their two-step sign-in.

### Web
- Nasby can be used with the keyboard alone and reads out better with a screen reader.
- Pressing a button twice no longer makes two of something, and what you type isn't lost when a page draws itself again or while Save is at work. Settings asks before you leave with unsaved changes.
- Renamed and moved folders, and files moved together, have their line in History and can be undone, one by one or all at once.
- Playlists over 2,000 songs can be rearranged, and changing one no longer drops songs someone else added.
- Phones and tablets: the Map, lists, menus, long names and the Home greeting fit better.
- Reading: PDFs among the books open in the reader. Books and comics that an older version marked as read a page or two early stay marked after the update; open one and press Mark as not finished.

### Other
- Photos and documents: dates, amounts and details you set by hand stay as you left them, and photos go by the day they were taken.
- The AI and the sensitive-picture check no longer stop at one file, and labels and spreadsheets are read as they should be.
- Review suggestions follow a file you moved yourself, and Undo pressed twice does it once.
- Alerts that end on the same day each arrive, and alerts aren't lost when the database restarts.
- One file with a name from an old computer no longer stops the scans.
- Sending from a phone works with the inbox turned off and with all 20 keys taken. Cards say when a folder is locked.
- Adding email from a mail server that can't move messages brings in everything in one check.
- Many smaller fixes to wording, drive health, self-tests, updates and Status.

## 0.34.1 - 2026-12-27

### Fixed
- **Searching for a file ending lists only those files**: `.zip`, `*.jpg` or `.jpg .png` typed in the search box shows the
  files that end so and nothing else, also in the suggestions, the filters' counts, smart albums and saved searches. `.zip`
  was looked for in photos too ("a photo of .zip"), so photos that have nothing to do with it stood over the files. Without
  the dot it's a word as before.

## 0.34.0 - 2026-12-27

### Added
- **Shared links use a public address when one is on**: with Cloudflare Tunnel or Pangolin set up, share links use its
  address, while alerts and phones keep theirs. Point the tunnel at `http://web:8090`: it opens shared links and upload
  pages, and nothing else.
- **Nasby tests the public address from outside** and says what's in the way: it works, it opens all of Nasby, a
  sign-in page is in front of it, or it can't be reached.

### Changed
- **The Share box says who can open a link** before it's made: anyone with the link, or only people on your Tailscale or
  home network, with a button to set up a public address.
- **The Cloudflare and Pangolin guides are rewritten** as numbered steps with drawn pictures and today's button names.
- **A tunnel to `http://web:8080` keeps opening all of Nasby** until you change that one field to `http://web:8090`.

## 0.33.0 - 2026-12-27

### Added
- **Look inside and unpack compressed files**: zip, rar, 7z, tar and more, also with a password. A file's details list
  what's in it, show or save one file without unpacking, and Unpack puts everything, or what you tick, beside the archive.
  The archive is never changed or removed.

### Fixed
- **A long folder name stays in its card** in Browse, instead of running out of it and under the ⋯ button.

## 0.32.0 - 2026-12-27

### Changed
- **Search lists files as Browse does**: two-line rows with when each needs you, its size and its date, and the words that
  matched as the second line. Select, Save, Smart album and Options are under **More**. "Roomy rows" in Search's options brings
  the cards back.
- **Every page starts the same way**: its name, how much is on it and its buttons in one row. Photos and Videos have a
  heading too.
- **A page with nothing on it says so in one way**: a picture, a heading, a sentence and at most one button.
- **Status and Tasks speak plainly.** Each part says "good", "needs attention" or "off" in words and color, and what to do
  about it is under "How to fix".
- **Home's storage card is one bar** with what fills it, in place of five columns, and cards are as tall as what's in them.
- **Review has one filled button at a time.** Approve selected and Reject selected show once something is ticked, a single
  group no longer has a card of its own, and on a phone the filters are behind a Filter button.
- **First-time setup shows five stages** in place of twelve buttons, and says which steps are optional.
- **Appearance is in the menu behind your initial**, not a button of its own at the top.
- **Manage add-ons has two columns** in a wide window, and long descriptions fold.
- **The button that folds the side menu shows when the mouse is on the menu**, and stays while it's folded.
- **"Clean up" is called that in the side menu's list too**, where it said "Free up space".
- Text comes in seven sizes and corners in five, where there were 24 and 19.

### Fixed
- **On a touch screen every button and list to choose from is at least 44 px high.** Some in Settings, Tasks, Setup, Search
  and Review were still smaller.
- **A drive isn't called healthy when nothing checks the drives any more.** Status says since when they aren't checked.

## 0.31.0 - 2026-12-27

### Changed
- **Browse starts with the folder's name and one row of buttons.** The folder's name is the page's heading, with how
  many folders and files, the order, list or grid, New folder and Upload beside it. The other buttons (Select, Search
  here, Share folder, Ask, Share, Get files, Options) are under **More**; none was taken away.
- **Files are listed as two-line rows**, with when each needs you (due, renews, ends), its size and its date in columns
  of their own, so many more fit on a screen. Tags and the summary are in the file's details. "Roomy rows" in Browse's
  options brings the cards back.
- **In a wide window a file's details open beside the list**, not over it (Browse, 1280 px and wider).
- **A page's tip is one slim line**; a click unfolds it.
- **"Clean up" and "Files" are named alike everywhere**: the Clean up page is no longer headed "Clean-up", and Browse's
  path starts at "Files", not at a second "Home".

### Fixed
- **A document's thumbnail has an edge**, so a white page shows on a white card, and in dark mode pages are dimmed.
- **The side menu's foot stays in view** (storage, backups, Online) when a group is open: it used to slide under the
  window's edge.
- **On a touch screen nothing to tap is smaller than 44 px**, and a page's Options gear sits in its header row, not on
  a line of its own.
- **The Filters funnel no longer shows beside the search box on a desktop**, where the filters are on the page already.

## 0.30.0 - 2026-12-27

### Changed
- **Home opens with one "Needs you" card.** A hold on the off-site copies, the files waiting for your yes and the PDFs
  that need a password were three boxes of three kinds, one on the other. They are rows of one card now, in your color:
  each row has its button, and a click on the row shows what's behind it (where the files would go, which PDFs). The
  hold leads the card and is never folded away.
- **On Home the greeting is at the left of the bar, and search is a round button at the right** with the other two. A
  click on it (or the / key) opens it into the search box; it closes again when you leave it empty.

## 0.29.1 - 2026-12-26

### Fixed
- **An Admin can open and save Settings again, whatever a locked folder is called.** With a folder locked that's called
  Scans or Music, or that "About your files" names, they only got an error, even when what they saved had gone through.
  They still aren't told of that folder, and what you wrote about it stays when they save the page. Its name could also
  keep automations, and what a scan couldn't read, from an Admin's pages.
- **A settings file that an Admin downloaded leaves alone what you set for a locked folder.** It can't name that folder.
  When you loaded it, the folder was no longer copied off-site, say, and what you wrote about your files was gone.
- Status and the diagnostics file no longer tell an Admin that a drive or a folder is locked.

## 0.29.0 - 2026-12-26

### Changed
- **Settings has a Security group**: Accounts, Sharing and Activity. Your password, two-step sign-in, passkeys and signed-in
  browsers were on two pages, Accounts and Security. They're on your card in Accounts now, with password reset by email a
  click away. Activity has everyone's signed-in browsers and what happened. Connections moved to System. Old links still work.
- The headings in the Settings menu stand out more.

### Fixed
- **Private folders stay private when their place changes.** Another folder picked for them in Settings or brought by a
  settings file, or another name for the volume they're on, no longer opens them to other accounts, and everybody has
  their own there at once. A link to one doesn't let anybody rename or move it, and a link inside your own folder lets
  you do what you may do in the place it leads to. A folder that's locked at the very moment when another gets its new
  name stays locked.
- **After a move to a new NAS, earlier versions of your documents are still there.** They had been cleared away half a
  minute after its first start. The files of an added volume are found again when you copied them into the main folder.
- **Your files off-site keeps its copy when a chosen folder comes up empty**, as an encrypted one does that isn't
  unlocked, or one whose disk isn't there. The page says so. And the folder in the bucket is the one you typed: copies
  always went to "nasby".
- **Tags, albums and people stay with a file** that you put back from the Trash, or take back with Undo, after its
  folder got other capitals on a drive that takes capitals and small letters for the same. So they do when it's renamed
  or moved by way of a link to the top of the NAS.
- Putting back a backup from an older Nasby brings the add-ons up to date at once, and not only at the next start. The
  diagnostics file names nothing that's in a private or locked folder.
- **Ask understands more ways of saying when**: "from May 2025 to now", "between January and now", "in 2025 from May to
  June", "in Nov/Dec 2025", "from the 1st to the 16th of May", "HVAC May 2025 to December", "May-2025". "Move my W-2
  from 2025 to Taxes" means the W-2 and not every file of 2025, and USA Today, Now Foods, Dr. May and May Street are
  names. "Today" is the NAS's own day, in the evening as well.
- **Document editor: what you write in a document that has been open since yesterday is saved.** Saving it was refused.
- Bank: "12€50" or "12 50" in a bank's file is no longer read as 1,250.
- Small pictures, faces, photo search and the weekly email go on while the AI's computer is off.
- Review's History opens at once, and a big folder goes into the Trash quickly, however much was filed before.
- Home's cards say when they couldn't be loaded, instead of that there's nothing. Its search box takes the bar while you
  type on a tablet too, and no longer lies over the greeting there. An answer from Review or History that comes late
  leaves the page alone that you've gone on to.
- A program's own file (a .tmp or a .dump) that you upload or put back isn't listed for an hour and then gone again.
  Browse says that it's on the NAS. A document put back into an app's folder, or uploaded there, is in the list at once
  when there's a folder for documents or photos beside it, and keeps its tags and reminders.
- A link that had ended by itself isn't listed as turned off when its maker's account is deleted.
- While another app has Nasby's port, or Docker lost its firewall rules, the updater no longer cuts off the scanner and
  the inbox every half hour.
- What sends you to a place in Settings names it as it's called there now.
- **Nasby asks where a "yes" can't be taken back or puts it out of reach**, also when it's set to ask only before
  deleting: before a way in from outside is turned off, before a person gets a name that somebody else has and the two
  become one, before an account becomes an Admin or loses its two-step sign-in, and before a PDF is replaced whose
  version before still has what you blacked out.
- **A main folder that's away for a moment while Nasby looks for new files isn't forgotten**, with its tags, reminders
  and earlier versions. An app's folder that you have indexed anyway stays so when it gets another name or place.
- The Recycle bin page and the lists of what a scan left out name nothing that's in a locked folder.
- Settings → Connections: the option for alerts on backups says all that it turns off, and the names to leave out say
  what leaves Nasby's lists with them.
- A file dropped on the page before Browse has come no longer goes into the folder that was open there last. A folder
  that the AI ends with a space and a slash is found, and its suggestion isn't lost.
- Analytics no longer calls the room that a disk keeps back for the system "Not measured". Shipping says so when a
  change was saved and the page couldn't be read again.

## 0.28.0 - 2026-12-26

### Added
- **Files that say little themselves get a tag and a category** by their name. Nearly 1,200 endings are known: disk images (`iso`),
  installers, fonts, `temporary` files (.tmp and unfinished downloads), `xml`, `log`, `database`, `app data`, CAD, music and
  video projects, backups and many more. They were Uncategorized. The files you have already are tagged after the
  update, except those you changed by hand. Your own filing rules still go first, and so does what's in the file.
- Photos, videos, music, PDFs and office documents get no such tag: File type finds those.
- **Nasby finds movies and TV shows wherever they are**, by their names and length, also at the top of a USB drive.
  Review shows them on a card of their own: one press moves them all to `Movies` or `TV Shows` on the same drive, where
  Movies & books picks them up. Each folder goes whole, with its subtitles, and History puts it back. Home videos,
  backups and photo folders are left alone. Settings → Movies & books turns it off.
- **Copies of DVDs** (a folder with `VIDEO_TS` in it) are one movie in Movies & books, under the folder's name, and play
  from start to end. Before, every piece of the disc was listed by itself. They're found elsewhere on the NAS too. The
  disc's own menus and subtitles aren't shown.

### Changed
- **Review says what a group would do.** Each group says how many files it would move and how many it would only rename.
  Click it, and its files open right under it: where each is now, where it would go, its new name and why. Before,
  they showed only in the list below all the groups, so a click seemed to do nothing.

### Fixed
- In Settings → AI, "On" and the Turn off button beside each smart feature are level with each other, and photo search
  on the graphics chip says On too.

## 0.27.0 - 2026-12-26
New menus, and about 600 repairs after a read through the whole of Nasby, the web app and the server behind it.
What matters most comes first, then the rest by page. The Updates page doesn't show all of it.

### Added
- **An Accounts page.** Settings → Accounts has your own details (name, sign-in name, email, password, two-step
  sign-in, passkeys, where you're signed in) and everyone else's, each on a page of their own.
- **You have an account too.** A new Nasby starts with "Create your account". One you already have asks for your name
  once, after you sign in. Your password, passkeys and signed-in devices stay as they are.
- The round button with your initial, at the top right, has Settings, your account and Sign out. It takes the place of the
  gear. Home greets you by name.
- **Roles with switches.** Viewer, Contributor, Editor and Admin, and under them a switch each for adding files,
  organizing, deleting, sharing, Ask and add-on pages. An Admin runs Nasby with you, but can't get at your account,
  locked folders or backups.
- An account can have a last day, for a guest or a tenant. You can see where someone is signed in and sign them out.
- People who are kept to some folders can add, change and share files there, when you turn that on.

### Changed
- Accounts you already made keep what they could do. "Can look and file" is now Editor and "Can look" is Viewer. If you
  go back to an older Nasby, no account can do more there than here; one it can't limit that way is turned off there.
- If the folder you organize has Nasby's own folder or its backups in it, nothing goes in or out of those from the app
  any more, whoever is signed in, and they aren't listed. Over the network they're where they were.
- An upload link needs "Add files" for the folder it leads to, and stops when its maker can't add files there any more.
- People & sharing in Settings is now two pages, Accounts and Sharing. Old links still work.
- **Tidier menus.** Home, Ask, Coming up and Review come first, then Files (Browse, Scan, Clean up, History),
  Media (Photos, Music, Movies & books) and your add-ons together under Add-ons. System is at the bottom. Trash
  and the NAS's recycle bin are now tabs in Clean up, and What changed is one in History. Search has left the
  side menu, as the search box is on every page. Library is now called Movies & books.
- **Settings has ten sections under four headings.** Appearance, Menu and Pages are together in Personalize.
  What was in Rules and General is now in Filing, Drives & folders, Photos & media and AI. The AI and Remote
  access add-ons open from Settings, under AI and Connections. Old links still work.
- What you hid, moved or put in your own order stays that way. For the whole new layout, use Settings →
  Personalize → Menu → Back to the usual menu.
- Home's greeting stands in the middle of the bar at the top. Home's options are at the foot of the page, under
  Customize Home.
- **Connect the drives you've added before you update.** With one that was pulled out, Docker may refuse to
  start Nasby again. From this version on it starts without that drive, and Drives & folders says so. Once it's
  back, press "Index the ticked volumes" there.
- **Some links stop with the update**: links to the folder with everybody's private folders (Users), and shares
  of it, when an account other than the owner's made them. Settings → Sharing also says which other
  links nobody can use, and why. Turn those off and make new ones.
- **Phones, upload links, scans, rules, automations and Ask can't use the Trash any more, or a folder that an
  app or the NAS keeps for itself.** What landed there could be deleted, or never showed up. The same goes for a
  locked folder, except for an automation that moves files without asking. What is set to a folder it can't use
  puts nothing there now, and needs another.
- **Drives & folders asks before Nasby forgets a volume's files.** Taking one off, renaming its folder or
  giving the folder to another drive drops their tags and albums. An unplugged drive stays on the list as "not
  connected". So does one that has another disk in its place, until you say there that it's the new one. And if
  a main folder of 20 files or more comes up empty, Nasby forgets nothing, goes on hold and asks on Home.
- **Your files off-site waits for your word before an old disk's copy goes.** When more than a few copied files
  are missing or older after a new disk, a restored backup or a move to another NAS, nothing is cleared out
  there until you press "The old files may go" in Settings → Backups. It looks once in the first night after the
  update, too. Only you see what you put back from there, until you share it. The NAS's own folders (Docker's
  storage, recycle bins, snapshots) aren't copied any more.
- **Import a Google or Apple export again if you still have it.** Of many parts only the first 50 were taken,
  and your own .json files and Google's chats, tasks and places were left out. What's here already is skipped.
- **Signing out leaves less behind in the browser**: no last Ask conversation, recent searches or saved
  signature, and Back doesn't show the last pages. One that was signed out from elsewhere, or whose sign-in ran
  out, forgets its offline files the next time it reaches Nasby.
- Everybody has their own places in audiobooks and long recordings, and starts with those kept until now. An
  automation set to "Ask me first" always waits in Review. What's left of an upload that was cut short goes to
  the Trash after two days, as "Unfinished upload".
- After the update Nasby looks once more, in the background, at files that changed since it first saw them: the
  words and faces in them, their expiry dates and, if you have that on, whether they're sensitive.

### Fixed: your files stay safe
- **Duplicates, Similar photos and Clean up check the copy that stays before any other goes to the Trash.** It
  has to be on the disk, as Nasby last saw it, and not one the bit-rot check found damaged. Of copies and
  look-alikes one always stays, whatever you tick. A file that can be reached in two ways can't be cleared as
  its own copy any more. And Similar photos keeps the photo you pick. It had kept the one Nasby chose, and
  yours went to the Trash.
- **What you put back from the Trash comes back as it was**, with its tags, albums, people, reminders and
  earlier versions, unless it went there before the update. Whole folders do too. Everything stays there for its
  full number of days, on USB sticks as well.
- **A scan no longer forgets the tags, albums and people of files** in a folder that can't be read for a while,
  or of files that you rename, move or add while it runs. And what's moved, uploaded or sent to an unplugged
  drive isn't put into the empty folder in its place. You're told, and email, cloud drives and filing wait for
  the drive.
- **Putting back an earlier version, and saving in the document editor, keep the file as it was a moment
  before**, or replace nothing. A PDF that changed meanwhile isn't saved over, and one of more than 3,000 pages
  isn't cut short.
- Two files of one name that arrive at the same moment are both kept.
- **A restore that's cut short leaves Nasby as it was, or with the backup in place, and says which.** Folders
  that changed names or places on a new NAS keep the right tags. A settings file loaded with Replace says first
  what it removes, and leaves alone what it doesn't speak of.

### Fixed: what other accounts can see and do
- **Links, shares, phones and rules follow a folder that's renamed or moved.** They had stayed with its old
  name, for whatever folder got that next.
- **Folder lists, saved searches and rules leave out what's in somebody's private folder, or a locked one, for
  other accounts.** What's in a locked folder isn't named in History, What changed, Activity or Analytics
  either, until you've opened it in that browser.
- **Sensitive pictures are blurred in more places**: on the Map, in People, albums, Similar photos, Coming up,
  Review and Movies & books. For accounts that hide them they're also gone from Duplicates, Clean up and Ask,
  and from the links of an account you've set to hide them.
- Private folders kept under a very long path (over 80 letters) stay where they are, and private, after the update.
- **Settings refuses another folder for the private ones while somebody has files there.** The files had become
  open to other accounts. Rename or move the folder in Browse instead.
- **"Sign out everywhere else" works on the web.** It had failed and signed nobody out. It signs the other
  accounts out too and says so first, and the list shows which browsers are theirs.

### Fixed: every day
- On a phone, More lists every page that isn't one of your tabs. Scan was missing, and so was Review for anyone
  who had taken it off the tab bar. Saved searches only show once you have one.
- **"Approve all" in Review asks first, and moves the files it counted.** What comes in meanwhile waits. A place
  you typed counts for every button.
- **Save works again in Family & pets**, and an amount typed with a comma is read right: 12,50 had become 1250.
- **Ask understands "move all 2024 bills to Taxes" and "How much did I spend on HVAC last month?"** Undoing a
  change you asked for takes back only that one.
- **Audiobooks aren't suggested for the Music folder any more.** If you approved that, the book left Audiobooks.
  Put it back from History.
- **What comes in belongs to whoever the folder belongs to**, so you can change it from your computer. What a
  phone sends again because the answer got lost is stored once, and a Live Photo keeps its own clip.

### Fixed: everything else, by page
- **On every page:** An answer that comes late no longer covers the page you've gone on to, or takes you away
  from it. Back works with something typed in a search box, and an open box closes with its page. When the NAS
  doesn't answer, the page says that.
- **Menu and Settings:** Everybody finds their own menu and display options behind the gear. Viewers and editors
  can open the add-on pages their menu shows, with only the buttons that work for them. Tabs that only led back
  to Home are gone. Options changed in two tabs or on two devices are both kept, and one that can't be saved
  goes back to what holds. After a look at somebody else's options, what you change is your own again. A
  Settings page with one wrong field saves nothing, where it saved half. An address can be typed without
  http://, and one that can't be right is refused in words. A folder called "Smith, John" stays one folder.
- **Signing in:** A link into Nasby opens its page once you've signed in. Codes typed with the digits of
  another language work, and so does a recovery code on a phone. Escape no longer closes the box with your
  recovery codes or a new phone's key, which are shown only once. An account can't be called Owner, as it could
  never sign in. If you have one, give it another name. When Nasby asks for your password again, the letters
  are hidden.
- **Accounts and private folders:** Two accounts no longer get the same private folder, as "Ann" and "Ann." did,
  and People & sharing says if you have two like that. A private folder gets another name only together with its
  account, and that no longer signs the person out. A lock you set for an account isn't undone when you change
  another one. Some ways around a private or a locked folder are closed. More counts, the spellings Search
  offers, the names of people in photos and what add-ons made of a file go by what the account may see. The list
  of imported emails is only the owner's. What others had shared of a folder ends when it goes into somebody's
  private folder. What you've shared with somebody stays shared when another account that shared it too is
  deleted.
- **Locked folders** stay locked when their volume gets another name. One that's locked during a scan leaves
  search at once. Nasby suggests no move into one any more, and the AI isn't told its name. Undo takes nothing
  out of one. When a folder can't be deleted, renamed or moved because of a locked one inside, the owner is told
  which one it is. Messages about off-site copies don't name the files in one. One inside another keeps its lock
  when you stop locking the one around it. The page now says that locking a folder, or leaving one out, drops
  the tags, albums and reminders of its files for good.
- **Sensitive pictures:** A Live Photo's clip is covered along with its photo. A picture you've just marked is
  covered at once where it's open. The player's bar and Resumes blur such pictures too, and add-ons leave them
  out for accounts that hide them.
- **Browse:** What you upload shows in its folder at once. When one file doesn't get through, the page says
  which, and the rest go on. A big upload no longer slows Nasby down for the others, and one whose phone or
  computer has gone is given up after two minutes. New folder, Upload and Move work at the top of the NAS. A
  move that the disk refuses leaves no empty folders behind. Names that end with a space work, and so does
  changing only the capitals in one. A name that's too long, or a full disk, is said in words. A folder with
  more than the 3,000 files it lists says so, and so does one that isn't on the NAS. A move out of a drive that
  Nasby may only read leaves no copies behind. Here and in Search, videos play under the mouse only if Photos'
  options say so.
- **Phones, email and the inbox:** A file from a phone gets its ending when its name has none, and arrives under
  an odd or a very long name. Add a phone makes no key when the folder can't be used. Email works with a letter
  like ö in its folder, and in its password where the mail server takes one. An email that can't be read is left
  alone after three tries, and Status says which. A file that can't be moved or opened no longer holds up the
  rest of the inbox. A phone's key stops working when its account may no longer add to that folder.
- **Scan and PDFs:** "Restore original" puts a scan's original where the scan is now, and sends no other file to
  the Trash. When a searchable copy can't be saved, the scan goes back to its folder, or you're told where it
  is. A book or a form of more than 3,000 pages can be read to its end. When an earlier version can't be put
  back, the page says why, and nothing half written stays behind.
- **Duplicates, Similar photos and Clean up:** Duplicates says for how many days copies stay in the Trash, and
  its buttons call it that. Clean up leaves out the folders you said never count in Duplicates, and groups
  similar photos as strictly as you chose there. If one file can't go, the others still do, and you're told why.
  The numbers go down as you decide, and the pages go on by themselves after the last set. "The largest" is gone
  from the options, as it always kept the oldest. In Similar photos, other accounts get groups and a count of
  their own. Clearing copies of large videos takes longer, as both are read from start to end.
- **Trash and History:** Emptying the Trash, or putting things back, goes on past one that can't be. The Trash
  lists the newest 5,000 things, and says how many more there are. History goes back further with Show older,
  and a big rename is one row with all of its files. Files you moved by asking are listed as moved there, not as
  renamed. Over the NAS's own file sharing, nobody gets further into the Trash than into the folder a file came
  from. Undo of an older move no longer takes the next file of that name back, as with a scanner that calls
  every scan scan.pdf.
- **Review and rules:** Pressing Approve twice no longer marks a move as failed, and a file that's in its place
  already isn't renamed to "name (2)". "Make a rule" offers the folder you picked. A suggested name with a dot,
  like "Dr. Smith referral", isn't cut short. A new rule, a new automation and the AI no longer make a folder
  that Windows can't open. What still waits is counted down as you decide.
- **Automations:** Changing one no longer makes it go over files that were there already. Only "Run on files
  already here" does, and that takes the oldest ones too. One that can't move a file leaves its suggestion in
  Review and says why.
- **Search:** Search by meaning no longer stops at the 40 nearest files, also in one folder of a big library.
  "Smart only" lists the 200 closest, and says so when its results are matches by words. A tag or sender with a
  comma works as a filter, a `%` or `_` is looked for as it stands, and a size can be 0,5. A search within one
  person's photos says whose they are, and the numbers beside its filters count only those.
- **Alerts:** A watched search also tells you about files that match only a little later, once a face, tag or
  category is known. One for somebody's photos tells you of those only. An alert that couldn't be sent, as the
  internet was away, is sent later. "Send a test" says which place didn't get it. The weekly email comes only if
  you've ticked it. Any Save under Connections had turned it on. The option called "The NAS is almost full" says
  now what else it turns off: the alerts about a failing drive, damaged files and many files changing at once.
- **Ask:** A change you ask for stays in the folder you chose, and in the conversation with its Undo. Ask
  understands "in May", "last quarter", "from 2019 to 2021" and a folder's name in quotes, and gives no total
  for a time it doesn't understand, where it said $0. Of more than 2,000 files, asking again does the next ones.
  It says in words why the AI doesn't answer, how many files couldn't be changed or put back, and when an answer
  broke off.
- **AI:** When something else answers at the AI's address, files wait instead of failing one by one, and the AI
  page says so. Search and Ask work by words when the AI's computer lacks the model for meaning.
- **Photos, Map and People:** Live Photos on the NAS are marked and play in albums, People and Similar photos
  too, and are one tile in Photos and one pin on the Map. The Map's "Photos & videos" shows the NAS's own as
  well, also without Immich, and pins that are close together are grouped. Videos from Android phones and some
  cameras show the hour they were filmed. Those read before keep the old one until they're read again. Photos
  goes on loading to the last one. When photos can't be loaded, you can try again.
- **Albums and saved searches:** A smart album keeps a size limit, and one that can't be opened says why and can
  be deleted. An album's cover is always one of its own pictures. Merging two people keeps the searches and
  albums made for them.
- **Music and Movies & books:** A song started after an audiobook plays from its start at normal speed, and the
  book keeps its place. Another list of songs starts with Shuffle off. "Carry on" goes on where you stopped on
  another device. Recently added leaves out voice memos if you keep them out. Pressing "Read" twice opens one
  reader, and a long PDF or comic isn't marked as read before its last page. When themoviedb.org refuses your
  key, the page says so.
- **Drives & folders:** When a choice of drives can't be applied, Nasby goes back to the one before and says
  why. More than 16 volumes, or one that can't be mounted, are refused with the reason. A disk that's already
  inside the main folder isn't offered a second time, and a volume with the main folder in it is indexed. Your
  own folders called `_to_delete` or `_originals` are listed now. The recycle bins of OpenMediaVault, TrueNAS
  and Unraid no longer turn up in search.
- **Status, Tasks, Apps and Analytics:** Tasks says how much is left and why something waits. A page that's only
  left open no longer holds up the work, which also goes on by itself after the database was away. A damaged
  file that you've put right leaves Status by itself, and the bit-rot check goes on while a drive is unplugged.
  A restart asked for in Apps isn't lost, or done days later, and two drives can run their self-tests at once.
  "Show them" in Analytics shows what the card counts. When the disk can't give a file back any more, Status and
  an alert say so.
- **Backups and a new NAS:** A backup or a restore that was cut short says so, and can be started again. A
  backup that's missing something isn't called done, and one that fails isn't tried again every minute. When a
  backup or a restore fails, you're told why. Two backup files sent at once aren't mixed into one. A backup that
  this version can't bring up to date says why, with the way back. After a restore, a new file no longer shows
  another one's old thumbnail. With `PUID` set, backups can be sent off-site and downloaded. A settings file
  keeps the bells of saved searches, and no longer carries your recent searches or signature. A new installation
  that starts at night no longer says that its first backup failed.
- **Your files off-site:** When one folder can't be copied or isn't there, the others are copied all the same,
  and you're told which one and why. A hold also stops a copy that's on its way, at the next folder at the
  latest. A backup gets a day to be sent over a slow line, not six hours. The page says when a copy or a
  put-back was cut short, or the storage doesn't answer. A folder of your own called `_to_delete` is copied too.
- **Cloud drives:** One that you add or remove while another is copied stays that way. It could disappear again,
  or come back. Removing one stops its copy, and one that can't be copied says why and no longer stops the
  others. A first copy that takes more than six hours isn't called failed, and after a restart the page no
  longer says "Copying" for hours.
- **Import:** More photos and videos land in the month they were taken, also from an export in another language,
  and when its parts come one after another. Files in Google Drive and iCloud Drive stay in their folders. A
  broken part or link costs only itself, and after a restart you can go on. A file that only looks like one
  that's here, or whose copy here is damaged, is imported. An export puts nothing outside the import's folders,
  and brings nothing in from outside. When you import an export again, photos that an older Nasby had put under
  the month of the download go to their own month.
- **Add-ons:** The Emergency binder keeps what you wrote into its page or put into its folder. Resumes keeps the
  resume and letter an application was sent with. The inventory no longer says "no receipt" of one that's only
  hidden from you. What you're typing stays when the answer to Find comes, and what you pick quickly one after
  another is all kept. The days left on a vehicle's dates are right in the afternoon too, and new dates start
  with today where you are.

## 0.26.0 - 2026-12-25

### Added
- **See what's in the NAS's recycle bin.** Analytics → Recycle bin lists each recycle folder on the volume it
  measures, with its size and its largest and oldest files. In your main folder and the drives you've added, you can
  look through a whole recycle folder and open what's in it. Nothing can be put back or emptied from there.
  Only the owner sees it, and files that were in a locked folder aren't shown. The list fills in at the next
  measurement.

## 0.25.0 - 2026-12-25

### Added
- 44 more document types, so far fewer files end up under "other": business filings, court papers, wills, deeds,
  permits, loans, pay stubs, quotes, vital records, vehicle papers, travel, school, research, photos and
  more. Search and a file's details list them under headings. The AI is told what belongs in each, and when it
  can't say, Nasby's own rules get a turn. "other" now reads "Uncategorized", as it never was about the file format.
- Status → Key details can sort the files without a document type again. Nothing is sorted again until you press
  it, and files you've edited keep what you gave them.

### Changed
- Files read from now on: pay stubs are "payroll" and brokerage and retirement statements "investment" (both were
  "statement"); birth certificates are "vital record" and car titles "vehicle" (both were "id").

## 0.24.0 - 2026-12-25

### Added
- Install Nasby by pasting one YAML file into your NAS's Docker app (UGREEN, Synology, Portainer…), without
  SSH: `nasby-install.yml`, explained in the README under Install.
- Shipping labels are recognized: UPS, FedEx, USPS, DHL, Amazon, Canada Post, Royal Mail, DPD, GLS and about
  thirty more. A label gets a clear title, who it's from and to, its tracking number, and tags for the carrier
  and the addresses. Labels already on the NAS are gone over once; details you edited yourself stay.
- **Track package** in a file's panel opens the carrier's own tracking page with the number filled in, also for
  numbers read from scans and photos. Nasby itself doesn't contact the carrier.
- A **Shipping** add-on: what you sent and received by year, an address book made from the labels, tracking
  numbers you paste in, and a spreadsheet. Small business shows the year's packages too.
- Settings → Pages → Your details and addresses takes more than one address, so Nasby can tell what you sent
  from what you received.

### Fixed
- The NAS's own system folders at the top of a drive (`ugos-…`, `@docker`, `@appstore` and the like) stay out of
  the index too. `@home`, where people's files are, stays in.
- Pages scanned or printed sideways, and photos stored sideways, are turned before their text is read.
- `install.sh` no longer ends with an error, after installing fine, on systems whose `hostname` can't list
  addresses.

## 0.23.20 - 2026-12-25

### Changed
- Files that belong to programs are left out of search, tags and filing: a Mac's or Windows' own folders in a
  backup, Python installs, hidden folders, caches, half-finished copies, and the data of apps on the NAS. A
  laptop's backup can hold tens of thousands. Your photos and documents in an app's folder stay, and so does
  anything you've edited or put in an album. Settings → Drives & folders lists what was left out, with a button
  to index a folder anyway. Nothing on the disk changes.

### Fixed
- Files you leave out of the index no longer show as deleted in What changed, or count toward its alarm.

## 0.23.19 - 2026-12-25

### Added
- Resume is a document type. New files that are resumes get it by themselves, with or without AI.

### Fixed
- Dragging in the custom color picker no longer bogs the page down or leaves the color menu stuck.

## 0.23.18 - 2026-12-25

### Security
- Accounts are properly kept apart. An account that may file things could rename, tag, undo, restore from the
  Trash or approve moves of files in someone else's private folder, and Review's groups, History, the Trash,
  Status, Analytics and a few add-ons gave away names from it. They now check whose file it is. If only you
  sign in to Nasby, nothing was exposed.
- A tricked file can't act as Nasby. A few uncommon kinds of file (.xht, .xsl, .rdf and others), and earlier
  versions of any web page, opened as a live page inside Nasby, so one sent through an upload link could have
  used your sign-in once you opened it. Only pictures, video, sound, PDFs and plain text open in the page now;
  the rest downloads.
- The folder that holds everyone's private folders can't be moved, renamed, shared or put in the Trash by
  another account, nor can a folder with a locked folder inside it, which would have unlocked it.
- Music shows an account only its own and shared files, in playlists and Continue listening too.
- Taking access back takes all of it back. Someone you'd stopped sharing with could still open the files in an
  album of theirs, through a link they'd made, or through another account they'd passed the folder on to. Links
  also stop when the account that made them is turned off, deleted or may no longer see the files, and only
  whose folder it is can share it further.
- A preview shows only the file it's of. A drawing, a "video" that is really a playlist, or an office document
  could be made to pull someone else's private picture, video or words into its own preview.
- Coming up leaves out what's due in Business, Resumes, Family and Subscriptions for accounts other than the
  owner's: those pages were already only the owner's. The vehicle log, home upkeep and Recipes no longer say
  where a private file is, or what's in it, and a file can only be attached by someone who can open it.
- Many wrong passwords sent at the same moment count one by one. A burst got more than five tries.

### Changed
- A new look for the web app. The menu is dark, in light mode too, with rounder cards and buttons and more room
  around things, still in your own color. The pages that share a menu item, like Videos, People and Albums under
  Photos, are listed right there while you're on one of them, and the round button on the menu's edge folds it
  to icons and back.
- Home leads with what's waiting for your yes, in your color, and shows how much space photos, videos, music and
  papers take. Move Review down in Home's options and it's an ordinary card again.
- An open file is easier to find your way in: a clear name, the buttons used most, the rest under More, and tabs for
  its details, the facts about the file, and the text in it.
- **A new squid** for the logo: it points up, and its three arms fade into colors made from your accent
  color. The favicon and home-screen icons are the same squid on the green they had.
- Status says why PDFs couldn't be made searchable. "7 failed" is now "7 need a password", with the files
  listed: click one to type its password or skip it. Anything else that went wrong is listed with its reason.
- Filing never takes a file out of someone's private folder, and doesn't guess one as the place for a shared
  file. Only a rule or automation you made can put files into one.
- Moving a file or folder to another drive copies it, reads the copy back and compares it before the original
  is removed. If anything doesn't match, or the file changes meanwhile, the original stays where it was.
- A move is written down before it starts. If Nasby stops halfway (a crash, a power cut), it finishes the
  record when it's back, so the move is in History and the file keeps its tags. A file whose original had been
  set aside to make it searchable goes back.

### Fixed
- Ask finds photos by what's in them. "Show me all photos with a dog in them" only looked through the words
  kept about files, and said there was nothing; it now uses picture search, shows the photos themselves, and
  knows the people you've named, and a month or year ("photos of Sam from June 2024").
- A custom accent color is the exact color you picked, on buttons, bars and badges. It was turned into a paler or
  darker one. Only words get a shade of it, when the color itself couldn't be read on the page.
- A move never replaces a file that turns up under the same name at the last moment.
- The README said nothing is ever deleted, and so did Duplicates. Both now say when the Trash empties itself.

## 0.23.17 - 2026-12-24

### Fixed
- System check's figure for the empty room in the database counts the indexes, where most of it can be. It no
  longer takes long texts for empty room, so Compact goes away once there's nothing left to win back.

## 0.23.16 - 2026-12-24

### Changed
- The Drives list on Status shows the drives inside the NAS and the ones connected by USB apart, and a drive's
  own page says which it is.

## 0.23.15 - 2026-12-24

### Changed
- **Compact** is on System check's Database line from 100 MB of empty room. It was only there once half the
  database was empty. The line stays green until then: that room is used again for new files.

### Fixed
- System check could say Reading documents doesn't work when the document reader was only starting: Nasby stops
  it while there's nothing to read. The check now waits for it, and says when it's still on its way.

## 0.23.14 - 2026-12-24

### Faster
- A picture the AI finds no words in is finished there. It was asked a second question, what the file is,
  with only the name to go on.

### Fixed
- PDFs that need a password were listed as files that couldn't be read. Nasby now says so on Home and on the
  file's page, and asks for the password: type it, and the file is read and filed like any other. The password
  is used once and never saved. Or skip it: it stays filed by its name, and Nasby doesn't ask again.
  The ones already listed are sorted out by themselves.

## 0.23.13 - 2026-12-24

### Fixed
- **One file could stop the AI for good, and it said "Not answering".** On some pictures a model starts
  repeating itself and never stops. Nasby cut it off after ten minutes, took the AI for gone, and began
  again with the same file. An answer now has a longest length, what was read before the repeating is kept,
  and a file that still takes too long is set aside (with the files that couldn't be read) so the rest go on.
- "Check now" on the AI page said "It's answering" when only the computer was there. It now asks the AI a
  question.

## 0.23.12 - 2026-12-24

### Faster
- **The AI looks only at pictures that could be papers.** Outside your photo folders every photo was sent to
  it as a possible scan, two questions each. With Photo search on, Nasby already knows a beach from a
  receipt: clear snapshots are finished at once. When unsure, the AI still looks, and it always does
  when you ask for one file to be read (the eye, in its preview).
- **The AI doesn't read your folder list again for every file.** The list now comes first in what it's
  asked, so it goes on from the last file. With 300 folders, reading a question took a quarter of the time.
- **The AI on this NAS finds out how many processor threads suit it.** On chips with a few fast cores and
  many small ones it used only the fast ones. Once, for a few minutes, it's timed with more, and keeps them
  if that's clearly quicker. Download diagnostics shows what it measured.

## 0.23.11 - 2026-12-23

### Fixed
- **Photo search on the graphics chip said "The chip couldn't be tried … Input channels C is not equal to
  kernel channels".** The test's made-up pictures were the wrong shape (224 colors instead of 3), in a line
  no earlier version had reached. The chip is measured again by itself after the update.

## 0.23.10 - 2026-12-23

### Faster
- **Files that need no AI no longer wait in line behind it.** With the AI add-on, files with nothing in them
  for it (a laptop backup's settings and caches, files of no kind Nasby knows) were finished 200 at a time
  between the AI's batches. On one NAS 58,000 of them were moving at the AI's pace, 18 hours, and not at all
  while the AI's computer was asleep. They're now done by the quick background loop, in minutes.
- Those files no longer get numbers for search by meaning: there's only a name to go on, and each cost a run
  of the model and room in the database.
- Drawn pictures (.svg, .ico, .gif: icons, logos, animations) are no longer sent to the AI as possible scans.

### Fixed
- **Photo search on the graphics chip said "The chip couldn't be tried … the graph is not acyclic".** The
  chip was given the small, 8-bit version of the model, which Intel's graphics chips can't run. It now gets
  the full version of the same model (a 350 MB download, once, checked like the others). If you already
  turned the chip on, Nasby downloads it by itself after the update and then measures the chip; photos are
  learned on the processor meanwhile. Turning the chip off removes it.
- An .svg picture given to the AI to read ended as "couldn't be read: cannot identify image file".

### Changed
- Download diagnostics says which pictures are waiting for the AI, by type and by folder.

## 0.23.9 - 2026-12-23

### Fixed
- **Two PDF thumbnails asked for at the same moment could take the whole server down** (a crash inside
  PDFium, the PDF engine, which can't be used by two requests at once). A folder of PDFs opened for the
  first time was enough. Thumbnails and the PDF editor's pages now take turns drawing; the page editor
  already did among its own pages, but not with thumbnails.

## 0.23.8 - 2026-12-23

### Fixed
- **Saving the AI & smart features page turned Search by meaning and Photo search off.** Their Turn off buttons
  were picked up by Save as if they were settings with nothing in them. If photos stopped becoming searchable
  after you saved that page, this is why: turn the two back on (nothing is downloaded again, and what was
  done is kept).
- **A refresh always went back to "Set up Nasby"** if the last of the set-up steps was never pressed, however
  long Nasby had been in use. Set-up now counts as over for an install that's plainly in use, and the steps
  have a "Not now" link.
- **Photo search on the graphics chip could never be tried.** It kept the chip driver's set-up in the models'
  folder, which the worker can only read, so the test stopped with "Read-only file system" and the chip went
  unused. It's kept in the worker's own cache now, and the chip is tried again by itself after the update.
  A try that goes wrong is no longer remembered as the answer: it's made again at the next start.

## 0.23.7 - 2026-12-23

### Faster
- **Photos become searchable much sooner.** Photo search, faces and thumbnails each did one small batch a
  turn (8 photos), in the same loop as jobs where one item takes minutes: a recording put into words, or the
  AI describing a photo. A backlog of thousands moved at the pace of the slowest of them. The quick jobs now
  get a stretch of time each turn, and the slow ones have a thread of their own.
- **Reading new files no longer waits for the AI.** The AI's turn (a minute or so for five files with a big
  model) was a step of the same loop that reads files from disk, so a first index read one batch a minute
  while the AI had a queue. The AI has its own thread now.
- **Several files can be given to the AI at once, and a smaller model can do the filing** while Ask keeps the
  big one (AI → Models). **Measure speed** there reads four of your documents again, changing nothing, and
  says how many files a minute each choice manages on that computer.

### New
- **Photo search on an Intel graphics chip**, opt-in (Settings → Smart features, shown when the NAS has one).
  Nasby rebuilds its worker with Intel's OpenVINO for it (a few minutes, about 400 MB more), then runs the same
  photos through the processor and the chip, and uses the chip only if it gives the same answers and is
  clearly faster on this NAS. It says what it measured, and Turn off puts things back.
- Download diagnostics lists every background job with what's waiting, how many were done in the last hour and
  day, and how long that pace would take; and the worker's memory as each job ran.

## 0.23.6 - 2026-12-23

### Fixed
- **The main folder could be indexed twice.** Where it lives inside a volume you've added (a UGREEN's `/home` is
  a part of `/volume2`, so the main folder is there again as `Volume2/@home/you`), every file in it was indexed
  a second time unless a leave-out entry made when the volume was added was still in place. Scans now recognise
  the main folder wherever they meet it and never walk it twice. What was indexed there is forgotten on the next
  scan (not recorded as deleted, so the mass-change alarm stays quiet), and Browse shows it once.
- **Files with nothing in them for the AI no longer wait for it.** Every file that wasn't a photo or video went
  to the model, ten seconds or more each: a laptop backup's tens of thousands of settings and cache files took
  days. A file with no text in it, or of no kind Nasby knows, is now filed by the built-in rules in a moment,
  also while the AI's computer is asleep. Documents, PDFs, spreadsheets, emails and scans go to the AI as before.
- The AI page said "Not answering" after a restart until the first files had been read, when the AI had been
  away before the restart. It now looks right away.
- Download diagnostics showed the version an add-on was first added at, not the one in use. It also says what
  is waiting for the AI and for the rules, why Nasby is on hold, and how much empty room the database has.

### New
- **Compact database** on System check. Removing a lot from the index leaves empty room inside the database's
  files that never goes back to the drive by itself. The Database check says when that's more than half of it
  (and at least 500 MB), and a button rewrites it compactly. Search and the lists pause for a few minutes
  meanwhile; nothing is lost.

## 0.23.5 - 2026-12-23

### Faster and lighter
- **A scan only writes what changed.** It used to rewrite every file's row on every scan to mark it as seen.
  On a test library of 200,000 files, a scan with nothing changed went from about 2 minutes and 800 MB written
  to the database's log, to 10 seconds and nothing written; the first scan from 142 seconds to 24.
- **Files that failed to read get their later tries.** Each scan also reset the clock those tries go by, so with
  the hourly scan a file that failed twice was never tried a third time.
- **Removing a lot at once goes in batches** (the NAS's own folders, a volume you remove, folders you leave
  out), a few thousand rows at a time with the table tidied afterwards, instead of one statement that kept the
  database busy for minutes.
- **The document reader is sized to the NAS**: one to four files at a time by its processor and memory
  (`READER_CLIENTS` in `.env` sets your own). It was always two.
- **A memory ceiling for the document reader and the database**, like the pages, worker and inbox already had,
  worked out for your NAS (`READER_MEMORY`, `DB_MEMORY_MAX` to set your own).

### New
- **Download diagnostics** on System check: one text file with versions, containers, what's indexed and what
  failed, the last scans, the database, the drives and the last warnings from each part of Nasby. No file
  contents, passwords or keys; it does name files that couldn't be read.
- **Check now** on the AI page when the AI isn't answering.

### Fixed
- When the AI's computer was asleep, Nasby looked for it every five minutes, each look waiting ten seconds.
  It now looks every minute with a check that takes a moment, so reading picks up within a minute of it waking.
- For an instant during each check of the drives, Drives & folders could come up empty.

## 0.23.4 - 2026-12-23

### New
- **Restart Nasby** from Settings → Updates: its pages, worker and inbox, not the database or other apps.
  The page reloads by itself when it's back.

### Fixed
- Browse still showed the NAS's own folders (`@docker`, `@kvm`, `@thumbnail`, `.fscrypt`, `lost+found`…) as
  empty folders, since it lists folders from the disk. It hides what scans leave out, and they're no longer
  offered as places to file into.

## 0.23.3 - 2026-12-23

### Fixed
- **Adding a volume indexed the NAS's own folders inside it.** On a UGREEN, `/volume1/@docker` (Docker's
  storage: over a million files of containers' systems) was indexed and read file by file, which kept the
  worker from your real files for hours. Docker's storage, app data, snapshots, recycle bins and thumbnail
  caches are now always left out (UGREEN, Synology, QNAP names), as is every other `@…` folder at the top of
  a volume except `@home`, and so are places that aren't files at all (`/proc`, `/sys` seen through a
  container). What was indexed there is forgotten at the next scan, without counting as deleted files.
- **A sleeping AI computer stalled everything for ten minutes at a time.** Nasby now gives Ollama ten
  seconds to pick up; a long answer still gets its ten minutes.

## 0.23.2 - 2026-12-23

### Fixed
- **Updating in the first minutes after a release left add-ons behind** (the AI showed as offline): a new
  version was offered a few minutes before its add-ons were published, and their download was tried only
  once. An update is now offered only once it's published, and an add-on that couldn't be fetched is tried
  again every five minutes until it's there.

### Changed
- Removed two leftovers from before 0.21: the clean-up of the old `state/extras` folder and the redirect from
  `#/settings/extras`. If that folder is still on your NAS (in Nasby's `state` folder), it's unused and can be deleted.

## 0.23.1 - 2026-12-23

### Fixed
- **Drives & folders left out volumes on LVM**, which is how UGREEN, Synology and QNAP build theirs: on a
  UGREEN with four pools only one showed, and it was called "not indexed" though the main folder was in it.
  The drive health service now reads the NAS's own device list, and a mounted volume is listed even when
  its drives can't be worked out (System check then says so).
- **Copy link and the other copy buttons did nothing over plain http**, which is how most people open
  Nasby at home: browsers only offer their clipboard on https. They work everywhere now.
- **The Map opens quickly again with many photos**: the files with a place are found through an index and
  kept ready between visits (with 50,000 pins, 0.9 s became 0.1 s on the server), and pins are put on the map
  in one go instead of one by one, which froze the page.
- A file whose AI add-on couldn't be downloaded waited forever; after half an hour the rules read it.

### New
- **System volumes are set apart** in Drives & folders (boot and firmware partitions, read-only images,
  the NAS's system pool, on UGREEN, Synology, QNAP, Asustor, TerraMaster, TrueNAS, Unraid, OpenMediaVault
  and others): they show only under Advanced, with a warning. **Copy details** gives the text for a bug
  report when a volume is missing or looks wrong.
- **Nasby looks after itself more**: container logs are capped at 30 MB each; the pages, worker, inbox
  and document reader have health checks, and the updater restarts one that hangs (System check → Restarts);
  failed files are tried again after an hour, six hours and a day and a half; a file that stops the worker
  twice is given up on instead of doing so after every restart; and each part has a memory ceiling
  (`WEB_MEMORY`, `WORKER_MEMORY`, `INTAKE_MEMORY`).
- **Less memory and less idle work**: the document reader stops while there's nothing to read and starts
  when a file needs it (`READER_RESTS=false` to keep it running); the photo-search, face and
  search-by-meaning models leave memory after ten idle minutes; background loops slow to every two
  minutes when there's nothing to do and wake when you change something; the worker no longer writes to
  the database on every idle pass.
- Pangolin says to check the ID and secret when it hasn't connected after two minutes.

### Changed
- The Household add-on's id is `household` (it was `inventory`). A NAS that has it is moved over at its
  next start; its data, pages and links stay as they are.
- When a volume is added, its folder name is suggested from its place (`Volume1`) instead of a generic label.

## 0.23.0 - 2026-12-22

### New
- **Nasby recognizes more by itself, without an AI**: rules read the kind of paper, sender, date, amount and
  due date of common bills, receipts, statements and forms; **search by meaning** runs on the NAS (a
  130 MB download) and suggests folders from where files like it already are; and photo search also **tags
  photos** (beach, dog, birthday, food…) when it's sure. Turn them on in Settings → General → Smart features.
- **The AI is an add-on now**, for the people who want it: written summaries, better details and filing,
  hard scans and Ask. It can run **on the NAS itself with one click** (a small model; 8 GB of memory or
  more), or with Ollama on another computer as before.

### Changed
- If you use Ollama already, the AI add-on is added for you with the same address and models, and nothing is
  read again. Its settings moved from Settings → AI to its own page, AI, in the menu.
- Details the AI leaves empty are filled in by the rules when the paper states them.
- Files read by rules are read again by the AI when you add one.

## 0.22.0 - 2026-12-22

### New
- **Remote access** add-on: open Nasby away from home, set up from its own page, with nothing to open on
  your router. Tailscale gives it a private https address only your own devices can open (so passkeys,
  offline files and the phone app work there); Cloudflare Tunnel and Pangolin give it a public one on your
  own domain, for share links that work for everyone. The public ones need two-step sign-in on. The page
  shows what's left to do at each step, your connected devices, and a code to scan with your phone.
- `NASBY_TRUSTED_PROXIES` in `.env`, for people with a reverse proxy of their own.

### Fixed
- Five wrong passwords from one person no longer lock out everyone who comes in through the same proxy, and
  the activity log shows each visitor's own address (with the add-on, or `NASBY_TRUSTED_PROXIES` set).
- Apps: the lines between rows break no more, the columns line up from one app to the next, long image
  names are shortened (the whole name is in the tooltip), and memory is written like other sizes.
- When an update of Nasby came with a newer container for an add-on (the Document editor's), the NAS kept
  running the old one until the add-on was removed and added again.

## 0.21.3 - 2026-12-22

### New
- Documents are read by Tika 4, the current version (support for the one before ends in March 2027).
  Scans are read much faster when several come in together. It can use a bit more memory while it
  reads (TIKA_MEMORY in .env is the limit for each of its two readers), and less when it's idle.
- Mail archives of several gigabytes are read, without running out of memory. Those over 1.5 GB
  used to fail; press "Retry errors" on the Status page to have them read now.

### Fixed
- When Tika restarted, during an update for example, files being read at that moment were marked as
  errors. They now wait and are read when it's back, and the ones already marked are tried again.
- Several long scans at once could make Tika drop them all.

## 0.21.2 - 2026-12-22

### New
- The programs inside Nasby's containers (ffmpeg, LibreOffice, Ghostscript and others) are fetched
  again about once a month, at 4 in the morning, so they get their security fixes. Until now they
  stayed as they were when first built. The new ones are tried before Nasby switches to them, and if
  anything's wrong it keeps the ones it has. Settings → Updates turns this off or does it right away;
  the first one runs the night after this update.
- System check also says when that last happened.

### Fixed
- Updating replaced `.env` with a new copy of itself, and the backup service went on saving the old
  one, so changes made to `.env` afterwards could be missing from backups until the NAS restarted.

### Maintenance
- The updater runs on a current Docker toolset (29), tested against Docker 20.10, 24, 27 and 29.
- GitHub's Dependabot looks for newer versions of everything Nasby is built from, every week.

## 0.21.1 - 2026-12-22

### Changed
- Faster: files open and download more than twice as quickly over a fast network, thumbnails take
  about a quarter less work each, and pages over a VPN start loading their data sooner.
- Much less going on while nobody is using it: about 70% fewer writes to the disk from
  Nasby's background services, less database work, and Docker is asked for every container's
  use every ten minutes instead of every minute (every minute again as soon as you open Nasby).
- Pages no longer wait for the database when settings are being re-read, and a browser tab in the
  background asks for nothing.
- Add-ons are called add-ons in the code too: they're in the repository's `addons` folder (it was
  `plugins`), and "extras" is gone from file names, addresses and settings. The add-ons you have
  and what's in them carry over by themselves.

### Maintenance
- Every Python package now has a fixed version (`app/constraints.txt`), so the NAS builds exactly
  what was tested.
- Newer Apache Tika (3.4.0, which reads documents) and Alpine Linux (3.24, for drive health): the
  ones before had known security problems or no longer get fixes. Newer database driver and esbuild.

## 0.21.0 - 2026-12-22

### New
- System check (Status → Check everything): tries each part of Nasby for real, one after another
  (your files, the background services, backups, the off-site copy, the AI, Immich, photo search,
  video, alerts, email, cloud drives, the document editor) and says how to fix what doesn't work.
  It sends one test alert and changes nothing else. "Copy report" has no passwords or keys in it.
- Videos your browser can't play are converted on the NAS's graphics chip, if it has an Intel or AMD
  one that can. That's much faster than the processor, and it's what makes 4K possible. If the chip
  can't do a video, the processor takes over. HDR movies keep natural colors on ordinary screens.
- Fill in PDF forms: open a form and press Fill in form. Type in its real boxes, on the page or as a
  list, and sign it. "Use my details" fills in your name, address, phone and email from what you
  saved once. Save a copy or fill in the form itself, and lock the answers if you like.
- Find a setting: a search box at the top of Settings.
- A one-line tip the first time you open a page. Settings → Appearance turns them off or starts them
  over.

### Changed
- Rarely used settings are folded away under More options.
- Page pictures and thumbnails of PDFs show what's filled in on a form.
- PDF tools: Type on the page has your saved details a tap away.

## 0.20.0 - 2026-12-22

### New
- Library: movies, TV shows, books and audiobooks from the folders you already have (named Movies, TV
  Shows, Books or Audiobooks, or ones you choose in Settings → Rules → Library). Posters and details
  come from pictures and .nfo files beside the videos, or from themoviedb.org if you add a free key.
  Everyone has their own "Carry on" list. The player does subtitles, languages, speed and smaller
  sizes for slow connections, and goes on to the next episode; videos the browser can't play are
  converted as you watch. EPUBs, comics (.cbz) and PDFs open in a reader that keeps your place.
  Audiobooks have chapters, skip buttons, speed and a sleep timer.
- Search photos by what's in them, like "dog on the beach". Turn it on in Photos: it downloads its
  model once (about 150 MB) and runs on the NAS; no photo leaves it and no AI server is needed.
- When lots of files change at once, or get names ransomware uses, Nasby now also puts the off-site
  copy, clearing old versions and emptying the Trash on hold until you say it was you.
- Automations (Review → Automations): when a file arrives that matches, move it, tag it, remind you
  before it ends, or send an alert. They don't need the AI. Any file can also have its own reminder.
- Upload links: a link someone without an account can use to put files into one folder. They can't
  see or change what's there. In Browse, Get files.
- PDF tools: combine PDFs and pictures, reorder, turn, remove and split pages, sign, type on a page,
  and black things out. A blacked-out page is saved as a picture, so what was under it is gone.
- Tasks: pause background work, run it only at night, set each job by itself, and limit how much of
  the processor it may use.
- Send from your phone: an iPhone Shortcut in the share menu that sends photos and files here, with a
  key for each phone that can only add files to one folder.
- Move to a new NAS (Settings → Backups): download one file on the old NAS and give it to the new one.
  Nasby checks your files are there before it scans again. The same page puts back any backup, and
  can undo that.

### Fixed
- An alert about one file opens that file.
- Plain dates in a few places showed the day before in time zones west of London.

## 0.19.0 - 2026-12-22

### New
- Tasks (System → Tasks): what Nasby is doing right now and the file it's at, what's waiting, why
  and roughly how long is left, what finished lately, and the CPU and memory Nasby uses, by part.
  The card at the bottom of the menu shows the job running now with CPU and memory; click it for the
  page. Scan now and Back up now are there too. Only the owner sees it.

## 0.18.1 - 2026-12-22

### Changed
- The menu comes grouped: headings (Main, Library, Organize, System), and related pages share one
  item with tabs at the top: Browse (with Shared and Offline), Photos (Videos, Map, People, Albums),
  Review (Rules), Clean up (Duplicates, Similar photos, Free up space), History (Trash) and System
  (Status, Apps, Analytics). Settings → Menu turns any of it off; choices you made there are kept.

### Fixed
- Updating in the app now also refreshes the database, Tika and the updater itself when they
  changed. Before, only install.sh did, so an install updated in the app kept an old updater that
  couldn't start the Document editor's server, and didn't get new database settings.
- The database has room for parallel work (Docker's default of 64 MB of shared memory could make a
  big query or index build fail), and pages recover right away after the database restarts.
- Tabs of a shared menu item list only the pages an account can open and hasn't hidden.

## 0.18.0 - 2026-12-22

### Faster
- Pages reach the browser compressed and minified, and the browser keeps Nasby's scripts and
  styles until the next update instead of fetching them on every visit. Add-ons load side by side.
- Database connections are reused between requests (about 100 ms less on every request), and the
  busiest pages were measured with 200,000 files and fixed: search sorted by date, typing
  suggestions, Browse, the Home counts, filters, Duplicates and the clean-up plan are several to
  dozens of times faster. Totals that read the whole library are kept until a file changes.
- Long folders draw a screenful at a time; photo months off screen aren't laid out.
- Thumbnails are made ahead of time while nobody is using Nasby, newest first, and kept as WebP
  (about a third smaller). The worker runs at a lower priority and holds off while the page is in use.
- The database is tuned for a NAS, and Tika (document reading) is held to 1 GB of memory instead of
  a quarter of the NAS's (TIKA_MEMORY in .env to change it).
- CI times the busiest pages with 20,000 files, so a change can't quietly make one slow.

### New
- People: faces in the NAS's photos grouped by person, found on the NAS itself (no Immich needed);
  name, merge, hide, correct a face, and search by person. Settings → General turns it off.
- Albums: pick photos and files for an album, or make a smart album from a search that keeps
  itself up to date. Albums can be shared with the other accounts on the NAS.
- Shared: share a folder (even one in your home folder) with other accounts; it shows in their
  Browse and search. A Shared page lists what's shared with you and what you've shared.
- Offline: keep files on a phone or computer to open without a connection (needs HTTPS); Nasby
  itself opens offline too, at the Offline page.
- When the NAS will be full, at the rate it's been filling (Analytics), with an alert two months
  ahead.
- Duplicates: folders holding the same files (a backup copied twice, the same files on two
  drives), with one click to set aside one folder's copies.
- Alerts can go to several places at once: ntfy, Pushover and email besides the main provider.
- Icons and words in buttons line up.

### Add-ons
- New: **Document editor**: edit Word, Excel, PowerPoint and PDF files in Nasby (ONLYOFFICE, in a
  container of its own that Nasby downloads and starts when you add it). Saving keeps the file as
  it was among its earlier versions; older formats open to read, with a converted copy to edit.

### To get it
- Update in Settings → Updates. The image adds the face models (about 40 MB). The Document editor
  downloads about 1.5 GB when it's added and uses about 1.5 GB of memory while it runs.

## 0.17.0 - 2026-12-21

### New
- Make it yours: Settings → Menu (show, hide, reorder, headings, pages merged as tabs, the phone's
  tabs, start page, counts, sidebar), Settings → Pages and each page's Options button (options for
  Home, Search, Ask, Browse, Scan, Photos, Map, Music, Coming up, Review, Duplicates, History, Trash,
  Analytics, Status and Apps), and Appearance → Everywhere (spacing, text size, dates, currency,
  confirmations, animations, shortcuts). Each account has its own; the owner can set and lock them.
- Search suggestions while you type: the best matching files, folders, categories and senders.
- Sensitive photos: the AI flags nudity; each account shows, blurs or hides them, and a hidden
  setting the owner locks on an account is enforced by the server.
- Photos without Immich: the NAS's own photos and videos, by day, month or year.
- AVIF, JPEG XL and other picture formats are images, with thumbnails; pictures filed as "other"
  before are read again. Office documents show their first page as a thumbnail; fonts, comic books
  and EPS files get one too.
- Reminder times per kind of date (Coming up), and alerts when an app's image has an update (Apps).

### Add-ons
- New: **Resumes**: resumes and cover letters by person, versions compared, a check against a job
  posting, and an application tracker with follow-ups in Coming up.

### To get it
- Update in Settings → Updates. The Nasby image grows by about 350 MB (LibreOffice, for document
  thumbnails).

## 0.16.0 - 2026-12-21

### New
- Drives & folders (Settings, and a step in the setup wizard): every volume on the NAS with its
  size and drives; tick another volume (a second pool, a USB drive) to index it as a folder of its
  own, and list folders to leave out. An unplugged drive keeps its files in the index.
- RAID and storage pools: each mdadm array, btrfs and ZFS pool on Status, with its level, drives,
  and whether it's healthy, degraded or rebuilding (with progress). A degraded pool sends an alert.
- Import a Google Takeout or iCloud export (Browse → Import): photos filed by the date they were
  taken, Drive files in their folders, nothing imported twice.
- Apps: every Docker container on the NAS, its state, health, CPU, memory and ports, whether a
  newer image is out, with restart and its recent log.

### Add-ons
- Home inventory is now **Household**, with **Upkeep**: jobs that come round again, how often, the
  last time, who did it and what it cost, with the next time in Coming up.
- Family records is now **Family & pets**: pets have pages too, with vaccines (due again in Coming
  up), vet visits, medicines, microchip and insurance.
- New: **Emergency binder** (who to call, where things are, accounts without passwords, the key
  documents; print it or save it as a folder to share) and **Travel** (each trip's bookings found
  on the NAS, and a passport check for each traveler).

### Changed
- Moving files in Browse works between volumes.
- Settings → Rules → Organizing's "skip" list is for names anywhere; leaving out one folder moved to
  Drives & folders.

### To get it
- Update in Settings → Updates. The pools and the list of volumes work right after. The Apps page and
  indexing another volume need the updater's new image, which an in-app update can't swap for
  itself: run `install.sh` once on the NAS after updating (or `docker compose up -d --build` in
  Nasby's folder).

## 0.15.1 - 2026-12-21

### New
- Click a drive (Status, or Settings → Backups) for its full report: what its warnings mean and
  what to do, temperature (and its lifetime low and high), hours on, power cycles, data written,
  how readings like reallocated sectors changed day by day, its self-tests and a button to run a
  short one, everything about the drive, and every SMART reading it reports.

## 0.15.0 - 2026-12-21

### New add-ons (Add-ons, in the menu)
- Vehicles: registration, insurance and inspection dates, a service log filled from receipts that
  mention the car, mileage, spending by year, and reminders by miles or months.
- Subscriptions: recurring charges from receipts, bills and (with Rentals) bank exports, with their
  monthly and yearly cost, next charge, price rises, what to cancel, and free trials ending.
- Small business: clients, invoices (paid, unpaid, overdue in Coming up), mileage, expenses by
  Schedule C line from your business folders or tag, and the year as a spreadsheet.
- Family records: each person's IDs, medical, vaccine, school and insurance documents, suggested
  from documents that mention them, with IDs ending in Coming up and a printable summary.
- Recipes: read from documents and photos, searchable by ingredient, with a meal plan and one
  shopping list for the week.

## 0.14.0 - 2026-12-21

### New
- Your files off-site: choose folders in Settings → Backups and they're copied every night to the
  same place as Nasby's off-site backups, encrypted with the same passphrase, names included.
  Changed and deleted files are kept as they were for 30 days (you choose), a few files are read
  back after each copy to check it, and "Put a folder back" copies one into `_restored/`.
- Clean-up (from Analytics, or Ctrl K): extra copies, the not-best of similar photos, big videos
  untouched for two years, old installers and leftover system files, ticked and sent to the Trash.
- Tidy names: scans and downloads called scan0001.pdf and the like get a suggested name such as
  "2026-03 Duke Energy bill.pdf", approved in Review like a move.
- Ask can change files: "move all 2024 Duke bills into Bills/Duke", "tag everything from State
  Farm as insurance", "set the category of the Home Depot receipts to Home". You see the files
  first, nothing changes until you approve, and it can be undone.
- What changed (from History, or Ctrl K): files added, changed, gone and moved, by day and by
  folder. An alert when many files change at once or get names ransomware uses.
- Home folders: each account gets its own folder in `Users/`, which other accounts can't see
  anywhere in Nasby (the owner sees everything).
- Words in photos: receipts, whiteboards and signs you photographed are read on the NAS, so search
  finds them.

### Fixed
- Some buttons did nothing (Save this search, Ask's example questions, and a few others), because
  of the order the page's code loaded in.

## 0.13.1 - 2026-12-21

### Changed
- Extras are now called add-ons, and have their own page in the menu (Add-ons, at the bottom)
  instead of a section in Settings. Only the owner sees it. The setup step is still there.

## 0.13.0 - 2026-12-21

### New
- Extras. Nasby's core is now what everyone needs (files, photos, music, search, Review, Coming
  up, sharing, backups). Rentals (properties, leases and rent roll, bank transactions, Schedule E),
  Taxes and Home inventory are extras you add in Settings → Extras or during setup, and can remove
  again (keeping or deleting what you entered). Extras download from the same GitHub repository
  and version as Nasby, each file checked against its SHA-256, and update with it.
- A NAS that already has properties or inventory items gets those extras automatically the first
  time it starts after this update, so nothing disappears.

### Changed
- The worker container sees Nasby's state folder read-only (for the extras' code).
- CI tags each version on main (`vX.Y.Z`); extras are downloaded from that tag.

## 0.12.0 - 2026-12-21

### New
- Bank: transactions from your bank's exports on the NAS (OFX, QFX, QBO, or the bank's CSV),
  tagged to a property and a Schedule E line and paired with their receipts. Nasby tags what it
  can: a payee you tagged before (tagging one payment tags the payee's others), an account that's
  all one property's, or a property's street address in the payee or memo. It pairs a payment with
  a receipt of the same amount from a few days before. "No receipt" lists money out for a property
  without one. Each property's page shows its year from the bank next to the one from documents,
  with a spreadsheet for your accountant.
- Bit-rot check: every file is re-read every 30 days, slowly, and compared with how it was when
  Nasby first read it. A file whose contents changed while its size and date didn't was damaged
  (a failing disk, cable or memory). It's reported on Status and Home and as an alert, with the
  good copy offered back when Nasby kept one.
- Earlier versions of documents: a copy of each version of PDFs and Office documents (up to
  25 MB; the newest 10 per file) in `.nasby-versions` on your NAS folder, stored once per
  content. Open or put back a version from the file's details. Settings → Backups.

## 0.11.1 - 2026-12-21

### Fixed
- On Home and the Coming up calendar, clicking a warranty or a lease ending tried to open a file
  that doesn't exist. It now opens the inventory or the property, as the Coming up list does.

### Changed
- The shape of each reply the web page uses is declared once on the server; the browser's types
  are made from it and the tests check every reply against it.
- The Python is type checked in CI, and the API's routes are split into a file per feature.

## 0.11.0 - 2026-12-21

### Changed
- The browser code is now TypeScript with strict type checks, split from one 3,100-line file
  into a module per page (`app/web`). The Docker image compiles it, so installing and updating
  work as before. CI checks the types on every push.

### Fixed
- The Copy buttons for the calendar link and the Home Assistant setup copied "undefined".
- Loading a settings file replaced the app's settings in the page with the file's text until
  the next reload.

## 0.10.0 - 2026-12-21

### New
- Trash: everything deleted, every duplicate set aside and every original Nasby replaced, in one
  place. Put things back where they were (a folder comes back whole), delete for good, or empty
  it. Things older than 30 days are deleted by themselves (Settings → Rules; 0 keeps everything).
- Manage files in Browse: new folder, upload (button, or drop files on the page), and from a
  folder's ⋯ menu or the selection bar: rename, move to another folder, delete to the Trash. Every
  move can be undone from History. Uploads never overwrite. Empty folders now show in Browse.
- Taxes: a year's W-2s, 1099s, 1098s, K-1s, property tax bills, donations and more on one page,
  with each rental's income and expenses, and a checklist of forms that came last year but not
  yet this year ("1099 from Vanguard"). Download it all as a zip for your accountant. A starting
  point, not tax advice.
- Leases and rent roll, on each property: units with tenant, rent, deposit and lease dates. "Find
  leases" reads the leases in the property's folders and suggests units (with the AI, tenants and
  rent too). The rent roll shows rent received month by month for each unit. Leases ending within
  60 days show in Coming up and send an alert.
- Expiry and warranty reminders: passports (6 months ahead), licenses and leases (60 days),
  registrations, insurance policies, warranties and cards (30 days), memberships (2 weeks), with
  another alert a week before. Expiry dates are also found in text the AI didn't date
  ("EXP 03/2029", "Valid thru…", "Warranty ends…").
- Home inventory: what you own with its receipt, photos, serial number, price and warranty, and
  a claim pack (a spreadsheet plus every file) for an insurer. "Add to inventory" on a receipt
  fills one in.
- Locked folders: lock a folder from its ⋯ menu in Browse. Nasby forgets everything it indexed
  inside, stops indexing it, ends its share links and asks for your password to open it (for 10
  minutes in that browser). Only the owner sees locked folders.
- Ask about one folder: "Ask" in Browse, or "Ask about one folder…" on the Ask page, keeps the
  answer and any totals to that folder ("what did I spend on the roof?" in Properties/Gastonia).
- Weekly email (Settings → Connections → Alerts): Monday morning, the week's new files, what got
  filed, what's waiting in Review, what's coming up, backups, drives and free space.
- Similar photos: bursts and near-copies, not just identical files, grouped with the sharpest
  marked. Keeping it moves the others to the Trash.

### Changed
- Coming up includes home inventory warranties and lease ends, says what each date is, and how far
  ahead it reminds you.

## 0.9.0 - 2026-12-21

### New
- Forgot your password? Reset it by email. Settings → Security → Password reset by email sets
  how Nasby sends email (any SMTP account; blank fields use the email-import account) and a
  recovery address, confirmed with a code. "Forgot password?" on the sign-in page then emails an
  8-digit code that works once, for 15 minutes, and is void after 5 wrong tries. Codes are kept
  only as salted hashes, go out at most once a minute and 6 times a day, and wrong ones count
  toward the sign-in lockout. With two-step sign-in on, a reset also needs the authenticator app
  or a recovery code. A reset signs out every browser and sends an email and a phone alert.
- Reset the password on the NAS itself, without email:
  `docker compose exec web python -m nasby.reset_password` (also turns off two-step sign-in).

### Changed
- The password moved from Settings → General to Settings → Security, with its own Change
  password button, next to reset by email, two-step sign-in and passkeys.

## 0.8.0 - 2026-12-21

### New
- Accounts for family and friends (Settings → People & sharing): their own name and password,
  either "can look" or "can look and file", optionally limited to some folders. Settings,
  security, updates, backups and the activity log stay the owner's. Each kind of account can only
  call the API routes listed for it, so a new route is closed to them by default. The activity
  log shows who did what.
- Share links: a link to one file or folder that opens without signing in, for 1 day to a year
  or until you turn it off, with an optional note and a view-only choice. The shared page is plain
  HTML with no scripts and shows only what was shared. Opening one is in the activity log.
- Passkeys: sign in with Face ID, Touch ID, Windows Hello or a security key. Browsers allow them
  only on an https address, so the README now shows how to give Nasby one with `tailscale serve`.
  The home-screen app gained Scan and Search shortcuts.
- Scan: photograph documents with your phone. Nasby finds the page's edges and flattens it, you
  can drag the corners, turn pages and add more, and it saves one PDF (clean black and white, or
  color) into the inbox, where it's made searchable and filed like anything else.
- Rental income and expenses: each property page sorts a year's amounts into the lines of
  Schedule E (rents, repairs, insurance, taxes, utilities, mortgage interest…), with net income, a
  list of documents behind each line, and a spreadsheet (CSV) for your accountant.
- Sign-in alerts: a phone alert when someone signs in from a browser Nasby hasn't seen in 6
  months, or after 3 or more wrong passwords. On for everyone with alerts.
- Watched searches: the bell on a saved search sends an alert when new files match it.
- Off-site backup (Settings → Backups): send each nightly backup, encrypted with your passphrase,
  to S3-compatible storage (Backblaze B2, Wasabi, S3, R2, MinIO) or another NAS over SFTP, keeping
  the newest 14 there. Test it and send now from the page; a failure sends an alert.

## 0.7.1 - 2026-12-21

### Fixed
- PDFs show in the preview drawer again. The clickjacking guard from 0.1.0 stopped every page,
  even Nasby's own, from showing files in a frame, so the drawer's PDF stayed blank. Files can
  now be framed by Nasby itself; other websites still can't.

## 0.7.0 - 2026-12-21

### New
- Settings file (Settings → Backups): one file with your settings, filing rules, saved searches,
  Review views, properties, playlists, places in audiobooks and podcasts, and how Nasby looks in
  your browser. Download it to keep, or load it into a new or rebuilt Nasby: it shows what would
  change first, then either adds what's missing or replaces what's there. Passwords and keys
  (mail, Immich, GitHub, calendar and Home Assistant links) are left out unless you choose to
  include them, and then they're encrypted with a passphrase you pick. The sign-in password and
  two-step secret are never in it. Loading one needs your Nasby password.
- Every backup now keeps a settings file too (`nasby-<date>.settings.json`, without passwords and
  keys), next to the database backup.

## 0.6.0 - 2026-12-21

### New
- Two-step sign-in (Settings → Security). Turn it on with your password, scan the QR code with an
  authenticator app (Google Authenticator, 1Password, Authy, Microsoft Authenticator…), and from
  then on signing in also asks for its 6-digit code. You get 10 recovery codes for a lost phone;
  each works once, and you can make new ones. A code can't be used twice. Passkeys need Nasby on
  an https address, so they aren't offered yet.
- Signed-in browsers: see each browser and phone signed in to Nasby (which browser, which
  address, when it was last used), sign one out, or sign out everywhere else.
- Activity log (Settings → Security): sign-ins and failed sign-ins, password and two-step changes,
  files opened or downloaded, moves and undos, bulk renames, duplicates set aside, filing-rule and
  settings changes, updates and backups. Filter by kind or search by file, address or browser. A
  note shows failed sign-ins from the last week. Kept for a year.
- Music: playlists (add any song with +, reorder, rename), a Recently added tab, Shuffle on albums,
  playlists and songs, and a shuffle switch in the player.
- Audiobooks, podcasts and other long audio (.m4b files, those tagged Audiobook or Podcast, and
  anything 20 minutes or longer) pick up where you stopped, and show in Continue listening.

## 0.5.0 - 2026-12-21

### New
- Previews for more files. PDFs are drawn with pdfium (Chrome's PDF engine), with poppler and
  Ghostscript as fallbacks, so PDFs that showed only a "PDF" badge get a picture of their first
  page. Text files and scripts (.txt, .md, .sh, .py, .json, .csv and more) show their first lines,
  and Word, Excel, PowerPoint and other documents show their own preview, or their text as a page.
  A file that can't be drawn isn't retried on every view, and `/api/thumb/<id>?why=1` says why.
- Music: a new Music page with albums (covers from the files' own artwork), artists and songs,
  sorted by the tags in the files, and a player that keeps playing while you move around Nasby
  (with next and previous, and your phone's lock-screen controls).
- Audio files get filing suggestions: tagged music goes to `Music/Artist/Album/01 Title.mp3`, and
  recordings with no tags (voice memos) to `Audio/Recordings/<year>`. Files already in the music
  folder, or in iTunes or Apple Music's library, are never moved, and every suggestion waits in
  Review. "Find where music belongs" on the Music page does it for audio already indexed. Turn
  either off, or change the folders, in Settings → Rules → Music & audio.

### Fixes
- Search didn't work when the AI wasn't set up; it now falls back to keyword search.

## 0.4.1 - 2026-12-21

### New
- Settings is grouped into six pages, as in the design: General (about you, your password, the AI),
  Appearance, Connections (Immich, inbox and email, alerts, calendars and apps, cloud drives),
  Rules (organizing, plus your filing rules), Updates, and Backups (Nasby's backups, test
  restores and drive health). Each page saves all its sections at once, and has links to jump to
  them; old links to a section still land on it. First-time setup still goes step by step.

## 0.4.0 - 2026-12-21

### New
- Home: what's waiting in Review, the next dates, storage, backups and drive health, your
  properties, and the files added most recently. Nasby opens on it.
- Properties: gather a rental's (or your home's) documents by the folders they're in and words they
  mention, like the street address. Its page sorts them into leases, rent, repairs, insurance, taxes,
  mortgage, utilities and HOA, adds up the amounts on them by year, lists its dates coming up, and
  exports a year's documents as a zip (a folder per kind, plus summary.csv) for an accountant.
- Coming up: "Add to my calendar" puts its dates in Apple Calendar, or anything that takes a
  calendar link. Google and Outlook.com need Nasby to be reachable from the internet.
- Ask works out "how much" questions itself: the total of the amounts on every matching document
  (by year when there's more than one), shown under the answer with each document it counted.
- Press Ctrl K (⌘ K on a Mac) anywhere to go to a page or setting, run an action (back up, check for
  updates, look for new files, switch light or dark) or open a file.
- Drive health: a new `health` service reads each drive's SMART data once an hour. Status lists
  each drive (temperature, age, wear, reallocated sectors) and Home and alerts warn when one needs
  attention or is failing. `DRIVE_HEALTH=off` in .env turns it off.
- Backups test themselves: every 30 days (`BACKUP_VERIFY_DAYS`), or from Status, the newest backup
  is restored into a scratch database and read back; a failure sends an alert.
- Rename many files at once: select them in Search or Browse, choose Rename, and build names like
  `{date} {from} {type}`, with a preview. Files keep their folder and extension, and History undoes
  the whole rename in one click.
- App libraries are left alone: Nasby no longer indexes inside Lightroom catalogs and their
  previews, Apple Photos, Final Cut and Capture One libraries, `.git` and `node_modules` folders or
  Time Machine backups, and never suggests moving a catalog file (`.lrcat`). Files an older version
  indexed in them, and their suggestions, are cleared when Nasby starts.
- Review shows why each suggestion was made: the rule it matched (with a link), or the AI's reason
  with the sender and document type it found, and how sure it is.
- Change a suggestion's folder and approve it, and Review offers to make a rule for files like it
  (from the same sender, or from the same folder unless that's a catch-all like Downloads). The rule
  also redirects the other matching suggestions waiting. Any row has a "Make a rule" button too.
- Review filters: confidence (including "under 70% sure"), type (documents, photos, videos), the
  folder a file is in now, and text in its name. Save a set of filters as a view, shown as a chip
  above Review; group actions only touch what the filters show.

## 0.3.1 - 2026-12-21

### New
- Coming up starts with a month calendar, shown even before any dates are found. Dates sit on
  their day (overdue ones struck through, ones within 30 days in amber); click one to open the file.
  Today, ‹ and › move between months.
- Settings has a side menu (the same sections, in the same order) with a title and a line about
  each page. Appearance shows a live preview of your mode and accent color.
- Settings → Updates: look for new versions once a day (the default), once a week, once a month,
  or never, instead of every 6 hours. The time is counted from the last check, so restarts don't
  check early. A saved "Yes" becomes once a day.

## 0.3.0 - 2026-12-21

### New
- A new look: quiet neutral surfaces, the page on a raised panel beside the sidebar, the Inter
  typeface (bundled, nothing loads from the internet), softer buttons, fields and focus rings, in
  light and dark. Everything is where it was.
- Settings has an Appearance page (also under the palette button): System, Light or Dark, and an
  accent color. Pick a preset or any color at all; Nasby keeps its brightness and strength in a
  range that reads well in both modes. A theme picked before 0.3.0 carries over as its color.

## 0.2.1 - 2026-12-21

### New
- Review History: undo many decisions at once. Tick rows (or Select all shown) and Undo selected,
  or Undo all for everything matching. A new box filters History by folder or file name, such as
  `Lightroom`. Approved files move back; any that can't be undone are skipped and counted.

## 0.2.0 - 2026-12-20

### New
- The sidebar ends with a storage card (space used on the NAS volume), whether Nasby is backed up,
  and its status and version, like Immich's.
- Review in groups: group what's waiting by where files would go, where they are now, or category,
  and approve or reject a whole group at once, optionally only the ones it's 70/80/90%+ sure about.
  The count is no longer capped at 200.
- Review has a History tab: every approval and rejection, each with Undo. Undoing an approval
  moves the file back; undoing a rejection puts the suggestion back in the queue.
- Photos and Videos: hover a photo to see when and where it was taken, who's in it, the camera
  and settings, its description and size. A slider sets the thumbnail size (kept per browser).
- Videos play muted while you hover them, in Photos/Videos and in search results.
- Live Photos everywhere: in search, on the map, and for iPhone exports on the NAS (a photo with a
  same-named .MOV next to it).
- Every common video format is a video now (.mpg, .flv, .vob, .ogv, .mxf, .insv, .lrv, camcorder
  .mod/.tod, .rmvb and more), with length, details and a thumbnail. Those files are read again once.
- Video thumbnails show a frame a tenth of the way in and skip black frames. When Immich has no
  thumbnail for a video, Nasby makes one from the original.
- Nightly backups of Nasby itself (its database and `.env`), keeping the newest 14, with Back up
  now on the Status page. Set `BACKUP_DIR` to put them on another disk. See Backups in the README.

### Fixes
- Photos and Videos: a page of photos that continued the same month went outside the grid and
  showed huge, uneven thumbnails. Exact copies of a photo (and repeats across pages) show once.
- "90%+ sure" filters kept suggestions that were exactly 90%.
- `install.sh` replaces the code instead of copying over it, so files removed from Nasby no longer
  linger. Settings, the database, cache, state and a `docker-compose.override.yml` are kept.
- Camera RAW files that failed to read are retried once after an update, not on every start.
- The release script makes a release branch for a pull request, with the commit message
  `vX.Y.Z: summary`.
- Tests use `httpx2`, which Starlette now asks for.
- Updating from Settings starts the new backup service too, and its folders are written as full
  paths so the updater finds them on the NAS.

### Security
- The setup page's Test buttons only send a saved key or password to the address it was saved
  for. Testing a new address needs its key typed in. Cloud metadata addresses (169.254.x.x) and
  addresses with a user name or password in them are refused, and redirects aren't followed.
- "Only from these senders" for email import matches the sender's address, not the display
  name, and only imports mail your provider verified (DMARC, or DKIM/SPF for that domain). A
  look-alike name or a forged From line no longer gets attachments in.
- Nasby won't start with the example database password from `.env.example`.

## 0.1.0 - 2026-12-20
First public release.
- Search every file on the NAS by name, contents (with OCR for scans) or meaning, forgiving of
  typos and including what's inside zip files. Filter, sort and save searches.
- Ask plain-English questions about your documents, answered with links to the sources.
- AI filing that waits for you: summaries, tags, categories, key details and suggested folders,
  using Ollama on your own hardware. Files only move when you approve, and every move can be undone.
- Coming up: renewals and due dates found in your documents, as a page, a calendar feed and a daily summary.
- Inbox folder, email import and searchable PDFs (the original is always kept).
- Photos and videos through Immich, with smart search, video playback, Live Photos (hover or press and hold to play), AI descriptions and a map.
- Reads documents, spreadsheets, email, camera RAW, 3D printing files, video and audio (with
  transcripts), calendars, contacts, design files, e-books, GPS tracks and bank exports.
- Analytics: space used, duplicates, old files, and backups it finds (Time Machine, File History,
  iPhone) with an overdue warning.
- Connections: phone notifications, Home Assistant sensors, cloud drives copied onto the NAS, speech-to-text.
- Updates from the web page, with rollback if a new version doesn't build.
- Security: a password is required from the first page of setup, sign-ins are kept on the server
  with a lockout after wrong guesses, and changes can only come from Nasby's own page. The update
  source can only be set in `.env`.
