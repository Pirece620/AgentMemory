"""AgentMemory V2.5 policy on top of existing v4 search indexes."""
import re,math,time,json,hashlib,sqlite3,datetime
from contextlib import closing
import memory as m

SQL="""
CREATE TABLE IF NOT EXISTS am_policy(
 rid TEXT PRIMARY KEY, layer TEXT NOT NULL, scope TEXT NOT NULL, owner TEXT NOT NULL,
 topic TEXT NOT NULL, importance REAL NOT NULL, proof TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS am_usage(
 rid TEXT NOT NULL, day INTEGER NOT NULL, PRIMARY KEY(rid,day));
CREATE TABLE IF NOT EXISTS am_evidence(
 derived TEXT NOT NULL, origin TEXT NOT NULL, PRIMARY KEY(derived,origin));
CREATE INDEX IF NOT EXISTS am_origin ON am_evidence(origin);
CREATE VIEW IF NOT EXISTS am_stale AS
 WITH RECURSIVE obsolete(id) AS (
 SELECT id FROM records WHERE kind='retracted' UNION SELECT previous FROM records WHERE previous IS NOT NULL
 UNION SELECT e.derived FROM am_evidence e JOIN obsolete o ON e.origin=o.id
 ) SELECT id FROM obsolete;
"""
LAYER={'confirmed':'core','verified':'fact','handoff':'work','note':'episode','retracted':'episode'}
TRUST={'confirmed':1,'verified':.93,'handoff':.56,'note':.38,'retracted':0}
DAYS={'core':None,'work':3,'episode':30,'practice':90,'fact':180,'contextual':7}
GOAL=re.compile('目标|定位|方向|做什么|做啥|干什么|要做的|核心决定')
RESUME=re.compile('继续|接着|进度|上次|上回|接手|做到哪|下一步')
PAST=re.compile('以前|历史|当初|之前|上次|过去|那次|还记得|追溯')
NEG=re.compile('不要|禁止|取消|不再|不允许|关闭|不能|不可|不使用|不启用|不需要|停用|禁用|不采用')
def intent(q):
    return GOAL.search(q) or re.search('接着干|接着做|怎么接手|继续上次|做到哪|换.{0,8}(助手|客户端|agent)',q,re.I)

def alias(role):
    if not role or not m.activity_db.exists():return role
    try:return m.persona(role)['name']
    except (ValueError,sqlite3.Error):return role

def metadata(c,project,agent,kind,previous,meta):
    opts=dict(meta or {})
    if previous:
        old=c.execute('SELECT * FROM am_policy WHERE rid=?',(previous,)).fetchone()
        if old:
            for k in ('scope','owner','topic'):
                opts.setdefault(k,old[k])
    layer=opts.get('layer') or LAYER[kind]
    scope=opts.get('scope','project')
    owner=opts.get('owner','').strip()
    if scope=='persona':owner=alias(owner)
    topic=opts.get('topic','').strip()
    weight=float(opts.get('importance',TRUST[kind]))
    ids=sorted(set(opts.get('evidence',[])))
    if layer not in DAYS or scope not in ('project','global','persona','client') or not 0<=weight<=1:raise ValueError('层级、范围或权重无效')
    if layer=='core' and kind!='confirmed':raise ValueError('仅明确确认的决定可置顶')
    if bool(owner)!=(scope in ('persona','client')) or max(len(owner),len(topic))>100:raise ValueError('人格/客户端需要明确 owner，其他范围留空')
    if scope=='global' and project!='通用':raise ValueError('全局规则须明确放在通用项目')
    if len(ids)>32:raise ValueError('请分组整理')
    for i in ids:
        row=c.execute('SELECT r.project,p.scope,p.owner FROM records r LEFT JOIN am_policy p ON r.id=p.rid WHERE r.id=? AND r.id NOT IN (SELECT id FROM am_stale)',(i,)).fetchone()
        if previous and c.execute('WITH RECURSIVE chain(id) AS (SELECT ? UNION SELECT origin FROM am_evidence JOIN chain ON derived=chain.id) SELECT 1 FROM chain WHERE id=?',(i,previous)).fetchone():
            raise ValueError('不能依赖即将失效的证据')
        if not row or i==previous or row[0]!=project:raise ValueError('证据已失效或不属于当前项目')
        if row[1] in ('persona','client') and (scope,owner)!=(row[1],row[2]):raise ValueError('禁止扩大专属证据范围')
    return (layer,scope,owner,topic,weight,json.dumps(ids))

def policy(row,now=None):
    now=time.time() if now is None else now
    keys=set(row.keys()) if hasattr(row,'keys') else set()
    layer=row['layer'] or LAYER[row['kind']]
    created=m._created_epoch(row['created'])
    age=max(0,(now-max(created,(row['lastday'] or 0)*86400))/86400)
    uses=row['uses'] or 0
    w=row['importance'] if row['importance'] is not None else TRUST[row['kind']]
    strength=1 if row['kind']=='confirmed' else min(1,2**(-age/(DAYS[layer]*(.5+w)))*(1+.15*min(uses,5)))
    status=(row['status'] if 'status' in keys and row['status'] else 'active')
    protected=bool(row['protected']) if 'protected' in keys and row['protected'] else False
    verified_at=((row['verified_at'] if 'verified_at' in keys else '') or row['created'])
    fresh_until=((row['fresh_until'] if 'fresh_until' in keys else '') or '')
    if not fresh_until and not protected and layer!='core' and DAYS.get(layer):
        fresh_until=datetime.datetime.fromtimestamp(created+DAYS[layer]*86400,datetime.timezone.utc).isoformat(timespec='seconds')
    fresh_ts=m._created_epoch(fresh_until) if fresh_until else 0
    stale=bool(fresh_until) and fresh_ts>0 and fresh_ts<now and status=='active' and not protected
    try: aliases=json.loads((row['aliases'] if 'aliases' in keys else '') or '[]')
    except (ValueError,TypeError): aliases=[]
    return dict(layer=layer,scope=row['scope'] or 'project',owner=row['owner'] or '',topic=row['topic'] or '',
        importance=w,strength=round(strength,4),heat='cold' if strength<.15 else 'warm' if strength<.6 else 'hot',
        uses=uses,evidence=json.loads(row['proof'] or '[]'),
        status=status,verified_at=verified_at,fresh_until=fresh_until,stale=stale,protected=protected,
        sealed_reason=((row['sealed_reason'] if 'sealed_reason' in keys else '') or ''),
        purpose=((row['purpose'] if 'purpose' in keys else '') or ''),content_kind=((row['content_kind'] if 'content_kind' in keys else '') or 'text'),
        identity=((row['identity'] if 'identity' in keys else '') or ''),aliases=aliases,
        conditions=((row['conditions'] if 'conditions' in keys else '') or ''),not_for=((row['not_for'] if 'not_for' in keys else '') or ''),
        verify=((row['verify_method'] if 'verify_method' in keys else '') or ''),session=((row['session_key'] if 'session_key' in keys else '') or ''))

def policies(c,project):
    rows=c.execute("""SELECT r.id,r.created,r.kind,p.*,u.lastday,u.uses,
        l.status AS status,l.verified_at AS verified_at,l.fresh_until AS fresh_until,l.sealed_reason AS sealed_reason,
        x.purpose AS purpose,x.content_kind AS content_kind,x.identity AS identity,x.aliases AS aliases,
        x.protected AS protected,x.conditions AS conditions,x.not_for AS not_for,x.verify AS verify_method,
        x.session AS session_key
        FROM records r
        LEFT JOIN am_policy p ON p.rid=r.id
        LEFT JOIN am_lifecycle l ON l.rid=r.id
        LEFT JOIN am_meta x ON x.rid=r.id
        LEFT JOIN
        (SELECT rid,max(day) lastday,count(*) uses FROM am_usage GROUP BY rid) u ON r.id=u.rid
        WHERE (? IN ('','*') OR r.project=?) AND r.id NOT IN (SELECT id FROM am_stale)""",(project,project))
    return {r['id']:policy(r) for r in rows}

def feedback(project:str,id:str)->dict:
    """仅在实际采用且有效时强化，每条每天至多一次。"""
    with closing(m.connect()) as c,c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute("SELECT 1 FROM records r LEFT JOIN am_lifecycle l ON l.rid=r.id WHERE r.project=? AND r.id=? AND r.id NOT IN (SELECT id FROM am_stale) AND COALESCE(l.status,'active')='active'",(project,id)).fetchone():raise ValueError('无效、已归档或过期记录')
        c.execute('INSERT OR IGNORE INTO am_usage VALUES(?,?)',(id,int(time.time()//86400)))
        return policy_for(c,project,id)

def policy_for(c,project,rid):
    v=policies(c,project).get(rid)
    if v:return v
    try:
        row=c.execute('SELECT status,verified_at,fresh_until,sealed_reason FROM am_lifecycle WHERE rid=?',(rid,)).fetchone()
    except sqlite3.Error:
        row=None
    if row and row['status'] and row['status']!='active':
        return dict(inactive=True,status=row['status'],verified_at=row['verified_at'],fresh_until=row['fresh_until'],sealed_reason=row['sealed_reason'])
    return {'inactive':True}

def relevance(q,text,terms,lex,vec):
    q=q.casefold().strip(' ?？。！')
    if not q:return None
    exact=q in text
    tokens=set(m._tokens(q)) - {'我们','什么','如何','怎么','这个','那个','需要','之前','一下','帮我','问题','现在','能否','一下子','进行','请问','使用'}
    tokens={t for t in tokens if len(t)>1}
    shared={t for t in tokens if t in text}
    match=len(shared)/max(1,len(tokens))
    if not exact and not (match>=.25 or len(shared)>=2 or (shared and vec>=.56) or vec>=.68):return None
    return max(lex,match,.95 if exact else 0)

def rank(meta,lex,vec,rec,kind):
    return (.34*vec+.30*lex+.10*TRUST[kind]+.08*meta['importance']+.08*meta['strength']+
            .04*min(1,meta['uses']/4)+.04*rec+.02*min(1,len(meta['evidence'])/3))

def candidates(rows):
    # Recomputed from live sources, so edits also invalidate pending groups.
    used={i for r in rows for i in r['evidence']}
    groups={}
    for r in rows:
        if r['id'] in used or r['layer'] not in ('work','episode','fact') or not r['topic']:continue
        groups.setdefault((r['scope'],r['owner'],r['topic']),[]).append(r)
    return [dict(topic=key[2],ids=[r['id'] for r in group[:6]]) for key,group in groups.items()
            if len({x['body'].strip() for x in group})>=2 and not conflicts(group)]

def conflicts(rows):
    groups={}
    for r in rows:
        if r['topic']:groups.setdefault((r['scope'],r['owner'],r['topic']),[]).append(r)
    return [dict(topic=k[2],ids=[x['id'] for x in group],reason='疑似否定冲突' if len(set(bool(NEG.search(x['body'])) for x in group))>1 else '同主题多版本待核')
            for k,group in groups.items() if len({x['body'] for x in group})>1 and
            (len(set(bool(NEG.search(x['body'])) for x in group))>1 or sum(x['kind']=='confirmed' for x in group)>1)]

def active(c,project):
    meta=policies(c,project)
    return [dict(r)|meta[r['id']] for r in c.execute('SELECT id,agent,kind,body,created,project FROM records WHERE project=? ORDER BY rowid DESC',(project,)) if r['id'] in meta and meta[r['id']].get('status')=='active']

def visible(r,role,client):
    return r['scope'] in ('project','global') or (r['scope']=='persona' and r['owner']==role) or (r['scope']=='client' and r['owner']==client)

def brief(r):
    return {k:r[k] for k in ('id','project','kind','layer','scope','owner','body','evidence','importance','status','stale','verified_at','fresh_until','protected','purpose','content_kind','identity','aliases','conditions','not_for','verify','topic','created') if k in r}|dict(body=r['body'][:300],truncated=len(r['body'])>300 or r.get('truncated',False))

def context(project:str,query:str='',role:str='',client:str='',deep:bool=False,expand:bool=False,session:str='')->dict:
    """回合开始按项目加载核心决定、当前任务、经验。只作参考。expand 仅经授权跨项目检索，deep 包含冷记忆。"""
    project=project.strip()
    if not project or project=='*':raise ValueError('请指定明确项目')
    role=alias(role)
    explore=deep or bool(PAST.search(query))
    with closing(m.connect()) as c:
        rows=active(c,project)
        if project!='通用':rows.extend(r for r in active(c,'通用') if r['scope']=='global')
        rows=[r for r in rows if visible(r,role,client)]
        issues=conflicts(rows)
        blocked={i for g in issues for i in g['ids']}
        rows=[r for r in rows if r['id'] not in blocked]
        core=[r for r in rows if r['layer']=='core'][:4]
        if role:
            own=[r for r in rows if r['scope']=='persona' and r['layer']=='core']
            if own and own[0] not in core:core=core[:3]+own[:1]
        seen={r['id'] for r in core}
        work=[r for r in rows if r['layer']=='work' and r['heat']!='cold'][:2] if not query or RESUME.search(query) else []
        seen.update(r['id'] for r in work)
        items=[]
        if query.strip():
            hits=m.recall(project,query,30,snippet_chars=300,role=role,client=client,deep=explore,session=session)
            if not hits and expand:
                hits=m.recall('*',query,30,snippet_chars=300,role=role,client=client,deep=explore,session=session)
                for other in {r['project'] for r in hits if r['project']!=project}:
                    blocked.update(i for g in conflicts(active(c,other)) for i in g['ids'])
            for r in hits:
                if r['id'] not in seen|blocked and visible(r,role,client):
                    items.append(r);seen.add(r['id'])
                    if len(items)==4:break
        # Only follow local, valid edges from an actual hit.
        linked=[]
        if items and items[0]['project']==project:
            byid={r['id']:r for r in rows}
            for edge in m.related(project,items[0]['id'],5):
                rid=edge['id']
                if rid in byid and rid not in seen and edge['weight']>=.78 and edge['relation']!='supersedes' and (explore or byid[rid]['heat']!='cold'):
                    linked.append(brief(byid[rid]));break
        practice=[brief(r) for r in rows if r['scope'] in ('persona','client','project') and r['layer']=='practice'
                  and r['heat']!='cold' and r['id'] not in seen][:2] if not query or RESUME.search(query) else []
        return dict(practice=practice,consolidate=candidates([r for r in rows if r['project']==project])[:2],core=list(map(brief,core)),work=list(map(brief,work)),matches=list(map(brief,items)),related=linked,review=issues[:4])

def review(project:str,role:str='',client:str='')->dict:
    """列出待核冲突、相似记忆与未巩固证据。只有当前 Agent 可提炼候选，不自动确认。"""
    role=alias(role)
    with closing(m.connect()) as c:
        rows=[r for r in active(c,project) if visible(r,role,client)]
        ids={r['id'] for r in rows}
        used={i for r in rows for i in r['evidence']}
        pairs=[(a,b) for a,b in c.execute("SELECT src_id,dst_id FROM memory_relations WHERE kind='near_duplicate'") if a in ids and b in ids]
        todo=[r for r in rows if r['id'] not in used and r['layer'] in ('episode','work','fact')]
        return dict(groups=candidates(rows),conflicts=conflicts(rows),similar=pairs[:12],pending=[brief(r) for r in todo[:12]],count=len(todo))

def distill(project:str,agent:str,body:str,evidence:list[str],topic:str,role:str='',client:str='',meta:dict|None=None)->dict:
    """自动记忆开启时，将两条以上独立有效证据归纳成可追溯的候选经验。仅私聊，不能替代用户确认。"""
    role=alias(role)
    if not topic.strip() or not agent.strip() or (role and client):raise ValueError('需主题、作者及单一范围')
    with closing(m.connect()) as c:
        rows=[r for r in active(c,project) if r['id'] in evidence and visible(r,role,client)]
        if len({r['body'].strip() for r in rows})<2 or len(rows)!=len(set(evidence)) or conflicts(rows):raise ValueError('证据不足、冲突或不可用')
        # An existing rule on the same topic must be reviewed before producing a new one.
        if any(set(evidence).intersection(g['ids']) for g in conflicts(active(c,project))):raise ValueError('请先处理同主题冲突')
        if any(r['topic']==topic and r['layer']=='practice' and r['body']!=body and visible(r,role,client) for r in active(c,project)):
            raise ValueError('已有同主题经验，请检查并订正，避免重复固化')
    import auto
    policy=dict(layer='practice',topic=topic,evidence=evidence,scope='persona' if role else 'client' if client else 'project',owner=role or client)
    if meta: policy.update(meta)
    result=auto.run('save',project,body,agent,'note','',policy)
    try:
        import knowledge
        knowledge.build()
    except Exception:
        pass
    return result

# Copyright © 风无忧 · AgentMemory
# 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
