package com.corezyn.pureh2o

import android.content.Context
import android.net.Uri
import androidx.core.content.edit
import org.json.JSONArray
import org.json.JSONObject
import java.io.DataOutputStream
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
object ApiClient {
    var BASE_URL = ""

    private const val PREFS = "pure_h2o_session"
    private const val KEY_SERVER_BASE_URL = "server_base_url"
    private const val KEY_AUTH_TOKEN = "auth_token"
    private const val KEY_USERNAME = "username"
    private const val KEY_ROLE = "role"
    private const val KEY_DASHBOARD_SNAPSHOT = "dashboard_snapshot"

    fun normalizeServerUrl(url: String): String {
        val cleaned = url.trim()
        if (cleaned.isBlank()) return ""
        val withScheme = if (cleaned.startsWith("http://", ignoreCase = true) ||
            cleaned.startsWith("https://", ignoreCase = true)
        ) {
            cleaned
        } else {
            "http://$cleaned"
        }
        return if (withScheme.endsWith("/")) withScheme else "$withScheme/"
    }

    fun init(context: Context) {
        val saved = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_SERVER_BASE_URL, null)
        BASE_URL = if (!saved.isNullOrBlank()) normalizeServerUrl(saved) else "https://pureh20.in/"
    }

    fun setServerUrl(context: Context, url: String) {
        val normalized = normalizeServerUrl(url)
        BASE_URL = normalized
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putString(KEY_SERVER_BASE_URL, normalized)
        }
    }

    fun hasServerUrl(): Boolean = BASE_URL.isNotBlank()

    fun serverUrl(): String = BASE_URL

    fun saveSession(context: Context, token: String, username: String, role: String = "client") {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            if (authToken(context) != token) remove(KEY_DASHBOARD_SNAPSHOT)
            putString(KEY_AUTH_TOKEN, token)
            putString(KEY_USERNAME, username)
            putString(KEY_ROLE, role)
        }
    }

    fun authToken(context: Context): String? {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_AUTH_TOKEN, null)
    }

    fun username(context: Context): String {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_USERNAME, "Client") ?: "Client"
    }

    fun userRole(context: Context): String {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_ROLE, "client") ?: "client"
    }

    fun clearSession(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            clear()
        }
    }

    fun saveDashboardSnapshot(context: Context, snapshot: JSONObject) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putString(KEY_DASHBOARD_SNAPSHOT, snapshot.toString())
        }
    }

    fun dashboardSnapshot(context: Context): JSONObject? = runCatching {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_DASHBOARD_SNAPSHOT, null)?.let(::JSONObject)
    }.getOrNull()

    fun saveUsername(context: Context, username: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit {
            putString(KEY_USERNAME, username)
        }
    }

    fun checkAppVersion(): JSONObject {
        return getJson("api/auth/app/version/", null)
    }

    fun login(phone: String, password: String = ""): JSONObject {
        return postJson(
            endpoint = "api/auth/customer-login/",
            body = JSONObject()
                .put("phone", phone),
            authToken = null,
        )
    }

    fun register(
        username: String,
        email: String,
        password: String = "",
        phone: String,
        address: String,
    ): JSONObject {
        val body = JSONObject()
            .put("username", username)
            .put("email", email)
            .put("phone", phone)
            .put("address", address)
        if (password.isNotBlank()) {
            body.put("password", password)
        }
        return postJson(
            endpoint = "api/auth/register/",
            body = body,
            authToken = null,
        )
    }

    fun dashboard(context: Context, daysFilter: Int? = null): JSONObject {
        val endpoint = if (daysFilter == null) {
            "api/auth/dashboard/"
        } else {
            "api/auth/dashboard/?days=$daysFilter"
        }
        return getJson(endpoint, requireToken(context))
    }

    fun adminClients(context: Context): JSONArray {
        return requestJsonArray("GET", "api/auth/admin/clients/", null, requireToken(context))
    }

    fun createAdminClient(
        context: Context,
        username: String,
        email: String,
        password: String = "",
        phone: String,
        address: String,
        location: String,
    ): JSONObject {
        val body = JSONObject()
            .put("username", username)
            .put("email", email)
            .put("phone", phone)
            .put("address", address)
            .put("location", location)
        if (password.isNotBlank()) {
            body.put("password", password)
        }
        return postJson(
            endpoint = "api/auth/admin/clients/create/",
            body = body,
            authToken = requireToken(context),
        )
    }

    fun adminReports(context: Context): JSONObject {
        return getJson("api/auth/admin/reports/", requireToken(context))
    }

    fun sendAdminSpareReminders(
        context: Context,
        selectedAlertKeys: JSONArray,
        daysFilter: Int,
    ): JSONObject {
        return postJson(
            endpoint = "api/auth/admin/spare-reminders/send/",
            body = JSONObject()
                .put("selected_alert_keys", selectedAlertKeys)
                .put("days", daysFilter),
            authToken = requireToken(context),
        )
    }

    fun profile(context: Context): JSONObject {
        return getJson("api/auth/profile/", requireToken(context))
    }

    fun supportContact(context: Context): JSONObject {
        return requestJsonObject("GET", "api/auth/support/contact/", null, authToken(context))
    }

    fun logSupportCall(
        context: Context,
        phone: String,
        sourceScreen: String,
        note: String,
    ): JSONObject {
        return postJson(
            endpoint = "api/auth/support/call/",
            body = JSONObject()
                .put("action", "call_now")
                .put("phone_number", phone)
                .put("source_screen", sourceScreen)
                .put("note", note),
            authToken = requireToken(context),
        )
    }

    fun products(context: Context): JSONArray {
        return requestJsonArray("GET", "products/api/products/", null, requireToken(context))
    }

    fun spareTemplates(context: Context): JSONArray {
        return requestJsonArray("GET", "products/api/spare-templates/", null, requireToken(context))
    }

    fun createSpareTemplate(
        context: Context,
        name: String,
        duration: String,
        durationDays: Int,
    ): JSONObject {
        return postJson(
            endpoint = "products/api/spare-templates/",
            body = JSONObject()
                .put("name", name)
                .put("duration", duration)
                .put("duration_days", durationDays),
            authToken = requireToken(context),
        )
    }

    fun createProduct(
        context: Context,
        name: String,
        description: String,
        imageUri: Uri?,
        spares: JSONArray,
    ): JSONObject {
        val boundary = "PureH2O-${UUID.randomUUID()}"
        val token = requireToken(context)
        val connection = (URL(BASE_URL + "products/api/products/").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 20000
            readTimeout = 20000
            doOutput = true
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Authorization", "Token $token")
            setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        }

        DataOutputStream(connection.outputStream).use { output ->
            writeMultipartField(output, boundary, "name", name)
            writeMultipartField(output, boundary, "description", description)
            writeMultipartField(output, boundary, "spares_json", spares.toString())
            if (imageUri != null) {
                writeMultipartFile(context, output, boundary, "image", imageUri, "product")
            }
            output.writeBytes("--$boundary--\r\n")
            output.flush()
        }

        return JSONObject(readResponse(connection))
    }

    fun updateProductSpares(
        context: Context,
        productId: Int,
        name: String,
        description: String,
        spares: JSONArray,
    ): JSONObject {
        return requestJsonObject(
            method = "PATCH",
            endpoint = "products/api/products/$productId/",
            body = JSONObject()
                .put("name", name)
                .put("description", description)
                .put("spares", spares),
            authToken = requireToken(context),
        )
    }

    fun assignProduct(
        context: Context,
        clientId: Int,
        productId: Int,
        assignedDate: String,
        warrantyEnabled: Boolean = false,
        warrantyStartDate: String = assignedDate,
        warrantyPeriodValue: Int = 1,
        warrantyPeriodUnit: String = "years",
        replaceCurrent: Boolean = false,
    ): JSONObject {
        val payload = JSONObject()
            .put("product_id", productId)
            .put("assigned_date", assignedDate)
            .put("warranty_enabled", warrantyEnabled)
            .put("replace_current", replaceCurrent)
        if (warrantyEnabled) {
            payload
                .put("warranty_start_date", warrantyStartDate)
                .put("warranty_period_value", warrantyPeriodValue)
                .put("warranty_period_unit", warrantyPeriodUnit)
        }
        return postJson(
            endpoint = "api/auth/admin/clients/$clientId/assign-product/",
            body = payload,
            authToken = requireToken(context),
        )
    }

    fun removeAssignment(
        context: Context,
        clientId: Int,
        assignmentId: Int,
    ): JSONObject {
        return postJson(
            endpoint = "api/auth/admin/clients/$clientId/remove-assignment/",
            body = JSONObject().put("assignment_id", assignmentId),
            authToken = requireToken(context),
        )
    }

    fun updateAdminClient(
        context: Context,
        clientId: Int,
        username: String,
        email: String,
        phone: String,
        address: String,
        location: String,
    ): JSONObject {
        return requestJsonObject(
            method = "PATCH",
            endpoint = "api/auth/admin/clients/$clientId/update/",
            body = JSONObject()
                .put("username", username)
                .put("email", email)
                .put("phone", phone)
                .put("address", address)
                .put("location", location),
            authToken = requireToken(context),
        )
    }

    fun updateProfile(
        context: Context,
        username: String,
        email: String,
        phone: String,
        address: String,
        location: String,
        spareAlertLeadDays: Int,
    ): JSONObject {
        return putJson(
            endpoint = "api/auth/profile/update/",
            body = JSONObject()
                .put("username", username)
                .put("email", email)
                .put("phone", phone)
                .put("address", address)
                .put("location", location)
                .put("spare_alert_lead_days", spareAlertLeadDays),
            authToken = requireToken(context),
        )
    }

    fun uploadProfilePhoto(context: Context, imageUri: Uri): JSONObject {
        val boundary = "PureH2O-${UUID.randomUUID()}"
        val token = requireToken(context)
        val connection = (URL(BASE_URL + "api/auth/profile/photo/").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 20000
            readTimeout = 20000
            doOutput = true
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Authorization", "Token $token")
            setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        }

        DataOutputStream(connection.outputStream).use { output ->
            writeMultipartFile(context, output, boundary, "logo", imageUri, "profile_photo")
            output.writeBytes("--$boundary--\r\n")
            output.flush()
        }

        return JSONObject(readResponse(connection))
    }

    fun maintenanceInfo(context: Context, clientProductId: Int): JSONObject {
        return getJson("api/client-products/$clientProductId/maintenance_info/", requireToken(context))
    }

    fun notifications(context: Context): JSONObject {
        val array = requestJsonArray("GET", "api/notifications/", null, requireToken(context))
        return JSONObject().put("notifications", array)
    }

    fun markAllNotificationsRead(context: Context): JSONObject {
        return postJson(
            endpoint = "api/notifications/mark_all_read/",
            body = JSONObject(),
            authToken = requireToken(context),
        )
    }

    fun clearAllNotifications(context: Context): JSONObject {
        return requestJsonObject("DELETE", "api/notifications/clear_all/", null, requireToken(context))
    }

    fun markNotificationRead(context: Context, notificationId: Int): JSONObject {
        return postJson(
            endpoint = "api/notifications/$notificationId/mark_read/",
            body = JSONObject(),
            authToken = requireToken(context),
        )
    }

    fun respondSpare(
        context: Context,
        clientProductId: Int,
        spareId: Int,
        action: String,
        note: String,
        replacementDate: String = "",
    ): JSONObject {
        val body = JSONObject()
            .put("action", action)
            .put("note", note)
        if (replacementDate.isNotBlank()) {
            body.put("replacement_date", replacementDate)
        }
        return postJson(
            endpoint = "api/client-products/$clientProductId/spares/$spareId/respond/",
            body = body,
            authToken = requireToken(context),
        )
    }

    fun registerDevice(
        context: Context,
        fcmToken: String,
        deviceName: String,
        appVersion: String,
    ): JSONObject {
        return postJson(
            endpoint = "api/devices/register/",
            body = JSONObject()
                .put("token", fcmToken)
                .put("platform", "android")
                .put("device_name", deviceName)
                .put("app_version", appVersion),
            authToken = requireToken(context),
        )
    }

    private fun requireToken(context: Context): String {
        return authToken(context) ?: throw IllegalStateException("Please login again.")
    }

    private fun getJson(endpoint: String, authToken: String?): JSONObject {
        return requestJsonObject("GET", endpoint, null, authToken)
    }

    private fun postJson(endpoint: String, body: JSONObject, authToken: String?): JSONObject {
        return requestJsonObject("POST", endpoint, body, authToken)
    }

    private fun putJson(endpoint: String, body: JSONObject, authToken: String?): JSONObject {
        return requestJsonObject("PUT", endpoint, body, authToken)
    }

    fun absoluteUrl(path: String): String {
        val cleaned = path.trim()
        if (cleaned.startsWith("http://") || cleaned.startsWith("https://")) {
            return cleaned
        }
        if (BASE_URL.isBlank()) {
            throw IllegalStateException("Please enter the Server URL first.")
        }
        if (cleaned.startsWith("/")) {
            return BASE_URL.trimEnd('/') + cleaned
        }
        return BASE_URL.trimEnd('/') + "/" + cleaned
    }

    private fun requestJsonObject(
        method: String,
        endpoint: String,
        body: JSONObject?,
        authToken: String?,
    ): JSONObject {
        val response = request(method, endpoint, body, authToken)
        return JSONObject(response)
    }

    private fun requestJsonArray(
        method: String,
        endpoint: String,
        body: JSONObject?,
        authToken: String?,
    ) = org.json.JSONArray(request(method, endpoint, body, authToken))

    fun parseErrorMessage(raw: String?, fallback: String = "Something went wrong. Please try again."): String {
        if (raw.isNullOrBlank()) return fallback
        return try {
            val trimmed = raw.trim()
            if (trimmed.startsWith("{")) {
                val json = JSONObject(trimmed)
                when {
                    json.has("detail") -> json.getString("detail")
                    json.has("error") -> json.getString("error")
                    json.has("message") -> json.getString("message")
                    json.has("non_field_errors") -> {
                        val arr = json.getJSONArray("non_field_errors")
                        if (arr.length() > 0) arr.getString(0) else fallback
                    }
                    json.has("phone") -> {
                        val v = json.get("phone")
                        if (v is JSONArray && v.length() > 0) v.getString(0) else v.toString()
                    }
                    json.has("username") -> {
                        val v = json.get("username")
                        if (v is JSONArray && v.length() > 0) v.getString(0) else v.toString()
                    }
                    json.has("email") -> {
                        val v = json.get("email")
                        if (v is JSONArray && v.length() > 0) v.getString(0) else v.toString()
                    }
                    else -> {
                        val firstKey = json.keys().asSequence().firstOrNull()
                        if (firstKey != null) {
                            val v = json.get(firstKey)
                            if (v is JSONArray && v.length() > 0) v.getString(0) else v.toString()
                        } else fallback
                    }
                }
            } else if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
                val arr = JSONArray(trimmed)
                if (arr.length() > 0) arr.getString(0) else fallback
            } else {
                if (trimmed.length < 160) trimmed else fallback
            }
        } catch (_: Exception) {
            if (raw.length < 160) raw else fallback
        }
    }

    private fun request(
        method: String,
        endpoint: String,
        body: JSONObject?,
        authToken: String?,
    ): String {
        val targetUrl = absoluteUrl(endpoint)
        val connection = try {
            (URL(targetUrl).openConnection() as HttpURLConnection).apply {
                requestMethod = method
                connectTimeout = 15000
                readTimeout = 15000
                setRequestProperty("Accept", "application/json")
                setRequestProperty("Content-Type", "application/json")
                if (!authToken.isNullOrBlank()) {
                    setRequestProperty("Authorization", "Token $authToken")
                }
                if (body != null) {
                    doOutput = true
                }
            }
        } catch (e: Exception) {
            throw IllegalStateException("Cannot connect to server at $BASE_URL: ${e.localizedMessage ?: e.javaClass.simpleName}")
        }

        if (body != null) {
            try {
                OutputStreamWriter(connection.outputStream).use { writer ->
                    writer.write(body.toString())
                }
            } catch (e: Exception) {
                throw IllegalStateException("Failed to send data to server at $BASE_URL: ${e.localizedMessage ?: e.javaClass.simpleName}")
            }
        }

        return readResponse(connection)
    }

    private fun readResponse(connection: HttpURLConnection): String {
        try {
            val code = connection.responseCode
            if (code in 200..299) return connection.inputStream.bufferedReader().use { it.readText() }
            val body = connection.errorStream?.bufferedReader()?.use { it.readText() }
            val message = when (code) {
                401 -> "Your session has expired. Sign in again."
                403 -> parseErrorMessage(body, "You don’t have access to this action.")
                404 -> "This item is no longer available."
                429 -> "Too many requests. Wait a moment and try again."
                in 500..599 -> "The server is temporarily unavailable. Try again in a moment."
                else -> parseErrorMessage(body, "The request could not be completed. Try again.")
            }
            throw IllegalStateException(message)
        } finally {
            connection.disconnect()
        }
    }

    private fun writeMultipartField(
        output: DataOutputStream,
        boundary: String,
        name: String,
        value: String,
    ) {
        output.writeBytes("--$boundary\r\n")
        output.writeBytes("Content-Disposition: form-data; name=\"$name\"\r\n\r\n")
        output.writeBytes(value)
        output.writeBytes("\r\n")
    }

    private fun writeMultipartFile(
        context: Context,
        output: DataOutputStream,
        boundary: String,
        fieldName: String,
        imageUri: Uri,
        fallbackName: String,
    ) {
        val resolver = context.contentResolver
        val mimeType = resolver.getType(imageUri) ?: "image/jpeg"
        val extension = mimeType.substringAfter('/', "jpg")
        val fileName = "$fallbackName.$extension"
        output.writeBytes("--$boundary\r\n")
        output.writeBytes(
            "Content-Disposition: form-data; name=\"$fieldName\"; filename=\"$fileName\"\r\n",
        )
        output.writeBytes("Content-Type: $mimeType\r\n\r\n")
        resolver.openInputStream(imageUri)?.use { input ->
            input.copyTo(output)
        } ?: throw IllegalStateException("Unable to open selected image.")
        output.writeBytes("\r\n")
    }
}
