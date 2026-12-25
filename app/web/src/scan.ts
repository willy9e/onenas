import type { ScanState } from "./state";
import type { Actions } from "./types";
import { $, $maybe, api, esc, fmtDate, guard, icon, need, noAnswer, toast } from "./dom";
import { S, onPage, view } from "./state";
import { pref, scanName } from "./prefs";
import { toSignIn } from "./signed-out";

/** The scan in progress (one is started when there isn't one). It has a name once somebody typed one, and a look once
 *  somebody chose one. Until then both boxes are filled in from Scan's options as they're drawn: the next scan is started
 *  as soon as one is saved, so in an app that stays open a {date} filled in here would be the day of the scan before, and
 *  a look that was changed in the options since would only count for the scan after it. */
export const scanState = (): ScanState => S.scan ??= { pages: [], cur: -1, color: false };
const look = (sc: ScanState) => sc.look ?? pref("scan.color");

export async function viewScan() {
  scanState();
  view().innerHTML = `<div class="scanwrap"><div class="toolbar"><h2 style="margin:0">Scan</h2><span class="muted small">Pages go into <code>${esc(S.cfg.inbox || "Scans")}</code> as one PDF, made searchable and filed like anything else there.</span></div>
    <div id="scanbody"></div>
    <input type="file" id="scanCam" accept="image/*" capture="environment" hidden><input type="file" id="scanPick" accept="image/*" multiple hidden></div>`;
  scanRender();
}

export function scanRender() {
  const sc = scanState(), b = $("#scanbody"); if (!b) return;
  const p = sc.pages[sc.cur];
  if (!sc.pages.length) {
    b.innerHTML = `<div class="scanempty"><div class="scanico">${icon("camera")}</div><p>Lay the page on a darker surface, fill the screen with it, and take the photo straight on. OneNAS finds the edges and flattens it.</p>
      <div class="row wrap" style="justify-content:center"><button class="primary" data-act="scanCam">${icon("camera")} Take a photo</button><button data-act="scanPick">Choose photos</button></div></div>`;
    return;
  }
  const pts = p.corners.map(([x, y]) => [x * p.w, y * p.h]);
  b.innerHTML = `<div class="scanstage" style="aspect-ratio:${p.w}/${p.h}"><img src="/api/capture/page/${p.id}" alt="Page ${sc.cur + 1}" draggable="false">
      <svg viewBox="0 0 ${p.w} ${p.h}" id="scansvg"><polygon points="${pts.map(q => q.join(",")).join(" ")}"/>
        ${pts.map((q, i) => `<circle cx="${q[0]}" cy="${q[1]}" r="${Math.max(p.w, p.h) / 34}" data-i="${i}" tabindex="0" role="slider" aria-label="Corner ${i + 1}"/>`).join("")}</svg></div>
    <div class="small muted scanhint">${p.found ? "Drag the corners if they're not on the page's edges." : "Couldn't find the page's edges: drag the corners onto them."}</div>
    <div class="row wrap scanbtns"><button class="sm" data-act="scanRot">↻ Turn</button><button class="sm" data-act="scanDel">Remove page</button>
      <span class="right row"><button class="sm" data-act="scanCam">${icon("camera")} Add a page</button></span></div>
    <div class="scanstrip">${sc.pages.map((q, i) => `<button class="${i === sc.cur ? "on" : ""}" data-act="scanGo" data-i="${i}"><img src="/api/capture/page/${q.id}" alt="" style="transform:rotate(${q.rotate || 0}deg)"><span>${i + 1}</span></button>`).join("")}</div>
    <div class="card scansave"><div class="grid2"><div class="field"><label>Name</label><input id="scanName" value="${esc(sc.name ?? scanName())}" placeholder="Scan ${fmtDate(Date.now())}"></div>
      <div class="field"><label>Look</label><select id="scanColor">${[["bw", "Clean black and white (best for text)"], ["gray", "Grayscale"], ["color", "Color, as photographed"]].map(([v, l]) => `<option value="${v}" ${look(sc) === v ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
      <div class="row"><span class="muted small">${sc.pages.length} page${sc.pages.length === 1 ? "" : "s"}</span><button class="primary right" data-act="scanSave">Save PDF</button></div></div>`;
  scanDrag();
}

export function scanDrag() {
  const svg = $maybe<SVGSVGElement>("#scansvg"), sc = scanState(), p = sc.pages[sc.cur]; if (!svg || !p) return;
  let drag: number | null = null;
  const at = (e: PointerEvent): [number, number] => { const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY; const q = pt.matrixTransform(need(svg.getScreenCTM(), "The page").inverse());
    return [Math.min(1, Math.max(0, q.x / p.w)), Math.min(1, Math.max(0, q.y / p.h))]; };
  const draw = () => { const pts = p.corners.map(([x, y]) => [x * p.w, y * p.h]);
    svg.querySelector("polygon")?.setAttribute("points", pts.map(q => q.join(",")).join(" "));
    svg.querySelectorAll("circle").forEach((c, i) => { c.setAttribute("cx", String(pts[i][0])); c.setAttribute("cy", String(pts[i][1])); }); };
  svg.addEventListener("pointerdown", e => { const c = (e.target as Element).closest<SVGCircleElement>("circle"); if (!c) return; drag = Number(c.dataset.i); svg.setPointerCapture(e.pointerId); e.preventDefault(); });
  svg.addEventListener("pointermove", e => { if (drag === null) return; p.corners[drag] = at(e); draw(); });
  svg.addEventListener("pointerup", () => { drag = null; });
  svg.addEventListener("keydown", e => { const c = (e.target as Element).closest<SVGCircleElement>("circle"); if (!c) return; const i = Number(c.dataset.i), d = e.shiftKey ? 0.02 : 0.005;
    const m = ({ ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, -d], ArrowDown: [0, d] } as Record<string, [number, number]>)[e.key]; if (!m) return; e.preventDefault();
    p.corners[i] = [Math.min(1, Math.max(0, p.corners[i][0] + m[0])), Math.min(1, Math.max(0, p.corners[i][1] + m[1]))]; draw(); });
}

/** The photos that were read before the connection broke are shown as pages too: unseen, they'd be picked again, and be in the PDF twice */
export const scanUpload = (files: File[]) => scanRead(files).catch((e: unknown) => { scanRender(); throw e; });

async function scanRead(files: File[]) {
  const sc = scanState();
  for (const f of files) {
    toast(`Reading ${files.length > 1 ? "photos" : "the photo"}…`, 1500);
    const r = await fetch("/api/capture/page", { method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: f }).catch(noAnswer);
    if (r.status === 401) { await toSignIn(r); return; }
    if (!r.ok) { let m = "Couldn't read that photo"; try { m = ((await r.json()) as { detail?: string }).detail || m; } catch { } toast(m, 4000); continue; }
    const d = (await r.json()) as { id: string; width: number; height: number; corners: [number, number][]; found: boolean };
    const whole: [number, number][] = [[0, 0], [1, 0], [1, 1], [0, 1]];
    sc.pages.push({ id: d.id, w: d.width, h: d.height, corners: pref("scan.enhance") ? d.corners : whole, found: pref("scan.enhance") ? d.found : true, rotate: 0 });
    sc.cur = sc.pages.length - 1;
  }
  scanRender();
  if (!pref("scan.multipage") && sc.pages.length) await saveScan(null);     // Scan's options: save each photo right away
}

async function saveScan(el: HTMLInputElement | HTMLButtonElement | null) {
  const sc = scanState(); if (el) { el.disabled = true; el.textContent = "Saving…"; }
  try {
    const r = await api<{ pages: number; path: string; inbox: boolean }>("/api/capture/save", { method: "POST", body: { pages: sc.pages.map(p => ({ id: p.id, corners: p.corners, rotate: p.rotate || 0 })),
      name: ($maybe<HTMLInputElement>("#scanName")?.value ?? sc.name ?? scanName()).trim(), look: $maybe<HTMLSelectElement>("#scanColor")?.value ?? look(sc),
      folder: pref("scan.folder") || undefined, review: pref("scan.review") } });
    S.scan = null; toast(`Saved ${r.pages} page${r.pages === 1 ? "" : "s"} to ${r.path}${r.inbox ? ". OneNAS will make it searchable and suggest where it goes." : ""}`, 5000);
    if (onPage("scan")()) viewScan();                            // another page may be open by now
  } finally { if (el?.isConnected) { el.disabled = false; el.textContent = "Save PDF"; } }
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  scanCam: () => $("#scanCam").click(),
  scanPick: () => $("#scanPick").click(),
  scanGo: el => { scanState().cur = Number(el.dataset.i); scanRender(); },
  scanRot: () => { const p = scanState().pages[scanState().cur]; p.rotate = ((p.rotate || 0) + 90) % 360; toast(`Turned to ${p.rotate}°`, 1200); scanRender(); },
  scanDel: () => { scanState().pages.splice(scanState().cur, 1); scanState().cur = Math.min(scanState().cur, scanState().pages.length - 1); scanRender(); },
  scanSave: el => guard(() => saveScan(el)),
} satisfies Actions;
