import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';

class WebsiteGalleryScreen extends StatefulWidget {
  const WebsiteGalleryScreen({super.key});

  @override
  State<WebsiteGalleryScreen> createState() => _WebsiteGalleryScreenState();
}

class _WebsiteGalleryScreenState extends State<WebsiteGalleryScreen> {
  List<GalleryPhotoItem> _photos = const [];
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
      final list = await context.read<AdminState>().api.fetchGalleryPhotos();
      if (mounted) setState(() => _photos = list);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _openEditor({GalleryPhotoItem? existing}) async {
    final titleCtrl = TextEditingController(text: existing?.title ?? '');
    String? pickedPath;
    final state = context.read<AdminState>();

    final confirmed = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) => Padding(
          padding: EdgeInsets.fromLTRB(18, 18, 18, MediaQuery.of(ctx).viewInsets.bottom + 18),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                existing == null ? 'Upload Gallery Photo' : 'Edit Gallery Photo',
                style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(14),
                    child: pickedPath != null
                        ? Image.file(File(pickedPath!), width: 76, height: 76, fit: BoxFit.cover)
                        : ProductPhotoThumb(
                            serverUrl: state.serverUrl,
                            rawImageUrl: existing?.imageUrl ?? '',
                            size: 76,
                            radius: 14,
                            fallbackIcon: Icons.photo_library_outlined,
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
                      label: Text(pickedPath == null ? 'Choose Image' : 'Change Image'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              TextField(
                controller: titleCtrl,
                decoration: const InputDecoration(labelText: 'Photo Title / Caption *'),
              ),
              const SizedBox(height: 16),
              ElevatedButton(
                onPressed: () => Navigator.pop(ctx, true),
                child: const Text('Save Photo'),
              ),
            ],
          ),
        ),
      ),
    );
    if (confirmed != true || !mounted) return;
    final title = titleCtrl.text.trim();
    if (title.isEmpty) {
      showAppErrorSnackBar(context, 'Photo title is required.');
      return;
    }
    if (existing == null && pickedPath == null) {
      showAppErrorSnackBar(context, 'Please select an image file to upload.');
      return;
    }
    try {
      if (existing == null) {
        await state.api.createGalleryPhoto(title: title, imagePath: pickedPath!);
      } else {
        await state.api.updateGalleryPhoto(existing.id, title: title, imagePath: pickedPath);
      }
      if (mounted) {
        showAppSuccessSnackBar(context, 'Gallery updated.');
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
        title: const Text('Website Gallery'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add_photo_alternate_outlined),
        label: const Text('Add Photo'),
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
                  child: _photos.isEmpty
                      ? ListView(
                          children: const [
                            SizedBox(height: 120),
                            Icon(Icons.photo_library_outlined, size: 54, color: AppTheme.muted),
                            SizedBox(height: 10),
                            Center(child: Text('No gallery photos uploaded yet.', style: TextStyle(color: AppTheme.muted))),
                          ],
                        )
                      : GridView.builder(
                          padding: const EdgeInsets.fromLTRB(14, 14, 14, 96),
                          gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                            crossAxisCount: 2,
                            crossAxisSpacing: 12,
                            mainAxisSpacing: 12,
                            childAspectRatio: 0.84,
                          ),
                          itemCount: _photos.length,
                          itemBuilder: (_, idx) {
                            final item = _photos[idx];
                            return Card(
                              clipBehavior: Clip.antiAlias,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  Expanded(
                                    child: ProductPhotoThumb(
                                      serverUrl: state.serverUrl,
                                      rawImageUrl: item.imageUrl,
                                      size: 200,
                                      radius: 0,
                                      fallbackIcon: Icons.photo_outlined,
                                    ),
                                  ),
                                  Padding(
                                    padding: const EdgeInsets.fromLTRB(10, 8, 6, 8),
                                    child: Row(
                                      children: [
                                        Expanded(
                                          child: Text(
                                            item.title,
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
                                          ),
                                        ),
                                        PopupMenuButton<String>(
                                          padding: EdgeInsets.zero,
                                          onSelected: (val) async {
                                            if (val == 'edit') {
                                              await _openEditor(existing: item);
                                            } else if (val == 'delete') {
                                              try {
                                                await state.api.deleteGalleryPhoto(item.id);
                                                if (mounted) {
                                                  showAppSuccessSnackBar(context, 'Photo removed.');
                                                  _load();
                                                }
                                              } catch (e) {
                                                if (mounted) showAppErrorSnackBar(context, e);
                                              }
                                            }
                                          },
                                          itemBuilder: (_) => const [
                                            PopupMenuItem(value: 'edit', child: Text('Edit')),
                                            PopupMenuItem(value: 'delete', child: Text('Delete')),
                                          ],
                                        ),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                            );
                          },
                        ),
                ),
    );
  }
}
