package com.corezyn.pureh2o.admin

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

object AdminNotificationHelper {
    const val CHANNEL_ID = "pureh2o_updates"
    private const val CHANNEL_NAME = "Pure H2O Admin Alerts"

    fun ensureChannel(context: Context) {
        val channel = NotificationChannel(
            CHANNEL_ID,
            CHANNEL_NAME,
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Service jobs, client requests, and system alerts"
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
        notificationId: Int = 0,
    ) {
        ensureChannel(context)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ActivityCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }

        val resolvedId = if (notificationId > 0) 20_000 + notificationId else (System.currentTimeMillis() % 10_000).toInt() + 20_000
        val intent = Intent(context, AdminMainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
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
            .setColor(Color.rgb(15, 118, 110))
            .setContentTitle(title.ifBlank { "Pure H2O Admin" })
            .setContentText(body.ifBlank { "You have a new update." })
            .setStyle(NotificationCompat.BigTextStyle().bigText(body.ifBlank { "You have a new update." }))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setDefaults(NotificationCompat.DEFAULT_ALL)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .build()

        runCatching {
            @Suppress("MissingPermission")
            NotificationManagerCompat.from(context).notify(resolvedId, notification)
        }
    }
}
