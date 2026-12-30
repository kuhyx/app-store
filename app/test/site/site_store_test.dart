import 'dart:convert';

import 'package:app_store/site/site_controller.dart';
import 'package:app_store/site/site_pages.dart';
import 'package:app_store/store/status.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _list = {
  'apps': [
    {
      'package': 'diet-guard',
      'name': 'Diet Guard',
      'versions': [
        {'version_name': '2.0', 'version_code': 2, 'file': 'https://example.org/2.apk', 'size': 1048576},
        {'version_name': '1.0', 'version_code': 1, 'file': 'https://example.org/1.apk', 'size': 1048576},
      ],
    },
  ],
};

final opened = <Uri>[];

SiteStoreController _controller({int status = 200}) => SiteStoreController(
  openLink: opened.add,
  base: Uri.parse('https://example.org/apps/app-store/'),
  client: MockClient((req) async {
    expect(req.url.toString(), 'https://example.org/apps/app-store/releases.json');
    return http.Response(jsonEncode(_list), status);
  }),
);

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    opened.clear();
  });

  test('a download is remembered, and an older one shows an update', () async {
    final c = _controller();
    await c.refresh();
    final app = c.apps.single;
    expect(c.statusFor(app).state, AppState.notInstalled);
    await c.install(app, app.versions.last);
    expect(opened.single.toString(), 'https://example.org/1.apk');
    expect(c.statusFor(app).state, AppState.update);
    await c.open(app);
    await c.install(app, app.versions.last);

    final again = _controller();
    await again.refresh();
    expect(again.statusFor(again.apps.single).state, AppState.current);
  });

  test('own links are kept and removed, bad ones refused', () async {
    final c = _controller();
    await c.refresh();
    expect(await c.addOwn(' ', 'https://example.org/x', ''), isNotNull);
    expect(await c.addOwn('Mine', 'javascript:alert(1)', ''), isNotNull);
    expect(await c.addOwn('Mine', 'https://example.org/x.apk', '3'), isNull);

    final again = _controller(status: 500);
    await again.refresh();
    expect(again.error, contains('500'));
    final own = again.apps.single;
    expect((own.name, own.latest!.label, isOwn(own)), ('Mine', '3', true));
    await again.open(own);
    expect(opened.single.toString(), 'https://example.org/x.apk');
    await again.removeOwn(own);
    expect(again.apps, isEmpty);
  });

  testWidgets('a wrong name or link is said by its own field', (tester) async {
    await tester.pumpWidget(MaterialApp(home: AddOwnPage(controller: _controller())));
    String? wrong(String label) =>
        tester.widget<TextField>(find.widgetWithText(TextField, label)).decoration!.errorText;

    await tester.tap(find.widgetWithText(FilledButton, 'Add'));
    await tester.pumpAndSettle();
    expect((wrong('Name'), wrong('Link')), ('Name?', null));

    await tester.enterText(find.widgetWithText(TextField, 'Name'), 'Mine');
    await tester.enterText(find.widgetWithText(TextField, 'Link'), 'javascript:alert(1)');
    await tester.tap(find.widgetWithText(FilledButton, 'Add'));
    await tester.pumpAndSettle();
    expect((wrong('Name'), wrong('Link')), (null, 'Link: https://'));
  });

  testWidgets('add, see it on the grid, open it, remove it', (tester) async {
    final c = _controller();
    await tester.pumpWidget(SiteStore(controller: c));
    await c.refresh();
    await tester.pumpAndSettle();
    expect(find.text('Get'), findsOneWidget);
    expect(find.byTooltip('Settings'), findsNothing);

    await tester.tap(find.byTooltip('Add'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Add'));
    await tester.pumpAndSettle();
    expect(find.text('Name?'), findsOneWidget);
    await tester.enterText(find.byType(TextField).at(0), 'Mine');
    await tester.enterText(find.byType(TextField).at(1), 'https://example.org/x.apk');
    await tester.tap(find.widgetWithText(FilledButton, 'Add'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Mine'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Remove'));
    await tester.pumpAndSettle();
    expect(find.text('Mine'), findsNothing);
  });
}
