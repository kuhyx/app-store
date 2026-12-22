"""Tells the phone that the shelf changed, so it updates at once and not at its next look (every 15 minutes).

`<shelf>/push.json` (behind the login: Firebase's ids never go into the public repo or the APK) names the Firebase
app and the topic; the phone reads it and follows the topic. No such file, no push. The message says only "look".
A push that fails is one line in the log and never a failed release: the phone finds the build on its own.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import config

FILE = "push.json"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{}/messages:send"
TIMEOUT_S = 15


def key_file() -> Path:
    """Return the Firebase service-account key: todoImplementer's, unless `$APP_STORE_FCM_KEY` names another."""
    return Path(os.environ.get("APP_STORE_FCM_KEY", config.HOME / ".config/todoImplementer/fcm-service-account.json"))


def message(topic: str) -> dict[str, Any]:
    """High priority wakes a dozing phone; an hour later the phone has looked by itself."""
    return {"message": {"topic": topic, "data": {"shelf": "changed"}, "android": {"priority": "HIGH", "ttl": "3600s"}}}


def announce(log: Callable[[str], None]) -> None:
    """Send the message; never raises."""
    try:
        try:
            topic = json.loads((config.shelf() / FILE).read_text(encoding="utf-8"))["topic"]
        except FileNotFoundError:
            return
        key = json.loads(key_file().read_text(encoding="utf-8"))
        form = {"grant_type": GRANT, "assertion": _assertion(key, int(time.time()))}
        token = _post(key["token_uri"], urllib.parse.urlencode(form).encode(), {})["access_token"]
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        _post(SEND_URL.format(key["project_id"]), json.dumps(message(topic)).encode(), headers)
    except Exception as exc:  # noqa: BLE001 - the build is on the shelf already, whatever went wrong here
        log(f"no push to the phone, it looks within 15 minutes: {type(exc).__name__}: {exc}")
    else:
        log("told the phone")


def _post(url: str, body: bytes, headers: dict[str, str]) -> dict[str, Any]:
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=TIMEOUT_S) as answer:
        return json.load(answer)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _assertion(key: dict[str, str], now: int) -> str:
    """Return the signed JWT Google trades for an access token (RS256 by openssl: Python's library has no RSA)."""
    claims = {"iss": key["client_email"], "scope": SCOPE, "aud": key["token_uri"], "iat": now, "exp": now + 3600}
    text = ".".join(_b64(json.dumps(part).encode()) for part in ({"alg": "RS256", "typ": "JWT"}, claims))
    with tempfile.NamedTemporaryFile("w", encoding="utf-8") as pem:  # 0600, gone after the call
        pem.write(key["private_key"])
        pem.flush()
        signed = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", pem.name], input=text.encode(), capture_output=True, check=True
        )
    return f"{text}.{_b64(signed.stdout)}"
