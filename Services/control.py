"""Single external MCP surface. Routes typed turn data, never executes query text."""
import sqlite3
import memory as m
import learning as l
import governance as g
import growth as gr
import bootstrap
import team

HELP={
    'report_status':'查看队列和在线状态，不领取。report_poll 仅由已连接的个人会话调用。',
    'report_read/report_done':'用原 client 和 data.day、claim 读取材料，完成后携带相同凭据、digest 和 summary 回执。report_sent 表示已投递，report_release 仅在明确从未投递时使用。',
    'start':'project + query + client + 可选 role，默认小七。data.id 可精读及查看关联，data.deep 深查，data.expand 仅授权跨项目。',
    'end':'本人私聊提交 data.body、kind、previous、policy、used；可选 lesson={body,evidence,topic} 提炼有证据的经验。未开启不写入。',
    'status/on/off/summary':'仅用户明确要求改变全局状态或总结，summary 需 project、client 及 data.body，不修改开关。',
    'inspect':'无项目列出项目及人格，指定项目审查冲突和证据；data.profile=true 读取用户档案。',
    'maintain':'明确授权后用 data.period_type=daily/weekly/projects 整理，或 data.profile={key,value,evidence} 更新档案。',
    'manual':'仅直接要求单次保存或撤回时使用，需 project、client、data.body，可带 kind、source、previous、policy。'
    ,'verify':'确认仍有效：project + data.ids，只刷新 verified_at / 保鲜期，不改正文。'
    ,'seal':'软封存：project + data.ids + data.mode(archived|superseded) + data.reason，不物理删除。'
    ,'stale':'列出保鲜期已过的 active 记录：project 可空，data.limit。'
    ,'protect':'保护一条记录不被判过期：project + data.id，data.on=false 取消。'
    ,'commit':'去重提交：同项目同 kind 余弦距离 ≤ data.threshold(默认0.15) 时以新版本接替旧条目。'
    ,'tasks':'任务台账：data.op=list|add|update；add 需 name/goal/acceptance/boundary，update 需 id+patch（status: open/active/blocked/done/dropped，done 必须写 result）。'
    ,'errors':'错误记忆：data.op=add（signature/fix/cause/symptom/verify/source）或 search（query）。'
    ,'promote':'每周晋升：data.op=preview（候选与缺项）或 apply（topic/body/evidence/conditions/verify/not_for）。'
    ,'bind':'工作区绑定项目：project + data.workspace；project 留空即解除。start 不传 project 时按工作区自动解析。'
    ,'governance':'治理概览：状态分布、过期数、任务、错误、注入日志、绑定。'
    ,'injections':'注入日志：project 可空，data.limit。'
    ,'growth':'人格成长（证据制）：data.op=list|observe|confirm|retire|sweep；observe 需 text+evidence(ID列表)，confirm 需 id（只对 ready 观察生效，确认后才 durable）。'
    ,'diary':'人格日记：data.op=list|generate；generate 可带 day、force（本地确定性生成，写 Optional\\人格日记；同日幂等，Agent 写过的版本优先）。'
    ,'preferences':'偏好候选：data.op=list|extract|confirm|reject；extract 从记录里挑候选（不写档案），confirm 才写入用户档案。'
    ,'knowledge':'知识库：data.op=build|search|status；build 把日报/周报与记忆按类汇总成 .\\知识库\\*.md 并建 BGE 向量索引；search 传 query、limit；status 看文件和块数。'
    ,'dispatch_policy':'统一执行策略：data.op=get|set；可设 preferred_agent 与 fallback_agents（有序列表），所有日报/周报/人格日记任务共用单 winner 领取与默认/备用顺序。'
    ,'share':'分享包：data.op=preview|make|verify；make 只复制功能部分并清空蓝色数据（默认目标在 . 同级，可用 data.dest 指定不存在的新目录；data.include_models、data.zip）。'
    ,'migrate':'迁移：data.op=copy；整个 . 文件夹拷贝到 data.dest（不存在的新目录，data.include_backups 默认 true），并核对记录数。'
    ,'firstrun':'首次使用：data.op=state（状态）|mark_greeted（标记已打招呼）|setup（language、memory_permission=auto/off）|templates（看模板）|customize（name + template 自定义人格）|random（confirm=true 才启用随机人格）。'
    ,'team':'分工与一人一库：data.op=overview|libraries|create|delegate|inbox|accept|submit|cards|verdict|search|read。主控可分任务（delegate：title/brief/owner/acceptance/boundary）、收卡片（cards：status/limit/budget_chars，超预算进 skipped）、裁决（verdict：card_id/decision=accept|merge|reject/reason）、跨库检索（search）与按 ID 读任意库（read）；子人格（role=子人格名）只能看自己的库与任务：inbox/accept/submit/overview/search/read。子人格的 start/end 自动只读写 Shared\\personas\\<名字>.db。'
}

def handle(project,query,client,role,event,data):
    project,client,role=project.strip(),client.strip(),role.strip()
    try:bootstrap.ensure_initialized()
    except Exception:pass
    # 分工与一人一库：子人格调用 start/end/manual/summary/inspect 时切到自己的独立库（主控不切）。
    token=None
    if event in ('start','end','manual','summary','inspect') and role and not team._is_main_role(role):
        try:token=team.enter_role(role)
        except Exception:token=None
    try:
        return _handle(project,query,client,role,event,data)
    finally:
        team.leave(token)


def _handle(project,query,client,role,event,data):
    if event=='help':return HELP
    if event in ('on','off','status'):return m.auto_memory(event,project)
    if project=='*':raise ValueError('请指定单个项目')
    status=m.auto_memory('status')
    if event=='end' and not status['enabled']:return dict(enabled=False,saved=False)
    if event=='inspect':
        if data.get('profile') is True:return m.memory_profile()
        if not project:return dict(roles=m.persona()['names'],projects=m.memory_projects())
        return l.review(project,role,client)
    if event=='maintain':
        if 'profile' in data:
            p=data['profile']
            return m.memory_profile('set',p['key'],p['value'],p.get('evidence',''))
        kind=data.get('period_type','')
        if kind not in ('daily','weekly','projects'):raise ValueError('需要指定整理周期')
        return m.memory_consolidate(kind,data.get('period',''))
    if event in ('verify','seal','stale','protect','commit','tasks','errors','promote','bind','governance','injections',
                 'growth','diary','preferences','knowledge','dispatch_policy','share','migrate','firstrun','team'):
        return _governance(project,client,role,event,data)
    if event=='end' and not data:return status
    identity=_identity(role)
    name=identity['name']
    if event=='start':
        result=dict(status=status,persona=identity)
        if not team.is_sub():
            try:result['first_use']=bootstrap.state()
            except Exception:pass
        if not project and data.get('workspace'):
            project=g.project_for_workspace(data['workspace'])
        if not project and data.get('auto'):
            project=(status.get('project') or '通用').strip() or '通用'
        if data.get('id'):
            if not project:raise ValueError('精读需要项目')
            row=m.read_memory(project,data['id'])
            if not row or (row.get('inactive') and row.get('status') not in ('superseded','archived')) or not l.visible(row,name,client):
                return dict(found=False,replaced_by=row.get('replaced_by'),status=row.get('status'))
            return dict(found=True,record=row,related=m.related(project,row['id'],3))
        if project:
            ctx=l.context(project,query,name,client,data.get('deep') is True,data.get('expand') is True,data.get('session',''))
            ctx['tasks']=g.task_list(project,'active_only',10)
            ctx['traits']=gr.durable_lines(name)
            hint=gr.latest_diary_hint(name)
            if hint:ctx['diary_hint']=hint
            result['context']=ctx
            result['project']=project
            if status['enabled'] and ctx['consolidate']:
                result['review']=l.review(project,name,client)
            inj=data.get('inject')
            if isinstance(inj,dict):
                try:
                    g.log_injection(inj.get('session') or data.get('session',''),project,inj.get('trigger',''),inj.get('items') or [],inj.get('chars',0))
                except Exception:
                    pass
        return result
    if event not in ('end','manual','summary'):raise ValueError('未知事件，请查看 help')
    if not project or not client:raise ValueError('写入需要项目和客户端名称')
    agent=(name+'@' if role else '')+client
    body=data.get('body','').strip()
    kind=data.get('kind','handoff')
    prev=data.get('previous','')
    policy=data.get('policy')
    if policy and data.get('session') and policy.get('layer')=='contextual' and not policy.get('session'):
        policy=dict(policy,session=data['session'])
    if event=='summary':
        return m.auto_memory('summary',project,body,agent)
    if event=='manual':
        saved=m.remember(project,agent,kind,body,data.get('source','用户直接要求'),prev,policy)
        check=m.read_memory(project,saved['id'])
        return dict(**saved,verified=check.get('body')==body,replaced_by=check.get('replaced_by'))
    used=data.get('used',[])
    if not isinstance(used,list) or len(used)>20:raise ValueError('used 应为最多20个ID的列表')
    out=dict(enabled=True,saved=False)
    if body:
        saved=m.auto_memory('save',project,body,agent,kind,prev,policy)
        out.update(saved)
        out['saved']=not saved.get('replaced_by')
        if saved.get('near_duplicates') or (policy and policy.get('topic')):
            out['review']=l.review(project,name,client)
    if used or data.get('lesson'):
        if not m.auto_memory('status')['enabled']:
            out['skipped']='自动记忆已关闭'
            return out
        for rid in used:
            try:
                row=m.read_memory(project,rid)
                if not row or row.get('inactive') or not l.visible(row,name,client):raise ValueError('不可用')
                l.feedback(project,rid)
                out.setdefault('reinforced',[]).append(rid)
            except ValueError:
                out.setdefault('skipped_ids',[]).append(rid)
        if data.get('lesson'):
            try:
                p=data['lesson']
                out['lesson']=l.distill(project,agent,p['body'],p['evidence'],p['topic'],role)
            except (ValueError,KeyError,TypeError) as exc:
                out['lesson_error']=str(exc)
    if isinstance(data.get('observations'),list) and data['observations']:
        obs=[]
        for item in data['observations'][:8]:
            try:
                if not isinstance(item,dict):raise ValueError('观察应为对象')
                obs.append(gr.observe(name,item.get('text',''),item.get('evidence') or [],project))
            except (ValueError,KeyError,TypeError) as exc:
                out.setdefault('observation_errors',[]).append(str(exc))
        if obs:out['observations']=obs
    return out


def _team(project,role,data):
    """分工与一人一库的权限收口：主控看所有库、分任务、收卡片、裁决；子人格只看自己的库。"""
    name=_identity(role)['name']
    is_main=team._is_main_role(role)
    caller='小七' if is_main else name
    op=str(data.get('op') or 'overview').strip()
    def need_main():
        if not is_main:raise ValueError('只有主控可以执行 team.'+op+'；子人格只能操作自己的库与任务')
    def _owner():
        if is_main:
            o=str(data.get('owner') or '').strip()
            if not o:raise ValueError('主控调用 team.'+op+' 需要 data.owner')
            return o
        return name
    if op=='overview':
        return team.overview(caller)
    if op=='libraries':
        need_main();return {'libraries':team.libraries()}
    if op=='create':
        need_main()
        owner=str(data.get('owner') or '').strip()
        if not owner:raise ValueError('create 需要 data.owner')
        return {'library':team.create_library(owner)}
    if op=='delegate':
        need_main()
        return team.delegate(data.get('project') or project,data.get('title',''),data.get('brief',''),data.get('owner',''),
                             data.get('acceptance',''),data.get('boundary',''),creator=name)
    if op=='inbox':
        return team.inbox(_owner())
    if op=='accept':
        did=data.get('id') or data.get('delegation_id')
        if not did:raise ValueError('accept 需要 data.id（任务编号）')
        return team.accept(_owner(),did)
    if op=='submit':
        did=data.get('delegation_id') or data.get('id')
        return team.submit(_owner(),did,data.get('title',''),data.get('conclusion',''),data.get('evidence',''),
                           data.get('impact',''),data.get('unresolved',''),data.get('derived_from'))
    if op=='cards':
        need_main()
        return team.cards(status=data.get('status','submitted') if data.get('status','submitted') is not None else 'submitted',
                          limit=data.get('limit',10),budget_chars=data.get('budget_chars',2000),
                          project=data.get('project') or project)
    if op=='verdict':
        need_main()
        if not data.get('card_id'):raise ValueError('verdict 需要 data.card_id')
        return team.verdict(data['card_id'],data.get('decision','accept'),data.get('reason',''),
                            by=name,write_back=data.get('write_back') is not False,project=data.get('project') or project)
    if op=='search':
        q=data.get('query') or data.get('q') or ''
        return {'query':q,'hits':team.search(q,data.get('project') or project,data.get('limit',8),role=caller,deep=data.get('deep') is True)}
    if op=='read':
        rid=data.get('id') or data.get('record_id') or ''
        return {'record':team.read(rid,library=data.get('library',''),role=caller)}
    raise ValueError('team.op 只能是 overview / libraries / create / delegate / inbox / accept / submit / cards / verdict / search / read')


def _governance(project,client,role,event,data):
    name=_identity(role)['name']
    agent=(name+'@' if role else '')+client
    if event=='firstrun':
        op=str(data.get('op') or 'state').strip()
        if op=='state':return bootstrap.state()
        if op=='mark_greeted':return bootstrap.mark_greeted()
        if op=='setup':return bootstrap.setup(data)
        if op=='templates':return {'templates':bootstrap.state()['templates']}
        if op=='customize':return bootstrap.customize(data.get('name',''),data.get('template','DeepSeek'),data.get('persona',''),data.get('goal',''))
        if op=='random':return bootstrap.randomize(data.get('confirm') is True,data.get('seed'))
        raise ValueError('firstrun.op 只能是 state / mark_greeted / setup / templates / customize / random')
    if event=='share':
        import share
        op=str(data.get('op') or 'preview').strip()
        if op=='make':return share.make_share(data.get('dest',''),data.get('include_models',True) is not False,data.get('zip') is True)
        if op=='verify':return share.verify_share(data.get('dest',''))
        if op=='preview':return share.preview(data.get('include_models',True) is not False)
        raise ValueError('share.op 只能是 preview / make / verify')
    if event=='migrate':
        import share
        if data.get('op','copy')!='copy':raise ValueError('migrate.op 只能是 copy')
        return share.migrate_copy(data.get('dest',''),data.get('include_backups',True) is not False)
    if event=='team':
        return _team(project,role,data)
    if event=='growth':
        op=data.get('op','list')
        if op=='observe':return gr.observe(data.get('persona') or name,data.get('text',''),data.get('evidence') or [],project)
        if op=='confirm':return gr.confirm_trait(data.get('id',''),data.get('by') or '用户')
        if op=='retire':return gr.retire_trait(data.get('id',''),data.get('reason',''))
        if op=='sweep':return gr.sweep()
        if op!='list':raise ValueError('growth.op 只能是 list / observe / confirm / retire / sweep')
        return {'traits':gr.list_traits(data.get('persona') or '',data.get('status',''),data.get('limit',100))}
    if event=='diary':
        op=data.get('op','list')
        if op=='generate':return gr.generate_diary(data.get('day') or '',data.get('persona') or name,data.get('force') is True)
        if op!='list':raise ValueError('diary.op 只能是 list / generate')
        return {'diaries':gr.list_diaries(data.get('persona') or '',data.get('limit',14))}
    if event=='preferences':
        op=data.get('op','list')
        if op=='extract':return {'added':gr.extract_preferences(data.get('day') or None)}
        if op=='confirm':return gr.confirm_preference(data.get('id'),data.get('key',''))
        if op=='reject':return gr.reject_preference(data.get('id'),data.get('reason',''))
        if op!='list':raise ValueError('preferences.op 只能是 list / extract / confirm / reject')
        return {'preferences':gr.list_preferences(data.get('status',''),data.get('limit',50))}
    if event=='knowledge':
        import knowledge as kb
        op=str(data.get('op') or 'status').strip()
        if op in ('build','sync','export'):return kb.build(force=data.get('force') is True)
        if op=='search':return {'query':data.get('query',''),'results':kb.search(data.get('query',''),data.get('limit',8))}
        if op in ('status','preview','list'):return kb.status()
        raise ValueError('knowledge.op 只能是 build / search / status')
    if event=='dispatch_policy':
        import dispatch
        return dispatch.policy(data.get('op','get'),data)
    if event=='stale':return g.stale(project,data.get('limit',50))
    if event=='governance':
        out=g.overview(project)
        out['traits']=gr.list_traits('','',60)
        out['preferences']=gr.list_preferences('',40)
        out['diaries']=gr.list_diaries('',14)
        return out
    if event=='injections':return {'injections':g.injections(project,data.get('limit',50))}
    if event=='bind':
        return g.bind(data.get('workspace',''),project)
    if not project:raise ValueError('需要项目')
    if event=='verify':return g.verify(project,data.get('ids') or [])
    if event=='seal':return g.seal(project,data.get('ids') or [],data.get('mode','archived'),data.get('reason',''))
    if event=='protect':return g.protect(project,data.get('id',''),data.get('on',True) is not False)
    if event=='commit':
        if not client:raise ValueError('commit 需要 client')
        return g.commit(project,agent,data.get('kind','note'),data.get('body',''),data.get('source','commit'),data.get('policy'),data.get('threshold',0.15))
    if event=='tasks':
        op=data.get('op','list')
        if op=='add':return g.task_add(project,data.get('name',''),data.get('goal',''),data.get('plan'),data.get('acceptance',''),data.get('boundary',''))
        if op=='update':return g.task_update(project,data.get('id'),data.get('patch') or {})
        if op!='list':raise ValueError('tasks.op 只能是 list / add / update')
        return {'tasks':g.task_list(project,data.get('status',''),data.get('limit',40))}
    if event=='errors':
        op=data.get('op','search')
        if op=='add':return g.error_add(project,data.get('signature',''),data.get('symptom',''),data.get('cause',''),data.get('fix',''),data.get('verify',''),data.get('source',''))
        if op!='search':raise ValueError('errors.op 只能是 search / add')
        return {'errors':g.error_search(project,data.get('query',''),data.get('limit',8))}
    if event=='promote':
        op=data.get('op','preview')
        if op=='apply':
            if not client:raise ValueError('promote apply 需要 client')
            return g.promote_apply(project,agent,data.get('topic',''),data.get('body',''),data.get('evidence') or [],
                                   data.get('conditions',''),data.get('verify',''),data.get('not_for',''),role,client,
                                   data.get('purpose',''),data.get('content_kind',''),data.get('aliases'))
        if op!='preview':raise ValueError('promote.op 只能是 preview / apply')
        return g.promote_preview(project,data.get('min_merge',2),data.get('min_importance',0.6))
    raise ValueError('未知治理事件')


def _identity(role):
    """空库/分享包还没有人格时不让 controller 崩：返回空白身份，由首次使用流程去建人格。"""
    try:
        return m.persona(role or '小七')
    except (ValueError, sqlite3.Error):
        return {'name': (role or '小七').strip() or '小七', 'role': '', 'goal': '', 'source': '未配置人格（空库）', 'former_names': []}

# Copyright © 风无忧 · AgentMemory
# 记住该记住的，也尊重每一次遗忘。
