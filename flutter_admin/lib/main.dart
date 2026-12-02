import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'core/app_theme.dart';
import 'providers/admin_state.dart';
import 'screens/login_screen.dart';
import 'screens/main_shell.dart';
import 'services/api_service.dart';
import 'services/cache_service.dart';
import 'services/notification_service.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final cache = CacheService();
  final api = ApiService(cache);
  final notifications = NotificationService();
  final state = AdminState(
    cache: cache,
    api: api,
    notificationsService: notifications,
  )..bootstrap();

  runApp(
    ChangeNotifierProvider.value(
      value: state,
      child: const PureH2oAdminApp(),
    ),
  );
}

class PureH2oAdminApp extends StatelessWidget {
  const PureH2oAdminApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Pure H2O Admin',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.lightTheme,
      home: Consumer<AdminState>(
        builder: (context, state, _) {
          if (!state.initialized) {
            return const Scaffold(
              body: Center(child: CircularProgressIndicator(color: AppTheme.oceanPrimary)),
            );
          }
          return state.isAuthenticated ? const MainShell() : const LoginScreen();
        },
      ),
    );
  }
}
