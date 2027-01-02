// Made by app/web/tools/gen_api_types.py from app/nasby/schemas.py. Don't edit by hand:
// change schemas.py and run the script. The tests check real replies against the same shapes.

export interface ArchiveFile {
  path: string;
  size: number | null;
  modified: string | null;
  locked: boolean;
}

/** What's in a compressed file (POST /api/items/{id}/archive). */
export interface ArchiveInside {
  format: string;
  files: ArchiveFile[];
  count: number;
  size: number | null;
  locked: boolean;
  needs_password: boolean;
  cut: boolean;
}

/** An unpacking (POST /api/items/{id}/unpack, GET /api/unpack/{job}). */
export interface UnpackJob {
  id: string;
  item_id: number;
  name: string;
  state: "waiting" | "running" | "done" | "failed" | "cancelled";
  written: number;
  total: number | null;
  files: number;
  path: string | null;
  is_folder: boolean;
  left_out: number;
  error: string | null;
  password: boolean;
}

/** A filing suggestion waiting in Review, as a file's details show it. */
export interface Suggestion {
  id: number;
  to_path: string;
}

/** Another file of a photo: its clip, its RAW, its edit, or the edit's clip. */
export interface PhotoPart {
  kind: "motion" | "raw" | "edit" | "edit_motion";
  id: number;
  name: string;
  size: number | null;
}

export interface Place {
  lat: number;
  lon: number;
}

/** What a photo's file itself says, whatever was set by hand. */
export interface FilesOwn {
  taken: string | null;
  place: Place | null;
  rating: number | null;
}

export interface PhotoDetails {
  set: ("taken" | "place" | "rating")[];
  file: FilesOwn;
}

/** A file Nasby has indexed. Lists send some of these fields; a file's details send most. */
export interface Item {
  ext?: string | null;
  kind?: string | null;
  size?: number | null;
  mtime?: string | null;
  title?: string | null;
  summary?: string | null;
  category?: string | null;
  tags?: string[];
  live_id?: number | null;
  edit_id?: number | null;
  edit_v?: number | null;
  edit_live_id?: number | null;
  photo_details?: PhotoDetails;
  parts?: PhotoPart[];
  place?: string | null;
  favorite?: boolean;
  archived?: boolean;
  status?: string;
  hash?: string | null;
  locked?: boolean;
  doc_type?: string | null;
  correspondent?: string | null;
  amount?: number | null;
  doc_date?: string | null;
  ocr_source?: string | null;
  sensitive?: boolean | null;
  snippet?: string | null;
  score?: number;
  meta?: Record<string, unknown> | null;
  error?: string | null;
  mime?: string | null;
  ocr_state?: string | null;
  ocr_error?: string | null;
  pdf_lock?: string | null;
  text_preview?: string | null;
  text_len?: number | null;
  copies?: Copy[];
  conversion?: Conversion | null;
  suggestion?: Suggestion | null;
  has_thumb?: boolean;
  versions?: number;
  shipping?: ShippingInfo | null;
  damaged?: boolean;
  bucket?: string;
  artist?: string | null;
  album?: string | null;
  track_artist?: string | null;
  track?: string | null;
  length?: string | null;
  year?: string | number | null;
  genre?: string | null;
  position?: number;
  duration?: number | null;
  id: number;
  path: string;
  name: string;
  taken?: string | null;
  state?: string;
  expires?: string | null;
}

/** A dated thing in Coming up: a document's date, or one from an add-on (a warranty or a lease ending). Those aren't files, so their id is null; they open at their link. */
export interface Due {
  ext?: string | null;
  kind?: string | null;
  size?: number | null;
  mtime?: string | null;
  title?: string | null;
  summary?: string | null;
  category?: string | null;
  tags?: string[];
  live_id?: number | null;
  edit_id?: number | null;
  edit_v?: number | null;
  edit_live_id?: number | null;
  photo_details?: PhotoDetails;
  parts?: PhotoPart[];
  place?: string | null;
  favorite?: boolean;
  archived?: boolean;
  status?: string;
  hash?: string | null;
  locked?: boolean;
  doc_type?: string | null;
  correspondent?: string | null;
  amount?: number | null;
  doc_date?: string | null;
  ocr_source?: string | null;
  sensitive?: boolean | null;
  snippet?: string | null;
  score?: number;
  meta?: Record<string, unknown> | null;
  error?: string | null;
  mime?: string | null;
  ocr_state?: string | null;
  ocr_error?: string | null;
  pdf_lock?: string | null;
  text_preview?: string | null;
  text_len?: number | null;
  copies?: Copy[];
  conversion?: Conversion | null;
  suggestion?: Suggestion | null;
  has_thumb?: boolean;
  versions?: number;
  shipping?: ShippingInfo | null;
  damaged?: boolean;
  bucket?: string;
  artist?: string | null;
  album?: string | null;
  track_artist?: string | null;
  track?: string | null;
  length?: string | null;
  year?: string | number | null;
  genre?: string | null;
  position?: number;
  duration?: number | null;
  id: number | null;
  name: string;
  path: string;
  expires: string;
  source: string;
  what: string;
  label: string;
  warn_days: number;
  days_left: number;
  inventory_id?: number;
  reminder_id?: number;
  unit_id?: number;
  property_id?: number;
  file_id?: number | null;
  link?: string;
  icon?: string;
}

/** A postal address read off a label; what it doesn't say is left out. */
export interface Address {
  name?: string;
  company?: string;
  street?: string;
  city?: string;
  state?: string;
  zip?: string;
  country?: string;
}

export interface ShippingInfo {
  carrier: string;
  carrier_name: string;
  number: string;
  url: string | null;
  direct: boolean;
  label: boolean;
  direction: string;
  service?: string;
  weight?: string;
  postage?: number;
  shipped?: string;
  from?: Address;
  to?: Address;
}

export interface Copy {
  id: number;
  path: string;
}

export interface Conversion {
  id: number;
  original: string;
  at: string;
}

export interface SearchResult {
  results: Item[];
  total: number;
  note?: string | null;
  corrected?: string | null;
  original?: string;
}

export interface FacetRow {
  v: string;
  n: number;
}

export interface YearRow {
  v: number;
  n: number;
}

/** How many files have each value, for the filters beside the results. */
export interface Facets {
  kind: FacetRow[];
  category: FacetRow[];
  doc_type: FacetRow[];
  correspondent: FacetRow[];
  tag: FacetRow[];
  year: YearRow[];
}

export interface BrowseFolder {
  name: string;
  files: number;
  bytes: number;
  mtime: string | null;
  locked?: boolean;
  number?: number;
}

export interface BrowseResult {
  path: string;
  folders: BrowseFolder[];
  files: Item[];
  more?: boolean;
  missing?: boolean;
  locked?: boolean;
}

/** A changed file saved over the original (POST /api/fs/replace). */
export interface Saved {
  path: string;
  id: number;
  bytes: number;
  state: string;
}

/** A file added in Browse (POST /api/fs/upload). */
export interface Uploaded {
  path: string;
  bytes: number;
  already?: boolean;
  id: number | null;
}

export interface BackupPart {
  kind: "photo" | "video" | "motion" | "raw" | "edit" | "edit_motion";
  missing: number[];
}

export interface BackupPhoto {
  id: string;
  state: "there" | "send" | "later" | "no";
  why?: string;
  send?: string;
  parts?: BackupPart[];
}

/** Which of a phone's photos the NAS has (POST /api/photos/backup, photo_backup.py). */
export interface PhotoBackup {
  piece: number;
  photos: BackupPhoto[];
}

/** A piece that came (PUT /api/photos/backup/{send}/{kind}/{n}). */
export interface BackupPiece {
  left: number;
  done: boolean;
  items?: number[];
  path?: string;
}

export interface Done {
  ok: boolean;
}

export interface TrashEntry {
  path: string;
  from: string;
  folder: boolean;
  files?: number;
  bytes: number;
  at: string;
  empties?: string;
}

/** The Trash page (GET /api/trash). */
export interface TrashList {
  items: TrashEntry[];
  bytes: number;
  days: number;
  total: number;
  more: number;
}

/** What was put back from the Trash (POST /api/trash/restore). */
export interface PutBack {
  restored: number;
  paths: string[];
  errors: string[];
}

/** What was deleted from the Trash for good (POST /api/trash/delete). */
export interface DeletedForGood {
  deleted: number;
  bytes: number;
  errors: string[];
}

export interface SavedSearch {
  id: number;
  name: string;
  params: Record<string, string>;
  watch?: boolean;
  watch_last_id?: number | null;
  created_at?: string;
}

/** A photo or video in Immich. One opened from the map starts with only id and url. */
export interface Photo {
  id: string;
  url: string;
  name?: string | null;
  type?: string | null;
  taken?: string | null;
  duration?: string | null;
  live?: string | null;
  checksum?: string | null;
  place?: string;
  camera?: string;
  lens?: string;
  settings?: string;
  dims?: string;
  bytes?: number;
  people?: string[];
  caption?: string | null;
  sensitive?: boolean;
  ratio?: number | null;
}

export interface PhotoMonth {
  month: string;
  n: number;
}

/** How many photos and videos Immich's timeline has in each month, newest first. */
export interface PhotoMonths {
  enabled: boolean;
  months: PhotoMonth[];
  error?: string;
}

export interface NasMonths {
  months: PhotoMonth[];
}

export interface GearCount {
  name: string;
  count: number;
}

export interface PlaceCount {
  name: string;
  value: string;
  count: number;
}

/** What Photos can be filtered by (routes/photos.py). */
export interface PhotoFilters {
  ratings: Record<string, number>;
  cameras: GearCount[];
  lenses: GearCount[];
  places: PlaceCount[];
}

export interface PhotoSearch {
  enabled: boolean;
  results: Photo[];
  error?: string;
}

export interface PhotoPage {
  enabled: boolean;
  items: Photo[];
  next: number | null;
  after?: string | null;
  error?: string;
}

export interface MapPhoto {
  id: string;
  lat: number;
  lon: number;
  place: string;
  sensitive?: boolean;
}

export interface MapFile {
  id: number;
  lat: number;
  lon: number;
  name: string;
  kind: string | null;
  folder: string;
  track?: ([number, number])[];
  sensitive?: boolean;
  edit_id?: number;
  edit_v?: number;
}

/** Geotagged Immich photos and NAS files. */
export interface MapPoints {
  immich: MapPhoto[];
  files: MapFile[];
  immich_error: string | null;
}

export interface SuggestionGroup {
  key: string | null;
  n: number;
  folders: number;
  avg_conf: number | null;
  renames: number;
  examples: string[];
}

/** Folders with movies or shows in them that lie outside the Library's folders (films.py), by where they would go. */
export interface FoundFilms {
  kind: string;
  to: string;
  n: number;
  newest: number;
  examples: string[];
}

export interface SuggestionGroups {
  total: number;
  matching: number;
  newest: number | null;
  groups: SuggestionGroup[];
  found: FoundFilms[];
}

/** One suggestion waiting in Review, with what's known about its file. */
export interface QueueRow {
  id: number;
  item_id: number;
  from_path: string;
  to_path: string;
  reason: string | null;
  confidence: number;
  status: string;
  error: string | null;
  created_at: string;
  decided_at: string | null;
  summary: string | null;
  category: string | null;
  tags: string[];
  size: number | null;
  ext: string | null;
  kind: string | null;
  correspondent: string | null;
  doc_type: string | null;
  sensitive: boolean;
  folder: boolean;
  found: string | null;
}

/** A decision in Review's History, and whether it can still be undone. */
export interface HistoryRow {
  id: number;
  item_id: number;
  from_path: string;
  to_path: string;
  status: string;
  error: string | null;
  decided_at: string | null;
  confidence: number | null;
  ext: string | null;
  kind: string | null;
  sensitive: boolean;
  folder: boolean;
  move_id: number | null;
  undone_at: string | null;
  has_pending: boolean;
  can_undo: boolean;
}

export interface History {
  rows: HistoryRow[];
  counts: Record<string, number>;
  total: number;
}

export interface BulkFailure {
  id: number;
  error: string;
}

export interface BulkResult {
  done: number[];
  failed: BulkFailure[];
}

/** A saved Review view: the filters it sets. */
export interface ReviewView {
  name: string;
  by?: string;
  min?: number;
  max?: number;
  kind?: string;
  src?: string;
  q?: string;
}

/** A file or a folder moved or renamed (a bulk rename's moves share a batch). */
export interface Move {
  id: number;
  suggestion_id: number | null;
  item_id: number | null;
  from_path: string;
  to_path: string;
  moved_at: string;
  undone_at: string | null;
  folder: boolean;
  batch: string | null;
}

export interface DupeFile {
  id: number;
  path: string;
  mtime: string | null;
  ext: string | null;
  kind: string | null;
}

export interface DupeGroup {
  hash: string;
  copies: number;
  size: number;
  wasted: number;
  files: DupeFile[];
}

export interface Duplicates {
  groups: DupeGroup[];
  total_groups: number;
  total_wasted: number;
  trash_days: number;
}

/** A filing rule. */
export interface Rule {
  id: number;
  name: string;
  enabled: boolean;
  field: "any" | "name" | "path" | "text";
  match_type: "contains" | "regex" | "ext";
  pattern: string;
  set_category: string | null;
  add_tags: string[];
  target_folder: string | null;
  priority: number;
  created_at: string;
}

/** What "Apply to existing files" did. */
export interface RuleApplied {
  matched: number;
  updated: number;
  suggested: number;
  why?: string;
}

export interface DiskSpace {
  used: number;
  total: number;
}

export interface Verified {
  ok: boolean;
  at: string | null;
}

export interface SidebarBackup {
  state: string;
  label: string;
  day?: string;
  time?: string;
  verified?: Verified;
}

/** The sidebar's bottom card. */
export interface Sidebar {
  ai_ok: boolean;
  version: string;
  disk: DiskSpace | null;
  backup: SidebarBackup;
}

export interface TaskNow {
  key: string;
  name: string;
  icon: string;
  detail: string;
  active: boolean;
  left: number | null;
}

/** The sidebar's line: what's being worked on, and Nasby's CPU and memory. */
export interface TasksNow {
  jobs: TaskNow[];
  cpu: number | null;
  mem: number | null;
  mem_total: number | null;
  cores: number;
}

export interface Task {
  key: string;
  name: string;
  icon: string;
  what: string;
  state: string;
  why: string;
  detail: string;
  left: number | null;
  hour: number;
  day: number;
  last: string | null;
  eta: number | null;
  progress: number[] | null;
  mode: string | null;
}

/** Pausing, only at night, and the CPU share (PUT /api/tasks/control). */
export interface TaskControl {
  paused: boolean;
  paused_until: number | null;
  night_all: boolean;
  night: number[];
  is_night: boolean;
  jobs: Record<string, string>;
  cpu: number;
  cpu_auto: boolean;
  cpu_fit: number;
  files: number;
}

export interface TaskContainer {
  name: string;
  cpu: number | null;
  mem: number | null;
  live: boolean;
}

export interface Tasks {
  tasks: Task[];
  errors: number;
  ai_ok: boolean;
  in_use: boolean;
  worker_ok: boolean;
  control: TaskControl;
  containers: TaskContainer[];
  cpu: number | null;
  mem: number | null;
  mem_total: number | null;
  cores: number;
}

export interface StatusCount {
  status: string;
  n: number;
}

export interface CategoryCount {
  category: string;
  n: number;
}

export interface KindCount {
  kind: string | null;
  n: number;
  bytes: number;
}

export interface Totals {
  n: number;
  bytes: number;
}

export interface ErrorRow {
  path: string;
  error: string | null;
}

export interface Stats {
  status: StatusCount[];
  categories: CategoryCount[];
  kinds: KindCount[];
  totals: Totals;
  pending: number;
  errors: ErrorRow[];
  state: Record<string, string | null>;
  categories_all: string[];
  immich: boolean;
  due_30: number;
  due_counts: Record<string, number>;
  missing_details: number;
  uncategorized: number;
}

export interface MailImport {
  sender: string;
  subject: string;
  files: string[];
  at: string;
}

/** A PDF that couldn't be made searchable, and why. */
export interface OcrFailed {
  id: number;
  name: string;
  path: string;
  lock: string | null;
  why: string;
}

export interface Intake {
  online: boolean;
  inbox: string;
  inbox_error: string;
  in_inbox: number;
  auto_file: boolean;
  mail_enabled: boolean;
  mail_last: string | null;
  mail_error: string | null;
  mail_recent: MailImport[];
  mail_emails: number;
  mail_files: number;
  ocr: Record<string, number>;
  ocr_failed: OcrFailed[];
  pdf_unchecked: number;
}

export interface BackupFile {
  file: string;
  day: string;
  time: string;
  bytes: number;
  env: boolean;
  settings: boolean;
}

export interface BackupStatus {
  state?: string;
  message?: string;
  file?: string;
  bytes?: number;
  at?: string;
}

export interface BackupVerify {
  ok?: boolean;
  file?: string;
  at?: string;
  items?: number;
  message?: string;
}

export interface Backups {
  online: boolean;
  status: BackupStatus | null;
  files: BackupFile[];
  count: number;
  total_bytes: number;
  keep: number;
  hour: string;
  dir: string;
  verify_days: number;
  verify: BackupVerify | null;
}

export interface Drive {
  name: string;
  key: string;
  device: string;
  type: string;
  serial: string;
  size: number | null;
  temp: number | null;
  hours: number | null;
  wear?: number;
  asleep?: string;
  usb: boolean | null;
  status: string;
  notes: string[];
}

export interface DriveFact {
  label: string;
  value: string;
}

export interface DriveReadings {
  temp: number | null;
  hours: number | null;
  reallocated: number | null;
  pending: number | null;
  uncorrectable: number | null;
  crc: number | null;
  wear: number | null;
  media_errors: number | null;
  written: number | null;
}

export interface DriveIssue {
  name: string;
  value: string;
  what: string;
  was: string | null;
}

export interface DriveAttribute {
  id: number | null;
  name: string;
  value: number | null;
  worst: number | null;
  thresh: number | null;
  raw: string;
  failing: boolean;
  watch: boolean;
}

export interface DriveNvme {
  name: string;
  raw: string;
}

export interface DriveTest {
  kind: string;
  result: string;
  passed: boolean | null;
  hours: number | null;
}

export interface DriveDay {
  day: string;
  temp: number | null;
  hours: number | null;
  reallocated: number | null;
  pending: number | null;
  uncorrectable: number | null;
  wear: number | null;
  written: number | null;
}

/** One drive in full (Status → click a drive). */
export interface DriveDetail {
  name: string;
  key: string;
  device: string;
  type: string;
  serial: string;
  size: number | null;
  temp: number | null;
  hours: number | null;
  wear?: number;
  asleep?: string;
  usb: boolean | null;
  status: string;
  notes: string[];
  advice: string;
  facts: DriveFact[];
  readings: DriveReadings;
  previous: DriveReadings | null;
  temp_min: number | null;
  temp_max: number | null;
  power_cycles: number | null;
  unsafe_shutdowns: number | null;
  errors_logged: number | null;
  issues: DriveIssue[];
  attributes: DriveAttribute[];
  nvme: DriveNvme[];
  tests: DriveTest[];
  can_test: boolean;
  history: DriveDay[];
  checked: string | null;
  test_running: boolean;
}

export interface DriveHealth {
  online: boolean;
  drives: Drive[];
  checked?: string | null;
  note?: string | null;
}

export interface StorageDisk {
  name: string;
  model: string;
  serial: string;
  size: number | null;
  kind: string;
  usb: boolean;
  pools: string[];
  volumes: string[];
}

export interface Text {
  text: string;
}

export interface StorageVolume {
  path: string;
  fstype: string;
  device: string;
  label: string;
  total: number | null;
  free: number | null;
  disks: string[];
  removable: boolean;
  also: string[];
  main_inside: string;
  system: string;
  indexed: "main" | "inside" | "added" | "no";
  how: string;
  name: string;
  rel: string | null;
  other?: boolean;
}

export interface PoolDrive {
  device: string;
  disk: string;
  state: string;
}

export interface StoragePool {
  name: string;
  kind: "mdadm" | "btrfs" | "zfs";
  level: string;
  state: string;
  drives: PoolDrive[];
  want: number | null;
  have: number | null;
  map: string;
  action: string | null;
  progress: number | null;
  finish_min: number | null;
  size: number | null;
  volumes: string[];
  errors: number | null;
}

export interface DriveChoice {
  path: string;
  name: string;
}

export interface AppFolder {
  path: string;
  why: string;
}

/** What the last scan left out of the index as programs' own (appfiles.py) */
export interface AppFiles {
  folders: AppFolder[];
  count: number;
  files: number;
}

export interface Storage {
  checked: string | null;
  available: boolean;
  disks: StorageDisk[];
  volumes: StorageVolume[];
  pools: StoragePool[];
  lvm: string[];
  main: string;
  unknown: string[];
  drives: DriveChoice[];
  pending: boolean;
  restored: boolean;
  error: string | null;
  offline: string[];
  in_main: string[];
  exclude_folders: string[];
  app_files: AppFiles | null;
  updater: boolean;
}

export interface App {
  name: string;
  image: string;
  state: string;
  health: string | null;
  up_since: string | null;
  up_seconds: number | null;
  restarts: number;
  exit_code: number | null;
  project: string;
  service: string;
  ports: string[];
  cpu: number | null;
  mem: string | null;
  mem_pct: number | null;
  update: boolean | null;
  built_here: boolean;
  can_restart: boolean;
}

export interface Apps {
  online: boolean;
  apps: App[];
  checked: string | null;
  updates_checked: string | null;
  problems: string[];
  updates: string[];
}

export interface AppLog {
  ready: boolean;
  text: string;
  at: string | null;
}

export interface ImportCandidate {
  path: string;
  size: number | null;
  folder: boolean;
}

export interface ImportStatus {
  state: "running" | "done" | "failed" | "cancelled";
  sources: string[];
  done: number;
  total: number;
  imported: number;
  duplicates: number;
  dated: number;
  bytes: number;
  errors: string[];
  failed?: number;
  folders: string[];
  message: string;
  at: string;
}

export interface ImportState {
  candidates: ImportCandidate[];
  status: ImportStatus | null;
}

export interface ImmichAccount {
  who: string;
  name: string;
  into: string;
}

export interface ImmichUnsure {
  folder: string;
  n: number;
  bytes: number;
}

export interface ImmichCounts {
  photos: number;
  videos: number;
  bytes: number;
  archived: number;
  favorites: number;
  dates: number;
  places: number;
  stars: number;
  descriptions: number;
  edits: number;
  albums: number | null;
  people: number | null;
  tags: number | null;
  here: number;
  came: number;
  gone: number;
  new: number;
  compare: number;
  in_immich: number;
  need: number;
  free: number;
  unsure: ImmichUnsure[];
}

export interface ImmichLeft {
  what: string;
  n: number | null;
  why: string;
}

export interface ImmichMissing {
  permission: string;
  why: string;
  needed: boolean;
}

export interface ImmichProblem {
  name: string;
  why: string;
}

export interface ImmichLaid {
  favorites: number;
  archived: number;
  albums: number;
}

export interface ImmichStatus {
  state: "counting" | "counted" | "running" | "stopped" | "done" | "failed";
  reason: string | null;
  message: string;
  who: string;
  name: string;
  into: string;
  url: string;
  done: number;
  total: number;
  bytes: number;
  copied: number;
  found: number;
  laid: ImmichLaid;
  waiting_details: number;
  waiting_faces: number;
  mine: string[];
  people_here: number;
  faces_off: boolean;
  counts: ImmichCounts | null;
  left_out: ImmichLeft[];
  missing: ImmichMissing[];
  problems: ImmichProblem[];
  problem_total: number;
  key_kept: boolean;
  can_go_on: boolean;
  at: string;
}

export interface ImmichImport {
  connected: string | null;
  accounts: ImmichAccount[];
  busy: boolean;
  status: ImmichStatus | null;
}

export interface NasPhoto {
  id: number;
  name: string;
  kind: string;
  path: string;
  size: number | null;
  sensitive: boolean | null;
  taken: string | null;
  ratio: number | null;
  length: string | null;
  place: string | null;
  live_id?: number;
  edit_id?: number;
  edit_v?: number;
  edit_live_id?: number;
  favorite: boolean;
  archived: boolean;
}

export interface NasPhotos {
  items: NasPhoto[];
  next: number | null;
  after?: string | null;
}

export interface Marked {
  ok: boolean;
  ids: number[];
}

/** What was set for a photo before a change, of what the change was about; null: nothing was. */
export interface PhotoWas {
  id: number;
  taken?: string | null;
  place?: Place | false | null;
  rating?: number | null;
}

export interface PhotosChanged {
  ok: boolean;
  ids: number[];
  undo: PhotoWas[];
}

export interface SensitiveStatus {
  on: boolean;
  nas_checked: number;
  nas_total: number;
  nas_flagged: number;
  immich_checked: number;
  immich_flagged: number;
}

export interface SuggestFolder {
  path: string;
  n: number;
}

/** Who is signed in. `role` is one that an app from before there were switches knows; what counts is `rights`. */
export interface Me {
  id: number;
  name: string;
  login: string;
  email: string;
  role: "owner" | "editor" | "viewer";
  level: "owner" | "admin" | "editor" | "contributor" | "viewer";
  rights: ("add" | "organize" | "delete" | "share" | "ask" | "addons")[];
  owner: boolean;
  admin: boolean;
  folders: string[];
  home: string | null;
  needs_profile: boolean;
  twofa: boolean;
}

export interface SignIn {
  id: string;
  created: string;
  last_seen: string;
  ip: string | null;
  agent: string | null;
  current: boolean;
}

/** One's own connection to the other service one can sign in with (GET /api/me/signin). */
export interface MySignin {
  name: string | null;
  connected: boolean;
  label: string;
  came_by_it: boolean;
}

export interface SigninService {
  kind: "google" | "own";
  name: string;
  issuer: string;
  client_id: string;
  address: string;
  back: string;
  tested: boolean;
  said: string;
  plain: boolean;
}

/** The other service, for the owner's Settings (GET and PUT /api/signin/service). Its secret is never in it. */
export interface SigninSetup {
  service: SigninService | null;
  draft: SigninService | null;
  address: string;
  people: number;
}

/** Where to send the browser: the service's own page. */
export interface SigninOff {
  url: string;
}

/** After the two-step code (POST /api/signin/code). */
export interface SigninStep {
  ok: boolean;
  confirm: boolean;
}

/** Let the app on this device sign in as this person? (GET /api/signin/confirm) */
export interface SigninQuestion {
  id: string;
  name: string;
  service: string;
}

/** Where to send the browser after yes or no (POST /api/signin/confirm): back to the app, nasby://… */
export interface SigninToApp {
  app: string;
}

export interface PasswordChanged {
  ok: boolean;
  disconnected: string;
}

export interface Account {
  id: number;
  name: string;
  display: string;
  role: "editor" | "viewer";
  level: "admin" | "editor" | "contributor" | "viewer";
  rights: ("add" | "organize" | "delete" | "share" | "ask" | "addons")[];
  folders: string[];
  ends_on: string | null;
  disabled: boolean;
  ended: boolean;
  twofa: boolean;
  signin: boolean;
  created_at: string;
  last_login: string | null;
  signed_in?: number;
  same_folder?: string[];
}

export interface PersonRef {
  id: number;
  name: string;
}

export interface Suggestions {
  files: Item[];
  folders: SuggestFolder[];
  categories: string[];
  senders: string[];
  people: PersonRef[];
}

export interface PersonCard {
  id: number;
  name: string | null;
  hidden: boolean;
  photos: number;
  cover: number | null;
  birthday: string | null;
}

export interface People {
  people: PersonCard[];
  available: boolean;
  on: boolean;
  left: number;
  faces: number;
}

export interface PersonPhoto {
  id: number;
  name: string;
  path: string;
  mtime: string | null;
  taken: string | null;
  kind: string | null;
  sensitive: boolean | null;
  face: number;
  live_id?: number;
  edit_id?: number;
  edit_v?: number;
  edit_live_id?: number;
  favorite: boolean;
  archived: boolean;
}

export interface PersonInfo {
  id: number;
  name: string | null;
  hidden: boolean;
  birthday: string | null;
}

export interface PersonPage {
  person: PersonInfo;
  photos: PersonPhoto[];
  total: number;
}

export interface FaceInPhoto {
  id: number;
  box: number[];
  person_id: number | null;
  name: string | null;
  birthday: string | null;
  by_hand: boolean;
}

export interface MarkedPerson {
  id: number;
  name: string | null;
}

export interface MarkedFace {
  ok: boolean;
  face: number;
  person: MarkedPerson;
}

export interface AlbumCard {
  id: number;
  name: string;
  smart: boolean;
  owner: string;
  cover: number | null;
  cover_sensitive: boolean;
  created_at: string;
  others_add: boolean;
  files: number;
  shared_with: string[];
  mine: boolean;
  shared_by: string | null;
}

export interface AlbumInfo {
  id: number;
  name: string;
  smart: Record<string, string> | null;
  mine: boolean;
  others_add: boolean;
  cover: number | null;
  shared_by: string | null;
}

export interface AlbumPage {
  album: AlbumInfo;
  items: Item[];
  total: number;
  shared_with: PersonRef[];
}

export interface FolderShare {
  id: number;
  path: string;
  created_at: string;
  user_id?: number;
  user_name?: string;
  shared_by?: string;
}

export interface ShareDay {
  day: string;
  opens: number;
  downloads: number;
}

export interface ShareCount {
  name: string;
  n: number;
  code?: string;
  rest?: boolean;
}

export interface ShareLast {
  at: string;
  code: string;
  name: string;
}

/** Who used a link (GET /api/shares/{sid}/stats). The days are the last 14, oldest first; the lists are of the visits still kept (share_visit_days), the most first, four rows at most. */
export interface ShareStats {
  days: ShareDay[];
  sent: number;
  where: ShareCount[];
  came: ShareCount[];
  device: ShareCount[];
  files: ShareCount[];
  previews: number;
  last: ShareLast | null;
  kept_days: number;
}

export interface SharedPage {
  folders: FolderShare[];
  mine: FolderShare[];
  albums: AlbumCard[];
  users: PersonRef[];
}

export interface ForecastPoint {
  day: string;
  used: number;
}

export interface Forecast {
  used: number | null;
  total: number | null;
  per_day: number | null;
  days_left: number | null;
  full_on: string | null;
  days: number;
  points: ForecastPoint[];
}

export interface NetworkReason {
  key: string;
  label: string;
  sent: number;
  received: number;
}

export interface NetworkPlaces {
  home: number;
  outside: number;
}

export interface NetworkPoint {
  t: string;
  by: Record<string, number>;
}

/** GET /api/analytics/network?range=day|week|month|year */
export interface Network {
  range: "day" | "week" | "month" | "year";
  since: string | null;
  sent: number;
  received: number;
  reasons: NetworkReason[];
  places: NetworkPlaces;
  points: NetworkPoint[];
}

/** GET /api/analytics/network/now: the speed over the last few seconds. */
export interface NetworkNow {
  sent_per_s: number;
  received_per_s: number;
  reasons: string[];
}

export interface FolderPair {
  a: string;
  b: string;
  files: number;
  bytes: number;
  a_files: number;
  b_files: number;
  a_inside_b: boolean;
  b_inside_a: boolean;
}

export interface FolderPairs {
  pairs: FolderPair[];
}

export interface Prefs {
  prefs: Record<string, unknown>;
  defaults: Record<string, unknown>;
  locked: Record<string, unknown>;
  name?: string;
}

/** What a "Test connection" button gets back. */
export interface TestResult {
  ok: boolean;
  message: string;
  models?: string[];
  failed?: string[];
}

export interface PushDevice {
  id: number;
  kind: "web" | "apns";
  name: string;
  created_at: string;
  last_ok: string | null;
  last_error: string | null;
  here: boolean;
}

export interface PushState {
  key: string;
  relay: boolean;
  devices: PushDevice[];
}

export interface PushAdded {
  id: number;
}

export interface PushRemoved {
  ok: boolean;
}

export interface FoundBackup {
  kind: string;
  name: string;
  path: string;
  bytes: number;
  files: number;
  last: number | null;
  snapshots?: number;
  status: "good" | "warning" | "serious" | null;
}

export interface VolumeDisk {
  total: number;
  free: number;
  used: number;
}

export interface GroupBytes {
  name: string;
  bytes: number;
}

export interface FolderBytes {
  path: string;
  bytes: number;
  files: number;
}

export interface VolumeScan {
  at: string;
  seconds: number;
  whole_volume: boolean;
  truncated: boolean;
  disk: VolumeDisk | null;
  groups: GroupBytes[];
  folders: FolderBytes[];
  backups: FoundBackup[];
  recycle: number;
  thumb_cache: number;
  files: number;
}

export interface FilesBytes {
  files: number;
  bytes: number;
}

export interface KindBytes {
  files: number;
  bytes: number;
  kind: string | null;
}

export interface ExtBytes {
  files: number;
  bytes: number;
  ext: string;
}

export interface PathBytes {
  files: number;
  bytes: number;
  path: string;
}

export interface YearBytes {
  files: number;
  bytes: number;
  year: number | null;
}

export interface CategoryBytes {
  files: number;
  bytes: number;
  category: string;
}

export interface CameraBytes {
  files: number;
  bytes: number;
  camera: string;
  raw: number;
}

export interface LargeFile {
  id: number;
  path: string;
  name: string;
  kind: string | null;
  size: number | null;
}

export interface Cleanup {
  duplicates: FilesBytes;
  old: FilesBytes;
  installers: FilesBytes;
  big_videos: FilesBytes;
}

export interface HistoryDay {
  day: string;
  used: number;
  total: number;
}

export interface IndexStats {
  totals: FilesBytes;
  kinds: KindBytes[];
  exts: ExtBytes[];
  folders: PathBytes[];
  subfolders: PathBytes[];
  years: YearBytes[];
  largest: LargeFile[];
  categories: CategoryBytes[];
  cameras: CameraBytes[];
  cleanup: Cleanup;
  history: HistoryDay[];
}

export interface Analytics {
  index: IndexStats;
  volume: VolumeScan | null;
  running: boolean;
  backup_warn_days: number;
  groups: string[];
  forecast: Forecast;
}

export interface BinFile {
  path: string;
  bytes: number;
  changed: number;
}

export interface BinFolder {
  path: string;
  bytes: number;
  files: number;
  largest: BinFile[];
  oldest: BinFile[];
  opens: boolean;
}

export interface RecycleBin {
  at: string;
  root: string;
  truncated: boolean;
  bytes: number;
  files: number;
  count: number;
  folders: BinFolder[];
  locked?: number;
}

export interface BinEntry {
  name: string;
  path: string;
  bytes: number;
  changed: number;
  opens: boolean;
}

/** One folder inside a recycle folder. */
export interface BinListing {
  folder: string;
  path: string;
  folders: BinEntry[];
  files: BinEntry[];
  more: number;
}

/** The NAS's own recycle folders (the Recycle bin page). */
export interface RecyclePage {
  bin: RecycleBin | null;
  running: boolean;
}

export interface Playlist {
  id: number;
  name: string;
  n: number;
  cover: number | null;
}

export interface PlaylistDetail {
  id: number;
  name: string;
  tracks: Item[];
  created_at?: string;
}

export interface Album {
  artist: string;
  album: string;
  n: number;
  year: string | null;
  cover: number | null;
  newest?: number;
}

export interface Albums {
  albums: Album[];
  tracks: number;
  artists: number;
}

export interface Artist {
  artist: string;
  n: number;
  albums: number;
  cover: number | null;
}

/** A file whose contents changed while its size and date stayed the same, or that can't be read any more. Or a whole drive that gives nothing back: that has no file, and says so in `path`. */
export interface IntegrityIssue {
  id: number;
  item_id: number | null;
  path: string;
  size: number | null;
  found_at: string;
  unreadable: boolean;
  drive: boolean;
  has_good_copy: boolean;
}

export interface Integrity {
  on: boolean;
  days: number;
  files: number;
  checked: number;
  due: number;
  last: string | null;
  issues: IntegrityIssue[];
  resolved: number;
}

export interface FileVersion {
  id: number;
  size: number;
  mtime: string | null;
  saved_at: string;
  current: boolean;
}

export interface VersionsSummary {
  versions: number;
  files: number;
  bytes: number;
  on: boolean;
  keep: number;
  max_mb: number;
}

export interface FilesOffsiteCheck {
  ok: boolean;
  checked: number;
  bad: string[];
}

export interface FilesOffsiteRestored {
  folder: string;
  night: string;
  ok: boolean;
  at: string;
  to?: string;
  error?: string;
}

export interface FilesOffsitePuttingBack {
  folder: string;
  night: string;
  to: string;
  at: string;
}

export interface FilesOffsiteStatus {
  state?: "running" | "done" | "failed" | "held";
  message?: string;
  at: string;
  folders?: string[];
  versions_removed?: number;
  check?: FilesOffsiteCheck;
  restored?: FilesOffsiteRestored;
}

/** Settings → Backups: your chosen folders copied off-site. */
export interface FilesOffsite {
  configured: boolean;
  destination_ready: boolean;
  folders: string[];
  missing: string[];
  days: number;
  status: FilesOffsiteStatus | null;
  putting_back: FilesOffsitePuttingBack[];
  put_back: FilesOffsiteRestored[];
  other_disk: string[];
}

export interface CleanupFile {
  id: number;
  path: string;
  name: string;
  kind: string | null;
  ext: string | null;
  size: number | null;
  mtime: string | null;
}

export interface CleanupGroup {
  key: string;
  label: string;
  why: string;
  files: number;
  bytes: number;
  kept: number;
  items: CleanupFile[];
}

/** What could go to free space (the Clean-up page). */
export interface CleanupPlan {
  groups: CleanupGroup[];
  bytes: number;
  trash: FilesBytes;
  trash_days: number;
  by_options: boolean;
}

export interface ChangeCounts {
  added: number;
  changed: number;
  deleted: number;
  moved: number;
}

export interface ChangeDay {
  added: number;
  changed: number;
  deleted: number;
  moved: number;
  day: string;
}

export interface ChangeFolder {
  added: number;
  changed: number;
  deleted: number;
  moved: number;
  folder: string;
}

export interface ChangeEvent {
  at: string;
  kind: "added" | "changed" | "deleted" | "moved";
  path: string;
  to_path: string | null;
  size: number | null;
}

/** Off-site copies and clean-ups are on hold, and why (changes.py). */
export interface Hold {
  at: string;
  text: string;
  by: string;
}

/** What changed on the NAS: by day, by folder, and the latest changes. */
export interface Changes {
  days: ChangeDay[];
  folders: ChangeFolder[];
  events: ChangeEvent[];
  total: number;
  alert: string | null;
  hold: Hold | null;
}

export interface AskChange {
  id: number;
  path: string;
  to: string;
}

export interface AskAction {
  kind: "move" | "tag" | "category";
  what: string;
  target: string;
  folder: string | null;
  day: string;
  count: number;
  too_many: boolean;
  ids: number[];
  items: AskChange[];
}

/** What a request to change files would do, or action null for an ordinary question. */
export interface AskPlan {
  action: AskAction | null;
}

export interface AskApplied {
  done: number;
  errors: string[];
  failed: number;
  action_id: number | null;
  batch: string | null;
  message: string;
}

export interface AskSkipped {
  id: number;
  reason: string;
}

/** What came of taking a change made by asking back. */
export interface AskUndone {
  undone: number;
  skipped: AskSkipped[];
  changed_since?: number;
}

/** An add-on you can add from Add-ons, and whether it's here. */
export interface AddonInfo {
  id: string;
  name: string;
  summary: string;
  description: string;
  icon: string;
  installed: boolean;
  running: boolean;
  problem: string;
}

export interface Addons {
  addons: AddonInfo[];
  error: string;
  pending: string[];
}

/** Searching photos by what's in them (pictures.py). Search by meaning says the same of itself (meaning.py). */
export interface PictureState {
  on: boolean;
  ready: boolean;
  downloading: boolean;
  percent: number | null;
  error: string | null;
  left: number | null;
  bytes: number;
}

/** A town that photos and videos were taken in (places.listing). */
export interface PhotoPlace {
  town: string;
  region: string | null;
  country: string | null;
  n: number;
  lat: number | null;
  lon: number | null;
  name: string;
  value: string;
}

export interface Town {
  name: string;
  region: string | null;
  country: string | null;
  lat: number;
  lon: number;
}

export interface Towns {
  ready: boolean;
  towns: Town[];
}

export interface PlaceAt {
  ready: boolean;
  name: string | null;
}

/** The graphics chip measured against the processor on 8 photos' worth (pictures.chip_test, as the worker kept it), or, while the model the chip uses is still being downloaded, only that it's waited for. */
export interface ChipTest {
  use: boolean;
  cpu_ms: number | null;
  chip_ms: number | null;
  why: string;
  waiting?: boolean;
  at?: number;
  same?: number | null;
  sig?: string;
  error?: boolean;
}

/** Photo search on an Intel graphics chip (pictures.chip_state), for the owner. */
export interface ChipState {
  there: boolean;
  on: boolean;
  building: boolean;
  failed: boolean;
  test: ChipTest | null;
}

export interface PictureHit {
  id: number;
  name: string;
  path: string;
  mtime: string | null;
  kind: string | null;
  ext: string | null;
  sensitive: boolean | null;
  score: number;
  place: string | null;
  live_id?: number;
  edit_id?: number;
  edit_v?: number;
  edit_live_id?: number;
  favorite: boolean;
  archived: boolean;
}

export interface PictureHits {
  on: boolean;
  items: PictureHit[];
}

export interface UploadLink {
  id: number;
  folder: string;
  title: string;
  note: string;
  ask_name: boolean;
  max_bytes: number;
  created_at: string;
  created_by: string;
  expires_at: string;
  revoked_at: string | null;
  files: number;
  bytes: number;
  last_used: string | null;
  live: boolean;
  url: string | null;
  reach: string;
  stopped?: string;
}

export interface PhoneKey {
  id: number;
  name: string;
  folder: string;
  created_at: string;
  last_used: string | null;
  files: number;
  stopped?: string;
}

export interface Phones {
  devices: PhoneKey[];
  url: string;
  folder: string;
}

export interface AutomationMatch {
  field: "any" | "name" | "path" | "text";
  match_type: "contains" | "regex" | "ext";
  pattern: string;
  folder: string;
  category: string;
}

export interface AutomationActions {
  folder?: string;
  review?: boolean;
  category?: string;
  add_tags?: string[];
  remind_before?: number;
  remind_after?: number;
  note?: string;
  notify?: boolean;
}

export interface AutomationRun {
  at: string;
  said: string;
  id: number;
  name: string;
}

export interface Automation {
  id: number;
  name: string;
  enabled: boolean;
  match: AutomationMatch;
  actions: AutomationActions;
  since: string;
  created_at: string;
  times: number;
  recent: AutomationRun[];
}

export interface Reminder {
  id: number;
  text: string;
  on_date: string | null;
  before_days: number | null;
  sent_at: string | null;
  due: string | null;
}

export interface PdfInfo {
  id: number;
  name: string;
  path: string;
  pdf: boolean;
  pages: number[][];
  total: number;
  signed: boolean;
  form: number;
  state: string;
}

export interface FormBox {
  page: number;
  rect: number[];
  on: string;
}

export interface FormField {
  name: string;
  kind: string;
  label: string;
  value: string;
  options: string[][];
  multiline: boolean;
  max: number | null;
  comb: boolean;
  required: boolean;
  readonly: boolean;
  edit: boolean;
  boxes: FormBox[];
}

export interface PdfForm {
  id: number;
  name: string;
  path: string;
  sums: boolean;
  state: string;
  more: boolean;
  pages: number[][];
  fields: FormField[];
}

/** One line of the System check (selfcheck.py). */
export interface CheckRow {
  key: string;
  name: string;
  icon: string;
  state: string | null;
  said: string;
  fix: string;
  link: string;
  at: string | null;
  seconds: number | null;
}

export interface SelfCheck {
  version: string;
  checks: CheckRow[];
}

export interface RestoreStatus {
  state: string;
  message: string;
  items: number;
  at?: string;
  stuck?: boolean;
}

export interface MoveFolder {
  folder: string;
  files: number;
  found: number;
}

export interface MoveState {
  online: boolean;
  backups: BackupFile[];
  status: RestoreStatus | null;
  waiting: boolean;
  folders: MoveFolder[];
  found: number;
  here: string[];
  kept: boolean;
  went_back: boolean;
  uploaded: boolean;
  data_root: string;
  ends_access: boolean;
}

/** A movie, show, book or audiobook in a list. */
export interface LibCard {
  id: number;
  grp: string;
  kind: string;
  title: string | null;
  year: number | null;
  author: string | null;
  rating: number | null;
  added: string | null;
  n: number;
  seen: number;
  duration: number | null;
  cover: number;
  sensitive: boolean;
}

/** Something you're in the middle of. */
export interface LibGoing {
  id: number;
  kind: string;
  grp: string;
  title: string;
  series: string | null;
  season: number | null;
  episode: number | null;
  author: string | null;
  year: number | null;
  position: number;
  duration: number | null;
  place: string;
  updated_at: string;
  sensitive: boolean;
}

export interface LibCounts {
  movies: number;
  shows: number;
  books: number;
  audiobooks: number;
}

export interface LibRecent {
  movies?: LibCard[];
  shows?: LibCard[];
  books?: LibCard[];
  audiobooks?: LibCard[];
}

export interface Library {
  counts: LibCounts;
  found: number;
  recent: LibRecent;
  waiting: number;
  tmdb: boolean;
  tmdb_said?: string;
  going: LibGoing[];
}

export interface LibList {
  items: LibCard[];
  genres: string[];
}

export interface LibFile {
  id: number;
  title: string;
  season: number | null;
  episode: number | null;
  duration: number | null;
  overview: string | null;
  rating: number | null;
  name: string;
  path: string;
  ext: string | null;
  size: number | null;
  resolution: string | null;
  position: number;
  done: boolean;
  place: string;
  updated_at: string | null;
  sensitive: boolean;
}

export interface LibOne {
  id: number;
  grp: string;
  kind: string;
  title: string | null;
  year: number | null;
  author: string | null;
  rating: number | null;
  added: string | null;
  n: number;
  seen: number;
  duration: number | null;
  cover: number;
  sensitive: boolean;
  genres: string[];
  overview: string | null;
  files: LibFile[];
  next: number | null;
}

export interface PlayVideo {
  codec: string | null;
  width: number | null;
  height: number | null;
  deep: boolean;
  profile: string | null;
}

export interface PlayAudio {
  id: number;
  codec: string | null;
  channels: number | null;
  lang: string;
  label: string;
  first: boolean;
}

export interface PlaySub {
  id: string;
  label: string;
  lang: string;
}

export interface PlayChapter {
  at: number;
  label: string;
}

export interface PlayInfo {
  id: number;
  name: string;
  ext: string | null;
  kind: string;
  duration: number | null;
  video: PlayVideo | null;
  audio: PlayAudio[];
  subs: PlaySub[];
  copyable: boolean;
  most: number;
  chapters: PlayChapter[];
  strip: boolean;
}

/** The film strip of a video: one picture of small frames, laid out in rows. */
export interface PlayStrip {
  state: string;
  step: number;
  count: number;
  cols: number;
  w: number;
  h: number;
}

export interface PlaySession {
  session: string;
  url: string;
  at: number;
  how: string;
}

export interface EpubPart {
  label: string;
  chapter: number;
}

export interface EpubBook {
  id: number;
  title: string;
  chapters: string[];
  sizes: number[];
  toc: EpubPart[];
}

export interface ComicBook {
  id: number;
  title: string;
  pages: number;
}
