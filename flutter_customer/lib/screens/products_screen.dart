import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/models.dart';
import '../providers/app_state.dart';
import '../widgets/mark_replaced_dialog.dart';
import '../widgets/spare_history_sheet.dart';

class ProductsScreen extends StatelessWidget {
  const ProductsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final products = state.products;

    return RefreshIndicator(
      color: AppTheme.oceanPrimary,
      onRefresh: () => state.syncAll(silent: false),
      child: products.isEmpty
          ? ListView(
              key: const PageStorageKey('products_empty_scroll'),
              padding: const EdgeInsets.all(24),
              children: const [
                SizedBox(height: 80),
                Icon(Icons.inventory_2_outlined, size: 54, color: AppTheme.muted),
                SizedBox(height: 12),
                Text(
                  'No Assigned Products',
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: AppTheme.ink),
                ),
                SizedBox(height: 6),
                Text(
                  'Your installed Pure H2O purifiers, filter timelines, and warranty cards will appear here.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: AppTheme.muted),
                ),
              ],
            )
          : ListView.separated(
              key: const PageStorageKey('products_scroll'),
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 24),
              itemCount: products.length,
              separatorBuilder: (_, __) => const SizedBox(height: 12),
              itemBuilder: (context, index) {
                final p = products[index];
                return Card(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(20),
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => ProductDetailScreen(product: p)),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              ClipRRect(
                                borderRadius: BorderRadius.circular(14),
                                child: Container(
                                  width: 72,
                                  height: 72,
                                  color: AppTheme.oceanSoft,
                                  child: FutureBuilder<String>(
                                    future: state.api.resolveUrl(p.imageUrl),
                                    builder: (_, snap) {
                                      final url = snap.data ?? '';
                                      if (url.isEmpty) {
                                        return const Icon(Icons.water_drop_rounded, color: AppTheme.oceanPrimary, size: 32);
                                      }
                                      return CachedNetworkImage(
                                        imageUrl: url,
                                        fit: BoxFit.cover,
                                        errorWidget: (_, __, ___) => const Icon(Icons.water_drop_rounded, color: AppTheme.oceanPrimary),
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
                                      p.assignmentName,
                                      style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppTheme.ink),
                                    ),
                                    const SizedBox(height: 4),
                                    if (p.serialNumber.isNotEmpty)
                                      Text('Serial: ${p.serialNumber}', style: const TextStyle(fontSize: 12.5, color: AppTheme.muted)),
                                    if (p.installationAddress.isNotEmpty)
                                      Text(
                                        p.installationAddress,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                                      ),
                                  ],
                                ),
                              ),
                              const Icon(Icons.arrow_forward_ios_rounded, size: 16, color: AppTheme.muted),
                            ],
                          ),
                          if (p.hasWarranty) ...[
                            const Divider(height: 22),
                            Row(
                              children: [
                                Icon(
                                  Icons.verified_user_outlined,
                                  size: 16,
                                  color: p.isWarrantyActive ? AppTheme.success : AppTheme.muted,
                                ),
                                const SizedBox(width: 6),
                                Expanded(
                                  child: Text(
                                    p.warrantyStatusLabel,
                                    style: TextStyle(
                                      fontSize: 12.5,
                                      fontWeight: FontWeight.w700,
                                      color: p.isWarrantyActive ? AppTheme.success : AppTheme.muted,
                                    ),
                                  ),
                                ),
                                if (p.warrantyEndDate.isNotEmpty)
                                  Text(
                                    'Ends ${p.warrantyEndDate}',
                                    style: const TextStyle(fontSize: 12, color: AppTheme.muted),
                                  ),
                              ],
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
    );
  }
}

class ProductDetailScreen extends StatefulWidget {
  final AssignedProduct product;

  const ProductDetailScreen({super.key, required this.product});

  @override
  State<ProductDetailScreen> createState() => _ProductDetailScreenState();
}

class _ProductDetailScreenState extends State<ProductDetailScreen> {
  bool _loadingSpares = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _loadingSpares = true);
    await context.read<AppState>().loadProductSpares(widget.product.id);
    if (mounted) setState(() => _loadingSpares = false);
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final product = state.products.firstWhere(
      (p) => p.id == widget.product.id,
      orElse: () => widget.product,
    );
    final spares = state.sparesForProduct(product.id);

    return Scaffold(
      appBar: AppBar(title: Text(product.assignmentName)),
      body: RefreshIndicator(
        color: AppTheme.oceanPrimary,
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 28),
          children: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      product.displayName,
                      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: AppTheme.ink),
                    ),
                    const SizedBox(height: 6),
                    if (product.description.isNotEmpty)
                      Text(product.description, style: const TextStyle(color: AppTheme.muted, fontSize: 13.5)),
                    const Divider(height: 24),
                    _InfoRow(label: 'Assigned Date', value: product.assignedDate),
                    if (product.serialNumber.isNotEmpty)
                      _InfoRow(label: 'Serial Number', value: product.serialNumber),
                    if (product.installationLabel.isNotEmpty)
                      _InfoRow(label: 'Location Label', value: product.installationLabel),
                    if (product.installationAddress.isNotEmpty)
                      _InfoRow(label: 'Address', value: product.installationAddress),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),

            // Warranty Section
            if (product.hasWarranty) ...[
              const Text(
                'Warranty Coverage',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppTheme.ink),
              ),
              const SizedBox(height: 8),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Icon(
                            Icons.verified_user_rounded,
                            color: product.isWarrantyActive ? AppTheme.success : AppTheme.muted,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              product.warrantyStatusLabel,
                              style: TextStyle(
                                fontWeight: FontWeight.w800,
                                color: product.isWarrantyActive ? AppTheme.success : AppTheme.muted,
                              ),
                            ),
                          ),
                        ],
                      ),
                      if (product.warrantyPeriodLabel.isNotEmpty) ...[
                        const SizedBox(height: 8),
                        _InfoRow(label: 'Period', value: product.warrantyPeriodLabel),
                      ],
                      if (product.warrantyEndDate.isNotEmpty)
                        _InfoRow(label: 'Valid Until', value: product.warrantyEndDate),
                      if (product.warrantyItems.isNotEmpty) ...[
                        const Divider(height: 20),
                        ...product.warrantyItems.map(
                          (item) => Padding(
                            padding: const EdgeInsets.only(bottom: 6),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Expanded(
                                  child: Text(item.name, style: const TextStyle(fontWeight: FontWeight.w600)),
                                ),
                                Text(
                                  item.statusLabel,
                                  style: TextStyle(
                                    fontSize: 12,
                                    fontWeight: FontWeight.w700,
                                    color: item.isActive ? AppTheme.success : AppTheme.muted,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 16),
            ],

            // Spare Replacement Timeline
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Text(
                  'Filter & Spare Timeline',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppTheme.ink),
                ),
                if (_loadingSpares)
                  const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            if (spares.isEmpty)
              const Card(
                child: Padding(
                  padding: EdgeInsets.all(18),
                  child: Text(
                    'No spare schedule recorded yet.',
                    style: TextStyle(color: AppTheme.muted),
                  ),
                ),
              )
            else
              ...spares.map((s) {
                final isOverdue = s.status == 'overdue';
                final isSoon = s.status == 'due_today' || s.status == 'due_soon';
                final color = isOverdue
                    ? AppTheme.danger
                    : isSoon
                        ? AppTheme.warning
                        : AppTheme.success;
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
                              backgroundColor: color.withValues(alpha: 0.12),
                              child: Icon(Icons.filter_alt_outlined, color: color),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(s.spareName, style: const TextStyle(fontWeight: FontWeight.w800, color: AppTheme.ink)),
                                  const SizedBox(height: 2),
                                  Text(
                                    '${s.duration.isNotEmpty ? "${s.duration} · " : ""}Due ${s.dueDate}',
                                    style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                                  ),
                                ],
                              ),
                            ),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                              decoration: BoxDecoration(
                                color: color.withValues(alpha: 0.12),
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Text(
                                isOverdue
                                    ? 'Overdue'
                                    : isSoon
                                        ? '${s.daysLeft}d left'
                                        : 'Healthy',
                                style: TextStyle(fontWeight: FontWeight.w800, fontSize: 11.5, color: color),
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
                                clientProductId: product.id,
                                spareId: s.spareId,
                                spareName: s.spareName,
                                productName: product.assignmentName,
                                initialHistory: s.history,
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
                              label: Text(
                                s.history.isNotEmpty
                                    ? 'History (${s.history.length})'
                                    : 'History Log',
                                style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5),
                              ),
                            ),
                            FilledButton.tonalIcon(
                              onPressed: () => showMarkReplacedDialog(
                                context,
                                clientProductId: product.id,
                                spareId: s.spareId,
                                spareName: s.spareName,
                                productName: product.assignmentName,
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
              }),
          ],
        ),
      ),
    );
  }
}

class _InfoRow extends StatelessWidget {
  final String label;
  final String value;

  const _InfoRow({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 115,
            child: Text(label, style: const TextStyle(color: AppTheme.muted, fontSize: 13)),
          ),
          Expanded(
            child: Text(
              value,
              style: const TextStyle(color: AppTheme.ink, fontWeight: FontWeight.w600, fontSize: 13.5),
            ),
          ),
        ],
      ),
    );
  }
}
