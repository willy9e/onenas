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

extension Session {
    /// Runs a request for a screen. A session that ended sends the app back to sign-in; a cancelled
    /// request (the screen went away, or was pulled to refresh again) changes nothing.
    func load<T>(_ into: Binding<Loaded<T>>, _ work: (OneNASClient) async throws -> T) async {
        guard let client else { return }
        do {
            // After the NAS went quiet a screen doesn't sit out a whole request to learn that it
            // still is: it asks first, for a few seconds
            if !(await isBack()) {
                try Task.checkCancellation()
                throw APIError.unreachable("Your OneNAS isn't answering.")
            }
            let value = try await work(client)
            // A screen may ask for its optional parts with `try?`, which turns a cancelled request
            // into "nothing there": what a cancelled load put together isn't shown over a whole one
            try Task.checkCancellation()
            into.wrappedValue = .here(value)
        } catch is CancellationError {
        } catch APIError.notSignedIn {
            ended()
        } catch {
            if case APIError.unreachable = error { wentQuiet() }
            if into.wrappedValue.value == nil { into.wrappedValue = .failed(error.localizedDescription) }
        }
    }

    /// Runs a change (rename, trash…). Returns what went wrong, in words, or nil.
    func attempt(_ work: (OneNASClient) async throws -> Void) async -> String? {
        guard let client else { return nil }
        do {
            try await work(client)
            return nil
        } catch APIError.notSignedIn {
            ended()
            return nil
        } catch is CancellationError {
            return nil
        } catch {
            if case APIError.unreachable = error { wentQuiet() }
            return error.localizedDescription
        }
    }
}

/// What a screen shows instead of its content while that's loading or couldn't be had.
struct LoadedView<Value, Content: View>: View {
    var state: Loaded<Value>
    var retry: () async -> Void
    /// Off on screens that are themselves under Settings.
    var showsWayOut = true
    /// In a cover of its own (a reader), with a Done and no pages to go to: only "Try again".
    var onItsOwn = false
    @ViewBuilder var content: (Value) -> Content

    var body: some View {
        states.background(Theme.bg.ignoresSafeArea())
    }

    @ViewBuilder private var states: some View {
        switch state {
        case .waiting:
            ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
        case .here(let value):
            content(value)
        case .failed(let words):
            Unloaded(words: words, retry: retry, showsFiles: !onItsOwn, showsWayOut: showsWayOut && !onItsOwn)
        }
    }
}

/// In a screen's place when what it shows couldn't be had: what went wrong, a way to try again and
/// the ways out, as the screen for a NAS that isn't answering lays them out. While the NAS is quiet
/// it asks now and then whether it's back, and loads by itself when it is.
private struct Unloaded: View {
    @Environment(Session.self) private var session
    var words: String
    var retry: () async -> Void
    var showsFiles: Bool
    var showsWayOut: Bool
    @State private var trying = false

    var body: some View {
        // In the middle of the screen when it fits; large type on a small screen scrolls
        ViewThatFits(in: .vertical) {
            page
            ScrollView { page }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        // Asked every so often while the NAS is quiet. When it answers, here or on any other
        // screen, `away` turns, and that is what loads this one again.
        .task(id: session.away) {
            guard session.away else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(10))
                if Task.isCancelled { return }
                if await session.isBack() { return }
            }
        }
        .onChange(of: session.away) { was, now in
            if was, !now { again() }
        }
    }

    private var page: some View {
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 16) {
                HStack(alignment: .top, spacing: 12) {
                    IconTile(icon: session.away ? "wifi.exclamationmark" : "exclamationmark.triangle.fill", color: Theme.warn)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(session.away ? "Your OneNAS at \(session.shortAddress) isn't answering." : "Couldn't load this")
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
                if showsFiles, !Offline.shared.items.isEmpty {
                    NavigationLink("Files on this iPhone", value: Route.offline)
                }
                if showsWayOut {
                    NavigationLink("Change the address or sign out", value: Route.settings)
                }
            }
            .buttonStyle(.doorLink)
        }
        .frame(maxWidth: 420)
        .padding(16)
    }

    private func again() {
        guard !trying else { return }
        trying = true
        Task {
            await retry()
            trying = false
        }
    }
}
