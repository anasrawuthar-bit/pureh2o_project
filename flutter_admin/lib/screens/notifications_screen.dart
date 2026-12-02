import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';

class NotificationsScreen extends StatelessWidget {
  const NotificationsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final items = state.notifications;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Notifications'),
        actions: [
          if (items.any((n) => !n.isRead))
            TextButton(
              onPressed: () async {
                try {
                  await state.markAllNotificationsRead();
                  if (context.mounted) {
                    showAppSuccessSnackBar(context, 'All notifications marked read.');
                  }
                } catch (e) {
                  if (context.mounted) showAppErrorSnackBar(context, e);
                }
              },
              child: const Text('Mark All Read'),
            ),
          if (items.isNotEmpty)
            IconButton(
              tooltip: 'Clear all',
              icon: const Icon(Icons.delete_sweep_outlined),
              onPressed: () async {
                final ok = await showDialog<bool>(
                  context: context,
                  builder: (ctx) => AlertDialog(
                    title: const Text('Clear Notifications?'),
                    content: const Text('Remove all notification entries for your admin account?'),
                    actions: [
                      TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                      ElevatedButton(
                        style: ElevatedButton.styleFrom(backgroundColor: AppTheme.danger),
                        onPressed: () => Navigator.pop(ctx, true),
                        child: const Text('Clear All'),
                      ),
                    ],
                  ),
                );
                if (ok != true) return;
                try {
                  await state.clearAllNotifications();
                  if (context.mounted) {
                    showAppSuccessSnackBar(context, 'Notifications cleared.');
                  }
                } catch (e) {
                  if (context.mounted) showAppErrorSnackBar(context, e);
                }
              },
            ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => state.refreshFromApi(),
        child: items.isEmpty
            ? ListView(
                children: const [
                  SizedBox(height: 120),
                  Icon(Icons.notifications_off_outlined, size: 54, color: AppTheme.muted),
                  SizedBox(height: 12),
                  Center(
                    child: Text(
                      'No notifications yet.',
                      style: TextStyle(color: AppTheme.muted, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              )
            : ListView.builder(
                padding: const EdgeInsets.all(14),
                itemCount: items.length,
                itemBuilder: (context, index) {
                  final n = items[index];
                  return Card(
                    margin: const EdgeInsets.only(bottom: 10),
                    color: n.isRead ? Colors.white : AppTheme.oceanSoft.withValues(alpha: 0.45),
                    child: ListTile(
                      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                      leading: CircleAvatar(
                        backgroundColor: n.isRead
                            ? AppTheme.border
                            : AppTheme.oceanPrimary.withValues(alpha: 0.14),
                        child: Icon(
                          n.isRead
                              ? Icons.notifications_none_rounded
                              : Icons.notifications_active_rounded,
                          color: n.isRead ? AppTheme.muted : AppTheme.oceanPrimary,
                        ),
                      ),
                      title: Text(
                        n.title,
                        style: TextStyle(
                          fontWeight: n.isRead ? FontWeight.w600 : FontWeight.w800,
                          fontSize: 14,
                        ),
                      ),
                      subtitle: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          if (n.message.isNotEmpty) ...[
                            const SizedBox(height: 4),
                            Text(n.message, style: const TextStyle(fontSize: 13)),
                          ],
                          if (n.createdAt.isNotEmpty) ...[
                            const SizedBox(height: 4),
                            Text(
                              n.createdAt.split('T').first,
                              style: const TextStyle(fontSize: 11.5, color: AppTheme.muted),
                            ),
                          ],
                        ],
                      ),
                      trailing: !n.isRead
                          ? Container(
                              width: 9,
                              height: 9,
                              decoration: const BoxDecoration(
                                color: AppTheme.oceanPrimary,
                                shape: BoxShape.circle,
                              ),
                            )
                          : null,
                      onTap: n.isRead
                          ? null
                          : () async {
                              try {
                                await state.markNotificationRead(n.id);
                              } catch (e) {
                                if (context.mounted) showAppErrorSnackBar(context, e);
                              }
                            },
                    ),
                  );
                },
              ),
      ),
    );
  }
}
