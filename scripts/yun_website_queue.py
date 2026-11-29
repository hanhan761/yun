"""Persistent local coordination only; server-side locks remain authoritative."""
import json, os, pathlib, sqlite3, time, uuid
from contextlib import closing

TERMINAL={'succeeded','failed','cancelled','timed_out','uncertain'}
ACTIVE={'claimed','preparing','activating','verifying'}

class QueueError(Exception): pass

class Queue:
    def __init__(self,path):
        self.path=pathlib.Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS releases (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
              resource TEXT NOT NULL, phase TEXT NOT NULL, created REAL NOT NULL,
              updated REAL NOT NULL, deadline REAL NOT NULL, owner TEXT,
              payload TEXT NOT NULL, result TEXT);
              CREATE INDEX IF NOT EXISTS releases_resource ON releases(resource,seq);''')
    def connect(self):
        c=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        c.row_factory=sqlite3.Row; c.execute('PRAGMA busy_timeout=10000'); return c
    def enqueue(self,resource,payload,wait_seconds=3600):
        if not resource or not 0<=wait_seconds<=172800: raise QueueError('invalid resource or wait')
        now=time.time(); ident=uuid.uuid4().hex
        with closing(self.connect()) as c:
            c.execute('INSERT INTO releases(id,resource,phase,created,updated,deadline,payload) VALUES(?,?,?,?,?,?,?)',
                      (ident,resource,'queued',now,now,now+wait_seconds,json.dumps(payload,ensure_ascii=False)))
        return ident
    def begin_build(self,ident):
        with closing(self.connect()) as c:
            cur=c.execute("UPDATE releases SET phase='building',updated=? WHERE id=? AND phase='queued'",(time.time(),ident))
            return cur.rowcount==1
    def finish_build(self,ident,ok):
        with closing(self.connect()) as c:
            cur=c.execute("UPDATE releases SET phase=?,updated=? WHERE id=? AND phase='building'",('queued' if ok else 'failed',time.time(),ident))
            if cur.rowcount!=1: raise QueueError('build is not active')
    def claim(self,ident,owner):
        now=time.time()
        with closing(self.connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                c.execute("UPDATE releases SET phase='timed_out',updated=? WHERE phase='queued' AND deadline<?",(now,now))
                row=c.execute('SELECT * FROM releases WHERE id=?',(ident,)).fetchone()
                if not row: raise QueueError('unknown release')
                if row['phase']!='queued': c.commit(); return False
                if now>row['deadline']:
                    c.execute("UPDATE releases SET phase='timed_out',updated=? WHERE id=?",(now,ident)); c.commit(); return False
                older=c.execute("SELECT 1 FROM releases WHERE resource=? AND seq<? AND phase IN ('queued','claimed','preparing','activating','verifying','uncertain') LIMIT 1",(row['resource'],row['seq'])).fetchone()
                other=c.execute("SELECT 1 FROM releases WHERE resource=? AND id<>? AND phase IN ('claimed','preparing','activating','verifying','uncertain') LIMIT 1",(row['resource'],ident)).fetchone()
                if older or other: c.commit(); return False
                c.execute("UPDATE releases SET phase='claimed',owner=?,updated=? WHERE id=?",(owner,now,ident)); c.commit(); return True
            except BaseException: c.rollback(); raise
    def transition(self,ident,owner,expected,next_phase,result=None):
        allowed={'claimed':{'preparing','failed','uncertain'},'preparing':{'activating','failed','uncertain'},'activating':{'verifying','failed','uncertain'},'verifying':{'succeeded','failed','uncertain'}}
        if next_phase not in allowed.get(expected,set()): raise QueueError('invalid phase transition')
        with closing(self.connect()) as c:
            cur=c.execute('UPDATE releases SET phase=?,result=?,updated=? WHERE id=? AND owner=? AND phase=?',
                          (next_phase,json.dumps(result) if result is not None else None,time.time(),ident,owner,expected))
            if cur.rowcount!=1: raise QueueError('owner or phase mismatch')
    def cancel(self,ident):
        with closing(self.connect()) as c:
            cur=c.execute("UPDATE releases SET phase='cancelled',updated=? WHERE id=? AND phase='queued'",(time.time(),ident))
            return cur.rowcount==1
    def mark_uncertain(self,ident):
        with closing(self.connect()) as c:
            cur=c.execute("UPDATE releases SET phase='uncertain',updated=? WHERE id=? AND phase IN ('claimed','preparing','activating','verifying')",(time.time(),ident))
            return cur.rowcount==1
    def resolve(self,ident,outcome):
        if outcome not in {'succeeded','failed'}: raise QueueError('invalid reconciliation outcome')
        with closing(self.connect()) as c:
            cur=c.execute("UPDATE releases SET phase=?,updated=? WHERE id=? AND phase='uncertain'",(outcome,time.time(),ident))
            return cur.rowcount==1
    def status(self,ident):
        with closing(self.connect()) as c:
            row=c.execute('SELECT * FROM releases WHERE id=?',(ident,)).fetchone()
            if not row: raise QueueError('unknown release')
            value=dict(row); value['payload']=json.loads(value['payload']); value['result']=json.loads(value['result']) if value['result'] else None
            value['ahead']=c.execute("SELECT count(*) FROM releases WHERE resource=? AND seq<? AND phase IN ('queued','claimed','preparing','activating','verifying','uncertain')",(row['resource'],row['seq'])).fetchone()[0]
            return value
