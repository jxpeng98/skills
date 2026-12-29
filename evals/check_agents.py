"""Check local skill discovery with installed CLIs, without starting a model turn."""
import argparse
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

if __package__:
    from .run_skills import AGENTS, REPO, setup
else:
    from run_skills import AGENTS, REPO, setup


def codex_skills(plugins):
    """Exercise the same workspace layout as the Codex behavior tests."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        workspace, _ = setup(root, dict(agent="codex", kind="direct", available=None), plugins)
        home = root / "home"
        home.mkdir()
        with subprocess.Popen(["codex", "app-server"], cwd=workspace, text=True,
                              env={**os.environ, "CODEX_HOME": str(home), "HOME": str(home)},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            timer = threading.Timer(30, proc.kill)
            timer.start()
            try:
                def request(method, params, uid=None):
                    message = dict(method=method, params=params)
                    if uid is not None:
                        message["id"] = uid
                    print(json.dumps(message), file=proc.stdin, flush=True)
                    if uid is not None:
                        for line in proc.stdout:
                            reply = json.loads(line)
                            if reply.get("id") == uid:
                                if "error" in reply:
                                    raise RuntimeError(reply["error"])
                                return reply["result"]
                        raise RuntimeError(f"Codex stopped before replying to {method}")

                request("initialize", {"clientInfo": {"name": "skills_check", "version": "1"}}, 0)
                request("initialized", {})
                data = request("skills/list", {"cwds": [str(workspace)], "forceReload": True}, 1)["data"][0]
                if data["errors"]:
                    raise RuntimeError(data["errors"])
                return {s["name"] for s in data["skills"] if s["enabled"] and
                        Path(s["path"]) == workspace / ".agents/skills" / s["name"] / "SKILL.md"}
            finally:
                proc.stdin.close()
                timer.cancel()
                proc.terminate()


def check(agent, plugins):
    inventory = {p: {f.parent.name for f in p.glob("skills/*/SKILL.md")}
                 for p in sorted(plugins.iterdir()) if p.is_dir()}
    expected = set().union(*inventory.values())
    if not expected or len(expected) != sum(map(len, inventory.values())) or not all(inventory.values()):
        raise ValueError("Expected nonempty plugins with unique skill names")
    if agent == "codex":
        actual = codex_skills(plugins)
        if actual != expected:
            raise ValueError(f"Codex skill mismatch: missing {expected - actual}, extra {actual - expected}")
    else:
        for plugin, names in inventory.items():
            result = subprocess.run([agent, "plugin", "validate", "--strict", "--json", str(plugin)],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise ValueError(result.stderr or result.stdout)
            report = json.loads(result.stdout)
            if agent == "claude":
                if set(report["provides"]["skills"]) != {f"{plugin.name}:{name}" for name in names}:
                    raise ValueError(f"Claude Code skill names differ in {plugin}")
            elif report["components"]["skills"] != len(names) or report["name"] != plugin.name:
                raise ValueError(f"Antigravity plugin name or skill count differs in {plugin}")
    print(f"{agent}: {len(expected)} skills across {len(inventory)} plugins")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugins-root", type=Path, default=REPO / "plugins")
    parser.add_argument("--agent", choices=AGENTS, action="append", help="repeat to select multiple CLIs")
    args = parser.parse_args()
    failures = []
    for agent in args.agent or AGENTS:
        try:
            check(agent, args.plugins_root.resolve())
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, KeyError) as error:
            failures.append(f"{agent}: {error}")
    if failures:
        parser.exit(1, "\n".join(failures) + "\n")
