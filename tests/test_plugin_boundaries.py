import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.validate_plugins import NAME_RE, validate_plugin, validate_references, validate_repository_boundaries


class BoundaryTests(unittest.TestCase):
    def test_names_have_nonempty_segments(self):
        self.assertIsNotNone(NAME_RE.fullmatch("release-2"))
        for name in ["-abc", "a--b", "abc-", "A"]:
            self.assertIsNone(NAME_RE.fullmatch(name), name)

    def test_marketplace_private_files_and_nested_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [".agents/plugins/marketplace.json", "plugins/test/.env",
                     "plugins/test/skills/x/.codex-plugin/plugin.json"]
            for name in paths:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            errors = []
            validate_repository_boundaries(root, errors)
            self.assertEqual(len(errors), len(paths))
            for name in paths:
                self.assertTrue(any(name in e for e in errors))

    def test_links_stay_with_the_installed_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "plugins/test/skills/one"
            skill.mkdir(parents=True)
            (skill / "internal.txt").touch()
            (root / "outside.txt").touch()
            (skill / "ok").symlink_to("internal.txt")
            (skill / "wrong").symlink_to(root / "outside.txt")
            errors = []
            validate_repository_boundaries(root, errors)
            self.assertEqual(len(errors), 1)
            self.assertIn("wrong", errors[0])

    def test_helpers_resolve_from_standalone_or_repository_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / ".agents/skills/local"
            skill.mkdir(parents=True)
            (root / "scripts").mkdir()
            (root / "scripts/check.py").touch()
            text = "Run `python scripts/check.py`."
            errors = []
            validate_references(skill, text, errors, helper_root=root)
            self.assertEqual(errors, [])
            validate_references(skill, text, errors)
            self.assertEqual(len(errors), 1)
            self.assertIn("missing helper scripts/check.py", errors[0])

    def test_marketplace_manifest_versions_are_required_and_synchronized(self):
        source = Path(__file__).resolve().parents[1] / "plugins/productivity"
        for name, version, message in [("skillsplace.json", None, "productivity/skillsplace.json must include"),
                                       ("plugin.json", None, "productivity/plugin.json must include"),
                                       ("plugin.json", "0.0.1", "versions must match")]:
            with self.subTest(name=name, version=version), tempfile.TemporaryDirectory() as tmp:
                plugin = Path(tmp) / source.name
                shutil.copytree(source, plugin)
                path = plugin / name
                data = json.loads(path.read_text())
                if version is None:
                    del data["version"]
                else:
                    data["version"] = version
                path.write_text(json.dumps(data))
                errors = []
                validate_plugin(plugin, errors)
                self.assertTrue(any(message in error for error in errors), errors)
