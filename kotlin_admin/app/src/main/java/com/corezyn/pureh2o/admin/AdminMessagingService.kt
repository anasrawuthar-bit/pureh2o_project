package com.corezyn.pureh2o.admin

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

class AdminMessagingService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        super.onNewToken(token)
        AdminApiClient.registerDeviceToken(applicationContext, token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        super.onMessageReceived(message)
        val title = message.notification?.title
            ?: message.data["title"]
            ?: "Pure H2O Admin"
        val body = message.notification?.body
            ?: message.data["body"]
            ?: message.data["message"]
            ?: "You have a new admin alert."
        val notificationId = message.data["notification_id"]?.toIntOrNull() ?: 0
        AdminNotificationHelper.showPush(
            context = this,
            title = title,
            body = body,
            notificationId = notificationId,
        )
    }
}
