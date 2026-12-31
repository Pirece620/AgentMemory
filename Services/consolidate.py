"""AgentMemory 长期记忆整理层。

每天 18:00 生成日报并刷新项目档案；每周日生成周复盘、沉淀经验。
只读取 AgentMemory 自己的 records / activity 数据，不读外部知识库。
不删除原始记忆；派生摘要写入 memory_digests / memory_projects / memory_lessons。
"""
import argparse
import datetime
import json
import os
import re
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import memory

ROOT = memory.root
OPT = ROOT / 'Optional'
DAILY_DIR = OPT / '每日整理'
WEEKLY_DIR = OPT / '每周复盘'
PROFILE_FILE = OPT / '用户档案.md'
PROJECTS_FILE = OPT / '项目档案.md'


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _today():
    return datetime.datetime.now().astimezone().date().isoformat()


def _local_date(iso):
    try:
        dt = datetime.datetime.fromisoformat(str(iso))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone().date().isoformat()
    except Exception:
        return ''


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(text, 'utf8', newline='\n')
    os.replace(tmp, path)


def _ensure_tables(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS memory_digests(kind TEXT NOT NULL, period TEXT NOT NULL, project TEXT NOT NULL,
            summary TEXT NOT NULL, source_ids TEXT NOT NULL DEFAULT '[]', created TEXT NOT NULL, updated TEXT NOT NULL,
            PRIMARY KEY(kind, period, project));
        CREATE TABLE IF NOT EXISTS memory_profile(key TEXT PRIMARY KEY, value TEXT NOT NULL,
            evidence TEXT NOT NULL DEFAULT '[]', updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS memory_projects(project TEXT PRIMARY KEY, summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active', details TEXT NOT NULL DEFAULT '', last_activity TEXT,
            record_count INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS memory_lessons(id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL,
            lesson TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '[]', period TEXT NOT NULL DEFAULT '',
            created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS memory_runs(kind TEXT NOT NULL, period TEXT NOT NULL, status TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '', started TEXT NOT NULL, finished TEXT NOT NULL,
            PRIMARY KEY(kind, period));
    """)


def _active_rows(c):
    return list(c.execute(
        "SELECT r.* FROM records r LEFT JOIN records b ON b.previous=r.id "
        "WHERE r.id NOT IN (SELECT id FROM am_stale) AND b.id IS NULL AND r.kind!='retracted' ORDER BY r.created DESC, r.rowid DESC"))


def _title(r):
    try:
        return memory._card_title(r['body'])
    except Exception:
        return str(r['body'] or '').splitlines()[0][:64]


def _snippet(r, size=120):
    try:
        return memory._snippet(r['body'], size).replace('\n', ' ')
    except Exception:
        return ' '.join(str(r['body'] or '').split())[:size]


def _digest_line(r, with_date=False):
    date = _local_date(r['created'])
    title = _title(r)
    snip = _snippet(r, 110)
    lead = ('[%s] ' % date) if with_date else ''
    return '%s- %s[%s · %s] %s — %s' % (lead, '', r['agent'], r['kind'], title, snip)


def _dedupe(lines):
    seen, out = set(), []
    for line in lines:
        key = re.sub(r'\s+', ' ', line).strip().casefold()
        if key and key not in seen:
            seen.add(key)
            out.append(line)
    return out


def _refresh_projects(c):
    rows = _active_rows(c)
    groups = {}
    for r in rows:
        groups.setdefault(r['project'] or '未分项目', []).append(r)
    now = _now()
    for pj, arr in groups.items():
        latest = arr[0]
        summary = '%d 条有效记忆；最新：%s' % (len(arr), _title(latest))
        details = '%s · %s · %s；%s' % (latest['agent'], latest['kind'], _local_date(latest['created']), _snippet(latest, 160))
        c.execute('INSERT OR REPLACE INTO memory_projects(project,summary,status,details,last_activity,record_count,updated) '
                  'VALUES(?,?,?,?,?,?,?)', (pj, summary, 'active', details, latest['created'], len(arr), now))
    _write(PROJECTS_FILE, _projects_markdown(c))
    return len(groups)


def _projects_markdown(c):
    rows = list(c.execute('SELECT * FROM memory_projects ORDER BY last_activity DESC, project'))
    lines = ['# AgentMemory 项目档案', '', '> 自动生成；来源 `Shared/memory.db`。更新：' + _now()[:19].replace('T', ' '), '',
             '| 项目 | 有效记忆 | 最近活动 | 最新摘要 |', '|---|---:|---|---|']
    for r in rows:
        lines.append('| %s | %d | %s | %s |' % (r['project'], r['record_count'], (r['last_activity'] or '')[:10], (r['summary'] or '').replace('|', '/')))
    lines += ['', '项目细节：']
    for r in rows:
        lines += ['- **%s**：%s' % (r['project'], r['details'] or '')]
    return '\n'.join(lines).rstrip() + '\n'


def consolidate_daily(day=None):
    day = day or _today()
    with closing(memory.connect()) as c:
        memory._ensure_ready(c)
        _ensure_tables(c)
        rows = [r for r in _active_rows(c) if _local_date(r['created']) == day]
        groups = {}
        for r in rows:
            groups.setdefault(r['project'] or '未分项目', []).append(r)
        now = _now()
        with c:
            c.execute("DELETE FROM memory_digests WHERE kind='daily' AND period=?", (day,))
            for pj, arr in groups.items():
                lines = _dedupe([_digest_line(r) for r in arr])
                summary = '\n'.join(lines)
                c.execute('INSERT INTO memory_digests(kind,period,project,summary,source_ids,created,updated) VALUES(?,?,?,?,?,?,?)',
                          ('daily', day, pj, summary, json.dumps([r['id'] for r in arr]), now, now))
            c.execute('INSERT OR REPLACE INTO memory_runs(kind,period,status,details,started,finished) VALUES(?,?,?,?,?,?)',
                      ('daily', day, 'ok', '%d 条记录 / %d 个项目' % (len(rows), len(groups)), now, now))
        _refresh_projects(c)
        _write_daily_markdown(c, day)
        try:
            _write(OPT / '热层.md', memory.governance.hot_tier_text())
        except Exception:
            pass
    growth_result = {}
    try:
        import growth
        growth_result['diary'] = growth.generate_diary(day)
        growth_result['preferences_added'] = growth.extract_preferences(day)
        growth_result['traits'] = growth.sweep()
    except Exception as exc:
        growth_result['error'] = str(exc)
    knowledge_result = {}
    try:
        import knowledge
        knowledge_result = knowledge.build()
    except Exception as exc:
        knowledge_result = {'error': str(exc)}
    return {'kind': 'daily', 'period': day, 'records': len(rows), 'projects': list(groups), 'growth': growth_result, 'knowledge': knowledge_result}


def _write_daily_markdown(c, day):
    rows = list(c.execute("SELECT project,summary FROM memory_digests WHERE kind='daily' AND period=? ORDER BY project", (day,)))
    lines = ['# 每日记忆整理 · %s' % day, '', '> 自动生成；只包含当天新增的有效记忆。', '']
    if not rows:
        lines.append('（当天没有新增的有效记忆）')
    for r in rows:
        lines += ['## %s' % r['project'], '', r['summary'], '']
    _write(DAILY_DIR / (day + '.md'), '\n'.join(lines).rstrip() + '\n')


def _week_bounds(day):
    d = datetime.date.fromisoformat(day)
    monday = d - datetime.timedelta(days=d.weekday())
    return monday.isoformat(), (monday + datetime.timedelta(days=6)).isoformat(), '%d-W%02d' % d.isocalendar()[:2]


def _lesson_lines(body):
    out = []
    for part in re.split(r'[。！？!?\n]', str(body or '')):
        s = part.strip(' -—:：;；')
        if 8 <= len(s) <= 160 and re.search(r'教训|经验|注意|以后|避免|必须|不要|原则|记住|踩坑|坑|风险', s):
            out.append(s)
    return out


def consolidate_weekly(day=None):
    day = day or _today()
    monday, sunday, period = _week_bounds(day)
    with closing(memory.connect()) as c:
        memory._ensure_ready(c)
        _ensure_tables(c)
        rows = [r for r in _active_rows(c) if monday <= _local_date(r['created']) <= sunday]
        groups = {}
        for r in rows:
            groups.setdefault(r['project'] or '未分项目', []).append(r)
        now = _now()
        with c:
            c.execute("DELETE FROM memory_digests WHERE kind='weekly' AND period=?", (period,))
            c.execute('DELETE FROM memory_lessons WHERE period=?', (period,))
            for pj, arr in groups.items():
                lines = _dedupe([_digest_line(r, True) for r in arr])
                summary = '\n'.join(lines)
                c.execute('INSERT INTO memory_digests(kind,period,project,summary,source_ids,created,updated) VALUES(?,?,?,?,?,?,?)',
                          ('weekly', period, pj, summary, json.dumps([r['id'] for r in arr]), now, now))
                lessons = {}
                for r in arr:
                    for lesson in _lesson_lines(r['body']):
                        lessons.setdefault(lesson,[]).append(r['id'])
                for lesson in list(lessons)[:20]:
                    c.execute('INSERT INTO memory_lessons(project,lesson,evidence,period,created) VALUES(?,?,?,?,?)',
                              (pj, lesson, json.dumps(lessons[lesson]), period, now))
            c.execute('INSERT OR REPLACE INTO memory_runs(kind,period,status,details,started,finished) VALUES(?,?,?,?,?,?)',
                      ('weekly', period, 'ok', '%d 条记录 / %d 个项目' % (len(rows), len(groups)), now, now))
        _refresh_projects(c)
        _write_weekly_markdown(c, period)
    return {'kind': 'weekly', 'period': period, 'monday': monday, 'sunday': sunday, 'records': len(rows), 'projects': list(groups)}


def _write_weekly_markdown(c, period):
    rows = list(c.execute("SELECT project,summary FROM memory_digests WHERE kind='weekly' AND period=? ORDER BY project", (period,)))
    lines = ['# 每周记忆复盘 · %s' % period, '', '> 自动生成；按项目汇总本周有效记忆，并沉淀可复用经验。', '']
    for r in rows:
        lines += ['## %s' % r['project'], '', r['summary'], '']
    lessons = list(c.execute('SELECT project,lesson FROM memory_lessons WHERE period=? ORDER BY project,id', (period,)))
    if lessons:
        lines += ['## 项目经验（候选）', '']
        for r in lessons:
            lines.append('- [%s] %s' % (r['project'], r['lesson']))
    try:
        import governance
        cands = []
        for pj in sorted({r['project'] for r in rows}):
            for cand in governance.promote_preview(pj)['candidates']:
                cands.append((pj, cand))
        if cands:
            lines += ['', '## 待晋升候选（只预览，不落盘）', '']
            for pj, cand in cands[:20]:
                state = '可 apply' if cand['eligible'] else ('；'.join(cand['missing'][:-1]) or '未达门槛')
                lines.append('- [%s] %s（%d 条，最高重要度 %.2f，%s）' % (pj, cand['topic'], cand['count'], cand['max_importance'], state))
    except Exception:
        pass
    _write(WEEKLY_DIR / (period + '.md'), '\n'.join(lines).rstrip() + '\n')


def get_profile():
    with closing(memory.connect()) as c:
        _ensure_tables(c)
        return [dict(r) for r in c.execute('SELECT key,value,evidence,updated FROM memory_profile ORDER BY key')]


def set_profile(key, value, evidence=''):
    with closing(memory.connect()) as c:
        _ensure_tables(c)
        with c:
            c.execute('INSERT OR REPLACE INTO memory_profile(key,value,evidence,updated) VALUES(?,?,?,?)',
                      (key, value, evidence, _now()))
        _write_profile_markdown(c)
    return {'key': key, 'value': value}


def _profile_markdown(c):
    rows = list(c.execute('SELECT key,value,evidence,updated FROM memory_profile ORDER BY key'))
    lines = ['# 用户档案', '', '> 自动生成；记录用户的偏好、决策习惯与协作规则。可在面板/CLI 中更新。', '']
    if not rows:
        lines.append('（暂无）')
    for r in rows:
        lines.append('- **%s**：%s' % (r['key'], r['value']))
    # 从记忆里提取的用户要求（候选，不覆盖人工档案）
    cands = []
    for r in _active_rows(c):
        for part in re.split(r'[。！？!?\n]', str(r['body'] or '')):
            s = part.strip(' -—:：;；')
            if 6 <= len(s) <= 200 and re.search(r'用户(明确)?(要求|说|希望|偏好|不要|喜欢|优先|习惯)|偏好|决策习惯', s):
                if s not in cands:
                    cands.append(s)
    if cands:
        lines += ['', '## 从记忆中提取的候选', '']
        for s in cands[:30]:
            lines.append('- ' + s)
    return '\n'.join(lines).rstrip() + '\n'


def _write_profile_markdown(c):
    _write(PROFILE_FILE, _profile_markdown(c))


def seed_profile():
    rows = get_profile()
    if rows:
        return rows
    return get_profile()


def run(kind='run', period=''):
    if kind == 'run':
        daily = consolidate_daily(period or None)
        weekly = None
        if datetime.date.fromisoformat(period or _today()).weekday() == 6:
            weekly = consolidate_weekly(period or None)
        with closing(memory.connect()) as c:
            _ensure_tables(c)
            _write_profile_markdown(c)
        return {'daily': daily, 'weekly': weekly}
    if kind == 'daily':
        return consolidate_daily(period or None)
    if kind == 'weekly':
        return consolidate_weekly(period or None)
    if kind == 'profile':
        return seed_profile()
    if kind == 'projects':
        with closing(memory.connect()) as c:
            _ensure_tables(c)
            _refresh_projects(c)
        return list_projects()
    raise ValueError('unknown kind: ' + kind)


def list_projects():
    with closing(memory.connect()) as c:
        _ensure_tables(c)
        _refresh_projects(c)
        rows = [dict(r) for r in c.execute('SELECT * FROM memory_projects ORDER BY last_activity DESC, project')]
    return {'projects': rows, 'file': str(PROJECTS_FILE)}


def main():
    ap = argparse.ArgumentParser(description='AgentMemory long-term memory consolidation')
    ap.add_argument('kind', nargs='?', default='run', choices=['run', 'daily', 'weekly', 'profile', 'projects'])
    ap.add_argument('period', nargs='?', default='')
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf8')
    try:
        print(json.dumps(run(a.kind, a.period), ensure_ascii=False, indent=2))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
