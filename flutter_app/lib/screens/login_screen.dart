import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';
import 'webview_screen.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _usernameController = TextEditingController();
  final _passwordController = TextEditingController();
  final _formKey = GlobalKey<FormState>();

  bool _isLoading = false;
  bool _obscurePassword = true;
  String? _errorMessage;
  String _serverUrl = 'http://192.168.1.100:8000';
  bool _navigatedToWebView = false;

  @override
  void initState() {
    super.initState();
    _initScreen();
  }

  Future<void> _initScreen() async {
    await _loadServerUrl();
    await _tryAutoResumeSession();
  }

  Future<void> _loadServerUrl() async {
    final prefs = await SharedPreferences.getInstance();
    if (!mounted) return;
    setState(() => _serverUrl = prefs.getString('server_url') ?? _serverUrl);
  }

  Future<void> _saveServerUrl(String url) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('server_url', url);
  }

  String get _baseUrl {
    String url = _serverUrl.trim();
    if (url.endsWith('/')) url = url.substring(0, url.length - 1);
    return url;
  }

  Future<void> _persistSession(String baseUrl, Map<String, String> cookies) async {
    final sessionId = (cookies['sessionid'] ?? '').trim();
    final csrfToken = (cookies['csrftoken'] ?? '').trim();
    if (sessionId.isEmpty || csrfToken.isEmpty) {
      return;
    }
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('auth_base_url', baseUrl);
    await prefs.setString('auth_sessionid', sessionId);
    await prefs.setString('auth_csrftoken', csrfToken);
  }

  Future<void> _tryAutoResumeSession() async {
    final prefs = await SharedPreferences.getInstance();
    final savedBaseUrl = (prefs.getString('auth_base_url') ?? '').trim();
    final savedSessionId = (prefs.getString('auth_sessionid') ?? '').trim();
    final savedCsrfToken = (prefs.getString('auth_csrftoken') ?? '').trim();
    if (savedBaseUrl.isEmpty || savedSessionId.isEmpty || savedCsrfToken.isEmpty) {
      return;
    }
    if (!mounted || _navigatedToWebView) {
      return;
    }
    _navigatedToWebView = true;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute(
        builder: (_) => WebViewScreen(
          baseUrl: savedBaseUrl,
          cookies: {
            'csrftoken': savedCsrfToken,
            'sessionid': savedSessionId,
          },
        ),
      ),
    );
  }

  void _showServerUrlDialog() {
    final controller = TextEditingController(text: _serverUrl);
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: const Row(
          children: [
            Icon(Icons.dns_outlined, color: Color(0xFF0d6efd)),
            SizedBox(width: 8),
            Text('Server URL'),
          ],
        ),
        content: TextField(
          controller: controller,
          decoration: const InputDecoration(
            hintText: 'http://192.168.1.100:8000',
            prefixIcon: Icon(Icons.link),
          ),
          keyboardType: TextInputType.url,
          autocorrect: false,
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () {
              final newUrl = controller.text.trim();
              if (newUrl.isNotEmpty) {
                setState(() => _serverUrl = newUrl);
                _saveServerUrl(newUrl);
              }
              Navigator.pop(ctx);
            },
            child: const Text('Save'),
          ),
        ],
      ),
    );
  }

  Future<void> _login() async {
    if (!_formKey.currentState!.validate()) return;

    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      // Step 1: GET the login page to obtain the CSRF token
      final loginPageUrl = Uri.parse('$_baseUrl/login/');
      final getResponse = await http.get(loginPageUrl);

      if (getResponse.statusCode != 200) {
        throw Exception('Cannot reach server. Check the server URL.');
      }

      // Extract csrftoken from Set-Cookie header
      String? csrfToken;
      final setCookieHeaders = getResponse.headers['set-cookie'];
      if (setCookieHeaders != null) {
        final csrfMatch =
            RegExp(r'csrftoken=([^;]+)').firstMatch(setCookieHeaders);
        if (csrfMatch != null) {
          csrfToken = csrfMatch.group(1);
        }
      }

      // Also try extracting from the HTML form (csrfmiddlewaretoken)
      if (csrfToken == null) {
        final bodyMatch = RegExp(r'csrfmiddlewaretoken.*?value=["\x27]([^"\x27]+)')
            .firstMatch(getResponse.body);
        if (bodyMatch != null) {
          csrfToken = bodyMatch.group(1);
        }
      }

      if (csrfToken == null) {
        throw Exception('Could not obtain CSRF token from server.');
      }

      // Step 2: POST login credentials
      final postResponse = await http.post(
        loginPageUrl,
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
          'Cookie': 'csrftoken=$csrfToken',
          'Referer': '$_baseUrl/login/',
        },
        body: {
          'csrfmiddlewaretoken': csrfToken,
          'username': _usernameController.text.trim(),
          'password': _passwordController.text,
        },
      );

      // Django login: on success it returns a 302 redirect to dashboard
      // http package doesn't follow redirects by default for POST
      if (postResponse.statusCode == 302 || postResponse.statusCode == 200) {
        // Extract session cookie from response
        final postCookies = postResponse.headers['set-cookie'] ?? '';
        final sessionMatch =
            RegExp(r'sessionid=([^;]+)').firstMatch(postCookies);

        if (sessionMatch != null || postResponse.statusCode == 302) {
          final sessionId = sessionMatch?.group(1) ?? '';

          // Collect all cookies for the WebView
          final cookies = <String, String>{};
          cookies['csrftoken'] = csrfToken;
          if (sessionId.isNotEmpty) {
            cookies['sessionid'] = sessionId;
          }

          await _persistSession(_baseUrl, cookies);

          if (!mounted) return;
          _navigatedToWebView = true;
          Navigator.pushReplacement(
            context,
            MaterialPageRoute(
              builder: (_) => WebViewScreen(
                baseUrl: _baseUrl,
                cookies: cookies,
              ),
            ),
          );
          return;
        }
      }

      // If we get here, login failed
      // Try to extract error message from response body
      String errorMsg = 'Invalid username or password.';
      if (postResponse.body.contains('Please enter a correct')) {
        errorMsg =
            'Please enter a correct username and password.';
      } else if (postResponse.body.contains('This account is inactive')) {
        errorMsg = 'This account is inactive.';
      }

      setState(() => _errorMessage = errorMsg);
    } catch (e) {
      setState(() {
        if (e.toString().contains('SocketException') ||
            e.toString().contains('Connection refused') ||
            e.toString().contains('Failed host lookup')) {
          _errorMessage =
              'Cannot connect to server.\nCheck the server URL and make sure the server is running.';
        } else {
          _errorMessage = e.toString().replaceFirst('Exception: ', '');
        }
      });
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  void dispose() {
    _usernameController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF0F4FF),
      body: SafeArea(
        child: Stack(
          children: [
          // Background gradient decoration
          Positioned(
            top: -100,
            right: -100,
            child: Container(
              width: 300,
              height: 300,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: RadialGradient(
                  colors: [
                    const Color(0xFF0d6efd).withAlpha(40),
                    const Color(0xFF0d6efd).withAlpha(0),
                  ],
                ),
              ),
            ),
          ),
          Positioned(
            bottom: -80,
            left: -80,
            child: Container(
              width: 250,
              height: 250,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: RadialGradient(
                  colors: [
                    const Color(0xFF0d6efd).withAlpha(30),
                    const Color(0xFF0d6efd).withAlpha(0),
                  ],
                ),
              ),
            ),
          ),

          // Settings gear icon — subtle, top right
          Positioned(
            top: 8,
            right: 8,
            child: Opacity(
              opacity: 0.3,
              child: IconButton(
                icon: const Icon(Icons.settings, size: 22),
                color: Colors.grey.shade600,
                onPressed: _showServerUrlDialog,
                tooltip: 'Server settings',
              ),
            ),
          ),

          // Main content
          Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 28),
              child: Form(
                key: _formKey,
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    const SizedBox(height: 40),

                    // Logo / branding
                    Container(
                      width: 100,
                      height: 100,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(24),
                        boxShadow: [
                          BoxShadow(
                            color: const Color(0xFF0d6efd).withAlpha(40),
                            blurRadius: 20,
                            offset: const Offset(0, 8),
                          ),
                        ],
                      ),
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(12),
                        child: Image.asset(
                          'assets/images/logo.png',
                          fit: BoxFit.contain,
                        ),
                      ),
                    ),
                    const SizedBox(height: 20),
                    const Text(
                      'PureH2O',
                      style: TextStyle(
                        fontSize: 28,
                        fontWeight: FontWeight.bold,
                        color: Color(0xFF0d6efd),
                        letterSpacing: 1,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      'Sign in to your account',
                      style: TextStyle(
                        fontSize: 15,
                        color: Colors.grey.shade600,
                      ),
                    ),
                    const SizedBox(height: 36),

                    // Login card
                    Container(
                      padding: const EdgeInsets.all(24),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(20),
                        boxShadow: [
                          BoxShadow(
                            color: Colors.black.withAlpha(18),
                            blurRadius: 20,
                            offset: const Offset(0, 4),
                          ),
                        ],
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          // Error message
                          if (_errorMessage != null) ...[
                            Container(
                              padding: const EdgeInsets.all(12),
                              decoration: BoxDecoration(
                                color: Colors.red.shade50,
                                borderRadius: BorderRadius.circular(10),
                                border:
                                    Border.all(color: Colors.red.shade200),
                              ),
                              child: Row(
                                children: [
                                  Icon(Icons.error_outline,
                                      color: Colors.red.shade700, size: 20),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Text(
                                      _errorMessage!,
                                      style: TextStyle(
                                        color: Colors.red.shade700,
                                        fontSize: 13,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            const SizedBox(height: 16),
                          ],

                          // Username field
                          TextFormField(
                            controller: _usernameController,
                            decoration: const InputDecoration(
                              labelText: 'Username / Email / Mobile',
                              prefixIcon: Icon(Icons.person_outline),
                            ),
                            textInputAction: TextInputAction.next,
                            autocorrect: false,
                            validator: (value) {
                              if (value == null || value.trim().isEmpty) {
                                return 'Please enter your username';
                              }
                              return null;
                            },
                          ),
                          const SizedBox(height: 16),

                          // Password field
                          TextFormField(
                            controller: _passwordController,
                            decoration: InputDecoration(
                              labelText: 'Password',
                              prefixIcon:
                                  const Icon(Icons.lock_outline),
                              suffixIcon: IconButton(
                                icon: Icon(
                                  _obscurePassword
                                      ? Icons.visibility_off_outlined
                                      : Icons.visibility_outlined,
                                ),
                                onPressed: () => setState(
                                    () => _obscurePassword = !_obscurePassword),
                              ),
                            ),
                            obscureText: _obscurePassword,
                            textInputAction: TextInputAction.done,
                            onFieldSubmitted: (_) => _login(),
                            validator: (value) {
                              if (value == null || value.isEmpty) {
                                return 'Please enter your password';
                              }
                              return null;
                            },
                          ),
                          const SizedBox(height: 24),

                          // Sign In button
                          SizedBox(
                            height: 50,
                            child: ElevatedButton(
                              onPressed: _isLoading ? null : _login,
                              child: _isLoading
                                  ? const SizedBox(
                                      width: 22,
                                      height: 22,
                                      child: CircularProgressIndicator(
                                        strokeWidth: 2.5,
                                        color: Colors.white,
                                      ),
                                    )
                                  : const Row(
                                      mainAxisAlignment:
                                          MainAxisAlignment.center,
                                      children: [
                                        Icon(Icons.login, size: 20),
                                        SizedBox(width: 8),
                                        Text('Sign In'),
                                      ],
                                    ),
                            ),
                          ),
                          const SizedBox(height: 14),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              TextButton(
                                onPressed: _isLoading ? null : _openForgotPasswordPrompt,
                                child: const Text('Forgot password?'),
                              ),
                              TextButton(
                                onPressed: _isLoading
                                    ? null
                                    : () => _openExternalPath('/app/register/'),
                                child: const Text('Sign up'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),

                    const SizedBox(height: 40),
                  ],
                ),
              ),
            ),
          ),
        ],
        ),
      ),
    );
  }

  String _normalizePhoneForWhatsApp(String value) {
    final digits = value.replaceAll(RegExp(r'\D'), '');
    if (digits.isEmpty || RegExp(r'^0+$').hasMatch(digits)) {
      return '';
    }
    return digits;
  }

  Future<void> _openExternalPath(String path) async {
    final uri = Uri.parse('$_baseUrl$path');
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  Future<Map<String, dynamic>> _fetchSupportContact() async {
    final response = await http.get(Uri.parse('$_baseUrl/api/auth/support/contact/'));
    if (response.statusCode != 200) {
      throw Exception('Support details are unavailable right now.');
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<void> _openForgotPasswordPrompt() async {
    try {
      final supportData = await _fetchSupportContact();
      final adminName =
          (supportData['support_admin_username'] ?? 'Admin Support').toString();
      final adminPhone = (supportData['support_admin_phone'] ?? '').toString();
      final whatsappNumber = _normalizePhoneForWhatsApp(adminPhone);

      if (!mounted) return;

      final accountController = TextEditingController();
      final shouldSend = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
          title: const Text('Forgot Password'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Admin: $adminName'),
              const SizedBox(height: 4),
              Text('Phone: ${adminPhone.isEmpty ? 'Not configured' : adminPhone}'),
              const SizedBox(height: 12),
              TextField(
                controller: accountController,
                decoration: const InputDecoration(
                  labelText: 'Username / Mobile',
                  hintText: 'Username / Mobile Number / Email used to create the profile',
                ),
                autocorrect: false,
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Send on WhatsApp'),
            ),
          ],
        ),
      );

      if (shouldSend != true) {
        return;
      }

      if (whatsappNumber.isEmpty) {
        await _openExternalPath('/password-reset/');
        return;
      }

      final accountHint = accountController.text.trim();
      final messageLines = <String>[
        'Hello $adminName, I forgot my PureH2O password and need reset help.',
      ];
      if (accountHint.isNotEmpty) {
        messageLines.add('Account reference: $accountHint');
      }
      final message = Uri.encodeComponent(messageLines.join('\n'));
      final whatsappUri = Uri.parse('https://wa.me/$whatsappNumber?text=$message');
      await launchUrl(whatsappUri, mode: LaunchMode.externalApplication);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e.toString().replaceFirst('Exception: ', '')),
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }
}
