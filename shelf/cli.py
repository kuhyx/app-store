"""`store.sh` commands: release (build + add), add, list, remove, where."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import apk, build, catalog, config

STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "app-store"
# What a detached build needs from the caller's shell (the build-lock shims are on its PATH).
PASS_ENV = ("PATH", "ANDROID_HOME", "ANDROID_SDK_ROOT", "JAVA_HOME", "PUB_CACHE", "FLUTTER_ROOT")


def _say(msg: str) -> None:
    print(msg, flush=True)


def cmd_release(args: argparse.Namespace) -> int:
    path = Path(args.path).resolve()
    if args.detach:
        return _detach(path, args)
    entry = build.release(path, abi=args.abi, log=_say)
    _say(f"on the shelf: {entry['file']} ({entry['size'] // 1024} KiB)")
    return 0


def _detach(path: Path, args: argparse.Namespace) -> int:
    """Run the release as a transient user unit (a build outlasts a 60 s tool call) and print how to follow it."""
    STATE.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", path.name).strip("-") or "app"
    unit = f"app-store-{slug}-{time.strftime('%Y%m%d%H%M%S')}"
    log = STATE / f"{unit}.log"
    cmd = [
        "systemd-run", "--user", "--collect", f"--unit={unit}", f"--working-directory={path}",
        f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
        *(f"--setenv={k}={os.environ[k]}" for k in PASS_ENV if k in os.environ),
        *(f"--setenv={k}={v}" for k, v in os.environ.items() if k.startswith(("APP_STORE_", "TODOIMPL_"))),
        sys.executable, "-m", "shelf", "release", "--abi", args.abi, str(path),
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
    entry = catalog.add(Path(args.apk), repo=args.repo, commit=args.commit, notes=args.notes or "")
    _say(f"on the shelf: {entry['file']}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    data = catalog.load(config.shelf())
    if args.json:
        _say(json.dumps(data, indent=2))
        return 0
    for app in data["apps"]:
        v = app["versions"][0] if app["versions"] else None
        newest = f"{v['version_name']}+{v['version_code']} {v['added']} {v.get('commit') or ''}" if v else "-"
        _say(f"{app['name']:<24} {app['package']:<36} {newest}")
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
    r = sub.add_parser("release", help="build a Flutter app's release APK and put it on the shelf")
    r.add_argument("path", help="the repo, or its Flutter app folder")
    r.add_argument("--abi", default="android-arm64", help="flutter --target-platform (default: the Pixel's)")
    r.add_argument("--detach", action="store_true", help="run as a systemd user unit and return at once")
    r.set_defaults(func=cmd_release)
    a = sub.add_parser("add", help="put a built, release-signed APK on the shelf")
    a.add_argument("apk")
    a.add_argument("--repo", help="owner/name it was built from")
    a.add_argument("--commit")
    a.add_argument("--notes", help="what changed")
    a.set_defaults(func=cmd_add)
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
