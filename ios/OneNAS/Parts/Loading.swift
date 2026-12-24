import SwiftUI

/// Something fetched from the NAS: not yet, here, or why not.
enum Loaded<Value> {
    case waiting
    case here(Value)
    case failed(String)

    var value: Value? {
        if case .here(let v) = self { return v }
        return nil
    }
}

/// Which of a screen's questions to the NAS was the last. A screen may ask again before it has been
/// answered, for another filter or after a change, and the answers can come in any order: what
/// comes to an earlier question is old news, and isn't shown over what the last one brings.
struct Round: Equatable {
    private var last = 0

    mutating func ask() -> Int {
        last += 1
        return last
    }
    /// A question that was called off: the one before it, if that's still on its way, counts again.
    mutating func takeBack(_ mine: Int) { if mine == last { last -= 1 } }
    func isLast(_ mine: Int) -> Bool { mine == last }
}

extension Session {
    /// Runs a request for a screen. A session that ended sends the app back to sign-in; a cancelled
    /// request (the screen went away, or was pulled to refresh again) changes nothing. `round`, a
    /// state of the screen's own, is for one that can ask again before it has been answered.
    func load<T>(_ into: Binding<Loaded<T>>, round: Binding<Round>? = nil, _ work: (OneNASClient) async throws -> T) async {
        guard let client else { return }
        let mine = round?.wrappedValue.ask() ?? 0
        func isLast() -> Bool { round?.wrappedValue.isLast(mine) ?? true }
        do {
            try await findNAS()
            let value = try await work(client)
            // A screen may ask for its optional parts with `try?`, which turns a cancelled request
            // into "nothing there": what a cancelled load put together isn't shown over a whole one
            try Task.checkCancellation()
            if isLast() { into.wrappedValue = .here(value) }
        } catch is CancellationError {
            round?.wrappedValue.takeBack(mine)
        } catch APIError.notSignedIn {
            ended(for: client)
        } catch {
            let hasSome = into.wrappedValue.value != nil
            if case APIError.unreachable = error, self.client === client {
                wentQuiet()
                if hasSome { fellBehind() }         // it stays, and the strip above the tab bar says it's from before
            }
            if isLast(), !hasSome { into.wrappedValue = .failed(error.localizedDescription) }
        }
    }

    /// After the NAS went quiet nothing sits out a whole request to learn that it still is: it's
    /// asked first, for a few seconds, whether it's there.
    private func findNAS() async throws {
        if await isBack() { return }
        try Task.checkCancellation()
        throw APIError.unreachable("Your OneNAS isn't answering.")
    }

    /// Runs a change (rename, trash…). Returns what went wrong, in words, or nil.
    func attempt(_ work: (OneNASClient) async throws -> Void) async -> String? {
        guard let client else { return nil }
        let hold = Hold()
        defer { hold.end() }
        do {
            try await findNAS()
            try await work(client)
            return nil
        } catch APIError.notSignedIn {
            ended(for: client)
            return nil
        } catch is CancellationError {
            return nil
        } catch {
            if case APIError.unreachable = error, self.client === client { wentQuiet() }
            return error.localizedDescription
        }
    }
}

/// Asks iOS for a little longer when the app is left while an answer, or word of a change, is on its
/// way: about half a minute, which is often enough to find it there on coming back.
@MainActor
final class Hold {
    private var id = UIBackgroundTaskIdentifier.invalid

    init() {
        id = UIApplication.shared.beginBackgroundTask(withName: "Waiting for OneNAS") { [weak self] in self?.end() }
    }

    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}

/// Keeps the iPhone from locking by itself while somebody waits for what that would cut off: an answer
/// from an AI, a big film being made ready. Each goes by a name, so one that's over doesn't end it for
/// another that isn't.
@MainActor
enum Awake {
    private(set) static var reasons: Set<String> = []

    static func stay(_ on: Bool, for reason: String) {
        if on { reasons.insert(reason) } else { reasons.remove(reason) }
        UIApplication.shared.isIdleTimerDisabled = !reasons.isEmpty
    }
}

/// What a screen shows instead of its content while that's loading or couldn't be had.
struct LoadedView<Value, Content: View>: View {
    var state: Loaded<Value>
    var retry: () async -> Void
    /// Off on screens that are themselves under Settings.
    var showsWayOut = true
    /// In a cover or sheet of its own (a reader, a choice to make), with a way to close it and no
    /// pages to go to: only "Try again".
    var onItsOwn = false
    /// Off where something is being typed or changed: loading it again by itself could undo that.
    var catchesUp = true
    @ViewBuilder var content: (Value) -> Content

    var body: some View {
        states.background(Theme.bg.ignoresSafeArea())
    }

    @ViewBuilder private var states: some View {
        switch state {
        case .waiting:
            ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
        case .here(let value):
            content(value).modifier(CatchUp(isOn: catchesUp && !onItsOwn, load: retry))
        case .failed(let words):
            Unloaded(words: words, retry: retry, showsFiles: !onItsOwn, showsWayOut: showsWayOut && !onItsOwn)
        }
    }
}

extension View {
    /// For what stands where something couldn't be had: while the NAS is quiet it's asked now and
    /// then whether it's back, and when it is, `work` gets what's missing without being tapped for.
    func whenBack(_ work: @escaping () -> Void) -> some View { modifier(WhenBack(work: work)) }

    /// Pulled down, the page is read again, to the end. What SwiftUI's own `refreshable` is given is called
    /// off as soon as the page is drawn anew, for which a small spinner beside a count is enough: the
    /// answer was then thrown away and the page stayed as it was. So the work goes on by itself here, and
    /// the pull waits for it.
    ///
    /// The account's options come along, for they may have been changed on the web meanwhile. A page that
    /// can only load once it has them asks for them `itself`.
    func pulledDown(itself: Bool = false, _ load: @escaping @MainActor () async -> Void) -> some View {
        modifier(PulledDown(asks: !itself, load: load))
    }
}

private struct PulledDown: ViewModifier {
    @Environment(Session.self) private var session: Session?
    var asks: Bool
    var load: @MainActor () async -> Void

    func body(content: Content) -> some View {
        content.refreshable {
            if asks { Task { await session?.refreshConfig() } }
            await Task { await load() }.value
        }
    }
}

private struct WhenBack: ViewModifier {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var phase
    var work: () -> Void

    func body(content: Content) -> some View {
        content
            // Asked every so often while the NAS is quiet. When it answers, here or on any other
            // screen, `away` turns, and that is what loads this one again. Not while nobody looks:
            // music keeps the app running in the background, and coming back to it asks at once.
            .task(id: session.away && phase != .background) {
                guard session.away, phase != .background else { return }
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(10))
                    if Task.isCancelled { return }
                    if await session.isBack() { return }
                }
            }
            .onChange(of: session.away) { was, now in
                if was, !now { work() }
            }
    }
}

/// A list on a page whose other parts (its tabs, a heading, the way to another list) stay where they
/// are meanwhile: the list, or the spinner or what went wrong in its place. The page itself asks for
/// `catchesUp`.
struct LoadedPart<Value, Content: View>: View {
    var state: Loaded<Value>
    var retry: () async -> Void
    @ViewBuilder var content: (Value) -> Content

    var body: some View {
        if let value = state.value {
            content(value)
        } else {
            LoadedView(state: state, retry: retry) { _ in EmptyView() }.padding(.top, 40)
        }
    }
}

extension View {
    /// For a page that isn't inside a `LoadedView`: loads it again when it has fallen behind.
    func catchesUp(_ load: @escaping () async -> Void) -> some View { modifier(CatchUp(isOn: true, load: load)) }
}

/// Loads what's on the screen again when it has fallen behind. The screens out of sight load anyway
/// when they're come back to.
private struct CatchUp: ViewModifier {
    @Environment(Session.self) private var session
    @State private var isSeen = false
    var isOn: Bool
    var load: () async -> Void

    func body(content: Content) -> some View {
        content
            .onAppear { isSeen = true }
            .onDisappear { isSeen = false }
            .onChange(of: session.freshness) {
                if isOn, isSeen { Task { await load() } }
            }
    }
}

/// Above the tab bar while the NAS isn't answering and the screen shows what it had: a refresh that
/// brought nothing would look like one that found nothing new. It keeps asking for the NAS, and goes
/// when that's back and the screen has caught up.
struct BehindBar: View {
    @Environment(Session.self) private var session
    private static let words = "Your OneNAS isn't answering. What you see is from before."

    var body: some View {
        if session.away, session.isBehind, session.saying == 0 {
            HStack(spacing: 10) {
                Image(systemName: "wifi.exclamationmark").foregroundStyle(Theme.warn).accessibilityHidden(true)
                Text(Self.words)
                    .font(.subheadline).foregroundStyle(Theme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14).padding(.vertical, 12)
            .footStrip()
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("behind")
            .aloud(Self.words)
            .whenBack {}
        }
    }
}

/// In a screen's place when what it shows couldn't be had: what went wrong, a way to try again and
/// the ways out, as the screen for a NAS that isn't answering lays them out. It loads by itself when
/// the NAS is back.
private struct Unloaded: View {
    @Environment(Session.self) private var session
    var words: String
    var retry: () async -> Void
    var showsFiles: Bool
    var showsWayOut: Bool
    @State private var trying = false
    /// Asked to load while it was at it already.
    @State private var wanted = false

    var body: some View {
        // In the middle of the screen when it fits; large type on a small screen scrolls
        ViewThatFits(in: .vertical) {
            page
            ScrollView { page }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onAppear { session.saying += 1 }
        .onDisappear { session.saying -= 1 }
        .aloud(what)
        .whenBack(again)
        // The NAS came back while "Try again" was still finishing without it. (With the NAS quiet
        // once more there's nothing to hurry for: `whenBack` is asking.)
        .onChange(of: trying) {
            if !trying, wanted, !session.away { again() }
        }
    }

    /// The NAS isn't there, or something else is at its address. When it's there and answered with
    /// a fault of its own, another address or signing out wouldn't help.
    private var lost: Bool { session.away || words == APIError.notOneNAS.localizedDescription }

    private var what: String {
        session.away ? "Your OneNAS at \(session.shortAddress) isn't answering." : "Couldn't load this"
    }

    private var page: some View {
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 16) {
                HStack(alignment: .top, spacing: 12) {
                    IconTile(icon: session.away ? "wifi.exclamationmark" : "exclamationmark.triangle.fill", color: Theme.warn)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(what)
                            .font(.body.weight(.medium))
                            .foregroundStyle(Theme.ink)
                        Text(session.away ? "It may be off, or this iPhone may be away from home without Tailscale. This loads by itself when it's back." : words)
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .accessibilityElement(children: .combine)
                DoorButton(title: "Try again", busy: trying, action: again)
                    .disabled(trying)
            }
            .card(padding: 20)
            VStack(spacing: 0) {
                if lost, showsFiles, !Offline.shared.items.isEmpty {
                    NavigationLink("Files on this iPhone", value: Route.offline)
                }
                if lost, showsWayOut {
                    NavigationLink("Change the address or sign out", value: Route.settings)
                }
            }
            .buttonStyle(.doorLink)
        }
        .frame(maxWidth: 420)
        .padding(16)
    }

    private func again() {
        guard !trying else { return wanted = true }
        trying = true
        wanted = false
        Task {
            await retry()
            trying = false
        }
    }
}
