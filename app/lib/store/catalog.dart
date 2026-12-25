/// The shelf's index.json (schema 1, written by `shelf/catalog.py`): apps, each with its newest versions first.
library;

/// kuhy's release key: the only signer the store installs (the shelf refuses any other, and so does this app).
const kuhySigner = '9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846';

/// Package prefixes the store will install: kuhy's own apps only, never a way around focus mode.
const kuhyPrefixes = ['com.kuhy.', 'dev.kuhy.', 'com.kadonoakari', 'io.itch.kuhyx.'];

/// The store itself, on its own shelf.
const selfPackage = 'com.kuhy.app_store';

/// The build as what changed since the older build [from] (`shelf/patches.py`): a small part of the whole APK.
class Patch {
  const Patch({required this.from, required this.file, required this.size});

  factory Patch.fromJson(Map<String, dynamic> j) =>
      Patch(from: (j['from'] as num).toInt(), file: j['file'] as String, size: (j['size'] as num?)?.toInt() ?? 0);

  final int from;
  final String file;
  final int size;
}

class StoreVersion {
  const StoreVersion({
    required this.name,
    required this.code,
    required this.file,
    required this.size,
    required this.sha256,
    required this.signer,
    this.releaseName = '',
    this.minSdk,
    this.restarts = false,
    this.added,
    this.commit,
    this.notes = '',
    this.patches = const [],
  });

  factory StoreVersion.fromJson(Map<String, dynamic> j) => StoreVersion(
    name: j['version_name'] as String? ?? '',
    code: (j['version_code'] as num).toInt(),
    file: j['file'] as String,
    size: (j['size'] as num?)?.toInt() ?? 0,
    sha256: j['sha256'] as String? ?? '',
    signer: j['signer_sha256'] as String? ?? '',
    releaseName: j['release_name'] as String? ?? '',
    minSdk: (j['min_sdk'] as num?)?.toInt(),
    restarts: j['restarts'] as bool? ?? false,
    added: DateTime.tryParse(j['added'] as String? ?? ''),
    commit: j['commit'] as String?,
    notes: j['notes'] as String? ?? '',
    patches: [for (final p in (j['patches'] as List<dynamic>? ?? const [])) Patch.fromJson(p as Map<String, dynamic>)],
  );

  final String name;
  final int code;
  final String file;
  final int size;
  final String sha256;
  final String signer;

  /// The release's own name (`shelf/releases.py`), e.g. the 128th asteroid for release 1.2.8 of Todo.
  final String releaseName;
  final int? minSdk;

  /// Goes on by itself after an update, so its running service does not hold one back.
  final bool restarts;
  final DateTime? added;
  final String? commit;
  final String notes;
  final List<Patch> patches;

  /// The patch for a phone that has build [code], if the shelf made one.
  Patch? patchFrom(int? code) => patches.where((p) => p.from == code).firstOrNull;

  /// A link the visitor of the browser build added has no build number.
  String get label => [name, if (releaseName.isNotEmpty) releaseName, if (code > 0) '($code)'].join(' ');
}

class StoreApp {
  const StoreApp({required this.package, required this.name, required this.versions, this.repo, this.icon});

  factory StoreApp.fromJson(Map<String, dynamic> j) {
    final versions = [
      for (final v in (j['versions'] as List<dynamic>? ?? const [])) StoreVersion.fromJson(v as Map<String, dynamic>),
    ]..sort((a, b) => b.code.compareTo(a.code));
    return StoreApp(
      package: j['package'] as String,
      name: j['name'] as String? ?? j['package'] as String,
      repo: j['repo'] as String?,
      icon: j['icon'] as String?,
      versions: versions,
    );
  }

  final String package;
  final String name;
  final String? repo;
  final String? icon;
  final List<StoreVersion> versions;

  /// What to call the build on the phone: the shelf's label for its code, since an old APK carries an old version name.
  String labelOf(Installed installed) {
    for (final v in versions) {
      if (v.code == installed.code) return v.label;
    }
    return '${installed.name ?? '?'} (${installed.code})';
  }

  StoreVersion? get latest => versions.isEmpty ? null : versions.first;
}

class Catalog {
  const Catalog({required this.apps, this.updated, this.notice});

  /// Parses index.json; apps outside kuhy's prefixes are dropped, never shown.
  factory Catalog.fromJson(Map<String, dynamic> j) {
    final schema = j['schema'];
    if (schema != 1) throw FormatException('index.json schema $schema, this app reads 1');
    final apps = [
      for (final a in (j['apps'] as List<dynamic>? ?? const [])) StoreApp.fromJson(a as Map<String, dynamic>),
    ].where((a) => isKuhys(a.package) && a.versions.isNotEmpty).toList()..sort(_shelfOrder);
    return Catalog(apps: apps, updated: DateTime.tryParse(j['updated'] as String? ?? ''));
  }

  /// `apps` in the shelf's order.
  static List<StoreApp> ordered(Iterable<StoreApp> apps) => apps.toList()..sort(_shelfOrder);

  /// The store itself first, then the latest updated first; the name breaks a tie.
  static int _shelfOrder(StoreApp a, StoreApp b) {
    if (a.package == selfPackage || b.package == selfPackage) return a.package == selfPackage ? -1 : 1;
    final never = DateTime.utc(0);
    final byDate = (b.latest!.added ?? never).compareTo(a.latest!.added ?? never);
    return byDate != 0 ? byDate : a.name.toLowerCase().compareTo(b.name.toLowerCase());
  }

  final List<StoreApp> apps;
  final DateTime? updated;

  /// Set when the list is the public shelf alone because the login was refused.
  final String? notice;

  Catalog withNotice(String notice) => Catalog(apps: apps, updated: updated, notice: notice);
}

bool isKuhys(String package) => kuhyPrefixes.any(package.startsWith);

/// What the phone has of one app (from the package manager).
class Installed {
  const Installed({required this.code, this.name, this.signer, this.silent = false, this.hidden = false});

  final int code;
  final String? name;
  final String? signer;

  /// Android lets the store update it with no dialog (the store installed it, or is it).
  final bool silent;

  /// On the phone, but Focuser hides it for now (Cloud, every night): Android then answers as if it were gone.
  final bool hidden;
}
