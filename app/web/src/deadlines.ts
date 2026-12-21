import type { Due } from "./api-types";
import type { Actions, Item, Params } from "./types";
import { $, api, esc, fmtDate, icon } from "./dom";
import { dueChip, money, thumbHTML } from "./items";
import { S, view } from "./state";

/** A Coming up entry, or a dated document (a property's page lists those the same way) */
export type DueRow = Pick<Item, "title" | "name" | "correspondent" | "amount" | "expires" | "kind" | "ext"> & {
  id: number | null; source?: Due["source"]; property_id?: number; label?: string; warn_days?: number; days_left?: number;
};

/** Where a Coming up entry goes when clicked: its file, or (a warranty or lease, which aren't files) its page */
export const dueAct = (r: DueRow) => r.id ? `data-act="open" data-id="${r.id}"` : r.source === "lease" ? `data-act="goto" data-to="#/properties/${r.property_id}"` : `data-act="goto" data-to="#/inventory"`;

export const dlRow = (r: DueRow) => {
  const act = dueAct(r);
  const tn = r.id ? thumbHTML({ ...r, id: r.id }) : `<span class="tnicon">${icon(r.source === "lease" ? "house" : "box")}</span>`;
  return `<div class="it" ${act}><div class="tn">${tn}</div>
  <div class="grow"><div class="name">${esc(r.title || r.name)}</div>
  <div class="path">${[r.label, r.correspondent, r.amount != null ? money(r.amount) : ""].filter(Boolean).map(esc).join(" · ")}</div>
  <div class="chips" style="margin-top:6px">${dueChip(r.expires)}<span class="chip lock">${fmtDate(r.expires + "T00:00:00")}</span>${(r.warn_days ?? 0) > 7 && (r.days_left ?? 0) > 0 ? `<span class="chip">reminds you ${r.warn_days} days ahead</span>` : ""}</div></div></div>`;
};

// A month calendar of the dates found in documents. It shows even before there are any.
export function calendarHTML(events: Due[]) {
  const now = new Date(), c = S.cal || (S.cal = { y: now.getFullYear(), m: now.getMonth() });
  const first = new Date(c.y, c.m, 1), start = new Date(c.y, c.m, 1 - first.getDay());
  const key = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const today = key(now), by: Record<string, Due[]> = {};
  events.forEach(r => { if (r.expires) (by[r.expires] = by[r.expires] || []).push(r); });
  const weeks = Math.ceil((first.getDay() + new Date(c.y, c.m + 1, 0).getDate()) / 7);
  const cells = Array.from({ length: weeks * 7 }, (_, i) => {
    const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i), k = key(d), ev = by[k] || [];
    return `<div class="calday ${d.getMonth() !== c.m ? "out" : ""} ${k === today ? "today" : ""} ${ev.length ? "has" : ""}">
      <span class="caln" ${k === today ? 'aria-current="date"' : ""}>${d.getDate()}</span>
      ${ev.slice(0, 2).map(r => `<a href="javascript:void 0" class="calev ${(r.days_left ?? 0) < 0 ? "past" : (r.days_left ?? 0) <= 30 ? "soon" : ""}" ${dueAct(r)} title="${esc(r.title || r.name)}">${esc(r.title || r.name)}</a>`).join("")}
      ${ev.length > 2 ? `<span class="calmore">+${ev.length - 2} more</span>` : ""}</div>`;
  }).join("");
  const wd = Array.from({ length: 7 }, (_, i) => new Date(2026, 1, i + 1).toLocaleDateString(undefined, { weekday: "short" }));  // Feb 1, 2026 is a Sunday
  const inMonth = events.filter(r => (r.expires ?? "").startsWith(`${c.y}-${String(c.m + 1).padStart(2, "0")}`)).length;
  return `<div class="cal"><div class="calbar"><b>${first.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</b>
      <span class="muted small">${inMonth ? `${inMonth} date${inMonth === 1 ? "" : "s"}` : "Nothing this month"}</span>
      <span class="right row"><button class="sm" data-act="calNav" data-d="0">Today</button>
      <button class="sm" data-act="calNav" data-d="-1" aria-label="Previous month">‹</button><button class="sm" data-act="calNav" data-d="1" aria-label="Next month">›</button></span></div>
    <div class="calgrid">${wd.map(w => `<div class="calwd">${w}</div>`).join("")}${cells}</div></div>`;
}

export async function viewDeadlines(params: Params) {
  const days = Number(params.days || 120);
  const [rows, cal] = await Promise.all([api<Due[]>("/api/deadlines?days=" + days), api<Due[]>("/api/deadlines?days=730&past=365")]);
  [...rows, ...cal].forEach(r => { if (r.id) S.byId.set(r.id, { ...r, id: r.id }); });
  S.calEvents = cal;
  const left = (r: Due) => r.days_left;
  const groups: [string, (r: Due) => boolean][] = [["Ended or overdue", r => left(r) < 0], ["Next 30 days", r => left(r) >= 0 && left(r) <= 30],
    ["31–90 days", r => left(r) > 30 && left(r) <= 90], ["Later", r => left(r) > 90]];
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Coming up</h2>
      <select data-act="ddays" aria-label="Range">${[60, 120, 365].map(d => `<option value="${d}" ${d === days ? "selected" : ""}>Next ${d === 365 ? "year" : d + " days"}</option>`).join("")}</select>
      <button class="sm right" data-act="calSub">${icon("cal")} Add to my calendar</button></div>
    <p class="muted small">Passports, licenses, registrations, policies, warranties, leases and bills: dates from your documents, your home inventory and your leases. Each kind reminds you in time for it (a passport 6 months ahead, a warranty a month). Fix a document's date in its preview.</p>
    <div id="calbox">${calendarHTML(cal)}</div>
    ${rows.length ? groups.map(([label, f]) => { const g = rows.filter(f); return g.length ? `<h3>${label}</h3><div class="list">${g.map(dlRow).join("")}</div>` : ""; }).join("")
      : `<div class="empty small">Nothing in this range yet. Dates appear as the AI reads your documents; on the Status page you can queue older documents for key details.</div>`}`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  calNav: el => {
    const d = Number(el.dataset.d), now = new Date(), c = S.cal || { y: now.getFullYear(), m: now.getMonth() };
    const t = d ? new Date(c.y, c.m + d, 1) : now;
    S.cal = { y: t.getFullYear(), m: t.getMonth() };
    $("#calbox").innerHTML = calendarHTML(S.calEvents || []);
  },
} satisfies Actions;
