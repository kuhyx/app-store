"""Publishes a build of the public shelf as a GitHub release of its repo (kuhy, 2026-12-24: no GitHub Actions).

Until then each repo's `release-apk` workflow did this. The tags, asset names and notes are the workflows' own, since
`scripts/site_releases.py` and `scripts/github_titles.py` read them. They never deleted a release, and nor does this.

Whatever is unclear is not published: a private app's APK on GitHub cannot be taken back. The build must lie on the
public shelf with no private input, and GitHub itself must call the repo public right before each upload.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import catalog, config

OWNER = "kuhyx/"
# The repos whose workflow released their APK, and the asset name it gave. Only these also get a plain `v1.2.3` the first
# time a pubspec version is seen: elsewhere that tag may belong to something else (artgate-gen's Python package).
ASSETS = {
    "kuhyx/book-guard": "book-guard",
    "kuhyx/diet-guard": "diet-guard",
    "kuhyx/dufs-cloud": "dufs-client",
    "kuhyx/leetcode-guard": "leetcode-guard-app",
    "kuhyx/screen-locker": "workout-app",
    "kuhyx/todo-app": "todo",
    "kuhyx/tunedeck": "tunedeck",
    "kuhyx/wake-alarm": "wake-alarm",
}
# With any of these the shelf is a test's, or its word on "public" or on the signer is not the real one.
TEST_ENV = ("APP_STORE_SHELF", "APP_STORE_PUBLIC_REPOS", "APP_STORE_SIGNER")
UPLOAD_S = 1800


class Skip(Exception):
    """This build is not published; the message says why."""


class NotFound(Skip):
    """GitHub answered that there is no such thing."""


def gh(*args: str, timeout: int = 60) -> str:
    """Output of one `gh` call; anything but success is a Skip."""
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Skip(f"gh {args[0]}: {type(exc).__name__}") from exc
    if done.returncode != 0:
        said = done.stderr.strip()[:300]
        raise (NotFound if "HTTP 404" in said else Skip)(f"gh {' '.join(args[:2])}: {said}")
    return done.stdout


def public_branch(repo: str) -> str:
    """Return the default branch of a repo that GitHub calls public at this moment; else Skip. Never cached."""
    said = json.loads(gh("api", f"repos/{repo}"))
    if said.get("private") is not False or said.get("visibility") != "public" or said.get("full_name") != repo:
        raise Skip(f"GitHub does not say that {repo} is public")
    return said["default_branch"]


def take(shelf: Path, package: str, code: int | None, folder: Path) -> tuple[dict[str, Any], Path, bool]:
    """Copy the build out of the public shelf (a later release may delete it); return entry, copy, shares its repo."""
    with catalog.locked(shelf):
        apps = catalog.load(shelf)["apps"]
        app = next((a for a in apps if a["package"] == package), None)
        entry = next((v for v in (app or {}).get("versions", []) if code in (None, v["version_code"])), None)
        if app is None or entry is None:
            raise Skip("no such build on the shelf")
        if app.get("public") is not True or not entry["file"].startswith(f"{config.PUBLIC}/{package}/"):
            raise Skip("not on the public shelf")
        if entry.get("private_inputs") != []:
            raise Skip("a private input, or nobody knows whether it has one")
        if entry.get("signer_sha256") != config.KUHY_SIGNER:
            raise Skip("not signed with kuhy's release key")
        copy = folder / "build.apk"
        shutil.copyfile(shelf / entry["file"], copy)
    if catalog.sha256(copy) != entry["sha256"]:
        raise Skip("the file is not the one the shelf lists (sha256)")
    repo = app.get("repo") or ""
    return {**entry, "repo": repo}, copy, sum(a.get("repo") == repo for a in apps) > 1


def built_commit(repo: str, branch: str, commit: str | None) -> str:
    """Return the full id of the built commit, which must be on the default branch: only pushes there were released."""
    if not commit or not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        raise Skip(f"built with uncommitted changes or from an unknown commit ({commit})")
    try:
        said = json.loads(gh("api", f"repos/{repo}/compare/{branch}...{commit}"))
    except NotFound:
        said = {}
    sha = (said.get("merge_base_commit") or {}).get("sha", "")
    if said.get("status") not in ("behind", "identical") or not sha.startswith(commit):
        raise Skip(f"{commit} is not on {branch} of {repo}: push it, then publish")
    return sha


def app_version(repo: str, sha: str, package: str, otherwise: str) -> str:
    """Return pubspec's x.y.z at the commit, as the workflows did; `otherwise` for a game or an app without one."""
    tree = json.loads(gh("api", f"repos/{repo}/git/trees/{sha}?recursive=1"))
    if tree.get("truncated"):
        return otherwise
    files = {e["path"] for e in tree["tree"]}

    def read(path: str) -> str:
        return gh("api", "-H", "Accept: application/vnd.github.raw", f"repos/{repo}/contents/{path}?ref={sha}")

    for path in sorted(files):
        found = re.fullmatch(r"((?:.+/)?)android/app/build\.gradle(?:\.kts)?", path)
        if found and f"{found[1]}pubspec.yaml" in files and re.search(rf'["\']{re.escape(package)}["\']', read(path)):
            version = re.search(r"^version:\s*(\d+\.\d+\.\d+)(?:\+\S*)?\s*$", read(f"{found[1]}pubspec.yaml"), re.MULTILINE)
            return version[1] if version else otherwise
    return otherwise


def _create(repo: str, tag: str, sha: str, apk: Path, notes: str, *flags: str) -> bool:
    """Make one release; False when its tag is there already, which stays as it is."""
    try:
        gh("api", f"repos/{repo}/git/ref/tags/{tag}")
        return False
    except NotFound:
        pass
    public_branch(repo)  # the last question before the upload, each time
    args = ("--repo", repo, "--target", sha, "--title", tag, "--notes", notes, *flags)
    gh("release", "create", tag, str(apk), *args, timeout=UPLOAD_S)
    return True


def _publish(package: str, code: int | None, folder: Path, log: Callable[[str], None]) -> None:
    replaced = [k for k in TEST_ENV if k in os.environ]
    if replaced:
        raise Skip(f"{', '.join(replaced)} is set: a test, not kuhy's shelf")
    entry, copy, shared = take(config.shelf(), package, code, folder)
    repo, code = entry["repo"], entry["version_code"]
    if not repo.startswith(OWNER):
        raise Skip(f"{repo or 'no repo'} is not one of kuhy's repos on GitHub")
    lock = config.state() / "github" / f"{repo.replace('/', '-')}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # two sessions with one build: the second finds the tag
        sha = built_commit(repo, public_branch(repo), entry.get("commit"))
        slug = package.rsplit(".", 1)[-1].replace("_", "-")
        prefix = f"{slug}-v" if shared else "v"
        version = app_version(repo, sha, package, entry["version_name"])
        tag = f"{prefix}{version}-build.{code}"
        for old in json.loads(gh("api", f"repos/{repo}/releases?per_page=100")):
            same = old["target_commitish"] == sha and not old["draft"] and old["tag_name"].startswith(prefix)
            # This build's own tag does not end it: a repeat still owes the plain tag an earlier try failed to make.
            if same and old["tag_name"] != tag and any(a["name"].endswith(".apk") for a in old["assets"]):
                log(f"GitHub has {package} of {sha[:7]} already: {repo} {old['tag_name']}")
                return
        name = slug if shared else ASSETS.get(repo, repo.removeprefix(OWNER))
        apk = copy.rename(folder / f"{name}-{version}-build.{code}.apk")
        made = _create(repo, tag, sha, apk, f"Automated build of {sha} (versionCode {code}).", "--prerelease")
        log(f"on GitHub{'' if made else ' already'}: {repo} {tag}")
        plain = f"v{version}"
        if repo in ASSETS and not shared:
            if _create(repo, plain, sha, apk, f"Release {plain} (versionCode {code})."):
                log(f"on GitHub: {repo} {plain}")


def publish(what: str, log: Callable[[str], None]) -> bool:
    """Publish `package` (its newest build) or `package:versionCode`; never raises, False when it is not on GitHub."""
    package, _, code = what.partition(":")
    try:
        with tempfile.TemporaryDirectory(prefix="app-store-github-") as tmp:
            _publish(package, int(code) if code else None, Path(tmp), log)
    except Exception as exc:  # noqa: BLE001 - the phone has the build; GitHub's copy must not fail a release
        why = str(exc) if isinstance(exc, Skip) else f"{type(exc).__name__}: {exc}"
        log(f"WARNING: {what} is not published on GitHub: {why}. Again: store.sh publish {what}")
        return False
    return True
