import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:pureh2o_admin/core/app_error.dart';
import 'package:pureh2o_admin/models/admin_models.dart';
import 'package:pureh2o_admin/providers/admin_state.dart';
import 'package:pureh2o_admin/screens/clients_screen.dart';
import 'package:pureh2o_admin/screens/more_screen.dart';
import 'package:pureh2o_admin/services/api_service.dart';
import 'package:pureh2o_admin/services/cache_service.dart';
import 'package:pureh2o_admin/services/notification_service.dart';
import 'package:pureh2o_admin/widgets/connectivity_banner.dart';
import 'package:pureh2o_admin/widgets/product_avatar.dart';

void main() {
  AdminState makeState() {
    final cache = CacheService();
    return AdminState(
      cache: cache,
      api: ApiService(cache),
      notificationsService: NotificationService(),
    );
  }

  setUp(() {
    SharedPreferences.setMockInitialValues({'admin_auth_token': 'admin_tok'});
  });

  test('AppErrorFormatter separates internet errors from validation and server errors', () {
    final net = AppErrorFormatter.describe(TimeoutException('timed out'));
    expect(net.kind, AppErrorKind.internet);
    expect(net.title, 'Internet Timeout');

    final srv = AppErrorFormatter.describe(ApiException('Server down', statusCode: 502));
    expect(srv.kind, AppErrorKind.server);

    final val = AppErrorFormatter.describe(ApiException('Phone already exists', statusCode: 400));
    expect(val.kind, AppErrorKind.validation);
    expect(val.message, 'Phone already exists.');
  });

  test('AssignmentReportData and ServiceReportData parse rich backend payloads', () {
    final assignRep = AssignmentReportData.fromJson({
      'total_clients': 12,
      'total_assignments': 18,
      'total_products': 4,
      'filtered_summary': {
        'active_assignments': 15,
        'inactive_assignments': 3,
        'filtered_count': 1,
      },
      'parts_sales_items': [
        {'spare_name': 'Sediment Filter', 'count': 9},
      ],
      'products_filter': [
        {'id': 1, 'name': 'Pure Elite'},
      ],
      'assignments': [
        {
          'id': 42,
          'client_id': 7,
          'client_name': 'Ravi',
          'client_phone': '+919876543210',
          'product_id': 1,
          'product_name': 'Pure Elite',
          'product_image': '/media/products/elite.png',
          'assigned_date': '2026-12-01',
          'installation_label': 'Kitchen',
          'is_active': true,
          'warranty_status': 'Active',
        },
      ],
    });
    expect(assignRep.activeAssignments, 15);
    expect(assignRep.partsSalesItems.first.spareName, 'Sediment Filter');
    expect(assignRep.assignments.first.productImage, '/media/products/elite.png');

    final srvRep = ServiceReportData.fromJson({
      'overview': {
        'total_jobs': 5,
        'completed_jobs': 4,
        'total_revenue': 4000,
        'paid_revenue': 3200,
        'pending_revenue': 800,
        'completion_rate': 80,
      },
      'technician_metrics': [
        {
          'id': 2,
          'name': 'Arun',
          'total_jobs': 5,
          'completed_jobs': 4,
          'completion_rate': 80,
          'paid_revenue': 3200,
        },
      ],
      'service_type_breakdown': [
        {'service_type': 'Membrane Check', 'count': 3, 'revenue': 2400},
      ],
      'records': [],
    });
    expect(srvRep.totalJobs, 5);
    expect(srvRep.paidRevenue, 3200);
    expect(srvRep.technicianMetrics.first.name, 'Arun');
  });

  testWidgets('ConnectivityBanner stays visible offline and auto-hides after Online', (tester) async {
    final state = makeState();
    addTearDown(state.dispose);

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(
          home: Scaffold(bottomNavigationBar: ConnectivityBanner()),
        ),
      ),
    );

    expect(find.byKey(const Key('admin_connectivity_offline')), findsNothing);
    state.setOnlineStatusForTest(false);
    await tester.pump();
    expect(find.text('Offline'), findsOneWidget);

    state.setOnlineStatusForTest(true);
    await tester.pump();
    expect(find.text('Online'), findsOneWidget);

    await tester.pump(const Duration(seconds: 4));
    expect(find.byKey(const Key('admin_connectivity_online')), findsNothing);
  });

  testWidgets('Pending client uses Approve & Assign without standalone Approve button', (tester) async {
    final state = makeState();
    addTearDown(state.dispose);

    state.clients = [
      const AdminClientItem(
        id: 10,
        username: 'Pending User',
        email: 'p@example.com',
        phone: '+919999988888',
        address: 'Calicut',
        location: 'Calicut',
        isApproved: false,
        isActive: true,
        isBlocked: false,
        unreadNotifications: 0,
        assignedProductsCount: 0,
        assignedProducts: [],
        spareAlertsCount: 0,
        overdueAlertsCount: 0,
        createdAt: '2026-12-01',
        spareAlertLeadDays: 7,
      ),
    ];

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(home: Scaffold(body: ClientsScreen())),
      ),
    );

    expect(find.text('Approve & Assign'), findsOneWidget);
    expect(find.widgetWithText(ElevatedButton, 'Approve'), findsNothing);
  });

  testWidgets('AssignPurifierSheet shows product photos and omits Serial Number', (tester) async {
    final state = makeState();
    addTearDown(state.dispose);

    state.products = [
      const CatalogProduct(
        id: 5,
        name: 'Aqua Pro RO',
        description: '12L',
        image: '/media/products/aqua.png',
        primaryImageUrl: '/media/products/aqua.png',
        createdAt: '2026-12-01',
        spares: [],
        variants: [],
        warrantyComponents: [],
      ),
    ];

    const client = AdminClientItem(
      id: 11,
      username: 'Test Client',
      email: 't@example.com',
      phone: '+919876543210',
      address: 'Kochi',
      location: 'Kochi',
      isApproved: false,
      isActive: true,
      isBlocked: false,
      unreadNotifications: 0,
      assignedProductsCount: 0,
      assignedProducts: [],
      spareAlertsCount: 0,
      overdueAlertsCount: 0,
      createdAt: '2026-12-01',
      spareAlertLeadDays: 7,
    );

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(
          home: Scaffold(body: AssignPurifierSheet(client: client)),
        ),
      ),
    );

    expect(find.byType(ProductPhotoThumb), findsWidgets);
    expect(find.textContaining('Serial'), findsNothing);
    expect(find.text('Approve & Assign Purifier'), findsOneWidget);
    await tester.drag(find.byType(ListView).first, const Offset(0, -600));
    await tester.pumpAndSettle();
    expect(find.text('Approve & Assign'), findsOneWidget);
  });

  testWidgets('MoreScreen shows Privacy Policy without Check for Updates', (tester) async {
    final state = makeState();
    addTearDown(state.dispose);

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(home: Scaffold(body: MoreScreen())),
      ),
    );

    expect(find.text('Check for Updates'), findsNothing);
    await tester.drag(find.byType(ListView), const Offset(0, -600));
    await tester.pumpAndSettle();
    expect(find.text('Privacy Policy'), findsOneWidget);
    expect(find.text('App Version'), findsOneWidget);
  });
}
