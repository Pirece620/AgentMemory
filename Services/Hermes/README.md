# Hermes Agent 接入 AgentMemory

> 路径约定　请先在分享包解压根目录打开 PowerShell（此处可见 Services 和 Shared）。文中的 . 指该目录，.. 指上一级。写入宿主配置前，用 Resolve-Path 将包内路径转换为本机完整路径，或按宿主工作目录重新计算相对路径。

2026-12-31 核实并接入。Hermes（`$env:HERMES_HOME`）走两条路：

| 通道 | 文件 | 作用 | 状态 |
|---|---|---|---|
| MCP stdio | `config.yaml` → `mcp_servers.agent_memory` | 唯一入口 `controller`：start / end / inspect / team … | 已实测（start、end 有 saved + id 回执） |
| shell hook | `hooks.pre_llm_call` → `hermes_memory.py` | 每条真人消息自动召回，结果当步追加到用户消息 | 已实测（`hermes hooks doctor` 通过，0.9s） |
| 插件（system prompt） | `plugins\agentmemory\`（本目录 `plugin\` 是备份） | 人格分两段注入系统提示词：`agentmemory-persona`（性格模板）+ `agentmemory-duty`（职责/任务） | 已实测渲染（660 + 237 字），**新会话生效** |

Hermes 自己那套 `memory`（`memories\MEMORY.md`、`USER.md`，带字符上限）保持不动；AgentMemory 是外部记忆，两者并存，互不覆盖。

## 文件

- `hermes_memory.py` —— 钩子入口。stdin 收 Hermes 的 `{hook_event_name, session_id, cwd, extra{user_message}}`，只认 `pre_llm_call`；命中就起一个 `prompt-worker` 子进程做检索，stdout 返回 `{"context": "..."}`。
- `setup_hermes_hook.py` —— 用 `hermes config set hooks.pre_llm_call …` 注册钩子（Hermes 禁止直接改 config.yaml，必须走 CLI）。
- `allowlist_hermes_hook.py` —— 往 `shell-hooks-allowlist.json` 写首用同意（Hermes 的同意格式：event + command + approved_at + script_mtime_at_approval）。
- `selftest_hermes_hook.py` —— 不经 Hermes，直接喂 payload 测 worker / pre_llm_call / 无关事件 / 隐私文本四种情况。
- `plugin\` —— Hermes 插件 `agentmemory` 的备份（运行副本在 `$env:HERMES_HOME\plugins\agentmemory\`）。`register(ctx)` 里注册两个 system prompt section：`agentmemory-persona` 读 `activity.db` 里当前角色的 `cfg.persona`，`agentmemory-duty` 读 `cfg.goal`；角色默认「小七」，可用环境变量 `HERMES_AGENTMEMORY_ROLE` 或 `hermes config set plugins.config.agentmemory.role 运营` 改。只读 activity.db，按 mtime 缓存，读不到就跳过这一段。

## 人格注入（Hermes 插件）

Hermes 的 system prompt section 是**会话级冻结**的：`hermes plugins enable agentmemory` 之后，新开的会话才会带上人格两段（gateway 会提示 `deferred: system prompt (next session)`）。人格库改了之后同理，新会话生效。

```powershell
# 安装插件
python -B -X utf8 ./Services/install_client.py hermes
hermes plugins list --plain | Select-String agentmemory     # 应显示 not enabled user 1.0.0 agentmemory
hermes plugins enable agentmemory
hermes plugins doctor plugins\agentmemory                   # manifest / import / registration 通过
```

自检渲染（用 Hermes 自带 venv 的 python）：

```powershell
if (!$env:HERMES_HOME) { throw '请先设置 HERMES_HOME' }
hermes plugins list  # 检查插件加载状态，另开会话核对人格与职责
```

期望两行：`agentmemory-duty agentmemory after_memory 237`、`agentmemory-persona agentmemory after_memory 660`。

## 钩子的规则（对齐 DSH 自动召回与 Codex 适配器）

- 只在全局自动记忆开启时注入；`event=status` 关闭时整条跳过。
- 每条真人消息取一个 ≤72 字的话题；原文不外发，只有话题进检索。命中隐私特征（密码/密钥/token/邮箱/长数字/“不要记”）直接跳过。
- 单会话同一条记录最多注入 2 次（读 `am_injections` 计数），单次最多 4 条、≤1500 字；`stale` 与 `scope=persona` 的条目不注入。
- 每次注入都写 `am_injections`，`trigger=Hermes.pre_llm_call`，只存 ID、条数、字符数，不存正文。
- 没点名项目时先按消息里出现的项目名匹配（同 DSH 的 matchProject），仍没有就 `expand=true, auto=true` 跨项目检索（只取 project/global 作用域），块内跨项目条目会带 `project` 字段。
- 写库不归钩子管：仍由 Agent 按接入指南调 `controller` `end`。

## 安装 / 卸载

```powershell
# 1) MCP（已配好，新机器才需要）
#    config.yaml: mcp_servers.agent_memory = {command: <python.exe>, args: [-B, -X, utf8, .\Services\memory.py, mcp]}

# 2) 注册钩子
python -X utf8 .\Services\Hermes\setup_hermes_hook.py
python -X utf8 .\Services\Hermes\allowlist_hermes_hook.py

# 3) 验收
hermes hooks list
hermes hooks doctor
python -X utf8 .\Services\Hermes\selftest_hermes_hook.py

# 卸载（撤掉同意；再把 config.yaml 里的 hooks.pre_llm_call 清空）
hermes hooks list  # 核对实际注册命令后，用 hermes hooks revoke 撤销对应项
hermes config unset hooks.pre_llm_call
```

注意：`allowlist_hermes_hook.py` 记录脚本 mtime；以后改了 `hermes_memory.py`，`hermes hooks doctor` 会提示“script modified since approval”，重跑一次该脚本即可（或 `hermes hooks doctor` 按提示重新确认）。

## 已知边界

- 人格**已注入**（插件 `agentmemory`，两段：性格模板 + 职责），但只在**新会话**生效；旧会话（含启用前的对话）仍用启用前的 system prompt。`SOUL.md` 里那段 AgentMemory 协作规则保留不动，两者不冲突。
- 首用打招呼（firstrun 的 `mark_greeted`）没接；`start` 返回的 `first_use` 目前只在手动调用时可见。
- 钩子只在 Hermes 进程读到新配置后生效（`sync_from_config` 约 30 秒一次），改完 config 不用重启；插件则要 `hermes plugins enable` 后由 gateway 热重载，但 system prompt 段下个会话才带上。
