/// The shelf's index.json (schema 1, written by `shelf/catalog.py`): apps, each with its newest versions first.
library;

/// kuhy's release key: the only signer the store installs (the shelf refuses any other, and so does this app).
const kuhySigner = '9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846';

/// Package prefixes the store will install: kuhy's own apps only, never a way around focus mode.
const kuhyPrefixes = ['com.kuhy.', 'dev.kuhy.', 'com.kadonoakari'];

class StoreVersion {
  const StoreVersion({
    required this.name,
    required this.code,
    required this.file,
    required this.size,
    required this.sha256,
    required this.signer,
    this.minSdk,
    this.added,
    this.commit,
    this.notes = '',
  });

  factory StoreVersion.fromJson(Map<String, dynamic> j) => StoreVersion(
    name: j['version_name'] as String? ?? '',
    code: (j['version_code'] as num).toInt(),
    file: j['file'] as String,
    size: (j['size'] as num?)?.toInt() ?? 0,
    sha256: j['sha256'] as String? ?? '',
    signer: j['signer_sha256'] as String? ?? '',
    minSdk: (j['min_sdk'] as num?)?.toInt(),
    added: DateTime.tryParse(j['added'] as String? ?? ''),
    commit: j['commit'] as String?,
    notes: j['notes'] as String? ?? '',
  );

  final String name;
  final int code;
  final String file;
  final int size;
  final String sha256;
  final String signer;
  final int? minSdk;
  final DateTime? added;
  final String? commit;
  final String notes;

  String get label => '$name ($code)';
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

  StoreVersion? get latest => versions.isEmpty ? null : versions.first;
}

class Catalog {
  const Catalog({required this.apps, this.updated, this.notice});

  /// Parses index.json; apps outside kuhy's prefixes are dropped, never shown.
  factory Catalog.fromJson(Map<String, dynamic> j) {
    final schema = j['schema'];
    if (schema != 1) throw FormatException('index.json schema $schema, this app reads 1');
    final apps =
        [for (final a in (j['apps'] as List<dynamic>? ?? const [])) StoreApp.fromJson(a as Map<String, dynamic>)]
            .where((a) => isKuhys(a.package) && a.versions.isNotEmpty)
            .toList()
          ..sort((a, b) => a.name.toLowerCase().compareTo(b.name.toLowerCase()));
    return Catalog(apps: apps, updated: DateTime.tryParse(j['updated'] as String? ?? ''));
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
  const Installed({required this.code, this.name, this.signer});

  final int code;
  final String? name;
  final String? signer;
}
