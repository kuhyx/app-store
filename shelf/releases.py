"""Release numbers and names: release n of an app is version x.y.z = the digits of n, named after entry n of its list.

kuhy, 2026-12-23: "on each version release at least one digit from this x.y.z format should change ... every app should
get an unique fitting easily human recognizable name based on some order/list" (as signal-bot does with popes).

`names/<list>.txt` holds a list: a `# title` line, then one name a line, in the list's own order. `names/apps.json`
gives each app its list. An app it does not name (a new one) takes the first list no other app has, for good. The ledger
`<shelf>/releases.json` keeps every release, also those whose APK is gone; it stays off the public shelf.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

NAMES = Path(__file__).with_name("names")
LEDGER = "releases.json"
_ROMAN = ((100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def version(n: int) -> str:
    """Return release n's version: 1 is 0.0.1, 128 is 1.2.8, 1000 is 10.0.0."""
    if n < 1:
        raise ValueError(f"no release {n}")
    return f"{n // 100}.{n // 10 % 10}.{n % 10}"


@cache
def names(series: str) -> tuple[str, ...]:
    lines = (NAMES / f"{series}.txt").read_text(encoding="utf-8").splitlines()
    return tuple(line.strip() for line in lines if line.strip() and not line.startswith("#"))


@cache
def assigned() -> dict[str, str]:
    return json.loads((NAMES / "apps.json").read_text(encoding="utf-8"))


def roman(n: int) -> str:
    out = ""
    for value, digits in _ROMAN:
        out += digits * (n // value)
        n %= value
    return out


def name(series: str, n: int) -> str:
    """Return entry n of the list; after its end it starts again with a numeral (Everest, then Everest II)."""
    entries = names(series)
    turn, at = divmod(n - 1, len(entries))
    return entries[at] + (f" {roman(turn + 1)}" if turn else "")


def series_for(package: str, ledger: dict[str, Any]) -> str:
    """Return the app's list: the assigned one, the one it took before, else the first list no app has."""
    if package in assigned():
        return assigned()[package]
    if package in ledger:
        return ledger[package]["series"]
    taken = set(assigned().values()) | {app["series"] for app in ledger.values()}
    spare = sorted(p.stem for p in NAMES.glob("*.txt") if p.stem not in taken)
    if not spare:
        raise ValueError(f"no name list is left for {package}: add one to {NAMES}")
    return spare[0]


def load(shelf: Path) -> dict[str, Any]:
    try:
        return json.loads((shelf / LEDGER).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save(shelf: Path, ledger: dict[str, Any]) -> None:
    """Write the ledger; the caller holds the shelf's lock."""
    tmp = shelf / f".tmp-{LEDGER}"
    tmp.write_text(json.dumps(ledger, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(shelf / LEDGER)


def upcoming(shelf: Path, package: str, behind: int = 0) -> tuple[int, str, str]:
    """Return the number, version and name of the app's next release, or of the one `behind` that many before it.

    Nothing is taken until `record`.
    """
    ledger = load(shelf)
    done = ledger.get(package, {}).get("releases", [])
    n = (done[-1]["n"] if done else 0) + 1 + behind
    return n, version(n), name(series_for(package, ledger), n)


def record(
    ledger: dict[str, Any], package: str, *, code: int | None, commit: str | None, at: str, was: str
) -> dict[str, Any]:
    """Add the app's next release to the ledger and return what index.json shows of it. The caller holds the lock."""
    series = series_for(package, ledger)
    app = ledger.setdefault(package, {"series": series, "releases": []})
    app["series"] = series
    n = app["releases"][-1]["n"] + 1 if app["releases"] else 1
    app["releases"].append({"n": n, "code": code, "commit": commit, "at": at, "was": was})
    return shown(series, n, was)


def of_tag(ledger: dict[str, Any], package: str, *, tag: str, commit: str, at: str, was: str) -> dict[str, Any]:
    """Return what the app's GitHub release `tag` shows: its number in the ledger, else the next one, taken for it.

    A commit both the shelf and GitHub built is one release. The caller holds the shelf's lock.
    """
    done = ledger.get(package, {}).get("releases", [])
    found = next((r for r in done if r.get("tag") == tag), None) or next(
        (r for r in done if _same_commit(r["commit"], commit)), None
    )
    if found is None:
        out = record(ledger, package, code=None, commit=commit, at=at, was=was)
        ledger[package]["releases"][-1]["tag"] = tag
        return out
    return shown(ledger[package]["series"], found["n"], found["was"])


def _same_commit(a: str | None, b: str | None) -> bool:
    """True for one commit written short and long. `abc1234-dirty` is another build than `abc1234`."""
    if not a or not b or min(len(a), len(b)) < 7 or "-" in a + b:
        return False
    return a.startswith(b) or b.startswith(a)


def shown(series: str, n: int, was: str) -> dict[str, Any]:
    """Return index.json's fields for release n; `built_as` is the version name inside the APK."""
    return {"version_name": version(n), "release": n, "release_name": name(series, n), "built_as": was}
