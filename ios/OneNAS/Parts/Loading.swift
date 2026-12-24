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
            let value = try await work(client)
            // A screen may ask for its optional parts with `try?`, which turns a cancelled request
            // into "nothing there": what a cancelled load put together isn't shown over a whole one
            try Task.checkCancellation()
            into.wrappedValue = .here(value)
        } catch is CancellationError {
        } catch APIError.notSignedIn {
            ended()
        } catch {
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
            ContentUnavailableView {
                Label("Couldn't load this", systemImage: "wifi.exclamationmark")
            } description: {
                Text(words)
            } actions: {
                Button("Try again") { Task { await retry() } }
                if !Offline.shared.items.isEmpty {
                    NavigationLink("Files on this iPhone", value: Route.offline)
                }
                if showsWayOut {
                    NavigationLink("Change the address or sign out", value: Route.settings)
                }
            }
        }
    }
}
