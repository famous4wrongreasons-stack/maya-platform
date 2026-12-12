import UIKit
import WebKit

private final class WeakScriptHandler: NSObject, WKScriptMessageHandler {
    weak var delegate: WKScriptMessageHandler?
    init(_ delegate: WKScriptMessageHandler) {
        self.delegate = delegate
    }
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        delegate?.userContentController(userContentController, didReceive: message)
    }
}

final class ViewController: UIViewController, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
    private let brandPaper = UIColor(red: 0.8235, green: 0.8235, blue: 0.8235, alpha: 1.0) // #D2D2D2
    private let homeURL = URL(string: "https://malesthetic.pro/app/")!
    private var webView: WKWebView!
    private var offlineOverlay: UIView?

    private let inAppAllowedHosts: Set<String> = [
        "malesthetic.pro",
        "www.malesthetic.pro",
        "oauth.yandex.ru",
        "passport.yandex.ru",
        "id.yandex.ru",
        "autofill.yandex.ru",
        "yandex.ru",
        "oauth.telegram.org",
        "yoomoney.ru",
        "yookassa.ru",
    ]

    override var preferredStatusBarStyle: UIStatusBarStyle {
        return .darkContent
    }

    override var supportedInterfaceOrientations: UIInterfaceOrientationMask {
        return .portrait
    }

    override var shouldAutorotate: Bool {
        return false
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = brandPaper
        setupWebView()
        loadApp()
    }

    private func setupWebView() {
        let contentController = WKUserContentController()
        contentController.add(WeakScriptHandler(self), name: "haptic")

        // Включаем standalone-режим и автоматический тактильный отклик на все интерактивные элементы и скролл-ленты
        let bridgeJS = """
        (function() {
          try {
            Object.defineProperty(window.navigator, 'standalone', {
              get: function() { return true; },
              configurable: true
            });
          } catch (e) {}
          window.__MALESTHETIC_NATIVE_IOS = true;

          function postHaptic(kind) {
            try {
              if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.haptic) {
                window.webkit.messageHandlers.haptic.postMessage(kind || 'light');
              }
            } catch (e) {}
          }
          window.__nativeHaptic = postHaptic;

          // Мгновенный тактильный отклик по pointerdown на кнопки, вкладки, слоты и чипы
          document.addEventListener('pointerdown', function(ev) {
            var t = ev.target;
            if (!t || !t.closest) return;
            var el = t.closest('button, a, [data-act], .nav-tab, .slot-btn, .date-chip, .chip');
            if (!el || el.disabled) return;
            if (el.classList.contains('nav-tab')) {
              postHaptic('selection');
            } else if (el.classList.contains('hero-cta-pill') || el.classList.contains('slot-btn') || el.getAttribute('data-act') === 'commit-slot') {
              postHaptic('medium');
            } else if (el.classList.contains('auth-cut-pill') || el.classList.contains('cuts-tile-frame') || el.classList.contains('date-chip')) {
              postHaptic('selection');
            } else {
              postHaptic('light');
            }
          }, { passive: true, capture: true });

          // Лёгкие тактильные засечки (как барабан iOS) при горизонтальной прокрутке дат и сетки YClients
          var lastTickMap = new WeakMap();
          document.addEventListener('scroll', function(ev) {
            var sc = ev.target;
            if (!sc || !sc.classList) return;
            if (!sc.classList.contains('date-strip') && !sc.classList.contains('yc-grid-scroll') && !sc.classList.contains('chip-row')) return;
            var x = sc.scrollLeft || 0;
            var prev = lastTickMap.has(sc) ? lastTickMap.get(sc) : x;
            if (Math.abs(x - prev) >= 54) {
              lastTickMap.set(sc, x);
              postHaptic('soft');
            }
          }, { passive: true, capture: true });
        })();
        """
        let script = WKUserScript(source: bridgeJS, injectionTime: .atDocumentStart, forMainFrameOnly: false)
        contentController.addUserScript(script)

        let config = WKWebViewConfiguration()
        config.userContentController = contentController
        config.websiteDataStore = .default()
        config.allowsInlineMediaPlayback = true
        config.defaultWebpagePreferences.allowsContentJavaScript = true

        let wv = WKWebView(frame: view.bounds, configuration: config)
        wv.translatesAutoresizingMaskIntoConstraints = false
        wv.isOpaque = false
        wv.backgroundColor = brandPaper
        wv.scrollView.backgroundColor = brandPaper
        wv.scrollView.contentInsetAdjustmentBehavior = .never
        wv.scrollView.bounces = false
        wv.allowsBackForwardNavigationGestures = true
        wv.navigationDelegate = self
        wv.uiDelegate = self
        wv.customUserAgent = (wv.value(forKey: "userAgent") as? String ?? "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)") + " MalestheticIOS/2.0 Safari/604.1"

        view.addSubview(wv)
        NSLayoutConstraint.activate([
            wv.topAnchor.constraint(equalTo: view.topAnchor),
            wv.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            wv.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            wv.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        self.webView = wv
    }

    private func loadApp() {
        hideOfflineOverlay()
        let req = URLRequest(url: homeURL, cachePolicy: .useProtocolCachePolicy, timeoutInterval: 25)
        webView.load(req)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "haptic" else { return }
        if let kind = message.body as? String {
            HapticsManager.shared.trigger(kind)
        } else {
            HapticsManager.shared.trigger("light")
        }
    }

    private func isAllowedInAppHost(_ hostRaw: String?) -> Bool {
        guard let h = hostRaw?.lowercased() else { return false }
        if inAppAllowedHosts.contains(h) { return true }
        for allowed in inAppAllowedHosts {
            if h.hasSuffix("." + allowed) { return true }
        }
        return false
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        let scheme = (url.scheme ?? "").lowercased()

        // Системные звонки, мессенджеры и карты открываем в нативных приложениях iOS
        if !["http", "https", "about", "blob", "data", "javascript", "file"].contains(scheme), !scheme.isEmpty {
            // Любые внешние схемы (tel:, tg:, whatsapp:, СБП bank100000000111://, sberpay://, tinkoffbank:// и др.)
            HapticsManager.shared.trigger("medium")
            UIApplication.shared.open(url, options: [:], completionHandler: nil)
            decisionHandler(.cancel)
            return
        }

        if scheme == "http" || scheme == "https" {
            let host = (url.host ?? "").lowercased()
            let path = url.path.lowercased()
            let isMaps = host.contains("2gis.") || (host.contains("yandex.") && path.hasPrefix("/maps"))
            let isMessengerLink = host == "t.me" || host == "wa.me" || host.hasSuffix(".t.me")

            if isMaps || isMessengerLink || (!isAllowedInAppHost(host) && navigationAction.navigationType == .linkActivated) {
                HapticsManager.shared.trigger("light")
                UIApplication.shared.open(url, options: [:], completionHandler: nil)
                decisionHandler(.cancel)
                return
            }
        }

        decisionHandler(.allow)
    }

    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if navigationAction.targetFrame == nil, let url = navigationAction.request.url {
            if isAllowedInAppHost(url.host) {
                webView.load(URLRequest(url: url))
            } else {
                UIApplication.shared.open(url, options: [:], completionHandler: nil)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        hideOfflineOverlay()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsErr = error as NSError
        if nsErr.code == NSURLErrorCancelled { return }
        if webView.url == nil || webView.url?.host == "malesthetic.pro" {
            showOfflineOverlay()
        }
    }

    private func showOfflineOverlay() {
        guard offlineOverlay == nil else { return }
        HapticsManager.shared.trigger("warning")

        let wrap = UIView(frame: view.bounds)
        wrap.translatesAutoresizingMaskIntoConstraints = false
        wrap.backgroundColor = brandPaper

        let card = UIView()
        card.translatesAutoresizingMaskIntoConstraints = false
        card.backgroundColor = UIColor(red: 0.776, green: 0.776, blue: 0.776, alpha: 1.0)
        card.layer.cornerRadius = 24

        let title = UILabel()
        title.translatesAutoresizingMaskIntoConstraints = false
        title.text = "Нет подключения к сети"
        title.font = UIFont.systemFont(ofSize: 21, weight: .semibold)
        title.textColor = UIColor(red: 0.10, green: 0.10, blue: 0.10, alpha: 1.0)
        title.textAlignment = .center

        let sub = UILabel()
        sub.translatesAutoresizingMaskIntoConstraints = false
        sub.text = "Проверьте интернет и нажмите «Повторить»."
        sub.font = UIFont.systemFont(ofSize: 14, weight: .regular)
        sub.textColor = UIColor(red: 0.22, green: 0.22, blue: 0.22, alpha: 1.0)
        sub.numberOfLines = 0
        sub.textAlignment = .center

        let btn = UIButton(type: .system)
        btn.translatesAutoresizingMaskIntoConstraints = false
        btn.setTitle("ПОВТОРИТЬ", for: .normal)
        btn.titleLabel?.font = UIFont.systemFont(ofSize: 13, weight: .bold)
        btn.backgroundColor = UIColor(red: 0.875, green: 1.0, blue: 0.0, alpha: 1.0) // #DFFF00
        btn.setTitleColor(UIColor(red: 0.08, green: 0.08, blue: 0.08, alpha: 1.0), for: .normal)
        btn.layer.cornerRadius = 25
        btn.addTarget(self, action: #selector(retryTapped), for: .touchUpInside)

        card.addSubview(title)
        card.addSubview(sub)
        card.addSubview(btn)
        wrap.addSubview(card)
        view.addSubview(wrap)

        NSLayoutConstraint.activate([
            wrap.topAnchor.constraint(equalTo: view.topAnchor),
            wrap.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            wrap.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            wrap.trailingAnchor.constraint(equalTo: view.trailingAnchor),

            card.centerYAnchor.constraint(equalTo: wrap.centerYAnchor),
            card.leadingAnchor.constraint(equalTo: wrap.leadingAnchor, constant: 20),
            card.trailingAnchor.constraint(equalTo: wrap.trailingAnchor, constant: -20),

            title.topAnchor.constraint(equalTo: card.topAnchor, constant: 24),
            title.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 18),
            title.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -18),

            sub.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 8),
            sub.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 18),
            sub.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -18),

            btn.topAnchor.constraint(equalTo: sub.bottomAnchor, constant: 18),
            btn.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 18),
            btn.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -18),
            btn.heightAnchor.constraint(equalToConstant: 50),
            btn.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -22),
        ])
        self.offlineOverlay = wrap
    }

    private func hideOfflineOverlay() {
        offlineOverlay?.removeFromSuperview()
        offlineOverlay = nil
    }

    @objc private func retryTapped() {
        HapticsManager.shared.trigger("medium")
        loadApp()
    }
}
