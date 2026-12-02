package com.corezyn.pureh2o.admin

import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.fragment.app.Fragment

class AdminPanelFragment : Fragment() {
    private var panel: WebView? = null
    private var uploadCallback: ValueCallback<Array<Uri>>? = null
    private val filePicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val files = WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data)
            ?.filter { it.scheme == "content" }?.toTypedArray()
        uploadCallback?.onReceiveValue(files?.takeIf { it.isNotEmpty() })
        uploadCallback = null
    }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val context = requireContext()
        val server = Uri.parse(AdminApiClient.getServerUrl())
        val entryUrl = server.buildUpon().appendPath("node").appendPath("").build().toString()
        val root = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val feedback = TextView(context).apply {
            text = "The admin panel could not load. Check your connection and try again."
            visibility = View.GONE
        }
        val retry = Button(context).apply {
            text = "Retry"
            visibility = View.GONE
            setOnClickListener { panel?.reload() }
        }
        root.addView(feedback)
        root.addView(retry)

        val web = WebView(context)
        panel = web
        root.addView(web, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
        }
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false)

        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (sameServer(server, request.url)) return false
                if (request.isForMainFrame && request.hasGesture() &&
                    request.url.scheme in setOf("https", "http", "mailto", "tel")) {
                    runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                }
                return true
            }

            override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
                feedback.visibility = View.GONE
                retry.visibility = View.GONE
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) {
                    feedback.visibility = View.VISIBLE
                    retry.visibility = View.VISIBLE
                }
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                view: WebView,
                callback: ValueCallback<Array<Uri>>,
                params: FileChooserParams,
            ): Boolean {
                uploadCallback?.onReceiveValue(null)
                uploadCallback = callback
                try {
                    filePicker.launch(params.createIntent())
                } catch (_: ActivityNotFoundException) {
                    callback.onReceiveValue(null)
                    uploadCallback = null
                }
                return true
            }
        }
        web.setDownloadListener { url, agent, disposition, mime, _ ->
            val uri = Uri.parse(url)
            if (sameServer(server, uri)) download(context, uri, agent, disposition, mime)
        }
        if (server.scheme in setOf("https", "http") && !server.host.isNullOrBlank()) {
            if (state == null || web.restoreState(state) == null) web.loadUrl(entryUrl)
        }
        return root
    }

    override fun onViewCreated(view: View, state: Bundle?) {
        requireActivity().onBackPressedDispatcher.addCallback(viewLifecycleOwner, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                val web = panel
                if (web?.canGoBack() == true) web.goBack()
                else (activity as? AdminMainActivity)?.showDashboard()
            }
        })
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        panel?.saveState(outState)
    }

    override fun onDestroyView() {
        uploadCallback?.onReceiveValue(null)
        uploadCallback = null
        panel?.let { web ->
            web.stopLoading()
            (web.parent as? ViewGroup)?.removeView(web)
            web.destroy()
        }
        panel = null
        super.onDestroyView()
    }

    private fun sameServer(server: Uri, target: Uri): Boolean =
        target.scheme == server.scheme && target.host.equals(server.host, ignoreCase = true) &&
            effectivePort(server) == effectivePort(target)

    private fun effectivePort(uri: Uri): Int =
        if (uri.port != -1) uri.port else if (uri.scheme == "https") 443 else 80

    private fun download(context: Context, uri: Uri, agent: String?, disposition: String?, mime: String?) {
        val name = URLUtil.guessFileName(uri.toString(), disposition, mime)
        val request = DownloadManager.Request(uri).apply {
            setTitle(name)
            setMimeType(mime)
            setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            setDestinationInExternalFilesDir(context, Environment.DIRECTORY_DOWNLOADS, name)
            agent?.let { addRequestHeader("User-Agent", it) }
            CookieManager.getInstance().getCookie(uri.toString())?.let { addRequestHeader("Cookie", it) }
        }
        val enqueued = runCatching {
            (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
        }.isSuccess
        Toast.makeText(context, if (enqueued) "Download started" else "Could not start download", Toast.LENGTH_SHORT).show()
    }
}
