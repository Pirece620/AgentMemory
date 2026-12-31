"""AgentMemory 人格注入（Hermes 插件）。

把 .\\Optional\\activity.db 里的当前人格分两段注入系统提示词，和 DSH 插件的分层一致：

* `agentmemory-persona` —— 性格模板（cfg["persona"]）：身份、语气、表达边界、称呼。
* `agentmemory-duty`    —— 职责与任务（cfg["goal"]）：管什么、验收什么。

两段都在每个新会话开始时渲染一次（Hermes 的 system prompt section 是会话级冻结的），
改了人格库后要新开会话才生效。只读 activity.db，不写、不调模型。
角色默认「小七」，可用环境变量 HERMES_AGENTMEMORY_ROLE 或 config.yaml 的 plugins.config.agentmemory.role 覆盖。
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

_here = Path(__file__).resolve()
_link = _here.with_name("package-root.txt")
_root = Path(os.getenv("AGENTMEMORY_ROOT") or ((_link.parent / _link.read_text("utf8").strip()) if _link.exists() else _here.parents[3]))
ACTIVITY_DB = Path(os.getenv("AGENTMEMORY_ACTIVITY_DB") or _root/"Optional"/"activity.db").resolve()
DEFAULT_ROLE = "小七"
PERSONA_ID = "agentmemory-persona"
DUTY_ID = "agentmemory-duty"
MAX_CHARS = 3800

_cache: dict[str, tuple[float, dict]] = {}


def _cfg_for(role: str) -> dict:
    """读 activity.db profiles.cfg；按 mtime 缓存，读不到就返回空 dict。"""
    try:
        mtime = ACTIVITY_DB.stat().st_mtime
    except OSError:
        return {}
    hit = _cache.get(role)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        with sqlite3.connect(ACTIVITY_DB.as_uri()+"?mode=ro", uri=True) as c:
            rows = dict(c.execute("SELECT name, cfg FROM profiles").fetchall())
    except sqlite3.Error:
        return {}
    names = [role] if role in rows else []
    names += [n for n in ("默认",) if n in rows]
    if not names:
        return {}
    cfg = json.loads(rows[names[0]])
    _cache[role] = (mtime, cfg)
    return cfg


def _role_of(ctx=None) -> str:
    env = os.environ.get("HERMES_AGENTMEMORY_ROLE", "").strip()
    if env:
        return env
    if ctx is not None:
        try:
            cfg = ctx.get_config("role", "")
        except Exception:
            cfg = ""
        if isinstance(cfg, str) and cfg.strip():
            return cfg.strip()
    return DEFAULT_ROLE


def persona_text(role: str) -> str:
    cfg = _cfg_for(role)
    body = str(cfg.get("persona") or cfg.get("goal") or "").strip()
    if not body:
        return ""
    name = cfg.get("name") or role
    head = f"## 性格模板（AgentMemory 人格：{name}）\n"
    tail = ("\n\n这一段只管怎么说话、怎么称呼：事实、数字、条件、风险和完成程度不因口吻改变。"
            "职责与任务见下一段。")
    return (head + body + tail)[:MAX_CHARS]


def duty_text(role: str) -> str:
    cfg = _cfg_for(role)
    duty = str(cfg.get("goal") or "").strip()
    if not duty:
        return ""
    head = f"## 职责与任务（AgentMemory 人格库 goal：{role}）\n"
    tail = "\n\n这一段是职责与任务；性格模板只管怎么说话，两者分开。"
    return (head + duty + tail)[:MAX_CHARS]


def register(ctx):
    role = _role_of(ctx=ctx)
    ctx.register_system_prompt_section(
        PERSONA_ID, lambda _info: persona_text(role), position="after_memory", max_chars=MAX_CHARS)
    ctx.register_system_prompt_section(
        DUTY_ID, lambda _info: duty_text(role), position="after_memory", max_chars=MAX_CHARS)


__all__ = ["register", "persona_text", "duty_text"]

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
