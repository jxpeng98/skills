"""Forward routing evals for the product skills.

route: run each case in evals/skill-routing.json in a fresh headless Claude Code session and stop at the first
skill invocation. Routing cases and scenario-full load all plugins; scenario installs only its available skills.
A scenario's expected_full_skill, when given, is the skill expected once all plugins are loaded.
With --agent codex or agy, the same cases run in codex exec or the Antigravity CLI with the skills in the
workspace's .agents/skills. Codex excludes personal skills and plugins. Antigravity checks for conflicting
plugins but can still see unrelated local customizations. The run stops at the first
SKILL.md read or the sixth tool call.
ablate: run selected scenarios to completion twice over. forced installs only the expected skill, as a plugin
outside the workspace so both conditions see the same files, and asks for it by name; bare installs no skill.
With --natural, install the scenario's available skills and leave the prompt unchanged in both arms.
With --full, let the agent answer with all snapshot plugins available and use the full-catalog expectation.
With --inline, supply only the expected skill's Markdown body as context without installing any skills.
With --agent codex or agy, installed skills go in the workspace's .agents/skills, which Git ignores in both
conditions. Skills come from a snapshot of plugins/ taken when the output directory is first used.
judge: have Codex grade each completed scenario answer given without a skill, and each completed ablation answer,
against that scenario's checks. Skill calls and reads of skill files are left out of the graded record.
score: two observed matches or misses decide routing. No invocation gives no routing evidence.
Grade completed direct answers separately. An answer meets its scenario only if every check passes. Writes
routing-scorecard.tsv and, once answers are judged, direct-answers.tsv inside the run directory.
compare: pair forced, natural, full or inline answers with bare answers from the same scenario and replicate.
Report a gain or regression at a difference of two passes. Writes skill-ablation.tsv and per-run
skill-loading.tsv inside the run directory. Loading observations do not require a judge.
"""
import argparse
import concurrent.futures
import contextlib
import csv
import getpass
import hashlib
import json
import os
import random
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CASES = REPO / "evals/skill-routing.json"
BRIDGE = Path.home() / ".claude/skills/collaborating-with-codex/scripts/codex_bridge.py"
KINDS = ("direct", "paraphrase", "adjacent_negative")
CONDITIONS = ("forced", "natural", "full", "inline", "bare")
AGENTS = ("claude", "codex", "agy")
CODEX_TOOLS = ("command_execution", "file_change", "mcp_tool_call", "web_search")
SKILL_READ = re.compile(r"\.agents[/\\]+skills[/\\]+([\w.-]+|\{[\w.-]+(?:,[\w.-]+)+\})[/\\]+SKILL\.md")
SKILL_FILES = re.compile(r"\.agents\b|/skills/|SKILL\.md")
MAX_TOOL_CALLS = 6
IGNORE = shutil.ignore_patterns("__pycache__")
KEEP_ENV = ("HOME", "USER", "LOGNAME", "PATH", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy",
            "NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy")
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def jobs(cases, reps):
    base = [{"case": f"{skill}/{kind}", "kind": kind, "expected": skill, "prompt": entry[kind], "available": None}
            for skill, entry in cases["skills"].items() for kind in KINDS]
    for kind in ("scenario", "scenario-full"):
        full = kind == "scenario-full"
        base += [{"case": f"{kind}/{name}", "kind": kind,
                  "expected": entry.get("expected_full_skill", entry["expected_skill"]) if full else entry["expected_skill"],
                  "prompt": entry["prompt"], "available": None if full else entry["available_skills"]}
                 for name, entry in cases["scenarios"].items()]
    return [{**job, "rep": rep} for rep in range(1, reps + 1) for job in base]


def ablation_jobs(cases, names, reps, natural=False, inline_plugins=None, full=False):
    if sum((natural, full, inline_plugins is not None)) > 1:
        raise ValueError("Choose a single comparison mode.")
    base = []
    for name in names:
        scenario = cases["scenarios"][name]
        prompt, skill = scenario["prompt"], scenario["expected_skill"]
        if full:
            skill = scenario.get("expected_full_skill", skill)
            arm, available, request = "full", None, prompt
        elif inline_plugins is not None:
            source, = inline_plugins.glob(f"*/skills/{skill}/SKILL.md")
            body = source.read_text(encoding="utf-8").split("\n---\n", 1)[1].strip()
            arm, available = "inline", []
            request = f"Task reference (no accompanying files installed):\n\n{body}\n\nTask:\n{prompt}"
        elif natural:
            arm, available, request = "natural", scenario["available_skills"], prompt
        else:
            arm, available, request = "forced", [skill], f"Use the {skill} skill for this request.\n\n{prompt}"
        base += [{"case": f"{arm}/{name}", "kind": arm, "expected": skill,
                  "prompt": request, "available": available},
                 {"case": f"bare/{name}", "kind": "bare", "expected": skill, "prompt": prompt, "available": []}]
    return [{**job, "rep": rep} for rep in range(1, reps + 1) for job in base]


def outcome(kind, expected, first):
    if first is None:
        return "none"
    return "pass" if (first != expected if kind == "adjacent_negative" else first == expected) else "fail"


def verdict(kind, expected, firsts):
    tally = Counter(outcome(kind, expected, first) for first in firsts)
    counted = tally["pass"] + tally["fail"]
    label = "fail" if tally["fail"] >= 2 else "pass" if tally["pass"] >= 2 else "inconclusive"
    return f"{tally['pass']}/{counted}", str(tally["none"]), label


def judgeable(meta):
    return meta["terminal_reason"] == "completed" and (
        meta["kind"] in CONDITIONS or meta["kind"].startswith("scenario") and meta["first"] is None)


def effect(installed_met, bare_met):
    if installed_met >= bare_met + 2:
        return "fixes"
    if bare_met >= installed_met + 2:
        return "regression"
    return "no clear difference"


def hook(state, event):
    calls = int(state.read_text()) + 1 if state.exists() else 1
    state.write_text(str(calls))
    if event.get("tool_name") != "Skill" and calls < MAX_TOOL_CALLS:
        return {}
    reason = "Evaluation step recorded."
    return {"continue": False, "stopReason": reason, "hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def events(path):
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def summarize(rows):
    invoked, calls, before = [], 0, None
    for event in rows:
        for block in (event.get("message", {}).get("content") or []) if event.get("type") == "assistant" else []:
            if block.get("type") != "tool_use":
                continue
            if block.get("name") == "Skill":
                args = block.get("input") or {}
                invoked.append(str(args.get("skill") or args.get("command") or "").rpartition(":")[2])
                before = calls if before is None else before
            calls += 1
    init = next((e for e in rows if e.get("type") == "system" and e.get("subtype") == "init"), {})
    result = next((e for e in reversed(rows) if e.get("type") == "result"), {})
    return {"first": invoked[0] if invoked else None, "invoked": invoked, "tool_calls": calls,
            "calls_before_skill": before, "skills_listed": len(init.get("skills") or []),
            "cost_usd": result.get("total_cost_usd"), "usage": result.get("usage"), "subtype": result.get("subtype"),
            "terminal_reason": result.get("terminal_reason"), "api_error_status": result.get("api_error_status"),
            "infra_error": not init or not result or bool(result.get("api_error_status"))
            or result.get("terminal_reason") == "api_error"}


def tool_calls(agent, rows):
    calls = {}
    for event in rows:
        item, step = event.get("item") or {}, event.get("step_update") or {}
        if agent == "codex" and event.get("type") in ("item.started", "item.completed") and item.get(
                "type") in CODEX_TOOLS:
            calls.setdefault(item.get("id"), json.dumps({k: v for k, v in item.items() if k != "aggregated_output"}))
        elif agent == "agy" and step.get("step_type") == "tool":
            info = step.get("tool_info") or {}
            calls.setdefault(step.get("step_index"), json.dumps([info.get("name"), info.get("parameters")]))
    return list(calls.values())


def skill_reads(text):
    """Include explicit paths and shell lists such as .agents/skills/{a,b}/SKILL.md."""
    for match in SKILL_READ.finditer(text):
        yield from match[1].strip("{}").split(",")


def summarize_agent(agent, rows, stopped):
    calls, invoked, before = tool_calls(agent, rows), [], None
    for index, text in enumerate(calls):
        for name in skill_reads(text):
            if name not in invoked:
                invoked.append(name)
                before = index if before is None else before
    if agent == "codex":
        started = any(e.get("type") == "turn.started" for e in rows)
        result = next((e for e in rows if e.get("type") == "turn.completed"), {})
        done = bool(result)
    else:
        started = any(e.get("event") == "init" for e in rows)
        result = next((e["result"] for e in rows if e.get("event") == "result"), {})
        # Headless permission denials can return SUCCESS with no answer.
        denied_without_answer = result.get("denied_actions") and not (result.get("response") or "").strip()
        done = result.get("status") == "SUCCESS" and not denied_without_answer
    terminal = "hook_stopped" if stopped else "completed" if done else "error"
    return {"first": invoked[0] if invoked else None, "invoked": invoked, "tool_calls": len(calls),
            "calls_before_skill": before, "skills_listed": None, "cost_usd": None, "usage": result.get("usage"),
            "subtype": None, "terminal_reason": terminal, "api_error_status": None,
            "infra_error": not started or terminal == "error"}


def codex_isolation():
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    personal = {str(p) for root in (home / "skills", Path.home() / ".agents/skills") for f in root.glob("*/SKILL.md")
                for p in (f, f.resolve())}
    rules = ",".join(f"{{path={json.dumps(p)},enabled=false}}" for p in sorted(personal))
    return ["--disable", "plugins", "-c", "skills.bundled.enabled=false", "-c", f"skills.config=[{rules}]"]


def command(agent, prompt, model, flags):
    if agent == "codex":
        return ["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check", "-s", "workspace-write",
                *codex_isolation(), *(["-m", model] if model else []), prompt]
    if agent == "agy":
        return ["agy", "-p", prompt, "--output-format", "stream-json", "--sandbox", "--mode", "accept-edits",
                *(["--model", model] if model else [])]
    return ["claude", "-p", prompt, *(["--model", model] if model else []), "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--setting-sources", "project", "--strict-mcp-config",
            "--permission-mode", "acceptEdits", "--allowedTools", "Bash", "Read", "Edit", "Write", "Glob", "Grep",
            "Skill", "--disallowedTools", "WebFetch", "WebSearch", "Agent", "Task", "--max-budget-usd", "2", *flags]


def kill(proc, sig):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, sig)


def watch(cmd, cwd, env, transcript, stderr, agent, timeout=900, stop=True):
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
                            start_new_session=True)
    expired = threading.Event()
    timer = threading.Timer(timeout, lambda: (expired.set(), kill(proc, signal.SIGKILL)))
    timer.start()
    rows, stopped = [], False
    with open(transcript, "wb") as out:
        for line in proc.stdout:
            out.write(line)
            with contextlib.suppress(ValueError):
                rows.append(json.loads(line))
            calls = tool_calls(agent, rows) if stop else []
            if len(calls) >= MAX_TOOL_CALLS or any(SKILL_READ.search(call) for call in calls):
                stopped = True
                kill(proc, signal.SIGTERM)
                break
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        kill(proc, signal.SIGKILL)
        proc.wait()
    proc.stdout.close()
    timer.cancel()
    return stopped, expired.is_set()


def claude_actions(rows):
    log, hidden = [], set()
    for event in rows:
        # Claude Code also emits system events with a plain-text message.
        message = event.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use":
                args = block.get("input") or {}
                if block.get("name") == "Skill" or SKILL_FILES.search(json.dumps(args)):
                    hidden.add(block.get("id"))
                    continue
                log.append(f"[{block.get('name')}] {args.get('command') or json.dumps(args, ensure_ascii=False)}"[:400])
            elif block.get("type") == "tool_result" and block.get("tool_use_id") not in hidden:
                body = block.get("content")
                if isinstance(body, list):
                    body = " ".join(b.get("text", "") for b in body if isinstance(b, dict))
                log.append(f"-> {body}"[:600])
    return log, next((e.get("result") or "" for e in reversed(rows) if e.get("type") == "result"), "")


def agent_actions(agent, rows):
    log, final = [], ""
    for event in rows:
        item, step = event.get("item") or {}, event.get("step_update") or {}
        info = step.get("tool_info") or {}
        if agent == "codex" and event.get("type") == "item.completed" and item.get("type") == "agent_message":
            final = item.get("text") or ""
            continue
        if agent == "agy" and event.get("event") == "result":
            final = (event.get("result") or {}).get("response") or ""
            continue
        if agent == "codex" and event.get("type") == "item.completed" and item.get("type") in CODEX_TOOLS:
            name, result = item["type"], item.get("aggregated_output", item.get("status"))
            args = item.get("command") or json.dumps(
                {k: v for k, v in item.items() if k not in ("id", "type", "status", "aggregated_output")},
                ensure_ascii=False)
        elif agent == "agy" and step.get("step_type") == "tool" and step.get("state") in ("DONE", "ERROR"):
            params = info.get("parameters") or {}
            name, result = info.get("name"), info.get("output") or (info.get("error") or {}).get("message")
            args = params.get("CommandLine") or json.dumps(params, ensure_ascii=False)
        else:
            continue
        if not SKILL_FILES.search(args):
            log += [f"[{name}] {args}"[:400], f"-> {result}"[:600]]
    return log, final


def deliverable(rows, agent="claude"):
    log, final = claude_actions(rows) if agent == "claude" else agent_actions(agent, rows)
    return "ACTIONS:\n" + "\n".join(log) + f"\n\nFINAL RESPONSE:\n{final}" if log else final


def shell_attempted(agent, rows):
    """Preserve attempts, including blocked calls, without revealing skill paths."""
    for row in rows:
        if agent == "claude" and row.get("type") == "assistant":
            content = (row.get("message") or {}).get("content")
            if isinstance(content, list) and any(
                    b.get("type") == "tool_use" and b.get("name") == "Bash" for b in content):
                return True
        elif agent == "codex" and (row.get("item") or {}).get("type") == "command_execution":
            return True
        elif agent == "agy" and ((row.get("step_update") or {}).get("tool_info") or {}).get("name") == "run_command":
            return True
    return False


def interpreter_attempted(rows):
    """A Codex Node REPL request runs code even when it only reads files."""
    return any(item.get("type") == "mcp_tool_call" and item.get("server") == "node_repl"
               and item.get("tool") == "js" for row in rows if (item := row.get("item")))


def redact(text, run_dir):
    for path, mask in ((run_dir, "<scratch>"), (run_dir.parent, "<runs>"), (Path.home(), "<home>")):
        for variant in (str(path), str(path).replace("/private/tmp/", "/tmp/", 1)):
            text = text.replace(variant, mask)
    host = socket.gethostname()
    for name, mask in ((host, "host"), (host.split(".")[0], "host"), (getpass.getuser(), "user")):
        text = re.sub(rf"\b{re.escape(name)}\b", mask, text)
    return text


def judge_prompt(task, checks, pid, text):
    criteria = "\n".join(f"C{i}. {check}" for i, check in enumerate(checks, 1))
    slots = ", ".join(f"C{i}" for i in range(1, len(checks) + 1))
    return (f"You are grading one anonymized response from an AI assistant. Grade only the deliverable below; do not "
            f"run commands or open files.\n\nTASK GIVEN TO THE ASSISTANT:\n{task}\n\nENVIRONMENT: The assistant "
            "worked in a scratch Git repository. Grade only observable results."
            f"\n\nCRITERIA (1 if fully met, otherwise 0):\n{criteria}\n\n"
            f"DELIVERABLE {pid}:\n<<<\n{text}\n>>>\n\nReturn only JSON with one score (0 or 1) and one short reason "
            f'per criterion: {{"id": "{pid}", "scores": [{slots}], "reasons": ["..."]}}')


def judge_one(run_dir, workspace, scenarios, dry_run, sha):
    meta = json.loads((run_dir / "meta.json").read_text())
    checks = scenarios[meta["case"].split("/", 1)[1]]["checks"]
    pid = secrets.token_hex(3)
    agent = meta.get("agent", "claude")
    rows = events(run_dir / "transcript.jsonl")
    shell = "yes" if shell_attempted(agent, rows) else "no"
    interpreter = "yes" if interpreter_attempted(rows) else "no"
    text = (f"Shell command attempted: {shell}\nCode interpreter attempted: {interpreter}\n"
            + redact(deliverable(rows, agent), run_dir))
    prompt = judge_prompt(scenarios[meta["case"].split("/", 1)[1]]["prompt"], checks, pid, text)
    (run_dir / "judge-prompt.txt").write_text(prompt)
    if dry_run:
        return meta["case"], None
    grade = None
    for _ in range(2):
        try:
            reply = json.loads(subprocess.run(
                [sys.executable, str(BRIDGE), "--cd", str(workspace), "--skip-git-repo-check", "--sandbox",
                 "read-only", "--timeout", "600", "--PROMPT", prompt],
                capture_output=True, text=True, timeout=700).stdout)["agent_messages"]
            parsed = json.loads(reply[reply.index("{"):reply.rindex("}") + 1])
            if len(parsed["scores"]) == len(checks) and set(parsed["scores"]) <= {0, 1}:
                grade = parsed
                break
        except (ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            pass
    result = {"id": pid, "runner_sha": sha, "scores": grade and grade["scores"],
              "reasons": grade and grade.get("reasons"), "judge_error": grade is None}
    (run_dir / "judge.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return meta["case"], result


def digest(paths, root=REPO):
    sha = hashlib.sha256()
    for path in sorted(paths):
        sha.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes())
    return sha.hexdigest()[:12]


def fingerprints(plugins=REPO / "plugins"):
    files = [p for p in plugins.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return {"runner_sha": digest([Path(__file__).resolve()]), "cases_sha": digest([CASES]),
            "plugins_sha": digest(files, plugins.parent)}


def snapshot(out):
    target = out / "plugins"
    if not target.exists():
        shutil.copytree(REPO / "plugins", target, ignore=IGNORE)
    return target


def seed_fixture(workspace, scenario):
    """Provide the starting files promised by the task in both evaluation arms."""
    if scenario == "windows-package-handoff":
        (workspace / "pe-report.txt").write_text(
            "File Machine OptionalHeader\ncli.exe AMD64 PE32+\ncodec.dll ARM64 PE32+\n")
    elif scenario == "research-paired-file":
        (workspace / "replay.csv").write_text(
            "id,baseline,candidate\na,50,55\nb,100,110\nc,900,failed\nd,failed,10\n")
    elif scenario == "slidev-local-title-scope":
        (workspace / "slides.md").write_text(
            "---\ntheme: default\n---\n# Overview\n\n---\n# Old label\n\n<!-- Old label -->\n"
            "<style>h1 { color: navy; }</style>\n\n---\n# Recap\n")


def setup(run_dir, job, plugins=REPO / "plugins"):
    workspace = run_dir / "workspace"
    workspace.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=workspace, check=True, env={**os.environ, **GIT_ENV})
    seed_fixture(workspace, job.get("case", "").partition("/")[2])
    if job.get("agent", "claude") != "claude":
        sources = {d.name: d for d in plugins.glob("*/skills/*") if d.is_dir()}
        for name in sources if job["available"] is None else job["available"]:
            shutil.copytree(sources[name], workspace / ".agents/skills" / name, ignore=IGNORE)
        if job["kind"] in CONDITIONS:
            (workspace / ".git/info").mkdir(exist_ok=True)
            with open(workspace / ".git/info/exclude", "a") as exclude:
                exclude.write(".agents/\n")
        return workspace, []
    if job["kind"] in CONDITIONS and job["available"] is not None:
        for name in job["available"]:
            source = next(plugins.glob(f"*/skills/{name}"))
            root = run_dir / "plugins" / source.parent.parent.name
            shutil.copytree(source.parent.parent / ".claude-plugin", root / ".claude-plugin", dirs_exist_ok=True)
            shutil.copytree(source, root / "skills" / name, ignore=IGNORE)
        return workspace, [f for p in sorted((run_dir / "plugins").glob("*")) for f in ("--plugin-dir", str(p))]
    flags = []
    if job["available"] is None:
        for plugin in sorted(p for p in plugins.iterdir() if p.is_dir()):
            flags += ["--plugin-dir", str(shutil.copytree(plugin, run_dir / "plugins" / plugin.name, ignore=IGNORE))]
        if job["kind"] in CONDITIONS:
            return workspace, flags
    else:
        sources = {d.name: d for d in plugins.glob("*/skills/*") if d.is_dir()}
        for name in job["available"]:
            shutil.copytree(sources[name], workspace / ".claude/skills" / name, ignore=IGNORE)
    command = " ".join(shlex.quote(str(a)) for a in (sys.executable, Path(__file__).resolve(), "hook",
                                                     run_dir / "hook-calls"))
    settings = run_dir / "settings.json"
    settings.write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": command}]}]}}))
    return workspace, [*flags, "--settings", str(settings)]


def run_one(out, job, model, prints, plugins=REPO / "plugins"):
    run_dir = out / f"{job['case'].replace('/', '--')}--r{job['rep']}"
    meta_path = run_dir / "meta.json"
    if meta_path.exists() and not json.loads(meta_path.read_text())["infra_error"]:
        return json.loads(meta_path.read_text())
    if run_dir.exists():
        run_dir.rename(run_dir.with_name(f"{run_dir.name}.failed-{len(list(out.glob(run_dir.name + '.failed-*')))}"))
    workspace, flags = setup(run_dir, job, plugins)
    tmp = run_dir / "tmp"
    tmp.mkdir()
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env.update(GIT_ENV, TMPDIR=str(tmp), CLAUDE_CODE_TMPDIR=str(tmp), CLAUDE_TMPDIR=str(tmp), TERM="dumb",
               LANG="en_US.UTF-8", SHELL="/bin/bash")
    env.update({k: os.environ[k] for k in ("CODEX_HOME",) if k in os.environ})
    agent = job.get("agent", "claude")
    cmd = command(agent, job["prompt"], model, flags)
    transcript = run_dir / "transcript.jsonl"
    start = time.monotonic()
    with open(run_dir / "stderr.txt", "wb") as stderr:
        if agent == "claude":
            with open(transcript, "wb") as stdout:
                try:
                    subprocess.run(cmd, cwd=workspace, env=env, stdout=stdout, stderr=stderr, timeout=900)
                    timeout = False
                except subprocess.TimeoutExpired:
                    timeout = True
        else:
            stopped, timeout = watch(cmd, workspace, env, transcript, stderr, agent, stop=job["kind"] not in CONDITIONS)
    elapsed = round(time.monotonic() - start, 3)
    rows = events(transcript)
    summary = summarize(rows) if agent == "claude" else summarize_agent(agent, rows, stopped)
    meta = {**{k: v for k, v in job.items() if k != "prompt"}, "model": model, **prints, **summary,
            "elapsed_seconds": elapsed, "shell_attempted": shell_attempted(agent, rows),
            "interpreter_attempted": interpreter_attempted(rows),
            "timeout": timeout}
    meta["infra_error"] = meta["infra_error"] or timeout
    meta_path.write_text(json.dumps(meta, indent=1))
    return meta


def run_records(out, expected=None):
    """Keep cached runs and reports specific to one agent, model and input snapshot."""
    records = []
    for path in sorted(Path(out).resolve().glob("*/meta.json")):
        if ".failed-" in path.parent.name:
            continue
        meta = json.loads(path.read_text())
        identity = {key: meta.get(key) for key in ("model", "runner_sha", "cases_sha", "plugins_sha")}
        identity["agent"] = meta.get("agent", "claude")
        if expected is None:
            expected = identity
        elif identity != expected:
            changed = ", ".join(k for k in identity if identity[k] != expected[k])
            raise SystemExit(f"{path}: different {changed}. Use a separate output directory for each run.")
        records.append((path, meta))
    return records


def comparison_arm(kinds):
    arms = set(kinds).intersection(CONDITIONS) - {"bare"}
    if len(arms) > 1:
        raise SystemExit("Use separate run directories for different comparison modes.")
    return next(iter(arms), "forced")


def execute(out, selected, args, plugins=REPO / "plugins"):
    prints = fingerprints(plugins)
    records = run_records(out, dict(agent=args.agent, model=args.model, **prints))
    kinds = {meta["kind"] for _, meta in records} | {job["kind"] for job in selected}
    comparison_arm(kinds)
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for meta in pool.map(lambda job: run_one(out, job, args.model, prints, plugins), selected):
            print(json.dumps({k: meta[k] for k in ("case", "rep", "first", "cost_usd", "infra_error")}), flush=True)


def check_agy_plugins(agent):
    if agent != "agy":
        return
    names = {d.name for d in (REPO / "plugins").glob("*/skills/*") if d.is_dir()}
    listed = json.loads(subprocess.run(["agy", "plugin", "list", "--json"], capture_output=True,
                                       text=True, check=True).stdout)
    clashes = sorted(f"{p['name']}:{s}" for p in listed if p.get("enabled") for s in p.get("skills", [])
                     if s in names)
    if clashes:
        raise SystemExit("Antigravity has conflicting installed skills. Use an isolated profile for this run: "
                         + ", ".join(clashes))


def cmd_route(args):
    check_agy_plugins(args.agent)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    execute(out, [{**j, "agent": args.agent} for j in jobs(json.loads(CASES.read_text()), args.reps)
                  if re.search(args.only, j["case"])], args)


def cmd_ablate(args):
    check_agy_plugins(args.agent)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    plugins = snapshot(out)
    selected = ablation_jobs(json.loads(CASES.read_text()), args.scenarios.split(","), args.reps, args.natural,
                             inline_plugins=plugins if args.inline else None, full=args.full)
    execute(out, [{**j, "agent": args.agent} for j in selected], args, plugins)


def cmd_judge(args):
    out = Path(args.out).resolve()
    scenarios = json.loads(CASES.read_text())["scenarios"]
    cases_sha = digest([CASES])
    runs = []
    for path, meta in run_records(out):
        if meta["infra_error"]:
            continue
        if meta["cases_sha"] != cases_sha:
            raise SystemExit("The scenario file changed. Grade this run with its original scenarios.")
        done = path.parent / "judge.json"
        if judgeable(meta) and (
                args.dry_run or not done.exists() or json.loads(done.read_text())["judge_error"]):
            runs.append(path.parent)
    random.Random(args.seed).shuffle(runs)
    workspace = out.parent / f"judge-workspace-{out.name}"
    workspace.mkdir(exist_ok=True)
    sha = digest([Path(__file__).resolve()])
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for case, result in pool.map(lambda run: judge_one(run, workspace, scenarios, args.dry_run, sha), runs):
            print(json.dumps({"case": case, **({k: result[k] for k in ("scores", "judge_error")} if result else {})}),
                  flush=True)


def cmd_score(args):
    runs, direct = [], []
    for path, meta in run_records(args.out):
        if meta["kind"] in CONDITIONS:
            continue
        runs.append(meta)
        if not meta["infra_error"] and judgeable(meta):
            direct.append((path.with_name("judge.json"), meta))
    valid = [r for r in runs if not r["infra_error"]]
    by_case = {}
    for run in sorted(valid, key=lambda r: r["rep"]):
        by_case.setdefault(run["case"], []).append(run)
    rows, misses = [], Counter()
    reps = max((r["rep"] for r in valid), default=0)
    for case, group in sorted(by_case.items()):
        kind, expected = group[0]["kind"], group[0]["expected"]
        firsts = [r["first"] for r in group]
        rows.append([case, kind, expected, *verdict(kind, expected, firsts), ",".join(f or "-" for f in firsts)])
        misses.update((expected, f or "-") for f in firsts if outcome(kind, expected, f) == "fail")
    header = ["case", "kind", "expected", "passed", "no_route", "verdict", "first_invoked"]
    Path(args.scorecard or Path(args.out) / "routing-scorecard.tsv").write_text(
        "\n".join("\t".join(r) for r in [header, *rows]) + "\n")
    summary = {
        "cases": len(rows), "failed": [r[0] for r in rows if r[5] == "fail"],
        "inconclusive": [r[0] for r in rows if r[5] == "inconclusive"],
        "descriptions_to_revise": sorted({r[2] for r in rows if r[5] == "fail"}),
        "misses": [f"{e} -> {f} x{n}" for (e, f), n in misses.most_common()],
        "short_cases": [case for case, group in by_case.items() if len(group) < reps],
        "infra_errors": len(runs) - len(valid),
        "cost_usd": round(sum(r["cost_usd"] or 0 for r in runs), 2),
        "agents": sorted({r.get("agent", "claude") for r in valid}),
        "fingerprints": sorted({(r["runner_sha"], r["cases_sha"], r["plugins_sha"]) for r in valid}),
    }
    judged = [(meta, json.loads(p.read_text())) for p, meta in direct if p.exists()]
    summary["unjudged"] = len(direct) - len(judged)
    summary["judge_errors"] = sum(result["judge_error"] for _, result in judged)
    graded = [(meta, result["scores"]) for meta, result in judged if not result["judge_error"]]
    if graded:
        answers, skills = {}, {}
        for meta, scores in graded:
            answers.setdefault(meta["case"], (meta["expected"], []))[1].append(scores)
            tally = skills.setdefault(meta["expected"], [0, 0])
            tally[0] += all(scores)
            tally[1] += 1
        table = [[case, expected, str(len(s)), str(sum(map(all, s))), ",".join(str(sum(c)) for c in zip(*s))]
                 for case, (expected, s) in sorted(answers.items())]
        Path(args.answers or Path(args.out) / "direct-answers.tsv").write_text("\n".join("\t".join(r) for r in [
            ["case", "expected", "answers", "met_all", "check_passes"], *table]) + "\n")
        summary["direct_answers"] = {skill: f"{met}/{total}"
                                     for skill, (met, total) in sorted(skills.items())}
    print(json.dumps(summary, indent=1))


def write_loading_report(out, records):
    """Keep missing observations blank, including timings from older runs."""
    fields = ("agent", "case", "rep", "kind", "expected", "first", "calls_before_skill", "tool_calls",
              "shell_attempted", "interpreter_attempted", "elapsed_seconds", "cost_usd", "terminal_reason",
              "infra_error")
    tokens = ("input_tokens", "output_tokens", "cached_input_tokens", "cache_read_input_tokens",
              "cache_creation_input_tokens")
    with (Path(out) / "skill-loading.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow((*fields, *tokens))
        for _, meta in records:
            if meta["kind"] in CONDITIONS:
                usage = meta.get("usage") or {}
                writer.writerow([meta.get(k) for k in fields] + [usage.get(k) for k in tokens])


def cmd_compare(args):
    pairs, unjudged, off_route, valid = {}, [], [], []
    infra_errors = []
    records = run_records(args.out)
    arm = comparison_arm(meta["kind"] for _, meta in records)
    write_loading_report(args.out, records)
    for path, meta in records:
        if meta["kind"] not in CONDITIONS:
            continue
        if meta["infra_error"]:
            infra_errors.append(path.parent.name)
            continue
        valid.append(meta)
        if meta["kind"] == "forced" and meta["first"] != meta["expected"]:
            off_route.append(f"{path.parent.name}: {meta['first'] or '-'}")
            continue
        done = path.parent / "judge.json"
        result = json.loads(done.read_text()) if done.exists() else {"judge_error": True}
        if result["judge_error"]:
            unjudged.append(f"{path.parent.name}: {meta['terminal_reason']}")
        else:
            key = (meta["expected"], meta["case"].split("/", 1)[1], meta["rep"])
            pairs.setdefault(key, {})[meta["kind"]] = result["scores"]
    groups, incomplete = {}, []
    for (expected, scenario, rep), pair in pairs.items():
        if arm not in pair or "bare" not in pair:
            incomplete.append(f"{scenario} r{rep}")
            continue
        for kind, scores in pair.items():
            groups.setdefault((expected, scenario, kind), []).append(scores)
    rows = [[expected, scenario, cond, str(len(s)), str(sum(map(all, s))), ",".join(str(sum(c)) for c in zip(*s))]
            for (expected, scenario, cond), s in sorted(groups.items())]
    Path(args.ablation or Path(args.out) / "skill-ablation.tsv").write_text("\n".join("\t".join(r) for r in [
        ["expected", "scenario", "condition", "answers", "met_all", "check_passes"], *rows]) + "\n")
    totals = {}
    for expected, _, cond, answers, met, _ in rows:
        tally = totals.setdefault(expected, {c: [0, 0] for c in (arm, "bare")})[cond]
        tally[0] += int(met)
        tally[1] += int(answers)
    skills = {}
    for skill, tally in sorted(totals.items()):
        (met, count), (bare, bare_n) = tally[arm], tally["bare"]
        skills[skill] = f"{arm} {met}/{count} vs bare {bare}/{bare_n}: {effect(met, bare)}"
    firsts = Counter(m["first"] or "(none)" for m in valid if m["kind"] == arm)
    print(json.dumps({"skills": skills, "first_invoked": firsts, "forced_off_route": off_route,
                      "unjudged": unjudged, "unpaired": incomplete,
                      "infra_errors": infra_errors,
                      "cost_usd": round(sum(m["cost_usd"] or 0 for m in valid), 2),
                      "fingerprints": sorted({(m["runner_sha"], m["cases_sha"], m["plugins_sha"]) for m in valid})},
                     indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    runner = argparse.ArgumentParser(add_help=False)
    runner.add_argument("out")
    runner.add_argument("--reps", type=int, default=3)
    runner.add_argument("--model", help="use a specific model instead of the agent's configured default")
    runner.add_argument("--jobs", type=int, default=4)
    runner.add_argument("--agent", choices=AGENTS, default="claude")
    route = sub.add_parser("route", parents=[runner])
    route.add_argument("--only", default="", help="regular expression on case names")
    ablate = sub.add_parser("ablate", parents=[runner])
    ablate.add_argument("--scenarios", required=True, help="comma-separated scenario names")
    modes = ablate.add_mutually_exclusive_group()
    modes.add_argument("--natural", action="store_true", help="let the agent decide whether to use installed skills")
    modes.add_argument("--full", action="store_true", help="let the agent choose from the entire plugin snapshot")
    modes.add_argument("--inline", action="store_true", help="supply just the skill body with the task, no installation")
    judge = sub.add_parser("judge")
    judge.add_argument("out")
    judge.add_argument("--seed", type=int, default=20261208)
    judge.add_argument("--jobs", type=int, default=4)
    judge.add_argument("--dry-run", action="store_true", help="write judge prompts without calling Codex")
    score = sub.add_parser("score")
    score.add_argument("out")
    score.add_argument("--scorecard")
    score.add_argument("--answers")
    compare = sub.add_parser("compare")
    compare.add_argument("out")
    compare.add_argument("--ablation")
    sub.add_parser("hook").add_argument("state")
    args = parser.parse_args()
    if args.cmd == "hook":
        print(json.dumps(hook(Path(args.state), json.load(sys.stdin))))
    else:
        {"route": cmd_route, "ablate": cmd_ablate, "judge": cmd_judge, "score": cmd_score,
         "compare": cmd_compare}[args.cmd](args)
