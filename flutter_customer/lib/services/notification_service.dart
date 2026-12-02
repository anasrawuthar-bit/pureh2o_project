import 'dart:io';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:package_info_plus/package_info_plus.dart';

import 'api_service.dart';

@pragma('vm:entry-point')
Future<void> firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  try {
    await Firebase.initializeApp();
  } catch (_) {}
}

class NotificationService {
  static const String channelId = 'pureh2o_updates';
  static const String fallbackChannelId = 'pureh2o_alerts';
  static const String channelName = 'Pure H2O Alerts';
  static const String channelDesc = 'Maintenance reminders, warranty & service updates';

  final FlutterLocalNotificationsPlugin _local = FlutterLocalNotificationsPlugin();
  final Set<String> _recentKeys = <String>{};
  bool _initialized = false;
  bool _firebaseReady = false;

  Future<void> initialize({
    required void Function(String? route) onNotificationTap,
    required void Function() onIncomingPush,
    required ApiService api,
  }) async {
    if (_initialized) return;
    _initialized = true;

    const androidSettings = AndroidInitializationSettings('@mipmap/ic_launcher');
    const initSettings = InitializationSettings(android: androidSettings);

    await _local.initialize(
      initSettings,
      onDidReceiveNotificationResponse: (details) {
        onNotificationTap(details.payload);
      },
    );

    final androidPlugin = _local
        .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();
    for (final id in [channelId, fallbackChannelId]) {
      await androidPlugin?.createNotificationChannel(
        AndroidNotificationChannel(
          id,
          channelName,
          description: channelDesc,
          importance: Importance.high,
          playSound: true,
          enableVibration: true,
        ),
      );
    }
    await androidPlugin?.requestNotificationsPermission();

    try {
      await Firebase.initializeApp();
      _firebaseReady = true;
      FirebaseMessaging.onBackgroundMessage(firebaseMessagingBackgroundHandler);

      final messaging = FirebaseMessaging.instance;
      await messaging.requestPermission(alert: true, badge: true, sound: true);

      FirebaseMessaging.onMessage.listen((RemoteMessage msg) {
        final title = msg.notification?.title ?? msg.data['title']?.toString() ?? 'Pure H2O Alert';
        final body = msg.notification?.body ?? msg.data['message']?.toString() ?? msg.data['body']?.toString() ?? '';
        final route = msg.data['redirect_url']?.toString() ?? 'alerts';
        final dedupe = msg.data['dedupe_key']?.toString() ??
            msg.data['notification_id']?.toString() ??
            '$title::$body';
        if (_recentKeys.add(dedupe)) {
          if (_recentKeys.length > 200) _recentKeys.remove(_recentKeys.first);
          if (body.isNotEmpty || title.isNotEmpty) {
            showLocalNotification(
              title: title,
              body: body,
              payload: route,
              id: dedupe.hashCode & 0x7fffffff,
            );
          }
        }
        onIncomingPush();
      });

      FirebaseMessaging.onMessageOpenedApp.listen((RemoteMessage msg) {
        final route = msg.data['redirect_url']?.toString() ?? 'alerts';
        onNotificationTap(route);
        onIncomingPush();
      });

      final initialMessage = await messaging.getInitialMessage();
      if (initialMessage != null) {
        final route = initialMessage.data['redirect_url']?.toString() ?? 'alerts';
        onNotificationTap(route);
      }

      messaging.onTokenRefresh.listen((token) {
        syncDeviceToken(api, explicitToken: token);
      });
    } catch (e) {
      debugPrint('Firebase setup skipped/failed: $e');
    }
  }

  Future<void> showLocalNotification({
    required String title,
    required String body,
    String? payload,
    int? id,
  }) async {
    const details = NotificationDetails(
      android: AndroidNotificationDetails(
        channelId,
        channelName,
        channelDescription: channelDesc,
        importance: Importance.high,
        priority: Priority.high,
        playSound: true,
        enableVibration: true,
      ),
    );
    await _local.show(
      id ?? DateTime.now().millisecondsSinceEpoch.remainder(100000),
      title,
      body,
      details,
      payload: payload,
    );
  }

  Future<void> syncDeviceToken(ApiService api, {String? explicitToken}) async {
    if (!_firebaseReady) return;
    try {
      final token = explicitToken ?? await FirebaseMessaging.instance.getToken();
      if (token == null || token.isEmpty) return;
      final pkg = await PackageInfo.fromPlatform();
      final deviceName = '${Platform.operatingSystem} ${Platform.operatingSystemVersion}';
      await api.registerDeviceToken(
        fcmToken: token,
        deviceName: deviceName.length > 80 ? deviceName.substring(0, 80) : deviceName,
        appVersion: pkg.version,
      );
    } catch (_) {
      // Safe to retry on next sync
    }
  }
}
