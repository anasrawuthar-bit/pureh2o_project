package com.corezyn.pureh2o

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Intent
import android.content.IntentFilter
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.BitmapFactory
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import androidx.core.graphics.drawable.toDrawable
import androidx.core.net.toUri
import androidx.core.view.isEmpty
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.text.Editable
import android.text.TextWatcher
import android.text.method.PasswordTransformationMethod
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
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
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import org.json.JSONArray
import org.json.JSONObject
import java.net.URL
import java.util.Locale
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity() {
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())
    private lateinit var mainShell: LinearLayout
    private lateinit var root: LinearLayout
    private lateinit var scrollView: ScrollView
    private lateinit var bottomBar: LinearLayout
    private var currentScreen = SCREEN_LOGIN
    private var hasCheckedAppUpdateThisSession = false
    private var adminTab = ADMIN_TAB_DASHBOARD
    private var adminDaysFilter = 10
    private var adminClientSearchQuery = ""
    private var lastDashboard: JSONObject? = null
    private var lastNotifications: JSONArray? = null
    private var lastProfile: JSONObject? = null
    private var lastMaintenance: Map<Int, JSONObject> = emptyMap()
    private var lastAdminReports: JSONObject? = null
    private var lastAdminClients: JSONArray? = null
    private var lastAdminProducts: JSONArray? = null
    private var currentProductId: Int? = null
    private var currentProductAssignment: JSONObject? = null
    private var currentAdminWorkspaceClientId: Int? = null
    private var currentAdminWorkspaceMaintenance: Map<Int, JSONObject> = emptyMap()
    private var isSilentRefreshRunning = false
    private var profilePhotoPickHandler: ((Uri) -> Unit)? = null
    private var pendingLocationResultHandler: ((String?) -> Unit)? = null
    private val realtimeRefreshRunnable = object : Runnable {
        override fun run() {
            refreshCurrentScreenSilently()
            mainHandler.postDelayed(this, REALTIME_REFRESH_MS)
        }
    }
    private data class LocalSnapshot(
        val dashboard: JSONObject,
        val notifications: JSONArray,
        val profile: JSONObject,
        val maintenance: Map<Int, JSONObject>,
        val adminReports: JSONObject? = null,
        val adminClients: JSONArray? = null,
        val adminProducts: JSONArray? = null,
    )

    private val notificationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                createNotificationChannel()
                if (!ApiClient.authToken(this).isNullOrBlank() && ApiClient.hasServerUrl()) {
                    DeviceRegistrar.registerCurrentDevice(this)
                }
            }
        }

    private val pushReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (currentScreen == SCREEN_DASHBOARD && !ApiClient.authToken(this@MainActivity).isNullOrBlank()) {
                refreshCurrentScreenSilently()
            }
        }
    }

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
        if (savedInstanceState == null) NotificationHelper.clearTrayOnTap(this, intent)
        ApiClient.init(this)
        createNotificationChannel()
        requestNotificationPermission()
        window.statusBarColor = Color.rgb(240, 248, 255)
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
        window.navigationBarColor = Color.WHITE

        mainShell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(PageBackground)
        }
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(12), dp(14), dp(18))
        }
        scrollView = ScrollView(this).apply {
            setBackgroundColor(PageBackground)
            isFillViewport = true
            addView(root)
        }
        mainShell.addView(
            scrollView,
            LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                0,
                1f,
            ),
        )
        bottomBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            visibility = View.GONE
            setBackgroundColor(Color.WHITE)
            elevation = dp(12).toFloat()
            setPadding(dp(8), dp(6), dp(8), dp(12))
        }
        mainShell.addView(bottomBar, matchWrap().withTop(dp(2)))
        setContentView(mainShell)
        ViewCompat.setOnApplyWindowInsetsListener(mainShell) { _, insets ->
            val sysBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            root.setPadding(dp(16), sysBars.top + dp(10), dp(16), sysBars.bottom + dp(20))
            bottomBar.setPadding(dp(8), dp(6), dp(8), sysBars.bottom + dp(10))
            insets
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                handleAppBack()
            }
        })

        if (ApiClient.authToken(this).isNullOrBlank() || !ApiClient.hasServerUrl()) {
            showLogin()
        } else {
            showDashboard()
            handleNotificationLaunchIntent(intent)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        NotificationHelper.clearTrayOnTap(this, intent)
        setIntent(intent)
        if (!ApiClient.authToken(this).isNullOrBlank() && ApiClient.hasServerUrl()) {
            handleNotificationLaunchIntent(intent)
        }
    }

    private fun handleNotificationLaunchIntent(launchIntent: Intent?) {
        val extras = launchIntent?.extras ?: return
        val notifIdStr = extras.get("notification_id")?.toString()?.trim().orEmpty()
        val notifId = notifIdStr.toIntOrNull() ?: 0
        val redirectUrl = extras.getString("redirect_url").orEmpty()
        if (notifId <= 0 && redirectUrl.isBlank()) return

        launchIntent.removeExtra("notification_id")
        launchIntent.removeExtra("redirect_url")

        if (notifId > 0) {
            executor.execute {
                runCatching { ApiClient.markNotificationRead(this, notifId) }
                mainHandler.post { refreshCurrentScreenSilently() }
            }
        } else {
            refreshCurrentScreenSilently()
        }
    }

    override fun onResume() {
        super.onResume()
        ContextCompat.registerReceiver(
            this,
            pushReceiver,
            IntentFilter(PureH2oMessagingService.ACTION_PUSH_RECEIVED),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        mainHandler.removeCallbacks(realtimeRefreshRunnable)
        mainHandler.postDelayed(realtimeRefreshRunnable, REALTIME_REFRESH_MS)
    }

    override fun onPause() {
        runCatching { unregisterReceiver(pushReceiver) }
        mainHandler.removeCallbacks(realtimeRefreshRunnable)
        super.onPause()
    }

    internal fun showLogin() {
        ensureNativeShell()
        currentScreen = SCREEN_LOGIN
        currentProductId = null
        currentProductAssignment = null
        currentAdminWorkspaceClientId = null
        root.removeAllViews()
        root.gravity = Gravity.CENTER_VERTICAL

        // ── Gradient header ──────────────────────────────────────────
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = gradientDrawable()
            setPadding(dp(24), dp(28), dp(24), dp(28))
        }
        header.addView(logoView(dp(58)), LinearLayout.LayoutParams(dp(58), dp(58)).withEnd(dp(14)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label("Pure H2O", 32f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label("Service & maintenance dashboard", 14f, Color.argb(204, 255, 255, 255), Typeface.NORMAL).withTop(dp(5)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(20)))
        // ─────────────────────────────────────────────────────────────

        val form = card()
        val heading = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        heading.addView(label("Sign in", 24f, Ink, Typeface.BOLD), weightWrap(1f))
        heading.addView(label("Server", 13f, Muted, Typeface.NORMAL).apply {
            gravity = Gravity.CENTER
            minHeight = dp(48)
            minWidth = dp(48)
            isFocusable = true
            contentDescription = "Change server address"
            setOnClickListener { showServerConfigDialog() }
        })
        form.addView(heading)
        form.addView(label("Enter your registered mobile number to continue.", 14f, Muted, Typeface.NORMAL).withTop(dp(4)))

        val loginInput = input("Registered mobile number (e.g. 9876543210)").apply {
            inputType = InputType.TYPE_CLASS_PHONE
        }

        val status = label("", 13f, Danger, Typeface.BOLD)
        val button = primaryButton("Login")
        val signupButton = secondaryButton("Create account")
        val progress = ProgressBar(this).apply { visibility = View.GONE }


        form.addView(loginInput, matchWrap().withTop(dp(12)))
        form.addView(button, matchWrap().withTop(dp(20)))
        form.addView(signupButton, matchWrap().withTop(dp(10)))
        form.addView(progress, centerWrap().withTop(dp(12)))
        form.addView(status, matchWrap().withTop(dp(8)))
        root.addView(form)

        signupButton.setOnClickListener {
            showSignup()
        }

        button.setOnClickListener {
            val login = loginInput.text.toString().trim()
            if (login.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Please enter your registered mobile number."
                return@setOnClickListener
            }
            val digits = login.filter { it.isDigit() }
            if (digits.length < 10 && !login.any { it.isLetter() }) {
                status.setTextColor(Danger)
                status.text = "Please enter a valid 10-digit mobile number."
                return@setOnClickListener
            }

            progress.visibility = View.VISIBLE
            status.text = "Signing in..."
            status.setTextColor(Accent)
            button.isEnabled = false
            executor.execute {
                try {
                    val response = ApiClient.login(login)
                    val token = response.getString("token")
                    val user = response.getJSONObject("user")
                    ApiClient.saveSession(
                        this,
                        token,
                        user.optString("username", login),
                        user.optString("role", "client"),
                    )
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
                        status.setTextColor(Danger)
                        status.text = error.loginMessage()
                    }
                }
            }
        }
    }

    private fun showServerConfigDialog(onUpdated: (() -> Unit)? = null) {
        val input = EditText(this).apply {
            setText(ApiClient.serverUrl().trimEnd('/'))
            hint = "https://your-server.com"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setPadding(dp(16), dp(12), dp(16), dp(12))
        }
        AlertDialog.Builder(this)
            .setTitle("Server URL")
            .setMessage("Enter the backend server URL:")
            .setView(input)
            .setPositiveButton("Save") { _, _ ->
                val newUrl = input.text.toString().trim()
                if (newUrl.isNotBlank()) {
                    ApiClient.setServerUrl(this, newUrl)
                    toast("Server URL updated")
                    onUpdated?.invoke()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    internal fun showSignup() {
        ensureNativeShell()
        currentScreen = SCREEN_SIGNUP
        currentProductId = null
        currentProductAssignment = null
        currentAdminWorkspaceClientId = null
        root.removeAllViews()
        root.gravity = Gravity.CENTER_VERTICAL

        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = gradientDrawable()
            setPadding(dp(24), dp(26), dp(24), dp(26))
        }
        header.addView(logoView(dp(56)), LinearLayout.LayoutParams(dp(56), dp(56)).withEnd(dp(14)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label("Create Account", 28f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label("Register as a Pure H2O client", 14f, Color.argb(204, 255, 255, 255), Typeface.NORMAL).withTop(dp(5)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(20)))

        val form = card()
        val usernameInput = input("Client name")
        val emailInput = input("Email optional").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        }
        val phoneInput = input("Mobile number").apply {
            inputType = InputType.TYPE_CLASS_PHONE
            hint = "+91XXXXXXXXXX"
        }
        val addressInput = input("Address").apply {
            setSingleLine(false)
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        val createButton = primaryButton("Submit signup")
        val backButton = secondaryButton("Back to login")
        val progress = ProgressBar(this).apply { visibility = View.GONE }

        form.addView(label("Signup", 24f, Ink, Typeface.BOLD))
        form.addView(label("Admin approval is required before login.", 14f, Muted, Typeface.NORMAL).withTop(dp(4)))
        form.addView(usernameInput, matchWrap().withTop(dp(18)))
        form.addView(phoneInput, matchWrap().withTop(dp(12)))
        form.addView(emailInput, matchWrap().withTop(dp(12)))
        form.addView(addressInput, matchWrap().withTop(dp(12)))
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

            if (username.isBlank() || phone.isBlank() || address.isBlank()) {
                status.text = "Name, mobile number, and address are required."
                return@setOnClickListener
            }

            progress.visibility = View.VISIBLE
            createButton.isEnabled = false
            backButton.isEnabled = false
            status.text = "Creating account..."
            executor.execute {
                try {
                    val response = ApiClient.register(username = username, email = email, phone = phone, address = address)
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

    internal fun showDashboard() {
        if (!ApiClient.hasServerUrl()) {
            showLogin()
            return
        }
        ensureNativeShell()
        checkForAppUpdate(manual = false)
        currentScreen = SCREEN_LOADING
        currentProductId = null
        currentProductAssignment = null
        currentAdminWorkspaceClientId = null
        root.removeAllViews()
        root.gravity = Gravity.NO_GRAVITY
        header("Welcome, ${ApiClient.username(this)}", "Refreshing your service status")

        val loading = card()
        loading.addView(label("Loading dashboard", 19f, Ink, Typeface.BOLD))
        loading.addView(label("Loading your dashboard.", 14f, Muted, Typeface.NORMAL).withTop(dp(4)))
        loading.addView(ProgressBar(this), centerWrap().withTop(dp(14)))
        root.addView(loading)

        val savedSnapshot = cachedSnapshot()
        savedSnapshot?.let { snapshot ->
            renderDashboard(snapshot.dashboard, snapshot.notifications, snapshot.profile, snapshot.maintenance, snapshot.adminReports, snapshot.adminClients, snapshot.adminProducts)
        }
        val dashboardToken = ApiClient.authToken(this)
        executor.execute {
            try {
                val snapshot = loadDashboardSnapshot(
                    cachedMaintenance = savedSnapshot?.maintenance.orEmpty(),
                    refreshAllMaintenance = savedSnapshot == null,
                )
                mainHandler.post {
                    if (isDestroyed || dashboardToken != ApiClient.authToken(this)) return@post
                    persistSnapshot(snapshot)
                    if (currentScreen != SCREEN_LOADING && currentScreen != SCREEN_DASHBOARD) return@post
                    renderDashboard(
                        snapshot.dashboard,
                        snapshot.notifications,
                        snapshot.profile,
                        snapshot.maintenance,
                        snapshot.adminReports,
                        snapshot.adminClients,
                        snapshot.adminProducts,
                    )
                }
                DeviceRegistrar.registerCurrentDevice(this) { _ -> }
            } catch (error: Exception) {
                if (cachedSnapshot() == null) {
                    mainHandler.post {
                        if (!isDestroyed && currentScreen == SCREEN_LOADING && dashboardToken == ApiClient.authToken(this)) {
                            showError(error.cleanMessage())
                        }
                    }
                }
            }
        }
    }

    private fun loadDashboardSnapshot(
        cachedMaintenance: Map<Int, JSONObject> = emptyMap(),
        refreshMaintenanceFor: Int? = null,
        refreshAllMaintenance: Boolean = true,
    ): LocalSnapshot {
        val dashboard = ApiClient.dashboard(this, adminDaysFilter)
        val notifications = ApiClient.notifications(this).getJSONArray("notifications")
        val profile = ApiClient.profile(this)
        val isAdmin = dashboard.optString("role", profile.optString("role")) == "admin"
        val maintenance = if (isAdmin) {
            emptyMap()
        } else {
            val products = dashboard.optJSONArray("products") ?: JSONArray()
            val currentIds = (0 until products.length()).map { products.getJSONObject(it).optInt("id") }.toSet()
            cachedMaintenance.filterKeys { it in currentIds } +
                loadMaintenanceInfo(products, refreshAllMaintenance, refreshMaintenanceFor)
        }
        val adminReports = if (isAdmin) runCatching { ApiClient.adminReports(this) }.getOrNull() else null
        val adminClients = if (isAdmin) runCatching { ApiClient.adminClients(this) }.getOrNull() else null
        val adminProducts = if (isAdmin) runCatching { ApiClient.products(this) }.getOrNull() else null
        return LocalSnapshot(
            dashboard,
            notifications,
            profile,
            maintenance,
            adminReports,
            adminClients,
            adminProducts,
        )
    }

    private fun loadMaintenanceInfo(products: JSONArray, refreshAll: Boolean, assignmentToRefresh: Int?): Map<Int, JSONObject> {
        val result = mutableMapOf<Int, JSONObject>()
        for (index in 0 until products.length()) {
            val assignment = products.getJSONObject(index)
            val assignmentId = assignment.optInt("id", 0)
            if (assignmentId > 0 && (refreshAll || assignmentId == assignmentToRefresh)) {
                try {
                    result[assignmentId] = ApiClient.maintenanceInfo(this, assignmentId)
                } catch (_: Exception) {
                    // Keep the dashboard usable even if one assignment detail call fails.
                }
            }
        }
        return result
    }

    private fun persistSnapshot(snapshot: LocalSnapshot) {
        ApiClient.saveDashboardSnapshot(this, JSONObject().apply {
            put("dashboard", snapshot.dashboard)
            put("notifications", snapshot.notifications)
            put("profile", snapshot.profile)
            put("maintenance", JSONObject().apply {
                snapshot.maintenance.forEach { (id, value) -> put(id.toString(), value) }
            })
            snapshot.adminReports?.let { put("adminReports", it) }
            snapshot.adminClients?.let { put("adminClients", it) }
            snapshot.adminProducts?.let { put("adminProducts", it) }
        })
    }

    private fun cachedSnapshot(): LocalSnapshot? {
        val saved = ApiClient.dashboardSnapshot(this) ?: return null
        return runCatching {
            val maintenanceObject = saved.optJSONObject("maintenance") ?: JSONObject()
            val maintenance = mutableMapOf<Int, JSONObject>()
            maintenanceObject.keys().forEach { key ->
                key.toIntOrNull()?.let { maintenance[it] = maintenanceObject.getJSONObject(key) }
            }
            LocalSnapshot(
                saved.getJSONObject("dashboard"), saved.optJSONArray("notifications") ?: JSONArray(),
                saved.getJSONObject("profile"), maintenance, saved.optJSONObject("adminReports"),
                saved.optJSONArray("adminClients"), saved.optJSONArray("adminProducts"),
            )
        }.getOrNull()
    }

    private fun renderDashboard(
        dashboard: JSONObject,
        notifications: JSONArray,
        profile: JSONObject,
        maintenance: Map<Int, JSONObject>,
        adminReports: JSONObject? = null,
        adminClients: JSONArray? = null,
        adminProducts: JSONArray? = null,
    ) {
        currentScreen = SCREEN_DASHBOARD
        currentProductId = null
        currentProductAssignment = null
        currentAdminWorkspaceClientId = null
        currentAdminWorkspaceMaintenance = emptyMap()
        lastDashboard = dashboard
        lastNotifications = notifications
        lastProfile = profile
        lastMaintenance = maintenance
        lastAdminReports = adminReports
        lastAdminClients = adminClients
        lastAdminProducts = adminProducts
        syncNativeNotificationBadge(notifications)
        root.removeAllViews()
        root.gravity = Gravity.NO_GRAVITY

        if (dashboard.optString("role", profile.optString("role")) == "admin") {
            renderAdminDashboard(dashboard, profile, adminReports, adminClients, adminProducts)
            return
        }
        hideAdminBottomNavigation()

        val products = dashboard.optJSONArray("products") ?: JSONArray()
        val alerts = dashboard.optJSONArray("spare_alerts") ?: JSONArray()

        dashboardHeader(
            title = "My dashboard",
            subtitle = ApiClient.username(this),
            profile = profile,
        )
        if (alerts.length() > 0) {
            sectionTitle("Maintenance due")
            for (index in 0 until minOf(alerts.length(), 6)) {
                alertCard(alerts.getJSONObject(index), products, maintenance)
            }
        }

        sectionTitle("My purifiers")
        if (products.length() == 0) {
            emptyCard("No active products", "Assigned products will appear here after admin approval.")
        } else {
            for (index in 0 until products.length()) {
                val assignment = products.getJSONObject(index)
                productCard(assignment, maintenance[assignment.optInt("id")])
            }
        }
        addClientSupportCard()
    }

    private fun renderAdminDashboard(
        dashboard: JSONObject,
        profile: JSONObject,
        adminReports: JSONObject?,
        adminClients: JSONArray?,
        adminProducts: JSONArray?,
    ) {
        val metrics = adminReports ?: dashboard
        val totalClients = metrics.optInt("total_clients", dashboard.optInt("total_clients", 0))
        val pendingClients = metrics.optInt("pending_clients", dashboard.optInt("pending_clients", 0))
        val assignedClients = metrics.optInt("assigned_clients", dashboard.optInt("assigned_clients", 0))
        val totalProducts = adminProducts?.length()
            ?: metrics.optInt("total_products", dashboard.optInt("total_products", 0))
        val dueSoon = metrics.optInt("maintenance_due_soon", dashboard.optInt("spare_alert_due_soon", 0))
        val overdue = metrics.optInt("maintenance_overdue", dashboard.optInt("spare_alert_overdue", 0))
        val spareAlertTotal = dashboard.optInt("spare_alert_total", dueSoon + overdue)

        dashboardHeader(
            title = adminTabTitle(adminTab),
            subtitle = adminTabSubtitle(adminTab),
            profile = profile,
        )

        when (adminTab) {
            ADMIN_TAB_CLIENTS -> renderAdminClientsPage(adminClients, adminProducts, totalClients, pendingClients, assignedClients)
            ADMIN_TAB_PRODUCTS -> renderAdminProductsPage(adminProducts, totalProducts)
            ADMIN_TAB_REPORTS -> renderAdminReportsPage(metrics, assignedClients)
            else -> renderAdminOverviewPage(
                dashboard,
                totalClients,
                pendingClients,
                assignedClients,
                totalProducts,
                spareAlertTotal,
                dueSoon,
                overdue,
            )
        }
        renderAdminBottomNavigation(adminTab)
    }

    private fun addClientSupportCard() {
        val supportCard = card()
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        supportCard.addView(content)
        root.addView(supportCard, matchWrap().withBottom(dp(12)))

        fun renderLoading() {
            content.removeAllViews()
            content.addView(label("Support", 18f, Ink, Typeface.BOLD))
            content.addView(label("Loading support contact...", 13f, Muted, Typeface.NORMAL).withTop(dp(4)))
        }

        fun renderContact(contact: JSONObject) {
            content.removeAllViews()
            val companyName = contact.optString("company_name", "Pure H2O")
            val phone = contact.optString("support_phone")
            val optionalPhone = contact.optString("support_phone_optional")
            val email = contact.optString("support_email")

            val top = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val textBox = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                addView(label("Need help?", 17f, Ink, Typeface.BOLD))
                addView(label(companyName, 12.5f, Muted, Typeface.NORMAL).withTop(dp(2)))
            }
            top.addView(textBox, weightWrap(1f))
            content.addView(top)

            val contactStrip = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(Color.rgb(244, 249, 253), dp(14), Stroke)
                setPadding(dp(12), dp(10), dp(12), dp(10))
                addView(
                    label(
                        phone.ifBlank { "Support phone is not configured." },
                        14f,
                        if (phone.isBlank()) Muted else Ink,
                        Typeface.BOLD,
                    ),
                )
                if (optionalPhone.isNotBlank()) {
                    addView(label("Alt: $optionalPhone", 12f, Muted, Typeface.NORMAL).withTop(dp(2)))
                }
                if (email.isNotBlank()) {
                    addView(label(email, 12f, Muted, Typeface.NORMAL).withTop(dp(2)))
                }
            }
            content.addView(contactStrip, matchWrap().withTop(dp(10)))

            val actions = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val callButton = compactButton("Call", Accent).apply {
                minimumHeight = dp(44)
                if (phone.isBlank()) {
                    setDisabledCompactStyle()
                } else {
                    setOnClickListener {
                        logSupportActionAndOpen(
                            phone = phone,
                            sourceScreen = "client_dashboard_call",
                            note = "Client opened phone support from Android app.",
                            openWhatsApp = false,
                        )
                    }
                }
            }
            val whatsappButton = compactButton("WhatsApp", Success).apply {
                minimumHeight = dp(44)
                if (phone.isBlank()) {
                    setDisabledCompactStyle()
                } else {
                    setOnClickListener {
                        logSupportActionAndOpen(
                            phone = phone,
                            sourceScreen = "client_dashboard_whatsapp",
                            note = "Client opened WhatsApp support from Android app.",
                            openWhatsApp = true,
                        )
                    }
                }
            }
            actions.addView(callButton, weightWrap(1f).withEnd(dp(10)))
            actions.addView(whatsappButton, weightWrap(1f))
            content.addView(actions, matchWrap().withTop(dp(10)))
        }

        val cache = getSharedPreferences("support_contacts", MODE_PRIVATE)
        val server = ApiClient.serverUrl()
        val cached = cache.getString(server, null)?.let { runCatching { JSONObject(it) }.getOrNull() }
        if (cached != null) renderContact(cached) else renderLoading()

        executor.execute {
            try {
                val contact = ApiClient.supportContact(this)
                if (ApiClient.serverUrl() != server) return@execute
                cache.edit().putString(server, contact.toString()).apply()
                mainHandler.post {
                    if (currentScreen == SCREEN_DASHBOARD && ApiClient.serverUrl() == server) {
                        renderContact(contact)
                    }
                }
            } catch (_: Exception) {
                if (cached == null) mainHandler.post {
                    content.removeAllViews()
                    content.addView(label("Support", 18f, Ink, Typeface.BOLD))
                    content.addView(label("Connect to the internet to load support contact details.",
                        13f, Muted, Typeface.NORMAL).withTop(dp(5)))
                }
            }
        }
    }

    private fun renderAdminOverviewPage(
        dashboard: JSONObject,
        totalClients: Int,
        pendingClients: Int,
        assignedClients: Int,
        totalProducts: Int,
        spareAlertTotal: Int,
        dueSoon: Int,
        overdue: Int,
    ) {
        statRow(
            Triple("Clients", totalClients.toString(), "Total"),
            Triple("Assigned", assignedClients.toString(), "Active"),
            Triple("Products", totalProducts.toString(), "Catalog"),
        )

        val alerts = dashboard.optJSONArray("spare_alerts") ?: JSONArray()
        val daysFilter = dashboard.optInt("days_filter", adminDaysFilter)
        adminDaysFilter = daysFilter

        sectionTitle("Upcoming Spare Changes")
        val controlCard = card()
        controlCard.addView(rowText("Visible Alerts", "${alerts.length()} of $spareAlertTotal", if (spareAlertTotal > 0) Warning else Success))
        controlCard.addView(label("Review due spares, approve client replacement requests, or send WhatsApp reminders.", 13f, Muted, Typeface.NORMAL).withTop(dp(6)))
        val serviceGrid = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        serviceGrid.addView(productDetailChip("Due soon", dueSoon.toString(), if (dueSoon > 0) Warning else Success), weightWrap(1f).withEnd(dp(8)))
        serviceGrid.addView(productDetailChip("Overdue", overdue.toString(), if (overdue > 0) Danger else Success), weightWrap(1f))
        controlCard.addView(serviceGrid, matchWrap().withTop(dp(12)))
        val daysButton = secondaryButton("Show spare alerts: $daysFilter days").apply {
            setOnClickListener { showAdminDaysFilterDialog(dashboard.optJSONArray("days_filter_options")) }
        }
        controlCard.addView(daysButton, matchWrap().withTop(dp(12)))
        root.addView(controlCard, matchWrap().withBottom(dp(10)))

        if (alerts.length() == 0) {
            emptyCard("No spare alerts", "No spare changes are due in the selected days.")
        } else {
            for (index in 0 until alerts.length()) {
                val row = adminSpareAlertCard(
                    alerts.getJSONObject(index),
                    daysFilter,
                )
                root.addView(row, matchWrap().withBottom(dp(10)))
            }
        }
    }

    private fun renderAdminClientsPage(
        adminClients: JSONArray?,
        adminProducts: JSONArray?,
        totalClients: Int,
        pendingClients: Int,
        assignedClients: Int,
    ) {
        statRow(
            Triple("Clients", totalClients.toString(), "Total"),
            Triple("Pending", pendingClients.toString(), "Review"),
            Triple("Approved", assignedClients.toString(), "Active"),
        )
        sectionTitle("Client Queue")
        val actionCard = card()
        val actionTop = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val actionText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(label("Client Actions", 18f, Ink, Typeface.BOLD))
            addView(label("Add a client, then assign products from the workspace.", 12f, Muted, Typeface.NORMAL).withTop(dp(3)))
        }
        actionTop.addView(actionText, weightWrap(1f))
        val addClientButton = primaryButton("Add Client")
        actionTop.addView(addClientButton, LinearLayout.LayoutParams(dp(132), dp(48)))
        actionCard.addView(actionTop)
        addClientButton.setOnClickListener { showAddAdminClientDialog() }
        root.addView(actionCard, matchWrap().withBottom(dp(10)))
        if (adminClients == null) {
            emptyCard("Client list unavailable", "Dashboard counts are visible, but the client list could not be loaded.")
            return
        }
        val orderedClients = orderedAdminClients(adminClients)
        if (orderedClients.isEmpty()) {
            emptyCard("No clients yet", "New registrations will appear here.")
            return
        }

        val searchCard = card()
        searchCard.addView(label("Search clients", 16f, Ink, Typeface.BOLD))
        searchCard.addView(label("Search by name, phone, product, or spare.", 12f, Muted, Typeface.NORMAL).withTop(dp(3)))
        val searchInput = input("Search clients").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            setText(adminClientSearchQuery)
            setSelection(text.length)
        }
        searchCard.addView(searchInput, matchWrap().withTop(dp(10)))
        root.addView(searchCard, matchWrap().withBottom(dp(10)))

        val listContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        val clientRows = orderedClients.map { client ->
            val view = adminClientCard(client, adminProducts)
            listContainer.addView(view, matchWrap().withBottom(dp(10)))
            client to view
        }
        root.addView(listContainer, matchWrap())

        val noMatchesCard = card().apply {
            addView(label("No matching clients", 17f, Ink, Typeface.BOLD))
            addView(label("Try a different name, phone, product, or spare.", 13f, Muted, Typeface.NORMAL).withTop(dp(5)))
            visibility = View.GONE
        }
        root.addView(noMatchesCard, matchWrap())

        fun applySearch(rawQuery: String) {
            val query = rawQuery.trim().lowercase(Locale.US)
            var visibleCount = 0
            clientRows.forEach { (client, view) ->
                val matches = query.isBlank() ||
                    adminClientSearchText(client, adminProducts).contains(query)
                view.visibility = if (matches) View.VISIBLE else View.GONE
                if (matches) {
                    visibleCount += 1
                }
            }
            noMatchesCard.visibility = if (visibleCount == 0) View.VISIBLE else View.GONE
        }

        searchInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                adminClientSearchQuery = s?.toString().orEmpty()
                applySearch(adminClientSearchQuery)
            }
            override fun afterTextChanged(s: Editable?) = Unit
        })
        applySearch(adminClientSearchQuery)
    }

    private fun renderAdminProductsPage(adminProducts: JSONArray?, totalProducts: Int) {
        val spareCount = countAdminProductSpares(adminProducts)
        statRow(
            Triple("Products", totalProducts.toString(), "Catalog"),
            Triple("Spares", spareCount.toString(), "Linked"),
            Triple("Ready", if ((adminProducts?.length() ?: 0) > 0) "Yes" else "No", "API"),
        )
        root.addView(productCatalogHeader(totalProducts, spareCount), matchWrap().withBottom(dp(10)))
        if (adminProducts == null) {
            emptyCard("Product list unavailable", "Product counts are visible, but catalog details could not be loaded.")
            return
        }
        if (adminProducts.length() == 0) {
            emptyCard("No products yet", "Add your first product with image and spare schedule.")
            return
        }
        for (index in 0 until adminProducts.length()) {
            root.addView(adminProductCard(adminProducts.getJSONObject(index)), matchWrap().withBottom(dp(10)))
        }
    }

    private fun productCatalogHeader(totalProducts: Int, spareCount: Int): LinearLayout {
        return card().apply {
            val top = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val textBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label("Product Catalog", 20f, Ink, Typeface.BOLD))
                addView(label("$totalProducts products - $spareCount spare schedules", 13f, Muted, Typeface.BOLD).withTop(dp(3)))
            }
            top.addView(textBox, weightWrap(1f))
            addView(top)

            val actions = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            val spareButton = secondaryButton("Add Spare")
            val productButton = primaryButton("Add Product")
            actions.addView(spareButton, weightWrap(1f).withEnd(dp(10)))
            actions.addView(productButton, weightWrap(1f))
            addView(actions, matchWrap().withTop(dp(14)))

            spareButton.setOnClickListener { showAddSpareTemplateDialog() }
            productButton.setOnClickListener { showAddProductDialog() }
        }
    }

    private fun renderAdminReportsPage(metrics: JSONObject, assignedClients: Int) {
        sectionTitle("Reports")
        val reportCard = card()
        reportCard.addView(rowText("Business Snapshot", "${metrics.optInt("assignment_rate", 0)}% assigned", Accent))
        reportCard.addView(adminMetricLine("Active clients", metrics.optInt("active_clients", assignedClients).toString(), Success))
        reportCard.addView(adminMetricLine("Recent registrations", metrics.optInt("recent_registrations", 0).toString(), Accent))
        reportCard.addView(adminMetricLine("Parts accepted", metrics.optInt("parts_sales_total", 0).toString(), Success))
        reportCard.addView(adminMetricLine("Parts denied", metrics.optInt("parts_denied_total", 0).toString(), Danger))
        reportCard.addView(adminMetricLine("Acceptance rate", "${metrics.optInt("parts_acceptance_rate", 0)}%", Accent))
        root.addView(reportCard, matchWrap().withBottom(dp(10)))

        val topParts = metrics.optJSONArray("top_parts_sales")
        sectionTitle("Top Spare Sales")
        if (topParts == null || topParts.length() == 0) {
            emptyCard("No spare sales yet", "Accepted replacement history will appear in reports.")
            return
        }
        val topCard = card()
        for (index in 0 until topParts.length()) {
            val item = topParts.getJSONObject(index)
            val spareName = item.optString("spare__name").ifBlank { "Spare" }
            val productName = item.optString("client_product__product__name").ifBlank { "Product" }
            val soldCount = item.optInt("total_sold", 0)
            topCard.addView(adminMetricLine("$spareName - $productName", soldCount.toString(), Success))
        }
        root.addView(topCard, matchWrap().withBottom(dp(10)))
    }

    private fun countAdminProductSpares(products: JSONArray?): Int {
        if (products == null) {
            return 0
        }
        var count = 0
        for (index in 0 until products.length()) {
            count += products.getJSONObject(index).optJSONArray("spares")?.length() ?: 0
        }
        return count
    }

    private fun adminClientSearchText(client: JSONObject, products: JSONArray?): String {
        val parts = mutableListOf(
            client.optString("username"),
            client.optString("email"),
            client.optString("phone"),
            client.optString("address"),
            client.optString("location"),
        )
        val assignments = adminClientAssignments(client)
        for (index in 0 until assignments.length()) {
            val assignment = assignments.getJSONObject(index)
            val product = findAdminProduct(products, assignment.optInt("product_id", 0))
            parts.add(assignment.optString("product_name"))
            parts.add(assignment.optString("product_description"))
            parts.add(product?.optString("name").orEmpty())
            parts.add(product?.optString("description").orEmpty())
            val spares = assignmentSpareArray(assignment, products)
            for (spareIndex in 0 until spares.length()) {
                val spare = spares.getJSONObject(spareIndex)
                parts.add(spare.optString("spare_name"))
                parts.add(spare.optString("name"))
                parts.add(spare.optString("duration"))
            }
        }
        return parts.joinToString(" ").lowercase(Locale.US)
    }

    private fun adminTabTitle(tab: String): String {
        return when (tab) {
            ADMIN_TAB_CLIENTS -> "Clients"
            ADMIN_TAB_PRODUCTS -> "Products"
            ADMIN_TAB_REPORTS -> "Reports"
            else -> "Admin Dashboard"
        }
    }

    private fun adminTabSubtitle(tab: String): String {
        return when (tab) {
            ADMIN_TAB_CLIENTS -> "Manage client approvals and product assignments"
            ADMIN_TAB_PRODUCTS -> "Manage product catalog, photos, and spare schedule"
            ADMIN_TAB_REPORTS -> "Track service activity and spare replacement quality"
            else -> "Hello ${ApiClient.username(this)}, service overview is ready"
        }
    }

    private fun renderAdminBottomNavigation(selectedTab: String) {
        bottomBar.removeAllViews()
        bottomBar.visibility = View.VISIBLE
        bottomBar.background = rounded(Color.WHITE, 0)
        bottomBar.elevation = dp(8).toFloat()
        bottomBar.setPadding(dp(8), dp(6), dp(8), dp(6))
        listOf(
            ADMIN_TAB_DASHBOARD to "Dashboard",
            ADMIN_TAB_CLIENTS to "Clients",
            ADMIN_TAB_PRODUCTS to "Products",
            ADMIN_TAB_REPORTS to "Reports",
        ).forEachIndexed { index, item ->
            val (tab, title) = item
            bottomBar.addView(
                adminNavButton(title, tab == selectedTab).apply {
                    setOnClickListener { switchAdminTab(tab) }
                },
                weightWrap(1f).apply {
                    if (index < 3) { rightMargin = dp(4) }
                },
            )
        }
    }

    private fun hideAdminBottomNavigation() {
        if (::bottomBar.isInitialized) {
            bottomBar.visibility = View.GONE
            bottomBar.removeAllViews()
        }
    }

    private fun switchAdminTab(tab: String) {
        if (adminTab == tab) {
            scrollView.smoothScrollTo(0, 0)
            return
        }
        adminTab = tab
        showCachedDashboardOrReload()
        scrollView.post { scrollView.scrollTo(0, 0) }
    }

    private fun adminNavButton(text: String, selected: Boolean): LinearLayout {
        // Vertical column: icon (top) + label (bottom) with active pill indicator
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            background = if (selected)
                rounded(Color.rgb(232, 244, 253), dp(16))
            else
                rounded(Color.TRANSPARENT, dp(16))
            setPadding(dp(4), dp(8), dp(4), dp(8))
            minimumHeight = dp(64)

            val iconRes = iconForButtonText(text)
            if (iconRes != null) {
                val icon = ImageView(this@MainActivity).apply {
                    setImageResource(iconRes)
                    setColorFilter(if (selected) Accent else Muted)
                    contentDescription = text
                }
                addView(icon, LinearLayout.LayoutParams(dp(24), dp(24)).apply {
                    gravity = Gravity.CENTER_HORIZONTAL
                })
            }

            val lbl = label(text, 10f, if (selected) Accent else Muted, Typeface.BOLD).apply {
                gravity = Gravity.CENTER
            }
            addView(lbl, matchWrap().withTop(dp(4)))

            // Active indicator dot
            if (selected) {
                val dot = android.view.View(this@MainActivity).apply {
                    background = rounded(Accent, dp(999))
                }
                addView(dot, LinearLayout.LayoutParams(dp(20), dp(3)).apply {
                    topMargin = dp(4)
                    gravity = Gravity.CENTER_HORIZONTAL
                })
            }
        }
    }

    private fun adminSpareAlertCard(
        alert: JSONObject,
        daysFilter: Int,
    ): LinearLayout {
        val key = alert.optString("alert_key")
        val statusText = adminAlertStatusText(alert)
        val statusColor = adminAlertStatusColor(alert)
        val reminderStatus = adminReminderStatusText(alert)
        val clientResponse = alert.optString("client_response")
        val phone = alert.optString("client_phone")

        return card().apply {
            val top = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val titleBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label(alert.optString("client_username", "Client"), 17f, Ink, Typeface.BOLD))
                addView(label(alert.optString("client_phone").ifBlank { "No phone number" }, 12f, Muted, Typeface.BOLD).withTop(dp(2)))
            }
            top.addView(titleBox, weightWrap(1f))
            top.addView(pill(statusText, statusColor))
            addView(top)

            addView(infoStrip(
                alert.optString("product_name", "Product"),
                "${alert.optString("spare_name", "Spare")} - due ${alert.optString("due_date", "not set")}",
                statusColor,
            ))
            if (clientResponse == "accepted" && alert.optString("response_note").isNotBlank()) {
                addView(label(alert.optString("response_note"), 12f, Accent, Typeface.BOLD).withTop(dp(8)))
            }
            addView(adminMetricLine("Reminder sent", reminderStatus, if (reminderStatus == "Sent") Success else Muted))

            val actions = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            actions.addView(compactButton("Profile", Accent).apply {
                setOnClickListener { showAdminClientFromAlert(alert) }
            }, weightWrap(1f).withEnd(dp(8)))
            val callButton = compactButton("Call", Success).apply {
                if (phone.isBlank()) {
                    setDisabledCompactStyle()
                } else {
                    setOnClickListener { openDial(phone) }
                }
            }
            actions.addView(callButton, weightWrap(1f).withEnd(dp(8)))
            val whatsappButton = compactButton("WhatsApp", Success).apply {
                val url = alert.optString("whatsapp_url")
                if (url.isBlank()) {
                    setDisabledCompactStyle()
                } else {
                    setOnClickListener { openExternalUrl(url) }
                }
            }
            actions.addView(whatsappButton, weightWrap(1f))
            addView(actions, matchWrap().withTop(dp(10)))

            if (clientResponse == "accepted") {
                val decisionActions = LinearLayout(this@MainActivity).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                if (alert.optInt("days_left", 0) <= REPLACEMENT_WINDOW_DAYS) {
                    decisionActions.addView(compactButton("Approve", Success).apply {
                        setOnClickListener { showAdminSpareDecisionDialog(alert, approve = true) }
                    }, weightWrap(1f).withEnd(dp(8)))
                } else {
                    decisionActions.addView(label("Available within 30 days", 12f, Muted, Typeface.BOLD), weightWrap(1f).withEnd(dp(8)))
                }
                decisionActions.addView(compactButton("Deny", Danger).apply {
                    setOnClickListener { showAdminSpareDecisionDialog(alert, approve = false) }
                }, weightWrap(1f))
                addView(decisionActions, matchWrap().withTop(dp(10)))
            }
        }
    }

    private fun adminAlertStatusText(alert: JSONObject): String {
        if (alert.optString("client_response") == "accepted") {
            return "Awaiting Approval"
        }
        return when (alert.optString("status")) {
            "overdue" -> "Overdue ${alert.optInt("days_overdue")}d"
            "due_today" -> "Due Today"
            "due_soon" -> "Due in ${alert.optInt("days_left")}d"
            else -> "In ${alert.optInt("days_left")}d"
        }
    }

    private fun adminAlertStatusColor(alert: JSONObject): Int {
        if (alert.optString("client_response") == "accepted") {
            return Accent
        }
        return when (alert.optString("status")) {
            "overdue" -> Danger
            "due_today", "due_soon" -> Warning
            else -> Success
        }
    }

    private fun adminReminderStatusText(alert: JSONObject): String {
        val sentCount = alert.optInt("reminder_sent_count", 0)
        val latest = alert.optString("reminder_latest_status")
        return when (latest) {
            "sent" -> "Sent"
            "failed" -> "Failed"
            "skipped" -> "Skipped"
            else -> if (sentCount > 0) "$sentCount sent" else "Not sent"
        }
    }

    private fun showAdminDaysFilterDialog(options: JSONArray?) {
        val values = mutableListOf<Int>()
        if (options != null) {
            for (index in 0 until options.length()) {
                values.add(options.optInt(index))
            }
        }
        if (values.isEmpty()) {
            values.addAll(listOf(5, 10, 15, 20, 30, 45, 60, 90))
        }
        AlertDialog.Builder(this)
            .setTitle("Show spare alerts")
            .setItems(values.map { "$it days" }.toTypedArray()) { dialog, which ->
                adminDaysFilter = values[which]
                dialog.dismiss()
                showDashboard()
            }
            .show()
    }

    private fun showSendAdminSpareReminderDialog(selectedKeys: List<String>, daysFilter: Int) {
        if (selectedKeys.isEmpty()) {
            toast("Select at least one reminder.")
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Send WhatsApp Reminder")
            .setMessage("Send reminder for ${selectedKeys.size} selected spare alert(s)?")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Send") { dialog, _ ->
                dialog.dismiss()
                val keys = JSONArray()
                selectedKeys.forEach { keys.put(it) }
                executor.execute {
                    try {
                        val response = ApiClient.sendAdminSpareReminders(this, keys, daysFilter)
                        mainHandler.post {
                            toast(response.optString("message").ifBlank { "Reminder sent" })
                            showDashboard()
                        }
                    } catch (error: Exception) {
                        mainHandler.post { toast(error.cleanMessage()) }
                    }
                }
            }
            .show()
    }

    private fun showAdminSpareDecisionDialog(alert: JSONObject, approve: Boolean) {
        if (approve && alert.optInt("days_left", 0) > REPLACEMENT_WINDOW_DAYS) {
            toast("Replacement can be approved only within 30 days before the due date.")
            return
        }
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = if (approve) "Confirm Replacement" else "Deny Replacement",
                subtitle = "${alert.optString("spare_name", "Spare")} - ${alert.optString("client_username", "Client")}",
                badgeText = if (approve) "Approve" else "Deny",
                badgeColor = if (approve) Success else Danger,
            ),
            matchWrap().withBottom(dp(12)),
        )
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        val noteInput = input(if (approve) "Technician / Company Name" else "Reason").apply {
            setText(if (approve) alert.optString("response_note").ifBlank { "Approved from dashboard" } else "")
            setSingleLine(false)
            minLines = if (approve) 1 else 3
            gravity = Gravity.TOP or Gravity.START
        }
        val dateInput = input("Replacement Date").apply {
            setText(todayDate())
            visibility = if (approve) View.VISIBLE else View.GONE
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        form.addView(fieldGroup(if (approve) "Technician / Company Name" else "Reason", noteInput))
        if (approve) {
            form.addView(fieldGroup("Replacement Date (YYYY-MM-DD)", dateInput), matchWrap().withTop(dp(10)))
        }
        form.addView(status, matchWrap().withTop(dp(8)))
        shell.addView(form)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val confirmButton = primaryButton(if (approve) "Confirm Replacement" else "Deny Request")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(confirmButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        cancelButton.setOnClickListener { dialog.dismiss() }
        confirmButton.setOnClickListener {
            val note = noteInput.text.toString().trim().ifBlank {
                if (approve) "" else "Denied from dashboard"
            }
            val replacementDate = dateInput.text.toString().trim()
            if (approve && note.isBlank()) {
                status.text = "Technician or company name is required."
                return@setOnClickListener
            }
            if (approve && replacementDate.isBlank()) {
                status.text = "Choose a valid replacement date."
                return@setOnClickListener
            }
            if (approve) {
                val dateError = replacementDateValidationError(replacementDate, alert.optString("due_date"))
                if (dateError != null) {
                    status.text = dateError
                    return@setOnClickListener
                }
            }
            status.setTextColor(Accent)
            status.text = "Saving..."
            confirmButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    val response = ApiClient.respondSpare(
                        this,
                        alert.optInt("client_product_id"),
                        alert.optInt("spare_id"),
                        if (approve) "accept" else "deny",
                        note,
                        if (approve) replacementDate else "",
                    )
                    mainHandler.post {
                        dialog.dismiss()
                        toast(response.optString("message").ifBlank { "Saved" })
                        refreshAfterSuccessfulAction()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        confirmButton.isEnabled = true
                        cancelButton.isEnabled = true
                        status.setTextColor(Danger)
                        status.text = error.cleanMessage()
                    }
                }
            }
        }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showAdminClientFromAlert(alert: JSONObject) {
        val clientId = alert.optInt("client_id", 0)
        val client = findAdminClient(clientId)
        if (client == null) {
            adminTab = ADMIN_TAB_CLIENTS
            showCachedDashboardOrReload()
            toast("Open Clients page")
            return
        }
        openAdminClientWorkspace(client)
    }

    private fun findAdminClient(clientId: Int): JSONObject? {
        return findAdminClientIn(lastAdminClients, clientId)
    }

    private fun findAdminClientIn(clients: JSONArray?, clientId: Int): JSONObject? {
        if (clients == null) {
            return null
        }
        for (index in 0 until clients.length()) {
            val client = clients.getJSONObject(index)
            if (client.optInt("id") == clientId) {
                return client
            }
        }
        return null
    }

    private fun openAdminClientWorkspace(client: JSONObject) {
        val clientId = client.optInt("id", 0)
        currentAdminWorkspaceClientId = clientId
        showAdminClientWorkspace(client, lastAdminProducts, emptyMap(), loading = true)
        executor.execute {
            val maintenance = mutableMapOf<Int, JSONObject>()
            val assignments = adminClientAssignments(client)
            for (index in 0 until assignments.length()) {
                val assignmentId = assignments.getJSONObject(index).optInt("client_product_id", 0)
                if (assignmentId > 0) {
                    runCatching {
                        maintenance[assignmentId] = ApiClient.maintenanceInfo(this, assignmentId)
                    }
                }
            }
            mainHandler.post {
                if (currentScreen == SCREEN_ADMIN_CLIENT_WORKSPACE &&
                    currentAdminWorkspaceClientId == clientId
                ) {
                    val refreshedClient = findAdminClient(clientId) ?: client
                    currentAdminWorkspaceMaintenance = maintenance
                    showAdminClientWorkspace(
                        refreshedClient,
                        lastAdminProducts,
                        maintenance,
                        loading = false,
                    )
                }
            }
        }
    }

    private fun showAdminClientWorkspace(
        client: JSONObject,
        products: JSONArray?,
        maintenanceByAssignment: Map<Int, JSONObject>,
        loading: Boolean,
    ) {
        currentScreen = SCREEN_ADMIN_CLIENT_WORKSPACE
        currentAdminWorkspaceClientId = client.optInt("id", 0)
        currentProductId = null
        currentProductAssignment = null
        root.removeAllViews()
        root.gravity = Gravity.NO_GRAVITY

        val assignments = adminClientAssignments(client)

        detailHeader("Client Workspace", client.optString("username", "Client"))

        val profileCard = card()
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        top.addView(
            profilePhotoView(client.optString("logo"), dp(68)),
            LinearLayout.LayoutParams(dp(68), dp(68)).withEnd(dp(12)),
        )
        val identity = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(label(client.optString("username", "Client"), 21f, Ink, Typeface.BOLD))
            addView(label(client.optString("phone").ifBlank { "No phone added" }, 13f, Muted, Typeface.BOLD).withTop(dp(3)))
        }
        top.addView(identity, weightWrap(1f))
        top.addView(
            pill(
                if (client.optBoolean("is_approved")) "Approved" else "Pending",
                if (client.optBoolean("is_approved")) Success else Warning,
            ),
        )
        profileCard.addView(top)
        val email = client.optString("email").ifBlank { "No email added" }
        val address = client.optString("address").ifBlank { "No address added" }
        profileCard.addView(infoStrip("Email", email, Accent))
        profileCard.addView(infoStrip("Address", address, Muted))
        val location = client.optString("location")
        if (location.isNotBlank()) {
            profileCard.addView(infoStrip("Location", location, Success))
        }
        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        actions.addView(compactButton("Call", Success).apply {
            if (client.optString("phone").isBlank()) {
                setDisabledCompactStyle()
            } else {
                setOnClickListener { openDial(client.optString("phone")) }
            }
        }, weightWrap(1f).withEnd(dp(8)))
        actions.addView(compactButton("Directions", Accent).apply {
            val mapUrl = client.optString("google_maps_directions_url")
            if (mapUrl.isBlank()) {
                setDisabledCompactStyle()
            } else {
                setOnClickListener { openExternalUrl(mapUrl) }
            }
        }, weightWrap(1f))
        profileCard.addView(actions, matchWrap().withTop(dp(12)))
        val adminActions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        adminActions.addView(compactButton("Edit Client", Accent).apply {
            setOnClickListener { showEditAdminClientDialog(client) }
        }, weightWrap(1f).withEnd(dp(8)))
        adminActions.addView(compactButton("Assign Product", Success).apply {
            if (products == null || products.length() == 0) {
                setDisabledCompactStyle()
            } else {
                setOnClickListener { showAssignProductDialog(client, products) }
            }
        }, weightWrap(1f))
        profileCard.addView(adminActions, matchWrap().withTop(dp(10)))
        root.addView(profileCard, matchWrap().withBottom(dp(12)))

        val assignmentCards = mutableMapOf<Int, LinearLayout>()
        if (assignments.length() > 1) {
            val quickCard = card()
            quickCard.addView(label("Quick Product Access", 17f, Ink, Typeface.BOLD))
            quickCard.addView(label("Tap a product name to jump to its assigned product card.", 12f, Muted, Typeface.NORMAL).withTop(dp(4)))
            var row: LinearLayout? = null
            for (index in 0 until assignments.length()) {
                if (index % 2 == 0) {
                    row = LinearLayout(this).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                    }
                    quickCard.addView(row, matchWrap().withTop(dp(10)))
                }
                val assignment = assignments.getJSONObject(index)
                val assignmentKey = assignment.optInt("client_product_id", assignment.optInt("id", index + 1))
                val productName = adminAssignmentProductName(assignment, products)
                val button = compactOutlineButton(productName, Accent).apply {
                    setOnClickListener {
                        val target = assignmentCards[assignmentKey]
                        if (target == null) {
                            toast("Product card is loading.")
                            return@setOnClickListener
                        }
                        scrollView.post {
                            scrollView.smoothScrollTo(0, (target.top - dp(12)).coerceAtLeast(0))
                        }
                    }
                }
                row?.addView(button, weightWrap(1f).withEnd(if (index % 2 == 0 && index != assignments.length() - 1) dp(8) else 0))
            }
            root.addView(quickCard, matchWrap().withBottom(dp(12)))
        }

        sectionTitle("Assigned Products")
        if (assignments.length() == 0) {
            emptyCard("No active product", "Assign a product to this client to start spare tracking.")
        } else {
            for (index in 0 until assignments.length()) {
                val assignment = assignments.getJSONObject(index)
                val assignmentId = assignment.optInt("client_product_id", 0)
                val assignmentKey = assignment.optInt("client_product_id", assignment.optInt("id", index + 1))
                val card = adminClientAssignmentCard(
                    assignment,
                    products,
                    maintenanceByAssignment[assignmentId],
                )
                assignmentCards[assignmentKey] = card
                root.addView(
                    card,
                    matchWrap().withBottom(dp(10)),
                )
            }
        }

        if (loading && assignments.length() > 0) {
            val loadingCard = card()
            loadingCard.addView(label("Loading live spare schedule...", 15f, Accent, Typeface.BOLD))
            loadingCard.addView(ProgressBar(this), centerWrap().withTop(dp(10)))
            root.addView(loadingCard, matchWrap().withBottom(dp(10)))
        }
    }

    private fun adminAssignmentProductName(assignment: JSONObject, products: JSONArray?): String {
        val product = assignment.optJSONObject("product")
            ?: findAdminProduct(products, assignment.optInt("product_id", 0))
        return assignment.optString("product_name").ifBlank {
            product?.optString("name").orEmpty().ifBlank { "Product" }
        }
    }

    private fun adminClientAssignments(client: JSONObject): JSONArray {
        val assignments = client.optJSONArray("active_assignments")
        if (assignments != null) {
            return assignments
        }
        return JSONArray().apply {
            client.optJSONObject("active_assignment")?.let { put(it) }
        }
    }

    private fun findAdminProduct(products: JSONArray?, productId: Int): JSONObject? {
        if (products == null) {
            return null
        }
        for (index in 0 until products.length()) {
            val product = products.getJSONObject(index)
            if (product.optInt("id", 0) == productId) {
                return product
            }
        }
        return null
    }

    private fun assignmentSpareArray(assignment: JSONObject, products: JSONArray?): JSONArray {
        assignment.optJSONArray("spares")?.let { return it }
        assignment.optJSONObject("product")?.optJSONArray("spares")?.let { return it }
        return findAdminProduct(products, assignment.optInt("product_id", 0))
            ?.optJSONArray("spares")
            ?: JSONArray()
    }

    private fun adminClientAssignmentCard(
        assignment: JSONObject,
        products: JSONArray?,
        maintenance: JSONObject?,
    ): LinearLayout {
        val product = assignment.optJSONObject("product")
            ?: findAdminProduct(products, assignment.optInt("product_id", 0))
        val productName = assignment.optString("product_name").ifBlank {
            product?.optString("name").orEmpty().ifBlank { "Product" }
        }
        val productImage = assignment.optString("product_image").ifBlank {
            product?.optString("image").orEmpty()
        }
        val description = assignment.optString("product_description").ifBlank {
            product?.optString("description").orEmpty()
        }
        val assignmentId = assignment.optInt("client_product_id", assignment.optInt("id", 0))
        val spares = maintenance?.optJSONArray("spare_info")
            ?: assignmentSpareArray(assignment, products)

        return card().apply {
            addView(productImageView(productImage), matchWrap().withBottom(dp(12)))
            addView(rowText(productName, "${spares.length()} spare(s)", Accent))
            addView(assignedDateStrip(assignment.optString("assigned_date").ifBlank { "Not set" }))
            if (description.isNotBlank()) {
                addView(label(description, 13f, Muted, Typeface.NORMAL).withTop(dp(8)))
            }
            if (assignment.optBoolean("has_warranty")) {
                val warrantyEnd = assignment.optString("warranty_end_date").ifBlank { "not set" }
                val period = assignment.optString("warranty_period_label").ifBlank { "Warranty" }
                val isActive = assignment.optBoolean("is_warranty_active", true)
                val label = assignment.optString("warranty_status_label").ifBlank {
                    if (isActive) "Warranty Active" else "Warranty Expired"
                }
                addView(infoStrip(label, "$period warranty until $warrantyEnd", if (isActive) Accent else Danger))
            }
            if (assignmentId > 0) {
                addView(compactOutlineButton("Remove Product", Danger).apply {
                    setOnClickListener {
                        showRemoveAssignmentConfirmation(assignment, productName)
                    }
                }, matchWrap().withTop(dp(12)))
            }
            addSpareDetails(
                this,
                spares,
                assignmentId,
                allowClientActions = false,
                allowAdminActions = true,
            )
        }
    }

    private fun adminMetricLine(title: String, value: String, color: Int): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(Color.rgb(234, 244, 251), dp(14))
            setPadding(dp(12), dp(10), dp(12), dp(10))
            addView(label(title, 13f, Muted, Typeface.BOLD), weightWrap(1f))
            addView(pill(value, color))
        }.withTop(dp(8))
    }

    private fun orderedAdminClients(clients: JSONArray): List<JSONObject> {
        val result = mutableListOf<JSONObject>()
        for (index in 0 until clients.length()) {
            result.add(clients.getJSONObject(index))
        }
        return result.sortedWith(
            compareBy<JSONObject> { if (it.optBoolean("is_approved")) 1 else 0 }
                .thenByDescending { it.optString("created_at") },
        )
    }

    private fun adminProductCard(product: JSONObject): LinearLayout {
        val spares = product.optJSONArray("spares") ?: JSONArray()
        val description = product.optString("description")
        return card().apply {
            addView(productImageView(product.optString("image")), matchWrap().withBottom(dp(12)))
            val titleRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val titleBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label(product.optString("name", "Product"), 20f, Ink, Typeface.BOLD))
                addView(label("Product profile", 12f, Muted, Typeface.BOLD).withTop(dp(2)))
            }
            titleRow.addView(titleBox, weightWrap(1f).withEnd(dp(10)))
            titleRow.addView(pill("${spares.length()} spare(s)", Accent))
            addView(titleRow)
            if (description.isNotBlank()) {
                addView(label(description, 13f, Muted, Typeface.NORMAL).withTop(dp(8)))
            }

            val summaryGrid = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
            }
            summaryGrid.addView(productDetailChip("Spares", "${spares.length()} item(s)", Accent), weightWrap(1f).withEnd(dp(8)))
            summaryGrid.addView(productDetailChip("Status", "Catalog", Success), weightWrap(1f).withEnd(dp(8)))
            summaryGrid.addView(productDetailChip("Manage", "Library", Warning), weightWrap(1f))
            addView(summaryGrid, matchWrap().withTop(dp(12)))

            addView(secondaryButton("Manage Spares").apply {
                setOnClickListener { showManageProductSparesDialog(product) }
            }, matchWrap().withTop(dp(12)))
        }
    }

    private fun productSpareCatalogRow(spare: JSONObject, index: Int): LinearLayout {
        val name = spare.optString("name").ifBlank { spare.optString("spare_name", "Spare") }
        val duration = spare.optString("duration").ifBlank {
            val days = spare.optInt("duration_days", 0)
            if (days > 0) "$days day(s)" else "Duration not set"
        }
        val days = spare.optInt("duration_days", 0)
        val color = productSpareCycleColor(days)
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(tint(color), dp(18), color)
            setPadding(dp(14), dp(12), dp(14), dp(12))

            val top = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val badge = label((index + 1).toString(), 12f, Color.WHITE, Typeface.BOLD).apply {
                gravity = Gravity.CENTER
                background = rounded(color, dp(999))
                minWidth = dp(28)
                minHeight = dp(28)
            }
            top.addView(badge, LinearLayout.LayoutParams(dp(28), dp(28)).withEnd(dp(10)))
            top.addView(label(name, 15f, Ink, Typeface.BOLD), weightWrap(1f).withEnd(dp(8)))
            top.addView(pill(duration, color))
            addView(top)

            val meta = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
            }
            meta.addView(label("Duration", 11f, Muted, Typeface.BOLD), weightWrap(1f))
            meta.addView(label(if (days > 0) "$days day cycle" else "Cycle not set", 12f, color, Typeface.BOLD))
            addView(meta, matchWrap().withTop(dp(9)))
        }
    }

    private fun productSpareCycleSummary(spares: JSONArray): Pair<String, String> {
        val days = mutableListOf<Int>()
        for (index in 0 until spares.length()) {
            spares.getJSONObject(index).optInt("duration_days", 0).takeIf { it > 0 }?.let {
                days.add(it)
            }
        }
        if (days.isEmpty()) {
            return "Not set" to "Not set"
        }
        return formatCycleDays(days.minOrNull() ?: 0) to formatCycleDays(days.maxOrNull() ?: 0)
    }

    private fun productSpareCycleColor(days: Int): Int {
        return when {
            days <= 0 -> Muted
            days <= 90 -> Warning
            days >= 365 -> Accent
            else -> Success
        }
    }

    private fun formatCycleDays(days: Int): String {
        return when {
            days <= 0 -> "Not set"
            days % 365 == 0 -> "${days / 365} year(s)"
            days % 30 == 0 -> "${days / 30} month(s)"
            else -> "$days day(s)"
        }
    }

    private fun showManageProductSparesDialog(product: JSONObject) {
        val productId = product.optInt("id", 0)
        if (productId <= 0) {
            toast("Product details are not available.")
            return
        }
        val currentSpares = product.optJSONArray("spares") ?: JSONArray()
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Manage Spares",
                subtitle = product.optString("name", "Product"),
                badgeText = "${currentSpares.length()} item(s)",
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        form.addView(label("Selected Spares", 18f, Ink, Typeface.BOLD))
        form.addView(label("Use the library to choose the reusable spares linked to this product.", 12f, Muted, Typeface.NORMAL).withTop(dp(4)))

        val previewList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        val previewScroll = ScrollView(this).apply {
            background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
            setPadding(dp(10), dp(10), dp(10), dp(10))
            addView(previewList)
        }
        val sparesInput = input("Spares").apply {
            setSingleLine(false)
            minLines = 5
            gravity = Gravity.TOP or Gravity.START
            hint = "Sediment Filter, 6 months, 180\nRO Membrane, 1 year, 365"
            setText(sparesToEditableText(currentSpares))
        }
        val selectedStatus = label("${currentSpares.length()} selected", 12f, Accent, Typeface.BOLD)
        val status = label("", 13f, Danger, Typeface.BOLD)
        fun refreshSparePreview() {
            val parsed = parseSpareLines(sparesInput.text.toString())
            selectedStatus.text = "${parsed.length()} selected"
            previewList.removeAllViews()
            if (parsed.length() == 0) {
                val empty = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(dp(8), dp(8), dp(8), dp(8))
                    addView(label("No valid spares yet", 15f, Ink, Typeface.BOLD))
                    addView(label("Tap Choose from library to add spares.", 12f, Muted, Typeface.NORMAL).withTop(dp(4)))
                }
                previewList.addView(empty, matchWrap())
                return
            }
            for (index in 0 until parsed.length()) {
                previewList.addView(productSpareCatalogRow(parsed.getJSONObject(index), index), matchWrap().withBottom(dp(8)))
            }
        }

        form.addView(selectedStatus, matchWrap().withTop(dp(14)))
        form.addView(
            previewScroll,
            LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(320),
            ).withTop(dp(10)),
        )
        val libraryButton = secondaryButton("Choose from library")
        form.addView(libraryButton, matchWrap().withTop(dp(10)))
        form.addView(status, matchWrap().withTop(dp(8)))
        shell.addView(form)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Save spares")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(saveButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        libraryButton.setOnClickListener {
            showSpareLibraryChooser(sparesInput, status)
        }
        sparesInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                refreshSparePreview()
            }
            override fun afterTextChanged(s: Editable?) = Unit
        })
        refreshSparePreview()
        cancelButton.setOnClickListener { dialog.dismiss() }
        saveButton.setOnClickListener {
            val spares = parseSpareLines(sparesInput.text.toString())
            if (spares.length() == 0) {
                status.setTextColor(Danger)
                status.text = "Choose at least one spare from library."
                return@setOnClickListener
            }
            status.setTextColor(Accent)
            status.text = "Saving spares..."
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    ApiClient.updateProductSpares(
                        this,
                        productId,
                        product.optString("name", "Product"),
                        product.optString("description"),
                        spares,
                    )
                    val snapshot = loadDashboardSnapshot()
                    mainHandler.post {
                        lastDashboard = snapshot.dashboard
                        lastNotifications = snapshot.notifications
                        lastProfile = snapshot.profile
                        lastMaintenance = snapshot.maintenance
                        lastAdminReports = snapshot.adminReports
                        lastAdminClients = snapshot.adminClients
                        lastAdminProducts = snapshot.adminProducts
                        dialog.dismiss()
                        toast("Spares updated")
                        renderDashboard(
                            snapshot.dashboard,
                            snapshot.notifications,
                            snapshot.profile,
                            snapshot.maintenance,
                            snapshot.adminReports,
                            snapshot.adminClients,
                            snapshot.adminProducts,
                        )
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun sparesToEditableText(spares: JSONArray): String {
        val lines = mutableListOf<String>()
        for (index in 0 until spares.length()) {
            val spare = spares.getJSONObject(index)
            spareToEditableLine(spare)?.let { lines.add(it) }
        }
        return lines.joinToString("\n")
    }

    private fun spareToEditableLine(spare: JSONObject): String? {
        val name = spare.optString("name").ifBlank { spare.optString("spare_name") }
        val duration = spare.optString("duration")
        val days = spare.optInt("duration_days", 0)
        if (name.isBlank() || days <= 0) return null
        return "$name, ${duration.ifBlank { "$days day(s)" }}, $days"
    }

    private fun spareSignature(spare: JSONObject): String {
        val name = spare.optString("name").ifBlank { spare.optString("spare_name") }
        val days = spare.optInt("duration_days", 0)
        return "${name.trim().lowercase(Locale.US)}:$days"
    }

    private fun spareSignaturesFromEditable(raw: String): Set<String> {
        val parsed = parseSpareLines(raw)
        val signatures = mutableSetOf<String>()
        for (index in 0 until parsed.length()) {
            signatures.add(spareSignature(parsed.getJSONObject(index)))
        }
        return signatures
    }

    private fun spareSignatureFromEditableLine(line: String): String? {
        val parsed = parseSpareLines(line)
        return if (parsed.length() == 1) {
            spareSignature(parsed.getJSONObject(0))
        } else {
            null
        }
    }

    private fun showSpareLibraryChooser(sparesInput: EditText, status: TextView? = null) {
        status?.setTextColor(Accent)
        status?.text = "Loading spare library..."
        executor.execute {
            try {
                val templates = ApiClient.spareTemplates(this)
                mainHandler.post {
                    status?.text = ""
                    if (templates.length() == 0) {
                        toast("Spare library is empty. Tap Add Spare first.")
                        return@post
                    }
                    val existingSignatures = spareSignaturesFromEditable(sparesInput.text.toString())
                    val checkedItems = BooleanArray(templates.length()) { index ->
                        existingSignatures.contains(spareSignature(templates.getJSONObject(index)))
                    }

                    val shell = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        background = rounded(PageBackground, dp(24))
                        setPadding(dp(14), dp(14), dp(14), dp(14))
                    }
                    val selectedStatus = label(
                        "${checkedItems.count { it }} selected",
                        12f,
                        Accent,
                        Typeface.BOLD,
                    )
                    shell.addView(
                        dialogHero(
                            title = "Spare Library",
                            subtitle = "Select reusable spares for this product",
                            badgeText = "${templates.length()} item(s)",
                            badgeColor = Accent,
                        ),
                        matchWrap().withBottom(dp(12)),
                    )

                    val list = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        background = rounded(Color.WHITE, dp(20), Stroke)
                        setPadding(dp(12), dp(12), dp(12), dp(12))
                    }
                    list.addView(selectedStatus, matchWrap().withBottom(dp(10)))

                    fun updateSelectedStatus() {
                        selectedStatus.text = "${checkedItems.count { it }} selected"
                    }

                    for (index in 0 until templates.length()) {
                        val spare = templates.getJSONObject(index)
                        val name = spare.optString("name", "Spare")
                        val days = spare.optInt("duration_days", 0)
                        val duration = spare.optString("duration").ifBlank {
                            formatCycleDays(days)
                        }
                        val color = productSpareCycleColor(days)
                        val item = LinearLayout(this).apply {
                            orientation = LinearLayout.HORIZONTAL
                            gravity = Gravity.CENTER_VERTICAL
                            setPadding(dp(14), dp(13), dp(12), dp(13))
                            isClickable = true
                            isFocusable = true
                        }
                        val copy = LinearLayout(this).apply {
                            orientation = LinearLayout.VERTICAL
                            addView(label(name, 15f, Ink, Typeface.BOLD))
                            addView(
                                label(
                                    "$duration - $days day(s)",
                                    12f,
                                    Muted,
                                    Typeface.BOLD,
                                ).withTop(dp(3)),
                            )
                        }
                        val checkBox = CheckBox(this).apply {
                            isChecked = checkedItems[index]
                            contentDescription = "Select $name"
                            setTextColor(Accent)
                        }

                        fun syncCard() {
                            val selected = checkedItems[index]
                            item.background = if (selected) {
                                rounded(tint(color), dp(18), color)
                            } else {
                                rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
                            }
                            checkBox.isChecked = selected
                        }

                        checkBox.setOnCheckedChangeListener { _, isChecked ->
                            checkedItems[index] = isChecked
                            syncCard()
                            updateSelectedStatus()
                        }
                        item.setOnClickListener {
                            checkedItems[index] = !checkedItems[index]
                            syncCard()
                            updateSelectedStatus()
                        }
                        item.addView(copy, weightWrap(1f).withEnd(dp(8)))
                        item.addView(checkBox)
                        syncCard()
                        list.addView(item, matchWrap().withBottom(dp(8)))
                    }
                    shell.addView(list)

                    val actions = LinearLayout(this).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER
                    }
                    val cancelButton = secondaryButton("Cancel")
                    val applyButton = primaryButton("Apply")
                    actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
                    actions.addView(applyButton, weightWrap(1f))
                    shell.addView(actions, matchWrap().withTop(dp(12)))

                    lateinit var dialog: AlertDialog
                    dialog = AlertDialog.Builder(this)
                        .setView(ScrollView(this).apply { addView(shell) })
                        .create()

                    cancelButton.setOnClickListener { dialog.dismiss() }
                    applyButton.setOnClickListener {
                        val selectedTemplateSignatures = mutableSetOf<String>()
                        val allTemplateSignatures = mutableSetOf<String>()
                        for (index in 0 until templates.length()) {
                            val signature = spareSignature(templates.getJSONObject(index))
                            allTemplateSignatures.add(signature)
                            if (checkedItems[index]) {
                                selectedTemplateSignatures.add(signature)
                            }
                        }
                        val lines = sparesInput.text.toString()
                            .lineSequence()
                            .map { it.trim() }
                            .filter { line ->
                                if (line.isBlank()) {
                                    false
                                } else {
                                    val signature = spareSignatureFromEditableLine(line)
                                    signature == null ||
                                        signature !in allTemplateSignatures ||
                                        signature in selectedTemplateSignatures
                                }
                            }
                            .toMutableList()
                        val existingLines = lines.map { it.lowercase(Locale.US) }.toMutableSet()
                        for (index in checkedItems.indices) {
                            if (!checkedItems[index]) continue
                            val line = spareToEditableLine(templates.getJSONObject(index)) ?: continue
                            if (existingLines.add(line.lowercase(Locale.US))) {
                                lines.add(line)
                            }
                        }
                        sparesInput.setText(lines.joinToString("\n"))
                        sparesInput.setSelection(sparesInput.text.length)
                        dialog.dismiss()
                    }
                    dialog.setOnShowListener {
                        dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
                    }
                    dialog.show()
                }
            } catch (error: Exception) {
                mainHandler.post {
                    status?.setTextColor(Danger)
                    status?.text = error.cleanMessage()
                }
            }
        }
    }

    private fun showAddSpareTemplateDialog() {
        var durationUnit = "years"
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Add Spare",
                subtitle = "Create one reusable spare for all products",
                badgeText = "Library",
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        form.addView(label("Spare Details", 18f, Ink, Typeface.BOLD))
        form.addView(label("Create one reusable spare and attach it to any product later.", 12f, Muted, Typeface.NORMAL).withTop(dp(4)))

        val nameInput = input("Spare name").apply {
            hint = "Eg: Sediment filter"
        }
        val durationValueInput = input("Duration value").apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText("1")
        }
        val durationPreviewTitle = label("Every 1 Year", 18f, Ink, Typeface.BOLD)
        val durationPreviewMeta = label("365 day cycle", 12f, Accent, Typeface.BOLD)
        val durationPreview = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(tint(Accent), dp(18), Accent)
            setPadding(dp(14), dp(14), dp(14), dp(14))
            addView(rowText("Cycle Preview", "Reusable", Accent))
            addView(durationPreviewTitle, matchWrap().withTop(dp(10)))
            addView(durationPreviewMeta, matchWrap().withTop(dp(3)))
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        val yearsButton = compactOutlineButton("Years", Accent)
        val monthsButton = compactOutlineButton("Months", Accent)
        val daysButton = compactOutlineButton("Days", Accent)

        fun syncDurationUnitButtons() {
            listOf("years" to yearsButton, "months" to monthsButton, "days" to daysButton).forEach { item ->
                val selected = durationUnit == item.first
                item.second.setTextColor(if (selected) Color.WHITE else Accent)
                item.second.background = rounded(if (selected) Accent else tint(Accent), dp(16), if (selected) null else Accent)
                item.second.applyButtonIcon(R.drawable.ic_calendar_24, if (selected) Color.WHITE else Accent, dp(16))
            }
        }

        fun refreshDurationPreview() {
            val value = durationValueInput.text.toString().trim().toIntOrNull() ?: 0
            val days = spareDurationDays(value, durationUnit)
            if (value > 0 && days > 0) {
                val color = productSpareCycleColor(days)
                durationPreview.background = rounded(tint(color), dp(18), color)
                durationPreviewTitle.text = "Every ${spareDurationLabel(value, durationUnit)}"
                durationPreviewMeta.text = "$days day cycle"
                durationPreviewMeta.setTextColor(color)
            } else {
                durationPreview.background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
                durationPreviewTitle.text = "Enter duration"
                durationPreviewMeta.text = "Duration must be 1 to 3650 day(s)"
                durationPreviewMeta.setTextColor(Danger)
            }
        }

        durationValueInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                refreshDurationPreview()
            }
            override fun afterTextChanged(s: Editable?) = Unit
        })

        form.addView(fieldGroup("Spare Name", nameInput), matchWrap().withTop(dp(14)))
        form.addView(fieldGroup("Duration Value", durationValueInput), matchWrap().withTop(dp(12)))
        form.addView(label("Duration Unit", 13f, Muted, Typeface.BOLD).withTop(dp(12)))
        val unitRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        unitRow.addView(yearsButton, weightWrap(1f).withEnd(dp(8)))
        unitRow.addView(monthsButton, weightWrap(1f).withEnd(dp(8)))
        unitRow.addView(daysButton, weightWrap(1f))
        form.addView(unitRow, matchWrap().withTop(dp(8)))
        form.addView(durationPreview, matchWrap().withTop(dp(12)))
        form.addView(status, matchWrap().withTop(dp(8)))
        shell.addView(form)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Save Spare")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(saveButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()

        yearsButton.setOnClickListener {
            durationUnit = "years"
            syncDurationUnitButtons()
            refreshDurationPreview()
        }
        monthsButton.setOnClickListener {
            durationUnit = "months"
            syncDurationUnitButtons()
            refreshDurationPreview()
        }
        daysButton.setOnClickListener {
            durationUnit = "days"
            syncDurationUnitButtons()
            refreshDurationPreview()
        }
        syncDurationUnitButtons()
        refreshDurationPreview()
        cancelButton.setOnClickListener { dialog.dismiss() }
        saveButton.setOnClickListener {
            val name = nameInput.text.toString().trim()
            val value = durationValueInput.text.toString().trim().toIntOrNull() ?: 0
            val days = spareDurationDays(value, durationUnit)
            val duration = spareDurationLabel(value, durationUnit)
            if (name.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Spare name is required."
                return@setOnClickListener
            }
            if (value <= 0 || days <= 0 || days > 3650) {
                status.setTextColor(Danger)
                status.text = "Duration must be between 1 and 3650 days."
                return@setOnClickListener
            }

            status.setTextColor(Accent)
            status.text = "Saving spare..."
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    ApiClient.createSpareTemplate(this, name, duration, days)
                    mainHandler.post {
                        dialog.dismiss()
                        toast("Spare added to library")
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun spareDurationDays(value: Int, unit: String): Int {
        return when (unit) {
            "days" -> value
            "months" -> value * 30
            else -> value * 365
        }
    }

    private fun spareDurationLabel(value: Int, unit: String): String {
        val unitLabel = when (unit) {
            "days" -> if (value == 1) "Day" else "Days"
            "months" -> if (value == 1) "Month" else "Months"
            else -> if (value == 1) "Year" else "Years"
        }
        return "$value $unitLabel"
    }

    private fun adminClientCard(client: JSONObject, products: JSONArray?): LinearLayout {
        val isApproved = client.optBoolean("is_approved")
        val isActive = client.optBoolean("is_active", true)
        val assignments = adminClientAssignments(client)
        val assignment = if (assignments.length() > 0) assignments.getJSONObject(0) else null
        val statusText = when {
            !isActive -> "Inactive"
            !isApproved -> "Pending"
            assignments.length() > 0 -> "Assigned"
            else -> "Approved"
        }
        val statusColor = when {
            !isActive -> Danger
            !isApproved -> Warning
            else -> Success
        }

        return card().apply {
            val top = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            top.addView(
                profilePhotoView(client.optString("logo"), dp(58)),
                LinearLayout.LayoutParams(dp(58), dp(58)).withEnd(dp(12)),
            )
            val identity = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label(client.optString("username", "Client"), 18f, Ink, Typeface.BOLD))
                addView(label(client.optString("phone").ifBlank { "No phone added" }, 12f, Muted, Typeface.BOLD).withTop(dp(3)))
            }
            top.addView(identity, weightWrap(1f))
            top.addView(pill(statusText, statusColor))
            addView(top)

            val assignmentName = assignment?.optString("product_name").orEmpty()
            val assignmentText = when {
                assignments.length() == 0 -> "No active product"
                assignments.length() == 1 -> assignmentName.ifBlank { "Active product" }
                else -> "${assignments.length()} active products"
            }
            addView(infoStrip("Product", assignmentText, if (assignment == null) Muted else Accent))

            if (assignment != null) {
                val spares = assignmentSpareArray(assignment, products)
                if (spares.length() > 0) {
                    val preview = mutableListOf<String>()
                    for (index in 0 until minOf(spares.length(), 3)) {
                        val spare = spares.getJSONObject(index)
                        preview.add("${spare.optString("spare_name").ifBlank { spare.optString("name") }} - ${spare.optString("duration")}")
                    }
                    addView(infoStrip("Spares", preview.joinToString("\n"), Success))
                }
            }

            val location = client.optString("location").ifBlank { client.optString("address") }
            if (location.isNotBlank()) {
                addView(label(location, 12f, Muted, Typeface.NORMAL).withTop(dp(8)))
            }
            setOnClickListener { openAdminClientWorkspace(client) }
        }
    }

    private fun showAdminClientsDialog(clients: JSONArray, products: JSONArray?) {
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Clients",
                subtitle = "Pending clients are shown first",
                badgeText = clients.length().toString(),
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val list = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        val orderedClients = orderedAdminClients(clients)
        if (orderedClients.isEmpty()) {
            val empty = card()
            empty.addView(label("No clients yet", 17f, Ink, Typeface.BOLD))
            empty.addView(label("New registrations will appear here.", 13f, Muted, Typeface.NORMAL).withTop(dp(5)))
            list.addView(empty, matchWrap())
        } else {
            orderedClients.forEach { client ->
                list.addView(adminClientCard(client, products), matchWrap().withBottom(dp(8)))
            }
        }
        shell.addView(list)

        val closeButton = primaryButton("Close")
        shell.addView(closeButton, matchWrap().withTop(dp(10)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        closeButton.setOnClickListener { dialog.dismiss() }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showAddAdminClientDialog() {
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Add Client",
                subtitle = "Create a client account, then assign products",
                badgeText = "Client",
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        form.addView(label("Account Details", 17f, Ink, Typeface.BOLD))
        form.addView(label("Name, mobile number, and address are required.", 12f, Muted, Typeface.NORMAL).withTop(dp(3)))

        val usernameInput = input("Username")
        val phoneInput = input("Phone").apply {
            inputType = InputType.TYPE_CLASS_PHONE
            hint = "+91XXXXXXXXXX"
        }
        val emailInput = input("Email").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        }
        val addressInput = input("Address").apply {
            setSingleLine(false)
            minLines = 3
            gravity = Gravity.TOP or Gravity.START
        }
        val locationInput = input("Location").apply {
            setSingleLine(false)
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
            hint = "Google Maps link, coordinates, plus code, or place name"
        }
        val useLocationButton = secondaryButton("Use current location")
        val locationStatus = label("Optional: save a map location for directions.", 12f, Muted, Typeface.NORMAL)
        val status = label("", 13f, Danger, Typeface.BOLD)

        form.addView(fieldGroup("Username", usernameInput), matchWrap().withTop(dp(14)))
        form.addView(fieldGroup("Phone", phoneInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Email", emailInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Address", addressInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Location", locationInput), matchWrap().withTop(dp(10)))
        form.addView(useLocationButton, matchWrap().withTop(dp(8)))
        form.addView(locationStatus, matchWrap().withTop(dp(6)))
        form.addView(status, matchWrap().withTop(dp(10)))
        shell.addView(form)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Create Client")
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
                locationStatus.text = "Location added."
            }
        }
        saveButton.setOnClickListener {
            val username = usernameInput.text.toString().trim()
            val phone = phoneInput.text.toString().trim()
            val email = emailInput.text.toString().trim()
            val address = addressInput.text.toString().trim()
            val location = locationInput.text.toString().trim()

            if (username.isBlank() || phone.isBlank() || address.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Username, mobile number, and address are required."
                return@setOnClickListener
            }

            status.setTextColor(Accent)
            status.text = "Creating client..."
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    val response = ApiClient.createAdminClient(
                        this,
                        username,
                        email,
                        "",
                        phone,
                        address,
                        location,
                    )
                    val createdClientId = response.optJSONObject("client")?.optInt("id", 0) ?: 0
                    val snapshot = loadDashboardSnapshot()
                    mainHandler.post {
                        applySnapshot(snapshot)
                        dialog.dismiss()
                        toast(response.optString("message").ifBlank { "Client created" })
                        val createdClient = findAdminClientIn(snapshot.adminClients, createdClientId)
                        if (createdClient != null) {
                            openAdminClientWorkspace(createdClient)
                        }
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showEditAdminClientDialog(client: JSONObject) {
        val clientId = client.optInt("id", 0)
        if (clientId <= 0) {
            toast("Client details are not available.")
            return
        }
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Edit Client",
                subtitle = client.optString("username", "Client"),
                badgeText = "Profile",
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        val usernameInput = input("Username").apply { setText(client.optString("username")) }
        val emailInput = input("Email").apply { setText(client.optString("email")) }
        val phoneInput = input("Phone").apply {
            inputType = InputType.TYPE_CLASS_PHONE
            hint = "+91XXXXXXXXXX"
            setText(client.optString("phone"))
        }
        val addressInput = input("Address").apply {
            setText(client.optString("address"))
            setSingleLine(false)
            minLines = 3
            gravity = Gravity.TOP or Gravity.START
        }
        val locationInput = input("Location").apply {
            setText(client.optString("location"))
            setSingleLine(false)
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
            hint = "Google Maps link, coordinates, plus code, or place name"
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        form.addView(fieldGroup("Username", usernameInput))
        form.addView(fieldGroup("Email", emailInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Phone", phoneInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Address", addressInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Location", locationInput), matchWrap().withTop(dp(10)))
        form.addView(status, matchWrap().withTop(dp(8)))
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
        saveButton.setOnClickListener {
            val username = usernameInput.text.toString().trim()
            val email = emailInput.text.toString().trim()
            val phone = phoneInput.text.toString().trim()
            val address = addressInput.text.toString().trim()
            val location = locationInput.text.toString().trim()
            if (username.isBlank() || phone.isBlank() || address.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Username, phone, and address are required."
                return@setOnClickListener
            }
            status.setTextColor(Accent)
            status.text = "Saving client..."
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    ApiClient.updateAdminClient(
                        this,
                        clientId,
                        username,
                        email,
                        phone,
                        address,
                        location,
                    )
                    val snapshot = loadDashboardSnapshot()
                    mainHandler.post {
                        applySnapshot(snapshot)
                        dialog.dismiss()
                        toast("Client updated")
                        val refreshedClient = findAdminClientIn(snapshot.adminClients, clientId)
                        if (refreshedClient != null) {
                            openAdminClientWorkspace(refreshedClient)
                        } else {
                            showDashboard()
                        }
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showRemoveAssignmentConfirmation(assignment: JSONObject, productName: String) {
        val clientId = currentAdminWorkspaceClientId ?: 0
        val assignmentId = assignment.optInt("client_product_id", assignment.optInt("id", 0))
        if (clientId <= 0 || assignmentId <= 0) {
            toast("Assignment details are not available.")
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Remove Product")
            .setMessage("Remove $productName from this client? Spare schedule and alerts for this assignment will stop.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Remove") { dialog, _ ->
                dialog.dismiss()
                executor.execute {
                    try {
                        val response = ApiClient.removeAssignment(this, clientId, assignmentId)
                        val snapshot = loadDashboardSnapshot()
                        mainHandler.post {
                            applySnapshot(snapshot)
                            toast(response.optString("message").ifBlank { "Product removed" })
                            val refreshedClient = findAdminClientIn(snapshot.adminClients, clientId)
                            if (refreshedClient != null) {
                                openAdminClientWorkspace(refreshedClient)
                            } else {
                                showDashboard()
                            }
                        }
                    } catch (error: Exception) {
                        mainHandler.post { toast(error.cleanMessage()) }
                    }
                }
            }
            .show()
    }

    private fun showAddProductDialog() {
        var selectedImageUri: Uri? = null
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Add Product",
                subtitle = "Create product with image and spare schedule",
                badgeText = "API",
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(12)),
        )

        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        val imagePreview = productImageView("")
        val imageButton = secondaryButton("Choose image")
        val nameInput = input("Product name")
        val descriptionInput = input("Description").apply {
            setSingleLine(false)
            minLines = 3
            gravity = Gravity.TOP or Gravity.START
        }
        val sparesInput = input("Spares").apply {
            setSingleLine(false)
            minLines = 4
            gravity = Gravity.TOP or Gravity.START
            hint = "Filter, 1 year, 365\nMembrane, 2 years, 730\nCarbon, 6 months, 180"
        }
        val status = label("", 13f, Danger, Typeface.BOLD)
        form.addView(imagePreview, matchWrap().withBottom(dp(10)))
        form.addView(imageButton, matchWrap())
        form.addView(fieldGroup("Name", nameInput), matchWrap().withTop(dp(12)))
        form.addView(fieldGroup("Description", descriptionInput), matchWrap().withTop(dp(10)))
        form.addView(fieldGroup("Spares (name, duration, days)", sparesInput), matchWrap().withTop(dp(10)))
        val libraryButton = secondaryButton("Choose from library")
        form.addView(libraryButton, matchWrap().withTop(dp(10)))
        form.addView(status, matchWrap().withTop(dp(8)))
        shell.addView(form)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Save Product")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(saveButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()

        imageButton.setOnClickListener {
            profilePhotoPickHandler = { uri ->
                selectedImageUri = uri
                imagePreview.setImageURI(uri)
                imagePreview.scaleType = ImageView.ScaleType.CENTER_CROP
            }
            profilePhotoPicker.launch("image/*")
        }
        libraryButton.setOnClickListener {
            showSpareLibraryChooser(sparesInput, status)
        }
        cancelButton.setOnClickListener { dialog.dismiss() }
        saveButton.setOnClickListener {
            val name = nameInput.text.toString().trim()
            val description = descriptionInput.text.toString().trim()
            if (name.isBlank() || description.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Product name and description are required."
                return@setOnClickListener
            }
            if (selectedImageUri == null) {
                status.setTextColor(Danger)
                status.text = "Choose a product image."
                return@setOnClickListener
            }
            val spares = parseSpareLines(sparesInput.text.toString())
            if (spares.length() == 0) {
                status.setTextColor(Danger)
                status.text = "Add at least one spare as: name, duration, days"
                return@setOnClickListener
            }
            status.setTextColor(Accent)
            status.text = "Saving product..."
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    ApiClient.createProduct(this, name, description, selectedImageUri, spares)
                    mainHandler.post {
                        dialog.dismiss()
                        toast("Product added")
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showAssignProductDialog(client: JSONObject, products: JSONArray) {
        val assignedProductIds = mutableSetOf<Int>()
        val assignments = adminClientAssignments(client)
        for (index in 0 until assignments.length()) {
            val assignment = assignments.getJSONObject(index)
            val productId = assignment.optInt("product_id", 0).takeIf { it > 0 }
                ?: assignment.optJSONObject("product")?.optInt("id", 0)?.takeIf { it > 0 }
            productId?.let { assignedProductIds.add(it) }
        }
        val productList = mutableListOf<JSONObject>()
        for (index in 0 until products.length()) {
            val product = products.getJSONObject(index)
            if (product.optInt("id", 0) !in assignedProductIds) {
                productList.add(product)
            }
        }
        if (productList.isEmpty()) {
            toast(if (products.length() == 0) "Add a product first." else "All products are already assigned to this client.")
            return
        }
        var selectedProduct: JSONObject? = null
        var warrantyUnit = "years"
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Assign Product",
                subtitle = client.optString("username", "Client"),
                badgeText = "Admin",
                badgeColor = Accent,
            ),
            matchWrap().withBottom(dp(10)),
        )

        val clientStrip = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            addView(profilePhotoView(client.optString("logo"), dp(54)), LinearLayout.LayoutParams(dp(54), dp(54)).withEnd(dp(12)))
            val copy = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(label(client.optString("username", "Client"), 17f, Ink, Typeface.BOLD))
                addView(label(client.optString("phone").ifBlank { "Phone not set" }, 12f, Muted, Typeface.BOLD).withTop(dp(3)))
            }
            addView(copy, weightWrap(1f))
        }
        shell.addView(clientStrip, matchWrap().withBottom(dp(10)))

        val productSection = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        productSection.addView(rowText("Product", "${productList.size} available", Accent))
        productSection.addView(label("Already assigned products are hidden from this list.", 12f, Muted, Typeface.BOLD).withTop(dp(4)))
        fun productSearchText(product: JSONObject): String {
            val parts = mutableListOf(
                product.optString("name"),
                product.optString("description"),
            )
            val spares = product.optJSONArray("spares") ?: JSONArray()
            for (index in 0 until spares.length()) {
                val spare = spares.getJSONObject(index)
                parts.add(spare.optString("name"))
                parts.add(spare.optString("spare_name"))
                parts.add(spare.optString("duration"))
            }
            return parts.joinToString(" ").lowercase(Locale.US)
        }

        val selectedProductSummary = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
            setPadding(dp(12), dp(12), dp(12), dp(12))
        }
        val selectProductButton = secondaryButton("Select Product").apply {
            applyButtonIcon(R.drawable.ic_product_24, Accent, dp(19), IconPlacement.TOP)
        }

        fun renderSelectedProductSummary() {
            selectedProductSummary.removeAllViews()
            val product = selectedProduct
            if (product == null) {
                selectedProductSummary.addView(rowText("Select Product", "Required", Warning))
                selectedProductSummary.addView(label("Open the catalog picker and search by product, description, or spare.", 12f, Muted, Typeface.NORMAL).withTop(dp(5)))
                selectProductButton.text = "Select Product"
                selectProductButton.applyButtonIcon(R.drawable.ic_product_24, Accent, dp(19), IconPlacement.TOP)
                return
            }
            val spares = product.optJSONArray("spares") ?: JSONArray()
            val cycleSummary = productSpareCycleSummary(spares)
            val summaryRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            summaryRow.addView(
                ImageView(this).apply {
                    background = rounded(Color.rgb(241, 243, 244), dp(16))
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    contentDescription = "Selected product photo"
                    clipToOutline = true
                    if (product.optString("image").isBlank()) {
                        setImageResource(R.drawable.pure_h2o_logo)
                        scaleType = ImageView.ScaleType.FIT_CENTER
                        setPadding(dp(12), dp(12), dp(12), dp(12))
                    } else {
                        loadImageInto(this, ApiClient.absoluteUrl(product.optString("image")))
                    }
                },
                LinearLayout.LayoutParams(dp(58), dp(58)).withEnd(dp(12)),
            )
            val copy = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                addView(label(product.optString("name", "Product"), 16f, Ink, Typeface.BOLD))
                addView(label("${spares.length()} spare(s) - ${cycleSummary.first} to ${cycleSummary.second}", 12f, Accent, Typeface.BOLD).withTop(dp(4)))
            }
            summaryRow.addView(copy, weightWrap(1f))
            summaryRow.addView(pill("Selected", Success))
            selectedProductSummary.addView(summaryRow)
            product.optString("description").takeIf { it.isNotBlank() }?.let {
                selectedProductSummary.addView(label(it, 12f, Muted, Typeface.NORMAL).withTop(dp(8)))
            }
            selectProductButton.text = "Change Product"
            selectProductButton.applyButtonIcon(R.drawable.ic_product_24, Accent, dp(19), IconPlacement.TOP)
        }

        fun showProductPicker() {
            val pickerShell = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(PageBackground, dp(24))
                setPadding(dp(14), dp(14), dp(14), dp(14))
            }
            pickerShell.addView(
                dialogHero(
                    title = "Select Product",
                    subtitle = "Search and choose one product",
                    badgeText = "${productList.size} item(s)",
                    badgeColor = Accent,
                ),
                matchWrap().withBottom(dp(12)),
            )
            val searchInput = input("Search product").apply {
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            }
            val list = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(Color.WHITE, dp(20), Stroke)
                setPadding(dp(12), dp(12), dp(12), dp(12))
            }
            val searchStatus = label("", 12f, Muted, Typeface.BOLD)
            list.addView(fieldGroup("Search", searchInput))
            list.addView(searchStatus, matchWrap().withTop(dp(8)))

            val productCards = mutableListOf<Pair<JSONObject, LinearLayout>>()
            val productListContainer = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
            }
            val noProductMatches = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
                setPadding(dp(14), dp(18), dp(14), dp(18))
                visibility = View.GONE
                addView(label("No products found", 16f, Ink, Typeface.BOLD))
                addView(label("Try another product name, description, or spare.", 12f, Muted, Typeface.NORMAL).withTop(dp(4)))
            }

            lateinit var pickerDialog: AlertDialog
            productList.forEach { product ->
                val spares = product.optJSONArray("spares") ?: JSONArray()
                val cycleSummary = productSpareCycleSummary(spares)
                val name = product.optString("name", "Product")
                val description = product.optString("description").trim()
                val card = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(dp(12), dp(12), dp(12), dp(12))
                    background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
                    isClickable = true
                    isFocusable = true
                }
                val thumb = ImageView(this).apply {
                    background = rounded(Color.rgb(241, 243, 244), dp(16))
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    contentDescription = "Product photo"
                    clipToOutline = true
                    if (product.optString("image").isBlank()) {
                        setImageResource(R.drawable.pure_h2o_logo)
                        scaleType = ImageView.ScaleType.FIT_CENTER
                        setPadding(dp(12), dp(12), dp(12), dp(12))
                    } else {
                        loadImageInto(this, ApiClient.absoluteUrl(product.optString("image")))
                    }
                }
                card.addView(thumb, LinearLayout.LayoutParams(dp(58), dp(58)).withEnd(dp(12)))
                val copy = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    addView(label(name, 15f, Ink, Typeface.BOLD))
                    if (description.isNotBlank()) {
                        addView(label(description, 12f, Muted, Typeface.NORMAL).withTop(dp(3)))
                    }
                    addView(label("${spares.length()} spare(s) - ${cycleSummary.first} to ${cycleSummary.second}", 12f, Accent, Typeface.BOLD).withTop(dp(5)))
                }
                card.addView(copy, weightWrap(1f).withEnd(dp(8)))
                card.addView(pill("Select", Accent))
                card.setOnClickListener {
                    selectedProduct = product
                    renderSelectedProductSummary()
                    pickerDialog.dismiss()
                }
                productCards.add(product to card)
                productListContainer.addView(card, matchWrap().withTop(dp(10)))
            }
            list.addView(productListContainer)
            list.addView(noProductMatches, matchWrap().withTop(dp(10)))
            pickerShell.addView(list)

            fun applyProductSearch(rawQuery: String) {
                val query = rawQuery.trim().lowercase(Locale.US)
                var visibleCount = 0
                var shownCount = 0
                val visibleLimit = if (query.isBlank()) 30 else Int.MAX_VALUE
                productCards.forEach { item ->
                    val matches = query.isBlank() || productSearchText(item.first).contains(query)
                    val visible = matches && shownCount < visibleLimit
                    item.second.visibility = if (visible) View.VISIBLE else View.GONE
                    if (matches) {
                        visibleCount += 1
                    }
                    if (visible) {
                        shownCount += 1
                    }
                }
                noProductMatches.visibility = if (visibleCount == 0) View.VISIBLE else View.GONE
                searchStatus.text = if (query.isBlank()) {
                    "Showing ${minOf(productList.size, visibleLimit)} of ${productList.size}. Search to narrow."
                } else {
                    "$visibleCount match(es)"
                }
            }

            searchInput.addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                    applyProductSearch(s?.toString().orEmpty())
                }
                override fun afterTextChanged(s: Editable?) = Unit
            })
            applyProductSearch("")

            val pickerActions = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            val closePickerButton = secondaryButton("Close")
            pickerActions.addView(closePickerButton, matchWrap())
            pickerShell.addView(pickerActions, matchWrap().withTop(dp(12)))

            pickerDialog = AlertDialog.Builder(this)
                .setView(ScrollView(this).apply { addView(pickerShell) })
                .create()
            closePickerButton.setOnClickListener { pickerDialog.dismiss() }
            pickerDialog.setOnShowListener {
                pickerDialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
            }
            pickerDialog.show()
        }

        renderSelectedProductSummary()
        productSection.addView(selectedProductSummary, matchWrap().withTop(dp(12)))
        productSection.addView(selectProductButton, matchWrap().withTop(dp(10)))
        selectProductButton.setOnClickListener { showProductPicker() }
        shell.addView(productSection, matchWrap().withBottom(dp(10)))

        val assignmentSection = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        assignmentSection.addView(label("Assignment", 17f, Ink, Typeface.BOLD))
        val assignedDateInput = input("Assigned date").apply {
            inputType = InputType.TYPE_CLASS_DATETIME
            setText(todayDate())
        }
        val warrantyCheck = CheckBox(this).apply {
            text = "Warranty product"
            textSize = 14f
            setTextColor(Ink)
        }
        val warrantyStartInput = input("Warranty start date").apply {
            inputType = InputType.TYPE_CLASS_DATETIME
            setText(todayDate())
        }
        val warrantyPeriodInput = input("Warranty period").apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText("1")
        }
        val status = label("", 13f, Danger, Typeface.BOLD)

        assignmentSection.addView(fieldGroup("Assigned Date (YYYY-MM-DD)", assignedDateInput), matchWrap().withTop(dp(12)))

        val warrantyCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
            setPadding(dp(12), dp(12), dp(12), dp(12))
        }
        warrantyCard.addView(warrantyCheck)
        val warrantyFields = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        warrantyFields.addView(fieldGroup("Warranty Start", warrantyStartInput), matchWrap().withTop(dp(8)))
        warrantyFields.addView(fieldGroup("Warranty Period", warrantyPeriodInput), matchWrap().withTop(dp(8)))
        val unitRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val yearsButton = compactOutlineButton("Years", Accent)
        val monthsButton = compactOutlineButton("Months", Accent)

        fun syncWarrantyUnitButtons() {
            listOf("years" to yearsButton, "months" to monthsButton).forEach { item ->
                val selected = warrantyUnit == item.first
                item.second.setTextColor(if (selected) Color.WHITE else Accent)
                item.second.background = rounded(if (selected) Accent else tint(Accent), dp(16), if (selected) null else Accent)
                item.second.applyButtonIcon(R.drawable.ic_calendar_24, if (selected) Color.WHITE else Accent, dp(16))
            }
        }

        yearsButton.setOnClickListener {
            warrantyUnit = "years"
            syncWarrantyUnitButtons()
        }
        monthsButton.setOnClickListener {
            warrantyUnit = "months"
            syncWarrantyUnitButtons()
        }
        unitRow.addView(yearsButton, weightWrap(1f).withEnd(dp(8)))
        unitRow.addView(monthsButton, weightWrap(1f))
        warrantyFields.addView(unitRow, matchWrap().withTop(dp(10)))
        warrantyCard.addView(warrantyFields)
        warrantyCheck.setOnCheckedChangeListener { _, isChecked ->
            warrantyFields.visibility = if (isChecked) View.VISIBLE else View.GONE
            warrantyCard.background = if (isChecked) {
                rounded(tint(Accent), dp(18), Accent)
            } else {
                rounded(Color.rgb(247, 252, 252), dp(18), Stroke)
            }
        }
        syncWarrantyUnitButtons()
        assignmentSection.addView(warrantyCard, matchWrap().withTop(dp(12)))
        assignmentSection.addView(status, matchWrap().withTop(dp(8)))
        shell.addView(assignmentSection)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val assignButton = primaryButton("Assign Product")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(assignButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()

        cancelButton.setOnClickListener { dialog.dismiss() }
        assignButton.setOnClickListener {
            val clientId = client.optInt("id", 0)
            val productId = selectedProduct?.optInt("id", 0) ?: 0
            val assignedDate = assignedDateInput.text.toString().trim()
            val warrantyStart = warrantyStartInput.text.toString().trim().ifBlank { assignedDate }
            val warrantyPeriod = warrantyPeriodInput.text.toString().trim().toIntOrNull() ?: 1
            if (clientId <= 0 || productId <= 0 || assignedDate.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Select product and assigned date."
                return@setOnClickListener
            }
            if (warrantyCheck.isChecked && warrantyPeriod <= 0) {
                status.setTextColor(Danger)
                status.text = "Warranty period must be greater than zero."
                return@setOnClickListener
            }
            status.setTextColor(Accent)
            status.text = "Assigning product..."
            assignButton.isEnabled = false
            cancelButton.isEnabled = false
            executor.execute {
                try {
                    val response = ApiClient.assignProduct(
                        this,
                        clientId,
                        productId,
                        assignedDate,
                        warrantyCheck.isChecked,
                        warrantyStart,
                        warrantyPeriod,
                        warrantyUnit,
                        false,
                    )
                    val message = response.optString("message").ifBlank { "Product assigned" }
                    mainHandler.post {
                        dialog.dismiss()
                        toast(message)
                        refreshAfterSuccessfulAction()
                    }
                } catch (error: Exception) {
                    mainHandler.post {
                        assignButton.isEnabled = true
                        cancelButton.isEnabled = true
                        status.setTextColor(Danger)
                        status.text = error.cleanMessage()
                    }
                }
            }
        }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun parseSpareLines(raw: String): JSONArray {
        val spares = JSONArray()
        val seenSignatures = mutableSetOf<String>()
        raw.lineSequence()
            .map { it.trim() }
            .filter { it.isNotBlank() }
            .forEach { line ->
                val parts = line.split(",").map { it.trim() }
                val name = parts.getOrNull(0)?.trim().orEmpty()
                val durationText = parts.getOrNull(1)?.trim().orEmpty()
                val explicitDays = parts.getOrNull(2)?.trim()?.toIntOrNull()
                val inferredDays = durationText.toIntOrNull() ?: daysFromDurationLabel(durationText)
                val days = explicitDays ?: inferredDays
                val duration = when {
                    durationText.isBlank() && days != null -> "$days day(s)"
                    durationText.toIntOrNull() != null && days != null -> "$days day(s)"
                    else -> durationText
                }
                if (name.isNotBlank() && days != null && days > 0) {
                    val signature = "${name.lowercase(Locale.US)}:$days"
                    if (seenSignatures.add(signature)) {
                        spares.put(
                            JSONObject()
                                .put("name", name)
                                .put("duration", duration)
                                .put("duration_days", days),
                        )
                    }
                }
            }
        return spares
    }

    private fun daysFromDurationLabel(label: String): Int? {
        val cleaned = label.trim().lowercase(Locale.US)
        val value = Regex("""\d+""").find(cleaned)?.value?.toIntOrNull() ?: return null
        val multiplier = when {
            cleaned.contains("year") -> 365
            cleaned.contains("month") -> 30
            cleaned.contains("week") -> 7
            cleaned.contains("day") -> 1
            else -> return null
        }
        return value * multiplier
    }

    private fun todayDate(): String {
        return java.text.SimpleDateFormat("yyyy-MM-dd", Locale.US).format(java.util.Date())
    }

    private fun isValidIsoDate(value: String): Boolean {
        if (!Regex("""\d{4}-\d{2}-\d{2}""").matches(value)) {
            return false
        }
        return try {
            java.text.SimpleDateFormat("yyyy-MM-dd", Locale.US).apply {
                isLenient = false
            }.parse(value)
            true
        } catch (_: Exception) {
            false
        }
    }

    private fun isoDateOffset(value: String, days: Int): String? {
        if (!isValidIsoDate(value)) {
            return null
        }
        return try {
            val formatter = java.text.SimpleDateFormat("yyyy-MM-dd", Locale.US).apply {
                isLenient = false
            }
            val date = formatter.parse(value) ?: return null
            val calendar = java.util.Calendar.getInstance().apply {
                time = date
                add(java.util.Calendar.DAY_OF_MONTH, days)
            }
            formatter.format(calendar.time)
        } catch (_: Exception) {
            null
        }
    }

    private fun replacementDateValidationError(replacementDate: String, dueDate: String): String? {
        if (!isValidIsoDate(replacementDate)) {
            return "Use YYYY-MM-DD for replacement date."
        }
        if (replacementDate > todayDate()) {
            return "Replacement date cannot be in the future."
        }
        val earliestReplacementDate = isoDateOffset(dueDate, -REPLACEMENT_WINDOW_DAYS)
        if (earliestReplacementDate != null && replacementDate < earliestReplacementDate) {
            return "Replacement date cannot be earlier than 30 days before the due date."
        }
        return null
    }

    private fun showError(message: String) {
        ensureNativeShell()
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun header(title: String, subtitle: String) {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = gradientDrawable(dp(24))
            elevation = dp(4).toFloat()
            setPadding(dp(22), dp(22), dp(22), dp(22))
        }
        header.addView(logoView(dp(52)), LinearLayout.LayoutParams(dp(52), dp(52)).withEnd(dp(13)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label(title, 26f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label(subtitle, 13f, Color.argb(204, 255, 255, 255), Typeface.NORMAL).withTop(dp(5)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(18)))
    }

    private fun dashboardHeader(
        title: String,
        subtitle: String,
        profile: JSONObject,
    ) {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = gradientDrawable(dp(20))
            elevation = dp(4).toFloat()
            setPadding(dp(18), dp(18), dp(16), dp(18))
        }

        val titleBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        header.addView(logoView(dp(44)), LinearLayout.LayoutParams(dp(44), dp(44)).withEnd(dp(12)))
        titleBox.addView(label(title, 22f, Color.WHITE, Typeface.BOLD))
        titleBox.addView(label(subtitle, 12.5f, Color.argb(218, 255, 255, 255), Typeface.NORMAL).withTop(dp(3)))
        header.addView(titleBox, weightWrap(1f).withEnd(dp(10)))

        // Profile icon
        val profileBtn = ImageButton(this).apply {
            setImageResource(R.drawable.ic_person_24)
            setColorFilter(Color.WHITE)
            background = rounded(Color.argb(55, 255, 255, 255), dp(999))
            contentDescription = "Profile"
            setPadding(dp(10), dp(10), dp(10), dp(10))
            setOnClickListener { showProfileDialog(profile) }
        }
        header.addView(profileBtn, LinearLayout.LayoutParams(dp(48), dp(48)))

        root.addView(header, matchWrap().withBottom(dp(16)))
    }

    private fun profileButton(profile: JSONObject): ImageButton {
        return ImageButton(this).apply {
            setImageResource(R.drawable.ic_person_24)
            setColorFilter(Ink)
            background = rounded(Color.rgb(245, 245, 245), dp(999))
            contentDescription = "Profile"
            setPadding(dp(12), dp(12), dp(12), dp(12))
            setOnClickListener { showProfileDialog(profile) }
        }
    }

    private fun statRow(vararg stats: Triple<String, String, String>) {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        stats.forEachIndexed { index, stat ->
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(Color.WHITE, dp(20))
                elevation = dp(2).toFloat()
                setPadding(dp(14), dp(16), dp(14), dp(14))
            }
            box.addView(label(stat.first, 11f, Muted, Typeface.BOLD))
            box.addView(label(stat.second, 28f, Ink, Typeface.BOLD).withTop(dp(2)))
            // Colored accent underline using the label text for color logic
            val accentColor = when (stat.first) {
                "Alerts", "Overdue", "Pending" -> if (stat.second != "0") Danger else Success
                "Due soon", "Unread" -> if (stat.second != "0") Warning else Success
                else -> Accent
            }
            val accentLine = android.view.View(this).apply {
                background = rounded(accentColor, dp(999))
            }
            box.addView(accentLine, LinearLayout.LayoutParams(dp(32), dp(3)).apply {
                topMargin = dp(8)
            })
            row.addView(box, weightWrap(1f).withEnd(if (index < stats.lastIndex) dp(10) else 0))
        }
        root.addView(row, matchWrap().withBottom(dp(14)))
    }

    private fun sectionTitle(text: String) {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val line = android.view.View(this).apply {
            setBackgroundColor(Stroke)
        }
        row.addView(label(text, 19f, Ink, Typeface.BOLD))
        row.addView(line, LinearLayout.LayoutParams(0, dp(1), 1f).apply {
            marginStart = dp(14)
            gravity = Gravity.CENTER_VERTICAL
        })
        root.addView(row, matchWrap().withTop(dp(20)).withBottom(dp(10)))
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

        val headerRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val thumb = productThumbView(product?.optString("image") ?: "")
        headerRow.addView(thumb, LinearLayout.LayoutParams(dp(72), dp(72)).withEnd(dp(14)))

        val infoCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        infoCol.addView(rowText(name, "${spares.length()} spare(s)", Accent))
        infoCol.addView(label("Installed on $assignedDate", 12.5f, Muted, Typeface.NORMAL).withTop(dp(4)))
        headerRow.addView(infoCol, weightWrap(1f))
        card.addView(headerRow)

        val detailGrid = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        detailGrid.addView(productDetailChip("Spares", "${spares.length()} item(s)", AccentDark), weightWrap(1f).withEnd(dp(8)))
        detailGrid.addView(
            productDetailChip(
                "Schedule",
                if (alertingSpares > 0) "$alertingSpares due soon" else "On track",
                if (alertingSpares > 0) Warning else Success,
            ),
            weightWrap(1f),
        )
        card.addView(detailGrid, matchWrap().withTop(dp(12)))

        if (item.optBoolean("has_warranty")) {
            val endDate = item.optString("warranty_end_date").ifBlank { "not set" }
            val period = item.optString("warranty_period_label").ifBlank { "Warranty" }
            val isActive = item.optBoolean("is_warranty_active", true)
            val label = item.optString("warranty_status_label").ifBlank {
                if (isActive) "Warranty Active" else "Warranty Expired"
            }
            card.addView(infoStrip(label, "$period warranty until $endDate", if (isActive) Accent else Danger))
        }
        card.addView(openDetailsStrip())
        card.setOnClickListener {
            showProductDetail(item, maintenance)
            refreshCurrentScreenSilently()
        }
        root.addView(card, matchWrap().withBottom(dp(12)))
    }

    private fun productThumbView(imagePath: String): ImageView {
        return ImageView(this).apply {
            background = rounded(Color.rgb(241, 246, 250), dp(16), Stroke)
            clipToOutline = true
            contentDescription = "Product photo"
            if (imagePath.isBlank()) {
                setImageResource(R.drawable.pure_h2o_logo)
                scaleType = ImageView.ScaleType.FIT_CENTER
                setPadding(dp(12), dp(12), dp(12), dp(12))
            } else {
                scaleType = ImageView.ScaleType.CENTER_CROP
                loadImageInto(this, ApiClient.absoluteUrl(imagePath))
            }
        }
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
            background = rounded(tint(color), dp(18))
            setPadding(dp(14), dp(12), dp(14), dp(12))
            addView(label(title, 11f, color, Typeface.BOLD))
            addView(label(value, 15f, Ink, Typeface.BOLD).withTop(dp(2)))
        }
    }

    private fun openDetailsStrip(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = gradientDrawable(dp(16))
            setPadding(dp(18), dp(14), dp(18), dp(14))
            addView(label("View Maintenance Schedule", 14f, Color.WHITE, Typeface.BOLD), weightWrap(1f))
            val arrowIcon = ImageView(this@MainActivity).apply {
                setImageResource(R.drawable.ic_arrow_back_24)
                setColorFilter(Color.WHITE)
                // Rotate 180 degrees to show as forward arrow
                rotation = 180f
            }
            addView(arrowIcon, LinearLayout.LayoutParams(dp(20), dp(20)))
        }.withTop(dp(14))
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
            val isActive = item.optBoolean("is_warranty_active", true)
            val label = item.optString("warranty_status_label").ifBlank {
                if (isActive) "Warranty Active" else "Warranty Expired"
            }
            summary.addView(infoStrip(label, "$period warranty until $endDate", if (isActive) Accent else Danger))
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
            background = gradientDrawable(dp(22))
            elevation = dp(4).toFloat()
            setPadding(dp(16), dp(18), dp(18), dp(18))
        }
        // Back button with white tint
        val backBtn = ImageButton(this).apply {
            setImageResource(R.drawable.ic_arrow_back_24)
            setColorFilter(Color.WHITE)
            background = rounded(Color.argb(50, 255, 255, 255), dp(999))
            setPadding(dp(10), dp(10), dp(10), dp(10))
            contentDescription = "Back"
            setOnClickListener { showCachedDashboardOrReload() }
        }
        header.addView(backBtn, LinearLayout.LayoutParams(dp(44), dp(44)).withEnd(dp(12)))
        val headerText = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        headerText.addView(label(title, 21f, Color.WHITE, Typeface.BOLD))
        headerText.addView(label(subtitle, 13f, Color.argb(204, 255, 255, 255), Typeface.NORMAL).withTop(dp(4)))
        header.addView(headerText, weightWrap(1f))
        root.addView(header, matchWrap().withBottom(dp(16)))
    }

    private fun addSpareDetails(
        card: LinearLayout,
        spares: JSONArray,
        clientProductId: Int,
        allowClientActions: Boolean = true,
        allowAdminActions: Boolean = false,
    ) {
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
                spareScheduleRow(
                    spare,
                    name,
                    duration,
                    clientProductId,
                    allowClientActions,
                    allowAdminActions,
                )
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
                refreshCurrentScreenSilently()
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

    private fun showProfileDialog(profile: JSONObject) {
        val isAdmin = profile.optString("role") == "admin"
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = if (isAdmin) "Admin Profile" else "Client Profile",
                subtitle = if (isAdmin) "Admin account and contact details" else "Contact and service preferences",
                badgeText = if (isAdmin) "Admin" else if (profile.optBoolean("is_approved")) "Approved" else "Pending",
                badgeColor = if (isAdmin || profile.optBoolean("is_approved")) Success else Warning,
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
                addView(label(profile.optString("username", if (isAdmin) "Admin" else "Client"), 18f, Ink, Typeface.BOLD))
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
        list.addView(profileLine("Role", if (isAdmin) "Admin" else "Client"))
        if (!isAdmin) {
            list.addView(profileLine("Reminder lead", "${profile.optInt("spare_alert_lead_days", 30)} day(s)"))
            list.addView(profileLine("Status", if (profile.optBoolean("is_approved")) "Approved" else "Pending"))
        }
        val (appVerName, appVerCode) = installedAppVersion()
        list.addView(profileLine("App Version", "v$appVerName ($appVerCode)"))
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
        val updateButton = secondaryButton("Check for Updates")
        shell.addView(updateButton, matchWrap().withTop(dp(10)))
        val logoutButton = secondaryButton("Logout")
        if (!isAdmin) {
            shell.addView(logoutButton, matchWrap().withTop(dp(10)))
        }

        lateinit var dialog: AlertDialog
        dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        editButton.setOnClickListener {
            dialog.dismiss()
            showEditProfileDialog(profile)
        }
        updateButton.setOnClickListener {
            dialog.dismiss()
            checkForAppUpdate(manual = true)
        }
        closeButton.setOnClickListener { dialog.dismiss() }
        logoutButton.setOnClickListener {
            dialog.dismiss()
            showLogoutConfirmation()
        }
        dialog.setOnShowListener {
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showEditProfileDialog(profile: JSONObject) {
        val isAdmin = profile.optString("role") == "admin"
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(PageBackground, dp(24))
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        shell.addView(
            dialogHero(
                title = "Edit Profile",
                subtitle = if (isAdmin) "Keep admin contact details updated" else "Keep contact and service reminder details updated",
                badgeText = if (isAdmin) "Admin" else if (profile.optBoolean("is_approved")) "Approved" else "Pending",
                badgeColor = if (isAdmin || profile.optBoolean("is_approved")) Success else Warning,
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
            inputType = InputType.TYPE_CLASS_PHONE
            hint = "+91XXXXXXXXXX"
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
        if (!isAdmin) {
            form.addView(fieldGroup("Reminder Lead", leadInput), matchWrap().withTop(dp(10)))
        }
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
            val leadDays = if (isAdmin) {
                profile.optInt("spare_alert_lead_days", 30)
            } else {
                leadInput.text.toString().trim().toIntOrNull()
            }

            if (username.isBlank() || phone.isBlank() || address.isBlank()) {
                status.text = "Name, phone, and address are required."
                return@setOnClickListener
            }
            if (!isAdmin && (leadDays == null || leadDays <= 0 || leadDays > 365)) {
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
                        spareAlertLeadDays = leadDays ?: profile.optInt("spare_alert_lead_days", 30),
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showAdminMarkReplacedDialog(clientProductId: Int, spare: JSONObject, spareName: String) {
        val spareId = spare.optInt("spare_id", spare.optInt("id", 0))
        if (clientProductId <= 0 || spareId <= 0) {
            toast("Spare details are not available yet.")
            return
        }
        if (spare.optInt("actual_days_left", spare.optInt("days_left", 0)) > REPLACEMENT_WINDOW_DAYS) {
            toast("Replacement can be marked only within 30 days before the due date.")
            return
        }
        val noteInput = input("Technician / company name").apply {
            setText(spare.optString("response_note"))
        }
        val dateInput = input("Replacement Date").apply {
            setText(todayDate())
        }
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
                badgeText = spare.optString("next_change").ifBlank { "Admin" },
                badgeColor = Success,
            ),
            matchWrap().withBottom(dp(12)),
        )
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20), Stroke)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        form.addView(fieldGroup("Technician / Company Name", noteInput))
        form.addView(fieldGroup("Replacement Date (YYYY-MM-DD)", dateInput), matchWrap().withTop(dp(10)))
        form.addView(label("This confirms the replacement and updates the next spare due date.", 12f, Muted, Typeface.NORMAL).withTop(dp(8)))
        shell.addView(form)
        shell.addView(status, matchWrap().withTop(dp(8)))

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val cancelButton = secondaryButton("Cancel")
        val saveButton = primaryButton("Mark replaced")
        actions.addView(cancelButton, weightWrap(1f).withEnd(dp(10)))
        actions.addView(saveButton, weightWrap(1f))
        shell.addView(actions, matchWrap().withTop(dp(12)))

        val dialog = AlertDialog.Builder(this)
            .setView(ScrollView(this).apply { addView(shell) })
            .create()
        cancelButton.setOnClickListener { dialog.dismiss() }
        saveButton.setOnClickListener {
            val note = noteInput.text.toString().trim()
            val replacementDate = dateInput.text.toString().trim()
            if (note.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Technician or company name is required."
                return@setOnClickListener
            }
            if (replacementDate.isBlank()) {
                status.setTextColor(Danger)
                status.text = "Replacement date is required."
                return@setOnClickListener
            }
            val dateError = replacementDateValidationError(replacementDate, spare.optString("next_change"))
            if (dateError != null) {
                status.setTextColor(Danger)
                status.text = dateError
                return@setOnClickListener
            }
            saveButton.isEnabled = false
            cancelButton.isEnabled = false
            status.setTextColor(Accent)
            status.text = "Saving replacement..."
            executor.execute {
                try {
                    val response = ApiClient.respondSpare(
                        this,
                        clientProductId,
                        spareId,
                        "accept",
                        note,
                        replacementDate,
                    )
                    mainHandler.post {
                        dialog.dismiss()
                        toast(response.optString("message").ifBlank { "Replacement updated" })
                        refreshAfterSuccessfulAction()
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showMarkReplacedDialog(clientProductId: Int, spare: JSONObject, spareName: String) {
        val spareId = spare.optInt("spare_id", spare.optInt("id", 0))
        if (clientProductId <= 0 || spareId <= 0) {
            toast("Spare details are not available yet.")
            return
        }
        if (spare.optInt("actual_days_left", spare.optInt("days_left", 0)) > REPLACEMENT_WINDOW_DAYS) {
            toast("Replacement can be marked only within 30 days before the due date.")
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
                    mainHandler.post {
                        dialog.dismiss()
                        toast(message)
                        refreshAfterSuccessfulAction()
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
            dialog.window?.setBackgroundDrawable(Color.TRANSPARENT.toDrawable())
        }
        dialog.show()
    }

    private fun showRefreshedProductDetail(
        clientProductId: Int,
        assignment: JSONObject?,
        maintenance: JSONObject,
        snapshot: LocalSnapshot? = null,
    ) {
        if (snapshot != null) {
            applySnapshot(snapshot)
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

    private fun applySnapshot(snapshot: LocalSnapshot) {
        lastDashboard = snapshot.dashboard
        lastNotifications = snapshot.notifications
        lastProfile = snapshot.profile
        lastMaintenance = snapshot.maintenance
        lastAdminReports = snapshot.adminReports
        lastAdminClients = snapshot.adminClients
        lastAdminProducts = snapshot.adminProducts
        syncNativeNotificationBadge(snapshot.notifications)
    }

    private fun unreadNotificationCount(notifications: JSONArray): Int {
        return (0 until notifications.length()).count {
            !notifications.getJSONObject(it).optBoolean("is_read")
        }
    }

    private fun syncNativeNotificationBadge(notifications: JSONArray) {
        NotificationHelper.syncUnreadCount(this, unreadNotificationCount(notifications))
    }

    private fun showNewNativeNotifications(previous: JSONArray?, current: JSONArray) {
        val unreadCount = unreadNotificationCount(current)
        syncNativeNotificationBadge(current)
        if (previous == null) {
            return
        }
        val previousIds = mutableSetOf<Int>()
        for (index in 0 until previous.length()) {
            val id = previous.getJSONObject(index).optInt("id", 0)
            if (id > 0) {
                previousIds.add(id)
            }
        }
        for (index in 0 until current.length()) {
            val notification = current.getJSONObject(index)
            val notificationId = notification.optInt("id", 0)
            if (
                notificationId > 0 &&
                !previousIds.contains(notificationId) &&
                !notification.optBoolean("is_read")
            ) {
                NotificationHelper.showPush(
                    context = this,
                    title = notification.optString("title", "Pure H2O"),
                    body = notification.optString("message", "You have a new update."),
                    redirectUrl = notification.optString("redirect_url"),
                    notificationId = notificationId,
                    unreadCount = unreadCount,
                )
            }
        }
    }

    private fun refreshAfterSuccessfulAction() {
        mainHandler.postDelayed({
            refreshCurrentScreenSilently()
        }, 250L)
    }

    private fun refreshCurrentScreenSilently() {
        if (ApiClient.authToken(this).isNullOrBlank() || isSilentRefreshRunning) {
            return
        }
        val screenToRefresh = currentScreen
        if (
            screenToRefresh != SCREEN_DASHBOARD &&
            screenToRefresh != SCREEN_PRODUCT_DETAIL &&
            screenToRefresh != SCREEN_ADMIN_CLIENT_WORKSPACE
        ) {
            return
        }
        val productIdToRefresh = currentProductId
        val maintenanceToKeep = lastMaintenance
        val refreshToken = ApiClient.authToken(this)
        val adminClientIdToRefresh = currentAdminWorkspaceClientId
        isSilentRefreshRunning = true
        executor.execute {
            try {
                val snapshot = loadDashboardSnapshot(maintenanceToKeep, productIdToRefresh, refreshAllMaintenance = false)
                val refreshedAdminWorkspaceClient =
                    if (screenToRefresh == SCREEN_ADMIN_CLIENT_WORKSPACE &&
                        adminClientIdToRefresh != null
                    ) {
                        findAdminClientIn(snapshot.adminClients, adminClientIdToRefresh)
                    } else {
                        null
                    }
                val refreshedAdminWorkspaceMaintenance = mutableMapOf<Int, JSONObject>()
                if (refreshedAdminWorkspaceClient != null) {
                    val assignments = adminClientAssignments(refreshedAdminWorkspaceClient)
                    for (index in 0 until assignments.length()) {
                        val assignmentId = assignments.getJSONObject(index)
                            .optInt("client_product_id", 0)
                        if (assignmentId > 0) {
                            runCatching {
                                refreshedAdminWorkspaceMaintenance[assignmentId] =
                                    ApiClient.maintenanceInfo(this, assignmentId)
                            }
                        }
                    }
                }
                mainHandler.post {
                    if (isDestroyed || refreshToken != ApiClient.authToken(this)) return@post
                    persistSnapshot(snapshot)
                    val scrollY = scrollView.scrollY
                    val previousDashboard = lastDashboard
                    val previousNotifications = lastNotifications
                    val previousProfile = lastProfile
                    val previousMaintenance = lastMaintenance
                    val previousAdminReports = lastAdminReports
                    val previousAdminClients = lastAdminClients
                    val previousAdminProducts = lastAdminProducts
                    lastDashboard = snapshot.dashboard
                    lastNotifications = snapshot.notifications
                    lastProfile = snapshot.profile
                    lastMaintenance = snapshot.maintenance
                    lastAdminReports = snapshot.adminReports
                    lastAdminClients = snapshot.adminClients
                    lastAdminProducts = snapshot.adminProducts
                    showNewNativeNotifications(previousNotifications, snapshot.notifications)
                    if (currentScreen == SCREEN_DASHBOARD && screenToRefresh == SCREEN_DASHBOARD) {
                        val oldKey = dashboardSnapshotKey(
                            previousDashboard,
                            previousNotifications,
                            previousProfile,
                            previousMaintenance,
                            previousAdminReports,
                            previousAdminClients,
                            previousAdminProducts,
                        )
                        val newKey = dashboardSnapshotKey(
                            snapshot.dashboard,
                            snapshot.notifications,
                            snapshot.profile,
                            snapshot.maintenance,
                            snapshot.adminReports,
                            snapshot.adminClients,
                            snapshot.adminProducts,
                        )
                        if (oldKey != newKey) {
                            renderDashboard(
                                snapshot.dashboard,
                                snapshot.notifications,
                                snapshot.profile,
                                snapshot.maintenance,
                                snapshot.adminReports,
                                snapshot.adminClients,
                                snapshot.adminProducts,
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
                    } else if (
                        currentScreen == SCREEN_ADMIN_CLIENT_WORKSPACE &&
                        screenToRefresh == SCREEN_ADMIN_CLIENT_WORKSPACE &&
                        adminClientIdToRefresh != null
                    ) {
                        val client = refreshedAdminWorkspaceClient
                        if (client != null) {
                            val oldKey = currentAdminWorkspaceClientId.toString() +
                                "::" + previousAdminClients?.toString().orEmpty() +
                                "::" + currentAdminWorkspaceMaintenance.toString()
                            val newKey = adminClientIdToRefresh.toString() +
                                "::" + snapshot.adminClients?.toString().orEmpty() +
                                "::" + refreshedAdminWorkspaceMaintenance.toString()
                            if (oldKey != newKey) {
                                currentAdminWorkspaceMaintenance = refreshedAdminWorkspaceMaintenance
                                showAdminClientWorkspace(
                                    client,
                                    snapshot.adminProducts,
                                    refreshedAdminWorkspaceMaintenance,
                                    loading = false,
                                )
                                restoreScroll(scrollY)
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
        adminReports: JSONObject? = null,
        adminClients: JSONArray? = null,
        adminProducts: JSONArray? = null,
    ): String {
        val maintenanceKey = maintenance.toSortedMap().entries.joinToString("|") {
            "${it.key}:${it.value}"
        }
        return listOf(
            dashboard?.toString().orEmpty(),
            notifications?.toString().orEmpty(),
            profile?.toString().orEmpty(),
            maintenanceKey,
            adminReports?.toString().orEmpty(),
            adminClients?.toString().orEmpty(),
            adminProducts?.toString().orEmpty(),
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
            background = rounded(Color.rgb(241, 243, 244), dp(18))
            setPadding(dp(16), dp(12), dp(16), dp(12))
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
            background = rounded(Color.rgb(241, 243, 244), dp(20))
            setPadding(dp(14), dp(12), dp(14), dp(12))

            val icon = TextView(this@MainActivity).apply {
                text = "A"
                textSize = 12f
                gravity = Gravity.CENTER
                setTextColor(Color.WHITE)
                typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
                background = rounded(Accent, dp(999))
            }
            addView(icon, LinearLayout.LayoutParams(dp(36), dp(36)).withEnd(dp(12)))

            val textBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
            }
            textBox.addView(label("Assigned", 11f, Muted, Typeface.BOLD))
            textBox.addView(label(date, 16f, Ink, Typeface.BOLD).withTop(dp(1)))
            addView(textBox, weightWrap(1f))
        }.withTop(dp(12))
    }

    private fun spareScheduleRow(
        spare: JSONObject,
        name: String,
        duration: String,
        clientProductId: Int,
        allowClientActions: Boolean = true,
        allowAdminActions: Boolean = false,
    ): LinearLayout {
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
        val canMarkReplacement = actualDaysLeft <= REPLACEMENT_WINDOW_DAYS
        val showReplacementAction = canMarkReplacement && (allowClientActions || allowAdminActions)

        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(241, 243, 244), dp(22))
            setPadding(dp(16), dp(16), dp(16), dp(16))
            addView(rowText(name, remainingText, color))
            addView(label("$duration cycle - next change $dueDate", 12f, Muted, Typeface.NORMAL).withTop(dp(6)))
            addView(spareProgressStrip(progress, color, remainingText, dueDate))
            if (clientResponse == "accepted") {
                addView(label("Replacement request pending admin approval.", 12f, Warning, Typeface.BOLD).withTop(dp(8)))
            }
            val actions = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            actions.addView(compactButton("History", Ink).apply {
                background = rounded(Color.rgb(224, 224, 224), dp(16))
                setTextColor(Ink)
                setOnClickListener { showSpareHistoryDialog(name, spare) }
            }, weightWrap(if (showReplacementAction) 1f else 1.5f).withEnd(if (showReplacementAction) dp(10) else 0))
            if (allowClientActions && canMarkReplacement) {
                actions.addView(compactButton(if (clientResponse == "accepted") "Redo request" else "Mark replaced", Success).apply {
                    setOnClickListener { showMarkReplacedDialog(clientProductId, spare, name) }
                }, weightWrap(1.5f))
            } else if (allowAdminActions && canMarkReplacement) {
                actions.addView(compactButton("Mark replaced", Success).apply {
                    setOnClickListener { showAdminMarkReplacedDialog(clientProductId, spare, name) }
                }, weightWrap(1.5f))
            }
            addView(actions, matchWrap().withTop(dp(14)))
        }
    }

    private fun spareProgressStrip(progress: Int, color: Int, remainingText: String, dueDate: String): LinearLayout {
        val safeProgress = progress.coerceIn(0, 100)
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(20))
            setPadding(dp(16), dp(14), dp(16), dp(14))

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
                    LinearLayout.LayoutParams(0, dp(10), safeProgress.toFloat()),
                )
            }
            if (safeProgress < 100) {
                track.addView(
                    View(this@MainActivity),
                    LinearLayout.LayoutParams(0, dp(10), (100 - safeProgress).toFloat()),
                )
            }
            addView(track, matchWrap().withTop(dp(10)))

            val bottom = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            bottom.addView(label(remainingText, 12f, color, Typeface.BOLD), weightWrap(1f).withEnd(dp(8)))
            bottom.addView(label("Due $dueDate", 12f, Muted, Typeface.BOLD))
            addView(bottom, matchWrap().withTop(dp(10)))
        }.withTop(dp(12))
    }

    private fun profileLine(title: String, value: String): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(241, 243, 244), dp(18))
            setPadding(dp(14), dp(12), dp(14), dp(12))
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
            background = rounded(Color.WHITE, dp(22), Stroke)
            setPadding(dp(16), dp(16), dp(16), dp(16))

            val textBox = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.VERTICAL
            }
            textBox.addView(label(title, 21f, Ink, Typeface.BOLD))
            textBox.addView(label(subtitle, 13f, Muted, Typeface.BOLD).withTop(dp(3)))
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
            background = rounded(Color.rgb(234, 244, 251), dp(16))
            setPadding(dp(14), dp(10), dp(14), dp(10))
            addView(label(title, 11f, Accent, Typeface.BOLD))
            addView(field, matchWrap().withTop(dp(4)))
        }
    }

    private fun compactStatusCard(title: String, subtitle: String, color: Int) {
        val statusCard = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(Color.WHITE, dp(18), Stroke)
            elevation = dp(1).toFloat()
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }
        val iconWrap = FrameLayout(this).apply {
            background = rounded(tint(color), dp(12))
            setPadding(dp(10), dp(10), dp(10), dp(10))
        }
        val dropIcon = ImageView(this).apply {
            setImageResource(R.drawable.ic_water_drop_24)
            setColorFilter(color)
        }
        iconWrap.addView(dropIcon, FrameLayout.LayoutParams(dp(20), dp(20), Gravity.CENTER))
        statusCard.addView(iconWrap, LinearLayout.LayoutParams(dp(40), dp(40)).withEnd(dp(12)))

        val textCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        textCol.addView(label(title, 15f, Ink, Typeface.BOLD))
        textCol.addView(label(subtitle, 12.5f, Muted, Typeface.NORMAL).withTop(dp(2)))
        statusCard.addView(textCol, weightWrap(1f))

        root.addView(statusCard, matchWrap().withBottom(dp(12)))
    }

    private fun emptyCard(title: String, body: String) {
        val card = card()
        card.gravity = Gravity.CENTER_HORIZONTAL
        // Water drop icon
        val dropIcon = ImageView(this).apply {
            setImageResource(R.drawable.ic_water_drop_24)
            setColorFilter(Color.rgb(209, 232, 240))
        }
        card.addView(dropIcon, LinearLayout.LayoutParams(dp(48), dp(48)).apply {
            gravity = Gravity.CENTER_HORIZONTAL
            bottomMargin = dp(10)
        })
        card.addView(label(title, 17f, Ink, Typeface.BOLD).apply { gravity = Gravity.CENTER })
        card.addView(label(body, 13f, Muted, Typeface.NORMAL).apply {
            gravity = Gravity.CENTER
        }.withTop(dp(5)))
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
            background = rounded(Color.rgb(234, 244, 251), dp(16))
            setPadding(dp(14), dp(12), dp(14), dp(12))
            addView(label(label, 11f, color, Typeface.BOLD))
            addView(label(value, 14f, Ink, Typeface.BOLD).withTop(dp(3)))
        }.withTop(dp(10))
    }

    private fun card(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.WHITE, dp(24))
            elevation = dp(2).toFloat()
            setPadding(dp(20), dp(20), dp(20), dp(20))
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
            background = rounded(Color.rgb(234, 244, 251), dp(16))
            setPadding(dp(18), 0, dp(18), 0)
            minHeight = dp(56)
        }
    }

    private fun logoView(size: Int): ImageView {
        return ImageView(this).apply {
            setImageResource(R.drawable.pure_h2o_logo)
            scaleType = ImageView.ScaleType.FIT_CENTER
            background = rounded(Color.argb(60, 255, 255, 255), dp(18))
            setPadding(dp(8), dp(8), dp(8), dp(8))
            contentDescription = "Pure H2O logo"
            minimumWidth = size
            minimumHeight = size
        }
    }

    private fun profilePhotoView(imagePath: String, size: Int): ImageView {
        return ImageView(this).apply {
            background = rounded(Color.rgb(241, 243, 244), dp(22))
            scaleType = ImageView.ScaleType.CENTER_CROP
            contentDescription = "Profile photo"
            minimumWidth = size
            minimumHeight = size
            clipToOutline = true
            setPadding(dp(2), dp(2), dp(2), dp(2))
            if (imagePath.isBlank()) {
                setImageResource(R.drawable.pure_h2o_logo)
                scaleType = ImageView.ScaleType.FIT_CENTER
                setPadding(dp(16), dp(16), dp(16), dp(16))
            } else {
                loadImageInto(this, ApiClient.absoluteUrl(imagePath))
            }
        }
    }

    private fun productImageView(imagePath: String): ImageView {
        return ImageView(this).apply {
            background = rounded(Color.rgb(241, 243, 244), dp(24))
            scaleType = ImageView.ScaleType.CENTER_CROP
            minimumHeight = dp(180)
            clipToOutline = true
            setPadding(dp(2), dp(2), dp(2), dp(2))
            contentDescription = "Product photo"
            if (imagePath.isBlank()) {
                setImageResource(R.drawable.pure_h2o_logo)
                scaleType = ImageView.ScaleType.FIT_CENTER
                setPadding(dp(32), dp(32), dp(32), dp(32))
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
            minHeight = dp(64)
            backgroundTintList = null
            background = gradientDrawable()
            elevation = dp(3).toFloat()
            applyButtonIcon(iconForButtonText(text), Color.WHITE, dp(22), IconPlacement.TOP)
        }
    }

    private fun secondaryButton(text: String): Button {
        return Button(this).apply {
            this.text = text
            textSize = 15f
            setTextColor(Accent)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minHeight = dp(64)
            backgroundTintList = null
            background = rounded(Color.rgb(234, 244, 251), dp(18), Stroke)
            applyButtonIcon(iconForButtonText(text), Accent, dp(22), IconPlacement.TOP)
        }
    }

    private fun compactButton(text: String, color: Int): Button {
        return Button(this).apply {
            this.text = text
            textSize = 12f
            setTextColor(Color.WHITE)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minHeight = dp(44)
            minimumHeight = dp(44)
            minWidth = 0
            minimumWidth = 0
            backgroundTintList = null
            background = rounded(color, dp(14))
            setPadding(dp(12), 0, dp(12), 0)
            applyButtonIcon(iconForButtonText(text), Color.WHITE, dp(16))
        }
    }

    private fun compactOutlineButton(text: String, color: Int): Button {
        return Button(this).apply {
            this.text = text
            textSize = 12f
            setTextColor(color)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minHeight = dp(42)
            minimumHeight = dp(42)
            minWidth = 0
            minimumWidth = 0
            backgroundTintList = null
            background = rounded(tint(color), dp(16), color)
            setPadding(dp(14), 0, dp(14), 0)
            applyButtonIcon(iconForButtonText(text), color, dp(16))
        }
    }

    private fun Button.setDisabledCompactStyle() {
        isEnabled = false
        setTextColor(Muted)
        backgroundTintList = null
        background = rounded(Color.rgb(241, 243, 244), dp(16), Stroke)
    }

    private fun secondaryIconButton(text: String): Button {
        return Button(this).apply {
            val iconRes = iconForIconOnlyButton(text)
            this.text = if (iconRes == null) text else ""
            textSize = 20f
            setTextColor(Ink)
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            isAllCaps = false
            minWidth = 0
            minHeight = 0
            backgroundTintList = null
            background = rounded(Color.rgb(245, 245, 245), dp(16))
            applyButtonIcon(iconRes, Ink, dp(21), IconPlacement.CENTER)
        }
    }

    private enum class IconPlacement {
        START,
        TOP,
        CENTER,
    }

    private fun Button.applyButtonIcon(
        iconRes: Int?,
        iconColor: Int,
        iconSize: Int,
        placement: IconPlacement = IconPlacement.START,
    ) {
        if (iconRes == null) {
            return
        }
        val drawable = ContextCompat.getDrawable(this@MainActivity, iconRes)?.mutate() ?: return
        drawable.setTint(iconColor)
        drawable.setBounds(0, 0, iconSize, iconSize)
        compoundDrawablePadding = when (placement) {
            IconPlacement.CENTER -> 0
            IconPlacement.TOP   -> dp(4)
            else                -> dp(7)
        }
        when (placement) {
            IconPlacement.START  -> setCompoundDrawables(drawable, null, null, null)
            IconPlacement.TOP    -> setCompoundDrawablesWithIntrinsicBounds(null, drawable, null, null).also {
                                        drawable.setBounds(0, 0, iconSize, iconSize)
                                        setCompoundDrawables(null, drawable, null, null)
                                    }
            IconPlacement.CENTER -> setCompoundDrawables(drawable, null, null, null)
        }
        gravity = Gravity.CENTER
    }

    private fun iconForIconOnlyButton(text: String): Int? {
        return when (text.trim()) {
            "<" -> R.drawable.ic_arrow_back_24
            "X", "x" -> R.drawable.ic_close_24
            else -> null
        }
    }

    private fun iconForButtonText(rawText: String): Int? {
        val text = rawText.trim().lowercase(Locale.US)
        return when {
            text == "dashboard" -> R.drawable.ic_dashboard_24
            text == "clients" -> R.drawable.ic_clients_24
            text == "products" -> R.drawable.ic_product_24
            text == "reports" -> R.drawable.ic_reports_24
            text == "login" || text == "login again" -> R.drawable.ic_login_24
            text == "back to login" || text == "back to dashboard" -> R.drawable.ic_arrow_back_24
            text.contains("create account") || text.contains("signup") -> R.drawable.ic_person_add_24
            text == "logout" -> R.drawable.ic_logout_24
            text.startsWith("show spare alerts") -> R.drawable.ic_calendar_24
            text == "add product" -> R.drawable.ic_add_24
            text == "add spare" -> R.drawable.ic_wrench_24
            text == "profile" -> R.drawable.ic_person_24
            text == "call" -> R.drawable.ic_phone_24
            text == "whatsapp" -> R.drawable.ic_chat_24
            text == "approve" || text.contains("confirm") -> R.drawable.ic_check_24
            text == "deny" || text.contains("deny") -> R.drawable.ic_close_24
            text == "cancel" || text == "close" -> R.drawable.ic_close_24
            text == "directions" -> R.drawable.ic_map_24
            text == "manage spares" -> R.drawable.ic_product_24
            text.contains("library") -> R.drawable.ic_wrench_24
            text.contains("assign") || text.contains("choose product") -> R.drawable.ic_product_24
            text.contains("choose image") || text.contains("change photo") -> R.drawable.ic_image_24
            text == "years" || text == "months" -> R.drawable.ic_calendar_24
            text.contains("try again") || text.contains("redo") -> R.drawable.ic_redo_24
            text == "mark all read" -> R.drawable.ic_check_24
            text == "clear" || text == "clear all" || text == "remove product" -> R.drawable.ic_delete_24
            text == "edit profile" || text == "edit client" -> R.drawable.ic_edit_24
            text == "use current location" -> R.drawable.ic_location_24
            text == "save" || text.contains("save product") || text.contains("save spare") -> R.drawable.ic_save_24
            text == "mark replaced" -> R.drawable.ic_check_24
            text == "submit" -> R.drawable.ic_send_24
            text == "history" -> R.drawable.ic_history_24
            else -> null
        }
    }

    private fun pill(text: String, color: Int): TextView {
        return label(text, 11f, color, Typeface.BOLD).apply {
            gravity = Gravity.CENTER
            background = rounded(tint(color), dp(999))
            setPadding(dp(14), dp(6), dp(14), dp(6))
            letterSpacing = 0.04f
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

    /** Ocean-blue → aqua horizontal gradient for headers & primary buttons. */
    private fun gradientDrawable(radius: Int = dp(20)): android.graphics.drawable.GradientDrawable {
        return android.graphics.drawable.GradientDrawable(
            android.graphics.drawable.GradientDrawable.Orientation.LEFT_RIGHT,
            intArrayOf(
                Color.rgb(0, 119, 182),   // Ocean Blue
                Color.rgb(0, 150, 199),   // Mid Blue
                Color.rgb(72, 202, 228),  // Sky Aqua
            ),
        ).apply {
            cornerRadius = radius.toFloat()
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

    private fun createNotificationChannel() {
        NotificationHelper.ensureChannel(this)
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

    private fun openDial(phone: String) {
        if (phone.isBlank()) {
            toast("Phone number is missing.")
            return
        }
        runCatching {
            startActivity(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", phone, null)))
        }.onFailure {
            toast("Could not open dialer.")
        }
    }

    private fun openSupportWhatsApp(phone: String) {
        val digits = phone.filter { it.isDigit() }
        if (digits.isBlank()) {
            toast("WhatsApp number is missing.")
            return
        }
        val message = Uri.encode("Hello Pure H2O, I need support.")
        openExternalUrl("https://wa.me/$digits?text=$message")
    }

    private fun logSupportActionAndOpen(
        phone: String,
        sourceScreen: String,
        note: String,
        openWhatsApp: Boolean,
    ) {
        if (openWhatsApp) {
            openSupportWhatsApp(phone)
        } else {
            openDial(phone)
        }
        executor.execute {
            runCatching {
                ApiClient.logSupportCall(
                    context = this,
                    phone = phone,
                    sourceScreen = sourceScreen,
                    note = note,
                )
            }
        }
    }

    private fun openExternalUrl(url: String) {
        if (url.isBlank()) {
            toast("Link is missing.")
            return
        }
        runCatching {
            startActivity(Intent(Intent.ACTION_VIEW, url.toUri()))
        }.onFailure {
            toast("Could not open link.")
        }
    }

    private fun ensureNativeShell() {
        hideAdminBottomNavigation()
    }

    private fun handleAppBack() {
        when (currentScreen) {
            SCREEN_SIGNUP -> showLogin()
            SCREEN_PRODUCT_DETAIL, SCREEN_ERROR -> showCachedDashboardOrReload()
            SCREEN_ADMIN_CLIENT_WORKSPACE -> showCachedDashboardOrReload()
            SCREEN_LOADING -> showCachedDashboardOrReload()
            SCREEN_DASHBOARD -> {
                if (lastDashboard?.optString("role") == "admin" && adminTab != ADMIN_TAB_DASHBOARD) {
                    switchAdminTab(ADMIN_TAB_DASHBOARD)
                } else {
                    finish()
                }
            }
            else -> finish()
        }
    }

    private fun showCachedDashboardOrReload() {
        val dashboard = lastDashboard
        val notifications = lastNotifications
        val profile = lastProfile
        if (dashboard != null && notifications != null && profile != null) {
            renderDashboard(
                dashboard,
                notifications,
                profile,
                lastMaintenance,
                lastAdminReports,
                lastAdminClients,
                lastAdminProducts,
            )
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
        when (this) {
            is java.net.SocketTimeoutException -> return "The server took too long to respond. Try again."
            is javax.net.ssl.SSLException -> return "Could not establish a secure connection."
            is java.io.IOException -> return "Could not reach Pure H2O. Check your connection and try again."
            is org.json.JSONException -> return "The server returned an unexpected response. Try again later."
        }
        val raw = message.orEmpty().trim()
        if (raw.isBlank()) {
            return "Something went wrong."
        }
        return humanReadableApiError(raw)?.take(260) ?: raw.take(260)
    }

    private fun humanReadableApiError(raw: String): String? {
        return try {
            extractApiError(JSONObject(raw))
        } catch (_: Exception) {
            try {
                extractApiError(JSONArray(raw))
            } catch (_: Exception) {
                null
            }
        }
    }

    private fun extractApiError(value: Any?): String? {
        return when (value) {
            null, JSONObject.NULL -> null
            is String -> value.trim().ifBlank { null }
            is JSONObject -> {
                val priority = listOf(
                    "detail",
                    "message",
                    "error",
                    "non_field_errors",
                    "name",
                    "duration",
                    "duration_days",
                    "username",
                    "phone",
                    "email",
                    "password",
                    "address",
                    "location",
                    "product",
                    "assigned_date",
                )
                for (key in priority) {
                    val message = if (value.has(key)) extractApiError(value.opt(key)) else null
                    if (!message.isNullOrBlank()) {
                        return message
                    }
                }
                val keys = value.keys()
                while (keys.hasNext()) {
                    val message = extractApiError(value.opt(keys.next()))
                    if (!message.isNullOrBlank()) {
                        return message
                    }
                }
                null
            }
            is JSONArray -> {
                for (index in 0 until value.length()) {
                    val message = extractApiError(value.opt(index))
                    if (!message.isNullOrBlank()) {
                        return message
                    }
                }
                null
            }
            else -> value.toString().trim().ifBlank { null }
        }
    }

    private fun installedAppVersion(): Pair<String, Long> {
        return try {
            val pInfo = packageManager.getPackageInfo(packageName, 0)
            val name = pInfo.versionName ?: "1.0.0"
            val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                pInfo.longVersionCode
            } else {
                @Suppress("DEPRECATION")
                pInfo.versionCode.toLong()
            }
            name to code
        } catch (_: Exception) {
            "1.0.0" to 1L
        }
    }

    private fun checkForAppUpdate(manual: Boolean) {
        if (!ApiClient.hasServerUrl()) {
            if (manual) toast("Please configure Server URL first.")
            return
        }
        if (!manual && hasCheckedAppUpdateThisSession) return
        hasCheckedAppUpdateThisSession = true

        executor.execute {
            try {
                val payload = ApiClient.checkAppVersion()
                val info = payload.optJSONObject("customer_app") ?: return@execute
                val latestVersion = info.optString("latest_version", "1.0.0")
                val latestCode = info.optLong("latest_version_code", 1L)
                val minCode = info.optLong("min_supported_version_code", 1L)
                val isMandatory = info.optBoolean("is_mandatory_update", false)
                val releaseNotes = info.optString("release_notes", "").trim()
                val downloadUrl = info.optString("apk_download_url", "").trim()
                    .ifBlank { ApiClient.absoluteUrl("app/android-app/download/?type=customer") }

                val (installedName, installedCode) = installedAppVersion()
                val mustUpdate = installedCode < minCode || (isMandatory && installedCode < latestCode)
                val hasUpdate = installedCode < latestCode

                mainHandler.post {
                    if (isFinishing || isDestroyed) return@post
                    if (mustUpdate || hasUpdate) {
                        val notesBlock = if (releaseNotes.isNotBlank()) "\n\nWhat's new:\n$releaseNotes" else ""
                        val builder = AlertDialog.Builder(this)
                            .setTitle(if (mustUpdate) "Update Required (v$latestVersion)" else "Update Available (v$latestVersion)")
                            .setMessage("Your current version is v$installedName ($installedCode).$notesBlock")
                            .setCancelable(!mustUpdate)
                            .setPositiveButton("Download Update") { _, _ ->
                                runCatching {
                                    startActivity(Intent(Intent.ACTION_VIEW, downloadUrl.toUri()))
                                }.onFailure {
                                    toast("Unable to open download link.")
                                }
                            }
                        if (!mustUpdate) {
                            builder.setNegativeButton("Later", null)
                        }
                        builder.show()
                    } else if (manual) {
                        toast("You are on the latest version (v$installedName).")
                    }
                }
            } catch (e: Exception) {
                if (manual) {
                    mainHandler.post { toast("Update check failed: ${e.message ?: "Network error"}") }
                }
            }
        }
    }

    private fun Exception.loginMessage(): String {
        if (this is java.io.IOException || this is org.json.JSONException) return cleanMessage()
        val raw = message.orEmpty().trim()
        if (raw.isBlank()) return "Please enter your registered mobile number."

        val lower = raw.lowercase(Locale.US)
        if (lower.contains("failed to connect") || lower.contains("connection refused") || lower.contains("cannot connect") || lower.contains("cannot reach server") || lower.contains("no route to host") || lower.contains("network is unreachable")) {
            return "Cannot connect to server (${ApiClient.serverUrl().trimEnd('/')}). Please check Wi-Fi and server status."
        }
        if (lower.contains("timeout") || lower.contains("timed out")) {
            return "Connection timed out. Please check your network connection."
        }

        return try {
            val json = JSONObject(raw)
            when {
                json.has("phone") -> {
                    val p = json.get("phone")
                    if (p is JSONArray && p.length() > 0) p.getString(0) else p.toString()
                }
                json.has("username") -> {
                    val u = json.get("username")
                    if (u is JSONArray && u.length() > 0) u.getString(0) else u.toString()
                }
                json.has("non_field_errors") -> {
                    val arr = json.optJSONArray("non_field_errors")
                    if (arr != null && arr.length() > 0) arr.getString(0) else "Sign in failed."
                }
                json.has("detail") -> json.optString("detail").ifBlank { "Sign in failed." }
                json.has("error") -> json.optString("error").ifBlank { "Sign in failed." }
                else -> ApiClient.parseErrorMessage(raw, "Sign in failed. Please check your mobile number.")
            }
        } catch (_: Exception) {
            when {
                "customer mobile number was not found" in lower || "mobile number was not found" in lower ->
                    "Customer mobile number was not found. Please verify your number or sign up."
                "valid" in lower && "mobile number" in lower ->
                    "Please enter a valid 10-digit mobile number."
                "admin" in lower ->
                    "This mobile number belongs to an Admin account. Please use the Admin Portal."
                "disabled" in lower || "inactive" in lower ->
                    "This account is currently inactive. Please contact support."
                raw.length in 1..150 && !lower.contains("<html") && !lower.contains("traceback") -> raw
                else -> "Sign in failed. Please check your registered mobile number and try again."
            }
        }
    }

    companion object {
        private const val SCREEN_LOGIN = "login"
        private const val SCREEN_SIGNUP = "signup"
        private const val SCREEN_LOADING = "loading"
        private const val SCREEN_DASHBOARD = "dashboard"
        private const val SCREEN_PRODUCT_DETAIL = "product_detail"
        private const val SCREEN_ADMIN_CLIENT_WORKSPACE = "admin_client_workspace"
        private const val SCREEN_ERROR = "error"
        private const val ADMIN_TAB_DASHBOARD = "admin_dashboard"
        private const val ADMIN_TAB_CLIENTS = "admin_clients"
        private const val ADMIN_TAB_PRODUCTS = "admin_products"
        private const val ADMIN_TAB_REPORTS = "admin_reports"
        private const val REALTIME_REFRESH_MS = 60000L
        private const val REPLACEMENT_WINDOW_DAYS = 30

        // ── Ocean-Blue Design System ────────────────────────────────
        private val PageBackground = Color.rgb(240, 248, 255)   // Alice Blue
        private val DeepWater      = Color.WHITE
        private val Accent         = Color.rgb(0, 119, 182)     // Ocean Blue
        private val AccentDark     = Color.rgb(2, 62, 138)      // Deep Navy
        private val SoftAqua       = Color.rgb(144, 224, 239)   // Sky Aqua
        private val Ink            = Color.rgb(27, 42, 59)      // Dark Navy text
        private val Muted          = Color.rgb(107, 127, 145)   // Slate
        private val Stroke         = Color.rgb(209, 232, 240)   // Light blue-gray border
        private val Success        = Color.rgb(45, 158, 95)     // Fresh Green
        private val Warning        = Color.rgb(244, 162, 97)    // Warm Amber
        private val Danger         = Color.rgb(230, 57, 70)     // Coral Red
        // ────────────────────────────────────────────────────────────
    }
}
