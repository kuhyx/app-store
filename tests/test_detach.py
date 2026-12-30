"""A detached release gets the caller's store settings, but not the wait limit of the caller's own tool call."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import cli


class DetachTest(unittest.TestCase):
    def test_the_build_lock_wait_limit_stays_behind(self) -> None:
        env = {"TODOIMPL_BUILD_CAP": "40", "TODOIMPL_RUN": "abc-0", "APP_STORE_DIR": "/shelf"}
        done = subprocess.CompletedProcess([], 0, "", "")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(cli, "STATE", Path(tmp)),
            mock.patch.dict(os.environ, env),
            mock.patch.object(cli, "_say"),
            mock.patch.object(cli.subprocess, "run", return_value=done) as run,
        ):
            self.assertEqual(cli._detach(Path(tmp), argparse.Namespace(abi="android-arm64", package="")), 0)
        cmd = run.call_args.args[0]
        self.assertIn("--setenv=TODOIMPL_RUN=abc-0", cmd)
        self.assertIn("--setenv=APP_STORE_DIR=/shelf", cmd)
        self.assertEqual([a for a in cmd if "TODOIMPL_BUILD_CAP" in a], [])
        # behind the windows, level with the board's builds: in capped.slice (weight 1) any other work stopped it
        self.assertIn("--slice=todoimpl.slice", cmd)
        self.assertEqual([a for a in cmd if "Nice" in a or "IOScheduling" in a], [])

    def test_two_releases_in_one_second_get_two_units(self) -> None:
        """Most apps live in a folder named `app`: the second release of that second did not start (2026-12-30)."""
        done = subprocess.CompletedProcess([], 0, "", "")
        units = []
        for pid in (101, 102):
            with (
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.object(cli, "STATE", Path(tmp)),
                mock.patch.object(cli, "_say"),
                mock.patch.object(cli.time, "strftime", return_value="20261230193531"),
                mock.patch.object(cli.os, "getpid", return_value=pid),
                mock.patch.object(cli.subprocess, "run", return_value=done) as run,
            ):
                cli._detach(Path(tmp), argparse.Namespace(abi="android-arm64", package=""), slug="app")
            units.append(next(a for a in run.call_args.args[0] if a.startswith("--unit=")))
        self.assertNotEqual(units[0], units[1])


if __name__ == "__main__":
    unittest.main()
