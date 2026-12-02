import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../providers/app_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/connectivity_banner.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _phoneController = TextEditingController();
  final _nameController = TextEditingController();
  final _emailController = TextEditingController();
  final _addressController = TextEditingController();
  final _locationController = TextEditingController();

  bool _isSignup = false;
  bool _loading = false;
  String? _successMessage;
  Object? _errorObject;

  @override
  void dispose() {
    _phoneController.dispose();
    _nameController.dispose();
    _emailController.dispose();
    _addressController.dispose();
    _locationController.dispose();
    super.dispose();
  }

  Future<void> _openServerUrlDialog(AppState state) async {
    final controller = TextEditingController(
      text: state.serverUrl.replaceAll(RegExp(r'/$'), ''),
    );
    final saved = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Server Address'),
        content: TextField(
          controller: controller,
          keyboardType: TextInputType.url,
          decoration: const InputDecoration(
            hintText: 'https://pureh20.in',
            labelText: 'Server URL',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, controller.text.trim()),
            style: ElevatedButton.styleFrom(minimumSize: const Size(90, 42)),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (saved != null && saved.isNotEmpty) {
      await state.updateServerUrl(saved);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Server updated to ${state.serverUrl}')),
        );
      }
    }
  }

  Future<void> _submit() async {
    final phone = _phoneController.text.trim();
    if (phone.isEmpty) {
      setState(() {
        _successMessage = null;
        _errorObject = 'Please enter your registered mobile number.';
      });
      return;
    }

    setState(() {
      _loading = true;
      _successMessage = null;
      _errorObject = null;
    });

    final state = context.read<AppState>();
    try {
      if (_isSignup) {
        final name = _nameController.text.trim();
        if (name.isEmpty) {
          throw Exception('Please enter your full name.');
        }
        final msg = await state.register(
          username: name,
          phone: phone,
          email: _emailController.text.trim(),
          address: _addressController.text.trim(),
          location: _locationController.text.trim(),
        );
        if (mounted) {
          setState(() {
            _isSignup = false;
            _errorObject = null;
            _successMessage = msg;
          });
        }
      } else {
        await state.login(phone);
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _successMessage = null;
          _errorObject = e;
        });
      }
    } finally {
      if (mounted) {
        setState(() => _loading = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();

    return Scaffold(
      bottomNavigationBar: const ConnectivityBanner(),
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Container(
                    padding: const EdgeInsets.all(22),
                    decoration: BoxDecoration(
                      gradient: AppTheme.heroGradient,
                      borderRadius: BorderRadius.circular(24),
                      boxShadow: const [
                        BoxShadow(
                          color: Color(0x220D5F78),
                          blurRadius: 20,
                          offset: Offset(0, 10),
                        ),
                      ],
                    ),
                    child: Row(
                      children: [
                        Image.asset(
                          'assets/images/app_logo.png',
                          width: 56,
                          height: 56,
                          fit: BoxFit.contain,
                        ),
                        const SizedBox(width: 14),
                        const Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Pure H2O',
                                style: TextStyle(
                                  color: Colors.white,
                                  fontSize: 24,
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                              SizedBox(height: 2),
                              Text(
                                'Customer Care & Purifier Portal',
                                style: TextStyle(
                                  color: Colors.white70,
                                  fontSize: 13,
                                  fontWeight: FontWeight.w500,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 18),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(22),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  _isSignup ? 'Create Account' : 'Sign In',
                                  style: const TextStyle(
                                    fontSize: 22,
                                    fontWeight: FontWeight.w800,
                                    color: AppTheme.ink,
                                  ),
                                ),
                              ),
                              TextButton(
                                onPressed: () => _openServerUrlDialog(state),
                                style: TextButton.styleFrom(
                                  foregroundColor: AppTheme.muted.withValues(alpha: 0.55),
                                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                                  minimumSize: Size.zero,
                                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                                ),
                                child: const Text(
                                  'Server',
                                  style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Text(
                            _isSignup
                                ? 'Register your mobile number (admin approval required).'
                                : 'Enter your registered mobile number to continue.',
                            style: const TextStyle(fontSize: 13.5, color: AppTheme.muted),
                          ),
                          const SizedBox(height: 18),
                          if (_isSignup) ...[
                            TextField(
                              controller: _nameController,
                              textInputAction: TextInputAction.next,
                              decoration: const InputDecoration(
                                labelText: 'Full Name',
                                prefixIcon: Icon(Icons.person_outline_rounded),
                              ),
                            ),
                            const SizedBox(height: 12),
                          ],
                          TextField(
                            controller: _phoneController,
                            keyboardType: TextInputType.phone,
                            textInputAction: _isSignup ? TextInputAction.next : TextInputAction.done,
                            onSubmitted: (_) => _isSignup ? null : _submit(),
                            decoration: const InputDecoration(
                              labelText: 'Mobile Number',
                              hintText: 'e.g. 9876543210',
                              prefixIcon: Icon(Icons.phone_android_rounded),
                            ),
                          ),
                          if (_isSignup) ...[
                            const SizedBox(height: 12),
                            TextField(
                              controller: _emailController,
                              keyboardType: TextInputType.emailAddress,
                              textInputAction: TextInputAction.next,
                              decoration: const InputDecoration(
                                labelText: 'Email (Optional)',
                                prefixIcon: Icon(Icons.email_outlined),
                              ),
                            ),
                            const SizedBox(height: 12),
                            TextField(
                              controller: _addressController,
                              textInputAction: TextInputAction.next,
                              decoration: const InputDecoration(
                                labelText: 'Address (Optional)',
                                prefixIcon: Icon(Icons.home_outlined),
                              ),
                            ),
                            const SizedBox(height: 12),
                            TextField(
                              controller: _locationController,
                              textInputAction: TextInputAction.done,
                              decoration: const InputDecoration(
                                labelText: 'City / Location (Optional)',
                                prefixIcon: Icon(Icons.location_on_outlined),
                              ),
                            ),
                          ],
                          if (_errorObject != null) ...[
                            const SizedBox(height: 14),
                            AppErrorNotice(error: _errorObject!),
                          ] else if (_successMessage != null) ...[
                            const SizedBox(height: 14),
                            Container(
                              padding: const EdgeInsets.all(12),
                              decoration: BoxDecoration(
                                color: AppTheme.success.withValues(alpha: 0.1),
                                borderRadius: BorderRadius.circular(12),
                              ),
                              child: Text(
                                _successMessage!,
                                style: const TextStyle(
                                  color: AppTheme.success,
                                  fontWeight: FontWeight.w600,
                                  fontSize: 13,
                                ),
                              ),
                            ),
                          ],
                          const SizedBox(height: 20),
                          ElevatedButton(
                            onPressed: _loading ? null : _submit,
                            child: _loading
                                ? const SizedBox(
                                    width: 22,
                                    height: 22,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2.5,
                                      color: Colors.white,
                                    ),
                                  )
                                : Text(_isSignup ? 'Register Account' : 'Sign In'),
                          ),
                          const SizedBox(height: 8),
                          TextButton(
                            onPressed: _loading
                                ? null
                                : () => setState(() {
                                      _isSignup = !_isSignup;
                                      _errorObject = null;
                                      _successMessage = null;
                                    }),
                            child: Text(
                              _isSignup
                                  ? 'Already registered? Sign In'
                                  : 'New customer? Create Account',
                              style: const TextStyle(
                                color: AppTheme.oceanPrimary,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
