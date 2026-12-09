// Server address and capture token, shared by the Chilli app and its share extension.
//
// Both live in the App Group "group.pawelnowak.chilli", so the owner types them once, in the app:
// - the address in the group's UserDefaults (a small key-value store, like one settings row),
// - the token in the keychain, the system's encrypted store for secrets, under the same group.
// The token is never written to logs.

import Foundation
import Security

enum ChilliSettings {
    static let appGroup = "group.pawelnowak.chilli"
    private static let serverKey = "server"
    private static let tokenAccount = "capture-token"

    private static var defaults: UserDefaults {
        UserDefaults(suiteName: appGroup) ?? .standard
    }

    /// Server address without a trailing slash, e.g. "https://chilli.example.com". Empty when not set.
    static var server: String {
        get { defaults.string(forKey: serverKey) ?? "" }
        set { defaults.set(normalized(newValue), forKey: serverKey) }
    }

    static var token: String {
        get { readToken() ?? "" }
        set { writeToken(newValue.trimmingCharacters(in: .whitespacesAndNewlines)) }
    }

    static var isConfigured: Bool { !server.isEmpty && !token.isEmpty }

    /// "chilli.example.com/" -> "https://chilli.example.com". http:// is kept as typed (local servers).
    static func normalized(_ address: String) -> String {
        var value = address.trimmingCharacters(in: .whitespacesAndNewlines)
        while value.hasSuffix("/") { value.removeLast() }
        if !value.isEmpty && !value.contains("://") { value = "https://" + value }
        return value
    }

    // --- keychain ---------------------------------------------------------------------------
    // A keychain query is a dictionary of conditions, a bit like a WHERE clause:
    // class = generic password, service = Chilli, account = capture-token, group = our App Group.

    private static func baseQuery() -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "Chilli",
            kSecAttrAccount as String: tokenAccount,
            kSecAttrAccessGroup as String: appGroup,
        ]
    }

    private static func readToken() -> String? {
        var query = baseQuery()
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private static func writeToken(_ token: String) {
        // Delete and insert, instead of an upsert: the keychain has no single call for both.
        SecItemDelete(baseQuery() as CFDictionary)
        guard !token.isEmpty else { return }
        var item = baseQuery()
        item[kSecValueData as String] = Data(token.utf8)
        // Readable after the first unlock since restart, also when the phone is locked again later
        // (a share from the lock screen widget, or a slow upload).
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(item as CFDictionary, nil)
    }
}
