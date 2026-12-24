import SwiftUI

/// Waits for OneNAS to come back with another choice of volumes, as the web app does after its
/// button: it asks every few seconds, for five minutes at most, and has the NAS scan once the
/// volumes are mounted. The wait isn't the page's own. OneNAS restarts in the middle of it, which
/// can take minutes, and the scan is asked for whether or not anybody is still looking at the page:
/// without it a new volume stays empty in Browse until the NAS next scans by itself.
@MainActor @Observable
final class VolumesWait {
    static let shared = VolumesWait()

    /// How a wait ended.
    enum End: Equatable, Sendable {
        /// The volumes are mounted, and a scan was asked for.
        case ready
        /// OneNAS hasn't restarted with them in all that time.
        case stillWaiting
        /// It couldn't be started with them. The list says why.
        case failed

        /// The web app's words for it.
        var words: String {
            switch self {
            case .ready: "Drives are ready. They'll be scanned now."
            case .stillWaiting: "Still waiting for the drives. Check again in a minute."
            case .failed: "OneNAS couldn't restart with the drives."
            }
        }
    }

    /// The sign-in that's waited with. It's only compared: what comes for another one is nobody's.
    private var client: OneNASClient?
    private var waiting = false
    private var end: End?
    private var endedAt = Date.distantPast
    /// The last wait came to nothing, and the page doesn't begin another by itself.
    private var ranOut = false
    /// Goes up when the NAS has answered: the page reads its list again.
    private(set) var news = 0
    @ObservationIgnored private var task: Task<Void, Never>?
    /// How long it waits between one look and the next, as a share of what's usual, and how often
    /// it looks. The tests don't wait.
    @ObservationIgnored private let pace: Double
    @ObservationIgnored private let looks: Int

    init(pace: Double = 1, looks: Int = 60) {
        self.pace = pace
        self.looks = looks
    }

    private func isMine(_ asking: OneNASClient?) -> Bool { client != nil && client === asking }

    /// Whether it's waiting for the NAS that `asking` is signed in to.
    func isOn(for asking: OneNASClient?) -> Bool { waiting && isMine(asking) }

    /// How the wait for that NAS ended, until that's been said. Not when it was a while ago: by
    /// then the list says it, and "now" would be long over.
    func end(for asking: OneNASClient?, now: Date = .now) -> End? {
        guard isMine(asking), now.timeIntervalSince(endedAt) < 600 else { return nil }
        return end
    }

    /// The last wait for that NAS ran out without the volumes.
    func gaveUp(for asking: OneNASClient?) -> Bool { ranOut && isMine(asking) }

    /// How it ended has been said.
    func wasHeard() { end = nil }

    /// The NAS has taken another choice: waits for it to restart with it, from the start.
    func start(in session: Session) {
        guard let asked = session.client else { return }
        stop()
        client = asked
        waiting = true
        task = Task { await go(for: asked, in: session) }
    }

    /// The page has read the list. A choice that's still being applied is waited for, also when it
    /// was made in a browser or before the app was closed, but not again after a wait that came to
    /// nothing: that would go on for as long as the page is open.
    func follow(pending: Bool, in session: Session) {
        guard let asked = session.client else { return }
        if !pending {
            if isMine(asked), !waiting { ranOut = false }
        } else if !isMine(asked) || !(waiting || ranOut) {
            start(in: session)
        }
    }

    /// Signed out, or begun anew: nothing more is asked, and what was found is nobody's.
    func stop() {
        task?.cancel()
        task = nil
        client = nil
        (waiting, ranOut, end) = (false, false, nil)
    }

    private func go(for asked: OneNASClient, in session: Session) async {
        var ready = false, failed = false
        var looked = 0
        while !ready, !failed, looked < looks {
            looked += 1
            try? await Task.sleep(for: .seconds(5 * pace))
            // Stopped, or begun again meanwhile: what's kept here now is the next wait's
            if Task.isCancelled { return }
            guard session.client === asked else { return stop() }
            do {
                let now = try await Session.within(8) { try await asked.volumesLayout() }
                if Task.isCancelled { return }
                ready = !now.pending
                failed = now.pending && now.error != nil
                news += 1
            } catch APIError.notSignedIn {
                if Task.isCancelled { return }
                session.ended(for: asked)
                return stop()
            } catch {
                // No answer is what's expected of a OneNAS that's restarting
            }
        }
        if Task.isCancelled { return }
        guard session.client === asked else { return stop() }
        // Whether or not the NAS hears it, as on the web: it scans by itself too, only later
        if ready { try? await asked.scanNow() }
        if Task.isCancelled { return }
        guard session.client === asked else { return stop() }
        (waiting, ranOut) = (false, !ready)
        (end, endedAt) = (ready ? .ready : failed ? .failed : .stillWaiting, .now)
        news += 1
        task = nil
    }
}

extension Volumes {
    /// OneNAS couldn't be started with another choice of drives: that, and the end of the updater's log, as the
    /// web app has it. What can be done about it comes under it.
    struct CouldntStart<Actions: View>: View {
        var error: String
        @ViewBuilder var actions: Actions

        var body: some View {
            Upkeep.Notice(icon: "exclamationmark.triangle", title: "OneNAS couldn't restart with your choice of drives",
                          text: "This is what went wrong:", warn: true) {
                Text(error).font(.caption.monospaced()).foregroundStyle(Theme.ink).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                actions
            }
        }
    }

    static let moreInTheLog = "The end of state/update.log, in OneNAS's folder on the NAS, has more."
}
