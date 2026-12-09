//
//  SafariWebExtensionHandler.swift
//  Shared (Extension)
//
//  Created by Paweł Nowak on 9.12.2026.
//

// Answers browser.runtime.sendNativeMessage from the extension's background.js.
//
// One message: {"type": "settings"}. On iPhone and iPad the answer is the server address and token
// the owner typed in the Chilli app (ChilliSettings, shared through the App Group), so they are
// entered once for the app, the Share sheet and Safari. On the Mac the app has no settings screen:
// the answer is empty and the extension keeps the address and token from its own options page.
// The token is never logged.

import SafariServices

class SafariWebExtensionHandler: NSObject, NSExtensionRequestHandling {

    func beginRequest(with context: NSExtensionContext) {
        let request = context.inputItems.first as? NSExtensionItem
        let message = request?.userInfo?[SFExtensionMessageKey] as? [String: Any]

        var answer: [String: String] = [:]
        if message?["type"] as? String == "settings" {
#if os(iOS)
            if ChilliSettings.isConfigured {
                answer = ["server": ChilliSettings.server, "token": ChilliSettings.token]
            }
#endif
        }

        let response = NSExtensionItem()
        response.userInfo = [SFExtensionMessageKey: answer]
        context.completeRequest(returningItems: [response], completionHandler: nil)
    }

}
