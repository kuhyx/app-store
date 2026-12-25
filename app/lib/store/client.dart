import 'dart:convert';
import 'dart:io';

import 'package:app_store/site_app.dart';
import 'package:app_store/store/catalog.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Where the shelf is and the read-only login for it. Build-time defaults (`store.sh release` passes them from
/// ~/.config/app-store/defines/com.kuhy.app_store.env), overridable in Settings.
class ShelfSettings {
  const ShelfSettings({required this.url, required this.user, required this.password});

  /// Empty in the public browser build, which knows no shelf.
  static const defaultUrl = siteApp
      ? ''
      : String.fromEnvironment('STORE_URL', defaultValue: 'https://kuhy-cloud.duckdns.org/apps/');
  static const defaultUser = String.fromEnvironment('STORE_USER', defaultValue: 'appstore');
  static const defaultPassword = String.fromEnvironment('STORE_PASS');

  static Future<ShelfSettings> load() async {
    final p = await SharedPreferences.getInstance();
    return ShelfSettings(
      url: p.getString('url') ?? defaultUrl,
      user: p.getString('user') ?? defaultUser,
      password: p.getString('password') ?? defaultPassword,
    );
  }

  Future<void> save() async {
    final p = await SharedPreferences.getInstance();
    await p.setString('url', url);
    await p.setString('user', user);
    await p.setString('password', password);
  }

  final String url;
  final String user;
  final String password;

  Uri resolve(String path) => Uri.parse(url.endsWith('/') ? url : '$url/').resolve(path);

  /// No password: the phone reads the public shelf alone (apps of kuhy's public repos), no login needed.
  bool get signedIn => user.isNotEmpty && password.isNotEmpty;

  Map<String, String> get headers =>
      signedIn ? {'authorization': 'Basic ${base64.encode(utf8.encode('$user:$password'))}'} : const {};

  /// The public shelf needs no login: never send it the password.
  Map<String, String> headersFor(String path) => path.startsWith(publicDir) ? const {} : headers;
}

/// The public shelf's folder under the shelf URL; its index.json lists the public apps alone.
const publicDir = 'public/';

class _Refused extends ShelfError {
  _Refused(this.status) : super('the shelf refused the login ($status): check Settings');

  final int status;
}

class ShelfError implements Exception {
  ShelfError(this.message);

  final String message;

  @override
  String toString() => message;
}

/// What to say when the certificate came from someone else than the shelf: a Wi-Fi that filters or has a login
/// page answers in its place (kuhy's phone, 2026-12-22). Null when it is the shelf's own (Let's Encrypt), say
/// expired, or when none was seen: the raw error says more then.
String? foreignNetwork(String? issuer) {
  if (issuer == null || issuer.contains("Let's Encrypt")) return null;
  final names = {for (final m in RegExp('(?:^|/)(O|CN)=([^/]+)').allMatches(issuer)) m[1]!: m[2]!.trim()};
  final who = names['O'] ?? names['CN'] ?? issuer;
  return 'Turn Wi-Fi off and pull down to refresh: this network blocks the store ("$who" answered in its place).';
}

/// No answer from the shelf itself on this network: another network may do better.
class ShelfUnreachable extends ShelfError {
  ShelfUnreachable(super.message);
}

/// So many tries in a row that bring nothing end a download: half a minute without a network.
const resumeTries = 10;

/// Reads the shelf over HTTP(S) with Basic auth.
class ShelfClient {
  ShelfClient(
    this.settings, {
    http.Client? client,
    this.cacheDir,
    this.pause = const Duration(seconds: 3),
    this.silence = const Duration(seconds: 30),
  }) {
    _http =
        client ??
        IOClient(
          HttpClient()
            ..badCertificateCallback = (cert, _, _) {
              _refusedIssuer = cert.issuer;
              return false; // Only noted for the message: the connection is still refused.
            },
        );
  }

  final ShelfSettings settings;

  /// Before a broken download is taken up again.
  final Duration pause;

  /// How long a download may bring nothing before its connection counts as broken.
  final Duration silence;

  /// Where the last list read is kept with its tag, so an unchanged one is not sent again: the background run asks
  /// every 15 minutes and the list is 243 KB. Null (the browser build): read whole each time.
  final Future<Directory> Function()? cacheDir;
  late final http.Client _http;

  /// Who signed the certificate of the last connection refused for it.
  String? _refusedIssuer;

  /// Every app with the login; the public apps alone without one, or when the login is refused.
  Future<Catalog> fetch() async {
    if (!settings.signedIn) return _index('${publicDir}index.json');
    try {
      return await _index('index.json');
    } on _Refused catch (e) {
      final public = await _index('${publicDir}index.json');
      return public.withNotice('the shelf refused the login (${e.status}): showing public apps only; check Settings');
    }
  }

  /// What the phone needs to hear of a new build at once (`push.json`, private shelf only), or null.
  Future<String?> pushConfig() async {
    if (!settings.signedIn) return null;
    const file = 'push.json';
    final res = await _http
        .get(settings.resolve(file), headers: settings.headersFor(file))
        .timeout(const Duration(seconds: 20));
    return res.statusCode == 200 ? utf8.decode(res.bodyBytes) : null;
  }

  /// The list at `path`: its packed copy, a sixth of the size, or the plain one from an older shelf.
  Future<Catalog> _index(String path) async =>
      await _list(path, '$path.gz') ?? await _list(path, path) ?? const Catalog(apps: []);

  /// The list in `file` of the shelf, kept on the phone as `path`; null when the shelf lacks it.
  Future<Catalog?> _list(String path, String file) async {
    final kept = await _Kept.at(cacheDir, path);
    final url = settings.resolve(file);
    final tag = kept?.tagOf(url);
    final http.Response res;
    try {
      res = await _http
          .get(url, headers: {...settings.headersFor(path), 'cache-control': 'no-cache', 'if-none-match': ?tag})
          .timeout(const Duration(seconds: 20));
    } on HandshakeException catch (e) {
      throw ShelfUnreachable(foreignNetwork(_refusedIssuer) ?? 'shelf unreachable: $e');
    } on Exception catch (e) {
      throw ShelfUnreachable('shelf unreachable: $e');
    }
    if (res.statusCode == 401 || res.statusCode == 403) throw _Refused(res.statusCode);
    if (res.statusCode == 404) return null;
    final unchanged = tag != null && res.statusCode == 304;
    if (res.statusCode != 200 && !unchanged) throw ShelfError('shelf answered ${res.statusCode}');
    try {
      final sent = file.endsWith('.gz') && !unchanged ? gzip.decode(res.bodyBytes) : res.bodyBytes;
      final body = unchanged ? kept!.body : utf8.decode(sent);
      final catalog = Catalog.fromJson(jsonDecode(body) as Map<String, dynamic>);
      if (!unchanged) kept?.save(url, res.headers['etag'], body);
      return catalog;
    } on Exception catch (e) {
      kept?.forget();
      throw ShelfError('index.json is unreadable: $e');
    }
  }

  /// Downloads `path` of the shelf (`size` bytes) into `dir`, reporting the fraction done; returns the file. A
  /// connection that breaks or goes silent on the way (the phone changed networks, or Android froze the store) is
  /// taken up again where it stopped.
  Future<File> download(String path, int size, Directory dir, void Function(double) onProgress) async {
    final file = File('${dir.path}/${path.split('/').last}');
    final out = await file.open(mode: FileMode.write);
    var got = 0;
    var tries = 0; // In a row, that brought nothing.
    try {
      while (true) {
        final before = got;
        try {
          final req = http.Request('GET', settings.resolve(path))
            ..headers.addAll({...settings.headersFor(path), if (got > 0) 'range': 'bytes=$got-'});
          final res = await _http.send(req).timeout(silence);
          if (res.statusCode != 200 && (got == 0 || res.statusCode != 206)) {
            throw ShelfError('download answered ${res.statusCode}');
          }
          if (res.statusCode == 200 && got > 0) {
            got = 0;
            await out.setPosition(0);
            await out.truncate(0);
          }
          final total = got + (res.contentLength ?? size - got);
          await for (final chunk in res.stream.timeout(silence)) {
            await out.writeFrom(chunk);
            got += chunk.length;
            if (total > 0) onProgress(got / total);
          }
          return file;
        } on ShelfError {
          rethrow;
        } on Exception {
          tries = got > before ? 0 : tries + 1;
          if (got == 0 || tries >= resumeTries) rethrow;
          await Future<void>.delayed(pause);
        }
      }
    } finally {
      await out.close();
    }
  }
}

/// The last list read from one path of the shelf: a first line with its URL and tag, then the body.
class _Kept {
  _Kept(this._file, this._head, this.body);

  /// A file that cannot be read counts as none.
  static Future<_Kept?> at(Future<Directory> Function()? dir, String path) async {
    if (dir == null) return null;
    try {
      final file = File('${(await dir()).path}/${path.replaceAll('/', '-')}.kept');
      final text = file.existsSync() ? await file.readAsString() : '\n';
      final cut = text.indexOf('\n');
      return _Kept(file, text.substring(0, cut), text.substring(cut + 1));
    } on Object {
      return null;
    }
  }

  final File _file;
  final String _head;
  final String body;

  String? tagOf(Uri url) => _head.startsWith('$url ') ? _head.substring('$url '.length) : null;

  /// Written beside and renamed: the window and the background run may both read it.
  void save(Uri url, String? tag, String body) {
    if (tag == null) return forget();
    try {
      File('${_file.path}.$pid.${identityHashCode(this)}')
        ..writeAsStringSync('$url $tag\n$body')
        ..renameSync(_file.path);
    } on FileSystemException {
      forget();
    }
  }

  void forget() {
    try {
      if (_file.existsSync()) _file.deleteSync();
    } on FileSystemException {
      // Read again next time, or replaced by then.
    }
  }
}

/// What an automatic install says when Android insists on its dialog.
const tapNeeded = 'Android wants a tap for this update';

/// What it says when the app came into use during the download (`PmChannel.kt` sends the same words).
const appInUse = 'in use';

/// PackageInstaller.STATUS_PENDING_USER_ACTION.
const _statusPendingUserAction = -1;

/// The Kotlin side (`PmChannel.kt`, channel `app_store/pm`).
class PackageBridge {
  const PackageBridge([this._ch = const MethodChannel('app_store/pm')]);

  final MethodChannel _ch;

  Future<int> sdkInt() async => await _ch.invokeMethod<int>('sdkInt') ?? 0;

  Future<Map<String, Installed>> installed(List<String> packages) async {
    final raw = await _ch.invokeMapMethod<String, dynamic>('installed', {'packages': packages}) ?? {};
    return raw.map((pkg, v) {
      final m = Map<String, dynamic>.from(v as Map);
      return MapEntry(
        pkg,
        Installed(
          code: (m['code'] as num).toInt(),
          name: m['name'] as String?,
          signer: m['signer'] as String?,
          silent: m['silent'] == true,
          hidden: m['hidden'] == true,
        ),
      );
    });
  }

  Future<bool> canInstall() async => await _ch.invokeMethod<bool>('canInstall') ?? false;

  Future<void> openInstallSettings() => _ch.invokeMethod<void>('openInstallSettings');

  Future<Map<String, Object?>> checkApk(String path) async =>
      await _ch.invokeMapMethod<String, Object?>('checkApk', {'path': path}) ?? {};

  /// Makes the APK `out` (`size` bytes) from the build of `package` on the phone and the shelf's `patch`.
  Future<void> patch(String package, String patch, String out, int size) =>
      _ch.invokeMethod<void>('patch', {'package': package, 'patch': patch, 'out': out, 'size': size});

  /// Installs and waits for Android's final word: null on success, else its message. `auto` never opens
  /// Android's dialog: [tapNeeded] when it wants one.
  Future<String?> install(String path, {bool auto = false}) async {
    final r = await _ch.invokeMapMethod<String, Object?>('install', {'path': path, 'auto': auto}) ?? {};
    if (auto && r['status'] == _statusPendingUserAction) return tapNeeded;
    return r['ok'] == true ? null : (r['message'] as String? ?? 'install failed (status ${r['status']})');
  }

  /// Keeps the store running and online when kuhy leaves it, until [letGo]; an install in the window holds it.
  Future<void> hold() => _ch.invokeMethod<void>('hold');

  Future<void> letGo() => _ch.invokeMethod<void>('letGo');

  /// The store's traffic goes over a foreign mobile network, where data may cost extra.
  Future<bool> roaming() async => await _ch.invokeMethod<bool>('roaming') ?? false;

  /// Sends the store's traffic over mobile data although the phone is on Wi-Fi, until [releaseMobileData]; false
  /// when that is not possible (then nothing is held).
  Future<bool> holdMobileData() async => await _ch.invokeMethod<bool>('holdMobileData') ?? false;

  /// The device owner opens the store again after its own update closed it.
  Future<bool> canReopen() async => await _ch.invokeMethod<bool>('canReopen') ?? false;

  /// The store's traffic goes over mobile data right now.
  Future<bool> onMobileData() async => await _ch.invokeMethod<bool>('onMobileData') ?? false;

  Future<void> releaseMobileData() => _ch.invokeMethod<void>('releaseMobileData');

  /// One notification naming the updates that wait for a tap; an empty list takes it away.
  Future<void> notifyTapNeeded(List<String> names) => _ch.invokeMethod<void>('notifyTapNeeded', {'names': names});

  /// Whether an update may close this app now: nobody uses it. With [restarts] only its open window counts.
  Future<bool> free(String package, {bool restarts = false}) async =>
      await _ch.invokeMethod<bool>('free', {'package': package, 'restarts': restarts}) ?? false;

  /// Whether the phone already listens for the shelf's changes.
  Future<bool> pushReady() async => await _ch.invokeMethod<bool>('pushReady') ?? false;

  Future<void> configurePush(String json) => _ch.invokeMethod<void>('configurePush', {'json': json});

  /// Ends the background job that runs `autoUpdateMain`; `again`: an app was in use, so come back soon.
  Future<void> autoDone({bool again = false}) => _ch.invokeMethod<void>('autoDone', {'again': again});

  Future<bool> launch(String package) async => await _ch.invokeMethod<bool>('launch', {'package': package}) ?? false;
}
