import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../providers/admin_state.dart';
import 'admin_profile_screen.dart';
import 'app_releases_screen.dart';
import 'notifications_screen.dart';
import 'products_catalog_screen.dart';
import 'website_gallery_screen.dart';
import 'website_products_screen.dart';
import 'whatsapp_hub_screen.dart';

class MoreScreen extends StatelessWidget {
  final void Function(int tabIndex)? onSwitchTab;

  const MoreScreen({super.key, this.onSwitchTab});

  Future<void> _openPolicy(BuildContext context, AdminState state, String path) async {
    final base = state.serverUrl.endsWith('/') ? state.serverUrl : '${state.serverUrl}/';
    final rel = path.startsWith('/') ? path.substring(1) : path;
    await launchUrl(Uri.parse('$base$rel'), mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final unread = state.notifications.where((n) => !n.isRead).length;

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: ListTile(
            contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
            leading: CircleAvatar(
              radius: 24,
              backgroundColor: AppTheme.oceanPrimary.withValues(alpha: 0.14),
              child: const Icon(Icons.admin_panel_settings_rounded, color: AppTheme.oceanPrimary),
            ),
            title: Text(
              state.profile?.username ?? 'Admin',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
            ),
            subtitle: Text(
              '${state.profile?.email ?? ''}\n${state.serverUrl}'.trim(),
              style: const TextStyle(fontSize: 12),
            ),
            trailing: const Icon(Icons.edit_outlined),
            onTap: () => Navigator.push(
              context,
              MaterialPageRoute(builder: (_) => const AdminProfileScreen()),
            ),
          ),
        ),
        const SizedBox(height: 12),
        const Padding(
          padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
          child: Text(
            'CATALOG & OPERATIONS',
            style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w800, color: AppTheme.muted, letterSpacing: 0.5),
          ),
        ),
        Card(
          child: Column(
            children: [
              ListTile(
                leading: const Icon(Icons.inventory_2_outlined, color: AppTheme.oceanPrimary),
                title: const Text('Purifier Products & Spares', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('${state.products.length} purifier machines · Color variants & warranty parts'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const ProductsCatalogScreen(initialTab: 0)),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.filter_alt_outlined, color: AppTheme.oceanDeep),
                title: const Text('Spare Templates Library', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('${state.spareTemplates.length} reusable spare templates'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const ProductsCatalogScreen(initialTab: 1)),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.analytics_outlined, color: AppTheme.oceanGreen),
                title: const Text('Reports (Products & Technicians)', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Assigned purifier report & technician performance metrics'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => onSwitchTab?.call(3),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.notifications_none_rounded, color: AppTheme.warning),
                title: const Text('Notifications Center', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text(unread > 0 ? '$unread unread alerts' : 'All alerts read'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const NotificationsScreen()),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        const Padding(
          padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
          child: Text(
            'WEBSITE & WHATSAPP',
            style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w800, color: AppTheme.muted, letterSpacing: 0.5),
          ),
        ),
        Card(
          child: Column(
            children: [
              ListTile(
                leading: const Icon(Icons.chat_outlined, color: Color(0xFF15803D)),
                title: const Text('WhatsApp Hub & Live Chats', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Bridge status, QR connect, templates, and customer chats'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const WhatsAppHubScreen()),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.storefront_outlined, color: AppTheme.oceanPrimary),
                title: const Text('Website Products Management', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Public catalog showcase cards & homepage featured machine'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const WebsiteProductsScreen()),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.photo_library_outlined, color: AppTheme.oceanDeep),
                title: const Text('Website Gallery Management', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Upload, edit, and organize installation gallery photos'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const WebsiteGalleryScreen()),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.android_rounded, color: AppTheme.muted),
                title: const Text('Hosted App Releases', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Manage website APK release archive entries'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const AppReleasesScreen()),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        const Padding(
          padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
          child: Text(
            'ACCOUNT & COMPLIANCE',
            style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w800, color: AppTheme.muted, letterSpacing: 0.5),
          ),
        ),
        Card(
          child: Column(
            children: [
              ListTile(
                leading: const Icon(Icons.tune_rounded, color: AppTheme.oceanPrimary),
                title: const Text('Company Support & Profile', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Support phone, logo, email, server URL, and account settings'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const AdminProfileScreen()),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.privacy_tip_outlined, color: AppTheme.oceanDeep),
                title: const Text('Privacy Policy', style: TextStyle(fontWeight: FontWeight.w700)),
                trailing: const Icon(Icons.open_in_new_rounded, size: 18),
                onTap: () => _openPolicy(context, state, '/privacy-policy/'),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.info_outline_rounded, color: AppTheme.muted),
                title: const Text('App Version', style: TextStyle(fontWeight: FontWeight.w700)),
                trailing: Text(
                  state.appVersionLabel,
                  style: const TextStyle(color: AppTheme.muted, fontWeight: FontWeight.w600, fontSize: 12.5),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        ElevatedButton.icon(
          style: ElevatedButton.styleFrom(backgroundColor: AppTheme.danger),
          onPressed: () async {
            final ok = await showDialog<bool>(
              context: context,
              builder: (ctx) => AlertDialog(
                title: const Text('Sign Out?'),
                content: const Text('Disconnect this device from Pure H2O Admin?'),
                actions: [
                  TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                  ElevatedButton(
                    style: ElevatedButton.styleFrom(backgroundColor: AppTheme.danger),
                    onPressed: () => Navigator.pop(ctx, true),
                    child: const Text('Sign Out'),
                  ),
                ],
              ),
            );
            if (ok == true && context.mounted) {
              await state.logout();
            }
          },
          icon: const Icon(Icons.logout_rounded),
          label: const Text('Sign Out'),
        ),
        const SizedBox(height: 24),
      ],
    );
  }
}
