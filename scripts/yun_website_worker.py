"""Continue an explicitly authorized queued release without a visible console."""
import json,pathlib,sys
from yun_website import execute, STATE
from yun_website_queue import Queue
root=pathlib.Path(sys.argv[1]); path=pathlib.Path(sys.argv[2]); state=json.loads(path.read_text(encoding='utf-8'))
sys.exit(execute(root,state['plan'],state,path,sys.argv[5]=='1',int(sys.argv[3]),int(sys.argv[4]),Queue(STATE/'queue.sqlite')))
