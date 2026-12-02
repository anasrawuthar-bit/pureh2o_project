package com.corezyn.pureh2o

import android.content.Intent
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

class PureH2oMessagingService : FirebaseMessagingService() {
    companion object {
        const val ACTION_PUSH_RECEIVED = "com.corezyn.pureh2o.ACTION_PUSH_RECEIVED"
    }

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        DeviceRegistrar.registerToken(applicationContext, token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        super.onMessageReceived(message)
        val title = message.notification?.title
            ?: message.data["title"]
            ?: "Pure H2O"
        val body = message.notification?.body
            ?: message.data["body"]
            ?: message.data["message"]
            ?: "You have a new update."
        NotificationHelper.showPush(
            context = this,
            title = title,
            body = body,
            redirectUrl = message.data["redirect_url"],
            notificationId = message.data["notification_id"]?.toIntOrNull() ?: 0,
            unreadCount = message.data["unread_count"]?.toIntOrNull(),
        )
        sendBroadcast(Intent(ACTION_PUSH_RECEIVED).setPackage(packageName))
    }
}
