package com.corezyn.pureh2o.admin

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.View
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.fragment.app.Fragment
import com.google.android.material.bottomnavigation.BottomNavigationView

class AdminMainActivity : AppCompatActivity() {

    private var hasCheckedUpdate = false

    private val notificationPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                AdminNotificationHelper.ensureChannel(this)
                AdminApiClient.registerCurrentDevice(this)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) clearTrayOnTap(intent)
        setContentView(R.layout.activity_admin_main)

        AdminNotificationHelper.ensureChannel(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        val rootView = findViewById<View>(android.R.id.content)
        ViewCompat.setOnApplyWindowInsetsListener(rootView) { view, insets ->
            val sysBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            view.setPadding(sysBars.left, sysBars.top, sysBars.right, sysBars.bottom)
            insets
        }

        AdminApiClient.init(this)

        if (!AdminApiClient.isAuthenticated() || !AdminApiClient.hasServerUrl()) {
            showLogin()
        } else if (savedInstanceState == null) {
            showDashboard()
        } else {
            findViewById<BottomNavigationView>(R.id.bottomNavigation).visibility = View.VISIBLE
        }

        val bottomNav = findViewById<BottomNavigationView?>(R.id.bottomNavigation)
        bottomNav?.setOnItemSelectedListener { item ->
            if (!AdminApiClient.isAuthenticated()) return@setOnItemSelectedListener false
            when (item.itemId) {
                R.id.nav_dashboard -> {
                    replaceFragment(AdminDashboardFragment())
                    true
                }
                R.id.nav_services -> {
                    replaceFragment(AdminServicesFragment())
                    true
                }
                R.id.nav_technicians -> {
                    replaceFragment(AdminTechniciansFragment())
                    true
                }
                R.id.nav_admin_panel -> {
                    replaceFragment(AdminPanelFragment())
                    true
                }
                else -> false
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        clearTrayOnTap(intent)
    }

    private fun clearTrayOnTap(intent: Intent) {
        if (intent.hasExtra("notification_id") || intent.hasExtra("google.message_id")) {
            getSystemService(android.app.NotificationManager::class.java).cancelAll()
        }
    }

    fun showLogin() {
        findViewById<BottomNavigationView>(R.id.bottomNavigation).visibility = View.GONE
        replaceFragment(AdminLoginFragment())
    }

    fun showDashboard() {
        findViewById<BottomNavigationView>(R.id.bottomNavigation).apply {
            visibility = View.VISIBLE
            menu.findItem(R.id.nav_dashboard).isChecked = true
        }
        replaceFragment(AdminDashboardFragment())
        AdminApiClient.registerCurrentDevice(this)
        checkForAppUpdate()
    }

    private fun checkForAppUpdate() {
        if (hasCheckedUpdate || !AdminApiClient.hasServerUrl()) return
        hasCheckedUpdate = true

        val pInfo = runCatching { packageManager.getPackageInfo(packageName, 0) }.getOrNull()
        val installedCode = if (pInfo != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            pInfo.longVersionCode
        } else {
            @Suppress("DEPRECATION")
            pInfo?.versionCode?.toLong() ?: 1L
        }
        val installedName = pInfo?.versionName ?: "1.0.0"

        AdminApiClient.checkAppVersion { success, info ->
            if (!success || info == null || isFinishing || isDestroyed) return@checkAppVersion
            val mustUpdate = installedCode < info.minSupportedVersionCode ||
                (info.isMandatory && installedCode < info.latestVersionCode)
            val hasUpdate = installedCode < info.latestVersionCode
            if (!mustUpdate && !hasUpdate) return@checkAppVersion

            val notes = if (info.releaseNotes.isNotBlank()) "\n\nWhat's new:\n${info.releaseNotes}" else ""
            val downloadUrl = info.apkDownloadUrl.ifBlank {
                "${AdminApiClient.getServerUrl()}/app/android-app/download/?type=admin"
            }
            val builder = AlertDialog.Builder(this)
                .setTitle(if (mustUpdate) "Admin Update Required (v${info.latestVersion})" else "Admin Update Available (v${info.latestVersion})")
                .setMessage("Your current version is v$installedName ($installedCode).$notes")
                .setCancelable(!mustUpdate)
                .setPositiveButton("Download Update") { _, _ ->
                    runCatching {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(downloadUrl)))
                    }
                }
            if (!mustUpdate) {
                builder.setNegativeButton("Later", null)
            }
            builder.show()
        }
    }

    private fun replaceFragment(fragment: Fragment) {
        supportFragmentManager.beginTransaction()
            .replace(R.id.fragmentContainer, fragment)
            .commit()
    }
}
