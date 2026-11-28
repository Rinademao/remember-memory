"""Install or upgrade Remember in one project using only the Python standard library."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone

from runtime.store import connect, database_root, migrate

ROOT = Path(__file__).resolve().parent
EVENTS = ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd")
V1_SKILLS = {
    "31ae1e328b0a1b2ef78ba3460b91b0687b13bbb6b04fed038a5d0a161cb6ef3d",
    "64e1d388ac10107776b554fe801cc2debe5a3ce3315892549d566e8ab8cb1ff5",
    "26fb666819df70534e0cd9585e6390b8dfc4b920cdb02a2b4eb116f13595d600",
}


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        temp = Path(f.name)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def hook_command(project):
    return shlex.join([Path(sys.executable).as_posix(),
                       (project / ".claude/remember/runtime/remember.py").as_posix(), "hook"])


def old_command(cmd, project):
    match = re.fullmatch(r'(?:powershell(?:\.exe)?|pwsh(?:\.exe)?) -NoProfile -ExecutionPolicy Bypass -File "([^"]+)"',
                         cmd.strip(), re.I)
    if not match:
        return False
    path = match[1].replace("\\", "/")
    for placeholder in ("${CLAUDE_PROJECT_DIR}", "$CLAUDE_PROJECT_DIR", "{{PROJECT_DIR}}"):
        if path.startswith(placeholder + "/"):
            path = project.as_posix() + path[len(placeholder):]
            break
    p = project / Path(path)
    return (p.parent == project / ".claude/scripts" and
            p.name in ("auto-save.ps1", "archive-pending.ps1", "load-last-chat.ps1"))


def remove_hooks(settings, matches):
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("hooks must be a JSON object")
    for name in EVENTS:
        if name not in hooks:
            continue
        groups = []
        for group in hooks.get(name, []):
            remaining = []
            for h in group["hooks"]:
                cmd = h.get("command", "")
                if h.get("type") == "command" and matches(cmd):
                    continue
                remaining.append(h)
            if remaining:
                groups.append({**group, "hooks": remaining})
        hooks[name] = groups


def merge(settings, command, previous, project):
    remove_hooks(settings, lambda cmd: cmd in (command, previous) or old_command(cmd, project))
    hooks = settings.setdefault("hooks", {})
    for name in EVENTS:
        hook = {"type": "command", "shell": "bash", "command": command, "timeout": 60}
        hooks.setdefault(name, []).append({"hooks": [hook]})
    return settings


def install(args):
    project = Path(args.dir).resolve(strict=True)
    claude = project / ".claude"
    folder = claude / "remember"
    settings = claude / "settings.local.json"
    shared_settings = claude / "settings.json"
    manifest = folder / "installed.json"
    old = json.loads(manifest.read_text("utf-8-sig")) if manifest.exists() else {}
    command = hook_command(project)
    custom = os.getenv("REMEMBER_DB_DIR") or old.get("database_root")
    memory, base = database_root(project, custom)
    conf = {}
    if not args.no_settings and settings.exists():
        conf = json.loads(settings.read_text("utf-8-sig"))
        if not isinstance(conf, dict):
            raise ValueError("settings.local.json must be an object")
    group = merge(conf, command, old.get("command"), project)
    shared_rewrite = None
    if not args.no_settings and shared_settings.is_file():
        shared = json.loads(shared_settings.read_text("utf-8-sig"))
        if not isinstance(shared, dict):
            raise ValueError("settings.json must be an object")
        before = json.dumps(shared, ensure_ascii=False)
        remove_hooks(shared, lambda cmd: old_command(cmd, project))
        if json.dumps(shared, ensure_ascii=False) != before:
            shared_rewrite = (json.dumps(shared, ensure_ascii=False, indent=2) + "\n").encode()
    planned = {f"remember/runtime/{f.name}": f.read_bytes() for f in (ROOT / "runtime").glob("*.py")}
    for name, src in [("remember", ROOT / "SKILL.md"), ("distill", ROOT / "skills/distill/SKILL.md")]:
        planned[f"skills/{name}/SKILL.md"] = src.read_bytes()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backups = folder / "backups" / stamp

    # A manifest distinguishes local edits from unmodified files on later upgrades.
    for rel, data in planned.items():
        dest = claude / rel
        if dest.exists() and dest.read_bytes() != data and not args.force:
            content = dest.read_bytes()
            managed = hashlib.sha256(content).hexdigest() == old.get("files", {}).get(rel)
            legacy = hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest() in V1_SKILLS
            if not managed and not legacy:
                raise ValueError(f"locally modified: {dest}; use --force to back up and replace")
    for rel, data in planned.items():
        dest = claude / rel
        if dest.exists() and dest.read_bytes() == data:
            continue
        if dest.exists():
            atomic_write(backups / rel, dest.read_bytes())
        atomic_write(dest, data)
    db = connect(memory)
    try:
        with db:
            imported = migrate(db, project)
    finally:
        db.close()
    for private in (memory, folder / "backups"):
        exclusion = private / ".gitignore"
        if not exclusion.exists():
            atomic_write(exclusion, b"*\n")
    if not args.no_settings:
        data = (json.dumps(group, ensure_ascii=False, indent=2) + "\n").encode()
        if not settings.exists() or settings.read_bytes() != data:
            if settings.exists():
                atomic_write(backups / "settings.local.json", settings.read_bytes())
            atomic_write(settings, data)
        if shared_rewrite is not None:
            atomic_write(backups / "settings.json", shared_settings.read_bytes())
            atomic_write(shared_settings, shared_rewrite)
    else:
        print(json.dumps(group, ensure_ascii=False, indent=2))
    state = {"command": command if not args.no_settings else old.get("command"), "database_root": custom,
             "files": {k: hashlib.sha256(v).hexdigest() for k, v in planned.items()}}
    atomic_write(manifest, (json.dumps(state, indent=2) + "\n").encode())
    print(f"Remember 2 installed in {project}; imported {imported} legacy source(s).")
    if not args.no_settings:
        print("Open a new Claude Code session in this folder to activate Remember.")
    if backups.exists():
        print(f"Backup: {backups}")
    if base is not None and (base / "memory.sqlite3").is_file():
        print("Old unscoped database kept at " + str(base / "memory.sqlite3")
              + ". See README for adopting it into one project.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-d", "--dir", default=".")
    parser.add_argument("--no-settings", action="store_true")
    parser.add_argument("-f", "--force", action="store_true")
    parser.add_argument("-p", "--persona", help="accepted for v1 installer compatibility")
    parser.add_argument("-m", "--marker", help="accepted for v1 installer compatibility")
    try:
        install(parser.parse_args())
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        sys.exit(f"Remember installer: {exc}")
