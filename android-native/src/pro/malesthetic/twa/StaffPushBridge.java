package pro.malesthetic.twa;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.webkit.WebView;

import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import com.google.firebase.messaging.FirebaseMessaging;
import org.json.JSONException;
import org.json.JSONObject;
import java.util.Collections;
import java.util.UUID;

final class StaffPushBridge {
    static final int REQUEST = 5317;
    private final Activity activity;
    private final WebView browser;
    private final SharedPreferences prefs;
    private Runnable pending;
    private int generation;
    private String waitingBinding = "";

    StaffPushBridge(Activity activity, WebView browser) {
        this.activity = activity;
        this.browser = browser;
        this.prefs = StaffNotifications.prefs(activity);
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return;
        WebViewCompat.addWebMessageListener(browser, "MalestheticPush",
             Collections.singleton("https://malesthetic.pro"),
             (view, message, origin, mainFrame, reply) -> {
                if (!mainFrame || !trusted() || !"https".equals(origin.getScheme()) ||
                        !"malesthetic.pro".equals(origin.getHost())) return;
                String raw;
                try { raw = message.getData(); } catch (RuntimeException ignored) { return; }
                if (raw == null || raw.length() > 300) return;
                try {
                    JSONObject req = new JSONObject(raw);
                    int id = req.optInt("id", 0);
                    if (id > 0) dispatch(req, id, reply);
                } catch (JSONException ignored) {}
             });
    }

    private boolean trusted() {
        if (activity.isDestroyed() || activity.isFinishing() || browser.getUrl() == null) return false;
        Uri u = Uri.parse(browser.getUrl());
        return "https".equals(u.getScheme()) && "malesthetic.pro".equals(u.getHost()) &&
            (u.getPort() == -1 || u.getPort() == 443) &&
            ("/app/".equals(u.getEncodedPath()) || "/app/index.html".equals(u.getEncodedPath()));
    }

    private void respond(int id, JavaScriptReplyProxy reply, String error, String token, String binding) {
        if (!trusted()) return;
        try {
            JSONObject r = new JSONObject().put("id", id).put("allowed", StaffNotifications.permitted(activity))
                 .put("active", !prefs.getString("binding", "").isEmpty()).put("renew", prefs.getBoolean("renew", false))
                 .put("error", error).put("token", token).put("binding", binding);
            reply.postMessage(r.toString());
        } catch (JSONException | RuntimeException ignored) {}
    }

    private void dispatch(JSONObject req, int id, JavaScriptReplyProxy reply) {
        String op = req.optString("op");
        if ("status".equals(op)) {
            respond(id, reply, "", null, null);
        } else if ("disable".equals(op)) {
            generation++;
            waitingBinding = "";
            pending = null;
            prefs.edit().remove("binding").remove("renew").apply();
            activity.getSystemService(NotificationManager.class).cancelAll();
            FirebaseMessaging.getInstance().setAutoInitEnabled(false);
            respond(id, reply, "", null, null);
        } else if ("commit".equals(op)) {
            if (waitingBinding.isEmpty() || !waitingBinding.equals(req.optString("binding"))) {
                respond(id, reply, "cancelled", null, null);
                return;
            }
            prefs.edit().putString("binding",waitingBinding).putBoolean("renew",false).apply();
            waitingBinding = "";
            FirebaseMessaging.getInstance().setAutoInitEnabled(true);
            respond(id, reply, "", null, null);
        } else if ("settings".equals(op)) {
            try {
                Intent intent;
                if (Build.VERSION.SDK_INT >= 26) {
                    intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                             .putExtra(Settings.EXTRA_APP_PACKAGE, activity.getPackageName());
                } else {
                    intent = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + activity.getPackageName()));
                }
                respond(id, reply, "", null, null);
                activity.startActivity(intent);
            } catch (RuntimeException ignored) { respond(id, reply, "settings", null, null); }
        } else if ("enable".equals(op) || "renew".equals(op)) {
            boolean renew = "renew".equals(op);
            if (pending != null || (renew && prefs.getString("binding", "").isEmpty())) {
                respond(id, reply, "cancelled", null, null); return;
            }
            StaffNotifications.channel(activity);
            if (!renew && Build.VERSION.SDK_INT >= 33 && activity.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                pending = () -> register(id, reply, false);
                activity.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQUEST);
                return;
            }
            register(id, reply, renew);
        }
    }
    void permissionResult() {
        Runnable callback = pending;
        pending = null;
        if (callback != null) callback.run();
    }
    private void register(int id, JavaScriptReplyProxy reply, boolean renew) {
        if (!trusted()) return;
        if (!StaffNotifications.permitted(activity)) {
            respond(id, reply, "blocked", null, null); return;
        }
        int epoch = ++generation;
        FirebaseMessaging.getInstance().getToken().addOnCompleteListener(activity, task -> {
            if (epoch != generation || !trusted()) return;
            if (!task.isSuccessful() || task.getResult() == null || task.getResult().isEmpty()) {
                respond(id, reply, "unavailable", null, null); return;
            }
            waitingBinding = renew ? prefs.getString("binding","") : UUID.randomUUID().toString();
            respond(id, reply, "", task.getResult(), waitingBinding);
        });
    }
}
