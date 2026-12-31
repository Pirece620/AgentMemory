# WorkBuddy 接入 AgentMemory

2026-12-31 核实并接入。WorkBuddy 5.13.2（配置目录 `~/.workbuddy`，可用 `WORKBUDDY_CONFIG_DIR` 覆盖）走两条路：

| 通道 | 位置 | 作用 | 状态 |
|---|---|---|---|
| MCP stdio | `~/.workbuddy/mcp.json` → `mcpServers.agent_memory` | 唯一入口 `controller`：status / start / end / inspect / team … | 已实测（client=WorkBuddy，status/start 返回 enabled=true，CLI 与 MCP 两路均通） |
| 本地 Hooks | `~/.workbuddy/settings.json` → `hooks` 的 `SessionStart` / `UserPromptSubmit` / `Stop` | 启动与每条真人消息注入协作规则和自动召回；Stop 核对后台授权与保存回执 | 已安装配置并通过隔离库自检；新会话生效，钩子信任需用户在 WorkBuddy 核对 |

底层持久化仍由 `Services/memory.py` 的 `controller` 独占，WorkBuddy 侧只做适配与核对。

## 文件

- `workbuddy_memory.py` —— 钩子与 CLI 入口。stdin 收 WorkBuddy 的 `{session_id, transcript_path, cwd, hook_event_name, prompt, last_assistant_message, background_tasks, session_crons, ...}`。`controller` 子命令仅放行 `client=WorkBuddy` 与白名单事件，CLI 优先、MCP 备用；`prompt-worker` 子进程做检索，避免把原文送进 MCP。
- `setup_workbuddy.py` —— `install` / `check` / `remove` / `authorize`。`install` 仅合并 `settings.json` 的 `hooks` 并留备份，不代替用户授予信任。
- `selftest_workbuddy.py` —— 用临时 `AGENTMEMORY_ROOT` 跑完整生命周期、钩子载荷、后台授权与保存回执，不碰真实库。

## 自动召回与注入规则（对齐 DSH / Codex / Hermes）

- 仅全局自动记忆开启时注入；`event=status` 关闭时整条跳过。
- 每条真人消息取 ≤72 字话题；原文不外发，只有话题进检索。隐私特征（密码/密钥/token/邮箱/长数字/「不要记」）直接跳过。
- 单会话同一条记录最多注入 2 次（查 `am_injections`），单次最多 4 条、≤1500 字；`stale` 与 `scope=persona` 条目不注入。
- 每次注入写 `am_injections`，`trigger=WorkBuddy.UserPromptSubmit`，只存 ID、条数、字符数，不存正文。
- 未点名项目时先按消息中的项目名匹配，再按 `cwd` 解析 `am_bindings`；仍无则按当前项目上下文处理，不猜测。
- 写库不归钩子管：仍由 Agent 按接入指南调 `controller` `end`。

## 后台授权与保存回执

- Stop 钩子收到 `background_tasks` 或 `session_crons` 时，默认**不自动写记忆**，只提示未获显式授权。
- 显式后台任务须先用 `authorize` 生成单次令牌 `~/.workbuddy/agentmemory_job.json`（含 `expires` / `cwd` / `session_id` / `prompt_hash` / `project`）。Stop 钩子核对会话记录首条用户消息哈希与 cwd 后才允许提交，令牌一次性消耗（改名为 `.claimed`）。
- 提交时 `data.background=true`，写 `end` 后必须核实 `saved=true`、`id` 非空且 `replaced_by` 为空；回执落 `~/.workbuddy/agentmemory_job.receipt`。结果不明先查证，不重复提交。
- 普通前台轮次只核对会话 JSONL 中是否已有保存回执，不阻断、不自动补写。

## 安装 / 卸载 / 验收

```bash
python -B -X utf8 ./Services/WorkBuddy/setup_workbuddy.py install
python -B -X utf8 ./Services/WorkBuddy/setup_workbuddy.py check
python -B -X utf8 ./Services/WorkBuddy/selftest_workbuddy.py

# 需要显式后台单次授权时
python -B -X utf8 ./Services/WorkBuddy/setup_workbuddy.py authorize --project 项目名 --session-id <uuid> --ttl 600

# 卸载（只移除本组件钩子，个人库与其他配置保留）
python -B -X utf8 ./Services/WorkBuddy/setup_workbuddy.py remove
```

自检结果（2026-12-31，隔离库）：PASS 1 生命周期与保存回执、PASS 2 钩子载荷、PASS 3 后台授权与保存回执。

## 已知边界

- Hooks 在 WorkBuddy 启动时读取快照；`install` 后需新开会话并确认钩子信任状态才生效。
- 人格由 WorkBuddy 自身的 `SOUL.md` / `IDENTITY.md` / `USER.md` 与用户级 `MEMORY.md` 注入；AgentMemory 的 `start` 另按 `role=小七` 返回人格与记忆上下文，两者并存互不覆盖。
- 首次使用打招呼（`firstrun.mark_greeted`）未接；`start` 返回的 `first_use` 仅在手动调用时可见。
- 会话 JSONL 位于 `~/.workbuddy/projects/<项目目录>/<session_id>.jsonl`；复杂多轮的工具输出回执扫描以 16MB 尾部窗口为限。
