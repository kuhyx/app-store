"""An app that draws its own parts is not built: `shelf/looks.py`."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import looks
from shelf.errors import BuildError


class LooksTest(unittest.TestCase):
    def test_a_repo_with_looks_of_its_own_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check, repo, said = Path(tmp) / "looks.py", Path(tmp) / "demo", []
            with mock.patch.dict(os.environ, {"APP_STORE_LOOKS": str(check)}):
                looks.refuse(repo, said.append)
                self.assertIn("no look check", said[0])
                check.write_text(f"import sys; assert sys.argv[1:] == ['--repo', {str(repo)!r}]")
                looks.refuse(repo, said.append)
                check.write_text("raise SystemExit('demo: 1 looks of its own')")
                with self.assertRaisesRegex(BuildError, "1 looks of its own"):
                    looks.refuse(repo, said.append)
            self.assertEqual(len(said), 1)


if __name__ == "__main__":
    unittest.main()
