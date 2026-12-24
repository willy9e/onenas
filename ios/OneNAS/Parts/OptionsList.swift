import SwiftUI

// The options in the web app's order and under its names (app/web/src/prefs.ts, SECTIONS). A yes or no
// is a switch here where the web has two sentences to pick from, so its label says what "on" is.

extension Options {
    static let sections: [Section] = [
        Section(id: "home", title: "Home", icon: "house", fields: [
            Field(key: "home.greeting", label: "Greeting", help: "“Good morning” and the date at the top.", kind: .flag),
            Field(key: "home.recent", label: "Recently added: how many", help: "0 hides them.", kind: .number("files")),
            Field(key: "addons.home_hidden", label: "Add-ons' cards", kind: .some(.addonCards, hides: true)),
            Field(key: "home.hidden", label: "The web app's cards", help: "The iPhone app has its own: Settings, Home.",
                  kind: .some(.homeCards, hides: true), onlyWeb: true),
            Field(key: "home.tip", label: "The keyboard tip at the bottom", kind: .flag, onlyWeb: true),
        ]),
        Section(id: "search", title: "Search", icon: "magnifyingglass", fields: [
            Field(key: "search.sort", label: "Sort results by", kind: .pick([
                Choice("relevance", "Best match"), Choice("newest", "Newest"), Choice("oldest", "Oldest"), Choice("largest", "Largest"), Choice("name", "Name")])),
            Field(key: "search.layout", label: "Show results as", kind: .pick([Choice("list", "A list"), Choice("grid", "A grid")])),
            Field(key: "search.limit", label: "Results at a time", kind: .number("files")),
            Field(key: "search.snippets", label: "Text matches under each result", kind: .flag),
            Field(key: "search.mode", label: "Search for", kind: .pick([
                Choice("smart", "Meaning too (smart, with the AI)"), Choice("exact", "The exact words only")])),
            Field(key: "search.suggest", label: "Suggestions while you type", kind: .flag),
            Field(key: "search.suggest_count", label: "Suggestions: at most", kind: .number("files")),
            Field(key: "search.history", label: "Remember recent searches", help: "Each device keeps its own.", kind: .flag),
            Field(key: "search.exclude_kinds", label: "Never show these kinds", help: "Unless you filter for them.", kind: .some(.kinds, hides: false)),
            Field(key: "search.exclude_categories", label: "Never show these categories", help: "Unless you filter for them.",
                  kind: .some(.categories, hides: false)),
        ]),
        Section(id: "ask", title: "Ask", icon: "sparkles", fields: [
            Field(key: "ask.scope", label: "Ask about", kind: .folder("Everything")),
            Field(key: "ask.sources", label: "Sources under each answer", kind: .pick([Choice("open", "Shown"), Choice("folded", "Folded away")])),
            Field(key: "ask.length", label: "Answers", kind: .pick([Choice("short", "Short"), Choice("detailed", "Detailed")])),
            Field(key: "ask.keep", label: "Keep the conversation when you leave the page", kind: .flag),
            Field(key: "ask.changes", label: "Changing files by asking (“move all 2024 bills into Taxes”)", kind: .pick([
                Choice("preview", "On, always shown first"), Choice("off", "Off: Ask only answers")]), isEditors: true),
        ]),
        Section(id: "browse", title: "Files", icon: "folder", fields: [
            Field(key: "browse.start", label: "Start in this folder", kind: .folder("The top")),
            Field(key: "browse.layout", label: "Show files as", kind: .pick([Choice("list", "A list"), Choice("grid", "A grid")])),
            Field(key: "browse.sort", label: "Sort by", kind: .pick([
                Choice("name", "Name"), Choice("newest", "Newest"), Choice("oldest", "Oldest"), Choice("largest", "Largest")])),
            Field(key: "browse.sizes", label: "Folder sizes and file counts", kind: .flag),
            Field(key: "browse.hidden", label: "Hidden folders (starting with a dot)", kind: .flag),
            Field(key: "browse.drives", label: "Other drives", kind: .pick([
                Choice("mixed", "With the other folders"), Choice("group", "In their own row at the top")])),
            Field(key: "browse.click", label: "Clicking a file", kind: .pick([Choice("preview", "Opens its preview"), Choice("download", "Downloads it")]),
                  onlyWeb: true),
        ]),
        Section(id: "scan", title: "Scan", icon: "doc.viewfinder", fields: [
            Field(key: "scan.folder", label: "Save scans in", kind: .folder("The inbox")),
            Field(key: "scan.name", label: "Name scans", help: "Leave empty to type a name each time. {date} becomes today's date.", kind: .words("{date} Scan")),
            Field(key: "scan.color", label: "Look", kind: .pick([
                Choice("bw", "Clean black and white"), Choice("gray", "Grayscale"), Choice("color", "Color, as photographed")])),
            Field(key: "scan.review", label: "Suggest where a scan goes, in Review", help: "Off leaves it in the scans folder.", kind: .flag),
            Field(key: "scan.enhance", label: "Find the page's edges and flatten it", help: "For photos you choose. The iPhone's scanner always does.", kind: .flag),
            Field(key: "scan.multipage", label: "Offer to add another page", help: "Off saves a scan right away, without looking it over.", kind: .flag),
        ]),
        Section(id: "photos", title: "Photos & videos", icon: "photo", fields: [
            Field(key: "photos.sensitive", label: "Photos with nudity or sexual content",
                  help: "Found by the AI (it can miss some or flag others); mark any photo yourself from its details.", kind: .pick([
                Choice("show", "Show them"), Choice("blur", "Blur them until tapped"), Choice("hide", "Hide them everywhere")])),
            Field(key: "photos.source", label: "Show photos from", kind: .pick([
                Choice("both", "Immich, or the NAS's folders without it"), Choice("immich", "Immich"), Choice("nas", "The NAS's own folders")])),
            Field(key: "photos.group", label: "Group by", kind: .pick([Choice("day", "Day"), Choice("month", "Month"), Choice("year", "Year")])),
            Field(key: "photos.screenshots", label: "Show screenshots", kind: .flag),
            Field(key: "photos.live", label: "Play Live Photos' motion", kind: .flag),
            Field(key: "photos.exclude", label: "Folders to leave out of Photos", kind: .folders),
            Field(key: "photos.tile", label: "Tile size", help: "This iPhone has its own, in Photos' View menu.", kind: .number("pixels"), onlyWeb: true),
            Field(key: "photos.autoplay", label: "Play a preview of videos when you point at them", help: "In this app, while you hold one.", kind: .flag),
        ], also: ["videos"]),
        Section(id: "map", title: "Map", icon: "map", fields: [
            Field(key: "map.layer", label: "Map style", kind: .pick([Choice("street", "Streets"), Choice("satellite", "Satellite"), Choice("dark", "Dark")])),
            Field(key: "map.cluster", label: "Group nearby pins", kind: .flag),
            Field(key: "map.show", label: "Show", kind: .pick([
                Choice("all", "Everything with a place"), Choice("media", "Photos and videos"), Choice("files", "Other files")])),
        ]),
        Section(id: "music", title: "Music", icon: "music.note", fields: [
            Field(key: "music.tab", label: "Open on", kind: .pick([
                Choice("albums", "Albums"), Choice("artists", "Artists"), Choice("tracks", "Songs"), Choice("playlists", "Playlists"),
                Choice("recent", "Recently played")])),
            Field(key: "music.recordings", label: "Count recordings and voice memos as music", kind: .flag),
            Field(key: "music.resume", label: "Pick up where you stopped", kind: .flag),
        ]),
        Section(id: "library", title: "Library", icon: "books.vertical", fields: [
            Field(key: "library.tab", label: "Open on", kind: .pick([
                Choice("home", "What you're in the middle of, and what's new"), Choice("movies", "Movies"), Choice("shows", "TV shows"),
                Choice("books", "Books"), Choice("audiobooks", "Audiobooks")])),
            Field(key: "library.sort", label: "Sort by", kind: .pick([Choice("title", "Title"), Choice("added", "Newest here"), Choice("year", "Year")])),
            Field(key: "library.next", label: "Play the next episode when one ends", kind: .flag),
            Field(key: "library.subs", label: "Subtitles on, when a video has them", kind: .flag),
        ]),
        Section(id: "due", title: "Coming up", icon: "calendar", fields: [
            Field(key: "due.days", label: "Show the next", kind: .number("days")),
            Field(key: "due.view", label: "Show as", kind: .pick([Choice("list", "A list"), Choice("calendar", "A calendar")])),
            Field(key: "due.hidden_sources", label: "What's in it", kind: .some(.dueSources, hides: true)),
        ], also: ["deadlines"]),
        Section(id: "review", title: "Review", icon: "tray.full", fields: [
            Field(key: "review.group", label: "Group suggestions by", kind: .pick([
                Choice("to", "Where they'd go"), Choice("from", "Where they are now"), Choice("category", "Category")])),
            Field(key: "review.batch", label: "Show at a time", kind: .number("files")),
            Field(key: "review.reasons", label: "The AI's reasons", kind: .flag),
            Field(key: "review.confirm", label: "Ask before approving many at once", kind: .flag),
        ], also: ["rules"]),
        Section(id: "dupes", title: "Duplicates & similar photos", icon: "square.on.square", fields: [
            Field(key: "dupes.keep", label: "Keep, by default", kind: .pick([
                Choice("organized", "The copy in a tidy folder"), Choice("oldest", "The oldest"), Choice("newest", "The newest"), Choice("largest", "The largest")])),
            Field(key: "dupes.strict", label: "Similar photos", kind: .pick([
                Choice("loose", "Loose: more groups"), Choice("normal", "Normal"), Choice("strict", "Strict: only near-identical")])),
            Field(key: "dupes.exclude", label: "Folders that never count (backups…)", kind: .folders),
        ], also: ["similar", "cleanup"]),
        Section(id: "history", title: "History & Trash", icon: "clock.arrow.circlepath", fields: [
            Field(key: "history.days", label: "History goes back", kind: .number("days")),
            Field(key: "trash.confirm", label: "Ask before emptying the Trash", kind: .flag),
        ], also: ["trash"]),
        Section(id: "analytics", title: "Analytics", icon: "chart.bar", fields: [
            Field(key: "analytics.hidden", label: "Parts", kind: .some(.analyticsParts, hides: true)),
        ]),
        Section(id: "status", title: "Status", icon: "waveform.path.ecg", fields: [
            Field(key: "status.hidden", label: "Cards", kind: .some(.statusCards, hides: true)),
            Field(key: "status.refresh", label: "Refresh by itself every", help: "0 for never.", kind: .number("seconds")),
        ]),
        Section(id: "me", title: "PDF forms: your details", icon: "person.text.rectangle", fields: [
            Field(key: "me.name", label: "Full name", help: "Kept on the NAS for this account. “Use my details” puts them in the matching boxes of a form.",
                  kind: .words("Not set")),
            Field(key: "me.email", label: "Email", kind: .words("Not set")),
            Field(key: "me.phone", label: "Phone", kind: .words("Not set")),
            Field(key: "me.street", label: "Street address", kind: .words("Not set")),
            Field(key: "me.city", label: "City", kind: .words("Not set")),
            Field(key: "me.state", label: "State (2 letters works best)", kind: .words("Not set")),
            Field(key: "me.zip", label: "ZIP code", kind: .words("Not set")),
        ], also: ["form", "pdf"]),
        Section(id: "apps", title: "Apps", icon: "shippingbox", fields: [
            Field(key: "apps.hide_stopped", label: "Hide stopped apps", kind: .flag),
            Field(key: "apps.hide_onenas", label: "Hide OneNAS's own containers", kind: .flag),
            Field(key: "apps.group", label: "Group by compose project", kind: .flag),
            Field(key: "apps.pins", label: "Pinned to the top", kind: .names),
            Field(key: "apps.alerts", label: "Send an alert when a newer image is published", kind: .flag, isOwners: true),
        ]),
        // Its pages, their order and the web app's tab bar are arranged on a page of its own (MenuOptionsView)
        Section(id: "menu", title: "Menu", icon: "line.3.horizontal", fields: [
            Field(key: "menu.groups", label: "Headings", help: "Main, Library, Organize, System and Add-ons. In the Menu, a tap on one folds it.", kind: .flag),
            Field(key: "addons.group", label: "Add-ons' pages together at the end", help: "Off mixes them in with the rest.", kind: .flag),
            Field(key: "menu.badge_review", label: "Review's count", kind: .flag),
            Field(key: "menu.badge_review_min", label: "Only show Review's count from", help: "0 shows it always.", kind: .number("waiting")),
            Field(key: "menu.badge_due", label: "Coming up's count", kind: .pick([
                Choice("month", "Due in the next 30 days"), Choice("week", "Due in the next 7 days"), Choice("overdue", "Overdue only"), Choice("off", "No count")])),
            Field(key: "menu.saved", label: "Saved searches", kind: .pick([
                Choice("show", "Under the pages"), Choice("top", "Above the pages"), Choice("hide", "Hidden")])),
            Field(key: "menu.start", label: "Open OneNAS on", help: "The iPhone app has its own: Settings, Tabs.", kind: .pick([
                Choice("home", "Home"), Choice("search", "Search"), Choice("browse", "Browse"), Choice("photos", "Photos"), Choice("deadlines", "Coming up"),
                Choice("review", "Review"), Choice("status", "Status")]), onlyWeb: true),
            Field(key: "menu.foot", label: "Storage and backup card at the bottom", help: "Off leaves just what's running and the status line.", kind: .flag, onlyWeb: true),
            Field(key: "menu.compact", label: "Icons only in the sidebar", help: "The names show when you point at one.", kind: .flag, onlyWeb: true),
        ] + WebMenu.merges.map { merge in
            Field(key: merge.key, label: merge.title, help: merge.names.map(WebMenu.title(named:)).joined(separator: " + "), kind: .flag, onlyWeb: true)
        }),
        Section(id: "ui", title: "Spacing, dates and money", icon: "textformat", fields: [
            Field(key: "ui.density", label: "Spacing", kind: .pick([Choice("comfortable", "Comfortable"), Choice("compact", "Compact")])),
            Field(key: "ui.date", label: "Dates", kind: .pick([
                Choice("auto", "This iPhone's way"), Choice("iso", "2026-12-21"), Choice("us", "12/21/2026"), Choice("eu", "21/12/2026")])),
            Field(key: "ui.clock", label: "Times", kind: .pick([Choice("auto", "This iPhone's way"), Choice("12", "3:15 PM"), Choice("24", "15:15")])),
            Field(key: "ui.week", label: "Weeks start on", kind: .pick([Choice("sun", "Sunday"), Choice("mon", "Monday")])),
            Field(key: "ui.currency", label: "Currency (3 letters)", kind: .words("USD, EUR, GBP, CAD…")),
            Field(key: "ui.confirm", label: "Ask “are you sure?”", help: "This app always asks before it deletes something.", kind: .pick([
                Choice("always", "Always"), Choice("deletes", "Only before deleting or emptying"), Choice("never", "Never")]), onlyWeb: true),
            Field(key: "ui.text", label: "Text size", help: "This app goes by the iPhone's own.", kind: .pick([
                Choice("small", "Small"), Choice("normal", "Normal"), Choice("large", "Large")]), onlyWeb: true),
            Field(key: "ui.motion", label: "Reduce animations", help: "This app goes by the iPhone's own.", kind: .flag, onlyWeb: true),
            Field(key: "ui.toast", label: "Messages stay for", kind: .number("milliseconds"), onlyWeb: true),
            Field(key: "ui.tips", label: "A tip the first time a page is opened", kind: .flag, onlyWeb: true),
            Field(key: "ui.shortcuts", label: "Keyboard shortcuts", kind: .flag, onlyWeb: true),
        ]),
    ]

    /// Options that aren't in the list above, and where they're chosen instead.
    static let elsewhere: [String: String] = [
        "home.cards": "the order of the web app's cards, on its Home",
        "due.leads": "Coming up, Reminder times",
        "tips.seen": "kept by the web app for itself",
        "menu.order": "Menu, the list of its pages",
        "menu.hidden": "Menu, the list of its pages",
        "menu.group_of": "Menu, the list of its pages",
        "menu.collapsed": "the Menu itself, a tap on a heading",
        "menu.tabs": "Menu, the web app's tab bar",
    ]

    /// What there is to tick for an option that is some of a list.
    static func list(_ of: Of, config: ServerConfig?) -> [Choice] {
        switch of {
        case .homeCards:
            [Choice("review", "Review"), Choice("due", "Coming up"), Choice("storage", "Storage & backups"), Choice("addons", "Add-on cards"),
             Choice("recent", "Recently added")]
        case .addonCards: (config?.addons ?? []).map { Choice($0.id, $0.name ?? $0.id) }
        case .kinds:
            ["image", "video", "audio", "pdf", "document", "spreadsheet", "presentation", "archive", "code", "email", "model3d", "design", "ebook",
             "calendar", "contact", "track", "finance", "sidecar"].map { Choice($0, Kind.name($0)) }
        case .categories: (config?.categories ?? []).map { Choice($0, $0) }
        case .dueSources: DuePieces.sources.map { Choice($0.key, $0.name) }
        case .statusCards:
            [Choice("stats", "Numbers at the top"), Choice("connections", "Connections"), Choice("inbox", "Inbox"), Choice("integrity", "Bit-rot check"),
             Choice("pools", "Storage pools"), Choice("drives", "Drives"), Choice("backups", "Backups"), Choice("details", "Key details"),
             Choice("kinds", "Storage by type"), Choice("categories", "Categories"), Choice("errors", "Recent errors")]
        case .analyticsParts:
            [Choice("forecast", "When it will be full"), Choice("hero", "Space used"), Choice("tiles", "Numbers"), Choice("backups", "Backups"),
             Choice("cleanup", "Where to free space"), Choice("types", "By file type"), Choice("folders", "Biggest folders"), Choice("exts", "By extension"),
             Choice("age", "By age"), Choice("history", "Over time"), Choice("cameras", "Cameras"), Choice("largest", "Largest files")]
        }
    }

    /// An option's name as the pages show it, for a refusal that only knows its key.
    static func label(_ key: String) -> String {
        switch key {
        case "menu.order": "The order of the menu"
        case "menu.hidden": "Hidden pages"
        case "menu.group_of": "The pages under each heading"
        case "menu.collapsed": "Folded headings"
        case "menu.tabs": "The web app's tab bar"
        default: sections.lazy.flatMap(\.fields).first { $0.key == key }?.label ?? key
        }
    }
}
