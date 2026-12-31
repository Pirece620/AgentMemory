"""AgentMemory 人格日记、自动沉淀与人格成长（V2.7）。

参考：
- dsh-identity/lib/diary.js、reflection.js、traits.js：0 token 本地生成、同日幂等、只引用真实入库记录；
  证据制 traits（tentative → durable，需证据 + 用户确认），可退休。
- dsh-feed-the-seek/src/persona/synthesis.ts：观察按“场合/天”计门槛，不轻信单次自我描述。
- 灵枢 dsh-memory 的 days/self_view/experience/preference：偏好可修正、候选需确认。

全部增量表，不改旧表；知识库汇总由 knowledge.py 负责（知识库中的 .md 文件 + 向量索引）。
"""
import datetime
import json
import os
import re
import time
from contextlib import closing

SQL = """
CREATE TABLE IF NOT EXISTS am_diaries(
 day TEXT NOT NULL, persona TEXT NOT NULL DEFAULT '小七', kind TEXT NOT NULL DEFAULT 'local',
 lines TEXT NOT NULL, source_ids TEXT NOT NULL DEFAULT '[]', created TEXT NOT NULL, updated TEXT NOT NULL,
 PRIMARY KEY(day, persona));
CREATE TABLE IF NOT EXISTS am_traits(
 id TEXT PRIMARY KEY, persona TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'tentative',
 evidence TEXT NOT NULL DEFAULT '[]', scenes TEXT NOT NULL DEFAULT '[]', hits INTEGER NOT NULL DEFAULT 0,
 created TEXT NOT NULL, updated TEXT NOT NULL, confirmed_by TEXT NOT NULL DEFAULT '', retired_reason TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS am_traits_persona ON am_traits(persona, status);
CREATE TABLE IF NOT EXISTS am_preferences(
 id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL UNIQUE, evidence TEXT NOT NULL DEFAULT '[]',
 status TEXT NOT NULL DEFAULT 'candidate', key TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, decided TEXT NOT NULL DEFAULT '');
"""

DIARY_DIR = '人格日记'
STAGING_DIR = '待同步知识库'

import memory as m  # noqa: E402  (memory.connect() 会执行本模块的 SQL)

# 自动沉淀：从记录里找“用户偏好/要求/习惯”的句子（保守匹配，只做候选，不直接写入档案）
_PREF = re.compile(r'^(用户|你|以后|今后|记住|偏好|习惯)|用户(明确)?(要求|希望|偏好|喜欢|不要|不喜欢|习惯|指定|确认)|偏好[:：]|说话直接|先给结论')
_ACTION = re.compile(r'不要|别(?!人|处)|禁止|取消|不再|不能|不可以|不自动|不写|只写|只读|优先|每次|先给|只记|记得|默认')
_META = re.compile(r'【|画布|节点|卡片|候选|未补|确实未|提取|自测|测试|链路|接口|函数|脚本|文件|迁移|更新日志')


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def _local_date(iso):
    try:
        dt = datetime.datetime.fromisoformat(str(iso))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone().date().isoformat()
    except Exception:
        return ''


def _opt_dir():
    return m.root / 'Optional'


def _active_rows(c, day=None):
    rows = list(c.execute(
        "SELECT r.id,r.project,r.agent,r.kind,r.body,r.created FROM records r "
        "LEFT JOIN am_lifecycle l ON l.rid=r.id "
        "WHERE r.id NOT IN (SELECT id FROM am_stale) AND r.kind!='retracted' "
        "AND NOT EXISTS (SELECT 1 FROM records b WHERE b.previous=r.id) "
        "AND COALESCE(l.status,'active')='active' ORDER BY r.rowid"))
    if day:
        rows = [r for r in rows if _local_date(r['created']) == day]
    return rows


def _scene_of(c, rid):
    r = c.execute("SELECT project FROM records WHERE id=?", (rid,)).fetchone()
    return (r['project'] if r else '') or ''


def _trait_row(c, tid):
    return c.execute('SELECT * FROM am_traits WHERE id=?', (tid,)).fetchone()


def _evidence_info(c, ids):
    """返回 (有效证据ID列表, 场合集合, 本地日期集合)。证据须为 active 记录。"""
    meta = m.learning.policies(c, '*')
    ok, scenes, days = [], set(), set()
    for rid in ids:
        v = meta.get(rid)
        if not v or v.get('status') != 'active':
            continue
        r = c.execute('SELECT project,created FROM records WHERE id=?', (rid,)).fetchone()
        if not r:
            continue
        ok.append(rid)
        scenes.add(r['project'] or '未分项目')
        days.add(_local_date(r['created']))
    return sorted(set(ok)), scenes, {d for d in days if d}


def _assess(c, tid):
    """按证据门槛重算 tentative/ready：3 条独立证据 +（跨 2 个场合 或 跨 3 天）；durable/retired 不动。"""
    t = _trait_row(c, tid)
    if not t or t['status'] in ('durable', 'retired'):
        return t
    ids, scenes, days = _evidence_info(c, json.loads(t['evidence'] or '[]'))
    hits = len(ids)
    ready = hits >= 3 and (len(scenes) >= 2 or len(days) >= 3)
    status = 'ready' if ready else 'tentative'
    now = _now()
    c.execute('UPDATE am_traits SET status=?, evidence=?, scenes=?, hits=?, updated=? WHERE id=?',
              (status, json.dumps(ids), json.dumps(sorted(scenes), ensure_ascii=False), hits, now, tid))
    return _trait_row(c, tid)


def _trait_dict(r):
    d = dict(r)
    for k in ('evidence', 'scenes'):
        try:
            d[k] = json.loads(d.get(k) or '[]')
        except Exception:
            d[k] = []
    return d


def _similar(a, b):
    na = re.sub(r'[\s，。！？、,.!?；;：:]+', '', str(a or '')).casefold()
    nb = re.sub(r'[\s，。！？、,.!?；;：:]+', '', str(b or '')).casefold()
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    ta = {t for t in m._tokens(na) if len(t) >= 2}
    tb = {t for t in m._tokens(nb) if len(t) >= 2}
    if not ta or not tb:
        return False
    return len(ta & tb) / max(1, min(len(ta), len(tb))) >= 0.75


def observe(persona, text, evidence, project=''):
    """记一条人格观察（tentative）：只接受 active 证据；相似观察合并证据与次数。"""
    persona = str(persona or '').strip()
    text = str(text or '').strip()
    if not persona or not 2 <= len(text) <= 200:
        raise ValueError('人格观察需要 persona 与 2–200 字的 text')
    ev = [str(x).strip() for x in (evidence or []) if str(x).strip()]
    ev = list(dict.fromkeys(ev))[:12]
    if not ev:
        raise ValueError('人格观察至少需要 1 条有效证据 ID（data.evidence）')
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        ids, scenes, days = _evidence_info(c, ev)
        if not ids:
            c.rollback(); raise ValueError('证据无效或已过期')
        now = _now()
        rows = [_trait_row(c, r['id']) for r in c.execute("SELECT id FROM am_traits WHERE persona=? AND status!='retired'", (persona,))]
        hit = next((r for r in rows if r and _similar(r['text'], text)), None)
        if hit:
            merged = sorted(set(json.loads(hit['evidence'] or '[]')) | set(ids))
            c.execute('UPDATE am_traits SET evidence=?, hits=?, updated=? WHERE id=?',
                      (json.dumps(merged), len(merged), now, hit['id']))
            tid = hit['id']
            created = False
        else:
            tid = 'tr_' + m.uuid.uuid4().hex[:12]
            c.execute('INSERT INTO am_traits(id,persona,text,status,evidence,scenes,hits,created,updated,confirmed_by,retired_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (tid, persona, text, 'tentative', json.dumps(ids), '[]', len(ids), now, now, '', ''))
            created = True
        t = _assess(c, tid)
        c.commit()
        return _trait_dict(t) | {'created': created}


def sweep():
    """重算所有非 durable/retired 观察的状态（证据失效会退回 tentative）。"""
    out = {'tentative': 0, 'ready': 0, 'durable': 0}
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        for r in list(c.execute("SELECT id FROM am_traits WHERE status IN ('tentative','ready')")):
            t = _assess(c, r['id'])
            out[t['status']] = out.get(t['status'], 0) + 1
        out['durable'] = c.execute("SELECT count(*) FROM am_traits WHERE status='durable'").fetchone()[0]
        c.commit()
    return out


def confirm_trait(tid, by='用户'):
    """用户确认后转 durable（核心设定/长期人格只走这一步）。"""
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        t = _assess(c, tid)
        if not t:
            c.rollback(); raise ValueError('没有这条人格观察')
        if t['status'] == 'retired':
            c.rollback(); raise ValueError('这条观察已退休')
        if t['status'] != 'ready':
            c.rollback()
            raise ValueError('证据不足，尚不能定为稳定人格（需至少 3 条独立有效证据，且跨 2 个场合或跨 3 天）')
        c.execute("UPDATE am_traits SET status='durable', confirmed_by=?, updated=? WHERE id=?", (str(by or '用户')[:40], _now(), tid))
        c.commit()
        return _trait_dict(_trait_row(c, tid))


def retire_trait(tid, reason=''):
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        t = _trait_row(c, tid)
        if not t:
            c.rollback(); raise ValueError('没有这条人格观察')
        c.execute("UPDATE am_traits SET status='retired', retired_reason=?, updated=? WHERE id=?", (str(reason or '')[:200], _now(), tid))
        c.commit()
        return _trait_dict(_trait_row(c, tid))


def list_traits(persona='', status='', limit=100):
    limit = max(1, min(int(limit), 300))
    sql = 'SELECT * FROM am_traits WHERE 1=1'
    args = []
    if persona:
        sql += ' AND persona=?'; args.append(persona)
    if status:
        sql += ' AND status=?'; args.append(status)
    sql += " ORDER BY CASE status WHEN 'durable' THEN 0 WHEN 'ready' THEN 1 WHEN 'tentative' THEN 2 ELSE 3 END, updated DESC LIMIT ?"
    args.append(limit)
    with closing(m.connect()) as c:
        return [_trait_dict(r) for r in c.execute(sql, args)]


def durable_lines(persona='小七', limit=5, max_chars=240):
    items = list_traits(persona, 'durable', limit)
    out, used = [], 0
    for t in items:
        line = '- ' + t['text']
        if used + len(line) > max_chars:
            break
        out.append(line); used += len(line) + 1
    return out


# ---------------------------------------------------------------------------
# 人格日记：本地确定性生成、同日幂等；agent 写过的版本优先保留
# ---------------------------------------------------------------------------
def _record_title(row):
    try:
        return m._card_title(row['body'])
    except Exception:
        return str(row['body'] or '').splitlines()[0][:60]


def generate_diary(day=None, persona='小七', force=False):
    """本地生成当天人格日记（0 token，只引用当天真实入库记录/任务/错误/观察），写 Optional\\人格日记。"""
    day = day or datetime.datetime.now().astimezone().date().isoformat()
    persona = str(persona or '小七').strip()
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        old = c.execute('SELECT * FROM am_diaries WHERE day=? AND persona=?', (day, persona)).fetchone()
        if old and old['kind'] == 'agent' and not force:
            c.rollback()
            return {'day': day, 'persona': persona, 'kind': 'agent', 'skipped': True, 'lines': old['lines'], 'path': str(_opt_dir() / DIARY_DIR / (day + '.md'))}
        rows = _active_rows(c, day)
        projects = {}
        kinds = {}
        for r in rows:
            projects[r['project']] = projects.get(r['project'], 0) + 1
            kinds[r['kind']] = kinds.get(r['kind'], 0) + 1
        lines = []
        if not rows:
            lines = ['今天没有新的记忆入库，安安静静的。', '没发生什么要记下的事，倒也不坏。']
        else:
            proj_txt = '、'.join('%s %d 条' % (k, v) for k, v in sorted(projects.items(), key=lambda kv: -kv[1])[:4])
            lines.append('今天记下了 %d 条新记忆，涉及 %d 个项目（%s）。' % (len(rows), len(projects), proj_txt))
            for r in rows[:4]:
                lines.append('还有一件：%s' % _record_title(r).strip()[:60])
            done = c.execute("SELECT count(*) FROM am_tasks WHERE status='done' AND substr(updated,1,10)=?", (day,)).fetchone()[0]
            openn = c.execute("SELECT count(*) FROM am_tasks WHERE status IN ('open','active','blocked')").fetchone()[0]
            if done or openn:
                lines.append('任务台账：今天完成 %d 项，手上还有 %d 项没结。' % (done, openn))
            errs = c.execute("SELECT count(*) FROM am_errors WHERE substr(created,1,10)=?", (day,)).fetchone()[0]
            if errs:
                lines.append('今天记下了 %d 条踩坑和修法，下回别再摔同一个地方。' % errs)
        ready = [t for t in list_traits(persona, 'ready', 10)]
        if ready:
            lines.append('有 %d 条人格观察攒够证据了，等确认：%s。' % (len(ready), '；'.join(t['text'][:30] for t in ready[:2])))
        lines.append('这些只是今天入库的摘要，不是全部经历。')
        lines = lines[:7]
        now = _now()
        text = '\n'.join(lines)
        c.execute('INSERT OR REPLACE INTO am_diaries(day,persona,kind,lines,source_ids,created,updated) VALUES(?,?,?,?,?,COALESCE((SELECT created FROM am_diaries WHERE day=? AND persona=?),?),?)',
                  (day, persona, 'local', text, json.dumps([r['id'] for r in rows]), day, persona, now, now))
        c.commit()
        path = _opt_dir() / DIARY_DIR / (day + '.md')
        path.parent.mkdir(parents=True, exist_ok=True)
        md = ['# 人格日记 · %s（%s）' % (day, persona), '', '> 本地确定性生成（0 token）；只引用当天真实入库的记忆/任务/错误/观察，不是逐字对话，也不是全部经历。', '']
        md += ['- ' + x for x in lines]
        if rows:
            md += ['', '## 来源记录', ''] + ['- `%s` [%s] %s' % (r['id'], r['project'], _record_title(r)) for r in rows[:20]]
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text('\n'.join(md).rstrip() + '\n', 'utf8', newline='\n')
        os.replace(tmp, path)
        return {'day': day, 'persona': persona, 'kind': 'local', 'skipped': False, 'lines': text, 'path': str(path), 'sources': len(rows)}


def set_diary(day, text, persona='小七', source='agent', conn=None):
    """接收 Agent 写的人格日记（report_done / diary 事件）；覆盖同日本地版本。conn 传入时复用调用方事务。"""
    day = str(day or '').strip()
    persona = str(persona or '小七').strip()
    text = str(text or '').strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day or '') or not text:
        raise ValueError('日记需要日期 YYYY-MM-DD 和正文')
    if len(text) > 4000:
        raise ValueError('日记过长')
    now = _now()
    def _write(c):
        c.execute('INSERT OR REPLACE INTO am_diaries(day,persona,kind,lines,source_ids,created,updated) VALUES(?,?,?,?,?,COALESCE((SELECT created FROM am_diaries WHERE day=? AND persona=?),?),?)',
                  (day, persona, 'agent', text, '[]', day, persona, now, now))
    if conn is not None:
        _write(conn)
    else:
        with closing(m.connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            _write(c)
            c.commit()
    path = _opt_dir() / DIARY_DIR / (day + '.md')
    path.parent.mkdir(parents=True, exist_ok=True)
    md = ['# 人格日记 · %s（%s）' % (day, persona), '', '> 由 Agent 依据当天入库材料写成（report_done 回执）；只作个人记录，不编造未发生的事。', '']
    md += ['- ' + x.strip() for x in text.splitlines() if x.strip()]
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text('\n'.join(md).rstrip() + '\n', 'utf8', newline='\n')
    os.replace(tmp, path)
    return {'day': day, 'persona': persona, 'kind': 'agent', 'path': str(path), 'lines': text}


def list_diaries(persona='', limit=14):
    limit = max(1, min(int(limit), 60))
    sql = 'SELECT * FROM am_diaries WHERE 1=1'
    args = []
    if persona:
        sql += ' AND persona=?'; args.append(persona)
    sql += ' ORDER BY day DESC LIMIT ?'
    args.append(limit)
    with closing(m.connect()) as c:
        out = []
        for r in c.execute(sql, args):
            d = dict(r)
            try:
                d['source_ids'] = json.loads(d.get('source_ids') or '[]')
            except Exception:
                d['source_ids'] = []
            out.append(d)
        return out


def latest_diary_hint(persona='小七'):
    items = list_diaries(persona, 1)
    if not items:
        return ''
    first = (items[0]['lines'] or '').splitlines()[0][:80]
    return '我自己的日记（%s 那天第一句，只当背景）：%s' % (items[0]['day'], first)


# ---------------------------------------------------------------------------
# 自动沉淀：偏好候选
# ---------------------------------------------------------------------------
def extract_preferences(day=None, limit=10):
    """从当天（或最近 7 天）记录里提取偏好/要求候选，只进 am_preferences，等用户确认。"""
    added = []
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        if day:
            rows = _active_rows(c, day)
        else:
            rows = _active_rows(c)[-80:]
        existing = {r['value'] for r in c.execute('SELECT value FROM memory_profile')} if c.execute("SELECT 1 FROM sqlite_master WHERE name='memory_profile'").fetchone() else set()
        seen = {r['text'] for r in c.execute('SELECT text FROM am_preferences')}
        now = _now()
        for r in rows:
            for part in re.split(r'[。！？!?\n]', str(r['body'] or '')):
                s = part.strip(' -—:：;；*#`')
                if not (8 <= len(s) <= 140) or _META.search(s) or not _PREF.search(s[:40]) or not _ACTION.search(s):
                    continue
                if s in seen or any(s in v or v in s for v in existing):
                    continue
                # 归并同类候选：相似文本不重复入库
                if any(_similar(s, x) for x in seen):
                    continue
                c.execute('INSERT OR IGNORE INTO am_preferences(text,evidence,status,key,created,decided) VALUES(?,?,?,?,?,?)',
                          (s, json.dumps([r['id']]), 'candidate', '', now, ''))
                seen.add(s); added.append(s)
                if len(added) >= limit:
                    break
            if len(added) >= limit:
                break
        c.commit()
    return added


def list_preferences(status='', limit=50):
    limit = max(1, min(int(limit), 200))
    sql = 'SELECT * FROM am_preferences'
    args = []
    if status:
        sql += ' WHERE status=?'; args.append(status)
    sql += ' ORDER BY CASE status WHEN \'candidate\' THEN 0 ELSE 1 END, id DESC LIMIT ?'
    args.append(limit)
    with closing(m.connect()) as c:
        out = []
        for r in c.execute(sql, args):
            d = dict(r)
            try:
                d['evidence'] = json.loads(d.get('evidence') or '[]')
            except Exception:
                d['evidence'] = []
            out.append(d)
        return out


def confirm_preference(pid, key=''):
    """用户确认候选偏好 → 写入用户档案（memory_profile + 用户档案.md）。"""
    with closing(m.connect()) as c:
        p = c.execute('SELECT * FROM am_preferences WHERE id=?', (pid,)).fetchone()
    if not p:
        raise ValueError('没有这条偏好候选')
    if p['status'] == 'confirmed':
        return {'id': pid, 'status': 'confirmed', 'duplicate': True, 'key': p['key']}
    key = str(key or '').strip()[:40] or ('偏好·' + re.sub(r'[^\w\u4e00-\u9fff]', '', p['text'])[:8])
    ev = json.loads(p['evidence'] or '[]')
    m.memory_profile('set', key, p['text'], '偏好候选 #%d；来源 %s' % (pid, ','.join(ev[:5])))
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE am_preferences SET status='confirmed', key=?, decided=? WHERE id=?", (key, _now(), pid))
        c.commit()
    return {'id': pid, 'status': 'confirmed', 'key': key, 'text': p['text']}


def reject_preference(pid, reason=''):
    with closing(m.connect()) as c:
        c.execute('BEGIN IMMEDIATE')
        p = c.execute('SELECT * FROM am_preferences WHERE id=?', (pid,)).fetchone()
        if not p:
            c.rollback(); raise ValueError('没有这条偏好候选')
        c.execute("UPDATE am_preferences SET status='rejected', decided=? WHERE id=?", (_now()[:19] + (' ' + str(reason)[:80] if reason else ''), pid))
        c.commit()
    return {'id': pid, 'status': 'rejected'}


def context(persona='小七'):
    """给 recall/start 注入用：durable 特质 + 上一条日记提示。"""
    return {'durable': durable_lines(persona), 'diary_hint': latest_diary_hint(persona),
            'ready': [{'id': t['id'], 'text': t['text'], 'hits': t['hits']} for t in list_traits(persona, 'ready', 5)]}

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
