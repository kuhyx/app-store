"""Two sessions that release one app: they take turns, and the older code never replaces the newer.

kuhy 2026-12-24: "set them up so two sessions cant clash together".

Only the shelf needs turns. The next in line builds while it waits: the build queue is the long part of a release, and
three calls stand in it one after the other. A second release of an app stood behind all three of the first (2026-12-30).
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

from . import catalog, config
from .errors import BuildError

Git = Callable[..., str]
PLANS_S = 5  # s the next in line gives the holder to name its build; one that never does ran an older store


def _who(path: Path) -> dict[str, str | int]:
    card = os.environ.get("TODOIMPL_CARD", "")
    return {"who": f"card {card}" if card else f"process {os.getpid()}", "path": str(path), "since": catalog.now()}


def _holder(said: dict) -> str:
    try:
        return f"{said['who']} from {said['path']} since {said['since']}"
    except KeyError:
        return "another session"


def _said(fh: IO[str]) -> dict:
    """Return what the holder wrote about itself, {} when it is not (yet) readable."""
    fh.seek(0)
    try:
        said = json.loads(fh.read())
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def _holds_code(fh: IO[str]) -> dict:
    """Return the holder's words once they name its build: it plans that in the first seconds of its turn."""
    for _ in range(PLANS_S * 10):
        if "code" in (said := _said(fh)):
            return said
        time.sleep(0.1)
    return _said(fh)


def _take(fh: IO[str]) -> bool:
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


class Turn:
    """The one release of an app: whether it had to wait for another session's, and what the next in line may know."""

    def __init__(self, fh: IO[str], path: Path, *, waited: bool) -> None:
        self.waited = waited
        self._fh = fh
        self._who = _who(path)
        self.say()

    def say(self, **more: str | int) -> None:
        """Tell the next in line who holds the turn, and `more`: the `commit` and the versionCode (`code`) it builds."""
        self._fh.truncate(0)
        self._fh.write(json.dumps(self._who | more))
        self._fh.flush()


@contextlib.contextmanager
def app_turn(package: str, path: Path, log, meanwhile: Callable[[dict], None] | None = None) -> Iterator[Turn]:
    """Hold the one release of `package`.

    While another session holds it, the next in line runs `meanwhile` with the holder's words; the others stand behind.
    """
    folder = config.state() / "turns"
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / f"{package}.lock"
    with (folder / f"{package}.next.lock").open("a") as line, lock.open("a+", encoding="utf-8") as fh:
        waited = not _take(line)
        if waited:
            log(f"{package} is being released by {_holder(_said(fh))}: waiting for it, behind another release")
            fcntl.flock(line, fcntl.LOCK_EX)
        if not _take(fh):
            if not waited:
                log(f"{package} is being released by {_holder(_said(fh))}: waiting for it")
            waited = True
            if meanwhile is not None:
                meanwhile(_holds_code(fh))
            fcntl.flock(fh, fcntl.LOCK_EX)
        fcntl.flock(line, fcntl.LOCK_UN)
        try:
            yield Turn(fh, path, waited=waited)
        finally:
            fh.truncate(0)


def _holds(git: Git, root: Path, commit: str, ref: str) -> bool:
    try:
        git(root, "merge-base", "--is-ancestor", commit, ref)
    except BuildError:
        return False
    return True


def newest(package: str, shelf: Path) -> dict | None:
    app = catalog.find(catalog.load(shelf), package)
    return app["versions"][0] if app and app["versions"] else None


def refuse_older(git: Git, root: Path, package: str, shelf: Path) -> None:
    """Refuse a build that lacks pushed work the shelf's newest build already has.

    A shelf build from a branch that never landed stops nobody: its commit is not on origin.
    """
    entry = newest(package, shelf)
    commit = ((entry or {}).get("commit") or "").removesuffix("-dirty")
    if not commit or _holds(git, root, commit, "HEAD"):
        return
    with contextlib.suppress(BuildError):  # offline, or a repo without a remote: judged by what is here
        git(root, "fetch", "-q", "origin")
    if any(_holds(git, root, commit, ref) for ref in ("origin/HEAD", "origin/main", "origin/master")):
        raise BuildError(
            f"the shelf has {package} {entry['version_name']} from {commit}, and this checkout lacks that commit: another "
            "session released newer code. Take in origin's branch first (git pull --rebase), then release"
        )
