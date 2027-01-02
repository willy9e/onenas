import SwiftUI

// Who holds the video player. It's the app's and not the screen's, so a video can shrink into the video bar and
// go on while the app is used: the screen and the bar are two views of the one `Watching.Deck`.

extension Watching {
    /// What's being watched, if anything: one video in the whole app.
    @MainActor @Observable
    final class Now {
        static let shared = Now()

        private(set) var deck: Deck?
        private(set) var what: Playable?
        /// The player's screen is up.
        private(set) var isFull = false
        /// Why a video that was in the bar ended, for the app to say: nothing of it is left to say it.
        var trouble: String?
        /// The screen to bring back over the app, once the video is grown out of the bar. The first opening
        /// is the page's own cover, not this.
        var grown: Grown?
        /// What keeps the NAS converting and the place kept, which a screen would stop doing when it goes.
        @ObservationIgnored private var loops: [Task<Void, Never>] = []

        struct Grown: Identifiable {
            var what: Playable
            var deck: Deck
            var id: ObjectIdentifier { ObjectIdentifier(deck) }
        }

        var inBar: Bool { deck != nil && !isFull }

        /// A screen has a player: this one's from now on. Whatever else was on keeps its place and ends.
        func take(_ deck: Deck, for what: Playable) {
            isFull = true
            guard deck !== self.deck else { return }
            end()
            (self.deck, self.what, isFull) = (deck, what, true)
            deck.whenDone = { [weak self] why in
                guard let self, self.deck === deck, inBar else { return }
                close()
                trouble = why
            }
            loops = [Task { await deck.keepAlive() }, Task { await deck.rememberNowAndThen() }]
        }

        /// The player that has this very video on, so that opening it again carries on and doesn't begin anew.
        func playing(_ what: Playable) -> Deck? {
            guard let deck, (deck.what ?? self.what) == what, deck.problem == nil else { return nil }
            return deck
        }

        /// Into the bar. The screen puts itself away.
        func shrink() {
            guard let deck else { return }
            // The page under it asks how far the video got
            deck.keepPlace()
            isFull = false
            grown = nil
        }

        /// Out of the bar and back to the whole screen.
        func grow() {
            guard let deck, let what = deck.what ?? what else { return }
            isFull = true
            grown = Grown(what: what, deck: deck)
        }

        /// A screen has gone, however it went: the video ends with it, unless it went into the bar.
        func left(_ deck: Deck, shrunk: Bool) {
            guard !shrunk else { return }
            if deck === self.deck { close() } else { deck.close() }
        }

        func close() {
            end()
            isFull = false
            grown = nil
        }

        private func end() {
            guard let deck else { return }
            loops.forEach { $0.cancel() }
            loops = []
            self.deck = nil
            what = nil
            deck.close()
            deck.giveSoundBack()
            // The bar may have been holding the screen on through a wait
            Awake.stay(false, for: "a film")
        }
    }
}
