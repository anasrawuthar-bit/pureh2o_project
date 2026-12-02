import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/admin_state.dart';

class ConnectivityBanner extends StatelessWidget {
  const ConnectivityBanner({super.key});

  @override
  Widget build(BuildContext context) {
    final banner = context.select<AdminState, ConnectivityBannerState>(
      (s) => s.connectivityBanner,
    );

    final visible = banner != ConnectivityBannerState.hidden;
    final isOffline = banner == ConnectivityBannerState.offline;

    return AnimatedSize(
      duration: const Duration(milliseconds: 220),
      curve: Curves.easeOutCubic,
      alignment: Alignment.bottomCenter,
      child: visible
          ? Container(
              key: Key(isOffline ? 'admin_connectivity_offline' : 'admin_connectivity_online'),
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 5),
              color: isOffline ? const Color(0xFFB91C1C) : const Color(0xFF15803D),
              child: SafeArea(
                top: false,
                bottom: false,
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(
                      isOffline ? Icons.wifi_off_rounded : Icons.wifi_rounded,
                      size: 13,
                      color: Colors.white,
                    ),
                    const SizedBox(width: 6),
                    Text(
                      isOffline ? 'Offline' : 'Online',
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 11.5,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 0.2,
                      ),
                    ),
                  ],
                ),
              ),
            )
          : const SizedBox.shrink(),
    );
  }
}
