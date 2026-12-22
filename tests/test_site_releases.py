"""The browser store's list comes from public release files only."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import site_releases as site


def release(tag, *assets, draft=False, body="", published="2026-12-20T00:00:00Z"):
    return {
        "tag_name": tag,
        "draft": draft,
        "body": body,
        "published_at": published,
        "assets": [{"name": a, "size": 7, "browser_download_url": f"https://example.org/{a}"} for a in assets],
    }


class SiteReleasesTest(unittest.TestCase):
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
