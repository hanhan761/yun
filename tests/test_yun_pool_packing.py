import unittest,sys,random
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from yun_pool_elastic import improve_pack,plan,tag

def row(job,cores,mib,priority=10,targets=2):
    req=[dict(resources=[dict(resource=k,request=dict(Compact=v*10000))
                         for k,v in [(tag(host),1),('cpus',cores),('mem',mib)]])
         for host in ['workstation','linux-new'][:targets]]
    return (dict(job=job,task=0,priority=priority,requests=req,ready=True,state='waiting',
                 gpus=0,eligible_workers=[]),cores,mib)

class Packing(unittest.TestCase):
    def test_replay(self):
        rows=[row(3948,4,8192),row(3952,2,12288),row(3947,2,2048,0,1)]
        cfg=dict(shared_pool=True,target='workstation',overhead_mib=512,max_age=15)
        snap=dict(observed_at=1,tasks=[r[0] for r in rows],workers=[])
        def simulate():
            return plan(cfg,snap,set(range(5)),16371,2)
        result=simulate()
        self.assertEqual(result['packing_gain'],1)
        self.assertEqual([s['job'] for s in result['slots']],[3952,3947])
        self.assertEqual([s['cpus'] for s in result['slots']],[[0,1],[2,3]])
        self.assertEqual(result['blocked'][0]['job'],3948)
        for field,value in [('ready',False),('gpus',1),('job',4000)]:
            t=rows[-1][0];old=t[field];t[field]=value
            self.assertEqual(simulate()['packing_gain'],0)
            t[field]=old
    def test_keep_priority_and_threads(self):
        for rows,cores,mem in [
            ([row(3878,4,14336),row(3928,4,8192),row(3927,1,6144,1),row(3927,1,6144,1)],16,24627),
            ([row(4044,4,32768),row(4070,2,3072),row(3930,1,24576,1)],35,35538),
            ([row(20,4,8192),row(1,2,6144,1),row(2,2,6144,1)],4,14000)]:
            self.assertFalse(improve_pack(rows,cores,mem,512)[1])
    def test_random_limits(self):
        rng=random.Random(1224)
        for _ in range(500):
            cores=rng.randint(1,32);mem=rng.randint(1000,96000)
            rows=[row(i,rng.randint(1,8),rng.randint(1,32)*1024) for i in range(24)]
            rng.shuffle(rows)
            selected,gain=improve_pack(rows,cores,mem,512)
            c=m=n=0
            for _,x,y in rows:
                if c+x<=cores and m+y+512<=mem:c+=x;m+=y+512;n+=1
            self.assertEqual(len(selected),n+gain)
            self.assertTrue(c<=sum(rows[i][1] for i in selected)<=cores)
            self.assertLessEqual(sum(rows[i][2]+512 for i in selected),mem)

class Throughput(unittest.TestCase):
    def test_real_release_window_and_next_turn(self):
        rows=[row(4161,2,43*1024,10,1),row(4250,4,12288),row(4250,4,16384),row(4250,4,12288)]
        for i,r in enumerate(rows):r[0]['task']=i
        cfg=dict(shared_pool=True,target='workstation',overhead_mib=512,max_age=15)
        snap=dict(observed_at=1,tasks=[r[0] for r in rows],workers=[])
        def run():return plan(cfg,snap,set(range(12)),45056,2)
        self.assertEqual(len(run()['slots']),1)
        cfg['_throughput']=True
        self.assertEqual(len(run()['slots']),3)
        self.assertEqual(run()['deferred'],[[4161,0]])
        rows[0][0]['yielded']=True
        self.assertEqual([s['job'] for s in run()['slots']],[4161])
        rows[0][0].pop('yielded')
        rows[0][0]['priority']=10000
        self.assertEqual([s['job'] for s in run()['slots']],[4161])
        rows[0][0]['priority']=10
        for r in rows[1:]:r[0]['priority']=0
        self.assertEqual([s['job'] for s in run()['slots']],[4161])

    def test_bounds(self):
        from yun_pool_elastic import throughput_pack,pack_costs
        rng=random.Random(207)
        for _ in range(2500):
            rows=[row(i,rng.randint(1,5),rng.choice([1024,4096,12288,24576]),rng.choice([10000,10,0])) for i in range(18)]
            rows.sort(key=lambda r:-r[0]['priority'])
            args=(rows,rng.randint(1,32),rng.randint(100,90000),512,rng.choice([96,512]))
            base,_,_=pack_costs(*args)
            chosen,costs,_,skipped=throughput_pack(*args)
            self.assertEqual(base-chosen,skipped)
            self.assertTrue(all(rows[i][0]['priority']<10000 for i in skipped))
            self.assertGreaterEqual(len(chosen),len(base))
            self.assertLessEqual(sum(rows[i][2]+costs[i] for i in chosen),args[2])
            self.assertTrue(sum(rows[i][1] for i in base)<=sum(rows[i][1] for i in chosen)<=args[1])
            for p in (10,10000):
                count=lambda ids:sum(rows[i][0]['priority']>=p for i in ids)
                self.assertGreaterEqual(count(chosen),count(base))

class ComputeHost(unittest.TestCase):
    def test_compute_only(self):
        snap=dict(observed_at=1,tasks=[row(1,1,16000)[0],row(2,4,12000)[0]],workers=[])
        cfg=dict(shared_pool=True,overhead_mib=512,max_age=15,_spread=False,_compute_first=True,_throughput=True)
        def choose(host):
            return plan(dict(cfg,target=host),snap,set(range(4)),17000,2)
        self.assertEqual(choose('workstation')['slots'][0]['job'],1)
        self.assertEqual(choose('linux-new')['deferred'],[[1,0]])
        snap['tasks'][0]['yielded']=True
        self.assertEqual(choose('linux-new')['slots'][0]['job'],1)
        snap['tasks'][0].pop('yielded')
        cfg['_compute_first']=False
        self.assertEqual(choose('linux-new')['slots'][0]['job'],1)

    def test_socket_placement(self):
        from yun_pool_elastic import localize_slots
        slots=[dict(cpus=[24]),dict(cpus=[25,26,27,28])]
        free=set(range(24,52))
        localize_slots(slots,free,lambda i:i//26)
        self.assertEqual(slots[1]['cpus'],[26,27,28,29])
        self.assertEqual(slots[0]['cpus'],[30])
        localize_slots(slots,free,lambda i:{}[i])
        self.assertEqual(slots[0]['cpus'],[30])
        for n in range(1,27):
            slots=[dict(cpus=list(range(n))),dict(cpus=list(range(n,28)))]
            localize_slots(slots,free,lambda i:i//26)
            self.assertEqual({c for s in slots for c in s['cpus']},free)
            self.assertEqual([len(s['cpus']) for s in slots],[n,28-n])

class Burst(unittest.TestCase):
    def test_bounds_and_accumulation(self):
        from yun_pool_elastic import burst_room
        cfg=dict(target='linux-new',cpu_pool_mib=94208,reserve_mib=43008)
        self.assertEqual(burst_room(cfg,620,80000,93588,12000,12288),12908)
        self.assertEqual(burst_room(cfg,0,80000,104852,12000,12288),1644)
        self.assertEqual(burst_room(cfg,-100,80000,106496,12000,12288),0)
        self.assertEqual(burst_room(cfg,620,60000,93588,15000,12288),620)
        for k,v in [('target','workstation'),('reserve_mib',1),('cpu_pool_mib',100000)]:
            self.assertEqual(burst_room(dict(cfg,**{k:v}),620,80000,93588,12000,12288),620)
        for bad in [True,0,12289,-1,None,1.5]:
            self.assertEqual(burst_room(cfg,620,80000,93588,12000,bad),620)
        rng=random.Random(310)
        for _ in range(5000):
            active=rng.randint(0,106496)
            base=max(0,94208-active)
            available=rng.randint(0,128528)
            growth=rng.randint(0,70000)
            n=burst_room(cfg,base,available,active,growth,12288)
            self.assertGreaterEqual(n,base)
            self.assertLessEqual(active+n,106496)
            if n>base:self.assertLessEqual(n+growth+43008+2048,available)

    def test_no_evidence_no_loan(self):
        from yun_pool_elastic import burst_budget
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for val in (None,'{}','[]','not json'):
                if val:(root/'cpu-burst.json').write_text(val)
                self.assertEqual(burst_budget(root,dict(target='linux-new'),[],80000,620),620)

class Balanced(unittest.TestCase):
    def test_pressure(self):
        import yun_pool_elastic as e
        for short,long,expected in [(0,0,'clear'),(0,.06,'recover'),(0,.1,'recover'),(0,.11,'stop'),(.01,.08,'stop'),(0,float('nan'),'stop')]:
            self.assertEqual(e.pressure_band({k:dict(avg10=short,avg60=long) for k in ('some','full')}),expected)

    def test_protection(self):
        import yun_pool_elastic as e
        a=[dict(gpu=False,cores=list(range(4)),charged_mib=20000)]
        rows=[row(1,4,24576,10000),row(2,1,4096,10)]
        pick,head=e.protect_backfill(rows,{1},[512,512],8,5200,a,0)
        self.assertEqual((pick,head),(set(),[1,0]))
        self.assertEqual(e.protect_backfill(rows,{1},[512,512],8,10000,a,0)[0],{1})
        rows[0][0].update(priority=10,ready_since=1)
        self.assertEqual(e.protect_backfill(rows,{1},[512,512],8,5200,a,1802)[0],set())

    def test_shadow_and_recovery(self):
        import yun_pool_elastic as e
        import tempfile
        from unittest.mock import patch
        rows=[row(j,2,2048,10) for j in (1,2)]
        cfg=dict(shared_pool=True,target='linux-new',overhead_mib=512,max_age=15)
        with tempfile.TemporaryDirectory() as path,patch.object(e,'physical',side_effect=lambda i:i),patch.object(e,'session_load',return_value=({1},1,{})),patch.object(e,'pressure_sample',return_value=('recover',0)),patch.object(e,'burst_budget',return_value=6000),patch.object(e.Path,'read_text',autospec=True) as read:
            read.side_effect=lambda p:'boot' if p.name=='boot_id' else 'oom_kill 0'
            def tick(t):
                snap=dict(observed_at=t,tasks=[x[0] for x in rows],workers=[])
                return e.balanced_tick(Path(path),dict(cfg),snap,set(range(6)),0,[],80000,t,dict(slots=[]),0)[0]
            for i in range(300):
                r=tick(1000+i*6)
                self.assertFalse(r['slots'])
            r=tick(2800)
            self.assertEqual(len(r['slots']),1)
            self.assertNotIn(1,r['slots'][0]['cpus'])
            self.assertFalse(tick(2806)['slots'])
            read.side_effect=lambda p:'boot' if p.name=='boot_id' else 'oom_kill 1'
            self.assertEqual(tick(2812)['balance']['mode'],'rollback')

class OomAttribution(unittest.TestCase):
    def test_kernel_evidence(self):
        import json,types
        import yun_pool_elastic as e
        from unittest.mock import patch
        group='/user.slice/user-1000.slice/user@1000.service/app.slice/'
        with patch.object(e.os,'getuid',return_value=1000,create=True),patch.object(e.subprocess,'run') as call:
            for message,scope in [('constraint=CONSTRAINT_NONE,','system'),('constraint=CONSTRAINT_MEMCG,oom_memcg='+group+'yun-fatigue-hq-worker.service,','gpu'),('constraint=CONSTRAINT_MEMCG,oom_memcg='+group+'yun-elastic-worker-123.service,','cpu')]:
                call.return_value=types.SimpleNamespace(stdout=json.dumps(dict(MESSAGE='oom-kill:'+message)))
                self.assertEqual(e.oom_scope(1,7,1),scope)
                self.assertEqual(e.oom_scope(1,7,2),'unknown')
                self.assertEqual(e.oom_scope(1,51,1),'unknown')

class WaitCredit(unittest.TestCase):
    def test_gap(self):
        from yun_pool_elastic import ready_order
        t=dict(job=3,task=0,name='abc',ready=True,state='waiting',ready_since=10)
        old=dict(observed_at=100,tasks=[t])
        new=dict(observed_at=200,tasks=[dict(t)])
        self.assertEqual(ready_order(new,old,201),{'3/0':110})
        self.assertEqual(ready_order(new,old,225),{})
        for change in [dict(ready=False),dict(name='xyz'),dict(state='running'),dict(requests=[1])]:
            self.assertEqual(ready_order(dict(new,tasks=[dict(t,**change)]),old,201),{})
