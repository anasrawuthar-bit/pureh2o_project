import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'login_screen.dart';

class WebViewScreen extends StatefulWidget {
  final String baseUrl;
  final Map<String, String> cookies;

  const WebViewScreen({
    super.key,
    required this.baseUrl,
    required this.cookies,
  });

  @override
  State<WebViewScreen> createState() => _WebViewScreenState();
}

class _WebViewScreenState extends State<WebViewScreen> {
  late final WebViewController _controller;
  bool _isLoading = true;

  // URL schemes that should be opened by the system (phone, mail, etc.)
  static const _externalSchemes = [
    'tel:',
    'mailto:',
    'sms:',
    'whatsapp:',
    'https://wa.me',
    'https://api.whatsapp.com',
    'geo:',
    'intent:',
  ];

  @override
  void initState() {
    super.initState();
    _initWebView();
  }

  void _initWebView() {
    _controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageStarted: (_) {
            if (mounted) setState(() => _isLoading = true);
          },
          onPageFinished: (url) async {
            if (mounted) {
              setState(() => _isLoading = false);
            }
          },
          onNavigationRequest: (request) {
            final url = request.url;

            // Intercept logout — redirect back to login screen
            if (url.contains('/logout')) {
              _handleLogout();
              return NavigationDecision.prevent;
            }

            // Handle external URL schemes (tel:, mailto:, whatsapp:, etc.)
            for (final scheme in _externalSchemes) {
              if (url.startsWith(scheme)) {
                _launchExternalUrl(url);
                return NavigationDecision.prevent;
              }
            }

            return NavigationDecision.navigate;
          },
          onWebResourceError: (error) {
            if (mounted) {
              setState(() => _isLoading = false);
            }
          },
        ),
      )
      ..setUserAgent(
        'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36',
      );

    _loadWithSession();
  }

  /// Launch tel:, mailto:, whatsapp: etc. URLs via the system
  Future<void> _launchExternalUrl(String url) async {
    final uri = Uri.parse(url);
    try {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    } catch (_) {
      // Silently ignore if no app can handle the URL
    }
  }

  Future<void> _loadWithSession() async {
    final cookieManager = WebViewCookieManager();

    // Parse the base URL to get the domain
    final uri = Uri.parse(widget.baseUrl);

    // Set each cookie
    for (final entry in widget.cookies.entries) {
      await cookieManager.setCookie(
        WebViewCookie(
          name: entry.key,
          value: entry.value,
          domain: uri.host,
          path: '/',
        ),
      );
    }

    // Now load the dashboard
    await _controller.loadRequest(
      Uri.parse('${widget.baseUrl}/dashboard/'),
    );
  }

  Future<void> _handleLogout() async {
    final cookieManager = WebViewCookieManager();
    await cookieManager.clearCookies();
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove('auth_base_url');
    await prefs.remove('auth_csrftoken');
    await prefs.remove('auth_sessionid');

    if (!mounted) return;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute(builder: (_) => const LoginScreen()),
    );
  }

  Future<void> _handleBackButton() async {
    // First: try to go back within the WebView
    if (await _controller.canGoBack()) {
      await _controller.goBack();
      return;
    }
    await SystemNavigator.pop();
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop) {
          _handleBackButton();
        }
      },
      child: Scaffold(
        body: SafeArea(
          child: Stack(
            children: [
              WebViewWidget(controller: _controller),
              if (_isLoading)
                const Align(
                  alignment: Alignment.topCenter,
                  child: LinearProgressIndicator(
                    minHeight: 3,
                    color: Color(0xFF0d6efd),
                    backgroundColor: Colors.transparent,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
