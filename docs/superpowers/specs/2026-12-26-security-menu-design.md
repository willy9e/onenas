# Security menu: design

2026-12-26. On top of `next/after-0.28.0`. Layout A picked by the owner on 2026-12-26.

**Why:** Settings had an Accounts page and a Security page, and most of Security was a second copy of Accounts
(password, two-step sign-in, passkeys, signed-in browsers).

**Approaches:** A, one Accounts page under a Security header (picked). B, the same with "Your account" and "Other
people" as two pages: shorter pages, but a longer menu, and a nearly empty page for whoever uses OneNAS alone.

**The menu:** Files as before. **Security**: Accounts, Sharing, Activity. **System**: Connections, Backups, Updates.
The headers stand out more from the items under them.

- **Accounts:** each sign-in control is there once, on your card. The card says how many recovery codes are left.
  "Password reset by email" is a page of its own behind its row on the card.
- **Activity:** everyone's signed-in browsers (the owner only, as before) and the activity log.
- **Old addresses:** `password`, `twofa` and `passkeys` open Accounts, `reset` its own page. Activity keeps the address
  `security`, which alerts already sent and the iPhone app use.
- **Not part of this:** what the server lets anyone do, and the iPhone app's menu, which follows separately.
