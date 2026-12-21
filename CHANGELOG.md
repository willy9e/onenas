# Changelog

All notable changes. Versions follow [semver](https://semver.org): MAJOR for breaking changes
to setup or data, MINOR for new features, PATCH for fixes.

## Unreleased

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
  with a lockout after wrong guesses, and changes can only come from OneNAS's own page. The update
  source can only be set in `.env`.
- Everything is called OneNAS now: the code (`onenas`), the database and the `ONENAS_*` settings in
  `.env`. A test install from before this release is converted when `install.sh` runs, and keeps its data. Settings > Updates no longer shows
  the last update of the old version.
