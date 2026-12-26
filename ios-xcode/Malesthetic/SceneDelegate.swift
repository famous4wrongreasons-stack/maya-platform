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

    private var cover: UIView?
    private var backgroundAt: TimeInterval?
    private var generation = 0

    func sceneWillResignActive(_ scene: UIScene) {
        generation += 1
        guard let window = window, cover == nil else { return }
        let shield = UIView(frame: window.bounds)
        shield.backgroundColor = window.backgroundColor ?? .systemBackground
        shield.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        window.addSubview(shield)
        cover = shield
    }

    func sceneDidEnterBackground(_ scene: UIScene) {
        backgroundAt = ProcessInfo.processInfo.systemUptime
    }

    func sceneDidBecomeActive(_ scene: UIScene) {
        let current = generation
        let elapsed = backgroundAt.map { Int((ProcessInfo.processInfo.systemUptime - $0) * 1000) } ?? 0
        backgroundAt = nil
        if let vc = window?.rootViewController as? ViewController, cover != nil {
            let removeCover = { [weak self] in
                guard let self = self, self.generation == current else { return }
                self.cover?.removeFromSuperview()
                self.cover = nil
            }
            vc.returned(after: elapsed) {
                removeCover()
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) {
                removeCover()
            }
        } else if cover != nil {
            cover?.removeFromSuperview()
            cover = nil
        }
        HapticsManager.shared.prepareAll()
    }
}
