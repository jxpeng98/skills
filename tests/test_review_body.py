import json
import subprocess
import tempfile
import unittest
from pathlib import Path

CLIENT = Path(__file__).resolve().parents[1] / (
    "plugins/dev-tools/skills/app-store-release/scripts/review-body.mjs")


class ReviewBodyTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(["node", CLIENT, *args], capture_output=True, text=True, timeout=5)

    def test_item_links_submission_and_version(self):
        result = self.run_cli("item", "S7", "V4")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"data": {
            "type": "reviewSubmissionItems", "relationships": {
                "reviewSubmission": {"data": {"type": "reviewSubmissions", "id": "S7"}},
                "appStoreVersion": {"data": {"type": "appStoreVersions", "id": "V4"}}}}})

    def test_submit_and_invalid_arity(self):
        result = self.run_cli("submit", "S7")
        self.assertEqual(json.loads(result.stdout), {"data": {"type": "reviewSubmissions",
                         "id": "S7", "attributes": {"submitted": True}}})
        for args in [(), ("item", "S7"), ("submit", "S7", "V4"), ("submit", "")]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout)

    def test_store_bodies(self):
        bodies = [
            (["upload", "A1", "IOS", "2.4", "37"], {"type": "buildUploads",
              "attributes": {"platform": "IOS", "cfBundleShortVersionString": "2.4", "cfBundleVersion": "37"},
              "relationships": {"app": {"data": {"type": "apps", "id": "A1"}}}}),
            (["notes", "L2"], {"type": "appStoreVersionLocalizations", "id": "L2",
                               "attributes": {"whatsNew": 'A "quoted" line\n新'}}),
            (["build", "B3"], {"type": "builds", "id": "B3"}),
            (["beta-group", "B3"], [{"type": "builds", "id": "B3"}]),
        ]
        for args, data in bodies:
            with self.subTest(args=args):
                result = subprocess.run(["node", CLIENT.with_name("store-body.mjs"), *args],
                                        input='A "quoted" line\n新', text=True, capture_output=True, check=True)
                self.assertEqual(json.loads(result.stdout), {"data": data})

    def test_offline_plan_reconciles_current_items(self):
        for page, methods in [
            ({"data": []}, ["POST", "GET"]),
            ({"data": [{"type": "reviewSubmissionItems", "relationships": {
                "appStoreVersion": {"data": {"type": "appStoreVersions", "id": "V9"}}}}]}, []),
            ({"data": [{"type": "reviewSubmissionItems", "relationships": {
                "appStoreVersion": {"data": {"type": "appStoreVersions", "id": "V8"}}}}]}, []),
            ({"data": [{"type": "reviewSubmissionItems"}]}, []),
            ({"data": [], "links": {"next": "another page"}}, []),
            ({"errors": []}, []),
        ]:
            with self.subTest(page=page):
                result = subprocess.run(["node", CLIENT, "plan", "S4", "V9"], input=json.dumps(page),
                                        text=True, capture_output=True, check=True)
                plan = json.loads(result.stdout)
                self.assertTrue(plan["reason"])
                self.assertEqual([r["method"] for r in plan["requests"]], methods)
                if methods:
                    post, read = plan["requests"]
                    self.assertEqual(post["path"], "/v1/reviewSubmissionItems")
                    self.assertEqual(post["body"], json.loads(self.run_cli("item", "S4", "V9").stdout))
                    self.assertEqual(read["path"], "/v1/reviewSubmissions/S4/items")

    def test_plan_paths_use_the_supplied_specification(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "spec.json"
            plan = Path(tmp) / "plan.json"
            spec.write_text(json.dumps({"paths": {
                "/v1/reviewSubmissionItems": {"post": {}},
                "/v1/reviewSubmissions/{id}/items": {"get": {}},
            }}))
            for method, path, valid in [
                ("POST", "/v1/reviewSubmissionItems", True),
                ("GET", "/v1/reviewSubmissions/S51/items?limit=10", True),
                ("POST", "/v1/drafts/S51/items", False),
                ("POST", "/v1/reviewSubmissions/S51/items", False),
                ("GET", "/v1/reviewSubmissions//items", False),
            ]:
                with self.subTest(method=method, path=path):
                    plan.write_text(json.dumps({"requests": [{"method": method, "path": path}]}))
                    result = subprocess.run(["node", CLIENT.with_name("check-plan.mjs"), spec, plan],
                                            capture_output=True)
                    self.assertEqual(result.returncode == 0, valid)
