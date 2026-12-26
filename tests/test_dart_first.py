"""The lint call of a release compiles the Dart code too, with the values `flutter build` passes to Gradle."""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import config, dart_first

SDK = {
    "frameworkVersion": "3.50.3", "channel": "stable", "repositoryUrl": "https://github.com/flutter/flutter.git",
    "frameworkRevision": "493b58a7f9aa11", "engineRevision": "9512202666bb22", "dartSdkVersion": "3.14.3",
}  # fmt: skip


class DartFirstTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app, sdk = Path(tmp.name) / "app", Path(tmp.name) / "sdk"
        self.version = sdk / "bin/cache/flutter.version.json"
        self.worker = self.app / "android" / dart_first.WORKER
        packages = self.app / ".dart_tool/package_config.json"
        texts = {self.version: json.dumps(SDK), self.worker: "", packages: json.dumps({"flutterRoot": sdk.as_uri()})}
        for file, text in texts.items():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
        (sdk / "packages/flutter_tools/gradle").mkdir(parents=True)
        self.plan = mock.Mock(app_dir=self.app, version="1.2.3", build_number=7, package="a.b", flavor="play")
        secret = mock.patch.object(config, "defines", return_value=["LOGIN=pass=word"])
        secret.start()
        self.addCleanup(secret.stop)

    def test_the_call_passes_what_flutter_passes(self) -> None:
        """Taken from the Gradle call in the log of `flutter build apk --release -v` (Flutter 3.50.3)."""
        args = dart_first.args(self.plan, ":app:compileFlutterBuildPlayRelease")
        coded = next(a for a in args if a.startswith(dart_first.CODED)).removeprefix(dart_first.CODED)
        self.assertEqual(
            [base64.b64decode(part).decode() for part in coded.split(",")],
            [
                "APP_BUILD=7", "APP_VERSION=1.2.3", "LOGIN=pass=word", "FLUTTER_APP_FLAVOR=play",
                "FLUTTER_BUILD_NAME=1.2.3", "FLUTTER_BUILD_NUMBER=7", "FLUTTER_VERSION=3.50.3", "FLUTTER_CHANNEL=stable",
                "FLUTTER_GIT_URL=https://github.com/flutter/flutter.git", "FLUTTER_FRAMEWORK_REVISION=493b58a7f9",
                "FLUTTER_ENGINE_REVISION=9512202666", "FLUTTER_DART_VERSION=3.14.3",
            ],
        )  # fmt: skip
        self.assertEqual(
            [a for a in args if not a.startswith(dart_first.CODED)],
            [
                "-Ptarget=lib/main.dart", "-Pdart-obfuscation=false", "-Ptrack-widget-creation=true",
                "-Ptree-shake-icons=true", "-Penable-hcpp=false", ":app:compileFlutterBuildPlayRelease",
            ],
        )  # fmt: skip

    def test_an_app_or_sdk_it_cannot_do_this_for_is_only_linted(self) -> None:
        self.version.write_text("{}", encoding="utf-8")
        self.assertEqual(dart_first.args(self.plan, "task"), [])
        self.version.write_text(json.dumps(SDK), encoding="utf-8")
        self.worker.unlink()
        self.assertEqual(dart_first.args(self.plan, "task"), [])

    def test_the_log_shows_no_value_of_a_define(self) -> None:
        coded = next(a for a in dart_first.args(self.plan, "task") if a.startswith(dart_first.CODED))
        self.assertEqual(dart_first.shown(coded), "-Pdart-defines=...")
        self.assertEqual(dart_first.shown("--dart-define=LOGIN=pass=word"), "--dart-define=LOGIN=...")
        self.assertEqual(dart_first.shown("--build-name=1.2.3"), "--build-name=1.2.3")
