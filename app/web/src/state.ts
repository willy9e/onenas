import type { Due } from "./api-types";
import { $, ls } from "./dom";
import type { PrefValues } from "./prefs-types";
import type { Apps, Addons, FilesOffsite, ImportState, Storage } from "./api-types";
import type { Account, ActivityRow, Backups, ChatMsg, VersionsSummary, Config, ConfigPlan, DriveHealth, DupeGroup, Item, Passkey, Photo, PlaylistDetail, ReviewView, Rule, SavedSearch, Session, SettingsState, Share, SimilarGroup, HistoryRow, TrashEntry } from "./types";

// Everything the page remembers between clicks. Fields the app fills in as it goes are optional.

export interface ReviewState {
  by: string; min: number; max: number; kind: string; src: string; q: string; key: string | null; tab: "queue" | "history";
}
export interface ReviewHistory { status: string; q: string; rows: HistoryRow[]; offset: number; total?: number; sel?: Set<number> }
export interface PlayerState { queue: Item[]; i: number; cur?: Item; shuffle?: boolean; orig?: Item[]; saved?: number; kept?: number; long?: boolean; resumeAt?: number | null; book?: boolean; sleep?: ReturnType<typeof setTimeout> }
export interface ScanPage { id: string; w: number; h: number; corners: [number, number][]; found: boolean; rotate: number }
export interface ScanState { pages: ScanPage[]; cur: number; color: boolean; look?: string; name?: string }
export interface PaletteState { i: number; items: PaletteEntry[]; files: Item[]; q: string; t?: ReturnType<typeof setTimeout> }
export interface PaletteEntry { label: string; sub?: string; hint: string; ic: string; run: () => unknown }
export interface ActivityState { kind: string; q: string; offset: number; d?: { rows: ActivityRow[]; total: number; failed_7d: number } }
/** /api/updates (and /api/updates/check, which adds `check`) */
export interface UpdateState {
  current?: string; latest?: string; available?: boolean; notes?: string; checked?: string | null; error?: string;
  system?: { auto: boolean; done: string | null; state: string | null; message: string; at: string | null };
  updater_online?: boolean; log?: string; repo?: string; branch?: string; auto_check?: string; deployed?: string;
  status?: { state?: string; message?: string; tag?: string } | null;
  check?: { ok: boolean; message?: string; latest?: string } | null;
}
export interface SecurityState { twofa: boolean; recovery_left: number; sessions: Session[] }
export interface PasskeyState { usable: boolean; here: string; passkeys: Passkey[] }
export interface ResetSetup { email: string; pending: string | null; can_send: boolean; smtp: { host: string; port: number; user: string; from: string }; twofa: boolean }
export interface OffsiteState { configured: boolean; kind: string; status: { state: string; message: string; at: string; kept?: number } | null; last: string | null; kinds: Record<string, string>; newest_local: string | null }
export interface ConfigFileState { text: string; name: string; replace: boolean; phrase?: string; plan?: ConfigPlan }
/** A cloud drive OneNAS copies onto the NAS, and how its last copy went (`more`: its time was up before it was through, and
 *  the next one goes on with the rest) */
export interface CloudDrive {
  name: string; type: string; folder: string | null; dest: string | null; label: string;
  status: { ok: boolean; at: string; copied?: number; error?: string; more?: boolean; part?: string[]; cut?: boolean } | null;
}
/** /api/connections */
export interface ConnectionsState {
  calendar_url: string; ha_url: string; ha_yaml: string; transcripts: Record<string, number>; captions: number;
  cloud: CloudDrive[]; cloud_running: boolean; notify_error: string; notify_enabled: boolean; has_rclone: boolean; has_ffmpeg: boolean;
}
export interface ShareTarget { item_id?: number; path?: string; label: string }

export interface State {
  cfg: Config;
  params: Record<string, string>;
  results: Item[];
  total: number;
  offset?: number;
  sel: Set<number>;
  selecting: boolean;
  layout: string;
  saved: SavedSearch[];
  pending: number;
  due?: number;
  dueCounts?: Record<string, number>;
  folders: string[] | null;
  byId: Map<number, Item>;
  current?: Item;
  cleanup?: (() => void) | null;
  browsePath?: string;
  locked?: string[];
  // pages
  rv: ReviewState;
  rvh?: ReviewHistory;
  rvViews?: ReviewView[];
  dupes: Record<string, DupeGroup>;
  rules: Record<string, Rule>;
  rulesList: Rule[];
  st?: SettingsState;
  step?: string;
  wizard?: boolean;
  upd?: UpdateState;
  updStart?: number;
  updPct?: number;
  updLogOpen?: boolean;
  conn?: ConnectionsState;
  bk?: Backups | null;
  verSum?: VersionsSummary | null;
  xs?: Addons | null;
  offf?: FilesOffsite | null;
  offNights?: string[];
  hl?: DriveHealth | null;
  stor?: Storage | null;
  /** Settings → Menu or Pages when the owner is editing another account's */
  prefTarget?: { id: number; name: string; prefs: PrefValues; locked: Record<string, unknown> } | null;
  apps?: Apps | null;
  imp?: ImportState | null;
  photoList: Photo[];
  chat: ChatMsg[];
  asking?: boolean;
  askFolder?: string;
  askVisited?: boolean;
  player?: PlayerState | null;
  muList: Item[];
  muPl?: PlaylistDetail;
  muCont: Item[];
  plPending: number[];
  pal?: PaletteState | null;
  act: ActivityState;
  sec?: SecurityState;
  pk?: PasskeyState;
  rs?: ResetSetup;
  accts: Account[];
  links: Share[];
  shTarget?: ShareTarget;
  off?: OffsiteState;
  cfgFile?: ConfigFileState | null;
  scan?: ScanState | null;
  cal?: { y: number; m: number };
  calEvents: Due[];
  anPoll?: ReturnType<typeof setTimeout>;
  sim: SimilarGroup[];
  trash: TrashEntry[];
  trashSel: Set<number>;
  [k: `_${string}`]: unknown;
}

export const S: State = {
  cfg: { categories: [] }, params: {}, results: [], total: 0, sel: new Set(), selecting: false, layout: ls("layout") || "list",
  saved: [], pending: 0, folders: null, byId: new Map(), photoList: [],
  chat: [], muList: [], muCont: [], plPending: [], links: [], accts: [], calEvents: [],  sim: [], trash: [], trashSel: new Set(),
  rulesList: [], dupes: {}, rules: {},
  act: { kind: "", q: "", offset: 0 },
  rv: { by: "to", min: 0, max: 1, kind: "", src: "", q: "", key: null, tab: "queue" },
};

export const view = () => $("#view");

let page = "", opened = 0, address = "";
/** While a page loads, the one before is still on the screen, and can be pressed: its address, and what it starts with */
let before: { address: string; first: Element | null } | null = null;
const stillBefore = () => before !== null && view().firstElementChild === before.first;
/** render() says which page it opens (router.ts), and when that one has come */
export const opening = (name: string) => {
  before = { address: before && stillBefore() ? before.address : address, first: view().firstElementChild };
  address = location.hash; page = name; opened++;
};
export const arrived = () => { before = null; };
/** For a page that asks the NAS for something before it draws. Called first, with the page's own name; what comes back says,
 *  once the answers are in, whether that page is still the one that's open. Drawn without asking, a page left while it
 *  loaded covers the one opened since, and what it leaves in S belongs to another page than the one on the screen. */
export const onPage = (...names: string[]) => { const n = opened; return () => n === opened && names.includes(page); };
/** For what a button brings once the NAS has answered: its page drawn again, the player, a book. Called as it's pressed; what comes back
 *  says whether the same address is still open. The page's name wouldn't do there: the next album or PDF is a page of the same name.
 *  Pressed on a page that was left already, while the next one loads, it's that page's address that counts: the one in the bar is the
 *  next one's, and Delete led away from there to the list of what was deleted. Not for what comes up over whichever page is open (a
 *  film, a book, a box to pick in: `over`). That was asked for last, and nothing else has been opened since: it comes. */
export const sameAddress = (over?: "over") => { const at = !over && before && stillBefore() ? before.address : location.hash; return () => location.hash === at; };
