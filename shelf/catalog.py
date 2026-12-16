"""The shelf: `<shelf>/index.json` plus `<shelf>/<package>/` folders of APKs and an icon.

Every change runs under one flock (`.store.lock`), so parallel sessions publishing at once never lose an entry,
and every file is written to a temp name and renamed, so the phone never reads half a file.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import apk as apkmod
from . import config

SCHEMA = 1


class StoreError(Exception):
    """A publish was refused; the message says why."""


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def locked(shelf: Path) -> Iterator[None]:
    shelf.mkdir(parents=True, exist_ok=True)
    with (shelf / config.LOCK).open("a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def load(shelf: Path) -> dict[str, Any]:
    """Return the index; an empty one when the shelf is new."""
    try:
        data = json.loads((shelf / config.INDEX).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema": SCHEMA, "updated": None, "apps": []}
    if data.get("schema") != SCHEMA:
        raise StoreError(f"index.json schema {data.get('schema')!r}, this tool writes {SCHEMA}")
    return data


def _write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def save(shelf: Path, data: dict[str, Any]) -> None:
    data["updated"] = now()
    data["apps"].sort(key=lambda a: a["name"].lower())
    _write_atomic(shelf / config.INDEX, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())


def find(data: dict[str, Any], package: str) -> dict[str, Any] | None:
    return next((a for a in data["apps"] if a["package"] == package), None)


def latest_code(shelf: Path, package: str) -> int:
    """Return the newest versionCode on the shelf for `package`, 0 when it has none."""
    app = find(load(shelf), package)
    return max((v["version_code"] for v in app["versions"]), default=0) if app else 0


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check(info: apkmod.ApkInfo, signer: str) -> None:
    """Refuse an APK that is not kuhy's own release build."""
    if not info.package.startswith(config.PREFIXES):
        raise StoreError(f"{info.package} is not one of kuhy's packages ({', '.join(config.PREFIXES)})")
    want = config.signer()
    if want != "any" and signer != want:
        raise StoreError(
            f"{info.package} is signed by {signer[:16]}..., not kuhy's release key {want[:16]}... "
            "(debug-signed? the build had no android/key.properties)"
        )


def add(
    apk_path: Path,
    *,
    repo: str | None = None,
    commit: str | None = None,
    notes: str = "",
    shelf: Path | None = None,
) -> dict[str, Any]:
    """Put one APK on the shelf and return its version entry.

    Refused: a foreign package or key, or a versionCode not above every one on the shelf (Android never
    installs a lower code over a higher one, so the store could not offer it). The same file again is a no-op.
    """
    shelf = shelf or config.shelf()
    info = apkmod.inspect(apk_path)
    signer = apkmod.signer(apk_path)
    check(info, signer)
    digest = sha256(apk_path)
    with locked(shelf):
        data = load(shelf)
        app = find(data, info.package)
        if app is None:
            app = {"package": info.package, "name": info.label, "repo": repo, "icon": None, "versions": []}
            data["apps"].append(app)
        for v in app["versions"]:
            if v["version_code"] == info.version_code and v["sha256"] == digest:
                return v  # published already
        top = max((v["version_code"] for v in app["versions"]), default=0)
        if info.version_code <= top:
            raise StoreError(
                f"{info.package} versionCode {info.version_code} is not above the shelf's newest ({top}): "
                "a phone with that build could not update to it. Build with a higher --build-number."
            )
        folder = shelf / info.package
        folder.mkdir(exist_ok=True)
        name = f"{info.package}-{info.version_name}+{info.version_code}.apk"
        tmp = folder / f".tmp-{name}"
        shutil.copyfile(apk_path, tmp)
        os.chmod(tmp, 0o644)
        os.replace(tmp, folder / name)
        icon = apkmod.read_member(apk_path, info.icon) if info.icon else None
        if icon:
            _write_atomic(folder / "icon.png", icon)
            app["icon"] = f"{info.package}/icon.png"
        entry = {
            "version_name": info.version_name,
            "version_code": info.version_code,
            "file": f"{info.package}/{name}",
            "size": apk_path.stat().st_size,
            "sha256": digest,
            "signer_sha256": signer,
            "min_sdk": info.min_sdk,
            "added": now(),
            "commit": commit,
            "notes": notes.strip(),
        }
        app["name"] = info.label
        app["repo"] = repo or app.get("repo")
        app["versions"].insert(0, entry)
        app["versions"].sort(key=lambda v: v["version_code"], reverse=True)
        _prune(shelf, app)
        save(shelf, data)
        return entry


def _prune(shelf: Path, app: dict[str, Any]) -> None:
    for old in app["versions"][config.KEEP :]:
        with contextlib.suppress(FileNotFoundError):
            (shelf / old["file"]).unlink()
    del app["versions"][config.KEEP :]


def remove(package: str, shelf: Path | None = None) -> bool:
    """Take an app off the shelf with its files; False when it was not there."""
    shelf = shelf or config.shelf()
    with locked(shelf):
        data = load(shelf)
        app = find(data, package)
        if app is None:
            return False
        data["apps"].remove(app)
        shutil.rmtree(shelf / package, ignore_errors=True)
        save(shelf, data)
        return True
