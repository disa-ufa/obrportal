"""Local HTTP-to-host publication spool. No Docker or host credentials in the API."""
import asyncio
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import time

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.config import settings
from app.models.competition_material import CompetitionMaterialVersion
from app.services import competition_package_finalization_preview as finalizer
from app.services import competition_package_policy as policy
from app.services.competition_workspace import fail


def configured():
    return (settings.material_dispatch_enabled and settings.environment in {'local','development','test'}
            and settings.competition_workspace_enabled)


def root():
    if not configured():
        fail(503, 'material.dispatch_unavailable')
    p = Path(settings.document_storage_dir) / '.material-dispatch'
    if not p.is_dir() or p.is_symlink():
        fail(503, 'material.dispatch_unavailable')
    return p


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',',':')).encode()


def seal(value):
    return {'payload':value, 'signature':hmac.new(settings.secret_key.encode(), canonical(value), hashlib.sha256).hexdigest()}


def load(path):
    try:
        if path.is_symlink() or path.stat().st_size > 65536:
            raise ValueError()
        value=json.loads(path.read_bytes())
        if not hmac.compare_digest(seal(value['payload'])['signature'],value['signature']):
            raise ValueError()
        return value['payload']
    except Exception:
        fail(503,'material.operation_unavailable')


def write(path,value):
    temp=path.with_name(path.name+'.tmp')
    with temp.open('xb') as f:
        f.write(canonical(seal(value))); f.flush(); os.fsync(f.fileno())
    os.replace(temp,path)
    fd=os.open(path.parent,os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def directory(operation):
    if not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',operation):
        fail(404,'material.operation_not_found')
    p=root()/operation
    if p.is_symlink(): fail(404,'material.operation_not_found')
    return p


@contextmanager
def claim(p):
    p.mkdir(mode=0o700,exist_ok=True)
    fd=os.open(p/'receive.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: fail(409,'material.operation_receiving')
        yield
    finally: os.close(fd)


async def receive_upload(w,request,filename,slot,expected,key):
    root()
    app=await w.own_application()
    if not app: fail(404,'application.not_found')
    operation=finalizer.operation_for(w.c.id,app.id,w.actor_id,key)
    p=directory(operation)
    try:
        size=int(request.headers['content-length'])
        content_type=policy.expected_content_type(slot,filename)
        rule=policy.validate_upload_metadata(slot=slot,filename=filename,size_bytes=size,declared_content_type=content_type)
    except (ValueError,KeyError): fail(422,'material.invalid_upload_metadata')
    if size<=0 or size>rule.max_bytes: fail(413,'material.file_too_large')
    # Local activation is explicit and the Workspace contract has already been checked.
    finalizer.FINALIZATION_ENABLED=policy.UPLOAD_ENABLED=True
    old=load(p/'request.json') if (p/'request.json').is_file() else None
    if old:
        if (old['filename'],old['slot'],old['expected_version'],old['size_bytes'])!=(filename,slot,expected,size):
            fail(409,'material.idempotency_conflict')
        await w.s.rollback()
    else:
        plan=await finalizer.preflight(w,slot=slot,filename=filename,size_bytes=size,
            declared_content_type=content_type,expected_version=expected,key=key)
        actor=w.actor_id; slug=w.c.slug
        await w.s.rollback()
    with claim(p):
        # Another receiver could have published the same operation before this lock.
        if (p/'request.json').is_file(): old=load(p/'request.json')
        digest=hashlib.sha256(); received=0
        part=p/'receiving'
        if part.exists(): part.unlink()  # Only an unclaimed, incomplete receive of this operation.
        try:
            with part.open('xb') as f:
                async with asyncio.timeout(120):
                    async for chunk in request.stream():
                        received+=len(chunk)
                        if received>size or received>rule.max_bytes: fail(413,'material.file_too_large')
                        digest.update(chunk)
                        await asyncio.to_thread(f.write,chunk)
                f.flush(); os.fsync(f.fileno())
            if received!=size: fail(400,'material.incomplete_upload')
            if old:
                if (digest.hexdigest()!=old['sha256'] or
                    (old['filename'],old['slot'],old['expected_version'],old['size_bytes'])!=(filename,slot,expected,size)):
                    fail(409,'material.idempotency_conflict')
            else:
                os.replace(part,p/'payload')
                write(p/'request.json',{'operation_id':operation,'actor_id':actor,'slug':slug,'key':key,
                    'expected_version':expected,'filename':filename,'slot':slot,'size_bytes':size,
                    'sha256':digest.hexdigest(),'declared_content_type':content_type,'plan':plan})
        finally:
            part.unlink(missing_ok=True)
    return await status(w,operation,owner_checked=True)


async def status(w,operation,owner_checked=False):
    p=directory(operation)
    if not (p/'request.json').is_file(): fail(404,'material.operation_not_found')
    job=load(p/'request.json')
    if job['slug']!=w.slug or job['actor_id']!=w.actor_id:
        fail(404,'material.operation_not_found')
    value=load(p/'status.json') if (p/'status.json').is_file() else {'state':'accepted'}
    result={'operation_id':operation,'state':value['state'], 'message':{
        'accepted':'Принято','processing':'Обработка','awaiting_confirmation':'Ожидание подтверждения',
        'published':'Опубликовано','error':'Ошибка обработки','review_required':'Требуется проверка',
    }.get(value['state'],'Требуется проверка')}
    if value.get('result'): result['result']=value['result']
    if value.get('code'): result['code']=value['code']
    if value['state']=='accepted' and value.get('code')=='material.intake_paused':
        result['message']='Приём заявок приостановлен. Файл сохранён.'
    return result


def open_file(path,size,checksum):
    # Open every directory without following links and stream the same verified fd.
    base=Path(settings.material_publication_dir)
    try:
        relative=path.relative_to(base)
        fd=os.open(base,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            for name in relative.parts[:-1]:
                nxt=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd); fd=nxt
            data_fd=os.open(relative.parts[-1],os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        finally: os.close(fd)
        stream=os.fdopen(data_fd,'rb')
        info=os.fstat(stream.fileno())
        import stat
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=size:
            stream.close(); fail(503,'material.integrity_failed')
        h=hashlib.sha256()
        for chunk in iter(lambda:stream.read(65536),b''): h.update(chunk)
        if h.hexdigest()!=checksum: stream.close(); fail(503,'material.integrity_failed')
        stream.seek(0)
        return stream
    except HTTPException: raise
    except (OSError,ValueError): fail(503,'material.content_unavailable')


async def content(w,vid,page=None):
    v=(await w.s.execute(select(CompetitionMaterialVersion).where(
        CompetitionMaterialVersion.id==vid,CompetitionMaterialVersion.competition_id==w.c.id))).scalar_one_or_none()
    if not v or v.technical_status!='ready': fail(404,'material.not_found')
    await w.require_material_version(v)  # Exact submitted version for expert-only access.
    if not v.validation_result or v.validation_result.get('policy')!=policy.POLICY_ID:
        return None
    from app.services.competition_package_objects import storage_key
    if v.storage_key!=storage_key(w.c.id,v.application_id,v.operation_id): fail(503,'material.integrity_failed')
    base=Path(settings.material_publication_dir)
    if page is None:
        path=base/'originals'/v.storage_key; size=v.size_bytes; checksum=v.sha256
        name=v.original_filename; media=v.detected_content_type
    else:
        if page<1: fail(404,'material.preview_not_found')
        binding=v.validation_result['preview']
        if binding.get('schema')==finalizer.ORIGINAL_ONLY_SCHEMA: fail(404,'material.preview_not_found')
        if binding['version_id']!=v.id: fail(503,'material.integrity_failed')
        manifest=base/'previews'/v.id/'manifest.json'
        try: size=manifest.stat().st_size
        except OSError: fail(503,'material.content_unavailable')
        if size>65536: fail(503,'material.integrity_failed')
        with await asyncio.to_thread(open_file,manifest,size,binding['manifest_sha256']) as f: data=json.load(f)
        rows=[x for x in data['pages'] if x['number']==page]
        if len(rows)!=1: fail(404,'material.preview_not_found')
        row=rows[0]; path=manifest.parent/('page-%03d.png'%page)
        size=row['size_bytes']; checksum=row['sha256']; name='preview-%d.png'%page; media='image/png'
    await w.s.rollback()
    stream=await asyncio.to_thread(open_file,path,size,checksum)
    def chunks():
        try: yield from iter(lambda:stream.read(65536),b'')
        finally: stream.close()
    from urllib.parse import quote
    return StreamingResponse(chunks(),media_type=media,headers={'Content-Disposition':
        "attachment; filename*=UTF-8''"+quote(name,safe=''),'Content-Length':str(size),
        'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'"})


async def upload(w,request,filename,slot,expected,key):
    from app.services.competition_package_submission import application_gate
    app=await w.own_application()
    if not app: fail(404,'application.not_found')
    with application_gate(app.id):
        return await receive_upload(w,request,filename,slot,expected,key)
