import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/app_theme.dart';
import '../models/admin_models.dart';
import '../providers/admin_state.dart';
import '../widgets/app_error_notice.dart';
import '../widgets/product_avatar.dart';

class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key});

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> {
  int _segment = 0; // 0: Assigned Products Report, 1: Service & Technician Report

  // Assigned Products Report state
  final _assignSearchCtrl = TextEditingController();
  String _assignStatus = 'active';
  int? _assignProductId;
  String _assignStart = '';
  String _assignEnd = '';
  bool _loadingAssign = false;
  Object? _assignError;

  // Service & Technician Report state
  final _srvSearchCtrl = TextEditingController();
  String _srvPreset = 'this_month';
  int? _srvTechId;
  String _srvStatus = '';
  String _srvPayment = '';
  String _srvStart = '';
  String _srvEnd = '';
  bool _loadingSrv = false;
  Object? _srvError;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _loadAssigned();
      _loadServices();
    });
  }

  @override
  void dispose() {
    _assignSearchCtrl.dispose();
    _srvSearchCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadAssigned() async {
    setState(() {
      _loadingAssign = true;
      _assignError = null;
    });
    try {
      await context.read<AdminState>().loadReports(
            q: _assignSearchCtrl.text.trim(),
            status: _assignStatus,
            productId: _assignProductId,
            startDate: _assignStart,
            endDate: _assignEnd,
          );
    } catch (e) {
      if (mounted) setState(() => _assignError = e);
    } finally {
      if (mounted) setState(() => _loadingAssign = false);
    }
  }

  Future<void> _loadServices() async {
    setState(() {
      _loadingSrv = true;
      _srvError = null;
    });
    try {
      await context.read<AdminState>().loadServiceReports(
            preset: _srvPreset,
            startDate: _srvStart,
            endDate: _srvEnd,
            technicianId: _srvTechId,
            status: _srvStatus,
            paymentStatus: _srvPayment,
            q: _srvSearchCtrl.text.trim(),
          );
    } catch (e) {
      if (mounted) setState(() => _srvError = e);
    } finally {
      if (mounted) setState(() => _loadingSrv = false);
    }
  }

  Future<String?> _pickDate(String current) async {
    final now = DateTime.now();
    final initial = DateTime.tryParse(current) ?? now;
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(2020),
      lastDate: DateTime(2035),
    );
    if (picked == null) return null;
    return '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AdminState>();

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(14, 10, 14, 4),
          child: SegmentedButton<int>(
            segments: const [
              ButtonSegment(
                value: 0,
                icon: Icon(Icons.inventory_2_outlined, size: 18),
                label: Text('Assigned Products'),
              ),
              ButtonSegment(
                value: 1,
                icon: Icon(Icons.engineering_outlined, size: 18),
                label: Text('Service & Technicians'),
              ),
            ],
            selected: {_segment},
            onSelectionChanged: (val) => setState(() => _segment = val.first),
          ),
        ),
        Expanded(
          child: _segment == 0
              ? _buildAssignedReport(state)
              : _buildServiceReport(state),
        ),
      ],
    );
  }

  Widget _buildAssignedReport(AdminState state) {
    final rep = state.reports;
    final products = rep?.productsFilter ??
        state.products
            .map((p) => ProductFilterOption(id: p.id, name: p.name))
            .toList();

    return RefreshIndicator(
      onRefresh: _loadAssigned,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  TextField(
                    controller: _assignSearchCtrl,
                    onSubmitted: (_) => _loadAssigned(),
                    decoration: InputDecoration(
                      hintText: 'Search client, phone, product, location...',
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: IconButton(
                        icon: const Icon(Icons.arrow_forward_rounded),
                        onPressed: _loadAssigned,
                      ),
                    ),
                  ),
                  const SizedBox(height: 10),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        for (final entry in {
                          'active': 'Active',
                          'inactive': 'Inactive',
                          'all': 'All',
                        }.entries)
                          Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: ChoiceChip(
                              label: Text(entry.value),
                              selected: _assignStatus == entry.key,
                              onSelected: (_) {
                                setState(() => _assignStatus = entry.key);
                                _loadAssigned();
                              },
                            ),
                          ),
                        const SizedBox(width: 4),
                        ActionChip(
                          avatar: const Icon(Icons.date_range_rounded, size: 16),
                          label: Text(
                            _assignStart.isEmpty && _assignEnd.isEmpty
                                ? 'Date Range'
                                : '${_assignStart.isEmpty ? '...' : _assignStart} → ${_assignEnd.isEmpty ? '...' : _assignEnd}',
                          ),
                          onPressed: () async {
                            final start = await _pickDate(_assignStart);
                            if (start == null || !mounted) return;
                            final end = await _pickDate(_assignEnd.isEmpty ? start : _assignEnd);
                            setState(() {
                              _assignStart = start;
                              _assignEnd = end ?? '';
                            });
                            _loadAssigned();
                          },
                        ),
                        if (_assignStart.isNotEmpty || _assignEnd.isNotEmpty) ...[
                          const SizedBox(width: 6),
                          ActionChip(
                            label: const Text('Clear Dates'),
                            onPressed: () {
                              setState(() {
                                _assignStart = '';
                                _assignEnd = '';
                              });
                              _loadAssigned();
                            },
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (products.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    DropdownButtonFormField<int?>(
                      initialValue: _assignProductId,
                      decoration: const InputDecoration(
                        labelText: 'Filter by Purifier Model',
                        contentPadding: EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                      ),
                      items: [
                        const DropdownMenuItem<int?>(value: null, child: Text('All Purifier Models')),
                        ...products.map((p) => DropdownMenuItem<int?>(
                              value: p.id,
                              child: Text(p.name, overflow: TextOverflow.ellipsis),
                            )),
                      ],
                      onChanged: (v) {
                        setState(() => _assignProductId = v);
                        _loadAssigned();
                      },
                    ),
                  ],
                ],
              ),
            ),
          ),
          if (_assignError != null) ...[
            const SizedBox(height: 10),
            AppErrorNotice(error: _assignError!),
          ],
          if (_loadingAssign && rep == null) ...[
            const SizedBox(height: 40),
            const Center(child: CircularProgressIndicator()),
          ] else if (rep != null) ...[
            const SizedBox(height: 12),
            Row(
              children: [
                _MetricCard(
                  label: 'Clients',
                  value: '${rep.totalClients}',
                  color: AppTheme.oceanPrimary,
                ),
                const SizedBox(width: 8),
                _MetricCard(
                  label: 'Active Units',
                  value: '${rep.activeAssignments}',
                  color: AppTheme.success,
                ),
                const SizedBox(width: 8),
                _MetricCard(
                  label: 'Filtered',
                  value: '${rep.filteredCount}',
                  color: AppTheme.oceanDeep,
                ),
              ],
            ),
            if (rep.partsSalesItems.isNotEmpty) ...[
              const SizedBox(height: 14),
              const Text(
                'Top Spares & Filter Replacements',
                style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
              ),
              const SizedBox(height: 8),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    children: rep.partsSalesItems.map((p) {
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                p.spareName,
                                style: const TextStyle(fontWeight: FontWeight.w600),
                              ),
                            ),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
                              decoration: BoxDecoration(
                                color: AppTheme.oceanSoft,
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Text(
                                '${p.count} units',
                                style: const TextStyle(
                                  color: AppTheme.oceanDeep,
                                  fontWeight: FontWeight.w800,
                                  fontSize: 12,
                                ),
                              ),
                            ),
                          ],
                        ),
                      );
                    }).toList(),
                  ),
                ),
              ),
            ],
            const SizedBox(height: 14),
            Text(
              'Assigned Product Installations (${rep.assignments.length})',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
            ),
            const SizedBox(height: 8),
            if (rep.assignments.isEmpty)
              const Card(
                child: Padding(
                  padding: EdgeInsets.all(20),
                  child: Text(
                    'No assigned products match these filters.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppTheme.muted),
                  ),
                ),
              )
            else
              ...rep.assignments.map((row) {
                return Card(
                  margin: const EdgeInsets.only(bottom: 10),
                  child: ListTile(
                    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                    leading: ProductPhotoThumb(
                      serverUrl: state.serverUrl,
                      rawImageUrl: row.productImage,
                      size: 50,
                      radius: 12,
                    ),
                    title: Text(
                      '${row.clientName} · ${row.productName}',
                      style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14.5),
                    ),
                    subtitle: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (row.installationLabel.isNotEmpty || row.usageLocation.isNotEmpty)
                          Text(
                            [row.installationLabel, row.usageLocation]
                                .where((e) => e.isNotEmpty)
                                .join(' · '),
                            style: const TextStyle(fontSize: 12.5, color: AppTheme.oceanDeep),
                          ),
                        Text(
                          'Assigned: ${row.assignedDate.isNotEmpty ? row.assignedDate : '—'}'
                          '${row.warrantyStatus.isNotEmpty ? ' · Warranty: ${row.warrantyStatus}' : ''}',
                          style: const TextStyle(fontSize: 12, color: AppTheme.muted),
                        ),
                        if (row.installationAddress.isNotEmpty)
                          Text(
                            row.installationAddress,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontSize: 11.5, color: AppTheme.muted),
                          ),
                      ],
                    ),
                    trailing: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: (row.isActive ? AppTheme.success : AppTheme.danger)
                            .withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Text(
                        row.isActive ? 'Active' : 'Inactive',
                        style: TextStyle(
                          color: row.isActive ? AppTheme.success : AppTheme.danger,
                          fontSize: 11,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ),
                );
              }),
          ],
        ],
      ),
    );
  }

  Widget _buildServiceReport(AdminState state) {
    final srv = state.serviceReport;

    return RefreshIndicator(
      onRefresh: _loadServices,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        for (final entry in {
                          'this_month': 'This Month',
                          'last_month': 'Last Month',
                          'last_30': 'Last 30 Days',
                          'all': 'All Time',
                        }.entries)
                          Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: ChoiceChip(
                              label: Text(entry.value),
                              selected: _srvPreset == entry.key && _srvStart.isEmpty,
                              onSelected: (_) {
                                setState(() {
                                  _srvPreset = entry.key;
                                  _srvStart = '';
                                  _srvEnd = '';
                                });
                                _loadServices();
                              },
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: DropdownButtonFormField<int?>(
                          initialValue: _srvTechId,
                          decoration: const InputDecoration(
                            labelText: 'Technician',
                            contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                          ),
                          items: [
                            const DropdownMenuItem<int?>(value: null, child: Text('All Technicians')),
                            ...state.technicians.map(
                              (t) => DropdownMenuItem<int?>(
                                value: t.id,
                                child: Text(t.name, overflow: TextOverflow.ellipsis),
                              ),
                            ),
                          ],
                          onChanged: (v) {
                            setState(() => _srvTechId = v);
                            _loadServices();
                          },
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          initialValue: _srvPayment,
                          decoration: const InputDecoration(
                            labelText: 'Payment',
                            contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                          ),
                          items: const [
                            DropdownMenuItem(value: '', child: Text('All Payments')),
                            DropdownMenuItem(value: 'paid', child: Text('Paid')),
                            DropdownMenuItem(value: 'pending', child: Text('Pending')),
                            DropdownMenuItem(value: 'waived', child: Text('Waived')),
                          ],
                          onChanged: (v) {
                            setState(() => _srvPayment = v ?? '');
                            _loadServices();
                          },
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: _srvSearchCtrl,
                    onSubmitted: (_) => _loadServices(),
                    decoration: InputDecoration(
                      hintText: 'Search client, machine, service type...',
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: IconButton(
                        icon: const Icon(Icons.arrow_forward_rounded),
                        onPressed: _loadServices,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          if (_srvError != null) ...[
            const SizedBox(height: 10),
            AppErrorNotice(error: _srvError!),
          ],
          if (_loadingSrv && srv == null) ...[
            const SizedBox(height: 40),
            const Center(child: CircularProgressIndicator()),
          ] else if (srv != null) ...[
            const SizedBox(height: 12),
            Row(
              children: [
                _MetricCard(
                  label: 'Total Jobs',
                  value: '${srv.totalJobs}',
                  color: AppTheme.oceanPrimary,
                ),
                const SizedBox(width: 8),
                _MetricCard(
                  label: 'Completed',
                  value: '${srv.completedJobs} (${srv.completionRate.toStringAsFixed(0)}%)',
                  color: AppTheme.success,
                ),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                _MetricCard(
                  label: 'Total Billed',
                  value: '₹${srv.totalRevenue.toStringAsFixed(0)}',
                  color: AppTheme.oceanDeep,
                ),
                const SizedBox(width: 8),
                _MetricCard(
                  label: 'Collected',
                  value: '₹${srv.paidRevenue.toStringAsFixed(0)}',
                  color: AppTheme.oceanGreen,
                ),
                const SizedBox(width: 8),
                _MetricCard(
                  label: 'Pending Due',
                  value: '₹${srv.pendingRevenue.toStringAsFixed(0)}',
                  color: AppTheme.warning,
                ),
              ],
            ),
            const SizedBox(height: 14),
            Text(
              'Technician Performance (${srv.technicianMetrics.length})',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
            ),
            const SizedBox(height: 8),
            if (srv.technicianMetrics.isEmpty)
              const Card(
                child: Padding(
                  padding: EdgeInsets.all(18),
                  child: Text(
                    'No technician records found in this period.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppTheme.muted),
                  ),
                ),
              )
            else
              ...srv.technicianMetrics.map((t) {
                return Card(
                  margin: const EdgeInsets.only(bottom: 10),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            CircleAvatar(
                              backgroundColor: AppTheme.oceanSoft,
                              child: const Icon(Icons.engineering_rounded, color: AppTheme.oceanPrimary),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    t.name,
                                    style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                                  ),
                                  Text(
                                    t.phone.isNotEmpty ? t.phone : (t.isActive ? 'Active Technician' : 'Inactive'),
                                    style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                                  ),
                                ],
                              ),
                            ),
                            if (t.phone.isNotEmpty)
                              IconButton(
                                tooltip: 'Call technician',
                                icon: const Icon(Icons.call_rounded, color: AppTheme.oceanPrimary),
                                onPressed: () => launchUrl(
                                  Uri.parse('tel:${t.phone}'),
                                  mode: LaunchMode.externalApplication,
                                ),
                              ),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                              decoration: BoxDecoration(
                                color: AppTheme.oceanSoft,
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Text(
                                '${t.completionRate.toStringAsFixed(0)}% done',
                                style: const TextStyle(
                                  color: AppTheme.oceanDeep,
                                  fontWeight: FontWeight.w800,
                                  fontSize: 11.5,
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 10),
                        LinearProgressIndicator(
                          value: (t.completionRate / 100).clamp(0.0, 1.0),
                          minHeight: 6,
                          borderRadius: BorderRadius.circular(99),
                          backgroundColor: AppTheme.border,
                          color: AppTheme.oceanGreen,
                        ),
                        const SizedBox(height: 10),
                        Wrap(
                          spacing: 12,
                          runSpacing: 6,
                          children: [
                            Text('Total: ${t.totalJobs}', style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700)),
                            Text('Completed: ${t.completedJobs}', style: const TextStyle(fontSize: 12.5, color: AppTheme.success, fontWeight: FontWeight.w700)),
                            Text('Active: ${t.inProgressJobs + t.pendingJobs}', style: const TextStyle(fontSize: 12.5, color: AppTheme.warning, fontWeight: FontWeight.w700)),
                            Text('Collected: ₹${t.paidRevenue.toStringAsFixed(0)}', style: const TextStyle(fontSize: 12.5, color: AppTheme.oceanDeep, fontWeight: FontWeight.w700)),
                            if (t.pendingRevenue > 0)
                              Text('Due: ₹${t.pendingRevenue.toStringAsFixed(0)}', style: const TextStyle(fontSize: 12.5, color: AppTheme.danger, fontWeight: FontWeight.w700)),
                          ],
                        ),
                      ],
                    ),
                  ),
                );
              }),
            if (srv.serviceTypeBreakdown.isNotEmpty) ...[
              const SizedBox(height: 10),
              const Text(
                'Service Type Breakdown',
                style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
              ),
              const SizedBox(height: 8),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    children: srv.serviceTypeBreakdown.map((item) {
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(item.serviceType, style: const TextStyle(fontWeight: FontWeight.w600)),
                            ),
                            Text('${item.count} jobs', style: const TextStyle(color: AppTheme.muted, fontSize: 12.5)),
                            const SizedBox(width: 10),
                            Text(
                              '₹${item.revenue.toStringAsFixed(0)}',
                              style: const TextStyle(fontWeight: FontWeight.w800, color: AppTheme.oceanDeep),
                            ),
                          ],
                        ),
                      );
                    }).toList(),
                  ),
                ),
              ),
            ],
            if (srv.records.isNotEmpty) ...[
              const SizedBox(height: 14),
              Text(
                'Job History (${srv.records.length})',
                style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
              ),
              const SizedBox(height: 8),
              ...srv.records.map((r) {
                return Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    title: Text(
                      '${r.displayServiceType} · ${r.clientName}',
                      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                    ),
                    subtitle: Text(
                      '${r.machineName.isNotEmpty ? '${r.machineName} · ' : ''}'
                      '${r.technicianName.isNotEmpty ? r.technicianName : 'Unassigned'} · ${r.scheduledDate}',
                      style: const TextStyle(fontSize: 12, color: AppTheme.muted),
                    ),
                    trailing: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          '₹${r.amount.toStringAsFixed(0)}',
                          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5),
                        ),
                        Text(
                          r.statusDisplay,
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                            color: r.status == 'completed'
                                ? AppTheme.success
                                : r.status == 'cancelled'
                                    ? AppTheme.danger
                                    : AppTheme.warning,
                          ),
                        ),
                      ],
                    ),
                  ),
                );
              }),
            ],
          ],
        ],
      ),
    );
  }
}

class _MetricCard extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _MetricCard({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: Card(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                value,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: color),
              ),
              const SizedBox(height: 2),
              Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 11.5, color: AppTheme.muted, fontWeight: FontWeight.w600),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
