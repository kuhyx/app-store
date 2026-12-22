import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/status.dart';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';

/// One app's install in flight: downloading (with progress), checking, installing, or what went wrong.
class Job {
  const Job(this.step, {this.progress, this.error});

  final String step;
  final double? progress;
  final String? error;
}

/// The store's state: the shelf, what the phone has, and the installs in flight.
class StoreController extends ChangeNotifier {
  StoreController({required this.settings, PackageBridge? bridge, ShelfClient? client, this.cacheDir})
    : bridge = bridge ?? const PackageBridge(),
      _client = client; // ignore: prefer_initializing_formals

  ShelfSettings settings;
  final PackageBridge bridge;
  ShelfClient? _client;
  final Future<Directory> Function()? cacheDir;

  ShelfClient get client => _client ??= ShelfClient(settings);

  Catalog? catalog;
  Map<String, Installed> installed = const {};
  int sdkInt = 1 << 30;
  bool loading = false;
  String? error;
  final Map<String, Job> jobs = {};

  void useSettings(ShelfSettings s) {
    settings = s;
    _client = null;
  }

  AppStatus statusFor(StoreApp app) => statusOf(app, installed[app.package], sdkInt);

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

  Future<void> refresh() async {
    loading = true;
    error = null;
    notifyListeners();
    try {
      catalog = await client.fetch();
      await refreshInstalled();
      sdkInt = await bridge.sdkInt();
    } on Object catch (e) {
      error = e.toString();
    } finally {
      loading = false;
      notifyListeners();
    }
  }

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
  Future<String?> install(StoreApp app, StoreVersion version, {bool auto = false}) async {
    if (jobs[app.package]?.error == null && jobs.containsKey(app.package)) return 'already running';
    if (!isKuhys(app.package)) return '${app.package} is not one of kuhy\'s apps';
    if (!await bridge.canInstall()) {
      if (!auto) await bridge.openInstallSettings();
      _set(app.package, const Job('', error: 'allow App Store to install apps, then tap again'));
      return jobs[app.package]!.error;
    }
    File? file;
    try {
      _set(app.package, const Job('downloading', progress: 0));
      final dir = await (cacheDir ?? getTemporaryDirectory)();
      file = await client.download(version, dir, (f) => _set(app.package, Job('downloading', progress: f)));
      _set(app.package, const Job('checking'));
      final problem = apkProblem(version, app.package, await bridge.checkApk(file.path));
      if (problem != null) throw ShelfError(problem);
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
      if (file != null && file.existsSync()) file.deleteSync();
    }
  }

  /// Update every app the shelf has newer, one at a time (the store itself last: its update restarts it).
  Future<void> updateAll(String selfPackage) async {
    for (final app in _selfLast(selfPackage)) {
      await install(app, app.latest!);
    }
  }

  List<StoreApp> _selfLast(String selfPackage) =>
      updatable..sort((a, b) => (a.package == selfPackage ? 1 : 0) - (b.package == selfPackage ? 1 : 0));

  /// Installs, with nobody tapping, every update Android allows without its dialog; returns the apps whose
  /// update needs a tap (on the store's own update, which comes last, this process ends instead).
  /// `updateSelf` is for the background: it would close the store under kuhy's finger.
  Future<List<StoreApp>> autoUpdate(String selfPackage, {required bool updateSelf}) async {
    final granted = await bridge.canInstall();
    final needTap = <StoreApp>[];
    for (final app in _selfLast(selfPackage)) {
      if (app.package == selfPackage && !updateSelf) continue;
      // The window and the background job may both be at it: skip what the other one just did.
      await refreshInstalled();
      if (statusFor(app).state != AppState.update) continue;
      if (!granted || !installed[app.package]!.silent) {
        needTap.add(app);
        continue;
      }
      if (await install(app, app.latest!, auto: true) == tapNeeded) needTap.add(app);
    }
    return needTap;
  }
}
