"""Local, explicit, non-overwriting AgentMemory migration and source archive."""
from pathlib import Path
from contextlib import closing
import hashlib, json, sqlite3, os, uuid, sys, shutil, tempfile, datetime
ROOT=Path(__file__).resolve().parent.parent

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def files(folder):
    for p in folder.iterdir():
        if getattr(p.lstat(),"st_file_attributes",0) & 1024 or p.is_symlink():
            raise ValueError("拒绝重解析路径 "+str(p))
        if p.name=="__pycache__" or p.name.endswith((".pyc",".lock","-wal","-shm","-journal")):continue
        if p.is_dir():yield from files(p)
        elif p.is_file():yield p

def checkdb(db):
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        if c.execute("pragma integrity_check").fetchone()[0]!="ok":raise ValueError("数据库损坏")
        if db.name=="memory.db":return c.execute("select count(*) from records").fetchone()[0]

def inventory(folder):
    return {f.relative_to(folder).as_posix():digest(f) for f in files(folder)}

def verify(folder):
    folder=Path(folder)
    meta=json.loads((folder/"manifest.json").read_text(encoding="utf8"))
    data=folder/"data"
    if meta["format"]!="AgentMemory-2.5" or inventory(data)!=meta["sha256"]:raise ValueError("文件校验失败")
    for rel in meta["sqlite"]:
        if rel not in meta["sha256"]:raise ValueError("数据库清单异常")
        checkdb(data/rel)
    if checkdb(data/"Shared/memory.db")!=meta["records"]:raise ValueError("记录数不同")
    return dict(path=str(folder),records=meta["records"],files=len(meta["sha256"]))

def snapshot():
    folder=ROOT/"Backups"/(datetime.datetime.now().strftime("%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:8])
    data=folder/"data"; data.mkdir(parents=True)
    dbs=[]
    for part in ["Services","Models","Optional","Shared","Private","Archives"]:
        base=ROOT/part
        if not base.exists():continue
        if base.resolve()!=base:raise ValueError("目录包含链接")
        for src in files(base):
            rel=src.relative_to(ROOT);dst=data/rel;dst.parent.mkdir(parents=True,exist_ok=True)
            if rel.as_posix() in ("Shared/memory.db","Optional/sessions.db","Optional/activity.db"):
                dbs.append(rel.as_posix())
                with closing(sqlite3.connect(src.as_uri()+"?mode=ro",uri=True)) as a,closing(sqlite3.connect(dst)) as b:a.backup(b)
            else:shutil.copy2(src,dst)
    for f in ROOT.glob("*.md"):shutil.copy2(f,data/f.name)
    meta=dict(format="AgentMemory-2.5",records=checkdb(data/"Shared/memory.db"),sqlite=dbs,sha256=inventory(data))
    (folder/"manifest.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf8")
    return verify(folder)

def restore(folder,target):
    folder=Path(folder).resolve();target=Path(target).absolute()
    if target.exists() or target.is_symlink() or folder in target.parents or ROOT in target.parents:raise ValueError("目标必须是库外不存在的新目录")
    verify(folder)
    stage=Path(tempfile.mkdtemp(dir=target.parent))
    try:
        tmp=stage/"payload"
        for src in files(folder/"data"):
            dst=tmp/src.relative_to(folder/"data");dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,dst)
        if inventory(tmp)!=json.loads((folder/"manifest.json").read_text(encoding="utf8"))["sha256"]:raise ValueError("恢复校验失败")
        for part in ("Private","Shared/Projects","Shared/General","Shared/Handoffs","Backups","Optional"): (tmp/part).mkdir(parents=True,exist_ok=True)
        if target.exists():raise FileExistsError(target)
        tmp.rename(target)
        return dict(path=str(target),records=checkdb(target/"Shared/memory.db"))
    finally:shutil.rmtree(stage)

def archive(project,filename):
    f=Path(filename)
    if not project.strip() or not f.is_file() or f.is_symlink():raise ValueError("需要项目和明确授权的单个文件")
    h=digest(f)
    folder=ROOT/"Archives"/hashlib.sha256(project.encode()).hexdigest()/h
    folder.mkdir(parents=True,exist_ok=True)
    dst=folder/"original.bin"
    if not dst.exists():
        tmp=folder/uuid.uuid4().hex
        try:
            shutil.copyfile(f,tmp)
            if digest(tmp)!=h:raise ValueError("原件发生改变")
            tmp.rename(dst)
        finally:tmp.unlink(missing_ok=True)
    if digest(dst)!=h:raise ValueError("归档校验失败")
    meta=folder/(hashlib.sha256(f.name.encode()).hexdigest()+".json")
    if not meta.exists():meta.write_text(json.dumps(dict(project=project,name=f.name,sha256=h),ensure_ascii=False),encoding="utf8")
    return dict(sha256=h,path=str(dst),name=f.name)

if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf8")
    print(json.dumps(dict(snapshot=snapshot,verify=verify,restore=restore,archive=archive)[sys.argv[1]](*sys.argv[2:]),ensure_ascii=False))


# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
