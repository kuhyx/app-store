import 'dart:convert';
import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/app_page.dart';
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
      if (req.url.path.endsWith('index.json.gz')) return packedList(body);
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
    await tester.tap(find.text('Demo'));
    await tester.pumpAndSettle();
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
    final button = tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Other key'));
    expect(button.onPressed, isNull);
    await tester.tap(find.text('Demo'));
    await tester.pumpAndSettle();
    expect(find.textContaining('signed with another key'), findsOneWidget);
  });

  testWidgets('a build newer than the shelf shows Open, not a dead Update', (tester) async {
    bridge.have['com.kuhy.demo'] = Installed(code: 9, name: '1.0.9', signer: kuhySigner);
    await pump(
      tester,
      index([
        demo([version(3)]),
      ]),
    );
    expect(find.widgetWithText(OutlinedButton, 'Open'), findsOneWidget);
    expect(find.text('Update'), findsNothing);
  });

  testWidgets('an install in flight shows one bar on the app page, not one per version', (tester) async {
    bridge.have['com.kuhy.demo'] = Installed(code: 1, name: '1.0.1', signer: kuhySigner);
    final c = await pump(
      tester,
      index([
        demo([version(3), version(2)]),
      ]),
    );
    c.jobs['com.kuhy.demo'] = const Job('installing');
    await tester.pumpWidget(
      MaterialApp(
        home: AppPage(controller: c, app: c.catalog!.apps.single),
      ),
    );
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    final rows = tester.widgetList<FilledButton>(find.byType(FilledButton));
    expect(rows, hasLength(2));
    expect(rows.every((b) => b.onPressed == null), isTrue);
  });

  for (final (size, scale) in [
    (const Size(360, 640), 1.0),
    (const Size(412, 915), 1.0),
    (const Size(412, 915), 2.0),
    (const Size(915, 412), 1.0),
  ]) {
    testWidgets('70 apps are all reached on a $size screen at text scale $scale, page by page', (tester) async {
      tester.view
        ..devicePixelRatio = 1
        ..physicalSize = size;
      tester.platformDispatcher.textScaleFactorTestValue = scale;
      addTearDown(tester.view.reset);
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await pump(
        tester,
        index([
          for (var i = 0; i < 70; i++) demo([version(3)], pkg: 'com.kuhy.a$i', name: 'App $i'),
        ]),
      );
      expect(tester.takeException(), isNull);
      final seen = <String>{};
      while (true) {
        for (var i = 0; i < 70; i++) {
          final name = find.text('App $i');
          if (name.evaluate().isEmpty) continue;
          final r = tester.getRect(name);
          if (r.right <= 0 || r.left >= size.width) continue;
          expect(
            r.top >= 0 && r.left >= 0 && r.bottom <= size.height && r.right <= size.width,
            isTrue,
            reason: '$i $r',
          );
          seen.add('$i');
        }
        // Nothing is scaled down: every button keeps the small size.
        expect(tester.getSize(find.byType(FilledButton).first).height, greaterThanOrEqualTo(32));
        final next = find.widgetWithIcon(IconButton, Icons.chevron_right);
        if (next.evaluate().isEmpty || tester.widget<IconButton>(next).onPressed == null) break;
        await tester.tap(next);
        await tester.pumpAndSettle();
      }
      expect(seen, hasLength(70));
      expect(tester.state<ScrollableState>(find.byType(Scrollable).first).position.maxScrollExtent, 0);
      // And back again.
      final back = find.widgetWithIcon(IconButton, Icons.chevron_left);
      if (back.evaluate().isNotEmpty) {
        await tester.tap(back);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
      }
    });
  }

  testWidgets('a few apps are on one page, with no arrows', (tester) async {
    await pump(
      tester,
      index([
        demo([version(3)]),
      ]),
    );
    expect(find.byIcon(Icons.chevron_right), findsNothing);
  });
}
