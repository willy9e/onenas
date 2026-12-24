import SwiftUI

/// A few words about what was just done, said in passing: the web app's toast.
struct Said: Equatable {
    var words: String
    /// A way to what it's about, at the end of the words: "Trash", for files that went there.
    var link: String
    var to: Route?
    /// Saying the same thing twice is two toasts.
    private let id = UUID()

    init(_ words: String, link: String = "", to: Route? = nil) {
        self.words = words
        self.link = link
        self.to = to
    }

    /// With the way to a page, for an account that has it.
    init(_ words: String, see page: Page, me: Me?) {
        self.init(words, link: page.isOpen(to: me) ? page.title : "", to: page.isOpen(to: me) ? page.route : nil)
    }

    /// Long enough to read: four seconds, as the web app gives its longer ones, up to eight. With
    /// somewhere to go, six at least, and long enough to be found when it's heard and not seen.
    @MainActor var seconds: Double {
        if to != nil, UIAccessibility.isVoiceOverRunning { return 30 }
        return min(8, max(to == nil ? 4 : 6, Double(words.count) / 14))
    }
}

extension View {
    /// Has VoiceOver say what has come into view by itself. Not at once: it drops the words when a
    /// page, a sheet or a question is still moving.
    func aloud(_ words: String) -> some View {
        task(id: words) {
            guard !words.isEmpty, (try? await Task.sleep(for: .milliseconds(700))) != nil else { return }
            AccessibilityNotification.Announcement(words).post()
        }
    }
}

extension View {
    /// Says what was done at the foot of the page, for a few seconds or until it's tapped away.
    /// VoiceOver reads it out, wherever on the page it is.
    func said(_ said: Binding<Said?>) -> some View { modifier(Toast(said: said)) }
}

private struct Toast: ViewModifier {
    @Binding var said: Said?

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                ZStack {
                    if let said { note(said).transition(.opacity) }
                }
                .animation(.easeOut(duration: 0.2), value: said)
            }
            .task(id: said) {
                guard let now = said else { return }
                // The sheet or question that led to it is still closing, and VoiceOver would drop
                // the words for what comes into view after it
                try? await Task.sleep(for: .milliseconds(700))
                guard !Task.isCancelled else { return }
                AccessibilityNotification.Announcement(now.words).post()
                try? await Task.sleep(for: .seconds(now.seconds))
                // Clearing it is the last thing done: it ends this very wait
                if !Task.isCancelled { said = nil }
            }
            // Coming back to a page doesn't say it all over again
            .onDisappear { said = nil }
    }

    /// The page's own colors the other way round, as the web draws its toasts.
    private func note(_ now: Said) -> some View {
        HStack(spacing: 14) {
            Text(now.words)
                .font(.subheadline.weight(.medium))
                .fixedSize(horizontal: false, vertical: true)
                .padding(.vertical, 10)
            if let to = now.to {
                NavigationLink(value: to) {
                    HStack(spacing: 4) {
                        Text(now.link)
                        Image(systemName: "chevron.right").font(.caption.weight(.bold)).accessibilityHidden(true)
                    }
                    .font(.subheadline.weight(.bold))
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Open \(now.link)")
            }
        }
        .foregroundStyle(Theme.bg)
        .padding(.horizontal, 16)
        .background(Theme.ink, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .frame(maxWidth: 480)
        .padding(.horizontal, 16)
        .padding(.bottom, 12)
        .onTapGesture { said = nil }
        .accessibilityIdentifier("said")
    }
}
