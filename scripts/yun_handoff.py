"""Durable Yun intake. The only submitter remains the pinned HQ adapter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(path):
    return json.loads(path.read_bytes())


def checked(root, blob, key):
    if not re.fullmatch('[a-f0-9]{64}', key) or digest(blob) != key:
        raise ValueError('handoff digest mismatch')
    wave = json.loads(blob)
    cfg = load(root/'config.json')
    if wave['adapter_sha256'] not in cfg['adapters']:
        raise ValueError('unregistered adapter')
    adapter = Path(cfg['adapters'][wave['adapter_sha256']])
    if digest(adapter.read_bytes()) != wave['adapter_sha256']:
        raise ValueError('adapter changed')
    if digest(Path(cfg['hq']).read_bytes()) != cfg['hq_sha256']:
        raise ValueError('HQ changed')
    if not isinstance(wave['jobs'], list) or not wave['jobs']:
        raise ValueError('empty intake')
    return wave, cfg, adapter


def accept(root, key, source):
    import fcntl
    blob = source.read_bytes()
    wave, cfg, adapter = checked(root, blob, key)
    folder = root/'batches'/key
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder/'accept.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (folder/'status.json').exists():
            rows = [dict(index=i, original_manifest_sha256=digest(encode(job)), state='pending')
                    for i,job in enumerate(wave['jobs'])]
            save(folder/'payload.json', blob)
            save(folder/'status.json', encode(dict(batch=key, accepted_at=time.time(),
                                                   state='accepted', jobs=rows)))
        # Publish last. Replaying identical intake only wakes untouched rows.
        if load(folder/'status.json')['state'] not in ('submitted','needs_review'):
            save(root/'pending'/key, b'')
    return load(folder/'status.json')


def submit(folder, row, job, cfg, adapter):
    # One separate immutable manifest per graph. No waiting for job execution.
    path = folder/(str(row['index'])+'.json')
    save(path, encode(job))
    try:
        r = subprocess.run([sys.executable, '-B', str(adapter), 'submit', str(path),
                            '--hq', cfg['hq'], '--server-dir', cfg['server_dir']],
                           capture_output=True, timeout=120)
        if r.returncode:
            reason = next((s for s in ('already claimed','exceeds registered','outside registered',
                                        'digest mismatch','unsupported','completion','invalid')
                           if s in r.stderr.decode(errors='replace')), 'check_admission')
            row.update(state='reconcile_before_retry', returncode=r.returncode, reason=reason)
            return
        job_id = json.loads(r.stdout)['id']
        if type(job_id) is not int or job_id < 1:
            raise ValueError('invalid HQ receipt')
        row.update(state='submitted', hq_job_id=job_id)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        row.update(state='reconcile_before_retry', error=type(exc).__name__)
    finally:
        path.unlink(missing_ok=True)


def drain_one(root, marker):
    key = marker.name
    if not re.fullmatch('[a-f0-9]{64}', key):
        raise ValueError('invalid batch ID')
    folder = root/'batches'/key
    state = folder/'status.json'
    report = load(state)
    wave, cfg, adapter = checked(root, (folder/'payload.json').read_bytes(), key)
    if report['batch'] != key or len(wave['jobs']) != len(report['jobs']):
        raise ValueError('manifest count or identity changed')
    for i,(job,row) in enumerate(zip(wave['jobs'], report['jobs'])):
        if row['index'] != i or row['original_manifest_sha256'] != digest(encode(job)):
            raise ValueError('manifest identity changed')
        if row['state'] == 'submitting':
            row.update(state='reconcile_before_retry', error='interrupted')
        if row['state'] != 'pending':
            continue
        row['state'] = 'submitting'
        report['state'] = 'admitting'
        save(state, encode(report))
        submit(folder, row, job, cfg, adapter)
        save(state, encode(report))
    report['state'] = ('submitted' if all(r['state']=='submitted' for r in report['jobs'])
                       else 'needs_review')
    save(state, encode(report))
    marker.unlink(missing_ok=True)


def drain(root):
    import fcntl
    with (root/'drain.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        failed = False
        pending = [p for p in (root/'pending').iterdir() if re.fullmatch('[a-f0-9]{64}', p.name)]
        for marker in sorted(pending, key=lambda p:p.stat().st_mtime_ns):
            try:
                drain_one(root, marker)
            except Exception as exc:
                print(marker.name, type(exc).__name__, file=sys.stderr)
                failed = True
        return int(failed)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['accept','receipt','drain'])
    parser.add_argument('key', nargs='?')
    parser.add_argument('upload', nargs='?')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if args.action == 'drain':
        raise SystemExit(drain(root))
    if not re.fullmatch('[a-f0-9]{64}', args.key or ''):
        parser.error('invalid digest')
    if args.action == 'receipt':
        print(encode(load(root/'batches'/args.key/'status.json')).decode())
    else:
        if not re.fullmatch('[a-f0-9]{32}', args.upload or ''):
            parser.error('invalid upload')
        source = root/('upload-'+args.upload)
        report = accept(root, args.key, source)
        source.unlink()
        print(encode(report).decode())
