import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/models.dart';
import '../providers/app_state.dart';

Future<void> showSpareHistorySheet(
  BuildContext context, {
  required int clientProductId,
  required int spareId,
  required String spareName,
  required String productName,
  List<SpareHistoryItem> initialHistory = const [],
}) async {
  await showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    backgroundColor: Colors.white,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
    ),
    builder: (ctx) => _SpareHistorySheetContent(
      clientProductId: clientProductId,
      spareId: spareId,
      spareName: spareName,
      productName: productName,
      initialHistory: initialHistory,
    ),
  );
}

class _SpareHistorySheetContent extends StatefulWidget {
  final int clientProductId;
  final int spareId;
  final String spareName;
  final String productName;
  final List<SpareHistoryItem> initialHistory;

  const _SpareHistorySheetContent({
    required this.clientProductId,
    required this.spareId,
    required this.spareName,
    required this.productName,
    required this.initialHistory,
  });

  @override
  State<_SpareHistorySheetContent> createState() => _SpareHistorySheetContentState();
}

class _SpareHistorySheetContentState extends State<_SpareHistorySheetContent> {
  late List<SpareHistoryItem> _items;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    final state = context.read<AppState>();
    _items = widget.initialHistory.isNotEmpty
        ? widget.initialHistory
        : state.cachedSpareHistory(widget.clientProductId, widget.spareId);
    _refresh();
  }

  Future<void> _refresh() async {
    final state = context.read<AppState>();
    if (!state.isOnline) return;
    if (mounted) setState(() => _loading = true);
    final fresh = await state.loadSpareHistory(
      widget.clientProductId,
      widget.spareId,
      fallback: _items,
    );
    if (!mounted) return;
    setState(() {
      _items = fresh;
      _loading = false;
    });
  }

  String _formatDateTime(String raw) {
    final parsed = DateTime.tryParse(raw);
    if (parsed == null) return raw;
    return DateFormat('MMM d, yyyy · hh:mm a').format(parsed.toLocal());
  }

  @override
  Widget build(BuildContext context) {
    return DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.65,
      minChildSize: 0.4,
      maxChildSize: 0.9,
      builder: (_, controller) => Column(
        children: [
          const SizedBox(height: 10),
          Container(
            width: 40,
            height: 4,
            decoration: BoxDecoration(
              color: const Color(0xFFD6E2EC),
              borderRadius: BorderRadius.circular(999),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 14, 10, 8),
            child: Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(9),
                  decoration: BoxDecoration(
                    color: AppTheme.oceanSoft,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: const Icon(Icons.history_rounded, color: AppTheme.oceanPrimary, size: 20),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${widget.spareName} · History Log',
                        style: const TextStyle(
                          fontWeight: FontWeight.w800,
                          fontSize: 16.5,
                          color: AppTheme.ink,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        widget.productName,
                        style: const TextStyle(color: AppTheme.muted, fontSize: 12.5),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close_rounded, color: AppTheme.muted),
                ),
              ],
            ),
          ),
          if (_loading)
            const LinearProgressIndicator(
              minHeight: 2,
              color: AppTheme.oceanPrimary,
              backgroundColor: AppTheme.oceanSoft,
            )
          else
            const Divider(height: 1, color: Color(0xFFE6EFF5)),
          Expanded(
            child: _items.isEmpty
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            Icons.history_toggle_off_rounded,
                            size: 46,
                            color: AppTheme.muted.withValues(alpha: 0.45),
                          ),
                          const SizedBox(height: 10),
                          const Text(
                            'No spare change history yet',
                            style: TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 15,
                              color: AppTheme.ink,
                            ),
                          ),
                          const SizedBox(height: 4),
                          const Text(
                            'Replacements and schedule updates for this spare will appear here.',
                            textAlign: TextAlign.center,
                            style: TextStyle(color: AppTheme.muted, fontSize: 13),
                          ),
                        ],
                      ),
                    ),
                  )
                : ListView.separated(
                    controller: controller,
                    padding: const EdgeInsets.fromLTRB(16, 14, 16, 24),
                    itemCount: _items.length,
                    separatorBuilder: (_, __) => const SizedBox(height: 10),
                    itemBuilder: (_, index) => _HistoryTimelineCard(
                      item: _items[index],
                      formattedDate: _formatDateTime(_items[index].createdAt),
                    ),
                  ),
          ),
        ],
      ),
    );
  }
}

class _HistoryTimelineCard extends StatelessWidget {
  final SpareHistoryItem item;
  final String formattedDate;

  const _HistoryTimelineCard({
    required this.item,
    required this.formattedDate,
  });

  @override
  Widget build(BuildContext context) {
    final Color accent;
    final IconData icon;
    if (item.action == 'accepted') {
      accent = AppTheme.oceanGreen;
      icon = Icons.check_circle_rounded;
    } else if (item.action == 'denied') {
      accent = AppTheme.danger;
      icon = Icons.cancel_rounded;
    } else if (item.action == 'schedule_updated') {
      accent = AppTheme.oceanPrimary;
      icon = Icons.edit_calendar_rounded;
    } else {
      accent = AppTheme.warning;
      icon = Icons.schedule_rounded;
    }

    final actor = item.actorUsername.isNotEmpty ? item.actorUsername : 'System';
    final hasDueShift = item.previousDueDate.isNotEmpty && item.newDueDate.isNotEmpty;

    return Container(
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.04),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: accent.withValues(alpha: 0.24)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              color: accent.withValues(alpha: 0.14),
              shape: BoxShape.circle,
            ),
            child: Icon(icon, size: 17, color: accent),
          ),
          const SizedBox(width: 11),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        item.actionLabel,
                        style: TextStyle(
                          fontWeight: FontWeight.w800,
                          fontSize: 14,
                          color: accent,
                        ),
                      ),
                    ),
                    if (formattedDate.isNotEmpty)
                      Text(
                        formattedDate,
                        style: const TextStyle(color: AppTheme.muted, fontSize: 11.5),
                      ),
                  ],
                ),
                const SizedBox(height: 5),
                Wrap(
                  spacing: 10,
                  runSpacing: 4,
                  children: [
                    Text(
                      'By: $actor',
                      style: const TextStyle(
                        color: AppTheme.ink,
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    if (hasDueShift)
                      Text(
                        'Due: ${item.previousDueDate} → ${item.newDueDate}',
                        style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                      )
                    else if (item.newDueDate.isNotEmpty)
                      Text(
                        'Next due: ${item.newDueDate}',
                        style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                      ),
                  ],
                ),
                if (item.note.isNotEmpty) ...[
                  const SizedBox(height: 5),
                  Text(
                    item.note,
                    style: const TextStyle(
                      color: AppTheme.ink,
                      fontSize: 12.5,
                      fontStyle: FontStyle.italic,
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}
