"""`release-all`: put the newest pushed build of every one of kuhy's Android apps on the shelf.

Each app is built from a throwaway worktree of its repo's default branch (origin's after a fetch; the local main
when the repo has no GitHub remote), never from kuhy's checkout: his uncommitted work stays out of the store and
his checkout stays untouched. An app whose newest shelf build already has that commit is skipped.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import apk, build, catalog, config

SKIP_DIRS = {".git", "node_modules", "build", ".dart_tool", "ephemeral", ".venv", "Pods", ".gradle", "worktrees"}
DEPTH = 5  # ~/src/<repo>/a/b/<app>: screen-locker/stronglift_replacement/workout_app is the deepest today

# Apps that are now a part of another one (kuhy 2026-12-24: "merge personal finance and ksiegowosc app into one"): the
# repo still builds the old one, but release-all must not put it beside the app that holds it.
MERGED = {"com.kuhy.ksiegowosc_app": "com.kuhy.personal_finance"}
# Apps that must not come to his phone: apk.py refuses their build, so making it is a waste.
KEPT_OFF = {"com.kuhy.activity_tracker"}  # reads every screen (kuhy 2026-12-29)


@dataclass(frozen=True)
class Target:
    app_dir: Path  # in kuhy's checkout
    root: Path  # the checkout
    package: str


def src_root() -> Path:
    return Path(os.environ.get("APP_STORE_SRC", config.HOME / "src")).expanduser()


def discover(src: Path | None = None) -> list[Target]:
    """Every Flutter app and Godot game under `src` that builds for Android as one of kuhy's packages (one per package)."""
    src = src or src_root()
    found: dict[str, Target] = {}
    for dirpath, dirnames, _ in os.walk(src):
        here = Path(dirpath)
        depth = len(here.relative_to(src).parts)
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")) if depth < DEPTH else []
        if here.name == "example" or not build.is_app(here):
            continue  # a package's example/ app is a demo, not one of kuhy's apps
        known = {*found, *MERGED, *KEPT_OFF, *config.RETIRED}
        ids = [i for i in build.application_ids(here) if i.startswith(config.PREFIXES) and i not in known]
        if not ids:
            continue
        try:
            root = Path(build.git(here, "rev-parse", "--show-toplevel"))
        except build.BuildError:
            continue
        found.update((package, Target(here, root, package)) for package in ids)
    return sorted(found.values(), key=lambda t: t.package)


def default_ref(root: Path) -> str:
    """origin's default branch after a fetch, else the local main/master."""
    try:
        build.git(root, "fetch", "-q", "origin")
        head = build.git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
        return head
    except build.BuildError:
        pass
    for ref in ("origin/main", "origin/master", "main", "master"):
        try:
            build.git(root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
            return ref
        except build.BuildError:
            continue
    return "HEAD"


def worktree_base() -> Path:
    return Path(os.environ.get("APP_STORE_WORKTREES", config.HOME / ".cache/app-store/worktrees"))


def release_one(t: Target, shelf: Path, abi: str, log) -> str:
    """Build `t` from its default branch into the shelf; return what happened in one line."""
    ref = default_ref(t.root)
    sha = build.git(t.root, "rev-parse", "--short", f"{ref}^{{commit}}")
    app = catalog.find(catalog.load(shelf), t.package)
    if app and app["versions"] and (app["versions"][0].get("commit") or "") == sha:
        return f"{t.package}: on the shelf already ({sha})"
    wt = worktree_base() / t.package
    if wt.exists():
        subprocess.run(["git", "-C", str(t.root), "worktree", "remove", "--force", str(wt)], capture_output=True, check=False)
        shutil.rmtree(wt, ignore_errors=True)
    wt.parent.mkdir(parents=True, exist_ok=True)
    build.git(t.root, "worktree", "add", "-q", "--detach", str(wt), sha)
    try:
        entry = build.release(wt / t.app_dir.relative_to(t.root), package=t.package, abi=abi, shelf=shelf, log=log)
    finally:
        subprocess.run(["git", "-C", str(t.root), "worktree", "remove", "--force", str(wt)], capture_output=True, check=False)
        shutil.rmtree(wt, ignore_errors=True)
    where = "public" if entry["file"].startswith(config.PUBLIC + "/") else "private"
    return f"{t.package}: added {entry['version_name']}+{entry['version_code']} ({sha}, {where})"


def release_all(only: list[str], shelf: Path | None = None, abi: str = "android-arm64", log=print) -> int:
    """Release every discovered app (or those whose package or folder name is in `only`); return the failures."""
    shelf = shelf or config.shelf()
    targets = [t for t in discover() if not only or t.package in only or t.root.name in only]
    log(f"{len(targets)} apps: {', '.join(t.package for t in targets)}")
    failed, summary = 0, []
    for t in targets:
        log(f"\n== {t.package} ({t.app_dir})")
        try:
            line = release_one(t, shelf, abi, log)
        except (apk.ApkError, build.BuildError, catalog.StoreError, OSError) as exc:  # one app failing must not stop the rest
            failed += 1
            line = f"{t.package}: FAILED: {exc}"
        log(line)
        summary.append(line)
    log("\n== summary\n" + "\n".join(summary))
    for moved in catalog.sync(shelf):
        log(f"moved {moved}")
    return failed
