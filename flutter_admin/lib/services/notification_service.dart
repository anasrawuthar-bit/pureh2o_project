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
  static const String fallbackChannelId = 'pureh2o_admin_alerts';
  static const String channelName = 'Pure H2O Admin Alerts';
  static const String channelDesc = 'Customer requests, spare replacements, and admin alerts';

  final FlutterLocalNotificationsPlugin _local = FlutterLocalNotificationsPlugin();
  final Set<String> _recentKeys = <String>{};
  bool _initialized = false;
  bool _firebaseReady = false;

  Future<void> initialize({
    required void Function() onNotificationTap,
    required void Function() onIncomingPush,
    required ApiService api,
  }) async {
    if (_initialized) return;
    _initialized = true;

    const androidSettings = AndroidInitializationSettings('@mipmap/ic_launcher');
    await _local.initialize(
      const InitializationSettings(android: androidSettings),
      onDidReceiveNotificationResponse: (_) => onNotificationTap(),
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
        final title = msg.notification?.title ?? msg.data['title']?.toString() ?? 'Pure H2O Admin';
        final body = msg.notification?.body ?? msg.data['message']?.toString() ?? msg.data['body']?.toString() ?? '';
        final dedupe = msg.data['dedupe_key']?.toString() ??
            msg.data['notification_id']?.toString() ??
            '$title::$body';
        if (_recentKeys.add(dedupe)) {
          if (_recentKeys.length > 200) _recentKeys.remove(_recentKeys.first);
          if (body.isNotEmpty || title.isNotEmpty) {
            showLocalNotification(
              title: title,
              body: body,
              id: dedupe.hashCode & 0x7fffffff,
            );
          }
        }
        onIncomingPush();
      });

      FirebaseMessaging.onMessageOpenedApp.listen((_) {
        onNotificationTap();
        onIncomingPush();
      });

      final initial = await messaging.getInitialMessage();
      if (initial != null) onNotificationTap();

      messaging.onTokenRefresh.listen((token) {
        syncDeviceToken(api, explicitToken: token);
      });
    } catch (e) {
      debugPrint('Firebase admin setup skipped: $e');
    }
  }

  Future<void> showLocalNotification({required String title, required String body, int? id}) async {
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
    } catch (_) {}
  }
}
