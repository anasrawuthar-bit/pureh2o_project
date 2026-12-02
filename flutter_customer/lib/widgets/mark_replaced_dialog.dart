import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../providers/app_state.dart';
import 'app_error_notice.dart';

Future<void> showMarkReplacedDialog(
  BuildContext context, {
  required int clientProductId,
  required int spareId,
  required String spareName,
  required String productName,
}) async {
  final noteCtrl = TextEditingController();
  DateTime selectedDate = DateTime.now();
  bool submitting = false;
  Object? errorObject;

  await showDialog<void>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setState) => AlertDialog(
        title: Text('Mark "$spareName" Replaced'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                productName,
                style: const TextStyle(
                  color: AppTheme.muted,
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: noteCtrl,
                decoration: const InputDecoration(
                  labelText: 'Technician / Company Name',
                  hintText: 'e.g. Pure H2O Technician / Self',
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 6,
                children: [
                  ActionChip(
                    label: const Text('Pure H2O Technician', style: TextStyle(fontSize: 11.5)),
                    onPressed: () => setState(() => noteCtrl.text = 'Pure H2O Technician'),
                  ),
                  ActionChip(
                    label: const Text('Self Replaced', style: TextStyle(fontSize: 11.5)),
                    onPressed: () => setState(() => noteCtrl.text = 'Self Replaced'),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: submitting
                    ? null
                    : () async {
                        final picked = await showDatePicker(
                          context: ctx,
                          initialDate: selectedDate,
                          firstDate: DateTime(2020),
                          lastDate: DateTime.now(),
                        );
                        if (picked != null) {
                          setState(() => selectedDate = picked);
                        }
                      },
                icon: const Icon(Icons.calendar_today_rounded, size: 16),
                label: Text('Replaced on: ${DateFormat('yyyy-MM-dd').format(selectedDate)}'),
              ),
              if (errorObject != null) ...[
                const SizedBox(height: 10),
                AppErrorNotice(error: errorObject!),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: submitting ? null : () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: submitting
                ? null
                : () async {
                    final note = noteCtrl.text.trim();
                    if (note.isEmpty) {
                      setState(() => errorObject = 'Please enter technician or company name.');
                      return;
                    }
                    setState(() {
                      submitting = true;
                      errorObject = null;
                    });
                    try {
                      final msg = await context.read<AppState>().markSpareReplaced(
                            clientProductId: clientProductId,
                            spareId: spareId,
                            note: note,
                            replacementDate: DateFormat('yyyy-MM-dd').format(selectedDate),
                          );
                      if (ctx.mounted) Navigator.pop(ctx);
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(content: Text(msg)),
                        );
                      }
                    } catch (e) {
                      setState(() {
                        submitting = false;
                        errorObject = e;
                      });
                    }
                  },
            style: ElevatedButton.styleFrom(minimumSize: const Size(120, 42)),
            child: submitting
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                  )
                : const Text('Confirm'),
          ),
        ],
      ),
    ),
  );
}
