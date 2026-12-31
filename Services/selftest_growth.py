"""隔离库自测：人格日记 / 自动沉淀 / 人格成长 / 统一执行策略 / 知识同步。
用法：python -X utf8 .\\Services\\selftest_growth.py
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix='am-growth-test-'))
os.environ['AGENTMEMORY_ROOT'] = str(TMP)
os.environ['AGENTMEMORY_BGE_MODEL_DIR'] = str(TMP / 'no-model')
sys.path.insert(0, str(Path(__file__).resolve().parent))
(TMP / 'Optional').mkdir(parents=True, exist_ok=True)
_c = sqlite3.connect(str(TMP / 'Optional' / 'activity.db'))
_c.execute('CREATE TABLE profiles(name TEXT, cfg TEXT)')
_c.execute('INSERT INTO profiles VALUES(?,?)', ('小七', json.dumps({'persona': '测试人格', 'goal': '主控'}, ensure_ascii=False)))
_c.commit(); _c.close()

import memory as m
import learning as l
import growth as gr
import control
import dispatch
import consolidate
import panel_api

P = '成长测试'
checks = []
DAY = '2026-12-31'


def ok(name, cond, extra=''):
    checks.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(extra)) if extra and not cond else ''))


def write(kind, body, **policy):
    return m.remember(P, '小七@DSH', kind, body, '自测', '', policy or None)


# 准备：几条当天记录（created 是今天本地日期）
r1 = write('verified', '用户偏好：说话直接，先给结论和依据。', topic='沟通偏好', importance=0.9)
r2 = write('verified', '用户要求：不写逐字聊天和凭据，只记非敏感要点。', topic='记忆边界', importance=0.9)
r3 = write('verified', '用户习惯：每次改完先跑自测再汇报。', topic='协作习惯', importance=0.9)
records = m.recall(P, '', 20)
day_local = consolidate._local_date(m.read_memory(P, r1['id'])['created'])
print('records:', len(records), 'day_local:', day_local)

# 1) 人格日记：本地生成、同日幂等、Agent 版优先
d1 = gr.generate_diary(day_local, '小七')
ok('本地日记生成', d1.get('kind') == 'local' and '今天记下了' in d1.get('lines', '') and Path(d1['path']).exists(), d1)
ok('日记引用真实记录', '说话直接' in d1['lines'] or '先给结论' in d1['lines'] or '自测' in d1['lines'])
d1b = gr.generate_diary(day_local, '小七')
ok('同日幂等', d1b.get('skipped') is False or d1b.get('kind') == 'local')
# 证据：用一条记录 -> 观察
obs1 = gr.observe('小七', '我说话直接，先给结论和依据', [r1['id']], P)
ok('观察创建 tentative', obs1['status'] == 'tentative' and obs1['hits'] == 1 and obs1['created'] is True, obs1)
# Agent 版日记覆盖本地版；再跑本地生成保留 Agent 版
agent_d = gr.set_diary(day_local, '今天记住了要说话直接，先给结论再给依据。\n还有一条：不写逐字聊天和凭据。', '小七')
ok('Agent 版日记写入', agent_d['kind'] == 'agent' and Path(agent_d['path']).exists())
d_after = gr.generate_diary(day_local, '小七')
ok('本地生成不覆盖 Agent 版', d_after.get('kind') == 'agent' and d_after.get('skipped') is True, d_after)

# 2) 偏好候选：自动提取 -> 确认才写档案
added = gr.extract_preferences(day_local)
cands = gr.list_preferences('candidate')
ok('自动提取偏好候选', len(added) >= 1 and len(cands) >= 1, added)
target = next((c for c in cands if '说话直接' in c['text']), cands[0])
res = gr.confirm_preference(target['id'], '沟通2')
prof = m.memory_profile()
ok('确认偏好写入用户档案', any(x['key'] == '沟通2' and x['value'] == target['text'] for x in prof['profile']), prof)
ok('确认后状态 confirmed', any(p['id'] == target['id'] and p['status'] == 'confirmed' for p in gr.list_preferences('confirmed')))
rej = gr.list_preferences('candidate')
if rej:
    gr.reject_preference(rej[0]['id'], '测试')
    ok('忽略偏好候选', any(p['status'] == 'rejected' for p in gr.list_preferences('rejected')))

# 3) 人格成长：证据门槛 + 用户确认 + durable 注入
o2 = gr.observe('小七', '我说话直接，先给结论和依据', [r2['id']], P)
ok('相似观察合并证据', o2['id'] == obs1['id'] and o2['hits'] == 2 and o2['status'] == 'tentative', o2)
try:
    gr.confirm_trait(obs1['id'])
    ok('证据不足拒绝 confirm', False)
except ValueError as exc:
    ok('证据不足拒绝 confirm', '证据不足' in str(exc))
# 第三条证据（跨项目场景 → 两个场合）
other = m.remember('另一个项目', '小七@DSH', 'verified', '另一个场合里也先给结论再给依据。', '自测', '', {'topic': '沟通'})
o3 = gr.observe('小七', '我说话直接，先给结论和依据', [r3['id'], other['id']], P)
ok('3 条证据 + 跨场合 → ready', o3['status'] == 'ready' and o3['hits'] >= 3 and len(o3['scenes']) >= 2, o3)
sw = gr.sweep()
ok('sweep 统计', sw.get('ready', 0) >= 1, sw)
dur = gr.confirm_trait(obs1['id'], '用户')
ok('用户确认 → durable', dur['status'] == 'durable' and dur['confirmed_by'] == '用户')
lines = gr.durable_lines('小七')
ok('durable 注入行', any('说话直接' in x for x in lines), lines)
ok('durable 不因 sweep 降级', gr.sweep() and any(t['status'] == 'durable' for t in gr.list_traits('小七')))
# control 事件
c1 = control.handle(P, '', 'DSH', '小七', 'growth', {'op': 'list'})
ok('control growth list', any(t['id'] == obs1['id'] for t in c1['traits']))
c2 = control.handle(P, '', 'DSH', '小七', 'diary', {'op': 'list', 'persona': '小七'})
ok('control diary list', any(d['day'] == day_local for d in c2['diaries']))
c3 = control.handle(P, '', 'DSH', '小七', 'preferences', {'op': 'list'})
ok('control preferences list', isinstance(c3.get('preferences'), list))

# 4) 知识库：记忆治理流程的副产品，只留 knowledge（fact + practice）
import knowledge as kb
pr = m.remember(P, '小七@DSH', 'note', '发布前跑回归测试并确认回滚方案。', '自测', '', {'layer': 'practice', 'topic': '发布流程', 'importance': 0.9, 'conditions': '发布前', 'verify': '回归通过', 'not_for': '紧急止血'})
b = kb.build()
kbdir = Path(b['dir'])
ok('生成按项目的知识 md', len(b['files']) >= 1 and all(f['name'].endswith('-知识.md') and (kbdir / f['name']).exists() for f in b['files']), b.get('files'))
ok('生成 README 与向量索引', (kbdir / 'README.md').exists() and (kbdir / '.index' / 'kb.db').exists())
ok('向量索引有块', b['chunks'] >= 2, b['chunks'])
res = kb.search('发布前 回归测试 回滚方案', 5)
ok('知识库向量检索命中 practice 经验', len(res) >= 1 and any('发布前跑回归' in r['text'] and r['text'].find('生效条件') >= 0 for r in res), [r['file'] for r in res])
all_md = '\n'.join((kbdir / f['name']).read_text('utf8') for f in b['files'])
ok('知识库只留知识（含 fact/practice、带六要素）', '说话直接' in all_md and '发布前跑回归' in all_md and '生效条件' in all_md and '不适用条件' in all_md)
ok('知识库不含日报/任务/档案/日记分节', not any(line.strip() in ('## 用户档案', '## 任务台账', '## 日报（最近）', '## 已确认偏好（preferences confirmed）', '## 已确认人格特质（durable）') for line in all_md.splitlines()))
b2 = kb.build()
ok('无变化重建块数稳定', b2['chunks'] == b['chunks'])
ok('panel 读取人格日记白名单', panel_api.file_text('人格日记/' + day_local + '.md')['name'].endswith('.md'))
ok('panel 读取知识库文件', panel_api.file_text('知识库/' + b['files'][0]['name'])['name'].endswith('-知识.md'))

# 5) 统一执行策略：默认/备用 + 单 winner + 日记任务闭环
ok('默认策略为空', dispatch.policy('get').get('preferred_agent') == '')
pol = dispatch.policy('set', {'preferred_agent': 'dsh', 'fallback_agents': ['codex', 'hermes']})
ok('政策设置', pol['preferred_agent'] == 'dsh' and pol['fallback_agents'] == ['codex', 'hermes'])
m.auto_memory('on', P)
# 先让 dsh 上线
dispatch.claim('dsh', False)
with dispatch.closing(dispatch.queue()) as c, c:
    c.execute("INSERT OR REPLACE INTO am_jobs(day,state,updated,digest,detail,kind) VALUES('2026-12-30','pending',?,?,?,'report')", (dispatch.now(), 'd', json.dumps({'daily': 1, 'weekly': None, 'week_records': 0})))
    c.execute("INSERT OR REPLACE INTO am_jobs(day,state,updated,digest,detail,kind) VALUES('diary:2026-12-31','pending',?,?,?,'diary')", (dispatch.now(), 'dd', json.dumps({'kind': 'diary', 'records': 3})))
t_codex = dispatch.claim('codex', False)
ok('非默认 Agent 不抢单（reserved 给 dsh）', t_codex is None, t_codex)
t_dsh = dispatch.claim('dsh', False)
ok('默认 Agent 领到任务', bool(t_dsh) and t_dsh.get('recipient') == 'dsh', t_dsh)
# 同一任务再次领取（另一个实例）不会拿到同一份
t_other = dispatch.claim('codex', False)
ok('同一任务只允许一个实例（再领拿不到已 offered 的）', t_other is None or t_other.get('day') != t_dsh.get('day'), t_other)
# 日记任务回执：读到当天材料，写 Agent 日记
td = dispatch.claim('dsh', False)
if td and td.get('kind') == 'diary' and t_dsh.get('kind') == 'diary':
    td = t_dsh
if not (td and td.get('kind') == 'diary'):
    # 先把 report 任务回执掉再领下一条
    rr = dispatch.receipt('report_done', 'dsh', {'day': t_dsh['day'], 'claim': t_dsh['claim'], 'digest': t_dsh['digest'], 'summary': '测试复盘'})
    td = dispatch.claim('dsh', False)
ok('日记任务被领取 kind=diary', bool(td) and td.get('kind') == 'diary', td)
if td and td.get('kind') == 'diary':
    rd = dispatch.receipt('report_read', 'dsh', {'day': td['day'], 'claim': td['claim']})
    ok('日记材料为当天入库记录', rd.get('kind') == 'diary' and rd.get('target_day') == DAY and len(rd.get('reports', [])) >= 1, rd)
    done = dispatch.receipt('report_done', 'dsh', {'day': td['day'], 'claim': td['claim'], 'digest': rd['digest'], 'summary': '今天记住了要说话直接。\n还做了几件小事。'})
    ok('report_done 写 Agent 日记并结案', done.get('state') == 'done' and Path(done['file']).exists(), done)
    diaries = gr.list_diaries('小七', 5)
    ok('日记表里是 Agent 版', any(d['day'] == DAY and d['kind'] == 'agent' for d in diaries), diaries)
else:
    ok('日记任务被领取 kind=diary', False)
    ok('日记材料为当天入库记录', False)
    ok('report_done 写 Agent 日记并结案', False)
    ok('日记表里是 Agent 版', False)

# 6) 每日整理会触发 热层+日记+偏好+观察 sweep
cons = consolidate.consolidate_daily(day_local)
ok('每日整理返回 growth', isinstance(cons.get('growth'), dict) and 'diary' in cons['growth'], cons.get('growth'))
ov = panel_api.overview()
g = ov.get('governance', {})
ok('panel governance 带成长字段', all(k in g for k in ('traits', 'preferences', 'diaries', 'dispatch_policy', 'knowledge')), list(g.keys()))
ok('panel 白名单可读人格日记', panel_api.file_text('人格日记/' + day_local + '.md')['name'].endswith('.md'))

# 7) end 事件接收 observations
out = control.handle(P, '', 'DSH', '小七', 'end', {'body': '本轮新增一条观察测试。', 'kind': 'verified', 'observations': [{'text': '我习惯先跑自测再汇报', 'evidence': [r3['id']]}]})
ok('end 接收 observations', isinstance(out.get('observations'), list) and out['observations'][0]['text'].startswith('我习惯先跑自测'), out)
ok('治理概览带 traits', 'traits' in control.handle(P, '', 'DSH', '小七', 'governance', {}))

passed = sum(1 for _, c in checks if c)
print('\n%d / %d passed' % (passed, len(checks)))
if passed != len(checks):
    sys.exit(1)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
