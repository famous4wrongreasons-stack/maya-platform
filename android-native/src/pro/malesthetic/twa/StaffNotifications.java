package pro.malesthetic.twa;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;
import java.util.Map;

public final class StaffNotifications extends FirebaseMessagingService {
    static final String CHANNEL = "staff_schedule";
    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("staff_push", Context.MODE_PRIVATE);
    }
    static void channel(Context c) {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = c.getSystemService(NotificationManager.class);
            NotificationChannel ch = new NotificationChannel(CHANNEL, "Записи и график", NotificationManager.IMPORTANCE_HIGH);
            ch.setDescription("Новые записи, переносы, отмены и события смены");
            ch.enableVibration(true);
            ch.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
            nm.createNotificationChannel(ch);
        }
    }
    static boolean permitted(Context c) {
        if (Build.VERSION.SDK_INT >= 33 && c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) return false;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (!nm.areNotificationsEnabled()) return false;
        if (Build.VERSION.SDK_INT < 26) return true;
        NotificationChannel channel = nm.getNotificationChannel(CHANNEL);
        return channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE;
    }
    @Override public void onNewToken(String token) {
        // The authenticated first-party screen will refresh the token on its next activation.
        prefs(this).edit().putBoolean("renew", true).apply();
    }
    @Override public void onMessageReceived(RemoteMessage message) {
        Map<String, String> data = message.getData();
        String binding = prefs(this).getString("binding", "");
        if (binding.isEmpty() || !binding.equals(data.get("binding")) || !permitted(this)) return;
        channel(this);
        String event = data.get("event");
        String customTitle = data.get("title");
        String customBody = data.get("body");
        String title = "Изменения в графике";
        String body = "Откройте приложение, чтобы посмотреть подробности.";
        String tab = "schedule";
        if ("security.login".equals(event)) {
            title = "Безопасность";
            body = "Новый вход сотрудника. Проверьте устройства в кабинете.";
            tab = "security";
        } else if ("push.test".equals(event)) {
            title = "Мужская Эстетика";
            body = "Уведомления подключены на этом телефоне.";
            tab = "notifications";
        } else if ("record.create".equals(event)) title = "Новая запись";
        else if ("record.update".equals(event)) title = "Запись изменена";
        else if ("record.transfer".equals(event)) title = "Перенос записи";
        else if ("record.delete".equals(event)) title = "Запись отменена";
        else if ("shift.reminder".equals(event)) title = "Скоро начало смены";
        else if ("tip.sent".equals(event)) title = "Вам оставили чаевые";
        else if ("team_chat".equals(event)) { title = "Сообщение команды"; tab = "chat"; }
        else if ("master.upsell".equals(event) || "staff.birthday".equals(event) || "schedule".equals(event)) {
            if (customTitle != null && !customTitle.trim().isEmpty()) title = customTitle.trim();
            if (customBody != null && !customBody.trim().isEmpty()) body = customBody.trim();
        } else return;
        Uri.Builder url = Uri.parse("https://malesthetic.pro/app/").buildUpon()
                .appendQueryParameter("native_app", "1").appendQueryParameter("tab", tab);
        String date = data.get("date");
        if ("schedule".equals(tab) && date != null && date.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}"))
            url.appendQueryParameter("date", date);
        String tag = data.get("tag");
        int id = tag != null ? tag.hashCode() : (int)System.currentTimeMillis();
        Intent launch = new Intent(this, MainActivity.class).setAction(Intent.ACTION_VIEW).setData(url.build())
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent tap = PendingIntent.getActivity(this, id, launch,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL) : new Notification.Builder(this);
        builder.setSmallIcon(R.drawable.ic_notify).setContentTitle(title).setContentText(body)
                .setStyle(new Notification.BigTextStyle().bigText(body))
                .setContentIntent(tap).setVisibility(Notification.VISIBILITY_PRIVATE)
                .setAutoCancel(true).setCategory(Notification.CATEGORY_EVENT).setShowWhen(true);
        if (Build.VERSION.SDK_INT < 26) builder.setPriority(Notification.PRIORITY_HIGH).setDefaults(Notification.DEFAULT_ALL);
        if (binding.equals(prefs(this).getString("binding", "")))
            getSystemService(NotificationManager.class).notify(id, builder.build());
    }
}
