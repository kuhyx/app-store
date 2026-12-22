import 'dart:convert';
import 'dart:io';

import 'package:app_store/store/auto_update.dart';
import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'support.dart';

/// Reads the package and code of an APK out of its file name, as the shelf names it.
class ShelfBridge extends FakeBridge {
  @override
  Future<Map<String, Object?>> checkApk(String path) async {
    final m = RegExp(r'([a-z._]+)-.*\+(\d+)\.apk$').firstMatch(path)!;
    return apk = {'package': m[1], 'code': int.parse(m[2]!), 'sha256': 'h', 'signer': kuhySigner};
  }

  @override
  Future<String?> install(String path, {bool auto = false}) async {
    installs.add(apk['package']! as String);
    autos.add(auto);
    if (installResult == null) {
      have[apk['package']! as String] = Installed(code: apk['code']! as int, signer: kuhySigner, silent: true);
    }
    return installResult;
  }
}

void main() {
  late ShelfBridge bridge;
  const settings = ShelfSettings(url: 'https://cloud.test/apps', user: '', password: '');
  const old = Installed(code: 1, signer: kuhySigner, silent: true);
  const byHand = Installed(code: 1, signer: kuhySigner);

  Map<String, dynamic> app(String pkg, String name) => demo(
    [version(2, file: '$pkg/$pkg-1.0.2+2.apk')],
    pkg: pkg,
    name: name,
  );

  final body = index([
    app(selfPackage, 'A Store'),
    app('com.kuhy.demo', 'Demo'),
    app('com.kuhy.other', 'Other'),
    app('com.kuhy.absent', 'Absent'),
  ]);

  StoreController make({int status = 200}) => StoreController(
    settings: settings,
    bridge: bridge,
    client: ShelfClient(
      settings,
      client: MockClient(
        (req) async =>
            req.url.path.endsWith('index.json') ? http.Response(jsonEncode(body), status) : http.Response('apk!', 200),
      ),
    ),
    cacheDir: () async => Directory.systemTemp.createTempSync('store'),
  );

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    bridge = ShelfBridge();
  });

  test('the background installs every silent update, the store last, and names the ones that need a tap', () async {
    bridge.have = {selfPackage: old, 'com.kuhy.demo': old, 'com.kuhy.other': byHand};
    await backgroundUpdate(make());
    expect(bridge.installs, ['com.kuhy.demo', selfPackage]);
    expect(bridge.autos, everyElement(isTrue));
    expect(bridge.notes, [
      ['Other'],
    ]);
  });

  test('the same waiting updates are not announced again; the note goes once they are in', () async {
    bridge.have = {'com.kuhy.other': byHand};
    await backgroundUpdate(make());
    await backgroundUpdate(make());
    expect(bridge.notes, hasLength(1));
    // Android dropped the note with the store's own update.
    bridge.have[selfPackage] = const Installed(code: 2, signer: kuhySigner, silent: true);
    await backgroundUpdate(make());
    expect(bridge.notes, hasLength(2));
    bridge.have['com.kuhy.other'] = const Installed(code: 2, signer: kuhySigner, silent: true);
    await backgroundUpdate(make());
    expect(bridge.notes.last, isEmpty);
  });

  test('a silent update Android still wants a tap for joins the note', () async {
    bridge
      ..have = {'com.kuhy.demo': old}
      ..installResult = tapNeeded;
    await backgroundUpdate(make());
    expect(bridge.notes, [
      ['Demo'],
    ]);
  });

  test('without the install grant nothing is installed and no settings page opens', () async {
    bridge
      ..have = {'com.kuhy.demo': old}
      ..allowed = false;
    await backgroundUpdate(make());
    expect(bridge.installs, isEmpty);
    expect(bridge.openedSettings, isFalse);
    expect(bridge.notes.single, ['Demo']);
  });

  test('an unreachable shelf changes nothing', () async {
    bridge.have = {'com.kuhy.demo': old};
    await backgroundUpdate(make(status: 500));
    expect(bridge.installs, isEmpty);
    expect(bridge.notes, isEmpty);
  });

  test('opening the store updates the apps but never the store itself, and only on Wi-Fi', () async {
    bridge
      ..have = {selfPackage: old, 'com.kuhy.demo': old}
      ..wifi = false;
    await openStore(make());
    expect(bridge.installs, isEmpty);
    bridge.wifi = true;
    await openStore(make());
    expect(bridge.installs, ['com.kuhy.demo']);
  });

  test('on screen: the store, then updates and running installs, then the rest', () async {
    bridge.have = {
      'com.kuhy.other': byHand,
      'com.kuhy.demo': const Installed(code: 2, signer: kuhySigner),
      selfPackage: const Installed(code: 2, signer: kuhySigner),
    };
    final c = make();
    await c.refresh();
    expect(c.apps.map((a) => a.name), ['A Store', 'Other', 'Absent', 'Demo']);
    c.jobs['com.kuhy.absent'] = const Job('downloading');
    bridge.have['com.kuhy.other'] = const Installed(code: 2, signer: kuhySigner);
    await c.refreshInstalled();
    expect(c.apps.map((a) => a.name), ['A Store', 'Absent', 'Demo', 'Other']);
  });
}
