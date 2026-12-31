"""AgentMemory 记忆治理层（V2.6）。

参考 dsh-memory-kit（生命周期 / 保鲜期 / verify / seal / commit）、dsh-memzone（工作区绑定 / 注入日志 / 错误记忆）、
灵枢 dsh-memory（会话级 contextual、六要素与四要素、任务台账、热层与晋升预演）。

只做增量：所有表 CREATE TABLE IF NOT EXISTS，不物理删除 records，不改旧表结构。
"""
import datetime
import json
import math
import os
import re
import time
from contextlib import closing

SQL = """
CREATE TABLE IF NOT EXISTS am_lifecycle(
 rid TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'active',
 verified_at TEXT NOT NULL DEFAULT '', fresh_until TEXT NOT NULL DEFAULT '',
 sealed_reason TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS am_lifecycle_status ON am_lifecycle(status);
CREATE TABLE IF NOT EXISTS am_meta(
 rid TEXT PRIMARY KEY, purpose TEXT NOT NULL DEFAULT '', content_kind TEXT NOT NULL DEFAULT 'text',
 identity TEXT NOT NULL DEFAULT '', aliases TEXT NOT NULL DEFAULT '[]', protected INTEGER NOT NULL DEFAULT 0,
 conditions TEXT NOT NULL DEFAULT '', not_for TEXT NOT NULL DEFAULT '', verify TEXT NOT NULL DEFAULT '',
 session TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS am_tasks(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, name TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '',
 plan TEXT NOT NULL DEFAULT '[]', acceptance TEXT NOT NULL DEFAULT '', boundary TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'open', result TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS am_tasks_project ON am_tasks(project, status);
CREATE TABLE IF NOT EXISTS am_errors(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, signature TEXT NOT NULL, symptom TEXT NOT NULL DEFAULT '',
 cause TEXT NOT NULL DEFAULT '', fix TEXT NOT NULL DEFAULT '', verify TEXT NOT NULL DEFAULT '',
 source TEXT NOT NULL DEFAULT '', hits INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS am_errors_project ON am_errors(project);
CREATE TABLE IF NOT EXISTS am_injections(
 id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, session TEXT NOT NULL DEFAULT '', project TEXT NOT NULL DEFAULT '',
 trigger TEXT NOT NULL DEFAULT '', chars INTEGER NOT NULL DEFAULT 0, items INTEGER NOT NULL DEFAULT 0, item_ids TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS am_bindings(workspace TEXT PRIMARY KEY, project TEXT NOT NULL, updated TEXT NOT NULL);
"""

# 保鲜期（天）：core / protected 永不过期；其余到期只在检索与 stale 里标 STALE，不自动消失。
FRESH_DAYS = {'core': None, 'work': 3, 'episode': 30, 'practice': 90, 'fact': 180, 'contextual': 7}
STATUSES = ('active', 'superseded', 'archived')
TASK_STATUSES = ('open', 'active', 'blocked', 'done', 'dropped')
TASK_ACTIVE = ('open', 'active', 'blocked')

import memory as m  # noqa: E402  (memory 先把本模块的 SQL 装进 connect())


def _epoch(s):
    try:
        return datetime.datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()
    except Exception:
        return 0.0


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat(timespec='seconds')


def _clean_list(value, limit=16, width=40, name='aliases'):
    if value is None:
        return []
    if isinstance(value, str):
        value = [x for x in re.split(r'[，,、;；\n]+', value)]
    if not isinstance(value, (list, tuple)) or len(value) > limit:
        raise ValueError(name + ' 应为最多 %d 项的列表' % limit)
    out = []
    for v in value:
        s = str(v).strip()
        if not s:
            continue
        if len(s) > width:
            raise ValueError(name + ' 单项过长')
        if s not in out:
            out.append(s)
    return out


def validate_policy(policy):
    """在写库前校验治理相关字段（不改变 learning.metadata 的旧签名）。"""
    opts = policy or {}
    if not isinstance(opts, dict):
        raise ValueError('policy 应为对象')
    for key in ('purpose', 'content_kind', 'identity'):
        v = opts.get(key, '')
        if v is not None and (not isinstance(v, str) or len(v) > 60):
            raise ValueError(key + ' 应为不超过 60 字的字符串')
    for key in ('conditions', 'not_for', 'verify'):
        v = opts.get(key, '')
        if v is not None and (not isinstance(v, str) or len(v) > 4000):
            raise ValueError(key + ' 应为不超过 4000 字的字符串')
    _clean_list(opts.get('aliases'))
    layer = opts.get('layer')
    if layer is not None and layer not in FRESH_DAYS:
        raise ValueError('未知层级：' + str(layer))
    if layer == 'contextual' and not str(opts.get('session') or '').strip():
        raise ValueError('会话级 contextual 记忆需要 session')
    if layer == 'contextual' and len(str(opts.get('session'))) > 200:
        raise ValueError('session 过长')
    if opts.get('fresh_days') is not None:
        try:
            days = int(opts['fresh_days'])
        except (TypeError, ValueError):
            raise ValueError('fresh_days 应为整数天数')
        if not 1 <= days <= 3650:
            raise ValueError('fresh_days 应在 1 到 3650 之间')
    return True


def after_insert(c, rid, layer, policy, previous=''):
    """新记录落库后写生命周期与元数据；previous 指向的旧版本标 superseded。"""
    opts = policy or {}
    now = m._iso_now()
    ts = time.time()
    protected = 1 if opts.get('protected') else 0
    if opts.get('fresh_days') is not None:
        ttl = int(opts['fresh_days'])
    else:
        ttl = FRESH_DAYS.get(layer)
    if layer == 'core' or protected:
        ttl = None
    until = _iso(ts + ttl * 86400) if ttl else ''
    c.execute('INSERT OR REPLACE INTO am_lifecycle(rid,status,verified_at,fresh_until,sealed_reason,updated) VALUES(?,?,?,?,?,?)',
              (rid, 'active', now, until, '', now))
    aliases = json.dumps(_clean_list(opts.get('aliases')), ensure_ascii=False)
    session = str(opts.get('session') or '').strip() if layer == 'contextual' else ''
    c.execute('INSERT OR REPLACE INTO am_meta(rid,purpose,content_kind,identity,aliases,protected,conditions,not_for,verify,session) VALUES(?,?,?,?,?,?,?,?,?,?)',
              (rid, str(opts.get('purpose') or '').strip(), str(opts.get('content_kind') or 'text').strip(),
               str(opts.get('identity') or '').strip(), aliases, protected,
               str(opts.get('conditions') or '').strip(), str(opts.get('not_for') or '').strip(),
               str(opts.get('verify') or '').strip(), session))
    if previous:
        cur = c.execute("UPDATE am_lifecycle SET status='superseded', sealed_reason=?, updated=? WHERE rid=?",
                        ('被新版本取代', now, previous))
        if cur.rowcount == 0:
            c.execute('INSERT OR REPLACE INTO am_lifecycle(rid,status,verified_at,fresh_until,sealed_reason,updated) VALUES(?,?,?,?,?,?)',
                      (previous, 'superseded', '', '', '被新版本取代', now))


# ---------------------------------------------------------------------------
# 生命周期：verify / seal / stale / protect
# ---------------------------------------------------------------------------
def verify(project, ids):
    """只刷新 verified_at / fresh_until，不改正文。仅 active 记录。"""
    ids = [str(i).strip() for i in (ids or []) if str(i).strip()]
    ids = list(dict.fromkeys(ids))
    if not ids or len(ids) > 50:
        raise ValueError('ids 应为 1 到 50 个记录 ID')
    now = m._iso_now()
    ts = time.time()
    ok, skipped = [], []
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        for rid in ids:
            row = c.execute(
                "SELECT r.id,r.kind,p.layer,x.protected FROM records r LEFT JOIN am_policy p ON p.rid=r.id "
                "LEFT JOIN am_meta x ON x.rid=r.id LEFT JOIN am_lifecycle l ON l.rid=r.id "
                "WHERE r.project=? AND r.id=? AND r.id NOT IN (SELECT id FROM am_stale) AND COALESCE(l.status,'active')='active'",
                (project, rid)).fetchone()
            if not row:
                skipped.append(rid)
                continue
            layer = row['layer'] or m.learning.LAYER.get(row['kind'], 'episode')
            ttl = FRESH_DAYS.get(layer)
            if layer == 'core' or row['protected']:
                ttl = None
            until = _iso(ts + ttl * 86400) if ttl else ''
            c.execute("INSERT INTO am_lifecycle(rid,status,verified_at,fresh_until,sealed_reason,updated) VALUES(?, 'active', ?, ?, '', ?) "
                      "ON CONFLICT(rid) DO UPDATE SET verified_at=excluded.verified_at, fresh_until=excluded.fresh_until, updated=excluded.updated",
                      (rid, now, until, now))
            ok.append(rid)
        c.commit()
    return {'verified': ok, 'skipped': skipped, 'verified_at': now}


def seal(project, ids, mode='archived', reason=''):
    """软封存：只改状态，不删记录、不改正文。read_memory 仍可查。"""
    if mode not in ('archived', 'superseded'):
        raise ValueError('mode 只能是 archived 或 superseded')
    ids = [str(i).strip() for i in (ids or []) if str(i).strip()]
    ids = list(dict.fromkeys(ids))
    if not ids or len(ids) > 50:
        raise ValueError('ids 应为 1 到 50 个记录 ID')
    reason = str(reason or '').strip()[:200]
    now = m._iso_now()
    ok, skipped = [], []
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        for rid in ids:
            row = c.execute(
                "SELECT r.id FROM records r LEFT JOIN am_lifecycle l ON l.rid=r.id WHERE r.project=? AND r.id=? "
                "AND r.id NOT IN (SELECT id FROM am_stale) AND COALESCE(l.status,'active')='active'", (project, rid)).fetchone()
            if not row:
                skipped.append(rid)
                continue
            c.execute("INSERT INTO am_lifecycle(rid,status,verified_at,fresh_until,sealed_reason,updated) VALUES(?,?,?,?,?,?) "
                      "ON CONFLICT(rid) DO UPDATE SET status=excluded.status, sealed_reason=excluded.sealed_reason, updated=excluded.updated",
                      (rid, mode, now, '', reason, now))
            ok.append(rid)
        c.commit()
    return {'sealed': ok, 'skipped': skipped, 'mode': mode, 'reason': reason}


def stale(project='', limit=50):
    """列出保鲜期已过、仍为 active 的记录（只报告，不改状态）。"""
    limit = max(1, min(int(limit), 200))
    now = time.time()
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        meta = m.learning.policies(c, project or '*')
        rows = []
        for rid, v in meta.items():
            if v.get('status') != 'active' or not v.get('stale'):
                continue
            rows.append((v.get('fresh_until') or '', rid, v))
        rows.sort()
        out = []
        for until, rid, v in rows[:limit]:
            r = c.execute('SELECT id,project,agent,kind,body,created FROM records WHERE id=?', (rid,)).fetchone()
            if not r:
                continue
            out.append({'id': rid, 'project': r['project'], 'agent': r['agent'], 'kind': r['kind'],
                        'layer': v.get('layer'), 'topic': v.get('topic'), 'importance': v.get('importance'),
                        'verified_at': v.get('verified_at'), 'fresh_until': v.get('fresh_until'),
                        'overdue_days': round(max(0.0, (now - _epoch(until)) / 86400), 1),
                        'body': r['body'][:300], 'truncated': len(r['body']) > 300})
        return {'count': len(rows), 'shown': len(out), 'items': out}


def protect(project, rid, on=True):
    """保护：不衰减、不判过期（fresh_until 清空）。on=False 恢复按层保鲜。"""
    if not rid:
        raise ValueError('需要记录 ID')
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute("SELECT r.id,r.kind,p.layer FROM records r LEFT JOIN am_policy p ON p.rid=r.id WHERE r.project=? AND r.id=?",
                        (project, rid)).fetchone()
        if not row:
            c.rollback()
            raise ValueError('记录不存在或项目不符')
        layer = row['layer'] or m.learning.LAYER.get(row['kind'], 'episode')
        c.execute("INSERT INTO am_meta(rid,protected) VALUES(?,?) ON CONFLICT(rid) DO UPDATE SET protected=excluded.protected",
                  (rid, 1 if on else 0))
        now = m._iso_now()
        ttl = None if (on or layer == 'core') else FRESH_DAYS.get(layer)
        until = _iso(time.time() + ttl * 86400) if ttl else ''
        c.execute("INSERT INTO am_lifecycle(rid,status,verified_at,fresh_until,sealed_reason,updated) VALUES(?,?,?,?,?,?) "
                  "ON CONFLICT(rid) DO UPDATE SET fresh_until=excluded.fresh_until, updated=excluded.updated",
                  (rid, 'active', now, until, '', now))
        c.commit()
        return m.learning.policy_for(c, project, rid)


# ---------------------------------------------------------------------------
# commit：向量近重复合并（以 previous 取代链实现“更新已有条目”）
# ---------------------------------------------------------------------------
def _cosine(a, b):
    if a is None or b is None or len(a) != len(b):
        return 0.0
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if not na or not nb:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def _query_doc_vector(text):
    model = m._active_model()
    if model == m.BGE_MODEL_ID:
        b = m._get_bge()
        if b is None:
            return model, None
        vecs = b.embed_documents([text])
        return model, [float(x) for x in vecs[0]]
    return model, m._unpack(m._hash_embed_text(text))


def commit(project, agent, kind, body, source, policy=None, threshold=0.15):
    """去重提交：同项目同 kind 的 active 记录里找余弦距离 ≤ threshold 的最近一条，命中则写新版本接替它。"""
    policy = dict(policy or {})
    threshold = max(0.0, min(float(threshold), 1.0))
    layer = policy.get('layer') or m.learning.LAYER.get(kind, 'episode')
    text = ' '.join([str(project or ''), str(source or ''), str(body or '')])
    model, qv = _query_doc_vector(text)
    best = None
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        meta = m.learning.policies(c, project)
        for r in c.execute('SELECT v.record_id AS rid, v.vector AS vector, v.dim AS dim FROM record_vectors v JOIN records r ON r.id=v.record_id WHERE r.project=? AND v.model=?', (project, model)):
            v = meta.get(r['rid'])
            if not v or v.get('status') != 'active':
                continue
            dv = m._unpack(r['vector'], r['dim'])
            sim = _cosine(qv, dv)
            dist = 1.0 - sim
            if best is None or dist < best[0]:
                best = (dist, r['rid'])
    if qv is None:
        res = m.remember(project, agent, kind, body, source, '', policy)
        res.update(merged=False, dedupeSkipped=True)
        return res
    if best and best[0] <= threshold:
        res = m.remember(project, agent, kind, body, source, best[1], policy)
        if res.get('duplicate'):
            res.update(merged=False, duplicate=True, supersedes=None, distance=round(best[0], 4), dedupeSkipped=False)
            return res
        res.update(merged=True, supersedes=best[1], distance=round(best[0], 4), dedupeSkipped=False)
        return res
    res = m.remember(project, agent, kind, body, source, '', policy)
    res.update(merged=False, distance=round(best[0], 4) if best else None, dedupeSkipped=False)
    return res


# ---------------------------------------------------------------------------
# 任务台账
# ---------------------------------------------------------------------------
def _task_row(r):
    d = dict(r)
    try:
        d['plan'] = json.loads(d.get('plan') or '[]')
    except Exception:
        d['plan'] = []
    return d


def task_list(project='', status='', limit=40):
    limit = max(1, min(int(limit), 100))
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        if status == 'active_only':
            rows = c.execute("SELECT * FROM am_tasks WHERE project=? AND status IN ('open','active','blocked') ORDER BY CASE status WHEN 'blocked' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, updated DESC LIMIT ?", (project, limit))
        elif status:
            if status not in TASK_STATUSES:
                raise ValueError('status 只能是 ' + ' / '.join(TASK_STATUSES))
            rows = c.execute('SELECT * FROM am_tasks WHERE project=? AND status=? ORDER BY updated DESC LIMIT ?', (project, status, limit))
        elif project:
            rows = c.execute('SELECT * FROM am_tasks WHERE project=? ORDER BY CASE status WHEN \'blocked\' THEN 0 WHEN \'active\' THEN 1 WHEN \'open\' THEN 2 WHEN \'done\' THEN 3 ELSE 4 END, updated DESC LIMIT ?', (project, limit))
        else:
            rows = c.execute('SELECT * FROM am_tasks ORDER BY updated DESC LIMIT ?', (limit,))
        return [_task_row(r) for r in rows]


def task_add(project, name, goal='', plan=None, acceptance='', boundary=''):
    project, name = str(project or '').strip(), str(name or '').strip()
    if not project or not name:
        raise ValueError('任务需要项目和名称')
    if isinstance(plan, str):
        plan = [x.strip() for x in plan.splitlines() if x.strip()]
    plan = [str(x).strip() for x in (plan or []) if str(x).strip()][:30]
    now = m._iso_now()
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        cur = c.execute('INSERT INTO am_tasks(project,name,goal,plan,acceptance,boundary,status,result,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (project, name[:200], str(goal or '').strip()[:4000], json.dumps(plan, ensure_ascii=False),
                         str(acceptance or '').strip()[:2000], str(boundary or '').strip()[:2000], 'open', '', now, now))
        tid = cur.lastrowid
        c.commit()
        return _task_row(c.execute('SELECT * FROM am_tasks WHERE id=?', (tid,)).fetchone())


def task_update(project, tid, patch):
    if not isinstance(patch, dict):
        raise ValueError('patch 应为对象')
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM am_tasks WHERE id=? AND project=?', (tid, project)).fetchone()
        if not row:
            c.rollback()
            raise ValueError('任务不存在或项目不符')
        cur = _task_row(row)
        for key in ('name', 'goal', 'acceptance', 'boundary', 'result'):
            if key in patch and patch[key] is not None:
                cur[key] = str(patch[key]).strip()[:4000]
        if patch.get('plan_add'):
            add = patch['plan_add']
            if isinstance(add, str):
                add = [x.strip() for x in add.splitlines() if x.strip()]
            plan = list(cur.get('plan') or [])
            for x in add:
                x = str(x).strip()
                if x and x not in plan:
                    plan.append(x[:500])
            cur['plan'] = plan[:30]
        if patch.get('plan') is not None:
            plan = patch['plan']
            if isinstance(plan, str):
                plan = [x.strip() for x in plan.splitlines() if x.strip()]
            cur['plan'] = [str(x).strip()[:500] for x in plan if str(x).strip()][:30]
        if patch.get('status') is not None:
            st = str(patch['status']).strip()
            if st not in TASK_STATUSES:
                raise ValueError('status 只能是 ' + ' / '.join(TASK_STATUSES))
            if st == 'done':
                if not cur.get('acceptance', '').strip():
                    raise ValueError('任务没有验收标准，不能标 done')
                if not cur.get('result', '').strip():
                    raise ValueError('标 done 必须写清 result（结果）')
            cur['status'] = st
        if not cur.get('name'):
            raise ValueError('任务名称不能为空')
        now = m._iso_now()
        c.execute('UPDATE am_tasks SET name=?,goal=?,plan=?,acceptance=?,boundary=?,status=?,result=?,updated=? WHERE id=? AND project=?',
                  (cur['name'], cur['goal'], json.dumps(cur.get('plan') or [], ensure_ascii=False), cur['acceptance'], cur['boundary'],
                   cur['status'], cur['result'], now, tid, project))
        c.commit()
        return _task_row(c.execute('SELECT * FROM am_tasks WHERE id=?', (tid,)).fetchone())


# ---------------------------------------------------------------------------
# 错误记忆
# ---------------------------------------------------------------------------
def error_add(project, signature, symptom='', cause='', fix='', verify='', source=''):
    project, signature = str(project or '').strip(), str(signature or '').strip()
    if not project or not signature:
        raise ValueError('错误记忆需要项目和签名/报错关键词')
    if not str(fix or '').strip():
        raise ValueError('错误记忆需要修复办法 fix')
    now = m._iso_now()
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        old = c.execute("SELECT id FROM am_errors WHERE project=? AND lower(signature)=lower(?)", (project, signature)).fetchone()
        if old:
            c.execute('UPDATE am_errors SET symptom=?,cause=?,fix=?,verify=?,source=?,updated=? WHERE id=?',
                      (str(symptom or '').strip()[:4000], str(cause or '').strip()[:4000], str(fix).strip()[:8000],
                       str(verify or '').strip()[:2000], str(source or '').strip()[:500], now, old['id']))
            eid = old['id']
            updated = True
        else:
            cur = c.execute('INSERT INTO am_errors(project,signature,symptom,cause,fix,verify,source,hits,created,updated) VALUES(?,?,?,?,?,?,?,0,?,?)',
                            (project, signature[:300], str(symptom or '').strip()[:4000], str(cause or '').strip()[:4000],
                             str(fix).strip()[:8000], str(verify or '').strip()[:2000], str(source or '').strip()[:500], now, now))
            eid = cur.lastrowid
            updated = False
        c.commit()
        return dict(c.execute('SELECT * FROM am_errors WHERE id=?', (eid,)).fetchone()) | {'updated_existing': updated}


def error_search(project, query='', limit=8):
    limit = max(1, min(int(limit), 30))
    query = str(query or '').strip()
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        rows = [dict(r) for r in c.execute("SELECT * FROM am_errors WHERE project=? OR project='通用'", (project or '',))]
        if not rows:
            return []
        if not query:
            rows.sort(key=lambda r: (-(r['hits'] or 0), r['updated']))
            return rows[:limit]
        toks = {t for t in m._tokens(query) if len(t) >= 2}
        toks.update(t.casefold() for t in re.split(r'[\s,，。;；]+', query) if len(t) >= 2)
        q = query.casefold()
        scored = []
        for r in rows:
            sig = (r['signature'] or '').casefold()
            body = ' '.join(str(r[k] or '') for k in ('symptom', 'cause', 'fix', 'verify')).casefold()
            score = 0.0
            if q and q in sig:
                score += 3.0
            for t in toks:
                if t in sig:
                    score += 1.5
                elif t in body:
                    score += 0.6
            if score > 0:
                scored.append((score, r))
        scored.sort(key=lambda x: (-x[0], -(x[1]['hits'] or 0), x[1]['updated']))
        out = []
        for _, r in scored[:limit]:
            c.execute('UPDATE am_errors SET hits=hits+1 WHERE id=?', (r['id'],))
            r['hits'] = (r['hits'] or 0) + 1
            out.append(r)
        c.commit()
        return out


# ---------------------------------------------------------------------------
# 工作区绑定 / 注入日志
# ---------------------------------------------------------------------------
def _norm_ws(path):
    p = str(path or '').strip().strip('"')
    if not p:
        return ''
    try:
        p = os.path.normcase(os.path.abspath(os.path.normpath(p)))
    except Exception:
        p = os.path.normcase(p)
    return p.rstrip('\\/')


def bind(workspace, project=''):
    ws = _norm_ws(workspace)
    if not ws:
        raise ValueError('需要工作区路径')
    project = str(project or '').strip()
    now = m._iso_now()
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        if not project:
            c.execute('DELETE FROM am_bindings WHERE workspace=?', (ws,))
            c.commit()
            return {'workspace': ws, 'project': '', 'removed': True}
        c.execute('INSERT OR REPLACE INTO am_bindings(workspace,project,updated) VALUES(?,?,?)', (ws, project, now))
        c.commit()
    return {'workspace': ws, 'project': project, 'removed': False}


def project_for_workspace(workspace):
    ws = _norm_ws(workspace)
    if not ws:
        return ''
    with closing(m.connect()) as c:
        rows = [dict(r) for r in c.execute('SELECT workspace, project FROM am_bindings')]
    best = ''
    for r in rows:
        w = r['workspace']
        if ws == w or ws.startswith(w + os.sep) or ws.startswith(w + '/'):
            if len(w) > len(best):
                best = w
    if not best:
        return ''
    return next(r['project'] for r in rows if r['workspace'] == best)


def bindings():
    with closing(m.connect()) as c:
        return [dict(r) for r in c.execute('SELECT * FROM am_bindings ORDER BY updated DESC')]


def log_injection(session, project, trigger='', item_ids=None, chars=0):
    ids = [str(i) for i in (item_ids or []) if str(i).strip()][:40]
    session = str(session or '')[:200]
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('INSERT INTO am_injections(ts,session,project,trigger,chars,items,item_ids) VALUES(?,?,?,?,?,?,?)',
                  (m._iso_now(), session, str(project or '')[:120], str(trigger or '')[:60], max(0, int(chars or 0)), len(ids), json.dumps(ids)))
        c.execute('DELETE FROM am_injections WHERE id NOT IN (SELECT id FROM am_injections ORDER BY id DESC LIMIT 500)')
        c.commit()


def injections(project='', limit=50):
    limit = max(1, min(int(limit), 200))
    with closing(m.connect()) as c:
        if project:
            rows = c.execute('SELECT * FROM am_injections WHERE project=? ORDER BY id DESC LIMIT ?', (project, limit))
        else:
            rows = c.execute('SELECT * FROM am_injections ORDER BY id DESC LIMIT ?', (limit,))
        out = []
        for r in rows:
            d = dict(r)
            try:
                d['item_ids'] = json.loads(d.get('item_ids') or '[]')
            except Exception:
                d['item_ids'] = []
            out.append(d)
        return out


# ---------------------------------------------------------------------------
# 每周晋升：preview（只读候选与缺项） / apply（显式落盘为 practice）
# ---------------------------------------------------------------------------
SIX = (('conditions', '生效条件'), ('verify', '验证方式'), ('not_for', '不适用条件'))


def promote_preview(project, min_merge=2, min_importance=0.6):
    min_merge = max(2, min(int(min_merge), 10))
    min_importance = max(0.0, min(float(min_importance), 1.0))
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        rows = m.learning.active(c, project)
        issues = m.learning.conflicts(rows)
        blocked = {i for g in issues for i in g['ids']}
        used = {i for r in rows for i in (r.get('evidence') or [])}
        groups = {}
        for r in rows:
            if r['id'] in used or r['id'] in blocked or not r.get('topic'):
                continue
            if r.get('layer') not in ('work', 'episode', 'fact', 'contextual'):
                continue
            groups.setdefault((r.get('scope'), r.get('owner'), r['topic']), []).append(r)
        out = []
        for key, group in groups.items():
            bodies = {x['body'].strip() for x in group}
            if len(bodies) < 2:
                continue
            top = max(float(x.get('importance') or 0) for x in group)
            missing = []
            if len(bodies) < min_merge:
                missing.append('独立证据条数 %d < %d' % (len(bodies), min_merge))
            if top < min_importance:
                missing.append('最高重要度 %.2f < %.2f' % (top, min_importance))
            missing.append('apply 时需补：生效条件 / 验证方式 / 不适用条件 / 结论正文')
            out.append({'topic': key[2], 'scope': key[0], 'owner': key[1], 'count': len(bodies),
                        'max_importance': round(top, 3), 'eligible': len(bodies) >= min_merge and top >= min_importance,
                        'ids': [x['id'] for x in group][:12],
                        'items': [{'id': x['id'], 'layer': x.get('layer'), 'importance': x.get('importance'),
                                   'body': x['body'][:160]} for x in group][:12],
                        'missing': missing})
        out.sort(key=lambda x: (-int(x['eligible']), -x['count'], -x['max_importance'], x['topic']))
        return {'project': project, 'thresholds': {'min_merge': min_merge, 'min_importance': min_importance},
                'count': len(out), 'candidates': out}


def promote_apply(project, agent, topic, body, evidence, conditions, verify, not_for, role='', client='',
                  purpose='', content_kind='', aliases=None):
    topic, body = str(topic or '').strip(), str(body or '').strip()
    evidence = [str(i).strip() for i in (evidence or []) if str(i).strip()]
    fields = {'conditions': str(conditions or '').strip(), 'verify': str(verify or '').strip(), 'not_for': str(not_for or '').strip()}
    missing = [label for key, label in SIX if not fields[key]]
    if not topic:
        missing.append('主题')
    if not body:
        missing.append('结论正文')
    if len(set(evidence)) < 2:
        missing.append('至少 2 条独立证据 ID')
    if not str(agent or '').strip():
        missing.append('agent')
    if missing:
        raise ValueError('晋升材料不全：' + '、'.join(missing))
    role = m.learning.alias(role)
    if role and client:
        raise ValueError('需指定单一范围（role 或 client）')
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        rows = [r for r in m.learning.active(c, project) if r['id'] in evidence and m.learning.visible(r, role, client)]
        if len({r['body'].strip() for r in rows}) < 2 or len(rows) != len(set(evidence)):
            raise ValueError('证据不足、不可见或包含无效 ID')
        if m.learning.conflicts(rows):
            raise ValueError('证据之间存在冲突，先处理冲突')
        allrows = m.learning.active(c, project)
        if any(set(evidence).intersection(g['ids']) for g in m.learning.conflicts(allrows)):
            raise ValueError('证据涉及同主题冲突，先处理')
        if any(r.get('topic') == topic and r.get('layer') == 'practice' and r['body'] != body and m.learning.visible(r, role, client) for r in allrows):
            raise ValueError('已有同主题经验，请检查并订正')
    policy = {'layer': 'practice', 'topic': topic, 'evidence': evidence,
              'scope': 'persona' if role else 'client' if client else 'project', 'owner': role or client,
              'conditions': fields['conditions'], 'verify': fields['verify'], 'not_for': fields['not_for'],
              'purpose': purpose or '做治理', 'content_kind': content_kind or 'lesson', 'aliases': aliases or []}
    res = m.remember(project, agent, 'note', body, '每周复盘晋升', '', policy)
    res['promoted'] = True
    try:
        import knowledge
        res['knowledge'] = knowledge.build()
    except Exception as exc:
        res['knowledge_error'] = str(exc)[:200]
    return res


# ---------------------------------------------------------------------------
# 热层（派生缓存，可删可重建）
# ---------------------------------------------------------------------------
def hot_tier_text():
    now = time.time()
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        meta = m.learning.policies(c, '*')
        rows = []
        for r in c.execute('SELECT id,project,agent,kind,body,created FROM records ORDER BY rowid DESC'):
            v = meta.get(r['id'])
            if v and v.get('status') == 'active':
                rows.append(dict(r) | v)
    core = sorted([r for r in rows if r.get('layer') == 'core'], key=lambda r: -float(r.get('importance') or 0))[:12]
    recent = [r for r in rows if now - m._created_epoch(r['created']) <= 7 * 86400][:24]
    know = [r for r in rows if r.get('layer') in ('fact', 'practice') and float(r.get('importance') or 0) >= 0.7][:20]
    stale_n = sum(1 for r in rows if r.get('stale'))
    lines = ['# 热层（派生缓存）', '', '> 自动生成；真源是 Shared/memory.db，可删可重建。更新：' + m._iso_now()[:19].replace('T', ' '), '',
             '## 核心（core）', '']
    def line(r):
        return '- [%s] %s · %s · %s' % (r['project'], m._snippet(r['body'], 140).replace('\n', ' '), r.get('layer'), r['id'])
    if not core:
        lines.append('（暂无）')
    lines += [line(r) for r in core]
    lines += ['', '## 近 7 天', '']
    lines += [line(r) for r in recent] or ['（暂无）']
    lines += ['', '## 高重要度知识（importance ≥ 0.7）', '']
    lines += [line(r) for r in know] or ['（暂无）']
    lines += ['', '## 保鲜期提醒', '', '- 已过期未复核：%d 条（用 stale / verify 处理）' % stale_n]
    return '\n'.join(lines).rstrip() + '\n'


# ---------------------------------------------------------------------------
# 概览 / CLI 分发
# ---------------------------------------------------------------------------
def overview(project=''):
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        meta = m.learning.policies(c, project or '*')
        statuses = {}
        stale_n = 0
        protected_n = 0
        for v in meta.values():
            statuses[v.get('status', 'active')] = statuses.get(v.get('status', 'active'), 0) + 1
            stale_n += 1 if v.get('stale') else 0
            protected_n += 1 if v.get('protected') else 0
    return {'statuses': statuses, 'stale': stale_n, 'protected': protected_n,
            'tasks': task_list(project, limit=30), 'errors': [dict(r) for r in _errors(project)],
            'injections': injections(project, 30), 'bindings': bindings()}


def _errors(project='', limit=30):
    with closing(m.connect()) as c:
        if project:
            return c.execute('SELECT * FROM am_errors WHERE project=? ORDER BY hits DESC, updated DESC LIMIT ?', (project, limit)).fetchall()
        return c.execute('SELECT * FROM am_errors ORDER BY hits DESC, updated DESC LIMIT ?', (limit,)).fetchall()


def cli(payload):
    """python memory.py gov '<json>' 统一入口；action 与 controller 事件同名。"""
    if isinstance(payload, str):
        payload = json.loads(payload)
    action = str(payload.get('action') or '').strip()
    project = str(payload.get('project') or '').strip()
    if action == 'verify':
        return verify(project, payload.get('ids') or [])
    if action == 'seal':
        return seal(project, payload.get('ids') or [], payload.get('mode', 'archived'), payload.get('reason', ''))
    if action == 'stale':
        return stale(project, payload.get('limit', 50))
    if action == 'protect':
        return protect(project, payload.get('id', ''), payload.get('on', True) is not False)
    if action == 'commit':
        return commit(project, payload.get('agent', ''), payload.get('kind', 'note'), payload.get('body', ''),
                      payload.get('source', ''), payload.get('policy'), payload.get('threshold', 0.15))
    if action == 'tasks':
        sub = payload.get('op', 'list')
        if sub == 'add':
            return task_add(project, payload.get('name', ''), payload.get('goal', ''), payload.get('plan'),
                            payload.get('acceptance', ''), payload.get('boundary', ''))
        if sub == 'update':
            return task_update(project, payload.get('id'), payload.get('patch') or {})
        return {'tasks': task_list(project, payload.get('status', ''), payload.get('limit', 40))}
    if action == 'errors':
        sub = payload.get('op', 'search')
        if sub == 'add':
            return error_add(project, payload.get('signature', ''), payload.get('symptom', ''), payload.get('cause', ''),
                             payload.get('fix', ''), payload.get('verify', ''), payload.get('source', ''))
        return {'errors': error_search(project, payload.get('query', ''), payload.get('limit', 8))}
    if action == 'promote':
        sub = payload.get('op', 'preview')
        if sub == 'apply':
            return promote_apply(project, payload.get('agent', ''), payload.get('topic', ''), payload.get('body', ''),
                                 payload.get('evidence') or [], payload.get('conditions', ''), payload.get('verify', ''),
                                 payload.get('not_for', ''), payload.get('role', ''), payload.get('client', ''),
                                 payload.get('purpose', ''), payload.get('content_kind', ''), payload.get('aliases'))
        return promote_preview(project, payload.get('min_merge', 2), payload.get('min_importance', 0.6))
    if action == 'bind':
        return bind(payload.get('workspace', ''), project)
    if action == 'injections':
        return {'injections': injections(project, payload.get('limit', 50))}
    if action == 'governance':
        return overview(project)
    raise ValueError('未知治理操作：' + action)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
