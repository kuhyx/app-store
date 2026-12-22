"""The push that tells the phone about a new build: what is sent, and that it can never fail a release."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from shelf import push


class PushTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.key = self.dir / "key.json"
        env = {"APP_STORE_SHELF": str(self.dir), "APP_STORE_FCM_KEY": str(self.key)}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.log: list[str] = []

    def test_no_push_file_sends_and_says_nothing(self) -> None:
        with mock.patch.object(push, "_post") as post:
            push.announce(self.log.append)
        post.assert_not_called()
        self.assertEqual(self.log, [])

    def test_a_missing_key_is_one_line_in_the_log(self) -> None:
        (self.dir / push.FILE).write_text('{"topic": "t"}')
        push.announce(self.log.append)
        self.assertEqual(len(self.log), 1)
        self.assertIn("no push to the phone", self.log[0])

    def test_signed_login_then_a_high_priority_message_to_the_topic(self) -> None:
        (self.dir / push.FILE).write_text('{"topic": "t"}')
        pem = subprocess.run(
            ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"], capture_output=True, check=True
        ).stdout
        key = {"client_email": "me@x", "private_key": pem.decode(), "project_id": "p", "token_uri": "https://token"}
        self.key.write_text(json.dumps(key))
        with mock.patch.object(push, "_post", side_effect=[{"access_token": "abc"}, {}]) as post:
            push.announce(self.log.append)
        self.assertEqual(self.log, ["told the phone"])
        (login_url, form, _), (send_url, body, headers) = (c.args for c in post.call_args_list)
        self.assertEqual((login_url, send_url), ("https://token", push.SEND_URL.format("p")))
        self.assertEqual(headers["Authorization"], "Bearer abc")
        self.assertEqual(json.loads(body)["message"]["topic"], "t")
        self.assertEqual(json.loads(body)["message"]["android"]["priority"], "HIGH")
        self._verify(urllib.parse.parse_qs(form.decode())["assertion"][0], pem)

    def _verify(self, jwt: str, pem: bytes) -> None:
        text, _, sig = jwt.rpartition(".")
        (self.dir / "k").write_bytes(pem)
        (self.dir / "s").write_bytes(base64.urlsafe_b64decode(sig + "=="))
        cmd = ["openssl", "dgst", "-sha256", "-prverify", str(self.dir / "k"), "-signature", str(self.dir / "s")]
        done = subprocess.run(cmd, input=text.encode(), capture_output=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout)


if __name__ == "__main__":
    unittest.main()
