package com.corezyn.pureh2o.admin

import org.json.JSONObject

data class AdminUser(
    val id: Int,
    val username: String,
    val email: String,
    val phone: String,
    val role: String,
    val token: String
) {
    companion object {
        fun fromJson(json: JSONObject): AdminUser {
            val userObj = json.optJSONObject("user") ?: json
            return AdminUser(
                id = userObj.optInt("id", 0),
                username = userObj.optString("username", ""),
                email = userObj.optString("email", ""),
                phone = userObj.optString("phone", ""),
                role = userObj.optString("role", "admin"),
                token = json.optString("token", "")
            )
        }
    }
}

data class ServiceJobModel(
    val id: Int,
    val clientId: Int,
    val clientName: String,
    val productName: String,
    val technicianId: Int?,
    val technicianName: String,
    val serviceType: String,
    val serviceTypeDisplay: String,
    val status: String,
    val statusDisplay: String,
    val amount: Double,
    val paymentMethod: String,
    val paymentStatus: String,
    val workNotes: String,
    val clientComplaint: String,
    val scheduledDate: String
) {
    companion object {
        fun fromJson(json: JSONObject): ServiceJobModel {
            return ServiceJobModel(
                id = json.optInt("id", 0),
                clientId = json.optInt("client", 0),
                clientName = json.optString("client_name", "Client"),
                productName = json.optString("product_name", "Water Purifier"),
                technicianId = if (json.isNull("technician")) null else json.optInt("technician"),
                technicianName = json.optString("technician_name", "Unassigned"),
                serviceType = json.optString("service_type", "filter_change"),
                serviceTypeDisplay = json.optString("service_type_display", "Filter Change"),
                status = json.optString("status", "pending"),
                statusDisplay = json.optString("status_display", "Scheduled"),
                amount = json.optDouble("amount", 0.0),
                paymentMethod = json.optString("payment_method", "cash"),
                paymentStatus = json.optString("payment_status", "pending"),
                workNotes = json.optString("work_notes", ""),
                clientComplaint = json.optString("client_complaint", ""),
                scheduledDate = json.optString("scheduled_date", "")
            )
        }
    }
}

data class TechnicianModel(
    val id: Int,
    val name: String,
    val phone: String,
    val email: String,
    val skills: String,
    val isActive: Boolean
) {
    companion object {
        fun fromJson(json: JSONObject): TechnicianModel {
            return TechnicianModel(
                id = json.optInt("id", 0),
                name = json.optString("name", ""),
                phone = json.optString("phone", ""),
                email = json.optString("email", ""),
                skills = json.optString("skills", "Water Purifier Technician"),
                isActive = json.optBoolean("is_active", true)
            )
        }
    }
}

data class AppVersionInfo(
    val latestVersion: String,
    val latestVersionCode: Int,
    val minSupportedVersionCode: Int,
    val apkDownloadUrl: String,
    val releaseNotes: String,
    val isMandatory: Boolean
)
