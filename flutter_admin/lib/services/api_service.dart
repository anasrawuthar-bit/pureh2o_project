import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../core/app_error.dart';
import '../models/admin_models.dart';
import 'cache_service.dart';

export '../core/app_error.dart' show ApiException;

class ApiService {
  final CacheService cache;
  final http.Client _client;

  ApiService(this.cache, {http.Client? client}) : _client = client ?? http.Client();

  Future<String> get baseUrl async => cache.getServerUrl();

  Future<Uri> _uri(String path, [Map<String, String>? query]) async {
    final base = await baseUrl;
    final clean = path.startsWith('/') ? path.substring(1) : path;
    final uri = Uri.parse('$base$clean');
    if (query == null || query.isEmpty) return uri;
    final cleanQuery = <String, String>{};
    query.forEach((k, v) {
      if (v.isNotEmpty) cleanQuery[k] = v;
    });
    return uri.replace(queryParameters: cleanQuery.isEmpty ? null : cleanQuery);
  }

  Future<Map<String, String>> _headers({bool auth = true, bool jsonBody = true}) async {
    final headers = <String, String>{'Accept': 'application/json'};
    if (jsonBody) {
      headers['Content-Type'] = 'application/json';
    }
    if (auth) {
      final token = await cache.getToken();
      if (token != null && token.isNotEmpty) {
        headers['Authorization'] = 'Token $token';
      }
    }
    return headers;
  }

  String _extractErrorMessage(String body, int statusCode) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map) {
        for (final key in ['detail', 'error', 'message']) {
          final val = decoded[key]?.toString().trim() ?? '';
          if (val.isNotEmpty) return val;
        }
        for (final entry in decoded.entries) {
          final val = entry.value;
          if (val is List && val.isNotEmpty) {
            return '${entry.key}: ${val.first}';
          }
          if (val != null && val.toString().trim().isNotEmpty) {
            return '${entry.key}: ${val.toString().trim()}';
          }
        }
      }
      if (decoded is List && decoded.isNotEmpty) {
        return decoded.first.toString();
      }
    } catch (_) {}
    if (statusCode >= 500) {
      return 'Server error ($statusCode). Please try again shortly.';
    }
    return 'Request failed ($statusCode).';
  }

  Future<dynamic> _executeRequest(
    Future<http.Response> Function() fn, {
    Duration timeout = const Duration(seconds: 25),
  }) async {
    late final http.Response res;
    try {
      res = await fn().timeout(timeout);
    } on TimeoutException {
      throw ApiException(
        'Connection timed out. Please check your internet connection and try again.',
        kind: AppErrorKind.internet,
      );
    } on SocketException {
      throw ApiException(
        'No internet connection or server unreachable. Check your Wi-Fi or mobile data and try again.',
        kind: AppErrorKind.internet,
      );
    } on HandshakeException {
      throw ApiException(
        'Unable to establish a secure connection to the server.',
        kind: AppErrorKind.internet,
      );
    } on HttpException {
      throw ApiException(
        'Network connection interrupted. Please try again.',
        kind: AppErrorKind.internet,
      );
    } on http.ClientException {
      throw ApiException(
        'Unable to reach the server. Please check your internet connection.',
        kind: AppErrorKind.internet,
      );
    }

    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw ApiException(
        _extractErrorMessage(res.body, res.statusCode),
        statusCode: res.statusCode,
      );
    }
    if (res.body.trim().isEmpty) return <String, dynamic>{};
    try {
      return jsonDecode(res.body);
    } on FormatException {
      throw ApiException(
        'Received an unexpected response from the server.',
        statusCode: res.statusCode,
        kind: AppErrorKind.server,
      );
    }
  }

  Future<dynamic> _sendMultipart(
    String method,
    String path, {
    Map<String, String>? fields,
    Map<String, String>? filePaths,
    Duration timeout = const Duration(seconds: 90),
  }) async {
    return _executeRequest(() async {
      final uri = await _uri(path);
      final req = http.MultipartRequest(method, uri);
      final headers = await _headers(auth: true, jsonBody: false);
      req.headers.addAll(headers);
      if (fields != null) {
        req.fields.addAll(fields);
      }
      if (filePaths != null) {
        for (final entry in filePaths.entries) {
          if (entry.value.trim().isNotEmpty) {
            req.files.add(await http.MultipartFile.fromPath(entry.key, entry.value));
          }
        }
      }
      final streamed = await _client.send(req);
      return http.Response.fromStream(streamed);
    }, timeout: timeout);
  }

  Map<String, dynamic> _asMap(dynamic data) {
    if (data is Map<String, dynamic>) return data;
    if (data is Map) return Map<String, dynamic>.from(data);
    return <String, dynamic>{};
  }

  List<Map<String, dynamic>> _asList(dynamic data, [String? listKey]) {
    if (data is List) {
      return data.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
    }
    if (data is Map) {
      final map = Map<String, dynamic>.from(data);
      final raw = listKey != null ? map[listKey] : (map['results'] ?? map['items'] ?? map['data']);
      if (raw is List) {
        return raw.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
      }
    }
    return const [];
  }

  // ---- Auth & Profile ----

  Future<Map<String, dynamic>> login(String username, String password) async {
    final data = await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/login/'),
        headers: await _headers(auth: false),
        body: jsonEncode({'username': username, 'password': password}),
      );
    });
    return _asMap(data);
  }

  Future<void> logout() async {
    try {
      await _executeRequest(() async {
        return _client.post(
          await _uri('/api/auth/logout/'),
          headers: await _headers(),
        );
      }, timeout: const Duration(seconds: 8));
    } catch (_) {}
  }

  Future<AdminProfile> fetchProfile() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/auth/profile/'), headers: await _headers());
    });
    final map = _asMap(data);
    final userMap = map['user'] is Map ? Map<String, dynamic>.from(map['user']) : map;
    return AdminProfile.fromJson(userMap);
  }

  Future<AdminProfile> updateProfile({
    String? email,
    String? phone,
    String? address,
    int? spareAlertLeadDays,
    String? logoPath,
  }) async {
    dynamic data;
    if (logoPath != null && logoPath.isNotEmpty) {
      data = await _sendMultipart(
        'PUT',
        '/api/auth/profile/update/',
        fields: {
          if (email != null) 'email': email,
          if (phone != null) 'phone': phone,
          if (address != null) 'address': address,
          if (spareAlertLeadDays != null) 'spare_alert_lead_days': '$spareAlertLeadDays',
        },
        filePaths: {'logo': logoPath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.put(
          await _uri('/api/auth/profile/update/'),
          headers: await _headers(),
          body: jsonEncode({
            if (email != null) 'email': email,
            if (phone != null) 'phone': phone,
            if (address != null) 'address': address,
            if (spareAlertLeadDays != null) 'spare_alert_lead_days': spareAlertLeadDays,
          }),
        );
      });
    }
    final map = _asMap(data);
    final userMap = map['user'] is Map ? Map<String, dynamic>.from(map['user']) : map;
    return AdminProfile.fromJson(userMap);
  }

  Future<void> deleteMyAccount() async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/account/delete/'),
        headers: await _headers(),
        body: jsonEncode(<String, dynamic>{}),
      );
    });
  }

  Future<void> registerDeviceToken({
    required String fcmToken,
    String deviceName = '',
    String appVersion = '',
  }) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/devices/register/'),
        headers: await _headers(),
        body: jsonEncode({
          'token': fcmToken,
          'platform': 'android',
          'device_name': deviceName,
          'app_version': appVersion,
        }),
      );
    });
  }

  // ---- Dashboard & Notifications ----

  Future<AdminDashboardData> fetchDashboard() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/auth/admin/dashboard/'), headers: await _headers());
    });
    return AdminDashboardData.fromJson(_asMap(data));
  }

  Future<List<AdminNotificationItem>> fetchNotifications() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/notifications/'), headers: await _headers());
    });
    return _asList(data).map(AdminNotificationItem.fromJson).toList();
  }

  Future<void> markAllNotificationsRead() async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/notifications/mark_all_read/'),
        headers: await _headers(),
      );
    });
  }

  Future<void> markNotificationRead(int id) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/notifications/$id/mark_read/'),
        headers: await _headers(),
      );
    });
  }

  Future<void> clearAllNotifications() async {
    await _executeRequest(() async {
      return _client.delete(
        await _uri('/api/notifications/clear_all/'),
        headers: await _headers(),
      );
    });
  }

  // ---- Clients & Assignments ----

  Future<List<AdminClientItem>> fetchClients() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/auth/admin/clients/'), headers: await _headers());
    });
    return _asList(data, 'clients').map(AdminClientItem.fromJson).toList();
  }

  Future<void> createClient({
    required String username,
    required String email,
    required String phone,
    required String address,
    required String password,
    String location = '',
    bool isApproved = true,
  }) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/clients/create/'),
        headers: await _headers(),
        body: jsonEncode({
          'username': username,
          'email': email,
          'phone': phone,
          'address': address,
          'location': location,
          'password': password,
          'is_approved': isApproved,
        }),
      );
    });
  }

  Future<void> updateClient(
    int clientId, {
    required String username,
    required String email,
    required String phone,
    required String address,
    String location = '',
    int? spareAlertLeadDays,
  }) async {
    await _executeRequest(() async {
      return _client.put(
        await _uri('/api/auth/admin/clients/$clientId/update/'),
        headers: await _headers(),
        body: jsonEncode({
          'username': username,
          'email': email,
          'phone': phone,
          'address': address,
          'location': location,
          if (spareAlertLeadDays != null) 'spare_alert_lead_days': spareAlertLeadDays,
        }),
      );
    });
  }

  Future<void> resetClientPassword(int clientId, String newPassword) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/clients/$clientId/reset-password/'),
        headers: await _headers(),
        body: jsonEncode({'new_password': newPassword}),
      );
    });
  }

  Future<void> toggleClientStatus(int clientId, String action) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/clients/$clientId/toggle-status/'),
        headers: await _headers(),
        body: jsonEncode({'action': action}),
      );
    });
  }

  Future<void> assignProduct(
    int clientId, {
    required int productId,
    int? variantId,
    String installationLabel = 'Home',
    String installationAddress = '',
    String? assignedDate,
    bool warrantyEnabled = true,
    String? warrantyStartDate,
    int warrantyPeriodValue = 1,
    String warrantyPeriodUnit = 'years',
    List<Map<String, dynamic>>? warrantyComponents,
  }) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/clients/$clientId/assign-product/'),
        headers: await _headers(),
        body: jsonEncode({
          'product_id': productId,
          if (variantId != null) 'variant_id': variantId,
          'installation_label': installationLabel,
          'installation_address': installationAddress,
          if (assignedDate != null && assignedDate.isNotEmpty) 'assigned_date': assignedDate,
          'warranty_enabled': warrantyEnabled,
          if (warrantyStartDate != null && warrantyStartDate.isNotEmpty)
            'warranty_start_date': warrantyStartDate,
          'warranty_period_value': warrantyPeriodValue,
          'warranty_period_unit': warrantyPeriodUnit,
          if (warrantyComponents != null) 'warranty_components': warrantyComponents,
        }),
      );
    });
  }

  Future<void> removeAssignment(int clientId, {int? clientProductId}) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/clients/$clientId/remove-assignment/'),
        headers: await _headers(),
        body: jsonEncode({
          if (clientProductId != null) 'client_product_id': clientProductId,
        }),
      );
    });
  }

  Future<ClientMaintenanceDetail> fetchClientMaintenanceDetail(int clientProductId) async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/client-products/$clientProductId/maintenance_info/'),
        headers: await _headers(),
      );
    });
    return ClientMaintenanceDetail.fromJson(_asMap(data));
  }

  Future<void> scheduleClientSpare(
    int clientProductId,
    int spareId,
    String nextDueDate,
  ) async {
    await _executeRequest(() async {
      return _client.patch(
        await _uri('/api/client-products/$clientProductId/spares/$spareId/schedule/'),
        headers: await _headers(),
        body: jsonEncode({'next_due_date': nextDueDate}),
      );
    });
  }

  Future<void> respondSpare(
    int clientProductId,
    int spareId, {
    required String action,
    String note = '',
    String? replacementDate,
    String technicianName = '',
  }) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/client-products/$clientProductId/spares/$spareId/respond/'),
        headers: await _headers(),
        body: jsonEncode({
          'action': action,
          if (note.isNotEmpty) 'note': note,
          if (replacementDate != null && replacementDate.isNotEmpty)
            'replacement_date': replacementDate,
          if (technicianName.isNotEmpty) 'technician_name': technicianName,
        }),
      );
    });
  }

  Future<void> replaceWarrantyItem(
    int clientProductId,
    int itemId, {
    required String replacementDate,
    required String replacementType,
    required String warrantyPolicy,
    int? newWarrantyPeriodValue,
    String? newWarrantyPeriodUnit,
    String note = '',
  }) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/client-products/$clientProductId/warranty/$itemId/replace/'),
        headers: await _headers(),
        body: jsonEncode({
          'replacement_date': replacementDate,
          'replacement_type': replacementType,
          'warranty_policy': warrantyPolicy,
          if (newWarrantyPeriodValue != null)
            'new_warranty_period_value': newWarrantyPeriodValue,
          if (newWarrantyPeriodUnit != null && newWarrantyPeriodUnit.isNotEmpty)
            'new_warranty_period_unit': newWarrantyPeriodUnit,
          if (note.isNotEmpty) 'note': note,
        }),
      );
    });
  }

  // ---- Products, Spares, Variants, Warranty Components ----

  Future<List<CatalogProduct>> fetchProducts() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/products/'), headers: await _headers());
    });
    return _asList(data).map(CatalogProduct.fromJson).toList();
  }

  Future<CatalogProduct> createProduct({
    required String name,
    required String description,
    String? imagePath,
    List<int>? spareTemplateIds,
    List<Map<String, dynamic>>? spares,
    List<Map<String, dynamic>>? warrantyComponents,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'POST',
        '/api/products/',
        fields: {
          'name': name,
          'description': description,
          if (spareTemplateIds != null)
            'spare_template_ids_json': jsonEncode(spareTemplateIds),
          if (spares != null) 'spares_json': jsonEncode(spares),
          if (warrantyComponents != null)
            'warranty_components_json': jsonEncode(warrantyComponents),
        },
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.post(
          await _uri('/api/products/'),
          headers: await _headers(),
          body: jsonEncode({
            'name': name,
            'description': description,
            if (spareTemplateIds != null)
              'spare_template_ids_json': jsonEncode(spareTemplateIds),
            if (spares != null) 'spares_json': jsonEncode(spares),
            if (warrantyComponents != null)
              'warranty_components_json': jsonEncode(warrantyComponents),
          }),
        );
      });
    }
    return CatalogProduct.fromJson(_asMap(data));
  }

  Future<CatalogProduct> updateProduct(
    int id, {
    required String name,
    required String description,
    String? imagePath,
    bool clearImage = false,
    List<int>? spareTemplateIds,
    List<Map<String, dynamic>>? spares,
    List<Map<String, dynamic>>? warrantyComponents,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'PATCH',
        '/api/products/$id/',
        fields: {
          'name': name,
          'description': description,
          if (spareTemplateIds != null)
            'spare_template_ids_json': jsonEncode(spareTemplateIds),
          if (spares != null) 'spares_json': jsonEncode(spares),
          if (warrantyComponents != null)
            'warranty_components_json': jsonEncode(warrantyComponents),
        },
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.patch(
          await _uri('/api/products/$id/'),
          headers: await _headers(),
          body: jsonEncode({
            'name': name,
            'description': description,
            if (clearImage) 'clear_image': true,
            if (spareTemplateIds != null)
              'spare_template_ids_json': jsonEncode(spareTemplateIds),
            if (spares != null) 'spares_json': jsonEncode(spares),
            if (warrantyComponents != null)
              'warranty_components_json': jsonEncode(warrantyComponents),
          }),
        );
      });
    }
    return CatalogProduct.fromJson(_asMap(data));
  }

  Future<void> deleteProduct(int id) async {
    await _executeRequest(() async {
      return _client.delete(await _uri('/api/products/$id/'), headers: await _headers());
    });
  }

  Future<List<ProductWarrantyComponent>> fetchWarrantyPresets() async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/products/warranty-presets/'),
        headers: await _headers(),
      );
    });
    return _asList(data).map(ProductWarrantyComponent.fromJson).toList();
  }

  Future<ProductVariant> addProductVariant(
    int productId, {
    required String name,
    required String colorCode,
    String sku = '',
    String? imagePath,
    bool isActive = true,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'POST',
        '/api/products/$productId/variants/',
        fields: {
          'name': name,
          'color_code': colorCode,
          'sku': sku,
          'is_active': isActive ? 'true' : 'false',
        },
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.post(
          await _uri('/api/products/$productId/variants/'),
          headers: await _headers(),
          body: jsonEncode({
            'name': name,
            'color_code': colorCode,
            'sku': sku,
            'is_active': isActive,
          }),
        );
      });
    }
    return ProductVariant.fromJson(_asMap(data));
  }

  Future<ProductVariant> updateProductVariant(
    int productId,
    int variantId, {
    String? name,
    String? colorCode,
    String? sku,
    String? imagePath,
    bool? isActive,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'PATCH',
        '/api/products/$productId/variants/$variantId/',
        fields: {
          if (name != null) 'name': name,
          if (colorCode != null) 'color_code': colorCode,
          if (sku != null) 'sku': sku,
          if (isActive != null) 'is_active': isActive ? 'true' : 'false',
        },
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.patch(
          await _uri('/api/products/$productId/variants/$variantId/'),
          headers: await _headers(),
          body: jsonEncode({
            if (name != null) 'name': name,
            if (colorCode != null) 'color_code': colorCode,
            if (sku != null) 'sku': sku,
            if (isActive != null) 'is_active': isActive,
          }),
        );
      });
    }
    return ProductVariant.fromJson(_asMap(data));
  }

  Future<void> deleteProductVariant(int productId, int variantId) async {
    await _executeRequest(() async {
      return _client.delete(
        await _uri('/api/products/$productId/variants/$variantId/'),
        headers: await _headers(),
      );
    });
  }

  Future<void> saveProductWarrantyComponents(
    int productId,
    List<Map<String, dynamic>> components,
  ) async {
    await _executeRequest(() async {
      return _client.put(
        await _uri('/api/products/$productId/warranty-components/'),
        headers: await _headers(),
        body: jsonEncode({'warranty_components_json': jsonEncode(components)}),
      );
    });
  }

  Future<List<SpareTemplateItem>> fetchSpareTemplates() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/spare-templates/'), headers: await _headers());
    });
    return _asList(data).map(SpareTemplateItem.fromJson).toList();
  }

  Future<SpareTemplateItem> createSpareTemplate({
    required String name,
    required String duration,
    required int durationDays,
  }) async {
    final data = await _executeRequest(() async {
      return _client.post(
        await _uri('/api/spare-templates/'),
        headers: await _headers(),
        body: jsonEncode({
          'name': name,
          'duration': duration,
          'duration_days': durationDays,
        }),
      );
    });
    return SpareTemplateItem.fromJson(_asMap(data));
  }

  Future<SpareTemplateItem> updateSpareTemplate(
    int id, {
    required String name,
    required String duration,
    required int durationDays,
  }) async {
    final data = await _executeRequest(() async {
      return _client.patch(
        await _uri('/api/spare-templates/$id/'),
        headers: await _headers(),
        body: jsonEncode({
          'name': name,
          'duration': duration,
          'duration_days': durationDays,
        }),
      );
    });
    return SpareTemplateItem.fromJson(_asMap(data));
  }

  Future<void> deleteSpareTemplate(int id) async {
    await _executeRequest(() async {
      return _client.delete(
        await _uri('/api/spare-templates/$id/'),
        headers: await _headers(),
      );
    });
  }

  // ---- Services, Technicians, Service Types ----

  Future<List<ServiceJobItem>> fetchServices() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/services/'), headers: await _headers());
    });
    return _asList(data).map(ServiceJobItem.fromJson).toList();
  }

  Future<ServiceJobItem> createService(Map<String, dynamic> payload) async {
    final data = await _executeRequest(() async {
      return _client.post(
        await _uri('/api/services/'),
        headers: await _headers(),
        body: jsonEncode(payload),
      );
    });
    return ServiceJobItem.fromJson(_asMap(data));
  }

  Future<ServiceJobItem> updateService(int id, Map<String, dynamic> payload) async {
    final data = await _executeRequest(() async {
      return _client.patch(
        await _uri('/api/services/$id/'),
        headers: await _headers(),
        body: jsonEncode(payload),
      );
    });
    return ServiceJobItem.fromJson(_asMap(data));
  }

  Future<void> deleteService(int id) async {
    await _executeRequest(() async {
      return _client.delete(await _uri('/api/services/$id/'), headers: await _headers());
    });
  }

  Future<List<TechnicianItem>> fetchTechnicians() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/technicians/'), headers: await _headers());
    });
    return _asList(data).map(TechnicianItem.fromJson).toList();
  }

  Future<TechnicianItem> createTechnician({
    required String name,
    String phone = '',
    bool isActive = true,
    String notes = '',
  }) async {
    final data = await _executeRequest(() async {
      return _client.post(
        await _uri('/api/technicians/'),
        headers: await _headers(),
        body: jsonEncode({
          'name': name,
          'phone': phone,
          'is_active': isActive,
          'notes': notes,
        }),
      );
    });
    return TechnicianItem.fromJson(_asMap(data));
  }

  Future<TechnicianItem> updateTechnician(int id, Map<String, dynamic> payload) async {
    final data = await _executeRequest(() async {
      return _client.patch(
        await _uri('/api/technicians/$id/'),
        headers: await _headers(),
        body: jsonEncode(payload),
      );
    });
    return TechnicianItem.fromJson(_asMap(data));
  }

  Future<void> deleteTechnician(int id) async {
    await _executeRequest(() async {
      return _client.delete(await _uri('/api/technicians/$id/'), headers: await _headers());
    });
  }

  Future<List<ServiceTypeItem>> fetchServiceTypes() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/service-types/'), headers: await _headers());
    });
    return _asList(data).map(ServiceTypeItem.fromJson).toList();
  }

  Future<ServiceTypeItem> createServiceType(String name) async {
    final data = await _executeRequest(() async {
      return _client.post(
        await _uri('/api/service-types/'),
        headers: await _headers(),
        body: jsonEncode({'name': name}),
      );
    });
    return ServiceTypeItem.fromJson(_asMap(data));
  }

  Future<void> deleteServiceType(int id) async {
    await _executeRequest(() async {
      return _client.delete(await _uri('/api/service-types/$id/'), headers: await _headers());
    });
  }

  // ---- Reports ----

  Future<AssignmentReportData> fetchReports({
    String q = '',
    String status = 'active',
    int? productId,
    String startDate = '',
    String endDate = '',
  }) async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/reports/', {
          'q': q,
          'status': status,
          if (productId != null) 'product_id': '$productId',
          'start_date': startDate,
          'end_date': endDate,
        }),
        headers: await _headers(),
      );
    });
    return AssignmentReportData.fromJson(_asMap(data));
  }

  Future<ServiceReportData> fetchServiceReports({
    String preset = 'this_month',
    String startDate = '',
    String endDate = '',
    int? technicianId,
    String status = '',
    String paymentStatus = '',
    String q = '',
  }) async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/reports/services/', {
          'preset': preset,
          'start_date': startDate,
          'end_date': endDate,
          if (technicianId != null) 'technician_id': '$technicianId',
          'status': status,
          'payment_status': paymentStatus,
          'q': q,
        }),
        headers: await _headers(),
      );
    });
    return ServiceReportData.fromJson(_asMap(data));
  }

  // ---- Website Gallery & Website Products ----

  Future<List<GalleryPhotoItem>> fetchGalleryPhotos() async {
    final data = await _executeRequest(() async {
      return _client.get(await _uri('/api/auth/admin/gallery/'), headers: await _headers());
    });
    return _asList(data, 'photos').map(GalleryPhotoItem.fromJson).toList();
  }

  Future<GalleryPhotoItem> createGalleryPhoto({
    required String title,
    required String imagePath,
  }) async {
    final data = await _sendMultipart(
      'POST',
      '/api/auth/admin/gallery/',
      fields: {'title': title},
      filePaths: {'image': imagePath},
    );
    return GalleryPhotoItem.fromJson(_asMap(data));
  }

  Future<GalleryPhotoItem> updateGalleryPhoto(
    int id, {
    required String title,
    String? imagePath,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'PATCH',
        '/api/auth/admin/gallery/$id/',
        fields: {'title': title},
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.patch(
          await _uri('/api/auth/admin/gallery/$id/'),
          headers: await _headers(),
          body: jsonEncode({'title': title}),
        );
      });
    }
    return GalleryPhotoItem.fromJson(_asMap(data));
  }

  Future<void> deleteGalleryPhoto(int id) async {
    await _executeRequest(() async {
      return _client.delete(
        await _uri('/api/auth/admin/gallery/$id/'),
        headers: await _headers(),
      );
    });
  }

  Future<List<WebsiteProductItem>> fetchWebsiteProducts() async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/website-products/'),
        headers: await _headers(),
      );
    });
    return _asList(data, 'products').map(WebsiteProductItem.fromJson).toList();
  }

  Future<WebsiteProductItem> createWebsiteProduct({
    required String title,
    required String description,
    int position = 0,
    bool isPublished = true,
    bool isHomepageFeatured = false,
    String? imagePath,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'POST',
        '/api/auth/admin/website-products/',
        fields: {
          'title': title,
          'description': description,
          'position': '$position',
          'is_published': isPublished ? 'true' : 'false',
          'is_homepage_featured': isHomepageFeatured ? 'true' : 'false',
        },
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.post(
          await _uri('/api/auth/admin/website-products/'),
          headers: await _headers(),
          body: jsonEncode({
            'title': title,
            'description': description,
            'position': position,
            'is_published': isPublished,
            'is_homepage_featured': isHomepageFeatured,
          }),
        );
      });
    }
    return WebsiteProductItem.fromJson(_asMap(data));
  }

  Future<WebsiteProductItem> updateWebsiteProduct(
    int id, {
    required String title,
    required String description,
    int position = 0,
    bool isPublished = true,
    bool isHomepageFeatured = false,
    String? imagePath,
  }) async {
    dynamic data;
    if (imagePath != null && imagePath.isNotEmpty) {
      data = await _sendMultipart(
        'PATCH',
        '/api/auth/admin/website-products/$id/',
        fields: {
          'title': title,
          'description': description,
          'position': '$position',
          'is_published': isPublished ? 'true' : 'false',
          'is_homepage_featured': isHomepageFeatured ? 'true' : 'false',
        },
        filePaths: {'image': imagePath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.patch(
          await _uri('/api/auth/admin/website-products/$id/'),
          headers: await _headers(),
          body: jsonEncode({
            'title': title,
            'description': description,
            'position': position,
            'is_published': isPublished,
            'is_homepage_featured': isHomepageFeatured,
          }),
        );
      });
    }
    return WebsiteProductItem.fromJson(_asMap(data));
  }

  Future<void> featureWebsiteProduct(int id) async {
    await _executeRequest(() async {
      return _client.patch(
        await _uri('/api/auth/admin/website-products/$id/'),
        headers: await _headers(),
        body: jsonEncode({'action': 'feature'}),
      );
    });
  }

  Future<void> deleteWebsiteProduct(int id) async {
    await _executeRequest(() async {
      return _client.delete(
        await _uri('/api/auth/admin/website-products/$id/'),
        headers: await _headers(),
      );
    });
  }

  // ---- App Releases ----

  Future<List<AppReleaseItem>> fetchAppReleases() async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/app-releases/'),
        headers: await _headers(),
      );
    });
    return _asList(data, 'releases').map(AppReleaseItem.fromJson).toList();
  }

  Future<AppReleaseItem> uploadAppRelease({
    required String appType,
    required String versionName,
    required int versionCode,
    int minSupportedVersionCode = 1,
    String releaseNotes = '',
    bool isActive = true,
    bool isMandatoryUpdate = false,
    required String apkPath,
  }) async {
    final data = await _sendMultipart(
      'POST',
      '/api/auth/admin/app-releases/',
      fields: {
        'app_type': appType,
        'version_name': versionName,
        'version_code': '$versionCode',
        'min_supported_version_code': '$minSupportedVersionCode',
        'release_notes': releaseNotes,
        'is_active': isActive ? 'true' : 'false',
        'is_mandatory_update': isMandatoryUpdate ? 'true' : 'false',
      },
      filePaths: {'apk_file': apkPath},
      timeout: const Duration(minutes: 3),
    );
    return AppReleaseItem.fromJson(_asMap(data));
  }

  Future<void> toggleAppRelease(int id) async {
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/app-releases/$id/toggle/'),
        headers: await _headers(),
      );
    });
  }

  Future<void> deleteAppRelease(int id) async {
    await _executeRequest(() async {
      return _client.delete(
        await _uri('/api/auth/admin/app-releases/$id/'),
        headers: await _headers(),
      );
    });
  }

  // ---- WhatsApp Hub & Support Settings ----

  Future<WhatsAppStatusData> fetchWhatsAppStatus() async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/whatsapp/status/'),
        headers: await _headers(),
      );
    });
    return WhatsAppStatusData.fromJson(_asMap(data));
  }

  Future<Map<String, dynamic>> postWhatsAppAction(
    String action, {
    Map<String, dynamic>? payload,
  }) async {
    final data = await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/whatsapp/action/'),
        headers: await _headers(),
        body: jsonEncode({
          'action': action,
          if (payload != null) ...payload,
        }),
      );
    });
    return _asMap(data);
  }

  Future<List<WhatsAppChatItem>> fetchWhatsAppChats() async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/whatsapp/chats/'),
        headers: await _headers(),
      );
    });
    return _asList(data, 'chats').map(WhatsAppChatItem.fromJson).toList();
  }

  Future<List<WhatsAppChatMessage>> fetchWhatsAppChatMessages(String chatId) async {
    final encoded = Uri.encodeComponent(chatId);
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/whatsapp/chats/$encoded/messages/'),
        headers: await _headers(),
      );
    });
    return _asList(data, 'messages').map(WhatsAppChatMessage.fromJson).toList();
  }

  Future<void> sendWhatsAppChatMessage(String chatId, String message) async {
    final encoded = Uri.encodeComponent(chatId);
    await _executeRequest(() async {
      return _client.post(
        await _uri('/api/auth/admin/whatsapp/chats/$encoded/messages/'),
        headers: await _headers(),
        body: jsonEncode({'message': message}),
      );
    });
  }

  Future<SupportSettingsModel> fetchSupportSettings() async {
    final data = await _executeRequest(() async {
      return _client.get(
        await _uri('/api/auth/admin/support-settings/'),
        headers: await _headers(),
      );
    });
    return SupportSettingsModel.fromJson(_asMap(data));
  }

  Future<SupportSettingsModel> updateSupportSettings(
    Map<String, dynamic> payload, {
    String? logoPath,
  }) async {
    dynamic data;
    if (logoPath != null && logoPath.isNotEmpty) {
      final fields = <String, String>{};
      payload.forEach((k, v) {
        if (v != null) fields[k] = '$v';
      });
      data = await _sendMultipart(
        'PUT',
        '/api/auth/admin/support-settings/',
        fields: fields,
        filePaths: {'company_logo_file': logoPath},
      );
    } else {
      data = await _executeRequest(() async {
        return _client.put(
          await _uri('/api/auth/admin/support-settings/'),
          headers: await _headers(),
          body: jsonEncode(payload),
        );
      });
    }
    return SupportSettingsModel.fromJson(_asMap(data));
  }
}
