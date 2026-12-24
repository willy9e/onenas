import Foundation

/// What the app leaves for its extensions: which NAS, and the key for sending files to it.
/// The address is in the app group's settings; the key is in the Keychain under the app group.
struct SharedStore: Sendable {
    static let group: String? = {
        let g = Bundle.main.object(forInfoDictionaryKey: "OneNASAppGroup") as? String
        return g?.isEmpty == false ? g : nil
    }()

    /// Settings both the app and its extensions can read.
    static var settings: UserDefaults { group.flatMap(UserDefaults.init(suiteName:)) ?? .standard }
    /// Whether this runs in another app's sheet or in Files, and not as the app itself.
    static let isExtension = Bundle.main.bundleURL.pathExtension == "appex"

    private var defaults: UserDefaults { Self.settings }
    private var keychain: Keychain { Keychain(group: Self.group) }

    /// The app's sign-in, for the Files extension: it does everything the app can.
    struct Account: Sendable, Equatable {
        var address: URL
        var token: String
        /// Whether the account may add, rename, move and trash (`Me.canEdit`). What it may not isn't
        /// offered in Files.
        var canEdit = true
    }

    var account: Account? {
        get {
            guard let text = defaults.string(forKey: "account.address"), let url = URL(string: text),
                  let token = keychain.get("account.token") else { return nil }
            return Account(address: url, token: token, canEdit: defaults.object(forKey: "account.canEdit") as? Bool ?? true)
        }
        nonmutating set {
            keychain.set(newValue?.token, for: "account.token")
            defaults.set(newValue?.address.absoluteString, forKey: "account.address")
            defaults.set(newValue?.canEdit, forKey: "account.canEdit")
        }
    }

    /// A folder both the app and its extensions can write in.
    static var container: URL {
        group.flatMap { FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: $0) }
            ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
    }

    /// The key this device sends with, and where its files land.
    struct Sending: Sendable, Equatable {
        var address: URL
        var key: String
        var keyID: Int
        var folder: String
        /// The account the key was made for (`Session.account`): the NAS files what's sent with it
        /// as that account's. Nil for a key from before this was noted.
        var whose: String?
    }

    var sending: Sending? {
        get {
            let d = defaults
            guard let text = d.string(forKey: "send.address"), let url = URL(string: text),
                  let key = keychain.get("send.key"), let folder = d.string(forKey: "send.folder") else { return nil }
            return Sending(address: url, key: key, keyID: d.integer(forKey: "send.id"), folder: folder, whose: d.string(forKey: "send.whose"))
        }
        nonmutating set {
            let d = defaults
            keychain.set(newValue?.key, for: "send.key")
            if let v = newValue {
                d.set(v.address.absoluteString, forKey: "send.address")
                d.set(v.keyID, forKey: "send.id")
                d.set(v.folder, forKey: "send.folder")
                d.set(v.whose, forKey: "send.whose")
            } else {
                for k in ["send.address", "send.id", "send.folder", "send.whose"] { d.removeObject(forKey: k) }
            }
        }
    }
}
