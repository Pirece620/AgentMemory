"""Approve the AgentMemory hook in Hermes' shell-hook allowlist (same shape Hermes writes itself)."""
import json
import os
import sys
import shutil
from pathlib import Path
from datetime import datetime, timezone

HOME = Path(os.getenv("HERMES_HOME") or Path.home()/".hermes").resolve()
ALLOW = HOME / "shell-hooks-allowlist.json"
PY = sys.executable
SCRIPT = str(Path(__file__).resolve().with_name("hermes_memory.py"))
EVENT = "pre_llm_call"
COMMAND = f'"{PY}" -B -X utf8 "{SCRIPT}"'


def mtime_iso(path):
    return datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc).isoformat().replace("+00:00", "Z")


data = {"approvals": []}
if ALLOW.exists():
    data = json.loads(ALLOW.read_text(encoding="utf-8-sig") or "{}")
    data.setdefault("approvals", [])

entry = {
    "event": EVENT,
    "command": COMMAND,
    "approved_at": datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z"),
    "script_mtime_at_approval": mtime_iso(SCRIPT),
}
data["approvals"] = [e for e in data["approvals"]
                     if not (e.get("event") == EVENT and e.get("command") == COMMAND)] + [entry]
ALLOW.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
print("allowlist:", ALLOW, "entries:", len(data["approvals"]))
print(json.dumps(entry, ensure_ascii=False))

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
