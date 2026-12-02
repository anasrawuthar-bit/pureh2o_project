import 'package:flutter/material.dart';

import '../core/app_error.dart';

class AppErrorNotice extends StatelessWidget {
  final Object error;
  final EdgeInsetsGeometry margin;

  const AppErrorNotice({
    super.key,
    required this.error,
    this.margin = EdgeInsets.zero,
  });

  @override
  Widget build(BuildContext context) {
    final info = AppErrorFormatter.describe(error);
    final accent = info.color;

    return Container(
      margin: margin,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.09),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: accent.withValues(alpha: 0.3)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(info.icon, color: accent, size: 18),
          const SizedBox(width: 9),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  info.title,
                  style: TextStyle(
                    color: accent,
                    fontSize: 12,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  info.message,
                  style: TextStyle(
                    color: accent,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w600,
                    height: 1.3,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

void showAppErrorSnackBar(BuildContext context, Object error) {
  final info = AppErrorFormatter.describe(error);
  ScaffoldMessenger.of(context).showSnackBar(
    SnackBar(
      backgroundColor: info.isInternetError ? const Color(0xFF9A3412) : const Color(0xFFB91C1C),
      behavior: SnackBarBehavior.floating,
      content: Row(
        children: [
          Icon(info.icon, color: Colors.white, size: 18),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              '${info.title}: ${info.message}',
              style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13),
            ),
          ),
        ],
      ),
    ),
  );
}

void showAppSuccessSnackBar(BuildContext context, String message) {
  ScaffoldMessenger.of(context).showSnackBar(
    SnackBar(
      backgroundColor: const Color(0xFF0F766E),
      behavior: SnackBarBehavior.floating,
      content: Row(
        children: [
          const Icon(Icons.check_circle_outline_rounded, color: Colors.white, size: 18),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              message,
              style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13),
            ),
          ),
        ],
      ),
    ),
  );
}
