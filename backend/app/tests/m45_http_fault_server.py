"""Disposable HTTP fault server only; not an application entrypoint."""
from contextvars import ContextVar
from pathlib import Path
from uuid import UUID
import os,json
from sqlalchemy import event
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.main import app
from app.api.v1 import mintrud_protocol_drafts as api
from app.services import mintrud_scan_resources as resources

fault=ContextVar('fault',default='')
unlinked=ContextVar('unlinked',default=False)
real_open,real_unlink,real_fsync,real_uuid=Path.open,Path.unlink,os.fsync,api.uuid4

@app.middleware('http')
async def inject(request,call_next):
 mode=request.headers.get('x-m45-fault','legacy_unknown' if request.headers.get('x-m45-commit-uncertain') else '')
 token=fault.set(mode);u=unlinked.set(False)
 try:
  if mode in ('manifest_collision','scan_collision'):
   pid=request.url.path.split('/')[-2]
   path=Path('/private/mintrud/signed-protocol-scans',pid,UUID(int=42).hex+'.pdf'+('.pending.json' if mode=='manifest_collision' else ''))
   path.parent.mkdir(parents=True,exist_ok=True)
   with real_open(path,'xb') as f:f.write(b'FOREIGN-'+mode.encode())
  return await call_next(request)
 finally:fault.reset(token);unlinked.reset(u)

api.uuid4=lambda: UUID(int=42) if fault.get() in ('manifest_collision','scan_collision') else real_uuid()

class PartialWriter:
 def __init__(self,handle):self.handle=handle
 def __enter__(self):return self
 def __exit__(self,*args):return self.handle.__exit__(*args)
 def __getattr__(self,name):return getattr(self.handle,name)
 def write(self,content):
  self.handle.write(content[:len(content)//2]);self.handle.flush()
  raise OSError('synthetic partial write')

def open_fault(path,*args,**kwargs):
 handle=real_open(path,*args,**kwargs)
 if args and args[0]=='xb' and str(path).endswith('.pdf') and fault.get() in ('write','write_unlink'):
  return PartialWriter(handle)
 return handle
Path.open=open_fault

def unlink_fault(path,*args,**kwargs):
 if str(path).endswith('.pdf'):
  if fault.get() in ('write_unlink','fsync_unlink'):raise OSError('synthetic unlink failure')
  result=real_unlink(path,*args,**kwargs);unlinked.set(True);return result
 return real_unlink(path,*args,**kwargs)
Path.unlink=unlink_fault

def fsync_fault(fd):
 path=os.readlink('/proc/self/fd/'+str(fd))
 if path.endswith('.pdf') and fault.get() in ('scan_fsync','fsync_unlink','unlink_fsync'):
  raise OSError('synthetic scan fsync failure')
 if unlinked.get() and fault.get()=='unlink_fsync':raise OSError('synthetic directory fsync failure')
 return real_fsync(fd)
os.fsync=fsync_fault

original_rollback=resources.ScanAttempt.rollback_files
def capture_cleanup(self):
 result=original_rollback(self)
 with real_open(Path('/harness/fault-states.jsonl'),'a') as f:
  f.write(json.dumps({'mode':fault.get(),'attempt':self.data['upload_attempt_id'],'result':result,'states':self.states()})+'\n')
 return result
resources.ScanAttempt.rollback_files=capture_cleanup

@event.listens_for(Session,'before_commit')
def unknown_commit(session):
 if fault.get()=='commit_unknown':raise OSError('synthetic unconfirmed commit')

@event.listens_for(Session,'after_commit')
def lost_commit_ack(session):
 if fault.get()=='post_integrity':raise IntegrityError('synthetic',{},Exception('synthetic postcommit'))
 if fault.get() in ('post_os','legacy_unknown'):raise OSError('synthetic postcommit')

original_detail=api._detail
async def detail_fault(*args,**kwargs):
 if fault.get()=='response_read':raise OSError('synthetic readback failure')
 return await original_detail(*args,**kwargs)
api._detail=detail_fault
