import 'dart:convert';
import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/home_page.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'support.dart';

void main() {
  late FakeBridge bridge;
  late Directory tmp;

  setUp(() {
    bridge = FakeBridge();
    tmp = Directory.systemTemp.createTempSync('store');
  });

  Future<StoreController> pump(WidgetTester tester, Map<String, dynamic> body) async {
    const settings = ShelfSettings(url: 'https://cloud.test/apps', user: 'appstore', password: 'pw');
    final mock = MockClient((req) async {
      if (req.url.path.endsWith('index.json')) return http.Response(jsonEncode(body), 200);
      return http.Response.bytes(utf8.encode('apk!'), 200);
    });
    final c = StoreController(
      settings: settings,
      bridge: bridge,
      client: ShelfClient(settings, client: mock),
      cacheDir: () async => tmp,
    );
    await tester.runAsync(c.refresh);
    await tester.pumpWidget(MaterialApp(home: HomePage(controller: c)));
    return c;
  }

  testWidgets('lists the shelf with Install for a missing app and Open for a current one', (tester) async {
    bridge.have['com.kuhy.other'] = Installed(code: 2, name: '1.0.2', signer: kuhySigner);
    await pump(
      tester,
      index([
        demo([version(3)]),
        demo([version(2)], pkg: 'com.kuhy.other', name: 'Other'),
      ]),
    );
    expect(find.text('Demo'), findsOneWidget);
    expect(find.text('Other'), findsOneWidget);
    expect(find.widgetWithText(FilledButton, 'Install'), findsOneWidget);
    expect(find.widgetWithText(OutlinedButton, 'Open'), findsOneWidget);
    expect(find.textContaining('not installed'), findsOneWidget);
  });

  testWidgets('an older build on the phone shows Update', (tester) async {
    bridge.have['com.kuhy.demo'] = Installed(code: 2, name: '1.0.2', signer: kuhySigner);
    await pump(
      tester,
      index([
        demo([version(3), version(2)]),
      ]),
    );
    expect(find.widgetWithText(FilledButton, 'Update'), findsWidgets);
    expect(find.textContaining('installed 1.0.2 (2)'), findsOneWidget);
  });

  testWidgets('a build signed with another key offers nothing and says why', (tester) async {
    bridge.have['com.kuhy.demo'] = Installed(code: 1, name: '1.0.1', signer: 'debugkey');
    await pump(
      tester,
      index([
        demo([version(3)]),
      ]),
    );
    final button = tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Update'));
    expect(button.onPressed, isNull);
    expect(find.textContaining('signed with another key'), findsOneWidget);
  });
}
