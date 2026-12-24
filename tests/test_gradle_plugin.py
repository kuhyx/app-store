"""App builds side by side each work on their own copy of the Flutter SDK's Gradle plugin."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import build, gradle_plugin


class PrivatePluginTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pool = self.root / "pool"
        self.sdk = self.root / "flutter sdk/packages/flutter_tools/gradle"
        (self.sdk / "src").mkdir(parents=True)
        (self.sdk / "src/Plugin.kt").write_text("one")
        (self.sdk / "build/libs").mkdir(parents=True)
        (self.sdk / "build/libs/gradle-1.0.0.jar").write_text("half a j")
        self.app = self.root / "app"
        (self.app / ".dart_tool").mkdir(parents=True)
        config = {"flutterRoot": (self.root / "flutter sdk").as_uri()}
        (self.app / ".dart_tool/package_config.json").write_text(json.dumps(config))
        wrapper = self.app / "android/gradle/wrapper/gradle-wrapper.properties"
        wrapper.parent.mkdir(parents=True)
        wrapper.write_text("distributionUrl=https\\://services.gradle.org/distributions/gradle-9.9.4-all.zip\n")

    def _folder(self, prefix: list[str] | None) -> Path:
        assert prefix is not None
        self.assertEqual(prefix[-2], str(self.sdk))
        return Path(prefix[-3])

    def test_builds_at_the_same_time_write_different_folders(self) -> None:
        with gradle_plugin.private(self.app, self.pool) as one, gradle_plugin.private(self.app, self.pool) as two:
            a, b = self._folder(one), self._folder(two)
            self.assertNotEqual(a, b)
            for prefix, text in ((one, "a"), (two, "b")):
                subprocess.run([*prefix, "sh", "-c", f'echo {text} > "$0/made"', str(self.sdk)], check=True)
            self.assertEqual(((a / "made").read_text(), (b / "made").read_text()), ("a\n", "b\n"))
        self.assertFalse((self.sdk / "made").exists())

    def test_the_next_build_keeps_the_built_jar_and_gets_the_sdks_new_source(self) -> None:
        with gradle_plugin.private(self.app, self.pool) as prefix:
            folder = self._folder(prefix)
            self.assertFalse((folder / "build").exists(), "the shared jar may be half-written")
            (folder / "build").mkdir()
            (folder / "build/jar").write_text("built")
        (self.sdk / "src/Plugin.kt").rename(self.sdk / "src/New.kt")
        with gradle_plugin.private(self.app, self.pool) as prefix:
            self.assertEqual(self._folder(prefix), folder)
            self.assertEqual((folder / "build/jar").read_text(), "built")
            self.assertEqual([f.name for f in (folder / "src").iterdir()], ["New.kt"])

    def test_each_gradle_version_has_its_own_folder(self) -> None:
        with gradle_plugin.private(self.app, self.pool) as prefix:
            self.assertEqual(self._folder(prefix).name, "9.9.4-0")

    def test_without_a_known_sdk_or_a_working_bwrap_there_is_no_private_copy(self) -> None:
        no_bwrap = mock.patch.object(gradle_plugin.shutil, "which", return_value=None)
        with no_bwrap, gradle_plugin.private(self.app, self.pool) as prefix:
            self.assertIsNone(prefix)
        (self.app / ".dart_tool/package_config.json").unlink()
        with gradle_plugin.private(self.app, self.pool) as prefix:
            self.assertIsNone(prefix)


class FlutterBuildTest(unittest.TestCase):
    def _run(self, prefix: list[str] | None) -> tuple[list[list[str]], mock.MagicMock]:
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "build/app/outputs/flutter-apk/app-release.apk"
            apk.parent.mkdir(parents=True)
            apk.touch()
            plan = mock.Mock(app_dir=Path(tmp), version="1.0.0", build_number=1, package="a.b", flavor="")
            private = mock.MagicMock()
            private.return_value.__enter__.return_value = prefix
            with (
                mock.patch.object(gradle_plugin, "private", private),
                mock.patch.object(build, "build_turn") as turn,
                mock.patch.object(build.config, "defines", return_value=[]),
                mock.patch.object(build.subprocess, "run", return_value=mock.Mock(returncode=0)) as run,
            ):
                build.flutter(plan, "android-arm64", lambda _msg: None)
            return [c.args[0] for c in run.call_args_list], turn

    def test_a_private_copy_needs_no_turn(self) -> None:
        cmds, turn = self._run(["bwrap", "--"])
        self.assertEqual([c[:4] for c in cmds], [["flutter", "pub", "get"], ["bwrap", "--", "flutter", "build"]])
        turn.assert_not_called()

    def test_the_shared_folder_is_built_in_turn(self) -> None:
        cmds, turn = self._run(None)
        self.assertEqual([c[:2] for c in cmds], [["flutter", "pub"], ["flutter", "build"]])
        turn.assert_called_once()


if __name__ == "__main__":
    unittest.main()
