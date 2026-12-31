"""Register the AgentMemory pre_llm_call hook in Hermes config via `hermes config set`."""
import json
import os
import sys
import shutil
from pathlib import Path
import subprocess

HERMES = os.getenv("HERMES_CLI") or shutil.which("hermes") or str(Path(os.getenv("HERMES_HOME") or Path.home()/".hermes")/"bin"/"hermes.cmd")
PY = sys.executable
SCRIPT = str(Path(__file__).resolve().with_name("hermes_memory.py"))

command = f'"{PY}" -B -X utf8 "{SCRIPT}"'
value = json.dumps([{"command": command, "timeout": 30}], ensure_ascii=False)

r = subprocess.run([HERMES, "config", "set", "hooks.pre_llm_call", value],
                   capture_output=True, text=True, timeout=240)
print("exit", r.returncode)
print(r.stdout[-2000:])
print(r.stderr[-2000:])
print("command string:", command)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
