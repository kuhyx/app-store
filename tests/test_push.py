"""The push that tells the phone about a new build: what is written, and that it can never fail a release."""

from __future__ import annotations

import http.server
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from shelf import push

REFRESH, TOKEN, API_KEY = "refresh-secret", "id-secret", "key-secret"


class Google(http.server.BaseHTTPRequestHandler):
    """Stands in for both the login and the database."""

    seen: list[tuple[str, str, dict[str, list[str]], str]] = []
    status = 200

    def do_POST(self) -> None:
        self._answer({"id_token": TOKEN, "refresh_token": REFRESH})

    def do_PUT(self) -> None:
        self._answer({})

    def _answer(self, body: dict[str, str]) -> None:
        url = urllib.parse.urlsplit(self.path)
        sent = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.seen.append((self.command, url.path, urllib.parse.parse_qs(url.query), sent))
        self.send_response(self.status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *_: object) -> None:
        """Keep the test's output clean."""


class PushTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}"
        Google.seen, Google.status = [], 200
        self.database, self.login = self.dir / "firebase.json", self.dir / "login.json"
        env = {
            "APP_STORE_SHELF": str(self.dir),
            "APP_STORE_PUSH_DATABASE": str(self.database),
            "APP_STORE_PUSH_LOGIN": str(self.login),
        }
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(push, "TOKEN_URL", f"{self.url}/token")):
            patch.start()
            self.addCleanup(patch.stop)
        self.log: list[str] = []

    def _set_up(self, push_json: str = "{}", database_url: str | None = None) -> None:
        (self.dir / push.FILE).write_text(push_json)
        self.database.write_text(json.dumps({"apiKey": API_KEY, "databaseUrl": database_url or f"{self.url}/"}))
        self.login.write_text(json.dumps({"refresh_token": REFRESH, "id_token": "old"}))

    def _fails(self) -> str:
        push.announce(self.log.append)
        self.assertEqual(len(self.log), 1)
        self.assertIn("no push to the phone", self.log[0])
        for secret in (REFRESH, TOKEN, API_KEY):
            self.assertNotIn(secret, self.log[0])
        return self.log[0]

    def test_no_push_file_sends_and_says_nothing(self) -> None:
        self._set_up()
        (self.dir / push.FILE).unlink()
        push.announce(self.log.append)
        self.assertEqual((Google.seen, self.log), ([], []))

    def test_logs_in_then_writes_the_event_of_the_store(self) -> None:
        self._set_up()
        push.announce(self.log.append)
        self.assertEqual(self.log, ["told the phone"])
        (login, login_path, key, form), (write, path, auth, body) = Google.seen
        self.assertEqual((login, login_path, key), ("POST", "/token", {"key": [API_KEY]}))
        self.assertEqual(urllib.parse.parse_qs(form), {"grant_type": ["refresh_token"], "refresh_token": [REFRESH]})
        self.assertEqual((write, path, auth), ("PUT", "/wake/v1/com-kuhy-app_store.json", {"auth": [TOKEN]}))
        event = json.loads(body)
        self.assertEqual(event, {"id": str(event["at"]), "at": event["at"], "data": {"shelf": "changed"}})

    def test_the_push_file_may_name_another_root(self) -> None:
        self._set_up('{"root": "sandbox/x/wake/v1", "topic": "of an older build"}')
        push.announce(self.log.append)
        self.assertEqual(Google.seen[1][1], "/sandbox/x/wake/v1/com-kuhy-app_store.json")

    def test_a_missing_login_is_one_line_in_the_log(self) -> None:
        self._set_up()
        self.login.unlink()
        self.assertIn("login.json", self._fails())

    def test_a_refusal_is_one_line_in_the_log(self) -> None:
        self._set_up()
        Google.status = 400
        self.assertIn("400", self._fails())

    def test_a_broken_address_does_not_put_the_token_in_the_log(self) -> None:
        self._set_up(database_url="no-scheme.example")
        self._fails()

    def test_the_phone_listens_where_the_sender_writes(self) -> None:
        main = Path(__file__).parents[1] / "app/android/app/src/main"
        kotlin = (main / "kotlin/com/kuhy/app_store/Push.kt").read_text()
        self.assertIn(f'DEFAULT_ROOT = "{push.ROOT}"', kotlin)

    def test_the_phone_shows_the_messages_of_away_mode(self) -> None:
        """digital-wellbeing's phone_push.py writes these names; its own test holds the same ones."""
        kotlin = Path(__file__).parents[1] / "app/android/app/src/main/kotlin/com/kuhy/app_store"
        self.assertIn('NOTE = "com.kuhy.app_store.note."', (kotlin / "WakeStream.kt").read_text())
        note = (kotlin / "TapNote.kt").read_text()
        for field in ("title", "body"):
            self.assertIn(f'data.optString("{field}")', note)

    def test_only_apps_with_the_same_key_reach_the_service(self) -> None:
        android = "{http://schemas.android.com/apk/res/android}"
        main = Path(__file__).parents[1] / "app/android/app/src/main"
        manifest = ElementTree.parse(main / "AndroidManifest.xml").getroot()
        guard = "com.kuhy.permission.WAKE"
        levels = {
            p.get(f"{android}name"): p.get(f"{android}protectionLevel")
            for p in manifest.iter("permission")
        }
        self.assertEqual(levels, {guard: "signature"})
        exported = {
            s.get(f"{android}name"): s.get(f"{android}permission")
            for s in manifest.iter("service")
            if s.get(f"{android}exported") == "true"
        }
        self.assertEqual(exported, {".WakeService": guard})


if __name__ == "__main__":
    unittest.main()
