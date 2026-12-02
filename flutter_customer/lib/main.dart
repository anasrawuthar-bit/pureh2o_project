import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'core/app_theme.dart';
import 'providers/app_state.dart';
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
  final appState = AppState(
    cache: cache,
    api: api,
    notificationsService: notifications,
  )..bootstrap();

  runApp(
    ChangeNotifierProvider.value(
      value: appState,
      child: const PureH2oCustomerApp(),
    ),
  );
}

class PureH2oCustomerApp extends StatelessWidget {
  const PureH2oCustomerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Pure H2O',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.lightTheme,
      home: Consumer<AppState>(
        builder: (context, state, _) {
          if (!state.initialized) {
            return const Scaffold(
              body: Center(
                child: CircularProgressIndicator(color: AppTheme.oceanPrimary),
              ),
            );
          }
          return state.isAuthenticated ? const MainShell() : const LoginScreen();
        },
      ),
    );
  }
}
