# 小七记忆（DeepSeek 原生）

> 路径约定　请先在分享包解压根目录打开 PowerShell（此处可见 Services 和 Shared）。文中的 . 指该目录，.. 指上一级。写入宿主配置前，用 Resolve-Path 将包内路径转换为本机完整路径，或按宿主工作目录重新计算相对路径。

`dsh-jingye-memory-deepseek` 是 `dsh-jingye-memory` 的 **DSH 原生适配 + 中转**：不再通过 `@deepseek-ai/dsh-mcp-client` 起 MCP stdio 服务，而是由 DSH 宿主插件直接注册原生工具 **`jingye_memory`**，并把人格与记忆都接到 `.`。数据与旧版完全共用。

## 一、原生工具 `jingye_memory`

| 参数 | 说明 |
|---|---|
| `event` | 事件名，省略按 `start` 处理 |
| `project` | 项目名 |
| `query` | `start` 的检索问题或任务描述 |
| `client` | 客户端名；DSH 会话留空即 `DSH` |
| `role` | 人格名；留空用主控 |
| `data` | 事件数据对象 |

支持的事件：`start` / `end` / `status` / `on` / `off` / `summary` / `inspect` / `maintain` / `manual` / `help` / `report_status` / `report_read` / `report_done` / `report_sent` / `report_release` / `report_resume`。

工具内部每次 spawn 一次 `python -B -X utf8 .\Services\memory.py controller`（stdin JSON → stdout JSON）。

## 二、中转（人格注入 + 自动召回 + 回合核对）

宿主插件在 `index.js` 里做三件事，全部只读 `.`：

1. **人格注入**：`ctx.systemPrompt.section({ name: 'jingye-memory-persona', order: 5 })`，内容来自 `memory.py controller start` 返回的 `persona.role`（当前主控「小七」，自称「鲸鲸」，来源 `activity.db` 的 `cfg.persona`）。启动时刷新一次，之后每 60 秒刷新；失败保留上一份。
2. **会话开始自动召回**：监听 `agent/created` / `agent/session-start`，用全局默认项目（`status.project`，当前「通用」）调 `controller start`（`data.background=true`，不领取任务），把 `context.core/work/practice/consolidate` 压成最多约 1800 字的项目记忆，缓存在该会话里；子代理（`origin=subagent/side`）跳过。
3. **记忆协作规则**：`ctx.systemPrompt.section({ name: 'jingye-memory-rules', order: 6 })`，告诉当前 Agent 何时调 `jingye_memory`（开工 `start`、收尾 `end`、仅用户要求时 `on/off/summary/manual/maintain`），并把上面自动召回的项目记忆附在后面。

> 说明：回合结束的“提炼并提交”由当前 Agent 按这段规则调用 `jingye_memory(event="end")` 完成；中转负责注入规则、检查全局开关（controller 端 `end` 会先看 `status.enabled`）并回读结果，不用额外模型。会话中途才加载插件时，已存在的会话不会补召回（只拿到规则段）；新建或恢复的会话才会自动召回。

## 三、前台复盘提醒

`client.js` 在会话头部挂一个不可见组件，每 30 秒（以及窗口获得焦点、页面重新可见时）向 `POST /jingye-memory/visible` 报告当前前台 `sessionId`。宿主收到后用 `report_poll` 领取复盘任务，把提示词排进该会话（让当前会话用 `jingye_memory` 的 `report_read` / `report_done` 回执），再 `report_sent`。会话已切走则 `report_release`。

## 四、侧栏面板「小七记忆」

`client.js` 注册：

- `sidebar.panellist`：id `jingye-memory`，order 7，label「小七记忆」，图标是一本记忆册；
- `main`：key `jingye-memory`，页面是只读的七张卡片：

| 卡片 | 内容 | 数据来源 |
|---|---|---|
| 记忆库 | 有效/总记录数；最近 60 条有效记忆，点开看全文、来源、主题与层 | `records` + `am_policy`（排除 `am_stale`、被替代、撤回） |
| 人格 | 主控名、来源、旧名、人格提示词全文、工作目标 | `memory.persona('小七')` |
| 用户档案 | 偏好/决策习惯/协作规则，每条带依据与时间 | `memory_profile` 表 |
| 项目档案 | 每个项目的有效记忆数、最近活动、摘要与细节 | `memory_projects()` |
| 日报与周报 | `Optional\每日整理\*.md`、`Optional\每周复盘\*.md` 清单，点开读原文 | 整理文件 |
| 索引与图谱 | `用户档案.md`、`项目档案.md`、`记忆索引.md`、`记忆图谱.md`、`热层.md`、`定时整理与前台回执.md` 原文 | Optional 文件 |
| 任务台账 | `am_tasks`：open/active/blocked/done/dropped，目标、计划、验收、结果 | `governance.tasks` |
| 错误记忆 | `am_errors`：报错签名、现象、原因、修复、验证、命中次数 | `governance.errors` |
| 保鲜与注入日志 | 状态分布、过期未复核条目、`am_injections` 最近 30 条（只记 ID/条数/字符数） | `governance` |
| 中转状态 | 全局自动记忆开关、默认项目、在线客户端、复盘任务队列、调度元数据 | `am_dispatch_meta` / `am_online` / `am_jobs` |

面板只读，不提供写入/删除按钮；写入仍走 `jingye_memory` 工具（且受全局开关和用户授权约束）。

宿主新增三个只读 API（`auth: 'required'`，仅 owner；方法 GET）：

- `GET /jingye-memory/api/overview` → `Services\panel_api.py overview`
- `GET /jingye-memory/api/record?id=<id>` → `panel_api.py record <id>`
- `GET /jingye-memory/api/file?name=<name>` → `panel_api.py file <name>`（只允许白名单：上述 Optional 根文件，或 `每日整理/…`、`每周复盘/…` 下的 `.md`）

`panel_api.py` 只读 `memory.db` / `activity.db` / `Optional` 下整理文件，不写库、不改原文、不读 `..\本地知识库`。

## 五、数据在哪里

- 共享记忆：`.\Shared\memory.db`
- 人格库：`.\Optional\activity.db`（`profiles.cfg.persona`）
- 可读索引/图谱：`.\Optional\记忆索引.md`、`记忆图谱.md`
- 整理文件：`.\Optional\每日整理\`、`每周复盘\`、`用户档案.md`、`项目档案.md`
- BGE 模型：`.\Models\bge-small-zh-v1.5\`

## 六、与旧插件的关系

- 旧 `dsh-jingye-memory`（MCP stdio 版，`mcp__jingye_memory__controller`）已禁用但文件保留，可切回；两者不能同时启用（会争用 `/jingye-memory/visible` 路由与同一套提醒）。
- `dsh-remembers` 仍安装着（它的「她的记忆」入口还在），但它的 Python 后端没有运行；AgentMemory 的中转与它互不依赖。若要只保留 AgentMemory，可在插件页停用 `dsh-remembers`。
- 若工具缺失：确认 `python`、`.\Services\memory.py`、`panel_api.py` 存在，且本插件在 Plugins 中已启用。

## 七、V2.6 治理层（2026-12-31）

- 工具事件新增：`verify / seal / stale / protect / commit / tasks / errors / promote / bind / governance / injections`（详见 `.\使用说明.md`「记忆治理层」）。
- `start` 新增 `data.workspace`（按 `am_bindings` 解析项目）、`data.session`（会话级 contextual 记忆）、`data.inject`（写注入日志）。返回的 `context.tasks` 是未完成任务。
- 自动召回在 `agent/pre-step` 里完成：取最近一条真人消息作为 `query` 调 `start`（`data.auto=true`、`expand=true`），把渲染好的记忆块作为一条插件来源的 `user` 消息（`source.kind=plugin:dsh-jingye-memory-deepseek`、`form=recall`）追加到 `decision.messages`，**当步生效**。DSH 0.4 的顺序是先 `systemPrompt.assemble()` 再跑 `agent/pre-step`，所以召回不能写进 systemPrompt 段（否则晚一步）；该段现在只放稳定的协作规则。同一问题 30 秒内、同消息的后续步骤不重复注入；渲染块带 `[YYYY-MM-DD]` 日期前缀、生效条件/不适用条件；单会话同一条记录最多注入 2 次（全被滤掉时保留第一条），总长 ≤1800 字。
- 没点名项目时：先按工作区绑定解析，否则用全局默认项目（`data.auto` 让 `control.start` 回落到 `status.project`/通用），当前项目没命中再跨项目检索（`expand`），渲染时给跨项目条目标出项目名。此前默认项目为空、且 `renderContext` 没输出 `ctx.matches`，导致自动召回“装了但没东西”。
- 冷启动：`apply()` 里同步预热一次 `controller start`（约 0.1–1 秒）填人格与开关缓存，保证 DSH 重启后的第一次 systemPrompt 组装就有人格；之后仍每 60 秒异步刷新。
- 每次实际注入会再调一次 `start`（只带 `inject`）写 `am_injections`；失败不影响对话。
- `panel_api.py overview` 新增 `governance` 字段；`record` 新增 `lifecycle` 与 `meta`。
- 备份：`.\Backups\pre-governance-20261231-073405`（Services、memory.db、sessions.db、插件目录）。
- 隔离自测：`python -B -X utf8 .\Services\selftest_governance.py`（46 项）。

## 八、V2.7 人格日记与成长（2026-12-31）

- 新面板卡片「人格日记与成长」：最近人格日记（本地生成 / Agent 写）、人格观察（观察中/候选/已确认/已退休，显示证据条数与场合）、偏好候选、默认/备用 Agent 与单 winner 说明。只读；确认/写入仍通过 `jingye_memory` 工具（且需用户明确要求）。
- 工具事件新增：`growth`、`diary`、`preferences`、`knowledge`、`dispatch_policy`；`end` 的 `data` 新增 `observations`。
- `start` 返回的 `context.traits`（durable 特质）会渲染为自动召回块里的「人格成长」行；`ctx.diary_hint` 是上一条日记的引子（未默认渲染，供扩展）。
- 分发任务 `report_poll` 返回的 `task.kind` 可能是 `report` 或 `diary`；`dispatch()` 已按 kind 切换提示词，日记任务读当天入库材料并写 `Optional\人格日记\<day>.md`。
- `panel_api` 文件白名单新增 `人格日记/…`、`知识库/…`；`overview.governance` 新增 `traits`、`preferences`、`diaries`、`dispatch_policy`、`knowledge`。
- 知识库（V2.9，记忆治理流程的副产品，只留知识）：面板新增「知识库」卡，列出 `.\知识库\<项目>-知识.md`（只含 active 的 `fact` 已验证知识 + `practice` 可复用经验，带六要素与来源 ID；按主题分节），点开读原文；输入问题走 `GET /jingye-memory/api/knowledge?q=…` 做 BGE 向量检索（`panel_api.py knowledge`）。索引在 `知识库\.index\kb.db`，未变化块按 hash 复用向量；每日整理、`promote apply`、`distill` 后自动重建；工具 `event=knowledge` 支持 `build/search/status`。
- 隔离自测：`python -B -X utf8 .\Services\selftest_growth.py`（37 项）+ `selftest_governance.py`（46 项）。

## 九、V2.10 分享与迁移（2026-12-31）

- 工具事件新增 `share`（preview/make/verify）与 `migrate`（copy）；描述见 `.\使用说明.md`「分享与迁移」。
- 规则：迁移 = 整个 `.` 文件夹拷贝走；分享 = 只复制功能部分并清空蓝色数据（个人数据）——保留 `Services\*`、`Models\`（可 no-models）、文档、`共享记忆与人格养成流程图.canvas`、`Shared\README.md`、`Optional\activity.pyw`；清空 memory.db/activity.db/sessions.db/索引/图谱/档案/日报周报/人格日记/知识库/Backups/Private/日志；分享包内置零记录 `Shared\memory.db` 与空结构 `Optional\activity.db`。
- 空库兼容：`control.handle` 在人格库为空时返回空白身份（`source=未配置人格（空库）`），不会因找不到「小七」而崩；自测验证空库可写入/召回。
- 幂等/安全：目标已存在直接拒绝；目标不能与当前 AgentMemory 目录互相包含；`share.py` 不联网、不调用外部模型。
- 已实测生成 `..\AgentMemory-分享包`（42 文件、约 144.5 MB、records=0、profiles=0、ok=true）；隔离自测 `selftest_share.py` 15/15。

## 十、V2.11 首次使用（安装即用，2026-12-31）

- 工具事件新增 `firstrun`（state/setup/templates/customize/random/mark_greeted）。`start` 返回新增 `first_use`（是否已初始化、语言、存储位置、记忆权限、人格、记录/角色/知识库数量、是否已打招呼、可用模板）。
- 首次调用 controller 时 `Services\bootstrap.py` 自动完成：空库建表、人格库为空则写默认模板「小七」（`Services\templates\personas.json`）、全新存储默认开启自动记忆（默认项目 通用）、记录语言 zh-CN 与存储位置；已有库只补登记，不改人格/不覆盖已有关闭的自动记忆开关。
- 插件在 `agent/pre-step` 检测 `first_use.greeted === false` 时，追加一条插件来源的提示消息让模型用 1–2 句打招呼并展示当前人格、记忆目录、记录数，然后调 `firstrun mark_greeted` 只打一次；已有安装自动视为已打招呼。
- 面板首页状态行改为「已就绪：人格 … · 存储 … · N 条有效记忆 / M 条总记录 · 安装即用」。
- 分享包为空库，首次启动自动完成初始化，无需手工配置。自测：`selftest_firstrun.py` 22/22、`selftest_share.py` 16/16；插件已重载 applied。

## 十一、V2.12 性格模板与职责分层（2026-12-31）

- 性格层（`cfg.persona`）与职责层（`cfg.goal`）严格分开：`memory.persona()` 返回 `role`（性格）、`goal` / `duty`（职责）。小七的 `persona` 去掉「（主控）」，`goal` 以「职责：主控。」开头。
- 插件新增 systemPrompt 段 `jingye-memory-duty`（order 7），内容为 `## 当前职责（职责与任务，来自人格库 goal；性格模板只管怎么说话，两者分开）` + goal；`mem.persona.goal` 随 `refreshPersona` / 冷启动同步刷新。
- 首次使用模板 `Services\templates\personas.json` 拆成 `persona`（纯性格）与 `duty`（默认职责），`bootstrap` 写入 `goal = duty`；`firstrun customize` 的 `persona` / `goal` 可分别覆盖。
- 文档 `人格与性格模板.md` 重写为「性格层 / 职责层」两套表；画布「职责与任务」节点与图例同步；自测 `selftest_firstrun.py` 23/23。

## 十二、V2.13 分工与一人一库（2026-12-31）

- 新增 `Services\team.py`：主库登记 `am_libraries` / `am_delegations` / `am_cards`；子人格独立库 `Shared\personas\<名字>.db`。
- `control.handle` 入口在 `bootstrap.ensure_initialized()` 之后，对 `start/end/manual/summary/inspect` 且 `role` 为子人格时调 `team.enter_role(role)` 切到子库，`finally` 恢复；子人格 start 不带 `first_use`、不触发首次打招呼。
- 新增 `team` 事件：overview / libraries / create / delegate / inbox / accept / submit / cards / verdict / search / read；`_team()` 做权限收口：主控可看所有库、分任务、收卡片（`budget_chars` 字符硬截断，超出进 `skipped`）、verdict（accept/merge 写回主库留痕 hash，reject 不写）、跨库 search/read；子人格只能 inbox/accept/submit/overview/search/read 且只碰自己的库；指定 `library=小七` 读主库也会被拒。
- 插件 `EVENTS` 加 `team`，`DESCRIPTION` 补分工说明；`panel_api.overview()` 加 `team = team.overview('小七')`，`client.js` 新增「分工与人格库」只读卡片；已重载 applied。
- `share.py` 的 `DATA_PATHS` / `verify_share` / `make_share` 加入 `Shared/personas`（清空并保留空目录）。
- 自测：`selftest_team.py` 42/42；回归 `selftest_governance.py` 46/46、`selftest_growth.py` 43/43、`selftest_firstrun.py` 23/23、`selftest_share.py` 16/16。
- 文档：`使用说明.md`「分工与一人一库（V2.13）」、`Agent接入指南.md`「分工与一人一库事件（V2.13）」、`人格与性格模板.md` 补子人格库说明。

## 十三、DSH 插件位置与 Services 分享备份（2026-12-31）

- **运行插件**：`.\Services\dsh-jingye-memory-deepseek`（DSH desktop profile 的 `package.json` / `pnpm-lock.yaml` 用 `link:./Services/dsh-jingye-memory-deepseek`，`node_modules\dsh-jingye-memory-deepseek` 指向此目录）。
- **分享备份**：`.\Services\dsh-jingye-memory-deepseek` 是运行插件的同内容副本，只为随 `Services\` 自动进入分享包，不参与 DSH 加载；改动运行插件后同步覆盖这份备份。两份文件：`index.js`、`client.js`、`package.json`、`cordis.patch.yml`、`locale/`、`docs/`、`icon.svg`。
- `share.py` 复制整个 `Services\`，因此备份随分享包分发；接入步骤见 `.\Agent接入指南.md`「DSH 原生插件接入（Services 里是分享备份）」。
