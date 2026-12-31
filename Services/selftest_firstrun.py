"""隔离库自测：首次使用（安装即用、默认人格/自动记忆、自定义/随机人格、首次打招呼状态）。
用法：python -X utf8 .\\Services\\selftest_firstrun.py
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix='am-firstrun-test-'))
os.environ['AGENTMEMORY_ROOT'] = str(TMP)
os.environ['AGENTMEMORY_BGE_MODEL_DIR'] = str(TMP / 'nomodel')
sys.path.insert(0, str(Path(__file__).resolve().parent))

import memory as m
import bootstrap as bs
import control

checks = []


def ok(name, cond, extra=''):
    checks.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(extra)) if extra and not cond else ''))


# 1) 全新空目录：ensure_initialized 自动建库、建默认人格、开自动记忆
fresh = bs.ensure_initialized()
st = bs.state()
ok('空目录识别为首次使用', fresh is True and st['initialized'] is True)
ok('自动建默认人格 小七', st['persona']['name'] == '小七' and st['persona_ready'] is True and st['profiles'] == 1, st['persona'])
_p = m.persona('小七')
ok('小七 persona 不含「主控」、goal 含「主控」', '主控' not in _p.get('role', '') and '主控' in _p.get('goal', '') and _p.get('duty') == _p.get('goal'), _p)
ok('默认开启自动记忆（默认项目 通用）', st['auto_memory'] is True and st['default_project'] == '通用' and st['memory_permission'] == 'auto', st)
ok('默认语言与存储位置', st['language'] == 'zh-CN' and st['storage'] == str(TMP))
ok('新用户未打招呼', st['greeted'] is False)
ok('人格可被 controller 读到完整 role', bool(m.persona('小七').get('role')) and '小七' in m.persona('小七')['role'])
ok('幂等：再次 ensure 不重建', bs.ensure_initialized() is False and bs.state()['profiles'] == 1)

# 2) controller start 返回 first_use；controller firstrun 事件
r = control.handle('', '', 'DSH', '小七', 'start', {'background': True})
ok('start 带 first_use 状态', isinstance(r.get('first_use'), dict) and r['first_use'].get('greeted') is False
   and r['first_use']['records']['total'] == 0 and r['persona']['name'] == '小七', r.get('first_use'))
gr = control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'mark_greeted'})
ok('mark_greeted 生效', gr.get('greeted') is True)
r2 = control.handle('', '', 'DSH', '小七', 'start', {})
ok('再次 start greeted=true（不会重复打招呼）', r2.get('first_use', {}).get('greeted') is True)

# 3) 记忆权限与语言设置
s1 = control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'setup', 'memory_permission': 'off', 'language': 'en'})
ok('setup 关闭自动记忆并设语言', s1.get('auto_memory') is False and s1.get('memory_permission') == 'off' and s1.get('language') == 'en-US', s1)
s2 = control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'setup', 'memory_permission': 'auto'})
ok('setup 重新开启自动记忆', s2.get('auto_memory') is True and s2.get('memory_permission') == 'auto')

# 4) 自定义人格：模板 + 名字（主控「小七」仍可寻址）
ok('模板列表可查', len(control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'templates'}).get('templates', [])) == 6)
c1 = control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'customize', 'name': '阿圆', 'template': '豆包'})
p = m.persona('小七')
ok('自定义人格生效并保留小七寻址', c1.get('applied') is True and p['name'] == '阿圆' and '阿圆' in p['role'] and '豆包' in p['role'], p)
ok('人格库只剩改名人设 + 旧名在 former_names', '阿圆' in p.get('former_names', []) or '小七' in p.get('former_names', []), p)
try:
    control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'customize', 'name': '阿圆2', 'template': 'nope'})
    ok('未知模板被拒', False)
except ValueError:
    ok('未知模板被拒', True)
ok('改回默认小七', bs.customize('小七', 'DeepSeek').get('applied') is True and m.persona('小七')['name'] == '小七')

# 5) 随机人格：先预览不落盘，confirm 后才启用
before = bs.state()['persona']['name']
pr = control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'random', 'seed': 7})
ok('随机人格未确认不启用', pr.get('applied') is False and pr.get('proposal', {}).get('name') and pr['proposal'].get('template')
   and bs.state()['persona']['name'] == before, pr)
name = pr['proposal']['name']
ap = control.handle('', '', 'DSH', '小七', 'firstrun', {'op': 'random', 'seed': 7, 'confirm': True})
ok('随机人格确认后启用', ap.get('applied') is True and m.persona('小七')['name'] == name, ap)
ok('随机后仍是唯一主控', bs.state()['profiles'] == 1)

# 6) 已有安装（有记录/有人格）不覆盖，且不触发首次打招呼
TMP2 = Path(tempfile.mkdtemp(prefix='am-firstrun-existing-'))
os.environ['AGENTMEMORY_ROOT'] = str(TMP2)
os.environ['AGENTMEMORY_BGE_MODEL_DIR'] = str(TMP2 / 'nomodel')
# 重新加载模块太麻烦：直接手工造一个"已有安装"的库，再通过子进程验证
import subprocess
env = dict(os.environ, AGENTMEMORY_ROOT=str(TMP2), AGENTMEMORY_BGE_MODEL_DIR=str(TMP2 / 'nomodel'))
py = sys.executable
r = subprocess.run([py, '-B', '-X', 'utf8', str(Path(__file__).resolve().parent / 'memory.py'), 'remember', '老项目', '小七@DSH', 'verified', '老用户已有的记忆。', '自测'],
                   capture_output=True, text=True, encoding='utf8', env=env)
ok('已有安装夹具：先有记忆（此时还没 bootstrap）', r.returncode == 0 and '"id"' in r.stdout, r.stdout[-200:])
# 已有安装也有人格档案（模拟老用户）
os.makedirs(TMP2 / 'Optional', exist_ok=True)
with sqlite3.connect(str(TMP2 / 'Optional' / 'activity.db')) as ac:
    ac.execute('CREATE TABLE IF NOT EXISTS profiles(name text primary key,cfg text)')
    ac.execute("INSERT OR REPLACE INTO profiles VALUES('小七',?)", (json.dumps({'persona': '老用户自己的小七人格。', 'goal': '旧目标', 'persona_source': '用户自建'}, ensure_ascii=False),))
    ac.commit()
r2 = subprocess.run([py, '-B', '-X', 'utf8', str(Path(__file__).resolve().parent / 'memory.py'), 'controller'],
                    input=json.dumps({'event': 'firstrun', 'client': 'DSH', 'data': {'op': 'state'}}),
                    capture_output=True, text=True, encoding='utf8', env=env)
try:
    st2 = json.loads(r2.stdout)
except Exception:
    st2 = {'err': r2.stdout[-200:] + r2.stderr[-200:]}
ok('已有安装：不触发首次打招呼，不改已有数据', st2.get('greeted') is True and st2.get('records', {}).get('total') == 1
   and st2.get('persona', {}).get('name') == '小七' and st2.get('persona', {}).get('source') == '用户自建', st2)

passed = sum(1 for _, c in checks if c)
print('\n%d / %d passed' % (passed, len(checks)))
if passed != len(checks):
    sys.exit(1)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
