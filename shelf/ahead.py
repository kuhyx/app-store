"""The calls ahead of a release's `flutter build`: they compile and lint, and the release reuses their results."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from . import dart_first, gradle_plugin

if TYPE_CHECKING:
    from pathlib import Path

    from .build import Plan

LINT_FIRST = "# app-store: lint-first"  # this line in an app's android/gradle.properties: see `lint_first`


def _version_lines(p: Plan) -> None:
    """Put the release's version into android/local.properties, as flutter itself does when it builds."""
    file = p.app_dir / "android/local.properties"
    new = {"buildMode": "release", "versionName": p.version, "versionCode": str(p.build_number)}
    old = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    kept = [ln for ln in old if ln.split("=")[0].strip() not in {f"flutter.{k}" for k in new}]
    file.write_text("\n".join([*kept, *(f"flutter.{k}={v}" for k, v in new.items())]) + "\n", encoding="utf-8")


def _lints(android: Path) -> bool:
    """Whether a release here runs lint. An app with `checkReleaseBuilds` has it off, some leave it on in CI only."""
    files = (android / "app").glob("build.gradle*")
    return not any(re.search(r"^\s*checkReleaseBuilds\b", f.read_text(encoding="utf-8"), re.MULTILINE) for f in files)


def _registrant(app_dir: Path) -> tuple[Path, str, list[str]] | None:
    """Return the file that `flutter pub get` wrote the app's plugins into, its text, and the test-only plugins."""
    file = app_dir / "android/app/src/main/java/io/flutter/plugins/GeneratedPluginRegistrant.java"
    try:
        plugins = json.loads((app_dir / ".flutter-plugins-dependencies").read_text(encoding="utf-8"))["plugins"]
        text = file.read_text(encoding="utf-8")
        return file, text, [p["name"] for p in plugins.get("android", []) if p.get("dev_dependency")]
    except (OSError, ValueError, KeyError):
        return None


def needs_no_pub(app_dir: Path) -> bool:
    """Whether the release can skip its own `pub get`: the store ran one before it took a build slot.

    That step also takes the test-only plugins out of the app's code, so it stays while one is in there.
    """
    found = _registrant(app_dir)
    return found is not None and not any(f"registering plugin {name}," in found[1] for name in found[2])


def _release_plugins(app_dir: Path) -> None:
    """Take the test-only plugins `flutter pub get` lists out of the app's code again, as `flutter build` does itself."""
    found = _registrant(app_dir)
    if found is None:
        return
    file, text, test_only = found
    for name in test_only:
        text = re.sub(rf"    try {{\n[^\n]*\n    }} catch [^\n]*\n[^\n]*registering plugin {name},[^\n]*\n    }}\n", "", text)
    file.write_text(text, encoding="utf-8")


def lint_first(p: Plan, abi: str, log) -> list[list[str]]:
    """Return the calls that compile and lint the release ahead of it, [] for an app that gets none.

    An app with the Dart worker always gets them, any other app only its lint, and only with its line.
    Dart, Kotlin, lint and R8 compete for the CPU inside a release, and one call should not hold the PC's build queue
    for over 60 s. Dart beside Kotlin and lint took 46 s alone, but 78 s beside two other builds: each has its own call.
    So do the compile and the lint: together they held a slot for 67 to 101 s on a full PC (2026-12-30).
    The release still has lint in it: it takes the lint call's result from Gradle's build cache, or runs lint itself.
    """
    android = p.app_dir / "android"
    if not dart_first.has_worker(p.app_dir):
        try:
            asked = LINT_FIRST in (android / "gradle.properties").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        if not asked:
            return []
    dart = dart_first.call(p, abi)
    calls = [dart] if dart else []
    flavored = p.flavor[:1].upper() + p.flavor[1:]
    tasks = [f":app:compile{flavored}ReleaseJavaWithJavac"]  # Kotlin and Java, the plugins' too
    if _lints(android):
        tasks.append(f":app:lintVital{flavored}Release")
    elif not dart:
        return []
    if not gradle_plugin.add_wrapper(p.app_dir):
        log(f"no Gradle wrapper for {android}: the release does that work itself")
        return calls
    _version_lines(p)
    _release_plugins(p.app_dir)
    gradle = [
        str(android / "gradlew"), "--project-dir", str(android), "--quiet", "--console=plain", f"-Ptarget-platform={abi}",
        "-Pbase-application-name=android.app.Application",
    ]  # fmt: skip
    return [*calls, *([*gradle, task] for task in tasks)]
