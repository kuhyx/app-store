"""Give each app build its own copy of the Flutter SDK's Gradle plugin, so builds can run side by side.

Every app builds that plugin in place, inside the shared SDK, and rebuilds it whenever the last build used another
Gradle version (seven are in use). Two at once could read a half-written jar ("Could not find implementation class
FlutterAppPluginLoaderPlugin", 2026-12-22), so store builds took turns, each one holding the turn through its own wait
for a build slot: six releases stood in line one behind the other (2026-12-24).
A bind mount puts a private copy at the same path, for that one build only.
"""

from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlparse

# What Gradle writes there: kept in a private copy between builds, never taken from the shared folder.
MADE = {"build", ".gradle", ".kotlin"}


def shared_folder(app_dir: Path) -> Path | None:
    """Return the plugin folder of the SDK `flutter pub get` resolved the app with, None when that is unknown."""
    try:
        root = json.loads((app_dir / ".dart_tool/package_config.json").read_text(encoding="utf-8"))["flutterRoot"]
    except (OSError, ValueError, KeyError):
        return None
    folder = Path(unquote(urlparse(root).path)) / "packages/flutter_tools/gradle"
    return folder if folder.is_dir() else None


def add_wrapper(app_dir: Path) -> bool:
    """Give the app the SDK's Gradle wrapper files it lacks; return whether it has a `gradlew` now.

    The files are gitignored and `flutter build` adds them, so a new worktree has none before its first build.
    """
    android, shared = app_dir / "android", shared_folder(app_dir)
    if shared is not None:
        source = shared.parents[2] / "bin/cache/artifacts/gradle_wrapper"
        for file in (f for f in source.rglob("*") if f.is_file()):
            target = android / file.relative_to(source)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, target)
                target.chmod(0o755)
    return (android / "gradlew").is_file()


def gradle_version(app_dir: Path) -> str:
    """Return the app's Gradle version: a copy built by the same one needs no rebuild."""
    try:
        text = (app_dir / "android/gradle/wrapper/gradle-wrapper.properties").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    found = re.search(r"/gradle-([\w.-]+?)(?:-(?:all|bin))?\.zip", text)
    return found[1] if found else "unknown"


def _refresh(shared: Path, folder: Path) -> None:
    """Bring the copy's sources up to the SDK's; what Gradle built there stays, and Gradle checks it by content."""
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        if old.name not in MADE:
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    shutil.copytree(shared, folder, ignore=lambda d, _: MADE if Path(d) == shared else set(), dirs_exist_ok=True)


@contextlib.contextmanager
def private(app_dir: Path, pool: Path) -> Iterator[list[str] | None]:
    """Yield the command prefix that runs a build on its own copy, None when this machine or app cannot have one."""
    shared = shared_folder(app_dir)
    if shared is None or not shutil.which("bwrap"):
        yield None
        return
    pool.mkdir(parents=True, exist_ok=True)
    for n in itertools.count():
        folder = pool / f"{gradle_version(app_dir)}-{n}"
        with folder.with_name(folder.name + ".lock").open("w") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            _refresh(shared, folder)
            prefix = ["bwrap", "--dev-bind", "/", "/", "--bind", str(folder), str(shared), "--"]
            works = subprocess.run([*prefix, "true"], capture_output=True, check=False).returncode == 0
            yield prefix if works else None
            return
