<p align="center"><img src="app/nasby/static/brand/mark.svg" width="96" alt=""></p>

<h1 align="center">Nasby</h1>

<p align="center"><i>Everything on your NAS, in one place.</i></p>

**A private, self-hosted "home base" for everything on your NAS.** It indexes every file, reads
your documents and files them. It finds things by meaning, recognizes who and what is in your photos,
answers questions about your paperwork (with AI that runs on your own hardware), and tells you what's due, what's using your space and
whether your backups are running. It works on any NAS or Linux box that runs Docker.

Your files and what's in them stay on your network unless you connect something that sends them out, like a
cloud drive or an off-site backup. By itself, Nasby gets only a few things from the internet:
[what it asks for, and how to turn that off](#what-nasby-gets-from-the-internet).

- **Search everything**: one box over all your files, by name, contents (with OCR for scans) or meaning,
  forgiving of typos, and including what's inside zip files.
  Filter by type, date, size, folder, category and tag, and save searches.
- **Compressed files** (zip, rar, 7z, tar and more): in a file's details, **Look inside** lists what's in it,
  one file can be viewed or saved by itself, and **Unpack** puts everything, or what you tick, beside it.
  Ones with a password work too (it's asked for and not saved). The archive itself is never changed or removed.
- **Ask**: plain-English questions like "when does my car insurance renew?", answered from your
  documents with links to the sources (with the AI add-on).
- **Filing that waits for you**: summaries, tags, categories, key details (title, sender, amount,
  dates) and suggested folders, by rules on any NAS, and better with the AI add-on. Files only move
  when you approve, and every move can be undone.
- **Coming up**: renewals, due dates and warranties found in your documents, as a page,
  as a calendar feed for your phone, and in a daily summary.
- **Inbox, email and searchable PDFs**: drop scans in `Inbox` or pull attachments from email; scans
  become searchable PDFs, and the original is always kept.
- **One Photos page**: everything by month in one timeline, a date strip to jump through the years, filters for photos,
  videos and favorites, an archive for what you don't want to scroll past, and selecting with Trash and Undo.
  Favorites and the archive are each account's own. Put right the date and place of one photo or many, give them stars,
  and filter by stars, place, camera and lens; the files themselves aren't touched. Birthdays show how old someone was.
- **Photos and videos** through [Immich](https://immich.app): timeline, smart search, video playback, Live Photos that play when you hover or press and hold,
  AI descriptions, and a map of everything geotagged.
- **Understands lots of file types**: documents, spreadsheets, email, camera RAW from every major
  brand, Lightroom ratings and keywords, 3D printing (3MF, G-code, STL, STEP), video and audio
  (with transcripts), calendars, contacts, design files, e-books, GPS tracks, bank exports and
  mail archives.
- **Analytics**: what's using the space, duplicates, the recycle bin, old files, used space over
  time, and backups it finds on its own (Mac Time Machine, Windows File History, iPhone backups)
  with an overdue warning. It also shows what Nasby itself sends and receives, now and over a day to a
  year, by reason and at home or outside.
- **Connections**: Home Assistant sensors, Google Drive / Dropbox / OneDrive copied onto the NAS, and
  speech-to-text.
- **Notifications** (Settings → Notifications): alerts in your browser and on your iPhone or iPad, and to
  ntfy, Pushover, Telegram, a webhook or email.
- **Updates from the web page**, eight themes with light and dark modes, and it works on a phone.
- **Apps for iPhone, iPad and Mac** are in [`ios/`](ios/PLAN.md). For now you build them yourself with Xcode.

**Add-ons** add pages for particular jobs, only if you want them (**Manage add-ons** in the menu, or
during setup): Rentals, Taxes, Household, Vehicles, Subscriptions, Small business, Family & pets,
Recipes, Emergency binder, Travel, Resumes, Shipping, Remote access, Assistants and AI. See [Add-ons](#add-ons).

## What you need

| | |
|---|---|
| **Required** | A NAS or Linux machine with Docker and Docker Compose 2.3 or newer. Synology (DSM 7.2+), UGREEN, QNAP, Asustor, TerraMaster, Unraid, TrueNAS SCALE, OpenMediaVault and plain Linux all work, on Intel/AMD or ARM. 4 GB of RAM or more. |
| **Better with** | The [AI add-on](#recognizing-and-reading-with-and-without-ai): on the NAS itself with 8 GB of RAM or more, or with [Ollama](https://ollama.com) on another computer on your network (a Mac with Apple Silicon or a PC with a GPU is ideal). Everything but Ask, written summaries and reading hard scans works without it. |
| **Optional** | [Immich](https://immich.app) for photos and videos. A speech-to-text server ([speaches](https://github.com/speaches-ai/speaches), whisper.cpp's server or LocalAI) for transcripts. |

## Install

### Option 1: one command on the NAS (recommended)

Turn on SSH in your NAS's settings, connect (`ssh you@your-nas`) and run:

```bash
curl -fsSL https://raw.githubusercontent.com/willy9e/nasby/main/install.sh -o install.sh
sudo bash install.sh
```

It finds the right folders for your NAS, asks which folder to organize and which port to use,
creates a random database password, and starts everything. The first build takes 5 to 15 minutes.
Then open `http://your-nas:8484` (use the NAS's IP address or LAN name) and create your
password: Nasby always needs one, and nothing else opens until it's set. Then a short setup wizard
turns on what you want and connects Immich, email and the rest.

Run the same command again any time to repair or reinstall. Your settings, database and index are
kept.

### Option 2: paste a YAML file into your NAS's Docker app

For UGREEN's Docker app, Synology's Container Manager, Portainer and others that take a Docker Compose
file. No SSH and nothing to download first. It needs Docker Compose 2.3 or newer, as option 1 does.

1. In the Docker app, create a project (Portainer calls it a stack) named `nasby-install`.
2. Paste this in ([`nasby-install.yml`](nasby-install.yml)) and change the lines marked `<--`:

```yaml
# Installs Nasby from your NAS's Docker app: paste this in as a new project called nasby-install,
# change the lines marked "<--" and start it. It sets everything up in APPDATA/nasby, starts Nasby's
# own containers and then stops, which is normal: its log ends with the address to open.
# Start it again any time to repair Nasby or bring it up to date; your settings and index are kept.
name: nasby-install
services:
  install:
    image: docker:29-cli
    restart: "no"
    network_mode: host          # to see when Nasby answers, and at which address
    environment:
      NAS_ROOT: /volume1/your-folder      # <-- the folder to organize
      APPDATA: /volume1/docker            # <-- where your containers keep their data (it has to exist)
      NASBY_PORT: "8484"                  # <-- the port for the web page
      TZ: UTC                             # <-- your time zone, like America/New_York
      NONINTERACTIVE: "1"
    volumes:
      # <-- The volume both folders are on, the same on each side of the colon. If they're on
      #     different volumes, add a line for the other one.
      - /volume1:/volume1
      # Lets it build and start Nasby's containers
      - /var/run/docker.sock:/var/run/docker.sock
    command:
      - sh
      - -c
      - >-
        apk add --no-cache bash &&
        wget -qO /install.sh https://raw.githubusercontent.com/willy9e/nasby/main/install.sh &&
        bash /install.sh
```

3. Start it. The first time takes 5 to 15 minutes; the project's log shows how far it is and ends with
   the address to open, `http://your-nas:8484`.

`nasby-install` then stops, and Nasby runs in containers of its own, in a project called `nasby`. You
can delete `nasby-install`, or keep it and start it again to repair Nasby. Updates install from
Settings → Updates.

- **On a UGREEN**, a shared folder is `/volume1/<its name>`. Your personal folder is `/home/<you>`: to
  organize that one, also add `- /home:/home` under `volumes:`.
- **On other NASes**, `/volume1` and `/volume1/docker` are also right for Synology and Asustor. On QNAP use
  `/share` and `/share/Container`, on Unraid `/mnt/user` and `/mnt/user/appdata`, on TrueNAS SCALE
  `/mnt/<pool>` and `/mnt/<pool>/apps`.
- It's given Docker's socket, which is full control of Docker, because it builds and starts the other
  containers. Nasby's updater has it for the same reason.

### Option 3: by hand on any Linux machine

```bash
git clone https://github.com/willy9e/nasby.git /opt/nasby && cd /opt/nasby
cp .env.example .env && nano .env          # NAS_ROOT, APPDATA=/opt, DB_PASSWORD, VOLUME_ROOT, TZ
mkdir -p postgres cache state
sh scripts/upgrade-env.sh .                # sizes text extraction for this machine
docker compose up -d --build
```

To bring it up to date by hand, run `git pull`, then the last two lines again. Don't leave out
`upgrade-env.sh`: it writes into `.env` what a newer `docker-compose.yml` no longer takes for granted.

## Recognizing and reading, with and without AI

**Built in, on any NAS** (Settings → AI → Smart features; each is a one-time download):

- **Details by rules**: the kind of paper, who it's from, its date, amount and due date, for common
  bills, receipts, statements, policies and forms. Rules leave a detail empty when they aren't sure.
- **Search by meaning** (about 130 MB): finds "what I paid the roofer" when the file says "roofing", and
  suggests a folder for a new file from where files like it already are.
- **Photo search and tags** (about 150 MB): "dog on the beach", and tags like beach, dog, food or snow on
  the clear ones. Tags are for photos in your folders; about one photo in five gets any.
- **Faces**: photos grouped by person.
- **Place names** (about 14 MB): a photo that carries a position gets its town and country ("Lisbon,
  Portugal"), and searching for the town, region or country finds it. Looked up on the NAS, in
  [GeoNames](https://www.geonames.org)' list of towns; no position is sent anywhere.

**The AI add-on** (Add-ons → AI) writes a summary of each file, copes with odd layouts and messy scans,
files better, and answers questions in Ask. Two ways to run it, from its page:

- **On this NAS**: one click. Nasby starts Ollama in a container of its own and downloads a small model
  (`gemma4:e2b`), about 8 GB in all and 13 GB on disk. It uses about 5 GB of memory while it reads, so it
  needs a NAS with 8 GB or more (16 GB is comfortable), and takes roughly 15 to 30 seconds a file, in the
  background.
- **On another computer**, faster and with a bigger model: run [`scripts/setup-ollama.sh`](scripts/setup-ollama.sh)
  there (Mac or Linux). It installs Ollama on Linux, lets the NAS reach it, downloads the models, and
  prints the address to put on the AI page. On Windows, install Ollama, set the environment variable
  `OLLAMA_HOST=0.0.0.0`, and restart it. The default (`gemma4:26b`, about an 18 GB download) works best
  with 32 GB of memory. Ollama has no password, so keep it on your home network or a VPN like Tailscale.

How well each reads, on 14 made-up household papers with 54 details to find (sender, date, amount, due
date, kind and folder), on four processor cores without a graphics card:

| Model | Download | Details right | Time per file |
| --- | --- | --- | --- |
| gemma4:12b | 8.0 GB | 54 of 54 | 110 s |
| **gemma4:e2b** (the add-on's) | 4.6 GB | 50 of 54, the rest left blank | 13 s |
| qwen3.5:4b | 3.3 GB | 50 of 54; it got 2 wrong, on a pay stub | 41 s |
| qwen3.5:2b | 2.7 GB | 39 of 54 | 33 s |
| qwen3.5:0.8b | 1.2 GB | 37 of 54, with wrong amounts | 13 s |

It's a small test of clean, made-up papers (`tests/ai/run.py`): expect less on real ones. If your NAS has less memory or you
have a favorite, any vision-capable Ollama model can be typed in under Models.

## How it works

```
your folder ──scan──▶ worker (read-only) ──▶ Tika (text + OCR) ──▶ rules, or the AI (details, filing)
Inbox / email / cloud drives ──▶ intake (searchable PDFs, imports)            │
                                     ▼                                         ▼
                          Postgres + pgvector ◀────────── web (search, Ask, Review, Photos, Map, Analytics, Settings)
Immich ◀── photos, videos, map, smart search ── web          updater ── installs updates you approve
```

Six containers: `db` (Postgres with pgvector), `tika` (text and OCR), `worker` (scans and reads;
read-only access to your files), `intake` (inbox, email, searchable PDFs, cloud drives), `web`
(the web page), and `updater` (installs updates from Settings → Updates).

- **The first run is slow** on a big NAS: every file is read once, newest first. Progress is on
  the Status page. If the AI's computer is asleep, text is still read and the AI's part waits for it.
- **What moves your files:** you do, with suggestions you approve, renaming, moving and deleting in
  Browse, clean-ups, duplicates you set aside, and changes you confirm in Ask. By itself Nasby moves
  files only with inbox auto-filing and automations (both off until you set them up) and when it makes
  a scan searchable (the original goes to `_originals`). A file going to another drive is copied, read
  back and compared before the original is removed. Moves of files can be undone from History.
- **What gets deleted:** what you delete goes to the Trash (`_to_delete`) first. The Trash deletes for
  good what has been in it for 30 days (Settings → Drives & folders; 0 keeps everything), and it waits while the
  alarm about many files changing at once is on. The owner can also empty it by hand. Nothing in the
  Trash can be brought back once it's emptied, so keep a backup.
- **Photos** in your photo folders (Settings → Photos & media) are left to Immich and never sent to the AI.

## Updates

When a new version is pushed here, an **Update** button appears at the top of Nasby. Settings →
Updates shows what changed and installs it. If the new version fails to build, it rolls back. You
can also re-run `install.sh`. Versions are listed in [CHANGELOG.md](CHANGELOG.md). Nasby looks for a
new version once a day by default; Settings → Updates can make that once a week, once a month or
never. It only tells you; nothing installs until you click Update.

Running your own fork? Set `UPDATE_REPO=you/your-fork` (and `UPDATE_BRANCH` if it isn't `main`) in
`.env` and run `docker compose up -d`. The update source can only be set there, not in the web page,
so a signed-in session can't point the updater at someone else's code. The fork has to be public.

## Backups

Nasby backs up its own data every night: the database (tags, summaries, key details, filing
history, rules and settings) and its `.env`. Your files aren't copied; back them up the way you
already do. The newest 14 are kept in `backups` inside Nasby's folder. Status shows the last
one and has a **Back up now** button.

Put them on a different disk or share so a failed drive can't take them too: set
`BACKUP_DIR=/volume2/backups/nasby` in `.env` and run `install.sh` again. `BACKUP_HOUR` and
`BACKUP_KEEP` change when it runs and how many it keeps. The files hold your settings,
including saved keys, so they're readable only by root, or by the user you run Nasby as (`PUID`).

Every 30 days the newest backup is also restored into a scratch database and read back, so you
know it would work (`BACKUP_VERIFY_DAYS`, 0 to stop). Status shows when it last passed and has a
**Test a restore now** button; a failed check sends an alert.

### Putting a backup back

Settings → Backups → Move to a new NAS lists the backups on this NAS, each with **Put back**. What
Nasby has now is kept, so you can go back to it.

A backup doesn't bring back access that has ended since it was made. After a restore, and after going back, everyone signs in
again on every device, Shortcuts that send files from a phone and assistants have to be added again, and share and upload
links that were turned off stay off. Signing in with another service (Google, say) is off until you set it up again. If what was there can't be read, every share and upload link is turned off. Passwords,
accounts and what they may do are as they were on the backup's day, so look them over in Settings → Accounts.

If you can't get to that page, ask the backup service for it yourself, with the name the backup has in
`backups`, or in the folder that `BACKUP_DIR` in `.env` names (from Nasby's folder on the NAS):

```bash
cd /volume1/docker/nasby
sudo docker compose up -d backup
echo nasby-2026-12-20_0300.dump | sudo tee state/restore-request
```

It starts within seconds. `cat state/restore-status.json` shows how it's going: `swapped` or `done` means
it's in place, `failed` says why it isn't, and nothing was changed then. Sign in with the password from the
backup and say in Settings → Backups that your files are here, and Nasby scans again. With `undo` for a
name, it goes back to what was there before.

On a new NAS, before installing: create Nasby's folder (for example `/volume1/docker/nasby`), and
copy the backup's `.env` into it as `.env` (it has the database password and names the backup
expects). `BACKUP_DIR` in it names the backup folder of the old NAS: change it if that's to be
somewhere else here, and copy the `.dump` into that folder, which is where the backup service looks.
Then run `install.sh`, which keeps that `.env`, and put the backup back as above.

### Settings file

Settings → Backups → Settings file downloads your settings, filing rules, saved searches, Review
views, properties and playlists as one file, and loads one back in (for example into a fresh
install). Passwords and keys go in only if you choose, encrypted with a passphrase. Each backup also
keeps a copy without them, as `nasby-<date>.settings.json`.

### Off-site backup

Settings → Backups → Off-site copy also sends each nightly backup somewhere that isn't this NAS:
S3-compatible storage (Backblaze B2, Wasabi, Amazon S3, Cloudflare R2, MinIO) or another computer
or NAS over SFTP. It's encrypted with your passphrase before it leaves (rclone crypt), and only
Nasby's own backup files are ever deleted there, to keep the newest N.

To restore one on any computer, install [rclone](https://rclone.org/install/) and, with the same
details you entered:

```sh
export RCLONE_CONFIG_OFF_TYPE=s3 RCLONE_CONFIG_OFF_PROVIDER=Other \
  RCLONE_CONFIG_OFF_ENDPOINT=<endpoint> RCLONE_CONFIG_OFF_ACCESS_KEY_ID=<key id> RCLONE_CONFIG_OFF_SECRET_ACCESS_KEY=<secret>
export RCLONE_CONFIG_SAFE_TYPE=crypt RCLONE_CONFIG_SAFE_REMOTE=off:<bucket>/<folder> \
  RCLONE_CONFIG_SAFE_FILENAME_ENCRYPTION=off RCLONE_CONFIG_SAFE_DIRECTORY_NAME_ENCRYPTION=false \
  RCLONE_CONFIG_SAFE_PASSWORD=$(rclone obscure '<your passphrase>')
rclone ls safe:                          # the backups there
rclone copy safe: ./restore --include 'nasby-2026-12-21_0300.*'
```

Then restore the `.dump` and `.env` as described above. Without the passphrase they can't be read.

## Bit-rot check and earlier versions

Every 30 days each file is re-read, slowly (about 30 MB/s, in short turns), and compared with the
checksum Nasby took when it first read it. A file whose contents changed while its size and date
didn't was damaged on the disk, not edited; it shows on Status and Home and sends an alert
(Settings → Notifications, "Trouble with the disks"). So does a whole drive, as one problem,
when nothing on it can be read for a day though its folders still show. `INTEGRITY_DAYS` changes how
often files are re-read, 0 stops it.

Nasby also keeps a copy of each version of your PDFs and Office documents (`VERSIONS_KEEP`, 10
per file; files up to `VERSIONS_MAX_MB`, 25 MB) in `.nasby-versions` in your files folder, stored
once per content. Open or put back a version from a file's details; a damaged file can be put back
from one. Settings → Backups shows the space used; `VERSIONS=off` stops it. These copies are on the
same disk, so they aren't a backup.

## Your files off-site

Settings → Backups → **Your files off-site**: the folders you list are copied every night to the
same place and with the same passphrase as the off-site backups above, by rclone. File and folder
names are encrypted too. The latest copy is in `files/current/`; each night's changed and deleted
files go to `files/versions/<date>/` and are kept for `FILES_OFFSITE_DAYS` (30). What a NAS keeps
for itself inside a folder (Docker's storage, recycle bins, snapshots, thumbnail caches) isn't
copied, as it isn't indexed either. Links aren't followed: what one leads to is copied when it's in
a chosen folder itself, and the page names the links for which it isn't. After each copy a few files
are read back and compared. **Put a folder back** copies one, as it is now or as it was on a night,
into `_restored/` on the NAS without overwriting anything. Only the owner sees that folder (what's
for somebody else can be shared from there), and what was locked is locked there too. The copy of a
folder on a drive that isn't connected stays as it is, and so does that of a folder with nothing in
it, since an encrypted one that isn't unlocked looks just like that: it follows the folder again when
there's something in it. The copy of a drive you took off the list in Drives & folders stays too:
files that come into a folder of the same name later are added to it, and an older version never
takes the place of a newer one there. When a drive gets another place in
Drives & folders, the NAS has put another disk at its place, you've restored a backup of Nasby, or
there are copies already where yours are to go (from the NAS you had before, say), Nasby looks
whether what was copied is still there. If more than a few files aren't, or are only there as an
older version, nothing is cleared out of that copy, none of the nights since then goes, and what's
there now is added, until you press **The old files may go** on that page.

## Home folders

Each account gets a folder in `Users/` (`HOMES_FOLDER`), named after it. Other accounts can't see
inside it or change anything in it anywhere in Nasby: Browse, Search, Ask, Coming up, Review, History,
the Trash, Duplicates, Status and add-ons. Filing never moves a file out of one by itself, not even
because of a rule. The owner sees everything, as for every folder. Renaming an account renames its folder.
To give `Users` itself another name or place, rename or move it in Browse: what's in it stays private.

## Add-ons

Nasby's core is what everyone needs. Add-ons add pages for particular jobs; add them from
**Manage add-ons** in the menu (or during setup) and remove them the same way.

| Add-on | What it adds |
| --- | --- |
| Rentals | A page for each property (documents by year, units and leases, rent received by month, income and expenses by Schedule E line), and **Bank**: your bank's exports (OFX, QFX, QBO or CSV) read, each transaction tagged to a property and line and paired with its receipt. Leases ending show in Coming up. |
| Taxes | Each year's tax documents in one list and one zip for your accountant, with what came last year but not yet this year (and each rental's year, with Rentals). |
| AI | A written summary of each file, better details and filing, hard scans read, Immich photos described, and **Ask**. Runs on this NAS with one click, or with Ollama on another computer. See [Recognizing and reading](#recognizing-and-reading-with-and-without-ai). |
| Remote access | Nasby away from home without opening ports: Tailscale, Cloudflare Tunnel or Pangolin, set up from its page. See [Away from home](#away-from-home). |
| Assistants | Let Claude, Claude Code, Ollama or another AI app that speaks MCP search and read your files, and suggest where they belong. It can't move, change, delete or share anything: suggestions wait in Review. You pick the folders it sees, and see what it has read. Works at home and over Tailscale. |
| Household | **Inventory**: what you own, with receipts, photos and serial numbers, and a claim pack to download. **Upkeep**: the jobs that come round again (furnace filter, gutters, smoke alarms…), how often, when each was last done, who did it and what it cost. Warranties ending and upkeep due show in Coming up. |
| Vehicles | Each car's registration, insurance and inspection dates, a service log (fill it from receipts that mention the car), mileage, spending by year, and reminders by miles or months. |
| Subscriptions | Recurring charges found in receipts and bills (and bank exports, with Rentals): cost per month and year, next charge, price rises, what you mean to cancel, and free trials ending. |
| Small business | Clients and the invoices you send (paid, unpaid, overdue), business mileage, expenses from the folders or tag you choose sorted by Schedule C line, and a spreadsheet for the year. |
| Family & pets | Each person's IDs, medical, vaccine, school and insurance documents, and each pet's vaccines, vet visits, medicines, microchip and insurance, suggested from documents that mention them; IDs ending and vaccines due again in Coming up; a one-page summary to print. |
| Recipes | Recipes read from documents and photos (by their Ingredients and Directions headings), searchable by ingredient, with a week's meal plan and one shopping list. |
| Emergency binder | Who to call, where things are, which accounts exist and where their sign-ins are kept (it refuses passwords), insurance, medical and wishes, with the key documents (it suggests wills, policies, deeds and titles). Pulls in Family & pets and Household when you have them. Print it, or save it into an `Emergency binder` folder, with copies of its documents, to share with a share link. |
| Resumes | Every resume, CV and cover letter on the NAS by person, newest first with the current one marked; what changed between two versions; a check of a resume against a pasted job posting (which of its key terms it has and misses); and your applications (company, role, status, what you sent), with follow-ups and interviews in Coming up. |
| Shipping | Every package from the labels on the NAS: sent and received by year, a Track button that opens the carrier's own page with the number filled in, an address book made from the labels, and a spreadsheet. |
| Travel | Trips with their bookings, found among the confirmations, tickets and itineraries on the NAS, and a check that each traveler's passport is valid for 6 months after the trip (from Family & pets, or a passport document). Trips and passport problems show in Coming up. |

An add-on is downloaded from the same GitHub repository and version as Nasby itself (the
`UPDATE_REPO` in `.env`, at tag `v<version>`), and each file is checked against the SHA-256 in its
list before it's used. It updates when Nasby does. Removing one hides its pages and keeps what you
entered, unless you choose to delete that too; your files are never touched. A NAS that was set up
before add-ons existed gets the ones it already has data for (Rentals and Taxes if you have
properties, Household if you have items in its inventory, AI if you used Ollama) the first time it starts after updating.

Each lives in `addons/<id>`: its Python package (`addon_<id>`, with its routes, tables and the
hooks it uses, such as dates for Coming up), its browser code (`web/`, built to `web.js`, which
reaches the core's modules as `@core/...`), and `about.json`. After changing one, run
`cd app/web && node build.mjs` and `python3 scripts/build_addons.py`; CI checks both are current.

## Library

Movies, TV shows, books and audiobooks get their own page. Files count when they're in a folder named
`Movies` (or Films), `TV Shows` (TV, Shows, Series), `Books` (Comics) or `Audiobooks`; choose other
folders in Settings → Photos & media → Movies & books. `.epub`, `.cbz` and `.m4b` files count anywhere, PDFs only in
the book folders. Nothing is moved by itself.

Movies and shows in other folders are found by their names (`Heat (1995) [1080p]`, `Fargo S01E02`) and length. Review
suggests moving them to the `Movies` or `TV Shows` folder on the same drive, each folder whole, all with one press, and
History takes it back. Backups, photo folders and home videos are left alone.

- **Names** like `Movie (2010).mkv`, `Show/Season 1/Show S01E02.mkv` and `Author - Title/01.mp3` are
  understood. `.nfo` files and `poster.jpg` beside a video are used when they're there.
- **Playing**: MP4 (H.264) and WebM play as they are. An MKV with H.264 video only gets a new wrapper,
  which is easy on the NAS. Anything else (HEVC in some browsers, AVI, a smaller size) is converted
  while you watch, on the NAS's graphics chip if it has an Intel or AMD one that can (up to 4K), or else
  on the processor (up to 1080p, which needs a reasonably fast NAS). Status → Check everything says
  which one yours uses and how fast it is. If you run Nasby as another user (`PUID`), it also needs
  the chip's group in `.env` (`RENDER_GID`); `install.sh` fills that in.
- **Copies of DVDs**: a folder with `VIDEO_TS` in it is one movie, named after the folder, and its pieces play as one
  video. It's converted while you watch. The disc's menus and its own subtitles aren't shown.
- **Subtitles**: `.srt` and `.vtt` files beside the video, and text tracks inside it.
- **Finding a place**: pointing at the time bar or dragging it shows a row of small frames from around that place. Nasby
  makes them once per video and keeps them in its cache, about 1 MB for a two-hour film.
- **While you browse**: the player shrinks into a bar at the bottom and keeps playing; one tap brings it back.
- **Books**: EPUB, CBZ and PDF open in the reader. MOBI, AZW3 and CBR can only be downloaded. Books with
  copy protection can't be opened.
- **Posters**: with a free key from [themoviedb.org](https://www.themoviedb.org/settings/api), movies and
  shows get posters and descriptions; only the title and year are sent. They're asked for again after five
  months, as TMDB lets nobody keep them for longer than six. This product uses TMDB and the TMDB APIs but is
  not endorsed, certified, or otherwise approved by TMDB.

## PDF forms

Open a PDF that has boxes to fill in and press **Fill in form**. Answers go into the form's real fields,
so other programs see them too; "Lock the answers" turns them into plain print instead. Save your name,
address, phone and email once (Options on that page) and "Use my details" fills them in. They're kept
on the NAS, for your account. Forms of the older XFA kind only work in Adobe Reader, and forms that add
up totals by themselves don't here. For a PDF without boxes, use Edit pages → tap a page → Type.

## Staying current

- **Nasby**: Settings → Updates tells you about new versions; nothing installs until you click.
- **The programs inside it** (ffmpeg, LibreOffice, Ghostscript…): fetched again about once a month at
  4 in the morning (`TZ`), and tried before Nasby switches to them. Turn it off, or do it now, in
  Settings → Updates. Its log is `state/system-refresh.log`. The database isn't touched.
- **Tika** (reads documents): its settings are in `tika/tika-config.json` and its copies for one, three and
  four files at a time (`tika-config-N.json`; keep them the same otherwise). Raise `TIKA_CONFIG` in
  `docker-compose.yml` along with a change there, so every NAS starts Tika again to read them.
- **What it's built from** (Python packages, Tika, base images): fixed versions, raised through pull
  requests from Dependabot (`.github/dependabot.yml`) that CI tests, and shipped in Nasby's releases.

## Looking after itself

- **Logs can't fill the disk**: each container keeps at most 30 MB of its own log.
- **What hangs is restarted**: the pages, the worker, the inbox and text extraction (Tika) each have a health
  check; the updater restarts one that stops answering (at most once in half an hour), and System check
  shows what was restarted this week.
- **Failed files are tried again** by themselves after an hour, six hours and a day and a half. A file
  that stops the worker twice is given up on, with the reason, so it can't do so after every restart.
- **Each part has a memory ceiling**, so one huge file fails by itself instead of taking the NAS down.
- **Text extraction rests** when there's nothing to read, and starts again when a file needs it; the
  models for photo search, faces and search by meaning leave memory after ten idle minutes.
- **Quiet when idle**: after a few passes with nothing to do, the background loops look for work every
  two minutes instead of every twenty seconds, and at once when you change something.

## If something doesn't work

Status → **Check everything** tries each part of Nasby and says what to do about what fails.

## Moving to a new NAS

1. On the old NAS: Settings → Backups → Move to a new NAS → Download the backup.
2. Copy your files to the new NAS, in the same folders, with whatever tool you like.
3. Install Nasby on the new NAS. On the first setup page, open "Moving from another NAS?" and choose
   the file. Sign in with your old password.
4. Nasby shows how many of your files it finds, folder by folder; if a folder has another name now, say
   which. It doesn't scan, or touch the off-site copy, until you say the files are there.

Settings in `.env` (folders, ports, extra drives) belong to each NAS and don't come along.

## Making it yours

Each account has its own interface options; the owner can set another account's too (Settings →
Accounts → Menu & options) and lock menu items off, or the sensitive-photo setting, for it.

- **Settings → Personalize → Menu**: show, hide and reorder the menu (drag, or the arrows); put it under headings
  (Files, Media, Add-ons) that fold away; let related pages share one menu item,
  as tabs (Photos + Map, Duplicates + Similar photos + Clean up + Trash + Recycle bin,
  History + What changed, Status + Tasks + Apps + Analytics, Review + Rules + Automations); choose the phone's four tabs, the start page, which
  counts show, where saved searches go, the storage card, and an icons-only sidebar.
- **Settings → Personalize → Pages**, and each page's **Options** button: Home's cards, Search's sort, layout,
  results per page, suggestions while typing and kinds to leave out, Ask's scope and answer length,
  Browse's start folder and what a click does, Scan's folder, name and look, Photos'
  source, screenshots and sensitive photos, the map's style, Music's tab, Coming up's range, view
  and reminder times, Review's grouping and batch size, which copy Duplicates keeps, History's
  range, Status' and Analytics' cards, and Apps' pins.
- **Settings → Personalize → Everywhere**: spacing, text size, date and time style, the week's first
  day, currency, when to ask “are you sure?”, animations, message length and keyboard shortcuts.

**Search suggestions**: as you type in the search bar, the best few files show (fewer when only a
few match well), with matching folders, categories and senders; Enter searches everything.

**Sensitive photos**: the vision model looks at each photo once (and a frame of each video, and
Immich's previews) for nudity or sexual content. Each account shows them, blurs them until tapped,
or hides them everywhere; hidden ones aren't named in the lists of what went on either (activity,
History, Trash, shared links), and are also refused by the API (thumbnails and files), so a lock on a
child's account holds. Mark any photo yourself from its details; that always wins. It's a
filter, not a guarantee. `SENSITIVE_CHECK=false` (Settings → AI → Smart features) turns it off. It needs the AI add-on.

**Pictures and thumbnails**: AVIF, JPEG XL, JFIF, JPEG 2000, APNG, QOI, TGA and ICO are pictures
like any other. Word, Excel, PowerPoint and OpenDocument files show their first page (their own
preview if they carry one, else drawn by LibreOffice inside the Nasby image); fonts show a type
sample, comic books (.cbz) their cover, and EPS files their drawing.

## Drives & folders

Settings → **Drives & folders** (also a step in the setup wizard) lists every volume on the NAS
with its size, how full it is and which drives it's on. The main folder (`NAS_ROOT` in `.env`) is
always indexed; tick any other volume, such as a second pool or a USB drive, to index it too. It
then appears in Browse as a folder of its own at the top, and moves between it and the rest work
like any other. Applying that restarts Nasby's containers once: the updater writes
`state/drives.compose.yml`, which `COMPOSE_FILE` in `.env` adds to every `docker compose` in
Nasby's folder. A drive that's unplugged, or has another disk in its place, keeps its files in the
index until it's back. Meanwhile nothing is moved onto it, and what's sent to a folder on it isn't
taken. The same goes for the main folder when it's empty after a restart, as an encrypted one is
until it's unlocked.

Inside a volume, the folders a NAS keeps for itself (`@docker`, `@appstore`, `#recycle`, `@eaDir`, snapshots…)
are never indexed.

The NAS's own system volumes (its boot and firmware partitions, read-only images, the system pool) are
kept out of the list, under **Advanced**: indexing one fills search with system files, and changing them
can stop the NAS from starting. When the main folder is inside a volume you add (on a UGREEN, `/home` is
part of a volume), that part is left out so nothing is indexed twice. For the same reason a volume that's
inside another one can't be added beside it: its files are in there already. If a volume is missing or looks
wrong on your NAS, **Copy details** gives the text to put in an issue (mount points, device names and
sizes; no file names): each such report becomes a test in `tests/nas`.

The same page takes **folders to leave out**, from the top of the main folder or a drive
(`Downloads`, `Backups/Old laptop`). Their files drop out of search and Browse at the next scan;
nothing on disk changes, but the tags, details and reminders you gave them, their places in albums and
their earlier versions are gone for good then. (To skip names wherever they are, like `node_modules`,
use Scanning, further down the page.)

### RAID and storage pools

Nasby doesn't create or change RAID: your NAS's own storage manager does. It reads the layout the
NAS's kernel keeps (mdadm's `/proc/mdstat`, btrfs in `/sys/fs/btrfs`, ZFS pool states, LVM) every
few minutes, and shows each pool on Status and in Drives & folders: its RAID level, its drives,
and whether it's healthy, checking, degraded or rebuilding (with progress and time left). A pool
that degrades, rebuilds or stops sends an alert (Settings → Notifications).

## Drive health

The `health` service reads each drive's SMART data once an hour with `smartctl` and shows it in
Status and on Home: model, temperature, age, wear and any reallocated or pending sectors. A drive
that needs attention or is failing sends an alert (Settings → Notifications). A drive that's asleep
isn't woken for that: its last report is shown, with the date it was read. It runs privileged so
`smartctl` can reach the disks, and has no network. Most USB drives don't share SMART data and show
as "no health data". To turn it off, set `DRIVE_HEALTH=off` in `.env`. The same service notes how
the storage is laid out (for Drives & folders); for that it shares the NAS's process list
(`pid: host`), only to read what's mounted where.

## Import from Google or iCloud

**Browse → Import** (or the command palette) opens the Import page, for the owner and Admins, with
two choices: Immich and Google or iCloud. The second unpacks a Google Takeout or an iCloud export that's on
the NAS: the `.zip` or `.tgz` files, or a folder you unpacked them into. Photos and videos go to
`Photos/Imported/Google` or `Photos/Imported/iCloud`, in a folder per year and month, dated when
they were taken (from Google's `.json` beside each photo or iCloud's `Photo Details.csv`, then the
photo or video itself). Google Drive and iCloud Drive keep their folders under `Imports/`, and other
Google products go to `Imports/Google <product>`. Anything already on the NAS is skipped, so a
second export or an album that repeats a photo adds nothing twice. The exports themselves stay
where they are.

## Import from Immich

**Import → Immich** (also a button under Settings → Photos & media → Immich) brings a person's library over
from Immich. Give it Immich's address and an API key of that person's (for their own photos the owner can
use the one in Settings), and Nasby first counts: what's there,
how much of it is on the NAS already, what won't come and why, and whether there's room. The import then copies each original to
`Photos/Imported/Immich` (for another account, in its own folder), checked against Immich's checksum,
a Live Photo with its moving half and an edit made in Immich beside its photo. Favorites, the
archive, albums, dates, places, stars, tags, descriptions and the names of people come along. You can
stop it and go on later (after a restart it goes on by itself), and run it again for what's new: what you deleted or changed in Nasby since
stays so. Photos that lie in Immich's own storage are copied out of it, as they go when Immich does.
Where Nasby can't tell whether a folder is yours or that storage under another name, the count says so, and
its photos are copied unless you say that the folder is yours.
Immich is only read: nothing there is changed or deleted.

The key needs these permissions: `user.read`, `asset.read` and `asset.download`, and for the rest
`album.read`, `person.read`, `face.read` and `tag.read`. Nasby keeps it only until everything has come.
Photos in Immich's locked folder can't be seen with a key, and its trash, stacks, comments and shared
links don't come.

## Apps

**Apps** in the menu lists every Docker container on the NAS (Nasby's own, Immich, Tailscale,
Home Assistant…): running or stopped, healthy or not, how long it's been up and how often it
restarted, its CPU and memory, its ports, and whether a newer image is published for its tag
(checked once a day). You can restart one or read its recent log. The updater, which already has
Docker's socket, reads all this; the web container still has none.

## Security

- Nasby can open any file in the folder you give it, so it always needs a password (at least 12
  characters, not a common one). The first person to open a new install creates it, so open it
  yourself right after installing. Keep the port on your home network; to open Nasby from
  elsewhere, use [Remote access](#away-from-home). Don't forward it to the internet.
- Forgot the password? Set up Settings → Accounts → Password reset by email beforehand, then use
  "Forgot password?" on the sign-in page. Or, in the Nasby folder on the NAS, run
  `docker compose exec web python -m nasby.reset_password`.
  To send the codes from your own domain through Cloudflare, see
  [Email from your own domain](#email-from-your-own-domain).
- Sign-ins last 30 days. Signing out, or changing the password (which needs the current one),
  ends them on the server. After 5 wrong passwords, that address waits 15 minutes.
- Two-step sign-in (Settings → Accounts) adds a code from an authenticator app, with recovery
  codes for a lost phone. The same page lists the signed-in browsers and an activity log of
  sign-ins, opened files, moves and setting changes. Passkeys need an https address (Remote
  access gives Nasby one), so they aren't offered while Nasby is reached over plain http.
- Changes can only come from Nasby's own page: requests from other websites are refused.
- The calendar feed and Home Assistant links contain a private token, because those apps can't sign
  in. Anyone with the link can read what they show. Make a new link in Settings → Connections if
  one leaks.
- Passwords, API keys and tokens are stored in Nasby's database and never shown again in the
  page. Bank exports keep only the last 4 digits of account numbers.

### What Nasby gets from the internet

Nasby runs no server that your files or details pass through, and nobody is told how you use it. These are the times it, or your browser, asks
others for something without you having connected them. Like every website, they see your internet address.

| What | Who is asked | When | To stop it |
|---|---|---|---|
| Is there a new Nasby? | GitHub | Once a day | Settings → Updates: weekly, monthly or never |
| Fresh copies of the programs inside Nasby | Docker Hub, Debian and the makers of its parts | About once a month | Settings → Updates |
| Are there newer versions of the apps on this NAS? (Status → Apps) | Where each app came from, such as Docker Hub | Once a day | There's no switch for this yet |
| The map | OpenStreetMap, by your browser. It sees which part of the world you look at and Nasby's address, such as `http://nas.local:8484`; no photos, names or pages. In the iPhone app it's Apple's map | When you open Map, or change a photo's place | Don't open it |
| The list of add-ons | GitHub | When you open Add-ons | Don't open it |
| Models for photo search, search by meaning and the AI | Hugging Face and Ollama | When you turn one on | |
| Place names for photos (about 14 MB of towns, regions and countries). No position is sent: they're looked up on the NAS | GeoNames | Once, when you turn Place names on | Settings → AI → Smart features: leave it off, or turn it off |
| Notifications in a browser you turned them on in | The browser's push service: Google, Mozilla, Apple or Microsoft. It learns that browser's push address, and the time and size of each message. The message itself is encrypted for the browser | When Nasby has an alert for you | Remove the browser with × under Settings → Notifications → Your devices |
| Notifications on an iPhone or iPad you turned them on in | push.nasby.app, our relay, which passes them to Apple. It sees the phone's device token and the encrypted message, and writes nothing down (to stop floods it counts, in memory and briefly, the addresses and tokens it has just seen); Apple sees the token too. The message is encrypted for the app | When Nasby has an alert for you | Remove the phone with × under Settings → Notifications → Your devices |

App notifications go through the relay named in Settings → Notifications, **Relay for the iPhone and iPad app** (only the owner sees it). Leave it empty and the app gets none, and nothing goes there. Until it has been saved there, it is `PUSH_RELAY` from `.env`, or `https://push.nasby.app` when that line is blank or missing.

Everything else is asked only once you've connected it: posters, alerts, email, cloud drives, off-site backup, remote
access and assistants. Their own terms and privacy policies apply, on your own account with them.

Nasby's own [privacy policy](https://nasby.app/privacy) says it all in one place. It's in Nasby too, at the end of Settings.

### Email from your own domain

Nasby can send its emails (password reset codes, alerts and the weekly email) from your own
domain, through Cloudflare.

1. At Cloudflare, open Compute → Email Service → Email Sending, press Onboard Domain, choose your
   domain (for example example.com) and press Done. Cloudflare adds the DNS records itself. This is
   not Email Routing, which is for receiving email. If your domain already gets email somewhere
   else, don't activate that.
2. Under Email Service → Email Routing → Destination Addresses, add the address your emails go to
   (for example you@example.com), and press the link in the email Cloudflare sends you. You only
   need the address there, no routing rules. On Cloudflare's free plan, Nasby can only send to
   addresses confirmed there.
3. On Cloudflare's page "Connect to Email Service", open the REST API tab, press Create Email
   Sending token and copy the token: Cloudflare shows it only once. No such button? Make a custom
   token with the permission Email Sending: Edit under Account API Tokens. Anyone who has the token
   can send email from your domain, so keep it to yourself.
4. In Nasby, open Settings → Accounts → Password reset by email, set "Send with" to "Cloudflare,
   from your own domain", paste the token, type the address to send from (for example
   nasby@example.com) and save.
5. Under Settings → Notifications, enter your address under "Also send the same alerts to",
   save, and press "Send a test".

For the iPhone app, type these by hand: server smtp.mx.cloudflare.net, port 465, user name
api_token, the token as the password, and "Send as" filled in with your address at your domain.

## Away from home

Add **Remote access** on the Add-ons page and pick a way in. Each runs in a small container of its own,
there only while it's turned on, and nothing is opened on your router.

| | Who can open Nasby | Good for | Keep in mind |
|---|---|---|---|
| **Tailscale** (recommended) | Only your own devices, with the Tailscale app | You and your family | Its free plan is for personal use |
| **Cloudflare Tunnel** | Anyone can open shared links | Share links for everyone, on a domain you have at Cloudflare | No uploads over 100 MB on its Free and Pro plans, limits on streaming video, and Cloudflare can see what passes through |
| **Pangolin** | Anyone can open shared links | The same, through a server you rent or their cloud | |

- **Tailscale**: press Connect, sign in to Tailscale once, and Nasby gets an address like
  `https://nasby.tail1234.ts.net`. That's a real https address, so passkeys (Face ID, Touch ID, Windows
  Hello), offline files and adding Nasby to a phone's home screen work there. If your network doesn't have
  HTTPS certificates on yet, the page gives you the link to turn them on. Tailscale signs machines out
  every few months unless you choose "Disable key expiry" for Nasby there; Coming up reminds you.
  A Headscale server of your own works too (without https).
- The **public** ones need two-step sign-in on first. Point the tunnel at `http://web:8090`: that opens shared links and
  upload pages, and nothing else. Leave Cloudflare Access and Pangolin's own sign-in off for that address, or the people
  you send links to can't open them. `http://web:8080` opens all of Nasby: there, do let one of those two ask who's there first.
- Shared links use the public address by themselves when one is on. Alerts and phones keep theirs; "Use it in alerts and
  links" on Tailscale's card changes that one. Nasby tests the public address when it's set up, once a day and when you
  press "Test it", and says what's in the way.

**Doing it yourself.** With Tailscale already on the NAS, `tailscale serve --bg http://127.0.0.1:8484` gives
Nasby an https address too. Behind that or any reverse proxy of your own, set `NASBY_TRUSTED_PROXIES` in
`.env` to the address the proxy has for Nasby (for example `172.18.0.1`, or a network like
`172.18.0.0/16`). Nasby then tells visitors apart by what the proxy says in `X-Forwarded-For`; without it,
five wrong passwords from anyone lock out everyone who comes in that way.

## More people and sharing

- **Your account**: the first page of a new Nasby asks for your name, the name you sign in with, a password and,
  if you like, an email address. A Nasby from before that asks once after you sign in; your password alone, or
  the name `owner`, keeps working. All of it is in Settings → Accounts, with two-step sign-in, passkeys and the
  places you're signed in.
- **Accounts for others** (Settings → Accounts): give family or a friend their own sign-in and a role.

  | Role | What they can do to begin with |
  | --- | --- |
  | Viewer | Open and search files, and use Ask |
  | Contributor | Also add files |
  | Editor | Also organize, edit, delete and share files, and open add-on pages |
  | Admin | Run Nasby with you. Only the owner can give this role |

  Under the role is a switch for each of those things, so a role is where you start and not all there is. Anyone but
  an Admin can be kept to some folders: nothing outside them shows, in search either. Everyone has a private folder
  where they can always add, change and delete. An account can have a last day, and be turned off for a while.
- **What stays the owner's**: an Admin sees every file outside locked folders, private folders included, and can
  change settings and accounts. They can't change the owner's account or another Admin's, open locked folders or see
  that there are any, download or restore a backup, or move Nasby. The server checks every
  address against a list of who may use it, so anything new is closed until it's on that list.
- **Share links**: from a file's details (Share a link…) or a folder in Browse. Anyone with the link can
  see that file or folder (nothing beside it) until it ends (1 day to a year) or you turn it off. The Share box says
  before the link is made who can open it: anyone with the link, or only people on your Tailscale or home network.
  "View only" hides the download button, though people can still save what they can see.
  Each link says how often it was opened and downloaded from and by how many visitors, and opens to show the last
  14 days, where the visitors were, where they came from and what they opened it on. The country comes from a list
  inside Nasby; Settings → Sharing can have the city looked up at ipwho.is instead, which is told each visitor's
  internet address and warns you of that first. These numbers keep the front part of an address only, and what's
  known of each visit goes after 90 days (your choice); the totals stay. The Activity log notes the whole address
  when a file is opened through a link, as it does for sign-ins. Behind a reverse proxy of your own, name it in
  `NASBY_TRUSTED_PROXIES` (`.env`): without that Nasby sees the proxy's address, and says a visitor's place isn't known.
- **Sign-in alerts**: the owner is told when someone signs in from a browser Nasby hasn't seen, or after
  several wrong passwords. Every other account is told the same about its own sign-ins and passwords.

## Signing in with another service

Besides the password and passkeys, people can sign in with Google, or with a service of your own that speaks OpenID Connect (Authentik, Authelia, Pocket ID). It's a second way in. Nobody gets an account through it. Each person who has an account connects their own under **Your account**, after typing their Nasby password. Only the owner sets it up, under Settings → Accounts → **Signing in with another service** → **Set up**.

Open Nasby at the address you'll use, for example `https://nas.example.com`. Out on the internet, Nasby and the service must both use https. At home, plain http works only for addresses on your home network. Google always needs https with a domain name.

The box shows the **return address** that the service must send people back to, for example `https://nas.example.com/api/signin/back`. Press **Copy** and use it exactly as shown.

### Google

1. In the Google Cloud console, create a project for Nasby, or pick one.
2. Open **Google Auth Platform**. Fill in **Branding**, then set the **Audience** to **External**.
3. Open **Clients**, press **CREATE CLIENT** and choose **Web application**.
4. Under **Authorized redirect URIs**, add the return address from Nasby.
5. Press **CREATE**. Copy the **Client ID** and the **Client secret**.
6. In Nasby, choose **Google**, paste both, and press **Test it**. Sign in with your Google account. When the box says it works, press **Turn on**.

**Publishing Status** on the **Audience** page can stay on **Testing**. Nasby only asks Google who somebody is, and for that Google needs no list of test users.

### Authentik

1. In Authentik's admin page, go to **Applications**, then **Applications**, and create one together with a new provider. Give it a short slug such as `nasby`, and choose **OAuth2/OIDC** as the provider type.
2. Keep the client type that uses a client secret (confidential). Copy the **Client ID** and **Client secret** shown on the provider.
3. Under **Signing Key**, choose a certificate-key pair. Without one, Authentik signs with the client secret, and Nasby refuses that. With one, the answers are signed with a key Nasby can check.
4. Under **Redirect URIs**, enter the return address from Nasby exactly. Don't use a pattern.
5. Under **Advanced protocol settings**, leave **Issuer mode** on the default, which gives each application its own issuer.
6. In Nasby, choose **Another one**. Type **Authentik** as the name on the button. Under **Its address**, type the issuer, which looks like `https://auth.example.com/application/o/nasby/`. Paste the Client ID and Client secret, press **Test it**, sign in, then press **Turn on**.

### Authelia, Pocket ID, or any other

The service must offer four things. A discovery page at `/.well-known/openid-configuration` under its address. The authorization code flow with PKCE (Nasby sends an S256 challenge). Answers signed with RS256 or ES256, never with the client secret. And an issuer name that is the same as the address you type under **Its address**, with or without the last slash. Nasby asks for the scopes `openid` and `email`. In the service, register the return address as the redirect URI, then in Nasby choose **Another one**, give the button a name, and paste its address, Client ID and Client secret. Press **Test it**, then **Turn on**.

### What ends the connection

- **Disconnect**, under Your account, ends that person's connection and signs out whoever came in by it.
- **Turn off**, under Settings → Accounts, removes the button. Everybody's connection ends. Passwords and passkeys keep working.
- Setting up another service, or changing to one, ends the connections too. A new name or secret for the same service keeps them.
- A new or reset password ends that person's connection.
- After a restore from a backup, nobody is connected and the service is gone. Set it up again.

Two-step sign-in is still asked for when it's on (see [Security](#security)).

### In the apps

In the iPhone, iPad and Mac app, the button reads "Sign in with" and then the service's name, on the sign-in page. After the service has said yes, Nasby asks on its own page whether the app on that device may sign in as you. Only a yes lets the app in.

## Configuration

Almost everything is in Settings. The `.env` file (see [.env.example](.env.example)) holds the
paths, port, database password and time zone. Useful extras: `EXCLUDE_PATTERNS` (names to skip
anywhere), `EXTRACT_WORKERS` (files read at once, if you'd rather not leave that to Nasby), and `MAX_EXTRACT_MB` (skip reading files
larger than this). Nasby sizes itself to your NAS: how much of the
processor background work may use (Tasks), how many files it reads at once (Settings) and how much memory each part may take go by its
processor and memory, unless you choose. `WEB_MEMORY`, `WORKER_MEMORY` and `INTAKE_MEMORY` set the most memory each
part may take, and `READER_RESTS=false` keeps text extraction (Tika) running all the time. Text extraction
and the database get a ceiling worked out for your NAS (`READER_MEMORY` and `DB_MEMORY_MAX` set your own; `DB_MEMORY` sets what the database keeps in memory all the time, which otherwise goes by the size of your library), and
it reads one to four files at once by the NAS's processor and memory (`READER_CLIENTS`).

## Development

```bash
pip install -r app/requirements.txt pytest httpx2 reportlab
# needs Postgres with pgvector, plus poppler, tesseract, ghostscript, ffmpeg, librsvg, 7zip
NASBY_TESTS=1 DATABASE_URL=postgresql://nasby:nasby@localhost:5432/nasby pytest -q tests   # wipes that database
```

The tests use fake Tika, Ollama, Immich, GitHub, IMAP and speech-to-text servers, so they run
offline. CI runs them on every push. The app is FastAPI + psycopg on the back end, and strict
TypeScript on the front end.

### The web code

The browser code is in `app/web/src`, one module per page, written in TypeScript with strict
checks (no `any`). esbuild bundles it into `app/nasby/static/app.js`, `login.js` and `theme.js`.
Those files aren't in git: the Docker image builds them, so the NAS needs nothing extra.
To work on it (Node 20 or newer):

```bash
cd app/web
npm ci
npm run check   # type check
npm run build   # or: npm run watch, to rebuild on save
```

What the server sends back is declared once, in `app/nasby/schemas.py`. The browser's types
are made from it (`app/web/src/api-types.ts`), and while the tests run every reply is checked
against it: a missing, extra or wrongly typed field fails the test that got it. After changing a
reply, update `schemas.py` and run `python app/web/tools/gen_api_types.py`. Nothing is checked on
the NAS itself.

The Python is type checked too (`cd app && mypy`, also in CI). The API's routes are in
`app/nasby/routes`, one file per feature.

`app/web/src/settings-types.ts` lists every setting and its type. It's made from the server's
settings table: after adding a setting in `app/nasby/config.py`, run
`python app/web/tools/gen_settings.py`. A test fails if you forget.

The map uses [Leaflet](https://leafletjs.com) (BSD-2) and Leaflet.markercluster (MIT), and the video
player [hls.js](https://github.com/video-dev/hls.js) (Apache-2.0), bundled in `app/nasby/static/vendor`.
Photo search uses OpenAI's CLIP (MIT), downloaded when you turn it on; its word list is bundled. Search by meaning uses nomic-embed-text v1.5 (Apache-2.0), also downloaded when you turn it on. Map tiles © OpenStreetMap contributors. Place names are from
[GeoNames](https://www.geonames.org) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), downloaded when you turn them on. The
[Inter](https://rsms.me/inter/) typeface (SIL Open Font License 1.1) is bundled in `app/nasby/static/fonts`.

## License

[MIT](LICENSE). Bundled Leaflet (BSD-2-Clause), Leaflet.markercluster (MIT), hls.js (Apache-2.0), CLIP's word list (MIT) and Inter (OFL-1.1) keep their own licenses.
