"""`store.sh next`: the version of an APK built outside the store."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import cli, releases


class NextTest(unittest.TestCase):
    def test_it_names_the_next_release_and_takes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, shelf = Path(tmp) / "demo", Path(tmp) / "shelf"
            shelf.mkdir()
            git = ["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "core.hooksPath=/dev/null"]
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            for subject in ("First", "Second"):
                subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", subject], cwd=repo, check=True)
            env = {"APP_STORE_SHELF": str(shelf), "XDG_STATE_HOME": tmp}
            said = io.StringIO()
            # An app of its own, with its own list: a real one broke this test the day it was retired (c3d38af3).
            lists = mock.patch.object(releases, "assigned", lambda: {"com.kuhy.demo": "yokai"})
            with lists, mock.patch.dict(os.environ, env), contextlib.redirect_stdout(said):
                self.assertEqual(cli.main(["next", "com.kuhy.demo", "--repo", str(repo)]), 0)
            plan = json.loads(said.getvalue())
            self.assertEqual((plan["version_code"], plan["version_name"], plan["release_name"]), (2, "0.0.1", "Abura-akago"))
            self.assertEqual((plan["repo"], plan["notes"]), ("demo", "Second\nFirst"))
            self.assertRegex(plan["commit"], "^[0-9a-f]{7,}$")
            self.assertEqual(list(shelf.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
