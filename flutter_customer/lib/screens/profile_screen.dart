import 'dart:io';

import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../providers/app_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/location_update_sheet.dart';

class ProfileScreen extends StatelessWidget {
  const ProfileScreen({super.key});

  Future<void> _pickPhoto(BuildContext context, AppState state) async {
    final picker = ImagePicker();
    final picked = await picker.pickImage(source: ImageSource.gallery, maxWidth: 900);
    if (picked == null) return;
    try {
      await state.uploadProfilePhoto(File(picked.path));
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Profile photo updated.')),
        );
      }
    } catch (e) {
      if (context.mounted) {
        showAppErrorSnackBar(context, e);
      }
    }
  }

  Future<void> _updateGpsLocation(BuildContext context) async {
    final updated = await showLocationUpdateSheet(context, saveToProfile: true);
    if (updated != null && updated.isNotEmpty && context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Location updated ($updated).')),
      );
    }
  }

  Future<void> _editProfileSheet(BuildContext context, AppState state) async {
    final p = state.profile;
    if (p == null) return;
    final nameCtrl = TextEditingController(text: p.username);
    final phoneCtrl = TextEditingController(text: p.phone);
    final emailCtrl = TextEditingController(text: p.email);
    final addressCtrl = TextEditingController(text: p.address);
    final locCtrl = TextEditingController(text: p.location);

    final saved = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (ctx) => Padding(
        padding: EdgeInsets.fromLTRB(
          20,
          20,
          20,
          MediaQuery.of(ctx).viewInsets.bottom + 20,
        ),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text(
                'Edit Profile',
                style: TextStyle(fontSize: 19, fontWeight: FontWeight.w800, color: AppTheme.ink),
              ),
              const SizedBox(height: 14),
              TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name')),
              const SizedBox(height: 10),
              TextField(controller: phoneCtrl, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone')),
              const SizedBox(height: 10),
              TextField(controller: emailCtrl, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email')),
              const SizedBox(height: 10),
              TextField(controller: addressCtrl, decoration: const InputDecoration(labelText: 'Address')),
              const SizedBox(height: 10),
              TextField(
                controller: locCtrl,
                decoration: InputDecoration(
                  labelText: 'Location / City',
                  suffixIcon: IconButton(
                    icon: const Icon(Icons.my_location_rounded, color: AppTheme.oceanPrimary),
                    tooltip: 'Use GPS Location',
                    onPressed: () async {
                      final gpsCoords = await showLocationUpdateSheet(ctx, saveToProfile: false);
                      if (gpsCoords != null && gpsCoords.isNotEmpty) {
                        locCtrl.text = gpsCoords;
                      }
                    },
                  ),
                ),
              ),
              const SizedBox(height: 16),
              ElevatedButton(
                onPressed: () => Navigator.pop(ctx, true),
                child: const Text('Save Changes'),
              ),
            ],
          ),
        ),
      ),
    );

    if (saved == true) {
      try {
        await state.updateProfile(
          username: nameCtrl.text.trim(),
          phone: phoneCtrl.text.trim(),
          email: emailCtrl.text.trim(),
          address: addressCtrl.text.trim(),
          location: locCtrl.text.trim(),
        );
        if (context.mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Profile saved.')),
          );
        }
      } catch (e) {
        if (context.mounted) {
          showAppErrorSnackBar(context, e);
        }
      }
    }
  }

  Future<void> _confirmDeleteAccount(BuildContext context, AppState state) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete Account Permanently?'),
        content: const Text(
          'This will permanently erase your Pure H2O account, personal details, saved GPS location, purifier schedules, and notification records. This cannot be undone.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.danger,
              minimumSize: const Size(110, 42),
            ),
            child: const Text('Delete Account'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await state.deleteAccount();
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Account deleted permanently.')),
        );
      }
    } catch (e) {
      if (context.mounted) {
        showAppErrorSnackBar(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final p = state.profile;
    final support = state.support;

    return RefreshIndicator(
      color: AppTheme.oceanPrimary,
      onRefresh: () => state.syncAll(silent: false),
      child: ListView(
        key: const PageStorageKey('profile_scroll'),
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 28),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Row(
                children: [
                  GestureDetector(
                    onTap: () => _pickPhoto(context, state),
                    child: Stack(
                      children: [
                        CircleAvatar(
                          radius: 34,
                          backgroundColor: AppTheme.oceanSoft,
                          child: p != null && p.logoUrl.isNotEmpty
                              ? FutureBuilder<String>(
                                  future: state.api.resolveUrl(p.logoUrl),
                                  builder: (_, snap) {
                                    final url = snap.data ?? '';
                                    if (url.isEmpty) {
                                      return const Icon(Icons.person_rounded, size: 34, color: AppTheme.oceanPrimary);
                                    }
                                    return ClipOval(
                                      child: CachedNetworkImage(
                                        imageUrl: url,
                                        width: 68,
                                        height: 68,
                                        fit: BoxFit.cover,
                                        errorWidget: (_, __, ___) => const Icon(Icons.person_rounded, size: 34, color: AppTheme.oceanPrimary),
                                      ),
                                    );
                                  },
                                )
                              : const Icon(Icons.person_rounded, size: 34, color: AppTheme.oceanPrimary),
                        ),
                        Positioned(
                          right: 0,
                          bottom: 0,
                          child: Container(
                            padding: const EdgeInsets.all(5),
                            decoration: const BoxDecoration(
                              color: AppTheme.oceanPrimary,
                              shape: BoxShape.circle,
                            ),
                            child: const Icon(Icons.camera_alt_rounded, size: 13, color: Colors.white),
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          p?.username ?? 'Pure H2O Customer',
                          style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: AppTheme.ink),
                        ),
                        if (p != null && p.phone.isNotEmpty)
                          Text(p.phone, style: const TextStyle(color: AppTheme.muted, fontSize: 13.5)),
                        if (p != null && p.location.isNotEmpty)
                          Text(p.location, style: const TextStyle(color: AppTheme.muted, fontSize: 12.5)),
                      ],
                    ),
                  ),
                  IconButton(
                    onPressed: state.isOnline ? () => _editProfileSheet(context, state) : null,
                    icon: const Icon(Icons.edit_outlined, color: AppTheme.oceanPrimary),
                    tooltip: 'Edit Profile',
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),

          Card(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
              child: Row(
                children: [
                  Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: AppTheme.oceanSoft,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: const Icon(Icons.location_on_rounded, color: AppTheme.oceanPrimary, size: 22),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Service Location',
                          style: TextStyle(fontSize: 14.5, fontWeight: FontWeight.w800, color: AppTheme.ink),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          p != null && p.location.isNotEmpty
                              ? p.location
                              : 'Not set yet · Tap Update GPS',
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(color: AppTheme.muted, fontSize: 12.5),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton.tonalIcon(
                    onPressed: () => _updateGpsLocation(context),
                    style: FilledButton.styleFrom(
                      backgroundColor: AppTheme.oceanSoft,
                      foregroundColor: AppTheme.oceanDeep,
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                      minimumSize: Size.zero,
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                    icon: const Icon(Icons.my_location_rounded, size: 16, color: AppTheme.oceanPrimary),
                    label: const Text(
                      'Update GPS',
                      style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700),
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),

          const Text(
            'Customer Support',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppTheme.ink),
          ),
          const SizedBox(height: 8),
          Card(
            child: Column(
              children: [
                ListTile(
                  leading: const Icon(Icons.call_rounded, color: AppTheme.oceanPrimary),
                  title: const Text('Call Support', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(support.supportPhone),
                  onTap: () {
                    state.api.logSupportCall('call_now', 'profile', support.supportPhone);
                    launchUrl(Uri.parse('tel:${support.supportPhone}'), mode: LaunchMode.externalApplication);
                  },
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.chat_rounded, color: AppTheme.oceanGreen),
                  title: const Text('WhatsApp Support', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(support.whatsappPhone),
                  onTap: () {
                    final digits = support.whatsappPhone.replaceAll(RegExp(r'\D'), '');
                    launchUrl(Uri.parse('https://wa.me/$digits'), mode: LaunchMode.externalApplication);
                  },
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.email_outlined, color: AppTheme.oceanDeep),
                  title: const Text('Email Support', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(support.supportEmail),
                  onTap: () => launchUrl(
                    Uri.parse('mailto:${support.supportEmail}'),
                    mode: LaunchMode.externalApplication,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),

          const Text(
            'App & Privacy',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppTheme.ink),
          ),
          const SizedBox(height: 8),
          Card(
            child: Column(
              children: [
                ListTile(
                  leading: const Icon(Icons.info_outline_rounded, color: AppTheme.oceanPrimary),
                  title: const Text('App Version', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('v${state.installedVersion} (${state.installedVersionCode})'),
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.privacy_tip_outlined, color: AppTheme.oceanDeep),
                  title: const Text('Privacy Policy', style: TextStyle(fontWeight: FontWeight.w700)),
                  trailing: const Icon(Icons.open_in_new_rounded, size: 18, color: AppTheme.muted),
                  onTap: () {
                    final base = state.serverUrl.endsWith('/') ? state.serverUrl : '${state.serverUrl}/';
                    launchUrl(Uri.parse('${base}privacy-policy/'), mode: LaunchMode.externalApplication);
                  },
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.delete_forever_outlined, color: AppTheme.danger),
                  title: const Text('Delete Account', style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.danger)),
                  subtitle: const Text('Permanently remove your account & data', style: TextStyle(fontSize: 12)),
                  onTap: state.isOnline ? () => _confirmDeleteAccount(context, state) : null,
                ),
                const Divider(height: 1),
                ListTile(
                  leading: const Icon(Icons.logout_rounded, color: AppTheme.danger),
                  title: const Text('Sign Out', style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.danger)),
                  onTap: () => state.logout(),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
