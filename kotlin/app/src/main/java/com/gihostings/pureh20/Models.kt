package com.gihostings.pureh20

import org.json.JSONArray
import org.json.JSONObject

data class User(
    val id: Int,
    val username: String,
    val email: String,
    val role: String,
    val phone: String,
    val address: String,
    val location: String,
    val logo: String?,
    val isApproved: Boolean,
    val spareAlertLeadDays: Int
) {
    companion object {
        fun fromJson(json: JSONObject) = User(
            id = json.optInt("id"),
            username = json.optString("username"),
            email = json.optString("email"),
            role = json.optString("role", "client"),
            phone = json.optString("phone"),
            address = json.optString("address"),
            location = json.optString("location"),
            logo = json.optString("logo").takeIf { it.isNotBlank() },
            isApproved = json.optBoolean("is_approved"),
            spareAlertLeadDays = json.optInt("spare_alert_lead_days", 30)
        )
    }
}

data class Product(
    val id: Int,
    val name: String,
    val description: String,
    val image: String,
    val spares: List<Spare> = emptyList()
) {
    companion object {
        fun fromJson(json: JSONObject): Product {
            val sparesArray = json.optJSONArray("spares")
            val sparesList = mutableListOf<Spare>()
            if (sparesArray != null) {
                for (i in 0 until sparesArray.length()) {
                    sparesList.add(Spare.fromJson(sparesArray.getJSONObject(i)))
                }
            }
            return Product(
                id = json.optInt("id"),
                name = json.optString("name"),
                description = json.optString("description"),
                image = json.optString("image"),
                spares = sparesList
            )
        }
    }
}

data class Spare(
    val id: Int,
    val name: String,
    val duration: String,
    val durationDays: Int
) {
    companion object {
        fun fromJson(json: JSONObject) = Spare(
            id = json.optInt("id"),
            name = json.optString("name"),
            duration = json.optString("duration"),
            durationDays = json.optInt("duration_days")
        )
    }
}

data class ClientProduct(
    val id: Int,
    val product: Product,
    val assignedDate: String,
    val hasWarranty: Boolean,
    val isWarrantyActive: Boolean,
    val warrantyEndDate: String?,
    val warrantyPeriodLabel: String?,
    val warrantyStatusLabel: String?
) {
    companion object {
        fun fromJson(json: JSONObject) = ClientProduct(
            id = json.optInt("id"),
            product = Product.fromJson(json.getJSONObject("product")),
            assignedDate = json.optString("assigned_date"),
            hasWarranty = json.optBoolean("has_warranty"),
            isWarrantyActive = json.optBoolean("is_warranty_active", json.optBoolean("has_warranty")),
            warrantyEndDate = json.optString("warranty_end_date").takeIf { it.isNotBlank() },
            warrantyPeriodLabel = json.optString("warranty_period_label").takeIf { it.isNotBlank() },
            warrantyStatusLabel = json.optString("warranty_status_label").takeIf { it.isNotBlank() }
        )
    }
}

data class SpareInfo(
    val spareId: Int,
    val name: String,
    val duration: String,
    val daysLeft: Int,
    val actualDaysLeft: Int,
    val dueDate: String,
    val clientResponse: String,
    val responseNote: String,
    val progressPercent: Int,
    val dueSoon: Boolean,
    val history: List<SpareHistoryEntry> = emptyList()
) {
    companion object {
        fun fromJson(json: JSONObject): SpareInfo {
            val historyArray = json.optJSONArray("history")
            val historyList = mutableListOf<SpareHistoryEntry>()
            if (historyArray != null) {
                for (i in 0 until historyArray.length()) {
                    historyList.add(SpareHistoryEntry.fromJson(historyArray.getJSONObject(i)))
                }
            }
            return SpareInfo(
                spareId = json.optInt("spare_id"),
                name = json.optString("spare_name", json.optString("name")),
                duration = json.optString("duration"),
                daysLeft = json.optInt("days_left"),
                actualDaysLeft = json.optInt("actual_days_left", json.optInt("days_left")),
                dueDate = json.optString("next_change"),
                clientResponse = json.optString("client_response"),
                responseNote = json.optString("response_note"),
                progressPercent = json.optInt("progress_percent"),
                dueSoon = json.optBoolean("due_soon"),
                history = historyList
            )
        }
    }
}

data class SpareHistoryEntry(
    val id: Int,
    val action: String,
    val actor: String,
    val previousDueDate: String?,
    val newDueDate: String?,
    val note: String,
    val createdAt: String
) {
    companion object {
        fun fromJson(json: JSONObject) = SpareHistoryEntry(
            id = json.optInt("id"),
            action = json.optString("action"),
            actor = json.optString("actor_username", json.optString("actor", "System")),
            previousDueDate = json.optString("previous_due_date").takeIf { it.isNotBlank() },
            newDueDate = json.optString("new_due_date").takeIf { it.isNotBlank() },
            note = json.optString("note"),
            createdAt = json.optString("created_at")
        )
    }
}

data class Notification(
    val id: Int,
    val title: String,
    val message: String,
    val type: String,
    val isRead: Boolean,
    val createdAt: String
) {
    companion object {
        fun fromJson(json: JSONObject) = Notification(
            id = json.optInt("id"),
            title = json.optString("title"),
            message = json.optString("message"),
            type = json.optString("notification_type", "update"),
            isRead = json.optBoolean("is_read"),
            createdAt = json.optString("created_at")
        )
    }
}

data class DashboardSnapshot(
    val userRole: String,
    val products: List<ClientProduct> = emptyList(),
    val spareAlerts: List<SpareAlert> = emptyList(),
    val totalClients: Int = 0,
    val pendingClients: Int = 0,
    val assignedClients: Int = 0,
    val totalProducts: Int = 0,
    val maintenanceDueSoon: Int = 0,
    val maintenanceOverdue: Int = 0
) {
    companion object {
        fun fromJson(json: JSONObject): DashboardSnapshot {
            val productsArray = json.optJSONArray("products")
            val productsList = mutableListOf<ClientProduct>()
            if (productsArray != null) {
                for (i in 0 until productsArray.length()) {
                    productsList.add(ClientProduct.fromJson(productsArray.getJSONObject(i)))
                }
            }

            val alertsArray = json.optJSONArray("spare_alerts")
            val alertsList = mutableListOf<SpareAlert>()
            if (alertsArray != null) {
                for (i in 0 until alertsArray.length()) {
                    alertsList.add(SpareAlert.fromJson(alertsArray.getJSONObject(i)))
                }
            }

            return DashboardSnapshot(
                userRole = json.optString("role"),
                products = productsList,
                spareAlerts = alertsList,
                totalClients = json.optInt("total_clients"),
                pendingClients = json.optInt("pending_clients"),
                assignedClients = json.optInt("assigned_clients"),
                totalProducts = json.optInt("total_products"),
                maintenanceDueSoon = json.optInt("maintenance_due_soon", json.optInt("spare_alert_due_soon")),
                maintenanceOverdue = json.optInt("maintenance_overdue", json.optInt("spare_alert_overdue"))
            )
        }
    }
}

data class SpareAlert(
    val clientProductId: Int,
    val spareId: Int,
    val spareName: String,
    val productName: String,
    val dueDate: String,
    val daysLeft: Int,
    val status: String
) {
    companion object {
        fun fromJson(json: JSONObject) = SpareAlert(
            clientProductId = json.optInt("client_product_id"),
            spareId = json.optInt("spare_id"),
            spareName = json.optString("spare_name"),
            productName = json.optString("product_name"),
            dueDate = json.optString("due_date"),
            daysLeft = json.optInt("days_left"),
            status = json.optString("status")
        )
    }
}
