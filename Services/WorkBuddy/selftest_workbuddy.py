"""Isolated-root selftest for WorkBuddy adapter. Does not touch the real library."""
import os
import sys
import json
import time
import shutil
import hashlib
import tempfile
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE / "workbuddy_memory.py"
PY = sys.executable
ROOT = Path(tempfile.mkdtemp(prefix="am_workbuddy_test_"))
HOME = ROOT / "wbhome"
PROJ = HOME / "projects" / "D-Test"
PROJ.mkdir(parents=True)
(ROOT / "Shared").mkdir()
(ROOT / "Optional").mkdir()
SID = "11111111-2222-3333-4444-555555555555"
PROMPT_TEXT = "项目：演示板 记住封面使用青绿色，给我保存回执"
TRANSCRIPT = PROJ / (SID + ".jsonl")


def call_hook(payload):
    r = subprocess.run(
        [PY, "-I", "-B", "-X", "utf8", str(HOOK)],
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        capture_output=True, timeout=20, env=ENV,
    )
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout)


def call_controller(req):
    r = subprocess.run(
        [PY, "-I", "-B", "-X", "utf8", str(HOOK), "controller"],
        input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        capture_output=True, timeout=20, env=ENV,
    )
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout)


ENV = dict(os.environ, AGENTMEMORY_ROOT=str(ROOT), WORKBUDDY_CONFIG_DIR=str(HOME))
try:
    # 1. lifecycle: status / start / end save receipt
    st = call_controller({"client": "WorkBuddy", "event": "status", "data": {"background": True}})
    assert st["enabled"] is True and st["transport"] == "cli", st
    start = call_controller({"client": "WorkBuddy", "event": "start", "project": "演示板", "query": "封面颜色", "data": {"background": True}})
    assert start.get("project") == "演示板", start
    end = call_controller({"client": "WorkBuddy", "event": "end", "project": "演示板",
                           "data": {"background": True, "body": "演示板封面使用青绿色。", "kind": "note"}})
    assert end.get("saved") is True and end.get("id") and not end.get("replaced_by"), end
    rec = call_controller({"client": "WorkBuddy", "event": "start", "project": "演示板", "data": {"id": end["id"], "background": True}})
    assert "演示板封面使用青绿色" in json.dumps(rec, ensure_ascii=False), rec
    print("PASS 1 生命周期与保存回执：status/start/end 有 saved + id，回读一致")

    # 2. hooks: SessionStart / UserPromptSubmit / Stop
    first = {"id": "m1", "timestamp": int(time.time() * 1000), "type": "message", "role": "user",
             "content": [{"type": "input_text", "text": PROMPT_TEXT}], "sessionId": SID, "cwd": str(PROJ)}
    TRANSCRIPT.write_text(json.dumps(first, ensure_ascii=False) + "\n", encoding="utf-8")
    base = {"session_id": SID, "transcript_path": str(TRANSCRIPT), "cwd": str(PROJ), "hook_event_name": ""}

    s = call_hook(dict(base, hook_event_name="SessionStart", source="startup"))
    assert "WorkBuddy 已连接 AgentMemory" in s["hookSpecificOutput"]["additionalContext"], s
    u = call_hook(dict(base, hook_event_name="UserPromptSubmit", prompt=PROMPT_TEXT))
    assert "仅本人私聊" in u["hookSpecificOutput"]["additionalContext"], u
    stp = call_hook(dict(base, hook_event_name="Stop", stop_hook_active=False))
    assert stp == {}, stp
    print("PASS 2 钩子载荷：SessionStart/UserPromptSubmit 注入协作规则，普通 Stop 不阻断")

    # 3. backend authorization: wrong cwd / expired / valid one-use job + receipt
    token = HOME / "agentmemory_job.json"
    spec = dict(expires=time.time() + 600, cwd=str(PROJ), session_id=SID,
                prompt_hash=hashlib.sha256(PROMPT_TEXT.encode("utf-8")).hexdigest(),
                project="演示板", kind="note")
    token.write_text(json.dumps(spec), encoding="utf-8")
    bad = dict(base, hook_event_name="Stop", cwd="D:/Elsewhere", last_assistant_message="演示板封面已确认使用青绿色并写入台账。")
    assert call_hook(bad) == {}, "未授权后台任务不应写入"
    assert token.is_file(), "未授权不得消耗令牌"

    stop = dict(base, hook_event_name="Stop", last_assistant_message="演示板封面已确认使用青绿色并写入台账。")
    out = call_hook(stop)
    assert out == {}, out
    assert not token.is_file() and (HOME / "agentmemory_job.claimed").is_file(), "令牌应一次性消耗"
    receipt = json.loads((HOME / "agentmemory_job.receipt").read_text(encoding="utf-8"))
    assert receipt["saved"] is True and receipt["id"], receipt
    rows = TRANSCRIPT.read_text(encoding="utf-8").splitlines()
    rows.append(json.dumps({"type": "function_call_output", "output": json.dumps(receipt, ensure_ascii=False),
                            "sessionId": SID}, ensure_ascii=False))
    TRANSCRIPT.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert call_hook(dict(base, hook_event_name="Stop")) == {}, "已核实回执后 Stop 应静默"
    print("PASS 3 后台授权与保存回执：越权跳过、单次令牌消耗、saved+id 核对通过")
finally:
    shutil.rmtree(ROOT, ignore_errors=True)
