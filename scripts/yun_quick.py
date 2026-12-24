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

import yun_queue as queue

BATCH = re.compile('[0-9a-f]{64}')


def project():
    here = Path.cwd()
    return next((d for d in (here, *here.parents) if (d/'.yun-pool.json').is_file()), here)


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


def prepare(paths):
    marker = project()/'.yun-pool.json'
    allowed = json.loads(marker.read_bytes()).get('allowed_targets') if marker.exists() else None
    if allowed is not None and (not isinstance(allowed, list) or not all(isinstance(t,str) for t in allowed)):
        raise ValueError('项目 allowed_targets 无效')
    seen, targets, frozen = set(), set(), []
    placeholder = False
    for path in paths:
        try:
            data = path.read_bytes()
            job = queue.validate(json.loads(data.decode('utf-8-sig')))
            for task in job['tasks']:
                if not task.get('work_key') or not task.get('completion'):
                    raise ValueError('缺少 work_key 或 completion')
                key = queue.work_fingerprint(task)
                if key in seen:
                    raise ValueError('批内 work_key 重复')
                seen.add(key)
                placeholder |= any(p['release_sha256']=='0'*64 for p in task['placements'])
                targets.update(p['target'] for p in task['placements'])
            if allowed is not None and not targets.issubset(allowed):
                raise ValueError('执行机超出项目范围')
            frozen.append(data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            raise ValueError(f'{path}: {exc}') from exc
    pool = json.loads(queue.resolve_pool(None, targets).read_bytes())
    if pool['coordinator'] != 'workstation':
        raise ValueError('共享队列协调机不是 workstation')
    queue.absolute(pool['server_dir'], 'server_dir')
    if not BATCH.fullmatch(pool['adapter_sha256']):
        raise ValueError('队列适配器摘要无效')
    return frozen, dict(manifests=len(paths), tasks=len(seen), targets=sorted(targets), placeholder=placeholder)


def exchange(action, args):
    # Keep the original CLI, role checks, probe, adapter and admission lock.
    cmd = [sys.executable, '-X', 'utf8', '-B', str(Path(__file__).with_name('yun.py')),
           'queue', action, *args]
    batch = args[0] if action == 'receipt' else None
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(cmd, stdout=output, stderr=subprocess.PIPE, text=True,
                              encoding='utf-8', errors='replace',
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
            problem = ''
            for line in proc.stderr:
                match = re.fullmatch(r'Yun batch \(not yet acknowledged\): ([0-9a-f]{64})', line.strip())
                if match and action == 'enqueue' and not batch:
                    batch = match[1]
                    print('批次号：'+batch, file=sys.stderr, flush=True)
                    try:
                        remember(batch)
                    except OSError:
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
            if not rc and batch and row.get('batch') == batch and isinstance(row.get('jobs'),list) and row['jobs']:
                return row
    if batch:
        raise ValueError(f'回执未确认，不要重投。只读核对：yun receipt {batch} {problem}')
    raise ValueError(problem or f'未取得批次号，检查项目登记及连接（退出码 {rc}）')


def status(raw):
    from concurrent.futures import ThreadPoolExecutor
    from yun_pool_fleet import observe
    def read(target):
        try:
            return observe(target)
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
        shared = (cpu['waiting_on_dependencies'], s.get('gpu_waiting'), gpu['waiting_on_dependencies'])
        print(f"{label}  CPU {s['cpu_busy_percent']}%  GPU {s['gpu'].split(',')[0]}%  "
              f"运行 {cpu['running']+gpu['running']}  候选 CPU 排队 {ready}  "
              + '，'.join(reasons))
    if shared:
        waiting, gpu_count, dependent = shared
        print(f"共享池  CPU 等前置 {waiting}  GPU 排队 {gpu_count}（等前置 {dependent}）  双机候选有重叠，勿相加")
    return int(failed)


def main():
    parser = argparse.ArgumentParser(prog='yun')
    subs = parser.add_subparsers(dest='action', required=True)
    for name, desc in [('submit','将明确指定的通用清单一次交给 4090 共享队列'),
                       ('check','只检查清单和本地登记，不联网、不提交'),
                       ('receipt','只读查询指定批次或本项目最近一次提交'),
                       ('status','只读查看 3090 和 4090')]:
        sub = subs.add_parser(name,help=desc,description=desc)
        sub.add_argument('--json', action='store_true')
        if name in ('submit','check'):
            sub.add_argument('files',type=Path,nargs='+')
        elif name=='receipt':
            sub.add_argument('batch',nargs='?')
    a = parser.parse_args()
    if a.action == 'status':
        return status(a.json)
    if a.action == 'receipt':
        if a.batch is None and not pointer().exists():
            raise ValueError('本项目没有最近批次，请用 yun receipt 批次号')
        batch = a.batch if a.batch is not None else pointer().read_text('ascii').strip()
        if not BATCH.fullmatch(batch):
            raise ValueError('批次号应为 64 位小写十六进制')
        report = exchange('receipt',[batch])
    else:
        frozen, info = prepare(a.files)
        if a.action == 'check':
            print(json.dumps(info) if a.json else
                  f"本地检查通过：{info['manifests']} 份清单，{info['tasks']} 个任务，候选机 {', '.join(info['targets'])}。未联网、未提交。")
            if info['placeholder'] and not a.json:
                print('示例含占位摘要，不能直接提交。')
            return 0
        if info['placeholder']:
            raise ValueError('示例占位摘要不能提交，请先验证实际发布文件')
        with tempfile.TemporaryDirectory(prefix='yun-submit-') as tmp:
            paths = []
            for i, data in enumerate(frozen):
                path = Path(tmp)/str(i)
                path.write_bytes(data)
                paths.append(str(path))
            report = exchange('enqueue',[*paths,'--confirm-target','workstation'])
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
        if a.action=='submit':
            print('在本项目查回执：yun receipt')
    return 0 if state in ('accepted','admitting','submitted') else 3


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        print('Yun:',exc,file=sys.stderr)
        sys.exit(2)
