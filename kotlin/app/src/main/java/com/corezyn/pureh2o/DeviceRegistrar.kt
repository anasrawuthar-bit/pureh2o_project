package com.corezyn.pureh2o

import android.content.Context
import android.os.Build
import com.google.firebase.messaging.FirebaseMessaging
import java.util.concurrent.Executors

object DeviceRegistrar {
    private val executor = Executors.newSingleThreadExecutor()

    fun registerCurrentDevice(context: Context, onDone: ((String) -> Unit)? = null) {
        if (ApiClient.authToken(context).isNullOrBlank()) {
            onDone?.invoke("Login required before device registration.")
            return
        }

        FirebaseMessaging.getInstance().token
            .addOnSuccessListener { fcmToken ->
                registerToken(context.applicationContext, fcmToken, onDone)
            }
            .addOnFailureListener { error ->
                onDone?.invoke(error.message ?: "Unable to get Firebase token.")
            }
    }

    fun registerToken(context: Context, fcmToken: String, onDone: ((String) -> Unit)? = null) {
        executor.execute {
            try {
                ApiClient.init(context.applicationContext)
                if (!ApiClient.hasServerUrl() || ApiClient.authToken(context.applicationContext).isNullOrBlank()) {
                    return@execute
                }
                val response = ApiClient.registerDevice(
                    context = context,
                    fcmToken = fcmToken,
                    deviceName = "${Build.MANUFACTURER} ${Build.MODEL}",
                    appVersion = appVersionName(context),
                )
                val firebase = response.optJSONObject("firebase")
                val enabled = firebase?.optBoolean("enabled", false) ?: false
                val status = if (enabled) "Push device registered." else "Device saved. Backend FCM is disabled."
                onDone?.invoke(status)
            } catch (error: Exception) {
                onDone?.invoke(error.message ?: "Device registration failed.")
            }
        }
    }

    private fun appVersionName(context: Context): String {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        return info.versionName ?: "1.0"
    }
}
