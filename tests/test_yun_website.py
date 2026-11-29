import importlib.util, json, os, pathlib, subprocess, sys, tempfile, unittest
from unittest import mock

FILE=pathlib.Path(__file__).resolve().parents[1]/'scripts'/'yun_website.py'
spec=importlib.util.spec_from_file_location('yun_website',FILE); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

class WebsiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=pathlib.Path(self.tmp.name); self.addCleanup(self.tmp.cleanup)
        def git(*a): subprocess.run(['git','-C',str(self.root),*a],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
        git('init'); git('config','user.email','example@example.invalid'); git('config','user.name','Test')
        (self.root/'frontend').mkdir(); (self.root/'frontend'/'page.txt').write_text('old')
        (self.root/'backend.py').write_text('old'); git('add','.'); git('commit','-m','base')
        self.base=subprocess.check_output(['git','-C',str(self.root),'rev-parse','HEAD'],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0).decode().strip()
        cmd=[sys.executable,'-c','pass']
        self.config={'version':1,'project':'demo','target':'host','base_revision':self.base,'probe':cmd,'readiness':cmd,'paths':{'static':{'patterns':['frontend/*'],'prepare':cmd,'activate':cmd,'verify':cmd,'rollback':cmd},'full':{'prepare':cmd,'activate':cmd,'verify':cmd,'rollback':cmd}}}
        (self.root/'.gitignore').write_text('.yun-publish.json\n.gitignore\nstate.json\n')
        self.save()
    def save(self): (self.root/'.yun-publish.json').write_text(json.dumps(self.config))
    def run_job(self, side):
        c,p=mod.plan(self.root); state={'id':'a'*32,'state':'created'}; f=self.root/'state.json'
        with mock.patch.object(mod,'command',side_effect=side),mock.patch.object(mod,'verify_registered_target'),mock.patch.object(mod.time,'sleep'):
            rc=mod.execute(self.root,p,state,f,False,20,1)
        return rc,state
    def test_classifies_tracked_untracked_and_mixed(self):
        (self.root/'frontend'/'page.txt').write_text('changed')
        self.assertEqual(mod.plan(self.root)[1]['path'],'static')
        (self.root/'new.py').write_text('new')
        self.assertEqual(mod.plan(self.root)[1]['path'],'full')
        self.assertIn('new.py',mod.plan(self.root)[1]['changed_files'])
    def test_ambiguous_patterns_use_full(self):
        self.config['paths']['other']=dict(self.config['paths']['static']); self.save()
        (self.root/'frontend'/'page.txt').write_text('changed')
        self.assertEqual(mod.plan(self.root)[1]['path'],'full')
    def test_waits_only_on_busy_and_activates_once(self):
        (self.root/'frontend'/'page.txt').write_text('changed'); calls=[]
        def call(root,cmd,timeout):
            calls.append(cmd)
            return 75 if len(calls) in (2,3) else 0
        rc,state=self.run_job(call)
        self.assertEqual(rc,0); self.assertEqual(state['state'],'succeeded'); self.assertEqual(len(calls),7)
    def test_unknown_readiness_stops_before_mutation(self):
        (self.root/'frontend'/'page.txt').write_text('changed'); calls=[]
        def call(root,cmd,timeout): calls.append(cmd); return 1 if len(calls)==2 else 0
        rc,state=self.run_job(call)
        self.assertEqual(rc,1); self.assertEqual(state['state'],'failed'); self.assertEqual(len(calls),2)
    def test_detects_source_change_before_activate(self):
        (self.root/'frontend'/'page.txt').write_text('changed'); calls=[]
        def call(root,cmd,timeout):
            calls.append(cmd)
            if len(calls)==3: (self.root/'frontend'/'page.txt').write_text('changed again')
            return 0
        rc,state=self.run_job(call)
        self.assertEqual(rc,1); self.assertEqual(len(calls),3); self.assertIn('changed before activation',state['error'])
    def test_endnote_tracks_queue_start_and_success(self):
        (self.root/'frontend'/'page.txt').write_text('changed')
        c,p=mod.plan(self.root); state={'id':'a'*32,'state':'created'}; f=self.root/'state.json'
        exp=mock.Mock(); exp.task={'id':'task-123','task_key':'fake'}; exp.thread=None
        with mock.patch.object(mod,'command',return_value=0),mock.patch.object(mod,'verify_registered_target'),mock.patch.object(mod,'notifier',return_value=exp),mock.patch.object(mod,'event') as ev:
            rc=mod.execute(self.root,p,state,f,True,20,1)
        self.assertEqual(rc,0)
        self.assertEqual([x.args[1] for x in ev.call_args_list],['queued','started','succeeded'])
        self.assertEqual(state['endnote_task_id'],'task-123')
    def test_real_commands_retry_readiness_then_run_once(self):
        (self.root/'frontend'/'page.txt').write_text('changed')
        (self.root/'.gitignore').write_text('.yun-publish.json\n.gitignore\nstate.json\nqueue-counter\nsteps\n')
        ready="from pathlib import Path; p=Path('queue-counter'); n=int(p.read_text()) if p.exists() else 0; p.write_text(str(n+1)); raise SystemExit(75 if n<1 else 0)"
        self.config['readiness']=[sys.executable,'-c',ready]
        for name in ('prepare','activate','verify'):
            self.config['paths']['static'][name]=[sys.executable,'-c',"from pathlib import Path; p=Path('steps'); p.write_text((p.read_text() if p.exists() else '')+"+repr(name+'\n')+")"]
        self.save(); c,p=mod.plan(self.root); state={'id':'a'*32}; f=self.root/'state.json'
        with mock.patch.object(mod,'verify_registered_target'),mock.patch.object(mod.time,'sleep'):
            rc=mod.execute(self.root,p,state,f,False,20,1)
        self.assertEqual(rc,0); self.assertEqual((self.root/'queue-counter').read_text(),'2')
        self.assertEqual((self.root/'steps').read_text().splitlines(),['prepare','activate','verify'])
    def test_notification_failure_does_not_stop_release(self):
        (self.root/'frontend'/'page.txt').write_text('changed'); c,p=mod.plan(self.root); state={'id':'a'*32}; f=self.root/'state.json'
        with mock.patch.object(mod,'verify_registered_target'),mock.patch.object(mod,'command',return_value=0),mock.patch.object(mod,'notifier',side_effect=RuntimeError('private')):
            self.assertEqual(mod.execute(self.root,p,state,f,True,20,1),0)
        self.assertEqual(state['state'],'succeeded'); self.assertNotIn('private',json.dumps(state))
    def test_rejects_nul_in_command(self):
        with self.assertRaises(mod.Error): mod.validate_cmd(['echo','bad\x00value'],'probe')
    def test_rejects_subdirectory_as_project_root(self):
        with self.assertRaises(mod.Error): mod.fingerprint(self.root/'frontend',self.base)
    def test_target_mismatch_prevents_release(self):
        for action,extra in [('deploy',['--confirm-target','wrong']),('rollback',['--confirm-target','wrong','--path','static'])]:
            with mock.patch.object(sys,'argv',['yun_website.py',action,str(self.root),*extra]):
                with self.assertRaises(mod.Error): mod.main()
    def test_release_executes_through_fifo_queue(self):
        sys.path.insert(0,str(FILE.parent)); from yun_website_queue import Queue
        (self.root/'frontend'/'page.txt').write_text('changed')
        c,p=mod.plan(self.root)
        with tempfile.TemporaryDirectory() as d:
            q=Queue(pathlib.Path(d)/'queue.db'); ident=q.enqueue('host',{}); state={'id':ident}; f=pathlib.Path(d)/'state.json'
            with mock.patch.object(mod,'command',return_value=0),mock.patch.object(mod,'verify_registered_target'):
                rc=mod.execute(self.root,p,state,f,False,20,1,q)
            self.assertEqual(rc,0); self.assertEqual(q.status(ident)['phase'],'succeeded')
    def test_cancelled_queue_does_not_start_preparation(self):
        sys.path.insert(0,str(FILE.parent)); from yun_website_queue import Queue
        (self.root/'frontend'/'page.txt').write_text('changed'); _,p=mod.plan(self.root)
        with tempfile.TemporaryDirectory() as d:
            q=Queue(pathlib.Path(d)/'queue.db'); ident=q.enqueue('host',{}); q.cancel(ident); state={'id':ident}; calls=[]
            def call(*args): calls.append(1); return 0
            with mock.patch.object(mod,'command',side_effect=call),mock.patch.object(mod,'verify_registered_target'):
                rc=mod.execute(self.root,p,state,pathlib.Path(d)/'state.json',False,20,1,q)
            self.assertEqual(rc,1); self.assertEqual(state['state'],'cancelled'); self.assertEqual(len(calls),1)
    def test_ambiguous_activation_keeps_queue_blocked(self):
        sys.path.insert(0,str(FILE.parent)); from yun_website_queue import Queue
        (self.root/'frontend'/'page.txt').write_text('changed'); _,p=mod.plan(self.root)
        with tempfile.TemporaryDirectory() as d:
            q=Queue(pathlib.Path(d)/'queue.db'); ident=q.enqueue('host',{}); later=q.enqueue('host',{}); state={'id':ident}; count=[]
            def call(*args): count.append(1); return 1 if len(count)==4 else 0
            with mock.patch.object(mod,'command',side_effect=call),mock.patch.object(mod,'verify_registered_target'):
                rc=mod.execute(self.root,p,state,pathlib.Path(d)/'state.json',False,20,1,q)
            self.assertEqual(rc,1); self.assertEqual(state['state'],'uncertain'); self.assertFalse(q.claim(later,'next'))
    def test_main_deploy_uses_selected_path_and_queue(self):
        (self.root/'frontend'/'page.txt').write_text('changed')
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(mod,'STATE',pathlib.Path(d)),mock.patch.object(mod,'command',return_value=0),mock.patch.object(mod,'verify_registered_target'),mock.patch.object(sys,'argv',['yun_website.py','deploy',str(self.root),'--confirm-target','host','--path','static']):
                self.assertEqual(mod.main(),0)
            sys.path.insert(0,str(FILE.parent)); from yun_website_queue import Queue
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(pathlib.Path(d)/'queue.sqlite')) as c: rows=c.execute('select phase,payload from releases').fetchall()
            self.assertEqual(rows[0][0],'succeeded'); self.assertEqual(json.loads(rows[0][1])['path'],'static')
    def test_minimal_config_and_explicit_light_path(self):
        command=[sys.executable,'-c','pass']
        self.config={'version':1,'project':'demo','target':'host','paths':{'light':{'activate':command},'heavy':{'activate':command}}}; self.save()
        _,p=mod.plan(self.root,'light'); self.assertEqual(p['path'],'light')
    def test_activation_failure_is_not_retried(self):
        (self.root/'frontend'/'page.txt').write_text('changed'); calls=[]
        def call(root,cmd,timeout): calls.append(cmd); return 1 if len(calls)==4 else 0
        rc,state=self.run_job(call)
        self.assertEqual(rc,1); self.assertEqual(len(calls),4); self.assertIn('activate failed',state['error'])

if __name__=='__main__': unittest.main()
