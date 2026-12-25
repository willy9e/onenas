import SwiftUI

// How an account wants the app: the web app's "Options", which the NAS keeps for each account. A page
// uses one with a line, `@AccountOption("photos.group") private var group: Grouping`, much as it would
// `@AppStorage`: a change holds at once, here and on every page, and is sent to the NAS behind it. The
// web app and the account's other devices follow. What belongs to an iPhone's own screen, the tabs,
// Home's cards and how big photos are, stays on the iPhone (`Prefs`).

/// What an option can hold.
protocol OptionValue: Equatable, Sendable {
    /// Nil when what the NAS sent isn't one of these: then the usual one holds.
    init?(option: PrefValue)
    var asOption: PrefValue { get }
}

extension Bool: OptionValue {
    init?(option: PrefValue) {
        guard case .flag(let v) = option else { return nil }
        self = v
    }
    var asOption: PrefValue { .flag(self) }
}

extension Int: OptionValue {
    init?(option: PrefValue) {
        guard case .number(let v) = option, let whole = Int(exactly: v.rounded()) else { return nil }
        self = whole
    }
    var asOption: PrefValue { .number(Double(self)) }
}

extension String: OptionValue {
    init?(option: PrefValue) {
        guard case .text(let v) = option else { return nil }
        self = v
    }
    var asOption: PrefValue { .text(self) }
}

extension Array: OptionValue where Element == String {
    init?(option: PrefValue) {
        guard case .list = option else { return nil }
        self = option.words
    }
    var asOption: PrefValue { .list(map(PrefValue.text)) }
}

extension Dictionary: OptionValue where Key == String, Value: OptionValue {
    init?(option: PrefValue) {
        guard case .named(let v) = option else { return nil }
        self = v.compactMapValues(Value.init(option:))
    }
    var asOption: PrefValue { .named(mapValues(\.asOption)) }
}

/// A page's own choices, named as the web names them: `enum Grouping: String, OptionValue`.
extension OptionValue where Self: RawRepresentable, RawValue == String {
    init?(option: PrefValue) {
        guard let words = option.text, let this = Self(rawValue: words) else { return nil }
        self = this
    }
    var asOption: PrefValue { .text(rawValue) }
}

extension BrowseSort: OptionValue {}
extension SensitiveMode: OptionValue {}
extension BrowseLayout: OptionValue {}

/// Who holds a set of options: the session has this account's own, and the owner can have another's.
@MainActor protocol OptionsKeeper: AnyObject {
    /// One as it holds now. The usual one until somebody chooses.
    func kept(_ key: String) -> PrefValue
    /// Changes some. They hold at once and are on their way to the NAS.
    func choose(_ changes: [String: PrefValue])
    /// The owner chose this one, and whoever's it is can't change it.
    func isFixed(_ key: String) -> Bool
}

extension OptionsKeeper {
    func option<Value: OptionValue>(_ key: String, as: Value.Type = Value.self) -> Value {
        if let value = Value(option: kept(key)) { return value }
        guard let usual = Options.usual[key].flatMap(Value.init(option:)) else {
            preconditionFailure("No option \(key) that holds a \(Value.self)")
        }
        return usual
    }

    func choose(_ key: String, _ value: some OptionValue) { choose([key: value.asOption]) }

    func binding<Value: OptionValue>(_ key: String) -> Binding<Value> {
        Binding(get: { self.option(key) }, set: { self.choose(key, $0) })
    }

    /// The same for a row of choices: what's kept is read as one of them (`Options.chosen`).
    func choice(_ key: String) -> Binding<String> {
        Binding(get: { Options.chosen(self.option(key), for: key) }, set: { self.choose(key, $0) })
    }

    /// The options on a page back to how they come, and no others. The NAS can do it to all whose names
    /// begin alike, but those aren't the ones on the page: History has "trash.confirm", and Coming up's
    /// reminder times are chosen elsewhere.
    func reset(_ fields: [Options.Field]) {
        choose(Options.usual.filter { usual in !isFixed(usual.key) && fields.contains { $0.key == usual.key } })
    }
}

/// One of this account's options, for a page: read it, or set it and it's chosen.
@MainActor @propertyWrapper
struct AccountOption<Value: OptionValue>: DynamicProperty {
    @Environment(Session.self) private var session
    private let key: String

    init(_ key: String) { self.key = key }

    var wrappedValue: Value {
        get { session.option(key) }
        nonmutating set { session.choose(key, newValue) }
    }

    var projectedValue: Binding<Value> { session.binding(key) }
}

/// This account's options as this iPhone last heard them, and what was changed here since. They hold
/// until the NAS has said more, also when the app is opened without it.
struct OptionsKept: Codable, Equatable {
    /// The account, on its NAS: another that signs in here doesn't find them.
    var who: String
    var said: [String: PrefValue] = [:]
    /// What the owner fixed for this account. Nothing when an older app kept them.
    var fixed: [String: PrefValue]?
    /// Not on the NAS yet.
    var unsent: [String: PrefValue] = [:]

    static let key = "options"

    /// Both together: what holds.
    var held: [String: PrefValue] { said.merging(unsent) { $1 } }

    /// Whether the owner took this page out of the menu for good.
    func isLockedOff(_ name: String) -> Bool { fixed?["menu.hidden"]?.words.contains(name) ?? false }

    static func load(from defaults: UserDefaults) -> OptionsKept? {
        defaults.data(forKey: key).flatMap { try? JSONDecoder().decode(OptionsKept.self, from: $0) }
    }

    func save(to defaults: UserDefaults) { defaults.set(try? JSONEncoder().encode(self), forKey: Self.key) }
}

/// The list of all there is to choose, as the web app's Settings has it (Pages, Menu, Appearance) and
/// under its names. The NAS's own list is `SPEC` in prefs.py: a test holds the two together.
enum Options {
    /// One thing to choose.
    struct Field: Identifiable, Sendable {
        var key: String
        var label: String
        var help = ""
        var kind: Shape
        /// Only the web app goes by it: a mouse, a keyboard or a side menu is what it's about, or this
        /// app has a way of its own.
        var onlyWeb = false
        /// It's the whole NAS's, so only the owner is offered it.
        var isOwners = false
        /// Not for an account that can only look.
        var isEditors = false
        var id: String { key }
    }

    /// What there is to choose, and so what its row looks like.
    enum Shape: Sendable {
        /// One of a few.
        case pick([Choice])
        case flag
        /// A number in the option's range, with what it counts.
        case number(String)
        /// A few words, with an example of them.
        case words(String)
        /// A folder on the NAS. Empty means what the words say.
        case folder(String)
        case folders
        /// Names, one to a line.
        case names
        /// Some of a list. `hides` when the option names what is left out, so a tick is what's shown.
        case some(Of, hides: Bool)
    }

    struct Choice: Identifiable, Sendable {
        var value: String
        var words: String
        var id: String { value }
        init(_ value: String, _ words: String) { (self.value, self.words) = (value, words) }
    }

    /// The lists that come from the NAS or from elsewhere in the app.
    enum Of: Sendable { case homeCards, addonCards, kinds, categories, dueSources, statusCards, analyticsParts }

    struct Section: Identifiable, Sendable {
        /// The web's name for it, and the first part of its options' names.
        var id: String
        var title: String
        /// The title of its own page, where only its name would be taken for the page it's about.
        var heading: String {
            switch id {
            case "ui", "me": title
            case "photos": "Photos options"
            case "dupes": "Duplicates options"
            case "history": "History options"
            default: "\(title) options"
            }
        }
        var icon: String
        var fields: [Field]
        /// Its options are one another's pages' as well: History's are Trash's too.
        var also: [String] = []
    }

    static func section(_ id: String) -> Section? { sections.first { $0.id == id || $0.also.contains(id) } }

    /// What's kept for a row of choices, as one of them. An older NAS may still keep one that's off
    /// the list by now: "The largest" copy to keep, which was the oldest all along.
    static func chosen(_ kept: String, for key: String) -> String {
        key == "dupes.keep" ? Tidy.Keep(kept: kept)?.rawValue ?? kept : kept
    }

    /// What each is until somebody chooses.
    static let usual: [String: PrefValue] = [
        "menu.order": .list([]),
        "menu.hidden": .list([]),
        "menu.groups": .flag(true),
        "menu.group_of": .named([:]),
        "menu.collapsed": .list([]),
        "menu.merge_files": .flag(true),
        "menu.merge_photos": .flag(true),
        "menu.merge_cleanup": .flag(true),
        "menu.merge_history": .flag(true),
        "menu.merge_system": .flag(true),
        "menu.merge_review": .flag(true),
        "menu.tabs": .list([.text("search"), .text("ask"), .text("browse"), .text("review")]),
        "menu.start": .text("home"),
        "menu.badge_review": .flag(true),
        "menu.badge_review_min": .number(0),
        "menu.badge_due": .text("month"),
        "menu.saved": .text("show"),
        "menu.foot": .flag(true),
        "menu.compact": .flag(false),

        "home.cards": .list([.text("review"), .text("due"), .text("storage"), .text("addons"), .text("recent")]),
        "home.hidden": .list([]),
        "home.greeting": .flag(true),
        "home.recent": .number(12),
        "home.tip": .flag(true),

        "search.sort": .text("relevance"),
        "search.layout": .text("list"),
        "search.limit": .number(50),
        "search.snippets": .flag(true),
        "search.mode": .text("smart"),
        "search.history": .flag(true),
        "search.suggest": .flag(true),
        "search.suggest_count": .number(5),
        "search.exclude_kinds": .list([]),
        "search.exclude_categories": .list([]),

        "ask.scope": .text(""),
        "ask.sources": .text("open"),
        "ask.length": .text("short"),
        "ask.keep": .flag(true),
        "ask.changes": .text("preview"),

        "browse.start": .text(""),
        "browse.layout": .text("list"),
        "browse.sort": .text("name"),
        "browse.sizes": .flag(true),
        "browse.hidden": .flag(false),
        "browse.click": .text("preview"),
        "browse.drives": .text("mixed"),

        "scan.folder": .text(""),
        "scan.name": .text(""),
        "scan.multipage": .flag(true),
        "scan.enhance": .flag(true),
        "scan.color": .text("color"),
        "scan.review": .flag(true),

        "photos.group": .text("month"),
        "photos.tile": .number(130),
        "photos.screenshots": .flag(true),
        "photos.live": .flag(true),
        "photos.autoplay": .flag(false),
        "photos.source": .text("both"),
        "photos.exclude": .list([]),
        "photos.sensitive": .text("blur"),

        "map.layer": .text("street"),
        "map.cluster": .flag(true),
        "map.show": .text("all"),

        "music.tab": .text("albums"),
        "music.recordings": .flag(true),
        "music.resume": .flag(true),

        "library.tab": .text("home"),
        "library.sort": .text("title"),
        "library.next": .flag(true),
        "library.subs": .flag(false),

        "due.days": .number(60),
        "due.hidden_sources": .list([]),
        "due.view": .text("list"),
        "due.leads": .named([:]),

        "review.group": .text("to"),
        "review.batch": .number(50),
        "review.reasons": .flag(true),
        "review.confirm": .flag(true),

        "dupes.strict": .text("normal"),
        "dupes.keep": .text("organized"),
        "dupes.exclude": .list([]),

        "history.days": .number(90),

        "trash.confirm": .flag(true),

        "analytics.hidden": .list([]),

        "status.hidden": .list([]),
        "status.refresh": .number(0),

        "apps.hide_stopped": .flag(false),
        "apps.hide_onenas": .flag(false),
        "apps.group": .flag(true),
        "apps.pins": .list([]),
        "apps.alerts": .flag(false),

        "addons.group": .flag(false),
        "addons.home_hidden": .list([]),

        "ui.density": .text("comfortable"),
        "ui.text": .text("normal"),
        "ui.date": .text("auto"),
        "ui.clock": .text("auto"),
        "ui.week": .text("sun"),
        "ui.currency": .text("USD"),
        "ui.confirm": .text("deletes"),
        "ui.motion": .flag(false),
        "ui.toast": .number(2600),
        "ui.shortcuts": .flag(true),
        "ui.tips": .flag(true),

        "tips.seen": .list([]),

        "me.name": .text(""),
        "me.email": .text(""),
        "me.phone": .text(""),
        "me.street": .text(""),
        "me.city": .text(""),
        "me.state": .text(""),
        "me.zip": .text(""),
    ]

    /// How far each number goes. The NAS moves what's beyond into it.
    static let ranges: [String: ClosedRange<Int>] = [
        "menu.badge_review_min": 0...100000,
        "home.recent": 0...30,
        "search.limit": 20...200,
        "search.suggest_count": 3...12,
        "photos.tile": 70...340,
        "due.days": 7...730,
        "review.batch": 10...500,
        "history.days": 7...3650,
        "status.refresh": 0...600,
        "ui.toast": 1000...15000,
    ]
}
