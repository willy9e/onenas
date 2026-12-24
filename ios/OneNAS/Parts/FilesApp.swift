import FileProvider

/// The NAS as a place in the Files app. The work is done by the Files extension; this only says
/// that the place exists, whose it is, and when to look again.
@MainActor
enum FilesApp {
    private nonisolated static let domain = NSFileProviderDomainIdentifier("onenas")
    private nonisolated static let whoKey = "files.who"
    /// One thing after another: a place that goes and the next one that comes must not cross.
    private static var last: Task<Void, Never>?

    private static func then(_ step: @escaping @Sendable () async -> Void) {
        let before = last
        last = Task {
            await before?.value
            await step()
        }
    }

    /// Puts it there under the NAS's name, for whoever is signed in now (`who`) and with their sign-in.
    static func show(name: String, for who: String, with account: SharedStore.Account) {
        then {
            let defaults = UserDefaults.standard
            // Somebody else's: what they left there to be sent isn't to go with this sign-in. If that's the
            // same as before it's nobody else, but an account the owner has given another name
            if let was = defaults.string(forKey: whoKey), was != who, SharedStore().account?.token != account.token {
                guard await clear() else { return }
            }
            defaults.set(who, forKey: whoKey)
            SharedStore().account = account
            let place = NSFileProviderDomain(identifier: domain, displayName: name)
            try? await NSFileProviderManager.add(place)
            look(at: place)
        }
    }

    /// The session is over. The place stays, and says that nobody is signed in: files can be waiting in
    /// it to be sent, and iOS keeps those nowhere else.
    static func lock() {
        SharedStore().account = nil
        then { SharedStore().account = nil }        // after a `show` that's still on its way, too
    }

    /// Takes the place away, with what waits in it.
    static func hide() {
        then { _ = await clear() }
    }

    private nonisolated static func clear() async -> Bool {
        guard (try? await NSFileProviderManager.removeAllDomains()) != nil else { return false }
        FilesMemory.forget()
        UserDefaults.standard.removeObject(forKey: whoKey)
        return true
    }

    /// What to say before somebody signs out, which takes the place away: that something added there may
    /// not have been sent yet. Nil when all of it has.
    static func unsent() async -> String? {
        guard let place = try? await NSFileProviderManager.domains().first, let manager = NSFileProviderManager(for: place) else { return nil }
        // iOS answers once all of it has gone, however long that takes: when it isn't at once, something waits
        let (answers, answer) = AsyncStream.makeStream(of: Bool.self)
        manager.waitForChanges(below: .rootContainer) { @Sendable error in
            let why = (error as? NSFileProviderError)?.code
            answer.yield(why == .cannotSynchronize || why == .serverUnreachable || why == .notAuthenticated)
        }
        Task {
            try? await Task.sleep(for: .seconds(3))
            answer.yield(true)
        }
        for await waits in answers {
            return waits ? "Something you added in the Files app may still be waiting to be sent. Signing out deletes it." : nil
        }
        return nil
    }

    /// Asks Files to check the folders it has shown for changes, and to go on with what had to wait.
    nonisolated static func refresh() {
        NSFileProviderManager.getDomainsWithCompletionHandler { places, _ in places.forEach(look) }
    }

    private nonisolated static func look(at place: NSFileProviderDomain) {
        let manager = NSFileProviderManager(for: place)
        // iOS waits longer each time before it tries again. Now somebody is signed in, or the NAS may be back
        for trouble in [NSFileProviderError.notAuthenticated, .serverUnreachable] {
            manager?.signalErrorResolved(NSFileProviderError(trouble)) { _ in }
        }
        manager?.signalEnumerator(for: .workingSet) { _ in }
    }
}
