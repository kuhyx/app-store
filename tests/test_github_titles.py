"""GitHub releases carry the version and name the phone shows."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import github_titles as titles
from scripts import site_releases as site
from shelf import releases
from tests.test_site_releases import release

WORKOUT = "com.kuhy.workout_app"


def published(tag, commit, day, name=None):
    apk = f"w-{tag.rpartition('-')[2]}.apk"
    out = release(tag, apk, published=f"2026-12-{day}T00:00:00Z")
    return out | {"target_commitish": commit, "name": name or tag, "id": int(day)}


class GithubTitlesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shelf = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"APP_STORE_SHELF": tmp.name})  # never kuhy's own shelf
        env.start()
        self.addCleanup(env.stop)
        apps = [
            {"package": WORKOUT, "repo": "kuhyx/screen-locker", "versions": []},
            {"package": "com.kadonoakari.game", "repo": "somebody/game", "versions": []},
            {"package": "com.kuhy.calculator", "repo": "kuhyx/suite", "versions": []},
            {"package": "com.kuhy.camera", "repo": "kuhyx/suite", "versions": []},
        ]
        (self.shelf / "index.json").write_text(json.dumps({"schema": 1, "apps": apps}))

    def wanted(self, repo, *found):
        return {r["tag_name"]: title for _, r, title in titles.wanted(repo, list(found), self.shelf)}

    def test_titles_what_is_named_otherwise(self):
        old, new = published("v1.0.0-build.7", "a" * 40, "20"), published("v1.0.0-build.9", "b" * 40, "21")
        self.assertEqual(
            self.wanted("screen-locker", new, old, release("offline-1", "data.zip")),
            {"v1.0.0-build.7": "0.0.1 Everest (7)", "v1.0.0-build.9": "0.0.2 K2 (9)"},
        )
        titled = old | {"name": "0.0.1 Everest (7)"}
        self.assertEqual(self.wanted("screen-locker", new, titled).keys(), {"v1.0.0-build.9"})
        no_build = published("app-v1.0.0", "a" * 40, "20")
        self.assertEqual(self.wanted("screen-locker", no_build), {"app-v1.0.0": "0.0.1 Everest"})

    def test_a_tag_on_a_branch_is_its_commits_release(self):
        # Another app knows the same tag; this app still asks for the commit.
        ledger: dict = {}
        releases.record(ledger, "com.kuhy.calculator", code=None, commit="c" * 40, at="t", was="1")
        ledger["com.kuhy.calculator"]["releases"][0]["tag"] = "v1.2.0+6"
        releases.save(self.shelf, ledger)
        build = published("v1.2.0-build.176", "a" * 40, "08")
        later = published("v1.2.1-build.178", "b" * 40, "10")
        self.wanted("screen-locker", build, later)
        with mock.patch.object(site, "gh", return_value=json.dumps({"sha": "a" * 40}).encode()) as gh:
            got = self.wanted("screen-locker", published("v1.2.0+6", "main", "09"))
        self.assertEqual(got, {"v1.2.0+6": "0.0.1 Everest (6)"})
        gh.assert_called_once_with("api", "repos/kuhyx/screen-locker/commits/v1.2.0%2B6")
        self.assertEqual(len(releases.load(self.shelf)[WORKOUT]["releases"]), 2)

    def test_only_kuhys_repos_with_one_app(self):
        self.assertEqual(titles.repos(self.shelf), ["screen-locker", "suite"])
        self.assertEqual(self.wanted("suite", published("v1.0.0-build.7", "a" * 40, "20")), {})

    def test_a_run_edits_the_newest_up_to_its_limit(self):
        pages = [[published("v1.0.0-build.7", "a" * 40, "20"), published("v1.0.0-build.9", "b" * 40, "21")]]
        with (
            mock.patch.object(site, "gh", return_value=json.dumps(pages).encode()) as gh,
            mock.patch.object(titles, "PAUSE", 0),
            mock.patch("sys.argv", ["x", "--limit", "1", "--repo", "screen-locker"]),
            mock.patch("builtins.print"),
        ):
            self.assertEqual(titles.main(), 0)
        edits = [c.args for c in gh.call_args_list if "PATCH" in c.args]
        path = "repos/kuhyx/screen-locker/releases/21"
        self.assertEqual(edits, [("api", "-X", "PATCH", path, "-f", "name=0.0.2 K2 (9)")])


if __name__ == "__main__":
    unittest.main()
