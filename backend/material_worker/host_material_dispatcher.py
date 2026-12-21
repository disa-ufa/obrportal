"""One host process, signed private spool, credentials from CurrentUser DPAPI."""
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from types import SimpleNamespace


def run_bounded(arguments, data, timeout=600, limit=262144):
    if len(data)>262144: raise RuntimeError('input_limit')
    process=subprocess.Popen(arguments,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW)
    failed=threading.Event(); output=[bytearray(),bytearray()]
    def read(stream,index):
        try:
            while True:
                block=stream.read(8192)
                if not block: break
                if len(output[index])+len(block)>limit:
                    failed.set(); break
                output[index].extend(block)
        finally: stream.close()
    def send():
        try: process.stdin.write(data); process.stdin.close()
        except (OSError,ValueError): failed.set()
    readers=[threading.Thread(target=read,args=(stream,index),daemon=True)
        for index,stream in enumerate([process.stdout,process.stderr])]
    sender=threading.Thread(target=send,daemon=True)
    for thread in readers+[sender]: thread.start()
    deadline=time.monotonic()+timeout
    while process.poll() is None and not failed.is_set() and time.monotonic()<deadline:
        failed.wait(.1)
    if failed.is_set() or process.poll() is None:
        subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW)
        process.wait(timeout=10)
        raise RuntimeError('bounded_process_incomplete')
    for thread in readers+[sender]: thread.join(timeout=3)
    if failed.is_set() or any(thread.is_alive() for thread in readers+[sender]):
        raise RuntimeError('bounded_process_incomplete')
    return SimpleNamespace(returncode=process.returncode,stdout=bytes(output[0]),stderr=bytes(output[1]))


def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()


def decrypt(path):
    class Blob(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    raw=Path(path).read_bytes(); buf=ctypes.create_string_buffer(raw)
    incoming=Blob(len(raw),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte))); outgoing=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    crypt.CryptUnprotectData.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    if not crypt.CryptUnprotectData(ctypes.byref(incoming),None,None,None,None,1,ctypes.byref(outgoing)):
        raise RuntimeError('protected_configuration_unavailable')
    try: return json.loads(ctypes.string_at(outgoing.data,outgoing.size))
    finally:
        free=ctypes.WinDLL('kernel32').LocalFree; free.argtypes=[ctypes.c_void_p]; free(outgoing.data)


def deferred_result(value):
    return value['state']=='awaiting_confirmation' or (
        value['state']=='accepted' and value.get('code')=='material.intake_paused'
    )


def main():
    config=decrypt(sys.argv[1]); spool=Path(config['spool']); key=config['signing_key'].encode()
    docker=r'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
    label='obrportal.localjobroot='+Path(config['jobs_root']).name
    def containers():
        p=run_bounded([docker,'--context','desktop-linux','ps','-aq','--no-trunc','--filter','label='+label],b'',15)
        if p.returncode: raise RuntimeError('container_inventory_failed')
        result=set(p.stdout.decode('ascii').split())
        if any(not re.fullmatch('[a-f0-9]{64}',x) for x in result): raise RuntimeError('container_inventory_invalid')
        return result
    def sealed(value):
        return {'payload':value,'signature':hmac.new(key,canonical(value),hashlib.sha256).hexdigest()}
    def write(path,value):
        temp=path.with_name(path.name+'.host.tmp')
        with temp.open('wb') as f: f.write(canonical(sealed(value))); f.flush(); os.fsync(f.fileno())
        os.replace(temp,path)
    lock=(spool/'dispatcher.lock').open('a+b'); lock.write(b'0'); lock.flush(); lock.seek(0)
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    while True:
        (spool/'worker.alive').touch()
        for directory in sorted(spool.iterdir()):
            if not directory.is_dir() or directory.is_symlink() or not re.fullmatch(r'[0-9a-f-]{36}',directory.name): continue
            manifest=directory/'request.json'; status=directory/'status.json'
            if not manifest.is_file() or manifest.stat().st_size>65536: continue
            before=None
            try:
                envelope=json.loads(manifest.read_bytes()); job=envelope['payload']
                if not hmac.compare_digest(sealed(job)['signature'],envelope['signature']): continue
                if job['operation_id']!=directory.name: continue
                if status.exists():
                    previous=json.loads(status.read_bytes())['payload']; state=previous['state']
                    if state in {'published','error','review_required'}: continue
                    if deferred_result(previous) and previous.get('next_check',0)>time.time(): continue
                before=containers()
                write(status,{'state':'processing'})
                payload={'runtime':config['runtime'],'workspace_marker':config['workspace_marker'],
                    'jobs_root':config['jobs_root'],'job':job,'payload_path':str(directory/'payload')}
                # The PS wrapper reuses the bounded Docker launcher. Output has a fixed result marker.
                process=run_bounded([config['pwsh'],'-NoProfile','-File',config['wrapper']],canonical(payload))
                records=[line for line in process.stdout.decode('utf-8-sig',errors='replace').splitlines() if line.startswith('DISPATCH_RESULT=')]
                if process.returncode or len(process.stdout)>262144 or len(records)!=1:
                    result={'state':'review_required','code':'material.operation_incomplete'}
                else: result=json.loads(records[0].split('=',1)[1])
                if deferred_result(result): result['next_check']=time.time()+60
                write(status,result)
            except Exception:
                # The single worker owns this private root. Preserve any pre-existing
                # unresolved containers, remove only IDs created during this invocation.
                try:
                    for ident in (containers()-before if before is not None else set()):
                        run_bounded([docker,'--context','desktop-linux','rm','-f',ident],b'',20)
                except Exception: pass
                write(status,{'state':'review_required','code':'material.operation_incomplete'})
        time.sleep(1)


if __name__=='__main__':
    main()
