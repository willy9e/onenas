import SwiftUI

// The front door: what a person sees before they're in. Where the NAS is, signing in, and a NAS
// that isn't answering are all built from these, after the web app's sign-in page: the mark and
// the name, one card, one filled button, and the other choices as plain words under it.

/// A front-door page: the mark and the name above what the page holds, no wider than the web's
/// sign-in card. It rests in the middle of the screen when there's room and scrolls when there
/// isn't (a phone on its side, the keyboard up), so nothing on it is ever out of reach.
struct Door<Content: View>: View {
    /// Under the name: which NAS this is about.
    var line: String?
    @ViewBuilder var content: Content
    @Environment(\.verticalSizeClass) private var vertical

    /// A phone on its side has little height: there the mark and the name share one line.
    private var short: Bool { vertical == .compact }

    var body: some View {
        GeometryReader { box in
            ScrollView {
                VStack(spacing: 14) {
                    head.padding(.bottom, short ? 2 : 10)
                    content
                }
                .frame(maxWidth: 420)
                .padding(.horizontal, 16)
                .padding(.vertical, short ? 12 : 20)
                // At least as tall as the screen, so a page shorter than it rests in the middle.
                // The keyboard has taken its share by then: the middle is of what still shows.
                .frame(maxWidth: .infinity, minHeight: box.size.height)
            }
            .scrollIndicators(.hidden)
            // A page that fits still gives under a finger: that drag is how the keyboard is put away.
            .scrollDismissesKeyboard(.interactively)
        }
        .background(Theme.bg.ignoresSafeArea())
        // There's no bar at the top of a door. Scrolled up (the keyboard is out and the page is
        // long), the page goes behind this strip of the background, not through the clock.
        .overlay(alignment: .top) { Theme.bg.ignoresSafeArea(edges: .top).frame(height: 0).allowsHitTesting(false) }
    }

    private var head: some View {
        // The same views in one arrangement or the other, so turning the phone only moves them.
        let lay = short ? AnyLayout(HStackLayout(spacing: 10)) : AnyLayout(VStackLayout(spacing: 12))
        return lay {
            Mark(size: short ? 34 : 60)
            VStack(alignment: short ? .leading : .center, spacing: 2) {
                Text("OneNAS")
                    .font(short ? .headline : .title2.weight(.bold))
                    .foregroundStyle(Theme.ink)
                if let line {
                    Text(line)
                        .font(.subheadline)
                        .foregroundStyle(Theme.muted)
                        .lineLimit(2)
                        .truncationMode(.middle)
                        .multilineTextAlignment(short ? .leading : .center)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// One field on a door's card: its name above it, as the web app labels its own, and a well that
/// shows which field is being typed in.
struct DoorField<Content: View>: View {
    var label: String
    /// Under the field: what goes in it, or what else may.
    var hint: String?
    var focused = false
    /// The well is taller than its line of text. A tap anywhere in it should start typing.
    var focus: () -> Void = {}
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        VStack(alignment: .leading, spacing: 6) {
            // The field itself carries these words for VoiceOver, so they're read once.
            Text(label).font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
            content
                .foregroundStyle(Theme.ink)
                .accessibilityLabel(label)
                .padding(.horizontal, 12)
                .frame(minHeight: 48)       // as tall as the button under it
                .background {
                    // The tap is for a finger. VoiceOver has the field itself to go to.
                    shape.fill(Theme.field).onTapGesture(perform: focus).accessibilityHidden(true)
                }
                .overlay {
                    shape.strokeBorder(focused ? Theme.shared.accent : Theme.line, lineWidth: focused ? 1.5 : 1)
                        .allowsHitTesting(false)
                }
                .animation(.easeOut(duration: 0.12), value: focused)
            if let hint {
                Text(hint).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// A few words on a door's card with an icon before them: what went wrong, in the warning color,
/// or something worth knowing, quietly.
struct DoorNote: View {
    var icon: String
    var text: String
    /// Trouble. Otherwise it's only news.
    var warns = true
    /// Something to know before going on, not the answer to what was just tried: set apart on a
    /// tint of its color, so the two can be told from each other when both are showing.
    var standing = false

    var body: some View {
        let ink = warns ? Theme.warn : Theme.muted
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: icon).accessibilityHidden(true)
            Text(text).fixedSize(horizontal: false, vertical: true)
        }
        .font(.footnote)
        .foregroundStyle(ink)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(standing ? 12 : 0)
        .background(ink.opacity(standing ? 0.12 : 0), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .accessibilityElement(children: .combine)
        .onAppear(perform: announce)
        .onChange(of: text) { announce() }
    }

    /// What went wrong is read out as it arrives, as the web page's alert is: VoiceOver is on the
    /// button that was pressed, and wouldn't otherwise say that anything came of it.
    private func announce() {
        if warns, !standing { AccessibilityNotification.Announcement(text).post() }
    }
}

/// A door's one filled button: the whole width of its card, with a spinner while its work runs.
struct DoorButton: View {
    var title: String
    var busy = false
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            // The spinner goes at the end, over the button, so the words don't shift when it comes.
            Text(title)
                .frame(maxWidth: .infinity, minHeight: 28)
                .overlay(alignment: .trailing) {
                    if busy { ProgressView().tint(Theme.shared.accentInk) }
                }
        }
        .buttonStyle(.primary)
    }
}

/// A quiet choice under a door's card: plain words in the accent, or in the warning color for one
/// that undoes something (signing out), as the web app colors its own.
struct DoorLink: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.medium))
            .multilineTextAlignment(.center)
            .foregroundStyle(configuration.role == .destructive ? Theme.warn : Theme.shared.accent)
            .padding(.horizontal, 10)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
            .opacity(configuration.isPressed ? 0.6 : 1)
    }
}

extension ButtonStyle where Self == DoorLink {
    static var doorLink: DoorLink { DoorLink() }
}
