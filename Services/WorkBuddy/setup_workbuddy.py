"""WorkBuddy setup for AgentMemory. No trust changes. Python 3.11+."""
import os
import sys
import json
import time
import hashlib
import subprocess
import argparse
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE / "workbuddy_memory.py"
SERVICE = HERE.parent / "memory.py"
HOME = Path(os.environ.get("WORKBUDDY_CONFIG_DIR") or Path.home() / ".workbuddy")
SETTINGS = HOME / "settings.json"
MCP = HOME / "mcp.json"
EVENTS = ["SessionStart", "UserPromptSubmit", "Stop"]
PY = sys.executable


def dump(v):
    return json.dumps(v, ensure_ascii=False)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def cmd_line():
    return subprocess.list2cmdline([PY, "-I", "-B", "-X", "utf8", str(HOOK)])


def entry():
    return {"hooks": [{"type": "command", "command": cmd_line(), "timeout": 15}]}


def owned(r):
    return any("workbuddy_memory.py" in h.get("command", "") for h in r.get("hooks", []))


def mcp_ok():
    if not MCP.is_file():
        return False
    try:
        srv = json.loads(MCP.read_text(encoding="utf-8-sig")).get("mcpServers", {}).get("agent_memory", {})
    except Exception:
        return False
    args = [str(a).replace("\\", "/").lower() for a in srv.get("args", [])]
    target = str(SERVICE).replace("\\", "/").lower()
    return target in args and "mcp" in args and srv.get("disabled") is not True


def swap(path, value):
    raw = path.read_bytes() if path.exists() else None
    text = (raw or b"").decode("utf-8-sig")
    if json.loads(text) == value:
        return None
    backup = HOME / "agentmemory-backups" / str(time.time_ns())
    backup.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (backup / path.name).write_bytes(raw)
    temp = backup / (path.name + ".new")
    temp.write_bytes((dump(value) + "\n").encode("utf-8"))
    os.replace(temp, path)
    return backup


def install(remove=False):
    require(HOOK.is_file() and SERVICE.is_file(), "请先解压完整 AgentMemory 分享包。")
    require(mcp_ok(), "MCP 缺少 agent_memory 入口，请先配置 ~/.workbuddy/mcp.json 指向 Services/memory.py mcp")
    require(not SETTINGS.is_symlink(), "settings.json 是符号链接，请手动合并。")
    data = json.loads(SETTINGS.read_text(encoding="utf-8-sig")) if SETTINGS.exists() else {}
    groups = data.setdefault("hooks", {})
    e = entry()
    for name in EVENTS:
        items = groups.get(name, [])
        for r in items:
            if owned(r):
                require(r == e, "发现其他版本的 WorkBuddy 记忆钩子，未修改。")
        rest = [r for r in items if r != e]
        if not remove:
            rest.append(e)
        if rest:
            groups[name] = rest
        else:
            groups.pop(name, None)
    if not groups:
        data.pop("hooks", None)
    b = swap(SETTINGS, data)
    print(("已卸载 WorkBuddy 接入钩子，个人库未动。" if remove else "已安装 WorkBuddy 接入钩子；新会话生效，需在 WorkBuddy 审核/信任钩子。"))
    if b:
        print("原配置备份", b)
    else:
        print("配置没有变化。")


def check():
    require(mcp_ok(), "MCP 配置缺失、禁用或路径不符")
    data = json.loads(SETTINGS.read_text(encoding="utf-8-sig")) if SETTINGS.exists() else {}
    groups = data.get("hooks", {})
    e = entry()
    require(all(groups.get(k, []).count(e) == 1 for k in EVENTS), "Hooks 缺失或命令路径不符")
    r = subprocess.run(
        [PY, "-I", "-B", "-X", "utf8", str(HOOK), "controller"],
        input=b'{"client":"WorkBuddy","event":"status","data":{"background":true}}',
        capture_output=True, timeout=20,
    )
    require(r.returncode == 0, "controller 调用失败：" + r.stderr.decode("utf-8", "replace")[:200])
    out = json.loads(r.stdout)
    print("MCP 与 Hooks 配置匹配；自动记忆开关", out.get("enabled"), "；传输", out.get("transport"))
    print("信任状态需由用户在 WorkBuddy 内核对。")


def authorize(args):
    require(args.project, "authorize 需要 --project")
    cwd = args.cwd or os.getcwd()
    sid = args.session_id or ""
    prompt_hash = ""
    if sid:
        cands = sorted((HOME / "projects").glob("*/*" + sid + "*.jsonl"), reverse=True)
        require(bool(cands), "找不到该 session_id 对应的会话记录")
        with cands[0].open("rb") as f:
            first = json.loads(f.readline())
        if first.get("sessionId") != sid:
            first = None
        require(first is not None, "会话记录 sessionId 不匹配")
        texts = [c.get("text", "") for c in first.get("content", []) if isinstance(c, dict) and c.get("type") == "input_text"]
        require(bool(texts), "会话首条消息中没有 input_text")
        prompt_hash = hashlib.sha256(texts[0].encode("utf-8")).hexdigest()
    else:
        require(args.prompt, "authorize 需要 --prompt 或 --session-id")
        prompt_hash = hashlib.sha256(args.prompt.encode("utf-8")).hexdigest()
    spec = dict(
        expires=time.time() + args.ttl, cwd=cwd, session_id=sid,
        prompt_hash=prompt_hash, project=args.project, kind=args.kind,
    )
    (HOME / "agentmemory_job.json").write_text(dump(spec), encoding="utf-8")
    print("已写入单次后台授权令牌（TTL", args.ttl, "秒），下一次匹配的 Stop 钩子将自动核验收据并消耗令牌。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["install", "check", "remove", "authorize"])
    ap.add_argument("--project", default="")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--session-id", default="")
    ap.add_argument("--cwd", default="")
    ap.add_argument("--ttl", type=int, default=600)
    ap.add_argument("--kind", default="note")
    args = ap.parse_args()
    if args.op == "authorize":
        authorize(args)
    elif args.op == "check":
        check()
    else:
        install(args.op == "remove")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("操作停止：", exc)
        sys.exit(1)
