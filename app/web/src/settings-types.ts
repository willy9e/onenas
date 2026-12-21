// Made by web/tools/gen_settings.py from app/onenas/config.py. Don't edit by hand.

/** A secret setting: the server only says whether it has been filled in. */
export interface SecretSetting { set: boolean }

export interface SettingValues {
  about: string;
  ollama_url: string;
  ollama_model: string;
  embed_model: string;
  vision_model: string;
  vision_mode: string;
  photo_folders: string[];
  immich_url: string;
  immich_public_url: string;
  immich_api_key: SecretSetting;
  categories: string[];
  suggest_min_confidence: number;
  exclude_patterns: string[];
  scan_interval_min: number;
  extract_workers: number;
  github_token: SecretSetting;
  update_check: string;
  inbox_folder: string;
  auto_file: boolean;
  auto_file_min: number;
  ocr_inbox: boolean;
  ocr_lang: string;
  trash_days: number;
  weekly_email: boolean;
  weekly_email_to: string;
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  smtp_password: SecretSetting;
  smtp_from: string;
  mail_enabled: boolean;
  mail_host: string;
  mail_port: number;
  mail_user: string;
  mail_password: SecretSetting;
  mail_folder: string;
  mail_only_unread: boolean;
  mail_from: string[];
  mail_after: string;
  mail_move_to: string;
  music_menu: boolean;
  music_organize: boolean;
  offsite_kind: string;
  offsite_endpoint: string;
  offsite_region: string;
  offsite_bucket: string;
  offsite_path: string;
  offsite_key_id: string;
  offsite_host: string;
  offsite_port: number;
  offsite_user: string;
  offsite_secret: SecretSetting;
  offsite_passphrase: SecretSetting;
  offsite_keep: number;
  music_folder: string;
  recordings_folder: string;
  media_tabs: string;
  volume_scan: boolean;
  backup_warn_days: number;
  onenas_url: string;
  notify_provider: string;
  notify_url: string;
  notify_token: SecretSetting;
  notify_user: string;
  notify_events: string[];
  notify_digest_hour: number;
  notify_due_days: number;
  transcribe_url: string;
  transcribe_model: string;
  transcribe_key: SecretSetting;
  transcribe_scope: string;
  transcribe_max_min: number;
  photo_captions: boolean;
  cloud_interval_hours: number;
  mail_interval_min: number;
  integrity_days: number;
  versions: boolean;
  versions_keep: number;
  versions_max_mb: number;
}

export type SettingKey = keyof SettingValues;
