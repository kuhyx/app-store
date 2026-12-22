"""Store builds take turns: they share the Flutter SDK's own Gradle plugin."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from unittest import mock

from shelf import build


class BuildTurnTest(unittest.TestCase):
    def test_a_second_build_waits_for_the_first(self) -> None:
        events: list[str] = []
        waiting = threading.Event()

        def second() -> None:
            with build.build_turn(lambda _msg: waiting.set()):
                events.append("second")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
            other = threading.Thread(target=second)
            with build.build_turn(events.append):
                other.start()
                self.assertTrue(waiting.wait(10))
                events.append("first")
            other.join(10)
        self.assertEqual(events, ["first", "second"])
