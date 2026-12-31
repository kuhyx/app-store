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
from dataclasses import dataclass, replace
from pathlib import Path

from . import ahead, catalog, config, dart_first, godot, gradle_plugin, looks, releases, turns
from .errors import BuildError
from .inputs import carry, git, private_inputs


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


@dataclass(frozen=True)
class Made:
    """A built APK and the inputs in it that the repo does not hold (`private_inputs`)."""

    apk: Path
    private: list[str]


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


def plan_for(app_dir: Path, package: str, shelf: Path, after: int | None = None) -> Plan:
    """The app's next release, also for one the shelf cannot build itself (utils `site_app/android.py` packs those).

    `after`: the versionCode another session's release is taking now; the plan is then for the release behind that one.
    """
    if why := config.retired(package):
        raise BuildError(why)  # before a build that the shelf would refuse
    root = Path(git(app_dir, "rev-parse", "--show-toplevel"))
    commit = git(root, "rev-parse", "--short", "HEAD")
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        commit += "-dirty"
    number = build_number(root, max(catalog.latest_code(shelf, package), config.phone_code(package), after or 0))
    _, version, name = releases.upcoming(shelf, package, behind=0 if after is None else 1)  # never the repo's own version: it stood still for months
    return Plan(app_dir, root, package, version, number, repo_name(root), commit, flavor(root), name)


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


def flutter(p: Plan, abi: str, log) -> Path:
    """Run `flutter build apk --release` for one ABI; return the APK."""
    args = [
        "flutter", "build", "apk", "--release", f"--target-platform={abi}",
        f"--build-name={p.version}", f"--build-number={p.build_number}",
        *(f"--dart-define={d}" for d in dart_first.defines(p)),
        *([f"--flavor={p.flavor}"] if p.flavor else []),
    ]  # fmt: skip

    def run(cmd: list[str], prefix: list[str], place: str = "") -> None:
        log("$ " + " ".join(dart_first.shown(a) for a in cmd))
        env = {**os.environ, "TODOIMPL_BUILD_PLACE": place} if place else None
        if subprocess.run([*prefix, *cmd], cwd=p.app_dir, env=env, check=False).returncode != 0:
            raise BuildError(f"{' '.join(cmd[:3])} failed in {p.app_dir}")

    run(["flutter", "pub", "get"], [])
    own = gradle_plugin.private(p.app_dir, config.state() / "gradle-plugin")
    with own as prefix, contextlib.nullcontext() if prefix is not None else build_turn(log), tempfile.TemporaryDirectory() as tmp:
        place = f"{tmp}/place"  # the PC's build queue keeps the release's place here: its calls wait in line once
        for early in ahead.lint_first(p, abi, log):
            try:
                run(early, prefix or [], place)
            except BuildError as err:
                log(f"{err}: the release does that work itself")
        run([*args, *(["--no-pub"] if ahead.needs_no_pub(p.app_dir) else [])], prefix or [], place)
    apk = p.app_dir / f"build/app/outputs/flutter-apk/app-{p.flavor + '-' if p.flavor else ''}release.apk"
    if not apk.is_file():
        raise BuildError(f"the build left no {apk}")
    return apk


def release(
    path: Path, *, package: str = "", abi: str = "android-arm64", shelf: Path | None = None, log=print
) -> dict:
    """Build the app at `path` and put it on the shelf; return the shelf entry.

    One release per app at a time, whichever session asks (`turns`). The next in line builds meanwhile, as the release
    behind the holder's, and only waits to put it on the shelf. When the holder's failed, its numbers are wrong: it builds
    again.
    """
    shelf = shelf or config.shelf()
    app_dir = find_app_dir(path)
    package = plan(path, shelf, package).package
    root = Path(git(app_dir, "rev-parse", "--show-toplevel"))
    early: list[tuple[Plan, Made]] = []
    with contextlib.ExitStack() as kept:

        def meanwhile(holder: dict) -> None:
            p = _behind(holder, app_dir, package, shelf)
            if p is None:
                return
            turns.refuse_older(git, root, package, shelf)
            looks.refuse(root, log)
            log("building meanwhile, as the release behind that one")
            early.append((p, kept.enter_context(_made(p, abi, log))))

        with turns.app_turn(package, app_dir, log, meanwhile) as turn:
            turns.refuse_older(git, root, package, shelf)
            looks.refuse(root, log)
            p = plan(path, shelf, package)  # only now: the other session's build took the version planned before it
            turn.say(commit=p.commit, code=p.build_number)
            entry = turns.newest(package, shelf)
            if turn.waited and entry and entry.get("commit") == p.commit and not p.commit.endswith("-dirty"):
                log(f"{package}: the other session has just put {p.commit} on the shelf, nothing left to build")
                return entry
            if early and early[0][0] == replace(p, commit=p.commit.removesuffix("-dirty")):  # `pub get` may touch the lock file
                return _shelve(early[0][0], early[0][1], shelf)
            if early:
                log(f"built meanwhile as {early[0][0].version}+{early[0][0].build_number}, but the shelf is elsewhere: again")
            return _build(p, abi, shelf, log)


def _behind(holder: dict, app_dir: Path, package: str, shelf: Path) -> Plan | None:
    """Return the plan of the release behind the `holder`'s, None when this one must not build beside it.

    One checkout cannot hold two builds, and games build one at a time anyway. The holder's own commit is no work: this
    release takes that build. A checkout with changes nobody committed may change again before its turn.
    """
    if holder.get("path") == str(app_dir) or godot.is_game(app_dir):
        return None
    newest = max(catalog.latest_code(shelf, package), config.phone_code(package))
    try:
        p = plan_for(app_dir, package, shelf, after=int(holder.get("code", newest + 1)))
    except BuildError:
        return None
    return None if p.commit.endswith("-dirty") or p.commit == holder.get("commit") else p


@contextlib.contextmanager
def _made(p: Plan, abi: str, log) -> Iterator[Made]:
    """Build the APK; it and the inputs copied for it are there until the block ends."""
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
        yield Made(apk, private)
    finally:
        for f in copied:
            f.unlink(missing_ok=True)
        shutil.rmtree(out, ignore_errors=True)


def _shelve(p: Plan, made: Made, shelf: Path) -> dict:
    return catalog.add(
        made.apk, repo=p.repo, commit=p.commit, notes=notes(p, shelf), private_inputs=made.private, shelf=shelf
    )


def _build(p: Plan, abi: str, shelf: Path, log) -> dict:
    with _made(p, abi, log) as made:
        return _shelve(p, made, shelf)
