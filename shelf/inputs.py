"""What a build needs that its checkout or the repo does not hold: gitignored files and the release key."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from . import config, godot
from .errors import BuildError

if TYPE_CHECKING:
    from .build import Plan

# Gitignored files a worktree lacks but the build needs (Firebase identifiers, the release key): copied from
# kuhy's checkout for the build and removed after. Small files under these roots only.
CARRY_ROOTS = ("lib/", "assets/", "android/key.properties", "android/app/google-services.json")
CARRY_MAX = 256 * 1024
# Gitignored build inputs that end up inside the APK: a build holding any keeps its app off the public shelf
# (kuhy keeps such files out of his public repos on purpose: Firebase ids, logins).
PRIVATE_ROOTS = ("lib", "assets", "android/app/google-services.json")


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise BuildError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def main_checkout(root: Path) -> Path | None:
    """Return kuhy's checkout when `root` is a linked worktree of it, else None."""
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    main = common.parent
    return main if main.resolve() != root.resolve() and main.is_dir() else None


def carry(p: Plan) -> list[Path]:
    """Copy the gitignored build inputs the worktree lacks from kuhy's checkout; return what was copied."""
    copied: list[Path] = []
    main = main_checkout(p.repo_root)
    rel = p.app_dir.relative_to(p.repo_root)
    if main is not None and (main / rel).is_dir():
        src_app = main / rel
        listing = git(src_app, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", ".")
        for name in listing.splitlines():
            src, dst = src_app / name, p.app_dir / name
            if src.is_symlink() and godot.is_game(p.app_dir) and not os.path.lexists(dst):
                dst.symlink_to(src.resolve())  # herosi's art: a gitignored link to a folder outside the repo
                copied.append(dst)
                continue
            if name.endswith("/") or not name.startswith(CARRY_ROOTS):
                continue
            if dst.exists() or not src.is_file() or src.stat().st_size > CARRY_MAX:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(dst)
    if godot.is_game(p.app_dir):
        return copied  # godot.sign reads the key itself
    props = p.app_dir / "android/key.properties"
    if not props.exists() and config.key_properties().is_file():
        shutil.copy2(config.key_properties(), props)
        os.chmod(props, 0o600)
        copied.append(props)
    return copied


def private_inputs(p: Plan) -> list[str]:
    """Name what this build bakes in that the repo does not hold: dart-define keys, gitignored and never-added files."""
    found = [f"--dart-define {d.split('=', 1)[0]}" for d in config.defines(p.package)]
    listing = git(p.app_dir, "ls-files", "--others", "--", *PRIVATE_ROOTS)
    return found + [name for name in listing.splitlines() if name]
