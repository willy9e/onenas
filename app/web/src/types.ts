import type { AskAction, AskApplied } from "./api-types";
import type { SettingValues } from "./settings-types";
// Types the browser code shares. The shapes of the server's main replies come from
// app/onenas/schemas.py (generated into api-types.ts, and checked against real replies in the
// tests). The rest below are replies not yet in schemas.py, and the page's own types.
export type * from "./api-types";
import type { PrefValues } from "./prefs-types";

export type ISODate = string;           // "2026-12-21"
export type ISOTime = string;           // "2026-12-21T15:03:00+00:00"


export interface Me { name: string; role: "owner" | "viewer" | "editor"; folders: string[]; owner: boolean; home?: string | null }

export interface Config {
  update_available?: boolean;
  update_latest?: string;
  version?: string;
  setup_done?: boolean;
  has_password?: boolean;
  doc_types?: string[];
  doc_type_groups?: { label: string; types: string[] }[];
  vision_mode?: string;
  categories: string[];
  immich?: boolean;
  immich_url?: string;
  media_tabs?: string;
  music_menu?: boolean;
  library_menu?: boolean;
  pictures?: boolean;
  move_waiting?: boolean;
  hold?: boolean;
  thumb_exts?: string[];
  me?: Me;
  inbox?: string;
  alerts?: boolean;
  /** Installed add-ons, whose web.js the page loads */
  addons?: { id: string; name: string; version: string }[];
  /** This account's interface options (prefs.ts), and what the owner locked on it */
  ui?: PrefValues;
  ui_locked?: Record<string, unknown>;
  /** Other volumes indexed as top-level folders (Settings → Drives & folders) */
  drives?: string[];
}





/** /api/settings */
export interface SettingsState {
  values: SettingValues; setup_done: boolean; has_password: boolean; version: string; data_root: string; embed_dim: number;
  doc_types: string[]; top_folders: string[];
}


/** `same_folder`: the other accounts that have this one's private folder too (Ann and "Ann." from before that was refused) */
export interface Account { id: number; name: string; role: "viewer" | "editor"; folders: string[]; disabled: boolean; created_at: ISOTime; last_login: ISOTime | null; signed_in?: number; same_folder?: string[] }
export interface Share { id: number; url: string | null; path: string; is_dir: boolean; note: string; download: boolean; created_at: ISOTime; created_by: string; expires_at: ISOTime | null; revoked_at: ISOTime | null; views: number; last_used: ISOTime | null; live: boolean; stopped?: string }
export interface Passkey { id: number; name: string; rp_id: string; created_at: ISOTime; last_used: ISOTime | null }
export interface Session { id: string; ip: string | null; agent: string | null; created: ISOTime; last_seen: ISOTime; current: boolean; who?: string }
export interface ActivityRow { id: number; at: ISOTime; kind: string; detail: string; ip: string | null; agent: string | null; who: string }
export interface SimilarGroup { best: number; bytes_saved: number; photos: { id: number; path: string; name: string; sharp: number; px: number | null; size: number; sensitive?: boolean; live_id?: number }[] }
/** `folder`: the one a question was asked about, with "Only in <folder>" */
export interface ChatMsg { role: "user" | "assistant"; content: string; folder?: string; pending?: boolean; error?: string; action?: AskAction; request?: string; applied?: AskApplied; undone?: boolean; sources?: { n: number; id: number; title: string; path: string; amount?: number | null; date?: string | null }[]; totals?: AskTotals; photos?: AskPhoto[] }
/** A photo Ask found by what's in it */
export interface AskPhoto { id: number; name: string; kind: string | null; sensitive?: boolean | null; live_id?: number }
export interface AskTotals { words: string[]; years: number[]; days?: [string, string][]; n: number; sum: number; by_year: Record<string, number>; capped: boolean; items: { id: number; title: string; amount: number; date: string | null; n?: number }[] }

/** The element a click with data-act came from. Buttons, links, inputs and selects all arrive here, so
 *  it's typed as an input: dataset works on all of them, value/checked/files only matter for inputs. */
export type ActEl = HTMLInputElement;
export type Action = (el: ActEl, e: Event) => unknown;
export type Actions = Record<string, Action>;
export type Params = Record<string, string>;
/** One line of /api/ask's streamed answer */
export interface AskChunk { photos?: AskPhoto[]; sources?: ChatMsg["sources"]; totals?: AskTotals; t?: string; error?: string; done?: boolean }
/** /api/locked/list: what's inside a locked folder (it isn't indexed, so these are plain files) */
export interface LockedFile { name: string; path: string; size: number; mtime: number; ext: string }
export interface LockedList { folders: { name: string; mtime: number }[]; files: LockedFile[] }
/** /api/fs/move and /api/fs/trash. `missing`: how many of them weren't there (any more); not sent when all were */
export interface FsResult { moved?: number; trashed?: number; missing?: number; errors: string[] }
/** A count or byte total straight from SQL (a big sum can arrive as a string) */
export type SqlNum = number | string;
/** /api/config-backup/preview: what loading a settings file would do */
export interface CfgCount { in_file: number; add?: number; /** With Replace: how many are here now, and go */ here?: number; /** The add-on the file's need, when it isn't added here: none of them is loaded */ needs?: string }
export interface ConfigPlan {
  made: string | null; onenas: string | null; replace: boolean; has_secrets: boolean; secrets_opened: boolean;
  settings: { in_file: number; change: string[]; skipped: string[] };
  rules: CfgCount; saved_searches: CfgCount; properties: CfgCount; playlists: CfgCount; review_views: CfgCount; play_positions: CfgCount;
  files_found: { of: number; found: number }; browser: boolean;
}
/** A passkey ceremony's options as the server sends them: the binary parts are base64url text */
export type B64 = string;
export interface CreationOptionsJSON extends Omit<PublicKeyCredentialCreationOptions, "challenge" | "user" | "excludeCredentials"> {
  challenge: B64; user: Omit<PublicKeyCredentialUserEntity, "id"> & { id: B64 }; excludeCredentials?: (Omit<PublicKeyCredentialDescriptor, "id"> & { id: B64 })[];
}
export interface RequestOptionsJSON extends Omit<PublicKeyCredentialRequestOptions, "challenge" | "allowCredentials"> {
  challenge: B64; allowCredentials?: (Omit<PublicKeyCredentialDescriptor, "id"> & { id: B64 })[];
}
