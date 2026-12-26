// Remote access: a card for each way in, what it needs from you, and how it's doing (see addon_remote/)
import type { Actions } from "@core/types";
import { $maybe, api, esc, fmtDate, guard, toast } from "@core/dom";
import { askAnyway } from "@core/prefs";
import { view } from "@core/state";

type Kind = "tailscale" | "cloudflare" | "pangolin";
type Step = "fetching" | "starting" | "signin" | "approve" | "route" | "on" | "error";
interface Device { name: string; os: string; who: string; online: boolean; path: string }
interface Way {
  kind: Kind; name: string; public: boolean; on: boolean; step?: Step; url?: string; said?: string; link?: string; qr?: string | null; again?: boolean;
  https?: boolean; https_link?: string; cert?: string; expires?: string | null; devices?: Device[];
}
interface State { ways: Way[]; links: string; twofa: boolean }

const ABOUT: Record<Kind, [string, string]> = {
  tailscale: ["The easiest. OneNAS gets an https address only your own devices can open. Install the Tailscale app on each, signed in to the same account.",
    "Its free plan is for personal use."],
  cloudflare: ["A public address on a domain you have at Cloudflare. No app needed on your devices, and share links work for everyone.",
    "Uploads over 100 MB don't go through on its Free and Pro plans, its terms limit streaming video, and Cloudflare can see what passes through."],
  pangolin: ["A public address through Pangolin, on a server you rent or their cloud. Share links work for everyone.",
    "Pangolin can ask people to sign in there before they reach OneNAS. Leave that on."],
};
const ext = (href: string, text: string) => `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(text)}</a>`;
const field = (id: string, label: string, ph = "", type = "text") => `<div class="field"><label for="ra-${id}">${label}</label><input id="ra-${id}" type="${type}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false"></div>`;
const FORM: Record<Kind, () => string> = {
  tailscale: () => `<details class="small"><summary>More choices</summary><div class="grid2" style="margin-top:10px">${field("name", "Name on your network", "onenas")}${field("server", "Your own Headscale server (optional)", "https://headscale.example.com")}</div></details>`,
  cloudflare: () => `<ol class="small"><li>In ${ext("https://one.dash.cloudflare.com", "Cloudflare's Zero Trust page")}, go to Networks → Tunnels and make a tunnel (Cloudflared).</li>
    <li>It shows a command for Docker. Copy all of it here.</li><li>Then add a public hostname there: type <b>HTTP</b>, URL <code>web:8080</code>.</li>
    <li>Worth doing: under Access, let only your own email addresses reach that hostname.</li></ol>${field("token", "The command, or just its token", "", "password")}`,
  pangolin: () => `<ol class="small"><li>In Pangolin, add a site and choose Docker or Newt.</li><li>Copy the command it shows here, or fill in the three parts.</li>
    <li>Then add a resource there for that site: target <b>http</b>, <code>web</code>, port <code>8080</code>.</li></ol>${field("command", "The command", "", "password")}
    <details class="small"><summary>Fill in the parts instead</summary><div class="grid2" style="margin-top:10px">${field("endpoint", "Pangolin's address", "https://app.pangolin.net")}${field("id", "ID")}${field("secret", "Secret", "", "password")}</div></details>
    ${field("url", "The address you give OneNAS there", "https://files.example.com")}`,
};

const wait = (text: string) => `<p class="small"><span class="spin"></span> ${text}</p>`;

function progress(w: Way): string {
  const said = w.said ? `<p class="small err">${esc(w.said)}</p>` : "";
  switch (w.step) {
    case "fetching": return wait("Downloading what it needs. This takes a minute or two the first time.");
    case "starting": return wait("Starting…") + said;
    case "error": return `<p class="err"><b>It isn't working.</b></p>${said}`;
    case "signin": return w.link
      ? `<p>${w.again ? "Tailscale signed OneNAS out, as it does every few months. Sign in again:" : "Sign in to Tailscale to add OneNAS to your network:"}</p><p>${ext(w.link, "Sign in to Tailscale")}, or scan this with your phone.</p><div class="raqr">${w.qr ?? ""}</div>`
      : (said || wait("Asking Tailscale for a sign-in link…"));
    case "approve": return `<p>One step left: ${ext(w.link ?? "", "approve OneNAS in Tailscale")}. Your network asks for that with each new machine.</p>`;
    case "route": return w.kind === "cloudflare"
      ? `<p>Connected. One step left: in the tunnel's settings at Cloudflare, add a public hostname with type <b>HTTP</b> and URL <code>web:8080</code>. Its address shows here afterwards.</p>`
      : `<p>Connected. In Pangolin, add a resource for this site with target <b>http</b>, <code>web</code>, port <code>8080</code>, and open OneNAS at the address you choose there.</p>`;
    case "on": return working(w);
    default: return "";
  }
}

function working(w: Way): string {
  const here = !!w.url && location.origin === new URL(w.url).origin;
  const days = w.expires ? Math.floor((Date.parse(w.expires) - Date.now()) / 864e5) : null;
  const notes = [
    w.said ? `<p class="warn-note small">${esc(w.said)}${w.link ? ` ${ext(w.link, "Open its settings")}` : ""}</p>` : "",
    w.kind === "tailscale" && w.url && !w.https ? `<p class="warn-note small">Works, but only as http so far. Turn on HTTPS certificates for your network (free, one click) to get passkeys, offline files and the phone app: ${ext(w.https_link || "https://login.tailscale.com/admin/dns", "turn on HTTPS")}. This page notices by itself.</p>` : "",
    w.cert === "getting" ? `<p class="small muted"><span class="spin"></span> Getting its certificate. The address opens in a minute or so.</p>` : w.cert && w.cert !== "ok" ? `<p class="warn-note small">Tailscale couldn't get a certificate yet: ${esc(w.cert)}</p>` : "",
    days !== null && days < 1000 ? `<p class="small ${days < 14 ? "warn-note" : "muted"}">Tailscale signs OneNAS out on ${fmtDate(w.expires)}. To avoid that, open ${ext("https://login.tailscale.com/admin/machines", "Machines")}, then <b>⋯ → Disable key expiry</b> beside OneNAS.</p>` : "",
  ].join("");
  const devs = (w.devices ?? []).map(d => `<div class="it"><div class="grow"><div class="name">${esc(d.name)}</div><div class="path">${[d.os, d.who, d.online ? "connected" : "not connected", d.path].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("");
  return `<div class="row wrap" style="align-items:flex-start;gap:18px"><div class="grow" style="min-width:240px">
      <p style="font-size:1.05em;overflow-wrap:anywhere">${w.url ? ext(w.url, w.url) : "Connected"}</p>
      ${w.url ? `<div class="row wrap"><button class="sm" data-act="copyText" data-v="${esc(w.url)}">Copy</button>${LINKS === w.url ? `<span class="chip">Used in alerts and links</span>` : `<button class="sm" data-act="raLinks" data-k="${w.kind}">Use it in alerts and links</button>`}${here ? `<span class="chip">You're here now</span>` : ""}</div>` : ""}
      ${notes}</div>${w.qr ? `<div class="raqr" title="Scan with your phone">${w.qr}</div>` : ""}</div>
    ${devs ? `<details data-devs style="margin-top:8px"${devsOpen() ? " open" : ""}><summary class="small">Devices on your network (${w.devices!.length})</summary><div class="list">${devs}</div><p class="small muted">"Relayed" means a device couldn't connect straight to the NAS, so it goes through a slower stop on the way.</p></details>` : ""}`;
}

let LINKS = "";
const devsOpen = () => !!$maybe("#remote details[data-devs][open]");     // stays open when the page is drawn again
function card(w: Way, s: State): string {
  const [what, note] = ABOUT[w.kind];
  if (w.on) return `<div class="card" style="padding:16px 18px;margin-bottom:12px"><div class="row"><b class="grow">${esc(w.name)}</b>
      <span class="chip">${w.step === "on" ? (w.public ? "On, public" : "On, private") : w.step === "error" ? "Problem" : "Setting up"}</span>
      <button class="sm ghost" data-act="raOff" data-k="${w.kind}" data-url="${esc(w.url ?? "")}" data-n="${esc(w.name)}">Turn off</button></div>${progress(w)}</div>`;
  const locked = w.public && !s.twofa;
  return `<details class="card" style="padding:14px 18px;margin-bottom:12px" data-way="${w.kind}"><summary><b>${esc(w.name)}</b>${w.kind === "tailscale" ? ` <span class="chip">Recommended</span>` : ""}<div class="small muted" style="margin-top:3px">${what}</div></summary>
    <p class="small muted">${note}</p>${locked
      ? `<p class="warn-note small">Anyone on the internet could try your password there, so two-step sign-in has to be on first. <a href="#/settings/twofa">Turn it on</a></p>`
      : `${FORM[w.kind]()}<button class="primary" style="margin-top:12px" data-act="raOn" data-k="${w.kind}">${w.kind === "tailscale" ? "Connect with Tailscale" : "Connect"}</button>`}</details>`;
}

let timer = 0;
let drawn = "";
export async function viewRemote() {
  clearTimeout(timer);
  const s = await api<State>("/api/remote");
  if (!location.hash.startsWith("#/remote")) return;
  LINKS = s.links;
  const text = JSON.stringify(s), box = $maybe("#remote");
  if (!box || text !== drawn) {                // redrawn only when something changed, so a half-filled form or a QR code stays put
    const open = box?.querySelector<HTMLElement>("details[data-way][open]")?.dataset.way;
    const typed = [...(box?.querySelectorAll<HTMLInputElement>("details[data-way] input") ?? [])].filter(i => i.value).map(i => [i.closest<HTMLElement>("[data-way]")?.dataset.way, i.id, i.value]);
    const on = s.ways.filter(w => w.on), off = s.ways.filter(w => !w.on), part = (title: string, sub: string, ws: Way[]) => ws.length ? `<h3 style="margin:18px 0 4px">${title}</h3><p class="small muted" style="margin:0 0 10px">${sub}</p>${ws.map(w => card(w, s)).join("")}` : "";
    view().innerHTML = `<div id="remote" style="max-width:820px"><div class="toolbar"><h2 style="margin:0">Remote access</h2></div>
      <p class="muted">Open OneNAS away from home. Nothing is opened on your router.</p>
      ${on.map(w => card(w, s)).join("")}
      ${part("Private", "Only your own devices can reach OneNAS. Best for you and your family.", off.filter(w => !w.public))}
      ${part("Public", "Anyone on the internet can reach the sign-in page. For share links that work for everyone, on a domain of your own.", off.filter(w => w.public))}</div>`;
    drawn = text;
    if (open) view().querySelector(`details[data-way="${open}"]`)?.setAttribute("open", "");
    for (const [way, id, v] of typed) { const i = view().querySelector<HTMLInputElement>(`details[data-way="${way}"] #${id}`); if (i) { i.value = v!; i.closest("details")?.setAttribute("open", ""); } }
  }
  const busy = s.ways.some(w => w.on && (w.step !== "on" || w.cert === "getting" || (w.kind === "tailscale" && !w.https)));
  timer = window.setTimeout(() => { if ($maybe("#remote") && location.hash.startsWith("#/remote")) viewRemote().catch(() => {}); }, busy ? 4000 : 30000);
}

export const actions: Actions = {
  raOn: el => guard(async () => {
    const kind = el.dataset.k as Kind, body: Record<string, string> = {};
    document.querySelectorAll<HTMLInputElement>(`details[data-way="${kind}"] input`).forEach(i => { if (i.value.trim()) body[i.id.slice(3)] = i.value.trim(); });
    await api(`/api/remote/${kind}/on`, { method: "POST", body });
    await viewRemote();
  }),
  raOff: el => guard(async () => {
    const { k, url, n } = el.dataset, here = !!url && location.origin === new URL(url).origin;
    // Away from home there's no way back in without it, so it's asked also where only deleting is. Whether this page came by it isn't
    // always known: Pangolin's address can be left out, a tunnel can have two, and there's none to go by while it's starting
    if (!askAnyway(here ? `Turn off ${n}? You're using it right now: this page stops working as soon as it's off, so be somewhere you can reach OneNAS at home. You'd have to connect it again to use it later.`
      : `Turn off ${n}? If you opened this page through it, it stops working as soon as it's off, so be somewhere you can reach OneNAS at home. You'd have to connect it again to use it later.`)) return;
    await api(`/api/remote/${k}/off`, { method: "POST" });
    toast(`${n} is off`);
    await viewRemote();
  }),
  raLinks: el => guard(async () => { await api("/api/remote/links", { method: "POST", body: { kind: el.dataset.k } }); toast("Alerts and links use that address now"); await viewRemote(); }),
};
