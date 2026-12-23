"""Release numbers and names (shelf/releases.py)."""

from __future__ import annotations

import json
import unittest

from shelf import releases


class ReleasesTest(unittest.TestCase):
    def test_every_release_changes_a_digit(self) -> None:
        self.assertEqual([releases.version(n) for n in (1, 10, 128, 1000)], ["0.0.1", "0.1.0", "1.2.8", "10.0.0"])
        self.assertEqual(len({releases.version(n) for n in range(1, 3000)}), 2999)
        with self.assertRaises(ValueError):
            releases.version(0)

    def test_a_list_never_runs_out(self) -> None:
        size = len(releases.names("mountains"))
        got = [releases.name("mountains", n) for n in (1, size + 1, 3 * size + 2)]
        self.assertEqual(got, ["Everest", "Everest II", "K2 IV"])

    def test_a_number_finds_its_entry(self) -> None:
        self.assertEqual(releases.name("asteroids", 128), "Nemesis")
        self.assertEqual(releases.name("elements", 26), "Iron")
        self.assertEqual(releases.name("popes", 264), "Jan Paweł II")

    def test_every_app_has_its_own_list_and_no_name_repeats(self) -> None:
        lists = list(releases.assigned().values())
        self.assertEqual(len(lists), len(set(lists)))
        files = {path.stem for path in releases.NAMES.glob("*.txt")}
        self.assertLessEqual(set(lists), files)
        self.assertGreaterEqual(len(files - set(lists)), 5, "add spare lists: a new app takes one")
        for series in files:
            entries = [entry.casefold() for entry in releases.names(series)]
            self.assertEqual(len(entries), len(set(entries)), series)
            self.assertLessEqual(max(map(len, entries)), 34, series)

    def test_a_new_app_takes_a_free_list_and_keeps_it(self) -> None:
        ledger: dict = {}
        first = releases.record(ledger, "com.kuhy.new_a", code=5, commit="a", at="t", was="1.0.0")
        releases.record(ledger, "com.kuhy.new_b", code=5, commit="b", at="t", was="1.0.0")
        second = releases.record(ledger, "com.kuhy.new_a", code=9, commit="c", at="t", was="1.0.0")
        self.assertEqual((first["version_name"], second["version_name"]), ("0.0.1", "0.0.2"))
        self.assertNotEqual(ledger["com.kuhy.new_a"]["series"], ledger["com.kuhy.new_b"]["series"])
        self.assertNotIn(ledger["com.kuhy.new_a"]["series"], releases.assigned().values())
        self.assertNotEqual(first["release_name"], second["release_name"])
        json.dumps(ledger)


if __name__ == "__main__":
    unittest.main()
