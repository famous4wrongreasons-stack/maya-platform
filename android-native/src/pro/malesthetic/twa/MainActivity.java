package pro.malesthetic.twa;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Message;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

public class MainActivity extends Activity {

    private static final String HOME_URL = "https://malesthetic.pro/app/?native_app=1";
    private static final int COLOR_PAPER = 0xFFD2D2D2;
    private static final int COLOR_CARD = 0xFFC6C6C4;
    private static final int COLOR_LIME = 0xFFDFFF00;
    private static final int COLOR_INK = 0xFF141414;
    private static final int FILE_CHOOSER_REQ = 4101;

    private static final Set<String> IN_APP_HOSTS = new HashSet<>(Arrays.asList(
            "malesthetic.pro",
            "www.malesthetic.pro",
            "xn--80aaocmjdk0cclbf8l3a.xn--p1ai",
            "www.xn--80aaocmjdk0cclbf8l3a.xn--p1ai",
            "oauth.yandex.ru",
            "passport.yandex.ru",
            "id.yandex.ru",
            "autofill.yandex.ru",
            "yandex.ru",
            "oauth.telegram.org",
            "yoomoney.ru",
            "yookassa.ru"
    ));

    private static final String BRIDGE_JS =
            "(function(){" +
            "if(window.__meAndroidBridgeReady)return;" +
            "window.__meAndroidBridgeReady=true;" +
            "window.__MALESTHETIC_NATIVE_ANDROID=true;" +
            "try{Object.defineProperty(window.navigator,'standalone',{get:function(){return true;},configurable:true});}catch(_e){}" +
            "try{if(location.hostname.indexOf('malesthetic.pro')!==-1){localStorage.setItem('me_club_standalone_installed_v1','1');}}catch(_e2){}" +
            "function fireH(k){try{if(window.MalestheticAndroid&&window.MalestheticAndroid.haptic){window.MalestheticAndroid.haptic(k||'light');}}catch(_e3){}}" +
            "document.addEventListener('pointerdown',function(ev){" +
            "var t=ev.target;if(!t||!t.closest)return;" +
            "var el=t.closest('button,a,[data-act],.nav-tab,.slot-btn,.date-chip');" +
            "if(!el||el.disabled)return;" +
            "if(el.classList.contains('nav-tab')||el.classList.contains('date-chip')||el.classList.contains('auth-cut-pill')){fireH('selection');}" +
            "else if(el.classList.contains('hero-cta-pill')||el.classList.contains('slot-btn')){fireH('medium');}" +
            "else{fireH('light');}" +
            "},{passive:true,capture:true});" +
            "})();";

    private FrameLayout rootLayout;
    private WebView webView;
    private FrameLayout splashOverlay;
    private FrameLayout offlineOverlay;
    private ValueCallback<Uri[]> filePathCallback;
    private OnBackInvokedCallback backInvokedCallback;
    private boolean splashHidden = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
        configureSystemBars();

        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(COLOR_PAPER);
        applySafeInsets(rootLayout);

        setupWebView();
        setupSplashOverlay();
        setContentView(rootLayout);
        rootLayout.post(() -> rootLayout.requestApplyInsets());

        if (Build.VERSION.SDK_INT >= 33) {
            backInvokedCallback = this::handleSmartBack;
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT,
                    backInvokedCallback
            );
        }

        String startUrl = resolveIntentUrl(getIntent());
        loadTargetUrl(startUrl != null ? startUrl : HOME_URL);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String target = resolveIntentUrl(intent);
        if (target != null && webView != null) {
            loadTargetUrl(target);
        }
    }

    private String resolveIntentUrl(Intent intent) {
        if (intent == null) return null;
        Uri data = intent.getData();
        if (data == null) return null;
        String scheme = data.getScheme();
        String host = data.getHost();
        if (scheme != null && host != null &&
                ("https".equalsIgnoreCase(scheme) || "http".equalsIgnoreCase(scheme)) &&
                isAllowedInAppHost(host)) {
            return data.toString();
        }
        return null;
    }

    @SuppressWarnings("deprecation")
    private void configureSystemBars() {
        Window window = getWindow();
        if (window == null) return;
        window.getDecorView().setBackgroundColor(COLOR_PAPER);
        window.setStatusBarColor(COLOR_PAPER);
        window.setNavigationBarColor(COLOR_PAPER);
        if (Build.VERSION.SDK_INT >= 28) {
            window.setNavigationBarDividerColor(COLOR_PAPER);
        }

        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false);
            WindowInsetsController ctrl = window.getInsetsController();
            if (ctrl != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                ctrl.setSystemBarsAppearance(mask, mask);
            }
        } else {
            int flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            if (Build.VERSION.SDK_INT >= 26) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            }
            window.getDecorView().setSystemUiVisibility(flags);
        }
    }

    @SuppressWarnings("deprecation")
    private void applySafeInsets(final View container) {
        if (Build.VERSION.SDK_INT >= 30) {
            container.setOnApplyWindowInsetsListener((v, windowInsets) -> {
                int barTypes = WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout()
                        | WindowInsets.Type.tappableElement();
                Insets vis = windowInsets.getInsets(barTypes | WindowInsets.Type.ime());
                Insets stable = windowInsets.getInsetsIgnoringVisibility(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                );
                int left = Math.max(vis.left, stable.left);
                int top = Math.max(vis.top, stable.top);
                int right = Math.max(vis.right, stable.right);
                int bottom = Math.max(vis.bottom, stable.bottom);
                v.setPadding(left, top, right, bottom);
                if (webView != null) {
                    webView.post(() -> webView.evaluateJavascript(
                            "try{if(window.__meSyncOrientation)window.__meSyncOrientation();}catch(_e){}",
                            null
                    ));
                }
                return WindowInsets.CONSUMED;
            });
        } else {
            container.setOnApplyWindowInsetsListener((v, windowInsets) -> {
                int left = windowInsets.getSystemWindowInsetLeft();
                int top = windowInsets.getSystemWindowInsetTop();
                int right = windowInsets.getSystemWindowInsetRight();
                int bottom = windowInsets.getSystemWindowInsetBottom();
                if (Build.VERSION.SDK_INT >= 28 && windowInsets.getDisplayCutout() != null) {
                    android.view.DisplayCutout dc = windowInsets.getDisplayCutout();
                    left = Math.max(left, dc.getSafeInsetLeft());
                    top = Math.max(top, dc.getSafeInsetTop());
                    right = Math.max(right, dc.getSafeInsetRight());
                    bottom = Math.max(bottom, dc.getSafeInsetBottom());
                }
                v.setPadding(left, top, right, bottom);
                return windowInsets.consumeSystemWindowInsets();
            });
        }
    }

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void setupWebView() {
        webView = new WebView(this);
        webView.setBackgroundColor(COLOR_PAPER);
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        webView.setVerticalScrollBarEnabled(false);
        webView.setHorizontalScrollBarEnabled(false);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setTextZoom(100);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setJavaScriptCanOpenWindowsAutomatically(true);
        s.setSupportMultipleWindows(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);

        String defaultUa = s.getUserAgentString();
        if (defaultUa == null) defaultUa = "";
        String cleanUa = defaultUa.replace("; wv)", ")").replace(" wv ", " ");
        s.setUserAgentString(cleanUa + " MalestheticAndroid/3.1");

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new NativeBridge(), "MalestheticAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (request == null || request.getUrl() == null) return false;
                return routeUri(request.getUrl(), request.isForMainFrame());
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                super.onPageStarted(view, url, favicon);
                injectBridge();
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                CookieManager.getInstance().flush();
                injectBridge();
                dismissSplash();
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                super.onReceivedError(view, request, error);
                if (request != null && request.isForMainFrame()) {
                    Uri u = request.getUrl();
                    String h = (u != null && u.getHost() != null) ? u.getHost().toLowerCase(Locale.ROOT) : "";
                    if (h.contains("malesthetic.pro") || h.isEmpty()) {
                        dismissSplash();
                        showOfflineOverlay();
                    }
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onCreateWindow(WebView view, boolean isDialog, boolean isUserGesture, Message resultMsg) {
                WebView tempView = new WebView(MainActivity.this);
                tempView.setWebViewClient(new WebViewClient() {
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView subView, WebResourceRequest req) {
                        Uri target = req != null ? req.getUrl() : null;
                        if (target != null) {
                            if (!routeUri(target, true)) {
                                webView.loadUrl(target.toString());
                            }
                        }
                        subView.destroy();
                        return true;
                    }
                });
                WebView.WebViewTransport transport = (WebView.WebViewTransport) resultMsg.obj;
                transport.setWebView(tempView);
                resultMsg.sendToTarget();
                return true;
            }

            @Override
            public boolean onShowFileChooser(
                    WebView view,
                    ValueCallback<Uri[]> callback,
                    FileChooserParams params
            ) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;
                try {
                    Intent chooser = params.createIntent();
                    startActivityForResult(chooser, FILE_CHOOSER_REQ);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });

        rootLayout.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
    }

    private void setupSplashOverlay() {
        splashOverlay = new FrameLayout(this);
        splashOverlay.setBackgroundColor(COLOR_PAPER);

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        int sizePx = dp(84);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(sizePx, sizePx, Gravity.CENTER);
        splashOverlay.addView(logo, lp);

        rootLayout.addView(splashOverlay, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
    }

    private void dismissSplash() {
        if (splashHidden || splashOverlay == null) return;
        splashHidden = true;
        splashOverlay.animate()
                .alpha(0f)
                .setDuration(180L)
                .withEndAction(() -> {
                    if (splashOverlay != null && splashOverlay.getParent() != null) {
                        rootLayout.removeView(splashOverlay);
                    }
                })
                .start();
    }

    private void injectBridge() {
        if (webView == null) return;
        webView.evaluateJavascript(BRIDGE_JS, null);
    }

    private void loadTargetUrl(String url) {
        hideOfflineOverlay();
        if (webView != null) {
            webView.loadUrl(url);
        }
    }

    private boolean isAllowedInAppHost(String rawHost) {
        if (rawHost == null) return false;
        String h = rawHost.toLowerCase(Locale.ROOT);
        if (IN_APP_HOSTS.contains(h)) return true;
        for (String allowed : IN_APP_HOSTS) {
            if (h.endsWith("." + allowed)) return true;
        }
        return false;
    }

    private boolean routeUri(Uri uri, boolean isMainFrame) {
        String raw = uri.toString();
        String scheme = uri.getScheme() != null ? uri.getScheme().toLowerCase(Locale.ROOT) : "";

        if ("intent".equals(scheme)) {
            try {
                Intent parsed = Intent.parseUri(raw, Intent.URI_INTENT_SCHEME);
                if (parsed != null) {
                    parsed.addCategory(Intent.CATEGORY_BROWSABLE);
                    parsed.setComponent(null);
                    parsed.setSelector(null);
                    try {
                        triggerNativeHaptic("medium");
                        startActivity(parsed);
                        return true;
                    } catch (android.content.ActivityNotFoundException notFound) {
                        String fallback = parsed.getStringExtra("browser_fallback_url");
                        if (fallback != null && !fallback.isEmpty()) {
                            webView.loadUrl(fallback);
                            return true;
                        }
                    }
                }
            } catch (Exception ignored) {
            }
            return true;
        }

        if (!scheme.isEmpty()
                && !"http".equals(scheme)
                && !"https".equals(scheme)
                && !"about".equals(scheme)
                && !"blob".equals(scheme)
                && !"data".equals(scheme)
                && !"javascript".equals(scheme)) {
            openExternalUri(uri);
            return true;
        }

        if ("http".equals(scheme) || "https".equals(scheme)) {
            String host = uri.getHost() != null ? uri.getHost().toLowerCase(Locale.ROOT) : "";
            String path = uri.getPath() != null ? uri.getPath().toLowerCase(Locale.ROOT) : "";

            // Если пользователь нажимает на главный сайт malesthetic.pro (вне /app/ и /api/), открываем сайт во внешнем браузере
            if (("malesthetic.pro".equals(host) || "www.malesthetic.pro".equals(host))
                    && isMainFrame
                    && !path.startsWith("/app")
                    && !path.startsWith("/club")
                    && !path.startsWith("/api")) {
                openExternalUri(uri);
                return true;
            }

            boolean isMaps = host.contains("2gis.") || (host.contains("yandex.") && path.startsWith("/maps"));
            boolean isMessenger = "t.me".equals(host) || host.endsWith(".t.me") || "wa.me".equals(host);
            boolean isApkDownload = path.endsWith(".apk");

            if (isMaps || isMessenger || isApkDownload || (!isAllowedInAppHost(host) && isMainFrame)) {
                openExternalUri(uri);
                return true;
            }
        }

        return false;
    }

    private void openExternalUri(Uri uri) {
        try {
            triggerNativeHaptic("light");
            Intent ext = new Intent(Intent.ACTION_VIEW, uri);
            ext.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(ext);
        } catch (Exception ignored) {
        }
    }

    private void showOfflineOverlay() {
        if (offlineOverlay != null) return;
        triggerNativeHaptic("warning");

        offlineOverlay = new FrameLayout(this);
        offlineOverlay.setBackgroundColor(COLOR_PAPER);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        int padH = dp(20);
        int padV = dp(24);
        card.setPadding(padH, padV, padH, padV);

        GradientDrawable cardBg = new GradientDrawable();
        cardBg.setColor(COLOR_CARD);
        cardBg.setCornerRadius(dp(24));
        card.setBackground(cardBg);

        TextView title = new TextView(this);
        title.setText("Нет подключения к сети");
        title.setTextColor(COLOR_INK);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);

        TextView sub = new TextView(this);
        sub.setText("Проверьте интернет и нажмите «Повторить».");
        sub.setTextColor(0xFF3A3A3A);
        sub.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        sub.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
        subLp.topMargin = dp(8);
        subLp.bottomMargin = dp(18);

        Button retryBtn = new Button(this);
        retryBtn.setText("ПОВТОРИТЬ");
        retryBtn.setAllCaps(true);
        retryBtn.setTextColor(COLOR_INK);
        retryBtn.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        retryBtn.setTypeface(Typeface.DEFAULT_BOLD);
        GradientDrawable btnBg = new GradientDrawable();
        btnBg.setColor(COLOR_LIME);
        btnBg.setCornerRadius(dp(26));
        retryBtn.setBackground(btnBg);
        retryBtn.setOnClickListener(v -> {
            triggerNativeHaptic("medium");
            loadTargetUrl(HOME_URL);
        });
        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(50)
        );

        card.addView(title);
        card.addView(sub, subLp);
        card.addView(retryBtn, btnLp);

        FrameLayout.LayoutParams cardLp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.CENTER
        );
        cardLp.leftMargin = dp(20);
        cardLp.rightMargin = dp(20);
        offlineOverlay.addView(card, cardLp);

        rootLayout.addView(offlineOverlay, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
    }

    private void hideOfflineOverlay() {
        if (offlineOverlay != null) {
            if (offlineOverlay.getParent() != null) {
                rootLayout.removeView(offlineOverlay);
            }
            offlineOverlay = null;
        }
    }

    private void handleSmartBack() {
        if (offlineOverlay != null) {
            moveTaskToBack(true);
            return;
        }
        if (webView == null) {
            moveTaskToBack(true);
            return;
        }
        webView.evaluateJavascript(
                "(function(){" +
                "var closeBtn=document.querySelector('[data-act=\"close-dossier\"],[data-act=\"close-sbook\"],[data-act=\"close-shift\"],[data-act=\"close-staff-access\"],[data-act=\"close-modal\"]');" +
                "if(closeBtn){closeBtn.click();return 'handled';}" +
                "var backBtn=document.querySelector('.book-back-circle');" +
                "if(backBtn){backBtn.click();return 'handled';}" +
                "return 'none';" +
                "})()",
                result -> {
                    if (result != null && result.contains("handled")) {
                        return;
                    }
                    if (webView.canGoBack()) {
                        webView.goBack();
                    } else {
                        moveTaskToBack(true);
                    }
                }
        );
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        handleSmartBack();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && Build.VERSION.SDK_INT < 33) {
            handleSmartBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == FILE_CHOOSER_REQ && filePathCallback != null) {
            Uri[] results = WebChromeClient.FileChooserParams.parseResult(resultCode, data);
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        configureSystemBars();
        if (rootLayout != null) {
            rootLayout.requestApplyInsets();
        }
        if (webView != null) {
            webView.onResume();
        }
    }

    @Override
    protected void onPause() {
        if (webView != null) {
            CookieManager.getInstance().flush();
            webView.onPause();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        if (Build.VERSION.SDK_INT >= 33 && backInvokedCallback != null) {
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(backInvokedCallback);
        }
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private int dp(int val) {
        return Math.round(TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_DIP,
                val,
                getResources().getDisplayMetrics()
        ));
    }

    private void triggerNativeHaptic(String kindRaw) {
        final String kind = kindRaw != null ? kindRaw.toLowerCase(Locale.ROOT) : "light";
        runOnUiThread(() -> {
            try {
                if (webView != null) {
                    int constant = HapticFeedbackConstants.CLOCK_TICK;
                    if ("heavy".equals(kind) || "medium".equals(kind)) {
                        constant = HapticFeedbackConstants.CONTEXT_CLICK;
                    } else if (("error".equals(kind) || "warning".equals(kind)) && Build.VERSION.SDK_INT >= 30) {
                        constant = HapticFeedbackConstants.REJECT;
                    } else if ("success".equals(kind) && Build.VERSION.SDK_INT >= 30) {
                        constant = HapticFeedbackConstants.CONFIRM;
                    }
                    webView.performHapticFeedback(
                            constant,
                            HapticFeedbackConstants.FLAG_IGNORE_GLOBAL_SETTING
                    );
                }
                if ("error".equals(kind) || "success".equals(kind) || "medium".equals(kind) || "heavy".equals(kind)) {
                    Vibrator vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
                    if (vib != null && vib.hasVibrator()) {
                        if (Build.VERSION.SDK_INT >= 26) {
                            long dur = "error".equals(kind) ? 24L : 12L;
                            int amp = "light".equals(kind) ? 60 : 120;
                            vib.vibrate(VibrationEffect.createOneShot(dur, amp));
                        } else {
                            vib.vibrate(10L);
                        }
                    }
                }
            } catch (Exception ignored) {
            }
        });
    }

    private final class NativeBridge {
        @JavascriptInterface
        public void haptic(String kind) {
            triggerNativeHaptic(kind);
        }

        @JavascriptInterface
        public boolean isNativeAndroid() {
            return true;
        }
    }
}
