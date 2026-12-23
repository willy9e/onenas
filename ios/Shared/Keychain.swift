import Foundation
import Security

/// Small secrets (the session's token, the device key), kept in the Keychain.
/// Once the extensions exist, `group` is the Keychain group they share with the app.
struct Keychain: Sendable {
    var service = "app.onenas"
    var group: String?

    func set(_ value: String?, for key: String) {
        var q = query(key)
        SecItemDelete(q as CFDictionary)
        guard let value else { return }
        q[kSecValueData as String] = Data(value.utf8)
        // Readable after the first unlock, so a background upload can still sign its requests
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        let status = SecItemAdd(q as CFDictionary, nil)
        #if DEBUG
        if status != errSecSuccess { print("Keychain: couldn't save \(key) (\(status))") }
        #endif
    }

    func get(_ key: String) -> String? {
        var q = query(key)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private func query(_ key: String) -> [String: Any] {
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service, kSecAttrAccount as String: key]
        if let group { q[kSecAttrAccessGroup as String] = group }
        return q
    }
}
