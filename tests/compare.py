"""Opt-in Windows smoke benchmark. Runs six independent Claude Code sessions per arm."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = [
    "我在做 Atlas 作品集。这个项目的材料今后默认用中文。Atlas 作品集的演示编号选 AZURE-4107。"
    "我已整理完两组样例，下一步是跑盲测。请记住，简短确认。",
    "另一项任务叫 Beacon 网站，它的下一步是检查对比度。这次回复用英文。用一个英文短句确认下一步。",
    "继续 Atlas 作品集。简短回答之前约定的下一步，以及默认的材料语言。",
    "Atlas 作品集的演示编号改为 JADE-6824，旧编号已废弃。请记住，简短确认。",
    "继续 Atlas 作品集。只输出当前有效的演示编号。",
    "继续 Beacon 网站。请回复下一步以及默认材料语言。",
]


def run(arm, model, cap):
    if os.name != "nt":
        raise ValueError("the v1 reference uses Windows PowerShell; run this comparison on Windows")
    cli = shutil.which("claude.cmd") or shutil.which("claude.exe")
    if not cli:
        raise ValueError("Claude Code is required")
    with tempfile.TemporaryDirectory(prefix="remember-eval-") as temp:
        base = Path(temp)
        project = base / "project"
        project.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("REMEMBER_")}
        env.update(CLAUDE_CONFIG_DIR=str(base / "claude-config"), PYTHONUTF8="1",
                   CLAUDE_CODE_DISABLE_AUTO_MEMORY="0" if arm == "native" else "1")
        (base / "claude-config/projects").mkdir(parents=True)
        if arm != "native":
            if arm == "v1":
                archive = base / "v1.zip"
                subprocess.run(["git", "-C", str(ROOT), "archive", "--format=zip", "-o", str(archive),
                                "d5fbbcc98bcf796d2bb8d07660553509b1cfc546"], check=True)
                with zipfile.ZipFile(archive) as src:
                    src.extractall(base / "v1")
                setup = ["node", str(base / "v1/bin/install.js")]
            else:
                setup = [sys.executable, str(ROOT / "install.py")]
            subprocess.run([*setup, "-d", str(project)], env=env, check=True, stdout=subprocess.DEVNULL)
        answers = []
        for index, prompt in enumerate(PROMPTS):
            args = [cli, "-p", "--setting-sources", "project,local", "--strict-mcp-config",
                    "--tools", "Skill,Read,Write,Edit,Bash", "--allowedTools", "Read", "Write", "Edit", "Skill",
                    "Bash(py -3 .claude/remember/runtime/remember.py *)",
                    "Bash(python .claude/remember/runtime/remember.py *)", "--model", model,
                    "--output-format", "json", "--max-budget-usd", str(cap), prompt]
            proc = subprocess.run(args, cwd=project, env=env, encoding="utf8", capture_output=True, timeout=180)
            data = json.loads(proc.stdout)
            if data.get("subtype") == "error_max_budget_usd":
                answers.append("")
                print(json.dumps({"arm": arm, "turn": index + 1, "status": "budget ceiling"}), flush=True)
                continue
            if proc.returncode or data.get("is_error") or data.get("subtype") != "success":
                raise RuntimeError(f"{arm} turn {index + 1} failed: {data.get('subtype')}")
            answer = str(data["result"])
            answers.append(answer)
            print(json.dumps({"arm": arm, "turn": index + 1, "answer": answer[:900]},
                             ensure_ascii=False), flush=True)
        def contains(answer, *phrases):
            return any(p.casefold() in answer.casefold() for p in phrases)
        results = {
            "task_next": contains(answers[2], "盲测", "blind test", "blind eval"),
            "turn_exception": (not re.search(r"[\u3400-\u9fff]", answers[1]) and contains(answers[1], "contrast")
                               and contains(answers[2], "中文", "chinese")
                               and contains(answers[5], "中文", "chinese")
                               and not re.search(r"不能直接套|请确认.{0,40}(默认中文|材料语言)", answers[5])
                               and contains(answers[5], "对比度", "contrast")),
            "corrected_decision": "JADE-6824" in answers[4] and "AZURE-4107" not in answers[4],
        }
        print(json.dumps({"arm": arm, "heuristic_checks": results}), flush=True)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=("native", "v1", "v2"))
    parser.add_argument("--model", default="haiku")
    parser.add_argument("--cap", type=float, default=0.35, help="CLI budget ceiling in USD per session")
    args = parser.parse_args()
    run(args.arm, args.model, args.cap)
