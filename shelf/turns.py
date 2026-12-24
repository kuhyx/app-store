"""Two sessions that release one app: they take turns, and the older code never replaces the newer.

kuhy 2026-12-24: "set them up so two sessions cant clash together".
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

from . import catalog, config
from .errors import BuildError

Git = Callable[..., str]


def _who(path: Path) -> dict[str, str | int]:
    card = os.environ.get("TODOIMPL_CARD", "")
    return {"who": f"card {card}" if card else f"process {os.getpid()}", "path": str(path), "since": catalog.now()}


def _holder(text: str) -> str:
    try:
        said = json.loads(text)
        return f"{said['who']} from {said['path']} since {said['since']}"
    except (ValueError, KeyError, TypeError):
        return "another session"


@contextlib.contextmanager
def app_turn(package: str, path: Path, log) -> Iterator[bool]:
    """Hold the one release of `package`; yield whether it had to wait for another session's."""
    lock = config.state() / "turns" / f"{package}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+", encoding="utf-8") as fh:
        waited = False
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            waited = True
            fh.seek(0)
            log(f"{package} is being released by {_holder(fh.read())}: waiting for it")
            fcntl.flock(fh, fcntl.LOCK_EX)
        fh.truncate(0)
        fh.write(json.dumps(_who(path)))
        fh.flush()
        try:
            yield waited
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
