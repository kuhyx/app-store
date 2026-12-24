"""Patches: the newest build of an app as what changed since each older build still kept.

A release was downloaded whole, 25 MB on average and 79 times on 2026-12-24, over mobile data: that was nearly all of
the store's battery use (kuhy, 2026-12-24: "optimize those apps battery usage 10x times WITHOUT reducing their
functionalities"). Two builds of one app are mostly the same bytes, so a patch is about 46 times smaller. The phone
keeps the exact APK it installed; it applies the patch to that, checks the result like any download, and takes the
whole APK when anything is off.

The format is a zstd frame with the older APK as its prefix (`zstd --patch-from`). Level 9 takes 0.2 s; level 19
takes 30 times as long for a tenth less.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

LEVEL = 9
MAX_WINDOW_LOG = 27  # the most zstd decodes without being asked to


def make(old: bytes, new: bytes) -> bytes | None:
    """Return the patch from `old` to `new`; None before Python 3.14 or when it saves less than half."""
    try:
        from compression import zstd
    except ImportError:
        return None
    param = zstd.CompressionParameter
    options = {
        param.compression_level: LEVEL,
        param.window_log: max(20, min(MAX_WINDOW_LOG, (len(old) + len(new)).bit_length())),
        param.enable_long_distance_matching: 1,
    }
    prefix = zstd.ZstdDict(old, is_raw=True).as_prefix
    patch = zstd.compress(new, options=options, zstd_dict=prefix)
    return patch if len(patch) * 2 < len(new) else None


def renew(shelf: Path, app: dict[str, Any]) -> list[Path]:
    """Give the app's newest version its patches; return the files of the older versions' patches, to delete."""
    newest, *older = app["versions"]
    stale = [shelf / p["file"] for v in app["versions"] for p in v.pop("patches", [])]
    new = (shelf / newest["file"]).read_bytes()
    made = []
    for v in older:
        try:
            old = (shelf / v["file"]).read_bytes()
        except FileNotFoundError:
            continue
        patch = make(old, new)
        if patch is None:
            continue
        rel = f"{newest['file'].removesuffix('.apk')}-from-{v['version_code']}.zst"
        tmp = (shelf / rel).with_name(f".tmp-{Path(rel).name}")
        tmp.write_bytes(patch)
        tmp.chmod(0o644)
        tmp.replace(shelf / rel)
        made.append({"from": v["version_code"], "file": rel, "size": len(patch)})
    newest["patches"] = made
    return stale
