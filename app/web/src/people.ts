// People: the faces OneNAS found in the NAS's photos, grouped by person (faces.py)
import type { Actions, FaceInPhoto, People, PersonPage } from "./types";
import { $maybe, api, esc, guard, icon, toast } from "./dom";
import { nasTile } from "./photos";
import { askAnyway } from "./prefs";
import { canAll, parseHash } from "./router";
import { S, onPage, sameAddress, view } from "./state";

const P: { list?: People; page?: PersonPage; shown: number } = { shown: 0 };
const face = (id: number | null, cls = "") => id ? `<img class="facepic ${cls}" src="/api/faces/${id}/thumb" alt="" loading="lazy" decoding="async">` : `<span class="facepic none ${cls}">${icon("users")}</span>`;
const label = (name: string | null | undefined) => name ? esc(name) : `<span class="muted">Name?</span>`;

export async function viewPeople(params: { hidden?: string; all?: string }, rest?: string) {
  if (rest) return viewPerson(Number(rest));
  const hidden = params.hidden === "1", all = params.all === "1";
  const here = onPage("people");
  const d = P.list = await api<People>(`/api/people?hidden=${hidden ? 1 : 0}&all=${all ? 1 : 0}`);
  if (!here()) return;
  const named = d.people.filter(p => p.name), unnamed = d.people.filter(p => !p.name);
  const card = (p: People["people"][number]) => `<a class="personcard${p.hidden ? " dim" : ""}" href="#/people/${p.id}">${face(p.cover)}<b>${label(p.name)}</b><span class="muted small">${p.photos.toLocaleString()} photo${p.photos === 1 ? "" : "s"}</span></a>`;
  const note = !d.available ? `<div class="card" style="padding:14px">This OneNAS doesn't have the face models. They come with the Docker image; ${S.cfg.me?.owner !== false ? "update OneNAS (Settings → Updates) to get them" : "they're there once the owner updates OneNAS"}.</div>`
    : !d.on ? `<div class="card" style="padding:14px">Finding faces is off. ${S.cfg.me?.owner !== false ? `Turn it on in <a href="#/settings/ai">Settings → AI</a>.` : "The owner can turn it on."}</div>`
    : d.left ? `<p class="muted small">Still looking through ${d.left.toLocaleString()} photo${d.left === 1 ? "" : "s"}; more people appear as it goes (it works while nobody is using OneNAS).</p>` : "";
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">People</h2><span class="muted small">${d.faces.toLocaleString()} faces found</span>
      <span class="right row"><a class="sm" href="#/people?${hidden ? "" : "hidden=1"}${all ? "&all=1" : ""}"><button class="sm ghost">${hidden ? "Hide hidden people" : "Show hidden people"}</button></a>
      <a href="#/people?${all ? "" : "all=1"}${hidden ? "&hidden=1" : ""}"><button class="sm ghost">${all ? "Only people in 3+ photos" : "Everyone, even once"}</button></a></span></div>
    <p class="muted small">Found on the NAS by OneNAS itself; nothing is sent anywhere. Name someone to search for them ("Anna beach"); merge two groups that are the same person.</p>
    ${note}
    ${named.length ? `<h3>Named</h3><div class="peoplegrid">${named.map(card).join("")}</div>` : ""}
    ${unnamed.length ? `<h3>${named.length ? "Not named yet" : "People found"}</h3><div class="peoplegrid">${unnamed.map(card).join("")}</div>` : ""}
    ${!d.people.length && d.available && d.on ? `<div class="empty">No people yet. ${d.left ? "They'll appear as OneNAS looks through your photos." : "No faces were found in the photos."}</div>` : ""}`;
}

async function viewPerson(id: number, more = false) {
  const here = onPage("people"), off = more ? P.shown : 0;
  const d = await api<PersonPage>(`/api/people/${id}?offset=${off}&limit=200`);
  if (!here()) return;
  if (!more) { P.page = d; P.shown = 0; }
  else if (P.page) P.page.photos.push(...d.photos);
  P.shown += d.photos.length;
  const p = d.person, edit = canAll("organize");
  const others = (P.list?.people ?? []).filter(x => x.id !== id);
  // The tiles Photos shows for the NAS's own photos: a sensitive one is blurred until tapped, where the account blurs them
  const tiles = (P.page?.photos ?? []).map(ph => nasTile(ph)).join("");
  view().innerHTML = `<div class="toolbar"><a href="#/people"><button class="sm ghost">${icon("back")} People</button></a>
      ${face(P.page?.photos[0]?.face ?? null, "big")}<h2 style="margin:0">${p.name ? esc(p.name) : "Someone"}</h2><span class="muted small">${d.total.toLocaleString()} photo${d.total === 1 ? "" : "s"}</span>
      <a class="right" href="#/search?person=${id}"><button class="sm">${icon("search")} Search within</button></a></div>
    ${edit ? `<div class="card row" style="padding:12px;margin-bottom:12px;gap:8px;flex-wrap:wrap">
      <input id="pname" value="${esc(p.name ?? "")}" placeholder="Their name" style="max-width:220px"><button class="primary sm" data-act="personName" data-id="${id}">Save name</button>
      ${others.length ? `<span class="muted small">or</span><select id="pmerge"><option value="">Same person as…</option>${others.map(o => `<option value="${o.id}">${o.name ? esc(o.name) : `Unnamed (${o.photos} photos)`}</option>`).join("")}</select><button class="sm" data-act="personMerge" data-id="${id}">Merge</button>` : ""}
      <button class="sm ghost right" data-act="personHide" data-id="${id}" data-on="${p.hidden ? "" : "1"}">${p.hidden ? "Show on People" : "Hide from People"}</button></div>` : ""}
    <div class="pgrid">${tiles}</div>
    ${P.shown < d.total ? `<div style="text-align:center;margin:14px"><button class="sm" data-act="personMore" data-id="${id}">Show more</button></div>` : ""}`;
}

/** A person's page drawn again after a change to it, if it's still the one that's open: not over the list, or over somebody else's */
const again = (id: number) => { if (parseHash().rest === String(id)) viewPerson(id); };

/** "In this photo: Anna, Ben" in a photo's details, with a way to name or correct each face */
export async function facesInPhoto(itemId: number): Promise<string> {
  const f = await api<FaceInPhoto[]>(`/api/items/${itemId}/faces`).catch((): FaceInPhoto[] => []);
  if (!f.length) return "";
  const edit = canAll("organize");
  return `<div class="pvfaces"><b class="small">In this photo</b><div class="row" style="flex-wrap:wrap;gap:6px;margin-top:6px">${f.map(x =>
    `<span class="facechip">${face(x.id, "sm")}${x.person_id && x.name ? `<a href="#/people/${x.person_id}">${esc(x.name)}</a>` : edit ? `<a href="javascript:void 0" data-act="faceName" data-id="${x.id}">Name?</a>` : `<span class="muted">Someone</span>`}${edit ? `<a href="javascript:void 0" class="muted" title="Not this person" data-act="faceWrong" data-id="${x.id}">×</a>` : ""}</span>`).join("")}</div></div>`;
}

export const actions = {
  personName: el => guard(async () => {
    const here = sameAddress(), name = ($maybe<HTMLInputElement>("#pname")?.value ?? "").trim(), id = Number(el.dataset.id);
    try { await api(`/api/people/${id}`, { method: "PUT", body: { name } }); }
    catch (e) {
      if (!String(e).includes("already called") || !askAnyway(`${name} is already someone else here. Merge them into one? This can't be undone.`)) throw e;
      await api(`/api/people/${id}`, { method: "PUT", body: { name, merge: true } });
      if (here()) location.hash = "#/people";
      return;
    }
    toast(name ? `Named ${name}` : "Name cleared"); again(id);
  }),
  personMerge: el => guard(async () => {
    const into = Number($maybe<HTMLSelectElement>("#pmerge")?.value || 0); if (!into) return;
    const here = sameAddress(), r = await api<{ id: number }>(`/api/people/${el.dataset.id}/merge`, { method: "POST", body: { into } });
    toast("Merged"); if (here()) location.hash = `#/people/${r.id}`;
  }),
  personHide: el => guard(async () => { await api(`/api/people/${el.dataset.id}`, { method: "PUT", body: { hidden: !!el.dataset.on } }); again(Number(el.dataset.id)); }),
  personMore: el => guard(() => viewPerson(Number(el.dataset.id), true)),
  faceName: el => guard(async () => {
    const name = prompt("Who is this?"); if (!name?.trim()) return;
    await api(`/api/faces/${el.dataset.id}`, { method: "POST", body: { name: name.trim() } }); toast(`Named ${name.trim()}`);
    const wrap = el.closest(".pvfaces"), id = Number(document.querySelector<HTMLElement>("#pv [data-item]")?.dataset.item || 0);
    if (wrap && id) wrap.outerHTML = await facesInPhoto(id);
  }),
  faceWrong: el => guard(async () => {
    await api(`/api/faces/${el.dataset.id}`, { method: "POST", body: { person: null } }); el.closest(".facechip")?.remove(); toast("Taken out of that person");
  }),
} satisfies Actions;
