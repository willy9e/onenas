# Accounts: design

2026-12-25. Based on `main` after the tidier menus (#130). "Role plus switches", and an Admin role that can be given
to others, were chosen in conversation; the rest of this document is waiting for approval.

## Why

The owner has only a password: no name, and no place among the accounts. Other accounts have two roles that are
too coarse, and anyone limited to some folders can only look, whatever their role. The aim is one page where the
owner manages their own account and everybody else's, and can say what each person may do.

**Not part of this:** rights that differ per folder, two-step sign-in for accounts that aren't Admins, password
reset by email for anyone but the owner, storage limits, profile pictures, and access through the NAS's own network folders.
**It has failed if** an owner is locked out, someone can do more after the update than before without the owner
choosing it (the exceptions are below), or a right is only hidden on the page and not refused by the server.

## Approaches

1. **Roles only.** One choice and a list of folders. Simplest, but someone may fit no role.
2. **Role plus switches (picked).** A role sets the switches, and single ones can be changed. They're the same in
   every folder the person has.
3. **Rights per folder.** Most exact, most upkeep, and the easiest to get wrong unnoticed.

For the owner's account:

1. **Keep the owner where it is and add details to it (picked, builder's call).** The password, passkeys, sessions,
   albums and links already belong to "the owner"; none of them move, so an update can't break signing in.
2. **Make the owner a row among the accounts.** Tidier inside, but everything the owner has would be converted, and
   going back to an older version could lock them out.

## What each person may do

| Switch | Covers | Viewer | Contributor | Editor |
|---|---|---|---|---|
| Add files | Upload, new folder, scan, send from a phone | | yes | yes |
| Organize and edit | Rename, move, tag, Review, duplicates, playlists, saved searches, reminders, name people, mark sensitive, edit PDFs and office files, earlier versions, change add-on entries | | | yes |
| Delete | Move to the Trash, put back from it | | | yes |
| Share | Links and upload links, and giving other accounts a folder or album | | | yes |
| Use Ask | Questions; changing files by asking also needs the switch for that change | yes | yes | yes |
| Open add-on pages | Taxes, Rentals and so on | | | yes |

- A role whose switches were changed shows as "Editor, changed".
- An action that does two things needs both switches: clearing duplicates needs Organize and Delete.
- **No switch needed:** own albums, own options, password and passkeys, and one's place in a film, book or recording.
- **Office files** are checked again when they're saved, so an open editor can't save once the right is gone.
- **Folders:** everything (except other people's private folders and locked folders), or only chosen ones. The
  switches work inside those folders. Moving needs both ends to be inside.
- **A folder someone shared from their private folder** is for looking only, whatever the switches: nobody else can
  change or delete what's private to another person.
- **Private folder:** its person can always add, organize and delete there, and share from it with other accounts.
- **Someone limited to folders** uses the switches in Browse, Search, a file's own page, scanning, sending from a phone,
  and Ask. Add-on pages, Review, duplicates, playlists, naming people, Status and Analytics stay closed to them in this
  version, because those work on files from everywhere. The page says so beside the switches.
- **Open add-on pages** covers the add-ons other accounts can open today. Those that are the owner's alone (such as
  Subscriptions, Business and Family) stay so. The switch names the ones it opens.
- **Sensitive photos:** they choose, always blurred, or always hidden. This lock exists today and moves here too.
- **Account ends:** never, or on a date, through the end of that day in the NAS's time zone. After it, the account
  acts exactly like one that's turned off: sign-in, passkeys, open sessions, phones and links all stop. Files stay.
- **Switching Share off** stops that person's links. Folders and albums they gave to other accounts stay, also when
  their account ends; their page lists those, with a button to stop them.
- Always kept from these three roles: settings, accounts, security, updates, backups, connections, locked folders and
  the activity log.
- Every action stays refused unless it needs no switch or is on the list for one the person has. A new one is closed by default.

## Admins

The owner is one person and always there. They can make others **Admin**, for someone they fully trust. An Admin has
every switch, no folder limit, and everything the owner has except what's below, private folders included. The page says
that before the role is given. Only the owner can make, change, turn off or delete an Admin.

**Stays the owner's alone,** because it could be used to take over the owner's account:

- The owner's own details, password, two-step sign-in, recovery email, passkeys and signed-in devices.
- Downloading or restoring a whole backup, a settings file with passwords in it, and moving to a new NAS. A backup
  holds everybody's sign-in details, and restoring one replaces them.
- Where off-site copies go, and their passphrase.
- The email accounts OneNAS uses: password reset codes are sent through them.
- Locked folders: Admins aren't told they exist.

Admins do run and check backups, install updates, change all other settings, manage add-ons and other accounts, and read
the activity log, which says who did what. Where the owner confirms with a password, an Admin uses their own. Admins can
turn on two-step sign-in, with recovery codes, as the owner can today, and the page recommends it.

## The page

Settings › Access › **Accounts**. "People & sharing" becomes **Sharing** (share links, upload links, send from your
phone). Old addresses such as `#/settings/people` still open the right place. "People" stays the name for faces.

- **You:** name, sign-in name, email, password, two-step sign-in, passkeys, where you're signed in, and password
  reset. These are the same controls as in Security, which keeps them.
- **Other people:** name, role, folders, last sign-in, an end date or "off", and Add someone.
- **One person:** the switches, folders, sensitive photos, end date, Menu & options, where they're signed in, new
  password, sign out everywhere, turn off, and delete (files stay).
- **Add someone** asks name, password, folders, then role. Neither "everything" nor "chosen folders" is preselected.
- **Private folders:** where they're kept, as in Home folders now.
- The owner's name sits at the foot of the side menu and opens this page. Other accounts' names open their own page:
  what they may do, password, passkeys, their own signed-in devices, and sign out.

## The owner's account

| Detail | | Used for |
|---|---|---|
| Name | required | Menu, activity log, "shared by", names on albums |
| Sign-in name | required, suggested from the name | Signing in; an empty name or "owner" always works too |
| Password | required, new installs only | |
| Email | optional | Offered as the address for password reset; it counts only once confirmed with a code, as today |

No phone number: OneNAS can't text or call. The sign-in name can't be one that another account has, nor the reverse,
whatever the capitals; nobody else can be called "owner".

**New install:** the first page, "Create your password", becomes "Create your account" and can't be skipped. Name and
password are saved together. An older iPhone app that sends only a password still works, and the name is asked next.

**Existing NAS:** once the owner has signed in, one page asks for the name, sign-in name and, if wanted, email. It
doesn't ask for or change the password, signs nobody out, and never blocks the server or signing in. If saving
fails, "Continue for now" appears and it's asked again at the next sign-in. The same happens after restoring a backup
from before this.

## Updating and going back

- Editors get every switch. Viewers keep Ask and add-on pages, so they show as "Viewer, changed".
- People limited to folders keep what they can do today: look. The owner can now switch more on.
- **Three exceptions to "nothing changes":** everyone can manage their own private folder; people without the Share
  switch can no longer pass on folders or albums from outside it (what they shared already stays shared); and editors
  can no longer change files in a folder shared from someone else's private folder.
- If OneNAS is put back to an older version, no account but the owner's may gain by it. Older versions know
  only two roles, so an account that would be able to do more there, or has an end date, is turned off there until the
  owner turns it on. (Passing on folders doesn't count: older versions let everybody do that.) The owner's account
  always works. An Admin becomes an editor there.
- Older iPhone apps know only viewer and editor, and show an Admin as an editor; they can't change an Admin. Saving a name from one leaves the switches alone; choosing the other
  role there sets that role's switches.

## iPhone app

The same Accounts page, own-account page, first-time setup and one-time question, and buttons hidden for what an
account may not do. It keeps working with a NAS that hasn't updated yet.

## Building it

1. After 0.27.0's repairs are on `main`, this branch takes them in first: they rewrite much of the same code.
2. Server, with the rights enforced there. 3. Web app. 4. iPhone app, on a branch of its own from `ios-app`.
5. The owner tries it on a trial server with made-up files. Merging, pushing and releasing each need the owner's yes.

Checks: every address the server answers is tried as each role, with each switch alone, and for someone limited to
folders; an Admin is refused everything that's the owner's alone, by every road to it; no route is unlisted by accident; old and new sign-in both work after an update from 0.26.0 with a real
earlier database layout; going back works; links, phones, passkeys and sessions stop at the end date; the pages are
looked at on desktop, phone width and the iPhone simulator.

Left to the builder: how the details and switches are stored, exact wording, spacing, and initials' colors.
