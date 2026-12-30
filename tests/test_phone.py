"""What a release says about the phone, and how an app the phone lacks gets onto it: with a fake phone and a fake adb."""

from __future__ import annotations

import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import catalog, cli, github, phone

APP = "com.kuhy.demo"
HAS_46 = f"echo '{APP} 0.1.6+46, updated 2026-12-29T10:39:21'; echo 'Android 17, mobile data, unlocked'"
HAS_47 = f"echo '{APP} 0.1.7+47, updated 2026-12-29T10:39:21'; echo 'Android 17, mobile data, unlocked'"
LACKS = f"echo 'phone_test: info {APP}: {APP}: not installed' >&2; exit 1"
REFUSED = f"echo 'phone_test: info {APP}: not an order: info {APP}' >&2; exit 1"
SILENT = "echo 'phone_test: no way to the phone' >&2; exit 1"


class PhoneTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.calls = self.dir / "adb-calls"
        env = {
            "APP_STORE_SHELF": str(self.dir),
            "APP_STORE_PHONE_TEST": str(self.dir / "phone_test.sh"),
            "PATH": f"{self.dir}:{os.environ['PATH']}",
        }
        index = {"schema": 1, "apps": [{"package": APP, "versions": [{"version_code": 47, "file": f"{APP}/a.apk"}]}]}
        for patch in (
            mock.patch.dict(os.environ, env),
            mock.patch.object(phone, "POLL_S", 0.01),
            mock.patch.object(phone, "WAIT_S", 0.05),
            mock.patch.object(phone.catalog, "load", return_value=index),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.log: list[str] = []

    def _script(self, name: str, body: str) -> None:
        path = self.dir / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    def _phone(self, before: str, after: str | None = None) -> None:
        """Answer `before`, and `after` from the second question on."""
        seen = self.dir / "asked"
        self._script("phone_test.sh", f"if [[ -f {seen} ]]; then\n{after or before}\nelse\ntouch {seen}\n{before}\nfi")

    def _adb(self, dumpsys: str = "echo 'Unable to find package'", install: str = "echo Success") -> None:
        self._script("adb", f'echo "$*" >>{self.calls}\nif [[ $3 == shell ]]; then\n{dumpsys}\nelse\n{install}\nfi')

    def test_waits_for_the_update_and_says_it_is_there(self) -> None:
        self._phone(HAS_46, HAS_47)
        self.assertTrue(phone.follow(APP, 47, self.log.append, 5))
        self.assertEqual(self.log, [f"on the phone: {APP} 0.1.7+47. {phone.NOTHING_TO_DO}"])

    def test_an_app_in_use_and_a_silent_phone_are_not_on_the_phone_yet(self) -> None:
        for says, why in ((HAS_46, "the phone has 0.1.6+46"), (SILENT, "no way to the phone")):
            self.log.clear()
            self._phone(says)
            self.assertFalse(phone.follow(APP, 47, self.log.append, 0))
            self.assertIn("not on the phone yet", self.log[0])
            self.assertIn(why, self.log[0])
            self.assertIn(phone.NOTHING_TO_DO, self.log[0])

    def test_asks_adb_for_an_app_the_phones_own_info_refuses(self) -> None:
        self._phone(REFUSED)
        self._adb(dumpsys="echo '    versionCode=47 minSdk=24'; echo '    versionName=0.1.7'")
        self.assertTrue(phone.follow(APP, 47, self.log.append, 5))
        self.assertEqual(self.log, [f"on the phone: {APP} 0.1.7+47. {phone.NOTHING_TO_DO}"])
        self._adb()
        self.assertIsNone(phone.installed(APP))
        self._adb(dumpsys="echo 'error: device offline' >&2; exit 1")
        with self.assertRaisesRegex(phone.SilentError, "device offline"):
            phone.installed(APP)

    def test_an_app_the_phone_lacks_names_the_command(self) -> None:
        self._phone(LACKS)
        self.assertFalse(phone.follow(APP, 47, self.log.append, 5))
        self.assertIn(f"store.sh install {APP}", self.log[0])

    def test_installs_an_app_the_phone_lacks_as_the_stores_own(self) -> None:
        self._phone(LACKS, HAS_47)
        self._adb()
        self.assertTrue(phone.install(APP, self.log.append))
        on = f"-s {phone.serial()}"
        self.assertEqual(
            self.calls.read_text().splitlines(),
            [f"{on} shell dumpsys package {APP}", f"{on} install -r -i {phone.STORE} {self.dir}/{APP}/a.apk"],
        )

    def test_never_uses_adb_for_an_app_that_is_there_or_a_phone_that_is_silent(self) -> None:
        for says in (HAS_46, HAS_47, SILENT):
            self._phone(says)
            self._adb()
            phone.install(APP, self.log.append)
            self.assertFalse(self.calls.exists())

    def test_leaves_a_hidden_app_alone(self) -> None:
        self._phone(LACKS)
        self._adb(dumpsys="echo '    versionCode=46 minSdk=24'")
        with self.assertRaisesRegex(catalog.StoreError, "hidden"):
            phone.install(APP, self.log.append)
        self.assertNotIn("install -r", self.calls.read_text())

    def test_says_why_adb_could_not_install(self) -> None:
        self._phone(LACKS)
        self._adb(install="echo 'Failure [INSTALL_FAILED_X]'; exit 1")
        with self.assertRaisesRegex(catalog.StoreError, "INSTALL_FAILED_X"):
            phone.install(APP, self.log.append)
        self._adb(dumpsys="echo 'error: device offline' >&2; exit 1")
        with self.assertRaisesRegex(catalog.StoreError, "only adb can add a new app"):
            phone.install(APP, self.log.append)

    def test_an_app_that_is_not_on_the_shelf(self) -> None:
        with self.assertRaisesRegex(catalog.StoreError, "not on the shelf"):
            phone.install("com.kuhy.other", self.log.append)

    def test_a_release_ends_with_what_the_phone_runs_but_a_tests_shelf_asks_no_phone(self) -> None:
        args = argparse.Namespace(path=str(self.dir), detach=False, package=APP, abi="android-arm64")
        entry = {"file": f"{APP}/a.apk", "size": 1024, "version_code": 47}
        with (
            mock.patch.object(cli.build, "release", return_value=entry),
            mock.patch.object(cli.push, "announce"),
            mock.patch.object(cli, "publish_later"),
            mock.patch.object(cli, "_say"),
            mock.patch.object(cli.phone, "follow", return_value=False) as follow,
        ):
            self.assertEqual(cli.cmd_release(args), 0)
            follow.assert_not_called()
            for name in github.TEST_ENV:
                os.environ.pop(name, None)
            self.assertEqual(cli.cmd_release(args), 0)  # the build is out, whatever the phone does
            follow.assert_called_once_with(APP, 47, cli._say)


if __name__ == "__main__":
    unittest.main()
