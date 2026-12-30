"""Two sessions release one app: turns, no second build of the same code, no older code over newer."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from shelf import build, releases, turns
from shelf.errors import BuildError

APP = "com.kuhy.demo"
GIT = ["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "core.hooksPath=/dev/null"]


def git(cwd: Path, *args: str) -> str:
    return subprocess.run([*GIT, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class TurnsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.shelf = self.tmp / "shelf"
        self.shelf.mkdir()
        env = {"XDG_STATE_HOME": tmp.name, "TODOIMPL_CARD": "aaaa-0", "GIT_CONFIG_GLOBAL": "/dev/null"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        origin = self.tmp / "origin"
        subprocess.run(["git", "init", "-q", "-b", "main", str(origin)], check=True)
        gradle = origin / "android/app/build.gradle"
        gradle.parent.mkdir(parents=True)
        gradle.write_text(f'applicationId "{APP}"\n')
        (origin / "pubspec.yaml").write_text("name: demo\n")
        git(origin, "add", ".")
        git(origin, "commit", "-q", "-m", "First")
        self.origin = origin
        self.one, self.two = self.clone("one"), self.clone("two")
        self.built: list[str] = []

    def clone(self, name: str) -> Path:
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.tmp / name)], check=True)
        return self.tmp / name

    def commit(self, repo: Path, subject: str) -> str:
        git(repo, "commit", "-q", "--allow-empty", "-m", subject)
        return git(repo, "rev-parse", "--short", "HEAD")

    def shelve(self, commit: str, code: int = 1) -> dict:
        entry = {"commit": commit, "version_name": "0.0.1", "version_code": code}
        new = self.shelf / "new.json"  # in one step, as the store does: a release beside it reads the index
        new.write_text(json.dumps({"schema": 1, "apps": [{"package": APP, "versions": [entry]}]}))
        new.replace(self.shelf / "index.json")
        return entry

    def fake_build(self, p: build.Plan, _abi: str, _shelf: Path, _log) -> dict:
        self.built.append(p.commit)
        return self.shelve(p.commit)

    def release(self, path: Path, log=lambda _msg: None) -> dict:
        with mock.patch.object(build, "_build", self.fake_build):
            return build.release(path, shelf=self.shelf, log=log)

    def test_the_second_session_waits_and_takes_the_build_of_the_same_code(self) -> None:
        said: list[str] = []
        waiting = threading.Event()

        def log(msg: str) -> None:
            said.append(msg)
            waiting.set()

        got: list[dict] = []
        with mock.patch.object(build, "_build", self.fake_build):
            other = threading.Thread(target=lambda: got.append(build.release(self.two, shelf=self.shelf, log=log)))
            with turns.app_turn(APP, self.one, log) as turn:
                same = git(self.one, "rev-parse", "--short", "HEAD")
                turn.say(commit=same, code=1)
                other.start()
                self.assertTrue(waiting.wait(20))
                self.shelve(same)
            other.join(20)
        self.assertEqual(self.built, [])
        self.assertEqual(got[0]["version_code"], 1)
        self.assertRegex(said[0], rf"{APP} is being released by card aaaa-0 from {self.one} since .*: waiting")

    def behind(self, holder: dict, during) -> tuple[list[dict], list[str]]:
        """Release `two` while `one` holds the turn and says `holder`; `during` runs once two's APK is built."""
        said: list[str] = []
        got: list[dict] = []
        made = threading.Event()

        def fake_flutter(p: build.Plan, _abi: str, _log) -> Path:
            self.built.append(f"{p.version}+{p.build_number}")
            made.set()
            return self.tmp / "app.apk"

        def fake_add(_apk: Path, *, commit: str, **_more) -> dict:
            return {"commit": commit, "added": self.built[-1]}

        with (
            mock.patch.object(build, "flutter", fake_flutter),
            mock.patch.object(build.catalog, "add", fake_add),
            mock.patch.object(turns, "PLANS_S", 1),
        ):
            other = threading.Thread(target=lambda: got.append(build.release(self.two, shelf=self.shelf, log=said.append)))
            with turns.app_turn(APP, self.one, said.append) as turn:
                turn.say(**holder)
                other.start()
                self.assertTrue(made.wait(20))
                self.assertEqual(got, [], "it went on the shelf before its turn")
                during()
            other.join(20)
        return got, said

    def ledger(self, code: int) -> None:
        self.shelve("0000000", code)
        done = {"n": 1, "code": code, "commit": None, "at": "", "was": ""}
        ledger = {APP: {"series": releases.series_for(APP, {}), "releases": [done]}}
        (self.shelf / releases.LEDGER).write_text(json.dumps(ledger))

    def test_the_next_in_line_builds_while_it_waits_and_only_shelves_in_its_turn(self) -> None:
        self.commit(self.two, "Newer")
        got, said = self.behind({"commit": "0000000", "code": 7}, lambda: self.ledger(7))
        self.assertEqual(self.built, ["0.0.2+8"])
        self.assertEqual(got[0]["added"], "0.0.2+8")
        self.assertIn("building meanwhile, as the release behind that one", said)

    def test_it_builds_again_when_the_release_before_it_failed(self) -> None:
        self.commit(self.two, "Newer")
        got, said = self.behind({"commit": "0000000", "code": 7}, lambda: None)
        self.assertEqual(self.built, ["0.0.2+8", "0.0.1+2"])
        self.assertEqual(got[0]["added"], "0.0.1+2")
        self.assertIn("built meanwhile as 0.0.2+8, but the shelf is elsewhere: again", said)

    def test_one_checkout_never_holds_two_builds(self) -> None:
        newest = self.commit(self.two, "Newer")
        beside = {"path": str(self.one), "commit": "0000000", "code": 7}
        self.assertIsNotNone(build._behind(beside, self.two, APP, self.shelf))
        self.assertIsNone(build._behind({**beside, "path": str(self.two)}, self.two, APP, self.shelf))
        self.assertIsNone(build._behind({**beside, "commit": newest}, self.two, APP, self.shelf))
        (self.two / "pubspec.yaml").write_text("name: other\n")
        self.assertIsNone(build._behind(beside, self.two, APP, self.shelf))

    def test_a_release_on_its_own_builds_the_same_commit_again(self) -> None:
        self.release(self.one)
        self.release(self.one)
        self.assertEqual(len(self.built), 2)

    def test_older_code_does_not_replace_a_newer_build_that_was_pushed(self) -> None:
        self.release(self.one)
        newer = self.commit(self.one, "Second")
        git(self.one, "push", "-q", "origin", "HEAD:refs/heads/landing")
        git(self.origin, "merge", "-q", "--ff-only", "landing")
        self.release(self.one)
        self.commit(self.two, "Other work")
        with self.assertRaisesRegex(BuildError, f"from {newer}, and this checkout lacks that commit"):
            self.release(self.two)
        git(self.two, "pull", "-q", "--rebase", "origin", "main")
        self.release(self.two)
        self.assertEqual(len(self.built), 3)

    def test_a_build_from_a_branch_that_never_landed_blocks_nobody(self) -> None:
        self.commit(self.one, "Tried and dropped")
        self.release(self.one)
        self.release(self.two)
        self.assertEqual(len(self.built), 2)


if __name__ == "__main__":
    unittest.main()
