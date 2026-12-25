import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/status.dart';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// One app's install in flight: downloading (with progress), checking, installing, or what went wrong.
class Job {
  const Job(this.step, {this.progress, this.error});

  final String step;
  final double? progress;
  final String? error;
}

/// The store's state: the shelf, what the phone has, and the installs in flight.
class StoreController extends ChangeNotifier {
  StoreController({
    required this.settings,
    PackageBridge? bridge,
    ShelfClient? client,
    this.cacheDir,
    this.background = false,
  }) : bridge = bridge ?? const PackageBridge(),
       _client = client; // ignore: prefer_initializing_formals

  ShelfSettings settings;
  final PackageBridge bridge;
  ShelfClient? _client;
  final Future<Directory> Function()? cacheDir;

  /// The run without a window: Android holds its job, so its installs need no holding ([PackageBridge.hold]).
  final bool background;

  /// The window and the background run share the kept list, so it is not in [cacheDir].
  ShelfClient get client => _client ??= ShelfClient(settings, cacheDir: getTemporaryDirectory);

  Catalog? catalog;
  Map<String, Installed> installed = const {};
  int sdkInt = 1 << 30;
  bool loading = false;
  String? error;
  final Map<String, Job> jobs = {};

  /// The Wi-Fi blocks the store, so the shelf was read over mobile data: downloads go that way too.
  bool viaMobile = false;

  void useSettings(ShelfSettings s) {
    settings = s;
    _client = null;
  }

  AppStatus statusFor(StoreApp app) => statusOf(app, installed[app.package], sdkInt);

  // What the buttons say and do: the browser build (`site/site_controller.dart`) differs.
  String installLabel(StoreApp app) => 'Install';
  String currentLabel(StoreApp app) => 'Open';
  Future<void> open(StoreApp app) => bridge.launch(app.package);

  /// Whether an older or the same build of the version list can be fetched again.
  bool get anyVersion => false;
  bool get canUpdateAll => true;

  bool get busy => jobs.values.any((j) => j.error == null);

  /// The order on screen: the store, then apps with an update waiting or an install in flight, then the rest;
  /// the catalog has each part latest updated first.
  List<StoreApp> get apps {
    int part(StoreApp a) {
      if (a.package == selfPackage) return 0;
      final running = jobs.containsKey(a.package) && jobs[a.package]!.error == null;
      return running || statusFor(a).state == AppState.update ? 1 : 2;
    }

    final all = catalog?.apps ?? const <StoreApp>[];
    return [
      for (final p in [0, 1, 2]) ...all.where((a) => part(a) == p),
    ];
  }

  List<StoreApp> get updatable => [...?catalog?.apps.where((a) => statusFor(a).state == AppState.update)];

  /// Goes over mobile data when the Wi-Fi blocks the store.
  Future<void> refresh() async {
    loading = true;
    error = null;
    notifyListeners();
    try {
      catalog = await _fetch();
      await refreshInstalled();
      sdkInt = await bridge.sdkInt();
    } on Object catch (e) {
      error = e.toString();
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<Catalog> _fetch() async {
    try {
      final shelf = await client.fetch();
      // Right after a read over mobile data the traffic still goes that way, so this proves nothing about the Wi-Fi.
      if (!viaMobile || !await bridge.onMobileData()) viaMobile = false;
      return viaMobile ? shelf.withNotice(_mobileNotice) : shelf;
    } on ShelfUnreachable {
      viaMobile = false;
      if (!await bridge.holdMobileData()) rethrow;
      try {
        final shelf = await client.fetch();
        viaMobile = true;
        return shelf.withNotice(_mobileNotice);
      } finally {
        await bridge.releaseMobileData();
      }
    }
  }

  static const _mobileNotice = 'This Wi-Fi blocks the store: using mobile data';

  Future<void> refreshInstalled() async {
    final apps = catalog?.apps ?? const <StoreApp>[];
    installed = await bridge.installed([for (final a in apps) a.package]);
    notifyListeners();
  }

  void _set(String pkg, Job? job) {
    if (job == null) {
      jobs.remove(pkg);
    } else {
      jobs[pkg] = job;
    }
    notifyListeners();
  }

  /// Download, check and install `version` of `app`. Returns null on success, else the reason it stopped.
  /// `auto`: nobody tapped, so it opens no dialog and no settings page.
  Future<String?> install(StoreApp app, StoreVersion version, {bool auto = false}) =>
      _awake(() => _install(app, version, auto));

  /// Runs `work` to its end also when kuhy leaves the store. A run of several installs is one such work: Android lets
  /// a store that is not on screen start no new hold between two of them.
  Future<T> _awake<T>(Future<T> Function() work) async {
    if (background) return work();
    await bridge.hold();
    try {
      return await work();
    } finally {
      await bridge.letGo();
    }
  }

  Future<String?> _install(StoreApp app, StoreVersion version, bool auto) async {
    if (jobs[app.package]?.error == null && jobs.containsKey(app.package)) return 'already running';
    if (!isKuhys(app.package)) return '${app.package} is not one of kuhy\'s apps';
    if (!await bridge.canInstall()) {
      if (!auto) await bridge.openInstallSettings();
      _set(app.package, const Job('', error: 'allow App Store to install apps, then tap again'));
      return jobs[app.package]!.error;
    }
    File? file;
    var held = false;
    try {
      _set(app.package, const Job('downloading', progress: 0));
      final dir = await (cacheDir ?? getTemporaryDirectory)();
      held = viaMobile && await bridge.holdMobileData();
      file = await _patched(app, version, dir);
      if (file == null) {
        file = await client.download(version.file, version.size, dir, _progress(app));
        _set(app.package, const Job('checking'));
        final problem = apkProblem(version, app.package, await bridge.checkApk(file.path));
        if (problem != null) throw ShelfError(problem);
      }
      _set(app.package, const Job('installing'));
      final failed = await bridge.install(file.path, auto: auto);
      if (failed != null) throw ShelfError(failed);
      _set(app.package, null);
      await refreshInstalled();
      return null;
    } on Object catch (e) {
      _set(app.package, Job('', error: e.toString()));
      return e.toString();
    } finally {
      if (held) await bridge.releaseMobileData();
      if (file != null && file.existsSync()) file.deleteSync();
    }
  }

  void Function(double) _progress(StoreApp app) =>
      (f) => _set(app.package, Job('downloading', progress: f));

  /// The APK of `version` made from the build on the phone and the shelf's patch, checked like a download; null when
  /// there is no patch for that build or anything at all is off: the whole APK is taken then.
  Future<File?> _patched(StoreApp app, StoreVersion version, Directory dir) async {
    final patch = version.patchFrom(installed[app.package]?.code);
    if (patch == null) return null;
    final out = File('${dir.path}/${version.file.split('/').last}');
    File? diff;
    try {
      diff = await client.download(patch.file, patch.size, dir, _progress(app));
      _set(app.package, const Job('checking'));
      await bridge.patch(app.package, diff.path, out.path, version.size);
      final problem = apkProblem(version, app.package, await bridge.checkApk(out.path));
      if (problem == null) return out;
      debugPrint('patch of ${app.package}: $problem');
    } on Object catch (e) {
      debugPrint('patch of ${app.package}: $e');
    } finally {
      if (diff != null && diff.existsSync()) diff.deleteSync();
    }
    if (out.existsSync()) out.deleteSync();
    return null;
  }

  /// Before the store updates itself, which ends this process: notes what to go on with ([Rest.take]).
  Future<void> _selfFirst(Rest rest, {required bool auto}) async {
    final self = updatable.where((a) => a.package == selfPackage).firstOrNull;
    if (self == null) return;
    if (auto && !await bridge.free(selfPackage)) {
      waiting = true;
      return;
    }
    await rest.save();
    final failed = await install(self, self.latest!, auto: auto);
    await rest.clear(); // Still here: it did not go in.
    if (failed == appInUse) {
      waiting = true;
      _set(selfPackage, null); // Not a failure to show.
    }
  }

  /// Update every app the shelf has newer, one at a time, the store itself first (kuhy, 2026-12-22): it closes,
  /// opens again and goes on with the others.
  Future<void> updateAll() => _awake(() async {
    await _selfFirst(Rest.all, auto: false);
    for (final app in [...updatable]) {
      if (app.package != selfPackage) await install(app, app.latest!);
    }
  });

  /// An automatic update held back because its app is in use: the background run comes again soon.
  bool waiting = false;

  /// Installs, with nobody tapping, every update that needs no dialog, the store itself first; returns the
  /// apps whose update needs a tap. `rest`: how to go on once the store's own update ended this process; null
  /// leaves the store alone, since it would close under kuhy's finger and stay closed.
  Future<List<StoreApp>> autoUpdate({required Rest? rest}) async {
    waiting = false;
    return updatable.isEmpty ? const [] : await _awake(() => _autoUpdate(rest));
  }

  Future<List<StoreApp>> _autoUpdate(Rest? rest) async {
    final granted = await bridge.canInstall();
    final needTap = <StoreApp>[];
    if (rest != null && granted && (installed[selfPackage]?.silent ?? false)) await _selfFirst(rest, auto: true);
    for (final app in [...updatable]) {
      if (app.package == selfPackage) {
        if (rest != null && (!granted || !installed[selfPackage]!.silent || jobs[selfPackage]?.error == tapNeeded)) {
          needTap.add(app);
        }
        continue;
      }
      // The window and the background job may both be at it: skip what the other one just did.
      await refreshInstalled();
      if (statusFor(app).state != AppState.update) continue;
      if (!granted || !installed[app.package]!.silent) {
        needTap.add(app);
        continue;
      }
      // Asked before the download, so an app in use costs no traffic at each try.
      if (!await bridge.free(app.package, restarts: app.latest!.restarts)) {
        waiting = true;
        continue;
      }
      final failed = await install(app, app.latest!, auto: true);
      if (failed == tapNeeded) needTap.add(app);
      if (failed == appInUse) {
        waiting = true;
        _set(app.package, null); // Not a failure to show.
      }
    }
    return needTap;
  }
}

/// What an update run still has to do once the store has updated itself. `ReplacedReceiver` in
/// AutoUpdateJob.kt reads the same words.
enum Rest {
  /// `Update all`, in the window, on any network.
  all('window all'),

  /// The updates at the opening of the store.
  opening('window auto'),
  background('background');

  const Rest(this.word);

  final String word;

  static const _key = 'rest_of_updates';

  /// The note as the other engine (window, background job) may have left it a moment ago, unless it is older than
  /// ten minutes.
  static Future<Rest?> _read(SharedPreferences prefs) async {
    await prefs.reload();
    final note = prefs.getString(_key);
    if (note == null) return null;
    final cut = note.lastIndexOf(' ');
    final at = DateTime.fromMillisecondsSinceEpoch(int.tryParse(note.substring(cut + 1)) ?? 0);
    if (DateTime.now().difference(at) > const Duration(minutes: 10)) return null;
    return Rest.values.where((r) => r.word == note.substring(0, cut)).firstOrNull;
  }

  /// The background run leaves a window's note alone: with both at it, the store has to open again.
  Future<void> save() async {
    final prefs = await SharedPreferences.getInstance();
    if (this == background && (await _read(prefs) ?? background) != background) return;
    await prefs.setString(_key, '$word ${DateTime.now().millisecondsSinceEpoch}');
  }

  /// Takes back this run's own note.
  Future<void> clear() async {
    final prefs = await SharedPreferences.getInstance();
    if (await _read(prefs) == this) await prefs.remove(_key);
  }

  /// The note left before the store's update, once.
  static Future<Rest?> take() async {
    final prefs = await SharedPreferences.getInstance();
    final rest = await _read(prefs);
    await prefs.remove(_key);
    return rest;
  }
}
