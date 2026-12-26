import UIKit
import WebKit
import LocalAuthentication
import Security
import CryptoKit
import AuthenticationServices
import SafariServices
import UserNotifications

private final class WeakScriptHandler: NSObject, WKScriptMessageHandler {
    weak var delegate: WKScriptMessageHandler?
    init(_ delegate: WKScriptMessageHandler) {
        self.delegate = delegate
    }
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        delegate?.userContentController(userContentController, didReceive: message)
    }
}

final class ViewController: UIViewController, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate, ASAuthorizationControllerDelegate, ASAuthorizationControllerPresentationContextProviding {
    private let brandPaperLight = UIColor(red: 0.8235, green: 0.8235, blue: 0.8235, alpha: 1.0) // #D2D2D2
    private let brandPaperDark = UIColor(red: 0.1412, green: 0.1412, blue: 0.1412, alpha: 1.0)  // #242424
    private var statusBarDarkContent = true
    private var brandPaper: UIColor {
        return traitCollection.userInterfaceStyle == .dark ? brandPaperDark : brandPaperLight
    }
    private let homeURL = URL(string: "https://malesthetic.pro/app/")!
    private var webView: WKWebView!
    private var webViewBottomConstraint: NSLayoutConstraint?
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
        return statusBarDarkContent ? .darkContent : .lightContent
    }

    override func traitCollectionDidChange(_ previousTraitCollection: UITraitCollection?) {
        super.traitCollectionDidChange(previousTraitCollection)
        if traitCollection.hasDifferentColorAppearance(comparedTo: previousTraitCollection) {
            let p = brandPaper
            view.backgroundColor = p
            webView?.backgroundColor = p
            webView?.scrollView.backgroundColor = p
            statusBarDarkContent = (traitCollection.userInterfaceStyle != .dark)
            setNeedsStatusBarAppearanceUpdate()
        }
    }

    override var supportedInterfaceOrientations: UIInterfaceOrientationMask {
        return .portrait
    }

    override var shouldAutorotate: Bool {
        return false
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        statusBarDarkContent = (traitCollection.userInterfaceStyle != .dark)
        view.backgroundColor = brandPaper
        setupWebView()
        setupKeyboardObservers()
        setupNotificationObservers()
        loadApp()
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
    }

    private func setupNotificationObservers() {
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleAPNsTokenUpdated(_:)),
            name: .meAPNsTokenUpdated,
            object: nil
        )
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleAPNsNotificationTapped(_:)),
            name: .meAPNsNotificationTapped,
            object: nil
        )
    }

    @objc private func handleAPNsTokenUpdated(_ notification: Notification) {
        guard let token = notification.object as? String, !token.isEmpty else { return }
        let safeToken = token.replacingOccurrences(of: "'", with: "")
        DispatchQueue.main.async { [weak self] in
            self?.webView?.evaluateJavaScript(
                "window.__meNativeAPNsToken='\(safeToken)';window.dispatchEvent(new CustomEvent('me-apns-token',{detail:'\(safeToken)'}));",
                completionHandler: nil
            )
        }
    }

    @objc private func handleAPNsNotificationTapped(_ notification: Notification) {
        guard let info = notification.object as? [AnyHashable: Any] else { return }
        let rawUrl = (info["url"] as? String) ?? ""
        let targetURL: URL?
        if rawUrl.hasPrefix("https://malesthetic.pro/") {
            targetURL = URL(string: rawUrl)
        } else if rawUrl.hasPrefix("/app/") {
            targetURL = URL(string: "https://malesthetic.pro" + rawUrl)
        } else if let tab = info["tab"] as? String, !tab.isEmpty {
            var comps = URLComponents(string: "https://malesthetic.pro/app/")
            var items = [URLQueryItem(name: "tab", value: tab)]
            if let date = info["date"] as? String, !date.isEmpty {
                items.append(URLQueryItem(name: "date", value: date))
            }
            comps?.queryItems = items
            targetURL = comps?.url
        } else {
            targetURL = nil
        }
        if let url = targetURL {
            DispatchQueue.main.async { [weak self] in
                self?.webView?.load(URLRequest(url: url))
            }
        }
    }

    private func setupKeyboardObservers() {
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleKeyboardNotification(_:)),
            name: UIResponder.keyboardWillChangeFrameNotification,
            object: nil
        )
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleKeyboardNotification(_:)),
            name: UIResponder.keyboardWillHideNotification,
            object: nil
        )
    }

    @objc private func handleKeyboardNotification(_ notification: Notification) {
        let isHide = notification.name == UIResponder.keyboardWillHideNotification
        var kbHeight: CGFloat = 0
        if !isHide, let frameVal = notification.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue {
            let localFrame = view.convert(frameVal.cgRectValue, from: nil)
            let overlap = max(0, view.bounds.maxY - localFrame.minY)
            kbHeight = overlap > 20 ? overlap : 0
        }
        let duration = (notification.userInfo?[UIResponder.keyboardAnimationDurationUserInfoKey] as? Double) ?? 0.25
        let curveRaw = (notification.userInfo?[UIResponder.keyboardAnimationCurveUserInfoKey] as? UInt) ?? 7
        let options = UIView.AnimationOptions(rawValue: curveRaw << 16).union(.beginFromCurrentState)

        webViewBottomConstraint?.constant = -kbHeight
        UIView.animate(withDuration: duration, delay: 0, options: options, animations: {
            self.view.layoutIfNeeded()
        }, completion: nil)

        let px = Int(kbHeight.rounded())
        webView?.evaluateJavaScript(
            "window.__meNativeKeyboardHeight=\(px);window.dispatchEvent(new Event('resize'));",
            completionHandler: nil
        )
    }

    private func setupWebView() {
        let contentController = WKUserContentController()
        contentController.add(WeakScriptHandler(self), name: "haptic")
        contentController.add(WeakScriptHandler(self), name: "malestheticUnlock")
        contentController.add(WeakScriptHandler(self), name: "appearance")
        contentController.add(WeakScriptHandler(self), name: "accountDelete")
        contentController.add(WeakScriptHandler(self), name: "nativePush")
        contentController.add(WeakScriptHandler(self), name: "appleSignIn")
        contentController.add(WeakScriptHandler(self), name: "nativeShare")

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
          window.__meRequestNativePush = function() {
            try {
              if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.nativePush) {
                window.webkit.messageHandlers.nativePush.postMessage('register');
              }
            } catch (e) {}
          };
          window.__meRequestAppleSignIn = function() {
            try {
              if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.appleSignIn) {
                window.webkit.messageHandlers.appleSignIn.postMessage('start');
              }
            } catch (e) {}
          };
          window.__meNativeShare = function(payload) {
            try {
              if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.nativeShare) {
                window.webkit.messageHandlers.nativeShare.postMessage(payload || {});
              }
            } catch (e) {}
          };

          // App Store compliance (2.3.10 + 5.1.1(v)) strictly inside native iOS container
          function applyIOSComplianceDOM() {
            try {
              // 1. Hide Android/APK/Google Play download links or prompts on iOS (Guideline 2.3.10)
              var apkNodes = document.querySelectorAll('a[href*="download-apk"], a[href*=".apk"], #apk-update-notes, [data-act="apk-update"], [data-act="dismiss-apk"]');
              apkNodes.forEach(function(el) {
                var box = el.closest('.apk-update-card, .banner, .modal-backdrop') || el;
                if (box && box.style) box.style.display = 'none';
              });

              // 2. Inject native Account Deletion entry right below Logout button (Guideline 5.1.1(v))
              var logoutBtns = document.querySelectorAll('[data-act="ask-logout"]');
              logoutBtns.forEach(function(btn) {
                if (!btn || !btn.parentNode) return;
                if (btn.parentNode.querySelector('.me-ios-delete-account-btn')) return;
                var del = document.createElement('button');
                del.type = 'button';
                del.className = 'btn btn-outline btn-full me-ios-delete-account-btn';
                del.style.marginTop = '8px';
                del.style.color = '#ff453a';
                del.style.borderColor = 'rgba(255, 69, 58, 0.35)';
                del.textContent = 'Удалить аккаунт';
                del.addEventListener('click', function(ev) {
                  ev.preventDefault();
                  ev.stopPropagation();
                  try {
                    if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.accountDelete) {
                      window.webkit.messageHandlers.accountDelete.postMessage('request');
                    }
                  } catch (e) {}
                });
                btn.insertAdjacentElement('afterend', del);
              });
            } catch (e) {}
          }
          document.addEventListener('DOMContentLoaded', function() {
            applyIOSComplianceDOM();
            if (document.body && window.MutationObserver) {
              new MutationObserver(applyIOSComplianceDOM).observe(document.body, { childList: true, subtree: true });
            }
          });
          function syncNativeTheme() {
            try {
              var root = document.documentElement;
              var isLime = root && root.classList && root.classList.contains('login-running');
              var tc = document.getElementById('me-theme-color');
              var c = isLime ? '#dfff00' : ((root && root.dataset && root.dataset.theme) || (tc ? String(tc.content || '') : ''));
              if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.appearance) {
                window.webkit.messageHandlers.appearance.postMessage(c);
              }
            } catch (e) {}
          }
          document.addEventListener('DOMContentLoaded', function() {
            syncNativeTheme();
            if (document.documentElement && window.MutationObserver) {
              new MutationObserver(syncNativeTheme).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] });
            }
          });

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
        wv.customUserAgent = (wv.value(forKey: "userAgent") as? String ?? "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)") + " MalestheticIOS/2.2 Safari/604.1"

        view.addSubview(wv)
        let bottomC = wv.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        self.webViewBottomConstraint = bottomC
        NSLayoutConstraint.activate([
            wv.topAnchor.constraint(equalTo: view.topAnchor),
            bottomC,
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
        if message.name == "malestheticUnlock" { verify(message); return }
        if message.name == "accountDelete" {
            presentAccountDeletionFlow()
            return
        }
        if message.name == "nativePush" {
            requestNativePushPermission()
            return
        }
        if message.name == "appleSignIn" {
            startAppleSignIn()
            return
        }
        if message.name == "nativeShare" {
            if let dict = message.body as? [String: Any] {
                let text = (dict["text"] as? String) ?? "Мужская Эстетика — барбершоп в Ставрополе"
                let urlStr = (dict["url"] as? String) ?? "https://malesthetic.pro/app/"
                var items: [Any] = [text]
                if let u = URL(string: urlStr) { items.append(u) }
                let sheet = UIActivityViewController(activityItems: items, applicationActivities: nil)
                present(sheet, animated: true)
            }
            return
        }
        if message.name == "appearance" {
            let raw = (message.body as? String ?? "").lowercased()
            let isDark = raw.contains("242424") || raw == "dark"
            let isLime = raw.contains("dfff00")
            let bg: UIColor = isLime
                ? UIColor(red: 0.8745, green: 1.0, blue: 0.0, alpha: 1.0)
                : (isDark ? brandPaperDark : brandPaperLight)
            view.backgroundColor = bg
            webView?.backgroundColor = bg
            webView?.scrollView.backgroundColor = bg
            view.window?.backgroundColor = bg
            statusBarDarkContent = !isDark
            setNeedsStatusBarAppearanceUpdate()
            return
        }
        guard message.name == "haptic" else { return }
        if let kind = message.body as? String {
            HapticsManager.shared.trigger(kind)
        } else {
            HapticsManager.shared.trigger("light")
        }
    }

    private var verification: LAContext?

    func returned(after milliseconds: Int, completion: @escaping () -> Void) {
        guard let browser = webView else { completion(); return }
        browser.evaluateJavaScript("if(window.__meDidResume)window.__meDidResume(\(milliseconds))") { _, _ in completion() }
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        verification?.invalidate()
        verification = nil
    }

    private var trustedCabinet: Bool {
        guard let url = webView.url, let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        return parts.scheme == "https" && parts.host == "malesthetic.pro" &&
          (parts.port == nil || parts.port == 443) && ["/app/", "/app/index.html"].contains(parts.percentEncodedPath)
    }

    private func signingKey(context: LAContext, enroll: Bool) throws -> P256.Signing.PrivateKey {
        let item: [String:Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "pro.malesthetic.unlock",
            kSecAttrAccount as String: "local.v1"
        ]
        var query = item
        query[kSecUseAuthenticationContext as String] = context
        query[kSecReturnData as String] = true
        var data: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &data)
        if status == errSecSuccess, let raw = data as? Data {
            return try P256.Signing.PrivateKey(rawRepresentation: raw)
        }
        guard status == errSecItemNotFound, enroll,
            let acl = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly,
                                                       .userPresence, nil) else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
        }
        let key = P256.Signing.PrivateKey()
        var entry = item
        entry[kSecAttrAccessControl as String] = acl
        entry[kSecValueData as String] = key.rawRepresentation
        let added = SecItemAdd(entry as CFDictionary, nil)
        guard added == errSecSuccess else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(added)) }
        return key
    }

    private func verify(_ message: WKScriptMessage) {
        let origin = message.frameInfo.securityOrigin
        guard verification == nil, message.webView === webView, message.frameInfo.isMainFrame,
              trustedCabinet, origin.protocol == "https", origin.host == "malesthetic.pro",
              origin.port == 0 || origin.port == 443, let raw = message.body as? String, raw.utf8.count <= 256,
              let data = try? JSONSerialization.jsonObject(with: Data(raw.utf8)) as? [String:Any],
              let id = data["id"] as? String, id.utf8.count == 32, id.range(of:"^[0-9a-f]{32}$", options:.regularExpression) != nil,
              let purpose = data["purpose"] as? String, ["entry","finance","enable","disable"].contains(purpose),
              let nonce = data["nonce"] as? String, nonce.utf8.count == 43,
              nonce.range(of:"^[A-Za-z0-9_-]{43}$", options:.regularExpression) != nil,
              let enroll = data["enroll"] as? Bool else { return }
        let context = LAContext()
        verification = context
        let reason = purpose == "finance" ? "Подтвердите доступ к финансам" :
                     purpose == "disable" ? "Подтвердите отключение защиты" : "Подтвердите вход в кабинет"
        func reply(_ values: [String:String]) {
            guard verification === context, trustedCabinet else { return }
            verification = nil
            context.invalidate()
            var response = values
            response["id"] = id
            guard let bytes = try? JSONSerialization.data(withJSONObject: response),
                  let json = String(data: bytes, encoding: .utf8) else { return }
            webView.evaluateJavaScript("window.__meDeviceResponse?.(\(json))")
        }
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) else { reply(["error":"setup"]); return }
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { [weak self] success, _ in
            DispatchQueue.main.async {
                guard let self = self, self.verification === context, self.trustedCabinet else { return }
                guard success else { reply(["error":"cancel"]); return }
                do {
                    let key = try self.signingKey(context: context, enroll: enroll)
                    let payload = Data("malesthetic.pro/unlock/v1/\(purpose)/\(nonce)".utf8)
                    let signature = try key.signature(for: payload)
                    reply(["key":key.publicKey.x963Representation.base64EncodedString(),
                           "signature":signature.derRepresentation.base64EncodedString()])
                } catch {
                    reply(["error":"missing"])
                }
            }
        }
    }

    // MARK: - App Store Native Features (APNs Push, Account Deletion 5.1.1(v), Sign in with Apple 4.8)

    private func requestNativePushPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound]) { granted, _ in
            if granted {
                DispatchQueue.main.async {
                    UIApplication.shared.registerForRemoteNotifications()
                }
            }
            DispatchQueue.main.async { [weak self] in
                self?.webView?.evaluateJavaScript(
                    "window.dispatchEvent(new CustomEvent('me-apns-permission',{detail:{granted:\(granted ? "true" : "false")}}));",
                    completionHandler: nil
                )
            }
        }
    }

    private func presentAccountDeletionFlow() {
        HapticsManager.shared.trigger("warning")
        let alert = UIAlertController(
            title: "Удалить аккаунт?",
            message: "Будут удалены ваша активная сессия, сохранённые настройки, ключ Face ID и локальные данные приложения на этом iPhone. Вы сможете зарегистрироваться заново в любое время.",
            preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(title: "Отмена", style: .cancel))
        alert.addAction(UIAlertAction(title: "Продолжить", style: .destructive) { [weak self] _ in
            self?.presentFinalAccountDeletionConfirm()
        })
        present(alert, animated: true)
    }

    private func presentFinalAccountDeletionConfirm() {
        let confirm = UIAlertController(
            title: "Подтвердите удаление",
            message: "Вы уверены, что хотите удалить аккаунт приложения на этом устройстве?",
            preferredStyle: .alert
        )
        confirm.addAction(UIAlertAction(title: "Отмена", style: .cancel))
        confirm.addAction(UIAlertAction(title: "Удалить навсегда", style: .destructive) { [weak self] _ in
            self?.performAccountDeletion()
        })
        present(confirm, animated: true)
    }

    private func performAccountDeletion() {
        HapticsManager.shared.trigger("medium")
        // 1. Отзываем текущую серверную сессию (если активна)
        webView?.evaluateJavaScript(
            "try{var t=localStorage.getItem('me_club_session_token_v1');if(t){fetch('/app/api-proxy.php?endpoint=logout',{method:'POST',headers:{'Content-Type':'application/json','X-Club-Session':t},body:'{}'}).catch(function(){});}}catch(e){}",
            completionHandler: nil
        )
        // 2. Удаляем ключ Face ID / локальной разблокировки из Keychain
        let kcQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "pro.malesthetic.unlock",
            kSecAttrAccount as String: "local.v1",
        ]
        SecItemDelete(kcQuery as CFDictionary)
        // 3. Очищаем UserDefaults (APNs токен и локальные флаги)
        UserDefaults.standard.removeObject(forKey: AppDelegate.apnsTokenDefaultsKey)
        // 4. Полностью очищаем WKWebsiteDataStore (cookies, localStorage, caches)
        let dataTypes = WKWebsiteDataStore.allWebsiteDataTypes()
        WKWebsiteDataStore.default().removeData(ofTypes: dataTypes, modifiedSince: .distantPast) { [weak self] in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.loadApp()
                let done = UIAlertController(
                    title: "Аккаунт удалён",
                    message: "Сессия завершена, все данные приложения на устройстве удалены. Для полного удаления истории визитов из CRM салона напишите в поддержку: malesthetic.pro.",
                    preferredStyle: .alert
                )
                done.addAction(UIAlertAction(title: "Понятно", style: .default))
                self.present(done, animated: true)
            }
        }
    }

    private func startAppleSignIn() {
        let provider = ASAuthorizationAppleIDProvider()
        let request = provider.createRequest()
        request.requestedScopes = [.fullName, .email]
        let controller = ASAuthorizationController(authorizationRequests: [request])
        controller.delegate = self
        controller.presentationContextProvider = self
        controller.performRequests()
    }

    func presentationAnchor(for controller: ASAuthorizationController) -> ASPresentationAnchor {
        return view.window ?? ASPresentationAnchor()
    }

    func authorizationController(controller: ASAuthorizationController, didCompleteWithAuthorization authorization: ASAuthorization) {
        guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential else { return }
        let userId = credential.user
        let tokenStr = credential.identityToken.flatMap { String(data: $0, encoding: .utf8) } ?? ""
        let fullName = [credential.fullName?.givenName, credential.fullName?.familyName]
            .compactMap { $0 }
            .joined(separator: " ")
        let payload: [String: String] = [
            "user": userId,
            "identityToken": tokenStr,
            "fullName": fullName,
            "email": credential.email ?? "",
        ]
        if let bytes = try? JSONSerialization.data(withJSONObject: payload),
           let json = String(data: bytes, encoding: .utf8) {
            webView?.evaluateJavaScript(
                "window.dispatchEvent(new CustomEvent('me-apple-signin',{detail:\(json)}));",
                completionHandler: nil
            )
        }
    }

    func authorizationController(controller: ASAuthorizationController, didCompleteWithError error: Error) {
        let msg = error.localizedDescription.replacingOccurrences(of: "'", with: "")
        webView?.evaluateJavaScript(
            "window.dispatchEvent(new CustomEvent('me-apple-signin-error',{detail:'\(msg)'}));",
            completionHandler: nil
        )
    }

    // MARK: - WKUIDelegate (Microphone/Camera permission for MAYA Voice & QR Scanner + native dialogs)

    func webView(
        _ webView: WKWebView,
        requestMediaCapturePermissionFor origin: WKSecurityOrigin,
        initiatedByFrame frame: WKFrameInfo,
        type: WKMediaCaptureType,
        decisionHandler: @escaping (WKPermissionDecision) -> Void
    ) {
        if origin.protocol == "https" && (origin.host == "malesthetic.pro" || origin.host == "www.malesthetic.pro") {
            decisionHandler(.grant)
        } else {
            decisionHandler(.deny)
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = UIAlertController(title: "Мужская Эстетика", message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
        present(alert, animated: true)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = UIAlertController(title: "Мужская Эстетика", message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "Отмена", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "Подтвердить", style: .default) { _ in completionHandler(true) })
        present(alert, animated: true)
    }

    private func isAllowedInAppHost(_ hostRaw: String?) -> Bool {
        guard let h = hostRaw?.lowercased() else { return false }
        if inAppAllowedHosts.contains(h) { return true }
        for allowed in inAppAllowedHosts {
            if h.hasSuffix("." + allowed) { return true }
        }
        return false
    }

    private func shouldKeepInApp(_ url: URL) -> Bool {
        let host = (url.host ?? "").lowercased()
        let path = url.path.lowercased()
        if host.contains("2gis.") || (host.contains("yandex.") && path.hasPrefix("/maps")) {
            return false
        }
        if host == "t.me" || host == "wa.me" || host.hasSuffix(".t.me") || host == "vk.com" || host.hasSuffix(".vk.com") {
            return false
        }
        if host == "malesthetic.pro" || host == "www.malesthetic.pro" {
            return path.hasPrefix("/app") || path.hasPrefix("/club") || path.hasPrefix("/api")
        }
        return isAllowedInAppHost(host)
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
            let isMainFrame = navigationAction.targetFrame?.isMainFrame ?? true
            if isMainFrame && !shouldKeepInApp(url) {
                HapticsManager.shared.trigger("light")
                let host = (url.host ?? "").lowercased()
                if host == "malesthetic.pro" || host == "www.malesthetic.pro" {
                    let safari = SFSafariViewController(url: url)
                    safari.preferredControlTintColor = UIColor(red: 0.875, green: 1.0, blue: 0.0, alpha: 1.0)
                    present(safari, animated: true)
                } else {
                    UIApplication.shared.open(url, options: [:], completionHandler: nil)
                }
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
            if shouldKeepInApp(url) {
                webView.load(URLRequest(url: url))
            } else {
                HapticsManager.shared.trigger("light")
                UIApplication.shared.open(url, options: [:], completionHandler: nil)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        hideOfflineOverlay()
        if let savedToken = UserDefaults.standard.string(forKey: AppDelegate.apnsTokenDefaultsKey), !savedToken.isEmpty {
            let safe = savedToken.replacingOccurrences(of: "'", with: "")
            webView.evaluateJavaScript("window.__meNativeAPNsToken='\(safe)';", completionHandler: nil)
        }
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

        let isDark = traitCollection.userInterfaceStyle == .dark
        let card = UIView()
        card.translatesAutoresizingMaskIntoConstraints = false
        card.backgroundColor = isDark
            ? UIColor(red: 0.19, green: 0.19, blue: 0.19, alpha: 1.0)
            : UIColor(red: 0.776, green: 0.776, blue: 0.776, alpha: 1.0)
        card.layer.cornerRadius = 24

        let title = UILabel()
        title.translatesAutoresizingMaskIntoConstraints = false
        title.text = "Нет подключения к сети"
        title.font = UIFont.systemFont(ofSize: 21, weight: .semibold)
        title.textColor = isDark ? .white : UIColor(red: 0.10, green: 0.10, blue: 0.10, alpha: 1.0)
        title.textAlignment = .center

        let sub = UILabel()
        sub.translatesAutoresizingMaskIntoConstraints = false
        sub.text = "Проверьте интернет и нажмите «Повторить»."
        sub.font = UIFont.systemFont(ofSize: 14, weight: .regular)
        sub.textColor = isDark ? UIColor(white: 0.78, alpha: 1.0) : UIColor(red: 0.22, green: 0.22, blue: 0.22, alpha: 1.0)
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
