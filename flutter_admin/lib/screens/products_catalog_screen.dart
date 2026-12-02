import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';

class ProductsCatalogScreen extends StatefulWidget {
  final int initialTab;

  const ProductsCatalogScreen({super.key, this.initialTab = 0});

  @override
  State<ProductsCatalogScreen> createState() => _ProductsCatalogScreenState();
}

class _ProductsCatalogScreenState extends State<ProductsCatalogScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabController;
  final _searchCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _tabController = TabController(
      length: 2,
      vsync: this,
      initialIndex: widget.initialTab.clamp(0, 1),
    );
  }

  @override
  void dispose() {
    _tabController.dispose();
    _searchCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final query = _searchCtrl.text.trim().toLowerCase();
    final filteredProducts = state.products.where((p) {
      if (query.isEmpty) return true;
      return p.name.toLowerCase().contains(query) ||
          p.description.toLowerCase().contains(query) ||
          p.spares.any((s) => s.name.toLowerCase().contains(query));
    }).toList();

    final filteredTemplates = state.spareTemplates.where((t) {
      if (query.isEmpty) return true;
      return t.name.toLowerCase().contains(query) ||
          t.duration.toLowerCase().contains(query);
    }).toList();

    return Scaffold(
      appBar: AppBar(
        title: const Text('Products & Spares'),
        bottom: TabBar(
          controller: _tabController,
          tabs: [
            Tab(text: 'Purifiers (${state.products.length})'),
            Tab(text: 'Spare Templates (${state.spareTemplates.length})'),
          ],
        ),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () {
          if (_tabController.index == 0) {
            _openProductEditor(context, state);
          } else {
            _openTemplateDialog(context, state);
          }
        },
        icon: const Icon(Icons.add_rounded),
        label: AnimatedBuilder(
          animation: _tabController,
          builder: (_, __) => Text(
            _tabController.index == 0 ? 'Add Purifier' : 'Add Spare Template',
          ),
        ),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 10, 14, 6),
            child: TextField(
              controller: _searchCtrl,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                hintText: 'Search machines, spares, or templates...',
                prefixIcon: const Icon(Icons.search_rounded),
                suffixIcon: query.isNotEmpty
                    ? IconButton(
                        icon: const Icon(Icons.clear_rounded),
                        onPressed: () => setState(() => _searchCtrl.clear()),
                      )
                    : null,
              ),
            ),
          ),
          Expanded(
            child: TabBarView(
              controller: _tabController,
              children: [
                RefreshIndicator(
                  onRefresh: () => state.refreshFromApi(),
                  child: filteredProducts.isEmpty
                      ? ListView(
                          children: const [
                            SizedBox(height: 90),
                            Icon(Icons.water_damage_outlined, size: 54, color: AppTheme.muted),
                            SizedBox(height: 10),
                            Center(
                              child: Text(
                                'No purifier machines found.',
                                style: TextStyle(color: AppTheme.muted),
                              ),
                            ),
                          ],
                        )
                      : ListView.builder(
                          padding: const EdgeInsets.fromLTRB(14, 6, 14, 96),
                          itemCount: filteredProducts.length,
                          itemBuilder: (_, idx) {
                            final p = filteredProducts[idx];
                            return Card(
                              margin: const EdgeInsets.only(bottom: 10),
                              child: ListTile(
                                contentPadding: const EdgeInsets.all(12),
                                leading: ProductPhotoThumb(
                                  serverUrl: state.serverUrl,
                                  rawImageUrl: p.displayImage,
                                  size: 54,
                                  radius: 12,
                                ),
                                title: Text(
                                  p.name,
                                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                                ),
                                subtitle: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    if (p.description.isNotEmpty) ...[
                                      const SizedBox(height: 2),
                                      Text(
                                        p.description,
                                        maxLines: 2,
                                        overflow: TextOverflow.ellipsis,
                                        style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                                      ),
                                    ],
                                    const SizedBox(height: 6),
                                    Wrap(
                                      spacing: 6,
                                      runSpacing: 4,
                                      children: [
                                        _MiniChip(label: '${p.spares.length} spares'),
                                        _MiniChip(label: '${p.variants.length} colors'),
                                        _MiniChip(label: '${p.warrantyComponents.length} warranty parts'),
                                      ],
                                    ),
                                  ],
                                ),
                                trailing: const Icon(Icons.chevron_right_rounded),
                                onTap: () => _openProductDetail(context, state, p.id),
                              ),
                            );
                          },
                        ),
                ),
                RefreshIndicator(
                  onRefresh: () => state.refreshFromApi(),
                  child: filteredTemplates.isEmpty
                      ? ListView(
                          children: const [
                            SizedBox(height: 90),
                            Icon(Icons.filter_alt_outlined, size: 54, color: AppTheme.muted),
                            SizedBox(height: 10),
                            Center(
                              child: Text(
                                'No reusable spare templates yet.',
                                style: TextStyle(color: AppTheme.muted),
                              ),
                            ),
                          ],
                        )
                      : ListView.builder(
                          padding: const EdgeInsets.fromLTRB(14, 6, 14, 96),
                          itemCount: filteredTemplates.length,
                          itemBuilder: (_, idx) {
                            final t = filteredTemplates[idx];
                            return Card(
                              margin: const EdgeInsets.only(bottom: 8),
                              child: ListTile(
                                leading: CircleAvatar(
                                  backgroundColor: AppTheme.oceanSoft,
                                  child: const Icon(Icons.build_outlined, color: AppTheme.oceanPrimary, size: 20),
                                ),
                                title: Text(t.name, style: const TextStyle(fontWeight: FontWeight.w800)),
                                subtitle: Text('${t.duration} · Every ${t.durationDays} days'),
                                trailing: PopupMenuButton<String>(
                                  onSelected: (val) async {
                                    if (val == 'edit') {
                                      await _openTemplateDialog(context, state, existing: t);
                                    } else if (val == 'delete') {
                                      try {
                                        await state.deleteSpareTemplate(t.id);
                                        if (context.mounted) {
                                          showAppSuccessSnackBar(context, 'Template deleted.');
                                        }
                                      } catch (e) {
                                        if (context.mounted) showAppErrorSnackBar(context, e);
                                      }
                                    }
                                  },
                                  itemBuilder: (_) => const [
                                    PopupMenuItem(value: 'edit', child: Text('Edit')),
                                    PopupMenuItem(value: 'delete', child: Text('Delete')),
                                  ],
                                ),
                              ),
                            );
                          },
                        ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _openTemplateDialog(
    BuildContext context,
    AdminState state, {
    SpareTemplateItem? existing,
  }) async {
    final nameCtrl = TextEditingController(text: existing?.name ?? '');
    final durCtrl = TextEditingController(text: existing?.duration ?? '6 Months');
    final daysCtrl = TextEditingController(text: '${existing?.durationDays ?? 180}');

    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(existing == null ? 'New Spare Template' : 'Edit Spare Template'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: nameCtrl,
              decoration: const InputDecoration(labelText: 'Spare Name (e.g. Sediment Filter)'),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: durCtrl,
              decoration: const InputDecoration(labelText: 'Duration Label (e.g. 6 Months)'),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: daysCtrl,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Interval Days'),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (saved != true || !context.mounted) return;
    final name = nameCtrl.text.trim();
    final days = int.tryParse(daysCtrl.text.trim()) ?? 90;
    if (name.isEmpty) {
      showAppErrorSnackBar(context, 'Spare template name is required.');
      return;
    }
    try {
      if (existing == null) {
        await state.createSpareTemplate(
          name: name,
          duration: durCtrl.text.trim().isEmpty ? '$days Days' : durCtrl.text.trim(),
          durationDays: days,
        );
      } else {
        await state.updateSpareTemplate(
          existing.id,
          name: name,
          duration: durCtrl.text.trim().isEmpty ? '$days Days' : durCtrl.text.trim(),
          durationDays: days,
        );
      }
      if (context.mounted) showAppSuccessSnackBar(context, 'Spare template saved.');
    } catch (e) {
      if (context.mounted) showAppErrorSnackBar(context, e);
    }
  }

  Future<void> _openProductEditor(
    BuildContext context,
    AdminState state, {
    CatalogProduct? existing,
  }) async {
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => _ProductEditorSheet(existing: existing),
    );
  }

  void _openProductDetail(BuildContext context, AdminState state, int productId) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => _ProductDetailSheet(
        productId: productId,
        onEdit: (prod) {
          Navigator.pop(context);
          _openProductEditor(context, state, existing: prod);
        },
      ),
    );
  }
}

class _ProductDetailSheet extends StatefulWidget {
  final int productId;
  final void Function(CatalogProduct product) onEdit;

  const _ProductDetailSheet({required this.productId, required this.onEdit});

  @override
  State<_ProductDetailSheet> createState() => _ProductDetailSheetState();
}

class _ProductDetailSheetState extends State<_ProductDetailSheet> {
  Future<void> _openVariantDialog(AdminState state, CatalogProduct prod, {ProductVariant? existing}) async {
    final nameCtrl = TextEditingController(text: existing?.name ?? '');
    final colorCtrl = TextEditingController(text: existing?.colorCode ?? '#1D4ED8');
    final skuCtrl = TextEditingController(text: existing?.sku ?? '');
    bool active = existing?.isActive ?? true;
    String? pickedPath;

    final confirmed = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) {
          return Padding(
            padding: EdgeInsets.fromLTRB(18, 18, 18, MediaQuery.of(ctx).viewInsets.bottom + 18),
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    existing == null ? 'Add Color Variant Photo' : 'Edit Color Variant',
                    style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 17),
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(14),
                        child: pickedPath != null
                            ? Image.file(File(pickedPath!), width: 72, height: 72, fit: BoxFit.cover)
                            : ProductPhotoThumb(
                                serverUrl: state.serverUrl,
                                rawImageUrl: existing?.image ?? prod.displayImage,
                                size: 72,
                                radius: 14,
                              ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: OutlinedButton.icon(
                          onPressed: () async {
                            final picker = ImagePicker();
                            final file = await picker.pickImage(
                              source: ImageSource.gallery,
                              maxWidth: 1400,
                              imageQuality: 85,
                            );
                            if (file != null) {
                              setModalState(() => pickedPath = file.path);
                            }
                          },
                          icon: const Icon(Icons.photo_library_outlined),
                          label: Text(pickedPath == null ? 'Pick Photo' : 'Change Photo'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: nameCtrl,
                    decoration: const InputDecoration(labelText: 'Color Name (e.g. Black, Blue, White)'),
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: colorCtrl,
                          decoration: const InputDecoration(labelText: 'Color Hex (e.g. #1E293B)'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: TextField(
                          controller: skuCtrl,
                          decoration: const InputDecoration(labelText: 'SKU (optional)'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  SwitchListTile.adaptive(
                    contentPadding: EdgeInsets.zero,
                    value: active,
                    title: const Text('Available / Active'),
                    onChanged: (v) => setModalState(() => active = v),
                  ),
                  const SizedBox(height: 10),
                  ElevatedButton(
                    onPressed: () => Navigator.pop(ctx, true),
                    child: const Text('Save Color Variant'),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );

    if (confirmed != true || !mounted) return;
    final name = nameCtrl.text.trim();
    if (name.isEmpty) {
      showAppErrorSnackBar(context, 'Variant color name is required.');
      return;
    }
    try {
      if (existing == null) {
        await state.api.addProductVariant(
          prod.id,
          name: name,
          colorCode: colorCtrl.text.trim().isEmpty ? '#FFFFFF' : colorCtrl.text.trim(),
          sku: skuCtrl.text.trim(),
          imagePath: pickedPath,
          isActive: active,
        );
      } else {
        await state.api.updateProductVariant(
          prod.id,
          existing.id,
          name: name,
          colorCode: colorCtrl.text.trim(),
          sku: skuCtrl.text.trim(),
          imagePath: pickedPath,
          isActive: active,
        );
      }
      await state.refreshFromApi(silent: true);
      if (mounted) showAppSuccessSnackBar(context, 'Color variant saved.');
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final prod = state.products.cast<CatalogProduct?>().firstWhere(
          (p) => p?.id == widget.productId,
          orElse: () => null,
        );
    if (prod == null) {
      return const Padding(
        padding: EdgeInsets.all(24),
        child: Text('Product removed.'),
      );
    }

    return Padding(
      padding: const EdgeInsets.all(18),
      child: ListView(
        children: [
          Row(
            children: [
              ProductPhotoThumb(
                serverUrl: state.serverUrl,
                rawImageUrl: prod.displayImage,
                size: 64,
                radius: 14,
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(prod.name, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                    if (prod.description.isNotEmpty)
                      Text(prod.description, style: const TextStyle(fontSize: 12.5, color: AppTheme.muted)),
                  ],
                ),
              ),
              IconButton(
                icon: const Icon(Icons.edit_outlined),
                tooltip: 'Edit product',
                onPressed: () => widget.onEdit(prod),
              ),
              IconButton(
                icon: const Icon(Icons.delete_outline, color: AppTheme.danger),
                tooltip: 'Delete product',
                onPressed: () async {
                  final ok = await showDialog<bool>(
                    context: context,
                    builder: (ctx) => AlertDialog(
                      title: const Text('Delete Purifier Model?'),
                      content: Text('Delete "${prod.name}" from catalog?'),
                      actions: [
                        TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                        ElevatedButton(
                          style: ElevatedButton.styleFrom(backgroundColor: AppTheme.danger),
                          onPressed: () => Navigator.pop(ctx, true),
                          child: const Text('Delete'),
                        ),
                      ],
                    ),
                  );
                  if (ok != true || !context.mounted) return;
                  try {
                    await state.deleteProduct(prod.id);
                    if (context.mounted) {
                      Navigator.pop(context);
                      showAppSuccessSnackBar(context, 'Product deleted.');
                    }
                  } catch (e) {
                    if (context.mounted) showAppErrorSnackBar(context, e);
                  }
                },
              ),
            ],
          ),
          const Divider(height: 24),
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Color Variants & Photos',
                  style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                ),
              ),
              TextButton.icon(
                onPressed: () => _openVariantDialog(state, prod),
                icon: const Icon(Icons.add_photo_alternate_outlined, size: 18),
                label: const Text('Add Color'),
              ),
            ],
          ),
          if (prod.variants.isEmpty)
            const Text('No color photo variants added yet.', style: TextStyle(color: AppTheme.muted, fontSize: 12.5))
          else
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: prod.variants.map((v) {
                return Container(
                  width: 148,
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(color: AppTheme.border),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      ProductPhotoThumb(
                        serverUrl: state.serverUrl,
                        rawImageUrl: v.image,
                        size: 132,
                        radius: 10,
                      ),
                      const SizedBox(height: 6),
                      Row(
                        children: [
                          Container(
                            width: 12,
                            height: 12,
                            decoration: BoxDecoration(
                              color: _parseHex(v.colorCode),
                              shape: BoxShape.circle,
                              border: Border.all(color: AppTheme.border),
                            ),
                          ),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              v.name,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
                            ),
                          ),
                        ],
                      ),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Text(
                            v.isActive ? 'Active' : 'Hidden',
                            style: TextStyle(
                              fontSize: 11,
                              color: v.isActive ? AppTheme.success : AppTheme.muted,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              InkWell(
                                onTap: () => _openVariantDialog(state, prod, existing: v),
                                child: const Icon(Icons.edit_outlined, size: 17, color: AppTheme.oceanPrimary),
                              ),
                              const SizedBox(width: 8),
                              InkWell(
                                onTap: () async {
                                  try {
                                    await state.api.deleteProductVariant(prod.id, v.id);
                                    await state.refreshFromApi(silent: true);
                                  } catch (e) {
                                    if (context.mounted) showAppErrorSnackBar(context, e);
                                  }
                                },
                                child: const Icon(Icons.delete_outline, size: 17, color: AppTheme.danger),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ],
                  ),
                );
              }).toList(),
            ),
          const Divider(height: 24),
          Text(
            'Configured Spare Filters (${prod.spares.length})',
            style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
          ),
          const SizedBox(height: 8),
          if (prod.spares.isEmpty)
            const Text('No spares attached.', style: TextStyle(color: AppTheme.muted, fontSize: 12.5))
          else
            ...prod.spares.map((s) => ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.filter_alt_outlined, size: 18, color: AppTheme.oceanPrimary),
                  title: Text(s.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('${s.duration} · Every ${s.durationDays} days'),
                )),
          const Divider(height: 24),
          Text(
            'Default Covered Warranty Parts (${prod.warrantyComponents.length})',
            style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
          ),
          const SizedBox(height: 8),
          if (prod.warrantyComponents.isEmpty)
            const Text('No default covered warranty parts configured.', style: TextStyle(color: AppTheme.muted, fontSize: 12.5))
          else
            ...prod.warrantyComponents.map((w) => ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.verified_user_outlined, size: 18, color: AppTheme.success),
                  title: Text(w.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('${w.warrantyPeriodValue} ${w.warrantyPeriodUnit} · ${w.includeByDefault ? "Default ON" : "Optional"}'),
                )),
        ],
      ),
    );
  }
}

class _ProductEditorSheet extends StatefulWidget {
  final CatalogProduct? existing;

  const _ProductEditorSheet({this.existing});

  @override
  State<_ProductEditorSheet> createState() => _ProductEditorSheetState();
}

class _ProductEditorSheetState extends State<_ProductEditorSheet> {
  late final TextEditingController _nameCtrl;
  late final TextEditingController _descCtrl;
  final Set<int> _selectedTemplateIds = <int>{};
  final List<Map<String, dynamic>> _customSpares = [];
  final List<Map<String, dynamic>> _warrantyParts = [];
  List<ProductWarrantyComponent> _presets = const [];
  String? _imagePath;
  bool _saving = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    final p = widget.existing;
    _nameCtrl = TextEditingController(text: p?.name ?? '');
    _descCtrl = TextEditingController(text: p?.description ?? '');
    if (p != null) {
      for (final s in p.spares) {
        if (s.templateId != null) {
          _selectedTemplateIds.add(s.templateId!);
        } else {
          _customSpares.add({
            'name': s.name,
            'duration': s.duration,
            'duration_days': s.durationDays,
          });
        }
      }
      for (final w in p.warrantyComponents) {
        _warrantyParts.add(w.toPayload());
      }
    }
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      try {
        final presets = await context.read<AdminState>().api.fetchWarrantyPresets();
        if (mounted) setState(() => _presets = presets);
      } catch (_) {}
    });
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _descCtrl.dispose();
    super.dispose();
  }

  Future<void> _addCustomSpare() async {
    final nCtrl = TextEditingController();
    final durCtrl = TextEditingController(text: '6 Months');
    final daysCtrl = TextEditingController(text: '180');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Add Custom Spare'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nCtrl, decoration: const InputDecoration(labelText: 'Spare Name')),
            const SizedBox(height: 8),
            TextField(controller: durCtrl, decoration: const InputDecoration(labelText: 'Duration Label')),
            const SizedBox(height: 8),
            TextField(controller: daysCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Interval Days')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
        ],
      ),
    );
    if (ok == true && nCtrl.text.trim().isNotEmpty) {
      final days = int.tryParse(daysCtrl.text.trim()) ?? 90;
      setState(() {
        _customSpares.add({
          'name': nCtrl.text.trim(),
          'duration': durCtrl.text.trim().isEmpty ? '$days Days' : durCtrl.text.trim(),
          'duration_days': days,
        });
      });
    }
  }

  Future<void> _addWarrantyPart({String initialName = '', int value = 1, String unit = 'years'}) async {
    final nCtrl = TextEditingController(text: initialName);
    final vCtrl = TextEditingController(text: '$value');
    String pickedUnit = unit;
    bool def = true;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: const Text('Add Covered Warranty Part'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: nCtrl, decoration: const InputDecoration(labelText: 'Part Name (e.g. Pump, UV Lamp)')),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(controller: vCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Period')),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: pickedUnit,
                      items: const [
                        DropdownMenuItem(value: 'years', child: Text('Years')),
                        DropdownMenuItem(value: 'months', child: Text('Months')),
                      ],
                      onChanged: (v) => setD(() => pickedUnit = v ?? 'years'),
                    ),
                  ),
                ],
              ),
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: def,
                title: const Text('Default on Assignment'),
                onChanged: (v) => setD(() => def = v ?? true),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add Part')),
          ],
        ),
      ),
    );
    if (ok == true && nCtrl.text.trim().isNotEmpty) {
      setState(() {
        _warrantyParts.add({
          'name': nCtrl.text.trim(),
          'warranty_period_value': int.tryParse(vCtrl.text.trim()) ?? 1,
          'warranty_period_unit': pickedUnit,
          'include_by_default': def,
        });
      });
    }
  }

  Future<void> _save() async {
    final name = _nameCtrl.text.trim();
    if (name.isEmpty) {
      setState(() => _error = 'Purifier name is required.');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final state = context.read<AdminState>();
      if (widget.existing == null) {
        await state.createProduct(
          name: name,
          description: _descCtrl.text.trim(),
          imagePath: _imagePath,
          spareTemplateIds: _selectedTemplateIds.toList(),
          spares: _customSpares,
          warrantyComponents: _warrantyParts,
        );
      } else {
        await state.updateProduct(
          widget.existing!.id,
          name: name,
          description: _descCtrl.text.trim(),
          imagePath: _imagePath,
          spareTemplateIds: _selectedTemplateIds.toList(),
          spares: _customSpares,
          warrantyComponents: _warrantyParts,
        );
      }
      if (mounted) {
        Navigator.pop(context);
        showAppSuccessSnackBar(context, 'Purifier saved.');
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();

    return Padding(
      padding: EdgeInsets.fromLTRB(18, 18, 18, MediaQuery.of(context).viewInsets.bottom + 18),
      child: ListView(
        children: [
          Text(
            widget.existing == null ? 'Add Purifier Machine' : 'Edit Purifier Machine',
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          if (_error != null) ...[
            AppErrorNotice(error: _error!),
            const SizedBox(height: 10),
          ],
          Row(
            children: [
              ClipRRect(
                borderRadius: BorderRadius.circular(14),
                child: _imagePath != null
                    ? Image.file(File(_imagePath!), width: 68, height: 68, fit: BoxFit.cover)
                    : ProductPhotoThumb(
                        serverUrl: state.serverUrl,
                        rawImageUrl: widget.existing?.displayImage ?? '',
                        size: 68,
                        radius: 14,
                      ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () async {
                    final file = await ImagePicker().pickImage(
                      source: ImageSource.gallery,
                      maxWidth: 1400,
                      imageQuality: 85,
                    );
                    if (file != null) setState(() => _imagePath = file.path);
                  },
                  icon: const Icon(Icons.photo_camera_back_outlined),
                  label: Text(_imagePath == null ? 'Select Machine Photo' : 'Change Photo'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _nameCtrl,
            decoration: const InputDecoration(labelText: 'Purifier Name *'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _descCtrl,
            maxLines: 2,
            decoration: const InputDecoration(labelText: 'Description / Capacity'),
          ),
          const Divider(height: 24),
          const Text('Select Reusable Spare Filters', style: TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          if (state.spareTemplates.isEmpty)
            const Text('No spare templates yet.', style: TextStyle(color: AppTheme.muted, fontSize: 12.5))
          else
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: state.spareTemplates.map((t) {
                final selected = _selectedTemplateIds.contains(t.id);
                return FilterChip(
                  label: Text('${t.name} (${t.duration})'),
                  selected: selected,
                  onSelected: (v) {
                    setState(() {
                      if (v) {
                        _selectedTemplateIds.add(t.id);
                      } else {
                        _selectedTemplateIds.remove(t.id);
                      }
                    });
                  },
                );
              }).toList(),
            ),
          const SizedBox(height: 10),
          Row(
            children: [
              const Expanded(child: Text('Custom Spares', style: TextStyle(fontWeight: FontWeight.w800))),
              TextButton.icon(
                onPressed: _addCustomSpare,
                icon: const Icon(Icons.add, size: 18),
                label: const Text('Add Spare'),
              ),
            ],
          ),
          ..._customSpares.asMap().entries.map((entry) {
            final idx = entry.key;
            final item = entry.value;
            return ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('${item['name']} (${item['duration']})'),
              trailing: IconButton(
                icon: const Icon(Icons.close, size: 18, color: AppTheme.danger),
                onPressed: () => setState(() => _customSpares.removeAt(idx)),
              ),
            );
          }),
          const Divider(height: 24),
          Row(
            children: [
              const Expanded(
                child: Text('Default Covered Warranty Parts', style: TextStyle(fontWeight: FontWeight.w800)),
              ),
              TextButton.icon(
                onPressed: () => _addWarrantyPart(),
                icon: const Icon(Icons.add, size: 18),
                label: const Text('Add Part'),
              ),
            ],
          ),
          if (_presets.isNotEmpty) ...[
            const Text(
              'Tap previously added parts to reuse:',
              style: TextStyle(fontSize: 11.5, color: AppTheme.muted),
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: _presets.map((p) {
                final already = _warrantyParts.any(
                  (w) => (w['name'] ?? '').toString().toLowerCase() == p.name.toLowerCase(),
                );
                return ActionChip(
                  avatar: Icon(
                    already ? Icons.check_rounded : Icons.add_circle_outline,
                    size: 16,
                    color: already ? AppTheme.success : AppTheme.oceanPrimary,
                  ),
                  label: Text('${p.name} (${p.warrantyPeriodValue} ${p.warrantyPeriodUnit})', style: const TextStyle(fontSize: 12)),
                  onPressed: already
                      ? null
                      : () => setState(() => _warrantyParts.add(p.toPayload())),
                );
              }).toList(),
            ),
          ],
          const SizedBox(height: 6),
          ..._warrantyParts.asMap().entries.map((entry) {
            final idx = entry.key;
            final w = entry.value;
            return ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.verified_user_outlined, size: 18, color: AppTheme.success),
              title: Text('${w['name']} · ${w['warranty_period_value']} ${w['warranty_period_unit']}'),
              trailing: IconButton(
                icon: const Icon(Icons.close, size: 18, color: AppTheme.danger),
                onPressed: () => setState(() => _warrantyParts.removeAt(idx)),
              ),
            );
          }),
          const SizedBox(height: 18),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(
                    height: 18,
                    width: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                  )
                : const Text('Save Purifier Machine'),
          ),
        ],
      ),
    );
  }
}

class _MiniChip extends StatelessWidget {
  final String label;

  const _MiniChip({required this.label});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: AppTheme.oceanSoft,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: AppTheme.oceanDeep),
      ),
    );
  }
}

Color _parseHex(String hex) {
  final cleaned = hex.replaceAll('#', '').trim();
  if (cleaned.length == 6) {
    final val = int.tryParse('FF$cleaned', radix: 16);
    if (val != null) return Color(val);
  }
  return Colors.white;
}
