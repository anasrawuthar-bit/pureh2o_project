import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:package_info_plus/package_info_plus.dart';

import '../core/app_error.dart';
import '../models/admin_models.dart';
import '../services/api_service.dart';
import '../services/cache_service.dart';
import '../services/notification_service.dart';

enum ConnectivityBannerState { hidden, offline, onlineRecovered }

class AdminState extends ChangeNotifier {
  final CacheService cache;
  final ApiService api;
  final NotificationService notificationsService;

  AdminState({
    required this.cache,
    required this.api,
    required this.notificationsService,
  });

  bool initialized = false;
  bool isAuthenticated = false;
  bool isBusy = false;
  bool isOnline = true;
  ConnectivityBannerState _connectivityBanner = ConnectivityBannerState.hidden;
  Timer? _onlineRecoveryTimer;

  ConnectivityBannerState get connectivityBanner => _connectivityBanner;

  AdminProfile? profile;
  AdminDashboardData? dashboard;
  List<AdminClientItem> clients = const [];
  List<CatalogProduct> products = const [];
  List<SpareTemplateItem> spareTemplates = const [];
  List<ServiceJobItem> services = const [];
  List<TechnicianItem> technicians = const [];
  List<ServiceTypeItem> serviceTypes = const [];
  List<AdminNotificationItem> notifications = const [];
  AssignmentReportData? reports;
  ServiceReportData? serviceReport;

  String serverUrl = CacheService.defaultServerUrl;
  String appVersionLabel = 'Pure H2O Admin';
  Object? lastError;

  @override
  void dispose() {
    _onlineRecoveryTimer?.cancel();
    super.dispose();
  }

  void _setOnline(bool online) {
    if (!online) {
      _onlineRecoveryTimer?.cancel();
      final changed = isOnline || _connectivityBanner != ConnectivityBannerState.offline;
      isOnline = false;
      _connectivityBanner = ConnectivityBannerState.offline;
      if (changed) notifyListeners();
      return;
    }

    final wasOffline = !isOnline || _connectivityBanner == ConnectivityBannerState.offline;
    isOnline = true;
    if (wasOffline) {
      _onlineRecoveryTimer?.cancel();
      _connectivityBanner = ConnectivityBannerState.onlineRecovered;
      notifyListeners();
      _onlineRecoveryTimer = Timer(const Duration(seconds: 3), () {
        if (isOnline && _connectivityBanner == ConnectivityBannerState.onlineRecovered) {
          _connectivityBanner = ConnectivityBannerState.hidden;
          notifyListeners();
        }
      });
    } else if (_connectivityBanner != ConnectivityBannerState.hidden) {
      _connectivityBanner = ConnectivityBannerState.hidden;
      notifyListeners();
    }
  }

  @visibleForTesting
  void setOnlineStatusForTest(bool online) => _setOnline(online);

  Future<void> bootstrap() async {
    serverUrl = await cache.getServerUrl();
    try {
      final pkg = await PackageInfo.fromPlatform();
      appVersionLabel = 'v${pkg.version} (${pkg.buildNumber})';
    } catch (_) {}

    final token = await cache.getToken();
    isAuthenticated = token != null && token.isNotEmpty;

    if (isAuthenticated) {
      final cachedDash = await cache.getDashboard();
      if (cachedDash != null) {
        try {
          dashboard = AdminDashboardData.fromJson(cachedDash);
        } catch (_) {}
      }
      final cachedClients = await cache.getClients();
      if (cachedClients != null) {
        try {
          clients = cachedClients
              .whereType<Map>()
              .map((e) => AdminClientItem.fromJson(Map<String, dynamic>.from(e)))
              .toList();
        } catch (_) {}
      }
      final cachedProducts = await cache.getProducts();
      if (cachedProducts != null) {
        try {
          products = cachedProducts
              .whereType<Map>()
              .map((e) => CatalogProduct.fromJson(Map<String, dynamic>.from(e)))
              .toList();
        } catch (_) {}
      }
      final cachedServices = await cache.getServices();
      if (cachedServices != null) {
        try {
          services = cachedServices
              .whereType<Map>()
              .map((e) => ServiceJobItem.fromJson(Map<String, dynamic>.from(e)))
              .toList();
        } catch (_) {}
      }
      final cachedTechs = await cache.getTechnicians();
      if (cachedTechs != null) {
        try {
          technicians = cachedTechs
              .whereType<Map>()
              .map((e) => TechnicianItem.fromJson(Map<String, dynamic>.from(e)))
              .toList();
        } catch (_) {}
      }
      final cachedNotifs = await cache.getNotifications();
      if (cachedNotifs != null) {
        try {
          notifications = cachedNotifs
              .whereType<Map>()
              .map((e) => AdminNotificationItem.fromJson(Map<String, dynamic>.from(e)))
              .toList();
        } catch (_) {}
      }
    }

    await notificationsService.initialize(
      onNotificationTap: () => refreshFromApi(),
      onIncomingPush: () => refreshFromApi(),
      api: api,
    );

    initialized = true;
    notifyListeners();

    if (isAuthenticated) {
      await refreshFromApi(silent: true);
    }
  }

  Future<void> updateServerUrl(String url) async {
    await cache.setServerUrl(url);
    serverUrl = await cache.getServerUrl();
    notifyListeners();
  }

  Future<T> _runGuarded<T>(Future<T> Function() action) async {
    try {
      final result = await action();
      _setOnline(true);
      lastError = null;
      return result;
    } catch (e) {
      lastError = e;
      if (AppErrorFormatter.describe(e).isInternetError) {
        _setOnline(false);
      }
      rethrow;
    }
  }

  Future<void> login({
    required String username,
    required String password,
    String? customServerUrl,
  }) async {
    isBusy = true;
    lastError = null;
    notifyListeners();
    try {
      if (customServerUrl != null && customServerUrl.trim().isNotEmpty) {
        await updateServerUrl(customServerUrl.trim());
      }
      final res = await _runGuarded(() => api.login(username.trim(), password));
      final token = (res['token'] ?? '').toString();
      if (token.isEmpty) {
        throw ApiException('Authentication token was not returned by server.');
      }
      final userMap = res['user'] is Map ? Map<String, dynamic>.from(res['user']) : null;
      if (userMap != null) {
        final parsed = AdminProfile.fromJson(userMap);
        final role = (userMap['role'] ?? '').toString().toLowerCase();
        if (role != 'admin' && !parsed.isStaff && !parsed.isSuperuser) {
          throw ApiException('This account does not have Administrator access.');
        }
        profile = parsed;
      }
      await cache.saveSession(token, profile?.username ?? username.trim());
      isAuthenticated = true;
      notifyListeners();
      await notificationsService.syncDeviceToken(api);
      await refreshFromApi(silent: true);
    } finally {
      isBusy = false;
      notifyListeners();
    }
  }

  Future<void> logout() async {
    isBusy = true;
    notifyListeners();
    try {
      await api.logout();
    } catch (_) {}
    await cache.clearSession();
    isAuthenticated = false;
    profile = null;
    dashboard = null;
    clients = const [];
    products = const [];
    spareTemplates = const [];
    services = const [];
    technicians = const [];
    serviceTypes = const [];
    notifications = const [];
    reports = null;
    serviceReport = null;
    isBusy = false;
    notifyListeners();
  }

  Future<void> deleteMyAccount() async {
    await _runGuarded(() => api.deleteMyAccount());
    await cache.clearSession();
    isAuthenticated = false;
    profile = null;
    notifyListeners();
  }

  Future<void> refreshFromApi({bool silent = false}) async {
    if (!isAuthenticated) return;
    if (!silent) {
      isBusy = true;
      notifyListeners();
    }
    try {
      final results = await Future.wait([
        api.fetchProfile().then<AdminProfile?>((v) => v).catchError((Object e) {
          if (AppErrorFormatter.describe(e).isInternetError) throw e;
          return profile;
        }),
        api.fetchDashboard(),
        api.fetchClients(),
        api.fetchProducts(),
        api.fetchServices(),
        api.fetchTechnicians(),
        api.fetchNotifications(),
        api.fetchSpareTemplates().catchError((Object _) => spareTemplates),
        api.fetchServiceTypes().catchError((Object _) => serviceTypes),
      ]);

      profile = results[0] as AdminProfile?;
      dashboard = results[1] as AdminDashboardData;
      clients = results[2] as List<AdminClientItem>;
      products = results[3] as List<CatalogProduct>;
      services = results[4] as List<ServiceJobItem>;
      technicians = results[5] as List<TechnicianItem>;
      notifications = results[6] as List<AdminNotificationItem>;
      spareTemplates = results[7] as List<SpareTemplateItem>;
      serviceTypes = results[8] as List<ServiceTypeItem>;

      _setOnline(true);
      lastError = null;
      await notificationsService.syncDeviceToken(api);
    } catch (e) {
      lastError = e;
      if (AppErrorFormatter.describe(e).isInternetError) {
        _setOnline(false);
      } else if (!silent) {
        rethrow;
      }
    } finally {
      isBusy = false;
      notifyListeners();
    }
  }

  Future<void> loadReports({
    String q = '',
    String status = 'active',
    int? productId,
    String startDate = '',
    String endDate = '',
  }) async {
    reports = await _runGuarded(
      () => api.fetchReports(
        q: q,
        status: status,
        productId: productId,
        startDate: startDate,
        endDate: endDate,
      ),
    );
    notifyListeners();
  }

  Future<void> loadServiceReports({
    String preset = 'this_month',
    String startDate = '',
    String endDate = '',
    int? technicianId,
    String status = '',
    String paymentStatus = '',
    String q = '',
  }) async {
    serviceReport = await _runGuarded(
      () => api.fetchServiceReports(
        preset: preset,
        startDate: startDate,
        endDate: endDate,
        technicianId: technicianId,
        status: status,
        paymentStatus: paymentStatus,
        q: q,
      ),
    );
    notifyListeners();
  }

  // ---- Clients & Assignments ----

  Future<void> createClient({
    required String username,
    required String email,
    required String phone,
    required String address,
    required String password,
    String location = '',
    bool isApproved = true,
  }) async {
    await _runGuarded(() => api.createClient(
          username: username,
          email: email,
          phone: phone,
          address: address,
          password: password,
          location: location,
          isApproved: isApproved,
        ));
    await refreshFromApi(silent: true);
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
    await _runGuarded(() => api.updateClient(
          clientId,
          username: username,
          email: email,
          phone: phone,
          address: address,
          location: location,
          spareAlertLeadDays: spareAlertLeadDays,
        ));
    await refreshFromApi(silent: true);
  }

  Future<void> resetClientPassword(int clientId, String newPassword) async {
    await _runGuarded(() => api.resetClientPassword(clientId, newPassword));
  }

  Future<void> toggleClientStatus(int clientId, String action) async {
    await _runGuarded(() => api.toggleClientStatus(clientId, action));
    await refreshFromApi(silent: true);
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
    await _runGuarded(() => api.assignProduct(
          clientId,
          productId: productId,
          variantId: variantId,
          installationLabel: installationLabel,
          installationAddress: installationAddress,
          assignedDate: assignedDate,
          warrantyEnabled: warrantyEnabled,
          warrantyStartDate: warrantyStartDate,
          warrantyPeriodValue: warrantyPeriodValue,
          warrantyPeriodUnit: warrantyPeriodUnit,
          warrantyComponents: warrantyComponents,
        ));
    await refreshFromApi(silent: true);
  }

  Future<void> removeAssignment(int clientId, {int? clientProductId}) async {
    await _runGuarded(() => api.removeAssignment(clientId, clientProductId: clientProductId));
    await refreshFromApi(silent: true);
  }

  Future<void> respondSpare(
    int clientProductId,
    int spareId, {
    required String action,
    String note = '',
    String? replacementDate,
    String technicianName = '',
  }) async {
    await _runGuarded(() => api.respondSpare(
          clientProductId,
          spareId,
          action: action,
          note: note,
          replacementDate: replacementDate,
          technicianName: technicianName,
        ));
    await refreshFromApi(silent: true);
  }

  Future<void> scheduleClientSpare(
    int clientProductId,
    int spareId,
    String nextDueDate,
  ) async {
    await _runGuarded(() => api.scheduleClientSpare(clientProductId, spareId, nextDueDate));
    await refreshFromApi(silent: true);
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
    await _runGuarded(() => api.replaceWarrantyItem(
          clientProductId,
          itemId,
          replacementDate: replacementDate,
          replacementType: replacementType,
          warrantyPolicy: warrantyPolicy,
          newWarrantyPeriodValue: newWarrantyPeriodValue,
          newWarrantyPeriodUnit: newWarrantyPeriodUnit,
          note: note,
        ));
    await refreshFromApi(silent: true);
  }

  // ---- Services & Technicians & ServiceTypes ----

  Future<void> createService(Map<String, dynamic> payload) async {
    await _runGuarded(() => api.createService(payload));
    await refreshFromApi(silent: true);
  }

  Future<void> updateService(int id, Map<String, dynamic> payload) async {
    await _runGuarded(() => api.updateService(id, payload));
    await refreshFromApi(silent: true);
  }

  Future<void> deleteService(int id) async {
    await _runGuarded(() => api.deleteService(id));
    await refreshFromApi(silent: true);
  }

  Future<void> createTechnician({
    required String name,
    String phone = '',
    bool isActive = true,
    String notes = '',
  }) async {
    await _runGuarded(() => api.createTechnician(
          name: name,
          phone: phone,
          isActive: isActive,
          notes: notes,
        ));
    await refreshFromApi(silent: true);
  }

  Future<void> updateTechnician(int id, Map<String, dynamic> payload) async {
    await _runGuarded(() => api.updateTechnician(id, payload));
    await refreshFromApi(silent: true);
  }

  Future<void> deleteTechnician(int id) async {
    await _runGuarded(() => api.deleteTechnician(id));
    await refreshFromApi(silent: true);
  }

  Future<void> createServiceType(String name) async {
    await _runGuarded(() => api.createServiceType(name));
    await refreshFromApi(silent: true);
  }

  Future<void> deleteServiceType(int id) async {
    await _runGuarded(() => api.deleteServiceType(id));
    await refreshFromApi(silent: true);
  }

  // ---- Products & Templates ----

  Future<CatalogProduct> createProduct({
    required String name,
    required String description,
    String? imagePath,
    List<int>? spareTemplateIds,
    List<Map<String, dynamic>>? spares,
    List<Map<String, dynamic>>? warrantyComponents,
  }) async {
    final created = await _runGuarded(() => api.createProduct(
          name: name,
          description: description,
          imagePath: imagePath,
          spareTemplateIds: spareTemplateIds,
          spares: spares,
          warrantyComponents: warrantyComponents,
        ));
    await refreshFromApi(silent: true);
    return created;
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
    final updated = await _runGuarded(() => api.updateProduct(
          id,
          name: name,
          description: description,
          imagePath: imagePath,
          clearImage: clearImage,
          spareTemplateIds: spareTemplateIds,
          spares: spares,
          warrantyComponents: warrantyComponents,
        ));
    await refreshFromApi(silent: true);
    return updated;
  }

  Future<void> deleteProduct(int id) async {
    await _runGuarded(() => api.deleteProduct(id));
    await refreshFromApi(silent: true);
  }

  Future<void> createSpareTemplate({
    required String name,
    required String duration,
    required int durationDays,
  }) async {
    await _runGuarded(() => api.createSpareTemplate(
          name: name,
          duration: duration,
          durationDays: durationDays,
        ));
    await refreshFromApi(silent: true);
  }

  Future<void> updateSpareTemplate(
    int id, {
    required String name,
    required String duration,
    required int durationDays,
  }) async {
    await _runGuarded(() => api.updateSpareTemplate(
          id,
          name: name,
          duration: duration,
          durationDays: durationDays,
        ));
    await refreshFromApi(silent: true);
  }

  Future<void> deleteSpareTemplate(int id) async {
    await _runGuarded(() => api.deleteSpareTemplate(id));
    await refreshFromApi(silent: true);
  }

  // ---- Notifications ----

  Future<void> markAllNotificationsRead() async {
    await _runGuarded(() => api.markAllNotificationsRead());
    await refreshFromApi(silent: true);
  }

  Future<void> markNotificationRead(int id) async {
    await _runGuarded(() => api.markNotificationRead(id));
    await refreshFromApi(silent: true);
  }

  Future<void> clearAllNotifications() async {
    await _runGuarded(() => api.clearAllNotifications());
    await refreshFromApi(silent: true);
  }
}
