package com.gihostings.pureh20

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.BitmapFactory
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.net.URL
import java.util.Locale
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity() {
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())
    private lateinit var root: LinearLayout
    private lateinit var scrollView: ScrollView
    private var currentScreen = SCREEN_LOGIN
    private var lastDashboard: JSONObject? = null
    private var lastNotifications: JSONArray? = null
    private var lastProfile: JSONObject? = null
    private var lastMaintenance: Map<Int, JSONObject> = emptyMap()
    private var currentProductId: Int? = null
    private var currentProductAssignment: JSONObject? = null
    private var isSilentRefreshRunning = false
    private var profilePhotoPickHandler: ((Uri) -> Unit)? = null
    private var pendingLocationResultHandler: ((String?) -> Unit)? = null
    private val realtimeRefreshRunnable = object : Runnable {
        override fun run() {
            refreshCurrentScreenSilently()
            mainHandler.postDelayed(this, REALTIME_REFRESH_MS)
        }
    }
    private data class DashboardSnapshot(
        val dashboard: JSONObject,
        val notifications: JSONArray,
        val profile: JSONObject,
        val maintenance: Map<Int, JSONObject>,
    )

    private val notificationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    private val locationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { permissions ->
            val granted = permissions[Manifest.permission.ACCESS_FINE_LOCATION] == true ||
                permissions[Manifest.permission.ACCESS_COARSE_LOCATION] == true
            if (granted) {
                readCurrentLocation { locationText ->
                    pendingLocationResultHandler?.invoke(locationText)
                    pendingLocationResultHandler = null
                }
            } else {
                pendingLocationResultHandler?.invoke(null)
                pendingLocationResultHandler = null
            }
        }

    private val profilePhotoPicker =
        registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
            uri?.let { profilePhotoPickHandler?.invoke(it) }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestNotificationPermission()
        window.statusBarColor = DeepWater
        window.navigationBarColor = PageBackground

        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(18), dp(20), dp(28))
        }
        scrollView = ScrollView(this).apply {
            setBackgroundColor(PageBackground)
            isFillViewport = true
            addView(root)
        }
        setContentView(scrollView)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                handleAppBack()
            }
        })

        if (ApiClient.authToken(this).isNullOrBlank()) {
            showLogin()
        } else {
            showDashboard()
        }
    }

    override fun onResume() {
        super.onResume()
        mainHandler.removeCallbacks(realtimeRefreshRunnable)
        mainHandler.postDelayed(realtimeRefreshRunnable, REALTIME_REFRESH_MS)
    }

    override fun onPause() {
        mainHandler.removeCallbacks(realtimeRefreshRunnable)
        super.onPause()
    }

    private fun showLogin() {
        currentScreen = SCREEN_LOGIN
        currentProductId = null
        currentProductAssignment = null
        root.removeAllViews()
        root.gravity = Gravity.CENTER_VERTICAL

        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(28))
            setPadding(dp(24), dp(28), dp(24), dp(28))
        }
        header.addView(logoView(dp(58)), LinearLayout.LayoutParams(dp(58), dp(58)).withEnd(dp(14)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label("Pure H2O", 32f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label("Client service dashboard", 15f, SoftAqua, Typeface.NORMAL).withTop(dp(6)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(18)))

        val form = card()
        form.addView(label("Sign in", 24f, Ink, Typeface.BOLD))
        form.addView(label("Use your approved client username and password.", 14f, Muted, Typeface.NORMAL).withTop(dp(4)))

        val loginInput = input("Username")
        val passwordInput = input("Password").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        val button = primaryButton("Login")
        val signupButton = secondaryButton("Create account")
        val progress = ProgressBar(this).apply { visibility = View.GONE }

        form.addView(loginInput, matchWrap().withTop(dp(18)))
        form.addView(passwordInput, matchWrap().withTop(dp(12)))
        form.addView(button, matchWrap().withTop(dp(16)))
        form.addView(signupButton, matchWrap().withTop(dp(10)))
        form.addView(progress, centerWrap().withTop(dp(12)))
        form.addView(status, matchWrap().withTop(dp(10)))
        root.addView(form)

        signupButton.setOnClickListener { showSignup() }

        button.setOnClickListener {
            val login = loginInput.text.toString().trim()
            val password = passwordInput.text.toString()
            if (login.isBlank() || password.isBlank()) {
                toast("Enter username and password.")
                return@setOnClickListener
            }

            progress.visibility = View.VISIBLE
            status.text = "Signing in..."
            button.isEnabled = false
            executor.execute {
                try {
                    val response = ApiClient.login(login, password)
                    val token = response.getString("token")
                    val user = response.getJSONObject("user")
                    ApiClient.saveSession(this, token, user.optString("username", login))
                    mainHandler.post {
                        progress.visibility = View.GONE
                        button.isEnabled = true
                        DeviceRegistrar.registerCurrentDevice(this) { message ->
                            mainHandler.post { toast(message) }
                        }
                        showDashboard()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        progress.visibility = View.GONE
                        button.isEnabled = true
                        status.text = error.loginMessage()
                    }
                }
            }
        }
    }

    private fun showSignup() {
        currentScreen = SCREEN_SIGNUP
        currentProductId = null
        currentProductAssignment = null
        root.removeAllViews()
        root.gravity = Gravity.CENTER_VERTICAL

        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(28))
            setPadding(dp(24), dp(26), dp(24), dp(26))
        }
        header.addView(logoView(dp(56)), LinearLayout.LayoutParams(dp(56), dp(56)).withEnd(dp(14)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label("Create Account", 30f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label("Register as a Pure H2O client", 15f, SoftAqua, Typeface.NORMAL).withTop(dp(6)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(18)))

        val form = card()
        val usernameInput = input("Client name")
        val emailInput = input("Email optional").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        }
        val phoneInput = input("Mobile number")
        val addressInput = input("Address").apply {
            setSingleLine(false)
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
        }
        val passwordInput = input("Password").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        val createButton = primaryButton("Submit signup")
        val backButton = secondaryButton("Back to login")
        val progress = ProgressBar(this).apply { visibility = View.GONE }

        form.addView(label("Signup", 24f, Ink, Typeface.BOLD))
        form.addView(label("Admin approval is required before login.", 14f, Muted, Typeface.NORMAL).withTop(dp(4)))
        form.addView(usernameInput, matchWrap().withTop(dp(18)))
        form.addView(emailInput, matchWrap().withTop(dp(12)))
        form.addView(phoneInput, matchWrap().withTop(dp(12)))
        form.addView(addressInput, matchWrap().withTop(dp(12)))
        form.addView(passwordInput, matchWrap().withTop(dp(12)))
        form.addView(createButton, matchWrap().withTop(dp(16)))
        form.addView(backButton, matchWrap().withTop(dp(10)))
        form.addView(progress, centerWrap().withTop(dp(12)))
        form.addView(status, matchWrap().withTop(dp(10)))
        root.addView(form)

        backButton.setOnClickListener { showLogin() }
        createButton.setOnClickListener {
            val username = usernameInput.text.toString().trim()
            val email = emailInput.text.toString().trim()
            val phone = phoneInput.text.toString().trim()
            val address = addressInput.text.toString().trim()
            val password = passwordInput.text.toString()

            if (username.isBlank() || phone.isBlank() || address.isBlank() || password.isBlank()) {
                status.text = "Name, phone, address, and password are required."
                return@setOnClickListener
            }

            progress.visibility = View.VISIBLE
            createButton.isEnabled = false
            backButton.isEnabled = false
            status.text = "Creating account..."
            executor.execute {
                try {
                    val response = ApiClient.register(username, email, password, phone, address)
                    val message = response.optString(
                        "message",
                        "Registration successful. Wait for admin approval.",
                    )
                    mainHandler.post {
                        progress.visibility = View.GONE
                        toast(message)
                        showLogin()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        progress.visibility = View.GONE
                        createButton.isEnabled = true
                        backButton.isEnabled = true
                        status.text = error.cleanMessage()
                    }
                }
            }
        }
    }

    private fun showDashboard() {
        currentScreen = SCREEN_LOADING
        currentProductId = null
        currentProductAssignment = null
        root.removeAllViews()
        root.gravity = Gravity.NO_GRAVITY
        header("Welcome, ${ApiClient.username(this)}", "Refreshing your service status")

        val loading = card()
        loading.addView(label("Loading dashboard", 19f, Ink, Typeface.BOLD))
        loading.addView(label("Checking products, spare alerts, and notifications.", 14f, Muted, Typeface.NORMAL).withTop(dp(4)))
        loading.addView(ProgressBar(this), centerWrap().withTop(dp(14)))
        root.addView(loading)

        executor.execute {
            try {
                val snapshot = loadDashboardSnapshot()
                mainHandler.post {
                    renderDashboard(
                        snapshot.dashboard,
                        snapshot.notifications,
                        snapshot.profile,
                        snapshot.maintenance,
                    )
                }
                DeviceRegistrar.registerCurrentDevice(this)
            } catch (error: Exception) {
                mainHandler.post { showError(error.cleanMessage()) }
            }
        }
    }

    private fun loadDashboardSnapshot(): DashboardSnapshot {
        val dashboard = ApiClient.dashboard(this)
        val notifications = ApiClient.notifications(this).getJSONArray("notifications")
        val profile = ApiClient.profile(this)
        val maintenance = loadMaintenanceInfo(dashboard.optJSONArray("products") ?: JSONArray())
        return DashboardSnapshot(dashboard, notifications, profile, maintenance)
    }

    private fun loadMaintenanceInfo(products: JSONArray): Map<Int, JSONObject> {
        val result = mutableMapOf<Int, JSONObject>()
        for (index in 0 until products.length()) {
            val assignment = products.getJSONObject(index)
            val assignmentId = assignment.optInt("id", 0)
            if (assignmentId > 0) {
                try {
                    result[assignmentId] = ApiClient.maintenanceInfo(this, assignmentId)
                } catch (_: Exception) {
                    // Keep the dashboard usable even if one assignment detail call fails.
                }
            }
        }
        return result
    }

    private fun renderDashboard(
        dashboard: JSONObject,
        notifications: JSONArray,
        profile: JSONObject,
        maintenance: Map<Int, JSONObject>,
    ) {
        currentScreen = SCREEN_DASHBOARD
        currentProductId = null
        currentProductAssignment = null
        lastDashboard = dashboard
        lastNotifications = notifications
        lastProfile = profile
        lastMaintenance = maintenance
        root.removeAllViews()
        root.gravity = Gravity.NO_GRAVITY

        val products = dashboard.optJSONArray("products") ?: JSONArray()
        val alerts = dashboard.optJSONArray("spare_alerts") ?: JSONArray()
        val unread = (0 until notifications.length()).count {
            !notifications.getJSONObject(it).optBoolean("is_read")
        }

        dashboardHeader(
            title = "Pure H2O",
            subtitle = "Hello ${ApiClient.username(this)}, here is your service overview",
            notifications = notifications,
            unread = unread,
            profile = profile,
        )
        statRow(
            Triple("Alerts", alerts.length().toString(), "Due"),
            Triple("Products", products.length().toString(), "Active"),
            Triple("Unread", unread.toString(), "Bell"),
        )

        sectionTitle("Spare Alerts")
        if (alerts.length() == 0) {
            emptyCard("No spare alerts", "Everything looks clear for now.")
        } else {
            for (index in 0 until minOf(alerts.length(), 6)) {
                alertCard(alerts.getJSONObject(index), products, maintenance)
            }
        }

        sectionTitle("Products")
        if (products.length() == 0) {
            emptyCard("No active products", "Assigned products will appear here after admin approval.")
        } else {
            for (index in 0 until products.length()) {
                val assignment = products.getJSONObject(index)
                productCard(assignment, maintenance[assignment.optInt("id")])
            }
        }

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        actions.addView(secondaryButton("Logout").apply {
            setOnClickListener { showLogoutConfirmation() }
        }, matchWrap())
        root.addView(actions, matchWrap().withTop(dp(18)))
    }

    private fun showError(message: String) {
        currentScreen = SCREEN_ERROR
        currentProductId = null
        currentProductAssignment = null
        root.removeAllViews()
        root.gravity = Gravity.CENTER_VERTICAL
        header("Pure H2O", "Connection issue")
        val errorCard = card()
        errorCard.addView(label("Could not load dashboard", 21f, Ink, Typeface.BOLD))
        errorCard.addView(label(message, 14f, Muted, Typeface.NORMAL).withTop(dp(8)))
        errorCard.addView(primaryButton("Try again").apply {
            setOnClickListener { showDashboard() }
        }, matchWrap().withTop(dp(16)))
        errorCard.addView(secondaryButton("Login again").apply {
            setOnClickListener {
                ApiClient.clearSession(this@MainActivity)
                showLogin()
            }
        }, matchWrap().withTop(dp(10)))
        root.addView(errorCard)
    }

    private fun showLogoutConfirmation() {
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Logout",
                subtitle = "Do you want to sign out from this device?",
                badgeText = "Session",
                badgeColor = Warning,
            ),
            matchWrap().withBottom(dp(12)),
        )
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        body.addView(label("You will need to login again to view products and notifications.", 14f, Ink, Typeface.NORMAL))
        shell.addView(body)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val logoutButton = primaryButton("Logout")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(logoutButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        cancelButton.setOnClickListener { dialog.dismiss() }
        logoutButton.setOnClickListener {
            dialog.dismiss()
            ApiClient.clearSession(this@MainActivity)
            showLogin()
        }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        }
        dialog.show()
    }

    private fun header(title: String, subtitle: String) {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(28))
            setPadding(dp(22), dp(22), dp(22), dp(22))
        }
        header.addView(logoView(dp(52)), LinearLayout.LayoutParams(dp(52), dp(52)).withEnd(dp(13)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label(title, 28f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label(subtitle, 14f, SoftAqua, Typeface.NORMAL).withTop(dp(6)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(16)))
    }

    private fun dashboardHeader(
        title: String,
        subtitle: String,
        notifications: JSONArray,
        unread: Int,
        profile: JSONObject,
    ) {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(28))
            setPadding(dp(22), dp(22), dp(18), dp(22))
        }

        val titleBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        header.addView(logoView(dp(52)), LinearLayout.LayoutParams(dp(52), dp(52)).withEnd(dp(13)))
        titleBox.addView(label(title, 28f, Color.WHITE, Typeface.BOLD))
        titleBox.addView(label(subtitle, 14f, SoftAqua, Typeface.NORMAL).withTop(dp(6)))
        header.addView(titleBox, weightWrap(1f))
        header.addView(profileButton(profile), LinearLayout.LayoutParams(dp(52), dp(52)).withEnd(dp(10)))
        header.addView(notificationBell(notifications, unread))
        root.addView(header, matchWrap().withBottom(dp(16)))
    }

    private fun profileButton(profile: JSONObject): ImageButton {
        return ImageButton(this).apply {
            setImageResource(R.drawable.ic_person_24)
            setColorFilter(Color.WHITE)
            background = rounded(Color.argb(34, 255, 255, 255), dp(999))
            contentDescription = "Client profile"
            setPadding(dp(12), dp(12), dp(12), dp(12))
            setOnClickListener { showProfileDialog(profile) }
        }
    }

    private fun notificationBell(notifications: JSONArray, unread: Int): FrameLayout {
        val container = FrameLayout(this).apply {
            foregroundGravity = Gravity.TOP or Gravity.END
        }
        val button = ImageButton(this).apply {
            setImageResource(R.drawable.ic_notifications_24)
            setColorFilter(Color.WHITE)
            background = rounded(Color.argb(34, 255, 255, 255), dp(999))
            contentDescription = "Notifications"
            setPadding(dp(12), dp(12), dp(12), dp(12))
            setOnClickListener { showNotificationsDialog(notifications) }
        }
        container.addView(button, FrameLayout.LayoutParams(dp(52), dp(52)))

        if (unread > 0) {
            val badge = label(unread.coerceAtMost(99).toString(), 11f, Color.WHITE, Typeface.BOLD).apply {
                gravity = Gravity.CENTER
                background = rounded(Danger, dp(999))
                minWidth = dp(22)
                minHeight = dp(22)
                setPadding(dp(5), 0, dp(5), 0)
            }
            container.addView(
                badge,
                FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    dp(22),
                    Gravity.TOP or Gravity.END,
                ),
            )
        }

        return container
    }

    private fun statRow(vararg stats: Triple<String, String, String>) {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        stats.forEachIndexed { index, stat ->
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(Color.WHITE, dp(18), Stroke)
                setPadding(dp(14), dp(14), dp(14), dp(14))
            }
            box.addView(label(stat.first, 12f, Muted, Typeface.BOLD))
            box.addView(label(stat.second, 24f, Ink, Typeface.BOLD).withTop(dp(3)))
            box.addView(label(stat.third, 11f, Accent, Typeface.BOLD))
            row.addView(box, weightWrap(1f).withEnd(if (index < stats.lastIndex) dp(9) else 0))
        }
        root.addView(row, matchWrap().withBottom(dp(10)))
    }

    private fun sectionTitle(text: String) {
        root.addView(label(text, 20f, Ink, Typeface.BOLD), matchWrap().withTop(dp(18)).withBottom(dp(8)))
    }

    private fun productCard(item: JSONObject, maintenance: JSONObject?) {
        val product = item.optJSONObject("product")
        val name = product?.optString("name").orEmpty().ifBlank { "Product" }
        val assignedDate = item.optString("assigned_date").ifBlank { "Not set" }
        val spares = maintenance?.optJSONArray("spare_info")
            ?: product?.optJSONArray("spares")
            ?: JSONArray()
        val alertingSpares = countAlertingSpares(spares)
        val card = card()
        card.addView(productImageView(product?.optString("image") ?: ""), matchWrap().withBottom(dp(12)))
        card.addView(rowText(name, "${spares.length()} spare(s)", Accent))
        card.addView(assignedDateStrip(assignedDate))

        val detailGrid = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        detailGrid.addView(productDetailChip("Spares", "${spares.length()} item(s)", DeepWater), weightWrap(1f).withEnd(dp(8)))
        detailGrid.addView(
            productDetailChip(
                "Schedule",
                if (alertingSpares > 0) "$alertingSpares due soon" else "On track",
                if (alertingSpares > 0) Warning else Success,
            ),
            weightWrap(1f),
        )
        card.addView(detailGrid, matchWrap().withTop(dp(10)))

        if (item.optBoolean("has_warranty")) {
            val endDate = item.optString("warranty_end_date").ifBlank { "not set" }
            val period = item.optString("warranty_period_label").ifBlank { "Warranty" }
            card.addView(infoStrip("Warranty", "$period warranty until $endDate", Accent))
        }
        card.addView(openDetailsStrip())
        card.setOnClickListener { showProductDetail(item, maintenance) }
        root.addView(card, matchWrap().withBottom(dp(10)))
    }

    private fun countAlertingSpares(spares: JSONArray): Int {
        var count = 0
        for (index in 0 until spares.length()) {
            val spare = spares.getJSONObject(index)
            val actualDaysLeft = spare.optInt("actual_days_left", spare.optInt("days_left", 9999))
            if (actualDaysLeft <= 0 || spare.optBoolean("due_soon")) {
                count += 1
            }
        }
        return count
    }

    private fun productDetailChip(title: String, value: String, color: Int): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(tint(color), dp(16))
            setPadding(dp(12), dp(10), dp(12), dp(10))
            addView(label(title, 11f, color, Typeface.BOLD))
            addView(label(value, 14f, Ink, Typeface.BOLD).withTop(dp(2)))
        }
    }

    private fun openDetailsStrip(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(18))
            setPadding(dp(14), dp(12), dp(14), dp(12))
            addView(label("View Maintenance", 14f, Color.WHITE, Typeface.BOLD), weightWrap(1f))
            addView(label(">", 20f, SoftAqua, Typeface.BOLD))
        }.withTop(dp(12))
    }

    private fun showProductDetail(item: JSONObject, maintenance: JSONObject?) {
        currentScreen = SCREEN_PRODUCT_DETAIL
        currentProductId = item.optInt("id", 0)
        currentProductAssignment = item
        root.removeAllViews()
        root.gravity = Gravity.NO_GRAVITY

        val product = item.optJSONObject("product")
        val name = product?.optString("name").orEmpty().ifBlank { "Product" }
        val assignedDate = item.optString("assigned_date").ifBlank { "Not set" }
        val spares = maintenance?.optJSONArray("spare_info")
            ?: product?.optJSONArray("spares")
            ?: JSONArray()

        detailHeader(name, "Product details and spare schedule")

        val summary = card()
        summary.addView(productImageView(product?.optString("image") ?: ""), matchWrap().withBottom(dp(12)))
        summary.addView(rowText(name, "Active", Success))
        summary.addView(assignedDateStrip(assignedDate))
        product?.optString("description")?.takeIf { it.isNotBlank() }?.let {
            summary.addView(label(it, 14f, Muted, Typeface.NORMAL).withTop(dp(8)))
        }

        if (item.optBoolean("has_warranty")) {
            val endDate = item.optString("warranty_end_date").ifBlank { "not set" }
            val period = item.optString("warranty_period_label").ifBlank { "Warranty" }
            summary.addView(infoStrip("Warranty", "$period warranty until $endDate", Accent))
        }
        root.addView(summary, matchWrap().withBottom(dp(12)))

        sectionTitle("Spare Schedule")
        val spareCard = card()
        addSpareDetails(spareCard, spares, item.optInt("id", 0))
        root.addView(spareCard, matchWrap().withBottom(dp(12)))

        root.addView(primaryButton("Back to dashboard").apply {
            setOnClickListener { showCachedDashboardOrReload() }
        }, matchWrap().withTop(dp(8)))
    }

    private fun detailHeader(title: String, subtitle: String) {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(28))
            setPadding(dp(18), dp(18), dp(18), dp(18))
        }
        header.addView(secondaryIconButton("<").apply {
            setOnClickListener { showCachedDashboardOrReload() }
        }, LinearLayout.LayoutParams(dp(48), dp(48)).withEnd(dp(12)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label(title, 23f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label(subtitle, 14f, SoftAqua, Typeface.NORMAL).withTop(dp(5)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(16)))
    }

    private fun addSpareDetails(card: LinearLayout, spares: JSONArray, clientProductId: Int) {
        card.addView(label("Spare details", 15f, Ink, Typeface.BOLD).withTop(dp(14)))

        if (spares.length() == 0) {
            card.addView(
                label("No spare details added for this product.", 13f, Muted, Typeface.NORMAL)
                    .withTop(dp(5)),
            )
            return
        }

        for (index in 0 until spares.length()) {
            val spare = spares.getJSONObject(index)
            val name = spare.optString("spare_name").ifBlank {
                spare.optString("name", "Spare")
            }
            val duration = spare.optString("duration").ifBlank {
                val days = spare.optInt("duration_days", 0)
                if (days > 0) "$days day(s)" else "Duration not set"
            }
            val row = if (spare.has("days_left") || spare.has("actual_days_left")) {
                spareScheduleRow(spare, name, duration, clientProductId)
            } else {
                spareRow(name, duration)
            }
            card.addView(row, matchWrap().withTop(dp(8)))
        }
    }

    private fun alertCard(alert: JSONObject, products: JSONArray, maintenance: Map<Int, JSONObject>) {
        val status = alert.optString("status", "due").replace("_", " ")
        val daysLeft = alert.optInt("days_left", 0)
        val color = when {
            status.contains("overdue", ignoreCase = true) -> Danger
            daysLeft <= 3 -> Warning
            else -> Accent
        }
        val card = card()
        card.addView(rowText(alert.optString("spare_name", "Spare"), status.uppercase(Locale.US), color))
        card.addView(label(alert.optString("product_name", "Product"), 14f, Muted, Typeface.NORMAL).withTop(dp(5)))
        card.addView(infoStrip("Due date", "${alert.optString("due_date")}  -  $daysLeft day(s) left", color))
        card.addView(label("Tap to open product and mark replacement", 12f, Accent, Typeface.BOLD).withTop(dp(10)))
        card.setOnClickListener {
            val clientProductId = alert.optInt("client_product_id", 0)
            findAssignment(products, clientProductId)?.let { assignment ->
                showProductDetail(assignment, maintenance[clientProductId])
            } ?: toast("Product details are not available yet.")
        }
        root.addView(card, matchWrap().withBottom(dp(10)))
    }

    private fun findAssignment(products: JSONArray, clientProductId: Int): JSONObject? {
        for (index in 0 until products.length()) {
            val item = products.getJSONObject(index)
            if (item.optInt("id", 0) == clientProductId) {
                return item
            }
        }
        return null
    }

    private fun notificationCard(notification: JSONObject) {
        val unread = !notification.optBoolean("is_read")
        val card = card()
        card.addView(rowText(
            notification.optString("title", "Notification"),
            if (unread) "Unread" else "Read",
            if (unread) Accent else Muted,
        ))
        card.addView(label(notification.optString("message", ""), 14f, Muted, Typeface.NORMAL).withTop(dp(6)))
        root.addView(card, matchWrap().withBottom(dp(10)))
    }

    private fun showNotificationsDialog(notifications: JSONArray) {
        val unread = (0 until notifications.length()).count {
            !notifications.getJSONObject(it).optBoolean("is_read")
        }
        lateinit var dialog: AlertDialog
        lateinit var markAllReadButton: Button

        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(28))
            setPadding(dp(12), dp(12), dp(12), dp(12))
        }

        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(24))
            setPadding(dp(16), dp(16), dp(12), dp(16))
        }
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label("Notification Center", 22f, Color.WHITE, Typeface.BOLD))
        headerText.addView(
            label(
                if (unread > 0) "Unread items are kept at the top." else "All caught up.",
                13f,
                SoftAqua,
                Typeface.BOLD,
            ).withTop(dp(3)),
        )
        header.addView(headerText, weightWrap(1f))
        markAllReadButton = compactButton("Mark all read", if (unread > 0) Warning else Success)
        markAllReadButton.isEnabled = unread > 0
        header.addView(markAllReadButton, LinearLayout.LayoutParams(dp(118), dp(44)).withEnd(dp(8)))
        header.addView(secondaryIconButton("X").apply {
            setOnClickListener { dialog.dismiss() }
        }, LinearLayout.LayoutParams(dp(44), dp(44)))
        shell.addView(header, matchWrap().withBottom(dp(12)))

        val status = label("", 13f, Muted, Typeface.BOLD)

        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }

        fun notificationColor(notification: JSONObject, isUnread: Boolean): Int {
            val type = notification.optString("notification_type")
            return when {
                type.contains("spare", ignoreCase = true) -> Warning
                type.contains("maintenance", ignoreCase = true) -> Accent
                type.contains("registration", ignoreCase = true) -> Success
                isUnread -> Accent
                else -> Muted
            }
        }

        fun addGroupHeader(title: String) {
            val groupHeader = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(2), dp(4), dp(2), dp(6))
                addView(label(title, 13f, Ink, Typeface.BOLD), weightWrap(1f))
            }
            list.addView(groupHeader, matchWrap().withTop(if (list.childCount == 0) 0 else dp(8)))
        }

        fun addNotificationItem(notification: JSONObject) {
            val isUnread = !notification.optBoolean("is_read")
            val color = notificationColor(notification, isUnread)
            val title = notification.optString("title", "Notification")
            val message = notification.optString("message", "")
            val type = notification.optString("notification_type", "update")
                .replace("_", " ")
                .replaceFirstChar { it.uppercase() }
            val createdAt = notification.optString("created_at")
            val notificationId = notification.optInt("id", 0)

            val item = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.TOP
                background = rounded(
                    if (isUnread) Color.WHITE else Color.rgb(248, 251, 252),
                    dp(20),
                    if (isUnread) tint(color) else Stroke,
                )
                elevation = if (isUnread) dp(2).toFloat() else 0f
                setPadding(dp(12), dp(12), dp(12), dp(12))
            }
            val marker = TextView(this).apply {
                background = rounded(color, dp(999))
            }
            item.addView(marker, LinearLayout.LayoutParams(dp(5), ViewGroup.LayoutParams.MATCH_PARENT).withEnd(dp(10)))

            val content = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
            }
            val titleRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            titleRow.addView(label(title, 16f, Ink, Typeface.BOLD), weightWrap(1f).withEnd(dp(8)))
            titleRow.addView(pill(if (isUnread) "New" else "Read", if (isUnread) color else Muted))
            content.addView(titleRow)
            content.addView(label(message.ifBlank { "No details provided." }, 13f, Ink, Typeface.NORMAL).withTop(dp(7)))

            val meta = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            meta.addView(label(type, 12f, color, Typeface.BOLD), weightWrap(1f).withEnd(dp(8)))
            meta.addView(label(shortDate(createdAt), 12f, Muted, Typeface.BOLD))
            content.addView(meta, matchWrap().withTop(dp(10)))

            if (isUnread && notificationId > 0) {
                val itemActions = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                itemActions.addView(label("Needs attention", 12f, Warning, Typeface.BOLD), weightWrap(1f))
                val clearItemButton = compactButton("Clear", Accent)
                clearItemButton.setOnClickListener {
                    clearItemButton.isEnabled = false
                    status.setTextColor(Accent)
                    status.text = "Clearing notification..."
                    executor.execute {
                        try {
                            ApiClient.markNotificationRead(this@MainActivity, notificationId)
                            mainHandler.post {
                                dialog.dismiss()
                                toast("Notification cleared")
                                showDashboard()
                            }
                        } catch (error: Exception) {
                            mainHandler.post {
                                clearItemButton.isEnabled = true
                                status.setTextColor(Danger)
                                status.text = error.cleanMessage()
                            }
                        }
                    }
                }
                itemActions.addView(clearItemButton, LinearLayout.LayoutParams(dp(92), dp(38)))
                content.addView(itemActions, matchWrap().withTop(dp(10)))
            }

            item.addView(content, weightWrap(1f))
            list.addView(item, matchWrap().withBottom(dp(8)))
        }

        fun addNotificationGroup(title: String, unreadOnly: Boolean) {
            val groupItems = mutableListOf<JSONObject>()
            for (index in 0 until notifications.length()) {
                val notification = notifications.getJSONObject(index)
                val isUnread = !notification.optBoolean("is_read")
                if (isUnread == unreadOnly) {
                    groupItems.add(notification)
                }
            }
            if (groupItems.isEmpty()) {
                return
            }
            addGroupHeader(title)
            groupItems.forEach { addNotificationItem(it) }
        }

        if (notifications.length() == 0) {
            val empty = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                background = rounded(Color.WHITE, dp(20), Stroke)
                setPadding(dp(18), dp(26), dp(18), dp(26))
            }
            empty.addView(label("No notifications yet", 18f, Ink, Typeface.BOLD))
            empty.addView(label("Service updates and approvals will appear here.", 13f, Muted, Typeface.NORMAL).withTop(dp(5)))
            list.addView(empty, matchWrap())
        } else {
            addNotificationGroup("Unread", unreadOnly = true)
            addNotificationGroup("Earlier", unreadOnly = false)
        }
        shell.addView(list)

        val clearButton = secondaryButton("Clear all")
        shell.addView(status, matchWrap().withTop(dp(8)))
        shell.addView(clearButton, matchWrap().withTop(dp(10)))

        markAllReadButton.setOnClickListener {
            status.setTextColor(Accent)
            status.text = "Marking all as read..."
            markAllReadButton.isEnabled = false
            executor.execute {
                try {
                    ApiClient.markAllNotificationsRead(this)
                    mainHandler.post {
                        dialog.dismiss()
                        toast("All notifications marked as read")
                        showDashboard()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        markAllReadButton.isEnabled = true
                        status.setTextColor(Danger)
                        status.text = error.cleanMessage()
                    }
                }
            }
        }

        clearButton.isEnabled = notifications.length() > 0
        clearButton.setOnClickListener {
            status.setTextColor(Danger)
            status.text = "Deleting all notifications..."
            clearButton.isEnabled = false
            markAllReadButton.isEnabled = false
            executor.execute {
                try {
                    ApiClient.clearAllNotifications(this)
                    mainHandler.post {
                        dialog.dismiss()
                        toast("Notifications deleted")
                        showDashboard()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        clearButton.isEnabled = true
                        markAllReadButton.isEnabled = unread > 0
                        status.setTextColor(Danger)
                        status.text = error.cleanMessage()
                    }
                }
            }
        }

        dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        }
        dialog.show()
    }

    private fun showProfileDialog(profile: JSONObject) {
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Client Profile",
                subtitle = "Contact and service preferences",
                badgeText = if (profile.optBoolean("is_approved")) "Approved" else "Pending",
                badgeColor = if (profile.optBoolean("is_approved")) Success else Warning,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        val photoRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, dp(8))
            addView(profilePhotoView(profile.optString("logo"), dp(76)), LinearLayout.LayoutParams(dp(76), dp(76)).withEnd(dp(12)))
            val photoText = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label(profile.optString("username", "Client"), 18f, Ink, Typeface.BOLD))
                addView(label("Profile photo and contact details", 12f, Muted, Typeface.BOLD).withTop(dp(3)))
            }
            addView(photoText, weightWrap(1f))
        }
        list.addView(photoRow)
        list.addView(profileLine("Name", profile.optString("username", "-")))
        list.addView(profileLine("Email", profile.optString("email", "-")))
        list.addView(profileLine("Phone", profile.optString("phone", "-")))
        list.addView(profileLine("Address", profile.optString("address", "-")))
        list.addView(profileLine("Location", profile.optString("location", "-")))
        list.addView(profileLine("Reminder lead", "${profile.optInt("spare_alert_lead_days", 30)} day(s)"))
        list.addView(profileLine("Status", if (profile.optBoolean("is_approved")) "Approved" else "Pending"))
        shell.addView(list)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val editButton = secondaryButton("Edit profile")
        val closeButton = primaryButton("Close")
        actions.addView(editButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(closeButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        lateinit var dialog: AlertDialog
        dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        editButton.setOnClickListener {
            dialog.dismiss()
            showEditProfileDialog(profile)
        }
        closeButton.setOnClickListener { dialog.dismiss() }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        }
        dialog.show()
    }

    private fun showEditProfileDialog(profile: JSONObject) {
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Edit Profile",
                subtitle = "Keep contact and service reminder details updated",
                badgeText = if (profile.optBoolean("is_approved")) "Approved" else "Pending",
                badgeColor = if (profile.optBoolean("is_approved")) Success else Warning,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        form.addView(label("Contact Details", 17f, Ink, Typeface.BOLD))
        form.addView(label("These details are visible to the service team.", 12f, Muted, Typeface.NORMAL).withTop(dp(3)))
        val photoStatus = label("", 12f, Accent, Typeface.BOLD)
        val photoPreview = profilePhotoView(profile.optString("logo"), dp(86))
        val photoButton = secondaryButton("Change photo")
        val photoCard = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
            setPadding(dp(12), dp(12), dp(12), dp(12))
            addView(photoPreview, LinearLayout.LayoutParams(dp(86), dp(86)).withEnd(dp(12)))
            val photoActions = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label("Profile Photo", 12f, Muted, Typeface.BOLD))
                addView(photoButton, matchWrap().withTop(dp(8)))
                addView(photoStatus, matchWrap().withTop(dp(6)))
            }
            addView(photoActions, weightWrap(1f))
        }
        val usernameInput = input("Name").apply {
            setText(profile.optString("username"))
        }
        val emailInput = input("Email").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
            setText(profile.optString("email"))
        }
        val phoneInput = input("Phone").apply {
            setText(profile.optString("phone"))
        }
        val addressInput = input("Address").apply {
            setSingleLine(false)
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
            setText(profile.optString("address"))
        }
        val locationInput = input("Location").apply {
            setSingleLine(false)
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
            setText(profile.optString("location"))
        }
        val useLocationButton = secondaryButton("Use current location")
        val locationStatus = label(
            "This saves coordinates for Google Maps directions.",
            12f,
            Muted,
            Typeface.NORMAL,
        )
        val leadInput = input("Reminder lead days").apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText(profile.optInt("spare_alert_lead_days", 30).toString())
        }
        val status = label("", 13f, Danger, Typeface.BOLD)

        form.addView(photoCard, matchWrap().withTop(dp(14)))
        form.addView(fieldGroup("Name", usernameInput), matchWrap().withTop(dp(14)))
        form.addView(fieldGroup("Email", emailInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Phone", phoneInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Address", addressInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Location", locationInput), matchWrap().withTop(dp(10)))
        form.addView(useLocationButton, matchWrap().withTop(dp(8)))
        form.addView(locationStatus, matchWrap().withTop(dp(6)))
        form.addView(fieldGroup("Reminder Lead", leadInput), matchWrap().withTop(dp(10)))
        form.addView(status, matchWrap().withTop(dp(10)))
        shell.addView(form)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Save")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(saveButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()

        cancelButton.setOnClickListener { dialog.dismiss() }
        useLocationButton.setOnClickListener {
            locationStatus.setTextColor(Accent)
            locationStatus.text = "Getting location..."
            useLocationButton.isEnabled = false
            requestCurrentLocation { locationText ->
                useLocationButton.isEnabled = true
                if (locationText.isNullOrBlank()) {
                    locationStatus.setTextColor(Danger)
                    locationStatus.text = "Location unavailable. Enable GPS and try again."
                    return@requestCurrentLocation
                }
                locationInput.setText(locationText)
                locationStatus.setTextColor(Success)
                locationStatus.text = "Location added. Tap Save to update profile."
            }
        }
        photoButton.setOnClickListener {
            profilePhotoPickHandler = { uri ->
                photoPreview.setImageURI(uri)
                photoPreview.scaleType = ImageView.ScaleType.CENTER_CROP
                photoStatus.setTextColor(Accent)
                photoStatus.text = "Uploading..."
                photoButton.isEnabled = false
                executor.execute {
                    try {
                        val updated = ApiClient.uploadProfilePhoto(this, uri)
                        lastProfile = updated
                        mainHandler.post {
                            photoStatus.setTextColor(Success)
                            photoStatus.text = "Photo updated"
                            photoButton.isEnabled = true
                            toast("Profile photo updated")
                        }
                    } catch (error: Exception) {
                        mainHandler.post {
                            photoStatus.setTextColor(Danger)
                            photoStatus.text = error.cleanMessage()
                            photoButton.isEnabled = true
                        }
                    }
                }
            }
            profilePhotoPicker.launch("image/*")
        }
        saveButton.setOnClickListener {
            val username = usernameInput.text.toString().trim()
            val email = emailInput.text.toString().trim()
            val phone = phoneInput.text.toString().trim()
            val address = addressInput.text.toString().trim()
            val location = locationInput.text.toString().trim()
            val leadDays = leadInput.text.toString().trim().toIntOrNull()

            if (username.isBlank() || phone.isBlank() || address.isBlank()) {
                status.text = "Name, phone, and address are required."
                return@setOnClickListener
            }
            if (leadDays == null || leadDays <= 0 || leadDays > 365) {
                status.text = "Reminder lead must be between 1 and 365 days."
                return@setOnClickListener
            }

            status.setTextColor(Accent)
            status.text = "Saving..."
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    val updated = ApiClient.updateProfile(
                        context = this,
                        username = username,
                        email = email,
                        phone = phone,
                        address = address,
                        location = location,
                        spareAlertLeadDays = leadDays,
                    )
                    ApiClient.saveUsername(this, updated.optString("username", username))
                    mainHandler.post {
                        dialog.dismiss()
                        toast("Profile updated")
                        showDashboard()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        saveButton.isEnabled = true
                        cancelButton.isEnabled = true
                        status.setTextColor(Danger)
                        status.text = error.cleanMessage()
                    }
                }
            }
        }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        }
        dialog.show()
    }

    private fun showSpareHistoryDialog(spareName: String, spare: JSONObject) {
        val history = spare.optJSONArray("history") ?: JSONArray()
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "$spareName History",
                subtitle = "${history.length()} replacement update(s)",
                badgeText = spare.optString("client_response").ifBlank { "Schedule" }
                    .replace("_", " ")
                    .replaceFirstChar { it.uppercase() },
                badgeColor = if (spare.optString("client_response") == "accepted") Warning else Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }

        if (history.length() == 0) {
            list.addView(label("No replacement history yet.", 17f, Ink, Typeface.BOLD))
            list.addView(label("Once a replacement is submitted or approved, it will appear here.", 13f, Muted, Typeface.NORMAL).withTop(dp(5)))
        } else {
            for (index in 0 until history.length()) {
                val item = history.getJSONObject(index)
                val actionKey = item.optString("action", "updated")
                val note = item.optString("note")
                val action = when {
                    actionKey == "pending" && note.isNotBlank() -> "Replacement requested"
                    actionKey == "pending" -> "Request reset"
                    actionKey == "accepted" -> "Replacement approved"
                    actionKey == "denied" -> "Replacement denied"
                    else -> actionKey.replace("_", " ").replaceFirstChar { it.uppercase() }
                }
                val dueDate = item.optString("new_due_date").ifBlank { "No due date" }
                val previousDueDate = item.optString("previous_due_date").ifBlank { "-" }
                val actor = item.optString("actor_username").ifBlank { item.optString("actor", "System") }
                val createdAt = shortDate(item.optString("created_at"))
                val color = when (actionKey) {
                    "accepted" -> Success
                    "denied" -> Danger
                    "pending" -> Warning
                    else -> Accent
                }
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = rounded(Color.rgb(247, 252, 252), dp(16), Stroke)
                    setPadding(dp(12), dp(12), dp(12), dp(12))
                    addView(rowText(action, createdAt, color))
                    addView(infoStrip("Next due", dueDate, color))
                    addView(label("Previous due: $previousDueDate", 12f, Muted, Typeface.BOLD).withTop(dp(8)))
                    addView(label("By: $actor", 12f, Muted, Typeface.NORMAL).withTop(dp(3)))
                    if (note.isNotBlank()) {
                        addView(label(note, 13f, Ink, Typeface.NORMAL).withTop(dp(8)))
                    }
                }
                list.addView(row, matchWrap().withBottom(dp(8)))
            }
        }

        shell.addView(list)
        val closeButton = primaryButton("Close")
        shell.addView(closeButton, matchWrap().withTop(dp(12)))
        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        closeButton.setOnClickListener { dialog.dismiss() }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        }
        dialog.show()
    }

    private fun showMarkReplacedDialog(clientProductId: Int, spare: JSONObject, spareName: String) {
        val spareId = spare.optInt("spare_id", spare.optInt("id", 0))
        if (clientProductId <= 0 || spareId <= 0) {
            toast("Spare details are not available yet.")
            return
        }
        val noteInput = input("Technician / company / note")
        noteInput.setText(spare.optString("response_note"))
        val status = label("", 13f, Muted, Typeface.BOLD)
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Mark Replaced",
                subtitle = spareName,
                badgeText = spare.optString("next_change").ifBlank { "Spare" },
                badgeColor = Success,
            ),
            matchWrap().withBottom(dp(12)),
        )
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        form.addView(label("Replacement note", 13f, Muted, Typeface.BOLD))
        form.addView(noteInput, matchWrap().withTop(dp(8)))
        form.addView(label("This will submit a replacement request for admin approval.", 12f, Muted, Typeface.NORMAL).withTop(dp(8)))
        shell.addView(form)
        shell.addView(status, matchWrap().withTop(dp(8)))

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Submit")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(saveButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        cancelButton.setOnClickListener { dialog.dismiss() }
        saveButton.setOnClickListener {
            val note = noteInput.text.toString().trim()
            if (note.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Replacement note is required."
                return@setOnClickListener
            }
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            status.setTextColor(Accent)
            status.text = "Submitting replacement..."
            executor.execute {
                try {
                    val response = ApiClient.respondSpare(this, clientProductId, spareId, "accept", note)
                    val message = response.optString("message").ifBlank { "Replacement submitted" }
                    val snapshot = loadDashboardSnapshot()
                    val assignment = findAssignment(
                        snapshot.dashboard.optJSONArray("products") ?: JSONArray(),
                        clientProductId,
                    )
                    val maintenance = snapshot.maintenance[clientProductId]
                        ?: ApiClient.maintenanceInfo(this, clientProductId)
                    mainHandler.post {
                        dialog.dismiss()
                        toast(message)
                        showRefreshedProductDetail(clientProductId, assignment, maintenance, snapshot)
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        saveButton.isEnabled = true
                        cancelButton.isEnabled = true
                        status.setTextColor(Danger)
                        status.text = error.cleanMessage()
                    }
                }
            }
        }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        }
        dialog.show()
    }

    private fun showRefreshedProductDetail(
        clientProductId: Int,
        assignment: JSONObject?,
        maintenance: JSONObject,
        snapshot: DashboardSnapshot? = null,
    ) {
        if (snapshot != null) {
            lastDashboard = snapshot.dashboard
            lastNotifications = snapshot.notifications
            lastProfile = snapshot.profile
            lastMaintenance = snapshot.maintenance
        }
        lastMaintenance = lastMaintenance.toMutableMap().apply {
            put(clientProductId, maintenance)
        }
        if (assignment != null) {
            showProductDetail(assignment, maintenance)
        } else {
            showDashboard()
        }
    }

    private fun refreshCurrentScreenSilently() {
        if (ApiClient.authToken(this).isNullOrBlank() || isSilentRefreshRunning) {
            return
        }
        val screenToRefresh = currentScreen
        if (screenToRefresh != SCREEN_DASHBOARD && screenToRefresh != SCREEN_PRODUCT_DETAIL) {
            return
        }
        val productIdToRefresh = currentProductId
        isSilentRefreshRunning = true
        executor.execute {
            try {
                val snapshot = loadDashboardSnapshot()
                mainHandler.post {
                    val scrollY = scrollView.scrollY
                    val previousDashboard = lastDashboard
                    val previousNotifications = lastNotifications
                    val previousProfile = lastProfile
                    val previousMaintenance = lastMaintenance
                    lastDashboard = snapshot.dashboard
                    lastNotifications = snapshot.notifications
                    lastProfile = snapshot.profile
                    lastMaintenance = snapshot.maintenance
                    if (currentScreen == SCREEN_DASHBOARD && screenToRefresh == SCREEN_DASHBOARD) {
                        val oldKey = dashboardSnapshotKey(
                            previousDashboard,
                            previousNotifications,
                            previousProfile,
                            previousMaintenance,
                        )
                        val newKey = dashboardSnapshotKey(
                            snapshot.dashboard,
                            snapshot.notifications,
                            snapshot.profile,
                            snapshot.maintenance,
                        )
                        if (oldKey != newKey) {
                            renderDashboard(
                                snapshot.dashboard,
                                snapshot.notifications,
                                snapshot.profile,
                                snapshot.maintenance,
                            )
                            restoreScroll(scrollY)
                        }
                    } else if (
                        currentScreen == SCREEN_PRODUCT_DETAIL &&
                        screenToRefresh == SCREEN_PRODUCT_DETAIL &&
                        productIdToRefresh != null
                    ) {
                        val products = snapshot.dashboard.optJSONArray("products") ?: JSONArray()
                        val assignment = findAssignment(products, productIdToRefresh)
                            ?: currentProductAssignment
                        val maintenance = snapshot.maintenance[productIdToRefresh]
                        if (assignment != null) {
                            val oldKey = productSnapshotKey(
                                currentProductAssignment,
                                previousMaintenance[productIdToRefresh],
                            )
                            val newKey = productSnapshotKey(assignment, maintenance)
                            if (oldKey != newKey) {
                                showProductDetail(assignment, maintenance)
                                restoreScroll(scrollY)
                            } else {
                                currentProductAssignment = assignment
                            }
                        }
                    }
                }
            } catch (_: Exception) {
                // Silent refresh should never interrupt the screen the client is using.
            } finally {
                mainHandler.post {
                    isSilentRefreshRunning = false
                }
            }
        }
    }

    private fun dashboardSnapshotKey(
        dashboard: JSONObject?,
        notifications: JSONArray?,
        profile: JSONObject?,
        maintenance: Map<Int, JSONObject>,
    ): String {
        val maintenanceKey = maintenance.toSortedMap().entries.joinToString("|") {
            "${it.key}:${it.value}"
        }
        return listOf(
            dashboard?.toString().orEmpty(),
            notifications?.toString().orEmpty(),
            profile?.toString().orEmpty(),
            maintenanceKey,
        ).joinToString("::")
    }

    private fun productSnapshotKey(assignment: JSONObject?, maintenance: JSONObject?): String {
        return "${assignment?.toString().orEmpty()}::${maintenance?.toString().orEmpty()}"
    }

    private fun restoreScroll(scrollY: Int) {
        scrollView.post {
            scrollView.scrollTo(0, scrollY)
        }
    }

    private fun spareRow(name: String, duration: String): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(14), Stroke)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            addView(label(name, 14f, Ink, Typeface.BOLD), weightWrap(1f))
            addView(label(duration, 12f, Accent, Typeface.BOLD))
        }
    }

    private fun shortDate(raw: String): String {
        if (raw.isBlank()) {
            return ""
        }
        val date = raw.take(10)
        val time = raw.substringAfter('T', "").take(5)
        return if (time.isNotBlank()) "$date $time" else date
    }

    private fun assignedDateStrip(raw: String): LinearLayout {
        val clean = raw.ifBlank { "Not set" }
        val date = clean.takeIf { it != "Not set" }?.take(10) ?: "Not set"
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(16), Stroke)
            setPadding(dp(12), dp(10), dp(12), dp(10))

            val icon = TextView(this@MainActivity).apply {
                text = "A"
                textSize = 12f
                gravity = Gravity.CENTER
                setTextColor(Color.WHITE)
                typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
                background = rounded(Accent, dp(999))
            }
            addView(icon, LinearLayout.LayoutParams(dp(34), dp(34)).withEnd(dp(10)))

            val textBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
            }
            textBox.addView(label("Assigned", 11f, Muted, Typeface.BOLD))
            textBox.addView(label(date, 15f, Ink, Typeface.BOLD).withTop(dp(1)))
            addView(textBox, weightWrap(1f))
        }.withTop(dp(10))
    }

    private fun spareScheduleRow(spare: JSONObject, name: String, duration: String, clientProductId: Int): LinearLayout {
        val actualDaysLeft = spare.optInt("actual_days_left", spare.optInt("days_left", 0))
        val dueDate = spare.optString("next_change").ifBlank { "Not set" }
        val clientResponse = spare.optString("client_response")
        val color = when {
            actualDaysLeft <= 0 -> Danger
            spare.optBoolean("due_soon") -> Warning
            else -> Success
        }
        val remainingText = when {
            actualDaysLeft < 0 -> "${kotlin.math.abs(actualDaysLeft)} day(s) overdue"
            actualDaysLeft == 0 -> "Due today"
            else -> "$actualDaysLeft day(s) left"
        }
        val rawProgress = spare.optInt("progress_percent", 0)
        val progress = when {
            actualDaysLeft <= 0 -> 100
            rawProgress < 0 -> 0
            rawProgress > 100 -> 100
            else -> rawProgress
        }

        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(14), Stroke)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            addView(rowText(name, remainingText, color))
            addView(label("$duration cycle - next change $dueDate", 12f, Muted, Typeface.NORMAL).withTop(dp(4)))
            addView(spareProgressStrip(progress, color, remainingText, dueDate))
            if (clientResponse == "accepted") {
                addView(label("Replacement request pending admin approval.", 12f, Warning, Typeface.BOLD).withTop(dp(6)))
            }
            val actions = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            actions.addView(compactButton("History", DeepWater).apply {
                setOnClickListener { showSpareHistoryDialog(name, spare) }
            }, weightWrap(1f).withEnd(dp(8)))
            actions.addView(compactButton(if (clientResponse == "accepted") "Redo request" else "Mark replaced", Success).apply {
                setOnClickListener { showMarkReplacedDialog(clientProductId, spare, name) }
            }, weightWrap(1f))
            addView(actions, matchWrap().withTop(dp(10)))
        }
    }

    private fun spareProgressStrip(progress: Int, color: Int, remainingText: String, dueDate: String): LinearLayout {
        val safeProgress = progress.coerceIn(0, 100)
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(14), Stroke)
            setPadding(dp(12), dp(10), dp(12), dp(10))

            val top = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            top.addView(label("Progress", 11f, Muted, Typeface.BOLD), weightWrap(1f))
            top.addView(label("$safeProgress%", 14f, color, Typeface.BOLD))
            addView(top)

            val track = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                background = rounded(tint(color), dp(999))
                setPadding(dp(2), dp(2), dp(2), dp(2))
            }
            if (safeProgress > 0) {
                track.addView(
                    View(this@MainActivity).apply {
                        background = rounded(color, dp(999))
                    },
                    LinearLayout.LayoutParams(0, dp(8), safeProgress.toFloat()),
                )
            }
            if (safeProgress < 100) {
                track.addView(
                    View(this@MainActivity),
                    LinearLayout.LayoutParams(0, dp(8), (100 - safeProgress).toFloat()),
                )
            }
            addView(track, matchWrap().withTop(dp(8)))

            val bottom = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            bottom.addView(label(remainingText, 12f, color, Typeface.BOLD), weightWrap(1f).withEnd(dp(8)))
            bottom.addView(label("Due $dueDate", 12f, Muted, Typeface.BOLD))
            addView(bottom, matchWrap().withTop(dp(7)))
        }.withTop(dp(10))
    }

    private fun profileLine(title: String, value: String): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(14), Stroke)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            addView(label(title, 11f, Muted, Typeface.BOLD))
            addView(label(value.ifBlank { "-" }, 15f, Ink, Typeface.BOLD).withTop(dp(2)))
        }.withTop(dp(8))
    }

    private fun dialogHero(
        title: String,
        subtitle: String,
        badgeText: String,
        badgeColor: Int,
    ): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DeepWater, dp(22))
            setPadding(dp(16), dp(16), dp(16), dp(16))

            val textBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
            }
            textBox.addView(label(title, 21f, Color.WHITE, Typeface.BOLD))
            textBox.addView(label(subtitle, 13f, SoftAqua, Typeface.BOLD).withTop(dp(3)))
            addView(textBox, weightWrap(1f))
            addView(pill(badgeText, badgeColor))
        }
    }

    private fun compactMetric(title: String, value: String, color: Int): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(18), Stroke)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            addView(label(title, 11f, Muted, Typeface.BOLD))
            addView(label(value.ifBlank { "-" }, 17f, color, Typeface.BOLD).withTop(dp(2)))
        }
    }

    private fun notificationDot(color: Int): TextView {
        return TextView(this).apply {
            background = rounded(color, dp(999))
        }
    }

    private fun fieldGroup(title: String, field: EditText): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(16), Stroke)
            setPadding(dp(12), dp(10), dp(12), dp(12))
            addView(label(title, 11f, Muted, Typeface.BOLD))
            addView(field, matchWrap().withTop(dp(6)))
        }
    }

    private fun emptyCard(title: String, body: String) {
        val card = card()
        card.addView(label(title, 17f, Ink, Typeface.BOLD))
        card.addView(label(body, 14f, Muted, Typeface.NORMAL).withTop(dp(5)))
        root.addView(card, matchWrap().withBottom(dp(10)))
    }

    private fun rowText(title: String, pillText: String, pillColor: Int): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(label(title, 18f, Ink, Typeface.BOLD), weightWrap(1f))
            addView(pill(pillText, pillColor))
        }
    }

    private fun infoStrip(label: String, value: String, color: Int): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(tint(color), dp(16))
            setPadding(dp(14), dp(12), dp(14), dp(12))
            addView(label(label, 11f, color, Typeface.BOLD))
            addView(label(value, 14f, Ink, Typeface.BOLD).withTop(dp(2)))
        }.withTop(dp(12))
    }

    private fun card(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(22), Stroke)
            elevation = dp(2).toFloat()
            setPadding(dp(18), dp(18), dp(18), dp(18))
        }
    }

    private fun label(text: String, size: Float, color: Int, style: Int): TextView {
        return TextView(this).apply {
            this.text = text
            textSize = size
            setTextColor(color)
            typeface = Typeface.create(Typeface.DEFAULT, style)
            includeFontPadding = true
        }
    }

    private fun input(hintText: String): EditText {
        return EditText(this).apply {
            hint = hintText
            textSize = 15f
            setSingleLine(true)
            setTextColor(Ink)
            setHintTextColor(Muted)
            background = rounded(Color.WHITE, dp(16), Stroke)
            setPadding(dp(16), 0, dp(16), 0)
            minHeight = dp(54)
        }
    }

    private fun logoView(size: Int): ImageView {
        return ImageView(this).apply {
            setImageResource(R.drawable.pure_h2o_logo)
            scaleType = ImageView.ScaleType.FIT_CENTER
            background = rounded(Color.WHITE, dp(16))
            setPadding(dp(6), dp(6), dp(6), dp(6))
            contentDescription = "Pure H2O logo"
            minimumWidth = size
            minimumHeight = size
        }
    }

    private fun profilePhotoView(imagePath: String, size: Int): ImageView {
        return ImageView(this).apply {
            background = rounded(Color.WHITE, dp(18), Stroke)
            scaleType = ImageView.ScaleType.CENTER_CROP
            contentDescription = "Profile photo"
            minimumWidth = size
            minimumHeight = size
            setPadding(dp(2), dp(2), dp(2), dp(2))
            if (imagePath.isBlank()) {
                setImageResource(R.drawable.pure_h2o_logo)
                scaleType = ImageView.ScaleType.FIT_CENTER
                setPadding(dp(14), dp(14), dp(14), dp(14))
            } else {
                loadImageInto(this, ApiClient.absoluteUrl(imagePath))
            }
        }
    }

    private fun productImageView(imagePath: String): ImageView {
        return ImageView(this).apply {
            background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
            scaleType = ImageView.ScaleType.CENTER_CROP
            minimumHeight = dp(160)
            setPadding(dp(2), dp(2), dp(2), dp(2))
            contentDescription = "Product photo"
            if (imagePath.isBlank()) {
                setImageResource(R.drawable.pure_h2o_logo)
                scaleType = ImageView.ScaleType.FIT_CENTER
                setPadding(dp(28), dp(28), dp(28), dp(28))
            } else {
                loadImageInto(this, ApiClient.absoluteUrl(imagePath))
            }
        }
    }

    private fun loadImageInto(target: ImageView, imageUrl: String) {
        executor.execute {
            try {
                val bitmap = URL(imageUrl).openStream().use { stream ->
                    BitmapFactory.decodeStream(stream)
                }
                mainHandler.post {
                    if (bitmap != null) {
                        target.setImageBitmap(bitmap)
                    } else {
                        target.setImageResource(R.drawable.pure_h2o_logo)
                        target.scaleType = ImageView.ScaleType.FIT_CENTER
                    }
                }
            } catch (_: Exception) {
                mainHandler.post {
                    target.setImageResource(R.drawable.pure_h2o_logo)
                    target.scaleType = ImageView.ScaleType.FIT_CENTER
                    target.setPadding(dp(28), dp(28), dp(28), dp(28))
                }
            }
        }
    }

    private fun primaryButton(text: String): Button {
        return Button(this).apply {
            this.text = text
            textSize = 15f
            setTextColor(Color.WHITE)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minHeight = dp(52)
            background = rounded(Accent, dp(16))
        }
    }

    private fun secondaryButton(text: String): Button {
        return Button(this).apply {
            this.text = text
            textSize = 15f
            setTextColor(DeepWater)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minHeight = dp(52)
            background = rounded(Color.WHITE, dp(16), Stroke)
        }
    }

    private fun compactButton(text: String, color: Int): Button {
        return Button(this).apply {
            this.text = text
            textSize = 12f
            setTextColor(Color.WHITE)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minHeight = dp(38)
            minimumHeight = dp(38)
            background = rounded(color, dp(14))
            setPadding(dp(10), 0, dp(10), 0)
        }
    }

    private fun secondaryIconButton(text: String): Button {
        return Button(this).apply {
            this.text = text
            textSize = 20f
            setTextColor(DeepWater)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minWidth = 0
            minHeight = 0
            background = rounded(Color.WHITE, dp(16))
        }
    }

    private fun pill(text: String, color: Int): TextView {
        return label(text, 11f, color, Typeface.BOLD).apply {
            gravity = Gravity.CENTER
            background = rounded(tint(color), dp(999))
            setPadding(dp(10), dp(5), dp(10), dp(5))
        }
    }

    private fun rounded(color: Int, radius: Int, strokeColor: Int? = null): GradientDrawable {
        return GradientDrawable().apply {
            setColor(color)
            cornerRadius = radius.toFloat()
            if (strokeColor != null) {
                setStroke(dp(1), strokeColor)
            }
        }
    }

    private fun tint(color: Int): Int {
        return Color.argb(26, Color.red(color), Color.green(color), Color.blue(color))
    }

    private fun matchWrap(): LinearLayout.LayoutParams {
        return LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        )
    }

    private fun centerWrap(): LinearLayout.LayoutParams {
        return LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ).apply {
            gravity = Gravity.CENTER_HORIZONTAL
        }
    }

    private fun weightWrap(weight: Float): LinearLayout.LayoutParams {
        return LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, weight)
    }

    private fun <T : View> T.withTop(top: Int): T {
        val params = layoutParams as? ViewGroup.MarginLayoutParams
            ?: ViewGroup.MarginLayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        params.topMargin = top
        layoutParams = params
        return this
    }

    private fun LinearLayout.LayoutParams.withTop(top: Int): LinearLayout.LayoutParams {
        topMargin = top
        return this
    }

    private fun LinearLayout.LayoutParams.withBottom(bottom: Int): LinearLayout.LayoutParams {
        bottomMargin = bottom
        return this
    }

    private fun LinearLayout.LayoutParams.withEnd(end: Int): LinearLayout.LayoutParams {
        marginEnd = end
        return this
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    private fun requestCurrentLocation(onResult: (String?) -> Unit) {
        val hasFine = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.ACCESS_FINE_LOCATION,
        ) == PackageManager.PERMISSION_GRANTED
        val hasCoarse = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.ACCESS_COARSE_LOCATION,
        ) == PackageManager.PERMISSION_GRANTED

        if (hasFine || hasCoarse) {
            readCurrentLocation(onResult)
            return
        }

        pendingLocationResultHandler = onResult
        locationPermissionLauncher.launch(
            arrayOf(
                Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION,
            ),
        )
    }

    private fun readCurrentLocation(onResult: (String?) -> Unit) {
        val locationManager = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        val providers = listOf(
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
            LocationManager.PASSIVE_PROVIDER,
        )

        val bestLastLocation = providers
            .filter { provider -> locationManager.isProviderEnabled(provider) }
            .mapNotNull { provider ->
                try {
                    locationManager.getLastKnownLocation(provider)
                } catch (_: SecurityException) {
                    null
                } catch (_: IllegalArgumentException) {
                    null
                }
            }
            .maxByOrNull { location -> location.time }

        if (bestLastLocation != null) {
            onResult(formatLocation(bestLastLocation))
            return
        }

        val provider = providers.firstOrNull { candidate ->
            try {
                locationManager.isProviderEnabled(candidate)
            } catch (_: Exception) {
                false
            }
        }
        if (provider == null) {
            onResult(null)
            return
        }

        var delivered = false
        val listener = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                if (delivered) return
                delivered = true
                locationManager.removeUpdates(this)
                onResult(formatLocation(location))
            }
        }

        try {
            locationManager.requestSingleUpdate(provider, listener, Looper.getMainLooper())
            mainHandler.postDelayed({
                if (!delivered) {
                    delivered = true
                    locationManager.removeUpdates(listener)
                    onResult(null)
                }
            }, 10000)
        } catch (_: SecurityException) {
            onResult(null)
        } catch (_: IllegalArgumentException) {
            onResult(null)
        }
    }

    private fun formatLocation(location: Location): String {
        return String.format(Locale.US, "%.6f, %.6f", location.latitude, location.longitude)
    }

    private fun toast(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
    }

    private fun handleAppBack() {
        when (currentScreen) {
            SCREEN_SIGNUP -> showLogin()
            SCREEN_PRODUCT_DETAIL, SCREEN_ERROR -> showCachedDashboardOrReload()
            SCREEN_LOADING -> showCachedDashboardOrReload()
            SCREEN_DASHBOARD -> finish()
            else -> finish()
        }
    }

    private fun showCachedDashboardOrReload() {
        val dashboard = lastDashboard
        val notifications = lastNotifications
        val profile = lastProfile
        if (dashboard != null && notifications != null && profile != null) {
            renderDashboard(dashboard, notifications, profile, lastMaintenance)
        } else if (ApiClient.authToken(this).isNullOrBlank()) {
            showLogin()
        } else {
            showDashboard()
        }
    }

    private fun dp(value: Int): Int {
        return (value * resources.displayMetrics.density).toInt()
    }

    private fun Exception.cleanMessage(): String {
        return message?.take(260) ?: "Something went wrong."
    }

    private fun Exception.loginMessage(): String {
        val raw = message.orEmpty()
        return try {
            val json = JSONObject(raw)
            when {
                json.has("username") -> "Username not found."
                json.has("password") -> "Password is incorrect."
                json.has("non_field_errors") -> json.optJSONArray("non_field_errors")
                    ?.optString(0)
                    ?.ifBlank { "Username or password is incorrect." }
                    ?: "Username or password is incorrect."
                json.has("detail") -> json.optString("detail").ifBlank { "Login failed." }
                else -> "Username or password is incorrect."
            }
        } catch (_: Exception) {
            val lower = raw.lowercase(Locale.US)
            when {
                "username" in lower && "not found" in lower -> "Username not found."
                "password" in lower && "incorrect" in lower -> "Password is incorrect."
                "disabled" in lower -> "This account is disabled."
                else -> "Username or password is incorrect."
            }
        }
    }

    companion object {
        private const val SCREEN_LOGIN = "login"
        private const val SCREEN_SIGNUP = "signup"
        private const val SCREEN_LOADING = "loading"
        private const val SCREEN_DASHBOARD = "dashboard"
        private const val SCREEN_PRODUCT_DETAIL = "product_detail"
        private const val SCREEN_ERROR = "error"
        private const val REALTIME_REFRESH_MS = 15000L
        private val PageBackground = Color.rgb(238, 247, 248)
        private val DeepWater = Color.rgb(9, 67, 85)
        private val Accent = Color.rgb(0, 139, 161)
        private val SoftAqua = Color.rgb(183, 232, 235)
        private val Ink = Color.rgb(22, 34, 48)
        private val Muted = Color.rgb(101, 116, 139)
        private val Stroke = Color.rgb(211, 228, 232)
        private val Success = Color.rgb(22, 130, 88)
        private val Warning = Color.rgb(184, 115, 24)
        private val Danger = Color.rgb(190, 45, 62)
    }
}
