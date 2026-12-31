"""隔离夹具自测：分享包（只复制功能、清空蓝色数据、空库可用）与迁移（整个文件夹拷贝）。
用法：python -X utf8 .\\Services\\selftest_share.py
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(tempfile.mkdtemp(prefix='am-share-test-'))
ROOT = BASE / 'AgentMemory'
ROOT.mkdir(parents=True)
SRC = Path(__file__).resolve().parent.parent  # 真实 AgentMemory 根（只读复制用）
os.environ['AGENTMEMORY_ROOT'] = str(ROOT)
os.environ['AGENTMEMORY_BGE_MODEL_DIR'] = str(ROOT / 'nomodel')
sys.path.insert(0, str(Path(__file__).resolve().parent))

# 夹具：功能文件来自真实 AgentMemory（Services / activity.pyw / 文档）
shutil.copytree(SRC / 'Services', ROOT / 'Services', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
(ROOT / 'Optional').mkdir()
if (SRC / 'Optional' / 'activity.pyw').exists():
    shutil.copy2(SRC / 'Optional' / 'activity.pyw', ROOT / 'Optional' / 'activity.pyw')
for f in ('使用说明.md', 'Agent接入指南.md'):
    if (SRC / f).exists():
        shutil.copy2(SRC / f, ROOT / f)
for c in sorted(SRC.glob('*.canvas')):
    shutil.copy2(c, ROOT / c.name)
(ROOT / 'Shared').mkdir(exist_ok=True)
(ROOT / 'Shared' / 'README.md').write_text('# Shared\n夹具', 'utf8')
(ROOT / 'Models' / 'dummy').mkdir(parents=True)
(ROOT / 'Models' / 'dummy' / 'note.txt').write_text('model placeholder', 'utf8')

import memory as m
import share

checks = []


def ok(name, cond, extra=''):
    checks.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(extra)) if extra and not cond else ''))


def sub(root, args, payload=None):
    env = dict(os.environ, AGENTMEMORY_ROOT=str(root), AGENTMEMORY_BGE_MODEL_DIR=str(Path(root) / 'nomodel'))
    p = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(Path(root) / 'Services' / 'memory.py')] + args,
                       input=json.dumps(payload) if payload is not None else None,
                       capture_output=True, text=True, encoding='utf8', env=env, timeout=120)
    try:
        return json.loads(p.stdout)
    except Exception:
        return {'raw': p.stdout[-300:], 'err': p.stderr[-300:], 'rc': p.returncode}


# 给原库种数据（蓝色部分）：记录、全局开关、日报/日记/档案、知识库、备份、人格库
r = sub(ROOT, ['remember', '测试项目', '小七@DSH', 'verified', '夹具数据：这条只属于原库。', '夹具'])
print('seed remember id:', r.get('id'))
sub(ROOT, ['controller'], {'event': 'on', 'project': '测试项目'})
for rel, text in [('Optional/每日整理/2026-12-31.md', '# 日报\n夹具'), ('Optional/人格日记/2026-12-31.md', '# 人格日记\n夹具'),
                  ('Optional/用户档案.md', '# 用户档案\n夹具'), ('Optional/热层.md', '# 热层\n夹具'),
                  ('知识库/测试项目-知识.md', '# 知识\n夹具'), ('Backups/b1/x.txt', 'backup'), ('Private/secret.txt', 'secret')]:
    p = ROOT / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text, 'utf8')
with sqlite3.connect(str(ROOT / 'Optional' / 'activity.db')) as c:
    c.execute('CREATE TABLE IF NOT EXISTS profiles(name text primary key,cfg text)')
    c.execute("INSERT OR REPLACE INTO profiles VALUES('小七','{}')")
    c.commit()
(ROOT / 'Shared' / 'Projects').mkdir(parents=True, exist_ok=True)
(ROOT / 'Shared' / 'Projects' / 'p.txt').write_text('personal', 'utf8')

pv = share.preview()
ok('preview 列出功能与蓝色数据', 'Services/' in pv['keep'] and 'Optional/activity.pyw' in pv['keep']
   and 'Shared/memory.db' in pv['clear'] and 'Optional/activity.db' in pv['clear'] and '知识库' in pv['clear'] and 'Backups' in pv['clear'], pv)
ok('preview 说明迁移/分享规则', '整个' in pv['rules']['migrate'] and '清空蓝色数据' in pv['rules']['share'])

# 分享包：默认文件名 + 指定目录；不含模型（--no-models 等效）
dest = BASE / 'AgentMemory-分享包'
res = share.make_share(str(dest), include_models=False)
ok('分享包生成并校验通过', res.get('ok') is True and res.get('records') == 0 and res.get('profiles') == 0, res)
ok('分享包保留功能文件', (dest / 'Services' / 'memory.py').exists() and (dest / 'Optional' / 'activity.pyw').exists()
   and (dest / '使用说明.md').exists() and any(dest.glob('*.canvas')) and (dest / 'Shared' / 'README.md').exists())
ok('分享包清空蓝色数据', not any((dest / x).exists() for x in ('Backups', '知识库', 'Private', 'Optional/sessions.db',
   'Optional/每日整理', 'Optional/人格日记', 'Optional/用户档案.md', 'Optional/热层.md', 'Optional/记忆索引.md'))
   and not any((dest / 'Shared' / x).exists() and any((dest / 'Shared' / x).iterdir()) for x in ('General', 'Projects', 'Handoffs')))
ok('分享包是空库且未带模型', res.get('include_models') is False and not (dest / 'Models').exists()
   and sqlite3.connect(str(dest / 'Shared' / 'memory.db')).execute('SELECT count(*) FROM records').fetchone()[0] == 0
   and sqlite3.connect(str(dest / 'Optional' / 'activity.db')).execute('SELECT count(*) FROM profiles').fetchone()[0] == 0)
vr = share.verify_share(dest)
ok('分享包 verify 通过（刚生成、未使用）', vr.get('ok') is True, vr)

# 空库分享包可用：写入/召回，且 controller start 不因没有人格而崩
w = sub(dest, ['remember', '新项目', '小七@DSH', 'verified', '新用户的第一条记忆。', '自测'])
ok('分享包空库可写入', bool(w.get('id')), w)
rc = sub(dest, ['recall', '新项目', '第一条记忆', '5'])
ok('分享包空库可召回', any('新用户的第一条记忆' in x.get('body', '') for x in rc), rc)
st = sub(dest, ['controller'], {'event': 'start', 'project': '新项目', 'client': 'DSH', 'role': '小七', 'data': {'background': True}})
ok('空库 controller start 自动完成首次使用（默认人格 + 自动记忆开）',
   st.get('persona', {}).get('name') == '小七' and bool(st.get('persona', {}).get('role'))
   and st.get('status', {}).get('enabled') is True and 'error' not in st, st)
ok('首次使用状态已记录（存储/语言/未打招呼）', isinstance(st.get('first_use'), dict)
   and st['first_use'].get('storage') == str(dest) and st['first_use'].get('greeted') is False
   and st['first_use'].get('profiles', 0) >= 1, st.get('first_use'))

# 打包 zip
dest2 = BASE / 'AgentMemory-分享包-zip'
z = share.make_share(str(dest2), include_models=False, zip=True)
ok('分享包可打 zip', bool(z.get('zip')) and Path(z['zip']).exists() and z['ok'] is True, z.get('zip'))

# 迁移：整个文件夹拷贝走（含数据），记录数一致
mig = BASE / 'AgentMemory-迁移'
mg = share.migrate_copy(str(mig))
ok('迁移整目录拷贝成功', mg.get('ok') is True and mg.get('records') == mg.get('source_records') == 1, mg)
ok('迁移保留全部数据与功能', (mig / 'Shared' / 'memory.db').exists() and (mig / 'Optional' / '每日整理' / '2026-12-31.md').exists()
   and (mig / '知识库' / '测试项目-知识.md').exists() and (mig / 'Backups' / 'b1' / 'x.txt').exists()
   and (mig / 'Services' / 'memory.py').exists() and (mig / 'Optional' / 'activity.db').exists())
# 迁移目标已存在要拒绝；分享包不让目标嵌套
for fn, name in ((lambda: share.migrate_copy(str(mig)), '已存在目标拒绝'), (lambda: share.make_share(str(ROOT / 'subshare'), include_models=False), '嵌套目标拒绝')):
    try:
        fn(); ok(name, False)
    except ValueError:
        ok(name, True)

passed = sum(1 for _, c in checks if c)
print('\n%d / %d passed' % (passed, len(checks)))
if passed != len(checks):
    sys.exit(1)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
