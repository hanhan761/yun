"""Linux-only isolated HQ reservation test; four explicitly reserved idle CPUs, no CUDA."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hq', required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    parser.add_argument('--cpus', required=True)
    args = parser.parse_args()
    cpus = [int(c) for c in args.cpus.split(',')]
    if len(cpus) != 4 or len(set(cpus)) != 4 or not set(cpus) <= os.sched_getaffinity(0):
        parser.error('four distinct reserved idle logical CPUs required')
    adapter = Path(__file__).resolve().parents[1] / 'scripts' / 'yun_queue.py'
    ms = importlib.util.spec_from_file_location('yun_queue', adapter)
    queue = importlib.util.module_from_spec(ms)
    ms.loader.exec_module(queue)
    args.scratch.mkdir(parents=True, exist_ok=True)
    session = Path(tempfile.mkdtemp(prefix='protected-workers-', dir=args.scratch))
    session.chmod(0o700)
    server = session / 'private-server'
    processes, streams = [], []

    def run(argv, timeout=20):
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        if r.returncode:
            raise RuntimeError(r.stderr[-3000:] + r.stdout[-2000:])
        return r.stdout

    def hq(*argv):
        return run([args.hq, '--server-dir', str(server), '--output-mode=json', *argv])

    def start(argv, name):
        stream = (session / (name + '.log')).open('w')
        streams.append(stream)
        process = subprocess.Popen(argv, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        processes.append(process)

    try:
        start([args.hq, '--server-dir', str(server), 'server', 'start', '--host=127.0.0.1',
               '--journal', str(session / 'journal'), '--journal-flush-period=1s'], 'server')
        for _ in range(100):
            try:
                hq('server', 'info')
                break
            except (RuntimeError, subprocess.TimeoutExpired):
                if processes[0].poll() is not None:
                    raise RuntimeError((session / 'server.log').read_text()[-3000:])
                time.sleep(.1)
        else:
            raise RuntimeError('isolated server not ready')
        for kind, allocated in [('cpu', cpus[:2]), ('gpu', cpus[2:])]:
            command = [sys.executable, '-B', str(adapter), 'worker-args', 'simhost',
                       '--cpus', json.dumps([allocated]), '--mem-mib', '128', '--worker-class', kind]
            if kind == 'gpu':
                command += ['--gpus', '0', '--vram-mib', '24576']
            flags = json.loads(run(command))
            start([args.hq, '--server-dir', str(server), *flags, '--hostname=protected-' + kind,
                   '--work-dir=' + str(session / kind), '--time-limit=45s'], kind)
        for _ in range(100):
            if len(json.loads(hq('worker', 'list'))) == 2:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('isolated workers not ready')
        release = session / 'release'
        release.mkdir()
        probe = release / 'probe.py'
        probe.write_text('import os,pathlib,json,sys,time\n'
                         'start=time.time();time.sleep(float(sys.argv[1]))\n'
                         "path=pathlib.Path(os.environ['YUN_QUEUE_OUTPUT_DIR'])/'probe.json'\n"
                         "path.write_text(json.dumps(dict(start=start,end=time.time(),affinity=sorted(os.sched_getaffinity(0)),cuda=os.environ.get('CUDA_VISIBLE_DEVICES'))))\n")
        marker = release / 'release.json'
        marker.write_text(json.dumps(dict(schema_version=1, files={'probe.py': hashlib.sha256(probe.read_bytes()).hexdigest()})))
        def task(name, gpu, delay, priority, kind=None):
            record = dict(id=name, cpus=2, mem_mib=32, gpus=gpu, min_vram_mib=100 if gpu else 0,
                          priority=priority, placements=[dict(target='simhost', cwd=str(release),
                          argv=[sys.executable, str(probe), str(delay)], output_root=str(session / 'outputs'),
                          release_manifest=str(marker), release_sha256=hashlib.sha256(marker.read_bytes()).hexdigest())])
            if kind:
                record['worker_class'] = kind
            return record
        # A higher-priority legacy CPU backlog must not steal the idle GPU worker.
        spec = dict(schema_version=1, name='protected-cpu-gpu-reservation', tasks=[
            task('cpu-first', 0, 3, 100), task('legacy-cpu-backlog', 0, .1, 90),
            task('gpu-now', 1, 1, 80, 'gpu'), task('new-cpu-backlog', 0, .1, 70, 'cpu')])
        manifest = session / 'tasks.json'
        manifest.write_text(json.dumps(spec))
        run([sys.executable, str(adapter), 'submit', str(manifest), '--hq', args.hq, '--server-dir', str(server)])
        hq('job', 'wait', 'all')
        records = {}
        for item in spec['tasks']:
            found = list((session / 'outputs' / item['id']).glob('*/probe.json'))
            assert len(found) == 1, (item['id'], found)
            records[item['id']] = json.loads(found[0].read_text())
        for name in ('cpu-first', 'legacy-cpu-backlog', 'new-cpu-backlog'):
            assert set(records[name]['affinity']) == set(cpus[:2]), records
            assert records[name]['cuda'] == '', records
        assert set(records['gpu-now']['affinity']) == set(cpus[2:]), records
        assert records['gpu-now']['cuda'] == '0', records
        assert records['gpu-now']['start'] < records['cpu-first']['end'], records
        assert records['legacy-cpu-backlog']['start'] >= records['cpu-first']['end'], records
        assert records['new-cpu-backlog']['start'] >= records['cpu-first']['end'], records
        evidence = dict(result='passed', session=str(session), tasks=4,
                        simulation='one physical host, protected CPU/GPU logical workers, fake GPU tokens, no CUDA',
                        legacy_cpu_excluded_from_gpu=True, classified_cpu_excluded_from_gpu=True,
                        gpu_starts_during_cpu_backlog=True, records=records)
        (session / 'evidence.json').write_text(json.dumps(evidence, indent=2))
        print(json.dumps(evidence))
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        for stream in streams:
            stream.close()
        print(json.dumps(dict(own_processes_stopped=all(p.poll() is not None for p in processes))))


if __name__ == '__main__':
    main()
