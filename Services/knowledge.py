"""AgentMemory 知识库（V2.9）：记忆治理流程的副产品——只留「知识」部分。

知识 = active 的 `fact`（已验证的知识/结论）与 `practice`（promote apply / distill 落盘的可复用经验，带六要素）。
不含：core 决策、work 交接、episode 笔记、任务台账、错误记忆、注入日志、绑定、日报周报、人格日记、用户档案与偏好候选。
流程：写入/晋升 → 分层与元数据（am_policy/am_meta/am_lifecycle）→ 每日整理或 promote apply 自动重建本目录。
输出：`.\\知识库\\<项目>-知识.md`（+ README.md）+ 向量索引 `知识库\\.index\\kb.db`（BGE，缺失时哈希回退）。
派生文档，可删可重建；不调用外部模型，不编造新事实。
"""
import datetime
import hashlib
import os
import re
import sqlite3
from contextlib import closing

import memory as m

FOLDER = '知识库'
INDEX_REL = '.index/kb.db'
LAYER_LABEL = {'fact': '知识', 'practice': '经验'}

INDEX_SQL = """
CREATE TABLE IF NOT EXISTS kb_docs(id TEXT PRIMARY KEY, file TEXT NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kb_chunks(doc_id TEXT NOT NULL, seq INTEGER NOT NULL, text TEXT NOT NULL, hash TEXT NOT NULL, model TEXT NOT NULL, dim INTEGER NOT NULL, vector BLOB NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(doc_id, seq));
CREATE TABLE IF NOT EXISTS kb_meta(k TEXT PRIMARY KEY, v TEXT);
"""


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def kb_dir():
    return m.root / FOLDER


def index_path():
    p = kb_dir() / INDEX_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _connect_kb():
    c = sqlite3.connect(str(index_path()), timeout=20)
    c.row_factory = sqlite3.Row
    c.executescript(INDEX_SQL)
    return c


def _local_date(iso):
    try:
        dt = datetime.datetime.fromisoformat(str(iso))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone().date().isoformat()
    except Exception:
        return ''


def _safe_name(project, used):
    raw = str(project or '未分项目').strip() or '未分项目'
    name = re.sub(r'[\\/:*?"<>|\s]+', '_', raw).strip('._')[:40] or '未分项目'
    base = name
    n = 2
    while name in used:
        name = '%s_%d' % (base, n)
        n += 1
    used.add(name)
    return name + '-知识.md'


def _entry_lines(r):
    """一条知识记录的 markdown 行。"""
    layer = r.get('layer') or 'fact'
    label = LAYER_LABEL.get(layer, layer)
    created = _local_date(r['created'])
    lines = ['### [%s] %s · %s' % (label, r['id'][:8], created), '']
    lines.append(str(r['body'] or '').strip())
    lines.append('')
    if r.get('conditions'):
        lines.append('- **生效条件**：' + str(r['conditions']).strip())
    if r.get('not_for'):
        lines.append('- **不适用条件**：' + str(r['not_for']).strip())
    if r.get('verify'):
        lines.append('- **验证方式**：' + str(r['verify']).strip())
    meta = []
    if r.get('topic'):
        meta.append('主题：' + str(r['topic']))
    meta.append('层：' + layer)
    w = r.get('importance')
    if w is not None:
        meta.append('重要度：%.2f' % float(w))
    lines.append('- **元数据**：' + ' · '.join(meta))
    lines.append('- **来源**：`%s`' % r['id'])
    lines.append('')
    return lines


def _sources():
    """只取 active 的 fact / practice 记录（知识部分）。"""
    with closing(m.connect()) as c:
        m._ensure_ready(c)
        meta = m.learning.policies(c, '*')
        recs = []
        for r in c.execute('SELECT id,project,agent,kind,body,created FROM records ORDER BY rowid DESC'):
            v = meta.get(r['id'])
            if not v or v.get('status') != 'active':
                continue
            if v.get('layer') in ('fact', 'practice'):
                recs.append(dict(r) | v)
    return recs


def _render_all(recs, stamp):
    """按项目分文件；项目内按主题分节；只含知识条目。返回 {filename: text}。"""
    files = {}
    projects = {}
    for r in recs:
        projects.setdefault(r.get('project') or '未分项目', []).append(r)
    used = set()
    for project in sorted(projects, key=lambda p: (-len(projects[p]), p)):
        items = projects[project]
        name = _safe_name(project, used)
        lines = ['# %s · 知识' % project, '',
                 '> 知识库是记忆治理流程的副产品：只收 active 的 **fact（已验证知识）** 与 **practice（可复用经验）**；',
                 '> 不含日报周报、任务台账、错误记忆、注入日志、绑定、档案与人格成长。',
                 '> 生成 %s；来源记录 ID 保留在行尾；派生文档，可删可重建，不编造新事实。' % stamp, '']
        topics = {}
        for r in items:
            topics.setdefault(r.get('topic') or '未分类', []).append(r)
        for topic in sorted(topics, key=lambda t: (t == '未分类', t)):
            lines += ['## %s' % topic, '']
            for r in topics[topic]:
                lines += _entry_lines(r)
        files[name] = '\n'.join(lines).rstrip() + '\n'
    return files


def _chunks_for(text, title, max_chars=900):
    """按 ## 主题节切块；过长滑动切分；每块带文档标题前缀；只有标题没有正文的节跳过。"""
    out = []
    for sec in re.split(r'(?m)^## ', text):
        sec = sec.strip()
        if not sec or sec.startswith('# '):
            continue
        sec = '## ' + sec
        _head, _, _rest = sec.partition('\n')
        if not _rest.strip():
            continue
        if len(sec) <= max_chars:
            out.append('[%s] %s' % (title, sec))
        else:
            step = max_chars - 120
            for i in range(0, len(sec), step):
                piece = sec[i:i + max_chars]
                if piece.strip():
                    out.append('[%s] %s' % (title, piece))
    return out


def build(force=False):
    """重建知识库 md 与向量索引；内容未变时复用旧向量（force=True 强制重嵌）。"""
    stamp = _now()
    recs = _sources()
    files = _render_all(recs, stamp)
    kb = kb_dir()
    kb.mkdir(parents=True, exist_ok=True)
    # 清理旧的知识文件（保留 README.md 与 .index）
    for old in list(kb.glob('*-知识.md')):
        if old.name not in files:
            try:
                old.unlink()
            except OSError:
                pass

    def norm(t):
        return re.sub(r'生成 \d{4}-\d{2}-\d{2}T[0-9:+-]+', '生成 <ts>', t)

    changed = []
    for name, text in files.items():
        p = kb / name
        old = p.read_text('utf8', errors='replace') if p.exists() else ''
        if force or norm(old) != norm(text):
            changed.append(name)
        tmp = p.with_name(p.name + '.tmp')
        tmp.write_text(text, 'utf8', newline='\n')
        os.replace(tmp, p)
    # 向量索引
    model = m._active_model()
    embedder = m._get_bge() if model == m.BGE_MODEL_ID else None
    now = stamp
    total_chunks = 0
    counts = {}
    with closing(_connect_kb()) as kc:
        kc.execute('BEGIN IMMEDIATE')
        existing = {(r['doc_id'], r['seq']): r for r in kc.execute('SELECT doc_id,seq,hash,model,dim,vector FROM kb_chunks')}
        keep_docs = set()
        for name, text in files.items():
            doc_id = name[:-3]
            title = next((l.lstrip('# ').strip() for l in text.splitlines() if l.startswith('# ')), name)
            chunks = _chunks_for(text, title)
            keep_docs.add(doc_id)
            pending = []
            for seq, ctext in enumerate(chunks):
                h = hashlib.sha256(ctext.encode('utf8')).hexdigest()
                old = existing.get((doc_id, seq))
                if force or not old or old['hash'] != h or old['model'] != model:
                    pending.append((seq, ctext, h))
            if embedder is not None and pending:
                vecs = embedder.embed_documents([x[1] for x in pending])
                for (seq, ctext, h), vec in zip(pending, vecs):
                    kc.execute('INSERT OR REPLACE INTO kb_chunks(doc_id,seq,text,hash,model,dim,vector,updated) VALUES(?,?,?,?,?,?,?,?)',
                               (doc_id, seq, ctext, h, model, embedder.dim, vec.astype('<f4').tobytes(), now))
            elif pending:
                for seq, ctext, h in pending:
                    kc.execute('INSERT OR REPLACE INTO kb_chunks(doc_id,seq,text,hash,model,dim,vector,updated) VALUES(?,?,?,?,?,?,?,?)',
                               (doc_id, seq, ctext, h, model, m.INDEX_DIM, m._hash_embed_text(ctext), now))
            kc.execute('DELETE FROM kb_chunks WHERE doc_id=? AND seq>=?', (doc_id, len(chunks)))
            kc.execute('INSERT OR REPLACE INTO kb_docs(id,file,title,category,updated) VALUES(?,?,?,?,?)',
                       (doc_id, name, title, '知识', now))
            counts[doc_id] = len(chunks)
            total_chunks += len(chunks)
        for row in list(kc.execute('SELECT id FROM kb_docs')):
            if row['id'] not in keep_docs:
                kc.execute('DELETE FROM kb_chunks WHERE doc_id=?', (row['id'],))
                kc.execute('DELETE FROM kb_docs WHERE id=?', (row['id'],))
        kc.execute("INSERT OR REPLACE INTO kb_meta VALUES('model',?)", (model,))
        kc.execute("INSERT OR REPLACE INTO kb_meta VALUES('built',?)", (now,))
        kc.execute("INSERT OR REPLACE INTO kb_meta VALUES('chunks',?)", (str(total_chunks),))
        kc.commit()
    # README
    readme = ['# AgentMemory 知识库', '',
              '> 记忆治理流程的副产品：只留知识部分（active 的 fact 已验证知识 + practice 可复用经验）；不含日报周报、任务、错误、注入、绑定、档案与人格成长。',
              '> 向量索引：`.index/kb.db`（模型 %s）；生成 %s；派生文档，可删可重建。' % (model, stamp), '',
              '| 文件 | 块数 |', '|---|---:|']
    for n, t in files.items():
        readme.append('| [%s](%s) | %d |' % (n, n, counts.get(n[:-3], 0)))
    if not files:
        readme += ['', '（暂无知识条目：等待 fact / practice 落盘后自动重建）']
    readme += ['', '重建：`jingye_memory event=knowledge data={op:"build",force:true}`；检索：`event=knowledge data={op:"search",query:"…"}`。', '']
    (kb / 'README.md').write_text('\n'.join(readme), 'utf8', newline='\n')
    return {'dir': str(kb), 'built': now, 'model': model, 'chunks': total_chunks,
            'changed': changed, 'knowledge_records': len(recs),
            'files': [{'name': n, 'title': n[:-3], 'chunks': counts.get(n[:-3], 0)} for n in files]}


def status():
    kb = kb_dir()
    built, model = '', ''
    docs = []
    counts = {}
    if index_path().exists():
        try:
            with closing(_connect_kb()) as kc:
                meta = {r['k']: r['v'] for r in kc.execute('SELECT k,v FROM kb_meta')}
                built, model = meta.get('built', ''), meta.get('model', '')
                counts = {r['doc_id']: r['c'] for r in kc.execute('SELECT doc_id,count(*) c FROM kb_chunks GROUP BY doc_id')}
                for r in kc.execute('SELECT * FROM kb_docs ORDER BY id'):
                    d = dict(r); d['chunks'] = counts.get(d['id'], 0); docs.append(d)
        except sqlite3.Error:
            pass
    files = []
    for d in docs:
        p = kb / d['file']
        if p.exists():
            files.append({'name': d['file'], 'title': d['title'], 'size': p.stat().st_size, 'chunks': d['chunks']})
    return {'dir': str(kb), 'built': built, 'model': model, 'chunks': sum(f['chunks'] for f in files),
            'files': files, 'ready': bool(files) and bool(built)}


def search(query, limit=8):
    """在知识库 md 的向量索引里检索，返回最相近的块（带文件与分数）。"""
    query = str(query or '').strip()
    if not query:
        raise ValueError('knowledge search 需要 query')
    limit = max(1, min(int(limit), 20))
    if not index_path().exists() or not status()['ready']:
        build()
    model = m._active_model()
    with closing(_connect_kb()) as kc:
        rows = list(kc.execute("SELECT c.doc_id,c.seq,c.text,c.model,c.dim,c.vector,d.file,d.title FROM kb_chunks c JOIN kb_docs d ON d.id=c.doc_id WHERE c.model=?", (model,)))
    if not rows:
        return []
    if model == m.BGE_MODEL_ID:
        b = m._get_bge()
        try:
            qv = b.embed_query(query)
            scored = [(float(b.np.dot(qv, b.np.frombuffer(r['vector'], dtype='<f4'))), r) for r in rows]
        except Exception:
            scored = []
    else:
        qv = m._unpack(m._hash_embed_text(query))
        scored = [(m._dot(qv, m._unpack(r['vector'], r['dim']) or ()), r) for r in rows]
    scored.sort(key=lambda x: -x[0])
    out = []
    for score, r in scored[:limit]:
        out.append({'file': r['file'], 'title': r['title'], 'doc_id': r['doc_id'], 'seq': r['seq'],
                    'score': round(float(score), 4), 'text': r['text'][:600]})
    return out

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
