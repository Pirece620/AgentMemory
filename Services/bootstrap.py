"""AgentMemory 首次使用（V2.11）：安装即用，不要求用户先配置。

- 首次调用 controller（或插件加载时 refreshPersona）自动完成：建库建表、写入默认人格模板「小七」、
  默认开启全局自动记忆（默认项目 通用）、记录默认语言与存储位置。
- 已有的库只补登记，不改人格、不覆盖用户自己关掉的自动记忆开关。
- 支持「自定义人格（模板 + 名字）」「随机人格（确认后启用）」「首次打招呼（展示人格、目录、记录数）」。
"""
import datetime
import json
import os
import random
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import memory as m

HERE = Path(__file__).resolve().parent
TEMPLATES_FILE = HERE / 'templates' / 'personas.json'
DEFAULT_ROLE = '小七'

ACTIVITY_SQL = """
create table if not exists profiles(name text primary key,cfg text);
create table if not exists events(id integer primary key,name text,k text,t real,day text,msg text,from_name text);
create table if not exists relations(src text not null,dst text not null,kind text not null,affinity integer not null default 50,note text not null default '',updated real not null default 0,primary key(src,dst,kind));
create index if not exists byname on events(name,k,t);
"""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def _templates():
    try:
        data = json.loads(TEMPLATES_FILE.read_text('utf8'))
        return data.get('templates', {}), data.get('random_names', [])
    except Exception:
        return {}, []


def _activity():
    p = m.root / 'Optional' / 'activity.db'
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=15)
    c.row_factory = sqlite3.Row
    c.executescript(ACTIVITY_SQL)
    return c


def _default_cfg(tpl, name):
    return {
        'social': False, 'reflect': False, 'life': False, 'loop': False,
        'project': '', 'goal': tpl.get('duty') or tpl.get('goal', ''), 'model': '', 'port': 11434,
        'social_min': 120, 'reflect_min': 60, 'loop_min': 5, 'budget': 12, 'sleep': 23, 'wake': 7,
        'fed': time.time(),
        'persona': tpl.get('persona', '').replace('{name}', name),
        'persona_source': tpl.get('persona_source', '默认模板'),
        'former_names': list(tpl.get('former_names') or []),
    }


def _profiles(c):
    return [(r['name'], r['cfg']) for r in c.execute('SELECT name,cfg FROM profiles ORDER BY rowid')]


def seed_default():
    """空人格库 → 写入默认模板「小七」。已有 profile 时什么都不动。"""
    tpls, _ = _templates()
    tpl = tpls.get('DeepSeek') or {'persona': '你是小七，一个直接、可靠的本地记忆助手。', 'duty': '把用户的想法变成能验收的成果。', 'persona_source': '默认模板'}
    with closing(_activity()) as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT count(*) FROM profiles').fetchone()[0] == 0:
            c.execute('INSERT OR REPLACE INTO profiles(name,cfg) VALUES(?,?)',
                      (DEFAULT_ROLE, json.dumps(_default_cfg(tpl, DEFAULT_ROLE), ensure_ascii=False)))
            c.commit()
            return True
        c.rollback()
        return False


def _meta_get(c):
    try:
        return {r[0]: r[1] for r in c.execute("SELECT key,value FROM meta")}
    except sqlite3.Error:
        return {}


def _meta_set(c, values):
    for k, v in values.items():
        c.execute('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)', (k, str(v)))


def ensure_initialized():
    """首次使用自动初始化（幂等）。返回是否新建/空库。"""
    with closing(m.connect()) as c:
        meta = _meta_get(c)
        if meta.get('first_run_done'):
            return False
        (m.root / 'Optional').mkdir(parents=True, exist_ok=True)
        (m.root / 'Shared').mkdir(parents=True, exist_ok=True)
        # 人格：空库写默认模板；已有 profile 不动
        had_profiles = False
        with closing(_activity()) as ac:
            had_profiles = ac.execute('SELECT count(*) FROM profiles').fetchone()[0] > 0
        if not had_profiles:
            seed_default()
        # 自动记忆：全新存储默认开启（默认项目 通用）；已有开关状态的不覆盖
        sess = m.root / 'Optional' / 'sessions.db'
        has_switch = False
        if sess.exists():
            try:
                with closing(sqlite3.connect(str(sess))) as sc:
                    has_switch = sc.execute("SELECT 1 FROM sqlite_master WHERE name='global_auto'").fetchone() is not None
            except sqlite3.Error:
                has_switch = False
        if not has_switch:
            m.auto_memory('on', '通用')
        enabled = bool(m.auto_memory('status').get('enabled'))
        total = 0
        try:
            total = c.execute('SELECT count(*) FROM records').fetchone()[0]
        except sqlite3.Error:
            pass
        fresh = (not had_profiles) or total == 0
        now = _now()
        _meta_set(c, {
            'first_run_done': now,
            'language': meta.get('language') or 'zh-CN',
            'storage': str(m.root),
            'memory_permission': 'auto' if enabled else 'off',
            'first_greeting_done': '' if fresh else now,
        })
        c.commit()
        return fresh


def state():
    """当前状态：语言、存储位置、记忆权限、人格、记录/角色/知识库数量、是否已首次打招呼。"""
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        meta = _meta_get(c)
        total = c.execute('SELECT count(*) FROM records').fetchone()[0]
        active = c.execute("SELECT count(*) FROM records a LEFT JOIN records b ON b.previous=a.id WHERE a.kind!='retracted' AND b.id IS NULL AND a.id NOT IN (SELECT id FROM am_stale)").fetchone()[0]
    profiles = 0
    try:
        with closing(_activity()) as ac:
            profiles = ac.execute('SELECT count(*) FROM profiles').fetchone()[0]
    except sqlite3.Error:
        pass
    persona = {'name': DEFAULT_ROLE, 'role': '', 'source': '未配置人格（空库）', 'former_names': []}
    try:
        p = m.persona(DEFAULT_ROLE)
        persona = {'name': p.get('name', DEFAULT_ROLE), 'role': p.get('role', ''), 'goal': p.get('goal', ''),
                   'source': p.get('source', ''), 'former_names': p.get('former_names', [])}
    except (ValueError, sqlite3.Error):
        pass
    kb = {'chunks': 0, 'files': 0}
    try:
        import knowledge
        st = knowledge.status()
        kb = {'chunks': st.get('chunks', 0), 'files': len(st.get('files', []))}
    except Exception:
        pass
    try:
        auto = bool(m.auto_memory('status').get('enabled'))
    except Exception:
        auto = False
    return {
        'initialized': bool(meta.get('first_run_done')),
        'language': meta.get('language') or 'zh-CN',
        'storage': str(m.root),
        'memory_permission': 'auto' if auto else 'off',
        'auto_memory': auto,
        'default_project': (m.auto_memory('status').get('project') if auto else '') or '',
        'persona': {k: persona.get(k) for k in ('name', 'source', 'former_names', 'goal')},
        'persona_ready': bool(persona.get('role')),
        'records': {'total': total, 'active': active},
        'profiles': profiles,
        'knowledge': kb,
        'greeted': bool(meta.get('first_greeting_done')),
        'templates': [{'key': k, 'label': v.get('label', k), 'name': v.get('name', '')} for k, v in _templates()[0].items()],
    }


def mark_greeted():
    with closing(m.connect()) as c:
        _meta_set(c, {'first_greeting_done': _now()})
        c.commit()
    return state()


def setup(data):
    """只调语言与记忆权限；存储位置就是当前 AgentMemory 文件夹（迁移整个拷贝走）。"""
    data = data or {}
    lang = str(data.get('language') or '').strip()
    perm = str(data.get('memory_permission') or '').strip().lower()
    with closing(m.connect()) as c:
        meta = _meta_get(c)
        updates = {'first_run_done': meta.get('first_run_done') or _now(), 'storage': str(m.root)}
        if lang:
            if lang not in ('zh-CN', 'zh', 'en', 'en-US'):
                raise ValueError('language 只支持 zh-CN / en')
            updates['language'] = 'zh-CN' if lang in ('zh', 'zh-CN') else 'en-US'
        if perm:
            if perm in ('auto', 'on', 'true', '1'):
                cur = m.auto_memory('status')
                m.auto_memory('on', cur.get('project') or '通用')
                updates['memory_permission'] = 'auto'
            elif perm in ('off', 'false', '0', 'manual'):
                m.auto_memory('off')
                updates['memory_permission'] = 'off'
            else:
                raise ValueError('memory_permission 只支持 auto / off')
        updates['first_greeting_done'] = meta.get('first_greeting_done') or _now()
        _meta_set(c, updates)
        c.commit()
    return state()


def customize(name, template='DeepSeek', persona_text='', goal_text=''):
    """自定义人格：选一个性格模板 + 起一个名字，立即启用（主控角色「小七」仍可寻址）。"""
    name = str(name or '').strip()
    if not 1 <= len(name) <= 40 or any(ch in name for ch in '\r\n\t'):
        raise ValueError('名字应为 1–40 个字符')
    tpls, _ = _templates()
    key = str(template or 'DeepSeek').strip()
    if key not in tpls:
        raise ValueError('未知性格模板：' + key)
    tpl = dict(tpls[key])
    if persona_text and str(persona_text).strip():
        tpl['persona'] = str(persona_text).strip()
    if goal_text and str(goal_text).strip():
        tpl['duty'] = str(goal_text).strip()
    with closing(_activity()) as c:
        c.execute('BEGIN IMMEDIATE')
        rows = {r['name']: r['cfg'] for r in c.execute('SELECT name,cfg FROM profiles')}
        old_name = None
        base = None
        for n, cfgj in rows.items():
            try:
                cfg = json.loads(cfgj or '{}')
            except Exception:
                cfg = {}
            if n == DEFAULT_ROLE or DEFAULT_ROLE in (cfg.get('former_names') or []):
                old_name, base = n, cfg
                break
        if old_name is None and DEFAULT_ROLE in rows:
            old_name, base = DEFAULT_ROLE, json.loads(rows[DEFAULT_ROLE] or '{}')
        if base is None:
            base = _default_cfg(tpl, name)
        if name != old_name and name in rows:
            c.rollback()
            raise ValueError('已有同名角色，请换个名字')
        cfg = dict(base)
        cfg.update({
            'persona': tpl.get('persona', '').replace('{name}', name),
            'goal': tpl.get('duty') or tpl.get('goal', ''),
            'persona_source': tpl.get('persona_source', '自定义模板'),
            'former_names': sorted({x for x in ((base.get('former_names') or []) + [DEFAULT_ROLE]) if x and x != name}),
        })
        if old_name and old_name != name:
            c.execute('DELETE FROM profiles WHERE name=?', (old_name,))
        c.execute('INSERT OR REPLACE INTO profiles(name,cfg) VALUES(?,?)', (name, json.dumps(cfg, ensure_ascii=False)))
        c.commit()
    return {'applied': True, 'name': name, 'template': key, 'label': tpl.get('label', key), 'persona_source': cfg['persona_source']}


def randomize(confirm=False, seed=None):
    """随机人格：没 confirm 只返回候选（确认后启用）；confirm=true 才写入并启用。"""
    tpls, names = _templates()
    keys = list(tpls)
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    name = rng.choice(names or ['小七'])
    key = rng.choice(keys or ['DeepSeek'])
    tpl = tpls.get(key, {'label': key, 'persona': '', 'duty': ''})
    proposal = {'name': name, 'template': key, 'label': tpl.get('label', key),
                'persona_preview': (tpl.get('persona', '') or '').replace('{name}', name)[:160]}
    if not confirm:
        return {'applied': False, 'proposal': proposal}
    res = customize(name, key)
    res['proposal'] = proposal
    return res

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
