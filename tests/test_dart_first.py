"""A release compiles its Dart code in a first call, with the values Flutter's Gradle task passes."""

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
        self.build = self.app / "android/app/build.gradle.kts"
        ours = sdk / "packages/flutter_tools/gradle/src/main/kotlin/FlutterExtension.kt"
        texts = {
            self.version: json.dumps(SDK), self.worker: "", packages: json.dumps({"flutterRoot": sdk.as_uri()}),
            self.build: "        minSdk = flutter.minSdkVersion\n", ours: "    val minSdkVersion: Int = 24\n",
        }  # fmt: skip
        for file, text in texts.items():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
        self.plan = mock.Mock(app_dir=self.app, version="1.2.3", build_number=7, package="a.b", flavor="play")
        secret = mock.patch.object(config, "defines", return_value=["LOGIN=pass=word"])
        secret.start()
        self.addCleanup(secret.stop)

    def test_the_call_passes_what_the_gradle_task_passes(self) -> None:
        """Taken from the `flutter assemble` of `flutter build apk --release -v` (Flutter 3.50.3)."""
        args = dart_first.call(self.plan, "android-arm64")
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
        out = f"{self.app.resolve()}/build/app/intermediates/flutter/playRelease"
        self.assertEqual(
            [a for a in args if not a.startswith(dart_first.CODED)],
            [
                "flutter", "--quiet", "assemble", "--no-version-check", "--depfile", f"{out}/flutter_build.d",
                "--output", out, "-dTargetFile=lib/main.dart", "-dTargetPlatform=android", "-dBuildMode=release",
                "-dTrackWidgetCreation=true", "-dTreeShakeIcons=true", "-dFlavor=play",
                "-dAndroidArchs=android-arm64", "-dMinSdkVersion=24", "android_aot_bundle_release_android-arm64",
            ],
        )  # fmt: skip

    def test_an_app_without_a_flavor_passes_an_empty_one(self) -> None:
        self.plan.flavor = ""
        args = dart_first.call(self.plan, "android-arm64")
        self.assertIn("-dFlavor=", args)
        self.assertEqual(Path(args[args.index("--output") + 1]).name, "release")

    def test_the_min_sdk_is_the_one_of_the_build_file(self) -> None:
        lines = {
            "minSdk = 28": 28, "minSdk = maxOf(26, flutter.minSdkVersion)": 26,
            "minSdk = maxOf(flutter.minSdkVersion, 21)": 24, "minSdkVersion flutter.minSdkVersion": 24,
        }  # fmt: skip
        for line, wanted in lines.items():
            self.build.write_text(f"    // minSdk = 99\n        {line}\n", encoding="utf-8")
            self.assertIn(f"-dMinSdkVersion={wanted}", dart_first.call(self.plan, "android-arm64"), line)

    def test_an_app_or_sdk_it_cannot_do_this_for_gets_no_call(self) -> None:
        for file, text in ((self.version, "{}"), (self.build, "minSdk = own\n"), (self.build, "")):
            good = file.read_text(encoding="utf-8")
            file.write_text(text, encoding="utf-8")
            self.assertEqual(dart_first.call(self.plan, "android-arm64"), [])
            file.write_text(good, encoding="utf-8")
        self.worker.unlink()
        self.assertEqual(dart_first.call(self.plan, "android-arm64"), [])

    def test_a_worker_that_the_apps_of_a_repo_share_counts(self) -> None:
        """foss-phone-suite: one file in tool/ for seven apps."""
        self.worker.unlink()
        own = self.build.read_text(encoding="utf-8")
        self.build.write_text(
            f'{own}apply(from = rootProject.file("../../tool/{dart_first.WORKER}"))\n', encoding="utf-8"
        )
        self.assertEqual(dart_first.call(self.plan, "android-arm64"), [], "the file it names is not there")
        shared = self.app.parent / "tool" / dart_first.WORKER
        shared.parent.mkdir()
        shared.write_text("", encoding="utf-8")
        self.assertIn("assemble", dart_first.call(self.plan, "android-arm64"))
        self.build.write_text(f"{own}// apply(from = \"../../tool/{dart_first.WORKER}\")\n", encoding="utf-8")
        self.assertEqual(dart_first.call(self.plan, "android-arm64"), [], "a comment applies nothing")

    def test_the_log_shows_no_value_of_a_define(self) -> None:
        coded = next(a for a in dart_first.call(self.plan, "android-arm64") if a.startswith(dart_first.CODED))
        self.assertEqual(dart_first.shown(coded), "--DartDefines=...")
        self.assertEqual(dart_first.shown("--dart-define=LOGIN=pass=word"), "--dart-define=LOGIN=...")
        self.assertEqual(dart_first.shown("--build-name=1.2.3"), "--build-name=1.2.3")
