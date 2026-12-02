import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../core/app_theme.dart';
import '../providers/app_state.dart';
import '../widgets/connectivity_banner.dart';
import 'alerts_screen.dart';
import 'home_screen.dart';
import 'products_screen.dart';
import 'profile_screen.dart';

class MainShell extends StatefulWidget {
  const MainShell({super.key});

  @override
  State<MainShell> createState() => _MainShellState();
}

class _MainShellState extends State<MainShell> {
  static const _titles = ['Pure H2O', 'My Purifiers', 'Alerts', 'Profile'];

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();

    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Image.asset(
              'assets/images/app_logo.png',
              width: 28,
              height: 28,
              fit: BoxFit.contain,
            ),
            const SizedBox(width: 8),
            Text(
              _titles[state.selectedTab],
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 19),
            ),
          ],
        ),
        actions: [
          if (state.isSyncing)
            const Padding(
              padding: EdgeInsets.only(right: 14),
              child: SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.oceanPrimary),
              ),
            ),
        ],
      ),
      body: IndexedStack(
        index: state.selectedTab,
        children: const [
          HomeScreen(),
          ProductsScreen(),
          AlertsScreen(),
          ProfileScreen(),
        ],
      ),
      bottomNavigationBar: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const ConnectivityBanner(),
          NavigationBar(
            selectedIndex: state.selectedTab,
            onDestinationSelected: state.setTab,
            backgroundColor: Colors.white,
            indicatorColor: AppTheme.oceanSoft,
            destinations: [
              const NavigationDestination(
                icon: Icon(Icons.home_outlined),
                selectedIcon: Icon(Icons.home_rounded, color: AppTheme.oceanPrimary),
                label: 'Home',
              ),
              const NavigationDestination(
                icon: Icon(Icons.water_drop_outlined),
                selectedIcon: Icon(Icons.water_drop_rounded, color: AppTheme.oceanPrimary),
                label: 'Purifiers',
              ),
              NavigationDestination(
                icon: Badge(
                  isLabelVisible: state.unreadNotificationCount > 0,
                  label: Text('${state.unreadNotificationCount}'),
                  child: const Icon(Icons.notifications_outlined),
                ),
                selectedIcon: Badge(
                  isLabelVisible: state.unreadNotificationCount > 0,
                  label: Text('${state.unreadNotificationCount}'),
                  child: const Icon(Icons.notifications_rounded, color: AppTheme.oceanPrimary),
                ),
                label: 'Alerts',
              ),
              const NavigationDestination(
                icon: Icon(Icons.person_outline_rounded),
                selectedIcon: Icon(Icons.person_rounded, color: AppTheme.oceanPrimary),
                label: 'Profile',
              ),
            ],
          ),
        ],
      ),
    );
  }
}
