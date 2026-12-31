"""只读数据源：给 DSH「小七记忆」面板提供 AgentMemory 的概览数据。

只读取 AgentMemory 自己的 memory.db / activity.db / Optional 下的整理文件，
不写库、不改原文、不读 外部知识库。输出 JSON（UTF-8）。
"""
import datetime
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import memory

ROOT = memory.root
OPT = ROOT / 'Optional'
DAILY_DIR = OPT / '每日整理'
WEEKLY_DIR = OPT / '每周复盘'
PANEL_FILES = ['用户档案.md', '项目档案.md', '记忆索引.md', '记忆图谱.md', '热层.md', '定时整理与前台回执.md']


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _file_info(path):
    try:
        st = path.stat()
        return {'name': path.name, 'size': st.st_size, 'mtime': datetime.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec='seconds')}
    except OSError:
        return {'name': path.name, 'size': 0, 'mtime': ''}


def _connect():
    c = sqlite3.connect(str(memory.db), timeout=10)
    c.row_factory = sqlite3.Row
    return c


def overview():
    out = {'generated': _now(), 'root': str(ROOT)}

    try:
        out['status'] = memory.auto_memory('status')
    except Exception as exc:
        out['status'] = {'error': str(exc)}

    try:
        out['stats'] = memory.stats()
    except Exception as exc:
        out['stats'] = {'error': str(exc)}

    try:
        p = memory.persona('小七')
        out['persona'] = {
            'name': p.get('name', ''), 'source': p.get('source', ''),
            'role': p.get('role', ''), 'goal': p.get('goal', ''),
            'former_names': p.get('former_names', []),
        }
    except Exception as exc:
        out['persona'] = {'error': str(exc)}

    try:
        out['profile'] = memory.memory_profile().get('profile', [])
    except Exception as exc:
        out['profile'] = []
        out['profile_error'] = str(exc)

    try:
        out['projects'] = memory.memory_projects().get('projects', [])
    except Exception as exc:
        out['projects'] = []
        out['projects_error'] = str(exc)

    # 最近的有效记忆（不含被替代、已撤回、am_stale 中的旧版本）
    recent = []
    try:
        with closing(_connect()) as c:
            rows = c.execute(
                "SELECT r.id, r.project, r.agent, r.kind, r.created, r.source, substr(r.body, 1, 420) AS excerpt, "
                "p.layer, p.scope, p.owner, p.topic, p.importance, "
                "COALESCE(l.status,'active') AS status, l.fresh_until AS fresh_until, COALESCE(x.protected,0) AS protected "
                "FROM records r LEFT JOIN am_policy p ON p.rid = r.id "
                "LEFT JOIN am_lifecycle l ON l.rid = r.id LEFT JOIN am_meta x ON x.rid = r.id "
                "WHERE r.kind != 'retracted' AND r.id NOT IN (SELECT id FROM am_stale) "
                "AND COALESCE(l.status,'active') = 'active' "
                "AND NOT EXISTS (SELECT 1 FROM records b WHERE b.previous = r.id) "
                "ORDER BY r.created DESC LIMIT 60"
            ).fetchall()
            for row in rows:
                item = dict(row)
                item['body_length'] = 0
                recent.append(item)
            # 正文长度（避免把 420 字截断误当全文）
            for item in recent:
                try:
                    item['body_length'] = c.execute('SELECT length(body) FROM records WHERE id=?', (item['id'],)).fetchone()[0]
                except Exception:
                    pass
    except Exception as exc:
        out['recent_error'] = str(exc)
    out['recent'] = recent

    try:
        out['governance'] = _governance()
    except Exception as exc:
        out['governance'] = {'error': str(exc)}

    try:
        import team as _team
        out['team'] = _team.overview('小七')
    except Exception as exc:
        out['team'] = {'error': str(exc)}

    # 整理文件清单
    def listing(folder):
        try:
            return [_file_info(p) for p in sorted(folder.glob('*.md'), reverse=True)][:40]
        except Exception:
            return []

    out['daily'] = listing(DAILY_DIR)
    out['weekly'] = listing(WEEKLY_DIR)
    out['files'] = [_file_info(OPT / n) for n in PANEL_FILES if (OPT / n).exists()]

    # 调度/中转状态
    dispatch = {'meta': {}, 'online': [], 'jobs': []}
    try:
        with closing(_connect()) as c:
            names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'am_dispatch_meta' in names:
                dispatch['meta'] = {r[0]: r[1] for r in c.execute('SELECT k, v FROM am_dispatch_meta')}
            if 'am_online' in names:
                dispatch['online'] = [dict(r) for r in c.execute('SELECT client, last_seen FROM am_online ORDER BY client')]
            if 'am_jobs' in names:
                dispatch['jobs'] = [dict(r) for r in c.execute(
                    'SELECT day, state, owner, updated, detail, answer FROM am_jobs ORDER BY day DESC LIMIT 14')]
    except Exception as exc:
        dispatch['error'] = str(exc)
    out['dispatch'] = dispatch

    return out


def record(rid):
    if not rid or not isinstance(rid, str):
        raise ValueError('缺少记录 ID')
    with closing(_connect()) as c:
        row = c.execute('SELECT * FROM records WHERE id=?', (rid,)).fetchone()
        if not row:
            raise ValueError('没有这条记录')
        item = dict(row)
        try:
            pol = c.execute('SELECT layer, scope, owner, topic, importance FROM am_policy WHERE rid=?', (rid,)).fetchone()
            item['policy'] = dict(pol) if pol else None
        except Exception:
            item['policy'] = None
        try:
            item['replaced_by'] = c.execute('SELECT id FROM records WHERE previous=?', (rid,)).fetchone()[0]
        except Exception:
            item['replaced_by'] = None
        item['stale'] = bool(c.execute('SELECT 1 FROM am_stale WHERE id=?', (rid,)).fetchone())
        try:
            life = c.execute('SELECT status, verified_at, fresh_until, sealed_reason FROM am_lifecycle WHERE rid=?', (rid,)).fetchone()
            if life:
                item['lifecycle'] = dict(life)
        except Exception:
            pass
        try:
            meta = c.execute('SELECT purpose, content_kind, identity, aliases, protected, conditions, not_for, verify, session FROM am_meta WHERE rid=?', (rid,)).fetchone()
            if meta:
                item['meta'] = dict(meta)
        except Exception:
            pass
    return item


def _governance():
    """治理概览：状态分布、过期条目、任务台账、错误记忆、注入日志、工作区绑定。"""
    g = {'statuses': {}, 'stale': [], 'stale_count': 0, 'tasks': [], 'errors': [], 'injections': [], 'bindings': []}
    with closing(_connect()) as c:
        meta = memory.learning.policies(c, '*')
        for v in meta.values():
            s = v.get('status', 'active')
            g['statuses'][s] = g['statuses'].get(s, 0) + 1
        stale = sorted((v.get('fresh_until') or '', rid) for rid, v in meta.items() if v.get('status') == 'active' and v.get('stale'))
        g['stale_count'] = len(stale)
        for until, rid in stale[:12]:
            r = c.execute('SELECT project, kind, body FROM records WHERE id=?', (rid,)).fetchone()
            v = meta.get(rid, {})
            if r:
                g['stale'].append({'id': rid, 'project': r['project'], 'kind': r['kind'], 'layer': v.get('layer'),
                                   'topic': v.get('topic'), 'fresh_until': until, 'body': r['body'][:220]})

        def q(sql, args=()):
            try:
                return [dict(r) for r in c.execute(sql, args)]
            except sqlite3.Error:
                return []
        g['tasks'] = q("SELECT * FROM am_tasks ORDER BY CASE status WHEN 'blocked' THEN 0 WHEN 'active' THEN 1 WHEN 'open' THEN 2 ELSE 3 END, updated DESC LIMIT 30")
        for t in g['tasks']:
            try:
                t['plan'] = json.loads(t.get('plan') or '[]')
            except Exception:
                t['plan'] = []
        g['errors'] = q('SELECT * FROM am_errors ORDER BY hits DESC, updated DESC LIMIT 30')
        g['injections'] = q('SELECT * FROM am_injections ORDER BY id DESC LIMIT 30')
        for it in g['injections']:
            try:
                it['item_ids'] = json.loads(it.get('item_ids') or '[]')
            except Exception:
                it['item_ids'] = []
        g['bindings'] = q('SELECT * FROM am_bindings ORDER BY updated DESC')
        g['traits'] = q("SELECT * FROM am_traits ORDER BY CASE status WHEN 'ready' THEN 0 WHEN 'tentative' THEN 1 WHEN 'durable' THEN 2 ELSE 3 END, updated DESC LIMIT 40")
        for t in g['traits']:
            for k in ('evidence', 'scenes'):
                try:
                    t[k] = json.loads(t.get(k) or '[]')
                except Exception:
                    t[k] = []
        g['preferences'] = q("SELECT * FROM am_preferences ORDER BY CASE status WHEN 'candidate' THEN 0 ELSE 1 END, id DESC LIMIT 30")
        for p in g['preferences']:
            try:
                p['evidence'] = json.loads(p.get('evidence') or '[]')
            except Exception:
                p['evidence'] = []
        g['diaries'] = q('SELECT * FROM am_diaries ORDER BY day DESC LIMIT 14')
        for d in g['diaries']:
            try:
                d['source_ids'] = json.loads(d.get('source_ids') or '[]')
            except Exception:
                d['source_ids'] = []
        try:
            meta = {r[0]: r[1] for r in c.execute('SELECT k, v FROM am_dispatch_meta')}
        except sqlite3.Error:
            meta = {}
        g['dispatch_policy'] = {'preferred_agent': meta.get('preferred_agent', ''), 'fallback_agents': meta.get('fallback_agents', '[]')}
        try:
            import knowledge
            g['knowledge'] = knowledge.status()
        except Exception as exc:
            g['knowledge'] = {'error': str(exc), 'files': []}
    return g


def file_text(name):
    if not name or not isinstance(name, str):
        raise ValueError('缺少文件名')
    name = name.replace('\\', '/').strip('/')
    parts = name.split('/')
    if len(parts) == 1 and parts[0] in PANEL_FILES:
        path = OPT / parts[0]
    elif len(parts) == 2 and parts[0] in ('每日整理', '每周复盘', '人格日记', '待同步知识库', '知识库') and parts[1].endswith('.md') and '/' not in parts[1] and '..' not in parts[1]:
        path = ((ROOT / '知识库') if parts[0] == '知识库' else (OPT / parts[0])) / parts[1]
    else:
        raise ValueError('只能读取面板白名单里的文件')
    if not path.exists():
        raise ValueError('文件不存在：' + name)
    text = path.read_text('utf8', errors='replace')
    if len(text) > 60000:
        text = text[:60000] + '\n\n…（内容过长，已截断）'
    return {'name': name, 'text': text, 'size': path.stat().st_size}


def knowledge_search(query, limit=8):
    import knowledge
    q = (query or '').strip()
    if not q:
        raise ValueError('缺少查询词')
    return {'query': q, 'results': knowledge.search(q, int(limit or 8)), 'status': knowledge.status()}


def main():
    sys.stdout.reconfigure(encoding='utf8')
    view = sys.argv[1] if len(sys.argv) > 1 else 'overview'
    try:
        if view == 'overview':
            result = overview()
        elif view == 'record':
            result = record(sys.argv[2] if len(sys.argv) > 2 else '')
        elif view == 'file':
            result = file_text(sys.argv[2] if len(sys.argv) > 2 else '')
        elif view == 'knowledge':
            result = knowledge_search(sys.argv[2] if len(sys.argv) > 2 else '', sys.argv[3] if len(sys.argv) > 3 else 8)
        else:
            raise ValueError('未知视图：' + view)
        print(json.dumps(result, ensure_ascii=False, default=str))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
