import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../providers/admin_state.dart';
import '../services/cache_service.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';

class AdminProfileScreen extends StatefulWidget {
  const AdminProfileScreen({super.key});

  @override
  State<AdminProfileScreen> createState() => _AdminProfileScreenState();
}

class _AdminProfileScreenState extends State<AdminProfileScreen> {
  final _emailCtrl = TextEditingController();
  final _phoneCtrl = TextEditingController();
  final _addressCtrl = TextEditingController();
  final _leadDaysCtrl = TextEditingController();

  final _companyCtrl = TextEditingController();
  final _supPhoneCtrl = TextEditingController();
  final _supPhoneOptCtrl = TextEditingController();
  final _supEmailCtrl = TextEditingController();
  final _supAddressCtrl = TextEditingController();
  final _serverCtrl = TextEditingController();

  String? _profileLogoPath;
  String? _companyLogoPath;
  String _companyLogoUrl = '';
  bool _loadingSupport = true;
  bool _savingProfile = false;
  bool _savingSupport = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    final state = context.read<AdminState>();
    final p = state.profile;
    if (p != null) {
      _emailCtrl.text = p.email;
      _phoneCtrl.text = p.phone;
      _addressCtrl.text = p.address;
      _leadDaysCtrl.text = '${p.spareAlertLeadDays}';
    }
    _serverCtrl.text = state.serverUrl;
    _loadSupportSettings();
  }

  Future<void> _loadSupportSettings() async {
    setState(() => _loadingSupport = true);
    try {
      final s = await context.read<AdminState>().api.fetchSupportSettings();
      if (!mounted) return;
      _companyCtrl.text = s.companyName;
      _supPhoneCtrl.text = s.supportPhone;
      _supPhoneOptCtrl.text = s.supportPhoneOptional;
      _supEmailCtrl.text = s.supportEmail;
      _supAddressCtrl.text = s.supportAddress;
      _companyLogoUrl = s.companyLogoUrl;
    } catch (e) {
      if (mounted) _error = e;
    } finally {
      if (mounted) setState(() => _loadingSupport = false);
    }
  }

  @override
  void dispose() {
    _emailCtrl.dispose();
    _phoneCtrl.dispose();
    _addressCtrl.dispose();
    _leadDaysCtrl.dispose();
    _companyCtrl.dispose();
    _supPhoneCtrl.dispose();
    _supPhoneOptCtrl.dispose();
    _supEmailCtrl.dispose();
    _supAddressCtrl.dispose();
    _serverCtrl.dispose();
    super.dispose();
  }

  Future<void> _saveProfile() async {
    setState(() => _savingProfile = true);
    try {
      final state = context.read<AdminState>();
      final leadDays = int.tryParse(_leadDaysCtrl.text.trim()) ?? 7;
      await state.api.updateProfile(
        email: _emailCtrl.text.trim(),
        phone: _phoneCtrl.text.trim(),
        address: _addressCtrl.text.trim(),
        spareAlertLeadDays: leadDays.clamp(1, 90),
        logoPath: _profileLogoPath,
      );
      await state.refreshFromApi(silent: true);
      if (mounted) showAppSuccessSnackBar(context, 'Admin profile saved.');
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    } finally {
      if (mounted) setState(() => _savingProfile = false);
    }
  }

  Future<void> _saveSupport() async {
    setState(() => _savingSupport = true);
    try {
      final state = context.read<AdminState>();
      final updated = await state.api.updateSupportSettings({
        'company_name': _companyCtrl.text.trim(),
        'support_phone': _supPhoneCtrl.text.trim(),
        'support_phone_optional': _supPhoneOptCtrl.text.trim(),
        'support_email': _supEmailCtrl.text.trim(),
        'support_address': _supAddressCtrl.text.trim(),
      }, logoPath: _companyLogoPath);
      if (mounted) {
        setState(() => _companyLogoUrl = updated.companyLogoUrl);
        showAppSuccessSnackBar(context, 'Company support settings saved.');
      }
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    } finally {
      if (mounted) setState(() => _savingSupport = false);
    }
  }

  Future<void> _openPolicyUrl(AdminState state, String path) async {
    final base = state.serverUrl.endsWith('/') ? state.serverUrl : '${state.serverUrl}/';
    final rel = path.startsWith('/') ? path.substring(1) : path;
    await launchUrl(Uri.parse('$base$rel'), mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final profile = state.profile;

    return Scaffold(
      appBar: AppBar(title: const Text('Profile & Company Settings')),
      body: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          if (_error != null) ...[
            AppErrorNotice(error: _error!),
            const SizedBox(height: 12),
          ],
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text('Admin Account', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(14),
                        child: _profileLogoPath != null
                            ? Image.file(File(_profileLogoPath!), width: 58, height: 58, fit: BoxFit.cover)
                            : ProductPhotoThumb(
                                serverUrl: state.serverUrl,
                                rawImageUrl: profile?.logoUrl ?? '',
                                size: 58,
                                radius: 14,
                                fallbackIcon: Icons.person_outline_rounded,
                              ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              profile?.username ?? 'Admin',
                              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
                            ),
                            TextButton.icon(
                              style: TextButton.styleFrom(padding: EdgeInsets.zero),
                              onPressed: () async {
                                final file = await ImagePicker().pickImage(
                                  source: ImageSource.gallery,
                                  maxWidth: 1000,
                                  imageQuality: 85,
                                );
                                if (file != null) setState(() => _profileLogoPath = file.path);
                              },
                              icon: const Icon(Icons.photo_outlined, size: 17),
                              label: const Text('Change Avatar'),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _emailCtrl,
                    keyboardType: TextInputType.emailAddress,
                    decoration: const InputDecoration(labelText: 'Admin Email'),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _phoneCtrl,
                    keyboardType: TextInputType.phone,
                    decoration: const InputDecoration(labelText: 'Admin Phone'),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _addressCtrl,
                    maxLines: 2,
                    decoration: const InputDecoration(labelText: 'Address'),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _leadDaysCtrl,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Spare Alert Lead Days'),
                  ),
                  const SizedBox(height: 14),
                  ElevatedButton(
                    onPressed: _savingProfile ? null : _saveProfile,
                    child: _savingProfile
                        ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                        : const Text('Save Admin Profile'),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text('Company & Support Info', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
                  const SizedBox(height: 10),
                  if (_loadingSupport)
                    const Center(child: Padding(padding: EdgeInsets.all(16), child: CircularProgressIndicator()))
                  else ...[
                    Row(
                      children: [
                        ClipRRect(
                          borderRadius: BorderRadius.circular(14),
                          child: _companyLogoPath != null
                              ? Image.file(File(_companyLogoPath!), width: 58, height: 58, fit: BoxFit.cover)
                              : ProductPhotoThumb(
                                  serverUrl: state.serverUrl,
                                  rawImageUrl: _companyLogoUrl,
                                  size: 58,
                                  radius: 14,
                                  fallbackIcon: Icons.business_rounded,
                                ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: () async {
                              final file = await ImagePicker().pickImage(
                                source: ImageSource.gallery,
                                maxWidth: 1000,
                                imageQuality: 85,
                              );
                              if (file != null) setState(() => _companyLogoPath = file.path);
                            },
                            icon: const Icon(Icons.image_outlined),
                            label: const Text('Change Company Logo'),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: _companyCtrl,
                      decoration: const InputDecoration(labelText: 'Company Name'),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: _supPhoneCtrl,
                      keyboardType: TextInputType.phone,
                      decoration: const InputDecoration(labelText: 'Primary Support Phone'),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: _supPhoneOptCtrl,
                      keyboardType: TextInputType.phone,
                      decoration: const InputDecoration(labelText: 'Secondary Support Phone (optional)'),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: _supEmailCtrl,
                      keyboardType: TextInputType.emailAddress,
                      decoration: const InputDecoration(labelText: 'Support Email'),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: _supAddressCtrl,
                      maxLines: 2,
                      decoration: const InputDecoration(labelText: 'Office / Service Center Address'),
                    ),
                    const SizedBox(height: 14),
                    ElevatedButton(
                      onPressed: _savingSupport ? null : _saveSupport,
                      child: _savingSupport
                          ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                          : const Text('Save Support Info'),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text('Backend Server Connection', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _serverCtrl,
                    keyboardType: TextInputType.url,
                    decoration: const InputDecoration(labelText: 'Server URL (HTTPS)'),
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: () async {
                            _serverCtrl.text = CacheService.defaultServerUrl;
                            await state.updateServerUrl(CacheService.defaultServerUrl);
                            if (context.mounted) {
                              showAppSuccessSnackBar(context, 'Reset to default HTTPS server.');
                            }
                          },
                          child: const Text('Use Default'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: ElevatedButton(
                          onPressed: () async {
                            await state.updateServerUrl(_serverCtrl.text.trim());
                            if (context.mounted) {
                              showAppSuccessSnackBar(context, 'Server URL updated.');
                            }
                          },
                          child: const Text('Apply URL'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          Card(
            child: Column(
              children: [
                ListTile(
                  leading: const Icon(Icons.privacy_tip_outlined, color: AppTheme.oceanPrimary),
                  title: const Text('Privacy Policy', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: const Text('Read Pure H2O data collection and account deletion policies'),
                  trailing: const Icon(Icons.open_in_new_rounded, size: 18),
                  onTap: () => _openPolicyUrl(state, '/privacy-policy/'),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.delete_forever_outlined, color: AppTheme.danger),
                  title: const Text(
                    'Delete Account / Policy Info',
                    style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.danger),
                  ),
                  subtitle: const Text('Open web deletion policy or request account removal'),
                  onTap: () async {
                    final action = await showDialog<String>(
                      context: context,
                      builder: (ctx) => AlertDialog(
                        title: const Text('Account Deletion Policy'),
                        content: const Text(
                          'Administrator accounts require verification for deletion so business records remain protected. '
                          'You can review our public deletion steps online or submit a request to verify deletion rules.',
                        ),
                        actions: [
                          TextButton(
                            onPressed: () => Navigator.pop(ctx, 'web'),
                            child: const Text('Open Web Policy'),
                          ),
                          TextButton(
                            onPressed: () => Navigator.pop(ctx, 'cancel'),
                            child: const Text('Cancel'),
                          ),
                          ElevatedButton(
                            style: ElevatedButton.styleFrom(backgroundColor: AppTheme.danger),
                            onPressed: () => Navigator.pop(ctx, 'api'),
                            child: const Text('Request Deletion'),
                          ),
                        ],
                      ),
                    );
                    if (!context.mounted) return;
                    if (action == 'web') {
                      await _openPolicyUrl(state, '/delete-account/');
                    } else if (action == 'api') {
                      try {
                        await state.deleteMyAccount();
                      } catch (e) {
                        if (context.mounted) showAppErrorSnackBar(context, e);
                      }
                    }
                  },
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
