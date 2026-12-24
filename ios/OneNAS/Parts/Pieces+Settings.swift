import SwiftUI

// What the settings pages are built from, beside the pieces every page shares (Pieces.swift): the
// line under a page's name, rows with their icon in the accent, and rows that say how something
// is at a glance.

/// The line under a page's name saying what the page holds, as the web app writes under each of
/// its Settings headings. A row of a CardList or CardForm, drawn on the page and not on a card.
struct SettingsNote: View {
    var text: String

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(Theme.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
    }
}

/// What a page of settings is for, at its top: a section of its own, drawn close to the cards it
/// introduces.
struct SettingsIntro: View {
    var text: String

    var body: some View {
        // A header with nothing under it: a row of its own would stand as tall as every other row,
        // with one line of text lost in the middle of it.
        Section {} header: {
            Text(text)
                .font(.subheadline)
                .foregroundStyle(Theme.muted)
                .textCase(nil)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityRemoveTraits(.isHeader)
        }
        .listSectionSpacing(14)
    }
}

/// A row's name with its icon in the accent, and a line under it when the row needs explaining.
/// It looks like a plain Label in a list wherever it sits: inside a button a Label would take the
/// button's color.
struct SettingsLabel: View {
    var title: String
    var icon: String
    var detail: String?

    var body: some View {
        Label {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(Theme.ink)
                if let detail, !detail.isEmpty {
                    Text(detail).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
        } icon: {
            Image(systemName: icon).foregroundStyle(Theme.shared.accent)
        }
    }
}

/// A name and what it's set to on one row, the value quiet at the far side. `leads` adds the small
/// arrow, for a row that is a button.
struct SettingsValue: View {
    var title: String
    var icon: String
    var value: String
    var leads = false

    var body: some View {
        LabeledContent {
            HStack(spacing: 8) {
                Text(value).foregroundStyle(Theme.muted).multilineTextAlignment(.trailing)
                if leads { Chevron() }
            }
        } label: {
            SettingsLabel(title: title, icon: icon)
        }
    }
}

/// A warning on a row of its own, in the web app's warning color.
struct SettingsWarning: View {
    var text: String

    var body: some View {
        Label {
            Text(text).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
        } icon: {
            Image(systemName: "exclamationmark.triangle").font(.footnote).foregroundStyle(Theme.warn)
        }
    }
}

/// A row that says how something is at a glance, the web app's list row: a picture on a tile, the
/// name with a chip beside it, and a line of details under them. For accounts, links, phones,
/// signed-in browsers and add-ons.
struct GlanceRow<Chips: View, Accessory: View>: View {
    var icon: String
    /// A person's name: their initial stands where the icon would.
    var person: String?
    var title: String
    var detail: String
    /// Ended or turned off: the row steps back.
    var quiet: Bool
    var chips: Chips
    var accessory: Accessory

    init(icon: String, person: String? = nil, title: String, detail: String = "", quiet: Bool = false,
         @ViewBuilder chips: () -> Chips, @ViewBuilder accessory: () -> Accessory) {
        self.icon = icon
        self.person = person
        self.title = title
        self.detail = detail
        self.quiet = quiet
        self.chips = chips()
        self.accessory = accessory()
    }

    var body: some View {
        HStack(spacing: 12) {
            HStack(spacing: 12) {
                if let person {
                    AccountAvatar(name: person, size: 40, quiet: quiet)
                } else {
                    IconTile(icon: icon, size: 40, color: quiet ? Theme.muted : nil)
                }
                VStack(alignment: .leading, spacing: 3) {
                    // The chip sits beside a name that fits on one line, and under one that doesn't:
                    // a long file name keeps the row's whole width.
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            name.lineLimit(1)
                            chips
                        }
                        VStack(alignment: .leading, spacing: 4) {
                            name.lineLimit(2)
                            chips
                        }
                    }
                    if !detail.isEmpty {
                        Text(detail).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            accessory
        }
        .padding(.vertical, 2)
    }

    private var name: some View {
        Text(title).foregroundStyle(quiet ? Theme.muted : Theme.ink).multilineTextAlignment(.leading)
    }
}

extension GlanceRow where Accessory == EmptyView {
    init(icon: String, person: String? = nil, title: String, detail: String = "", quiet: Bool = false, @ViewBuilder chips: () -> Chips) {
        self.init(icon: icon, person: person, title: title, detail: detail, quiet: quiet, chips: chips, accessory: { EmptyView() })
    }
}

extension GlanceRow where Chips == EmptyView, Accessory == EmptyView {
    init(icon: String, person: String? = nil, title: String, detail: String = "", quiet: Bool = false) {
        self.init(icon: icon, person: person, title: title, detail: detail, quiet: quiet, chips: { EmptyView() }, accessory: { EmptyView() })
    }
}

/// Who an account is, as a small picture: the NAS's own mark for its owner, anyone else's initial
/// on the accent's tint, the same size and shape.
struct AccountAvatar: View {
    var name: String
    var owner = false
    var size: CGFloat = 48
    /// An account that's turned off.
    var quiet = false

    var body: some View {
        if owner {
            Mark(size: size)
        } else {
            Text(Self.initial(name))
                .font(.system(size: size * 0.44, weight: .semibold))
                .foregroundStyle(quiet ? Theme.muted : Theme.shared.accent)
                .frame(width: size, height: size)
                .background(quiet ? Theme.field : Theme.shared.soft, in: RoundedRectangle(cornerRadius: size * 15 / 56, style: .continuous))
                .accessibilityHidden(true)
        }
    }

    /// The first letter of a name, as a capital; a name with no letter in it gets a dot.
    nonisolated static func initial(_ name: String) -> String {
        guard let first = name.trimmingCharacters(in: .whitespaces).first(where: { $0.isLetter || $0.isNumber }) else { return "•" }
        return String(first).uppercased()
    }
}

/// What an account is, in the web app's words (app/web/src/security.ts).
enum AccountWords {
    /// "Can look", "Can look and file". Any role this app doesn't know is named as the NAS names it.
    static func role(_ role: String) -> String {
        switch role {
        case "owner": "The owner"
        case "editor": "Can look and file"
        case "viewer": "Can look"
        default: role.prefix(1).uppercased() + role.dropFirst()
        }
    }

    /// "The owner", "Can look", "Can look and file · only Photos, Taxes" for an account kept to folders.
    static func what(role: String, owner: Bool = false, folders: [String]) -> String {
        if owner { return Self.role("owner") }
        return folders.isEmpty ? Self.role(role) : "\(Self.role(role)) · only \(folders.joined(separator: ", "))"
    }

    static func what(_ me: Me) -> String { what(role: me.role, owner: me.owner, folders: me.folders ?? []) }

    /// A day inside a sentence: "today", "yesterday", "Dec 3".
    static func day(_ date: Date) -> String {
        if Calendar.current.isDateInToday(date) { return "today" }
        if Calendar.current.isDateInYesterday(date) { return "yesterday" }
        return Words.day(date) ?? ""
    }
}

/// Something the web app's Settings has in this place that this app has no page of its own for: the
/// web app's page opens inside this one, signed in already.
struct WebPageRow: View {
    var title: String
    var icon: String
    var detail: String
    /// The page in the web app: "settings/cloud".
    var page: String
    /// The page's name over it, when the row says more than fits there.
    var heading: String?

    var body: some View {
        NavigationLink(value: Route.web(route: page, title: heading ?? title)) { SettingsLabel(title: title, icon: icon, detail: detail) }
    }
}

/// What only a browser can do: a passkey can't be made by a page inside an app. It keeps its place
/// and its name, so it's found where it's looked for, and opens OneNAS in a browser there.
struct InBrowserRow: View {
    @Environment(Session.self) private var session
    var title: String
    var icon: String
    var detail: String
    /// The page in the web app: "settings/cloud".
    var page: String

    var body: some View {
        if let url = Self.url(base: session.address, page: page) {
            Link(destination: url) { label }
                .accessibilityHint("Opens OneNAS in a browser")
        } else {
            label
        }
    }

    private var label: some View {
        HStack(spacing: 8) {
            SettingsLabel(title: title, icon: icon, detail: detail)
            Spacer(minLength: 8)
            Image(systemName: "arrow.up.right")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Theme.muted.opacity(0.7))
                .accessibilityHidden(true)
        }
        .contentShape(Rectangle())
    }

    /// The web app's address for one of its pages: it keeps the page after a #.
    nonisolated static func url(base: String, page: String) -> URL? {
        guard !base.isEmpty, var parts = URLComponents(string: base), parts.host?.isEmpty == false else { return nil }
        if !parts.path.hasSuffix("/") { parts.path += "/" }
        parts.query = nil
        parts.fragment = "/" + page
        return parts.url
    }
}

/// A row that leads to another page of this app that holds what the web app keeps here.
struct SettingsPageRow: View {
    var page: Page
    var detail: String

    var body: some View {
        NavigationLink(value: page.route) { SettingsLabel(title: page.title, icon: page.icon, detail: detail) }
    }
}

/// A list's empty state as a row: an icon and a friendly line, on the page and not on a card.
struct SettingsEmpty: View {
    var icon: String
    var title: String
    var text: String

    var body: some View {
        VStack(spacing: 10) {
            IconTile(icon: icon, size: 52)
            Text(title).font(.headline).foregroundStyle(Theme.ink).multilineTextAlignment(.center)
            Text(text).font(.subheadline).foregroundStyle(Theme.muted).multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 28)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .accessibilityElement(children: .combine)
    }
}
