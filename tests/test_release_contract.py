import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.package_plugins import write_tar
from scripts.validate_plugins import validate_plugin
from scripts.verify_packages import verify


ROOT = Path(__file__).resolve().parents[1]


class ReleaseContractTests(unittest.TestCase):
    def test_shipped_files_and_checksums(self):
        roots = sorted((ROOT / "plugins").iterdir())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            subprocess.run([sys.executable, "scripts/package_plugins.py", "--output", out],
                           cwd=ROOT, check=True, capture_output=True)
            verify(out, ROOT / "plugins")

            def skills(archive_name):
                with zipfile.ZipFile(out / archive_name) as archive:
                    return {Path(p).parent.name for p in archive.namelist() if p.endswith("/SKILL.md")}

            defaults = {"app-store-release", "rust-windows-cross-build", "presentation-tool",
                        "empirical-research", "humanizer"}
            self.assertEqual(skills("default-plugins.zip"), defaults)
            self.assertEqual({p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}, defaults)
            self.assertEqual(skills("all-plugins.zip"), defaults | {"teaching-and-assessment"})
            self.assertEqual(skills("faculty-tools.zip"), {"teaching-and-assessment"})
            with zipfile.ZipFile(out / "faculty-tools.zip") as archive:
                base = "faculty-tools/skills/teaching-and-assessment/"
                self.assertIn(b"  allow_implicit_invocation: false\n", archive.read(base + "agents/openai.yaml"))
                for script in ("check_timing.py", "check_weights.py"):
                    self.assertIn(base + "scripts/" + script, archive.namelist())

            with tempfile.TemporaryDirectory() as installed:
                for plugin in roots:
                    with zipfile.ZipFile(out / (plugin.name + ".zip")) as archive:
                        archive.extractall(installed)
                    errors = []
                    validate_plugin(Path(installed) / plugin.name, errors)
                    self.assertEqual(errors, [])
            (out / "stale.zip").touch()
            with self.assertRaisesRegex(ValueError, "extra.*stale.zip"):
                verify(out, ROOT / "plugins")
            (out / "stale.zip").unlink()
            (out / "checksums.txt").write_text("")
            with self.assertRaisesRegex(ValueError, "checksum ledger"):
                verify(out, ROOT / "plugins")

    def test_release_never_replaces_published_assets(self):
        self.assertNotIn("--clobber", (ROOT / ".github/workflows/release.yml").read_text())

    def test_tar_materializes_internal_file_link(self):
        import tarfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins/demo"
            plugin.mkdir(parents=True)
            (plugin / "asset").write_bytes(b"demo")
            (plugin / "alias").symlink_to("asset")
            out = root / "demo.tar.gz"
            write_tar(out, [plugin], plugin.parent)
            with tarfile.open(out) as archive:
                self.assertTrue(archive.getmember("demo/alias").isfile())
                self.assertEqual(archive.extractfile("demo/alias").read(), b"demo")

    def test_tag_matches_all_manifests(self):
        manifest = ROOT / "plugins/dev-tools/.codex-plugin/plugin.json"
        tag = "v" + json.loads(manifest.read_text())["version"]
        for candidate, valid in [(tag, True), (tag + ".1", False), (tag[1:], False),
                                 ("v" + tag[1:] + "1", False)]:
            with self.subTest(candidate=candidate):
                result = subprocess.run([sys.executable, "scripts/validate_plugins.py",
                                         "--tag", candidate], cwd=ROOT, capture_output=True)
                self.assertEqual(result.returncode == 0, valid, result.stdout)
