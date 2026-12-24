"""Run on Linux with four explicitly reserved idle CPUs; leaves evidence, stops only owned processes."""
import argparse,hashlib,importlib.util,json,os,pathlib,signal,subprocess,sys,tempfile,time
parser=argparse.ArgumentParser(description="Isolated HQ backend test: fake GPU tokens, no CUDA work")
parser.add_argument("--hq",required=True)
parser.add_argument("--scratch",type=pathlib.Path,required=True)
parser.add_argument("--cpus",required=True,help="four verified idle logical CPU ids")
args=parser.parse_args()
cpu_ids=[int(c) for c in args.cpus.split(",")]
if len(cpu_ids)!=4 or len(set(cpu_ids))!=4 or not set(cpu_ids)<=os.sched_getaffinity(0):
    parser.error("provide four distinct allowed idle logical CPU ids")
base=args.scratch
base.mkdir(parents=True,exist_ok=True)
session=pathlib.Path(tempfile.mkdtemp(prefix="isolated-",dir=base))
session.chmod(0o700)
hq=args.hq
adapter=pathlib.Path(__file__).resolve().parents[1]/"scripts"/"yun_queue.py"
modspec=importlib.util.spec_from_file_location("yun_queue",adapter)
q=importlib.util.module_from_spec(modspec);modspec.loader.exec_module(q)
server=session/"private-server"
processes=[];handles=[]
def run(args,timeout=10):
    r=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if r.returncode:
        raise RuntimeError(str(args[:3])+" failed: "+r.stderr[-2500:]+r.stdout[-1000:])
    return r.stdout
def hqc(*args):
    return run([hq,"--server-dir",str(server),"--output-mode=json"]+list(args))
def start(args,name):
    stream=(session/(name+".log")).open("w");handles.append(stream)
    p=subprocess.Popen(args,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
    processes.append(p);return p
try:
    start([hq,"--server-dir",str(server),"server","start","--host=127.0.0.1",
           "--journal",str(session/"journal"),"--journal-flush-period=1s"],"server")
    for i in range(100):
        try:
            hqc("server","info");break
        except Exception:
            if processes[0].poll() is not None:
                raise RuntimeError((session/"server.log").read_text()[-2000:])
            time.sleep(.1)
    else: raise RuntimeError("server not ready")
    for target,cpus in [("sim3090",json.dumps([cpu_ids[:2]])),("sim4090",json.dumps([cpu_ids[2:]]))]:
        args=json.loads(run([sys.executable,str(adapter),"worker-args",target,
                    "--cpus",cpus,"--mem-mib","128","--gpus","0","--vram-mib","24576"]))
        start([hq,"--server-dir",str(server)]+args+["--hostname="+target,
              "--work-dir="+str(session/target),"--time-limit=45s"],target)
    for i in range(100):
        workers=json.loads(hqc("worker","list"))
        if len(workers)>=2: break
        time.sleep(.1)
    else: raise RuntimeError("workers did not connect")
    release=session/"release";release.mkdir()
    probe=release/"probe.py"
    probe.write_text("import json,os,pathlib,time,sys\n"
                     "start=time.time()\ntime.sleep(float(sys.argv[1]))\n"
                     "p=pathlib.Path(os.environ['YUN_QUEUE_OUTPUT_DIR'])/'probe.json'\n"
                     "p.write_text(json.dumps({'target':os.environ['YUN_QUEUE_TARGET'],"
                     "'cuda':os.environ.get('CUDA_VISIBLE_DEVICES'),"
                     "'affinity':sorted(os.sched_getaffinity(0)),"
                     "'start':start,'end':time.time()}))\n")
    marker=release/"release.json"
    marker.write_text(json.dumps({"schema_version":1,"files":{"probe.py":hashlib.sha256(probe.read_bytes()).hexdigest()}}))
    digest=hashlib.sha256(marker.read_bytes()).hexdigest()
    def task(ident,targets,gpu,delay,priority=0,deps=None):
        return {"id":ident,"cpus":1,"mem_mib":32,"gpus":gpu,"min_vram_mib":100 if gpu else 0,
                "priority":priority,"deps":deps or [],
                "placements":[{"target":target,"cwd":str(release),
                    "argv":[sys.executable,str(probe),str(delay)],
                    "output_root":str(session/"outputs"),"release_manifest":str(marker),
                    "release_sha256":digest} for target in targets]}
    spec={"schema_version":1,"name":"yun-isolated-real-backend-test","tasks":[
        task("gpu-busy",["sim3090"],1,3,100),
        task("cpu-during-gpu",["sim3090"],0,.2,90),
        task("gpu-alternative",["sim3090","sim4090"],1,.2,80),
        task("dependent",["sim4090"],0,.1,0,["gpu-busy"])]}
    manifest=session/"tasks.json";manifest.write_text(json.dumps(spec))
    submitted=run([sys.executable,str(adapter),"submit",str(manifest),"--hq",hq,
                   "--server-dir",str(server)])
    wait=hqc("job","wait","all")
    records={}
    for t in spec["tasks"]:
        matches=list((session/"outputs"/t["id"]).glob("*/probe.json"))
        if len(matches)!=1: raise RuntimeError("missing/duplicate result for "+t["id"])
        records[t["id"]]=json.loads(matches[0].read_text())
    block=records["gpu-busy"];cpu=records["cpu-during-gpu"];alt=records["gpu-alternative"]
    assert cpu["cuda"]=="",cpu
    assert alt["target"]=="sim4090",alt
    assert cpu["start"]<block["end"] and cpu["end"]>block["start"],records
    assert records["dependent"]["start"]>=block["end"],records
    repeat=subprocess.run([sys.executable,str(adapter),"submit",str(manifest),"--hq",hq,
                   "--server-dir",str(server)],capture_output=True,text=True)
    assert repeat.returncode==2,repeat.stdout
    jobs=json.loads(hqc("job","list","--all"))
    assert len(jobs)==1,jobs
    evidence={"backend":"HyperQueue 0.27.0","session":str(session),
              "simulation":"two logical workers on one physical host; fake GPU tokens; no CUDA computation",
              "result":"passed","tasks":4,"duplicate_submission_blocked":True,
              "cpu_overlap_with_gpu_token":True,"automatic_alternative_placement":True,
              "dependency_order":True,"records":records}
    (session/"evidence.json").write_text(json.dumps(evidence,indent=2))
    print(json.dumps(evidence))
finally:
    for p in reversed(processes):
        if p.poll() is None:
            os.killpg(p.pid,signal.SIGTERM)
    for p in processes:
        try:p.wait(timeout=4)
        except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
    for stream in handles:stream.close()
    print(json.dumps({"own_processes_stopped":all(p.poll() is not None for p in processes)}))
