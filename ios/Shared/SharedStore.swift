import Foundation

/// What the app leaves for its extensions: which NAS, and the key for sending files to it.
/// The address is in the app group's settings; the key is in the Keychain under the app group.
struct SharedStore: Sendable {
    static let group: String? = {
        let g = Bundle.main.object(forInfoDictionaryKey: "OneNASAppGroup") as? String
        return g?.isEmpty == false ? g : nil
    }()

    private var defaults: UserDefaults { Self.group.flatMap(UserDefaults.init(suiteName:)) ?? .standard }
    private var keychain: Keychain { Keychain(group: Self.group) }

    /// The key this device sends with, and where its files land.
    struct Sending: Sendable, Equatable {
        var address: URL
        var key: String
        var keyID: Int
        var folder: String
    }

    var sending: Sending? {
        get {
            let d = defaults
            guard let text = d.string(forKey: "send.address"), let url = URL(string: text),
                  let key = keychain.get("send.key"), let folder = d.string(forKey: "send.folder") else { return nil }
            return Sending(address: url, key: key, keyID: d.integer(forKey: "send.id"), folder: folder)
        }
        nonmutating set {
            let d = defaults
            keychain.set(newValue?.key, for: "send.key")
            if let v = newValue {
                d.set(v.address.absoluteString, forKey: "send.address")
                d.set(v.keyID, forKey: "send.id")
                d.set(v.folder, forKey: "send.folder")
            } else {
                for k in ["send.address", "send.id", "send.folder"] { d.removeObject(forKey: k) }
            }
        }
    }
}
