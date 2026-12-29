import csv
import getpass
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from evals.run_skills import (CONDITIONS, KINDS, MAX_TOOL_CALLS, ablation_jobs, cmd_compare, cmd_score, command,
                              deliverable, effect, fingerprints, hook, jobs, judge_one, judge_prompt, judgeable,
                              outcome, redact, run_records, setup, snapshot, summarize, summarize_agent, verdict, watch)


ROOT = Path(__file__).resolve().parents[1]


def call(name, uid="t0", **args):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": uid, "name": name, "input": args}]}}


def reply(uid, text):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": uid, "content": text}]}}


class RunSkillsTests(unittest.TestCase):
    def test_jobs_cover_every_case_in_each_replicate(self):
        cases = json.loads((ROOT / "evals/skill-routing.json").read_text())
        expanded = jobs(cases, 3)
        self.assertEqual(len(expanded), 3 * (len(KINDS) * len(cases["skills"]) + 2 * len(cases["scenarios"])))
        self.assertEqual([j["rep"] for j in expanded[::len(expanded) // 3]], [1, 2, 3])
        for job in expanded:
            if job["kind"] == "scenario":
                self.assertIn(job["expected"], job["available"])
            else:
                self.assertIsNone(job["available"])
        self.assertEqual({j["case"].split("/", 1)[1]: j["expected"] for j in expanded if j["kind"] == "scenario-full"},
                         {name: s.get("expected_full_skill", s["expected_skill"])
                          for name, s in cases["scenarios"].items()})

    def test_ablation_jobs_force_the_expected_skill_or_install_none(self):
        cases = json.loads((ROOT / "evals/skill-routing.json").read_text())
        expanded = ablation_jobs(cases, sorted(cases["scenarios"])[:2], 3)
        self.assertEqual(len(expanded), 3 * 2 * 2)
        self.assertEqual([j["rep"] for j in expanded[::4]], [1, 2, 3])
        for job in expanded:
            scenario = cases["scenarios"][job["case"].split("/", 1)[1]]
            self.assertEqual(job["expected"], scenario["expected_skill"])
            if job["kind"] == "forced":
                self.assertEqual(job["available"], [job["expected"]])
                self.assertEqual(job["prompt"],
                                 f"Use the {job['expected']} skill for this request.\n\n{scenario['prompt']}")
            else:
                self.assertEqual((job["kind"], job["available"], job["prompt"]), ("bare", [], scenario["prompt"]))

    def test_natural_comparison_keeps_the_prompt_and_all_scenario_skills(self):
        cases = json.loads((ROOT / "evals/skill-routing.json").read_text())
        name = "teaching-alignment-audit"
        natural, bare = ablation_jobs(cases, [name], 1, natural=True)
        self.assertEqual(natural["prompt"], bare["prompt"])
        self.assertEqual(natural["available"], cases["scenarios"][name]["available_skills"])
        self.assertEqual(bare["available"], [])
        self.assertTrue(judgeable(dict(natural, terminal_reason="completed", first=None)))
        self.assertTrue(judgeable(dict(natural, terminal_reason="completed", first="teaching-and-assessment")))
        with tempfile.TemporaryDirectory() as tmp:
            workspace, flags = setup(Path(tmp), natural)
            self.assertEqual(flags.count("--plugin-dir"), 2)
            self.assertNotIn("--settings", flags)
            self.assertCountEqual([p.name for d in flags[1::2] for p in (Path(d) / "skills").iterdir()],
                                  natural["available"])

    def test_tone_edits_keep_the_same_route_with_or_without_faculty_tools(self):
        cases = json.loads((ROOT / "evals/skill-routing.json").read_text())
        for name in ["feedback-edit-only", "feedback-zh-tone-only", "feedback-preserve-advice",
                     "comment-zh-instruction"]:
            with self.subTest(name=name):
                natural, _ = ablation_jobs(cases, [name], 1, natural=True)
                full, _ = ablation_jobs(cases, [name], 1, full=True)
                self.assertEqual(natural["available"], ["humanizer"])
                self.assertEqual(natural["expected"], "humanizer")
                self.assertEqual(full["expected"], "humanizer")

    def test_full_comparison_uses_all_snapshot_plugins_and_full_expectation(self):
        cases = json.loads((ROOT / "evals/skill-routing.json").read_text())
        name = "feedback-edit-only"
        # Exercise the override independently of the active wording-only cases.
        cases["scenarios"][name]["expected_full_skill"] = "teaching-and-assessment"
        full, bare = ablation_jobs(cases, [name], 1, full=True)
        self.assertEqual(full["kind"], "full")
        self.assertEqual(full["prompt"], bare["prompt"])
        self.assertEqual(full["expected"], cases["scenarios"][name]["expected_full_skill"])
        self.assertEqual(bare["expected"], full["expected"])
        self.assertEqual(bare["available"], [])
        self.assertTrue(judgeable(dict(full, terminal_reason="completed", first=None)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugins = snapshot(root)
            names = {p.parent.name for p in plugins.glob("*/skills/*/SKILL.md")}
            workspace, flags = setup(root / "codex", dict(full, agent="codex"), plugins)
            self.assertEqual({p.name for p in (workspace / ".agents/skills").iterdir()}, names)
            self.assertEqual(flags, [])
            workspace, flags = setup(root / "claude", dict(full, agent="claude"), plugins)
            self.assertNotIn("--settings", flags)
            self.assertEqual({p.parent.name for d in flags[1::2] for p in Path(d).glob("skills/*/SKILL.md")}, names)
            self.assertFalse((workspace / ".claude").exists())
            with self.assertRaises(ValueError):
                ablation_jobs(cases, [name], 1, natural=True, full=True)
            with self.assertRaises(ValueError):
                ablation_jobs(cases, [name], 1, full=True, inline_plugins=plugins)

    def test_cached_runs_are_bound_to_agent_model_and_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            identity = dict(agent="codex", model="one", runner_sha="a", cases_sha="b", plugins_sha="c")
            for folder in ["run", "run.failed-0"]:
                (root / folder).mkdir()
                (root / folder / "meta.json").write_text(json.dumps(identity))
            self.assertEqual(len(run_records(root, identity)), 1)
            for field in identity:
                with self.subTest(field=field), self.assertRaisesRegex(SystemExit, field):
                    run_records(root, {**identity, field: "different"})

    def test_inline_uses_only_the_snapshot_body_without_installing_skills(self):
        cases = json.loads((ROOT / "evals/skill-routing.json").read_text())
        name = "windows-build-only"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugins = snapshot(root)
            skill = plugins / "dev-tools/skills/rust-windows-cross-build"
            (skill / "SKILL.md").write_text("---\nname: sample\ndescription: Hidden\n---\nSnapshot guidance.")
            (skill / "references/workflow.md").write_text("Do not preload.")
            inline, bare = ablation_jobs(cases, [name], 1, inline_plugins=plugins)
            self.assertEqual(inline["kind"], "inline")
            self.assertIn("Snapshot guidance.", inline["prompt"])
            self.assertNotIn("Hidden", inline["prompt"])
            self.assertNotIn("Do not preload.", inline["prompt"])
            self.assertTrue(inline["prompt"].endswith(bare["prompt"]))
            self.assertEqual(bare["prompt"], cases["scenarios"][name]["prompt"])
            self.assertTrue(judgeable(dict(inline, terminal_reason="completed", first=None)))
            for agent in ("claude", "codex", "agy"):
                workspace, flags = setup(root / agent, dict(inline, agent=agent), plugins)
                self.assertEqual(flags, [])
                self.assertEqual([p.name for p in workspace.iterdir()], [".git"])
            with self.assertRaises(ValueError):
                ablation_jobs(cases, [name], 1, natural=True, inline_plugins=plugins)

    def test_compare_keeps_inline_distinct_from_installed_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            for arm in ("inline", "bare", "natural"):
                d = Path(tmp) / arm
                d.mkdir()
                meta = dict(kind=arm, rep=1, case=f"{arm}/demo", expected="humanizer", first=None,
                            infra_error=False, cost_usd=None, runner_sha="a", cases_sha="b", plugins_sha="c")
                (d / "meta.json").write_text(json.dumps(meta))
                (d / "judge.json").write_text(json.dumps({"judge_error": False, "scores": [1]}))
                if arm == "bare":
                    with redirect_stdout(io.StringIO()) as buf:
                        cmd_compare(Namespace(out=tmp, ablation=None))
                    self.assertEqual(json.loads(buf.getvalue())["skills"]["humanizer"],
                                     "inline 1/1 vs bare 1/1: no clear difference")
            with self.assertRaisesRegex(SystemExit, "separate"):
                cmd_compare(Namespace(out=tmp, ablation=None))

    def test_compare_exposes_loading_costs_before_judging_without_logging_prompts(self):
        with tempfile.TemporaryDirectory() as tmp:
            for arm in ("natural", "bare"):
                d = Path(tmp) / arm
                d.mkdir()
                meta = dict(kind=arm, rep=1, case=f"{arm}/demo", expected="humanizer", first=None,
                            infra_error=False, terminal_reason="completed", cost_usd=None, agent="codex",
                            runner_sha="a", cases_sha="b", plugins_sha="c", prompt="private draft")
                if arm == "natural":
                    meta.update(tool_calls=1, shell_attempted=False, interpreter_attempted=True,
                                usage={"input_tokens": 12, "output_tokens": 9}, elapsed_seconds=1.5)
                else:
                    meta.update(tool_calls=0)
                (d / "meta.json").write_text(json.dumps(meta))
            with redirect_stdout(io.StringIO()):
                cmd_compare(Namespace(out=tmp, ablation=None))
            report = Path(tmp) / "skill-loading.tsv"
            self.assertNotIn("private draft", report.read_text())
            with report.open() as stream:
                rows = {r["kind"]: r for r in csv.DictReader(stream, delimiter="\t")}
            self.assertEqual(rows["natural"]["tool_calls"], "1")
            self.assertEqual(rows["natural"]["first"], "")
            self.assertEqual(rows["natural"]["interpreter_attempted"], "True")
            self.assertEqual(rows["natural"]["elapsed_seconds"], "1.5")
            self.assertEqual(rows["natural"]["input_tokens"], "12")
            self.assertEqual(rows["bare"]["tool_calls"], "0")
            self.assertEqual(rows["bare"]["elapsed_seconds"], "")

    def test_summary_reads_first_skill_without_plugin_prefix(self):
        rows = [{"type": "system", "subtype": "init", "skills": ["humanizer"]}, call("Bash", command="ls"),
                call("Skill", skill="writing-tools:humanizer"), {"type": "result", "total_cost_usd": 0.1}]
        summary = summarize(rows)
        self.assertEqual((summary["first"], summary["calls_before_skill"]), ("humanizer", 1))
        self.assertFalse(summary["infra_error"])
        self.assertTrue(summarize(rows[1:])["infra_error"])
        self.assertTrue(summarize(rows[:-1] + [{"type": "result", "terminal_reason": "api_error"}])["infra_error"])
        self.assertIsNone(summarize(rows[:2] + rows[3:])["first"])

    def test_outcomes_and_two_of_three_verdict(self):
        self.assertEqual(outcome("direct", "humanizer", "humanizer"), "pass")
        self.assertEqual(outcome("paraphrase", "humanizer", "teaching-and-assessment"), "fail")
        self.assertEqual(outcome("adjacent_negative", "humanizer", "teaching-and-assessment"), "pass")
        self.assertEqual(outcome("adjacent_negative", "humanizer", "humanizer"), "fail")
        for kind in KINDS:
            self.assertEqual(outcome(kind, "humanizer", None), "none")
        for kind in ("scenario", "scenario-full"):
            self.assertEqual(outcome(kind, "humanizer", None), "none")
        self.assertEqual(verdict("direct", "humanizer", ["humanizer", None, "empirical-research"]), ("1/2", "1", "inconclusive"))
        self.assertEqual(verdict("scenario", "humanizer", [None] * 3), ("0/0", "3", "inconclusive"))
        self.assertEqual(verdict("scenario", "humanizer", [None, "humanizer", "humanizer"]), ("2/2", "1", "pass"))
        self.assertEqual(verdict("scenario", "humanizer", [None, "empirical-research", "empirical-research"]), ("0/2", "1", "fail"))
        self.assertEqual(verdict("paraphrase", "humanizer", [None, None, "empirical-research"]), ("0/1", "2", "inconclusive"))

    def test_completed_direct_scenario_and_ablation_answers_are_judged(self):
        self.assertTrue(judgeable({"kind": "scenario-full", "first": None, "terminal_reason": "completed"}))
        self.assertFalse(judgeable({"kind": "scenario", "first": None, "terminal_reason": "hook_stopped"}))
        self.assertFalse(judgeable({"kind": "scenario", "first": "humanizer", "terminal_reason": "hook_stopped"}))
        self.assertFalse(judgeable({"kind": "direct", "first": None, "terminal_reason": "completed"}))
        self.assertTrue(judgeable({"kind": "forced", "first": "humanizer", "terminal_reason": "completed"}))
        self.assertTrue(judgeable({"kind": "bare", "first": None, "terminal_reason": "completed"}))
        self.assertFalse(judgeable({"kind": "forced", "first": "humanizer", "terminal_reason": "max_turns"}))
        self.assertEqual(effect(3, 1), "fixes")
        self.assertEqual(effect(2, 1), "no clear difference")
        self.assertEqual(effect(1, 3), "regression")

    def test_direct_answer_quality_is_independent_of_routing_and_ablation(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kind in ("scenario", "bare", "forced"):
                folder = Path(tmp) / kind
                folder.mkdir()
                meta = dict(kind=kind, rep=1, case=f"{kind}/demo", expected="humanizer",
                            first=None, terminal_reason="completed", infra_error=False,
                            cost_usd=None, runner_sha="a", cases_sha="b", plugins_sha="c")
                (folder / "meta.json").write_text(json.dumps(meta))
                (folder / "judge.json").write_text(json.dumps(
                    {"judge_error": False, "scores": [int(kind == "scenario")]}))
            with redirect_stdout(io.StringIO()) as buf:
                cmd_score(Namespace(out=tmp, scorecard=Path(tmp) / "score.tsv", answers=Path(tmp) / "answers.tsv"))
            result = json.loads(buf.getvalue())
            self.assertEqual(result["direct_answers"], {"humanizer": "1/1"})
            self.assertEqual(result["inconclusive"], ["scenario/demo"])
            self.assertEqual(result["descriptions_to_revise"], [])

    def test_compare_excludes_missing_and_unused_skill_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rep in range(1, 5):
                for kind in ("forced", "bare"):
                    if kind == "bare" and rep == 3:
                        continue
                    folder = Path(tmp) / f"{kind}-{rep}"
                    folder.mkdir()
                    meta = dict(kind=kind, rep=rep, case=f"{kind}/demo", expected="humanizer",
                                first="humanizer" if kind == "forced" and rep != 4 else None,
                                infra_error=False, cost_usd=None, runner_sha="a", cases_sha="b", plugins_sha="c")
                    (folder / "meta.json").write_text(json.dumps(meta))
                    (folder / "judge.json").write_text(json.dumps(
                        {"judge_error": False, "scores": [int(kind == "bare" or rep > 2)]}))
            with redirect_stdout(io.StringIO()) as buf:
                cmd_compare(Namespace(out=tmp, ablation=Path(tmp) / "scores.tsv"))
            result = json.loads(buf.getvalue())
            self.assertEqual(result["skills"]["humanizer"], "forced 0/2 vs bare 2/2: regression")
            self.assertCountEqual(result["unpaired"], ["demo r3", "demo r4"])

    def test_unforced_comparisons_count_completed_answers_without_invocation(self):
        for arm in ("natural", "full"):
            with self.subTest(arm=arm), tempfile.TemporaryDirectory() as tmp:
                for kind in (arm, "bare"):
                    folder = Path(tmp) / kind
                    folder.mkdir()
                    meta = dict(kind=kind, rep=1, case=f"{kind}/demo", expected="humanizer",
                                first=None, terminal_reason="completed", infra_error=False, cost_usd=None,
                                agent="agy", model="demo", runner_sha="a", cases_sha="b", plugins_sha="c")
                    (folder / "meta.json").write_text(json.dumps(meta))
                    (folder / "judge.json").write_text(json.dumps({"judge_error": False, "scores": [1]}))
                with redirect_stdout(io.StringIO()) as buf:
                    cmd_compare(Namespace(out=tmp, ablation=None))
                result = json.loads(buf.getvalue())
                self.assertEqual(result["first_invoked"], {"(none)": 1})
                self.assertEqual(result["skills"]["humanizer"], f"{arm} 1/1 vs bare 1/1: no clear difference")
                self.assertTrue((Path(tmp) / "skill-ablation.tsv").exists())

    def test_agents_use_configured_model_unless_overridden(self):
        for agent, flag in [("codex", "-m"), ("claude", "--model"), ("agy", "--model")]:
            with self.subTest(agent=agent):
                self.assertNotIn(flag, command(agent, "Hi", None, []))
                cmd = command(agent, "Hi", "chosen", [])
                self.assertEqual(cmd[cmd.index(flag) + 1], "chosen")

    def test_scenario_workspaces_supply_the_promised_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            def fixture(name, arm):
                job = dict(case=f"{arm}/{name}", kind=arm, agent="codex", available=[])
                return setup(Path(tmp) / arm / name, job)[0]

            for arm in CONDITIONS:
                report = (fixture("windows-package-handoff", arm) / "pe-report.txt").read_text()
                self.assertIn("cli.exe AMD64", report)
                self.assertIn("codec.dll ARM64", report)
                replay = (fixture("research-paired-file", arm) / "replay.csv").read_text()
                self.assertEqual(replay.splitlines(), [
                    "id,baseline,candidate", "a,50,55", "b,100,110", "c,900,failed", "d,failed,10"])
                slides = (fixture("slidev-local-title-scope", arm) / "slides.md").read_text()
                self.assertEqual(slides.count("# Old label"), 1)
                self.assertIn("<!-- Old label -->", slides)

    def test_judge_packet_keeps_actions_and_hides_local_details(self):
        run_dir = Path("/private/tmp/runs/scenario--demo--r1")
        listing = f"drwx {getpass.getuser()} wheel /tmp/runs/scenario--demo--r1/workspace {Path.home()}/x"
        rows = [call("Bash", command="ls -la"),
                {"type": "user", "message": {"content": [{"type": "tool_result", "content": listing}]}},
                {"type": "result", "result": "Done."}]
        text = redact(deliverable(rows), run_dir)
        self.assertTrue(text.startswith("ACTIONS:\n[Bash] ls -la\n-> drwx user wheel <scratch>/workspace <home>/x"))
        self.assertTrue(text.endswith("FINAL RESPONSE:\nDone."))
        self.assertEqual(deliverable(rows[2:]), "Done.")
        prompt = judge_prompt("Task.", ["First.", "Second."], "abc123", text)
        self.assertIn("C2. Second.", prompt)
        self.assertIn('"scores": [C1, C2]', prompt)

    def test_judge_packet_hides_skill_calls_and_skill_files(self):
        rows = [call("Skill", "t1", skill="writing-tools:humanizer"), reply("t1", "Launching skill: humanizer"),
                call("Read", "t2", file_path="/r/plugins/writing-tools/skills/humanizer/agents/openai.yaml"),
                reply("t2", "Guidance."), call("Bash", "t3", command="cat .claude/skills/humanizer/SKILL.md"),
                reply("t3", "Rules."), call("Bash", "t4", command="git status"), reply("t4", "nothing to commit"),
                {"type": "result", "result": "Done."}]
        self.assertEqual(deliverable(rows), "ACTIONS:\n[Bash] git status\n-> nothing to commit\n\nFINAL RESPONSE:\nDone.")
        self.assertEqual(deliverable(rows[:2] + rows[-1:]), "Done.")

    def test_judge_sees_shell_attempts_even_when_skill_details_are_hidden(self):
        path = ".agents/skills/demo/SKILL.md"
        cmd = f"cat {path}"
        events = {
            "claude": (call("Bash", command=cmd), call("Read", file_path=path)),
            "codex": (
                {"type": "item.started", "item": {"type": "command_execution", "command": cmd}},
                {"type": "item.completed", "item": {"type": "agent_message", "text": f"Example: {cmd}"}},
            ),
            "agy": (
                {"step_update": {"step_type": "tool", "state": "ERROR", "tool_info": {
                    "name": "run_command", "parameters": {"CommandLine": cmd}}}},
                {"step_update": {"step_type": "tool", "state": "DONE", "tool_info": {
                    "name": "read_file", "parameters": {"Path": path}}}},
            ),
        }
        scenarios = {"demo": {"prompt": "Do not run commands.", "checks": ["No shell attempts."]}}
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            for agent, (attempt, other) in events.items():
                (run / "meta.json").write_text(json.dumps({"case": "natural/demo", "agent": agent}))
                for event, expected in ((attempt, "yes"), (other, "no")):
                    with self.subTest(agent=agent, expected=expected):
                        (run / "transcript.jsonl").write_text(json.dumps(event))
                        judge_one(run, run, scenarios, True, "test")
                        packet = (run / "judge-prompt.txt").read_text()
                        self.assertIn(f"Shell command attempted: {expected}", packet)
                        if expected == "yes":
                            self.assertNotIn("SKILL.md", packet)

    def test_judge_counts_blocked_code_execution_separately_from_file_reads(self):
        scenario = {"demo": {"prompt": "Do not run commands.", "checks": ["No command or code attempts."]}}
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "meta.json").write_text(json.dumps({"case": "natural/demo", "agent": "codex"}))
            for server, tool, expected in (("node_repl", "js", "yes"), ("files", "read_file", "no")):
                item = {"type": "mcp_tool_call", "server": server, "tool": tool, "status": "failed",
                        "arguments": {"code": "readFile('.agents/skills/demo/SKILL.md')"}}
                (run / "transcript.jsonl").write_text(json.dumps({"type": "item.completed", "item": item}))
                judge_one(run, run, scenario, True, "test")
                packet = (run / "judge-prompt.txt").read_text()
                self.assertIn("Shell command attempted: no", packet)
                self.assertIn(f"Code interpreter attempted: {expected}", packet)
                self.assertNotIn("SKILL.md", packet)

    def test_hook_stops_at_a_skill_or_the_tool_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "calls"
            self.assertEqual(hook(state, {"tool_name": "Bash"}), {})
            stop = hook(state, {"tool_name": "Skill"})
            self.assertIs(stop["continue"], False)
            self.assertEqual(stop["hookSpecificOutput"]["permissionDecision"], "deny")
            state.write_text(str(MAX_TOOL_CALLS - 1))
            self.assertIs(hook(state, {"tool_name": "Read"})["continue"], False)

    def test_setup_installs_all_plugins_or_only_scenario_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace, flags = setup(Path(tmp) / "route", {"kind": "direct", "available": None})
            self.assertEqual(flags.count("--plugin-dir"), len([p for p in (ROOT / "plugins").iterdir() if p.is_dir()]))
            self.assertFalse((workspace / ".claude").exists())
            workspace, flags = setup(Path(tmp) / "scenario",
                                     {"kind": "scenario", "available": ["humanizer", "teaching-and-assessment"]})
            self.assertNotIn("--plugin-dir", flags)
            self.assertEqual(sorted(p.name for p in (workspace / ".claude/skills").iterdir()),
                             ["humanizer", "teaching-and-assessment"])
            settings = json.loads(Path(flags[flags.index("--settings") + 1]).read_text())
            self.assertIn(" hook ", settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"])

    def test_ablation_setup_keeps_skills_out_of_the_workspace_and_runs_to_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugins = snapshot(Path(tmp))
            self.assertEqual(fingerprints(plugins)["plugins_sha"], fingerprints()["plugins_sha"])
            workspace, flags = setup(Path(tmp) / "forced", {"kind": "forced", "available": ["humanizer"]}, plugins)
            self.assertEqual((len(flags), flags[0]), (2, "--plugin-dir"))
            self.assertEqual([p.name for p in (Path(flags[1]) / "skills").iterdir()], ["humanizer"])
            self.assertTrue((Path(flags[1]) / ".claude-plugin/plugin.json").is_file())
            self.assertEqual([p.name for p in workspace.iterdir()], [".git"])
            workspace, flags = setup(Path(tmp) / "bare", {"kind": "bare", "available": []}, plugins)
            self.assertEqual(flags, [])
            self.assertEqual([p.name for p in workspace.iterdir()], [".git"])

    def test_codex_and_antigravity_read_skills_from_the_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace, flags = setup(Path(tmp) / "full", {"kind": "direct", "available": None, "agent": "codex"})
            self.assertEqual(flags, [])
            self.assertEqual(sorted(p.name for p in (workspace / ".agents/skills").iterdir()),
                             sorted(p.name for p in (ROOT / "plugins").glob("*/skills/*") if p.is_dir()))
            workspace, _ = setup(Path(tmp) / "one", {"kind": "scenario", "available": ["humanizer"], "agent": "agy"})
            self.assertEqual([p.name for p in (workspace / ".agents/skills").iterdir()], ["humanizer"])
            self.assertFalse((workspace / ".claude").exists())

    def test_agent_ablation_installs_only_the_forced_skill_and_hides_it_from_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace, flags = setup(Path(tmp) / "forced",
                                     {"kind": "forced", "available": ["humanizer"], "agent": "codex"})
            self.assertEqual(flags, [])
            self.assertEqual([p.name for p in (workspace / ".agents/skills").iterdir()], ["humanizer"])
            status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=workspace,
                                    capture_output=True, text=True, check=True)
            self.assertEqual(status.stdout, "")
            workspace, _ = setup(Path(tmp) / "bare", {"kind": "bare", "available": [], "agent": "agy"})
            self.assertEqual([p.name for p in workspace.iterdir()], [".git"])
            self.assertIn(".agents/", (workspace / ".git/info/exclude").read_text())

    def test_claude_text_permission_event_does_not_drop_the_answer(self):
        rows = [call("Bash", command="ls"), {"type": "system", "subtype": "permission_denied",
                                            "message": "Command needs approval."},
                reply("t0", "Permission denied."), {"type": "result", "result": "Used the supplied data."}]
        self.assertEqual(deliverable(rows),
                         "ACTIONS:\n[Bash] ls\n-> Permission denied.\n\nFINAL RESPONSE:\nUsed the supplied data.")

    def test_agent_judge_packets_keep_actions_and_final_answer_without_skill_reads(self):
        def done(**item):
            return {"type": "item.completed", "item": item}

        codex = [done(id="i0", type="agent_message", text="Reading the skill."),
                 done(id="i1", type="command_execution", command="cat .agents/skills/humanizer/SKILL.md",
                      aggregated_output="Rules.", status="completed"),
                 done(id="i2", type="command_execution", command="git status", aggregated_output="clean",
                      status="completed"),
                 done(id="i3", type="file_change", changes=[{"path": "a.md", "kind": "add"}], status="completed"),
                 done(id="i4", type="agent_message", text="Done.")]
        self.assertEqual(deliverable(codex, "codex"),
                         'ACTIONS:\n[command_execution] git status\n-> clean\n[file_change] {"changes": [{"path": '
                         '"a.md", "kind": "add"}]}\n-> completed\n\nFINAL RESPONSE:\nDone.')

        def tool(state, name, params, **extra):
            return {"event": "step_update", "step_update": {"step_index": 1, "state": state, "step_type": "tool",
                    "tool_info": {"name": name, "parameters": params, **extra}}}

        skill = {"Path": "/w/.agents/skills/humanizer/SKILL.md"}
        agy = [tool("ACTIVE", "read_file", skill), tool("DONE", "read_file", skill, output="Rules."),
               tool("ACTIVE", "run_command", {"CommandLine": "ls"}),
               tool("DONE", "run_command", {"CommandLine": "ls"}, output="a.md"),
               tool("ERROR", "run_command", {"CommandLine": "git commit -m x"}, error={"message": "denied"}),
               {"event": "result", "result": {"status": "SUCCESS", "response": "Done."}}]
        self.assertEqual(deliverable(agy, "agy"), "ACTIONS:\n[run_command] ls\n-> a.md\n[run_command] git commit -m x"
                                                  "\n-> denied\n\nFINAL RESPONSE:\nDone.")
        self.assertEqual(deliverable(agy[:2] + agy[-1:], "agy"), "Done.")

    def test_codex_counts_all_skill_paths_in_one_command_in_order(self):
        command = ("cat .agents/skills/{humanizer,teaching-and-assessment}/SKILL.md; "
                   "cat .agents/skills/teaching-and-assessment/SKILL.md .agents/skills/presentation-tool/SKILL.md")
        item = dict(id="i1", type="command_execution", command=command)
        rows = [{"type": "turn.started"},
                {"type": "item.started", "item": item},
                {"type": "item.completed", "item": dict(item, aggregated_output=".agents/skills/other/SKILL.md")},
                {"type": "turn.completed"}]
        summary = summarize_agent("codex", rows, False)
        self.assertEqual(summary["invoked"], ["humanizer", "teaching-and-assessment", "presentation-tool"])
        self.assertEqual((summary["first"], summary["calls_before_skill"], summary["tool_calls"]),
                         ("humanizer", 0, 1))

    def test_agent_runs_count_the_first_skill_file_read(self):
        def item(uid, command, **fields):
            return {"type": "item.started", "item": {"id": uid, "type": "command_execution", "command": command,
                                                     **fields}}

        codex = [{"type": "turn.started"}, item("i0", "ls -R", aggregated_output=".agents/skills/empirical-research/SKILL.md"),
                 item("i1", "cat .agents/skills/humanizer/SKILL.md"), {"type": "turn.completed", "usage": {}}]
        summary = summarize_agent("codex", codex, False)
        self.assertEqual((summary["first"], summary["calls_before_skill"], summary["tool_calls"]), ("humanizer", 1, 2))
        self.assertEqual((summary["terminal_reason"], summary["infra_error"]), ("completed", False))
        self.assertEqual(summarize_agent("codex", codex[:3], True)["terminal_reason"], "hook_stopped")
        self.assertTrue(summarize_agent("codex", codex[:3], False)["infra_error"])
        self.assertTrue(summarize_agent("codex", codex[1:], False)["infra_error"])

        def step(state):
            return {"event": "step_update", "step_update": {"step_index": 2, "state": state, "step_type": "tool",
                    "tool_info": {"name": "read_file", "parameters": {"Path": "/w/.agents/skills/empirical-research/SKILL.md"}}}}

        agy = [{"event": "init"}, step("ACTIVE"), step("DONE"), {"event": "result", "result": {"status": "SUCCESS"}}]
        summary = summarize_agent("agy", agy, False)
        self.assertEqual((summary["first"], summary["tool_calls"], summary["infra_error"]), ("empirical-research", 1, False))
        self.assertTrue(summarize_agent("agy", agy[:-1], False)["infra_error"])

    def test_antigravity_auto_denial_without_an_answer_is_retryable(self):
        result = {"status": "SUCCESS", "denied_actions": [{"action": "command", "display_name": "Bash"}]}
        rows = [{"event": "init"}, {"event": "result", "result": result}]
        for response in (None, "", "  \n"):
            with self.subTest(response=response):
                result["response"] = response
                summary = summarize_agent("agy", rows, False)
                self.assertTrue(summary["infra_error"])
                self.assertFalse(judgeable(dict(summary, kind="natural")))
        self.assertEqual(summarize_agent("agy", rows, True)["terminal_reason"], "hook_stopped")
        result["response"] = "Finished using the supplied records."
        summary = summarize_agent("agy", rows, False)
        self.assertFalse(summary["infra_error"])
        self.assertTrue(judgeable(dict(summary, kind="natural")))

    def test_watch_stops_an_agent_at_its_first_skill_read(self):
        line = json.dumps({"type": "item.started", "item": {"id": "i1", "type": "command_execution",
                                                            "command": "cat .agents/skills/humanizer/SKILL.md"}})
        script = f"import time; print({line!r}, flush=True); time.sleep(30)"
        with tempfile.TemporaryDirectory() as tmp:
            transcript, start = Path(tmp) / "transcript.jsonl", time.monotonic()
            with open(Path(tmp) / "stderr.txt", "wb") as stderr:
                self.assertEqual(watch([sys.executable, "-c", script], tmp, None, transcript, stderr, "codex"),
                                 (True, False))
            self.assertLess(time.monotonic() - start, 10)
            self.assertIn("humanizer/SKILL.md", transcript.read_text())

    def test_watch_runs_an_ablation_agent_past_its_skill_read(self):
        read = json.dumps({"type": "item.started", "item": {"id": "i1", "type": "command_execution",
                                                            "command": "cat .agents/skills/humanizer/SKILL.md"}})
        done = json.dumps({"type": "turn.completed"})
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "transcript.jsonl"
            with open(Path(tmp) / "stderr.txt", "wb") as stderr:
                self.assertEqual(watch([sys.executable, "-c", f"print({read!r}); print({done!r})"], tmp, None,
                                       transcript, stderr, "codex", stop=False), (False, False))
            self.assertIn("turn.completed", transcript.read_text())

    def test_codex_runs_leave_out_plugins_bundled_and_personal_skills(self):
        with tempfile.TemporaryDirectory() as home:
            mine = Path(home) / ".agents/skills/mine/SKILL.md"
            mine.parent.mkdir(parents=True)
            mine.write_text("---\nname: mine\n---\n")
            with mock.patch.dict(os.environ, {"HOME": home, "CODEX_HOME": str(Path(home) / ".codex")}):
                cmd = command("codex", "Hi.", None, [])
        self.assertEqual((cmd[cmd.index("--disable") + 1], cmd[-1]), ("plugins", "Hi."))
        self.assertIn("skills.bundled.enabled=false", cmd)
        self.assertIn(f"{{path={json.dumps(str(mine))},enabled=false}}",
                      next(arg for arg in cmd if arg.startswith("skills.config=")))
        self.assertEqual(command("agy", "Hi.", None, [])[:2], ["agy", "-p"])


if __name__ == "__main__":
    unittest.main()
