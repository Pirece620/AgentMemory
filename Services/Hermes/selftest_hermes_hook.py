"""Local self-test for the Hermes hook bridge (does not touch Hermes config)."""
import json
import os
import sys
import shutil
from pathlib import Path
import subprocess
import time

BRIDGE = Path(__file__).resolve().with_name("hermes_memory.py")
PY = sys.executable


def run(payload, args=()):
    t = time.time()
    r = subprocess.run([PY, "-X", "utf8", str(BRIDGE), *args], input=json.dumps(payload, ensure_ascii=False).encode(),
                       capture_output=True, timeout=120, cwd=str(BRIDGE.parent))
    print(f"--- {time.time() - t:.1f}s exit={r.returncode}")
    out = r.stdout.decode("utf8", "replace")
    err = r.stderr.decode("utf8", "replace")
    print("stdout:", out[:2000] if out else "(empty)")
    if err.strip():
        print("stderr:", err[-1500:])
    return out


sid = "hermes-hook-selftest-1"
print("== worker")
run(dict(sid=sid, project="", query="运营 人格 底色", cwd=str(BRIDGE.parents[2])), args=("prompt-worker",))
print("== hook pre_llm_call")
run(dict(hook_event_name="pre_llm_call", session_id=sid, cwd=str(BRIDGE.parents[2]),
         extra=dict(user_message="运营这个人格的底色改成了什么？", is_first_turn=False)))
print("== hook, unrelated event (should be silent)")
run(dict(hook_event_name="on_session_start", session_id=sid, cwd=str(BRIDGE.parents[2]), extra={}))
print("== hook, private text (should be silent)")
run(dict(hook_event_name="pre_llm_call", session_id=sid, cwd=str(BRIDGE.parents[2]),
         extra=dict(user_message="我的密码是 hunter2 帮我记一下")))

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
