import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';

class AppReleasesScreen extends StatefulWidget {
  const AppReleasesScreen({super.key});

  @override
  State<AppReleasesScreen> createState() => _AppReleasesScreenState();
}

class _AppReleasesScreenState extends State<AppReleasesScreen> {
  static const _pickerChannel = MethodChannel('pureh2o/file_picker');
  List<AppReleaseItem> _releases = const [];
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
      final list = await context.read<AdminState>().api.fetchAppReleases();
      if (mounted) setState(() => _releases = list);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _openUploadDialog() async {
    String appType = 'customer';
    final verNameCtrl = TextEditingController();
    final verCodeCtrl = TextEditingController();
    final minVerCtrl = TextEditingController(text: '1');
    final notesCtrl = TextEditingController();
    bool isActive = true;
    bool isMandatory = false;
    String? apkPath;
    bool uploading = false;

    final state = context.read<AdminState>();

    await showModalBottomSheet(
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
                const Text('Upload Hosted App Release', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: appType,
                  decoration: const InputDecoration(labelText: 'Target App'),
                  items: const [
                    DropdownMenuItem(value: 'customer', child: Text('Customer Mobile App')),
                    DropdownMenuItem(value: 'admin', child: Text('Admin Mobile App')),
                  ],
                  onChanged: (v) => setModalState(() => appType = v ?? 'customer'),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: verNameCtrl,
                        decoration: const InputDecoration(labelText: 'Version Name (e.g. 2.1.0)'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: verCodeCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Version Code'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: minVerCtrl,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Minimum Supported Version Code'),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: notesCtrl,
                  maxLines: 2,
                  decoration: const InputDecoration(labelText: 'Release Notes'),
                ),
                const SizedBox(height: 10),
                OutlinedButton.icon(
                  onPressed: () async {
                    try {
                      final path = await _pickerChannel.invokeMethod<String>('pickApkFile');
                      if (path != null && path.isNotEmpty) {
                        setModalState(() => apkPath = path);
                      }
                    } catch (e) {
                      if (ctx.mounted) showAppErrorSnackBar(ctx, e);
                    }
                  },
                  icon: const Icon(Icons.attach_file_rounded),
                  label: Text(
                    apkPath == null ? 'Select APK File' : apkPath!.split(RegExp(r'[/\\]')).last,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: isActive,
                  title: const Text('Set Active Release'),
                  onChanged: (v) => setModalState(() => isActive = v),
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: isMandatory,
                  title: const Text('Mandatory Release Flag'),
                  onChanged: (v) => setModalState(() => isMandatory = v),
                ),
                const SizedBox(height: 10),
                ElevatedButton(
                  onPressed: uploading
                      ? null
                      : () async {
                          final verName = verNameCtrl.text.trim();
                          final verCode = int.tryParse(verCodeCtrl.text.trim()) ?? 0;
                          if (verName.isEmpty || verCode <= 0 || apkPath == null) {
                            showAppErrorSnackBar(
                              ctx,
                              'Version name, positive version code, and APK file are required.',
                            );
                            return;
                          }
                          setModalState(() => uploading = true);
                          try {
                            await state.api.uploadAppRelease(
                              appType: appType,
                              versionName: verName,
                              versionCode: verCode,
                              minSupportedVersionCode: int.tryParse(minVerCtrl.text.trim()) ?? 1,
                              releaseNotes: notesCtrl.text.trim(),
                              isActive: isActive,
                              isMandatoryUpdate: isMandatory,
                              apkPath: apkPath!,
                            );
                            if (ctx.mounted) {
                              Navigator.pop(ctx);
                              showAppSuccessSnackBar(context, 'Release uploaded.');
                              _load();
                            }
                          } catch (e) {
                            setModalState(() => uploading = false);
                            if (ctx.mounted) showAppErrorSnackBar(ctx, e);
                          }
                        },
                  child: uploading
                      ? const SizedBox(
                          height: 18,
                          width: 18,
                          child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                        )
                      : const Text('Upload Release'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = context.read<AdminState>();

    return Scaffold(
      appBar: AppBar(
        title: const Text('Hosted App Releases'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _openUploadDialog,
        icon: const Icon(Icons.upload_file_rounded),
        label: const Text('Upload APK'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Padding(
                  padding: const EdgeInsets.all(16),
                  child: AppErrorNotice(error: _error!),
                )
              : RefreshIndicator(
                  onRefresh: _load,
                  child: _releases.isEmpty
                      ? ListView(
                          children: const [
                            SizedBox(height: 120),
                            Icon(Icons.android_rounded, size: 54, color: AppTheme.muted),
                            SizedBox(height: 10),
                            Center(child: Text('No hosted releases yet.', style: TextStyle(color: AppTheme.muted))),
                          ],
                        )
                      : ListView.builder(
                          padding: const EdgeInsets.fromLTRB(14, 14, 14, 96),
                          itemCount: _releases.length,
                          itemBuilder: (_, idx) {
                            final r = _releases[idx];
                            return Card(
                              margin: const EdgeInsets.only(bottom: 10),
                              child: ListTile(
                                contentPadding: const EdgeInsets.all(12),
                                leading: CircleAvatar(
                                  backgroundColor: r.isActive ? AppTheme.oceanSoft : AppTheme.border,
                                  child: Icon(
                                    Icons.android_rounded,
                                    color: r.isActive ? AppTheme.oceanPrimary : AppTheme.muted,
                                  ),
                                ),
                                title: Text(
                                  '${r.appType.toUpperCase()} v${r.versionName} (${r.versionCode})',
                                  style: const TextStyle(fontWeight: FontWeight.w800),
                                ),
                                subtitle: Text(
                                  '${r.isActive ? 'Active' : 'Inactive'}'
                                  '${r.sizeLabel.isNotEmpty ? ' · ${r.sizeLabel}' : ''}'
                                  '${r.releaseNotes.isNotEmpty ? '\n${r.releaseNotes}' : ''}',
                                ),
                                trailing: PopupMenuButton<String>(
                                  onSelected: (val) async {
                                    if (val == 'toggle') {
                                      try {
                                        await state.api.toggleAppRelease(r.id);
                                        if (mounted) _load();
                                      } catch (e) {
                                        if (mounted) showAppErrorSnackBar(context, e);
                                      }
                                    } else if (val == 'delete') {
                                      try {
                                        await state.api.deleteAppRelease(r.id);
                                        if (mounted) {
                                          showAppSuccessSnackBar(context, 'Release removed.');
                                          _load();
                                        }
                                      } catch (e) {
                                        if (mounted) showAppErrorSnackBar(context, e);
                                      }
                                    }
                                  },
                                  itemBuilder: (_) => [
                                    PopupMenuItem(
                                      value: 'toggle',
                                      child: Text(r.isActive ? 'Deactivate' : 'Activate'),
                                    ),
                                    const PopupMenuItem(value: 'delete', child: Text('Delete')),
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
