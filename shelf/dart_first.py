"""Compile a release's Dart code in the call that lints it, ahead of `flutter build` (`build.lint_first`).

The compile is the longest step of a release (19 of 34 s in this app). Beside lint it costs that call next to nothing,
and `flutter build` finds it done when every value here is the one it passes to Gradle itself (`getBuildInfo` and
`toGradleConfig` in flutter_tools). With another value it compiles again: slower, never wrong.
"""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING

from . import config, gradle_plugin

if TYPE_CHECKING:
    from .build import Plan

CODED = "-Pdart-defines="
WORKER = "flutter_worker.gradle"  # in an app's android/: compiles its Dart code beside the other Gradle tasks


def defines(p: Plan) -> list[str]:
    """Return the `--dart-define` values of a release, in the order both calls pass them."""
    return [f"APP_BUILD={p.build_number}", f"APP_VERSION={p.version}", *config.defines(p.package)]


def shown(arg: str) -> str:
    """Return `arg` as the log may show it: a define's value may be a password."""
    if arg.startswith(CODED):
        return f"{CODED}..."
    return "=".join(arg.split("=", 2)[:2]) + "=..." if arg.startswith("--dart-define=") else arg


def args(p: Plan, task: str) -> list[str]:
    """Return what makes a Gradle call run the compile `task` too, [] when it cannot do so beside its other tasks."""
    shared = gradle_plugin.shared_folder(p.app_dir)
    if shared is None or not (p.app_dir / "android" / WORKER).is_file():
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
    except (OSError, ValueError, KeyError):
        return []
    coded = ",".join(base64.b64encode(d.encode()).decode() for d in [*defines(p), *own])
    return [
        "-Ptarget=lib/main.dart", f"{CODED}{coded}", "-Pdart-obfuscation=false", "-Ptrack-widget-creation=true",
        "-Ptree-shake-icons=true", "-Penable-hcpp=false", task,
    ]  # fmt: skip
