// One line the first time a page is opened, about what's easy to miss there. Shown for that visit,
// then never again (tips.seen, per account). Settings → Personalize turns them off or starts them over.
import type { Actions } from "./types";
import type { PrefValues } from "./prefs-types";
import { canManage } from "./browse";
import { $, api, esc, guard, icon, toast } from "./dom";
import { inTurn, pref, setPrefs } from "./prefs";
import { meRole } from "./router";
import { S } from "./state";

const TIPS: Record<string, string> = {
  search: "Photos turn up by what's in them, and “invoices from March over $500” works too. Press ⌘K or Ctrl K anywhere to jump to a page or file.",
  ask: "Ask can do things as well: try “move all 2024 bills to Taxes”. You see the list before anything moves.",
  browse: "Select files to share, tag, move or combine them into one PDF.",
  photos: "Select photos to add them to an album, or save a search as an album that keeps itself up to date.",
  people: "Name a face once and OneNAS finds the rest. Merge two groups if it split someone up.",
  albums: "A smart album fills itself: save any search as one.",
  library: "Tap a movie or episode to play it here. OneNAS remembers where you stopped, on every device.",
  automations: "“When a file like this arrives, do that.” Start from an example, and see what it would have done before you turn it on.",
  review: "Approve what looks right, or correct the folder first.",
  tasks: "Everything OneNAS is doing or waiting to do. Pause or slow it down here when the NAS is busy.",
  cleanup: "Nothing here is deleted for good: it goes to the Trash first.",
  pdf: "Tap a page to sign it, type on it or black something out. Drag pages to reorder them.",
  form: "Save your name and address under Options, then “Use my details” fills them in on any form.",
  scan: "Take several photos and they become one PDF you can search.",
  status: "“Check everything” tries each part of OneNAS for real and says how to fix what doesn't work.",
  offline: "Files you keep offline open on this device without a connection.",
  deadlines: "Due dates come from your documents.",
};
/** What only the owner can do there, said after the tip */
const OWNER_TIPS: Record<string, string> = { deadlines: "Subscribe from your phone's calendar in Settings → Connections.",
  review: "When you correct one, OneNAS offers to make a rule so it gets the next one right." };
let now = "";

export function showTip(route: string) {
  const el = $("#tip"), again = route === now && !el.hidden;
  if (again) return;                                     // same page, drawn again
  el.hidden = true; now = route;
  const t = TIPS[route], seen = pref("tips.seen");
  if (!t || !pref("ui.tips") || seen.includes(route) || (route === "photos" && meRole() === "limited")) return;
  if (!canManage() && ["ask", "browse", "people"].includes(route)) return;          // these are about changing things, which this account can't
  el.innerHTML = `${icon("bulb")}<span class="grow">${esc(t)}${meRole() === "owner" && OWNER_TIPS[route] ? ` ${esc(OWNER_TIPS[route])}` : ""}</span><button class="iconbtn" data-act="tipClose" aria-label="Got it">${icon("x")}</button>`;
  el.hidden = false;
  if (S.cfg.ui) S.cfg.ui["tips.seen"] = [...seen, route];
  // Only this page is added, to the list as the NAS has it now and in line with the other saves, as a folded heading of the menu is (main.ts).
  // This tab's list is from when it was opened: sent whole, it brought back the tips shown since in another tab or on the phone. Those are
  // known here too from now on.
  inTurn(async () => {
    const seenNow = (await api<{ prefs: PrefValues }>("/api/prefs")).prefs["tips.seen"];
    if (!seenNow.includes(route)) await api("/api/prefs", { method: "PUT", body: { "tips.seen": [...seenNow, route] } });
    if (S.cfg.ui) S.cfg.ui["tips.seen"] = [...new Set([...seenNow, route])];
  }).catch(() => {});
}

export const actions = {
  tipClose: () => { $("#tip").hidden = true; },
  tipsAgain: () => guard(async () => { await setPrefs({ "tips.seen": [], "ui.tips": true }); toast("Tips will show again as you open each page"); }),
} satisfies Actions;
