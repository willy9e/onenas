import FileProvider

/// The NAS as a place in the Files app. The work is done by the Files extension; this only says
/// that the place exists, and when to look again.
enum FilesApp {
    private static let id = NSFileProviderDomainIdentifier("onenas")

    static func show(name: String) {
        let domain = NSFileProviderDomain(identifier: id, displayName: name)
        NSFileProviderManager.add(domain) { _ in }
    }

    static func hide() {
        NSFileProviderManager.removeAllDomains { _ in }
    }

    /// Asks Files to check the folders it has shown for changes.
    static func refresh() {
        NSFileProviderManager.getDomainsWithCompletionHandler { domains, _ in
            for d in domains {
                NSFileProviderManager(for: d)?.signalEnumerator(for: .workingSet) { _ in }
            }
        }
    }
}
