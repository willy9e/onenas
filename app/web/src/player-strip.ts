// The film strip: small frames around the place in a video that's being looked for (player.ts), all cut from
// one picture the NAS made ahead (strips.py), so that looking costs no request per frame.
import type { PlayStrip } from "./types";
import { api, esc } from "./dom";
import { toSignIn } from "./signed-out";

export type Strip = PlayStrip & { url: string };

export const clock = (s: number) => { s = Math.max(0, Math.floor(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return `${h ? h + ":" + String(m).padStart(2, "0") : m}:${String(s % 60).padStart(2, "0")}`; };

/** The sheet of a video, once the NAS has it. One that's being made is asked about for a few minutes, as long as that video is the
 *  one in the player. null: there's none to show, and the time stands alone */
export async function loadStrip(id: number, alive: () => boolean): Promise<Strip | null> {
  try {
    const until = Date.now() + 180000;
    while (alive()) {
      const s = await api<PlayStrip>(`/api/play/${id}/strip`);
      if (s.state === "ready") {
        const r = await fetch(`/api/play/${id}/strip.webp`);
        if (r.status === 401) { await toSignIn(r); throw new Error("Please sign in"); }
        if (!r.ok) return null;
        const b = await r.blob();
        return alive() ? { ...s, url: URL.createObjectURL(b) } : null;
      }
      if (s.state !== "making" || Date.now() >= until) return null;
      await new Promise(ok => setTimeout(ok, 5000));
    }
  } catch { /* a strip is an extra: without it the video plays and is searched as ever */ }
  return null;
}

export function dropStrip(s: Strip | null): void { if (s) URL.revokeObjectURL(s.url); }

/** Where in the sheet the frame of a time is, in the sheet's px */
export function cell(s: Strip, t: number): { x: number; y: number } {
  const i = Math.max(0, Math.min(s.count - 1, Math.floor(t / s.step)));
  return { x: (i % s.cols) * s.w, y: Math.floor(i / s.cols) * s.h };
}

/** Fill the row above the time bar: the place in the middle, what's before and after beside it. `at` is how far along the bar it is, 0..1 */
export function paintStrip(el: HTMLElement, s: Strip | null, t: number, total: number, label: string, at: number): void {
  const narrow = innerWidth <= 820, side = narrow ? 88 : 128, each = narrow ? 1 : 2;
  const say = `<span><b>${clock(t)}</b>${label ? `<span class="ellip">${esc(label)}</span>` : ""}</span>`;
  const frame = (f: number, mid: boolean) => {
    if (!s) return "";
    const w = mid ? side * 1.5 : side, k = w / s.w, c = cell(s, f);
    return `<i style="width:${w}px;height:${s.h * k}px;background:url('${s.url}') ${-c.x * k}px ${-c.y * k}px / ${s.cols * s.w * k}px ${Math.ceil(s.count / s.cols) * s.h * k}px no-repeat"></i>`;
  };
  let row = "";
  if (!s) row = `<div class="vpfr mid bare">${say}</div>`;
  else for (let d = -each; d <= each; d++) {
    const f = t + d * s.step;
    if (!d) row += `<div class="vpfr mid" style="width:${side * 1.5}px">${frame(f, true)}${say}</div>`;
    else if (f >= 0 && f < total) row += `<div class="vpfr">${frame(f, false)}</div>`;
  }
  el.innerHTML = `<div class="vprow">${row}</div>`;
  const r = el.firstElementChild as HTMLElement, room = el.clientWidth - r.offsetWidth;
  r.style.marginLeft = `${Math.max(0, Math.min(room, at * el.clientWidth - r.offsetWidth / 2))}px`;
}
