"""What kuhy's phone runs, and how a new app gets onto it.

kuhy, 2026-12-29: "you install it, if you can't install figure out a way of installing it permanently for all future
sessions". A session had told him to install an update that the phone had put in by itself 4 seconds after the release.
So a release now ends with what the phone really runs, and `store.sh install PACKAGE` adds an app the phone lacks.

`phone_test.sh "info PACKAGE"` asks the phone, over mobile data too. Only a new app needs adb: the store on the phone
updates apps by itself and never adds one. Nothing here uninstalls, clears or stops an app.
The phone answers `info` only for `com.kuhy.*` (Focuser's lock). For kuhy's other apps (Unified, Octoforge, herosi) adb
reads the version instead; before 2026-12-30 each of their releases said "the phone does not answer".
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import catalog, config, push

STORE = push.STORE
ASK_S, WAIT_S, POLL_S, INSTALL_S = 25, 60, 4, 600
NOTHING_TO_DO = "kuhy has nothing to install or tap."
_REFUSED = "not an order"
_VERSION = re.compile(r"versionCode=(?P<code>\d+).*?versionName=(?P<name>\S*)", re.DOTALL)
_INFO = re.compile(r"^\S+ (?P<name>\S*)\+(?P<code>\d+),", re.MULTILINE)


class SilentError(Exception):
    """The phone gave no answer; the message says why."""


def serial() -> str:
    """Return the phone's adb serial. Always named: an emulator is often attached too."""
    return os.environ.get("APP_STORE_PHONE", "23181JEGR08034")


def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
    try:
        # `adb shell` reads all of stdin: it would eat the rest of a script that is piped into the caller's shell.
        done = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SilentError(type(exc).__name__) from exc
    return done.returncode, f"{done.stdout}\n{done.stderr}".strip()


def installed(package: str) -> tuple[str, int] | None:
    """Return the version name and code on the phone, None when it says it lacks the app."""
    script = os.environ.get("APP_STORE_PHONE_TEST", str(config.HOME / ".claude/scripts/phone_test.sh"))
    code, said = _run([script, f"info {package}"], ASK_S)
    if found := _INFO.search(said):
        return found["name"], int(found["code"])
    if code == 1 and said.endswith(f"{package}: not installed"):
        return None
    if _REFUSED in said:
        return _by_adb(package)
    raise SilentError(said.splitlines()[-1][:200] if said else f"exit {code}")


def _by_adb(package: str) -> tuple[str, int] | None:
    """Read the version over adb, for a package that the phone's own `info` refuses."""
    code, said = _run(["adb", "-s", serial(), "shell", "dumpsys", "package", package], ASK_S)
    if found := _VERSION.search(said):
        return found["name"], int(found["code"])
    if code == 0 and "Unable to find package" in said:
        return None
    raise SilentError(said.splitlines()[-1][:200] if said else f"adb exit {code}")


def follow(package: str, code: int, log: Callable[[str], None], wait_s: float | None = None) -> bool:
    """Wait until the phone runs build `code`, say how it went, and return whether it does."""
    end = time.monotonic() + (WAIT_S if wait_s is None else wait_s)
    while True:
        try:
            has = installed(package)
            now = f"the phone has {'+'.join(map(str, has))}" if has else ""
        except SilentError as exc:
            has, now = ("", 0), f"the phone does not answer ({exc})"
        if has is None:
            log(
                f"NOT on the phone: it lacks {package}, and its store only updates apps. Did kuhy ask for this app? "
                f"Then install it yourself, do not tell him to: store.sh install {package}"
            )
            return False
        if has[1] >= code:
            log(f"on the phone: {package} {has[0]}+{has[1]}. {NOTHING_TO_DO}")
            return True
        if time.monotonic() >= end:
            log(
                f"not on the phone yet, {now}. Its store installs {package} build {code} by itself, once it is online "
                f"and the app is not in use. {NOTHING_TO_DO} Look again: store.sh install {package}"
            )
            return False
        time.sleep(POLL_S)


def install(package: str, log: Callable[[str], None]) -> bool:
    """Get the shelf's newest build of `package` onto the phone; return whether it runs there."""
    shelf = config.shelf()
    app = catalog.find(catalog.load(shelf), package)
    if not app or not app["versions"]:
        raise catalog.StoreError(f"{package} is not on the shelf: store.sh release first")
    newest: dict[str, Any] = app["versions"][0]
    try:
        lacks = installed(package) is None
    except SilentError:
        lacks = False
    if lacks:
        _add(package, shelf / newest["file"])
    else:
        push.announce(log)
    return follow(package, newest["version_code"], log)


def _add(package: str, apk: Path) -> None:
    """Install an app the phone lacks over adb. The store becomes its installer, so every update comes by itself."""
    adb = ["adb", "-s", serial()]
    try:
        code, said = _run([*adb, "shell", "dumpsys", "package", package], ASK_S)
        if code != 0:
            raise catalog.StoreError(f"adb does not reach the phone, and only adb can add a new app: {said[-200:]}")
        # Focuser hides apps for a while: they look gone, and their data is still there.
        if "versionCode=" in said:
            raise catalog.StoreError(f"{package} is on the phone, but hidden by Focuser now: nothing to install")
        code, said = _run([*adb, "install", "-r", "-i", STORE, str(apk)], INSTALL_S)
    except SilentError as exc:
        raise catalog.StoreError(f"adb gave no answer ({exc}): {package} is not installed") from exc
    if code != 0 or "Success" not in said:
        raise catalog.StoreError(f"adb install failed: {said[-300:]}")
