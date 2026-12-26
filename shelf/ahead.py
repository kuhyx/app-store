"""The Gradle call ahead of a release's `flutter build`: it lints and compiles, and the release reuses its results."""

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


def _release_plugins(app_dir: Path) -> None:
    """Take the test-only plugins `flutter pub get` lists out of the app's code again, as `flutter build` does itself."""
    file = app_dir / "android/app/src/main/java/io/flutter/plugins/GeneratedPluginRegistrant.java"
    try:
        plugins = json.loads((app_dir / ".flutter-plugins-dependencies").read_text(encoding="utf-8"))["plugins"]
        text = file.read_text(encoding="utf-8")
    except (OSError, ValueError, KeyError):
        return
    for name in (p["name"] for p in plugins.get("android", []) if p.get("dev_dependency")):
        text = re.sub(rf"    try {{\n[^\n]*\n    }} catch [^\n]*\n[^\n]*registering plugin {name},[^\n]*\n    }}\n", "", text)
    file.write_text(text, encoding="utf-8")


def lint_first(p: Plan, abi: str, log) -> list[str]:
    """Return the Gradle call that lints the release ahead of it, [] for an app that gets none.

    An app that can compile its Dart code in that call too always gets one, any other app only with its line.
    Lint and R8 compete for the CPU inside a release, and one call should not hold the PC's build queue for over 60 s.
    The release still has lint in it: it takes this call's result from Gradle's build cache, or runs lint itself.
    """
    android = p.app_dir / "android"
    if not (android / dart_first.WORKER).is_file():
        try:
            asked = LINT_FIRST in (android / "gradle.properties").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        if not asked:
            return []
    flavored = p.flavor[:1].upper() + p.flavor[1:]
    tasks = dart_first.args(p, f":app:compileFlutterBuild{flavored}Release")
    if _lints(android):  # it compiles Kotlin and Java too
        tasks.append(f":app:lintVital{flavored}Release")
    elif tasks:
        tasks.append(f":app:compile{flavored}ReleaseJavaWithJavac")
    else:
        return []
    if not gradle_plugin.add_wrapper(p.app_dir):
        log(f"no Gradle wrapper for {android}: the release does that work itself")
        return []
    _version_lines(p)
    _release_plugins(p.app_dir)
    return [
        str(android / "gradlew"), "--project-dir", str(android), "--quiet", "--console=plain", f"-Ptarget-platform={abi}",
        "-Pbase-application-name=android.app.Application", *tasks,
    ]  # fmt: skip
