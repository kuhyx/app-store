"""Godot games on the shelf: the preset's stamp, how a game is found, the exporter chosen, the repacked APK."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from shelf import build, config, fleet, godot

PRESETS = """[preset.0]

name="Web"
platform="Web"

[preset.0.options]

version/code=9

[preset.1]

name="Android"
platform="Android"

[preset.1.options]

version/code=1
version/name=""
package/unique_name="com.kuhy.game"

[preset.2]

name="Linux"
platform="Linux"

[preset.2.options]

x=1
"""


def make_game(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "project.godot").write_text('[application]\nconfig/name="Game"\n')
    (folder / "export_presets.cfg").write_text(PRESETS)
    return folder


def manifest(value: int) -> bytes:
    """A binary manifest's two parts the shelf reads: a UTF-8 string pool and one boolean attribute."""
    strings = b"\x01\x01a\x00" + bytes([17, 17]) + b"extractNativeLibs\x00"
    pool = struct.pack("<HHIIIIII", 1, 28, 0, 2, 0, 0x100, 36, 0) + struct.pack("<II", 0, 4) + strings
    return struct.pack("<HHI", 3, 8, 0) + pool + struct.pack("<iiiHBBI", 0, 1, -1, 8, 0, 0x12, value)


class GodotTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "src"
        self.game = make_game(self.src / "repo/game")
        subprocess.run(["git", "init", "-q", str(self.src / "repo")], check=True)

    def test_a_game_is_found_with_its_package(self) -> None:
        self.assertEqual(build.find_app_dir(self.src / "repo"), self.game)
        self.assertEqual(build.application_ids(self.game), ["com.kuhy.game"])
        self.assertEqual([t.package for t in fleet.discover(self.src)], ["com.kuhy.game"])

    def test_a_game_with_no_android_preset_is_not_an_app(self) -> None:
        (self.game / "export_presets.cfg").write_text(PRESETS.replace('platform="Android"', 'platform="macOS"'))
        self.assertFalse(build.is_app(self.game))
        self.assertEqual(fleet.discover(self.src), [])

    def test_an_app_that_another_one_holds_is_left_out(self) -> None:
        with mock.patch.dict(fleet.MERGED, {"com.kuhy.game": "com.kuhy.both"}):
            self.assertEqual(fleet.discover(self.src), [])

    def test_an_app_kept_off_his_phone_is_left_out(self) -> None:
        with mock.patch.object(fleet, "KEPT_OFF", {"com.kuhy.game"}):
            self.assertEqual(fleet.discover(self.src), [])

    def test_a_retired_app_is_left_out_and_its_release_is_refused_before_the_build(self) -> None:
        with mock.patch.dict(config.RETIRED, {"com.kuhy.game": ""}):
            self.assertEqual(fleet.discover(self.src), [])
            with self.assertRaisesRegex(build.BuildError, "com.kuhy.game is retired"):
                build.plan(self.game, self.src)

    def test_the_stamp_touches_the_android_preset_only_and_goes_away(self) -> None:
        path = self.game / "export_presets.cfg"
        with self.assertRaises(RuntimeError), godot.stamped(self.game, "com.kuhy.game", "1.2.0", 57):
            text = path.read_text()
            self.assertIn('version/code=57\nversion/name="1.2.0"\npackage/unique_name="com.kuhy.game"', text)
            self.assertEqual(text.count("version/code="), 2)
            self.assertIn("version/code=9\n", text)
            raise RuntimeError
        self.assertEqual(path.read_text(), PRESETS)

    def test_the_stamp_leaves_the_checkout_clean_for_git(self) -> None:
        def git(*args: str) -> str:
            cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *args]
            return subprocess.run(cmd, cwd=self.game, check=True, capture_output=True, text=True).stdout

        git("add", ".")
        git("commit", "-qm", "game")
        with godot.stamped(self.game, "com.kuhy.game", "1.2.0", 57):
            git("diff", "--quiet", "HEAD")
        self.assertEqual(git("status", "--porcelain"), "")
        (self.game / "export_presets.cfg").write_text("changed")
        self.assertIn("export_presets.cfg", git("status", "--porcelain"))

    def test_the_repos_own_exporter_is_used_when_it_knows_android(self) -> None:
        root = self.src / "repo"
        self.assertEqual(godot.commands(self.game, root, "com.kuhy.game", self.tmp)[-1][-3:], ["--export-release", "Android", f"{self.tmp}/game.apk"])
        own = root / "tools/export_build.sh"
        own.parent.mkdir()
        own.write_text("case $1 in\n  --web) ;;\nesac\n")
        self.assertEqual(len(godot.commands(self.game, root, "com.kuhy.game", self.tmp)), 2)
        own.write_text("case $1 in\n  --android) ;;\nesac\n")
        self.assertEqual(godot.commands(self.game, root, "com.kuhy.game", self.tmp), [[str(own), "--android", str(self.tmp)]])

    def test_a_worktree_gets_the_games_linked_art(self) -> None:
        root = self.src / "repo"
        git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
        (root / ".gitignore").write_text("assets\n")
        (self.tmp / "art").mkdir()
        (self.game / "assets").symlink_to(self.tmp / "art")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "x", "--no-verify"], check=True)
        subprocess.run([*git, "worktree", "add", "-q", "--detach", str(self.tmp / "wt")], check=True)
        app = self.tmp / "wt/game"
        p = build.Plan(app, self.tmp / "wt", "com.kuhy.game", "1.0.0", 1, "kuhyx/repo", "abc")
        self.assertEqual(build.carry(p), [app / "assets"])
        self.assertEqual((app / "assets").resolve(), (self.tmp / "art").resolve())
        self.assertEqual(build.private_inputs(p), ["assets"])

    def test_the_repacked_apk_keeps_one_uncompressed_engine(self) -> None:
        src, dst = self.tmp / "a.apk", self.tmp / "b.apk"
        with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, body in (("AndroidManifest.xml", manifest(1)), ("lib/arm64-v8a/x.so", b"e" * 9999), ("META-INF/A.RSA", b"s")):
                zf.writestr(name, body)
        props = self.tmp / "key.properties"
        props.write_text("storeFile=/k.jks\nstorePassword=hunter2\nkeyAlias=kuhy\nkeyPassword=hunter3\n")
        seen: list[list[str]] = []

        def tool(cmd: list[str], env: dict[str, str] | None = None) -> None:
            seen.append(cmd)
            old, new = (cmd[-2], cmd[-1]) if "zipalign" in cmd[0] else (cmd[-1], cmd[-2])
            Path(new).write_bytes(Path(old).read_bytes())

        with mock.patch.object(godot, "_tool", tool), mock.patch.dict(os.environ, {"APP_STORE_KEY_PROPS": str(props)}):
            godot.repack(src, dst)
            with mock.patch.object(godot, "MAX_APK", src.stat().st_size):  # over it only with the engine stored
                small = self.tmp / "c.apk"
                godot.repack(src, small)
        with zipfile.ZipFile(small) as zf:
            self.assertEqual(zf.read("AndroidManifest.xml"), manifest(1))
            self.assertEqual(zf.getinfo("lib/arm64-v8a/x.so").compress_type, zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(dst) as zf:
            self.assertEqual(zf.namelist(), ["AndroidManifest.xml", "lib/arm64-v8a/x.so"])
            self.assertEqual(zf.read("AndroidManifest.xml"), manifest(0))
            self.assertEqual(zf.getinfo("lib/arm64-v8a/x.so").compress_type, zipfile.ZIP_STORED)
        self.assertNotIn("hunter", " ".join(arg for cmd in seen for arg in cmd))

    def test_a_repo_with_two_games_builds_the_one_named(self) -> None:
        two = "com.kuhy.game.two"
        start, end = godot.android_presets(self.game)[0]
        second = PRESETS[start:end].replace("com.kuhy.game", two).replace('name="Android"', 'name="Two"', 1)
        second = second.replace(second.split("]")[0], "[preset.7", 1).replace(second.split(".options]")[0].rsplit("[", 1)[1], "preset.7")
        path = self.game / "export_presets.cfg"
        path.write_text(PRESETS.rstrip("\n") + "\n\n" + second)
        self.assertEqual(godot.packages(self.game), ["com.kuhy.game", two])
        self.assertEqual([t.package for t in fleet.discover(self.src)], ["com.kuhy.game", two])
        with self.assertRaisesRegex(build.BuildError, "name one of them"):
            build.plan(self.src / "repo", self.tmp)
        root = self.src / "repo"
        self.assertEqual(godot.commands(self.game, root, two, self.tmp)[-1][-2], "Two")
        with godot.stamped(self.game, two, "1.2.0", 57):
            text = path.read_text()
            self.assertLess(text.index('name="Two"'), text.index("version/code=57"))
        own = root / "tools/export_build.sh"
        own.parent.mkdir()
        own.write_text("case $1 in\n  --android) ;;\nesac\n")
        self.assertEqual(godot.commands(self.game, root, two, self.tmp), [[str(own), "--android", str(self.tmp), two]])

    def test_herosi_is_one_of_kuhys(self) -> None:
        self.assertTrue("io.itch.kuhyx.herosi".startswith(config.PREFIXES))
        self.assertFalse("io.itch.someone.game".startswith(config.PREFIXES))


if __name__ == "__main__":
    unittest.main()
