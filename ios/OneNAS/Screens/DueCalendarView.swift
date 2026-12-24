import SwiftUI

/// Coming up in a calendar app: what the web app's "Add to my calendar" offers. The calendar asks
/// for new dates by a private link, which is the owner's to hand out and to take back.
struct DueCalendarView: View {
    @Environment(Session.self) private var session
    @State private var link: Loaded<String> = .waiting
    @State private var renewing = false
    @State private var said: Said?
    @State private var problem: String?

    var body: some View {
        LoadedView(state: link, retry: load) { link in
            CardForm {
                SettingsIntro(text: "Your calendar app checks OneNAS for new dates by itself, every few hours. The link has a private key in it, so share it only with people who may see these dates.")
                Section {
                    if let subscribe = SettingsForm.subscription(link) {
                        Link(destination: subscribe) { SettingsLabel(title: "Add to this iPhone's calendar", icon: "calendar.badge.plus") }
                            .accessibilityIdentifier("dueCalendarAdd")
                    }
                    if let url = URL(string: link) {
                        ShareLink(item: url) {
                            SettingsLabel(title: "Send or copy the link", icon: "square.and.arrow.up", detail: "For Outlook, Thunderbird or anything else.")
                        }
                        .accessibilityIdentifier("dueCalendarSend")
                    }
                    if let google = DuePieces.google(link) {
                        Link(destination: google) {
                            SettingsLabel(title: "Add to Google Calendar", icon: "arrow.up.forward.square",
                                          detail: "Opens Google's page. If it doesn't ask to add the calendar, paste the link there on a computer, under Other calendars, From URL.")
                        }
                        .accessibilityIdentifier("dueCalendarGoogle")
                    }
                    if DuePieces.isPrivate(link) {
                        SettingsWarning(text: "Google and Outlook.com fetch the calendar from their own servers, so they can only use it if OneNAS is reachable from the internet. On your home network or Tailscale, use this iPhone's calendar or a desktop app instead.")
                    }
                }
                Section {
                    NewLinkButton(making: renewing, make: renew)
                        .accessibilityIdentifier("dueCalendarRenew")
                }
            }
        }
        .navigationTitle("Add to my calendar")
        .navigationBarTitleDisplayMode(.inline)
        .said($said)
        .problem($problem)
        .task { await load() }
    }

    private func load() async {
        await session.load($link) { c in
            // A NAS that has no link yet has nothing to give a calendar
            guard let link = try await c.connections().calendarUrl, !link.isEmpty else {
                throw APIError.server(status: 404, message: "Your OneNAS has no link for calendars yet.")
            }
            return link
        }
    }

    /// The link that was here is taken off the page however it went: with the answer lost on the
    /// way, only the NAS knows whether it still works.
    private func renew() {
        renewing = true
        Task {
            let failed = await session.attempt { try await $0.renewLink(.calendar) }
            problem = failed
            link = .waiting
            await load()
            renewing = false
            if failed == nil, link.value != nil { said = Said("New link made") }
        }
    }
}

/// Changes a private link that somebody has who shouldn't: the calendar's, or Home Assistant's. It asks first.
struct NewLinkButton: View {
    var making: Bool
    var make: () -> Void

    var body: some View {
        AskingButton(question: "Make a new private link?", detail: "The old one stops working, so anything using it needs the new one.",
                     yes: "Make a new link", action: make) {
            HStack(spacing: 8) {
                SettingsLabel(title: "Make a new link", icon: "key", detail: "For when somebody has it who shouldn't.")
                Spacer(minLength: 8)
                if making { ProgressView() }
            }
        }
        .disabled(making)
    }
}
