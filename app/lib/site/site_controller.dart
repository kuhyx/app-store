import 'dart:convert';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/store/status.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

/// The marker of an entry the visitor added.
const ownPrefix = 'own:';

bool isOwn(StoreApp app) => app.package.startsWith(ownPrefix);

/// The store in a browser: "install" hands the visitor the release file, and what was fetched is remembered
/// here, so a newer release shows as an update.
class SiteStoreController extends StoreController {
  SiteStoreController({required this.openLink, http.Client? client, Uri? base})
    : _http = client ?? http.Client(),
      super(
        settings: ShelfSettings(url: (base ?? Uri.base).resolve('.').toString(), user: '', password: ''),
      );

  final void Function(Uri) openLink;
  final http.Client _http;

  static const _ownKey = 'own_apps';
  static const _gotKey = 'got';

  List<StoreApp> _released = const [];
  List<Map<String, dynamic>> _own = [];

  @override
  bool get anyVersion => true;

  @override
  bool get canUpdateAll => false;

  @override
  String installLabel(StoreApp app) => isOwn(app) ? 'Open' : 'Get';

  @override
  String currentLabel(StoreApp app) => isOwn(app) ? 'Open' : 'Again';

  @override
  AppStatus statusFor(StoreApp app) {
    final latest = app.latest!;
    final got = installed[app.package];
    if (isOwn(app)) return AppStatus(AppState.notInstalled, latest, 'your own link');
    if (got == null) return AppStatus(AppState.notInstalled, latest, 'not downloaded yet');
    final have = '${got.name ?? '?'} (${got.code})';
    if (got.code < latest.code) return AppStatus(AppState.update, latest, 'you downloaded $have');
    return AppStatus(AppState.current, null, 'you downloaded the newest: $have');
  }

  @override
  Future<void> refresh({bool mobile = true}) async {
    loading = true;
    error = null;
    notifyListeners();
    try {
      final prefs = await SharedPreferences.getInstance();
      _own = _list(prefs.getString(_ownKey));
      final got = jsonDecode(prefs.getString(_gotKey) ?? '{}') as Map<String, dynamic>;
      installed = got.map((pkg, v) {
        final m = v as Map<String, dynamic>;
        return MapEntry(pkg, Installed(code: (m['code'] as num).toInt(), name: m['name'] as String?));
      });
      _show(); // The visitor's own links show even when the list does not load.
      final res = await _http.get(settings.resolve('releases.json'), headers: {'cache-control': 'no-cache'});
      if (res.statusCode != 200) throw ShelfError('the release list answered ${res.statusCode}');
      final json = jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
      _released = [for (final a in json['apps'] as List<dynamic>) StoreApp.fromJson(a as Map<String, dynamic>)];
      _show();
    } on Object catch (e) {
      error = e.toString();
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  static List<Map<String, dynamic>> _list(String? json) => [
    for (final e in jsonDecode(json ?? '[]') as List<dynamic>) e as Map<String, dynamic>,
  ];

  void _show() {
    catalog = Catalog(apps: Catalog.ordered([..._released, for (final e in _own) StoreApp.fromJson(e)]));
  }

  // Nothing to ask a phone: what was downloaded is read in [refresh].
  @override
  Future<void> refreshInstalled() async => notifyListeners();

  @override
  Future<void> open(StoreApp app) async => install(app, app.latest!);

  @override
  Future<String?> install(StoreApp app, StoreVersion version, {bool auto = false}) async {
    openLink(settings.resolve(version.file));
    if (isOwn(app)) return null;
    // An older version taken from the list does not hide that a newer one was taken before.
    if (version.code >= (installed[app.package]?.code ?? 0)) {
      installed = {...installed, app.package: Installed(code: version.code, name: version.name)};
      notifyListeners();
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(
        _gotKey,
        jsonEncode(installed.map((pkg, i) => MapEntry(pkg, {'code': i.code, 'name': i.name}))),
      );
    }
    return null;
  }

  /// Keeps a link of the visitor's own; returns why it was not kept, or null.
  Future<String?> addOwn(String name, String link, String version) async {
    final url = Uri.tryParse(link.trim());
    if (name.trim().isEmpty) return 'Give it a name';
    if (url == null || !(url.isScheme('http') || url.isScheme('https')) || url.host.isEmpty) {
      return 'The link must start with https://';
    }
    final now = DateTime.now();
    _own = [
      ..._own,
      {
        'package': '$ownPrefix${now.microsecondsSinceEpoch}',
        'name': name.trim(),
        'repo': url.toString(),
        'versions': [
          {
            'version_name': version.trim().isEmpty ? 'your link' : version.trim(),
            'version_code': 0,
            'file': url.toString(),
            'added': now.toUtc().toIso8601String(),
          },
        ],
      },
    ];
    await _saveOwn();
    return null;
  }

  Future<void> removeOwn(StoreApp app) async {
    _own = [
      for (final e in _own)
        if (e['package'] != app.package) e,
    ];
    await _saveOwn();
  }

  Future<void> _saveOwn() async {
    _show();
    notifyListeners();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_ownKey, jsonEncode(_own));
  }
}
