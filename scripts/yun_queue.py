#!/usr/bin/env python3
"""Compile a Yun task contract to HyperQueue; HQ owns scheduling and queue state."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile

HQ_VERSION = "0.27.0"

def host_resource(target, worker_class=None):
    """Separate protected worker pools from legacy unclassified requests."""
    if worker_class not in (None, "cpu", "gpu"):
        raise ValueError("worker_class must be cpu or gpu")
    prefix = "yun/host/" + (worker_class + "/" if worker_class else "")
    return prefix + hashlib.sha256(target.encode("utf-8")).hexdigest()[:16]

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

def integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value

def absolute(value, name):
    if not isinstance(value, str) or not PurePosixPath(value).is_absolute() or "\0" in value:
        raise ValueError(f"{name} must be an absolute Linux path")
    return value

# User-facing levels count down; the HQ scheduler picks larger integers first.
PRIORITY_WEIGHTS = {1: 10000, 2: 10, 3: 0}

def priority_level(weight):
    return 1 if weight >= 10000 else 2 if weight >= 10 else 3

def with_priorities(spec, override=None):
    """Translate at the client boundary, not in signed remote adapters."""
    if override is not None and (type(override) is not int or override not in PRIORITY_WEIGHTS):
        raise ValueError("priority must be 1, 2 or 3")
    if not isinstance(spec, dict) or not isinstance(spec.get("tasks"), list):
        raise ValueError("expected a task manifest")
    rows = []
    for src in spec["tasks"]:
        if not isinstance(src, dict):
            raise ValueError("expected a task object")
        task = dict(src)
        if "priority_level" in task:
            level = task.pop("priority_level")
            if type(level) is not int or level not in PRIORITY_WEIGHTS:
                raise ValueError("priority_level must be 1, 2 or 3")
            if "priority" in task:
                raise ValueError("use priority_level or legacy priority, not both")
            task["priority"] = PRIORITY_WEIGHTS[level]
        if override is not None:
            task["priority"] = PRIORITY_WEIGHTS[override]
        task.setdefault("priority", PRIORITY_WEIGHTS[2])
        rows.append(task)
    return dict(spec, tasks=rows)

def validate(spec, priority=None):
    spec = with_priorities(spec, priority)
    if spec.get("schema_version") != 1:
        raise ValueError("schema_version must be 1")
    if not isinstance(spec.get("name"), str) or not spec["name"].strip():
        raise ValueError("name is required")
    if set(spec) - {"schema_version", "name", "tasks"}:
        raise ValueError("unknown top-level task contract fields")
    tasks = spec.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("tasks must be a nonempty list")
    ids = [t.get("id") for t in tasks]
    if any(not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", i) for i in ids):
        raise ValueError("task ids must be nonempty portable identifiers")
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate task ids")
    graph = {}
    for task in tasks:
        if set(task) - {"id", "cpus", "mem_mib", "gpus", "min_vram_mib", "priority", "deps", "placements", "crash_limit", "worker_class", "work_key", "completion", "storage"}:
            raise ValueError("unknown task fields; unsupported settings must not be silently ignored")
        if "storage" in task:
            storage=task["storage"]
            fields={"min_free_bytes","min_free_inodes","runtime_free_bytes","runtime_free_inodes"}
            if not isinstance(storage,dict) or set(storage)!=fields:raise ValueError("storage requires explicit admission/runtime byte and inode thresholds")
            for key in fields:integer(storage[key],"storage."+key,1)
            if storage["runtime_free_bytes"]>storage["min_free_bytes"] or storage["runtime_free_inodes"]>storage["min_free_inodes"]:raise ValueError("storage runtime threshold exceeds admission threshold")
        if "work_key" in task and (not isinstance(task["work_key"], str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{3,240}", task["work_key"])):
            raise ValueError("work_key must be a stable namespaced execution identifier")
        if "completion" in task:
            contract=task["completion"]
            if not isinstance(contract,dict) or set(contract)!={"kind","path","field","equals"}:
                raise ValueError("completion needs kind, path, field, equals")
            relative=PurePosixPath(contract["path"])
            if relative.is_absolute() or ".." in relative.parts or not relative.parts:
                raise ValueError("completion artifact must stay within task output")
            if contract["kind"] not in ("scientific","verification") or not re.fullmatch(r"[A-Za-z0-9_]+(?:[.][A-Za-z0-9_]+)*",contract["field"]):
                raise ValueError("invalid completion predicate")
            if not isinstance(contract["equals"],(bool,int,float,str)) or isinstance(contract["equals"],float) and not __import__("math").isfinite(contract["equals"]):
                raise ValueError("completion equals must be a finite scalar")
        crash = task.get("crash_limit", 5)
        if crash not in ("never-restart", "unlimited"):
            integer(crash, "crash_limit", 1)
        integer(task.get("cpus"), "cpus", 1)
        integer(task.get("mem_mib"), "mem_mib", 1)
        if integer(task.get("gpus"), "gpus") not in (0, 1):
            raise ValueError("v1 supports zero or one exclusive GPU per task")
        if "worker_class" in task:
            expected = "gpu" if task["gpus"] else "cpu"
            if task["worker_class"] != expected:
                raise ValueError("worker_class must match the CPU/GPU task request")
        integer(task.get("priority", 0), "priority")
        integer(task.get("min_vram_mib", 0), "min_vram_mib", 1 if task["gpus"] else 0)
        if task["gpus"] == 0 and task.get("min_vram_mib", 0):
            raise ValueError("CPU task cannot request GPU memory")
        deps = task.get("deps", [])
        if not isinstance(deps, list) or any(d not in ids for d in deps):
            raise ValueError("dependency not found")
        graph[task["id"]] = deps
        placements = task.get("placements")
        if not isinstance(placements, list) or not placements:
            raise ValueError("at least one prepared placement is required")
        targets = []
        for place in placements:
            if set(place) - {"target", "cwd", "argv", "output_root", "release_manifest", "release_sha256"}:
                raise ValueError("unknown placement fields")
            target = place.get("target")
            if not isinstance(target, str) or not target or "\0" in target:
                raise ValueError("placement target is required")
            targets.append(target)
            for field in ("cwd", "output_root", "release_manifest"):
                absolute(place.get(field), field)
            if not re.fullmatch(r"[a-f0-9]{64}", place.get("release_sha256", "")):
                raise ValueError("release_sha256 must pin the manifest bytes")
            argv = place.get("argv")
            if not isinstance(argv, list) or not argv or any(
                not isinstance(a, str) or "\0" in a for a in argv
            ):
                raise ValueError("argv must be a nonempty string array, never shell source")
            if not argv[0].startswith("/"):
                raise ValueError("argv executable must be an absolute path")
        if len(targets) != len(set(targets)):
            raise ValueError("only one prepared placement per target is supported")
    visiting, visited = set(), set()
    def walk(node):
        if node in visiting:
            raise ValueError("dependency cycle")
        if node in visited:
            return
        visiting.add(node)
        for dep in graph[node]:
            walk(dep)
        visiting.remove(node)
        visited.add(node)
    for node in graph:
        walk(node)
    return spec

COMPLETION_CODE = "\ndef completion_outcome(attempt,contract):\n    import json,pathlib\n    if contract is None:return \"unverified\",None\n    base=pathlib.Path(attempt).resolve();path=(base/contract[\"path\"]).resolve()\n    try:\n        path.relative_to(base)\n        if not path.is_file() or path.stat().st_size>4*1024*1024:return \"incomplete\",\"completion_artifact_missing_or_oversized\"\n        value=json.loads(path.read_text(encoding=\"utf-8\"))\n        for part in contract[\"field\"].split(\".\"):value=value[part]\n    except (ValueError,OSError,KeyError,TypeError):return \"incomplete\",\"completion_artifact_unreadable\"\n    expected=contract[\"equals\"]\n    if isinstance(expected,bool) and not isinstance(value,bool):return \"incomplete\",\"completion_field_type_differs\"\n    if value!=expected:return \"incomplete\",\"completion_contract_unmet\"\n    return (\"verified_by_contract\" if contract[\"kind\"]==\"scientific\" else \"verification_passed\"),None\n"
exec(COMPLETION_CODE)

GPU_PREFLIGHT_CODE = "\ndef gpu_device_problem():\n    \"\"\"Check the system driver before any placement wrapper can consume a task.\"\"\"\n    import ctypes, subprocess\n    try:\n        probe = subprocess.run([\"nvidia-smi\", \"--query-gpu=driver_version\", \"--format=csv,noheader\"], capture_output=True, text=True, timeout=8)\n        if probe.returncode:\n            detail = (probe.stdout + probe.stderr).lower()\n            return \"driver_library_mismatch\" if \"version mismatch\" in detail else \"nvml_unavailable\"\n        driver = ctypes.CDLL(\"libcuda.so.1\")\n        status = int(driver.cuInit(0))\n        if status:\n            return \"cuda_initialization_\" + str(status)\n    except subprocess.TimeoutExpired:\n        return \"device_query_timeout\"\n    except (OSError, AttributeError):\n        return \"cuda_driver_unavailable\"\n    return None\n\ndef wait_for_gpu(record, save, check=None, sleep=None, now=None):\n    \"\"\"Keep this lease blocked on a faulty device; do not fail the whole backlog.\"\"\"\n    import time\n    check = gpu_device_problem if check is None else check\n    sleep = time.sleep if sleep is None else sleep\n    now = time.time if now is None else now\n    started = now()\n    waited = False\n    while True:\n        problem = check()\n        if problem is None:\n            if waited:\n                record.update(state=\"running\", device_state=\"ready\", device_wait_seconds=now()-started)\n                record.pop(\"device_error\", None)\n                save()\n            return\n        waited = True\n        record.update(state=\"blocked_device\", device_state=\"unavailable\", device_error=problem, device_observed_at=now())\n        save()\n        sleep(10)\n"
exec(GPU_PREFLIGHT_CODE)

# Runs on the selected Linux worker. Data stays on that worker.

STORAGE_CODE = r'''
def storage_problem(paths, policy, runtime=False):
    import os,pathlib
    if not policy:return None
    floor=policy['runtime_free_bytes' if runtime else 'min_free_bytes']
    inodes=policy['runtime_free_inodes' if runtime else 'min_free_inodes']
    for value in paths:
        path=pathlib.Path(value)
        while not path.exists():path=path.parent
        stat=os.statvfs(path)
        if stat.f_bavail*stat.f_frsize<floor:return 'insufficient_bytes:'+str(path)
        if stat.f_favail<inodes:return 'insufficient_inodes:'+str(path)
    return None

def control_save(path,record):
    import json
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(record,ensure_ascii=False,allow_nan=False),encoding='utf8');tmp.replace(path)

def wait_for_storage(paths,policy,record,save,check=None,sleep=None):
    import time
    check=storage_problem if check is None else check
    sleep=time.sleep if sleep is None else sleep
    while True:
        problem=check(paths,policy)
        if problem is None:return
        record.update(state='blocked_storage',storage_error=problem,storage_observed_at=time.time())
        save();sleep(10)

def storage_retry(action,record,control):
    import time
    while True:
        try:return action()
        except OSError as error:
            if control is None or error.errno not in (28,122):raise
            record.update(state='blocked_storage',storage_error='bootstrap_write_'+str(error.errno),storage_observed_at=time.time())
            control_save(control,record);time.sleep(10)

def stop_owned_group(child):
    import os,signal,subprocess,time
    # child was started in its own session; never signal unrelated producers.
    try:os.killpg(child.pid,signal.SIGTERM)
    except ProcessLookupError:return
    end=time.monotonic()+15
    while time.monotonic()<end:
        child.poll()
        try:os.killpg(child.pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    try:os.killpg(child.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    child.wait()
'''

RUNNER = r'''
import fcntl, hashlib, json, os, pathlib, socket, subprocess, sys, time
task = json.loads(sys.argv[1])
variant = int(os.environ.get("HQ_RESOURCE_VARIANT", "0"))
place = task["placements"][variant]
marker = pathlib.Path(place["release_manifest"])
raw = marker.read_bytes()
if hashlib.sha256(raw).hexdigest() != place["release_sha256"]:
    raise RuntimeError("release manifest digest mismatch")
manifest = json.loads(raw)
if manifest.get("schema_version") != 1 or not isinstance(manifest.get("files"), dict) or not manifest["files"]:
    raise RuntimeError("release manifest must contain nonempty files mapping")
root = marker.parent.resolve()
for relative, expected in manifest["files"].items():
    rel = pathlib.PurePosixPath(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise RuntimeError("release path escapes root")
    path = (root / relative).resolve()
    path.relative_to(root)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise RuntimeError("release file digest mismatch: " + relative)
policy=task.get("storage")
control=None
if policy:
    control_root=pathlib.Path("/dev/shm")/("yun-control-"+str(os.getuid()))
    control_root.mkdir(mode=0o700,exist_ok=True)
    info=control_root.lstat()
    if control_root.is_symlink() or info.st_uid!=os.getuid() or info.st_mode & 0o077:raise RuntimeError("Unsafe independent control directory")
    key=hashlib.sha256((json.dumps(task,sort_keys=True)+str(os.environ.get("HQ_JOB_ID"))+str(os.environ.get("HQ_TASK_ID"))).encode()).hexdigest()
    control=control_root/(key+".json")
    early=dict(task_id=task["id"],target=place["target"],hq_job_id=os.environ.get("HQ_JOB_ID"),hq_task_id=os.environ.get("HQ_TASK_ID"),state="admission",scientific_state="unverified")
    wait_for_storage([place["output_root"],place["cwd"],"/tmp"],policy,early,lambda:control_save(control,early))
base = pathlib.Path(place["output_root"]) / task["id"]
storage_retry(lambda:base.mkdir(parents=True, exist_ok=True),early if control else {},control)
lock = storage_retry(lambda:(base / ".active.lock").open("a"),early if control else {},control)
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise RuntimeError("another instance owns this task output directory")
job = os.environ.get("HQ_JOB_ID", "manual")
tid = os.environ.get("HQ_TASK_ID", "0")
instance = os.environ.get("HQ_INSTANCE_ID", "0")
attempt = base / ("job-" + job + "-task-" + tid + "-instance-" + instance)
storage_retry(lambda:attempt.mkdir(exist_ok=False),early if control else {},control)
env = dict(os.environ)
cpus = env.get("HQ_CPUS", "")
if not cpus:
    raise RuntimeError("HQ_CPUS missing; refuse unmanaged CPU execution")
assigned = {int(c) for c in cpus.split(",")}
if len(assigned) != task["cpus"]:
    raise RuntimeError("CPU allocation does not match task contract")
os.sched_setaffinity(0, assigned)
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    env[key] = str(task["cpus"])
if task["gpus"] == 0:
    env["CUDA_VISIBLE_DEVICES"] = ""
elif not env.get("CUDA_VISIBLE_DEVICES"):
    raise RuntimeError("GPU task lacks an assigned CUDA_VISIBLE_DEVICES")
env["YUN_QUEUE_OUTPUT_DIR"] = str(attempt)
env["YUN_QUEUE_TARGET"] = place["target"]
if control:env["YUN_QUEUE_CONTROL_PATH"]=str(control)
record = {"task_id": task["id"], "target": place["target"],
          "host": socket.gethostname(), "hq_job_id": job, "hq_task_id": tid,
          "hq_instance_id": instance, "release_sha256": place["release_sha256"],
          "started_at": time.time(), "state": "running", "scientific_state": "unverified"}
def save():
    if control:control_save(control,record)
    try:
        tmp = attempt / "execution.json.tmp"
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(attempt / "execution.json")
    except OSError as error:
        if control and error.errno in (28,122):
            record.update(state="blocked_storage",storage_error="state_write_"+str(error.errno))
            control_save(control,record)
        else:raise
save()
try:
    if task["gpus"]:
        wait_for_gpu(record, save)
    import signal
    def cancelled(signum,frame):
        record.update(state="cancelled",exit_code=128+signum,finished_at=time.time())
        save()
        raise SystemExit(128+signum)
    if policy:
        signal.signal(signal.SIGTERM,cancelled)
        signal.signal(signal.SIGINT,cancelled)
    record["application_started_at"] = time.time()
    save()
    with (attempt / "stdout.log").open("wb") as out, (attempt / "stderr.log").open("wb") as err:
        if policy:
            child=subprocess.Popen(place["argv"],cwd=place["cwd"],env=env,stdout=out,stderr=err,start_new_session=True)
            record["producer_pid"]=child.pid
            try:
                record["producer_start_ticks"]=int(pathlib.Path("/proc",str(child.pid),"stat").read_text().rsplit(")",1)[1].split()[19])
                save()
                while child.poll() is None:
                    problem=storage_problem([attempt,place["cwd"],"/tmp"],policy,runtime=True)
                    if problem:
                        record.update(state="blocked_storage",storage_error=problem,storage_observed_at=time.time())
                        save();stop_owned_group(child)
                        record.update(exit_code=75,resume_required=True,finished_at=time.time());save()
                        sys.exit(75)
                    time.sleep(3)
                code=child.returncode
            finally:
                stop_owned_group(child)
        else:
            result = subprocess.run(place["argv"], cwd=place["cwd"], env=env, check=False, stdout=out, stderr=err)
            code = result.returncode
    storage_terminal = json.loads(control.read_text()).get("state")=="blocked_storage" if control and control.exists() else False
    record.update(state="blocked_storage" if storage_terminal else "exited", application_exit_code=code, finished_at=time.time())
    if storage_terminal:record["resume_required"]=True
    if code == 0:
        scientific,problem=completion_outcome(attempt,task.get("completion"))
        record["scientific_state"]=scientific
        if problem:
            record["completion_error"]=problem
            code=65
    record["exit_code"]=code
    save()
    sys.exit(code if code >= 0 else 128 - code)
except Exception as error:
    storage_failure=control is not None and isinstance(error,OSError) and error.errno in (28,122)
    record.update(state="blocked_storage" if storage_failure else "launch_failed", error_type=type(error).__name__, finished_at=time.time())
    if storage_failure:record.update(resume_required=True,exit_code=75,storage_error="launch_write_"+str(error.errno))
    save()
    if storage_failure:sys.exit(75)
    raise
'''

RUNNER = COMPLETION_CODE + GPU_PREFLIGHT_CODE + STORAGE_CODE + RUNNER

def toml_string(value):
    # Preserve supplementary Unicode code points; JSON surrogate escapes are not valid TOML.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

def compile_job(spec, priority=None):
    spec = validate(spec, priority)
    indices = {task["id"]: n for n, task in enumerate(spec["tasks"])}
    digest = hashlib.sha256(canonical(spec).encode()).hexdigest()
    lines = ["name = " + toml_string(spec["name"] + "-" + digest[:12])]
    for index, task in enumerate(spec["tasks"]):
        command = ["/usr/bin/python3", "-c", RUNNER, canonical(task)]
        bootstrap="/dev/shm" if task.get("storage") else "/tmp"
        lines += ["", "[[task]]", f"id = {index}",
                  'cwd = "/tmp"',
                  'stdout = "' + bootstrap + '/yun-hq-' + digest[:12] + '-%{JOB_ID}-%{TASK_ID}.stdout"',
                  'stderr = "' + bootstrap + '/yun-hq-' + digest[:12] + '-%{JOB_ID}-%{TASK_ID}.stderr"',
                  "command = [" + ", ".join(map(toml_string, command)) + "]",
                  "deps = " + json.dumps([indices[d] for d in task.get("deps", [])]),
                  "priority = " + str(task.get("priority", 0))]
        if "crash_limit" in task:
            value = task["crash_limit"]
            lines.append("crash_limit = " + (toml_string(value) if isinstance(value, str) else str(value)))
        for place in task["placements"]:
            resources = {"cpus": str(task["cpus"]), "mem": task["mem_mib"],
                         host_resource(place["target"], task.get("worker_class")): 1}
            if task["gpus"]:
                resources["gpus/nvidia"] = task["gpus"]
                resources["gpuMemoryMiB"] = task["min_vram_mib"]
            lines += ["[[task.request]]", "resources = { " + ", ".join(
                toml_string(k) + " = " + toml_string(v) if isinstance(v, str)
                else toml_string(k) + " = " + str(v) for k, v in resources.items()) + " }"]
    return "\n".join(lines) + "\n"

def work_fingerprint(task):
    # Scientific execution identity excludes cosmetic names and scheduling knobs.
    if task.get("work_key"):
        identity = {"work_key": task["work_key"]}
    else:
        identity = sorted((dict(p) for p in task["placements"]), key=lambda p: p["target"])
    return hashlib.sha256(canonical(identity).encode("utf-8")).hexdigest()

def pool_policy(server_dir):
    path = Path(server_dir) / "yun-policy.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if set(data) != {"schema_version", "targets", "protected_classes"} or data["schema_version"] != 1:
        raise ValueError("invalid coordinator admission policy")
    if data["protected_classes"] is not True or not isinstance(data["targets"], dict) or not data["targets"]:
        raise ValueError("invalid protected pool targets")
    for target, classes in data["targets"].items():
        for kind, limits in classes.items():
            if kind not in ("cpu", "gpu") or set(limits) != {"cpus", "mem_mib", "vram_mib"}:
                raise ValueError("invalid pool capacity")
            for key, value in limits.items(): integer(value, key, 1 if key != "vram_mib" else 0)
    return data

def admitted_spec(spec, policy):
    import copy
    result = copy.deepcopy(validate(spec))
    # Do not rewrite older wire manifests during server-side admission.
    for original, task in zip(spec["tasks"], result["tasks"]):
        if "priority" not in original and "priority_level" not in original:
            task.pop("priority", None)
    if policy is None:
        return result
    for task in result["tasks"]:
        if not task.get("work_key"):
            raise ValueError("managed pool requires stable work_key: project/case/release/checkpoint; do not use agent ID")
        if "completion" not in task:
            raise ValueError("managed pool requires completion predicate; exit 0 alone is not scientific completion")
        kind = "gpu" if task["gpus"] else "cpu"
        task["worker_class"] = kind
        for place in task["placements"]:
            limits = policy["targets"].get(place["target"], {}).get(kind)
            if limits is None:
                raise ValueError("placement is outside registered " + kind + " capacity: " + place["target"])
            if task["cpus"] > limits["cpus"] or task["mem_mib"] > limits["mem_mib"] or task.get("min_vram_mib", 0) > limits["vram_mib"]:
                raise ValueError("task exceeds registered worker capacity: " + task["id"] + "/" + place["target"])
    return result

def submit_contract(args, spec):
    # One host-owned lock for ALL agents and manifests in this coordinator.
    import fcntl, time
    receipts = args.server_dir / "yun-submissions"
    receipts.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (receipts / ".admission.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        original = hashlib.sha256(canonical(spec).encode()).hexdigest()
        spec = admitted_spec(spec, pool_policy(args.server_dir))
        digest = hashlib.sha256(canonical(spec).encode()).hexdigest()
        receipt = receipts / (digest + ".json")
        if receipt.exists():
            raise ValueError("manifest already claimed; inspect its receipt, do not resubmit: " + digest)
        claims = receipts / "work-claims"
        claims.mkdir(exist_ok=True, mode=0o700)
        fingerprints = [work_fingerprint(t) for t in spec["tasks"]]
        if len(set(fingerprints)) != len(fingerprints):
            raise ValueError("duplicate scientific execution within this manifest")
        for key in fingerprints:
            if (claims / (key + ".json")).exists():
                raise ValueError("scientific work already claimed by another submission: " + key)
        # Compile/validate before claims. After claims, any uncertainty is preserved.
        compiled = compile_job(spec)
        record = dict(state="submission_started", manifest_sha256=digest,
                      original_manifest_sha256=original, admitted_at=time.time(), tasks=[
                          dict(task_id=t["id"], work_fingerprint=k, gpus=t["gpus"],
                               cpus=t["cpus"], mem_mib=t["mem_mib"], worker_class=t.get("worker_class"),
                               targets=[p["target"] for p in t["placements"]])
                          for t,k in zip(spec["tasks"], fingerprints)])
        with receipt.open("x", encoding="utf-8") as stream: json.dump(record, stream)
        for task,key in zip(spec["tasks"], fingerprints):
            with (claims / (key + ".json")).open("x", encoding="utf-8") as stream:
                json.dump(dict(manifest_sha256=digest, task_id=task["id"], admitted_at=record["admitted_at"]), stream)
        (receipts / (digest + ".admitted.json")).write_text(canonical(spec), encoding="utf-8")
        jobfile = receipts / (digest + ".toml")
        jobfile.write_text(compiled, encoding="utf-8")
        try:
            rc = hq_call(args, ["job", "submit-file", str(jobfile)])
        except BaseException:
            record["state"] = "submission_uncertain"
            atomic_json(receipt, record)
            raise
        record.update(state="submitted" if rc == 0 else "submission_uncertain", return_code=rc)
        atomic_json(receipt, record)
        return rc

def atomic_json(path, value):
    tmp = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def hq_call(args, suffix):
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    version = subprocess.run([args.hq, "--version"], check=True, capture_output=True,
                             text=True, **flags).stdout.strip()
    if not re.search(r"(?<![\d.])" + re.escape(HQ_VERSION) + r"(?![\d.])", version):
        raise ValueError("backend version must be pinned to " + HQ_VERSION)
    return subprocess.run([args.hq, "--server-dir", str(args.server_dir),
                           "--output-mode=json"] + suffix, check=False, **flags).returncode


def remote_entry(args, spec=None):
    """Use the registered Yun transport; no ambient SSH or private key copying."""
    import yunctl as control
    pool = json.loads(args.pool.read_text(encoding="utf-8-sig"))
    fields = {"coordinator", "adapter", "adapter_sha256", "hq", "server_dir", "spool"}
    if set(pool) != fields:
        raise ValueError("pool config must contain only " + ", ".join(sorted(fields)))
    for field in ("adapter", "hq", "server_dir", "spool"):
        absolute(pool[field], field)
    if not re.fullmatch(r"[a-f0-9]{64}", pool["adapter_sha256"]):
        raise ValueError("adapter_sha256 must pin the remote adapter")
    common = dict(target=pool["coordinator"], dry_run=False,
                  confirm_target=getattr(args, "confirm_target", None))
    try:
        target = control.verify_target(pool["coordinator"])
        control.require_role(target, "compute")
        if target.get("platform", "linux") != "linux":
            raise ValueError("HQ coordinator must be registered as Linux")
        # Protected target confirmation must precede even a manifest upload.
        if spec is not None:
            control.require_protected_confirmation(common["target"], target, common["confirm_target"])
        rc = control.cmd_probe(argparse.Namespace(**common))
        if rc:
            return rc
        command = ["status", "--hq", pool["hq"], "--server-dir", pool["server_dir"]]
        if spec is not None:
            content = canonical(spec)
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            destination = pool["spool"].rstrip("/") + "/" + digest + ".json"
            with tempfile.TemporaryDirectory(prefix="yun-queue-contract-") as tmp:
                path = Path(tmp) / (digest + ".json")
                path.write_text(content, encoding="utf-8")
                rc = control.cmd_upload(argparse.Namespace(**common, local=str(path), remote=destination))
            if rc:
                return rc
            command = ["submit", destination, "--hq", pool["hq"], "--server-dir", pool["server_dir"]]
        verify = ("import hashlib,pathlib,runpy,sys\n"
                  "p=pathlib.Path(sys.argv[1]); expected=sys.argv[2]\n"
                  "actual=hashlib.sha256(p.read_bytes()).hexdigest()\n"
                  "if actual!=expected:\n    raise RuntimeError('remote adapter digest mismatch')\n"
                  "sys.argv=[str(p)]+sys.argv[3:]; runpy.run_path(str(p),run_name='__main__')")
        return control.cmd_exec(argparse.Namespace(
            **common, write=spec is not None, read_only=spec is None,
            remote_command=["python3", "-c", verify, pool["adapter"], pool["adapter_sha256"]] + command))
    except control.YunError as error:
        raise ValueError(str(error)) from error

def resolve_pool(path, targets=()):
    if path is not None:
        return path.expanduser()
    for parent in (Path.cwd(), *Path.cwd().parents):
        marker = parent / ".yun-pool.json"
        if marker.exists():
            config = json.loads(marker.read_text(encoding="utf-8-sig"))
            if isinstance(config, dict) and "client_config" in config:
                return Path(config["client_config"]).expanduser()
            if isinstance(config, dict) and {"coordinator", "adapter", "adapter_sha256", "hq", "server_dir", "spool"} <= config.keys():
                return marker
            raise ValueError("invalid project queue configuration: " + str(marker))
    # Outside a project directory the agent may still submit prepared
    # placements, but only if every target maps to the same registered pool.
    registration = Path.home() / ".config/yun/managed-pools.json"
    if targets and registration.is_file():
        registry = json.loads(registration.read_text(encoding="utf-8-sig"))
        mapping = registry.get("targets")
        if registry.get("schema_version") != 1 or not isinstance(mapping, dict):
            raise ValueError("invalid managed pool registration")
        paths = {mapping.get(t) for t in targets}
        if len(paths) != 1 or not all(isinstance(p, str) and p for p in paths):
            raise ValueError("placements must share one registered pool")
        return Path(paths.pop()).expanduser()
    raise ValueError("no registered project pool; pass --pool or initialize .yun-pool.json")

def dispatch_wave(args):
    """Independent contracts: retain job/task identities and one receipt per DAG."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Freeze bytes and reject ambiguous identities before opening any connection.
    jobs = []
    seen = set()
    targets = set()
    for path in [args.manifest, *args.additional]:
        spec = validate(json.loads(path.read_text(encoding="utf-8-sig")), getattr(args,"priority",None))
        for task in spec["tasks"]:
            key = work_fingerprint(task)
            if key in seen:
                raise ValueError("duplicate scientific work across manifests: " + str(path))
            seen.add(key)
            targets.update(p["target"] for p in task["placements"])
        jobs.append((path, canonical(spec)))

    check_wave([json.loads(blob) for _,blob in jobs])
    args.pool = resolve_pool(args.pool, targets)

    def send(path, payload):
        digest = hashlib.sha256(payload.encode()).hexdigest()
        report = dict(manifest=str(path), original_manifest_sha256=digest)
        try:
            with tempfile.TemporaryDirectory(prefix="yun-wave-") as tmp:
                frozen = Path(tmp) / "manifest.json"
                frozen.write_bytes(payload.encode())
                command = [sys.executable, "-X", "utf8", "-B",
                           str(Path(__file__).with_name("yun.py")), "queue", "dispatch",
                           str(frozen), "--pool", str(args.pool)]
                if args.confirm_target:
                    command.extend(["--confirm-target", args.confirm_target])
                result = subprocess.run(command, capture_output=True, encoding="utf-8",
                                        errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                report.update(returncode=result.returncode, receipt=result.stdout)
                if result.returncode:
                    report["diagnostic"] = result.stderr[-1200:]
                else:
                    try:
                        job = json.loads(result.stdout)["id"]
                        if type(job) is not int or job < 1:
                            raise ValueError()
                        report["hq_job_id"] = job
                    except (ValueError, KeyError, TypeError):
                        report.update(returncode=2, diagnostic="HQ receipt unclear; reconcile before retry")
        except (OSError, subprocess.SubprocessError) as exc:
            report.update(returncode=2, diagnostic=type(exc).__name__)
        report["state"] = "submitted" if not report["returncode"] else "reconcile_before_retry"
        return report

    # Bound SSH fan-out, NOT compute concurrency. Do not wait for an HQ job
    # to finish before admitting the next one, or retry unknown receipts.
    failed = False
    with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as pool:
        futures = [pool.submit(send, *job) for job in jobs]
        for future in as_completed(futures):
            report = future.result()
            print(json.dumps(report), flush=True)
            failed |= bool(report["returncode"])
    return 2 if failed else 0

def output_keys(task):
    import posixpath
    if task["id"] in (".",".."):
        raise ValueError("invalid task output id")
    for p in task["placements"]:
        yield (p["target"],posixpath.normpath("/"+p["output_root"].lstrip("/")+"/"+task["id"]))


def check_wave(jobs, allow_placeholder=False):
    outputs = set()
    for job in jobs:
        for task in job["tasks"]:
            if not allow_placeholder and any(p["release_sha256"]=="0"*64 for p in task["placements"]):
                raise ValueError("placeholder release digest")
            for key in output_keys(task):
                if key in outputs:
                    raise ValueError("conflicting task output directory: "+task["id"])
                outputs.add(key)


def intake(args):
    """Persist a complete set of independent DAGs with one upload and one acknowledgement."""
    import yunctl as control
    import uuid

    sending = args.action == "enqueue"
    jobs, seen, targets = [], set(), set()
    if sending:
        for path in args.manifests:
            spec = validate(json.loads(path.read_text(encoding="utf-8-sig")), getattr(args,"priority",None))
            for task in spec["tasks"]:
                if not task.get("work_key") or not task.get("completion"):
                    raise ValueError("managed intake requires work_key and completion")
                identity = work_fingerprint(task)
                if identity in seen:
                    raise ValueError("duplicate work_key in batch")
                seen.add(identity)
                targets.update(p["target"] for p in task["placements"])
            jobs.append(spec)
        check_wave(jobs)
        for parent in (Path.cwd(), *Path.cwd().parents):
            marker = parent / ".yun-pool.json"
            if marker.exists():
                project = json.loads(marker.read_text(encoding="utf-8-sig"))
                if "allowed_targets" in project and not targets.issubset(project["allowed_targets"]):
                    raise ValueError("placement outside registered project scope")
                break
    elif not re.fullmatch("[0-9a-f]{64}", args.batch):
        raise ValueError("invalid batch ID")
    pool_path = resolve_pool(args.pool, targets or {"workstation"})
    pool = json.loads(pool_path.read_text(encoding="utf-8-sig"))
    node = pool["coordinator"]
    if node != "workstation":
        raise ValueError("durable intake is installed on the workstation coordinator only")
    folder = absolute(pool["server_dir"], "server_dir").rstrip("/") + "/yun-handoff"
    source = Path(__file__).with_name("yun_handoff.py")
    expected = hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    common = dict(target=node, dry_run=False, confirm_target=getattr(args,"confirm_target",None))
    try:
        target = control.verify_target(node)
        control.require_role(target, "compute")
        if target.get("platform", "linux") != "linux":
            raise ValueError("Linux coordinator required")
        if sending:
            control.require_protected_confirmation(node, target, args.confirm_target)
        rc = control.cmd_probe(argparse.Namespace(**common))
        if rc:
            return rc
        if sending:
            blob = canonical(dict(adapter_sha256=pool["adapter_sha256"], jobs=jobs)).encode()
            key = hashlib.sha256(blob).hexdigest()
            print("Yun batch (not yet acknowledged): " + key, file=sys.stderr, flush=True)
            if os.environ.get("YUN_QUICK_PARENT") != "1":
                try:
                    import yun_quick
                    yun_quick.remember(key)
                    yun_quick.save_index(key,[canonical(job).encode() for job in jobs])
                except Exception:
                    print("Yun: local index unavailable; keep the original batch",file=sys.stderr)
            token = uuid.uuid4().hex
            with tempfile.TemporaryDirectory(prefix="yun-intake-") as tmp:
                path = Path(tmp) / "upload.json"
                path.write_bytes(blob)
                rc = control.cmd_upload(argparse.Namespace(**common, local=str(path),
                    remote=folder+"/upload-"+token))
            if rc:
                return rc
            command = ["accept", key, token]
        else:
            command = ["receipt", args.batch]
        verify = ("import hashlib,pathlib,runpy,sys\n"
                  "p=pathlib.Path(sys.argv[1])\n"
                  "if hashlib.sha256(p.read_bytes()).hexdigest()!=sys.argv[2]:\n"
                  "    raise RuntimeError('intake digest mismatch')\n"
                  "sys.argv=[str(p)]+sys.argv[3:];runpy.run_path(str(p),run_name='__main__')")
        return control.cmd_exec(argparse.Namespace(**common, write=sending, read_only=not sending,
            remote_command=["python3","-B","-c",verify,folder+"/yun_handoff.py",expected]+command))
    except control.YunError as exc:
        raise ValueError(str(exc)) from exc

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    enqueue = subs.add_parser("enqueue", help="one durable handoff of independent job graphs")
    enqueue.add_argument("manifests", type=Path, nargs="+")
    enqueue.add_argument("--pool", type=Path)
    enqueue.add_argument("--confirm-target", required=True)
    receipt = subs.add_parser("receipt", help="read the coordinator's intake receipt, never resubmit")
    receipt.add_argument("batch")
    receipt.add_argument("--pool", type=Path)
    dispatch_parser = subs.add_parser("dispatch", help="one Windows/Linux entry via verified Yun SSH")
    dispatch_parser.add_argument("manifest", type=Path)
    dispatch_parser.add_argument("additional", nargs="*", type=Path, help="independent manifests for the same pool")
    dispatch_parser.add_argument("--pool", type=Path)
    dispatch_parser.add_argument("--confirm-target")
    inspect_parser = subs.add_parser("inspect", help="read queue through verified Yun SSH")
    inspect_parser.add_argument("--pool", type=Path)
    compile_parser = subs.add_parser("compile", help="validate and compile; no network or jobs")
    compile_parser.add_argument("manifest", type=Path)
    compile_parser.add_argument("--output", type=Path, required=True)
    for client in (enqueue, dispatch_parser, compile_parser):
        client.add_argument("--priority", type=int, choices=(1,2,3), help="1 urgent, 2 normal, 3 background")
    submit_parser = subs.add_parser("submit", help="run on the Linux coordinator after staging")
    submit_parser.add_argument("manifest", type=Path)
    for sub in (submit_parser, subs.add_parser("status")):
        sub.add_argument("--hq", required=True)
        sub.add_argument("--server-dir", type=Path, required=True)
    worker = subs.add_parser("worker-args", help="print worker argv; does not start a daemon")
    worker.add_argument("target")
    worker.add_argument("--cpus", required=True, help="explicit HQ CPU topology, e.g. [[20,21]]")
    worker.add_argument("--mem-mib", type=int, required=True)
    worker.add_argument("--vram-mib", type=int, default=0)
    worker.add_argument("--gpus", default="", help="exclusive GPU IDs, e.g. 0")
    worker.add_argument("--worker-class", choices=("cpu", "gpu"),
                        help="protect GPU CPU/RAM from CPU jobs; omitted preserves legacy pool")
    args = parser.parse_args(argv)
    try:
        if args.action in ("enqueue", "receipt"):
            return intake(args)
        if args.action == "inspect":
            args.pool = resolve_pool(args.pool)
            return remote_entry(args)
        if args.action == "dispatch":
            if args.additional:
                return dispatch_wave(args)
            spec = validate(json.loads(args.manifest.read_text(encoding="utf-8-sig")), args.priority)
            check_wave([spec])
            targets = {p["target"] for task in spec["tasks"] for p in task["placements"]}
            args.pool = resolve_pool(args.pool, targets)
            return remote_entry(args, spec)
        if args.action == "worker-args":
            integer(args.mem_mib, "mem_mib", 1)
            topology = json.loads(args.cpus)
            flat = []
            def flatten(value):
                if isinstance(value, list) and value:
                    for child in value:
                        flatten(child)
                else:
                    flat.append(integer(value, "CPU id"))
            flatten(topology)
            if not flat or len(set(flat)) != len(flat):
                raise ValueError("CPU ids must be unique and nonempty")
            gpu_ids = [] if not args.gpus else [int(i) for i in args.gpus.split(",")]
            if len(gpu_ids) > 1:
                raise ValueError("v1 worker supports at most one exclusive GPU")
            integer(args.vram_mib, "vram_mib", 1 if gpu_ids else 0)
            if not gpu_ids and args.vram_mib:
                raise ValueError("CPU worker cannot advertise GPU memory")
            if any(i < 0 for i in gpu_ids) or len(set(gpu_ids)) != len(gpu_ids):
                raise ValueError("GPU ids must be unique nonnegative integers")
            if args.worker_class is not None and args.worker_class != ("gpu" if gpu_ids else "cpu"):
                raise ValueError("worker_class must match advertised GPU resources")
            command = ["worker", "start", "--detect-resources=none", "--cpus=" + args.cpus,
                       "--resource=mem=sum(" + str(args.mem_mib) + ")",
                       "--resource=" + host_resource(args.target, args.worker_class) + "=sum(1000000)",
                       "--on-server-lost=finish-running"]
            if args.worker_class == "cpu":
                # CPU-only workers can safely drain legacy CPU requests. A protected
                # GPU worker MUST NOT expose this tag: queued legacy CPU jobs would
                # otherwise consume its CPU/RAM without owning the GPU.
                command.append("--resource=" + host_resource(args.target) + "=sum(1000000)")
            if gpu_ids:
                command += ["--resource=gpus/nvidia=[" + ",".join(map(str, gpu_ids)) + "]",
                            "--resource=gpuMemoryMiB=sum(" + str(args.vram_mib) + ")"]
            print(json.dumps(command, ensure_ascii=False))
            return 0
        if args.action == "status":
            return hq_call(args, ["job", "list", "--all"])
        spec = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        compiled = compile_job(spec, getattr(args, "priority", None))
        if args.action == "compile":
            args.output.write_text(compiled, encoding="utf-8", newline="\n")
            print(json.dumps({"state": "compiled", "tasks": len(spec["tasks"]),
                              "backend": "HyperQueue " + HQ_VERSION}, ensure_ascii=False))
            return 0
        if os.name != "posix":
            raise ValueError("submit runs on the Linux coordinator; use verified Yun SSH")
        return submit_contract(args, spec)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print("ERROR: " + str(error), file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
