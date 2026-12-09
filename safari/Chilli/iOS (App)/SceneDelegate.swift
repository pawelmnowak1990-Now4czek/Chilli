//
//  SceneDelegate.swift
//  iOS (App)
//
//  Created by Paweł Nowak on 9.12.2026.
//

import SwiftUI
import UIKit

class SceneDelegate: UIResponder, UIWindowSceneDelegate {

    var window: UIWindow?

    // The app opens straight into the settings screen (SettingsView), written in SwiftUI.
    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = UIHostingController(rootView: SettingsView())
        window.makeKeyAndVisible()
        self.window = window
    }

}
