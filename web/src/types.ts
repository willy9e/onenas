import type { SettingValues } from "./settings-types";
// What OneNAS's API sends back, as the browser code uses it. These mirror the Python routes in
// app/onenas/*.py; a field is optional when some routes leave it out. They aren't checked at run
// time, so when a route changes, change its type here and let the compiler find every use.

export type ISODate = string;           // "2026-12-21"
export type ISOTime = string;           // "2026-12-21T15:03:00+00:00"

/** A file OneNAS has indexed. Lists send some of these fields; a file's details send most. */
export interface Item {
  id: number;
  path: string;
  name: string;
  ext?: string | null;
  kind?: string | null;
  size?: number | null;
  mtime?: ISOTime | null;
  title?: string | null;
  summary?: string | null;
  category?: string | null;
  tags?: string[];
  /** For a Live Photo: the id of its video half */
  live_id?: number | null;
  status?: string;
  hash?: string | null;
  locked?: boolean;
  doc_type?: string | null;
  correspondent?: string | null;
  amount?: number | string | null;
  doc_date?: ISODate | null;
  expires?: ISODate | null;
  ocr_source?: string | null;
  snippet?: string | null;
  score?: number;
  // a file's details
  meta?: Record<string, unknown> | null;
  error?: string | null;
  mime?: string | null;
  ocr_state?: string | null;
  ocr_error?: string | null;
  text_preview?: string | null;
  text_len?: number | null;
  copies?: { id: number; path: string }[];
  /** The searchable PDF OneNAS made from this file, and where the original went */
  conversion?: { id: number; original: string; at: ISOTime } | null;
  suggestion?: Suggestion | null;
  has_thumb?: boolean;
  // Coming up
  days_left?: number;
  source?: "document" | "inventory" | "lease";
  what?: string;
  label?: string;
  warn_days?: number;
  property_id?: number;
  unit_id?: number;
  inventory_id?: number;
  file_id?: number | null;
  // music
  artist?: string | null;
  album?: string | null;
  track_artist?: string | null;
  track?: string | null;
  length?: string | null;
  year?: string | null;
  genre?: string | null;
  position?: number;
  duration?: number | null;
}

export interface Me { name: string; role: "owner" | "viewer" | "editor"; folders: string[]; owner: boolean }

export interface Config {
  update_available?: boolean;
  update_latest?: string;
  version?: string;
  setup_done?: boolean;
  has_password?: boolean;
  doc_types?: string[];
  vision_mode?: string;
  categories: string[];
  immich?: boolean;
  immich_url?: string;
  media_tabs?: string;
  music_menu?: boolean;
  thumb_exts?: string[];
  me?: Me;
  inbox?: string;
  alerts?: boolean;
}

export interface Suggestion {
  id: number;
  item_id: number;
  from_path: string;
  to_path: string;
  new_name?: string | null;
  confidence?: number | null;
  reason?: string | null;
  status: string;
  created_at?: ISOTime;
  decided_at?: ISOTime | null;
  error?: string | null;
  rule_id?: number | null;
  rule_name?: string | null;
  source?: string | null;
  item?: Item;
  [k: string]: unknown;
}

export interface SavedSearch { id: number; name: string; params: Record<string, string>; watch?: boolean }

export interface SearchResult { results: Item[]; total: number; mode?: string; note?: string | null; corrected?: string | null; original?: string; photos?: Photo[] }

/** A photo or video in Immich. One opened from the map starts with only id and url; the rest is fetched. */
export interface Photo {
  id: string; url: string; name?: string | null; type?: "IMAGE" | "VIDEO" | string | null; taken?: string | null; duration?: string | null;
  /** A Live Photo: the id of its video clip (null while it's being looked up) */
  live?: string | null;
  checksum?: string | null; place?: string; camera?: string; lens?: string; settings?: string; dims?: string; bytes?: number; people?: string[];
  caption?: string | null;
}

/** A setting's value as /api/settings sends it: secrets come as {set: true}, never their text. */
export type SettingValue = string | number | boolean | null | string[] | { set: boolean };
/** /api/settings */
export interface SettingsState {
  values: SettingValues; setup_done: boolean; has_password: boolean; version: string; data_root: string; embed_dim: number;
  doc_types: string[]; top_folders: string[];
}

export interface Property {
  id: number; name: string; address?: string | null; folders: string[]; keywords: string[];
  /** Filled in by the list: documents found, this year's amounts and the next date coming up */
  n?: number; year_total?: number; next_date?: string | null; year?: number;
}

export interface Unit {
  id: number; property_id: number; name: string; tenant: string; rent: number | string | null; deposit: number | string | null;
  lease_start: ISODate | null; lease_end: ISODate | null; lease_item_id: number | null; notes: string;
  days_left?: number | null; ending?: boolean; document?: string; path?: string;
}

export interface InventoryItem {
  id: number; name: string; category: string; room: string; brand: string; model: string; serial: string;
  purchased: ISODate | null; price: number | string | null; warranty_until: ISODate | null; notes: string;
  files: number[]; file_rows: Item[];
}

export interface Account { id: number; name: string; role: "viewer" | "editor"; folders: string[]; disabled: boolean; created_at: ISOTime; last_login: ISOTime | null; signed_in?: number }
export interface Share { id: number; url: string | null; path: string; is_dir: boolean; note: string; download: boolean; created_at: ISOTime; created_by: string; expires_at: ISOTime | null; revoked_at: ISOTime | null; views: number; last_used: ISOTime | null; live: boolean }
export interface Passkey { id: number; name: string; rp_id: string; created_at: ISOTime; last_used: ISOTime | null }
export interface Session { id: string; ip: string | null; agent: string | null; created: ISOTime; last_seen: ISOTime; current: boolean; who?: string }
export interface ActivityRow { id: number; at: ISOTime; kind: string; detail: string; ip: string | null; agent: string | null; who: string }
export interface TrashEntry { path: string; from: string; folder: boolean; files?: number; bytes: number; at: ISOTime; empties?: ISOTime }
export interface Playlist { id: number; name: string; n: number; cover: number | null }
export interface Album { artist: string; album: string; n: number; year: string | null; cover: number | null }
export interface SimilarGroup { best: number; bytes_saved: number; photos: { id: number; path: string; name: string; sharp: number; px: number | null; size: number }[] }
export interface ChatMsg { role: "user" | "assistant"; content: string; pending?: boolean; error?: string; sources?: { n: number; id: number; title: string; path: string; amount?: number | null; date?: string | null }[]; totals?: AskTotals }
export interface AskTotals { words: string[]; years: number[]; n: number; sum: number; by_year: Record<string, number>; capped: boolean; items: { id: number; title: string; amount: number; date: string | null; n?: number }[] }

/** The element a click with data-act came from. Buttons, links, inputs and selects all arrive here, so
 *  it's typed as an input: dataset works on all of them, value/checked/files only matter for inputs. */
export type ActEl = HTMLInputElement;
export type Action = (el: ActEl, e: Event) => unknown;
export type Actions = Record<string, Action>;
export type Params = Record<string, string>;
export interface Sidebar {
  ai_ok: boolean; version: string;
  disk: { used: number; total: number } | null;
  backup: { state: string; label: string; day?: string; time?: string; verified?: { ok: boolean; at: string | null } };
}
/** One line of /api/ask's streamed answer */
export interface AskChunk { sources?: ChatMsg["sources"]; totals?: AskTotals; t?: string; error?: string; done?: boolean }
/** /api/suggestions/groups */
export interface SuggestionGroup { key: string | null; n: number; avg_conf: number; examples: string[] }
export interface SuggestionGroups { total: number; groups: SuggestionGroup[] }
/** /api/drives */
export interface Drive { name: string; device: string; type: string; serial: string; size: number | null; temp: number | null; hours: number | null; wear?: number; status: string; notes: string[] }
export interface DriveHealth { online: boolean; drives: Drive[]; checked?: string | null; note?: string | null }
/** /api/facets: how many files have each value */
export interface FacetRow<V = string> { v: V; n: number }
export interface Facets { kind: FacetRow[]; category: FacetRow[]; doc_type: FacetRow[]; correspondent: FacetRow[]; tag: FacetRow[]; year: FacetRow<number>[] }
/** /api/photos (a search) and /api/photos/timeline (a page of the timeline) */
export interface PhotoSearch { enabled: boolean; results: Photo[]; error?: string }
export interface PhotoPage { enabled?: boolean; items: Photo[]; next?: number | null; error?: string }
/** /api/browse */
export interface BrowseFolder { name: string; files: number; bytes: number; mtime: ISOTime | null; locked?: boolean }
export interface BrowseResult { path: string; folders: BrowseFolder[]; files: Item[] }
/** /api/locked/list: what's inside a locked folder (it isn't indexed, so these are plain files) */
export interface LockedFile { name: string; path: string; size: number; mtime: number; ext: string }
export interface LockedList { folders: { name: string; mtime: number }[]; files: LockedFile[] }
/** /api/fs/move and /api/fs/trash */
export interface FsResult { moved?: number; trashed?: number; errors: string[] }
/** /api/moves: one file moved or renamed (a bulk rename's moves share a batch) */
export interface Move { id: number; suggestion_id: number | null; item_id: number | null; from_path: string; to_path: string; moved_at: ISOTime; undone_at: ISOTime | null; batch: string | null }
/** /api/stats */
export interface Stats {
  status: { status: string; n: number }[]; categories: { category: string; n: number }[]; kinds: { kind: string; n: number; bytes: number | string }[];
  totals: { n: number; bytes: number | string }; pending: number; errors: { path: string; error: string | null }[];
  state: Record<string, string | null>; categories_all: string[]; immich: boolean; due_30: number; missing_details: number;
}
/** /api/intake */
export interface Intake {
  online: boolean; inbox: string; in_inbox: number; auto_file: boolean; mail_enabled: boolean; mail_last: string | null; mail_error: string | null;
  mail_recent: { sender: string; subject: string; files: string[]; at: ISOTime }[]; mail_emails: number; mail_files: number;
  ocr: Record<string, number>; pdf_unchecked: number;
}
/** /api/backups */
export interface BackupFile { file: string; day: string; time: string; bytes: number }
export interface Backups {
  online: boolean; status: { state?: string; message?: string; at?: string } | null; files: BackupFile[]; count: number; total_bytes: number; keep: number; hour: string; dir: string; verify_days: number;
  verify: { ok: boolean; file?: string; at: string; items?: number; message?: string } | null;
}
/** What a "Test connection" button gets back */
export interface TestResult { ok: boolean; message: string }
/** /api/properties/{id}: a property's documents for a year, sorted into buckets */
export interface PropertyYear { year: number; n: number; total: number; by: Record<string, number> }
export interface PropertyBucket { key: string; label: string; n: number; total: number; items: Item[] }
export interface PropertyDetail {
  property: Property; year: number | null; years: PropertyYear[]; buckets: PropertyBucket[]; upcoming: Item[]; total: number; labels: Record<string, string>;
}
/** /api/properties/{id}/report: the year by Schedule E line */
export interface ReportLine { line: string; label: string; kind: "income" | "expense"; total: number; items: Item[] }
export interface PropertyReport {
  property: Property; year: number; lines: ReportLine[]; income: number; expenses: number; net: number; no_amount: Item[]; unsorted: Item[]; documents: number;
}
/** /api/map/points: geotagged Immich photos and NAS files */
export interface MapPhoto { id: string; lat: number; lon: number; place: string }
export interface MapFile { id: number; lat: number; lon: number; name: string; kind: string; folder: string; track?: [number, number][] }
export interface MapPoints { immich: MapPhoto[]; files: MapFile[]; immich_error: string | null }
/** A count or byte total straight from SQL (a big sum can arrive as a string) */
export type SqlNum = number | string;
/** /api/analytics */
export interface FoundBackup { kind: string; name: string; path: string; bytes: number; files: number; last: number | null; snapshots?: number; status: "good" | "warning" | "serious" | null }
export interface VolumeScan {
  at: string; seconds: number; whole_volume: boolean; truncated: boolean; disk: { total: number; free: number; used: number } | null;
  groups: { name: string; bytes: number }[]; folders: { path: string; bytes: number; files: number }[]; backups: FoundBackup[];
  recycle: number; thumb_cache: number; files: number;
}
export interface FilesBytes { files: SqlNum; bytes: SqlNum }
export interface IndexStats {
  totals: FilesBytes; kinds: (FilesBytes & { kind: string })[]; exts: (FilesBytes & { ext: string })[];
  folders: (FilesBytes & { path: string })[]; subfolders: (FilesBytes & { path: string })[]; years: (FilesBytes & { year: number })[];
  largest: { id: number; path: string; name: string; kind: string; size: number }[]; categories: (FilesBytes & { category: string })[];
  cameras: (FilesBytes & { camera: string; raw: SqlNum })[];
  cleanup: { duplicates: FilesBytes; old: FilesBytes; installers: FilesBytes; big_videos: FilesBytes };
  history: { day: string; used: SqlNum; total: SqlNum }[];
}
export interface Analytics { index: IndexStats; volume: VolumeScan | null; running: boolean; backup_warn_days: number; groups: string[] }
/** Downloading a model onto the Ollama computer */
export interface ModelPull { status: string; pct: number; error: string | null; done: boolean }
/** A filing rule (/api/rules) */
export interface Rule {
  id: number; name: string; enabled: boolean; field: "any" | "name" | "path" | "text"; match_type: "contains" | "regex" | "ext"; pattern: string;
  set_category: string | null; add_tags: string[]; target_folder: string | null; priority: number; created_at: ISOTime;
}
/** /api/music/artists */
export interface Artist { artist: string; n: number; albums: number; cover: number | null }
/** /api/music/playlists/{id} */
export interface PlaylistDetail { id: number; name: string; tracks: Item[] }
/** /api/config-backup/preview: what loading a settings file would do */
export interface CfgCount { in_file: number; add?: number }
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
/** /api/suggestions: one waiting in Review, with what's known about its file */
export interface QueueRow {
  id: number; item_id: number; from_path: string; to_path: string; reason: string | null; confidence: number; status: string;
  summary: string | null; category: string | null; tags: string[]; size: number | null; ext: string | null; kind: string | null; correspondent: string | null; doc_type: string | null;
}
/** /api/suggestions/history: a decision, and whether it can still be undone */
export interface HistoryRow {
  id: number; item_id: number; from_path: string; to_path: string; status: string; error: string | null; decided_at: ISOTime | null; confidence: number | null;
  ext: string | null; kind: string | null; move_id: number | null; undone_at: ISOTime | null; has_pending: boolean; can_undo: boolean;
}
export interface BulkResult { done: number[]; failed: { id: number; error: string }[] }
/** A saved Review view: the filters it sets */
export interface ReviewView { name: string; by?: string; min?: number; max?: number; kind?: string; src?: string; q?: string }
/** /api/duplicates */
export interface DupeGroup { hash: string; copies: number; size: number; wasted: number; files: { id: number; path: string; mtime: ISOTime | null; ext: string | null; kind: string | null }[] }
