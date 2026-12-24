// Shelf fixtures and a fake package manager, shared by the unit and widget tests.
import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';

Map<String, dynamic> version(
  int code, {
  String sha = 'h',
  int? minSdk,
  String? file,
  String added = '2026-12-16T08:00:00Z',
}) => {
  'version_name': '1.0.$code',
  'version_code': code,
  'file': file ?? 'com.kuhy.demo/com.kuhy.demo-1.0.$code+$code.apk',
  'size': 4,
  'sha256': sha,
  'signer_sha256': kuhySigner,
  'min_sdk': minSdk,
  'added': added,
  'commit': 'abc1234',
  'notes': 'one\ntwo',
};

Map<String, dynamic> index(List<Map<String, dynamic>> apps) => {'schema': 1, 'updated': null, 'apps': apps};

Map<String, dynamic> demo(List<Map<String, dynamic>> versions, {String pkg = 'com.kuhy.demo', String name = 'Demo'}) =>
    {'package': pkg, 'name': name, 'repo': 'kuhyx/demo', 'icon': null, 'versions': versions};

class FakeBridge extends PackageBridge {
  FakeBridge();

  Map<String, Installed> have = {};
  bool allowed = true;
  bool openedSettings = false;
  Map<String, Object?> apk = {};
  String? installResult;
  final installs = <String>[];
  final autos = <bool>[];
  final notes = <List<String>>[];
  bool abroad = false;
  bool mobileData = false;
  int holds = 0;
  int releases = 0;

  @override
  Future<int> sdkInt() async => 36;
  @override
  Future<Map<String, Installed>> installed(List<String> packages) async => {
    for (final p in packages)
      if (have.containsKey(p)) p: have[p]!,
  };
  @override
  Future<bool> canInstall() async => allowed;
  @override
  Future<void> openInstallSettings() async => openedSettings = true;
  @override
  Future<Map<String, Object?>> checkApk(String path) async => apk;
  @override
  Future<bool> roaming() async => abroad;
  @override
  Future<bool> holdMobileData() async {
    if (mobileData) holds++;
    return mobileData;
  }

  final Set<String> inUse = {};
  @override
  Future<bool> free(String package) async => !inUse.contains(package);

  String? push;
  @override
  Future<bool> pushReady() async => push != null;
  @override
  Future<void> configurePush(String json) async => push = json;

  bool reopens = false;
  @override
  Future<bool> canReopen() async => reopens;
  @override
  Future<bool> onMobileData() async => holds > releases;
  @override
  Future<void> releaseMobileData() async => releases++;
  @override
  Future<void> notifyTapNeeded(List<String> names) async => notes.add(names);
  @override
  Future<String?> install(String path, {bool auto = false}) async {
    installs.add(path);
    autos.add(auto);
    if (installResult == null) have['com.kuhy.demo'] = Installed(code: apk['code']! as int, signer: kuhySigner);
    return installResult;
  }
}
