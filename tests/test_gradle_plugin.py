"""App builds side by side each work on their own copy of the Flutter SDK's Gradle plugin."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import ahead, build, gradle_plugin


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

    def test_a_new_worktree_gets_the_wrapper_files_it_lacks(self) -> None:
        self.assertFalse(gradle_plugin.add_wrapper(self.app))
        source = self.root / "flutter sdk/bin/cache/artifacts/gradle_wrapper"
        (source / "gradle/wrapper").mkdir(parents=True)
        (source / "gradlew").write_text("sdk")
        (source / "gradle/wrapper/gradle-wrapper.jar").write_text("jar")
        self.assertTrue(gradle_plugin.add_wrapper(self.app))
        android = self.app / "android"
        self.assertTrue((android / "gradlew").stat().st_mode & 0o100)
        self.assertEqual((android / "gradle/wrapper/gradle-wrapper.jar").read_text(), "jar")
        (android / "gradlew").write_text("own")
        self.assertTrue(gradle_plugin.add_wrapper(self.app))
        self.assertEqual((android / "gradlew").read_text(), "own")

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


ASKS = {"gradle.properties": f"a=b\n{ahead.LINT_FIRST}\n", "gradlew": ""}


class FlutterBuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self.said: list[str] = []

    def _run(
        self, prefix: list[str] | None, android: dict[str, str] | None = None, codes: tuple[int, ...] = (0, 0, 0, 0)
    ) -> tuple[list[list[str]], mock.MagicMock]:
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "build/app/outputs/flutter-apk/app-release.apk"
            apk.parent.mkdir(parents=True)
            apk.touch()
            for name, text in (android or {}).items():
                file = Path(tmp) / "android" / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text, encoding="utf-8")
            plan = mock.Mock(app_dir=Path(tmp), version="1.0.0", build_number=1, package="a.b", flavor="")
            private = mock.MagicMock()
            private.return_value.__enter__.return_value = prefix
            with (
                mock.patch.object(gradle_plugin, "private", private),
                mock.patch.object(build, "build_turn") as turn,
                mock.patch.object(build.config, "defines", return_value=[]),
                mock.patch.object(build.subprocess, "run", side_effect=[mock.Mock(returncode=c) for c in codes]) as run,
            ):
                build.flutter(plan, "android-arm64", self.said.append)
            props = Path(tmp) / "android/local.properties"
            self.props = props.read_text(encoding="utf-8") if props.is_file() else ""
            self.places = [(c.kwargs["env"] or {}).get("TODOIMPL_BUILD_PLACE") for c in run.call_args_list]
            return [c.args[0] for c in run.call_args_list], turn

    def test_a_private_copy_needs_no_turn(self) -> None:
        cmds, turn = self._run(["bwrap", "--"])
        self.assertEqual([c[:4] for c in cmds], [["flutter", "pub", "get"], ["bwrap", "--", "flutter", "build"]])
        turn.assert_not_called()

    def test_the_shared_folder_is_built_in_turn(self) -> None:
        cmds, turn = self._run(None)
        self.assertEqual([c[:2] for c in cmds], [["flutter", "pub"], ["flutter", "build"]])
        turn.assert_called_once()

    def test_an_app_that_asks_is_linted_in_a_call_of_its_own(self) -> None:
        old = "flutter.sdk=/sdk\nflutter.versionCode=7\n"
        cmds, _ = self._run(["bwrap", "--"], {**ASKS, "local.properties": old})
        self.assertEqual([Path(c[2]).name for c in cmds], ["get", "gradlew", "gradlew", "flutter"])
        self.assertEqual([c[-1] for c in cmds[1:3]], [":app:compileReleaseJavaWithJavac", ":app:lintVitalRelease"])
        self.assertIn("-Ptarget-platform=android-arm64", cmds[1])
        lines = ["flutter.sdk=/sdk", "flutter.buildMode=release", "flutter.versionName=1.0.0", "flutter.versionCode=1"]
        self.assertEqual(self.props.splitlines(), lines)

    def test_the_calls_of_one_release_share_a_place_in_the_build_queue(self) -> None:
        self._run(["bwrap", "--"], ASKS)
        pub, compiled, lint, release = self.places
        self.assertIsNone(pub)
        self.assertTrue(lint)
        self.assertEqual([compiled, release], [lint, lint])
        self._run(["bwrap", "--"], ASKS)
        self.assertNotEqual(self.places[2], lint)  # another release has its own

    def test_a_failed_lint_call_leaves_lint_to_the_release(self) -> None:
        cmds, _ = self._run(["bwrap", "--"], ASKS, (0, 0, 1, 0))
        self.assertEqual(len(cmds), 4)
        self.assertIn("the release does that work itself", self.said[-2])

    def test_an_app_without_a_wrapper_says_so(self) -> None:
        cmds, _ = self._run(["bwrap", "--"], {"gradle.properties": ASKS["gradle.properties"]})
        self.assertEqual(len(cmds), 2)
        self.assertTrue(any("no Gradle wrapper" in line for line in self.said))

    def test_a_failed_dart_call_still_leaves_the_lint_call(self) -> None:
        with mock.patch.object(ahead.dart_first, "call", return_value=["flutter", "assemble"]):
            cmds, _ = self._run(["bwrap", "--"], ASKS, (0, 1, 0, 0, 0))
        self.assertEqual([Path(c[2]).name for c in cmds], ["get", "flutter", "gradlew", "gradlew", "flutter"])

    def test_an_app_with_the_dart_worker_needs_no_line(self) -> None:
        cmds, _ = self._run(["bwrap", "--"], {ahead.dart_first.WORKER: "", "gradle.properties": "a=b\n", "gradlew": ""})
        self.assertEqual([Path(c[2]).name for c in cmds], ["get", "gradlew", "gradlew", "flutter"])

    def test_an_app_with_lint_switched_off_is_only_compiled_ahead(self) -> None:
        """`checkReleaseBuilds` set: Gradle has no lintVitalRelease task to run."""
        off = {"app/build.gradle.kts": "    lint {\n        checkReleaseBuilds = false\n    }\n"}
        with mock.patch.object(ahead.dart_first, "call", return_value=["flutter", "assemble"]):
            cmds, _ = self._run(["bwrap", "--"], {**ASKS, **off}, (0, 0, 0, 0))
        self.assertEqual(cmds[1][2:], ["flutter", "assemble"])
        self.assertEqual(cmds[2][-1], ":app:compileReleaseJavaWithJavac")
        self.assertEqual(len(self._run(["bwrap", "--"], {**ASKS, **off})[0]), 2)
        said = {"app/build.gradle.kts": "// not checkReleaseBuilds = false, as lint would be off\n"}
        self.assertEqual(self._run(["bwrap", "--"], {**ASKS, **said})[0][2][-1], ":app:lintVitalRelease")

    def test_a_test_only_plugin_is_not_compiled_into_a_release(self) -> None:
        block = '    try {{\n      add(new a.{0}());\n    }} catch (Exception e) {{\n      Log.e("registering plugin {0}, a", e);\n    }}\n'
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "android/app/src/main/java/io/flutter/plugins/GeneratedPluginRegistrant.java"
            file.parent.mkdir(parents=True)
            file.write_text(f"{{\n{block.format('gal')}{block.format('it')}{block.format('jni')}}}\n", encoding="utf-8")
            plugins = [{"name": "gal", "dev_dependency": False}, {"name": "it", "dev_dependency": True}, {"name": "jni"}]
            listed = Path(tmp) / ".flutter-plugins-dependencies"
            listed.write_text(json.dumps({"plugins": {"android": plugins}}), encoding="utf-8")
            self.assertFalse(ahead.needs_no_pub(Path(tmp)), "a test-only plugin is still in the app's code")
            ahead._release_plugins(Path(tmp))
            self.assertTrue(ahead.needs_no_pub(Path(tmp)))
            self.assertEqual(file.read_text(encoding="utf-8"), f"{{\n{block.format('gal')}{block.format('jni')}}}\n")

    def test_the_release_gets_its_packages_only_once(self) -> None:
        cmds, _ = self._run(["bwrap", "--"])
        self.assertNotIn("--no-pub", cmds[-1], "what the app's plugins are is not known")
        with mock.patch.object(ahead, "needs_no_pub", return_value=True):
            cmds, _ = self._run(["bwrap", "--"])
        self.assertEqual(cmds[0], ["flutter", "pub", "get"])
        self.assertEqual(cmds[-1][-1], "--no-pub")

    def test_an_app_with_neither_the_line_nor_the_worker_has_no_lint_call(self) -> None:
        cmds, _ = self._run(["bwrap", "--"], {"gradle.properties": "a=b\n", "gradlew": ""})
        self.assertEqual(len(cmds), 2)
        self.assertEqual(self.props, "")


if __name__ == "__main__":
    unittest.main()
