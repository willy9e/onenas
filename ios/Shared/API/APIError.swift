import Foundation

/// Why a request to OneNAS didn't work, with words fit to show.
enum APIError: Error, Equatable, LocalizedError {
    /// 401: the session ended, or there never was one.
    case notSignedIn
    /// 401 from sign-in: the password or name is wrong.
    case wrongPassword(String)
    /// 401 from sign-in: the password is right, and the two-step code is missing or wrong.
    case needsCode(String)
    /// 429: too many wrong passwords from this address.
    case lockedOut(String)
    /// 403: this account may not.
    case notAllowed(String)
    case notFound(String)
    /// Any other reply that isn't a yes.
    case server(status: Int, message: String)
    /// Nothing answered at that address, or the connection dropped.
    case unreachable(String)
    /// Something answered, and it isn't OneNAS (or its reply couldn't be read).
    case notOneNAS

    var errorDescription: String? {
        switch self {
        case .notSignedIn: "Please sign in again."
        case .wrongPassword(let m), .needsCode(let m), .lockedOut(let m), .notAllowed(let m), .notFound(let m): m
        case .server(_, let m): m
        case .unreachable(let m): m
        case .notOneNAS: "That address answered, but it isn't OneNAS."
        }
    }
}
