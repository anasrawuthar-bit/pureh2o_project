package com.corezyn.pureh2o_customer

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : FlutterActivity() {
    companion object {
        private const val LOCATION_PERMISSION_REQUEST_CODE = 4201
    }

    private var pendingPermissionResult: MethodChannel.Result? = null
    private var activeLocationManager: LocationManager? = null
    private var activeLocationListener: LocationListener? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "pureh2o/location")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "isGpsEnabled" -> {
                        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
                        result.success(isLocationServiceEnabled(lm))
                    }
                    "openLocationSettings" -> {
                        val intent = Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS).apply {
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        startActivity(intent)
                        result.success(true)
                    }
                    "checkPermission" -> {
                        result.success(currentLocationPermissionState())
                    }
                    "requestPermission" -> {
                        if (hasLocationPermission()) {
                            result.success("granted")
                            return@setMethodCallHandler
                        }
                        pendingPermissionResult?.error(
                            "CANCELLED",
                            "Superseded by another location permission request.",
                            null
                        )
                        pendingPermissionResult = result
                        ActivityCompat.requestPermissions(
                            this,
                            arrayOf(
                                Manifest.permission.ACCESS_FINE_LOCATION,
                                Manifest.permission.ACCESS_COARSE_LOCATION
                            ),
                            LOCATION_PERMISSION_REQUEST_CODE
                        )
                    }
                    "openAppSettings" -> {
                        val intent = Intent(
                            Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                            Uri.parse("package:$packageName")
                        ).apply {
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        startActivity(intent)
                        result.success(true)
                    }
                    "getCurrentPosition" -> {
                        fetchCurrentLocation(result)
                    }
                    else -> result.notImplemented()
                }
            }
    }

    private fun isLocationServiceEnabled(lm: LocationManager): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            lm.isLocationEnabled
        } else {
            lm.isProviderEnabled(LocationManager.GPS_PROVIDER) ||
                lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER)
        }
    }

    private fun hasLocationPermission(): Boolean {
        val fine = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.ACCESS_FINE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED
        val coarse = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.ACCESS_COARSE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED
        return fine || coarse
    }

    private fun currentLocationPermissionState(): String {
        if (hasLocationPermission()) return "granted"
        val prefs = getSharedPreferences("pureh2o_location_prefs", Context.MODE_PRIVATE)
        val askedBefore = prefs.getBoolean("asked_location_perm", false)
        val showRationale = ActivityCompat.shouldShowRequestPermissionRationale(
            this,
            Manifest.permission.ACCESS_FINE_LOCATION
        ) || ActivityCompat.shouldShowRequestPermissionRationale(
            this,
            Manifest.permission.ACCESS_COARSE_LOCATION
        )
        return if (askedBefore && !showRationale) "permanently_denied" else "denied"
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != LOCATION_PERMISSION_REQUEST_CODE) return
        val prefs = getSharedPreferences("pureh2o_location_prefs", Context.MODE_PRIVATE)
        prefs.edit().putBoolean("asked_location_perm", true).apply()

        val callback = pendingPermissionResult ?: return
        pendingPermissionResult = null
        callback.success(currentLocationPermissionState())
    }

    @SuppressLint("MissingPermission")
    private fun fetchCurrentLocation(result: MethodChannel.Result) {
        if (!hasLocationPermission()) {
            result.error("PERMISSION_DENIED", "Location permission is required.", null)
            return
        }
        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        if (!isLocationServiceEnabled(lm)) {
            result.error("GPS_DISABLED", "GPS location is turned off.", null)
            return
        }

        // Fast path when a fresh recent fix is already cached
        val now = System.currentTimeMillis()
        val recentCandidates = listOf(
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER
        ).mapNotNull { provider ->
            try {
                if (lm.isProviderEnabled(provider)) lm.getLastKnownLocation(provider) else null
            } catch (_: SecurityException) {
                null
            }
        }
        val freshFix = recentCandidates
            .filter { now - it.time <= 60_000L && it.accuracy <= 120f }
            .minByOrNull { it.accuracy }
        if (freshFix != null) {
            result.success(
                mapOf(
                    "latitude" to freshFix.latitude,
                    "longitude" to freshFix.longitude
                )
            )
            return
        }

        clearActiveLocationUpdates()

        val providers = listOf(
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER
        ).filter {
            try {
                lm.isProviderEnabled(it)
            } catch (_: Exception) {
                false
            }
        }

        if (providers.isEmpty()) {
            val fallback = recentCandidates.minByOrNull { it.accuracy }
            if (fallback != null) {
                result.success(
                    mapOf(
                        "latitude" to fallback.latitude,
                        "longitude" to fallback.longitude
                    )
                )
            } else {
                result.error("GPS_DISABLED", "GPS provider is unavailable. Turn on GPS and try again.", null)
            }
            return
        }

        val settled = AtomicBoolean(false)
        lateinit var timeoutRunnable: Runnable

        val listener = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                if (settled.compareAndSet(false, true)) {
                    mainHandler.removeCallbacks(timeoutRunnable)
                    clearActiveLocationUpdates()
                    result.success(
                        mapOf(
                            "latitude" to location.latitude,
                            "longitude" to location.longitude
                        )
                    )
                }
            }

            @Deprecated("Deprecated in Java")
            override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
            override fun onProviderEnabled(provider: String) {}
            override fun onProviderDisabled(provider: String) {}
        }

        timeoutRunnable = Runnable {
            if (settled.compareAndSet(false, true)) {
                clearActiveLocationUpdates()
                val lastBest = recentCandidates.minByOrNull { it.accuracy }
                if (lastBest != null) {
                    result.success(
                        mapOf(
                            "latitude" to lastBest.latitude,
                            "longitude" to lastBest.longitude
                        )
                    )
                } else {
                    result.error(
                        "LOCATION_TIMEOUT",
                        "Could not detect GPS location in time. Try moving near a window or outdoors.",
                        null
                    )
                }
            }
        }

        activeLocationManager = lm
        activeLocationListener = listener
        mainHandler.postDelayed(timeoutRunnable, 15_000L)

        try {
            for (provider in providers) {
                lm.requestLocationUpdates(provider, 0L, 0f, listener, Looper.getMainLooper())
            }
        } catch (ex: Exception) {
            if (settled.compareAndSet(false, true)) {
                mainHandler.removeCallbacks(timeoutRunnable)
                clearActiveLocationUpdates()
                result.error("LOCATION_UNAVAILABLE", "Unable to start GPS tracking right now.", null)
            }
        }
    }

    private fun clearActiveLocationUpdates() {
        val lm = activeLocationManager
        val listener = activeLocationListener
        activeLocationManager = null
        activeLocationListener = null
        if (lm != null && listener != null) {
            try {
                lm.removeUpdates(listener)
            } catch (_: Exception) {
            }
        }
    }

    override fun onDestroy() {
        clearActiveLocationUpdates()
        pendingPermissionResult = null
        super.onDestroy()
    }
}
