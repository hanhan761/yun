"""Short user commands. Only queue enqueue owns the actual submission."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import sqlite3
from contextlib import closing

import yun_queue as queue

BATCH = re.compile('[0-9a-f]{64}')


def project():
    here = Path.cwd()
    return next((d for d in (here, *here.parents) if (d/'.yun-pool.json').is_file() or (d/'.yun-run.json').is_file()), here)


def pointer():
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(project())))).hexdigest()
    return Path.home()/'.config'/'yun'/'last-batch'/(key+'.txt')


def remember(batch):
    if not BATCH.fullmatch(batch):
        raise ValueError('无效批次号')
    path = pointer()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(batch.encode('ascii'))
    os.replace(f.name, path)


def prepare(paths, priority=None):
    levels = {}
    root = project()
    plan = root/'.yun-run.json'
    if plan.exists() and json.loads(plan.read_text(encoding='utf-8-sig')).get('mode')!='pool':
        raise ValueError('项目使用原生产者，不允许快捷提交')
    marker = next((p/'.yun-pool.json' for p in (root,*root.parents)
                   if (p/'.yun-pool.json').is_file()), root/'.yun-pool.json')
    allowed = json.loads(marker.read_bytes()).get('allowed_targets') if marker.exists() else None
    if allowed is not None and (not isinstance(allowed, list) or not all(isinstance(t,str) for t in allowed)):
        raise ValueError('项目 allowed_targets 无效')
    seen, targets, frozen = set(), set(), []
    placeholder = False
    for path in paths:
        try:
            raw = path if isinstance(path,dict) else json.loads(path.read_text(encoding='utf-8-sig'))
            job = queue.validate(raw, priority)
            for task in job['tasks']:
                if not task.get('work_key') or not task.get('completion'):
                    raise ValueError('缺少 work_key 或 completion')
                key = queue.work_fingerprint(task)
                if key in seen:
                    raise ValueError('批内 work_key 重复')
                seen.add(key)
                level = 'P'+str(queue.priority_level(task['priority']))
                levels[level] = levels.get(level, 0) + 1
                placeholder |= any(p['release_sha256']=='0'*64 for p in task['placements'])
                targets.update(p['target'] for p in task['placements'])
            if allowed is not None and not targets.issubset(allowed):
                raise ValueError('执行机超出项目范围')
            frozen.append(queue.canonical(job).encode())
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            source = '.yun-run.json' if isinstance(path,dict) else path
            raise ValueError(f'{source}: {exc}') from exc
    queue.check_wave([json.loads(blob) for blob in frozen],allow_placeholder=True)
    pool = json.loads(queue.resolve_pool(None, targets).read_bytes())
    if pool['coordinator'] != 'workstation':
        raise ValueError('共享队列协调机不是 workstation')
    queue.absolute(pool['server_dir'], 'server_dir')
    if not BATCH.fullmatch(pool['adapter_sha256']):
        raise ValueError('队列适配器摘要无效')
    return frozen, dict(priorities=levels, manifests=len(paths), tasks=len(seen), targets=sorted(targets), placeholder=placeholder, local_ready=not placeholder)


def register(files):
    root = project()
    names = []
    for file in files:
        try:
            names.append(file.resolve(strict=True).relative_to(root).as_posix())
        except ValueError:
            raise ValueError('只能登记项目目录内的清单') from None
    # Never replace an existing plan (including an original-producer marker).
    path = root/'.yun-run.json'
    try:
        with path.open('x',encoding='utf-8') as stream:
            json.dump(dict(mode='pool',manifests=names),stream,ensure_ascii=False,indent=2)
            stream.write('\n')
    except FileExistsError:
        raise ValueError('.yun-run.json 已存在，未覆盖') from None


def project_plan():
    root = project()
    path = root/'.yun-run.json'
    if not path.is_file():
        raise ValueError('未登记 .yun-run.json。通用清单用 yun submit 文件；已有台账请走原项目入口。')
    plan = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(plan, dict) or plan.get('mode') != 'pool':
        raise ValueError('不是通用共享池项目，请沿用原生产者；未提交。')
    if set(plan) == {'mode', 'manifests'}:
        names = plan['manifests']
        if not isinstance(names, list) or not names:
            raise ValueError('manifests 应为非空文件列表')
        files = []
        for name in names:
            if not isinstance(name, str) or not name or Path(name).anchor:
                raise ValueError('清单必须是项目内相对路径')
            file = (root/name).resolve()
            if root not in file.parents or not file.is_file():
                raise ValueError('清单不存在或不在项目内')
            files.append(file)
        return files
    if set(plan) != {'mode','name','defaults','tasks'}:
        raise ValueError('只允许 manifests 或 name + defaults + tasks，不能混用')
    defaults = plan['defaults']
    if not isinstance(defaults, dict) or set(defaults) - {
            'placements','cpus','gpus','mem_mib','min_vram_mib','storage','completion','worker_class'}:
        raise ValueError('defaults 仅允许资源、候选机与验收条件')
    if not isinstance(plan['tasks'], list) or not all(isinstance(t,dict) for t in plan['tasks']):
        raise ValueError('tasks 应为子任务列表')
    tasks = []
    for row in plan['tasks']:
        task = dict(defaults, **row)
        extra = task.pop('args', [])
        if not isinstance(extra,list) or not all(isinstance(a,str) for a in extra):
            raise ValueError('args 必须为字符串数组')
        if extra:
            task['placements'] = [dict(p,argv=p['argv']+extra) for p in task['placements']]
        tasks.append(task)
    return [dict(schema_version=1, name=plan['name'], tasks=tasks)]


def index_path():
    return pointer().with_suffix('.sqlite3')


def save_index(batch, frozen):
    # Keep no argv, project paths, credentials or raw work keys.
    import time
    rows = [(batch, queue.work_fingerprint(t), i, j, queue.priority_level(t['priority']))
            for i,blob in enumerate(frozen) for j,t in enumerate(json.loads(blob)['tasks'])]
    index_path().parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(sqlite3.connect(index_path(),timeout=4)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS batches(batch TEXT PRIMARY KEY, stamp INTEGER)')
        db.execute('CREATE TABLE IF NOT EXISTS tasks(batch TEXT, fingerprint TEXT, job INTEGER, task INTEGER, level INTEGER, PRIMARY KEY(batch,fingerprint))')
        db.execute('CREATE INDEX IF NOT EXISTS lookup ON tasks(fingerprint)')
        db.execute('INSERT OR REPLACE INTO batches VALUES(?,?)',(batch,time.time_ns()))
        db.executemany('INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?)',rows)
        db.execute('DELETE FROM batches WHERE batch NOT IN (SELECT batch FROM batches ORDER BY stamp DESC LIMIT 128)')
        db.execute('DELETE FROM tasks WHERE batch NOT IN (SELECT batch FROM batches)')


def history(work_key=None):
    path = index_path()
    if not path.is_file():
        return []
    query = 'SELECT b.batch,b.stamp,count(*) FROM batches b JOIN tasks t ON b.batch=t.batch'
    args = ()
    if work_key is not None:
        query += ' WHERE t.fingerprint=?'
        args = (queue.work_fingerprint({'work_key':work_key}),)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        return [dict(batch=b, recorded_ns=stamp, tasks=count) for b,stamp,count in
                db.execute(query+' GROUP BY b.batch ORDER BY b.stamp DESC',args)]


def binding(report,path):
    """Compare a single existing Endnote task snapshot; no network write or acceptance."""
    item = json.loads(path.read_text(encoding='utf-8-sig'))
    metrics = item.get('metrics') or {}
    hq = metrics.get('hq_job_id')
    level = metrics.get('yun_priority')
    task = metrics.get('hq_task_id')
    if type(hq) is not int or type(level) is not int or level not in (1,2,3):
        raise ValueError('缺少有效的 hq_job_id 或 yun_priority')
    matches = [r for r in report['jobs'] if r.get('hq_job_id')==hq and r['state']=='submitted']
    if len(matches)!=1 or not index_path().is_file():
        raise ValueError('作业号与已确认回执不匹配，或无本地优先级记录')
    with closing(sqlite3.connect(index_path().as_uri()+'?mode=ro',uri=True)) as db:
        rows = dict(db.execute('SELECT task,level FROM tasks WHERE batch=? AND job=?',
                               (report['batch'],matches[0]['index'])))
    if task is not None:
        if type(task) is not int or task not in rows:
            raise ValueError('子任务编号不匹配')
        rows = {task: rows[task]}
    if set(rows.values())!={level}:
        raise ValueError('优先级不匹配或混合档位缺少 hq_task_id')
    p = (item.get('assessment') or {}).get('progress') or {}
    counts = all(type(p.get(k)) is int for k in ('current','total'))
    complete = (counts and 0 <= p['current'] <= p['total'] and p['total']>0
                and isinstance(p.get('unit'),str) and bool(p['unit'].strip())
                and type(p.get('sampled_at')) in (float,int) and 0<p['sampled_at']<float('inf'))
    return dict(hq_job_id=hq,priority=level,progress_fields='present' if complete else 'incomplete')


def remote_claim(key):
    # An old direct dispatch may have no batch. Verify the server claim by fingerprint.
    import shlex, yunctl
    node='workstation'
    pool=json.loads(queue.resolve_pool(None,{node}).read_bytes())
    if pool['coordinator']!=node:
        raise ValueError('协调机不匹配')
    target=yunctl.verify_target(node)
    yunctl.require_role(target,'compute')
    script="""import json,sys,pathlib,re,hashlib
folder=pathlib.Path(sys.argv[1])/'yun-submissions'
k=sys.argv[2]
claim=folder/'work-claims'/(k+'.json')
if not claim.exists():
 print('{}');sys.exit()
data=json.loads(claim.read_bytes())
d=data['manifest_sha256']
if not re.fullmatch('[0-9a-f]{64}',d):raise ValueError()
receipt=json.loads((folder/(d+'.json')).read_bytes())
if receipt['manifest_sha256']!=d:raise ValueError()
matches=[i for i,t in enumerate(receipt['tasks']) if t['work_fingerprint']==k and t['task_id']==data['task_id']]
if len(matches)!=1:raise ValueError()
print(json.dumps(dict(manifest_sha256=d,task_index=matches[0],state=receipt['state'],source='claim')))
"""
    command=shlex.join(['python3','-B','-c',script,queue.absolute(pool['server_dir'],'server_dir'),queue.work_fingerprint({'work_key':key})])
    r=yunctl.ssh_run(target,command,capture=True)
    if r.returncode:
        raise ValueError('协调端认领记录不可查，不能据此重投')
    return json.loads(r.stdout)


def repeat_batch(frozen,info):
    pool=json.loads(queue.resolve_pool(None,set(info['targets'])).read_bytes())
    jobs=[json.loads(b) for b in frozen]
    batch=hashlib.sha256(queue.canonical(dict(adapter_sha256=pool['adapter_sha256'],jobs=jobs)).encode()).hexdigest()
    if not index_path().exists():
        return None
    with closing(sqlite3.connect(index_path().as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('SELECT 1 FROM batches WHERE batch=?',(batch,)).fetchone():
            return batch
        for j in jobs:
            for t in j['tasks']:
                if db.execute('SELECT 1 FROM tasks WHERE fingerprint=?',(queue.work_fingerprint(t),)).fetchone():
                    raise ValueError('已有相同工作键的其他批次，先用 yun receipt --work-key '+t['work_key']+' 对账，未重投')
    return None


def valid_report(row,batch,frozen=()):
    if not isinstance(row,dict) or row.get('batch')!=batch:
        return False
    jobs=row.get('jobs')
    if not isinstance(jobs,list) or not jobs or (frozen and len(jobs)!=len(frozen)):
        return False
    ids=set()
    for i,r in enumerate(jobs):
        if not isinstance(r,dict) or type(r.get('index')) is not int or r['index']!=i:
            return False
        digest=r.get('original_manifest_sha256')
        if not isinstance(digest,str) or not BATCH.fullmatch(digest):
            return False
        if frozen and digest!=hashlib.sha256(frozen[i]).hexdigest():
            return False
        if r.get('state')=='submitted':
            job=r.get('hq_job_id')
            if type(job) is not int or job<=0 or job in ids:
                return False
            ids.add(job)
        elif r.get('state') not in ('pending','submitting','reconcile_before_retry') or 'hq_job_id' in r:
            return False
    states={r['state'] for r in jobs}
    return {'accepted':states=={'pending'},'submitted':states=={'submitted'},
            'admitting':True,'needs_review':'reconcile_before_retry' in states}.get(row.get('state'),False)


def exchange(action, args, frozen=()):
    # Keep the original CLI, role checks, probe, adapter and admission lock.
    cmd = [sys.executable, '-X', 'utf8', '-B', str(Path(__file__).with_name('yun.py')),
           'queue', action, *args]
    batch = args[0] if action == 'receipt' else None
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(cmd, env=dict(os.environ,YUN_QUICK_PARENT="1"), stdout=output, stderr=subprocess.PIPE, text=True,
                              encoding='utf-8', errors='replace',
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
            problem = ''
            for line in proc.stderr:
                match = re.fullmatch(r'Yun batch \(not yet acknowledged\): ([0-9a-f]{64})', line.strip())
                if match and action == 'enqueue' and not batch:
                    batch = match[1]
                    print('批次号：'+batch, file=sys.stderr, flush=True)
                    try:
                        save_index(batch, frozen)
                        remember(batch)
                    except (OSError,sqlite3.Error):
                        print('无法保存本地索引，请保留批次号。', file=sys.stderr)
                elif line.startswith('ERROR:'):
                    problem = line.strip()[:250]
            rc = proc.wait()
        output.seek(0)
        for line in reversed(output.read().splitlines()):
            if not line.startswith(b'{'):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not rc and batch and valid_report(row,batch,frozen):
                return row
    if batch:
        raise ValueError(f'回执未确认，不要重投。只读核对：yun receipt {batch} {problem}')
    raise ValueError(problem or f'未取得批次号，检查项目登记及连接（退出码 {rc}）')


def status(raw,detail=False):
    from concurrent.futures import ThreadPoolExecutor
    from yun_pool_fleet import observe
    def read(target):
        try:
            return observe(target,counts=True) if detail else observe(target)
        except Exception as exc:
            return dict(error=type(exc).__name__)
    hosts = ['linux-new','workstation']
    import contextlib, io
    with contextlib.redirect_stderr(io.StringIO()), ThreadPoolExecutor(2) as workers:
        samples = dict(zip(hosts,workers.map(read,hosts)))
    if raw:
        print(json.dumps(samples,ensure_ascii=False))
    failed = False
    shared = None
    for host, label in zip(hosts, ['3090','4090']):
        s = samples[host]
        q = s.get('queue_pressure',{})
        if 'cpu' not in q or 'gpu' not in q or not 0 <= s.get('age',99) <= 15:
            failed = True
            if not raw:
                print(label+'  数据过期或不可用，不能判定空闲')
            continue
        if raw:
            continue
        cpu, gpu = q['cpu'], q['gpu']
        ready = cpu['ready_local'] + cpu['no_capacity']
        reasons = []
        blocks = s.get('expansion_blocked',[])
        if any(t.get('missing_mib') for t in blocks):
            reasons.append('内存额度不足')
        if any(t.get('missing_threads') for t in blocks):
            reasons.append('CPU 核不足')
        if cpu['reason']=='matching_workers_busy':
            reasons.append('执行器忙')
        if cpu['other_placements']:
            reasons.append(str(cpu['other_placements'])+' 项限其他机器')
        for kind, pressure in (('CPU',cpu),('GPU',gpu)):
            reason = pressure.get('reason')
            if reason == 'unknown_contract_or_dependency':
                reasons.append(kind+' 请求或依赖待核对')
            if pressure.get('no_capacity'):
                reasons.append(f"{kind} {pressure['no_capacity']} 项无匹配容量")
            if kind=='GPU':
                if reason=='matching_workers_busy':
                    reasons.append('GPU 执行器忙')
                elif reason=='matching_backlog':
                    reasons.append('GPU 有匹配候选，待调度')
                if pressure.get('other_placements'):
                    reasons.append(f"GPU {pressure['other_placements']} 项限其他机器")
        rec=s.get('reconcile')
        if rec is None:
            reasons.append('进程对账待更新')
        else:
            count=sum(state=='lost_running' for state in rec.values())
            if count:
                reasons.append(f'失联计算 {count}')
            for key,value in rec.items():
                if value in ('uncertain','review'):
                    reasons.append(key+' '+{'uncertain':'现场待核','lost_running':'计算中·调度失联','review':'结束待核'}[value])
        cap=s.get('capacity') or {}
        if cap and blocks and not cap.get('charged_cpu_mib'):
            reasons.append('内存可用/已承诺/可新增 %.1f/%.1f/%.1f GiB'%(
                s['free_mib']/1024,cap['advertised_cpu_mib']/1024,max(0,s['addable_mib'])/1024))
        ages=s.get('ready_seconds') or {}
        levels=s.get('priority_counts')
        shared = (cpu['waiting_on_dependencies'], s.get('gpu_waiting'), gpu['waiting_on_dependencies'])
        if cap.get('charged_cpu_mib') and blocks and any(b.get('missing_mib') for b in blocks):
            reasons = [r for r in reasons if '项限其他机器' not in r and not r.startswith('CPU ')]
            if any(b.get('missing_mib') for b in blocks):
                reasons = [r for r in reasons if r!='执行器忙']
        print(f"{label}  CPU {s['cpu_busy_percent']}%  GPU {s['gpu'].split(',')[0]}%  "
              f"运行 {cpu['running']+gpu['running']}  CPU 候选 {ready}  "
              + '，'.join(reasons))
        proof=s.get('cpu_pool_30m')
        if proof:
            verdict='达标' if proof['passed'] else '采集中' if proof['seconds']<1710 else '未达标'
            print(f"  CPU池 30m {proof['busy']}% / 目标 {proof['goal']}% · {proof['cores']}核 · {proof['seconds']}/1800秒 · {verdict}")
        usage=s.get('usage') or {}
        window=usage.get('5m') or {}
        if window.get('seconds',0)>=270:
            if window['cpu']<40 and window['memory_blocked_s']>=240:
                print('  近5分持续受内存约束')
            if window['gpu_idle_ready_s']>=240:print('  GPU 有匹配待办但未分配，请核对执行器')
            elif window['gpu_reserved_s']>=240 and window['gpu'] is not None and window['gpu']<20:
                print('  GPU 已分配但负载低，核对准备、编译和回传')
        if detail:
            if not usage:print('  暂无有效历史采样')
            for key,row in usage.items():
                g='—' if row['gpu'] is None else str(row['gpu'])+'%'
                print(f"  {key:>3}  CPU {row['cpu']}%  GPU {g}  Yun {row['yun_cores']}核  覆盖 {row['seconds']}秒  GPU占槽 {row['gpu_reserved_s']}秒")
            if cap:
                print(f"  CPU池 已计费 {cap.get('charged_cpu_mib','—')}/{cap['pool_mib']} MiB  可增 {s['addable_mib']} MiB  失联槽保留 {s.get('lost_retained_mib',s.get('lost_worker_mib','—'))} MiB")
                if cap.get('guest'):
                    reason={'solvers_clear':'检测到求解进程','sessions_clear':'有用户登录',
                            'background_clear':'后台进程待核','leases_clear':'原生任务占用',
                            'wake_link':'唤醒链待核','native_request':'原生任务待启动',
                            'idle':'空闲观察'}.get(cap['guest'],'状态待核')
                    print('  虚拟机  '+reason)
                bal=cap.get('balance',{})
                if bal:
                    phase=bal.get('mode')
                    if phase=='shadow' and 'shadow_seconds' in bal:
                        phase=f"旁路 {bal['shadow_seconds']}/1800秒"
                    elif phase=='live':
                        phase='生效'
                    elif phase=='rollback':
                        phase="回退 · OOM "+str(bal.get('oom_scope','未知'))
                    print(f"  调度 {phase}  压力 {bal.get('band','—')}  外部绑核 {len(bal.get('external_pins',[]))}  其他会话约 {bal.get('external_cores','—')} 核  原/新提案 {bal.get('old_slots','—')}/{bal.get('new_slots','—')}  保护 {bal.get('protected') or '—'}")
                    proof=bal.get('memory_proof')
                    if proof:
                        print(f"  借额前核算  其他槽增长 {proof['growth_mib']} MiB  物理余量 {proof['physical_mib']} MiB  合同余量 {proof['contract_mib']} MiB")
                if cap.get('burst_used_mib') or cap.get('burst_available_mib'):
                    print(f"  弹性超额 已用 {cap.get('burst_used_mib',0)} MiB  还能借 {cap.get('burst_available_mib',0)} MiB（已计入可增）")
                if cap.get('reclaimed_mib'):
                    print(f"  已回收旧槽空额 {cap['reclaimed_mib']/1024:g} GiB（已计入预算）")
            if blocks:
                b=min(blocks,key=lambda b:(b['missing_threads'],b['missing_mib']))
                print(f"  最近可补 {b['job']}/{b['task']} 缺 {b['missing_threads']} 核、{b['missing_mib']} MiB")
    if detail and not raw:
        report=samples['workstation'].get('hq_results')
        if report:
            print('HQ 留存记录 · 完成/失败（非科学验收）'+(' · 部分' if report['partial'] else ''))
            print('  '.join(f"{k} {r['finished']}/{r['failed']}" for k,r in report['windows'].items()))
        else:print('HQ 终态统计暂不可查')
    intake = samples['workstation'].get('intake') or {}
    if not raw:
        if intake.get('pending_batches'):
            print(f"待准入 {intake['pending_batches']} 批｜最早等待 {intake.get('oldest_marker_seconds','?')} 秒")
        if intake.get('recent_review'):
            print(f"近期需对账 {len(intake['recent_review'])} 批｜yun receipt --history，不要重投")
        if intake.get('state')=='unavailable':
            print('接管记录暂不可查')
    if shared:
        if levels:
            print('就绪  '+'  '.join(f"P{k} {v['ready']}"+(f"（已观察等待 {ages[k]//60}分）" if ages.get(k,0)>=60 and v['ready'] else '') for k,v in levels.items()))
        waiting, gpu_count, dependent = shared
        if waiting or gpu_count:print(f"共享池  CPU 等前置 {waiting}  GPU 排队 {gpu_count}（等前置 {dependent}）")
    return int(failed)


def main():
    parser = argparse.ArgumentParser(prog='yun')
    subs = parser.add_subparsers(dest='action', required=True)
    for name, desc in [('run','交接显式登记的 .yun-run.json，不扫描目录'),('submit','将明确指定的通用清单一次交给 4090 共享队列'),
                       ('check','只检查清单和本地登记，不联网、不提交'),
                       ('receipt','只读查询指定批次或本项目最近一次提交'),
                       ('status','只读查看 3090 和 4090')]:
        sub = subs.add_parser(name,help=desc,description=desc)
        sub.add_argument('--json', action='store_true')
        if name=='status':sub.add_argument('--detail',action='store_true',help='时段均值、采样覆盖与内存缺口')
        if name in ('run','submit','check'):
            sub.add_argument('--priority', type=int, choices=(1,2,3), help='整批：1 紧急，2 常规，3 不着急；省略则沿用清单')
            if name=='check':
                sub.add_argument('--save',action='store_true',help='登记显式清单为项目配方，不覆盖、不提交')
            if name!='run':
                sub.add_argument('files',type=Path,nargs='+' if name=='submit' else '*')
        elif name=='receipt':
            group = sub.add_mutually_exclusive_group()
            group.add_argument('batch',nargs='?')
            group.add_argument('--work-key',help='按工作键查唯一批次；多批需指定编号')
            sub.add_argument('--history',action='store_true',help='仅本机最近 128 批索引，非远端确认')
            sub.add_argument('--endnote',type=Path,help='核对已有 Endnote 单任务 JSON 的作业号、档位和进度字段')
    a = parser.parse_args()
    if a.action == 'status':
        return status(a.json,a.detail)
    if a.action == 'receipt':
        if a.history or a.work_key is not None:
            if a.history and (a.batch is not None or a.endnote):
                raise ValueError('--history 只读本地索引，不能与批次号或 --endnote 混用')
            rows = history(a.work_key)
            if a.history:
                if a.json:
                    print(json.dumps(rows))
                else:
                    from datetime import datetime
                    print('本地索引（不代表已接管）')
                    for r in rows:
                        stamp = datetime.fromtimestamp(r['recorded_ns']/1e9)
                        print(f"{stamp:%m-%d %H:%M}  {r['batch']}  {r['tasks']} 项")
                return 0
            if not rows and a.work_key and not a.endnote:
                try:
                    claim=remote_claim(a.work_key)
                except Exception as exc:
                    raise ValueError('本机无记录，协调端无法确认，请查原台账，不要重投') from exc
                if claim:
                    print(json.dumps(claim) if a.json else '协调端已认领｜'+claim['state']+'｜原清单 '+claim['manifest_sha256']+'，按原生产者核对 HQ 编号')
                    return 0 if claim['state']=='submitted' else 3
            if len(rows)!=1:
                raise ValueError('工作键无唯一记录，用 yun receipt --history 核对原批次，勿重投')
            a.batch = rows[0]['batch']
        if a.batch is None and not pointer().exists():
            raise ValueError('本项目没有最近批次，请用 yun receipt 批次号')
        batch = a.batch if a.batch is not None else pointer().read_text('ascii').strip()
        if not BATCH.fullmatch(batch):
            raise ValueError('批次号应为 64 位小写十六进制')
        report = exchange('receipt',[batch])
        if a.endnote:
            report['binding'] = binding(report,a.endnote)
    else:
        if a.action=='check' and a.save and (not a.files or a.priority is not None):
            raise ValueError('--save 仅登记显式清单路径，优先级写入清单或在 run 时指定')
        frozen, info = prepare(getattr(a,'files',None) or project_plan(), a.priority)
        if not a.json:
            print('调度优先级：'+' · '.join(f'{k} × {v}' for k,v in sorted(info['priorities'].items())))
        if a.action == 'check':
            if info['placeholder']:
                print(json.dumps(info) if a.json else '本地不可提交：含占位发布摘要。未联网、未提交。')
                return 2
            if a.save:
                register(a.files)
                info['registered'] = True
                if not a.json:
                    print('已登记 .yun-run.json。确认任务后执行 yun run。')
            print(json.dumps(info) if a.json else
                  f"本地检查通过：{info['manifests']} 份清单，{info['tasks']} 个任务，候选机 {', '.join(info['targets'])}。未联网、未提交。")
            return 0
        if info['placeholder']:
            raise ValueError('示例占位摘要不能提交，请先验证实际发布文件')
        existing=repeat_batch(frozen,info) if a.action=='run' else None
        if existing:
            print('相同批次只读核对，未重新提交',file=sys.stderr)
            report=exchange('receipt',[existing],frozen)
        else:
            with tempfile.TemporaryDirectory(prefix='yun-submit-') as tmp:
                paths = []
                for i, data in enumerate(frozen):
                    path = Path(tmp)/str(i)
                    path.write_bytes(data)
                    paths.append(str(path))
                report = exchange('enqueue',[*paths,'--confirm-target','workstation'], frozen)
    labels = {'accepted':'4090 已接管，尚未确认开工','submitted':'已交给 HQ，不代表完成',
              'admitting':'正在办理准入，不要重投','needs_review':'需要对账，不要重投'}
    state = report['state']
    if a.json:
        print(json.dumps(report,ensure_ascii=False))
    else:
        print(f"{labels.get(state,state)}｜{len(report['jobs'])} 份清单｜{report['batch']}")
        if a.action=='receipt' or state=='needs_review':
            for row in report['jobs']:
                print(f"  #{row['index']+1}  {row['state']}  HQ {row.get('hq_job_id','-')}")
        if 'binding' in report:
            print('作业与档位匹配｜进度字段：'+('完整' if report['binding']['progress_fields']=='present' else '缺失或无效')+'，非验收')
        if a.action in ('submit','run'):
            print('查本批：yun receipt <上方批次号>')
    if report.get('binding',{}).get('progress_fields')=='incomplete':
        return 3
    return 0 if state in ('accepted','admitting','submitted') else 3


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error, RecursionError) as exc:
        print('Yun:',exc,file=sys.stderr)
        sys.exit(2)
