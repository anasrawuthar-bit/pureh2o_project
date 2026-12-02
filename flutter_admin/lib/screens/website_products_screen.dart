import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';

class WebsiteProductsScreen extends StatefulWidget {
  const WebsiteProductsScreen({super.key});

  @override
  State<WebsiteProductsScreen> createState() => _WebsiteProductsScreenState();
}

class _WebsiteProductsScreenState extends State<WebsiteProductsScreen> {
  List<WebsiteProductItem> _items = const [];
  bool _loading = true;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final list = await context.read<AdminState>().api.fetchWebsiteProducts();
      if (mounted) setState(() => _items = list);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _openEditor({WebsiteProductItem? existing}) async {
    final titleCtrl = TextEditingController(text: existing?.title ?? '');
    final descCtrl = TextEditingController(text: existing?.description ?? '');
    final posCtrl = TextEditingController(text: '${existing?.position ?? 0}');
    bool published = existing?.isPublished ?? true;
    bool featured = existing?.isHomepageFeatured ?? false;
    String? pickedPath;
    final state = context.read<AdminState>();

    final confirmed = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) => Padding(
          padding: EdgeInsets.fromLTRB(18, 18, 18, MediaQuery.of(ctx).viewInsets.bottom + 18),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  existing == null ? 'Add Website Product' : 'Edit Website Product',
                  style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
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
                              rawImageUrl: existing?.imageUrl ?? '',
                              size: 72,
                              radius: 14,
                            ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: () async {
                          final file = await ImagePicker().pickImage(
                            source: ImageSource.gallery,
                            maxWidth: 1600,
                            imageQuality: 85,
                          );
                          if (file != null) setModalState(() => pickedPath = file.path);
                        },
                        icon: const Icon(Icons.photo_outlined),
                        label: Text(pickedPath == null ? 'Pick Showcase Photo' : 'Change Photo'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: titleCtrl,
                  decoration: const InputDecoration(labelText: 'Product Title *'),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: descCtrl,
                  maxLines: 3,
                  decoration: const InputDecoration(labelText: 'Public Website Description *'),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: posCtrl,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Display Order (0 = first)'),
                ),
                const SizedBox(height: 6),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: published,
                  title: const Text('Published on Website'),
                  onChanged: (v) => setModalState(() => published = v),
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: featured,
                  title: const Text('Feature on Homepage Hero'),
                  onChanged: (v) => setModalState(() => featured = v),
                ),
                const SizedBox(height: 12),
                ElevatedButton(
                  onPressed: () => Navigator.pop(ctx, true),
                  child: const Text('Save Website Product'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    if (confirmed != true || !mounted) return;
    final title = titleCtrl.text.trim();
    if (title.isEmpty) {
      showAppErrorSnackBar(context, 'Product title is required.');
      return;
    }
    try {
      final pos = int.tryParse(posCtrl.text.trim()) ?? 0;
      if (existing == null) {
        await state.api.createWebsiteProduct(
          title: title,
          description: descCtrl.text.trim(),
          position: pos,
          isPublished: published,
          isHomepageFeatured: featured,
          imagePath: pickedPath,
        );
      } else {
        await state.api.updateWebsiteProduct(
          existing.id,
          title: title,
          description: descCtrl.text.trim(),
          position: pos,
          isPublished: published,
          isHomepageFeatured: featured,
          imagePath: pickedPath,
        );
      }
      if (mounted) {
        showAppSuccessSnackBar(context, 'Website product saved.');
        _load();
      }
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();

    return Scaffold(
      appBar: AppBar(
        title: const Text('Website Products'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add_rounded),
        label: const Text('Add Showcase'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    children: [
                      AppErrorNotice(error: _error!),
                      const SizedBox(height: 12),
                      ElevatedButton(onPressed: _load, child: const Text('Retry')),
                    ],
                  ),
                )
              : RefreshIndicator(
                  onRefresh: _load,
                  child: _items.isEmpty
                      ? ListView(
                          children: const [
                            SizedBox(height: 120),
                            Icon(Icons.storefront_outlined, size: 54, color: AppTheme.muted),
                            SizedBox(height: 10),
                            Center(child: Text('No website showcase products yet.', style: TextStyle(color: AppTheme.muted))),
                          ],
                        )
                      : ListView.builder(
                          padding: const EdgeInsets.fromLTRB(14, 14, 14, 96),
                          itemCount: _items.length,
                          itemBuilder: (_, idx) {
                            final item = _items[idx];
                            return Card(
                              margin: const EdgeInsets.only(bottom: 10),
                              child: Padding(
                                padding: const EdgeInsets.all(12),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        ProductPhotoThumb(
                                          serverUrl: state.serverUrl,
                                          rawImageUrl: item.imageUrl,
                                          size: 56,
                                          radius: 12,
                                        ),
                                        const SizedBox(width: 12),
                                        Expanded(
                                          child: Column(
                                            crossAxisAlignment: CrossAxisAlignment.start,
                                            children: [
                                              Text(
                                                item.title,
                                                style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                                              ),
                                              if (item.description.isNotEmpty)
                                                Text(
                                                  item.description,
                                                  maxLines: 2,
                                                  overflow: TextOverflow.ellipsis,
                                                  style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                                                ),
                                            ],
                                          ),
                                        ),
                                        PopupMenuButton<String>(
                                          onSelected: (val) async {
                                            if (val == 'edit') {
                                              await _openEditor(existing: item);
                                            } else if (val == 'feature') {
                                              try {
                                                await state.api.featureWebsiteProduct(item.id);
                                                if (mounted) {
                                                  showAppSuccessSnackBar(context, 'Homepage hero product updated.');
                                                  _load();
                                                }
                                              } catch (e) {
                                                if (mounted) showAppErrorSnackBar(context, e);
                                              }
                                            } else if (val == 'delete') {
                                              try {
                                                await state.api.deleteWebsiteProduct(item.id);
                                                if (mounted) {
                                                  showAppSuccessSnackBar(context, 'Showcase item deleted.');
                                                  _load();
                                                }
                                              } catch (e) {
                                                if (mounted) showAppErrorSnackBar(context, e);
                                              }
                                            }
                                          },
                                          itemBuilder: (_) => const [
                                            PopupMenuItem(value: 'edit', child: Text('Edit')),
                                            PopupMenuItem(value: 'feature', child: Text('Feature on Homepage')),
                                            PopupMenuItem(value: 'delete', child: Text('Delete')),
                                          ],
                                        ),
                                      ],
                                    ),
                                    const SizedBox(height: 8),
                                    Wrap(
                                      spacing: 8,
                                      children: [
                                        _StatusPill(
                                          label: item.isPublished ? 'Published' : 'Hidden',
                                          color: item.isPublished ? AppTheme.success : AppTheme.muted,
                                        ),
                                        if (item.isHomepageFeatured)
                                          const _StatusPill(
                                            label: 'Featured on Homepage',
                                            color: AppTheme.oceanPrimary,
                                          ),
                                        _StatusPill(
                                          label: 'Order #${item.position}',
                                          color: AppTheme.oceanDeep,
                                        ),
                                      ],
                                    ),
                                  ],
                                ),
                              ),
                            );
                          },
                        ),
                ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  final String label;
  final Color color;

  const _StatusPill({required this.label, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: TextStyle(color: color, fontWeight: FontWeight.w700, fontSize: 11.5),
      ),
    );
  }
}
