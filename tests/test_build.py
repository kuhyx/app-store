"""Building an app for the shelf: which app, number, flavor and private inputs (temporary git repos)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import build, config


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "demo"
        app = self.repo / "app"
        (app / "android/app").mkdir(parents=True)
        (app / "pubspec.yaml").write_text("name: demo\nversion: 2.3.4+1\n")
        (app / "android/app/build.gradle.kts").write_text('android {\n  defaultConfig { applicationId = "com.kuhy.demo" }\n}\n')
        (app / ".gitignore").write_text("lib/config/local.dart\nandroid/key.properties\nbuild/\n")
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        for msg in ("one", "two", "three"):
            git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", msg)
        self.shelf = self.tmp / "shelf"

    def test_finds_the_app_and_reads_its_id(self) -> None:
        app = build.find_app_dir(self.repo)
        self.assertEqual(app, (self.repo / "app").resolve())
        self.assertEqual(build.application_ids(app), ["com.kuhy.demo"])

    def test_no_app_is_an_error(self) -> None:
        with self.assertRaises(build.BuildError):
            build.find_app_dir(self.tmp / "nothing")

    def test_build_number_is_ci_count_raised_above_the_shelf(self) -> None:
        self.assertEqual(build.build_number(self.repo, 0), 3)
        (self.repo / ".versioncode-offset").write_text("100\n")
        self.assertEqual(build.build_number(self.repo, 0), 103)
        self.assertEqual(build.build_number(self.repo, 120), 121)
        with self.assertRaisesRegex(build.BuildError, "above CI's count"):
            build.build_number(self.repo, 103 + config.HEADROOM)

    def test_plan(self) -> None:
        p = build.plan(self.repo, self.shelf)
        self.assertEqual((p.package, p.version, p.build_number, p.repo), ("com.kuhy.demo", "0.0.1", 3, "demo"))
        self.assertTrue(p.release_name)
        self.assertFalse(p.commit.endswith("-dirty"))

    def test_worktree_gets_kuhys_ignored_config_and_key_for_the_build(self) -> None:
        cfg = self.repo / "app/lib/config/local.dart"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("const id = 'x';\n")
        (self.repo / "app/build").mkdir()
        (self.repo / "app/build/big.bin").write_text("no")
        key = self.tmp / "key.properties"
        key.write_text("storeFile=/k.jks\n")
        wt = self.tmp / "wt"
        git(self.repo, "worktree", "add", "-q", str(wt), "-b", "todo/x")
        with mock.patch.dict(os.environ, {"APP_STORE_KEY_PROPS": str(key)}):
            p = build.plan(wt, self.shelf)
            copied = build.carry(p)
        self.assertEqual(sorted(c.name for c in copied), ["key.properties", "local.dart"])
        self.assertEqual((wt / "app/lib/config/local.dart").read_text(), "const id = 'x';\n")
        self.assertFalse((wt / "app/build/big.bin").exists())
        self.assertEqual(oct((wt / "app/android/key.properties").stat().st_mode & 0o777), "0o600")

    def test_flavor_comes_from_the_repo_file(self) -> None:
        self.assertEqual(build.plan(self.repo, self.shelf).flavor, "")
        (self.repo / ".phone-deploy-flavor").write_text("daily\n")
        self.assertEqual(build.plan(self.repo, self.shelf).flavor, "daily")

    def test_private_inputs_name_defines_and_ignored_files_but_not_the_key(self) -> None:
        p = build.plan(self.repo, self.shelf)
        (self.repo / "app/android/key.properties").write_text("storeFile=/k.jks\n")
        defines = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"APP_STORE_DEFINES": str(defines)}):
            self.assertEqual(build.private_inputs(p), [])
            cfg = self.repo / "app/lib/config/local.dart"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("const id = 'x';\n")
            (defines / "com.kuhy.demo.env").write_text("STORE_PASS=s3cret\n")
            got = build.private_inputs(p)
        self.assertEqual(got, ["--dart-define STORE_PASS", "lib/config/local.dart"])
        self.assertNotIn("s3cret", " ".join(got))

    def test_notes_are_subjects_since_the_shelfs_newest_commit(self) -> None:
        p = build.plan(self.repo, self.shelf)
        self.assertEqual(build.notes(p, self.shelf).splitlines(), ["three", "two", "one"])
        first = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--short", "HEAD~1"],
                               capture_output=True, text=True, check=True).stdout.strip()  # fmt: skip
        self.shelf.mkdir()
        (self.shelf / "index.json").write_text(json.dumps({"schema": 1, "apps": [
            {"package": "com.kuhy.demo", "name": "Demo", "versions": [{"version_code": 2, "commit": first}]}]}))
        self.assertEqual(build.notes(p, self.shelf), "three")


if __name__ == "__main__":
    unittest.main()
