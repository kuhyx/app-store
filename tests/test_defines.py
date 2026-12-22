"""Machine-local dart-defines and the versionCode last seen on the phone."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import config


class DefinesTest(unittest.TestCase):
    def test_extra_defines_and_the_phones_version_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            codes = Path(tmp) / "app-store/phone-codes"
            codes.mkdir(parents=True)
            (codes / "com.kuhy.demo").write_text("153\n", encoding="utf-8")
            env = {"XDG_STATE_HOME": tmp, "APP_STORE_DEFINES": tmp, "APP_STORE_EXTRA_DEFINES": "A=1\n\nB=x=y\n"}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(config.defines("com.kuhy.demo"), ["A=1", "B=x=y"])
                self.assertEqual(config.phone_code("com.kuhy.demo"), 153)
                self.assertEqual(config.phone_code("com.kuhy.none"), 0)

    def test_reads_key_value_lines_of_the_package(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "com.kuhy.demo.env").write_text("# login\nSTORE_USER=appstore\n\nSTORE_PASS=a=b\n")
        with mock.patch.dict(os.environ, {"APP_STORE_DEFINES": str(tmp)}):
            self.assertEqual(config.defines("com.kuhy.demo"), ["STORE_USER=appstore", "STORE_PASS=a=b"])
            self.assertEqual(config.defines("com.kuhy.other"), [])
