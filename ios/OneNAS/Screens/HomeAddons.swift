import SwiftUI

// What stands on Home beside the app's own cards: the add-ons' cards, and the notice that off-site
// copies and clean-ups are on hold.

/// An add-on's card on Home, with what the web app's has: what you're owed, what the subscriptions come
/// to, the properties, the cars. It leads to the add-on's pages for whoever gets those; anybody else
/// just reads it.
struct AddonHomeCard: View {
    @Environment(Session.self) private var session
    var card: AddonCard
    var me: Me?

    /// The add-on's own page, if this account can open it.
    private var page: WebPages.Entry? { WebPages.known[card.id]?.entries.first.flatMap { $0.isOpen(to: me, on: session.config) ? $0 : nil } }

    /// As many properties or cars as the web app's card names. All of them are on the add-on's page.
    private static let most = 4

    var body: some View {
        switch card {
        case .business(let business):
            titled(business.name.isEmpty ? "Business" : business.name) {
                figure(Words.money(business.owed) ?? "", Self.owed(business))
                line("\(Words.money(business.income) ?? "") paid in \(String(business.year))")
            }
        case .subscriptions(let all):
            titled("Subscriptions") {
                figure(Words.money(all.perMonth) ?? "", "a month · \(Words.money(all.perYear) ?? "") a year")
                if all.trials > 0 { line("\(Upkeep.count(all.trials, "free trial", "free trials")) ending soon") }
            }
        case .properties(let all):
            titled("Properties") {
                Upkeep.Lines {
                    ForEach(all.prefix(Self.most)) { one in
                        row(one.id, one.name) { Text(Self.says(one)).font(.footnote).foregroundStyle(Theme.muted) }
                    }
                }
            }
        case .vehicles(let all):
            titled("Vehicles") {
                Upkeep.Lines {
                    ForEach(all.prefix(Self.most)) { one in
                        row(one.id, one.name) {
                            if one.overdue > 0 {
                                ToneChip(text: "\(one.overdue.formatted()) due", tone: .over)
                            } else {
                                Text(Self.says(one)).font(.footnote).foregroundStyle(Theme.muted)
                            }
                        }
                    }
                }
            }
        }
    }

    private func titled(_ title: String, @ViewBuilder _ content: () -> some View) -> some View {
        TitledCard(title: title, to: page.map { Route.web(route: $0.route, title: $0.title) }, content: content)
            .accessibilityIdentifier("addonCard-\(card.id)")
    }

    /// The number the card is about, which leads where the card's name does.
    @ViewBuilder
    private func figure(_ value: String, _ words: String) -> some View {
        let number = BigNumber(value: value, words: words)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        if let page {
            NavigationLink(value: Route.web(route: page.route, title: page.title)) { number }.buttonStyle(.plain)
        } else {
            number
        }
    }

    private func line(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }

    /// One property or car, which opens its own page.
    @ViewBuilder
    private func row(_ id: Int, _ name: String, @ViewBuilder says: () -> some View) -> some View {
        let line = Upkeep.NameAndChips {
            Text(name).font(.subheadline).foregroundStyle(Theme.ink)
        } chips: {
            says()
        }
        if let page {
            NavigationLink(value: Route.web(route: "\(page.route)/\(id)", title: name)) {
                // The room around a row is part of it: by itself, one line is little to hit
                line.padding(.vertical, 12).contentShape(Rectangle()).accessibilityElement(children: .combine)
            }
            .buttonStyle(.plain)
            .padding(.vertical, -12)
        } else {
            line.accessibilityElement(children: .combine)
        }
    }

    // ---------------------------------------------------------------- the web app's words

    /// "owed to you, $240.00 overdue"
    nonisolated static func owed(_ business: AddonCard.Business) -> String {
        "owed to you" + (business.overdue > 0 ? ", \(Words.money(business.overdue) ?? "") overdue" : "")
    }

    /// "12 docs · $1,830.00 in 2026"
    nonisolated static func says(_ property: AddonCard.Property) -> String {
        var words = Upkeep.count(property.documents, "doc", "docs")
        if property.total != 0, let total = Words.money(property.total) {
            words += " · \(total)" + (property.year.map { " in \($0)" } ?? "")
        }
        return words
    }

    /// What's next for a car that has nothing overdue, "Oil change Jan 12, 2027", or else how far it has gone.
    nonisolated static func says(_ vehicle: AddonCard.Vehicle) -> String {
        if let next = vehicle.next { return [next.what, next.dueOn?.asDay ?? ""].filter { !$0.isEmpty }.joined(separator: " ") }
        return vehicle.miles.map { "\(Insight.Amount.nearest($0).formatted()) mi" } ?? ""
    }
}

/// Off-site copies and clean-ups are on hold: why, and the way on. It's on the Activity page, and on
/// Home as well, as on the web, because nobody goes looking for it.
struct HoldNotice<Seeing: View>: View {
    var hold: Changes.Hold
    /// It's being taken off hold.
    var busy: Bool
    /// Only the owner can do something about it.
    var isOwner = true
    var carryOn: () -> Void
    /// The way to what changed.
    @ViewBuilder var seeing: Seeing

    var body: some View {
        Upkeep.Notice(icon: "exclamationmark.shield", title: "Off-site copies and clean-ups are on hold.", text: hold.words, warn: true) {
            if !isOwner {
                EmptyView()
            } else if hold.isMove {
                TextLink("Finish the move", to: .web(route: "settings/move", title: "Move to a new NAS"), small: true)
                    .accessibilityIdentifier("homeFinishMove")
            } else {
                Flow(spacing: 16) {
                    AskingButton(hold.goingOn,
                                 question: "Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too.",
                                 yes: "Carry on", action: carryOn)
                        .buttonStyle(.primary)
                        .controlSize(.small)
                        .disabled(busy)
                        .accessibilityIdentifier("homeCarryOn")
                    seeing
                }
            }
        }
    }
}

extension Changes.Hold {
    /// It's this NAS that isn't finished taking over from another.
    var isMove: Bool { by == "move" }

    /// The main folder came up empty, which is no computer's doing.
    var isEmptyMain: Bool { by == "main" }

    var words: String {
        [text, isMove ? nil : isEmptyMain ? "So good copies aren't cleared out for an empty folder."
            : "So good copies aren't replaced by damaged ones. If these changes were yours, carry on. If not, turn off the computer that made them first."]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// What the button says that ends it.
    var goingOn: String { isEmptyMain ? "I took them out: carry on" : "These changes were mine: carry on" }
}
