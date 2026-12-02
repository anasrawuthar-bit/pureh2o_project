import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';
import 'products_catalog_screen.dart';
import 'whatsapp_hub_screen.dart';

class DashboardScreen extends StatelessWidget {
  final void Function(int tabIndex)? onSwitchTab;

  const DashboardScreen({super.key, this.onSwitchTab});

  Future<void> _handleSpareAction(
    BuildContext context,
    AdminState state,
    SpareAlertItem item,
  ) async {
    final techCtrl = TextEditingController();
    final noteCtrl = TextEditingController();
    final isRequest = item.clientResponse == 'accepted';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(isRequest ? 'Approve Replacement Request' : 'Mark Spare Replaced'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              '${item.clientUsername} · ${item.spareName} (${item.productName})',
              style: const TextStyle(fontSize: 13, color: AppTheme.muted),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: techCtrl,
              decoration: const InputDecoration(
                labelText: 'Technician / Staff Name',
                hintText: 'e.g. Arun / Pure H2O Team',
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: noteCtrl,
              decoration: const InputDecoration(labelText: 'Service Note (optional)'),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(isRequest ? 'Approve & Replace' : 'Confirm'),
          ),
        ],
      ),
    );
    if (confirmed != true || !context.mounted) return;
    try {
      await state.respondSpare(
        item.clientProductId,
        item.spareId,
        action: isRequest ? 'approve' : 'accept',
        technicianName: techCtrl.text.trim(),
        note: noteCtrl.text.trim(),
      );
      if (context.mounted) {
        showAppSuccessSnackBar(context, '${item.spareName} updated.');
      }
    } catch (e) {
      if (context.mounted) showAppErrorSnackBar(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final d = state.dashboard;

    if (d == null) {
      return state.lastError != null
          ? ListView(
              padding: const EdgeInsets.all(16),
              children: [
                AppErrorNotice(error: state.lastError!),
                const SizedBox(height: 12),
                ElevatedButton.icon(
                  onPressed: () => state.refreshFromApi(),
                  icon: const Icon(Icons.refresh_rounded),
                  label: const Text('Retry Sync'),
                ),
              ],
            )
          : const Center(child: CircularProgressIndicator());
    }

    return RefreshIndicator(
      onRefresh: () => state.refreshFromApi(),
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          if (state.lastError != null && state.isOnline) ...[
            AppErrorNotice(error: state.lastError!),
            const SizedBox(height: 12),
          ],
          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                colors: [AppTheme.oceanDeep, AppTheme.oceanPrimary, AppTheme.oceanGreen],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
              borderRadius: BorderRadius.circular(22),
              boxShadow: [
                BoxShadow(
                  color: AppTheme.oceanPrimary.withValues(alpha: 0.24),
                  blurRadius: 16,
                  offset: const Offset(0, 8),
                ),
              ],
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    CircleAvatar(
                      radius: 22,
                      backgroundColor: Colors.white.withValues(alpha: 0.2),
                      child: const Icon(Icons.shield_outlined, color: Colors.white),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Welcome, ${state.profile?.username ?? 'Admin'}',
                            style: const TextStyle(
                              color: Colors.white,
                              fontWeight: FontWeight.w800,
                              fontSize: 18,
                            ),
                          ),
                          Text(
                            'Alert window: next ${d.leadDays} days',
                            style: TextStyle(
                              color: Colors.white.withValues(alpha: 0.88),
                              fontSize: 12.5,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    _KpiPill(label: 'Clients', value: '${d.totalClients}'),
                    const SizedBox(width: 8),
                    _KpiPill(label: 'Pending', value: '${d.pendingApprovalCount}'),
                    const SizedBox(width: 8),
                    _KpiPill(label: 'Overdue', value: '${d.overdueAlertsCount}'),
                    const SizedBox(width: 8),
                    _KpiPill(label: 'Products', value: '${d.totalProducts}'),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),
          Row(
            children: [
              Expanded(
                child: _StatusBox(
                  title: 'Pending Services',
                  count: d.pendingServicesCount,
                  color: AppTheme.warning,
                  onTap: () => onSwitchTab?.call(2),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _StatusBox(
                  title: 'In Progress',
                  count: d.inProgressServicesCount,
                  color: AppTheme.oceanPrimary,
                  onTap: () => onSwitchTab?.call(2),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          const Text(
            'Quick Navigation',
            style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5, color: AppTheme.ink),
          ),
          const SizedBox(height: 8),
          GridView.count(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            crossAxisCount: 3,
            mainAxisSpacing: 8,
            crossAxisSpacing: 8,
            childAspectRatio: 1.15,
            children: [
              _QuickActionTile(
                icon: Icons.how_to_reg_outlined,
                label: 'Approve & Assign',
                badgeCount: d.pendingApprovalCount,
                color: AppTheme.oceanPrimary,
                onTap: () => onSwitchTab?.call(1),
              ),
              _QuickActionTile(
                icon: Icons.inventory_2_outlined,
                label: 'Products & Spares',
                color: AppTheme.oceanDeep,
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const ProductsCatalogScreen()),
                ),
              ),
              _QuickActionTile(
                icon: Icons.analytics_outlined,
                label: 'Reports',
                color: AppTheme.oceanGreen,
                onTap: () => onSwitchTab?.call(3),
              ),
              _QuickActionTile(
                icon: Icons.build_outlined,
                label: 'Services',
                color: AppTheme.warning,
                onTap: () => onSwitchTab?.call(2),
              ),
              _QuickActionTile(
                icon: Icons.chat_outlined,
                label: 'WhatsApp Hub',
                color: const Color(0xFF15803D),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const WhatsAppHubScreen()),
                ),
              ),
              _QuickActionTile(
                icon: Icons.grid_view_outlined,
                label: 'Website & More',
                color: AppTheme.ink,
                onTap: () => onSwitchTab?.call(4),
              ),
            ],
          ),
          const SizedBox(height: 16),
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Spare Replacement Alerts',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppTheme.ink),
                ),
              ),
              Text(
                '${d.spareAlerts.length} active',
                style: const TextStyle(color: AppTheme.muted, fontSize: 12.5, fontWeight: FontWeight.w700),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (d.spareAlerts.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(22),
                child: Text(
                  'No spare alerts in this window.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: AppTheme.muted),
                ),
              ),
            )
          else
            ...d.spareAlerts.map((a) {
              final isOverdue = a.status == 'overdue';
              final color = isOverdue ? AppTheme.danger : AppTheme.warning;
              return Card(
                margin: const EdgeInsets.only(bottom: 10),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          ProductPhotoThumb(
                            serverUrl: state.serverUrl,
                            rawImageUrl: a.productImage,
                            size: 46,
                            radius: 10,
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  '${a.clientUsername} · ${a.spareName}',
                                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14.5, color: AppTheme.ink),
                                ),
                                Text(
                                  '${a.productName} · Due ${a.dueDate}',
                                  style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                                ),
                              ],
                            ),
                          ),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
                            decoration: BoxDecoration(
                              color: color.withValues(alpha: 0.12),
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: Text(
                              isOverdue ? '${a.daysOverdue}d overdue' : '${a.daysLeft}d left',
                              style: TextStyle(color: color, fontWeight: FontWeight.w700, fontSize: 11.5),
                            ),
                          ),
                        ],
                      ),
                      if (a.clientResponse == 'accepted') ...[
                        const SizedBox(height: 6),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
                          decoration: BoxDecoration(
                            color: AppTheme.oceanSoft,
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Text(
                            'Client requested service${a.clientResponseNote.isNotEmpty ? ': ${a.clientResponseNote}' : ''}',
                            style: const TextStyle(color: AppTheme.oceanDeep, fontSize: 11.5, fontWeight: FontWeight.w700),
                          ),
                        ),
                      ],
                      if (a.clientAddress.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text(
                          a.clientAddress,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                        ),
                      ],
                      const SizedBox(height: 8),
                      Wrap(
                        spacing: 6,
                        children: [
                          if (a.clientPhone.isNotEmpty)
                            ActionChip(
                              avatar: const Icon(Icons.call_rounded, size: 15, color: AppTheme.oceanPrimary),
                              label: const Text('Call', style: TextStyle(fontSize: 12)),
                              onPressed: () => launchUrl(
                                Uri.parse('tel:${a.clientPhone}'),
                                mode: LaunchMode.externalApplication,
                              ),
                            ),
                          if (a.whatsappUrl.isNotEmpty)
                            ActionChip(
                              avatar: const Icon(Icons.chat_rounded, size: 15, color: AppTheme.oceanGreen),
                              label: const Text('WhatsApp', style: TextStyle(fontSize: 12)),
                              onPressed: () => launchUrl(
                                Uri.parse(a.whatsappUrl),
                                mode: LaunchMode.externalApplication,
                              ),
                            ),
                          if (a.mapsUrl.isNotEmpty)
                            ActionChip(
                              avatar: const Icon(Icons.directions_rounded, size: 15, color: AppTheme.oceanDeep),
                              label: const Text('Map', style: TextStyle(fontSize: 12)),
                              onPressed: () => launchUrl(
                                Uri.parse(a.mapsUrl),
                                mode: LaunchMode.externalApplication,
                              ),
                            ),
                          ActionChip(
                            avatar: const Icon(Icons.check_circle_outline_rounded, size: 15, color: AppTheme.success),
                            label: Text(
                              a.clientResponse == 'accepted' ? 'Approve Request' : 'Mark Replaced',
                              style: const TextStyle(fontSize: 12),
                            ),
                            onPressed: state.isOnline
                                ? () => _handleSpareAction(context, state, a)
                                : null,
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              );
            }),
        ],
      ),
    );
  }
}

class _KpiPill extends StatelessWidget {
  final String label;
  final String value;

  const _KpiPill({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 9),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.14),
          borderRadius: BorderRadius.circular(14),
        ),
        child: Column(
          children: [
            Text(value, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 16)),
            const SizedBox(height: 2),
            Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: Colors.white.withValues(alpha: 0.85), fontSize: 11),
            ),
          ],
        ),
      ),
    );
  }
}

class _StatusBox extends StatelessWidget {
  final String title;
  final int count;
  final Color color;
  final VoidCallback? onTap;

  const _StatusBox({
    required this.title,
    required this.count,
    required this.color,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            children: [
              CircleAvatar(
                radius: 18,
                backgroundColor: color.withValues(alpha: 0.12),
                child: Text('$count', style: TextStyle(color: color, fontWeight: FontWeight.w800)),
              ),
              const SizedBox(width: 10),
              Expanded(child: Text(title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13))),
            ],
          ),
        ),
      ),
    );
  }
}

class _QuickActionTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final int badgeCount;
  final VoidCallback onTap;

  const _QuickActionTile({
    required this.icon,
    required this.label,
    required this.color,
    this.badgeCount = 0,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(10),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Badge(
                isLabelVisible: badgeCount > 0,
                label: Text('$badgeCount'),
                child: Icon(icon, color: color, size: 26),
              ),
              const SizedBox(height: 6),
              Text(
                label,
                maxLines: 2,
                textAlign: TextAlign.center,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, height: 1.15),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
