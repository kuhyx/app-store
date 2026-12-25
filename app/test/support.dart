// Shelf fixtures and a fake package manager, shared by the unit and widget tests.
import 'dart:convert';
import 'dart:io';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/client.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

Map<String, dynamic> version(
  int code, {
  String sha = 'h',
  int? minSdk,
  String? file,
  String added = '2026-12-16T08:00:00Z',
  int? patchFrom,
  bool restarts = false,
}) => {
  'version_name': '1.0.$code',
  'version_code': code,
  'file': file ?? 'com.kuhy.demo/com.kuhy.demo-1.0.$code+$code.apk',
  'size': 4,
  'sha256': sha,
  'signer_sha256': kuhySigner,
  'min_sdk': minSdk,
  if (restarts) 'restarts': true,
  'added': added,
  'commit': 'abc1234',
  'notes': 'one\ntwo',
  if (patchFrom != null)
    'patches': [
      {'from': patchFrom, 'file': 'com.kuhy.demo/com.kuhy.demo-1.0.$code+$code-from-$patchFrom.zst', 'size': 1},
    ],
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
  Future<Map<String, Object?>> checkApk(String path) async {
    if (File(path).readAsStringSync() == 'patched') return {...apk, 'sha256': patchedSha ?? apk['sha256']};
    return apk;
  }

  /// What a patched file hashes to, when it is not what the shelf promised.
  String? patchedSha;
  String? patchError;
  final patched = <String>[];
  @override
  Future<void> patch(String package, String patch, String out, int size) async {
    patched.add('$package ${File(patch).readAsStringSync()} $size');
    File(out).writeAsStringSync('patched');
    if (patchError != null) throw PlatformException(code: 'patch', message: patchError);
  }

  @override
  Future<bool> roaming() async => abroad;

  /// Each time an install held the store awake (true) and let it go (false).
  final awake = <bool>[];

  @override
  Future<void> hold() async => awake.add(true);

  @override
  Future<void> letGo() async => awake.add(false);

  @override
  Future<bool> holdMobileData() async {
    if (mobileData) holds++;
    return mobileData;
  }

  final Set<String> inUse = {};

  /// Apps with no window, but with a service at work.
  final Set<String> serving = {};
  @override
  Future<bool> free(String package, {bool restarts = false}) async =>
      !inUse.contains(package) && (restarts || !serving.contains(package));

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

/// The shelf's answer to `index.json.gz`: [list], packed.
http.Response packedList(Object list, {int status = 200, Map<String, String> headers = const {}}) =>
    http.Response.bytes(gzip.encode(utf8.encode(jsonEncode(list))), status, headers: headers);
