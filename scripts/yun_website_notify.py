"""Stable endnote event outbox. Keys are supplied in memory, never persisted."""
import sqlite3, time, uuid
from contextlib import closing

EVENTS={'queued','started','succeeded','failed','cancelled'}
class Outbox:
    def __init__(self,path):
        self.path=str(path)
        with closing(sqlite3.connect(self.path)) as c:
            c.execute('CREATE TABLE IF NOT EXISTS events (job TEXT, task TEXT, kind TEXT, event_id TEXT, state TEXT, updated REAL, PRIMARY KEY(job,kind))'); c.commit()
    def send(self,client,job,task,task_key,kind):
        if kind not in EVENTS or not task_key: raise ValueError('invalid notification event')
        with closing(sqlite3.connect(self.path)) as c:
            c.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)',(job,task,kind,uuid.uuid4().hex,'pending',time.time())); c.commit()
            row=c.execute('SELECT task,event_id,state FROM events WHERE job=? AND kind=?',(job,kind)).fetchone()
            if row[0]!=task: raise ValueError('notification task identity changed')
            if row[2]=='accepted': return True
            try:
                client.request('/v1/tasks/'+task+'/events',{'event_id':row[1],'type':kind,'metrics':{},'message':''},key=task_key,retries=3)
            except Exception:
                return False
            c.execute("UPDATE events SET state='accepted',updated=? WHERE job=? AND kind=?",(time.time(),job,kind)); c.commit(); return True
    def status(self,job):
        with closing(sqlite3.connect(self.path)) as c:
            return [{'task':r[0],'kind':r[1],'state':r[2]} for r in c.execute('SELECT task,kind,state FROM events WHERE job=? ORDER BY updated',(job,))]
