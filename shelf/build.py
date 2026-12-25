"""Build a Flutter app's or Godot game's signed release APK with a store-safe versionCode, then shelve it."""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from . import catalog, config, godot, gradle_plugin, looks, releases, turns
from .errors import BuildError

# Gitignored files a worktree lacks but the build needs (Firebase identifiers, the release key): copied from
# kuhy's checkout for the build and removed after. Small files under these roots only.
CARRY_ROOTS = ("lib/", "assets/", "android/key.properties", "android/app/google-services.json")
CARRY_MAX = 256 * 1024
# Gitignored build inputs that end up inside the APK: a build holding any keeps its app off the public shelf
# (kuhy keeps such files out of his public repos on purpose: Firebase ids, logins).
PRIVATE_ROOTS = ("lib", "assets", "android/app/google-services.json")
LINT_FIRST = "# app-store: lint-first"  # this line in an app's android/gradle.properties: see `lint_first`


@dataclass(frozen=True)
class Plan:
    app_dir: Path
    repo_root: Path
    package: str
    version: str
    build_number: int
    repo: str
    commit: str
    flavor: str = ""
    release_name: str = ""


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise BuildError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def is_app(path: Path) -> bool:
    """Return whether `path` is something the shelf can build: a Flutter app with android/ or a Godot game."""
    return ((path / "pubspec.yaml").is_file() and (path / "android/app").is_dir()) or godot.is_game(path)


def find_app_dir(path: Path) -> Path:
    """Return the Flutter app with an android/ folder, or the Godot game, at `path`, `path/app` or one level below."""
    path = path.resolve()
    for cand in (path, path / "app", *sorted(path.glob("*/")), *sorted(path.glob("*/app/"))):
        if is_app(cand):
            return cand
    kinds = "no Flutter app with android/ and no Godot game with an Android preset"
    raise BuildError(f"{kinds} at {path}, {path}/app or one level below")


def application_ids(app_dir: Path) -> list[str]:
    """Return the packages `app_dir` builds: one, but for a Godot repo with several games."""
    return godot.packages(app_dir) if godot.is_game(app_dir) else [_gradle_id(app_dir)]


def _gradle_id(app_dir: Path) -> str:
    for name in ("build.gradle.kts", "build.gradle"):
        gradle = app_dir / "android/app" / name
        if gradle.is_file():
            match = re.search(r'applicationId\s*=?\s*["\']([\w.]+)["\']', gradle.read_text(encoding="utf-8"))
            if match:
                return match.group(1)
    raise BuildError(f"no applicationId in {app_dir}/android/app/build.gradle(.kts)")


def repo_name(root: Path) -> str:
    try:
        url = git(root, "remote", "get-url", "origin")
    except BuildError:
        return root.name
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return match.group(1) if match else root.name


def build_number(root: Path, shelf_top: int) -> int:
    """Return the versionCode: CI's count (commits + `.versioncode-offset`), raised above the shelf's newest.

    It may sit at most HEADROOM above CI's count: further, and the phone could never take a CI build again
    (the rule phone_deploy_version.sh enforces for local builds).
    """
    commits = int(git(root, "rev-list", "--count", "HEAD"))
    try:
        offset = int((root / ".versioncode-offset").read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        offset = 0
    base = commits + offset
    number = max(base, shelf_top + 1)
    if number > base + config.HEADROOM:
        raise BuildError(
            f"versionCode {number} would sit {number - base} above CI's count {base} (max {config.HEADROOM}): "
            "commit and push so the count catches up, or raise .versioncode-offset in the repo and its CI together"
        )
    return number


def flavor(root: Path) -> str:
    """Return the shipping product flavor from `.phone-deploy-flavor` at the repo root (phone_deploy's rule), or ''."""
    try:
        return (root / ".phone-deploy-flavor").read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError):
        return ""


def plan(path: Path, shelf: Path, package: str = "") -> Plan:
    """Plan the next release of `package`, which a repo with one app need not name."""
    app_dir = find_app_dir(path)
    ids = application_ids(app_dir)
    if package not in ids and (package or len(ids) > 1):
        raise BuildError(f"{app_dir} builds {', '.join(ids)}: name one of them, not {package or 'none'}")
    return plan_for(app_dir, package or ids[0], shelf)


def plan_for(app_dir: Path, package: str, shelf: Path) -> Plan:
    """The app's next release, also for one the shelf cannot build itself (utils `site_app/android.py` packs those)."""
    root = Path(git(app_dir, "rev-parse", "--show-toplevel"))
    commit = git(root, "rev-parse", "--short", "HEAD")
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        commit += "-dirty"
    number = build_number(root, max(catalog.latest_code(shelf, package), config.phone_code(package)))
    _, version, name = releases.upcoming(shelf, package)  # never the repo's own version: it stood still for months
    return Plan(app_dir, root, package, version, number, repo_name(root), commit, flavor(root), name)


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


def notes(p: Plan, shelf: Path) -> str:
    """Return the commit subjects since the shelf's newest build of the app (10 at most)."""
    app = catalog.find(catalog.load(shelf), p.package)
    prev = (app["versions"][0].get("commit") or "").removesuffix("-dirty") if app and app["versions"] else ""
    span = ["-n", "5", "HEAD"]
    if prev:
        try:
            git(p.repo_root, "merge-base", "--is-ancestor", prev, "HEAD")
            span = ["-n", "10", f"{prev}..HEAD"]
        except BuildError:
            pass
    try:
        subjects = git(p.repo_root, "log", "--no-merges", "--format=%s", *span).splitlines()
    except BuildError:
        return ""
    return "\n".join(s if len(s) <= 160 else s[:157] + "..." for s in subjects)


@contextlib.contextmanager
def build_turn(log) -> Iterator[None]:
    """Hold the one store-build slot: for a game, or an app without a private `gradle_plugin` (see there)."""
    path = config.state() / "build.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("another store build is running: waiting for it")
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def _version_lines(p: Plan) -> None:
    """Put the release's version into android/local.properties, as flutter itself does when it builds."""
    file = p.app_dir / "android/local.properties"
    new = {"buildMode": "release", "versionName": p.version, "versionCode": str(p.build_number)}
    old = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    kept = [ln for ln in old if ln.split("=")[0].strip() not in {f"flutter.{k}" for k in new}]
    file.write_text("\n".join([*kept, *(f"flutter.{k}={v}" for k, v in new.items())]) + "\n", encoding="utf-8")


def lint_first(p: Plan, abi: str, log) -> list[str]:
    """Return the Gradle call that lints the release ahead of it, [] for an app that does not ask for one.

    Lint and R8 compete for the CPU inside a release, and one call should not hold the PC's build queue for over 60 s.
    The release still has lint in it: it takes this call's result from Gradle's build cache, or runs lint itself.
    """
    android = p.app_dir / "android"
    try:
        asked = LINT_FIRST in (android / "gradle.properties").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    if not asked:
        return []
    if not gradle_plugin.add_wrapper(p.app_dir):
        log(f"no Gradle wrapper for {android}: the release runs lint itself")
        return []
    _version_lines(p)
    flavored = p.flavor[:1].upper() + p.flavor[1:]
    return [
        str(android / "gradlew"), "--project-dir", str(android), "--quiet", "--console=plain", f"-Ptarget-platform={abi}",
        "-Pbase-application-name=android.app.Application", f":app:lintVital{flavored}Release",
    ]  # fmt: skip


def flutter(p: Plan, abi: str, log) -> Path:
    """Run `flutter build apk --release` for one ABI; return the APK."""
    args = [
        "flutter", "build", "apk", "--release", f"--target-platform={abi}",
        f"--build-name={p.version}", f"--build-number={p.build_number}",
        f"--dart-define=APP_BUILD={p.build_number}", f"--dart-define=APP_VERSION={p.version}",
        *(f"--dart-define={d}" for d in config.defines(p.package)),
        *([f"--flavor={p.flavor}"] if p.flavor else []),
    ]  # fmt: skip

    def run(cmd: list[str], prefix: list[str]) -> None:
        # A define's value may be a password: the log names the key only.
        log("$ " + " ".join("=".join(a.split("=", 2)[:2]) + "=..." if a.startswith("--dart-define=") else a for a in cmd))
        if subprocess.run([*prefix, *cmd], cwd=p.app_dir, check=False).returncode != 0:
            raise BuildError(f"{' '.join(cmd[:3])} failed in {p.app_dir}")

    run(["flutter", "pub", "get"], [])
    own = gradle_plugin.private(p.app_dir, config.state() / "gradle-plugin")
    with own as prefix, contextlib.nullcontext() if prefix is not None else build_turn(log):
        if lint := lint_first(p, abi, log):
            try:
                run(lint, prefix or [])
            except BuildError as err:
                log(f"{err}: the release runs lint itself")
        run(args, prefix or [])
    apk = p.app_dir / f"build/app/outputs/flutter-apk/app-{p.flavor + '-' if p.flavor else ''}release.apk"
    if not apk.is_file():
        raise BuildError(f"the build left no {apk}")
    return apk


def release(
    path: Path, *, package: str = "", abi: str = "android-arm64", shelf: Path | None = None, log=print
) -> dict:
    """Build the app at `path` and put it on the shelf; return the shelf entry.

    One release per app at a time, whichever session asks (`turns`).
    """
    shelf = shelf or config.shelf()
    app_dir = find_app_dir(path)
    package = plan(path, shelf, package).package
    with turns.app_turn(package, app_dir, log) as waited:
        root = Path(git(app_dir, "rev-parse", "--show-toplevel"))
        turns.refuse_older(git, root, package, shelf)
        looks.refuse(root, log)
        p = plan(path, shelf, package)  # only now: the other session's build took the version planned before it
        entry = turns.newest(package, shelf)
        if waited and entry and entry.get("commit") == p.commit and not p.commit.endswith("-dirty"):
            log(f"{package}: the other session has just put {p.commit} on the shelf, nothing left to build")
            return entry
        return _build(p, abi, shelf, log)


def _build(p: Plan, abi: str, shelf: Path, log) -> dict:
    flavored = f" flavor {p.flavor}" if p.flavor else ""
    log(f"{p.package} {p.version}+{p.build_number} from {p.repo} {p.commit} ({p.release_name}){flavored}")
    copied = carry(p)
    out = Path(tempfile.mkdtemp(prefix="app-store-game-"))
    try:
        private = private_inputs(p)
        log("private inputs (keeps it off the public shelf): " + (", ".join(private) or "none"))
        if godot.is_game(p.app_dir):
            with build_turn(log):
                apk = godot.export(p.app_dir, p.repo_root, p.package, p.version, p.build_number, out, log)
        else:
            apk = flutter(p, abi, log)
        return catalog.add(apk, repo=p.repo, commit=p.commit, notes=notes(p, shelf), private_inputs=private, shelf=shelf)
    finally:
        for f in copied:
            f.unlink(missing_ok=True)
        shutil.rmtree(out, ignore_errors=True)
