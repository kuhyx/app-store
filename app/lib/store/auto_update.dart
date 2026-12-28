import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/controller.dart';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// When the store opens: read the shelf, then update what needs no tap, over mobile data too (kuhy, 2026-12-24).
/// While roaming it only reads.
Future<void> openStore(StoreController c) async {
  await c.refresh();
  final rest = await Rest.take();
  if (c.error != null) return;
  await listenToShelf(c, again: true);
  if (rest == Rest.all) return c.updateAll();
  if (await c.bridge.roaming()) return;
  await c.autoUpdate(rest: await c.bridge.canReopen() ? Rest.opening : null);
}

/// The background run: update everything Android allows, and name the rest in one notification.
Future<void> backgroundUpdate(StoreController c) async {
  await c.refresh();
  await Rest.background.clear();
  // The job waits for a network that does not roam, but past a Wi-Fi that blocks the store the mobile one may.
  if (c.error != null || await c.bridge.roaming()) return;
  await listenToShelf(c, again: false);
  await _note(c, await c.autoUpdate(rest: Rest.background));
}

/// Has the phone told of each change of the shelf (Push.kt). Without it the background run looks every 15 minutes, so
/// a failure here is no error to show. `again`: also when it is set up already, as `push.json` may have changed.
Future<void> listenToShelf(StoreController c, {required bool again}) async {
  if (c.viaMobile) return;
  try {
    if (!again && await c.bridge.pushReady()) return;
    final config = await c.client.pushConfig();
    if (config != null) await c.bridge.configurePush(config);
  } on Exception catch (e) {
    debugPrint('no push: $e');
  }
}

/// Shows the note only when the list changed: one kuhy swiped away does not come back at every run. Android
/// drops the note when the store itself is updated, so a new build of the store shows it again.
Future<void> _note(StoreController c, List<StoreApp> needTap) async {
  final prefs = await SharedPreferences.getInstance();
  final own = c.installed[selfPackage]?.code;
  final now = needTap.isEmpty ? '' : [own, for (final a in needTap) '${a.package} ${a.latest!.code}'].join(',');
  if (now == (prefs.getString(_notedKey) ?? '')) return;
  await c.bridge.notifyTapNeeded([for (final a in needTap) a.name]);
  await prefs.setString(_notedKey, now);
}

const _notedKey = 'tap_needed';

/// The background run's own download folder, apart from the window's, cleared of what a stopped run left.
Future<Directory> backgroundDir() async {
  final dir = Directory('${(await getTemporaryDirectory()).path}/background');
  return dir.create();
}

Future<void> clearBackgroundDir() async {
  final dir = await backgroundDir();
  if (dir.existsSync()) dir.deleteSync(recursive: true);
}
