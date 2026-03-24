import 'package:flutter_test/flutter_test.dart';
import 'package:pureh2o_app/main.dart';

void main() {
  testWidgets('App launches with login screen', (WidgetTester tester) async {
    await tester.pumpWidget(const PureH2OApp());
    expect(find.text('PureH2O'), findsOneWidget);
    expect(find.text('Sign in to your account'), findsOneWidget);
  });
}
