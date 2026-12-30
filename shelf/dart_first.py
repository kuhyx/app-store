"""Compile a release's Dart code in a call of its own, ahead of `flutter build` (`ahead.lint_first`).

The compile is the longest step of a release. Through Gradle it took 45 s of a full PC's build slot, and beside lint 78;
`flutter assemble`, which Gradle's compile task runs too, takes 26. The release finds the compile done when every value
here is the one that task passes (`createExecSpecActionFromTask` in Flutter's Gradle plugin): they name the folder in
.dart_tool/flutter_build. With another value it compiles again: slower, never wrong.
"""

from __future__ import annotations

import base64
import json
import re
from typing import TYPE_CHECKING

from . import config, gradle_plugin

if TYPE_CHECKING:
    from pathlib import Path

    from .build import Plan

CODED = "--DartDefines="
WORKER = "flutter_worker.gradle"  # an app's build file applies it: compiles its Dart code beside the other Gradle tasks
APPLIED = re.compile(rf"""^\s*apply\b[^\n]*["']([^"'\n]*\b{re.escape(WORKER)})["']""", re.MULTILINE)


def defines(p: Plan) -> list[str]:
    """Return the `--dart-define` values of a release, in the order both calls pass them."""
    return [f"APP_BUILD={p.build_number}", f"APP_VERSION={p.version}", *config.defines(p.package)]


def shown(arg: str) -> str:
    """Return `arg` as the log may show it: a define's value may be a password."""
    if arg.startswith(CODED):
        return f"{CODED}..."
    return "=".join(arg.split("=", 2)[:2]) + "=..." if arg.startswith("--dart-define=") else arg


def has_worker(app_dir: Path) -> bool:
    """Return whether the app compiles its Dart code in the worker: its own file, or one its repo's apps share.

    foss-phone-suite keeps one file in tool/ for its seven apps. Only android/ was looked at, so their Dart code compiled
    inside the release, which then held a build slot for 106 to 150 s (2026-12-30).
    """
    android = app_dir / "android"
    if (android / WORKER).is_file():
        return True
    texts = (f.read_text(encoding="utf-8") for f in (android / "app").glob("build.gradle*"))
    return any((android / name).is_file() for text in texts for name in APPLIED.findall(text))


def _min_sdk(app_dir: Path, shared: Path) -> int:
    """Return the `minSdk` of the app's build file: a number, Flutter's own, or `maxOf` the two."""
    own = "\n".join(f.read_text(encoding="utf-8") for f in (app_dir / "android/app").glob("build.gradle*"))
    ours = (shared / "src/main/kotlin/FlutterExtension.kt").read_text(encoding="utf-8")
    asked = re.search(r"^\s*minSdk(?:Version)?\b(.*)", own, re.MULTILINE)
    default = re.search(r"\bminSdkVersion: Int = (\d+)", ours)
    if asked is None or default is None:
        msg = f"no minSdk for {app_dir}"
        raise ValueError(msg)
    return max(int(n) for n in re.findall(r"\b\d+\b", asked[1].replace("flutter.minSdkVersion", default[1])))


def call(p: Plan, abi: str) -> list[str]:
    """Return the `flutter assemble` call of a release, [] for an app or an SDK whose values it cannot tell."""
    shared = gradle_plugin.shared_folder(p.app_dir)
    if shared is None or not has_worker(p.app_dir):
        return []
    try:
        sdk = json.loads((shared.parents[2] / "bin/cache/flutter.version.json").read_text(encoding="utf-8"))
        own = [
            *([f"FLUTTER_APP_FLAVOR={p.flavor}"] if p.flavor else []),
            f"FLUTTER_BUILD_NAME={p.version}", f"FLUTTER_BUILD_NUMBER={p.build_number}",
            f"FLUTTER_VERSION={sdk['frameworkVersion']}", f"FLUTTER_CHANNEL={sdk['channel']}",
            f"FLUTTER_GIT_URL={sdk['repositoryUrl']}", f"FLUTTER_FRAMEWORK_REVISION={sdk['frameworkRevision'][:10]}",
            f"FLUTTER_ENGINE_REVISION={sdk['engineRevision'][:10]}", f"FLUTTER_DART_VERSION={sdk['dartSdkVersion']}",
        ]  # fmt: skip
        min_sdk = _min_sdk(p.app_dir, shared)
    except (OSError, ValueError, KeyError):
        return []
    coded = ",".join(base64.b64encode(d.encode()).decode() for d in [*defines(p), *own])
    abis = abi.split(",")
    out = p.app_dir.resolve() / f"build/app/intermediates/flutter/{p.flavor + 'Release' if p.flavor else 'release'}"
    return [
        "flutter", "--quiet", "assemble", "--no-version-check", "--depfile", f"{out}/flutter_build.d",
        "--output", str(out), "-dTargetFile=lib/main.dart", "-dTargetPlatform=android", "-dBuildMode=release",
        "-dTrackWidgetCreation=true", "-dTreeShakeIcons=true", f"{CODED}{coded}", f"-dFlavor={p.flavor}",
        f"-dAndroidArchs={' '.join(abis)}", f"-dMinSdkVersion={min_sdk}",
        *(f"android_aot_bundle_release_{a}" for a in abis),
    ]  # fmt: skip
