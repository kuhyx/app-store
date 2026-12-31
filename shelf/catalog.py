"""The shelf: `<shelf>/index.json` plus `<shelf>/<package>/` folders of APKs and an icon.

A public app (its repo is public on GitHub and no kept build carries a private input: a dart-define or a gitignored
file under lib/ or assets/) lives in `<shelf>/public/<package>/` instead, and `<shelf>/public/index.json` lists the
public apps alone. Both indexes give file paths from the shelf root, so a phone resolves them the same way.

Every change runs under one flock (`.store.lock`), so parallel sessions publishing at once never lose an entry,
and every file is written to a temp name and renamed, so the phone never reads half a file.
"""

from __future__ import annotations

import contextlib
import fcntl
import gzip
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
from . import config, patches, releases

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


def _dump(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()


def save(shelf: Path, data: dict[str, Any]) -> None:
    """Write `index.json` (every app) and `public/index.json` (the public apps alone), each also as `.gz`."""
    data["updated"] = now()
    data["apps"].sort(key=lambda a: a["name"].lower())
    public = {**data, "apps": [a for a in data["apps"] if a.get("public")]}
    (shelf / config.PUBLIC).mkdir(exist_ok=True)
    for folder, content in ((shelf / config.PUBLIC, _dump(public)), (shelf, _dump(data))):
        _write_atomic(folder / config.INDEX_GZ, gzip.compress(content, 9, mtime=0))
        _write_atomic(folder / config.INDEX, content)


def is_public(app: dict[str, Any]) -> bool:
    """True when the app's repo is public and none of its kept builds carries a private input.

    A build with no `private_inputs` field (added before the field existed, or by hand) counts as private.
    """
    return all(v.get("private_inputs") == [] for v in app["versions"]) and config.repo_public(app.get("repo"))


def folder(app: dict[str, Any]) -> str:
    """The app's folder from the shelf root: `public/<package>` or `<package>`."""
    return f"{config.PUBLIC}/{app['package']}" if app.get("public") else app["package"]


def place(shelf: Path, app: dict[str, Any]) -> list[Path]:
    """Set `app["public"]` and link its files into the matching folder; return the old files to delete.

    The caller saves the index first and then deletes them, so a phone never reads a path that is gone.
    """
    app["public"] = is_public(app)
    want = folder(app)
    (shelf / want).mkdir(parents=True, exist_ok=True)
    stale: list[Path] = []
    # Each version's "file" and those of its patches, and the app's "icon".
    entries = [*app["versions"], *(p for v in app["versions"] for p in v.get("patches", [])), app]
    for entry in entries:
        key = "icon" if entry is app else "file"
        rel = entry.get(key)
        if not rel or rel.rsplit("/", 1)[0] == want:
            continue
        src, new = shelf / rel, f"{want}/{rel.rsplit('/', 1)[1]}"
        dst = shelf / new
        if src.is_file():
            with contextlib.suppress(FileNotFoundError):
                dst.unlink()
            os.link(src, dst)
            stale.append(src)
        entry[key] = new
    # Whatever is left in the other folder (an icon the new build replaced) goes too.
    other = shelf / (app["package"] if app["public"] else f"{config.PUBLIC}/{app['package']}")
    if other.is_dir():
        stale += [f for f in other.iterdir() if f.is_file() and f not in stale]
    return stale


def _drop(shelf: Path, stale: list[Path]) -> None:
    for f in stale:
        with contextlib.suppress(FileNotFoundError):
            f.unlink()
        with contextlib.suppress(OSError):
            f.parent.rmdir()  # only when empty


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
    if why := config.retired(info.package):
        raise StoreError(why)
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
    private_inputs: list[str] | None = None,
    shelf: Path | None = None,
) -> dict[str, Any]:
    """Put one APK on the shelf and return its version entry.

    `private_inputs` names what the build baked in that the repo does not hold (dart-define keys, gitignored
    files); None means unknown, which keeps the app private like a non-empty list.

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
        # A build with a private input goes in the private folder from its first byte.
        app["repo"] = repo or app.get("repo")
        app["public"] = private_inputs == [] and is_public(app)
        rel = folder(app)
        dest = shelf / rel
        dest.mkdir(parents=True, exist_ok=True)
        name = f"{info.package}-{info.version_name}+{info.version_code}.apk"
        tmp = dest / f".tmp-{name}"
        shutil.copyfile(apk_path, tmp)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest / name)
        icon = apkmod.read_member(apk_path, info.icon) if info.icon else None
        if icon:
            image = f"icon{Path(str(info.icon)).suffix}"
            _write_atomic(dest / image, icon)
            app["icon"] = f"{rel}/{image}"
        entry = {
            "version_name": info.version_name,
            "version_code": info.version_code,
            "file": f"{rel}/{name}",
            "size": apk_path.stat().st_size,
            "sha256": digest,
            "signer_sha256": signer,
            "min_sdk": info.min_sdk,
            "restarts": info.restarts,
            "added": now(),
            "commit": commit,
            "notes": notes.strip(),
            "private_inputs": None if private_inputs is None else sorted(private_inputs),
        }
        ledger = releases.load(shelf)
        entry |= releases.record(
            ledger, info.package, code=info.version_code, commit=commit, at=entry["added"], was=info.version_name
        )
        app["name"] = info.label
        app["versions"].insert(0, entry)
        app["versions"].sort(key=lambda v: v["version_code"], reverse=True)
        _prune(shelf, app)
        stale = patches.renew(shelf, app)
        stale += place(shelf, app)
        releases.save(shelf, ledger)
        save(shelf, data)
        _drop(shelf, stale)
        return entry


def sync(shelf: Path | None = None) -> list[str]:
    """Re-check every app's repo on GitHub and move each to the folder it belongs in; return what moved."""
    shelf = shelf or config.shelf()
    config.repo_public.cache_clear()
    moved: list[str] = []
    with locked(shelf):
        data = load(shelf)
        stale: list[Path] = []
        for app in data["apps"]:
            before = bool(app.get("public"))
            stale += place(shelf, app)
            if bool(app["public"]) != before:
                moved.append(f"{app['package']}: {'public' if app['public'] else 'private'}")
        save(shelf, data)
        _drop(shelf, stale)
    return moved


def _prune(shelf: Path, app: dict[str, Any]) -> None:
    for old in app["versions"][config.KEEP :]:
        for gone in (old, *old.get("patches", [])):
            with contextlib.suppress(FileNotFoundError):
                (shelf / gone["file"]).unlink()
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
        shutil.rmtree(shelf / config.PUBLIC / package, ignore_errors=True)
        save(shelf, data)
        return True
