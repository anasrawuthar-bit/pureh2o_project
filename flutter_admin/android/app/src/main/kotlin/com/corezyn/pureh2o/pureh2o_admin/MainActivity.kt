package com.corezyn.pureh2o.pureh2o_admin

import android.app.Activity
import android.content.Intent
import android.provider.OpenableColumns
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    private val pickApkRequestCode = 9042
    private var pendingApkResult: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "pureh2o/file_picker")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "pickApkFile" -> {
                        if (pendingApkResult != null) {
                            result.error("BUSY", "File chooser is already open", null)
                            return@setMethodCallHandler
                        }
                        pendingApkResult = result
                        val intent = Intent(Intent.ACTION_GET_CONTENT).apply {
                            type = "*/*"
                            addCategory(Intent.CATEGORY_OPENABLE)
                        }
                        @Suppress("DEPRECATION")
                        startActivityForResult(
                            Intent.createChooser(intent, "Select APK File"),
                            pickApkRequestCode
                        )
                    }
                    else -> result.notImplemented()
                }
            }
    }

    @Suppress("DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != pickApkRequestCode) return
        val callback = pendingApkResult
        pendingApkResult = null
        if (callback == null) return
        if (resultCode != Activity.RESULT_OK || data?.data == null) {
            callback.success(null)
            return
        }
        try {
            val uri = data.data!!
            var fileName = "release.apk"
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx >= 0) {
                        val candidate = cursor.getString(idx)
                        if (!candidate.isNullOrBlank()) fileName = candidate
                    }
                }
            }
            val safeName = fileName.replace(Regex("[^A-Za-z0-9._-]"), "_")
            val destDir = File(cacheDir, "upload_temp").apply { mkdirs() }
            val destFile = File(destDir, safeName)
            contentResolver.openInputStream(uri)?.use { input ->
                destFile.outputStream().use { output -> input.copyTo(output) }
            }
            callback.success(destFile.absolutePath)
        } catch (e: Exception) {
            callback.error("PICK_FAILED", e.message ?: "Unable to read selected file", null)
        }
    }
}
