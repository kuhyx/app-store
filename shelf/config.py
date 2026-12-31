"""Where the shelf lives and what it accepts. Every value has an env override (tests, another machine)."""

from __future__ import annotations

import functools
import os
import re
import subprocess
from pathlib import Path

HOME = Path.home()

# kuhy's release key: every com.kuhy.* APK carries it (CI and local builds alike), so updates install over
# each other. The same digest phone_deploy.sh checks (~/.claude/scripts/phone_deploy.sh, EXPECTED_SIGNER_SHA256).
KUHY_SIGNER = "9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846"

# Only kuhy's own packages: the store must never become a way to sideload anything else past focus mode.
# io.itch.kuhyx. is his itch.io name (herosi).
PREFIXES = ("com.kuhy.", "dev.kuhy.", "com.kadonoakari", "io.itch.kuhyx.")

# Apps kuhy retired (2026-12-31: "I am not using them anymore neither on mobile or desktop"). The shelf refuses their
# builds, whoever makes them, so no release brings one back. Bring one back: delete its line. The copy of its data and
# its last APK are in ~/data/phone_backups/retired-2026-12-31. An app that lives on inside another one names that one.
RETIRED = {
    "com.kadonoakari.game": "",
    "com.kuhy.artgate_gen": "",
    "com.kuhy.awesome_mcp_explorer": "",
    "com.kuhy.d30_artillery_sim": "",
    "com.kuhy.fifteen_dollar_siege": "",
    "com.kuhy.habit_stack": "",
    "com.kuhy.issue_dashboard": "",
    "com.kuhy.logo_review": "",
    "com.kuhy.js_cards": "Tutor",
    "com.kuhy.lyricanki": "",
    "com.kuhy.macro_cam": "Diet Guard",
    "com.kuhy.mahjong": "",
    "com.kuhy.mangatl": "Kartka",
    "com.kuhy.margin_call": "",
    "com.kuhy.messenger_check": "",
    "com.kuhy.parody_factory_builder": "",
    "com.kuhy.random_jpg": "",
    "com.kuhy.sql_drills": "Tutor",
    "com.kuhy.sufler": "",
    "com.kuhy.system_maintenance": "Pacman",
    "com.kuhy.umbrella": "",
    "dev.kuhy.octoforge": "",
    "dev.kuhy.todo": "todoImplementer",
}

KEEP = 3  # versions kept per app; older APK files are deleted from the shelf
INDEX = "index.json"
INDEX_GZ = "index.json.gz"  # the same list for the phone, a sixth of the size
# Apps any phone may read with no login (kuhy 2026-12-16: "password should be required only for private projects,
# public ones should be always shown"): `<shelf>/public/<package>/` and `<shelf>/public/index.json`, served by a
# read-only dufs of their own (kuhyx/dufs-cloud setup_share_links.sh). Everything else stays behind the login.
PUBLIC = "public"
LOCK = ".store.lock"
# The phone builds a local versionCode at most this far above the CI count (phone_deploy_version.sh).
HEADROOM = 50


def _dufs_root() -> Path | None:
    """Return the dufs serve-path from ~/.config/dufs/dufs.yaml, or None."""
    try:
        text = (HOME / ".config/dufs/dufs.yaml").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"^serve-path:\s*(\S+)", text, re.MULTILINE)
    return Path(match.group(1)) if match else None


def shelf() -> Path:
    """Return the shelf folder: `$APP_STORE_SHELF`, else `<dufs serve-path>/apps`."""
    env = os.environ.get("APP_STORE_SHELF")
    if env:
        return Path(env).expanduser()
    root = _dufs_root() or HOME / "data/cloud"
    return root / "apps"


def retired(package: str) -> str:
    """Return why the shelf refuses `package`, "" when kuhy still uses it."""
    if package not in RETIRED:
        return ""
    into = f", {RETIRED[package]} holds it now" if RETIRED[package] else ""
    return f"{package} is retired (kuhy, 2026-12-31{into}): RETIRED in shelf/config.py"


def signer() -> str:
    """Return the signer digest every APK must carry; `APP_STORE_SIGNER=any` turns the check off (tests only)."""
    return os.environ.get("APP_STORE_SIGNER", KUHY_SIGNER).lower()


def build_tools() -> Path | None:
    """Return the newest Android build-tools folder (aapt2, apksigner), or None."""
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        base = os.environ.get(env)
        if base:
            break
    else:
        base = str(HOME / "sdk/foss-android-sdk")
    tools = Path(base) / "build-tools"
    found = sorted((p for p in tools.glob("*") if (p / "aapt2").exists()), key=lambda p: _version_key(p.name))
    return found[-1] if found else None


def _version_key(name: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", name))


def tool(name: str) -> str:
    """Return the path of `aapt2` or `apksigner`: `$APP_STORE_<NAME>`, else build-tools, else the bare name."""
    env = os.environ.get(f"APP_STORE_{name.upper()}")
    if env:
        return env
    tools = build_tools()
    return str(tools / name) if tools else name


def key_properties() -> Path:
    """Return kuhy's release key.properties, used when a worktree has none."""
    return Path(os.environ.get("APP_STORE_KEY_PROPS", HOME / ".android/release/key.properties"))


def defines(package: str) -> list[str]:
    """Return `KEY=VALUE` dart-defines for `package` from `~/.config/app-store/defines/<package>.env`.

    Machine-local build inputs a worktree cannot carry (the store app's own shelf login). Blank lines and
    `#` comments are skipped. `APP_STORE_EXTRA_DEFINES` adds more for one run (phone_deploy.sh --dart-define).
    """
    extra = [ln.strip() for ln in os.environ.get("APP_STORE_EXTRA_DEFINES", "").splitlines() if "=" in ln]
    base = Path(os.environ.get("APP_STORE_DEFINES", HOME / ".config/app-store/defines"))
    try:
        lines = (base / f"{package}.env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return extra
    return [ln.strip() for ln in lines if "=" in ln and not ln.lstrip().startswith("#")] + extra


def looks() -> Path:
    """utils' check that an app draws nothing of its own; the live checkout, as the repos' commit hooks use."""
    return Path(os.environ.get("APP_STORE_LOOKS", HOME / "src/utils/repo_contract/component_styles.py"))


def state() -> Path:
    """Return this machine's own state folder: the phone's versionCodes, the build lock."""
    return Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "app-store"


def phone_code(package: str) -> int:
    """Return the versionCode phone_deploy.sh last saw on the phone for `package`, 0 when it never did."""
    try:
        return int((state() / "phone-codes" / package).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0


@functools.cache
def repo_public(repo: str | None) -> bool:
    """Return True only when GitHub says `repo` (owner/name) is public; any doubt (no repo, gh fails) is private.

    `APP_STORE_PUBLIC_REPOS` (comma-separated owner/name, may be empty) replaces the lookup (tests).
    """
    env = os.environ.get("APP_STORE_PUBLIC_REPOS")
    if env is not None:
        return bool(repo) and repo in {r.strip() for r in env.split(",") if r.strip()}
    if not repo or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return False
    for _ in range(2):  # one retry: a blip would hide a public app until the next sync
        try:
            done = subprocess.run(
                ["gh", "api", f"repos/{repo}", "--jq", ".private"], capture_output=True, text=True, timeout=30, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return done.stdout.strip() == "false"
        if "Not Found" in done.stderr:
            return False  # deleted or never pushed: nothing public to point at
    return False
