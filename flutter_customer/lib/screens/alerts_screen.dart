import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../providers/app_state.dart';

class AlertsScreen extends StatelessWidget {
  const AlertsScreen({super.key});

  String _formatDate(String raw) {
    final dt = DateTime.tryParse(raw)?.toLocal();
    if (dt == null) return raw;
    return DateFormat('MMM d, h:mm a').format(dt);
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final items = state.notifications;

    return RefreshIndicator(
      color: AppTheme.oceanPrimary,
      onRefresh: () => state.syncAll(silent: false),
      child: Column(
        children: [
          if (items.isNotEmpty)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    '${state.unreadNotificationCount} unread',
                    style: const TextStyle(color: AppTheme.muted, fontWeight: FontWeight.w600, fontSize: 13),
                  ),
                  Row(
                    children: [
                      TextButton(
                        onPressed: state.unreadNotificationCount > 0
                            ? () => state.markAllNotificationsRead()
                            : null,
                        child: const Text('Mark all read'),
                      ),
                      TextButton(
                        onPressed: () => state.clearAllNotifications(),
                        style: TextButton.styleFrom(foregroundColor: AppTheme.danger),
                        child: const Text('Clear'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          Expanded(
            child: items.isEmpty
                ? ListView(
                    key: const PageStorageKey('alerts_empty_scroll'),
                    padding: const EdgeInsets.all(24),
                    children: const [
                      SizedBox(height: 80),
                      Icon(Icons.notifications_none_rounded, size: 54, color: AppTheme.muted),
                      SizedBox(height: 12),
                      Text(
                        'No Notifications Yet',
                        textAlign: TextAlign.center,
                        style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: AppTheme.ink),
                      ),
                      SizedBox(height: 6),
                      Text(
                        'Maintenance reminders, warranty updates, and service alerts will appear here.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: AppTheme.muted),
                      ),
                    ],
                  )
                : ListView.separated(
                    key: const PageStorageKey('alerts_scroll'),
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
                    itemCount: items.length,
                    separatorBuilder: (_, __) => const SizedBox(height: 10),
                    itemBuilder: (context, index) {
                      final n = items[index];
                      return Card(
                        color: n.isRead ? Colors.white : AppTheme.oceanSoft.withValues(alpha: 0.55),
                        child: ListTile(
                          contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                          onTap: () {
                            if (!n.isRead) state.markNotificationRead(n.id);
                            if (n.redirectUrl.contains('product')) {
                              state.setTab(1);
                            }
                          },
                          leading: CircleAvatar(
                            backgroundColor: n.isRead
                                ? AppTheme.border.withValues(alpha: 0.5)
                                : AppTheme.oceanPrimary.withValues(alpha: 0.14),
                            child: Icon(
                              n.isRead ? Icons.notifications_outlined : Icons.notifications_active_rounded,
                              color: n.isRead ? AppTheme.muted : AppTheme.oceanPrimary,
                            ),
                          ),
                          title: Text(
                            n.title,
                            style: TextStyle(
                              fontWeight: n.isRead ? FontWeight.w600 : FontWeight.w800,
                              color: AppTheme.ink,
                              fontSize: 14.5,
                            ),
                          ),
                          subtitle: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (n.message.isNotEmpty) ...[
                                const SizedBox(height: 3),
                                Text(
                                  n.message,
                                  style: const TextStyle(color: AppTheme.ink, fontSize: 13),
                                ),
                              ],
                              if (n.createdAt.isNotEmpty) ...[
                                const SizedBox(height: 5),
                                Text(
                                  _formatDate(n.createdAt),
                                  style: const TextStyle(color: AppTheme.muted, fontSize: 11.5),
                                ),
                              ],
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),
        ],
      ),
    );
  }
}
