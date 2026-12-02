import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';

class ClientsScreen extends StatefulWidget {
  const ClientsScreen({super.key});

  @override
  State<ClientsScreen> createState() => _ClientsScreenState();
}

class _ClientsScreenState extends State<ClientsScreen> {
  final _searchCtrl = TextEditingController();
  String _filter = 'all'; // pending, assigned, blocked, all

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  List<AdminClientItem> _filtered(List<AdminClientItem> all) {
    final q = _searchCtrl.text.trim().toLowerCase();
    return all.where((c) {
      if (_filter == 'pending' && c.isApproved) return false;
      if (_filter == 'assigned' && (!c.isApproved || c.assignedProducts.isEmpty)) return false;
      if (_filter == 'blocked' && !c.isBlocked) return false;
      if (q.isEmpty) return true;
      return c.username.toLowerCase().contains(q) ||
          c.phone.toLowerCase().contains(q) ||
          c.email.toLowerCase().contains(q) ||
          c.address.toLowerCase().contains(q) ||
          c.location.toLowerCase().contains(q);
    }).toList();
  }

  Future<void> _openCreateClientDialog(AdminState state) async {
    final userCtrl = TextEditingController();
    final emailCtrl = TextEditingController();
    final phoneCtrl = TextEditingController();
    final addressCtrl = TextEditingController();
    final locCtrl = TextEditingController();
    final passCtrl = TextEditingController();
    bool approved = true;

    final ok = await showModalBottomSheet<bool>(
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
                const Text('Add New Client', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                const SizedBox(height: 12),
                TextField(controller: userCtrl, decoration: const InputDecoration(labelText: 'Client Name / Username *')),
                const SizedBox(height: 10),
                TextField(controller: phoneCtrl, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone Number *')),
                const SizedBox(height: 10),
                TextField(controller: emailCtrl, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email')),
                const SizedBox(height: 10),
                TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Location / Town')),
                const SizedBox(height: 10),
                TextField(controller: addressCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Full Address')),
                const SizedBox(height: 10),
                TextField(controller: passCtrl, obscureText: true, decoration: const InputDecoration(labelText: 'Initial Password *')),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: approved,
                  title: const Text('Pre-approve account'),
                  onChanged: (v) => setModalState(() => approved = v),
                ),
                const SizedBox(height: 10),
                ElevatedButton(
                  onPressed: () => Navigator.pop(ctx, true),
                  child: const Text('Create Client'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    if (ok != true || !mounted) return;
    if (userCtrl.text.trim().isEmpty || phoneCtrl.text.trim().isEmpty || passCtrl.text.isEmpty) {
      showAppErrorSnackBar(context, 'Name, phone, and password are required.');
      return;
    }
    try {
      await state.createClient(
        username: userCtrl.text.trim(),
        email: emailCtrl.text.trim(),
        phone: phoneCtrl.text.trim(),
        address: addressCtrl.text.trim(),
        location: locCtrl.text.trim(),
        password: passCtrl.text,
        isApproved: approved,
      );
      if (mounted) showAppSuccessSnackBar(context, 'Client added.');
    } catch (e) {
      if (mounted) showAppErrorSnackBar(context, e);
    }
  }

  Future<void> _openAssignSheet(AdminState state, AdminClientItem client) async {
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => AssignPurifierSheet(client: client),
    );
  }

  void _openClientDetails(AdminClientItem client) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => _ClientDetailsSheet(
        clientId: client.id,
        onAssignPressed: (latestClient) {
          Navigator.pop(context);
          _openAssignSheet(context.read<AdminState>(), latestClient);
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final items = _filtered(state.clients);
    final pendingCount = state.clients.where((c) => !c.isApproved).length;
    final assignedCount = state.clients.where((c) => c.isApproved && c.assignedProducts.isNotEmpty).length;
    final blockedCount = state.clients.where((c) => c.isBlocked).length;

    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: state.isOnline ? () => _openCreateClientDialog(state) : null,
        icon: const Icon(Icons.person_add_alt_1_rounded),
        label: const Text('Add Client'),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 10, 14, 4),
            child: TextField(
              controller: _searchCtrl,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                hintText: 'Search by name, phone, location...',
                prefixIcon: const Icon(Icons.search_rounded),
                suffixIcon: _searchCtrl.text.isNotEmpty
                    ? IconButton(
                        icon: const Icon(Icons.clear_rounded),
                        onPressed: () => setState(() => _searchCtrl.clear()),
                      )
                    : null,
              ),
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
            child: Row(
              children: [
                _FilterChipBtn(
                  label: 'All (${state.clients.length})',
                  selected: _filter == 'all',
                  onSelected: () => setState(() => _filter = 'all'),
                ),
                const SizedBox(width: 8),
                _FilterChipBtn(
                  label: 'Pending ($pendingCount)',
                  selected: _filter == 'pending',
                  onSelected: () => setState(() => _filter = 'pending'),
                ),
                const SizedBox(width: 8),
                _FilterChipBtn(
                  label: 'Assigned ($assignedCount)',
                  selected: _filter == 'assigned',
                  onSelected: () => setState(() => _filter = 'assigned'),
                ),
                const SizedBox(width: 8),
                _FilterChipBtn(
                  label: 'Blocked ($blockedCount)',
                  selected: _filter == 'blocked',
                  onSelected: () => setState(() => _filter = 'blocked'),
                ),
              ],
            ),
          ),
          Expanded(
            child: RefreshIndicator(
              onRefresh: () => state.refreshFromApi(),
              child: items.isEmpty
                  ? ListView(
                      children: const [
                        SizedBox(height: 100),
                        Icon(Icons.people_outline_rounded, size: 54, color: AppTheme.muted),
                        SizedBox(height: 10),
                        Center(child: Text('No clients match this filter.', style: TextStyle(color: AppTheme.muted))),
                      ],
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(14, 4, 14, 96),
                      itemCount: items.length,
                      itemBuilder: (_, idx) {
                        final c = items[idx];
                        final firstProduct = c.assignedProducts.isNotEmpty ? c.assignedProducts.first : null;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          child: InkWell(
                            borderRadius: BorderRadius.circular(18),
                            onTap: () => _openClientDetails(c),
                            child: Padding(
                              padding: const EdgeInsets.all(14),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      if (firstProduct != null)
                                        ProductPhotoThumb(
                                          serverUrl: state.serverUrl,
                                          rawImageUrl: firstProduct.productImage,
                                          size: 48,
                                          radius: 12,
                                        )
                                      else
                                        CircleAvatar(
                                          radius: 24,
                                          backgroundColor: c.isApproved
                                              ? AppTheme.oceanSoft
                                              : AppTheme.warning.withValues(alpha: 0.14),
                                          child: Text(
                                            c.username.isNotEmpty ? c.username[0].toUpperCase() : 'C',
                                            style: TextStyle(
                                              fontWeight: FontWeight.w800,
                                              color: c.isApproved ? AppTheme.oceanPrimary : AppTheme.warning,
                                            ),
                                          ),
                                        ),
                                      const SizedBox(width: 12),
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment: CrossAxisAlignment.start,
                                          children: [
                                            Text(
                                              c.username,
                                              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5),
                                            ),
                                            Text(
                                              [c.phone, c.location].where((e) => e.isNotEmpty).join(' · '),
                                              style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                                            ),
                                          ],
                                        ),
                                      ),
                                      Column(
                                        crossAxisAlignment: CrossAxisAlignment.end,
                                        children: [
                                          _ClientBadge(client: c),
                                          if (c.spareAlertsCount > 0) ...[
                                            const SizedBox(height: 4),
                                            Text(
                                              '${c.spareAlertsCount} alerts',
                                              style: TextStyle(
                                                fontSize: 11,
                                                fontWeight: FontWeight.w700,
                                                color: c.overdueAlertsCount > 0 ? AppTheme.danger : AppTheme.warning,
                                              ),
                                            ),
                                          ],
                                        ],
                                      ),
                                    ],
                                  ),
                                  if (c.assignedProducts.isNotEmpty) ...[
                                    const SizedBox(height: 10),
                                    Wrap(
                                      spacing: 6,
                                      runSpacing: 6,
                                      children: c.assignedProducts.map((ap) {
                                        return Container(
                                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                                          decoration: BoxDecoration(
                                            color: AppTheme.oceanSoft,
                                            borderRadius: BorderRadius.circular(10),
                                          ),
                                          child: Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: [
                                              ProductPhotoThumb(
                                                serverUrl: state.serverUrl,
                                                rawImageUrl: ap.productImage,
                                                size: 20,
                                                radius: 6,
                                              ),
                                              const SizedBox(width: 6),
                                              Text(
                                                ap.displayTitle,
                                                style: const TextStyle(
                                                  fontSize: 11.5,
                                                  fontWeight: FontWeight.w700,
                                                  color: AppTheme.oceanDeep,
                                                ),
                                              ),
                                            ],
                                          ),
                                        );
                                      }).toList(),
                                    ),
                                  ],
                                  if (!c.isApproved) ...[
                                    const SizedBox(height: 10),
                                    Align(
                                      alignment: Alignment.centerRight,
                                      child: ElevatedButton.icon(
                                        style: ElevatedButton.styleFrom(
                                          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                                        ),
                                        onPressed: state.isOnline ? () => _openAssignSheet(state, c) : null,
                                        icon: const Icon(Icons.verified_outlined, size: 17),
                                        label: const Text('Approve & Assign'),
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                          ),
                        );
                      },
                    ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ClientDetailsSheet extends StatelessWidget {
  final int clientId;
  final void Function(AdminClientItem client) onAssignPressed;

  const _ClientDetailsSheet({
    required this.clientId,
    required this.onAssignPressed,
  });

  Future<void> _openEditClient(BuildContext context, AdminState state, AdminClientItem c) async {
    final nameCtrl = TextEditingController(text: c.username);
    final emailCtrl = TextEditingController(text: c.email);
    final phoneCtrl = TextEditingController(text: c.phone);
    final locCtrl = TextEditingController(text: c.location);
    final addrCtrl = TextEditingController(text: c.address);
    final leadCtrl = TextEditingController(text: '${c.spareAlertLeadDays}');

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Edit Client'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name / Username')),
              const SizedBox(height: 8),
              TextField(controller: phoneCtrl, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone')),
              const SizedBox(height: 8),
              TextField(controller: emailCtrl, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email')),
              const SizedBox(height: 8),
              TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Location')),
              const SizedBox(height: 8),
              TextField(controller: addrCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Address')),
              const SizedBox(height: 8),
              TextField(controller: leadCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Alert Lead Days')),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    try {
      await state.updateClient(
        c.id,
        username: nameCtrl.text.trim(),
        email: emailCtrl.text.trim(),
        phone: phoneCtrl.text.trim(),
        address: addrCtrl.text.trim(),
        location: locCtrl.text.trim(),
        spareAlertLeadDays: int.tryParse(leadCtrl.text.trim()),
      );
      if (context.mounted) showAppSuccessSnackBar(context, 'Client updated.');
    } catch (e) {
      if (context.mounted) showAppErrorSnackBar(context, e);
    }
  }

  Future<void> _openResetPassword(BuildContext context, AdminState state, AdminClientItem c) async {
    final passCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Reset Client Password'),
        content: TextField(
          controller: passCtrl,
          obscureText: true,
          decoration: const InputDecoration(labelText: 'New Password (min 6 chars)'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Reset')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    if (passCtrl.text.length < 6) {
      showAppErrorSnackBar(context, 'Password must be at least 6 characters.');
      return;
    }
    try {
      await state.resetClientPassword(c.id, passCtrl.text);
      if (context.mounted) showAppSuccessSnackBar(context, 'Password updated.');
    } catch (e) {
      if (context.mounted) showAppErrorSnackBar(context, e);
    }
  }

  void _openMaintenance(BuildContext context, AdminAssignedProduct ap) {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => _ClientMaintenanceScreen(clientProductId: ap.id)),
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final c = state.clients.cast<AdminClientItem?>().firstWhere(
          (item) => item?.id == clientId,
          orElse: () => null,
        );
    if (c == null) {
      return const Padding(padding: EdgeInsets.all(24), child: Text('Client not found.'));
    }

    return Padding(
      padding: const EdgeInsets.all(18),
      child: ListView(
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 26,
                backgroundColor: AppTheme.oceanSoft,
                child: Text(
                  c.username.isNotEmpty ? c.username[0].toUpperCase() : 'C',
                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 18, color: AppTheme.oceanPrimary),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(c.username, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                    if (c.phone.isNotEmpty) Text(c.phone, style: const TextStyle(color: AppTheme.muted)),
                  ],
                ),
              ),
              _ClientBadge(client: c),
            ],
          ),
          if (c.address.isNotEmpty || c.email.isNotEmpty) ...[
            const SizedBox(height: 10),
            if (c.email.isNotEmpty)
              Text('Email: ${c.email}', style: const TextStyle(fontSize: 13, color: AppTheme.muted)),
            if (c.address.isNotEmpty)
              Text('Address: ${c.address}', style: const TextStyle(fontSize: 13, color: AppTheme.muted)),
          ],
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (c.phone.isNotEmpty)
                ActionChip(
                  avatar: const Icon(Icons.call_rounded, size: 16, color: AppTheme.oceanPrimary),
                  label: const Text('Call'),
                  onPressed: () => launchUrl(Uri.parse('tel:${c.phone}'), mode: LaunchMode.externalApplication),
                ),
              if (c.location.isNotEmpty || c.address.isNotEmpty)
                ActionChip(
                  avatar: const Icon(Icons.directions_rounded, size: 16, color: AppTheme.oceanDeep),
                  label: const Text('Maps'),
                  onPressed: () {
                    final q = Uri.encodeComponent(c.location.isNotEmpty ? c.location : c.address);
                    launchUrl(
                      Uri.parse('https://www.google.com/maps/search/?api=1&query=$q'),
                      mode: LaunchMode.externalApplication,
                    );
                  },
                ),
              ActionChip(
                avatar: const Icon(Icons.edit_outlined, size: 16),
                label: const Text('Edit'),
                onPressed: state.isOnline ? () => _openEditClient(context, state, c) : null,
              ),
              ActionChip(
                avatar: const Icon(Icons.lock_reset_rounded, size: 16),
                label: const Text('Reset Password'),
                onPressed: state.isOnline ? () => _openResetPassword(context, state, c) : null,
              ),
              ActionChip(
                avatar: Icon(
                  c.isBlocked ? Icons.lock_open_rounded : Icons.block_rounded,
                  size: 16,
                  color: c.isBlocked ? AppTheme.success : AppTheme.danger,
                ),
                label: Text(c.isBlocked ? 'Unblock' : 'Block'),
                onPressed: state.isOnline
                    ? () async {
                        try {
                          await state.toggleClientStatus(c.id, c.isBlocked ? 'unblock' : 'block');
                          if (context.mounted) {
                            showAppSuccessSnackBar(context, c.isBlocked ? 'Client unblocked.' : 'Client blocked.');
                          }
                        } catch (e) {
                          if (context.mounted) showAppErrorSnackBar(context, e);
                        }
                      }
                    : null,
              ),
            ],
          ),
          const Divider(height: 24),
          Row(
            children: [
              Expanded(
                child: Text(
                  'Assigned Purifiers (${c.assignedProducts.length})',
                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5),
                ),
              ),
              ElevatedButton.icon(
                onPressed: state.isOnline ? () => onAssignPressed(c) : null,
                icon: const Icon(Icons.add_circle_outline, size: 18),
                label: Text(c.isApproved ? 'Assign Purifier' : 'Approve & Assign'),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (c.assignedProducts.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(18),
                child: Text(
                  'No purifier assigned to this client yet.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: AppTheme.muted),
                ),
              ),
            )
          else
            ...c.assignedProducts.map((ap) {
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
                            rawImageUrl: ap.productImage,
                            size: 56,
                            radius: 12,
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  ap.displayTitle,
                                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                                ),
                                if (ap.variantName.isNotEmpty)
                                  Text(
                                    'Color: ${ap.variantName}',
                                    style: const TextStyle(fontSize: 12, color: AppTheme.oceanDeep, fontWeight: FontWeight.w600),
                                  ),
                                Text(
                                  'Assigned: ${ap.assignedDate.isNotEmpty ? ap.assignedDate : '—'}',
                                  style: const TextStyle(fontSize: 12, color: AppTheme.muted),
                                ),
                                if (ap.installationAddress.isNotEmpty)
                                  Text(
                                    ap.installationAddress,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(fontSize: 11.5, color: AppTheme.muted),
                                  ),
                              ],
                            ),
                          ),
                        ],
                      ),
                      if (ap.warrantyStatus.isNotEmpty) ...[
                        const SizedBox(height: 6),
                        Text(
                          'Warranty: ${ap.warrantyStatus}${ap.warrantyEndDate.isNotEmpty ? ' (until ${ap.warrantyEndDate})' : ''}',
                          style: const TextStyle(fontSize: 12, color: AppTheme.oceanDeep, fontWeight: FontWeight.w700),
                        ),
                      ],
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () => _openMaintenance(context, ap),
                              icon: const Icon(Icons.build_outlined, size: 16),
                              label: const Text('Spares & Warranty'),
                            ),
                          ),
                          const SizedBox(width: 8),
                          IconButton(
                            tooltip: 'Remove assignment',
                            icon: const Icon(Icons.delete_outline, color: AppTheme.danger),
                            onPressed: state.isOnline
                                ? () async {
                                    final ok = await showDialog<bool>(
                                      context: context,
                                      builder: (ctx) => AlertDialog(
                                        title: const Text('Remove Assigned Purifier?'),
                                        content: Text('Unassign ${ap.displayTitle} from ${c.username}?'),
                                        actions: [
                                          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                                          ElevatedButton(
                                            style: ElevatedButton.styleFrom(backgroundColor: AppTheme.danger),
                                            onPressed: () => Navigator.pop(ctx, true),
                                            child: const Text('Remove'),
                                          ),
                                        ],
                                      ),
                                    );
                                    if (ok != true || !context.mounted) return;
                                    try {
                                      await state.removeAssignment(c.id, clientProductId: ap.id);
                                      if (context.mounted) showAppSuccessSnackBar(context, 'Assignment removed.');
                                    } catch (e) {
                                      if (context.mounted) showAppErrorSnackBar(context, e);
                                    }
                                  }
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

class AssignPurifierSheet extends StatefulWidget {
  final AdminClientItem client;

  const AssignPurifierSheet({super.key, required this.client});

  @override
  State<AssignPurifierSheet> createState() => _AssignPurifierSheetState();
}

class _AssignPurifierSheetState extends State<AssignPurifierSheet> {
  CatalogProduct? _selectedProduct;
  ProductVariant? _selectedVariant;
  final _prodSearchCtrl = TextEditingController();
  final _labelCtrl = TextEditingController(text: 'Home');
  final _addrCtrl = TextEditingController();
  final _warrantyValCtrl = TextEditingController(text: '1');
  String _assignedDate = '';
  String _warrantyStartDate = '';
  bool _warrantyEnabled = true;
  String _warrantyUnit = 'years';
  final Set<String> _selectedWarrantyPartNames = <String>{};
  bool _submitting = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    final now = DateTime.now();
    final iso = '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
    _assignedDate = iso;
    _warrantyStartDate = iso;
    _addrCtrl.text = widget.client.address;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final prods = context.read<AdminState>().products;
      if (prods.isNotEmpty && _selectedProduct == null) {
        _pickProduct(prods.first);
      }
    });
  }

  @override
  void dispose() {
    _prodSearchCtrl.dispose();
    _labelCtrl.dispose();
    _addrCtrl.dispose();
    _warrantyValCtrl.dispose();
    super.dispose();
  }

  void _pickProduct(CatalogProduct p) {
    setState(() {
      _selectedProduct = p;
      final activeVariants = p.variants.where((v) => v.isActive).toList();
      _selectedVariant = activeVariants.isNotEmpty ? activeVariants.first : null;
      _selectedWarrantyPartNames
        ..clear()
        ..addAll(p.warrantyComponents.where((w) => w.includeByDefault).map((w) => w.name));
    });
  }

  Future<String?> _pickIsoDate(String current) async {
    final initial = DateTime.tryParse(current) ?? DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(2018),
      lastDate: DateTime(2035),
    );
    if (picked == null) return null;
    return '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
  }

  Future<void> _submit() async {
    if (_selectedProduct == null) {
      setState(() => _error = 'Please select a purifier machine.');
      return;
    }
    setState(() {
      _submitting = true;
      _error = null;
    });
    try {
      final state = context.read<AdminState>();
      final selectedWarrantyComponents = _warrantyEnabled
          ? _selectedProduct!.warrantyComponents
              .where((w) => _selectedWarrantyPartNames.contains(w.name))
              .map((w) => w.toPayload())
              .toList()
          : const <Map<String, dynamic>>[];

      await state.assignProduct(
        widget.client.id,
        productId: _selectedProduct!.id,
        variantId: _selectedVariant?.id,
        installationLabel: _labelCtrl.text.trim().isEmpty ? 'Home' : _labelCtrl.text.trim(),
        installationAddress: _addrCtrl.text.trim(),
        assignedDate: _assignedDate,
        warrantyEnabled: _warrantyEnabled,
        warrantyStartDate: _warrantyStartDate,
        warrantyPeriodValue: int.tryParse(_warrantyValCtrl.text.trim()) ?? 1,
        warrantyPeriodUnit: _warrantyUnit,
        warrantyComponents: selectedWarrantyComponents,
      );
      if (mounted) {
        Navigator.pop(context);
        showAppSuccessSnackBar(
          context,
          widget.client.isApproved
              ? 'Purifier assigned successfully.'
              : '${widget.client.username} approved & purifier assigned.',
        );
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final query = _prodSearchCtrl.text.trim().toLowerCase();
    final filteredProducts = state.products.where((p) {
      if (query.isEmpty) return true;
      return p.name.toLowerCase().contains(query) ||
          p.description.toLowerCase().contains(query) ||
          p.spares.any((s) => s.name.toLowerCase().contains(query));
    }).toList();

    final isPending = !widget.client.isApproved;
    final ctaLabel = isPending ? 'Approve & Assign' : 'Assign Purifier';

    return Padding(
      padding: EdgeInsets.fromLTRB(18, 18, 18, MediaQuery.of(context).viewInsets.bottom + 18),
      child: ListView(
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      isPending ? 'Approve & Assign Purifier' : 'Assign Purifier',
                      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
                    ),
                    Text(
                      '${widget.client.username} · ${widget.client.phone}',
                      style: const TextStyle(color: AppTheme.muted, fontSize: 12.5),
                    ),
                  ],
                ),
              ),
              IconButton(
                onPressed: () => Navigator.pop(context),
                icon: const Icon(Icons.close_rounded),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (_error != null) ...[
            AppErrorNotice(error: _error!),
            const SizedBox(height: 10),
          ],
          TextField(
            controller: _prodSearchCtrl,
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(
              labelText: 'Search & Pick Purifier Machine',
              prefixIcon: Icon(Icons.search_rounded),
            ),
          ),
          const SizedBox(height: 10),
          SizedBox(
            height: 128,
            child: filteredProducts.isEmpty
                ? const Center(child: Text('No matching purifiers.', style: TextStyle(color: AppTheme.muted)))
                : ListView.separated(
                    scrollDirection: Axis.horizontal,
                    itemCount: filteredProducts.length,
                    separatorBuilder: (_, __) => const SizedBox(width: 10),
                    itemBuilder: (_, idx) {
                      final p = filteredProducts[idx];
                      final selected = _selectedProduct?.id == p.id;
                      return GestureDetector(
                        onTap: () => _pickProduct(p),
                        child: AnimatedContainer(
                          duration: const Duration(milliseconds: 160),
                          width: 118,
                          padding: const EdgeInsets.all(8),
                          decoration: BoxDecoration(
                            color: selected ? AppTheme.oceanSoft : Colors.white,
                            borderRadius: BorderRadius.circular(14),
                            border: Border.all(
                              color: selected ? AppTheme.oceanPrimary : AppTheme.border,
                              width: selected ? 2 : 1,
                            ),
                          ),
                          child: Column(
                            children: [
                              ProductPhotoThumb(
                                serverUrl: state.serverUrl,
                                rawImageUrl: p.displayImage,
                                size: 64,
                                radius: 10,
                              ),
                              const SizedBox(height: 6),
                              Text(
                                p.name,
                                maxLines: 2,
                                textAlign: TextAlign.center,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 11.5,
                                  fontWeight: selected ? FontWeight.w800 : FontWeight.w700,
                                  color: AppTheme.ink,
                                ),
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),
          if (_selectedProduct != null && _selectedProduct!.variants.where((v) => v.isActive).isNotEmpty) ...[
            const SizedBox(height: 14),
            const Text('Select Color / Photo Variant', style: TextStyle(fontWeight: FontWeight.w800)),
            const SizedBox(height: 8),
            SizedBox(
              height: 98,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                itemCount: _selectedProduct!.variants.where((v) => v.isActive).length,
                separatorBuilder: (_, __) => const SizedBox(width: 8),
                itemBuilder: (_, idx) {
                  final v = _selectedProduct!.variants.where((x) => x.isActive).toList()[idx];
                  final selected = _selectedVariant?.id == v.id;
                  return GestureDetector(
                    onTap: () => setState(() => _selectedVariant = v),
                    child: Container(
                      width: 86,
                      padding: const EdgeInsets.all(6),
                      decoration: BoxDecoration(
                        color: selected ? AppTheme.oceanSoft : Colors.white,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: selected ? AppTheme.oceanPrimary : AppTheme.border,
                          width: selected ? 2 : 1,
                        ),
                      ),
                      child: Column(
                        children: [
                          ProductPhotoThumb(
                            serverUrl: state.serverUrl,
                            rawImageUrl: v.image,
                            size: 52,
                            radius: 8,
                          ),
                          const SizedBox(height: 4),
                          Text(
                            v.name,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700),
                          ),
                        ],
                      ),
                    ),
                  );
                },
              ),
            ),
          ],
          const SizedBox(height: 14),
          const Text('Usage / Installation Location', style: TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            children: ['Home', 'Office', 'Shop', 'Factory', 'School', 'Hospital'].map((label) {
              return ChoiceChip(
                label: Text(label),
                selected: _labelCtrl.text.trim() == label,
                onSelected: (_) => setState(() => _labelCtrl.text = label),
              );
            }).toList(),
          ),
          const SizedBox(height: 8),
          TextField(
            controller: _labelCtrl,
            decoration: const InputDecoration(labelText: 'Location Label (e.g. Home, Kitchen, Branch 2)'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _addrCtrl,
            maxLines: 2,
            decoration: const InputDecoration(labelText: 'Installation Address'),
          ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
            onPressed: () async {
              final d = await _pickIsoDate(_assignedDate);
              if (d != null) setState(() => _assignedDate = d);
            },
            icon: const Icon(Icons.calendar_today_outlined, size: 17),
            label: Text('Assigned Date: $_assignedDate'),
          ),
          const SizedBox(height: 8),
          SwitchListTile.adaptive(
            contentPadding: EdgeInsets.zero,
            value: _warrantyEnabled,
            title: const Text('Enable Warranty Tracking', style: TextStyle(fontWeight: FontWeight.w700)),
            onChanged: (v) => setState(() => _warrantyEnabled = v),
          ),
          if (_warrantyEnabled) ...[
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _warrantyValCtrl,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Warranty Period'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _warrantyUnit,
                    decoration: const InputDecoration(labelText: 'Unit'),
                    items: const [
                      DropdownMenuItem(value: 'years', child: Text('Years')),
                      DropdownMenuItem(value: 'months', child: Text('Months')),
                    ],
                    onChanged: (v) => setState(() => _warrantyUnit = v ?? 'years'),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: () async {
                final d = await _pickIsoDate(_warrantyStartDate);
                if (d != null) setState(() => _warrantyStartDate = d);
              },
              icon: const Icon(Icons.event_available_outlined, size: 17),
              label: Text('Warranty Start Date: $_warrantyStartDate'),
            ),
            if (_selectedProduct != null && _selectedProduct!.warrantyComponents.isNotEmpty) ...[
              const SizedBox(height: 8),
              const Text('Covered Warranty Parts', style: TextStyle(fontWeight: FontWeight.w700)),
              Wrap(
                spacing: 6,
                children: _selectedProduct!.warrantyComponents.map((w) {
                  final on = _selectedWarrantyPartNames.contains(w.name);
                  return FilterChip(
                    label: Text('${w.name} (${w.warrantyPeriodValue} ${w.warrantyPeriodUnit})'),
                    selected: on,
                    onSelected: (v) {
                      setState(() {
                        if (v) {
                          _selectedWarrantyPartNames.add(w.name);
                        } else {
                          _selectedWarrantyPartNames.remove(w.name);
                        }
                      });
                    },
                  );
                }).toList(),
              ),
            ],
          ],
          const SizedBox(height: 18),
          ElevatedButton.icon(
            onPressed: _submitting ? null : _submit,
            icon: _submitting
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                  )
                : const Icon(Icons.check_circle_outline_rounded),
            label: Text(ctaLabel),
          ),
        ],
      ),
    );
  }
}

class _ClientMaintenanceScreen extends StatefulWidget {
  final int clientProductId;

  const _ClientMaintenanceScreen({required this.clientProductId});

  @override
  State<_ClientMaintenanceScreen> createState() => _ClientMaintenanceScreenState();
}

class _ClientMaintenanceScreenState extends State<_ClientMaintenanceScreen> {
  ClientMaintenanceDetail? _detail;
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
      final d = await context.read<AdminState>().api.fetchClientMaintenanceDetail(widget.clientProductId);
      if (mounted) setState(() => _detail = d);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _replaceWarranty(ClientWarrantyItem item) async {
    final now = DateTime.now();
    String dateStr = '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
    String repType = 'under_warranty';
    String policy = 'remaining';
    final noteCtrl = TextEditingController();

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: Text('Replace ${item.name}'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                DropdownButtonFormField<String>(
                  initialValue: repType,
                  decoration: const InputDecoration(labelText: 'Replacement Type'),
                  items: const [
                    DropdownMenuItem(value: 'under_warranty', child: Text('Under Warranty (Free)')),
                    DropdownMenuItem(value: 'goodwill', child: Text('Goodwill / Adjusted')),
                    DropdownMenuItem(value: 'paid', child: Text('Paid Replacement')),
                  ],
                  onChanged: (v) => setD(() => repType = v ?? 'under_warranty'),
                ),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  initialValue: policy,
                  decoration: const InputDecoration(labelText: 'Warranty Policy'),
                  items: const [
                    DropdownMenuItem(value: 'remaining', child: Text('Keep Remaining Warranty')),
                    DropdownMenuItem(value: 'reset', child: Text('Reset Full Warranty Period')),
                  ],
                  onChanged: (v) => setD(() => policy = v ?? 'remaining'),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: noteCtrl,
                  decoration: const InputDecoration(labelText: 'Technician / Claim Note'),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Confirm Replace')),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await context.read<AdminState>().replaceWarrantyItem(
            widget.clientProductId,
            item.id,
            replacementDate: dateStr,
            replacementType: repType,
            warrantyPolicy: policy,
            note: noteCtrl.text.trim(),
          );
      if (mounted) {
        showAppSuccessSnackBar(context, '${item.name} warranty replacement recorded.');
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
      appBar: AppBar(title: const Text('Spares & Warranty Parts')),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Padding(padding: const EdgeInsets.all(16), child: AppErrorNotice(error: _error!))
              : _detail == null
                  ? const SizedBox.shrink()
                  : RefreshIndicator(
                      onRefresh: _load,
                      child: ListView(
                        padding: const EdgeInsets.all(14),
                        children: [
                          Card(
                            child: ListTile(
                              leading: ProductPhotoThumb(
                                serverUrl: state.serverUrl,
                                rawImageUrl: _detail!.productImage,
                                size: 52,
                                radius: 12,
                              ),
                              title: Text(_detail!.productName, style: const TextStyle(fontWeight: FontWeight.w800)),
                              subtitle: Text(
                                '${_detail!.usageLocation} · Assigned ${_detail!.assignedDate}',
                                style: const TextStyle(fontSize: 12.5, color: AppTheme.muted),
                              ),
                            ),
                          ),
                          const SizedBox(height: 14),
                          const Text('Warranty Covered Parts', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5)),
                          const SizedBox(height: 8),
                          if (_detail!.warrantyItems.isEmpty)
                            const Card(child: Padding(padding: EdgeInsets.all(16), child: Text('No covered warranty parts.', style: TextStyle(color: AppTheme.muted))))
                          else
                            ..._detail!.warrantyItems.map((w) => Card(
                                  margin: const EdgeInsets.only(bottom: 8),
                                  child: ListTile(
                                    title: Text(w.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                                    subtitle: Text(
                                      '${w.warrantyPeriodLabel} · Until ${w.warrantyEndDate.isEmpty ? '—' : w.warrantyEndDate}'
                                      '${w.replacedCount > 0 ? ' · Replaced ${w.replacedCount}x' : ''}',
                                    ),
                                    trailing: OutlinedButton(
                                      onPressed: () => _replaceWarranty(w),
                                      child: const Text('Replace'),
                                    ),
                                  ),
                                )),
                          const SizedBox(height: 14),
                          const Text('Spare Maintenance Schedules', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5)),
                          const SizedBox(height: 8),
                          ..._detail!.spares.map((s) {
                            final overdue = s.daysOverdue > 0 || s.status == 'overdue';
                            return Card(
                              margin: const EdgeInsets.only(bottom: 10),
                              child: Padding(
                                padding: const EdgeInsets.all(12),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        Expanded(
                                          child: Text(s.spareName, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                                        ),
                                        Container(
                                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                          decoration: BoxDecoration(
                                            color: (overdue ? AppTheme.danger : AppTheme.oceanPrimary).withValues(alpha: 0.12),
                                            borderRadius: BorderRadius.circular(999),
                                          ),
                                          child: Text(
                                            overdue ? '${s.daysOverdue}d overdue' : '${s.daysLeft}d left',
                                            style: TextStyle(
                                              color: overdue ? AppTheme.danger : AppTheme.oceanPrimary,
                                              fontWeight: FontWeight.w700,
                                              fontSize: 11.5,
                                            ),
                                          ),
                                        ),
                                      ],
                                    ),
                                    const SizedBox(height: 4),
                                    Text(
                                      'Due: ${s.nextChange.isNotEmpty ? s.nextChange : s.scheduledDate} · Interval: ${s.durationLabel}',
                                      style: const TextStyle(color: AppTheme.muted, fontSize: 12.5),
                                    ),
                                    const SizedBox(height: 8),
                                    Wrap(
                                      spacing: 8,
                                      children: [
                                        ActionChip(
                                          avatar: const Icon(Icons.calendar_month_outlined, size: 16),
                                          label: const Text('Schedule Date'),
                                          onPressed: () async {
                                            final picked = await showDatePicker(
                                              context: context,
                                              initialDate: DateTime.tryParse(s.nextChange) ?? DateTime.now(),
                                              firstDate: DateTime(2020),
                                              lastDate: DateTime(2035),
                                            );
                                            if (picked == null || !context.mounted) return;
                                            final iso = '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
                                            try {
                                              await state.scheduleClientSpare(widget.clientProductId, s.spareId, iso);
                                              if (mounted) {
                                                showAppSuccessSnackBar(context, 'Spare schedule updated.');
                                                _load();
                                              }
                                            } catch (e) {
                                              if (mounted) showAppErrorSnackBar(context, e);
                                            }
                                          },
                                        ),
                                        ActionChip(
                                          avatar: const Icon(Icons.check_circle_outline, size: 16, color: AppTheme.success),
                                          label: const Text('Mark Replaced'),
                                          onPressed: () async {
                                            final techCtrl = TextEditingController();
                                            final ok = await showDialog<bool>(
                                              context: context,
                                              builder: (ctx) => AlertDialog(
                                                title: Text('Mark ${s.spareName} Replaced'),
                                                content: TextField(
                                                  controller: techCtrl,
                                                  decoration: const InputDecoration(labelText: 'Technician Name *'),
                                                ),
                                                actions: [
                                                  TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                                                  ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Confirm')),
                                                ],
                                              ),
                                            );
                                            if (ok != true || !context.mounted) return;
                                            try {
                                              await state.respondSpare(
                                                widget.clientProductId,
                                                s.spareId,
                                                action: 'approve',
                                                technicianName: techCtrl.text.trim(),
                                              );
                                              if (mounted) {
                                                showAppSuccessSnackBar(context, 'Replacement recorded.');
                                                _load();
                                              }
                                            } catch (e) {
                                              if (mounted) showAppErrorSnackBar(context, e);
                                            }
                                          },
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

class _FilterChipBtn extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onSelected;

  const _FilterChipBtn({
    required this.label,
    required this.selected,
    required this.onSelected,
  });

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label),
      selected: selected,
      onSelected: (_) => onSelected(),
    );
  }
}

class _ClientBadge extends StatelessWidget {
  final AdminClientItem client;

  const _ClientBadge({required this.client});

  @override
  Widget build(BuildContext context) {
    final String text;
    final Color color;
    if (client.isBlocked) {
      text = 'Blocked';
      color = AppTheme.danger;
    } else if (!client.isApproved) {
      text = 'Pending';
      color = AppTheme.warning;
    } else {
      text = 'Approved';
      color = AppTheme.success;
    }
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        text,
        style: TextStyle(color: color, fontWeight: FontWeight.w800, fontSize: 11.5),
      ),
    );
  }
}
