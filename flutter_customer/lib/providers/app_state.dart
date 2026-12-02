import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/material.dart';
import 'package:package_info_plus/package_info_plus.dart';

import '../core/app_error.dart';
import '../models/models.dart';
import '../services/api_service.dart';
import '../services/cache_service.dart';
import '../services/location_service.dart';
import '../services/notification_service.dart';

enum ConnectivityBannerState {
  hidden,
  offline,
  onlineRecovered,
}

class AppState extends ChangeNotifier with WidgetsBindingObserver {
  final CacheService cache;
  final ApiService api;
  final NotificationService notificationsService;
  final LocationService locationService;
  final Duration onlineBannerDuration;

  bool _initialized = false;
  bool _isAuthenticated = false;
  bool _isOnline = true;
  bool _isSyncing = false;
  int _selectedTab = 0;
  DateTime? _lastSyncedAt;

  String _serverUrl = CacheService.defaultServerUrl;
  UserProfile? _profile;
  SupportContact _support = SupportContact.fallback;
  List<AssignedProduct> _products = const [];
  List<SpareAlert> _spareAlerts = const [];
  List<AppNotification> _notifications = const [];
  final Map<int, List<SpareTimelineItem>> _sparesByProduct = {};

  String _installedVersion = '1.0.5';
  int _installedVersionCode = 6;

  String _lastSyncSignature = '';
  ConnectivityBannerState _connectivityBanner = ConnectivityBannerState.hidden;
  Timer? _pollTimer;
  Timer? _onlineBannerTimer;
  StreamSubscription<List<ConnectivityResult>>? _connSub;

  AppState({
    required this.cache,
    required this.api,
    required this.notificationsService,
    LocationService? locationService,
    this.onlineBannerDuration = const Duration(seconds: 3),
  }) : locationService = locationService ?? LocationService();

  bool get initialized => _initialized;
  bool get isAuthenticated => _isAuthenticated;
  bool get isOnline => _isOnline;
  ConnectivityBannerState get connectivityBanner => _connectivityBanner;
  bool get isSyncing => _isSyncing;
  int get selectedTab => _selectedTab;
  DateTime? get lastSyncedAt => _lastSyncedAt;
  String get serverUrl => _serverUrl;
  UserProfile? get profile => _profile;
  SupportContact get support => _support;
  List<AssignedProduct> get products => _products;
  List<SpareAlert> get spareAlerts => _spareAlerts;
  List<AppNotification> get notifications => _notifications;
  int get unreadNotificationCount => _notifications.where((n) => !n.isRead).length;
  String get installedVersion => _installedVersion;
  int get installedVersionCode => _installedVersionCode;

  List<SpareTimelineItem> sparesForProduct(int clientProductId) =>
      _sparesByProduct[clientProductId] ?? const [];

  void setTab(int index) {
    if (_selectedTab == index) return;
    _selectedTab = index;
    notifyListeners();
  }

  Future<void> bootstrap() async {
    WidgetsBinding.instance.addObserver(this);
    _serverUrl = await cache.getServerUrl();

    try {
      final pkg = await PackageInfo.fromPlatform();
      _installedVersion = pkg.version;
      _installedVersionCode = int.tryParse(pkg.buildNumber) ?? 1;
    } catch (_) {}

    final token = await cache.getToken();
    _isAuthenticated = token != null && token.isNotEmpty;

    await _hydrateFromCache();
    _initialized = true;
    notifyListeners();

    await notificationsService.initialize(
      api: api,
      onNotificationTap: _handleNotificationTap,
      onIncomingPush: () => syncAll(silent: true),
    );

    final initialConn = await Connectivity().checkConnectivity();
    final startOnline = !initialConn.contains(ConnectivityResult.none);
    updateConnectivityStatus(startOnline, announceOnline: startOnline);
    _connSub = Connectivity().onConnectivityChanged.listen((results) {
      final nowOnline = !results.contains(ConnectivityResult.none);
      if (nowOnline != _isOnline) {
        updateConnectivityStatus(nowOnline, announceOnline: nowOnline);
        if (nowOnline) {
          syncAll(silent: true);
        }
      }
    });

    _startPolling();
    if (_isOnline) {
      if (_isAuthenticated) {
        unawaited(syncAll(silent: true));
        unawaited(notificationsService.syncDeviceToken(api));
      }
    }
  }

  void updateConnectivityStatus(bool nowOnline, {bool announceOnline = false}) {
    _isOnline = nowOnline;
    if (!nowOnline) {
      _onlineBannerTimer?.cancel();
      _connectivityBanner = ConnectivityBannerState.offline;
      notifyListeners();
      return;
    }

    if (announceOnline) {
      _connectivityBanner = ConnectivityBannerState.onlineRecovered;
      _onlineBannerTimer?.cancel();
      _onlineBannerTimer = Timer(onlineBannerDuration, () {
        if (_isOnline && _connectivityBanner == ConnectivityBannerState.onlineRecovered) {
          _connectivityBanner = ConnectivityBannerState.hidden;
          notifyListeners();
        }
      });
    } else {
      _connectivityBanner = ConnectivityBannerState.hidden;
    }
    notifyListeners();
  }

  void _requireOnlineForWrite() {
    if (!_isOnline) {
      throw ApiException(
        'No internet connection. Please connect to Wi-Fi or mobile data and try again.',
        kind: AppErrorKind.internet,
      );
    }
  }

  void _handleNotificationTap(String? payload) {
    if (!_isAuthenticated) return;
    if (payload != null && payload.contains('product')) {
      setTab(1);
    } else {
      setTab(2);
    }
  }

  Future<void> _hydrateFromCache() async {
    _lastSyncedAt = await cache.getLastSynced();
    final supportJson = await cache.getSupport();
    if (supportJson != null) _support = SupportContact.fromJson(supportJson);

    final profileJson = await cache.getProfile();
    if (profileJson != null) _profile = UserProfile.fromJson(profileJson);

    final dashJson = await cache.getDashboard();
    if (dashJson != null) _applyDashboardJson(dashJson);

    final notifJson = await cache.getNotifications();
    if (notifJson != null) {
      _notifications = notifJson
          .whereType<Map<String, dynamic>>()
          .map(AppNotification.fromJson)
          .toList();
    }

    for (final p in _products) {
      final cachedSpares = await cache.getProductSpares(p.id);
      if (cachedSpares != null) {
        _sparesByProduct[p.id] = cachedSpares
            .whereType<Map<String, dynamic>>()
            .map(SpareTimelineItem.fromJson)
            .toList();
      }
    }
  }

  void _applyDashboardJson(Map<String, dynamic> data) {
    final rawProducts = (data['products'] as List?) ?? const [];
    final rawAlerts = (data['spare_alerts'] as List?) ?? const [];
    _products = rawProducts
        .whereType<Map<String, dynamic>>()
        .map(AssignedProduct.fromJson)
        .toList();
    _spareAlerts = rawAlerts
        .whereType<Map<String, dynamic>>()
        .map(SpareAlert.fromJson)
        .toList();
  }

  void _startPolling() {
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (_isAuthenticated && _isOnline) {
        syncAll(silent: true);
      }
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _startPolling();
      unawaited(
        Connectivity().checkConnectivity().then((results) {
          final nowOnline = !results.contains(ConnectivityResult.none);
          if (nowOnline != _isOnline) {
            updateConnectivityStatus(nowOnline, announceOnline: nowOnline);
          }
          if (nowOnline && _isAuthenticated) {
            syncAll(silent: true);
          }
        }).catchError((_) {}),
      );
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.inactive) {
      _pollTimer?.cancel();
    }
  }

  Future<void> updateServerUrl(String rawUrl) async {
    await cache.setServerUrl(rawUrl);
    _serverUrl = await cache.getServerUrl();
    notifyListeners();
  }

  Future<void> login(String phoneOrUsername) async {
    _requireOnlineForWrite();
    final res = await api.loginWithPhone(phoneOrUsername);
    final token = (res['token'] ?? '').toString();
    final userMap = Map<String, dynamic>.from((res['user'] as Map?) ?? {});
    if (token.isEmpty) {
      throw ApiException('Invalid login response from server.');
    }
    final user = UserProfile.fromJson(userMap);
    await cache.saveSession(token, user.username);
    await cache.saveProfile(userMap);
    _profile = user;
    _isAuthenticated = true;
    _selectedTab = 0;
    notifyListeners();

    unawaited(syncAll(silent: false));
    unawaited(notificationsService.syncDeviceToken(api));
  }

  Future<String> register({
    required String username,
    required String phone,
    String email = '',
    String address = '',
    String location = '',
  }) async {
    _requireOnlineForWrite();
    final res = await api.registerClient(
      username: username,
      phone: phone,
      email: email,
      address: address,
      location: location,
    );
    return (res['message'] ?? 'Registration submitted! Please wait for admin approval.')
        .toString();
  }

  Future<void> logout() async {
    await cache.clearSession();
    _isAuthenticated = false;
    _profile = null;
    _products = const [];
    _spareAlerts = const [];
    _notifications = const [];
    _sparesByProduct.clear();
    _lastSyncSignature = '';
    _selectedTab = 0;
    notifyListeners();
  }

  Future<void> deleteAccount() async {
    _requireOnlineForWrite();
    await api.deleteMyAccount();
    await logout();
  }

  /// Silently syncs dashboard, notifications, profile, and support contact in-place.
  /// Never resets active tab or scroll position; only notifies if data actually changed.
  Future<void> syncAll({bool silent = true}) async {
    if (!_isAuthenticated || _isSyncing) return;
    _isSyncing = true;
    if (!silent) notifyListeners();

    try {
      Map<String, dynamic>? dash;
      List<dynamic>? notifs;
      Map<String, dynamic>? prof;
      Map<String, dynamic>? supp;

      await Future.wait<void>([
        api.fetchDashboard().then<void>((v) => dash = v).catchError((_) {}),
        api.fetchNotifications().then<void>((v) => notifs = v).catchError((_) {}),
        api.fetchProfile().then<void>((v) => prof = v).catchError((_) {}),
        api.fetchSupportContact().then<void>((v) => supp = v).catchError((_) {}),
      ]);

      final signature = jsonEncode([dash, notifs, prof, supp]);
      final changed = signature != _lastSyncSignature;

      if (dash != null) await cache.saveDashboard(dash!);
      if (notifs != null) await cache.saveNotifications(notifs!);
      if (prof != null) await cache.saveProfile(prof!);
      if (supp != null && supp!.isNotEmpty) await cache.saveSupport(supp!);

      if (changed) {
        _lastSyncSignature = signature;
        if (dash != null) _applyDashboardJson(dash!);
        if (notifs != null) {
          _notifications = notifs!
              .whereType<Map<String, dynamic>>()
              .map(AppNotification.fromJson)
              .toList();
        }
        if (prof != null) _profile = UserProfile.fromJson(prof!);
        if (supp != null && supp!.isNotEmpty) _support = SupportContact.fromJson(supp!);
      }
      _lastSyncedAt = DateTime.now();
    } catch (_) {
      // Stay seamlessly on cached offline data without interrupting user
    } finally {
      _isSyncing = false;
      notifyListeners();
    }
  }

  Future<List<SpareTimelineItem>> loadProductSpares(int clientProductId) async {
    if (_isOnline) {
      try {
        final raw = await api.fetchProductSpares(clientProductId);
        await cache.saveProductSpares(clientProductId, raw);
        final list = raw
            .whereType<Map<String, dynamic>>()
            .map(SpareTimelineItem.fromJson)
            .toList();
        _sparesByProduct[clientProductId] = list;
        notifyListeners();
        return list;
      } catch (_) {}
    }
    return sparesForProduct(clientProductId);
  }

  List<SpareHistoryItem> cachedSpareHistory(int clientProductId, int spareId) {
    final spares = sparesForProduct(clientProductId);
    for (final s in spares) {
      if (s.spareId == spareId) return s.history;
    }
    return const [];
  }

  Future<List<SpareHistoryItem>> loadSpareHistory(
    int clientProductId,
    int spareId, {
    List<SpareHistoryItem> fallback = const [],
  }) async {
    final baseFallback = fallback.isNotEmpty ? fallback : cachedSpareHistory(clientProductId, spareId);
    if (_isOnline) {
      try {
        final raw = await api.fetchSpareHistory(clientProductId, spareId);
        return raw
            .whereType<Map>()
            .map((e) => SpareHistoryItem.fromJson(Map<String, dynamic>.from(e)))
            .toList();
      } catch (_) {}
    }
    return baseFallback;
  }

  Future<String> markSpareReplaced({
    required int clientProductId,
    required int spareId,
    required String note,
    String? replacementDate,
  }) async {
    _requireOnlineForWrite();
    final res = await api.markSpareReplaced(
      clientProductId: clientProductId,
      spareId: spareId,
      note: note,
      replacementDate: replacementDate,
    );
    await Future.wait([
      loadProductSpares(clientProductId),
      syncAll(silent: true),
    ]);
    return (res['message'] ?? 'Spare marked as replaced.').toString();
  }

  Future<void> markNotificationRead(int id) async {
    _notifications = _notifications
        .map((n) => n.id == id ? n.copyWith(isRead: true) : n)
        .toList();
    notifyListeners();
    await cache.saveNotifications(
      _notifications.map((n) => {
        'id': n.id,
        'title': n.title,
        'message': n.message,
        'notification_type': n.notificationType,
        'is_read': n.isRead,
        'created_at': n.createdAt,
        'redirect_url': n.redirectUrl,
      }).toList(),
    );
    if (_isOnline) {
      try {
        await api.markNotificationRead(id);
      } catch (_) {}
    }
  }

  Future<void> markAllNotificationsRead() async {
    _notifications = _notifications.map((n) => n.copyWith(isRead: true)).toList();
    notifyListeners();
    if (_isOnline) {
      try {
        await api.markAllNotificationsRead();
        await syncAll(silent: true);
      } catch (_) {}
    }
  }

  Future<void> clearAllNotifications() async {
    _notifications = const [];
    notifyListeners();
    await cache.saveNotifications(const []);
    if (_isOnline) {
      try {
        await api.clearAllNotifications();
      } catch (_) {}
    }
  }

  Future<void> updateProfile({
    required String username,
    required String phone,
    required String email,
    required String address,
    required String location,
  }) async {
    _requireOnlineForWrite();
    final res = await api.updateProfile({
      'username': username,
      'phone': phone,
      'email': email,
      'address': address,
      'location': location,
    });
    final userMap = res['user'] is Map
        ? Map<String, dynamic>.from(res['user'] as Map)
        : res;
    _profile = UserProfile.fromJson(userMap);
    await cache.saveProfile(userMap);
    notifyListeners();
  }

  Future<String> updateLocation(String location) async {
    _requireOnlineForWrite();
    final cleaned = location.trim();
    if (cleaned.isEmpty) {
      throw ApiException('Location value is empty.', kind: AppErrorKind.validation);
    }
    final res = await api.updateProfile({'location': cleaned});
    final userMap = res['user'] is Map
        ? Map<String, dynamic>.from(res['user'] as Map)
        : res;
    _profile = UserProfile.fromJson(userMap);
    await cache.saveProfile(userMap);
    notifyListeners();
    return _profile?.location.isNotEmpty == true ? _profile!.location : cleaned;
  }

  Future<void> uploadProfilePhoto(File file) async {
    _requireOnlineForWrite();
    final res = await api.uploadProfilePhoto(file);
    final userMap = res['user'] is Map
        ? Map<String, dynamic>.from(res['user'] as Map)
        : res;
    _profile = UserProfile.fromJson(userMap);
    await cache.saveProfile(userMap);
    notifyListeners();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _onlineBannerTimer?.cancel();
    _connSub?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}
