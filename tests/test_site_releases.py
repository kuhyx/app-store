"""The browser store's list comes from public release files only."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import site_releases as site
from shelf import releases


def release(tag, *assets, draft=False, body="", published="2026-12-20T00:00:00Z"):
    return {
        "tag_name": tag,
        "draft": draft,
        "body": body,
        "published_at": published,
        "assets": [{"name": a, "size": 7, "browser_download_url": f"https://example.org/{a}"} for a in assets],
    }


class SiteReleasesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shelf = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"APP_STORE_SHELF": tmp.name})  # never kuhy's own shelf
        env.start()
        self.addCleanup(env.stop)

    def test_a_release_is_called_as_on_the_phone(self):
        apps = [{"package": "com.kuhy.workout_app", "repo": "kuhyx/screen-locker", "versions": []}]
        (self.shelf / "index.json").write_text(json.dumps({"schema": 1, "apps": apps}))
        ledger: dict = {}
        releases.record(ledger, "com.kuhy.workout_app", code=5, commit="a" * 7, at="t", was="1.0.0")
        releases.save(self.shelf, ledger)
        published = [
            release("v1.0.0-build.9", "w-build.9.apk", published="2026-12-22T00:00:00Z") | {"target_commitish": "b" * 40},
            release("v1.0.0-build.7", "w-build.7.apk", published="2026-12-21T00:00:00Z") | {"target_commitish": "a" * 40},
        ]
        for _ in range(2):  # the second build of the page takes no new number
            got = site.app("screen-locker", published)["versions"]
            self.assertEqual(
                [(v["version_name"], v["release_name"], v["version_code"]) for v in got],
                [("0.0.2", "K2", 9), ("0.0.1", "Everest", 7)],
            )
        self.assertEqual(len(releases.load(self.shelf)["com.kuhy.workout_app"]["releases"]), 2)
        twice = [*published, published[0] | {"tag_name": "v1.0.0"}]
        self.assertEqual(len(site.app("screen-locker", twice)["versions"]), 2)
        self.assertNotIn("release_name", site.app("no-app", published)["versions"][0])

    def test_app_takes_apks_of_published_releases(self):
        entry = site.app(
            "diet-guard",
            [
                release("v1.0.244", "diet-guard-1.0.244-build.341.apk", body="# h\nShort.\nThe private one.\n"),
                release("v2.0.0", "x.apk", draft=True),
                release("v3.0.0", "tool.tar.gz"),
            ],
        )
        self.assertEqual(entry["name"], "Diet Guard")
        self.assertEqual(len(entry["versions"]), 1)
        got = entry["versions"][0]
        self.assertEqual((got["version_name"], got["version_code"], got["notes"]), ("1.0.244", 341, "Short."))

    def test_apps_that_share_a_repo_are_not_mixed_into_one(self):
        self.assertIsNone(site.app("foss-phone-suite", [release("clock-v1.0.0-build.65", "clock-1.0.0-build.65.apk")]))
        self.assertIsNotNone(site.app("cs2-coach", [release("app-v0.1.6", "a.apk")]))

    def test_version_numbers_without_a_build(self):
        got = site.version(release("app-v0.1.6"), release("", "a.apk")["assets"][0])
        self.assertEqual((got["version_name"], got["version_code"]), ("0.1.6", 6))

    def test_notes_leave_out_addresses_and_paths(self):
        body = "Kept.\nAt x.duckdns.org now.\nOn 192.168.0.2.\nIn /home/a/b."
        got = site.version(release("v1", body=body), release("", "a.apk")["assets"][0])
        self.assertEqual(got["notes"], "Kept.")

    def test_no_apk_no_entry_and_titles(self):
        self.assertIsNone(site.app("artgate-gen", [release("v1", "a.whl")]))
        self.assertEqual(site.title("todoImplementer"), "Todo Implementer")
        self.assertEqual(site.title("cs2-coach"), "CS2 Coach")

    def test_main_writes_only_listed_public_repos(self):
        calls = []

        def gh(*args):
            calls.append(args)
            if args[0] == "repo":
                self.assertIn("public", args)
                return b'[{"name":"app-store"}]'
            if "releases" in args[-1]:
                return json.dumps([release("v1.0.0+5", "app-store.apk")]).encode()
            if "trees" in args[-1]:
                return json.dumps({"tree": [{"path": "app/android/app/src/main/" + site.ICON}]}).encode()
            return b"png"

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(site, "gh", gh):
            site.main(Path(tmp))
            apps = json.loads((Path(tmp) / "releases.json").read_text())["apps"]
            self.assertEqual((Path(tmp) / "icons/app-store.png").read_bytes(), b"png")
        self.assertEqual(apps[0]["package"], "com.kuhy.app_store")
        self.assertEqual(apps[0]["versions"][0]["version_code"], 5)
