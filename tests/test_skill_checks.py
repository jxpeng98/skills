import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "plugins/dev-tools/skills/rust-windows-cross-build/scripts"
TEACHING = ROOT / "plugins/faculty-tools/skills/teaching-and-assessment/scripts"
COMPARE = ROOT / "plugins/productivity/skills/empirical-research/scripts/compare_runs.py"


def run(script, *args, stdin=None):
    return subprocess.run([sys.executable, script, *args],
                          input=stdin, capture_output=True, text=True, timeout=5).returncode


class PairedReplayTests(unittest.TestCase):
    def compare(self, data, *, valid=True):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.csv"
            path.write_text(data, encoding="utf-8")
            result = subprocess.run([sys.executable, COMPARE, path],
                                    text=True, capture_output=True, timeout=5)
            self.assertEqual(path.read_text(encoding="utf-8"), data)
            if not valid:
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(result.stdout)
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_equal_completion_can_hide_a_slowdown(self):
        result = self.compare("id,baseline,candidate\na,50,55\nb,100,110\nc,900,failed\nd,failed,10\n")
        self.assertEqual((result["attempts"], result["both_completed"]), (4, 2))
        self.assertEqual(result["baseline"], dict(completed=3, completion_rate=.75,
                                                  median_success=100, median_matched=75))
        self.assertEqual(result["candidate"], dict(completed=3, completion_rate=.75,
                                                   median_success=55, median_matched=82.5))

    def test_zero_duration_is_valid_and_no_pairs_have_no_median(self):
        result = self.compare("id,baseline,candidate\na,0,failed\nb,failed,failed\n")
        self.assertEqual(result["baseline"]["median_success"], 0)
        self.assertIsNone(result["candidate"]["median_success"])
        self.assertEqual(result["candidate"]["completion_rate"], 0)
        for group in ("baseline", "candidate"):
            self.assertIsNone(result[group]["median_matched"])

    def test_unknowns_are_not_silently_dropped_or_counted_as_failures(self):
        self.compare("id,candidate,baseline\na,1,2\n", valid=False)
        for rows in ("", "a,1,2\n a,2,3", ",1,1", "a,1,", "a,NaN,3", "a,1,inf", "a,-1,3", "a,1"):
            with self.subTest(rows=rows):
                self.compare("id,baseline,candidate\n" + rows, valid=False)


class ArtifactCheckTests(unittest.TestCase):
    def test_rubric(self):
        self.assertEqual(run(TEACHING / "check_weights.py", "1.5", ".1", "1.4"), 0)
        for weights in [("65", "30"), ("NaN",), ("-1", "101")]:
            self.assertNotEqual(run(TEACHING / "check_weights.py", "100", *weights), 0)

    def test_course_timing_including_transitions(self):
        for durations, valid in [(("20", "5", "35"), True), (("20", "35"), True),
                                 (("20", "6", "35"), False), (("-5", "65"), False)]:
            with self.subTest(durations=durations):
                self.assertEqual(run(TEACHING / "check_timing.py", "60", *durations) == 0, valid)

    def test_commit(self):
        for header in ("fix(api)!: reject empty input\n\nBody.", "docs: 写明输入"):
            self.assertEqual(run(ROOT / "scripts/check_subject.py", stdin=header), 0)
        for header in ("other: subject", "fix: ", "docs: end."):
            self.assertNotEqual(run(ROOT / "scripts/check_subject.py", stdin=header), 0)

    def test_pe_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.exe"
            header = bytearray(160)
            header[:2] = b"MZ"
            header[60] = 96
            header[96:102] = bytes.fromhex("50 45 00 00 64 86")
            header[116] = 24
            header[120:122] = bytes.fromhex("0b 02")
            path.write_bytes(header)
            self.assertEqual(run(DEV / "check_pe.py", path), 0)
            for offset in (0, 60, 96, 100, 116, 120):
                wrong = header.copy()
                wrong[offset] = 0
                path.write_bytes(wrong)
                self.assertNotEqual(run(DEV / "check_pe.py", path), 0)

    def test_pr_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            template = Path(tmp) / "template.md"
            draft = Path(tmp) / "draft.md"
            template.write_text("## Summary\n## Testing\n")
            for body, valid in [
                ("## Summary\n```md\n## Example\n```\n## Testing ##\n", True),
                ("<!--\n## Example\n-->\n## Summary\n## Testing", True),
                ("## Testing\n## Summary\n", False),
                ("## Summary\n## Testing\n## Testing\n", False),
                ("Please specify which file to retrieve.", False),
            ]:
                with self.subTest(body=body):
                    draft.write_text(body)
                    self.assertEqual(run(ROOT / "scripts/check_template.py", template, draft) == 0, valid)

    def test_cross_build_uses_project_cwd_and_stops_on_failure(self):
        script = DEV / "cross-build.sh"
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            cargo = directory / "cargo"
            cargo.write_text('#!/bin/sh\necho "$*" >> commands\nexit "${FAIL:-0}"\n')
            cargo.chmod(0o755)
            env = {"PATH": tmp + os.pathsep + os.environ["PATH"]}
            subprocess.run(["sh", script, "--compile-tests"], cwd=tmp, env=env, check=True)
            log = directory / "commands"
            self.assertEqual(log.read_text().splitlines(), [
                "test --workspace --all-targets",
                "xwin build --workspace --release --target x86_64-pc-windows-msvc",
                "xwin test --workspace --no-run --target x86_64-pc-windows-msvc",
            ])
            log.unlink()
            failed = subprocess.run(["sh", script], cwd=tmp, env={**env, "FAIL": "3"})
            self.assertEqual(failed.returncode, 3)
            self.assertEqual(log.read_text().splitlines(), ["test --workspace --all-targets"])
