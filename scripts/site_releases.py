#!/usr/bin/env python3
"""Writes the browser store's list: the APKs on the releases of kuhy's PUBLIC GitHub repos, with their icons.

Run by `scripts/build_site_app.sh` with the build folder. It asks GitHub only for repos `--visibility public`
lists, so nothing private can get into the public page.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

OWNER = "kuhyx"
KEEP = 5
ICON = "res/mipmap-xxxhdpi/ic_launcher.png"
# The store itself keeps its package, so the page lists it first as the phone does.
PACKAGES = {"app-store": "com.kuhy.app_store"}
# A release note line with any of these stays off the public page.
KEEP_OUT = re.compile(r"private|duckdns|\.ts\.net|\b\d{1,3}(?:\.\d{1,3}){3}\b|/home/|\S@\S+\.\w", re.IGNORECASE)


def gh(*args: str) -> bytes:
    """Output of one `gh` call."""
    return subprocess.run(["gh", *args], check=True, capture_output=True).stdout


def public_repos() -> list[str]:
    out = gh("repo", "list", OWNER, "--visibility", "public", "--limit", "500", "--json", "name")
    return sorted(r["name"] for r in json.loads(out))


def title(repo: str) -> str:
    """`todoImplementer` -> `Todo Implementer`, `cs2-coach` -> `CS2 Coach`."""
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", repo).replace("-", " ").replace("_", " ").split()
    return " ".join("CS2" if w.lower() == "cs2" else w[:1].upper() + w[1:] for w in words)


def version(release: dict, asset: dict) -> dict:
    """One release APK in the shelf's index.json shape."""
    tag = release["tag_name"]
    build = re.search(r"build\.(\d+)", asset["name"] + " " + tag)
    numbers = re.findall(r"\d+", tag)
    name = re.sub(r"[-+]build\.\d+", "", re.sub(r"^(app-)?v", "", tag))
    notes = [line.strip() for line in (release.get("body") or "").splitlines() if line.strip()]
    return {
        "version_name": name,
        "version_code": int(build[1]) if build else int(numbers[-1]) if numbers else 1,
        "file": asset["browser_download_url"],
        "size": asset["size"],
        "added": release["published_at"],
        "notes": "\n".join(line for line in notes[:4] if not KEEP_OUT.search(line) and line[0] != "#")[:600],
    }


def app(repo: str, releases: list[dict]) -> dict | None:
    """The repo's entry, or None when no release of it carries an APK."""
    versions = []
    for release in releases:
        apk = next((a for a in release["assets"] if a["name"].endswith(".apk")), None)
        if apk and not release["draft"]:
            versions.append(version(release, apk))
    if not versions:
        return None
    versions.sort(key=lambda v: v["added"], reverse=True)
    return {
        "package": PACKAGES.get(repo, repo),
        "name": title(repo),
        "repo": f"github.com/{OWNER}/{repo}",
        "versions": versions[:KEEP],
    }


def icon_path(tree: list[dict]) -> str | None:
    """The launcher icon nearest the repo's root."""
    paths = [e["path"] for e in tree if e["path"].endswith(ICON)]
    return min(paths, key=lambda p: (p.count("/"), p), default=None)


def main(dist: Path) -> None:
    apps = []
    (dist / "icons").mkdir(parents=True, exist_ok=True)
    for repo in public_repos():
        entry = app(repo, json.loads(gh("api", f"repos/{OWNER}/{repo}/releases?per_page=30")))
        if entry is None:
            continue
        path = icon_path(json.loads(gh("api", f"repos/{OWNER}/{repo}/git/trees/HEAD?recursive=1"))["tree"])
        if path:
            raw = gh("api", "-H", "Accept: application/vnd.github.raw", f"repos/{OWNER}/{repo}/contents/{path}")
            (dist / "icons" / f"{repo}.png").write_bytes(raw)
            entry["icon"] = f"icons/{repo}.png"
        apps.append(entry)
    if not apps:
        sys.exit("site_releases: no public release with an APK; is gh logged in?")
    (dist / "releases.json").write_text(json.dumps({"apps": apps}, indent=1) + "\n")
    print(f"releases.json: {len(apps)} apps: {', '.join(a['name'] for a in apps)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
