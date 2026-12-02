import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

class CacheService {
  static const String defaultServerUrl = 'https://pureh20.in/';
  static const String _keyServerUrl = 'server_base_url';
  static const String _keyAuthToken = 'auth_token';
  static const String _keyUsername = 'username';
  static const String _keyDashboard = 'cache_dashboard';
  static const String _keyNotifications = 'cache_notifications';
  static const String _keyProfile = 'cache_profile';
  static const String _keySupport = 'cache_support';
  static const String _keySparesPrefix = 'cache_spares_';
  static const String _keyLastSynced = 'cache_last_synced';

  SharedPreferences? _prefs;

  Future<SharedPreferences> get prefs async {
    _prefs ??= await SharedPreferences.getInstance();
    return _prefs!;
  }

  static String normalizeServerUrl(String url) {
    final cleaned = url.trim();
    if (cleaned.isEmpty) return defaultServerUrl;
    final lower = cleaned.toLowerCase();
    String withScheme;
    if (lower.startsWith('http://') || lower.startsWith('https://')) {
      withScheme = cleaned;
    } else {
      final host = cleaned.split('/').first.split(':').first.toLowerCase();
      final isLocal = host == 'localhost' ||
          host.startsWith('127.') ||
          host.startsWith('10.') ||
          host.startsWith('192.168.');
      withScheme = isLocal ? 'http://$cleaned' : 'https://$cleaned';
    }
    return withScheme.endsWith('/') ? withScheme : '$withScheme/';
  }

  Future<String> getServerUrl() async {
    final p = await prefs;
    final saved = p.getString(_keyServerUrl);
    return (saved == null || saved.trim().isEmpty)
        ? defaultServerUrl
        : normalizeServerUrl(saved);
  }

  Future<void> setServerUrl(String url) async {
    final p = await prefs;
    await p.setString(_keyServerUrl, normalizeServerUrl(url));
  }

  Future<String?> getToken() async => (await prefs).getString(_keyAuthToken);
  Future<String?> getUsername() async => (await prefs).getString(_keyUsername);

  Future<void> saveSession(String token, String username) async {
    final p = await prefs;
    await p.setString(_keyAuthToken, token);
    await p.setString(_keyUsername, username);
  }

  Future<void> clearSession() async {
    final p = await prefs;
    await p.remove(_keyAuthToken);
    await p.remove(_keyUsername);
    await p.remove(_keyDashboard);
    await p.remove(_keyNotifications);
    await p.remove(_keyProfile);
    await p.remove(_keyLastSynced);
    for (final k in p.getKeys().where((k) => k.startsWith(_keySparesPrefix)).toList()) {
      await p.remove(k);
    }
  }

  Future<void> saveJson(String key, dynamic data) async {
    final p = await prefs;
    await p.setString(key, jsonEncode(data));
  }

  Future<dynamic> readJson(String key) async {
    final p = await prefs;
    final raw = p.getString(key);
    if (raw == null || raw.isEmpty) return null;
    try {
      return jsonDecode(raw);
    } catch (_) {
      return null;
    }
  }

  Future<void> saveDashboard(Map<String, dynamic> data) async {
    await saveJson(_keyDashboard, data);
    await (await prefs).setString(_keyLastSynced, DateTime.now().toIso8601String());
  }

  Future<Map<String, dynamic>?> getDashboard() async {
    final data = await readJson(_keyDashboard);
    return data is Map<String, dynamic> ? data : null;
  }

  Future<void> saveNotifications(List<dynamic> items) => saveJson(_keyNotifications, items);
  Future<List<dynamic>?> getNotifications() async {
    final data = await readJson(_keyNotifications);
    return data is List ? data : null;
  }

  Future<void> saveProfile(Map<String, dynamic> data) => saveJson(_keyProfile, data);
  Future<Map<String, dynamic>?> getProfile() async {
    final data = await readJson(_keyProfile);
    return data is Map<String, dynamic> ? data : null;
  }

  Future<void> saveSupport(Map<String, dynamic> data) => saveJson(_keySupport, data);
  Future<Map<String, dynamic>?> getSupport() async {
    final data = await readJson(_keySupport);
    return data is Map<String, dynamic> ? data : null;
  }

  Future<void> saveProductSpares(int clientProductId, List<dynamic> items) =>
      saveJson('$_keySparesPrefix$clientProductId', items);

  Future<List<dynamic>?> getProductSpares(int clientProductId) async {
    final data = await readJson('$_keySparesPrefix$clientProductId');
    return data is List ? data : null;
  }

  Future<DateTime?> getLastSynced() async {
    final raw = (await prefs).getString(_keyLastSynced);
    return raw == null ? null : DateTime.tryParse(raw);
  }
}
