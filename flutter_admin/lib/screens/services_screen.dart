import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import 'reports_screen.dart';

class ServicesScreen extends StatefulWidget {
  const ServicesScreen({super.key});

  @override
  State<ServicesScreen> createState() => _ServicesScreenState();
}

class _ServicesScreenState extends State<ServicesScreen> {
  final _searchCtrl = TextEditingController();
  String _statusFilter = '';

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  List<ServiceJobItem> _filtered(List<ServiceJobItem> all) {
    final q = _searchCtrl.text.trim().toLowerCase();
    return all.where((s) {
      if (_statusFilter.isNotEmpty && s.status != _statusFilter) return false;
      if (q.isEmpty) return true;
      return s.clientName.toLowerCase().contains(q) ||
          s.machineName.toLowerCase().contains(q) ||
          s.displayServiceType.toLowerCase().contains(q) ||
          s.technicianName.toLowerCase().contains(q);
    }).toList();
  }

  Future<void> _openJobEditor({ServiceJobItem? existing}) async {
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => _ServiceJobSheet(existing: existing),
    );
  }

  Future<void> _openTechniciansSheet() async {
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => const _TechniciansSheet(),
    );
  }

  Future<void> _openServiceTypesSheet() async {
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => const _ServiceTypesSheet(),
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    final jobs = _filtered(state.services);

    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: state.isOnline ? () => _openJobEditor() : null,
        icon: const Icon(Icons.add_rounded),
        label: const Text('New Service Job'),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 10, 14, 6),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _searchCtrl,
                    onChanged: (_) => setState(() {}),
                    decoration: InputDecoration(
                      hintText: 'Search client, machine, technician...',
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
              ],
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
            child: Row(
              children: [
                ActionChip(
                  avatar: const Icon(Icons.engineering_outlined, size: 16, color: AppTheme.oceanPrimary),
                  label: Text('Technicians (${state.technicians.length})'),
                  onPressed: _openTechniciansSheet,
                ),
                const SizedBox(width: 8),
                ActionChip(
                  avatar: const Icon(Icons.category_outlined, size: 16, color: AppTheme.oceanDeep),
                  label: Text('Service Types (${state.serviceTypes.length})'),
                  onPressed: _openServiceTypesSheet,
                ),
                const SizedBox(width: 8),
                ActionChip(
                  avatar: const Icon(Icons.analytics_outlined, size: 16, color: AppTheme.oceanGreen),
                  label: const Text('Tech Report'),
                  onPressed: () => Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => Scaffold(
                        appBar: AppBar(title: const Text('Service & Tech Reports')),
                        body: const ReportsScreen(),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
            child: Row(
              children: [
                for (final entry in {
                  '': 'All (${state.services.length})',
                  'pending': 'Pending',
                  'in_progress': 'In Progress',
                  'completed': 'Completed',
                  'cancelled': 'Cancelled',
                }.entries)
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text(entry.value),
                      selected: _statusFilter == entry.key,
                      onSelected: (_) => setState(() => _statusFilter = entry.key),
                    ),
                  ),
              ],
            ),
          ),
          Expanded(
            child: RefreshIndicator(
              onRefresh: () => state.refreshFromApi(),
              child: jobs.isEmpty
                  ? ListView(
                      children: const [
                        SizedBox(height: 100),
                        Icon(Icons.build_circle_outlined, size: 54, color: AppTheme.muted),
                        SizedBox(height: 10),
                        Center(child: Text('No service jobs match this filter.', style: TextStyle(color: AppTheme.muted))),
                      ],
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(14, 4, 14, 96),
                      itemCount: jobs.length,
                      itemBuilder: (_, idx) {
                        final j = jobs[idx];
                        final statusColor = j.status == 'completed'
                            ? AppTheme.success
                            : j.status == 'cancelled'
                                ? AppTheme.danger
                                : j.status == 'in_progress'
                                    ? AppTheme.oceanPrimary
                                    : AppTheme.warning;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          child: InkWell(
                            borderRadius: BorderRadius.circular(18),
                            onTap: state.isOnline ? () => _openJobEditor(existing: j) : null,
                            child: Padding(
                              padding: const EdgeInsets.all(14),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Expanded(
                                        child: Text(
                                          '${j.clientName} · ${j.displayServiceType}',
                                          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                                        ),
                                      ),
                                      Container(
                                        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                        decoration: BoxDecoration(
                                          color: statusColor.withValues(alpha: 0.12),
                                          borderRadius: BorderRadius.circular(999),
                                        ),
                                        child: Text(
                                          j.statusDisplay,
                                          style: TextStyle(color: statusColor, fontSize: 11.5, fontWeight: FontWeight.w800),
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 4),
                                  Text(
                                    [
                                      if (j.machineName.isNotEmpty) j.machineName,
                                      j.technicianName.isNotEmpty ? 'Tech: ${j.technicianName}' : 'Unassigned',
                                      if (j.scheduledDate.isNotEmpty) j.scheduledDate,
                                    ].join(' · '),
                                    style: const TextStyle(color: AppTheme.muted, fontSize: 12.5),
                                  ),
                                  if (j.clientComplaint.isNotEmpty) ...[
                                    const SizedBox(height: 4),
                                    Text(
                                      j.clientComplaint,
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(fontSize: 12.5, color: AppTheme.ink),
                                    ),
                                  ],
                                  const SizedBox(height: 8),
                                  Row(
                                    children: [
                                      Text(
                                        '₹${j.amount.toStringAsFixed(0)} · ${j.paymentStatus.toUpperCase()}',
                                        style: const TextStyle(
                                          fontWeight: FontWeight.w800,
                                          fontSize: 12.5,
                                          color: AppTheme.oceanDeep,
                                        ),
                                      ),
                                      const Spacer(),
                                      if (j.clientPhone.isNotEmpty)
                                        IconButton(
                                          visualDensity: VisualDensity.compact,
                                          tooltip: 'Call client',
                                          icon: const Icon(Icons.call_rounded, size: 18, color: AppTheme.oceanPrimary),
                                          onPressed: () => launchUrl(
                                            Uri.parse('tel:${j.clientPhone}'),
                                            mode: LaunchMode.externalApplication,
                                          ),
                                        ),
                                      IconButton(
                                        visualDensity: VisualDensity.compact,
                                        tooltip: 'Delete job',
                                        icon: const Icon(Icons.delete_outline, size: 18, color: AppTheme.danger),
                                        onPressed: state.isOnline
                                            ? () async {
                                                final ok = await showDialog<bool>(
                                                  context: context,
                                                  builder: (ctx) => AlertDialog(
                                                    title: const Text('Delete Service Job?'),
                                                    content: Text('Delete service job for ${j.clientName}?'),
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
                                                  await state.deleteService(j.id);
                                                  if (context.mounted) showAppSuccessSnackBar(context, 'Service job deleted.');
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

class _ServiceJobSheet extends StatefulWidget {
  final ServiceJobItem? existing;

  const _ServiceJobSheet({this.existing});

  @override
  State<_ServiceJobSheet> createState() => _ServiceJobSheetState();
}

class _ServiceJobSheetState extends State<_ServiceJobSheet> {
  int? _clientId;
  int? _clientProductId;
  int? _technicianId;
  String _status = 'pending';
  String _paymentStatus = 'pending';
  String _paymentMethod = 'cash';
  String _scheduledDate = '';
  final Set<String> _selectedServiceTypes = <String>{};
  final _machineCtrl = TextEditingController();
  final _amountCtrl = TextEditingController();
  final _complaintCtrl = TextEditingController();
  final _notesCtrl = TextEditingController();
  bool _saving = false;
  Object? _error;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    final now = DateTime.now();
    final todayIso = '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
    if (e != null) {
      _clientId = e.clientId;
      _clientProductId = e.clientProductId;
      _technicianId = e.technicianId;
      _status = e.status;
      _paymentStatus = e.paymentStatus;
      _paymentMethod = e.paymentMethod;
      _scheduledDate = e.scheduledDate.isNotEmpty ? e.scheduledDate : todayIso;
      _selectedServiceTypes.addAll(
        e.serviceTypes.isNotEmpty
            ? e.serviceTypes
            : e.displayServiceType.split(',').map((s) => s.trim()).where((s) => s.isNotEmpty),
      );
      _machineCtrl.text = e.machineName;
      _amountCtrl.text = e.amount > 0 ? e.amount.toStringAsFixed(0) : '0';
      _complaintCtrl.text = e.clientComplaint;
      _notesCtrl.text = e.workNotes;
    } else {
      _scheduledDate = todayIso;
      _amountCtrl.text = '0';
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final state = context.read<AdminState>();
        if (_clientId == null && state.clients.isNotEmpty) {
          final first = state.clients.first;
          setState(() {
            _clientId = first.id;
            if (first.assignedProducts.isNotEmpty) {
              _clientProductId = first.assignedProducts.first.id;
              _machineCtrl.text = first.assignedProducts.first.displayTitle;
            }
          });
        }
      });
    }
  }

  @override
  void dispose() {
    _machineCtrl.dispose();
    _amountCtrl.dispose();
    _complaintCtrl.dispose();
    _notesCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_clientId == null) {
      setState(() => _error = 'Please choose a client.');
      return;
    }
    if (_selectedServiceTypes.isEmpty) {
      setState(() => _error = 'Select at least one service type.');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final state = context.read<AdminState>();
      final stList = _selectedServiceTypes.toList();
      final payload = <String, dynamic>{
        'client': _clientId,
        'client_product': _clientProductId,
        'technician': _technicianId,
        'machine_name': _machineCtrl.text.trim(),
        'service_types': stList,
        'service_type': stList.join(', '),
        'status': _status,
        'scheduled_date': _scheduledDate,
        'amount': double.tryParse(_amountCtrl.text.trim()) ?? 0.0,
        'payment_status': _paymentStatus,
        'payment_method': _paymentMethod,
        'client_complaint': _complaintCtrl.text.trim(),
        'work_notes': _notesCtrl.text.trim(),
      };
      if (widget.existing == null) {
        await state.createService(payload);
      } else {
        await state.updateService(widget.existing!.id, payload);
      }
      if (mounted) {
        Navigator.pop(context);
        showAppSuccessSnackBar(context, 'Service job saved.');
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
    final selectedClient = state.clients.cast<AdminClientItem?>().firstWhere(
          (c) => c?.id == _clientId,
          orElse: () => null,
        );
    final typeNames = <String>{
      ...state.serviceTypes.map((t) => t.name),
      ..._selectedServiceTypes,
    }.toList();

    return Padding(
      padding: EdgeInsets.fromLTRB(18, 18, 18, MediaQuery.of(context).viewInsets.bottom + 18),
      child: ListView(
        children: [
          Text(
            widget.existing == null ? 'New Water Purifier Service Job' : 'Edit Service Job',
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          if (_error != null) ...[
            AppErrorNotice(error: _error!),
            const SizedBox(height: 10),
          ],
          DropdownButtonFormField<int?>(
            initialValue: state.clients.any((c) => c.id == _clientId) ? _clientId : null,
            decoration: const InputDecoration(labelText: 'Client *'),
            items: state.clients
                .map((c) => DropdownMenuItem<int?>(
                      value: c.id,
                      child: Text('${c.username} (${c.phone})', overflow: TextOverflow.ellipsis),
                    ))
                .toList(),
            onChanged: (val) {
              final client = state.clients.cast<AdminClientItem?>().firstWhere(
                    (c) => c?.id == val,
                    orElse: () => null,
                  );
              setState(() {
                _clientId = val;
                _clientProductId = client != null && client.assignedProducts.isNotEmpty
                    ? client.assignedProducts.first.id
                    : null;
                if (client != null && client.assignedProducts.isNotEmpty) {
                  _machineCtrl.text = client.assignedProducts.first.displayTitle;
                }
              });
            },
          ),
          if (selectedClient != null && selectedClient.assignedProducts.isNotEmpty) ...[
            const SizedBox(height: 8),
            const Text('Client Purifiers', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5)),
            const SizedBox(height: 4),
            Wrap(
              spacing: 6,
              children: selectedClient.assignedProducts.map((ap) {
                return ChoiceChip(
                  label: Text(ap.displayTitle),
                  selected: _clientProductId == ap.id,
                  onSelected: (_) => setState(() {
                    _clientProductId = ap.id;
                    _machineCtrl.text = ap.displayTitle;
                  }),
                );
              }).toList(),
            ),
          ],
          const SizedBox(height: 10),
          TextField(
            controller: _machineCtrl,
            decoration: const InputDecoration(labelText: 'Purifier Machine Name'),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              const Expanded(child: Text('Service Type(s) *', style: TextStyle(fontWeight: FontWeight.w800))),
              TextButton.icon(
                onPressed: () async {
                  final ctrl = TextEditingController();
                  final ok = await showDialog<bool>(
                    context: context,
                    builder: (ctx) => AlertDialog(
                      title: const Text('Add Service Type'),
                      content: TextField(controller: ctrl, decoration: const InputDecoration(labelText: 'Type Name')),
                      actions: [
                        TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                        ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
                      ],
                    ),
                  );
                  if (ok == true && ctrl.text.trim().isNotEmpty && context.mounted) {
                    try {
                      await state.createServiceType(ctrl.text.trim());
                      setState(() => _selectedServiceTypes.add(ctrl.text.trim()));
                    } catch (e) {
                      if (context.mounted) showAppErrorSnackBar(context, e);
                    }
                  }
                },
                icon: const Icon(Icons.add, size: 17),
                label: const Text('Add Type'),
              ),
            ],
          ),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: typeNames.map((name) {
              return FilterChip(
                label: Text(name),
                selected: _selectedServiceTypes.contains(name),
                onSelected: (v) {
                  setState(() {
                    if (v) {
                      _selectedServiceTypes.add(name);
                    } else {
                      _selectedServiceTypes.remove(name);
                    }
                  });
                },
              );
            }).toList(),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<int?>(
            initialValue: state.technicians.any((t) => t.id == _technicianId) ? _technicianId : null,
            decoration: const InputDecoration(labelText: 'Assigned Technician'),
            items: [
              const DropdownMenuItem<int?>(value: null, child: Text('- Unassigned -')),
              ...state.technicians.map(
                (t) => DropdownMenuItem<int?>(
                  value: t.id,
                  child: Text('${t.name}${t.isActive ? '' : ' (Inactive)'}'),
                ),
              ),
            ],
            onChanged: (v) => setState(() => _technicianId = v),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () async {
                    final picked = await showDatePicker(
                      context: context,
                      initialDate: DateTime.tryParse(_scheduledDate) ?? DateTime.now(),
                      firstDate: DateTime(2020),
                      lastDate: DateTime(2035),
                    );
                    if (picked != null) {
                      setState(() {
                        _scheduledDate =
                            '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
                      });
                    }
                  },
                  icon: const Icon(Icons.calendar_today_outlined, size: 16),
                  label: Text(_scheduledDate),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: _status,
                  decoration: const InputDecoration(labelText: 'Status'),
                  items: const [
                    DropdownMenuItem(value: 'pending', child: Text('Pending')),
                    DropdownMenuItem(value: 'in_progress', child: Text('In Progress')),
                    DropdownMenuItem(value: 'completed', child: Text('Completed')),
                    DropdownMenuItem(value: 'cancelled', child: Text('Cancelled')),
                  ],
                  onChanged: (v) => setState(() => _status = v ?? 'pending'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _amountCtrl,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: const InputDecoration(labelText: 'Amount (₹)'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: _paymentMethod,
                  decoration: const InputDecoration(labelText: 'Method'),
                  items: const [
                    DropdownMenuItem(value: 'cash', child: Text('Cash')),
                    DropdownMenuItem(value: 'upi', child: Text('UPI / GPay')),
                    DropdownMenuItem(value: 'bank_transfer', child: Text('Bank')),
                    DropdownMenuItem(value: 'unpaid', child: Text('Unpaid')),
                  ],
                  onChanged: (v) => setState(() => _paymentMethod = v ?? 'cash'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: _paymentStatus,
                  decoration: const InputDecoration(labelText: 'Payment'),
                  items: const [
                    DropdownMenuItem(value: 'pending', child: Text('Pending')),
                    DropdownMenuItem(value: 'paid', child: Text('Paid')),
                    DropdownMenuItem(value: 'waived', child: Text('Waived')),
                  ],
                  onChanged: (v) => setState(() => _paymentStatus = v ?? 'pending'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _complaintCtrl,
            maxLines: 2,
            decoration: const InputDecoration(labelText: 'Client Complaint / Requirement'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _notesCtrl,
            maxLines: 2,
            decoration: const InputDecoration(labelText: 'Technician Work Notes & TDS'),
          ),
          const SizedBox(height: 16),
          ElevatedButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox(
                    height: 18,
                    width: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                  )
                : const Text('Save Service Job'),
          ),
        ],
      ),
    );
  }
}

class _TechniciansSheet extends StatelessWidget {
  const _TechniciansSheet();

  Future<void> _openTechEditor(
    BuildContext context,
    AdminState state, {
    TechnicianItem? existing,
  }) async {
    final nameCtrl = TextEditingController(text: existing?.name ?? '');
    final phoneCtrl = TextEditingController(text: existing?.phone ?? '');
    final notesCtrl = TextEditingController(text: existing?.notes ?? '');
    bool active = existing?.isActive ?? true;

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: Text(existing == null ? 'Add Technician' : 'Edit Technician'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Technician Name *')),
              const SizedBox(height: 8),
              TextField(controller: phoneCtrl, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone Number')),
              const SizedBox(height: 8),
              TextField(controller: notesCtrl, decoration: const InputDecoration(labelText: 'Notes / Area')),
              SwitchListTile.adaptive(
                contentPadding: EdgeInsets.zero,
                value: active,
                title: const Text('Active'),
                onChanged: (v) => setD(() => active = v),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
          ],
        ),
      ),
    );
    if (ok != true || !context.mounted) return;
    if (nameCtrl.text.trim().isEmpty) {
      showAppErrorSnackBar(context, 'Technician name is required.');
      return;
    }
    try {
      if (existing == null) {
        await state.createTechnician(
          name: nameCtrl.text.trim(),
          phone: phoneCtrl.text.trim(),
          isActive: active,
          notes: notesCtrl.text.trim(),
        );
      } else {
        await state.updateTechnician(existing.id, {
          'name': nameCtrl.text.trim(),
          'phone': phoneCtrl.text.trim(),
          'is_active': active,
          'notes': notesCtrl.text.trim(),
        });
      }
      if (context.mounted) showAppSuccessSnackBar(context, 'Technician saved.');
    } catch (e) {
      if (context.mounted) showAppErrorSnackBar(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    return Padding(
      padding: const EdgeInsets.all(18),
      child: Column(
        children: [
          Row(
            children: [
              const Expanded(
                child: Text('Technicians Directory', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
              ),
              ElevatedButton.icon(
                onPressed: () => _openTechEditor(context, state),
                icon: const Icon(Icons.add, size: 17),
                label: const Text('Add'),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Expanded(
            child: state.technicians.isEmpty
                ? const Center(child: Text('No technicians added yet.', style: TextStyle(color: AppTheme.muted)))
                : ListView.builder(
                    itemCount: state.technicians.length,
                    itemBuilder: (_, idx) {
                      final t = state.technicians[idx];
                      return Card(
                        margin: const EdgeInsets.only(bottom: 8),
                        child: ListTile(
                          leading: CircleAvatar(
                            backgroundColor: t.isActive ? AppTheme.oceanSoft : AppTheme.border,
                            child: Icon(Icons.engineering_rounded, color: t.isActive ? AppTheme.oceanPrimary : AppTheme.muted),
                          ),
                          title: Text(t.name, style: const TextStyle(fontWeight: FontWeight.w800)),
                          subtitle: Text(
                            [t.phone, t.isActive ? 'Active' : 'Inactive'].where((e) => e.isNotEmpty).join(' · '),
                          ),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              if (t.phone.isNotEmpty)
                                IconButton(
                                  icon: const Icon(Icons.call_rounded, color: AppTheme.oceanPrimary),
                                  onPressed: () => launchUrl(
                                    Uri.parse('tel:${t.phone}'),
                                    mode: LaunchMode.externalApplication,
                                  ),
                                ),
                              IconButton(
                                icon: const Icon(Icons.edit_outlined),
                                onPressed: () => _openTechEditor(context, state, existing: t),
                              ),
                              IconButton(
                                icon: const Icon(Icons.delete_outline, color: AppTheme.danger),
                                onPressed: () async {
                                  try {
                                    await state.deleteTechnician(t.id);
                                  } catch (e) {
                                    if (context.mounted) showAppErrorSnackBar(context, e);
                                  }
                                },
                              ),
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

class _ServiceTypesSheet extends StatelessWidget {
  const _ServiceTypesSheet();

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();
    return Padding(
      padding: const EdgeInsets.all(18),
      child: Column(
        children: [
          Row(
            children: [
              const Expanded(
                child: Text('Service Types', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
              ),
              ElevatedButton.icon(
                onPressed: () async {
                  final ctrl = TextEditingController();
                  final ok = await showDialog<bool>(
                    context: context,
                    builder: (ctx) => AlertDialog(
                      title: const Text('New Service Type'),
                      content: TextField(controller: ctrl, decoration: const InputDecoration(labelText: 'Service Type Name')),
                      actions: [
                        TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                        ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
                      ],
                    ),
                  );
                  if (ok == true && ctrl.text.trim().isNotEmpty && context.mounted) {
                    try {
                      await state.createServiceType(ctrl.text.trim());
                    } catch (e) {
                      if (context.mounted) showAppErrorSnackBar(context, e);
                    }
                  }
                },
                icon: const Icon(Icons.add, size: 17),
                label: const Text('Add'),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Expanded(
            child: ListView.builder(
              itemCount: state.serviceTypes.length,
              itemBuilder: (_, idx) {
                final st = state.serviceTypes[idx];
                return Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    title: Text(st.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                    trailing: IconButton(
                      icon: const Icon(Icons.delete_outline, color: AppTheme.danger),
                      onPressed: () async {
                        try {
                          await state.deleteServiceType(st.id);
                        } catch (e) {
                          if (context.mounted) showAppErrorSnackBar(context, e);
                        }
                      },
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
