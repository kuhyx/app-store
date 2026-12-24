"""What reaches GitHub: only builds of the public shelf, and only while GitHub itself says the repo is public."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shelf import build, catalog, cli, config, github

SHA = "a1b2c3d" + "0" * 33
PKG, REPO = "com.kuhy.todo", "kuhyx/todo-app"


class GithubTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shelf = Path(tmp.name) / "apps"
        keep = {k: v for k, v in os.environ.items() if not k.startswith("APP_STORE_")}
        env = {**keep, "XDG_STATE_HOME": tmp.name}
        for patch in (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(config, "shelf", lambda: self.shelf),
            mock.patch.object(github, "gh", self.gh),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.calls, self.log = [], []
        self.repo = {"full_name": REPO, "private": False, "visibility": "public", "default_branch": "main"}
        self.compare = {"status": "behind", "merge_base_commit": {"sha": SHA}}
        self.tags, self.releases, self.uploaded = set(), [], []
        self.fail = ""
        self.put()

    def put(self, package=PKG, *, public=True, add=False, **over):
        name = f"{'public/' if public else ''}{package}/x.apk"
        (self.shelf / name).parent.mkdir(parents=True, exist_ok=True)
        (self.shelf / name).write_bytes(b"apk of " + package.encode())
        entry = {
            "version_name": "1.3.9", "version_code": 217, "file": name, "commit": SHA[:7], "private_inputs": [],
            "sha256": catalog.sha256(self.shelf / name), "signer_sha256": config.KUHY_SIGNER,
        }  # fmt: skip
        app = {"package": package, "name": package, "repo": REPO, "public": public, "versions": [entry | over]}
        apps = catalog.load(self.shelf)["apps"] if add else []
        (self.shelf / "index.json").write_text(json.dumps({"schema": 1, "apps": [*apps, app]}))

    def gh(self, *args, timeout=0):
        self.calls.append(args)
        if self.fail and self.fail in " ".join(args):
            raise github.Skip("gh: HTTP 502")
        if args[:2] == ("release", "create"):
            self.uploaded.append((args[2], Path(args[3]).name, Path(args[3]).read_bytes(), args[4:]))
            self.tags.add(args[2])
            return ""
        path = args[-1].removeprefix(f"repos/{REPO}")
        if path == "":
            return json.dumps(self.repo)
        if path.startswith("/compare/"):
            return json.dumps(self.compare)
        if path.startswith("/git/ref/tags/"):
            if path.removeprefix("/git/ref/tags/") not in self.tags:
                raise github.NotFound("gh: Not Found (HTTP 404)")
            return "{}"
        if path.startswith("/git/trees/"):
            files = ("pubspec.yaml", "android/app/build.gradle.kts")
            return json.dumps({"truncated": False, "tree": [{"path": p} for p in files]})
        if path.startswith("/contents/pubspec.yaml"):
            return "name: todo\nversion: 1.0.144+3\n"
        if path.startswith("/contents/"):
            return f'applicationId = "{PKG}"'
        if path.startswith("/releases?"):
            return json.dumps(self.releases)
        raise AssertionError(args)

    def publish(self, what=PKG):
        return github.publish(what, self.log.append)

    def refused(self, why):
        self.assertFalse(self.publish())
        self.assertEqual(self.uploaded, [])
        self.assertFalse([c for c in self.calls if c[0] == "release"])
        self.assertIn(why, self.log[-1])

    # The one unacceptable outcome comes first.
    def test_an_app_behind_the_login_never_leaves(self):
        self.put(public=False)
        self.refused("not on the public shelf")
        self.put(public=False, file="public/com.kuhy.todo/x.apk")
        self.refused("not on the public shelf")
        self.put(file="com.kuhy.todo/x.apk")
        self.refused("not on the public shelf")
        self.assertEqual(self.calls, [])

    def test_a_build_with_a_private_or_unknown_input_never_leaves(self):
        for inputs in (["lib/firebase_options.dart"], None, "", {}):
            self.put(private_inputs=inputs)
            self.refused("private input")
        self.assertEqual(self.calls, [])

    def test_a_file_nobody_added_is_a_private_input_too(self):
        repo = self.shelf.parent / "repo"
        (repo / "lib").mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / "lib/keys.dart").write_text("const key = 1;")
        plan = build.Plan(repo, repo, PKG, "1.0.0", 1, REPO, SHA[:7])
        self.assertEqual(build.private_inputs(plan), ["lib/keys.dart"])

    def test_a_repo_that_github_does_not_call_public_gets_nothing(self):
        for change in ({"private": True}, {"private": None}, {"visibility": "internal"}, {"full_name": "kuhyx/other"}):
            with mock.patch.dict(self.repo, change):
                self.refused("GitHub does not say")

    def test_no_answer_from_github_is_no_upload(self):
        for part in (f"repos/{REPO}", "/compare/", "/git/ref/", "/git/trees/", "/releases?"):
            self.fail = part
            self.refused("HTTP 502")

    def test_a_repo_made_private_meanwhile_is_seen_right_before_the_upload(self):
        real = self.gh

        def gh(*args, timeout=0):
            if "/git/ref/tags/" in args[-1]:  # the last question before the visibility
                self.repo["private"] = True
            return real(*args, timeout=timeout)

        with mock.patch.object(github, "gh", gh):
            self.refused("GitHub does not say")

    def test_each_upload_directly_follows_its_own_visibility_check(self):
        self.assertTrue(self.publish())
        uploads = [i for i, c in enumerate(self.calls) if c[0] == "release"]
        self.assertEqual(len(uploads), 2)
        for i in uploads:
            self.assertEqual(self.calls[i - 1], ("api", f"repos/{REPO}"))

    def test_a_test_shelf_or_a_replaced_lookup_publishes_nothing(self):
        for key in github.TEST_ENV:
            with mock.patch.dict(os.environ, {key: REPO}):
                self.refused(key)

    def test_a_changed_file_a_foreign_key_a_dirty_build_and_a_foreign_repo_stay(self):
        for over, why in (
            ({"sha256": "0" * 64}, "sha256"), ({"signer_sha256": "0" * 64}, "release key"),
            ({"commit": SHA[:7] + "-dirty"}, "uncommitted"), ({"commit": None}, "commit"),
        ):  # fmt: skip
            self.put(**over)
            self.refused(why)
        with mock.patch.object(github, "OWNER", "someone/"):
            self.refused("not one of kuhy's repos")

    # The releases themselves, as the old workflows made them.
    def test_a_build_gets_the_tag_asset_and_target_of_the_old_workflow(self):
        self.assertTrue(self.publish(f"{PKG}:217"))
        pre, clean = self.uploaded
        self.assertEqual(pre[:3], ("v1.0.144-build.217", "todo-1.0.144-build.217.apk", b"apk of com.kuhy.todo"))
        self.assertIn("--prerelease", pre[3])
        self.assertEqual(pre[3][pre[3].index("--target") + 1], SHA)
        self.assertEqual(clean[:2], ("v1.0.144", "todo-1.0.144-build.217.apk"))
        self.assertNotIn("--prerelease", clean[3])
        self.assertFalse([c for c in self.calls if "delete" in c or "DELETE" in c or "PATCH" in c])

    def test_existing_tags_are_left_alone(self):
        self.tags = {"v1.0.144"}
        self.assertTrue(self.publish())
        self.assertEqual([u[0] for u in self.uploaded], ["v1.0.144-build.217"])
        self.assertTrue(self.publish())
        self.assertEqual(len(self.uploaded), 1)

    def test_a_repeat_makes_the_plain_tag_a_failed_try_still_owes(self):
        self.tags = {"v1.0.144-build.217"}
        own = {"tag_name": "v1.0.144-build.217", "draft": False, "target_commitish": SHA, "assets": [{"name": "t.apk"}]}
        self.releases = [own]
        self.assertTrue(self.publish())
        self.assertEqual([u[0] for u in self.uploaded], ["v1.0.144"])

    def test_a_commit_released_under_another_build_number_is_not_released_again(self):
        self.releases = [{"tag_name": "v1.0.144-build.9", "draft": False, "target_commitish": SHA, "assets": [{"name": "t.apk"}]}]
        self.assertTrue(self.publish())
        self.assertEqual(self.uploaded, [])

    def test_a_commit_that_is_not_on_the_default_branch_is_skipped(self):
        self.compare["status"] = "diverged"
        self.refused("push")
        self.compare = {"status": "behind", "merge_base_commit": {"sha": "f" * 40}}
        self.refused("push")

    def test_a_repo_that_never_had_a_workflow_gets_only_the_prerelease(self):
        with mock.patch.object(github, "ASSETS", {}):
            self.assertTrue(self.publish())
        self.assertEqual([u[:2] for u in self.uploaded], [("v1.0.144-build.217", "todo-app-1.0.144-build.217.apk")])

    def test_apps_that_share_a_repo_get_tags_of_their_own(self):
        self.put("com.kuhy.js_cards", add=True)
        self.assertTrue(self.publish("com.kuhy.js_cards"))
        self.assertEqual([u[:2] for u in self.uploaded], [("js-cards-v1.3.9-build.217", "js-cards-1.3.9-build.217.apk")])

    def test_a_failed_upload_is_one_warning(self):
        self.fail = "release create"
        self.assertFalse(self.publish(f"{PKG}:217"))
        self.assertIn("WARNING", self.log[-1])
        self.assertIn("store.sh publish com.kuhy.todo:217", self.log[-1])

    def test_a_release_hands_its_public_builds_to_a_unit_of_their_own(self):
        with mock.patch.object(cli, "_detach", return_value=0) as detach:
            cli.publish_later([(PKG, {"version_code": 217, "file": "public/x/x.apk"}), ("com.kuhy.b", {"version_code": 1, "file": "b/x.apk"})])
            self.assertEqual(detach.call_args.args[2], ["publish", f"{PKG}:217"])
            detach.reset_mock()
            cli.publish_later([("com.kuhy.b", {"version_code": 1, "file": "b/x.apk"})])
            detach.assert_not_called()
            detach.side_effect = OSError("no systemd")
            cli.publish_later([(PKG, {"version_code": 217, "file": "public/x/x.apk"})])  # never raises


if __name__ == "__main__":
    unittest.main()
