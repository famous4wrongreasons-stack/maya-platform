package pro.malesthetic.twa;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.net.Uri;
import android.os.Build;
import android.os.CancellationSignal;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.webkit.WebView;
import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.interfaces.ECPublicKey;
import java.security.spec.ECGenParameterSpec;
import java.util.Collections;
import org.json.JSONObject;

/** Only the top-level cabinet can request signatures for single-use unlock challenges. */
final class DeviceUnlock {
    private static final int REQUEST = 5324;
    private static final String ALIAS = "malesthetic.unlock.v1";
    private final Activity activity;
    private final WebView browser;
    private Attempt pending;

    DeviceUnlock(Activity a, WebView web) {
        activity = a;
        browser = web;
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return;
        WebViewCompat.addWebMessageListener(web, "MalestheticUnlock",
            Collections.singleton("https://malesthetic.pro"), (view, message, origin, main, reply) -> {
                if (!main || !trusted() || !validOrigin(origin) || pending != null) return;
                try {
                    String raw = message.getData();
                    if (raw == null || raw.length() > 256) return;
                    JSONObject obj = new JSONObject(raw);
                    String id = obj.getString("id"), scope = obj.getString("purpose"), nonce = obj.getString("nonce");
                    if (!id.matches("[a-f0-9]{32}") || !scope.matches("entry|enable|disable|finance")
                        || !nonce.matches("[A-Za-z0-9_-]{43}")) return;
                    boolean enroll = obj.getBoolean("enroll");
                    pending = new Attempt(id, scope, nonce, reply);
                    pending.begin(enroll);
                } catch (Exception ignored) {
                    if (pending != null) pending.finish("setup", null);
                }
            });
    }

    private boolean validOrigin(Uri uri) {
        return uri != null && "https".equals(uri.getScheme()) && "malesthetic.pro".equals(uri.getHost())
            && (uri.getPort() == -1 || uri.getPort() == 443);
    }

    private boolean trusted() {
        if (activity.isFinishing() || activity.isDestroyed() || browser.getUrl() == null) return false;
        Uri u = Uri.parse(browser.getUrl());
        return validOrigin(u) && ("/app/".equals(u.getEncodedPath()) || "/app/index.html".equals(u.getEncodedPath()));
    }

    void reset() {
        Attempt old = pending;
        pending = null;
        if (old != null) old.signal.cancel();
    }

    boolean onResult(int request, int result) {
        if (request != REQUEST) return false;
        if (pending != null && pending.waitingForPin) {
            pending.finish(result == Activity.RESULT_OK ? null : "cancel", null);
        }
        return true;
    }

    private final class Attempt {
        final CancellationSignal signal = new CancellationSignal();
        final String id, scope, nonce;
        final JavaScriptReplyProxy reply;
        final KeyguardManager guard = activity.getSystemService(KeyguardManager.class);
        boolean waitingForPin;
        KeyStore store;

        Attempt(String id, String scope, String nonce, JavaScriptReplyProxy reply) {
            this.id = id;
            this.scope = scope;
            this.nonce = nonce;
            this.reply = reply;
        }

        void begin(boolean enroll) throws Exception {
            if (guard == null || !guard.isDeviceSecure()) { finish("setup", null); return; }
            store = KeyStore.getInstance("AndroidKeyStore");
            store.load(null);
            if (!store.containsAlias(ALIAS)) {
                if (!enroll) { finish("missing", null); return; }
                KeyPairGenerator generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
                KeyGenParameterSpec.Builder spec = new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN)
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256).setUserAuthenticationRequired(true);
                if (Build.VERSION.SDK_INT >= 30) {
                    spec.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG | KeyProperties.AUTH_DEVICE_CREDENTIAL);
                } else {
                    spec.setUserAuthenticationValidityDurationSeconds(30);
                }
                generator.initialize(spec.build());
                generator.generateKeyPair();
            }
            if (Build.VERSION.SDK_INT >= 30) showPrompt();
            else {
                Intent prompt = guard.createConfirmDeviceCredentialIntent("Мужская Эстетика", title());
                if (prompt == null) { finish("setup", null); return; }
                waitingForPin = true;
                activity.startActivityForResult(prompt, REQUEST);
            }
        }

        String title() {
            return "finance".equals(scope) ? "Доступ к финансам" :
                   "disable".equals(scope) ? "Отключение защиты" : "Подтвердите вход";
        }

        @android.annotation.TargetApi(30)
        void showPrompt() throws Exception {
            BiometricPrompt prompt = new BiometricPrompt.Builder(activity)
                .setTitle(title()).setSubtitle("Мужская Эстетика")
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG |
                                          BiometricManager.Authenticators.DEVICE_CREDENTIAL).build();
            prompt.authenticate(new BiometricPrompt.CryptoObject(signer()), signal, activity.getMainExecutor(),
                new BiometricPrompt.AuthenticationCallback() {
                    @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                        BiometricPrompt.CryptoObject crypto = result.getCryptoObject();
                        if (crypto == null || crypto.getSignature() == null) finish("cancel", null);
                        else finish(null, crypto.getSignature());
                    }
                    @Override public void onAuthenticationError(int error, CharSequence message) {
                        finish("cancel", null);
                    }
                });
        }

        Signature signer() throws Exception {
            Signature s = Signature.getInstance("SHA256withECDSA");
            s.initSign((PrivateKey) store.getKey(ALIAS, null));
            return s;
        }

        void finish(String error, Signature verified) {
            if (pending != this) return;
            pending = null;
            if (!trusted()) return;
            try {
                JSONObject result = new JSONObject().put("id", id);
                if (error != null) result.put("error", error);
                else {
                    try {
                        Signature s = verified != null ? verified : signer();
                        s.update(("malesthetic.pro/unlock/v1/" + scope + "/" + nonce).getBytes(StandardCharsets.UTF_8));
                        byte[] signature = s.sign();
                        ECPublicKey pub = (ECPublicKey) store.getCertificate(ALIAS).getPublicKey();
                        byte[] bytes = new byte[65];
                        bytes[0] = 4;
                        copyCoordinate(pub.getW().getAffineX().toByteArray(), bytes, 1);
                        copyCoordinate(pub.getW().getAffineY().toByteArray(), bytes, 33);
                        result.put("key", Base64.encodeToString(bytes, Base64.NO_WRAP));
                        result.put("signature", Base64.encodeToString(signature, Base64.NO_WRAP));
                    } catch (Exception failure) { result.put("error", "missing"); }
                }
                reply.postMessage(result.toString());
            } catch (Exception ignored) { /* document closed */ }
        }

        void copyCoordinate(byte[] value, byte[] out, int start) {
            int count = Math.min(32, value.length);
            System.arraycopy(value, value.length - count, out, start + 32 - count, count);
        }
    }
}
