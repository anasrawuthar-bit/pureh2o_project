import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

class CacheService {
  static const String defaultServerUrl = 'https://pureh20.in/';
  static const String _keyServerUrl = 'admin_server_base_url';
  static const String _keyAuthToken = 'admin_auth_token';
  static const String _keyUsername = 'admin_username';
  static const String _keyDashboard = 'admin_cache_dashboard';
  static const String _keyClients = 'admin_cache_clients';
  static const String _keyProducts = 'admin_cache_products';
  static const String _keyServices = 'admin_cache_services';
  static const String _keyTechs = 'admin_cache_techs';
  static const String _keyNotifications = 'admin_cache_notifications';
  static const String _keyReports = 'admin_cache_reports';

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
    final saved = (await prefs).getString(_keyServerUrl);
    return (saved == null || saved.trim().isEmpty)
        ? defaultServerUrl
        : normalizeServerUrl(saved);
  }

  Future<void> setServerUrl(String url) async {
    await (await prefs).setString(_keyServerUrl, normalizeServerUrl(url));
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
    for (final k in [
      _keyAuthToken,
      _keyUsername,
      _keyDashboard,
      _keyClients,
      _keyProducts,
      _keyServices,
      _keyTechs,
      _keyNotifications,
      _keyReports,
    ]) {
      await p.remove(k);
    }
  }

  Future<void> saveJson(String key, dynamic data) async {
    await (await prefs).setString(key, jsonEncode(data));
  }

  Future<dynamic> readJson(String key) async {
    final raw = (await prefs).getString(key);
    if (raw == null || raw.isEmpty) return null;
    try {
      return jsonDecode(raw);
    } catch (_) {
      return null;
    }
  }

  Future<void> saveDashboard(Map<String, dynamic> data) => saveJson(_keyDashboard, data);
  Future<Map<String, dynamic>?> getDashboard() async {
    final d = await readJson(_keyDashboard);
    return d is Map<String, dynamic> ? d : null;
  }

  Future<void> saveClients(List<dynamic> list) => saveJson(_keyClients, list);
  Future<List<dynamic>?> getClients() async {
    final d = await readJson(_keyClients);
    return d is List ? d : null;
  }

  Future<void> saveProducts(List<dynamic> list) => saveJson(_keyProducts, list);
  Future<List<dynamic>?> getProducts() async {
    final d = await readJson(_keyProducts);
    return d is List ? d : null;
  }

  Future<void> saveServices(List<dynamic> list) => saveJson(_keyServices, list);
  Future<List<dynamic>?> getServices() async {
    final d = await readJson(_keyServices);
    return d is List ? d : null;
  }

  Future<void> saveTechnicians(List<dynamic> list) => saveJson(_keyTechs, list);
  Future<List<dynamic>?> getTechnicians() async {
    final d = await readJson(_keyTechs);
    return d is List ? d : null;
  }

  Future<void> saveNotifications(List<dynamic> list) => saveJson(_keyNotifications, list);
  Future<List<dynamic>?> getNotifications() async {
    final d = await readJson(_keyNotifications);
    return d is List ? d : null;
  }

  Future<void> saveReports(Map<String, dynamic> data) => saveJson(_keyReports, data);
  Future<Map<String, dynamic>?> getReports() async {
    final d = await readJson(_keyReports);
    return d is Map<String, dynamic> ? d : null;
  }
}
