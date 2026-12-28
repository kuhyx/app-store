"""Tells the phone that the shelf changed, so it updates at once and not at its next look (every 15 minutes).

One small write to kuhy's Realtime Database: the event for the store itself, `<root>/com-kuhy-app_store`. The store on
the phone holds a stream open on `<root>` (`WakeService.kt`). `<shelf>/push.json` turns this on and may name another
`root`; no such file, no push. The event is a state, not a queue: a phone that was offline reads the last one.
A push that fails is one line in the log and never a failed release: the phone finds the build on its own.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import config

FILE = "push.json"
ROOT = "wake/v1"  # the same default as Push.kt
STORE = "com.kuhy.app_store"
TOKEN_URL = "https://securetoken.googleapis.com/v1/token"
TIMEOUT_S = 15


def database_file() -> Path:
    """Return the file with the database's address and API key: crdt-sync's, unless the environment names another."""
    return Path(os.environ.get("APP_STORE_PUSH_DATABASE", config.HOME / ".config/crdt-sync/firebase.json"))


def login_file() -> Path:
    """Return the file with the login: todoImplementer's (only read here), unless the environment names another."""
    return Path(os.environ.get("APP_STORE_PUSH_LOGIN", config.HOME / ".config/todoImplementer/firebase_auth.json"))


def event(now_ms: int) -> dict[str, Any]:
    """Return the event; the phone acts on each `id` once."""
    return {"id": str(now_ms), "at": now_ms, "data": {"shelf": "changed"}}


def announce(log: Callable[[str], None]) -> None:
    """Write the event; never raises."""
    try:
        try:
            root = _read(config.shelf() / FILE).get("root", ROOT)
        except FileNotFoundError:
            return
        database, login = _read(database_file()), _read(login_file())
        form = {"grant_type": "refresh_token", "refresh_token": login["refresh_token"]}
        token = _send("POST", TOKEN_URL, {"key": database["apiKey"]}, urllib.parse.urlencode(form).encode())["id_token"]
        url = f"{database['databaseUrl'].rstrip('/')}/{root.strip('/')}/{STORE.replace('.', '-')}.json"
        _send("PUT", url, {"auth": token}, json.dumps(event(time.time_ns() // 1_000_000)).encode())
    except Exception as exc:  # noqa: BLE001 - the build is on the shelf already, whatever went wrong here
        log(f"no push to the phone, it looks within 15 minutes: {_why(exc)}")
    else:
        log("told the phone")


def _why(exc: Exception) -> str:
    """Name the fault; the text of any other kind of error can hold the address, and with it the token."""
    name = type(exc).__name__
    return f"{name}: {exc}" if isinstance(exc, OSError | KeyError) else name


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _send(method: str, url: str, query: dict[str, str], body: bytes) -> dict[str, Any]:
    kind = "application/json" if method == "PUT" else "application/x-www-form-urlencoded"
    full = f"{url}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(full, body, {"Content-Type": kind}, method=method)
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as answer:
        return json.load(answer)
