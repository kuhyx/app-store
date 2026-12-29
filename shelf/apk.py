"""Read an APK: package, version, label, launcher icon (aapt2) and signer (apksigner)."""

from __future__ import annotations

import re
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import config

DENSITIES = ("xxxhdpi", "xxhdpi", "xhdpi", "hdpi", "mdpi")
# An app sets this to "true" in its manifest when it starts again by itself after an update (README.md).
RESTARTS = "com.kuhy.app_store.RESTARTS"
# Android binds a service to it that reads and steers every screen. kuhy's bank blocked its app on his phone, most likely
# over one (2026-12-29), so no app of his brings one there.
READS_SCREEN = "android.permission.BIND_ACCESSIBILITY_SERVICE"
IMAGES = (".png", ".webp")  # the kinds of icon file an APK may hold; an adaptive icon is XML


class ApkError(Exception):
    """The APK cannot go on the shelf; the message says why."""


@dataclass(frozen=True)
class ApkInfo:
    package: str
    version_code: int
    version_name: str
    label: str
    icon: str | None  # path of a PNG inside the APK, or None
    min_sdk: int | None
    restarts: bool = False  # goes on by itself after an update, so its running service need not hold one back


def _run(args: list[str]) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, check=False, timeout=120)
    except FileNotFoundError as exc:
        raise ApkError(f"{args[0]} not found: set ANDROID_HOME or APP_STORE_{Path(args[0]).name.upper()}") from exc
    if done.returncode != 0:
        raise ApkError(f"{Path(args[0]).name} failed ({done.returncode}): {done.stderr.strip()[-400:]}")
    return done.stdout


def parse_badging(text: str) -> tuple[str, int, str, str, str | None, int | None, bool]:
    """Return (package, versionCode, versionName, label, icon path, minSdk, restarts) from `aapt2 dump badging`."""
    pkg = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']*)'", text, re.MULTILINE)
    if not pkg:
        raise ApkError("aapt2 badging has no package line")
    label = re.search(r"^application-label:'([^']*)'", text, re.MULTILINE)
    icon = re.search(r"^application: .*icon='([^']+)'", text, re.MULTILINE)
    sdk = re.search(r"^(?:min)?[sS]dkVersion:'(\d+)'", text, re.MULTILINE)
    return (
        pkg.group(1),
        int(pkg.group(2)),
        pkg.group(3),
        label.group(1) if label else pkg.group(1),
        icon.group(1) if icon else None,
        int(sdk.group(1)) if sdk else None,
        # aapt2 prints a true as -1.
        re.search(rf"^meta-data: name='{re.escape(RESTARTS)}' value='(?:true|-1)'", text, re.MULTILINE) is not None,
    )


def image_for(icon: str | None, resources: str) -> str | None:
    """Return the densest PNG or WebP (Godot) of the resource whose entries hold `icon` (an adaptive icon is XML).

    `aapt2 dump resources` lists each resource as a header line followed by `(density) (file) res/x.png` lines.
    """
    if icon is None:
        return None
    if icon.endswith(IMAGES):
        return icon
    for block in re.split(r"\n\s*resource 0x", resources):
        if icon not in block:
            continue
        files = dict(re.findall(r"\((\w+)(?:-v\d+)?\) \(file\) (\S+\.(?:png|webp))", block))
        for density in DENSITIES:
            if density in files:
                return files[density]
    return None


def signer_digest(text: str) -> str:
    """Return the first signer's SHA-256 from `apksigner verify --print-certs`."""
    match = re.search(r"SHA-256 digest: ([0-9a-f]{64})", text)
    if not match:
        raise ApkError("apksigner printed no SHA-256 digest (unsigned APK?)")
    return match.group(1)


def inspect(apk: Path) -> ApkInfo:
    """Read `apk` with aapt2; raise ApkError when it is not a valid APK or could read kuhy's screen."""
    if not zipfile.is_zipfile(apk):
        raise ApkError(f"{apk} is not an APK (not a zip)")
    aapt2 = config.tool("aapt2")
    if READS_SCREEN in _run([aapt2, "dump", "xmltree", "--file", "AndroidManifest.xml", str(apk)]):
        raise ApkError(f"{apk.name} declares an accessibility service: his bank blocks its app on a phone that has one")
    badging = _run([aapt2, "dump", "badging", "--include-meta-data", str(apk)])
    pkg, code, name, label, icon, sdk, restarts = parse_badging(badging)
    if icon and not icon.endswith(IMAGES):
        icon = image_for(icon, _run([aapt2, "dump", "resources", str(apk)]))
    return ApkInfo(pkg, code, name, label, icon, sdk, restarts)


def signer(apk: Path) -> str:
    """Return the SHA-256 of the APK's signing certificate (verifies the signature on the way)."""
    return signer_digest(_run([config.tool("apksigner"), "verify", "--print-certs", str(apk)]))


def read_member(apk: Path, member: str) -> bytes | None:
    """Return one file of the APK, or None when it is missing."""
    with zipfile.ZipFile(apk) as zf:
        try:
            return zf.read(member)
        except KeyError:
            return None
