import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:pureh2o_customer/core/app_error.dart';
import 'package:pureh2o_customer/models/models.dart';
import 'package:pureh2o_customer/providers/app_state.dart';
import 'package:pureh2o_customer/screens/profile_screen.dart';
import 'package:pureh2o_customer/services/api_service.dart';
import 'package:pureh2o_customer/services/cache_service.dart';
import 'package:pureh2o_customer/services/location_service.dart';
import 'package:pureh2o_customer/services/notification_service.dart';
import 'package:pureh2o_customer/widgets/connectivity_banner.dart';
import 'package:pureh2o_customer/widgets/mark_replaced_dialog.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeLocationService extends LocationService {
  bool gpsEnabled;
  LocationPermissionState permissionState;
  LocationCoordinates coordinates;
  int openLocationSettingsCalls = 0;

  _FakeLocationService({
    this.gpsEnabled = false,
    this.permissionState = LocationPermissionState.granted,
    this.coordinates = const LocationCoordinates(latitude: 10.812345, longitude: 76.192345),
  });

  @override
  Future<bool> isGpsEnabled() async => gpsEnabled;

  @override
  Future<void> openLocationSettings() async {
    openLocationSettingsCalls += 1;
  }

  @override
  Future<LocationPermissionState> checkPermission() async => permissionState;

  @override
  Future<LocationPermissionState> requestPermission() async => permissionState;

  @override
  Future<LocationCoordinates> getCurrentPosition() async {
    if (!gpsEnabled) {
      throw const LocationServiceException(LocationIssueType.gpsDisabled, 'GPS off');
    }
    return coordinates;
  }
}

void main() {
  test('CacheService normalizes server URLs and defaults to https://pureh20.in/', () {
    expect(CacheService.normalizeServerUrl(''), 'https://pureh20.in/');
    expect(CacheService.normalizeServerUrl('pureh20.in'), 'https://pureh20.in/');
    expect(CacheService.normalizeServerUrl('http://192.168.1.5:8000'), 'http://192.168.1.5:8000/');
    expect(CacheService.normalizeServerUrl('127.0.0.1:8000'), 'http://127.0.0.1:8000/');
  });

  test('CacheService persists and restores offline dashboard data', () async {
    SharedPreferences.setMockInitialValues({});
    final cache = CacheService();
    await cache.saveDashboard({
      'role': 'client',
      'products': [
        {
          'id': 1,
          'product_display_name': 'Aqua V5 RO',
          'assignment_display_name': 'Kitchen Purifier',
          'assigned_date': '2026-10-01',
          'has_warranty': true,
          'is_warranty_active': true,
          'warranty_status_label': 'Active until 2027',
        }
      ],
      'spare_alerts': [],
    });

    final restored = await cache.getDashboard();
    expect(restored, isNotNull);
    final products = (restored!['products'] as List)
        .map((e) => AssignedProduct.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    expect(products.length, 1);
    expect(products.first.assignmentName, 'Kitchen Purifier');
    expect(products.first.isWarrantyActive, isTrue);
  });

  testWidgets('ProfileScreen shows Privacy Policy and Delete Account without Check for Updates', (tester) async {
    SharedPreferences.setMockInitialValues({'auth_token': 'tok'});
    var deletedCalled = false;
    final mockHttp = MockClient((request) async {
      if (request.url.path.endsWith('account/delete/')) {
        deletedCalled = true;
        return http.Response(jsonEncode({'message': 'Deleted'}), 200);
      }
      return http.Response('{}', 200);
    });
    final cache = CacheService();
    final state = AppState(
      cache: cache,
      api: ApiService(cache, client: mockHttp),
      notificationsService: NotificationService(),
    );
    addTearDown(state.dispose);

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(home: Scaffold(body: ProfileScreen())),
      ),
    );

    expect(find.text('Check for Updates'), findsNothing);
    expect(find.text('Privacy Policy'), findsOneWidget);
    expect(find.text('Delete Account'), findsOneWidget);

    await tester.ensureVisible(find.text('Delete Account'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete Account'));
    await tester.pumpAndSettle();

    expect(find.text('Delete Account Permanently?'), findsOneWidget);
    await tester.tap(find.widgetWithText(ElevatedButton, 'Delete Account'));
    await tester.pumpAndSettle();
    expect(deletedCalled, isTrue);
  });

  test('SpareTimelineItem parses spare change history entries and next_change fallback', () {
    final item = SpareTimelineItem.fromJson({
      'spare_id': 7,
      'spare_name': 'Sediment Filter',
      'duration': '6 months',
      'duration_days': 180,
      'next_change': '2027-05-01',
      'days_left': 0,
      'actual_days_left': -2,
      'needs_change': true,
      'client_response': 'accepted',
      'response_note': 'Technician: Raju',
      'history': [
        {
          'id': 11,
          'action': 'accepted',
          'actor_username': 'arun',
          'previous_due_date': '2026-11-01',
          'new_due_date': '2027-05-01',
          'previous_duration_days': 180,
          'new_duration_days': 180,
          'note': 'Technician: Raju',
          'created_at': '2026-11-30T10:15:00Z',
        },
      ],
    });
    expect(item.spareId, 7);
    expect(item.dueDate, '2027-05-01');
    expect(item.daysLeft, -2);
    expect(item.status, 'overdue');
    expect(item.history.length, 1);
    expect(item.history.first.actionLabel, 'Replaced');
    expect(item.history.first.actorUsername, 'arun');
    expect(item.history.first.note, 'Technician: Raju');
  });

  test('AppErrorFormatter distinguishes internet errors from server and location errors', () {
    final timeoutInfo = AppErrorFormatter.describe(
      TimeoutException('Future not completed', const Duration(seconds: 15)),
    );
    expect(timeoutInfo.kind, AppErrorKind.internet);
    expect(timeoutInfo.isInternetError, isTrue);
    expect(timeoutInfo.title, 'Internet Timeout');
    expect(timeoutInfo.message, isNot(contains('Future not completed')));

    final rawTimeoutStringInfo = AppErrorFormatter.describe(
      'TimeoutException after 0:00:15.000000: Future not completed',
    );
    expect(rawTimeoutStringInfo.kind, AppErrorKind.internet);
    expect(rawTimeoutStringInfo.message, isNot(contains('TimeoutException')));

    final socketInfo = AppErrorFormatter.describe(
      const SocketException('Failed host lookup: pureh20.in'),
    );
    expect(socketInfo.kind, AppErrorKind.internet);
    expect(socketInfo.title, 'Internet Connection Error');

    final validationInfo = AppErrorFormatter.describe(
      ApiException('Technician or company name is required.', statusCode: 400),
    );
    expect(validationInfo.kind, AppErrorKind.validation);
    expect(validationInfo.isInternetError, isFalse);

    final locationInfo = AppErrorFormatter.describe(
      const LocationServiceException(LocationIssueType.gpsDisabled, 'GPS is turned off.'),
    );
    expect(locationInfo.kind, AppErrorKind.location);
    expect(locationInfo.title, 'Location Issue');
  });

  testWidgets('ConnectivityBanner stays visible offline and auto-hides after showing Online', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final cache = CacheService();
    final state = AppState(
      cache: cache,
      api: ApiService(cache),
      notificationsService: NotificationService(),
      onlineBannerDuration: const Duration(milliseconds: 500),
    );

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(
          home: Scaffold(
            bottomNavigationBar: ConnectivityBanner(),
            body: SizedBox.shrink(),
          ),
        ),
      ),
    );

    state.updateConnectivityStatus(false);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('connectivity_banner_offline')), findsOneWidget);
    expect(find.text('Offline'), findsOneWidget);

    await tester.pump(const Duration(seconds: 1));
    expect(find.byKey(const Key('connectivity_banner_offline')), findsOneWidget);

    state.updateConnectivityStatus(true, announceOnline: true);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    expect(find.byKey(const Key('connectivity_banner_online')), findsOneWidget);
    expect(find.text('Online'), findsOneWidget);

    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('connectivity_banner_online')), findsNothing);
    expect(find.text('Online'), findsNothing);
  });

  testWidgets('Location update checks GPS, redirects to settings when off, and saves automatically on return', (tester) async {
    SharedPreferences.setMockInitialValues({
      'auth_token': 'test-token',
    });

    final cache = CacheService();
    await cache.saveProfile({
      'id': 1,
      'username': 'anas',
      'email': 'anas@example.com',
      'phone': '+919876543210',
      'address': 'Main Road',
      'location': '',
      'google_maps_directions_url': '',
      'role': 'client',
      'is_approved': true,
      'spare_alert_lead_days': 30,
      'logo': '',
    });
    final mockHttp = MockClient((request) async {
      if (request.url.path.endsWith('profile/update/')) {
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        return http.Response(
          jsonEncode({
            'id': 1,
            'username': 'anas',
            'email': 'anas@example.com',
            'phone': '+919876543210',
            'address': 'Main Road',
            'location': body['location'],
            'google_maps_directions_url': 'https://maps.google.com/?q=${body['location']}',
            'role': 'client',
            'is_approved': true,
            'spare_alert_lead_days': 30,
            'logo': '',
          }),
          200,
        );
      }
      return http.Response('{}', 200);
    });

    final fakeLocation = _FakeLocationService(
      gpsEnabled: false,
      permissionState: LocationPermissionState.granted,
      coordinates: const LocationCoordinates(latitude: 10.812345, longitude: 76.192345),
    );
    final state = AppState(
      cache: cache,
      api: ApiService(cache, client: mockHttp),
      notificationsService: NotificationService(),
      locationService: fakeLocation,
    );
    addTearDown(state.dispose);
    await state.updateServerUrl('https://pureh20.in');
    final profileJson = await cache.getProfile();
    expect(profileJson, isNotNull);

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(
          home: Scaffold(body: ProfileScreen()),
        ),
      ),
    );

    await tester.tap(find.text('Update GPS'));
    await tester.pumpAndSettle();

    expect(find.text('GPS is Turned Off'), findsOneWidget);
    expect(find.text('Turn On GPS'), findsOneWidget);

    await tester.tap(find.text('Turn On GPS'));
    await tester.pump();
    expect(fakeLocation.openLocationSettingsCalls, 1);
    expect(find.textContaining('Turn on GPS in Settings'), findsOneWidget);

    // Simulate enabling GPS in Android settings and returning to app
    fakeLocation.gpsEnabled = true;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();

    expect(state.profile?.location, '10.812345, 76.192345');
    expect(find.text('10.812345, 76.192345'), findsWidgets);
  });

  testWidgets('MarkReplacedDialog shows friendly internet error instead of raw TimeoutException', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final cache = CacheService();
    final timeoutClient = MockClient((_) async {
      throw TimeoutException('Future not completed', const Duration(seconds: 15));
    });
    final state = AppState(
      cache: cache,
      api: ApiService(cache, client: timeoutClient),
      notificationsService: NotificationService(),
    );
    addTearDown(state.dispose);

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: MaterialApp(
          home: Builder(
            builder: (context) => Scaffold(
              body: ElevatedButton(
                onPressed: () => showMarkReplacedDialog(
                  context,
                  clientProductId: 1,
                  spareId: 2,
                  spareName: 'test1',
                  productName: 'machine',
                ),
                child: const Text('Open'),
              ),
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.text('Open'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Self Replaced'));
    await tester.pump();
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();

    expect(find.text('Internet Timeout'), findsOneWidget);
    expect(find.textContaining('Connection timed out.'), findsOneWidget);
    expect(find.textContaining('TimeoutException'), findsNothing);
    expect(find.textContaining('Future not completed'), findsNothing);
  });
}
