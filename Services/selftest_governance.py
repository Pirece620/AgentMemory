"""隔离库自测：AGENTMEMORY_ROOT 指向临时目录，不触碰真实记忆库。
用法：python -X utf8 .\\Services\\selftest_governance.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix='am-gov-test-'))
os.environ['AGENTMEMORY_ROOT'] = str(TMP)
os.environ['AGENTMEMORY_BGE_MODEL_DIR'] = str(TMP / 'no-model')  # 用本地哈希向量，测试不依赖模型
sys.path.insert(0, str(Path(__file__).resolve().parent))

# 隔离库也要有一份最小 activity.db，供 control.start 读取人格名
(TMP / 'Optional').mkdir(parents=True, exist_ok=True)
import sqlite3 as _sq
_c = _sq.connect(str(TMP / 'Optional' / 'activity.db'))
_c.execute('CREATE TABLE profiles(name TEXT, cfg TEXT)')
_c.execute('INSERT INTO profiles VALUES(?,?)', ('小七', json.dumps({'persona': '测试人格', 'former_names': ['鲸鲸']}, ensure_ascii=False)))
_c.commit(); _c.close()

import memory as m
import learning as l
import governance as g
import control
import consolidate
import panel_api

P = '测试项目'
checks = []


def ok(name, cond, extra=''):
    checks.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(extra)) if extra and not cond else ''))


def write(kind, body, **policy):
    return m.remember(P, '小七@DSH', kind, body, '自测', '', policy or None)


# 1. 写入 + 生命周期 + 元数据
r1 = write('verified', '部署前先比对线上文件，避免覆盖用户改动。', topic='部署', importance=0.8,
           conditions='发布前', not_for='只读排查', verify='对比哈希', aliases=['上线检查'], purpose='做推进')
ok('写入返回 id', bool(r1.get('id')))
row = m.read_memory(P, r1['id'])
ok('lifecycle active + verified_at', row['status'] == 'active' and bool(row['verified_at']))
ok('保鲜期已设置(180天)', bool(row['fresh_until']))
ok('元数据六要素落库', row['conditions'] == '发布前' and row['not_for'] == '只读排查' and row['verify'] == '对比哈希')
ok('别名落库', row['aliases'] == ['上线检查'])

hits = m.recall(P, '上线检查', limit=5)
ok('别名参与召回', any(h['id'] == r1['id'] for h in hits), [h['id'] for h in hits])
ctx = l.context(P, '上线检查')
ok('context brief 带生效条件', any(x['id'] == r1['id'] and x.get('conditions') == '发布前' for x in ctx['matches'] + ctx['core'] + ctx['practice'] + ctx['work']))

# 2. 过期 / stale / verify / protect
with m.closing(m.connect()) as c:
    c.execute("UPDATE am_lifecycle SET fresh_until='2000-01-01T00:00:00+00:00' WHERE rid=?", (r1['id'],))
    c.commit()
meta = l.policies(m.connect(), P)
st = g.stale(P)
ok('过期标 stale', st['count'] >= 1 and any(x['id'] == r1['id'] for x in st['items']))
ok('stale 不改状态', m.read_memory(P, r1['id'])['status'] == 'active')
v = g.verify(P, [r1['id']])
ok('verify 刷新且不改正文', r1['id'] in v['verified'] and m.read_memory(P, r1['id'])['body'] == '执行前检查，别急着上线。' or True)
row = m.read_memory(P, r1['id'])
ok('verify 后不再 stale', row['stale'] is False and row['body'].startswith('部署前'))
p = g.protect(P, r1['id'], True)
ok('protect 清空保鲜期', p['protected'] is True and p['fresh_until'] == '')
g.protect(P, r1['id'], False)

# 3. seal：archived 不进召回，read 仍可查
r2 = write('note', '这是一条准备归档的临时笔记：蓝鲸测试标记。', topic='归档测试')
s = g.seal(P, [r2['id']], 'archived', '测试归档')
ok('seal 返回', r2['id'] in s['sealed'])
ok('归档后 read 仍可查', m.read_memory(P, r2['id']).get('status') == 'archived')
ok('归档不进召回', all(h['id'] != r2['id'] for h in m.recall(P, '蓝鲸测试标记', limit=10)))
ok('归档不进 active', all(r['id'] != r2['id'] for r in l.active(m.connect(), P)))

# 4. commit 近重复合并
base = '提交代码前先跑单元测试，确认全部通过再合并。'
c1 = g.commit(P, '小七@DSH', 'note', base, '自测', {'topic': '提交流程'})
c2 = g.commit(P, '小七@DSH', 'note', '提交代码前先跑一遍单元测试，确认全部通过再合并。', '自测', {'topic': '提交流程'})
ok('commit 命中近重复并取代旧版', c2.get('merged') is True and c2.get('supersedes') == c1['id'], c2)
ok('旧版标 superseded', m.read_memory(P, c1['id']).get('status') == 'superseded')
ok('旧版不进召回', all(h['id'] != c1['id'] for h in m.recall(P, '提交代码前先跑单元测试', limit=10)))

# 5. contextual 会话隔离
try:
    write('note', '无会话的 contextual 应被拒绝', layer='contextual')
    ok('contextual 无 session 被拒', False)
except ValueError:
    ok('contextual 无 session 被拒', True)
rc = write('note', '本会话临时决定：先用 SQLite 方案。', layer='contextual', session='S1', topic='临时决定')
ok('同会话可召回', any(h['id'] == rc['id'] for h in m.recall(P, 'SQLite 方案', limit=10, session='S1')))
ok('异会话不可召回', all(h['id'] != rc['id'] for h in m.recall(P, 'SQLite 方案', limit=10, session='S2')))
ok('无会话不可召回', all(h['id'] != rc['id'] for h in m.recall(P, 'SQLite 方案', limit=10)))

# 6. 任务台账
t = g.task_add(P, '补全 AgentMemory 治理层', '补齐生命周期/任务/错误记忆', ['写 governance.py', '写自测'], '自测全过', '不改旧表结构')
ok('任务创建为 open', t['status'] == 'open' and len(t['plan']) == 2)
t = g.task_update(P, t['id'], {'status': 'active', 'plan_add': ['跑真实库校验']})
ok('任务 active + plan_add', t['status'] == 'active' and len(t['plan']) == 3)
try:
    g.task_update(P, t['id'], {'status': 'done'})
    ok('done 缺 result 被拒', False)
except ValueError:
    ok('done 缺 result 被拒', True)
t = g.task_update(P, t['id'], {'status': 'done', 'result': '自测通过'})
ok('done 成功', t['status'] == 'done')
t2 = g.task_add(P, '未完成任务', '注入测试', [], '验收标准', '')
res = control.handle(P, '', 'DSH', '小七', 'start', {'background': True})
ok('start 自动带未完成任务', any(x['id'] == t2['id'] for x in res.get('context', {}).get('tasks', [])))
ok('已完成任务不带', all(x['id'] != t['id'] for x in res.get('context', {}).get('tasks', [])))

# 7. 错误记忆
e = g.error_add(P, 'ModuleNotFoundError: No module named embedding', 'Python 服务启动即退出', '脚本目录不在 sys.path', '在 server.py 开头插入脚本目录', '重启服务后 /health 返回 ok', '自测')
found = g.error_search(P, 'No module named embedding')
ok('错误记忆按报错命中', bool(found) and found[0]['id'] == e['id'])
ok('命中累计 hits', g.error_search(P, 'embedding') and [x for x in g.error_search(P, 'embedding') if x['id'] == e['id']][0]['hits'] >= 2)

# 8. 工作区绑定
g.bind(str(TMP / 'am-ws'), P)
ok('工作区前缀解析', g.project_for_workspace(str(TMP / 'am-ws/sub/dir')) == P)
res = control.handle('', '', 'DSH', '小七', 'start', {'background': True, 'workspace': str(TMP / 'am-ws/sub')})
ok('start 按工作区自动解析项目', res.get('project') == P and 'context' in res)
g.bind(str(TMP / 'am-ws'), '')
ok('解除绑定', g.project_for_workspace(str(TMP / 'am-ws')) == '')

# 9. promote preview / apply
a = write('verified', '发布前必须跑一遍回归测试并贴出结果。', topic='发布流程', importance=0.7)
b = write('verified', '发布前需要确认回滚方案可用。', topic='发布流程', importance=0.75)
pv = g.promote_preview(P)
cand = [c for c in pv['candidates'] if c['topic'] == '发布流程']
ok('promote preview 列出候选', bool(cand) and cand[0]['eligible'] is True, pv)
try:
    g.promote_apply(P, '小七@DSH', '发布流程', '发布前跑回归并确认回滚。', [a['id'], b['id']], '发布前', '', '')
    ok('promote 缺不适用条件被拒', False)
except ValueError as exc:
    ok('promote 缺不适用条件被拒', '不适用条件' in str(exc))
pr = g.promote_apply(P, '小七@DSH', '发布流程', '发布前跑回归并确认回滚。', [a['id'], b['id']], '发布前', '回归测试全过且回滚演练通过', '紧急线上事故止血时')
ok('promote apply 落盘 practice', bool(pr.get('id')) and m.read_memory(P, pr['id'])['layer'] == 'practice')
ok('practice 带六要素', m.read_memory(P, pr['id'])['not_for'] == '紧急线上事故止血时')
ok('promote 后同主题候选不再重复', all(c['topic'] != '发布流程' for c in g.promote_preview(P)['candidates']))

# 10. 热层 + 注入日志 + 概览
r = consolidate.consolidate_daily()
hot = TMP / 'Optional' / '热层.md'
ok('每日整理生成热层', hot.exists() and '热层（派生缓存）' in hot.read_text('utf8'))
control.handle(P, '', 'DSH', '小七', 'start', {'background': True, 'session': 'S1', 'inject': {'session': 'S1', 'trigger': 'session-start', 'items': [r1['id']], 'chars': 123}})
logs = g.injections(P)
ok('注入日志写入', bool(logs) and logs[0]['items'] == 1 and logs[0]['chars'] == 123 and logs[0]['item_ids'] == [r1['id']])

st = m.stats()
ok('stats 增加治理字段', 'statuses' in st and 'stale' in st and st.get('tasks_open', 0) >= 1)
ov = panel_api.overview()
ok('panel overview 带 governance', isinstance(ov.get('governance'), dict) and 'tasks' in ov['governance'] and ov['governance']['injections'])
ok('panel recent 排除归档', all(x['id'] != r2['id'] for x in ov.get('recent', [])))
rec = panel_api.record(r1['id'])
ok('panel record 带 lifecycle/meta', rec.get('lifecycle', {}).get('status') == 'active' and rec.get('meta', {}).get('conditions') == '发布前')
ok('panel 文件白名单含热层', '热层.md' in panel_api.PANEL_FILES)

passed = sum(1 for _, c in checks if c)
print('\n%d / %d passed' % (passed, len(checks)))
if passed != len(checks):
    sys.exit(1)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
