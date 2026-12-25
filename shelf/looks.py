"""The last check before the phone: an app whose screens draw a button, card or message of their own is not built."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import config
from .errors import BuildError


def refuse(root: Path, log) -> None:
    """Raise when utils' look check finds something in the repo at `root`.

    The commit hook and the night run ask the same (kuhy, 2026-12-25: each app uses only the shared parts); this one
    also meets a new repo that has no hook yet.
    """
    check = config.looks()
    if not check.is_file():
        log(f"no look check at {check}, going on without it")
        return
    done = subprocess.run([sys.executable, str(check), "--repo", str(root)], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise BuildError(done.stderr.strip() or f"{check} gave {done.returncode}")
