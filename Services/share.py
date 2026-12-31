"""AgentMemory 分享与迁移（V2.10，2026-12-31）。

用户定的简单规则：
- 迁移：整个 `.` 文件夹拷贝走（migrate_copy 可代劳并核对记录数）。
- 分享：AgentMemory 已拆成「功能」和「数据」两部分；分享包只复制功能部分，清空蓝色个人数据
  （记忆库、人格库、向量索引/图谱/档案/日报周报/人格日记/知识库/日志/备份/凭据等），
  并给新用户留一个空库（零记录的 Shared\\memory.db 与空结构 Optional\\activity.db）。
不调用外部模型、不联网。
"""
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import memory as m

ROOT = m.root

# 蓝色个人数据（分享时清空）：相对路径
DATA_PATHS = [
    'Shared/memory.db', 'Shared/memory.db-wal', 'Shared/memory.db-shm', 'Shared/memory.db-journal',
    'Shared/General', 'Shared/Projects', 'Shared/Handoffs', 'Shared/personas',
    'Backups', 'Private', '知识库',
    'Optional/activity.db', 'Optional/sessions.db', 'Optional/running.lock',
    'Optional/__pycache__', 'Services/__pycache__',
    'Optional/每日整理', 'Optional/每周复盘', 'Optional/人格日记', 'Optional/记忆索引',
    'Optional/记忆索引.md', 'Optional/热层.md', 'Optional/用户档案.md', 'Optional/项目档案.md',
    'Optional/记忆图谱.md', 'Optional/记忆图谱.html',
]

IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '*.tmp', '*.lock', '*-wal', '*-shm', '*-journal')


def _size(path):
    p = Path(path)
    if p.is_file():
        return p.stat().st_size
    total = 0
    for dp, dn, fn in os.walk(p):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total


def _func_entries(include_models=True):
    """功能部分的相对路径清单（分享包会复制这些）。"""
    keep = []
    for top in ('Services', 'References'):
        if (ROOT / top).exists():
            keep.append(top + '/')
    if include_models and (ROOT / 'Models').exists():
        keep.append('Models/')
    for f in sorted(ROOT.glob('*.md')):
        keep.append(f.name)
    for c in sorted(ROOT.glob('*.canvas')):
        keep.append(c.name)
    if (ROOT / 'Shared' / 'README.md').exists():
        keep.append('Shared/README.md')
    if (ROOT / 'Optional' / 'activity.pyw').exists():
        keep.append('Optional/activity.pyw')
    return keep


def preview(include_models=True):
    clear = [rel for rel in DATA_PATHS if (ROOT / rel).exists()]
    return {'root': str(ROOT), 'keep': _func_entries(include_models), 'clear': clear,
            'keep_size_mb': round(sum(_size(ROOT / k.rstrip('/')) for k in _func_entries(include_models) if (ROOT / k.rstrip('/')).exists()) / 1048576, 2),
            'clear_size_mb': round(sum(_size(ROOT / k) for k in clear) / 1048576, 2),
            'rules': {'migrate': '整个 . 文件夹拷贝走', 'share': '只复制功能部分，清空蓝色数据（记忆库/人格库/索引/档案/日报周报/人格日记/知识库/备份/日志），新用户从空库开始'}}


def _init_activity_db(dest):
    """在分享包建一个只有表结构、没有个人数据的 Optional\\activity.db。"""
    out = dest / 'Optional' / 'activity.db'
    out.parent.mkdir(parents=True, exist_ok=True)
    ddl = []
    src = ROOT / 'Optional' / 'activity.db'
    if src.exists():
        try:
            with closing(sqlite3.connect(str(src))) as c:
                ddl = [r[0] for r in c.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END, name")]
        except sqlite3.Error:
            ddl = []
    if not ddl:
        ddl = ["create table if not exists profiles(name text primary key,cfg text)"]
    with closing(sqlite3.connect(str(out))) as c:
        for sql in ddl:
            try:
                c.execute(sql)
            except sqlite3.Error:
                pass
        c.commit()


def _init_memory_db(dest):
    """用分享包自己的代码建空库（零记录）。"""
    env = dict(os.environ, AGENTMEMORY_ROOT=str(dest), AGENTMEMORY_BGE_MODEL_DIR=str(dest / 'nomodel'))
    r = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(dest / 'Services' / 'memory.py'), 'stats'],
                       capture_output=True, text=True, encoding='utf8', env=env, timeout=180)
    if r.returncode != 0:
        raise RuntimeError('空库初始化失败：' + (r.stderr or r.stdout or '')[-300:])
    # stats 可能顺带生成派生文件；清掉 Optional 里除 activity.pyw / activity.db 以外的东西
    opt = dest / 'Optional'
    if opt.exists():
        for p in list(opt.iterdir()):
            if p.name in ('activity.pyw', 'activity.db'):
                continue
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                try:
                    p.unlink()
                except OSError:
                    pass


def verify_share(dest):
    dest = Path(dest).resolve()
    problems = []
    if not (dest / 'Services' / 'memory.py').exists():
        problems.append('缺少 Services/memory.py')
    mem = dest / 'Shared' / 'memory.db'
    records = None
    if not mem.exists():
        problems.append('缺少空库 Shared/memory.db')
    else:
        try:
            with closing(sqlite3.connect(str(mem))) as c:
                records = c.execute('SELECT count(*) FROM records').fetchone()[0]
                if records != 0:
                    problems.append('memory.db 不是空库（records=%d）' % records)
        except sqlite3.Error as exc:
            problems.append('memory.db 无法读取：' + str(exc))
    act = dest / 'Optional' / 'activity.db'
    profiles = None
    if not act.exists():
        problems.append('缺少空结构 Optional/activity.db')
    else:
        try:
            with closing(sqlite3.connect(str(act))) as c:
                profiles = c.execute('SELECT count(*) FROM profiles').fetchone()[0]
                if profiles != 0:
                    problems.append('activity.db 还带人格数据（profiles=%d）' % profiles)
        except sqlite3.Error as exc:
            problems.append('activity.db 无法读取：' + str(exc))
    for rel in ('Backups', '知识库', 'Private', 'Optional/sessions.db', 'Optional/用户档案.md', 'Optional/每日整理', 'Optional/周报', 'Optional/每周复盘', 'Optional/人格日记', 'Optional/记忆索引.md', 'Optional/热层.md', 'Shared/Projects', 'Shared/General', 'Shared/Handoffs', 'Shared/personas'):
        if (dest / rel).exists() and not (rel.startswith('Shared/') and (dest / rel).is_dir() and not any((dest / rel).iterdir())):
            problems.append('仍有个人数据：' + rel)
    opt = dest / 'Optional'
    if opt.exists():
        extra = [p.name for p in opt.iterdir() if p.name not in ('activity.pyw', 'activity.db')]
        if extra:
            problems.append('Optional 还有额外数据：' + ','.join(extra))
    files = sum(1 for _ in dest.rglob('*') if _.is_file())
    return {'path': str(dest), 'ok': not problems, 'problems': problems, 'records': records, 'profiles': profiles,
            'files': files, 'size_mb': round(_size(dest) / 1048576, 2), 'has_models': (dest / 'Models').exists()}


def make_share(dest='', include_models=True, zip=False):
    """生成分享包：只复制功能部分，清空蓝色数据，新用户从空库开始。"""
    if dest:
        dest = Path(dest).expanduser().resolve()
    else:
        dest = (ROOT.parent / ('AgentMemory-分享包-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))).resolve()
    if dest.exists():
        raise ValueError('目标已存在，请换一个不存在的目录：' + str(dest))
    if dest == ROOT or ROOT in dest.parents or dest in ROOT.parents:
        raise ValueError('分享包目标不能与当前 AgentMemory 目录互相包含')
    dest.mkdir(parents=True)
    # 功能部分
    for top in ('Services', 'References'):
        if (ROOT / top).exists():
            shutil.copytree(ROOT / top, dest / top, ignore=IGNORE)
    if include_models and (ROOT / 'Models').exists():
        shutil.copytree(ROOT / 'Models', dest / 'Models', ignore=IGNORE)
    for f in ROOT.glob('*.md'):
        shutil.copy2(f, dest / f.name)
    for c in sorted(ROOT.glob('*.canvas')):
        shutil.copy2(c, dest / c.name)
    if (ROOT / 'Shared' / 'README.md').exists():
        (dest / 'Shared').mkdir(exist_ok=True)
        shutil.copy2(ROOT / 'Shared' / 'README.md', dest / 'Shared' / 'README.md')
    for sub in ('General', 'Projects', 'Handoffs', 'personas'):
        (dest / 'Shared' / sub).mkdir(parents=True, exist_ok=True)
    (dest / 'Optional').mkdir(parents=True, exist_ok=True)
    if (ROOT / 'Optional' / 'activity.pyw').exists():
        shutil.copy2(ROOT / 'Optional' / 'activity.pyw', dest / 'Optional' / 'activity.pyw')
    # 空库
    _init_activity_db(dest)
    _init_memory_db(dest)
    result = verify_share(dest)
    result['include_models'] = bool(include_models and (dest / 'Models').exists())
    if zip:
        archive = shutil.make_archive(str(dest), 'zip', root_dir=str(dest.parent), base_dir=dest.name)
        result['zip'] = archive
    return result


def migrate_copy(dest='', include_backups=True):
    """迁移：整个 . 文件夹拷贝走（含数据），并核对记录数。"""
    if not str(dest or '').strip():
        raise ValueError('迁移需要目标目录 dest（不存在的新目录）')
    dest = Path(dest).expanduser().resolve()
    if dest.exists():
        raise ValueError('目标已存在，请换一个不存在的目录：' + str(dest))
    if dest == ROOT or ROOT in dest.parents or dest in ROOT.parents:
        raise ValueError('迁移目标不能与当前 AgentMemory 目录互相包含')
    dest.parent.mkdir(parents=True, exist_ok=True)

    def _ignore(dirpath, names):
        ignored = []
        for n in names:
            p = Path(dirpath) / n
            rel = p.relative_to(ROOT).as_posix() if ROOT in p.parents or p == ROOT else ''
            if n == '__pycache__' or n.endswith('.pyc'):
                ignored.append(n)
            elif not include_backups and (rel == 'Backups' or rel.startswith('Backups/')):
                ignored.append(n)
        return ignored

    shutil.copytree(ROOT, dest, ignore=_ignore, dirs_exist_ok=False)
    src_records = dst_records = None
    try:
        with closing(sqlite3.connect(str(ROOT / 'Shared' / 'memory.db'))) as c:
            src_records = c.execute('SELECT count(*) FROM records').fetchone()[0]
        with closing(sqlite3.connect(str(dest / 'Shared' / 'memory.db'))) as c:
            dst_records = c.execute('SELECT count(*) FROM records').fetchone()[0]
    except sqlite3.Error:
        pass
    files = sum(1 for _ in dest.rglob('*') if _.is_file())
    return {'path': str(dest), 'ok': src_records == dst_records if src_records is not None else True,
            'records': dst_records, 'source_records': src_records, 'files': files,
            'size_mb': round(_size(dest) / 1048576, 2), 'include_backups': bool(include_backups)}


def _main():
    sys.stdout.reconfigure(encoding='utf8')
    op = sys.argv[1] if len(sys.argv) > 1 else 'preview'
    try:
        if op == 'preview':
            out = preview()
        elif op == 'make':
            dest = sys.argv[2] if len(sys.argv) > 2 else ''
            out = make_share(dest, include_models='--no-models' not in sys.argv, zip='--zip' in sys.argv)
        elif op == 'verify':
            out = verify_share(sys.argv[2])
        elif op == 'migrate':
            out = migrate_copy(sys.argv[2], include_backups='--no-backups' not in sys.argv)
        else:
            raise ValueError('未知操作：' + op)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    _main()

# Copyright © 风无忧 · AgentMemory
# 分享工具，守护每个人自己的故事。
