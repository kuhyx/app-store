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

from shelf import build, turns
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

    def shelve(self, commit: str) -> dict:
        entry = {"commit": commit, "version_name": "0.0.1", "version_code": 1}
        (self.shelf / "index.json").write_text(json.dumps({"schema": 1, "apps": [{"package": APP, "versions": [entry]}]}))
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
            with turns.app_turn(APP, self.one, log):
                other.start()
                self.assertTrue(waiting.wait(20))
                self.shelve(git(self.one, "rev-parse", "--short", "HEAD"))
            other.join(20)
        self.assertEqual(self.built, [])
        self.assertEqual(got[0]["version_code"], 1)
        self.assertRegex(said[0], rf"{APP} is being released by card aaaa-0 from {self.one} since .*: waiting")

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
