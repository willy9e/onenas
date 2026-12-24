import SwiftUI

/// The add-ons that are on, each with the pages it brings: the "Add-ons" part of the web app's menu.
/// An add-on's pages are the web app's own, so they open in `WebPageView`, signed in already.
/// Adding and removing them is `AddonsView`, in NAS settings.
struct AddonPagesView: View {
    @Environment(Session.self) private var session
    @State private var addons: Loaded<[WebPages.AddonOn]> = .waiting

    /// Only the owner adds them. Until the NAS has said who this is, assume so, as the app does.
    private var isOwner: Bool { session.config?.me.owner ?? true }

    var body: some View {
        LoadedView(state: addons, retry: load) { all in
            let mine = forMe(all)
            Upkeep.Scroll {
                if mine.isEmpty {
                    empty(othersHave: !all.isEmpty)
                } else {
                    CardColumns {
                        ForEach(mine) { AddonPagesCard(addon: $0) }
                    }
                    if isOwner { manage }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Add-ons")
        .navigationBarTitleDisplayMode(.inline)
        // Again each time the page is back in view: one may have been added or removed meanwhile
        .task { await load() }
    }

    /// What this account can do something with: the pages it may open, and for the owner also an
    /// add-on that has none of its own.
    private func forMe(_ all: [WebPages.AddonOn]) -> [WebPages.AddonOn] {
        let me = session.config?.me
        return all.compactMap { addon in
            var mine = addon
            mine.entries = addon.entries.filter { $0.isOpen(to: me) }
            return mine.entries.isEmpty && !isOwner ? nil : mine
        }
    }

    /// The way to where add-ons are added and removed.
    private var manage: some View {
        NavigationLink { AddonsView() } label: {
            HStack(spacing: 12) {
                IconTile(icon: "plus")
                Text("Add or remove add-ons").font(.body).foregroundStyle(Theme.ink)
            }
            .cardRow(chevron: true)
        }
        .buttonStyle(.plain)
        .card(padding: 0)
        .accessibilityIdentifier("addonPagesManage")
    }

    @ViewBuilder private func empty(othersHave: Bool) -> some View {
        if isOwner {
            VStack(spacing: 0) {
                SettingsEmpty(icon: "puzzlepiece.extension", title: "No add-ons yet",
                              text: "OneNAS keeps to what everyone needs: files, photos, music, search and backups. Add-ons add pages for particular jobs, like rentals or taxes. They're in Settings, under NAS settings, Add-ons.")
                NavigationLink { AddonsView() } label: { Text("Choose add-ons") }
                    .buttonStyle(.primary)
                    .accessibilityIdentifier("addonPagesChoose")
            }
            .frame(maxWidth: 420)
            .frame(maxWidth: .infinity)
        } else {
            SettingsEmpty(icon: "puzzlepiece.extension", title: othersHave ? "Nothing here for your account" : "No add-ons",
                          text: othersHave ? "This NAS has add-ons, and their pages are the owner's."
                              : "Add-ons add pages for particular jobs, like rentals or taxes. The owner of this NAS adds them.")
                .frame(maxWidth: 420)
                .frame(maxWidth: .infinity)
        }
    }

    private func load() async {
        await session.load($addons) { try await $0.addonPages() }
    }
}

/// One add-on on a card: what it's for, and the way to its pages. Most have one page, and then the
/// whole card leads to it.
private struct AddonPagesCard: View {
    var addon: WebPages.AddonOn

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if addon.entries.count == 1, let only = addon.entries.first {
                link(to: only) { head.cardRow(chevron: true) }
            } else {
                head.cardRow()
                ForEach(addon.entries) { entry in
                    CardDivider(inset: 14)
                    link(to: entry) {
                        HStack(spacing: 12) {
                            Image(systemName: Self.symbol(entry.icon)).font(.body).foregroundStyle(Theme.shared.accent)
                                .frame(width: 40).accessibilityHidden(true)
                            Text(entry.title).font(.body).foregroundStyle(Theme.ink)
                        }
                        .cardRow(chevron: true)
                    }
                }
                if addon.entries.isEmpty {
                    CardDivider(inset: 14)
                    Text("It has no page of its own: in the web app, it adds to the pages that are there.")
                        .font(.footnote).foregroundStyle(Theme.muted)
                        .cardRow()
                }
            }
        }
        .card(padding: 0)
    }

    private var head: some View {
        HStack(alignment: .top, spacing: 12) {
            IconTile(icon: Self.symbol(addon.entries.first?.icon ?? (addon.id == "docedit" ? "pen" : "box")))
            VStack(alignment: .leading, spacing: 3) {
                Text(addon.name).font(.body.weight(.medium)).foregroundStyle(Theme.ink)
                if !addon.summary.isEmpty {
                    Text(addon.summary).font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }

    private func link(to entry: WebPages.Entry, @ViewBuilder label: () -> some View) -> some View {
        NavigationLink { WebPageView(route: entry.route, title: entry.title) } label: { label() }
            .buttonStyle(.plain)
            .accessibilityIdentifier("addonPages-\(entry.route)")
    }

    /// The nearest of the iPhone's own symbols to the web app's icons, by the names those have.
    private static func symbol(_ icon: String) -> String {
        switch icon {
        case "ask": "sparkles"
        case "shield": "checkmark.shield"
        case "briefcase": "briefcase"
        case "people": "person.2"
        case "house": "house"
        case "chef": "fork.knife"
        case "link": "link"
        case "bank": "building.columns"
        case "repeat": "arrow.triangle.2.circlepath"
        case "taxes": "doc.text"
        case "plane": "airplane"
        case "car": "car"
        case "pen": "square.and.pencil"
        default: "puzzlepiece.extension"
        }
    }
}
