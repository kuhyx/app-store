/// Whether this is the public browser build at kuhy.duckdns.org/apps/app-store/.
///
/// It has no shelf and no phone: the list is kuhy's public GitHub releases, made at build time
/// (`scripts/site_releases.py`), plus the links a visitor adds, kept in that browser. A const, so the compiler
/// drops the private shelf's address.
library;

/// True only in the public browser build.
const bool siteApp = bool.fromEnvironment('SITE_APP');
