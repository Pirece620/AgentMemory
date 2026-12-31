"""Global AgentMemory controls. No transcript access or model calls."""
import hashlib,json,os,sqlite3,sys
from contextlib import closing
import memory

def run(action,project='',body='',agent='Codex',kind='handoff',previous='',policy=None):
    key=hashlib.sha256((agent+'|'+os.environ.get('CODEX_THREAD_ID','')).encode()).hexdigest()
    path=memory.root/'Optional'/'sessions.db'
    if action=='status' and not path.exists():return dict(enabled=False,project='')
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path,timeout=15)) as c,c:
        if action!='status':
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE IF NOT EXISTS global_auto(id INTEGER PRIMARY KEY CHECK(id=1), project TEXT NOT NULL)')
        elif not c.execute("SELECT 1 FROM sqlite_master WHERE name='global_auto'").fetchone():
            return dict(enabled=False,project='')
        row=c.execute('SELECT project FROM global_auto WHERE id=1').fetchone()
        target=project.strip() or (row[0] if row else '通用')
        if len(target)>120 or any(ch in target for ch in '\r\n'):raise ValueError('项目名无效')
        if action=='status':return dict(enabled=bool(row),project=row[0] if row else '')
        if action=='on':
            c.execute('INSERT OR REPLACE INTO global_auto VALUES(1,?)',(target,))
            return dict(enabled=True,project=target)
        if action=='off':
            c.execute('DELETE FROM global_auto WHERE id=1')
            return dict(enabled=False,project='')
        if action not in ('save','summary'):raise ValueError('未知操作')
        if action=='save' and not row:raise ValueError('全局自动记忆已关闭')
        if kind not in ('handoff','verified','confirmed','note'):raise ValueError('不支持此类型')
        if action=='summary':kind='handoff'
        source=('对话总结' if action=='summary' else '自动记忆')+' · '+key[:12]
        result=memory.remember(target,agent,kind,body,source,previous,policy)
        record=memory.read_memory(target,result['id'])
        if not record or record['body']!=body:raise RuntimeError('回读校验失败')
        return dict(**result,project=target,enabled=bool(row),replaced_by=record['replaced_by'])
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8')
    try:print(json.dumps(run(*sys.argv[1:7],policy=json.loads(sys.argv[7]) if len(sys.argv)>7 else None),ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False));sys.exit(1)

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
