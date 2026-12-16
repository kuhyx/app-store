"""Where the shelf lives and what it accepts. Every value has an env override (tests, another machine)."""

from __future__ import annotations

import os
import re
from pathlib import Path

HOME = Path.home()

# kuhy's release key: every com.kuhy.* APK carries it (CI and local builds alike), so updates install over
# each other. The same digest phone_deploy.sh checks (~/.claude/scripts/phone_deploy.sh, EXPECTED_SIGNER_SHA256).
KUHY_SIGNER = "9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846"

# Only kuhy's own packages: the store must never become a way to sideload anything else past focus mode.
PREFIXES = ("com.kuhy.", "dev.kuhy.", "com.kadonoakari")

KEEP = 3  # versions kept per app; older APK files are deleted from the shelf
INDEX = "index.json"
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
    `#` comments are skipped.
    """
    base = Path(os.environ.get("APP_STORE_DEFINES", HOME / ".config/app-store/defines"))
    try:
        lines = (base / f"{package}.env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [ln.strip() for ln in lines if "=" in ln and not ln.lstrip().startswith("#")]
