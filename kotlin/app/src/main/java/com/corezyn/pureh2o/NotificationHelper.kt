package com.corezyn.pureh2o

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit

object NotificationHelper {
    const val CHANNEL_ID = "pureh2o_updates"

    private const val CHANNEL_NAME = "Pure H2O updates"
    private const val GROUP_KEY = "com.corezyn.pureh2o.UPDATES"
    private const val SUMMARY_ID = 9001
    private const val NOTIFICATION_ID_OFFSET = 10_000
    private const val PREFS = "pure_h2o_notifications"
    private const val KEY_UNREAD_COUNT = "unread_count"
    private const val KEY_SHOWN_IDS = "shown_notification_ids"

    fun ensureChannel(context: Context) {
        val channel = NotificationChannel(
            CHANNEL_ID,
            CHANNEL_NAME,
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Product, spare, client, and service updates"
            enableVibration(true)
            setShowBadge(true)
        }
        context.getSystemService(NotificationManager::class.java)
            .createNotificationChannel(channel)
    }

    fun showPush(
        context: Context,
        title: String,
        body: String,
        redirectUrl: String?,
        notificationId: Int = 0,
        unreadCount: Int? = null,
    ): Boolean {
        ensureChannel(context)
        if (!canPostNotifications(context)) {
            return false
        }
        if (notificationId > 0 && wasAlreadyShown(context, notificationId)) {
            unreadCount?.let { syncUnreadCount(context, it) }
            return false
        }

        val resolvedUnread = unreadCount?.coerceAtLeast(1) ?: nextUnreadCount(context)
        syncUnreadCount(context, resolvedUnread)

        val resolvedId = stableNotificationId(notificationId)
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra("redirect_url", redirectUrl.orEmpty())
            putExtra("notification_id", notificationId)
        }
        val pendingIntent = PendingIntent.getActivity(
            context,
            resolvedId,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_water_drop_24)
            .setColor(Color.rgb(0, 119, 182))
            .setContentTitle(title.ifBlank { "Pure H2O" })
            .setContentText(body.ifBlank { "You have a new update." })
            .setStyle(NotificationCompat.BigTextStyle().bigText(body.ifBlank { "You have a new update." }))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setDefaults(NotificationCompat.DEFAULT_ALL)
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .setGroup(GROUP_KEY)
            .setNumber(resolvedUnread)
            .setBadgeIconType(NotificationCompat.BADGE_ICON_SMALL)
            .build()

        try {
            @Suppress("MissingPermission")
            NotificationManagerCompat.from(context).notify(resolvedId, notification)
        } catch (e: SecurityException) {
            return false
        }
        showSummaryIfNeeded(context, resolvedUnread)
        if (notificationId > 0) {
            rememberShown(context, notificationId)
        }
        return true
    }

    fun syncUnreadCount(context: Context, unreadCount: Int) {
        val safeCount = unreadCount.coerceAtLeast(0)
        prefs(context).edit { putInt(KEY_UNREAD_COUNT, safeCount) }
        if (safeCount <= 1 && canPostNotifications(context)) {
            NotificationManagerCompat.from(context).cancel(SUMMARY_ID)
        }
    }

    fun cancelNotification(context: Context, notificationId: Int) {
        if (notificationId <= 0 || !canPostNotifications(context)) {
            return
        }
        NotificationManagerCompat.from(context).cancel(stableNotificationId(notificationId))
    }

    fun clearTrayOnTap(context: Context, intent: Intent) {
        if (!intent.hasExtra("notification_id") && !intent.hasExtra("google.message_id") &&
            !intent.getBooleanExtra("notification_summary", false)) return
        NotificationManagerCompat.from(context).cancelAll()
        prefs(context).edit { putInt(KEY_UNREAD_COUNT, 0) }
    }

    fun clearSystemNotifications(context: Context) {
        prefs(context).edit {
            putInt(KEY_UNREAD_COUNT, 0)
            putStringSet(KEY_SHOWN_IDS, emptySet())
        }
        if (canPostNotifications(context)) {
            NotificationManagerCompat.from(context).cancelAll()
        }
    }

    private fun showSummaryIfNeeded(context: Context, unreadCount: Int) {
        if (unreadCount <= 1 || !canPostNotifications(context)) {
            NotificationManagerCompat.from(context).cancel(SUMMARY_ID)
            return
        }
        val intent = Intent(context, MainActivity::class.java).apply {
            putExtra("notification_summary", true)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingIntent = PendingIntent.getActivity(
            context,
            SUMMARY_ID,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val summary = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_water_drop_24)
            .setColor(Color.rgb(0, 119, 182))
            .setContentTitle("Pure H2O updates")
            .setContentText("$unreadCount unread updates")
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setOnlyAlertOnce(true)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .setGroup(GROUP_KEY)
            .setGroupSummary(true)
            .setNumber(unreadCount)
            .setBadgeIconType(NotificationCompat.BADGE_ICON_SMALL)
            .build()
        try {
            @Suppress("MissingPermission")
            NotificationManagerCompat.from(context).notify(SUMMARY_ID, summary)
        } catch (e: SecurityException) {
            // Ignore security exception if permission revoked concurrently
        }
    }

    private fun canPostNotifications(context: Context): Boolean {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            ActivityCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
    }

    private fun nextUnreadCount(context: Context): Int {
        return prefs(context).getInt(KEY_UNREAD_COUNT, 0).plus(1).coerceAtLeast(1)
    }

    private fun stableNotificationId(notificationId: Int): Int {
        return if (notificationId > 0) {
            NOTIFICATION_ID_OFFSET + notificationId
        } else {
            (System.currentTimeMillis() % Int.MAX_VALUE).toInt()
        }
    }

    private fun wasAlreadyShown(context: Context, notificationId: Int): Boolean {
        return prefs(context)
            .getStringSet(KEY_SHOWN_IDS, emptySet())
            .orEmpty()
            .contains(notificationId.toString())
    }

    private fun rememberShown(context: Context, notificationId: Int) {
        val shown = prefs(context)
            .getStringSet(KEY_SHOWN_IDS, emptySet())
            .orEmpty()
            .toMutableSet()
        shown.add(notificationId.toString())
        prefs(context).edit { putStringSet(KEY_SHOWN_IDS, shown) }
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
