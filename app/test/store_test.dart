import 'dart:convert';
import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/store/status.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'support.dart';

void main() {
  group('catalog', () {
    test('parses apps, newest version first, foreign packages dropped', () {
      final c = Catalog.fromJson(
        index([
          demo([version(1), version(3)], name: 'zed'),
          demo([version(2)], pkg: 'com.kuhy.alpha', name: 'Alpha'),
          demo([version(9)], pkg: 'com.evil.game', name: 'Game'),
          demo([], pkg: 'com.kuhy.empty', name: 'Empty'),
        ]),
      );
      expect(c.apps.map((a) => a.name), ['Alpha', 'zed']);
      expect(c.apps[1].latest!.code, 3);
      expect(c.apps[1].latest!.notes, 'one\ntwo');
    });

    test('the store comes first, then the latest updated, then by name', () {
      Map<String, dynamic> on(String day, String pkg, String name) => demo(
        [version(1, added: '2026-12-${day}T08:00:00Z')],
        pkg: pkg,
        name: name,
      );
      final c = Catalog.fromJson(
        index([
          on('20', 'com.kuhy.b', 'B'),
          on('10', selfPackage, 'AppStore'),
          on('22', 'com.kuhy.z', 'Z'),
          on('20', 'com.kuhy.a', 'A'),
        ]),
      );
      expect(c.apps.map((a) => a.name), ['AppStore', 'Z', 'A', 'B']);
    });

    test('another schema is refused', () {
      expect(() => Catalog.fromJson({'schema': 2, 'apps': <Object>[]}), throwsFormatException);
    });
  });

  group('status', () {
    final app = Catalog.fromJson(
      index([
        demo([version(5)]),
      ]),
    ).apps.single;

    test('every state', () {
      expect(statusOf(app, null, 36).state, AppState.notInstalled);
      expect(statusOf(app, const Installed(code: 4, signer: kuhySigner), 36).state, AppState.update);
      expect(statusOf(app, const Installed(code: 5, signer: kuhySigner), 36).state, AppState.current);
      expect(statusOf(app, const Installed(code: 6, signer: kuhySigner), 36).state, AppState.newerInstalled);
      expect(statusOf(app, const Installed(code: 4, signer: 'debug'), 36).state, AppState.otherKey);
      final tooNew = Catalog.fromJson(
        index([
          demo([version(5, minSdk: 40)]),
        ]),
      ).apps.single;
      expect(statusOf(tooNew, null, 36).state, AppState.tooNew);
    });

    test('a build is called by its release name, looked up by code: an old APK carries an old version name', () {
      final app = StoreApp.fromJson(
        demo([
          {...version(5), 'version_name': '1.2.8', 'release_name': 'Nemesis'},
          version(4),
        ]),
      );
      String reason(int code) => statusOf(app, Installed(code: code, name: '1.0.0', signer: kuhySigner), 36).reason;
      expect(app.latest!.label, '1.2.8 Nemesis (5)');
      expect(reason(5), 'up to date: 1.2.8 Nemesis (5)');
      expect(reason(4), 'installed 1.0.4 (4)');
      expect(reason(2), 'installed 1.0.0 (2)');
    });

    test('only install and update offer an action', () {
      expect(statusOf(app, null, 36).target!.code, 5);
      expect(statusOf(app, const Installed(code: 4, signer: kuhySigner), 36).actionable, isTrue);
      expect(statusOf(app, const Installed(code: 5, signer: kuhySigner), 36).actionable, isFalse);
      expect(statusOf(app, const Installed(code: 4, signer: 'debug'), 36).actionable, isFalse);
    });

    test('a downloaded file must be the promised one', () {
      final v = app.latest!;
      final good = {'package': 'com.kuhy.demo', 'code': 5, 'sha256': 'h', 'signer': kuhySigner};
      expect(apkProblem(v, 'com.kuhy.demo', good), isNull);
      expect(apkProblem(v, 'com.kuhy.demo', {...good, 'package': 'com.kuhy.x'}), contains('not com.kuhy.demo'));
      expect(apkProblem(v, 'com.kuhy.demo', {...good, 'code': 4}), contains('build 4'));
      expect(apkProblem(v, 'com.kuhy.demo', {...good, 'sha256': 'x'}), contains('sha256'));
      expect(apkProblem(v, 'com.kuhy.demo', {...good, 'signer': 'debug'}), contains("kuhy's key"));
    });
  });

  group('controller', () {
    late FakeBridge bridge;
    late Directory tmp;
    late List<http.Request> requests;
    const settings = ShelfSettings(url: 'https://cloud.test/apps', user: 'appstore', password: 'pw');

    StoreController make(int status, Map<String, dynamic> body) {
      final mock = MockClient((req) async {
        requests.add(req);
        if (req.url.path.endsWith('index.json')) return http.Response(jsonEncode(body), status);
        return http.Response.bytes(utf8.encode('apk!'), 200);
      });
      return StoreController(
        settings: settings,
        bridge: bridge,
        client: ShelfClient(settings, client: mock),
        cacheDir: () async => tmp,
      );
    }

    setUp(() {
      bridge = FakeBridge();
      tmp = Directory.systemTemp.createTempSync('store');
      requests = [];
    });

    test('refresh reads the shelf with Basic auth and the installed versions', () async {
      bridge.have['com.kuhy.demo'] = const Installed(code: 4, signer: kuhySigner);
      final c = make(
        200,
        index([
          demo([version(5)]),
        ]),
      );
      await c.refresh();
      expect(requests.single.url.toString(), 'https://cloud.test/apps/index.json');
      expect(requests.single.headers['authorization'], 'Basic ${base64.encode(utf8.encode('appstore:pw'))}');
      expect(c.updatable.single.package, 'com.kuhy.demo');
      expect(c.error, isNull);
    });

    test('a refused login falls back to the public shelf and says so', () async {
      final mock = MockClient((req) async {
        requests.add(req);
        if (req.url.path == '/apps/index.json') return http.Response('', 401);
        return http.Response(
          jsonEncode(
            index([
              demo([version(5, file: 'public/com.kuhy.demo/d.apk')]),
            ]),
          ),
          200,
        );
      });
      final c = StoreController(
        settings: settings,
        bridge: bridge,
        client: ShelfClient(settings, client: mock),
      );
      await c.refresh();
      expect(requests.map((r) => r.url.path), ['/apps/index.json', '/apps/public/index.json']);
      expect(requests.last.headers.containsKey('authorization'), isFalse);
      expect(c.catalog!.apps.single.package, 'com.kuhy.demo');
      expect(c.catalog!.notice, contains('refused the login (401): showing public apps only'));
      expect(c.error, isNull);
    });

    test('no password reads the public shelf with no login, and its files too', () async {
      const anon = ShelfSettings(url: 'https://cloud.test/apps/', user: 'appstore', password: '');
      final mock = MockClient((req) async {
        requests.add(req);
        if (req.url.path.endsWith('index.json')) {
          return http.Response(
            jsonEncode(
              index([
                demo([version(5, sha: 'h', file: 'public/com.kuhy.demo/d.apk')]),
              ]),
            ),
            200,
          );
        }
        return http.Response.bytes(utf8.encode('apk!'), 200);
      });
      final c = StoreController(
        settings: anon,
        bridge: bridge,
        client: ShelfClient(anon, client: mock),
        cacheDir: () async => tmp,
      );
      await c.refresh();
      bridge.apk = {'package': 'com.kuhy.demo', 'code': 5, 'sha256': 'h', 'signer': kuhySigner};
      final app = c.catalog!.apps.single;
      expect(await c.install(app, app.latest!), isNull);
      expect(requests.map((r) => r.url.path), ['/apps/public/index.json', '/apps/public/com.kuhy.demo/d.apk']);
      expect(requests.every((r) => !r.headers.containsKey('authorization')), isTrue);
      expect(c.catalog!.notice, isNull);
    });

    test('the password is never sent to the public shelf', () {
      expect(settings.headersFor('com.kuhy.x/x.apk'), contains('authorization'));
      expect(settings.headersFor('public/com.kuhy.x/x.apk'), isEmpty);
    });

    test('install downloads, checks and installs, then deletes the file', () async {
      final c = make(
        200,
        index([
          demo([version(5, sha: 'h')]),
        ]),
      );
      await c.refresh();
      bridge.apk = {'package': 'com.kuhy.demo', 'code': 5, 'sha256': 'h', 'signer': kuhySigner};
      final app = c.catalog!.apps.single;
      expect(await c.install(app, app.latest!), isNull);
      expect(requests.last.url.path, '/apps/com.kuhy.demo/com.kuhy.demo-1.0.5+5.apk');
      expect(bridge.installs, hasLength(1));
      expect(File(bridge.installs.single).existsSync(), isFalse);
      expect(c.statusFor(app).state, AppState.current);
      expect(c.jobs, isEmpty);
    });

    test('a file that is not the promised one is never installed', () async {
      final c = make(
        200,
        index([
          demo([version(5, sha: 'h')]),
        ]),
      );
      await c.refresh();
      bridge.apk = {'package': 'com.kuhy.demo', 'code': 5, 'sha256': 'tampered', 'signer': kuhySigner};
      final app = c.catalog!.apps.single;
      expect(await c.install(app, app.latest!), contains('sha256'));
      expect(bridge.installs, isEmpty);
      expect(c.jobs['com.kuhy.demo']!.error, contains('sha256'));
    });

    test('without the install grant it opens Android settings and installs nothing', () async {
      final c = make(
        200,
        index([
          demo([version(5)]),
        ]),
      );
      await c.refresh();
      bridge.allowed = false;
      final app = c.catalog!.apps.single;
      expect(await c.install(app, app.latest!), contains('allow App Store'));
      expect(bridge.openedSettings, isTrue);
      expect(bridge.installs, isEmpty);
    });

    test("Android's refusal is shown", () async {
      final c = make(
        200,
        index([
          demo([version(5)]),
        ]),
      );
      await c.refresh();
      bridge.apk = {'package': 'com.kuhy.demo', 'code': 5, 'sha256': 'h', 'signer': kuhySigner};
      bridge.installResult = 'INSTALL_FAILED_UPDATE_INCOMPATIBLE';
      final app = c.catalog!.apps.single;
      expect(await c.install(app, app.latest!), 'INSTALL_FAILED_UPDATE_INCOMPATIBLE');
    });
  });
}
