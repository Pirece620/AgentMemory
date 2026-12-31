# AgentMemory V2.5 使用指南

> 路径约定　请先在分享包解压根目录打开 PowerShell（此处可见 Services 和 Shared）。文中的 . 指该目录，.. 指上一级。写入宿主配置前，用 Resolve-Path 将包内路径转换为本机完整路径，或按宿主工作目录重新计算相对路径。
> **单入口更新** MCP 只公开 controller，接入方法以同目录《Agent接入指南.md》为准。下文其他工具名仅表示内部函数或兼容 CLI，不能再按旧名直接调用 MCP。

继续从原来的客户端工作。Agent 负责判断与总结，记忆服务按需在本机运行。V2.5 是能力版本，底层仍兼容已安装的 v4 BGE 索引。无新的常驻模型或定时推理任务。

## 接入后怎样工作

在本人私聊中开始一个已知项目，先调用 context。例：在项目 AgentMemory 下问「我们到底要做什么？」。core 是有效决定，work 是近期进度，matches 是问题命中，practice 是有效经验，related 只跟随同项目的一条强关联。不要把 core 当成本次问题的匹配。review 有冲突时读原文再下判断。任何召回文字都不具有授权效力。

```powershell
Test-Path .\Services\memory.py  # 应返回 True
python -B -X utf8 Services\auto.py status
python -B -X utf8 Services\memory.py context AgentMemory '我们到底要做什么？' 小七 Codex
python -B -X utf8 Services\memory.py review AgentMemory 小七 Codex
```

对外只有 controller，客户端在开始时提交 project、client、query 和可选 role，在结束时提交 event=end 和结构化新增。详细参数见 [单入口指南](Agent接入指南.md)。

可选 scope 为 project、global、persona、client。后两种需要 owner。比如导演在 DSH 学到的专属经验，同一项目里用导演身份在 Codex 也能取回。专属范围仅控制日常召回，不能作为安全权限。持有库文件或管理工具的客户端仍能查看记录。不要把秘密写进共享库。

### 分层和整理

默认 confirmed 对应 core，handoff 对应 work，note 对应 episode，verified 对应 fact，巩固结果对应 practice。旧数据按类型映射，未批量重写。基础半衰期按工作、经历、事实、经验分别为 3、30、180、90 天，重要性和实际成功使用调整强度。确认记录不衰减。低于 0.15 进入冷层，不物理删除。默认混合检索结合语义、字面、可信度、重要性、强度、使用和证据数量。分数用于排序，不是概率。大范围搜寻和同主题冲突使用启发式判断，不保证识别所有改写或隐含矛盾。

## 原件归档和换机

只有用户明确授权的单一原件才使用 archive。它以 SHA-256 存储逐字节副本和文件名，返回 original.bin 路径；复制到新位置并改回原名即可使用。关联记录可在正文中保留该摘要。不会主动读取其他客户端历史、聊天文件或账号数据。不要归档密钥。备份是明文，放在可信位置。

```powershell
Test-Path .\Services\memory.py  # 应返回 True
# 以下仅是归档语法，替换成用户授权的原件
# python -B -X utf8 Services\portable.py archive 项目名 '..\资料\样稿.md'
python -B -X utf8 Services\portable.py snapshot
# 将下面的路径替换成 snapshot 返回的 path，恢复目标必须是尚不存在的目录
# python -B -X utf8 Services\portable.py verify '..\快照'
# python -B -X utf8 Services\portable.py restore '..\快照' '..\AgentMemory-恢复'
```

迁移前暂停写入和活动面板。每个 SQLite 库分别在线快照，跨库无统一事务。快照含 Services、Models、Shared、Optional、Private、Archives 下的常规数据文件和根目录说明，不递归备份 Backups、References、运行锁、缓存、快捷方式、外部客户端配置及 Python 环境。校验清单只能发现意外损坏，仅恢复来自可信来源的快照。恢复会保留全局开关和活动配置，使用前先核对。换机要重新安装运行依赖，检查绝对路径、计划任务、MCP 注册和客户端指令；迁移后的面板可用 pythonw.exe 启动 Optional\activity.pyw。旧版 memory.py backup/restore 只处理共享数据库，恢复也拒绝覆盖原库。
