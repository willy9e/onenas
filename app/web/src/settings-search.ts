// Finding a setting (the box at the top of Settings), and folding rarely used ones away under
// "More options". The list of settings is read from the pages themselves, so it can't fall behind.
import { $, $$, $maybe, esc } from "./dom";
import { groups, SET_SUB, STEP_LABEL, WZ } from "./settings";

// Settings most people never touch. They still save with the rest, and search finds them.
const ADVANCED = ["embed_model", "vision_model", "vision_mode", "photo_folders", "exclude_patterns", "scan_interval_min", "extract_workers", "trash_days",
  "mail_port", "mail_folder", "mail_only_unread", "mail_from", "mail_after", "mail_move_to", "mail_interval_min", "versions_max_mb", "video_hw"];

/** Move the advanced settings of each section into "More options" at its end */
export function tuck() {
  const parts = $$(".wsec").length ? $$(".wsec") : $$("#wz");
  for (const sec of parts) {
    const move = [...sec.querySelectorAll<HTMLElement>("[data-k],[data-adv]")].filter(el => el.dataset.adv !== undefined || ADVANCED.includes(el.dataset.k ?? "")).map(el => el.dataset.adv !== undefined ? el : el.closest<HTMLElement>(".field"));
    const els = [...new Set(move)].filter((e): e is HTMLElement => !!e); if (!els.length) continue;
    // Nothing else in the section: folding them away would leave a heading over an empty page
    if (![...sec.querySelectorAll<HTMLElement>("[data-k],[data-pref],button,.btn")].some(e => !els.some(x => x.contains(e)))) continue;
    const det = document.createElement("details"); det.className = "adv";
    det.innerHTML = `<summary>More options</summary><div class="advin"></div>`;
    const grids = new Set(els.map(e => e.closest<HTMLElement>(".grid2")).filter((g): g is HTMLElement => !!g));
    $(".advin", det).append(...els);
    grids.forEach(g => { if (!g.children.length) g.remove(); });
    sec.append(det);
  }
}

// ---------------------------------------------------------------- finding
interface Hit { part: string; label: string; field: string; words: string; rank: number }
// words people use that aren't on the page
const ALSO: Record<string, string> = { ai: "ollama llm gpu gemma chatgpt ai smart faces tags meaning semantic", reset: "forgot forgotten password recover smtp", phones: "iphone ipad shortcut camera roll upload", offsite: "s3 backblaze b2 dropbox cloud backup rclone",
  offfiles: "s3 backblaze b2 cloud backup rclone", cloud: "google drive dropbox onedrive icloud sync", alerts: "ntfy pushover notifications telegram discord push", appearance: "dark mode light theme color accent", uiopts: "font size currency date clock compact tips",
  immich: "photos api key", inbox: "scanner imap gmail email", sessions: "security devices logged in sign out", accounts: "users family members role admin permissions rights email name", links: "share public", uploads: "file request drop", move: "migrate restore new hardware", cfgfile: "export import json",
  drives: "raid volumes exclude folders index smart", library: "movies plex tmdb posters transcode graphics gpu 4k books", aipage: "ollama llm gpu gemma chatgpt ask summaries", remotepage: "tailscale cloudflare pangolin vpn away outside https", scanning: "skip exclude ignore interval speed tika reader", trashdays: "delete empty bin", photoset: "ocr photo folders videos", safety: "checksum corruption versions history", menu: "sidebar navigation tabs badges order hide", connect: "calendar ics home assistant whisper" };
// What's on your card in Accounts: rows with a button, not boxes to fill in, so they aren't found by reading the page
const CARD: [label: string, words: string][] = [["Change your password", "sign-in"], ["Two-step sign-in", "2fa mfa otp two-factor authenticator google recovery codes"],
  ["Passkeys", "face id touch id fingerprint security key"], ["Where you're signed in", "devices browsers sessions logged in sign out"]];
let index: Hit[] | null = null;

function build(): Hit[] {
  const out: Hit[] = CARD.map(([label, words]) => ({ part: "accounts", label, field: "", words: `accounts ${label} ${words}`.toLowerCase(), rank: 1 })), text = (e: Element | null) => (e?.textContent ?? "").replace(/\s+/g, " ").trim();
  for (const [, group, parts] of groups()) for (const part of parts) {
    out.push({ part, label: STEP_LABEL[part], field: "", words: `${group} ${STEP_LABEL[part]} ${SET_SUB[part] ?? ""} ${ALSO[part] ?? ""}`.toLowerCase(), rank: 1 });
    const box = document.createElement("template");
    try { box.innerHTML = WZ[part](); } catch { continue; }                  // needs something only its own page loads
    const seen = new Set<string>();
    box.content.querySelectorAll<HTMLElement>(".field > label:not(.row), h3, h4, .prefgroup > summary").forEach(el => {
      el.querySelectorAll(".chip").forEach(c => c.remove());
      const label = text(el); if (!label || label.length > 160 || seen.has(label)) return; seen.add(label);
      const f = el.closest(".field"), group2 = text(el.closest(".prefgroup")?.querySelector("summary") ?? null);
      out.push({ part, label: group2 && group2 !== label ? `${group2}: ${label}` : label, field: label, rank: 2, words: `${group} ${STEP_LABEL[part]} ${group2} ${label} ${f ? [...f.querySelectorAll("option, .small")].map(text).join(" ") : ""}`.toLowerCase() });
    });
  }
  return out;
}

function find(q: string): Hit[] {
  index ??= build();
  const ws = q.toLowerCase().split(/\s+/).filter(Boolean);
  const score = (h: Hit) => { const l = h.label.toLowerCase(); return ws.reduce((t, w) => t + (l.startsWith(w) ? 4 : new RegExp(`\\b${w.replace(/[^\p{L}\p{N}]/gu, ".")}`, "u").test(l) ? 3 : l.includes(w) ? 2 : 0), 0) - h.rank * .1 - (h.part === "pages" ? 1.5 : 0); };
  return index.filter(h => ws.every(w => h.words.includes(w))).map(h => [score(h), h] as const).sort((a, b) => b[0] - a[0]).slice(0, 25).map(x => x[1]);
}

/** What was looked for is on the page that's open: the results go, or they'd stay in its place */
export const closeFound = () => { const q = $maybe<HTMLInputElement>("#setq"); if (q?.value) { q.value = ""; q.dispatchEvent(new Event("input")); } };

export const searchBoxHTML = () => `<div class="setfind"><input type="search" id="setq" placeholder="Find a setting" aria-label="Find a setting" autocomplete="off"><div id="setres" class="list" hidden></div></div>`;

export function wireSearch() {
  const q = $maybe<HTMLInputElement>("#setq"); if (!q) return; const res = $("#setres"), main = $(".setmain");
  index = null;
  q.oninput = () => {
    const t = q.value.trim(); main.classList.toggle("finding", !!t); res.hidden = !t; if (!t) return;
    const group = (p: string) => groups().find(g => g[2].includes(p))?.[1] ?? "";
    res.innerHTML = find(t).map(h => `<a class="it" href="#/settings/${h.part}${h.field ? `?f=${encodeURIComponent(h.field)}` : ""}"><div class="grow"><div class="name">${esc(h.label)}</div><div class="path">${esc([...new Set([group(h.part), STEP_LABEL[h.part]])].join(" › "))}</div></div></a>`).join("")
      || `<div class="empty small">No setting matches that. Page options, like how Photos groups, are under Personalize › Pages.</div>`;
  };
  q.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $maybe("#setres a")?.click(); } if (e.key === "Escape" && q.value) { e.stopPropagation(); q.value = ""; q.dispatchEvent(new Event("input")); } };
  // the same address twice changes nothing, so close the results and go there ourselves
  res.onclick = e => { const a = (e.target as HTMLElement).closest<HTMLAnchorElement>("a"); if (a && a.getAttribute("href") === location.hash) { closeFound(); const u = new URLSearchParams(location.hash.split("?")[1] ?? ""); showField(location.hash.split("/")[2]?.split("?")[0] ?? "", u.get("f") ?? ""); } };
}

/** Bring one setting into view, unfolding what it's in */
export function showField(part: string, label: string) {
  const sec = $maybe(`#ws-${part}`); if (!sec) return;
  const own = (e: Element) => { const c = e.cloneNode(true) as Element; c.querySelectorAll(".chip").forEach(x => x.remove()); return (c.textContent ?? "").replace(/\s+/g, " ").trim(); };
  const el = [...sec.querySelectorAll<HTMLElement>(".field > label, h3, h4, summary")].find(e => own(e) === label);
  bringUp(el?.closest<HTMLElement>(".field") ?? el ?? sec, !!el);
}

/** Bring a part of the page into sight, out of "More options" when it's in there, and point it out for a moment */
export function bringUp(box: HTMLElement, one = true) {
  for (let p: HTMLElement | null = box; p; p = p.parentElement) if (p instanceof HTMLDetailsElement) p.open = true;
  setTimeout(() => { box.scrollIntoView({ block: one ? "center" : "start" }); if (one) { box.classList.add("found"); setTimeout(() => box.classList.remove("found"), 2600); } }, 40);
}
