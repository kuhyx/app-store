import 'dart:io';

import 'package:app_store/store/auto_update.dart';
import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/store/status.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'support.dart';

/// Reads the package and code of an APK out of its file name, as the shelf names it.
class ShelfBridge extends FakeBridge {
  @override
  Future<Map<String, Object?>> checkApk(String path) async {
    final m = RegExp(r'([a-z._]+)-.*\+(\d+)\.apk$').firstMatch(path.split('/').last)!;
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

  Map<String, dynamic> app(String pkg, String name, {bool restarts = false}) => demo(
    [version(2, file: '$pkg/$pkg-1.0.2+2.apk', restarts: restarts)],
    pkg: pkg,
    name: name,
  );

  final body = index([
    app(selfPackage, 'A Store'),
    app('com.kuhy.demo', 'Demo'),
    app('com.kuhy.other', 'Other'),
    app('com.kuhy.absent', 'Absent'),
    app('com.kuhy.chat', 'Chat', restarts: true),
  ]);

  StoreController make({int status = 200}) => StoreController(
    settings: settings,
    bridge: bridge,
    client: ShelfClient(
      settings,
      client: MockClient(
        (req) async =>
            req.url.path.endsWith('index.json.gz') ? packedList(body, status: status) : http.Response('apk!', 200),
      ),
    ),
    cacheDir: () async => Directory.systemTemp.createTempSync('store'),
  );

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    bridge = ShelfBridge();
  });

  test('the background installs every silent update, the store first, and names the ones that need a tap', () async {
    bridge.have = {selfPackage: old, 'com.kuhy.demo': old, 'com.kuhy.other': byHand};
    await backgroundUpdate(make());
    expect(bridge.installs, [selfPackage, 'com.kuhy.demo']);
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

  test('an app in use is neither downloaded nor installed; the run asks to come again and names nothing', () async {
    bridge
      ..have = {'com.kuhy.demo': old, 'com.kuhy.other': old}
      ..inUse.add('com.kuhy.demo');
    final c = make();
    await backgroundUpdate(c);
    expect(bridge.installs, ['com.kuhy.other']);
    expect(c.waiting, isTrue);
    expect(c.jobs, isEmpty);
    expect(bridge.notes, isEmpty);

    bridge.inUse.clear();
    await backgroundUpdate(c);
    expect(bridge.installs, ['com.kuhy.other', 'com.kuhy.demo']);
    expect(c.waiting, isFalse);
  });

  test('a service holds an update back, but not when the new build starts again by itself', () async {
    bridge
      ..have = {'com.kuhy.demo': old, 'com.kuhy.chat': old}
      ..serving.addAll(['com.kuhy.demo', 'com.kuhy.chat']);
    final c = make();
    await backgroundUpdate(c);
    expect(bridge.installs, ['com.kuhy.chat']);
    expect(c.waiting, isTrue);
  });

  test('an app opened during the download waits too, and shows no error', () async {
    bridge
      ..have = {'com.kuhy.demo': old}
      ..installResult = appInUse;
    final c = make();
    await backgroundUpdate(c);
    expect(c.waiting, isTrue);
    expect(c.jobs, isEmpty);
    expect(bridge.notes, isEmpty);
  });

  test('the background run leaves an open store for later, before the download, and goes on with the apps', () async {
    bridge
      ..have = {selfPackage: old, 'com.kuhy.demo': old}
      ..inUse.add(selfPackage);
    final c = make();
    await backgroundUpdate(c);
    expect(bridge.installs, ['com.kuhy.demo']);
    expect(c.waiting, isTrue);
    expect(c.jobs, isEmpty);
    expect(await Rest.take(), isNull);

    bridge.inUse.clear();
    await backgroundUpdate(c);
    expect(bridge.installs, ['com.kuhy.demo', selfPackage]);
    expect(c.waiting, isFalse);
  });

  test('a store opened during its own download waits too, and shows no error', () async {
    bridge
      ..have = {selfPackage: old}
      ..installResult = appInUse;
    final c = make();
    await backgroundUpdate(c);
    expect(c.waiting, isTrue);
    expect(c.jobs, isEmpty);
    expect(bridge.notes, isEmpty);
  });

  test('an app Focuser hides is on the phone: no Install, and no update until it is back', () async {
    bridge.have = {'com.kuhy.demo': const Installed(code: 1, signer: kuhySigner, hidden: true)};
    final c = make();
    await backgroundUpdate(c);
    expect(bridge.installs, isEmpty);
    expect(bridge.notes, isEmpty);
    final status = c.statusFor(c.catalog!.apps.firstWhere((a) => a.package == 'com.kuhy.demo'));
    expect(status.state, AppState.hidden);
    expect(status.actionable, isFalse);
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

  test('Update all takes the store first, then goes on after the restart, on any network', () async {
    bridge
      ..have = {selfPackage: old, 'com.kuhy.demo': old, 'com.kuhy.other': old}
      ..abroad = true;
    // The store's update ends the process: the next start finds the note.
    await Rest.all.save();
    bridge.have[selfPackage] = const Installed(code: 2, signer: kuhySigner, silent: true);
    await openStore(make());
    expect(bridge.installs, unorderedEquals(['com.kuhy.demo', 'com.kuhy.other']));
    expect(await Rest.take(), isNull);

    bridge
      ..installs.clear()
      ..have = {selfPackage: old, 'com.kuhy.demo': old};
    final c = make();
    await c.refresh();
    bridge.awake.clear();
    await c.updateAll();
    expect(bridge.installs, [selfPackage, 'com.kuhy.demo']);
    // Never let go between two installs: in the background Android would refuse the next hold.
    expect(bridge.awake, [true, true, false, true, false, false]);
  });

  test('opening the store updates the store first when it can open again', () async {
    bridge
      ..have = {selfPackage: old, 'com.kuhy.demo': old}
      ..reopens = true;
    await openStore(make());
    expect(bridge.installs, [selfPackage, 'com.kuhy.demo']);
  });

  group('on a Wi-Fi that blocks the store', () {
    StoreController blocked() => StoreController(
      settings: settings,
      bridge: bridge,
      client: ShelfClient(
        settings,
        client: MockClient((req) async {
          if (!await bridge.onMobileData()) throw const SocketException('blocked');
          return req.url.path.endsWith('index.json.gz') ? packedList(body) : http.Response('apk!', 200);
        }),
      ),
      cacheDir: () async => Directory.systemTemp.createTempSync('store'),
    );

    test('the open store and the background run both update over mobile data', () async {
      for (final run in [openStore, backgroundUpdate]) {
        bridge = ShelfBridge()
          ..have = {'com.kuhy.demo': old}
          ..mobileData = true;
        final c = blocked();
        await run(c);
        expect(c.error, isNull);
        expect(c.catalog!.notice, contains('📶'));
        expect(bridge.installs, ['com.kuhy.demo']);
        expect((bridge.holds, bridge.releases), (2, 2));
      }
    });

    test('while roaming only a tap installs', () async {
      for (final run in [openStore, backgroundUpdate]) {
        bridge = ShelfBridge()
          ..have = {'com.kuhy.demo': old}
          ..abroad = true
          ..mobileData = true;
        final c = blocked();
        await run(c);
        expect(bridge.installs, isEmpty);
        final app = c.updatable.single;
        expect(await c.install(app, app.latest!), isNull);
        expect(bridge.installs, ['com.kuhy.demo']);
      }
    });

    test('without mobile data the reason stays on screen', () async {
      final c = blocked();
      await openStore(c);
      expect(c.error, contains('blocked'));
      expect(c.viaMobile, isFalse);
    });
  });

  test(
    'opening the store that cannot open again updates the apps but never itself, and nothing while roaming',
    () async {
      bridge
        ..have = {selfPackage: old, 'com.kuhy.demo': old}
        ..abroad = true;
      await openStore(make());
      expect(bridge.installs, isEmpty);
      bridge.abroad = false;
      await openStore(make());
      expect(bridge.installs, ['com.kuhy.demo']);
    },
  );

  test('on screen: the store, then updates and running installs, then the rest', () async {
    bridge.have = {
      'com.kuhy.other': byHand,
      'com.kuhy.demo': const Installed(code: 2, signer: kuhySigner),
      selfPackage: const Installed(code: 2, signer: kuhySigner),
    };
    final c = make();
    await c.refresh();
    expect(c.apps.map((a) => a.name), ['A Store', 'Other', 'Absent', 'Chat', 'Demo']);
    c.jobs['com.kuhy.absent'] = const Job('downloading');
    bridge.have['com.kuhy.other'] = const Installed(code: 2, signer: kuhySigner);
    await c.refreshInstalled();
    expect(c.apps.map((a) => a.name), ['A Store', 'Absent', 'Chat', 'Demo', 'Other']);
  });

  test('the background run leaves the note of an open window alone', () async {
    SharedPreferences.setMockInitialValues({});
    await Rest.opening.save();
    await Rest.background.save();
    await Rest.background.clear();
    expect(await Rest.take(), Rest.opening);
    expect(await Rest.take(), isNull);
    await Rest.background.save();
    expect(await Rest.take(), Rest.background);
  });

  group('to hear of a new build at once', () {
    late List<String> asked;
    var answer = http.Response('{"root": "wake/v1"}', 200);

    StoreController signedIn({String password = 'secret'}) {
      final s = ShelfSettings(url: 'https://cloud.test/apps', user: 'appstore', password: password);
      asked = [];
      final client = MockClient((req) async {
        asked.add(req.url.path);
        return req.url.path.endsWith('push.json') ? answer : packedList(index([]));
      });
      return StoreController(
        settings: s,
        bridge: bridge,
        client: ShelfClient(s, client: client),
      );
    }

    test('the background run sets the phone up once, the window each time', () async {
      await backgroundUpdate(signedIn());
      expect(bridge.push, '{"root": "wake/v1"}');
      await backgroundUpdate(signedIn());
      expect(asked, ['/apps/index.json.gz']);
      await openStore(signedIn());
      expect(asked, contains('/apps/push.json'));
    });

    test('no login, no push file: nothing is set up and nothing shows', () async {
      final c = signedIn(password: '');
      await openStore(c);
      expect(asked, ['/apps/public/index.json.gz']);
      answer = http.Response('gone', 404);
      final d = signedIn();
      await openStore(d);
      expect((bridge.push, c.error, d.error), (null, null, null));
    });
  });
}
