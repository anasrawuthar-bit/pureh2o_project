import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../models/models.dart';
import '../providers/app_state.dart';
import '../widgets/mark_replaced_dialog.dart';
import '../widgets/spare_history_sheet.dart';
import 'products_screen.dart';

class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key});

  Future<void> _callSupport(AppState state) async {
    final phone = state.support.supportPhone;
    state.api.logSupportCall('call_now', 'home', phone);
    final uri = Uri.parse('tel:$phone');
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  Future<void> _openWhatsApp(AppState state) async {
    final digits = state.support.whatsappPhone.replaceAll(RegExp(r'\D'), '');
    final uri = Uri.parse('https://wa.me/$digits?text=Hi%20Pure%20H2O,%20I%20need%20support');
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final username = state.profile?.username ?? 'Customer';
    final products = state.products;
    final alerts = state.spareAlerts;
    final nextDue = alerts.isNotEmpty ? alerts.first.dueDate : 'None';

    return RefreshIndicator(
      color: AppTheme.oceanPrimary,
      onRefresh: () => state.syncAll(silent: false),
      child: ListView(
        key: const PageStorageKey('home_scroll'),
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 24),
        children: [
          // Welcome Hero Card
          Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              gradient: AppTheme.heroGradient,
              borderRadius: BorderRadius.circular(24),
              boxShadow: const [
                BoxShadow(
                  color: Color(0x220D5F78),
                  blurRadius: 18,
                  offset: Offset(0, 8),
                ),
              ],
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'WELCOME BACK',
                  style: TextStyle(
                    color: Colors.white.withValues(alpha: 0.8),
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 1.2,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  'Good to see you, $username.',
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 22,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  'Track your water purifiers, filter schedules, and warranty coverage.',
                  style: TextStyle(
                    color: Colors.white.withValues(alpha: 0.9),
                    fontSize: 13.5,
                  ),
                ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    _HeroStat(label: 'Active Systems', value: '${products.length}'),
                    const SizedBox(width: 10),
                    _HeroStat(label: 'Open Alerts', value: '${alerts.length}'),
                    const SizedBox(width: 10),
                    _HeroStat(label: 'Next Due', value: nextDue),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),

          // Quick Support Actions
          Row(
            children: [
              Expanded(
                child: _QuickActionTile(
                  icon: Icons.call_rounded,
                  label: 'Call Support',
                  color: AppTheme.oceanPrimary,
                  onTap: () => _callSupport(state),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _QuickActionTile(
                  icon: Icons.chat_rounded,
                  label: 'WhatsApp',
                  color: AppTheme.oceanGreen,
                  onTap: () => _openWhatsApp(state),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),

          // Upcoming / Overdue Spare Alerts
          if (alerts.isNotEmpty) ...[
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Text(
                  'Maintenance Alerts',
                  style: TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w800,
                    color: AppTheme.ink,
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppTheme.warning.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(999),
                  ),
                  child: Text(
                    '${alerts.length} Due',
                    style: const TextStyle(
                      color: AppTheme.warning,
                      fontWeight: FontWeight.w700,
                      fontSize: 12,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            ...alerts.take(4).map((a) => _SpareAlertCard(alert: a)),
            const SizedBox(height: 16),
          ],

          // Assigned Products Preview
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Your Purifiers',
                style: TextStyle(
                  fontSize: 17,
                  fontWeight: FontWeight.w800,
                  color: AppTheme.ink,
                ),
              ),
              if (products.isNotEmpty)
                TextButton(
                  onPressed: () => state.setTab(1),
                  child: const Text('View All'),
                ),
            ],
          ),
          const SizedBox(height: 8),
          if (products.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Column(
                  children: [
                    Icon(Icons.water_drop_outlined, size: 40, color: AppTheme.muted),
                    SizedBox(height: 10),
                    Text(
                      'No purifiers assigned yet',
                      style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.ink),
                    ),
                    SizedBox(height: 4),
                    Text(
                      'Once Pure H2O installs your purifier, it will appear here automatically.',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: AppTheme.muted, fontSize: 13),
                    ),
                  ],
                ),
              ),
            )
          else
            ...products.map(
              (p) => Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: _HomeProductCard(product: p),
              ),
            ),
        ],
      ),
    );
  }
}

class _HeroStat extends StatelessWidget {
  final String label;
  final String value;

  const _HeroStat({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.14),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: Colors.white.withValues(alpha: 0.2)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                color: Colors.white.withValues(alpha: 0.8),
                fontSize: 11,
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 3),
            Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                color: Colors.white,
                fontSize: 15,
                fontWeight: FontWeight.w800,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _QuickActionTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _QuickActionTile({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, color: color, size: 20),
              const SizedBox(width: 8),
              Text(
                label,
                style: TextStyle(
                  color: color,
                  fontWeight: FontWeight.w700,
                  fontSize: 14,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _SpareAlertCard extends StatelessWidget {
  final SpareAlert alert;

  const _SpareAlertCard({required this.alert});

  @override
  Widget build(BuildContext context) {
    final isOverdue = alert.status == 'overdue';
    final badgeColor = isOverdue ? AppTheme.danger : AppTheme.warning;
    final statusText = isOverdue
        ? 'Overdue'
        : alert.status == 'due_today'
            ? 'Due Today'
            : 'In ${alert.daysLeft}d';

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                CircleAvatar(
                  backgroundColor: badgeColor.withValues(alpha: 0.12),
                  child: Icon(Icons.build_circle_outlined, color: badgeColor),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        alert.spareName,
                        style: const TextStyle(fontWeight: FontWeight.w800, color: AppTheme.ink, fontSize: 15),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '${alert.productName} · Due ${alert.dueDate}',
                        style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: badgeColor.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(999),
                  ),
                  child: Text(
                    statusText,
                    style: TextStyle(
                      color: badgeColor,
                      fontWeight: FontWeight.w700,
                      fontSize: 11.5,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Wrap(
              alignment: WrapAlignment.end,
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: () => showSpareHistorySheet(
                    context,
                    clientProductId: alert.clientProductId,
                    spareId: alert.spareId,
                    spareName: alert.spareName,
                    productName: alert.productName,
                  ),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: AppTheme.ink,
                    side: const BorderSide(color: Color(0xFFD0DCE5)),
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                    minimumSize: Size.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                  icon: const Icon(Icons.history_rounded, size: 17, color: AppTheme.muted),
                  label: const Text('History Log', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5)),
                ),
                FilledButton.tonalIcon(
                  onPressed: () => showMarkReplacedDialog(
                    context,
                    clientProductId: alert.clientProductId,
                    spareId: alert.spareId,
                    spareName: alert.spareName,
                    productName: alert.productName,
                  ),
                  style: FilledButton.styleFrom(
                    backgroundColor: AppTheme.oceanSoft,
                    foregroundColor: AppTheme.oceanDeep,
                    side: const BorderSide(color: Color(0xFFB3DFEC)),
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                    minimumSize: Size.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                  icon: const Icon(Icons.check_circle_rounded, size: 17, color: AppTheme.oceanPrimary),
                  label: const Text('Mark Replaced', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5)),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _HomeProductCard extends StatelessWidget {
  final AssignedProduct product;

  const _HomeProductCard({required this.product});

  @override
  Widget build(BuildContext context) {
    final state = context.read<AppState>();
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: () {
          Navigator.of(context).push(
            MaterialPageRoute(
              builder: (_) => ProductDetailScreen(product: product),
            ),
          );
        },
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            children: [
              ClipRRect(
                borderRadius: BorderRadius.circular(14),
                child: Container(
                  width: 66,
                  height: 66,
                  color: AppTheme.oceanSoft,
                  child: FutureBuilder<String>(
                    future: state.api.resolveUrl(product.imageUrl),
                    builder: (_, snap) {
                      final url = snap.data ?? '';
                      if (url.isEmpty) {
                        return const Icon(Icons.water_drop_rounded, color: AppTheme.oceanPrimary, size: 30);
                      }
                      return CachedNetworkImage(
                        imageUrl: url,
                        fit: BoxFit.cover,
                        errorWidget: (_, __, ___) => const Icon(
                          Icons.water_drop_rounded,
                          color: AppTheme.oceanPrimary,
                        ),
                      );
                    },
                  ),
                ),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      product.assignmentName,
                      style: const TextStyle(
                        fontWeight: FontWeight.w800,
                        fontSize: 15,
                        color: AppTheme.ink,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      product.serialNumber.isNotEmpty
                          ? 'SN: ${product.serialNumber}'
                          : 'Installed ${product.assignedDate}',
                      style: const TextStyle(color: AppTheme.muted, fontSize: 12.5),
                    ),
                    if (product.hasWarranty) ...[
                      const SizedBox(height: 5),
                      Text(
                        product.warrantyStatusLabel,
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: product.isWarrantyActive ? AppTheme.success : AppTheme.muted,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const Icon(Icons.chevron_right_rounded, color: AppTheme.muted),
            ],
          ),
        ),
      ),
    );
  }
}
