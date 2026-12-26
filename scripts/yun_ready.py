"""Isolate invalid independent DAGs before one durable Yun handoff."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
import yun_queue as queue


def partition(paths, allowed=None):
    valid, blocked, owners = {}, {}, {}
    for i, path in enumerate(paths):
        try:
            data = path.read_bytes()
            job = queue.validate(json.loads(data.decode('utf-8-sig')))
            queue.check_wave([job])
            keys = []
            for task in job['tasks']:
                if not task.get('work_key') or not task.get('completion'):
                    raise ValueError('missing work identity or completion')
                if allowed is not None and any(p['target'] not in allowed for p in task['placements']):
                    raise ValueError('placement outside project')
                keys.append(queue.work_fingerprint(task))
                keys.extend(queue.output_keys(task))
            for key in keys:
                if key in owners:
                    blocked[i] = blocked[owners[key]] = 'conflicting work key or output'
                else:
                    owners[key] = i
            valid[i] = data
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
            blocked[i] = type(exc).__name__ if not isinstance(exc, ValueError) else str(exc)[:180]
    return {i:b for i,b in valid.items() if i not in blocked}, blocked


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifests', type=Path, nargs='+')
    parser.add_argument('--confirm-target', required=True, choices=['workstation'])
    parser.add_argument('--pool', type=Path)
    parser.add_argument('--priority', type=int, choices=(1,2,3), help='1 urgent, 2 normal, 3 background')
    args = parser.parse_args(argv)
    allowed = None
    for parent in (Path.cwd(), *Path.cwd().parents):
        marker = parent/'.yun-pool.json'
        if marker.exists():
            project = json.loads(marker.read_text(encoding='utf-8-sig'))
            if 'allowed_targets' in project:
                allowed = project['allowed_targets']
                if not isinstance(allowed,list) or not all(isinstance(t,str) for t in allowed):
                    raise ValueError('invalid project scope')
            break
    good, bad = partition(args.manifests, allowed)
    print(json.dumps(dict(stage='preflight', input_indices=list(good), not_sent=bad)),flush=True)
    if not good:
        return 2
    with tempfile.TemporaryDirectory(prefix='yun-ready-') as tmp:
        frozen = []
        for i, data in good.items():
            path = Path(tmp)/str(i)
            path.write_bytes(data)
            frozen.append(path)
        args.action, args.manifests = 'enqueue', frozen
        rc = queue.intake(args)
    # 3 means a successful handoff with preflight exclusions, never resend the entire wave.
    return rc or (3 if bad else 0)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(2)
