import UIKit

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(
        _ scene: UIScene,
        willConnectTo session: UISceneSession,
        options connectionOptions: UIScene.ConnectionOptions
    ) {
        guard let windowScene = (scene as? UIWindowScene) else { return }
        let win = UIWindow(windowScene: windowScene)
        win.backgroundColor = UIColor(red: 0.8235, green: 0.8235, blue: 0.8235, alpha: 1.0)
        win.rootViewController = ViewController()
        self.window = win
        win.makeKeyAndVisible()
    }

    func sceneDidBecomeActive(_ scene: UIScene) {
        HapticsManager.shared.prepareAll()
    }
}
