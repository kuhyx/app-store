import 'package:app_store/store/catalog.dart';

enum AppState {
  /// Not on the phone: Install.
  notInstalled,

  /// The shelf has a higher versionCode: Update.
  update,

  /// The phone has the shelf's newest: Open.
  current,

  /// The phone's build is higher than anything on the shelf (a phone_deploy or CI build): nothing to do.
  newerInstalled,

  /// Installed, but hidden by Focuser for now: the store leaves it alone until it is back.
  hidden,

  /// Installed with another key (a debug build): Android would refuse the update without an uninstall,
  /// which wipes the app's data, so the store never offers it.
  otherKey,

  /// The shelf's newest needs a newer Android than this phone's.
  tooNew,
}

/// The one status of an app on this phone, with the action the store offers and why another is off.
class AppStatus {
  const AppStatus(this.state, this.target, this.reason);

  final AppState state;

  /// The version Install or Update puts on the phone; null when no action is offered.
  final StoreVersion? target;

  /// One line for the tile: what is installed, or why nothing is offered.
  final String reason;

  bool get actionable => target != null;
}

AppStatus statusOf(StoreApp app, Installed? installed, int sdkInt) {
  final latest = app.latest!;
  final minSdk = latest.minSdk;
  if (minSdk != null && minSdk > sdkInt) {
    return AppStatus(AppState.tooNew, null, 'needs Android API $minSdk, this phone has $sdkInt');
  }
  if (installed == null) {
    return AppStatus(AppState.notInstalled, latest, 'not installed');
  }
  final have = '${installed.name ?? '?'} (${installed.code})';
  if (installed.hidden) {
    return AppStatus(AppState.hidden, null, 'installed $have; Focuser hides it for now, updates wait until it is back');
  }
  if (installed.signer != null && installed.signer != latest.signer) {
    return AppStatus(AppState.otherKey, null, 'installed $have is signed with another key');
  }
  if (installed.code < latest.code) {
    return AppStatus(AppState.update, latest, 'installed $have');
  }
  if (installed.code == latest.code) {
    return AppStatus(AppState.current, null, 'up to date: $have');
  }
  return AppStatus(AppState.newerInstalled, null, 'installed $have is newer than the shelf');
}

/// Why a downloaded APK must not be installed, or null when it is the one the shelf promised.
String? apkProblem(StoreVersion want, String package, Map<String, Object?> apk) {
  if (apk['package'] != package) return 'the file is ${apk['package']}, not $package';
  if ((apk['code'] as num?)?.toInt() != want.code) return 'the file is build ${apk['code']}, not ${want.code}';
  if (apk['sha256'] != want.sha256) return 'the file does not match the shelf (sha256)';
  if (apk['signer'] != kuhySigner) return "the file is not signed with kuhy's key";
  return null;
}
