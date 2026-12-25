// Made by web/tools/gen_prefs.py from app/onenas/prefs.py. Don't edit by hand.

export interface PrefValues {
  "menu.order": string[];
  "menu.hidden": string[];
  "menu.groups": boolean;
  "menu.group_of": Record<string, string>;
  "menu.collapsed": string[];
  "menu.merge_files": boolean;
  "menu.merge_photos": boolean;
  "menu.merge_cleanup": boolean;
  "menu.merge_history": boolean;
  "menu.merge_system": boolean;
  "menu.merge_review": boolean;
  "menu.tabs": string[];
  "menu.start": string;
  "menu.badge_review": boolean;
  "menu.badge_review_min": number;
  "menu.badge_due": "month" | "week" | "overdue" | "off";
  "menu.saved": "show" | "top" | "hide";
  "menu.foot": boolean;
  "menu.compact": boolean;
  "home.cards": string[];
  "home.hidden": string[];
  "home.greeting": boolean;
  "home.recent": number;
  "home.tip": boolean;
  "search.sort": "relevance" | "newest" | "oldest" | "largest" | "name";
  "search.layout": "list" | "grid";
  "search.limit": number;
  "search.snippets": boolean;
  "search.mode": "smart" | "exact";
  "search.history": boolean;
  "search.suggest": boolean;
  "search.suggest_count": number;
  "search.exclude_kinds": string[];
  "search.exclude_categories": string[];
  "ask.scope": string;
  "ask.sources": "open" | "folded";
  "ask.length": "short" | "detailed";
  "ask.keep": boolean;
  "ask.changes": "preview" | "off";
  "browse.start": string;
  "browse.layout": "list" | "grid";
  "browse.sort": "name" | "newest" | "oldest" | "largest";
  "browse.sizes": boolean;
  "browse.hidden": boolean;
  "browse.click": "preview" | "download";
  "browse.drives": "mixed" | "group";
  "scan.folder": string;
  "scan.name": string;
  "scan.multipage": boolean;
  "scan.enhance": boolean;
  "scan.color": "color" | "gray" | "bw";
  "scan.review": boolean;
  "photos.group": "day" | "month" | "year";
  "photos.tile": number;
  "photos.screenshots": boolean;
  "photos.live": boolean;
  "photos.autoplay": boolean;
  "photos.source": "both" | "immich" | "nas";
  "photos.exclude": string[];
  "photos.sensitive": "show" | "blur" | "hide";
  "map.layer": "street" | "satellite" | "dark";
  "map.cluster": boolean;
  "map.show": "all" | "media" | "files";
  "music.tab": "albums" | "artists" | "tracks" | "playlists" | "recent";
  "music.recordings": boolean;
  "music.resume": boolean;
  "library.tab": "home" | "movies" | "shows" | "books" | "audiobooks";
  "library.sort": "title" | "added" | "year";
  "library.next": boolean;
  "library.subs": boolean;
  "due.days": number;
  "due.hidden_sources": string[];
  "due.view": "list" | "calendar";
  "due.leads": Record<string, number>;
  "review.group": "to" | "from" | "category";
  "review.batch": number;
  "review.reasons": boolean;
  "review.confirm": boolean;
  "dupes.strict": "loose" | "normal" | "strict";
  "dupes.keep": "organized" | "oldest" | "newest" | "largest";
  "dupes.exclude": string[];
  "history.days": number;
  "trash.confirm": boolean;
  "analytics.hidden": string[];
  "status.hidden": string[];
  "status.refresh": number;
  "apps.hide_stopped": boolean;
  "apps.hide_onenas": boolean;
  "apps.group": boolean;
  "apps.pins": string[];
  "apps.alerts": boolean;
  "addons.group": boolean;
  "addons.home_hidden": string[];
  "ui.density": "comfortable" | "compact";
  "ui.text": "small" | "normal" | "large";
  "ui.date": "auto" | "iso" | "us" | "eu";
  "ui.clock": "auto" | "12" | "24";
  "ui.week": "sun" | "mon";
  "ui.currency": string;
  "ui.confirm": "always" | "deletes" | "never";
  "ui.motion": boolean;
  "ui.toast": number;
  "ui.shortcuts": boolean;
  "ui.tips": boolean;
  "tips.seen": string[];
  "me.name": string;
  "me.email": string;
  "me.phone": string;
  "me.street": string;
  "me.city": string;
  "me.state": string;
  "me.zip": string;
  "me.addresses": string[];
}

export type PrefKey = keyof PrefValues;

export const PREF_DEFAULTS: PrefValues = {
  "menu.order": [],
  "menu.hidden": [],
  "menu.groups": true,
  "menu.group_of": {},
  "menu.collapsed": [],
  "menu.merge_files": true,
  "menu.merge_photos": true,
  "menu.merge_cleanup": true,
  "menu.merge_history": true,
  "menu.merge_system": true,
  "menu.merge_review": true,
  "menu.tabs": [
    "search",
    "ask",
    "browse",
    "review"
  ],
  "menu.start": "home",
  "menu.badge_review": true,
  "menu.badge_review_min": 0,
  "menu.badge_due": "month",
  "menu.saved": "show",
  "menu.foot": true,
  "menu.compact": false,
  "home.cards": [
    "review",
    "due",
    "storage",
    "addons",
    "recent"
  ],
  "home.hidden": [],
  "home.greeting": true,
  "home.recent": 12,
  "home.tip": true,
  "search.sort": "relevance",
  "search.layout": "list",
  "search.limit": 50,
  "search.snippets": true,
  "search.mode": "smart",
  "search.history": true,
  "search.suggest": true,
  "search.suggest_count": 5,
  "search.exclude_kinds": [],
  "search.exclude_categories": [],
  "ask.scope": "",
  "ask.sources": "open",
  "ask.length": "short",
  "ask.keep": true,
  "ask.changes": "preview",
  "browse.start": "",
  "browse.layout": "list",
  "browse.sort": "name",
  "browse.sizes": true,
  "browse.hidden": false,
  "browse.click": "preview",
  "browse.drives": "mixed",
  "scan.folder": "",
  "scan.name": "",
  "scan.multipage": true,
  "scan.enhance": true,
  "scan.color": "color",
  "scan.review": true,
  "photos.group": "month",
  "photos.tile": 130,
  "photos.screenshots": true,
  "photos.live": true,
  "photos.autoplay": false,
  "photos.source": "both",
  "photos.exclude": [],
  "photos.sensitive": "blur",
  "map.layer": "street",
  "map.cluster": true,
  "map.show": "all",
  "music.tab": "albums",
  "music.recordings": true,
  "music.resume": true,
  "library.tab": "home",
  "library.sort": "title",
  "library.next": true,
  "library.subs": false,
  "due.days": 60,
  "due.hidden_sources": [],
  "due.view": "list",
  "due.leads": {},
  "review.group": "to",
  "review.batch": 50,
  "review.reasons": true,
  "review.confirm": true,
  "dupes.strict": "normal",
  "dupes.keep": "organized",
  "dupes.exclude": [],
  "history.days": 90,
  "trash.confirm": true,
  "analytics.hidden": [],
  "status.hidden": [],
  "status.refresh": 0,
  "apps.hide_stopped": false,
  "apps.hide_onenas": false,
  "apps.group": true,
  "apps.pins": [],
  "apps.alerts": false,
  "addons.group": false,
  "addons.home_hidden": [],
  "ui.density": "comfortable",
  "ui.text": "normal",
  "ui.date": "auto",
  "ui.clock": "auto",
  "ui.week": "sun",
  "ui.currency": "USD",
  "ui.confirm": "deletes",
  "ui.motion": false,
  "ui.toast": 2600,
  "ui.shortcuts": true,
  "ui.tips": true,
  "tips.seen": [],
  "me.name": "",
  "me.email": "",
  "me.phone": "",
  "me.street": "",
  "me.city": "",
  "me.state": "",
  "me.zip": "",
  "me.addresses": []
};

/** The limits of each number option [lowest, highest] */
export const PREF_RANGES: Partial<Record<PrefKey, [number, number]>> = {"menu.badge_review_min": [0, 100000], "home.recent": [0, 30], "search.limit": [20, 200], "search.suggest_count": [3, 12], "photos.tile": [70, 340], "due.days": [7, 730], "review.batch": [10, 500], "history.days": [7, 3650], "status.refresh": [0, 600], "ui.toast": [1000, 15000]};
