"""Shelf CLI tests: stdlib unittest, no Android SDK needed (aapt2/apksigner are mocked)."""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from shelf import apk, build, catalog, config, releases

BADGING = """package: name='com.kuhy.demo' versionCode='7' versionName='1.2.3' platformBuildVersionName='17'
minSdkVersion:'24'
application-label:'Demo'
application-label-pl:'Demo'
application-icon-640:'res/BW.xml'
application: label='Demo' icon='res/BW.xml'
"""
RESOURCES = """Package name=com.kuhy.demo id=7f
  type mipmap id=0c entryCount=1
    resource 0x7f0c0000 mipmap/ic_launcher
      (mdpi) (file) res/9w.png type=PNG
      (xxhdpi) (file) res/RJ.png type=PNG
      (xxxhdpi) (file) res/o-.png type=PNG
      (anydpi-v26) (file) res/BW.xml type=XML
    resource 0x7f0c0001 mipmap/other
      (xxxhdpi) (file) res/zz.png type=PNG
"""
SIGNER = "9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846"


def fake_apk(folder: Path, name: str, body: bytes = b"x") -> Path:
    path = folder / name
    with zipfile.ZipFile(path, "w") as zf:
        # ZipInfo's fixed date: the same body makes the same file, also across a tick of the clock.
        zf.writestr(zipfile.ZipInfo("classes.dex"), body)
        zf.writestr(zipfile.ZipInfo("res/o-.png"), b"\x89PNG icon")
    return path


class ParseTest(unittest.TestCase):
    def test_badging(self) -> None:
        self.assertEqual(apk.parse_badging(BADGING), ("com.kuhy.demo", 7, "1.2.3", "Demo", "res/BW.xml", 24))

    def test_badging_without_package_is_refused(self) -> None:
        with self.assertRaises(apk.ApkError):
            apk.parse_badging("application-label:'x'\n")

    def test_adaptive_icon_takes_the_densest_png_of_its_resource(self) -> None:
        self.assertEqual(apk.image_for("res/BW.xml", RESOURCES), "res/o-.png")

    def test_png_icon_is_used_as_is(self) -> None:
        self.assertEqual(apk.image_for("res/a.png", ""), "res/a.png")

    def test_godot_icon_is_a_webp(self) -> None:
        godot = """
    resource 0x7f0a0000 mipmap/icon
      () (file) res/mipmap/icon.webp
      (mdpi) (file) res/mipmap-mdpi-v4/icon.webp
      (xxxhdpi) (file) res/mipmap-xxxhdpi-v4/icon.webp
      (anydpi-v26) (file) res/mipmap-anydpi-v26/icon.xml type=XML
"""
        self.assertEqual(apk.image_for("res/mipmap-anydpi-v26/icon.xml", godot), "res/mipmap-xxxhdpi-v4/icon.webp")

    def test_no_icon(self) -> None:
        self.assertIsNone(apk.image_for(None, RESOURCES))
        self.assertIsNone(apk.image_for("res/none.xml", RESOURCES))

    def test_signer_digest(self) -> None:
        text = f"Signer #1 certificate DN: CN=kuhy\nSigner #1 certificate SHA-256 digest: {SIGNER}\n"
        self.assertEqual(apk.signer_digest(text), SIGNER)
        with self.assertRaises(apk.ApkError):
            apk.signer_digest("DOES NOT VERIFY")


class AddTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.shelf = self.tmp / "shelf"
        self.info = apk.ApkInfo("com.kuhy.demo", 7, "1.2.3", "Demo", "res/o-.png", 24)
        self.signer = SIGNER
        patches = [
            mock.patch.object(apk, "inspect", side_effect=lambda _p: self.info),
            mock.patch.object(apk, "signer", side_effect=lambda _p: self.signer),
            mock.patch.dict(os.environ, {"APP_STORE_SIGNER": SIGNER, "APP_STORE_PUBLIC_REPOS": "kuhyx/open"}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        config.repo_public.cache_clear()
        self.addCleanup(config.repo_public.cache_clear)

    def add(self, code: int, body: bytes = b"x", **kw) -> dict:
        self.info = apk.ApkInfo(self.info.package, code, self.info.version_name, "Demo", "res/o-.png", 24)
        return catalog.add(fake_apk(self.tmp, f"a{code}.apk", body), shelf=self.shelf, **kw)

    def index(self) -> dict:
        return json.loads((self.shelf / "index.json").read_text())

    def test_first_add_writes_index_apk_and_icon(self) -> None:
        entry = self.add(7, repo="kuhyx/demo", commit="abc1234", notes="first\n")
        self.assertEqual(entry["file"], "com.kuhy.demo/com.kuhy.demo-1.2.3+7.apk")
        self.assertTrue((self.shelf / entry["file"]).is_file())
        self.assertEqual((self.shelf / "com.kuhy.demo/icon.png").read_bytes(), b"\x89PNG icon")
        app = self.index()["apps"][0]
        self.assertEqual((app["name"], app["repo"], app["icon"]), ("Demo", "kuhyx/demo", "com.kuhy.demo/icon.png"))
        self.assertEqual(app["versions"][0]["notes"], "first")
        self.assertEqual(app["versions"][0]["sha256"], catalog.sha256(self.tmp / "a7.apk"))

    def test_same_file_again_is_a_no_op(self) -> None:
        self.add(7)
        self.add(7)
        self.assertEqual(len(self.index()["apps"][0]["versions"]), 1)

    def test_lower_or_equal_code_is_refused(self) -> None:
        self.add(7)
        with self.assertRaisesRegex(catalog.StoreError, "not above"):
            self.add(7, body=b"other build")
        with self.assertRaisesRegex(catalog.StoreError, "not above"):
            self.add(6)

    def test_foreign_package_is_refused(self) -> None:
        self.info = apk.ApkInfo("com.evil.game", 1, "1", "Game", None, None)
        with self.assertRaisesRegex(catalog.StoreError, "not one of kuhy's"):
            catalog.add(fake_apk(self.tmp, "e.apk"), shelf=self.shelf)

    def test_foreign_key_is_refused(self) -> None:
        self.signer = "0" * 64
        with self.assertRaisesRegex(catalog.StoreError, "not kuhy's release key"):
            self.add(7)
        self.assertFalse((self.shelf / "index.json").exists())

    def test_each_release_gets_the_next_number_and_name(self) -> None:
        got = [self.add(code) for code in (7, 8)]
        self.assertEqual([(v["version_name"], v["release"], v["built_as"]) for v in got],
                         [("0.0.1", 1, "1.2.3"), ("0.0.2", 2, "1.2.3")])  # fmt: skip
        self.assertNotEqual(got[0]["release_name"], got[1]["release_name"])
        self.assertEqual(releases.upcoming(self.shelf, "com.kuhy.demo")[:2], (3, "0.0.3"))
        catalog.remove("com.kuhy.demo", self.shelf)
        self.assertEqual(self.add(9)["version_name"], "0.0.3")

    def test_newest_three_are_kept_and_older_files_deleted(self) -> None:
        for code in (1, 2, 3, 4):
            self.add(code)
        versions = self.index()["apps"][0]["versions"]
        self.assertEqual([v["version_code"] for v in versions], [4, 3, 2])
        self.assertFalse((self.shelf / "com.kuhy.demo/com.kuhy.demo-1.2.3+1.apk").exists())
        self.assertTrue((self.shelf / "com.kuhy.demo/com.kuhy.demo-1.2.3+2.apk").exists())

    @unittest.skipIf(sys.version_info < (3, 14), "zstd came with Python 3.14")
    def test_the_newest_build_has_a_patch_from_each_older_one(self) -> None:
        from compression import zstd

        bodies = {code: os.urandom(4000) + bytes([code]) * 50 for code in (1, 2)}
        bodies[3] = bodies[2] + b"new"
        bodies[4] = bodies[2] + b"newer"
        for code, body in bodies.items():
            self.add(code, body)
        app = self.index()["apps"][0]
        newest, *older = app["versions"]
        self.assertEqual([p["from"] for p in newest["patches"]], [3, 2])
        self.assertFalse(any("patches" in v for v in older))
        want = (self.shelf / newest["file"]).read_bytes()
        for patch, base in zip(newest["patches"], older, strict=True):
            data = (self.shelf / patch["file"]).read_bytes()
            self.assertEqual(len(data), patch["size"])
            self.assertLess(patch["size"], newest["size"] / 2)
            prefix = zstd.ZstdDict((self.shelf / base["file"]).read_bytes(), is_raw=True).as_prefix
            self.assertEqual(zstd.decompress(data, zstd_dict=prefix), want)
        kept = {p.name for p in (self.shelf / "com.kuhy.demo").glob("*.zst")}
        self.assertEqual(kept, {Path(p["file"]).name for p in newest["patches"]})

    @unittest.skipIf(sys.version_info < (3, 14), "zstd came with Python 3.14")
    def test_patches_move_with_the_app(self) -> None:
        body = os.urandom(4000)
        self.add(7, body, repo="kuhyx/later", private_inputs=[])
        self.add(8, body + b"new", repo="kuhyx/later", private_inputs=[])
        with mock.patch.dict(os.environ, {"APP_STORE_PUBLIC_REPOS": "kuhyx/later"}):
            catalog.sync(self.shelf)
        (patch,) = self.public_index()["apps"][0]["versions"][0]["patches"]
        self.assertTrue(patch["file"].startswith("public/com.kuhy.demo/"))
        self.assertTrue((self.shelf / patch["file"]).is_file())
        self.assertFalse((self.shelf / "com.kuhy.demo").exists())

    def test_a_build_with_nothing_in_common_gets_no_patch(self) -> None:
        self.add(1, os.urandom(4000))
        self.assertEqual(self.add(2, os.urandom(4000))["patches"], [])

    def public_index(self) -> dict:
        return json.loads((self.shelf / "public/index.json").read_text())

    def test_public_repo_with_nothing_private_goes_on_the_public_shelf(self) -> None:
        entry = self.add(7, repo="kuhyx/open", private_inputs=[])
        self.assertEqual(entry["file"], "public/com.kuhy.demo/com.kuhy.demo-1.2.3+7.apk")
        self.assertTrue((self.shelf / entry["file"]).is_file())
        self.assertFalse((self.shelf / "com.kuhy.demo").exists())
        app = self.public_index()["apps"][0]
        self.assertEqual((app["public"], app["icon"]), (True, "public/com.kuhy.demo/icon.png"))
        self.assertEqual(self.index()["apps"][0]["versions"][0]["file"], entry["file"])

    def test_each_list_is_also_written_packed(self) -> None:
        self.add(7, repo="kuhyx/open", private_inputs=[])
        for name in ("index.json", "public/index.json"):
            with self.subTest(name):
                plain = (self.shelf / name).read_bytes()
                self.assertEqual(gzip.decompress((self.shelf / f"{name}.gz").read_bytes()), plain)

    def test_private_repo_unknown_or_secret_inputs_stay_private(self) -> None:
        for kw in ({"repo": "kuhyx/closed", "private_inputs": []}, {"repo": "kuhyx/open"},
                   {"repo": "kuhyx/open", "private_inputs": ["lib/config/firebase_local.dart"]}):  # fmt: skip
            with self.subTest(**kw):
                catalog.remove("com.kuhy.demo", self.shelf)
                entry = self.add(7, **kw)
                self.assertEqual(entry["file"], "com.kuhy.demo/com.kuhy.demo-1.2.3+7.apk")
                self.assertEqual(self.public_index()["apps"], [])
                self.assertEqual({p.name for p in (self.shelf / "public").iterdir()}, {"index.json", "index.json.gz"})

    def test_a_secret_build_moves_the_app_and_its_older_builds_back_behind_the_login(self) -> None:
        self.add(7, repo="kuhyx/open", private_inputs=[])
        entry = self.add(8, repo="kuhyx/open", private_inputs=["--dart-define STORE_PASS"])
        versions = self.index()["apps"][0]["versions"]
        self.assertEqual([v["file"].split("/")[0] for v in versions], ["com.kuhy.demo", "com.kuhy.demo"])
        self.assertEqual(entry["private_inputs"], ["--dart-define STORE_PASS"])
        self.assertTrue(all((self.shelf / v["file"]).is_file() for v in versions))
        self.assertFalse((self.shelf / "public/com.kuhy.demo").exists())
        self.assertEqual(self.public_index()["apps"], [])

    def test_sync_moves_an_app_when_its_repo_turns_public(self) -> None:
        self.add(7, repo="kuhyx/later", private_inputs=[])
        self.assertEqual(catalog.sync(self.shelf), [])
        with mock.patch.dict(os.environ, {"APP_STORE_PUBLIC_REPOS": "kuhyx/later"}):
            self.assertEqual(catalog.sync(self.shelf), ["com.kuhy.demo: public"])
        app = self.public_index()["apps"][0]
        self.assertTrue((self.shelf / app["versions"][0]["file"]).is_file())
        self.assertTrue((self.shelf / app["icon"]).is_file())
        self.assertFalse((self.shelf / "com.kuhy.demo").exists())
        self.assertTrue(catalog.remove("com.kuhy.demo", self.shelf))
        self.assertFalse((self.shelf / "public/com.kuhy.demo").exists())

    def test_latest_code_and_remove(self) -> None:
        self.assertEqual(catalog.latest_code(self.shelf, "com.kuhy.demo"), 0)
        self.add(9)
        self.assertEqual(catalog.latest_code(self.shelf, "com.kuhy.demo"), 9)
        self.assertTrue(catalog.remove("com.kuhy.demo", self.shelf))
        self.assertFalse((self.shelf / "com.kuhy.demo").exists())
        self.assertEqual(self.index()["apps"], [])
        self.assertFalse(catalog.remove("com.kuhy.demo", self.shelf))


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
