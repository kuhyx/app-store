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
  Future<String?> install(StoreApp app, StoreVersion version) async {
    if (jobs[app.package]?.error == null && jobs.containsKey(app.package)) return 'already running';
    if (!isKuhys(app.package)) return '${app.package} is not one of kuhy\'s apps';
    if (!await bridge.canInstall()) {
      await bridge.openInstallSettings();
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
      final failed = await bridge.install(file.path);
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
    final apps = updatable..sort((a, b) => (a.package == selfPackage ? 1 : 0) - (b.package == selfPackage ? 1 : 0));
    for (final app in apps) {
      await install(app, app.latest!);
    }
  }
}
