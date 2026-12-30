"""`store.sh` commands: release (build + add), release-all, publish, next, add, install, sync, list, remove, where."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import apk, build, catalog, config, fleet, github, phone, push

STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "app-store"
# What a detached build needs from the caller's shell (the build-lock shims are on its PATH).
PASS_ENV = ("PATH", "ANDROID_HOME", "ANDROID_SDK_ROOT", "JAVA_HOME", "PUB_CACHE", "FLUTTER_ROOT")
# How long one tool call may queue for the build lock. A detached build is not a tool call: with the caller's 40 s
# it gave up its place and read "still queued" as a failed `flutter pub get` (2026-12-24).
CALL_ONLY_ENV = ("TODOIMPL_BUILD_CAP",)


def _say(msg: str) -> None:
    print(msg, flush=True)


def cmd_release(args: argparse.Namespace) -> int:
    path = Path(args.path).resolve()
    if args.detach:
        return _detach(path, args)
    done = []
    # A repo with several games puts every one on the shelf, unless one is named.
    for package in [args.package] if args.package else build.application_ids(build.find_app_dir(path)):
        entry = build.release(path, package=package, abi=args.abi, log=_say)
        _say(f"on the shelf: {entry['file']} ({entry['size'] // 1024} KiB)")
        done.append((package, entry))
    push.announce(_say)
    publish_later(done)
    if not any(k in os.environ for k in github.TEST_ENV):
        for package, entry in done:
            phone.follow(package, entry["version_code"], _say)
    return 0


def _newest() -> dict[str, dict]:
    return {a["package"]: a["versions"][0] for a in catalog.load(config.shelf())["apps"] if a["versions"]}


def publish_later(done: list[tuple[str, dict]]) -> None:
    """Publish these builds' public ones on GitHub from a unit of its own: phone_deploy waits for this one to end."""
    apps = [f"{package}:{v['version_code']}" for package, v in done if v["file"].startswith(f"{config.PUBLIC}/")]
    if not apps or any(k in os.environ for k in github.TEST_ENV):
        return
    try:
        _say(f"GitHub releases, in the background: {' '.join(apps)}")
        if _detach(Path.home(), argparse.Namespace(), ["publish", *apps], f"github-{apps[0].split(':')[0]}") == 0:
            return
        why = "systemd-run failed"
    except OSError as exc:
        why = str(exc)
    _say(f"WARNING: no GitHub release: {why}. Again: store.sh publish {' '.join(apps)}")


def cmd_publish(args: argparse.Namespace) -> int:
    return 0 if all([github.publish(what, _say) for what in args.apps]) else 1


def cmd_release_all(args: argparse.Namespace) -> int:
    if args.detach:
        return _detach(Path.cwd(), args, ["release-all", "--abi", args.abi, *args.only], "all")
    before = _newest()
    failed = fleet.release_all(args.only, abi=args.abi, log=_say)
    push.announce(_say)
    publish_later([(p, v) for p, v in _newest().items() if v["version_code"] != before.get(p, {}).get("version_code")])
    return 1 if failed else 0


def _detach(path: Path, args: argparse.Namespace, argv: list[str] | None = None, slug: str = "") -> int:
    """Run the release as a transient user unit (a build outlasts a 60 s tool call) and print how to follow it."""
    STATE.mkdir(parents=True, exist_ok=True)
    slug = slug or re.sub(r"[^a-zA-Z0-9]+", "-", path.name).strip("-") or "app"
    # The process id: two apps in folders of one name may start in the same second.
    unit = f"app-store-{slug}-{time.strftime('%Y%m%d%H%M%S')}-{os.getpid()}"
    log = STATE / f"{unit}.log"
    # Behind the desktop, level with the other builds: in the default app.slice a release build ran level with
    # kuhy's own windows (2026-12-23), and in capped.slice (weight 1) any other work stopped it: a build of 30 s
    # held its build slot for 85 s (2026-12-27).
    cmd = [
        "systemd-run", "--user", "--collect", f"--unit={unit}", f"--working-directory={path}",
        "--slice=todoimpl.slice",
        f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
        *(f"--setenv={k}={os.environ[k]}" for k in PASS_ENV if k in os.environ),
        *(
            f"--setenv={k}={v}"
            for k, v in os.environ.items()
            if k.startswith(("APP_STORE_", "TODOIMPL_")) and k not in CALL_ONLY_ENV
        ),
        sys.executable, "-m", "shelf", *(argv or ["release", "--abi", args.abi, "--package", args.package, str(path)]),
    ]  # fmt: skip
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
    cmd.insert(cmd.index(sys.executable), f"--setenv=PYTHONPATH={env['PYTHONPATH']}")
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        _say(done.stderr.strip())
        return done.returncode
    _say(f"started {unit}\nlog: {log}\nfollow: systemctl --user is-active {unit}; tail -n 20 {log}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    private = [] if args.nothing_private else None
    entry = catalog.add(Path(args.apk), repo=args.repo, commit=args.commit, notes=args.notes or "", private_inputs=private)
    _say(f"on the shelf: {entry['file']}")
    push.announce(_say)
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    return 0 if phone.install(args.package, _say) else 1


def cmd_next(args: argparse.Namespace) -> int:
    shelf = config.shelf()
    p = build.plan_for(Path(args.repo).resolve(), args.package, shelf)
    facts = {"version_code": p.build_number, "version_name": p.version, "release_name": p.release_name}
    _say(json.dumps({**facts, "repo": p.repo, "commit": p.commit, "notes": build.notes(p, shelf)}, ensure_ascii=False))
    return 0


def cmd_sync(_: argparse.Namespace) -> int:
    moved = catalog.sync()
    _say("\n".join(f"moved {m}" for m in moved) or "every app is in its folder already")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    data = catalog.load(config.shelf())
    if args.json:
        _say(json.dumps(data, indent=2))
        return 0
    for app in data["apps"]:
        v = app["versions"][0] if app["versions"] else None
        newest = f"{v['version_name']} {v.get('release_name', '')} ({v['version_code']}) {v['added']} {v.get('commit') or ''}" if v else "-"
        _say(f"{app['name']:<24} {app['package']:<36} {'public ' if app.get('public') else 'private'} {newest}")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    if not catalog.remove(args.package):
        _say(f"{args.package} is not on the shelf")
        return 1
    _say(f"removed {args.package}")
    return 0


def cmd_where(_: argparse.Namespace) -> int:
    _say(str(config.shelf()))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="store.sh", description="kuhy's app store shelf")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("release", help="build a Flutter app's or Godot game's release APK and put it on the shelf")
    r.add_argument("path", help="the repo, or its app or game folder")
    r.add_argument("--package", default="", help="one game of a repo that holds several (default: each in turn)")
    r.add_argument("--abi", default="android-arm64", help="flutter --target-platform (default: the Pixel's)")
    r.add_argument("--detach", action="store_true", help="run as a systemd user unit and return at once")
    r.set_defaults(func=cmd_release)
    ra = sub.add_parser("release-all", help="release every one of kuhy's apps under ~/src from its pushed branch")
    ra.add_argument("only", nargs="*", help="packages or repo folder names (default: every app found)")
    ra.add_argument("--abi", default="android-arm64")
    ra.add_argument("--detach", action="store_true", help="run as a systemd user unit and return at once")
    ra.set_defaults(func=cmd_release_all)
    pb = sub.add_parser("publish", help="put a build of the public shelf on its repo's GitHub releases")
    pb.add_argument("apps", nargs="+", help="package (its newest build) or package:versionCode")
    pb.set_defaults(func=cmd_publish)
    sub.add_parser("sync", help="re-check each app's repo on GitHub; move it to the public or private folder").set_defaults(
        func=cmd_sync
    )
    a = sub.add_parser("add", help="put a built, release-signed APK on the shelf")
    a.add_argument("apk")
    a.add_argument("--repo", help="owner/name it was built from")
    a.add_argument("--commit")
    a.add_argument("--notes", help="what changed")
    a.add_argument(
        "--nothing-private", action="store_true",
        help="the APK bakes in nothing its repo lacks (no define, no gitignored file): a public repo's app goes public",
    )  # fmt: skip
    a.set_defaults(func=cmd_add)
    i = sub.add_parser("install", help="get an app's newest build onto kuhy's phone, also one the phone lacks, and check it")
    i.add_argument("package")
    i.set_defaults(func=cmd_install)
    nx = sub.add_parser("next", help="print the version of an app's next release as JSON, for an APK built elsewhere")
    nx.add_argument("package")
    nx.add_argument("--repo", default=".", help="the repo it is built from")
    nx.set_defaults(func=cmd_next)
    ls = sub.add_parser("list", help="what the shelf holds")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_list)
    rm = sub.add_parser("remove", help="take an app and its files off the shelf")
    rm.add_argument("package")
    rm.set_defaults(func=cmd_remove)
    sub.add_parser("where", help="print the shelf folder").set_defaults(func=cmd_where)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except (apk.ApkError, catalog.StoreError, build.BuildError) as exc:
        print(f"store: {exc}", file=sys.stderr)
        return 2
