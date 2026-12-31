"""隔离库自测：分工与一人一库（V2.13）。
覆盖：独立库建/列表、子人格 start/end 只读写自己的库、主控跨库检索/读取、
任务分派/领取/提交回流卡片、预算硬截断、裁决留痕与写回主库、越权拒绝。
用法：python -B -X utf8 .\\Services\\selftest_team.py
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix='am-team-test-'))
os.environ['AGENTMEMORY_ROOT'] = str(TMP)
os.environ['AGENTMEMORY_BGE_MODEL_DIR'] = str(TMP / 'nomodel')
sys.path.insert(0, str(Path(__file__).resolve().parent))

import memory as m
import bootstrap as bs
import team
import control

checks = []


def ok(name, cond, extra=''):
    checks.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(extra)) if extra and not cond else ''))


# 0) 初始化 + 给夹具人格库塞入子人格（导演 / 运营）
bs.ensure_initialized()
with sqlite3.connect(str(TMP / 'Optional' / 'activity.db')) as ac:
    ac.execute('CREATE TABLE IF NOT EXISTS profiles(name text primary key,cfg text)')
    for pname in ('导演', '运营'):
        ac.execute('INSERT OR REPLACE INTO profiles VALUES(?,?)',
                   (pname, json.dumps({'persona': pname + '的性格', 'goal': pname + '的职责', 'persona_source': '自测夹具'}, ensure_ascii=False)))
    ac.commit()
ok('夹具人格可解析', m.persona('导演')['name'] == '导演' and m.persona('运营')['name'] == '运营')

# 1) 主库写一条，建独立库
r0 = control.handle('项目A', '', 'DSH', '小七', 'end', {'body': '主库密语：主控才知道的方案。', 'kind': 'note'})
ok('主库写入成功', r0.get('saved') is True and bool(r0.get('id')), r0)
main_rid = r0['id']
with sqlite3.connect(str(TMP / 'Shared' / 'memory.db')) as c:
    main_before = c.execute('SELECT count(*) FROM records').fetchone()[0]

lib_d = team.create_library('导演')
lib_y = team.create_library('运营')
ok('导演独立库落在 Shared/personas/导演.db', lib_d['path'] == str(TMP / 'Shared' / 'personas' / '导演.db') and Path(lib_d['path']).exists(), lib_d)
ok('运营独立库落在 Shared/personas/运营.db', lib_y['path'].endswith('运营.db') and Path(lib_y['path']).exists(), lib_y)
ok('新库记录数为 0', team._count_records(lib_d['path']) == 0 and team._count_records(lib_y['path']) == 0)
libs = team.libraries()
ok('libraries：主库 + 2 个独立库', len(libs) == 3 and libs[0]['is_main'] and sum(1 for x in libs if not x['is_main']) == 2, libs)
try:
    team.create_library('小七')
    ok('主控不能另建库', False)
except ValueError:
    ok('主控不能另建库', True)

# 2) 分任务：导演 1 条、运营 0 条
d1 = team.delegate('项目A', '分镜任务', '把主控的密语变成分镜', '导演', acceptance='有分镜表', boundary='只看自己库')
ok('delegate 返回任务编号与 owner', isinstance(d1.get('id'), int) and d1['owner'] == '导演' and d1['status'] == 'open', d1)
ok('子人格 inbox 只看到自己的任务', len(team.inbox('导演')['inbox']) == 1 and len(team.inbox('运营')['inbox']) == 0)
d2 = team.delegate('项目A', '运营任务', '写一版标题', '运营')
a1 = team.accept('导演', d1['id'])
ok('accept 后任务变 active', a1['status'] == 'active', a1)
try:
    team.accept('运营', d1['id'])
    ok('不能替别人 accept', False)
except ValueError:
    ok('不能替别人 accept', True)

# 3) 子人格 controller end：只写自己的库，主库不变
with sqlite3.connect(str(TMP / 'Shared' / 'memory.db')) as c:
    main_before = c.execute('SELECT count(*) FROM records').fetchone()[0]
out = control.handle('项目A', '', 'DSH', '导演', 'end', {'body': '导演私库细节：镜头3用俯拍。', 'kind': 'note'})
ok('子人格 end 写入自己的库', out.get('saved') is True, out)
with sqlite3.connect(str(TMP / 'Shared' / 'memory.db')) as c:
    main_after = c.execute('SELECT count(*) FROM records').fetchone()[0]
ok('主库记录没被写进子人格内容', main_after == main_before, (main_before, main_after))
with sqlite3.connect(str(TMP / 'Optional' / 'sessions.db')) as c:
    pass
sub_rows = []
with sqlite3.connect(str(TMP / 'Shared' / 'personas' / '导演.db')) as c:
    sub_rows = c.execute('SELECT id, body FROM records').fetchall()
ok('导演库里确有该条', any('俯拍' in (b or '') for _, b in sub_rows), sub_rows)

# 4) controller start 切库：导演 start 不带主库内容、不带 first_use
st = control.handle('项目A', '镜头3 俯拍', 'DSH', '导演', 'start', {'background': True})
ctx_txt = json.dumps(st.get('context', {}), ensure_ascii=False)
ok('子人格 start 不带 first_use（避免首次打招呼误触发）', 'first_use' not in st or st.get('first_use') is None, list(st.keys()))
ok('子人格 start 不包含主库记录', '主库密语' not in ctx_txt, ctx_txt[:200])
ok('子人格 start 能看到自己库里刚写的内容', '俯拍' in ctx_txt, ctx_txt[:200])
mst = control.handle('项目A', '主库密语 方案', 'DSH', '小七', 'start', {'background': True})
mctx = json.dumps(mst.get('context', {}), ensure_ascii=False)
ok('主控 start 照常看到主库及 first_use', bool(mst.get('first_use')) and '主库密语' in mctx, (mst.keys(), mctx[:200]))

# 5) team search：主控跨库全看；子人格只看自己
allhits = control.handle('', '', 'DSH', '小七', 'team', {'op': 'search', 'query': '主库密语 俯拍', 'limit': 20})
hits = allhits.get('hits', [])
libs_hit = {h.get('library') for h in hits}
ok('主控 team search 跨库命中主库与导演库', '小七' in libs_hit and '导演' in libs_hit, [(h.get('library'), h.get('id')) for h in hits])
subhits = control.handle('', '', 'DSH', '导演', 'team', {'op': 'search', 'query': '主库密语 俯拍', 'limit': 20})
sh = subhits.get('hits', [])
ok('子人格 team search 只命中自己库', sh and all(h.get('library') == '导演' for h in sh) and not any('主库密语' in json.dumps(h, ensure_ascii=False) for h in sh), [(h.get('library'), h.get('id')) for h in sh])

# 6) team read：主控能读任意库；子人格读主库记录返回 None
mr = control.handle('', '', 'DSH', '小七', 'team', {'op': 'read', 'id': main_rid})
ok('主控可读主库记录', (mr.get('record') or {}).get('id') == main_rid, mr)
mr2 = control.handle('', '', 'DSH', '小七', 'team', {'op': 'read', 'id': main_rid, 'library': '导演'})
sr = control.handle('', '', 'DSH', '导演', 'team', {'op': 'read', 'id': main_rid})
ok('子人格读主库记录被拒（None）', sr.get('record') is None, sr)
try:
    control.handle('', '', 'DSH', '导演', 'team', {'op': 'read', 'id': main_rid, 'library': '小七'})
    ok('子人格指定主库读被拒', False)
except ValueError:
    ok('子人格指定主库读被拒', True)

# 7) submit 回流卡片：只进主库 am_cards，不带正文细节进主库 records
sub_before = team._count_records(lib_d['path'])
card1 = control.handle('', '', 'DSH', '导演', 'team', {'op': 'submit', 'delegation_id': d1['id'], 'title': '分镜方案',
    'conclusion': '镜头3改俯拍；其余保持。', 'evidence': '导演库自测记录', 'impact': '影响C场景', 'unresolved': '等主控定色调'})
cid1 = card1.get('id')
ok('submit 生成卡片与哈希', str(cid1 or '').startswith('card_') and len(card1.get('hash', '')) == 64 and card1.get('status') == 'submitted', card1)
with sqlite3.connect(str(TMP / 'Shared' / 'memory.db')) as c:
    main_records = c.execute('SELECT count(*) FROM records').fetchone()[0]
ok('卡片只进 am_cards，未把子人格细节写进主库 records', main_records == main_before, (main_records, main_before))
ok('任务状态变 submitted 并挂 card_id', team.inbox('导演')['delegations'][0]['status'] == 'submitted' and team.inbox('导演')['delegations'][0]['card_id'] == cid1)
try:
    team.submit('运营', d1['id'], '冒名', '不该成功')
    ok('不能替别人 submit', False)
except ValueError:
    ok('不能替别人 submit', True)

# 8) 多张卡片 + 预算硬截断
for i in range(5):
    card = team.submit('导演', 0, '批量卡片%d' % i, ('结论' + str(i)) * 40, evidence='证据' * 20)
ok('可累计 6 张 submitted 卡片', len(team.cards(status='submitted', limit=50)['cards']) == 6)
packed = team.cards(status='submitted', limit=10, budget_chars=300)
ok('预算硬截断：有卡片被放进 skipped', packed['budget_hard'] is True and packed['budget_chars'] == 300 and len(packed['skipped']) > 0 and packed['used_chars'] <= 300, packed['used_chars'])
ok('第一条卡片仍能进（至少 1 张）', len(packed['cards']) >= 1)

# 9) 裁决：accept 写回主库并留痕；reject 不写主库且任务回 open
dec = control.handle('', '', 'DSH', '小七', 'team', {'op': 'verdict', 'card_id': cid1, 'decision': 'accept', 'reason': '方案可行'})
ok('verdict accept：状态 accepted、裁决人、理由、哈希保留', dec.get('status') == 'accepted' and dec.get('verdict_by') == '小七' and dec.get('verdict_reason') == '方案可行' and len(dec.get('hash', '')) == 64, dec)
ok('verdict accept：结论写回主库记录', bool(dec.get('written_record')) and (team.read(dec['written_record'], role='小七') or {}).get('project') == '项目A', dec.get('written_record'))
with sqlite3.connect(str(TMP / 'Shared' / 'memory.db')) as c:
    main_after_accept = c.execute('SELECT count(*) FROM records').fetchone()[0]
ok('主库因裁决新增 1 条', main_after_accept == main_before + 1, (main_before, main_after_accept))
ok('accept 后任务 done', team.inbox('导演')['delegations'][0]['status'] == 'done')
d3 = team.delegate('项目A', '驳回任务', '试一下驳回', '运营')
c3 = team.submit('运营', d3['id'], '待驳回卡片', '这个结论先不接受')
dec3 = control.handle('', '', 'DSH', '小七', 'team', {'op': 'verdict', 'card_id': c3['id'], 'decision': 'reject', 'reason': '缺证据'})
ok('verdict reject：不写主库且任务回 open', dec3.get('status') == 'rejected' and dec3.get('written_record') is None and team.inbox('运营')['delegations'][0]['status'] == 'open', dec3)
with sqlite3.connect(str(TMP / 'Shared' / 'memory.db')) as c:
    main_after_reject = c.execute('SELECT count(*) FROM records').fetchone()[0]
ok('reject 不改主库记录数', main_after_reject == main_after_accept)

# 10) 越权拒绝：子人格不能 delegate / libraries / cards / verdict
for op, payload in (('delegate', {'op': 'delegate', 'title': 'x', 'owner': '运营'}),
                    ('libraries', {'op': 'libraries'}),
                    ('cards', {'op': 'cards'}),
                    ('verdict', {'op': 'verdict', 'card_id': cid1, 'decision': 'merge'})):
    try:
        control.handle('', '', 'DSH', '导演', 'team', payload)
        ok('子人格越权 %s 被拒' % op, False)
    except ValueError:
        ok('子人格越权 %s 被拒' % op, True)

# 11) 主控 overview：能看到库/任务/卡片统计
ov = control.handle('', '', 'DSH', '小七', 'team', {'op': 'overview'})
ok('主控 overview 返回 libraries/delegations/cards', ov.get('main') is True and len(ov.get('libraries', [])) == 3 and 'delegations' in ov and 'cards' in ov, list(ov.keys()))
ovs = control.handle('', '', 'DSH', '导演', 'team', {'op': 'overview'})
ok('子人格 overview 只看自己的库/任务/卡片', ovs.get('main') is False and ovs.get('role') == '导演' and 'inbox' in ovs and 'my_cards' in ovs, list(ovs.keys()))

passed = sum(1 for _, c in checks if c)
print('\n%d / %d passed' % (passed, len(checks)))
if passed != len(checks):
    sys.exit(1)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
