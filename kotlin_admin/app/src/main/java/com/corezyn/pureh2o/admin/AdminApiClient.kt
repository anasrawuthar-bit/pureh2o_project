package com.corezyn.pureh2o.admin

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import com.google.firebase.messaging.FirebaseMessaging
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.util.concurrent.Executors

object AdminApiClient {
    private var baseUrl: String = ""
    private var authToken: String? = null
    private val executor = Executors.newFixedThreadPool(4)
    private val mainHandler = Handler(Looper.getMainLooper())
    private lateinit var preferences: android.content.SharedPreferences
    private var serviceCache: List<ServiceJobModel>? = null
    private var serviceRequest = 0

    fun normalizeServerUrl(url: String): String {
        val cleaned = url.trim().trimEnd('/')
        if (cleaned.isBlank()) return ""
        return if (cleaned.startsWith("http://", ignoreCase = true) ||
            cleaned.startsWith("https://", ignoreCase = true)
        ) {
            cleaned
        } else {
            "http://$cleaned"
        }
    }

    fun init(context: Context) {
        val prefs = context.getSharedPreferences("pureh2o_admin_prefs", Context.MODE_PRIVATE)
        preferences = prefs
        baseUrl = normalizeServerUrl(prefs.getString("server_base_url", null).orEmpty().ifBlank { "https://pureh20.in" })
        authToken = prefs.getString("auth_token", null)
        serviceCache = if (authToken == null) null else runCatching {
            prefs.getString("service_cache", null)?.let(::decodeServices)
        }.getOrNull()
    }

    fun setServerUrl(context: Context, url: String) {
        val normalized = normalizeServerUrl(url)
        if (baseUrl != normalized) setToken(context, null)
        baseUrl = normalized
        context.getSharedPreferences("pureh2o_admin_prefs", Context.MODE_PRIVATE)
            .edit()
            .putString("server_base_url", baseUrl)
            .apply()
    }

    fun hasServerUrl(): Boolean = baseUrl.isNotBlank()

    fun getServerUrl(): String = baseUrl

    fun setToken(context: Context, token: String?) {
        val changed = authToken != token || token == null
        if (changed) {
            serviceCache = null
            serviceRequest++
        }
        authToken = token
        context.getSharedPreferences("pureh2o_admin_prefs", Context.MODE_PRIVATE)
            .edit()
            .putString("auth_token", token)
            .apply { if (changed) remove("service_cache") }
            .apply()
    }

    fun getToken(): String? = authToken

    fun isAuthenticated(): Boolean = !authToken.isNullOrEmpty()

    fun parseErrorMessage(raw: String?, responseCode: Int): String {
        if (responseCode in 500..599) return "The server is temporarily unavailable. Try again in a moment."
        if (responseCode == 429) return "Too many requests. Wait a moment and try again."
        if (raw.isNullOrBlank()) {
            return when (responseCode) {
                401, 403 -> "Unauthorized. Please check your credentials or login again."
                404 -> "Requested resource not found on server."
                in 500..599 -> "Server is currently experiencing issues. Please try again later."
                else -> "Request failed with code $responseCode"
            }
        }
        val trimmed = raw.trim()
        return try {
            if (trimmed.startsWith("{")) {
                val json = JSONObject(trimmed)
                when {
                    json.has("detail") -> json.getString("detail")
                    json.has("error") -> json.getString("error")
                    json.has("message") -> json.getString("message")
                    json.has("non_field_errors") -> {
                        val arr = json.getJSONArray("non_field_errors")
                        if (arr.length() > 0) arr.getString(0) else "Validation error"
                    }
                    else -> {
                        val firstKey = json.keys().asSequence().firstOrNull()
                        if (firstKey != null) {
                            val v = json.get(firstKey)
                            val msg = if (v is JSONArray && v.length() > 0) v.getString(0) else v.toString()
                            "$firstKey: $msg"
                        } else "An unexpected error occurred."
                    }
                }
            } else if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
                val arr = JSONArray(trimmed)
                if (arr.length() > 0) arr.getString(0) else "Error occurred."
            } else {
                if (trimmed.length < 160) trimmed else "Server error ($responseCode)"
            }
        } catch (_: Exception) {
            "Server error ($responseCode)"
        }
    }

    private fun handleNetworkException(e: Exception): String {
        return when (e) {
            is SocketTimeoutException -> "Connection timed out. Please check your network connection."
            is UnknownHostException -> "Server address could not be resolved. Verify server IP/URL."
            is ConnectException -> "Unable to connect to server. Ensure PureH2O server is running."
            is org.json.JSONException -> "The server returned an unexpected response. Try again later."
            is javax.net.ssl.SSLException -> "Could not establish a secure connection. Check the server address."
            else -> "Could not complete the request. Try again."
        }
    }

    fun adminLogin(username: String, password: String, callback: (Boolean, String?, AdminUser?) -> Unit) {
        if (baseUrl.isBlank()) {
            mainHandler.post { callback(false, "Please enter the Server URL first.", null) }
            return
        }
        executor.execute {
            try {
                val url = URL("$baseUrl/api/auth/admin-login/")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "POST"
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("Accept", "application/json")
                conn.doOutput = true
                conn.connectTimeout = 8000
                conn.readTimeout = 8000

                val body = JSONObject().apply {
                    put("username", username)
                    put("password", password)
                    put("account_type", "admin")
                }

                OutputStreamWriter(conn.outputStream).use { it.write(body.toString()) }

                val responseCode = conn.responseCode
                val stream = if (responseCode in 200..299) conn.inputStream else conn.errorStream
                val responseStr = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
                val adminUser = if (responseCode in 200..299) AdminUser.fromJson(JSONObject(responseStr)) else null

                mainHandler.post {
                    if (adminUser != null) {
                        authToken = adminUser.token
                        callback(true, null, adminUser)
                    } else {
                        val error = parseErrorMessage(responseStr, responseCode)
                        callback(false, error, null)
                    }
                }
            } catch (e: Exception) {
                val err = handleNetworkException(e)
                mainHandler.post { callback(false, err, null) }
            }
        }
    }

    private fun decodeServices(raw: String): List<ServiceJobModel> {
        val array = JSONArray(raw)
        return List(array.length()) { ServiceJobModel.fromJson(array.getJSONObject(it)) }
    }

    fun cachedServices(status: String? = null): List<ServiceJobModel>? =
        serviceCache?.let { jobs ->
            if (status.isNullOrEmpty() || status == "all") jobs else jobs.filter { it.status == status }
        }

    fun fetchServices(status: String? = null, callback: (Boolean, String?, List<ServiceJobModel>) -> Unit) {
        val server = baseUrl
        val token = authToken
        val request = ++serviceRequest
        executor.execute {
            try {
                val url = URL("$server/api/services/")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "GET"
                conn.setRequestProperty("Accept", "application/json")
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                token?.let { conn.setRequestProperty("Authorization", "Token $it") }

                val responseCode = conn.responseCode
                val stream = if (responseCode in 200..299) conn.inputStream else conn.errorStream
                val responseStr = stream?.bufferedReader()?.use { it.readText() }.orEmpty()

                val jobs = if (responseCode in 200..299) decodeServices(responseStr) else null
                mainHandler.post {
                    if (token != authToken || server != baseUrl) return@post
                    if (responseCode in 200..299) {
                        if (request == serviceRequest) {
                            serviceCache = jobs
                            preferences.edit().putString("service_cache", responseStr).apply()
                        }
                        callback(true, null, cachedServices(status) ?: jobs.orEmpty().filter {
                            status.isNullOrEmpty() || status == "all" || it.status == status
                        })
                    } else {
                        if (request == serviceRequest && responseCode in listOf(401, 403)) {
                            serviceCache = null
                            preferences.edit().remove("service_cache").apply()
                        }
                        val err = parseErrorMessage(responseStr, responseCode)
                        callback(false, err, emptyList())
                    }
                }
            } catch (e: Exception) {
                val err = handleNetworkException(e)
                mainHandler.post { callback(false, err, emptyList()) }
            }
        }
    }

    fun updateServiceJob(
        serviceId: Int,
        status: String,
        callback: (Boolean, String?) -> Unit
    ) {
        executor.execute {
            try {
                val url = URL("$baseUrl/api/services/$serviceId/")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "PATCH"
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("Accept", "application/json")
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                authToken?.let { conn.setRequestProperty("Authorization", "Token $it") }
                conn.doOutput = true

                val payload = JSONObject().apply {
                    put("status", status)
                }

                OutputStreamWriter(conn.outputStream).use { it.write(payload.toString()) }

                val responseCode = conn.responseCode
                val stream = if (responseCode in 200..299) conn.inputStream else conn.errorStream
                val responseStr = stream?.bufferedReader()?.use { it.readText() }.orEmpty()

                mainHandler.post {
                    if (responseCode in 200..299) {
                        callback(true, null)
                    } else {
                        val err = parseErrorMessage(responseStr, responseCode)
                        callback(false, err)
                    }
                }
            } catch (e: Exception) {
                val err = handleNetworkException(e)
                mainHandler.post { callback(false, err) }
            }
        }
    }

    fun fetchTechnicians(callback: (Boolean, String?, List<TechnicianModel>) -> Unit) {
        executor.execute {
            try {
                val url = URL("$baseUrl/api/technicians/")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "GET"
                conn.setRequestProperty("Accept", "application/json")
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                authToken?.let { conn.setRequestProperty("Authorization", "Token $it") }

                val responseCode = conn.responseCode
                val stream = if (responseCode in 200..299) conn.inputStream else conn.errorStream
                val responseStr = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
                val list = if (responseCode in 200..299) {
                    val array = JSONArray(responseStr)
                    List(array.length()) { TechnicianModel.fromJson(array.getJSONObject(it)) }
                } else null

                mainHandler.post {
                    if (list != null) {
                        callback(true, null, list)
                    } else {
                        val err = parseErrorMessage(responseStr, responseCode)
                        callback(false, err, emptyList())
                    }
                }
            } catch (e: Exception) {
                val err = handleNetworkException(e)
                mainHandler.post { callback(false, err, emptyList()) }
            }
        }
    }

    fun checkAppVersion(callback: (Boolean, AppVersionInfo?) -> Unit) {
        if (baseUrl.isBlank()) {
            mainHandler.post { callback(false, null) }
            return
        }
        executor.execute {
            try {
                val url = URL("$baseUrl/api/auth/app/version/")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "GET"
                conn.setRequestProperty("Accept", "application/json")
                conn.connectTimeout = 6000
                conn.readTimeout = 6000

                val responseStr = BufferedReader(InputStreamReader(conn.inputStream)).use { it.readText() }
                val root = JSONObject(responseStr)
                val adminObj = root.optJSONObject("admin_app")
                if (adminObj != null) {
                    val info = AppVersionInfo(
                        latestVersion = adminObj.optString("latest_version", "1.0.0"),
                        latestVersionCode = adminObj.optInt("latest_version_code", 1),
                        minSupportedVersionCode = adminObj.optInt("min_supported_version_code", 1),
                        apkDownloadUrl = adminObj.optString("apk_download_url", ""),
                        releaseNotes = adminObj.optString("release_notes", ""),
                        isMandatory = adminObj.optBoolean("is_mandatory_update", false)
                    )
                    mainHandler.post { callback(true, info) }
                } else {
                    mainHandler.post { callback(false, null) }
                }
            } catch (e: Exception) {
                mainHandler.post { callback(false, null) }
            }
        }
    }

    fun registerCurrentDevice(context: Context) {
        init(context.applicationContext)
        if (baseUrl.isBlank() || authToken.isNullOrBlank()) return
        FirebaseMessaging.getInstance().token
            .addOnSuccessListener { token ->
                registerDeviceToken(context.applicationContext, token)
            }
    }

    fun registerDeviceToken(context: Context, fcmToken: String) {
        executor.execute {
            try {
                init(context.applicationContext)
                if (baseUrl.isBlank() || authToken.isNullOrBlank() || fcmToken.isBlank()) return@execute
                val appVersion = runCatching {
                    context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "1.0.0"
                }.getOrDefault("1.0.0")
                val url = URL("$baseUrl/api/notifications/devices/register/")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "POST"
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("Accept", "application/json")
                conn.setRequestProperty("Authorization", "Token $authToken")
                conn.doOutput = true
                conn.connectTimeout = 8000
                conn.readTimeout = 8000

                val body = JSONObject().apply {
                    put("token", fcmToken)
                    put("platform", "android")
                    put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}")
                    put("app_version", appVersion)
                }
                OutputStreamWriter(conn.outputStream).use { it.write(body.toString()) }
                conn.responseCode
            } catch (_: Exception) {
            }
        }
    }
}
