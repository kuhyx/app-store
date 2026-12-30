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

  /// Beside the state's icon on the app's page: the build on the phone, or why nothing is offered. Empty: nothing to say.
  final String reason;

  bool get actionable => target != null;
}

AppStatus statusOf(StoreApp app, Installed? installed, int sdkInt) {
  final latest = app.latest!;
  final minSdk = latest.minSdk;
  if (minSdk != null && minSdk > sdkInt) {
    return AppStatus(AppState.tooNew, null, 'API $minSdk > $sdkInt');
  }
  if (installed == null) {
    return AppStatus(AppState.notInstalled, latest, '');
  }
  final have = app.labelOf(installed);
  if (installed.hidden) {
    return AppStatus(AppState.hidden, null, 'Focuser · $have');
  }
  if (installed.signer != null && installed.signer != latest.signer) {
    return AppStatus(AppState.otherKey, null, 'Key · $have');
  }
  if (installed.code < latest.code) {
    return AppStatus(AppState.update, latest, have);
  }
  if (installed.code == latest.code) {
    return AppStatus(AppState.current, null, have);
  }
  return AppStatus(AppState.newerInstalled, null, 'Newer · $have');
}

/// Why a downloaded APK must not be installed, or null when it is the one the shelf promised.
String? apkProblem(StoreVersion want, String package, Map<String, Object?> apk) {
  if (apk['package'] != package) return 'Package: ${apk['package']} ≠ $package';
  if ((apk['code'] as num?)?.toInt() != want.code) return 'Build: ${apk['code']} ≠ ${want.code}';
  if (apk['sha256'] != want.sha256) return 'Checksum ≠';
  if (apk['signer'] != kuhySigner) return 'Signature ≠';
  return null;
}
