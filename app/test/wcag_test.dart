// WCAG 2.2 AAA on every screen and state of the store.
import 'dart:convert';
import 'dart:io';

import 'package:app_store/main.dart';
import 'package:app_store/site/site_controller.dart';
import 'package:app_store/site/site_pages.dart';
import 'package:app_store/store/catalog.dart' hide StoreApp;
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/detail_page.dart';
import 'package:design_system/testing.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'support.dart';

void main() {
  const settings = ShelfSettings(url: 'https://cloud.test/apps', user: 'appstore', password: 'pw');

  StoreController make(Future<http.Response> Function(http.Request) answer, [FakeBridge? bridge]) {
    final tmp = Directory.systemTemp.createTempSync('store');
    return StoreController(
      settings: settings,
      bridge: bridge ?? FakeBridge(),
      client: ShelfClient(settings, client: MockClient(answer)),
      cacheDir: () async => tmp,
    );
  }

  Future<StoreController> pump(WidgetTester tester, Map<String, dynamic> body, [FakeBridge? bridge]) async {
    final c = make((_) async => packedList(body), bridge);
    await tester.runAsync(c.refresh);
    await tester.pumpWidget(StoreApp(controller: c));
    await tester.pump();
    return c;
  }

  Map<String, dynamic> shelf([int apps = 3]) => index([
    for (var i = 0; i < apps; i++) demo([version(3), version(2)], pkg: 'com.kuhy.demo$i', name: 'Demo $i'),
  ]);

  testWidgets('home: install, update and open tiles', (tester) async {
    final bridge = FakeBridge()
      ..have = {
        'com.kuhy.demo0': Installed(code: 3, name: '1.0.3', signer: kuhySigner),
        'com.kuhy.demo1': Installed(code: 2, name: '1.0.2', signer: kuhySigner),
      };
    await pump(tester, shelf(), bridge);
    await expectWcagAaa(tester);
  });

  testWidgets('home: several pages', (tester) async {
    await pump(tester, shelf(80));
    expect(find.byTooltip('Next'), findsOneWidget);
    await expectWcagAaa(tester);
  });

  testWidgets('home: empty shelf', (tester) async {
    await pump(tester, index([]));
    await expectWcagAaa(tester);
  });

  testWidgets('home: the shelf cannot be read', (tester) async {
    final c = make((_) async => http.Response.bytes(utf8.encode('no'), 500));
    await tester.runAsync(c.refresh);
    await tester.pumpWidget(StoreApp(controller: c));
    expect(find.text('Error'), findsOneWidget);
    await expectWcagAaa(tester);
  });

  testWidgets('home: a list kept after an error, with its notice', (tester) async {
    var fail = false;
    final c = make((_) async => fail ? http.Response('no', 500) : packedList(shelf()));
    await tester.runAsync(c.refresh);
    fail = true;
    await tester.runAsync(c.refresh);
    await tester.pumpWidget(StoreApp(controller: c));
    expect(c.error, isNotNull);
    await expectWcagAaa(tester);
  });

  testWidgets('one app and its versions', (tester) async {
    await pump(tester, shelf(1));
    await tester.tap(find.text('Demo 0'));
    await tester.pumpAndSettle();
    expect(find.byType(DetailPage), findsOneWidget);
    await expectWcagAaa(tester);
  });

  testWidgets('one app: installing and a failed install', (tester) async {
    final c = await pump(tester, shelf(1));
    await tester.tap(find.text('Demo 0'));
    await tester.pumpAndSettle();
    final package = c.apps.single.package;
    c.jobs[package] = const Job('Download', progress: 0.5);
    c.notifyListeners();
    await tester.pump();
    await expectWcagAaa(tester);
    c.jobs[package] = const Job('Download', error: 'The download broke off');
    c.notifyListeners();
    await tester.pump();
    await expectWcagAaa(tester);
  });

  testWidgets('settings', (tester) async {
    await pump(tester, shelf(1));
    await tester.tap(find.byTooltip('Settings'));
    await tester.pumpAndSettle();
    await expectWcagAaa(tester);
  });

  testWidgets('browser build: home, add your own and its errors', (tester) async {
    final c = SiteStoreController(openLink: (_) {}, client: MockClient((_) async => http.Response('[]', 200)));
    await tester.pumpWidget(SiteStore(controller: c));
    await expectWcagAaa(tester);
    await tester.tap(find.byTooltip('Add'));
    await tester.pumpAndSettle();
    await expectWcagAaa(tester, except: {find.text('1.0'): 'a hint that is not painted until its field has the focus'});
    await tester.tap(find.widgetWithText(FilledButton, 'Add'));
    await tester.pumpAndSettle();
    await expectWcagAaa(tester, except: {find.text('1.0'): 'a hint that is not painted until its field has the focus'});
  });
}
