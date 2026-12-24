#!/usr/bin/env python3
"""Titles the APK releases on kuhy's GitHub repos as the phone's store shows them: `1.2.4 Alkeste (199)`.

A release is made with its tag as title, and most repos' tags keep one version for months (`v1.0.0-build.587`). CI could
not read the shelf's private ledger, so this PC sets the titles: `systemd/app-store-github-titles.timer` runs it. Tags,
notes and APKs stay as they are. A release the ledger lacks takes the app's next number. Newest first, at most `--limit`
edits a run: GitHub allows about 500 an hour for everything kuhy's sessions do together.
"""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import site_releases as site
from shelf import catalog, config

BUILD = re.compile(r"(build\.|\+)\d+")
PAUSE = 1.0  # seconds between edits, as GitHub asks


def repos(shelf: Path) -> list[str]:
    """The shelf's repos that are kuhy's own; a game of somebody else's repo keeps its titles."""
    owned = {a.get("repo") or "" for a in catalog.load(shelf)["apps"]}
    return sorted(r.removeprefix(f"{site.OWNER}/") for r in owned if r.startswith(f"{site.OWNER}/"))


def wanted(repo: str, releases: list[dict], shelf: Path) -> list[tuple[str, dict, str]]:
    """Return (published, release, title) for each APK release that is titled otherwise."""
    found = []
    for release in releases:
        apk = next((a for a in release["assets"] if a["name"].endswith(".apk")), None)
        if apk and not release["draft"]:
            found.append((release, site.version(release, apk)))
    found.sort(key=lambda pair: pair[1]["added"])
    site.number(repo, found, shelf)
    out = []
    for release, entry in found:
        if "release_name" not in entry:  # several apps in one repo: the tag does not say which
            continue
        title = f"{entry['version_name']} {entry['release_name']}"
        if BUILD.search(f"{release['tag_name']} {entry['file']}"):  # an early tag names no build
            title += f" ({entry['version_code']})"
        if release["name"] != title:
            out.append((entry["added"], release, title))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=50, help="edits in this run")
    parser.add_argument("--repo", help="only this repo")
    parser.add_argument("--dry-run", action="store_true", help="no edits on GitHub; new releases still get numbers")
    args = parser.parse_args()
    shelf = config.shelf()
    todo, failed = [], 0
    for repo in [args.repo] if args.repo else repos(shelf):
        try:
            path = f"repos/{site.OWNER}/{repo}/releases?per_page=100"
            pages = json.loads(site.gh("api", "--paginate", "--slurp", path))
        except subprocess.CalledProcessError as error:
            print(f"{repo}: {error.stderr.decode().strip()[:200]}", file=sys.stderr)
            failed += 1
            continue
        todo += [(at, repo, r, title) for at, r, title in wanted(repo, [r for page in pages for r in page], shelf)]
    todo.sort(key=lambda item: item[0], reverse=True)
    for _, repo, release, title in todo[: args.limit]:
        print(f"{repo} {release['tag_name']}: {release['name']} -> {title}")
        if not args.dry_run:
            site.gh("api", "-X", "PATCH", f"repos/{site.OWNER}/{repo}/releases/{release['id']}", "-f", f"name={title}")
            time.sleep(PAUSE)
    print(f"github_titles: {min(len(todo), args.limit)} titled, {max(len(todo) - args.limit, 0)} left")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
