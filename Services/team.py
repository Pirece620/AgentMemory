"""AgentMemory 分工与一人一库（V2.13，参考灵枢 dsh-memory 的主代理/子代理记忆架构）。

- 一人一库：主控（默认小七）使用主库 Shared\\memory.db；每个子人格一份独立库 Shared\\personas\\<名字>.db。
- 隔离：子人格通过 controller（role=子人格名）调用 start/end 时只读写自己的库；不能跨库读别人的库。
- 主控：可跨库检索/读取（team search / read），可分任务（delegate）、收卡片（cards，按字符预算硬截断）、
  对回流卡片裁决（verdict：accept/reject/merge，留痕哈希）。
- 回流卡片（参考灵枢 L0/L1/L2 与「声明带 #、结论不带 #」的槽位约定）：
  title（功能名）、conclusion（结论）、evidence（证据）、impact（影响面）、unresolved（未决项）、
  derived_from（来源）、from_persona / to_persona / delegation_id；细节留在子人格自己的库里。
"""
import datetime
import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import memory as m

MAIN_DB = Path(m.root) / 'Shared' / 'memory.db'
TEAM_DDL = """
CREATE TABLE IF NOT EXISTS am_libraries(
 owner TEXT PRIMARY KEY, path TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'persona',
 created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS am_delegations(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, brief TEXT NOT NULL DEFAULT '',
 owner TEXT NOT NULL, creator TEXT NOT NULL DEFAULT '小七', acceptance TEXT NOT NULL DEFAULT '', boundary TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'open', card_id TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS am_cards(
 id TEXT PRIMARY KEY, delegation_id INTEGER NOT NULL DEFAULT 0, project TEXT NOT NULL DEFAULT '',
 from_persona TEXT NOT NULL, to_persona TEXT NOT NULL DEFAULT '小七', title TEXT NOT NULL, conclusion TEXT NOT NULL,
 evidence TEXT NOT NULL DEFAULT '', impact TEXT NOT NULL DEFAULT '', unresolved TEXT NOT NULL DEFAULT '',
 derived_from TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'submitted',
 verdict_by TEXT NOT NULL DEFAULT '', verdict_reason TEXT NOT NULL DEFAULT '', hash TEXT NOT NULL DEFAULT '',
 created TEXT NOT NULL, updated TEXT NOT NULL);
"""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def _main_conn():
    MAIN_DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(MAIN_DB), timeout=20)
    c.row_factory = sqlite3.Row
    c.executescript(TEAM_DDL)
    return c


@contextmanager
def _db_at(path):
    """在当前进程内临时切换 memory.db（controller 每次调用独立进程；结束后恢复）。"""
    prev = m.db
    m.db = Path(path)
    try:
        yield
    finally:
        m.db = prev


def main_names():
    """主控的当前名称与旧名（这些名字不切库）。"""
    names = {'小七'}
    try:
        p = m.persona('小七')
        names.add(str(p.get('name', '小七')))
        for x in p.get('former_names', []) or []:
            names.add(str(x))
    except Exception:
        pass
    return {n.casefold() for n in names if n}


def _is_main_role(role):
    r = str(role or '').strip()
    return (not r) or r.casefold() in main_names()


def _safe(owner):
    s = re.sub(r'[\\/:*?"<>|\s]+', '_', str(owner or '').strip()).strip('._')[:40] or 'persona'
    return s


def _lib_path(owner):
    return Path(m.root) / 'Shared' / 'personas' / (_safe(owner) + '.db')


def libraries():
    with closing(_main_conn()) as c:
        rows = [dict(r) for r in c.execute('SELECT * FROM am_libraries ORDER BY owner')]
    out = []
    for r in rows:
        p = Path(r['path'])
        cnt = 0
        try:
            if p.exists():
                with closing(sqlite3.connect(str(p))) as lc:
                    cnt = lc.execute('SELECT count(*) FROM records').fetchone()[0]
        except sqlite3.Error:
            pass
        r['exists'] = p.exists()
        r['records'] = cnt
        r['is_main'] = False
        out.append(r)
    # 主库排最前
    out.insert(0, {'owner': '小七', 'path': str(MAIN_DB), 'kind': 'main', 'exists': MAIN_DB.exists(),
                   'records': _count_records(MAIN_DB), 'is_main': True, 'created': '', 'updated': ''})
    return out


def _count_records(path):
    try:
        if Path(path).exists():
            with closing(sqlite3.connect(str(path))) as c:
                return c.execute('SELECT count(*) FROM records').fetchone()[0]
    except sqlite3.Error:
        pass
    return 0


def library_for(owner):
    with closing(_main_conn()) as c:
        r = c.execute('SELECT * FROM am_libraries WHERE owner=?', (str(owner or '').strip(),)).fetchone()
    return dict(r) if r else None


def create_library(owner, kind='persona'):
    """为子人格建一份独立空库（schema 与主库一致）。已存在则返回现有登记。"""
    owner = str(owner or '').strip()
    if not owner or len(owner) > 40 or any(ch in owner for ch in '\r\n\t'):
        raise ValueError('子人格名称应为 1–40 个字符')
    if _is_main_role(owner):
        raise ValueError('主控使用主库，不需要另建')
    with closing(_main_conn()) as c:
        row = c.execute('SELECT * FROM am_libraries WHERE owner=?', (owner,)).fetchone()
        if row:
            return dict(row)
        other = c.execute('SELECT owner FROM am_libraries WHERE lower(owner)=lower(?)', (owner,)).fetchone()
        if other:
            raise ValueError('已有同名子人格库：' + other['owner'])
    path = _lib_path(owner)
    if path.exists():
        # 文件已存在但未登记：校验是不是我们建的库
        try:
            with closing(sqlite3.connect(str(path))) as lc:
                lc.execute('SELECT count(*) FROM records').fetchone()
        except sqlite3.Error:
            raise ValueError('同名库文件已存在但不是 AgentMemory 记忆库：' + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    with _db_at(path):
        with closing(m.connect()) as c:
            c.execute('PRAGMA user_version')
    now = _now()
    with closing(_main_conn()) as c, c:
        c.execute('INSERT INTO am_libraries(owner,path,kind,created,updated) VALUES(?,?,?,?,?)', (owner, str(path), kind, now, now))
    return library_for(owner)


def ensure_library(owner):
    lib = library_for(owner)
    return lib if lib else create_library(owner)


def enter_role(role):
    """controller 入口：若 role 是已存在的子人格（或人格库里的非主控角色），切到它的独立库。返回旧 db 路径或 None。"""
    role = str(role or '').strip()
    if not role or _is_main_role(role) or m.persona is None:
        return None
    owner = None
    try:
        p = m.persona(role)
        owner = str(p.get('name') or role)
        if owner.casefold() in main_names():
            return None
    except Exception:
        lib = library_for(role)
        if not lib:
            return None
        owner = role
    try:
        lib = ensure_library(owner)
    except Exception:
        return None
    prev = m.db
    m.db = Path(lib['path'])
    return str(prev)


def leave(token):
    if token:
        m.db = Path(token)


def is_sub():
    try:
        return Path(m.db).resolve() != MAIN_DB.resolve()
    except Exception:
        return False


def overview(role=''):
    """主控看全局（库、任务、待收卡片）；子人格只看自己的任务与产出。"""
    role = str(role or '').strip()
    with closing(_main_conn()) as c:
        if _is_main_role(role):
            libs = libraries()
            deleg = [dict(r) for r in c.execute("SELECT * FROM am_delegations ORDER BY id DESC LIMIT 30")]
            cards = [dict(r) for r in c.execute("SELECT * FROM am_cards ORDER BY created DESC LIMIT 30")]
            for x in cards:
                try:
                    x['derived_from'] = json.loads(x.get('derived_from') or '[]')
                except Exception:
                    x['derived_from'] = []
            return {'role': '小七', 'main': True, 'libraries': libs, 'delegations': deleg, 'cards': cards,
                    'open_delegations': sum(1 for d in deleg if d['status'] in ('open', 'active')),
                    'pending_cards': sum(1 for x in cards if x['status'] == 'submitted')}
        lib = library_for(role)
        inbox = [dict(r) for r in c.execute("SELECT * FROM am_delegations WHERE owner=? AND status IN ('open','active') ORDER BY id DESC LIMIT 30", (role,))]
        mine = [dict(r) for r in c.execute("SELECT * FROM am_cards WHERE from_persona=? ORDER BY created DESC LIMIT 20", (role,))]
        return {'role': role, 'main': False, 'library': lib, 'inbox': inbox, 'my_cards': mine}


def delegate(project, title, brief, owner, acceptance='', boundary='', creator='小七'):
    title = str(title or '').strip()
    owner = str(owner or '').strip()
    if not title or not owner:
        raise ValueError('分任务需要 title 与 owner（子人格）')
    if _is_main_role(owner):
        raise ValueError('owner 应为子人格，不能是主控')
    if len(title) > 200 or len(str(brief or '')) > 4000:
        raise ValueError('任务标题或说明过长')
    lib = ensure_library(owner)
    now = _now()
    with closing(_main_conn()) as c, c:
        cur = c.execute('INSERT INTO am_delegations(project,title,brief,owner,creator,acceptance,boundary,status,card_id,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (str(project or '').strip(), title, str(brief or '').strip(), owner, str(creator or '小七').strip(),
                         str(acceptance or '').strip()[:2000], str(boundary or '').strip()[:2000], 'open', '', now, now))
        did = cur.lastrowid
    return {'id': did, 'project': project, 'title': title, 'owner': owner, 'status': 'open', 'library': lib['path'], 'created': now}


def inbox(owner):
    owner = str(owner or '').strip()
    with closing(_main_conn()) as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM am_delegations WHERE owner=? ORDER BY id DESC LIMIT 30", (owner,))]
    return {'owner': owner, 'inbox': [r for r in rows if r['status'] in ('open', 'active')], 'delegations': rows}


def accept(owner, did):
    owner = str(owner or '').strip()
    with closing(_main_conn()) as c, c:
        row = c.execute('SELECT * FROM am_delegations WHERE id=? AND owner=?', (did, owner)).fetchone()
        if not row:
            raise ValueError('任务不存在或不属于你')
        if row['status'] in ('open', 'active'):
            c.execute("UPDATE am_delegations SET status='active', updated=? WHERE id=?", (_now(), did))
        return dict(c.execute('SELECT * FROM am_delegations WHERE id=?', (did,)).fetchone())


def submit(owner, delegation_id, title, conclusion, evidence='', impact='', unresolved='', derived_from=None):
    """子人格提交回流卡片（L1）：只进主库的 am_cards，细节留在自己的库。"""
    owner = str(owner or '').strip()
    conclusion = str(conclusion or '').strip()
    title = str(title or '').strip()
    if not owner or not title or not conclusion:
        raise ValueError('回流卡片需要 from_persona、title 与 conclusion')
    if len(conclusion) > 4000:
        raise ValueError('结论过长')
    with closing(_main_conn()) as c, c:
        d = c.execute('SELECT * FROM am_delegations WHERE id=?', (delegation_id,)).fetchone() if delegation_id else None
        if delegation_id and not d:
            raise ValueError('任务不存在')
        if d and d['owner'] != owner:
            raise ValueError('不能替别的子人格提交任务')
        project = (d['project'] if d else '') or ''
        cid = 'card_' + uuid.uuid4().hex[:12]
        now = _now()
        src = [str(x) for x in (derived_from or []) if str(x).strip()][:20]
        raw = json.dumps([owner, int(delegation_id or 0), title, conclusion, evidence, impact, unresolved, src, now], ensure_ascii=False)
        h = hashlib.sha256(raw.encode('utf8')).hexdigest()
        c.execute('INSERT INTO am_cards(id,delegation_id,project,from_persona,to_persona,title,conclusion,evidence,impact,unresolved,derived_from,status,verdict_by,verdict_reason,hash,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (cid, int(delegation_id or 0), project, owner, '小七', title[:200], conclusion[:4000],
                   str(evidence or '').strip()[:2000], str(impact or '').strip()[:1000], str(unresolved or '').strip()[:1000],
                   json.dumps(src, ensure_ascii=False), 'submitted', '', '', h, now, now))
        if d:
            c.execute("UPDATE am_delegations SET status='submitted', card_id=?, updated=? WHERE id=?", (cid, now, delegation_id))
    return card(cid)


def card(cid):
    with closing(_main_conn()) as c:
        r = c.execute('SELECT * FROM am_cards WHERE id=?', (cid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        try:
            d['derived_from'] = json.loads(d.get('derived_from') or '[]')
        except Exception:
            d['derived_from'] = []
        return d


def cards(status='submitted', limit=10, budget_chars=2000, project=''):
    """主控收口：按预算硬截断返回卡片，超出的进 skipped（不硬塞）。"""
    limit = max(1, min(int(limit), 50))
    budget_chars = max(100, min(int(budget_chars), 20000))
    sql = 'SELECT * FROM am_cards WHERE 1=1'
    args = []
    if status:
        sql += ' AND status=?'; args.append(status)
    if project:
        sql += ' AND project=?'; args.append(project)
    sql += ' ORDER BY created ASC LIMIT ?'; args.append(limit * 3)
    with closing(_main_conn()) as c:
        rows = [dict(r) for r in c.execute(sql, args)]
    for x in rows:
        try:
            x['derived_from'] = json.loads(x.get('derived_from') or '[]')
        except Exception:
            x['derived_from'] = []
    inc, skipped, used = [], [], 0
    for x in rows:
        text = ' '.join(str(x.get(k) or '') for k in ('title', 'conclusion', 'evidence', 'impact', 'unresolved'))
        n = len(text)
        if len(inc) >= limit or (inc and used + n > budget_chars):
            skipped.append({'id': x['id'], 'title': x['title'], 'from_persona': x['from_persona'], 'chars': n})
            continue
        inc.append(x); used += n
    return {'cards': inc, 'skipped': skipped, 'used_chars': used, 'budget_chars': budget_chars, 'budget_hard': True}


def verdict(card_id, decision='accept', reason='', by='小七', write_back=True, project=''):
    """主控裁决：accept / merge / reject；accept|merge 时把结论合并进主库（L0 全局态），留痕哈希。"""
    if decision not in ('accept', 'merge', 'reject'):
        raise ValueError('decision 只能是 accept / merge / reject')
    c0 = card(card_id)
    if not c0:
        raise ValueError('没有这张回流卡片')
    if c0['status'] not in ('submitted', 'accepted', 'merged', 'rejected'):
        raise ValueError('卡片状态异常')
    now = _now()
    new_status = {'accept': 'accepted', 'merge': 'merged', 'reject': 'rejected'}[decision]
    written = None
    if decision in ('accept', 'merge') and write_back:
        topic = c0['title'][:100]
        body = '【子人格回流 · %s】%s：%s\n证据：%s\n影响面：%s\n未决项：%s\n卡片：%s / 任务 #%s' % (
            c0['from_persona'], c0['title'], c0['conclusion'], c0['evidence'] or '无', c0['impact'] or '无',
            c0['unresolved'] or '无', c0['id'], c0['delegation_id'])
        with _db_at(MAIN_DB):
            res = m.remember(c0['project'] or project or '通用', (str(by or '小七') + '@team'), 'verified', body,
                             '子人格回流卡片 ' + c0['id'], '', {'topic': topic, 'importance': 0.8,
                             'conditions': '来自子人格 %s 的任务产出' % c0['from_persona'],
                             'verify': '主控裁决 %s%s' % (decision, ('：' + reason) if reason else '')})
            written = res.get('id')
    with closing(_main_conn()) as c, c:
        c.execute("UPDATE am_cards SET status=?, verdict_by=?, verdict_reason=?, updated=? WHERE id=?",
                  (new_status, str(by or '小七')[:40], str(reason or '')[:500], now, card_id))
        if decision in ('accept', 'merge'):
            c.execute("UPDATE am_delegations SET status='done', updated=? WHERE id=?", (now, c0['delegation_id']))
        else:
            c.execute("UPDATE am_delegations SET status='open', card_id='', updated=? WHERE id=?", (now, c0['delegation_id']))
    out = card(card_id)
    out['written_record'] = written
    return out


def _caller_main(role):
    return _is_main_role(role)


def search(query, project='', limit=8, role='', deep=False):
    """跨库检索：主控默认查主库 + 所有子人格库；子人格只查自己的库（fail-closed）。"""
    limit = max(1, min(int(limit), 20))
    if not str(query or '').strip():
        raise ValueError('team search 需要 query')
    main = _caller_main(role)
    libs = []
    if main:
        libs.append({'owner': '小七', 'path': str(MAIN_DB), 'is_main': True})
        libs += [x for x in libraries() if not x['is_main']]
    else:
        owner = str(role).strip()
        try:
            p = m.persona(owner); owner = p.get('name') or owner
        except Exception:
            pass
        lib = library_for(owner)
        if not lib:
            raise ValueError('没有你的独立记忆库：' + owner)
        lib = dict(lib); lib['is_main'] = False
        libs.append(lib)
    hits = []
    for lib in libs:
        try:
            with _db_at(lib['path']):
                out = m.recall(project, query, limit, snippet_chars=300, role='', client='', deep=deep)
            for h in out:
                h['library'] = lib['owner']
                h['main_library'] = bool(lib.get('is_main'))
                hits.append(h)
        except Exception as exc:
            hits.append({'library': lib['owner'], 'error': str(exc)})
    hits = [h for h in hits if 'error' not in h]
    hits.sort(key=lambda h: -float(h.get('score') or 0))
    return hits[:limit]


def read(rid, library='', role=''):
    """按 ID 读记录：主控可读任意库；子人格只能读自己的库。"""
    rid = str(rid or '').strip()
    if not rid:
        raise ValueError('需要记录 ID')
    main = _caller_main(role)
    cands = []
    if library:
        owner = str(library).strip()
        is_main_lib = owner in ('小七', '主控', 'main')
        if not main:
            names = {n.casefold() for n in _sub_owner_names(role)}
            if is_main_lib or owner.casefold() not in names:
                raise ValueError('子人格只能读自己的库')
        if is_main_lib:
            path = MAIN_DB
        else:
            lib = library_for(owner)
            if not lib:
                raise ValueError('没有这个库：' + owner)
            path = Path(lib['path'])
        cands = [(owner, path, is_main_lib)]
    else:
        if main:
            cands = [('小七', MAIN_DB, True)] + [(x['owner'], Path(x['path']), False) for x in libraries() if not x['is_main']]
        else:
            owner = _sub_owner_names(role)[0] if _sub_owner_names(role) else str(role).strip()
            lib = library_for(owner)
            if not lib:
                raise ValueError('子人格只能读自己的库')
            cands = [(lib['owner'], Path(lib['path']), False)]
    for owner, path, is_main in cands:
        try:
            # read_memory 需要 project；这里按库直接读 records
            if not Path(path).exists():
                continue
            with closing(sqlite3.connect(str(path))) as c:
                c.row_factory = sqlite3.Row
                r = c.execute('SELECT * FROM records WHERE id=?', (rid,)).fetchone()
            if r:
                d = dict(r)
                d['library'] = owner
                d['main_library'] = bool(is_main)
                return d
        except sqlite3.Error:
            continue
    return None


def _sub_owner_names(role):
    """子人格调用者允许访问的 owner 名（自己）。"""
    r = str(role or '').strip()
    out = []
    if not r or _is_main_role(r):
        return out
    out.append(r)
    try:
        p = m.persona(r)
        n = p.get('name')
        if n and n not in out:
            out.append(n)
    except Exception:
        pass
    return out

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
