# Accounts, server and web app: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to
> implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** an owner's account with a name, and accounts for others with a role, switches, folders and an end date, enforced by the server.
**Architecture:** the owner stays outside the `users` table and gets a profile beside their password. Accounts get new columns;
the old `role` and `disabled` are kept only as what an older OneNAS should see. One table in a new `rights.py` says which right
every address needs; what depends on the file is checked where the file is known.
**Tech stack:** Python, FastAPI, PostgreSQL (psycopg), pytest; TypeScript without a framework, esbuild.
**Spec:** [2026-12-25-accounts-design.md](../specs/2026-12-25-accounts-design.md). Branch `accounts-page`.
The iPhone app gets a plan of its own once the server's replies are settled.

## Global constraints

- Rights are `add`, `organize`, `delete`, `share`, `ask`, `addons`. Levels are `viewer` (ask), `contributor` (add, ask), `editor` and `admin` (all).
- `accounts.is_owner()` keeps meaning the owner alone. An Admin is let in place by place, never by widening it.
- An address nobody listed is refused to everyone but the owner.
- Older iPhone apps keep working: they send and read `role` (`viewer` or `editor`) and may send only a first password.
- No `any` or `@ts-ignore`. A changed add-on's built `web.js` is committed, with new hashes in `addons/index.json`.
- Tests use the database `onenas_accounts_test`; at most four test runs at once, and none of the other session's databases, ports or worktrees.
- Public repo: no personal details. Pushing, merging and releasing each need the owner's yes.

## Review focus

1. A viewer who makes a request by hand for a button they don't have: refused (Task 2, every address).
2. An Admin who changes the mail server, restores a backup or moves the off-site copy to get at the owner's password: refused (Task 4).
3. A NAS put back to 0.26.0 and updated again, with accounts changed in between: no rights gained, the owner's later changes win (Task 1).
4. Somebody signed in, with an open editor, a phone and links, when their end date passes: all stop, without a restart (Tasks 1, 3).
5. An owner who picks a sign-in name, forgets it, and types nothing or "owner": still gets in (Task 5).

## Task 0: the base

- [ ] Take in the repairs (`main` once 0.27.0's are there; see "Order" at the end), run the whole suite, and write down what fails before any change.

## Task 1: what an account is

**Files:** create `app/onenas/rights.py`; modify `schema.sql`, `accounts.py`, `auth.py`, `setup.py`, `passkeys.py`, `albums.py`, `shares.py`, `phone.py`; test `tests/test_accounts_rights.py`.
**Produces:**
- `users` columns `display TEXT DEFAULT ''`, `level TEXT` (NULL: made by an older OneNAS), `rights TEXT[] DEFAULT '{}'`, `ends_on DATE`, `turned_off BOOLEAN DEFAULT false`
- `rights.RIGHTS: tuple[str, ...]`, `rights.LEVELS: dict[str, frozenset[str]]`
- `rights.legacy(level, rights, folders, ends_on, turned_off) -> tuple[str, bool]`: the old `role` and `disabled`
- `accounts.live_sql(alias: str = "") -> str`: not turned off, and not past `ends_on` by the NAS's own date
- `accounts.reconcile(conn) -> None`: run at every start
- the signed-in account's dict gains `level` and `rights: frozenset[str]`; its `role` is `owner`, `admin`, `editor` or `viewer`

- [ ] Tests for `legacy`: all of Editor's rights, no folders → `("editor", False)`; admin → `("editor", False)`; editor without `delete` → `("viewer", True)`, as an old viewer opens add-on pages only if this one may; viewer with exactly `ask` and `addons` → `("viewer", False)`; viewer with folders and `ask` → `("viewer", False)`; any `ends_on` → disabled.
- [ ] Tests for `reconcile`: an old editor gets every right, an old viewer `ask` and `addons`, an old limited editor `viewer` with `ask`; run twice changes nothing; an account whose stored `role` or `disabled` no longer matches `legacy` was changed by an older version, and follows that when it takes rights away.
- [ ] Test: with `ends_on` yesterday, the password, a passkey, an open session, a phone key and a share link are refused; with today, they work.
- [ ] Implement; replace every `NOT disabled` and `["disabled"]` in the files above with `live_sql` or the same rule. Run, commit.

## Task 2: one table of what each address needs

**Files:** `rights.py`, `accounts.py`, `api.py`, `addons.py`; test `tests/test_accounts_rights.py`.
**Produces:** `rights.need_for(method: str, path: str) -> Need | None`, with `Need(kind, rights, limited)`; `kind` is `open`, `everyone`, `right`, `file`, `admin` or `owner`. `accounts.allowed(user, method, path)` keeps its signature and uses it.

- [ ] Test `test_every_address_is_listed`: every route of the app with all add-ons has exactly one entry. An unlisted one fails the test and is refused.
- [ ] Test over that whole list, for each level, for each right alone, and for a limited account: `allowed` gives the table's answer.
- [ ] Fill the table from today's lists: `READ` stays readable to unlimited accounts, except add-ons' paths, which need `addons`; `MINE` and own albums, options, password and passkeys are `everyone`; `POST /api/ask` needs `ask`; `EDIT` is split below. Limited accounts reach today's `LIMITED` lists, scanning, `/api/fs/*`, `/api/trash/restore`, `/api/items/*`, Ask, and links.

| Right | Addresses |
|---|---|
| `add` | `fs/folder`, `fs/upload`, `capture/*` |
| `organize` | `fs/rename`, `fs/move`, `items/*`, `rename/*`, `suggestions/*`, `moves/*/undo`, playlists, saved searches, Review views, reminders, people and faces, sensitive marks, `pdf/*`, earlier versions |
| `delete` | `fs/trash`, `trash/restore` |
| `organize` and `delete` | `duplicates/resolve`, `duplicates/folders/resolve`, `similar/keep` |
| `share` | `shares`, `upload-links` |

- [ ] Addresses that act on named files are kind `file`: let through to Task 3's check, because one's own private folder needs no switch. Run, commit.

## Task 3: rights that depend on the file

**Files:** `accounts.py`, `files.py`, `capture.py`, `versions.py`, `pdf_tools.py`, `pdf_forms.py`, `rename.py`, `ask_actions.py`, `albums.py`, `phone.py`, `routes/items.py`, `addons/docedit`; test `tests/test_accounts_files.py`.
**Produces:** `accounts.need(right: str, *paths: str) -> None` (403 with what's missing); `accounts.may(right: str, path: str, u=None) -> bool`.

`may`, in this order: the owner and Admins yes; outside `in_scope` no; in one's own private folder yes; in a folder shared from another's private folder no; otherwise whether the right is on.

- [ ] Test, for every `file` address: a viewer succeeds in `Users/Bob`, and is refused in `Shared`, in `Users/Ann`, and in `Users/Ann/Trip` shared with Bob, with the file on disk unchanged. An editor is refused in the last one too.
- [ ] Test: moving needs `organize` for both ends; Ask's changes need the right for what they do; a limited contributor uploads to their folder and nowhere else; what they delete, they can put back if they have `delete`.
- [ ] Test: passing a folder or album on needs `share`, except from one's own private folder; what was shared before stays.
- [ ] Test: an office file open for editing can't be saved after `organize` is taken away, the account ends, or it's deleted. The signed save link carries the account, and is checked again.
- [ ] Implement; a test fails if a `file` address answers without having called `need` or `may`. Run, commit.

## Task 4: Admins

**Files:** `accounts.py`, `rights.py`, `setup.py`, `locked.py`, `configbackup.py`, `offsite.py`, `twofa.py`, `prefs.py`, and the modules that call `is_owner()` for running OneNAS; test `tests/test_accounts_admin.py`.
**Produces:** `accounts.runs_it(u=None) -> bool` (owner or Admin); `setup.OWNER_KEYS: frozenset[str]`; `users` columns `totp_secret`, `totp_recovery TEXT[]`, `totp_last BIGINT`; `POST /api/me/2fa/start|confirm|recovery|disable`; `accounts.confirm_password(request, pw)`, which checks the signed-in person's own.

- [ ] Test, refused to an Admin: `/api/move/*`; exporting a settings file with passwords, and loading one; `/api/reset/*` set-up; `/api/security/*` and the owner's sessions and passkeys; `/api/locked*`; testing or changing `mail_*`, `smtp_*` and `offsite_*` settings; and making, changing, turning off or deleting an Admin, themselves included.
- [ ] Test: locked folders never show up for an Admin, in Settings or in any list; their names aren't in the settings reply or the activity log they read.
- [ ] Test, allowed: other settings, updates, running and checking backups, add-ons, other people's accounts, the activity log, and private folders.
- [ ] Test: with two-step on, an Admin's sign-in asks for a code; a code works once; a recovery code works once; the owner can turn it off for them; it's still asked for after they stop being an Admin.
- [ ] Go through every `is_owner()`: identity and the list above stay; the rest become `runs_it()`. Run, commit.

## Task 5: the owner's name, and the replies

**Files:** `accounts.py`, `setup.py`, `reset.py`, `albums.py`, `schemas.py`, `api-types.ts` (generated); test `tests/test_accounts_owner.py`, `tests/test_auth.py`.
**Produces:**
- `accounts.owner_profile(conn) -> dict` with `name`, `login`, `email`, kept in `state`
- `GET /api/me`, and `me` in `/api/config`: today's fields, plus `login`, `email`, `level`, `rights`, `admin`, `needs_profile`; `role` stays one that older apps know
- `PUT /api/me` with `name`, `login`, `email` (owner), `name` (others); `GET /api/me/sessions`, `POST /api/me/sessions/{sid}/end`
- `POST /api/setup/password` also takes `name`, `login`, `email`
- accounts take and give `display`, `level`, `rights`, `folders`, `ends_on`, `disabled`, `shared`; `POST /api/accounts/{uid}/signout`, `GET /api/accounts/{uid}/sessions`

- [ ] Test: name and password are saved together or not at all; a password alone works, and `needs_profile` is then true.
- [ ] Test: the owner signs in with the sign-in name in any capitals, with "owner", and with nothing; also with two-step on. A name another account has is refused both ways round. If a restored backup brings a clash, that account keeps the name, and the owner's other two ways work.
- [ ] Test: saving the profile signs nobody out, and leaves the password, passkeys and two-step alone. An email isn't used for a reset until it's confirmed.
- [ ] Test: a new account with `level` and neither folders nor `everything: true` gets 400. An older app's body without `level` works; sending the `role` it was given changes no rights.
- [ ] Implement, generate the types, commit.

## Task 6: signing in for the first time, and once after updating

**Files:** `login.ts`, `login.html`, `main.ts`, `settings.ts`; create `app/web/src/profile.ts`; test `tests/test_auth.py`.

- [ ] "Create your account": name, sign-in name (suggested from the name until it's typed in), password twice, email marked optional. The wizard's own text about the password goes.
- [ ] `profile.ts` shows "Finish your account" to an owner with `needs_profile`, before any other page, and in place of the wizard's start on a new install by an older app. After a failed save, "Continue for now" shows until the next sign-in.
- [ ] Check in a browser, on desktop and phone widths; commit.

## Task 7: the Accounts page

**Files:** create `app/web/src/accounts-page.ts`; modify `security.ts`, `settings.ts`, `settings-search.ts`, `router.ts`, `events.ts`, `app.css`, `movein.ts`.
**Produces:** `can(right: Right, path?: string): boolean` and `runsIt(): boolean` in `router.ts`.

- [ ] The page as in the spec's "The page": you, other people, one person, add someone, private folders. Folders are picked from a list, not typed. Changing a role sets its switches; one that differs shows "Editor, changed".
- [ ] Settings: `accounts` under Access; `people` becomes Sharing (`links`, `uploads`, `phones`). `#/settings/people` opens Sharing, `#/settings/homes` opens Accounts. Admins see Settings without what's the owner's.
- [ ] The name at the foot of the side menu, and one's own page for everybody else.
- [ ] Every text that sends people to "Settings → People", in the app, add-ons and alerts, names the right page.
- [ ] Check as owner, Admin, each level and limited, on desktop and phone widths; commit.

## Task 8: buttons that match the rights

**Files:** every `.ts` that uses `meRole()` or `canManage()`, and the add-ons' `web/*.ts`.

- [ ] Replace each by the right it stands for: `can("add")`, `can("organize", path)` and so on. `canManage` goes away, so the type check finds what was missed.
- [ ] In a browser, with each right alone: no button leads to a refusal, and one's own private folder has all its buttons. Build the add-ons, commit.

## Task 9: checks and handing over

- [ ] Type check, build, `mypy`, the whole suite, compared with Task 0.
- [ ] Update a database made by 0.26.0 with the owner, two-step, a passkey, an editor, a viewer and a limited account: everyone signs in as before. Then run 0.26.0's code on it: nobody can do more than before, and the owner gets in.
- [ ] A fresh reviewer reads the whole branch, asked only to get past the rights and to take over the owner's account.
- [ ] README, changelog, and a trial server with made-up files for the owner.

## Order

Task 0 waits for 0.27.0's repairs to be on `main`, unless the owner says to start on a copy of them. In that case the branch takes
the repairs in again whenever they change, and still merges only after them.
