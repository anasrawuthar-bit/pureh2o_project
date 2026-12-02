import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../core/app_error.dart';
import 'cache_service.dart';

export '../core/app_error.dart' show ApiException;

class ApiService {
  final CacheService cache;
  final http.Client _client;

  ApiService(this.cache, {http.Client? client})
      : _client = client ?? http.Client();

  Future<String> get baseUrl async => cache.getServerUrl();

  Future<Uri> _uri(String path) async {
    final base = await baseUrl;
    final cleanPath = path.startsWith('/') ? path.substring(1) : path;
    return Uri.parse('$base$cleanPath');
  }

  Future<String> resolveUrl(String maybeRelative) async {
    final raw = maybeRelative.trim();
    if (raw.isEmpty) return '';
    if (raw.startsWith('http://') || raw.startsWith('https://')) return raw;
    final base = await baseUrl;
    final clean = raw.startsWith('/') ? raw.substring(1) : raw;
    return '$base$clean';
  }

  Future<Map<String, String>> _headers({bool withAuth = true}) async {
    final headers = <String, String>{
      'Accept': 'application/json',
      'Content-Type': 'application/json',
    };
    if (withAuth) {
      final token = await cache.getToken();
      if (token != null && token.isNotEmpty) {
        headers['Authorization'] = 'Token $token';
      }
    }
    return headers;
  }

  dynamic _decodeBody(http.Response response) {
    if (response.body.isEmpty) return <String, dynamic>{};
    try {
      return jsonDecode(utf8.decode(response.bodyBytes));
    } catch (_) {
      return <String, dynamic>{};
    }
  }

  String _extractError(dynamic body, int statusCode) {
    if (body is Map) {
      for (final key in ['detail', 'message', 'error', 'non_field_errors', 'phone', 'username']) {
        final v = body[key];
        if (v is List && v.isNotEmpty) return v.first.toString();
        if (v != null && v.toString().trim().isNotEmpty) return v.toString().trim();
      }
      for (final entry in body.entries) {
        final v = entry.value;
        if (v is List && v.isNotEmpty) return v.first.toString();
        if (v != null && v.toString().trim().isNotEmpty) return v.toString().trim();
      }
    }
    if (statusCode == 401 || statusCode == 403) {
      return 'Your session expired or access was denied. Please sign in again.';
    }
    if (statusCode >= 500) {
      return 'Our server is temporarily unavailable. Please try again shortly.';
    }
    return 'Request could not be completed (code $statusCode).';
  }

  Future<dynamic> _executeRequest(Future<http.Response> Function() run) async {
    try {
      final res = await run().timeout(const Duration(seconds: 15));
      final body = _decodeBody(res);
      if (res.statusCode >= 200 && res.statusCode < 300) return body;
      throw ApiException(
        _extractError(body, res.statusCode),
        statusCode: res.statusCode,
        kind: res.statusCode >= 500 ? AppErrorKind.server : AppErrorKind.validation,
      );
    } on ApiException {
      rethrow;
    } on TimeoutException {
      throw ApiException(
        'Connection timed out. Please check your internet connection and try again.',
        kind: AppErrorKind.internet,
      );
    } on SocketException {
      throw ApiException(
        'No internet connection or server unreachable. Check your Wi-Fi or mobile data.',
        kind: AppErrorKind.internet,
      );
    } on HandshakeException {
      throw ApiException(
        'Secure connection failed. Please check your internet connection and try again.',
        kind: AppErrorKind.internet,
      );
    } on http.ClientException {
      throw ApiException(
        'Unable to reach Pure H2O servers. Check your internet connection and try again.',
        kind: AppErrorKind.internet,
      );
    } on FormatException {
      throw ApiException(
        'Invalid response from server. Please try again.',
        kind: AppErrorKind.server,
      );
    }
  }

  Future<dynamic> _get(String path, {bool withAuth = true}) async {
    final uri = await _uri(path);
    final headers = await _headers(withAuth: withAuth);
    return _executeRequest(() => _client.get(uri, headers: headers));
  }

  Future<dynamic> _post(
    String path,
    Map<String, dynamic> payload, {
    bool withAuth = true,
  }) async {
    final uri = await _uri(path);
    final headers = await _headers(withAuth: withAuth);
    final encoded = jsonEncode(payload);
    return _executeRequest(() => _client.post(uri, headers: headers, body: encoded));
  }

  Future<dynamic> _put(String path, Map<String, dynamic> payload) async {
    final uri = await _uri(path);
    final headers = await _headers();
    final encoded = jsonEncode(payload);
    return _executeRequest(() => _client.put(uri, headers: headers, body: encoded));
  }

  Future<dynamic> _delete(String path) async {
    final uri = await _uri(path);
    final headers = await _headers();
    return _executeRequest(() => _client.delete(uri, headers: headers));
  }

  Future<Map<String, dynamic>> loginWithPhone(String phoneOrUsername) async {
    final data = await _post(
      'api/auth/customer-login/',
      {'phone': phoneOrUsername, 'username': phoneOrUsername},
      withAuth: false,
    );
    return Map<String, dynamic>.from(data as Map);
  }

  Future<Map<String, dynamic>> registerClient({
    required String username,
    required String phone,
    String email = '',
    String address = '',
    String location = '',
  }) async {
    final data = await _post(
      'api/auth/register/',
      {
        'username': username,
        'phone': phone,
        'email': email,
        'address': address,
        'location': location,
      },
      withAuth: false,
    );
    return Map<String, dynamic>.from(data as Map);
  }

  Future<Map<String, dynamic>> fetchDashboard() async {
    final data = await _get('api/auth/dashboard/');
    return Map<String, dynamic>.from(data as Map);
  }

  Future<List<dynamic>> fetchProductSpares(int clientProductId) async {
    final data = await _get('api/client-products/$clientProductId/maintenance_info/');
    if (data is Map && data['spare_info'] is List) {
      return List<dynamic>.from(data['spare_info'] as List);
    }
    return const [];
  }

  Future<List<dynamic>> fetchSpareHistory(int clientProductId, int spareId) async {
    final data = await _get('api/client-products/$clientProductId/spares/$spareId/history/');
    if (data is List) {
      return List<dynamic>.from(data);
    }
    return const [];
  }

  Future<Map<String, dynamic>> markSpareReplaced({
    required int clientProductId,
    required int spareId,
    required String note,
    String? replacementDate,
  }) async {
    final payload = <String, dynamic>{
      'action': 'accept',
      'note': note,
    };
    if (replacementDate != null && replacementDate.isNotEmpty) {
      payload['replacement_date'] = replacementDate;
    }
    final data = await _post(
      'api/client-products/$clientProductId/spares/$spareId/respond/',
      payload,
    );
    return Map<String, dynamic>.from(data as Map);
  }

  Future<Map<String, dynamic>> fetchProfile() async {
    final data = await _get('api/auth/profile/');
    return Map<String, dynamic>.from(data as Map);
  }

  Future<Map<String, dynamic>> updateProfile(Map<String, dynamic> payload) async {
    final data = await _put('api/auth/profile/update/', payload);
    return Map<String, dynamic>.from(data as Map);
  }

  Future<void> deleteMyAccount() async {
    await _post('api/auth/account/delete/', {});
  }

  Future<Map<String, dynamic>> uploadProfilePhoto(File imageFile) async {
    final uri = await _uri('api/auth/profile/photo/');
    final token = await cache.getToken();
    final request = http.MultipartRequest('POST', uri);
    if (token != null && token.isNotEmpty) {
      request.headers['Authorization'] = 'Token $token';
    }
    request.files.add(await http.MultipartFile.fromPath('logo', imageFile.path));
    final data = await _executeRequest(() async {
      final streamed = await request.send().timeout(const Duration(seconds: 25));
      return http.Response.fromStream(streamed);
    });
    return Map<String, dynamic>.from(data as Map);
  }

  Future<Map<String, dynamic>> fetchSupportContact() async {
    final data = await _get('api/auth/support/contact/', withAuth: false);
    return Map<String, dynamic>.from(data as Map);
  }

  Future<void> logSupportCall(String action, String sourceScreen, String phone) async {
    try {
      await _post('api/auth/support/call/', {
        'action': action,
        'source_screen': sourceScreen,
        'phone_number': phone,
      });
    } catch (_) {
      // Non-blocking telemetry
    }
  }

  Future<List<dynamic>> fetchNotifications() async {
    final data = await _get('api/notifications/');
    if (data is List) return data;
    if (data is Map && data['results'] is List) {
      return List<dynamic>.from(data['results'] as List);
    }
    return const [];
  }

  Future<void> markNotificationRead(int id) async {
    await _post('api/notifications/$id/mark_read/', {});
  }

  Future<void> markAllNotificationsRead() async {
    await _post('api/notifications/mark_all_read/', {});
  }

  Future<void> clearAllNotifications() async {
    await _delete('api/notifications/clear_all/');
  }

  Future<void> registerDeviceToken({
    required String fcmToken,
    required String deviceName,
    required String appVersion,
  }) async {
    await _post('api/devices/register/', {
      'token': fcmToken,
      'platform': 'android',
      'device_name': deviceName,
      'app_version': appVersion,
    });
  }
}
