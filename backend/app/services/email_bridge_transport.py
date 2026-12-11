"""Fail-closed producer for the existing host mail-bridge protocol."""
import base64,json,os,time,uuid
from pathlib import Path
from email.utils import getaddresses

def permitted_external_message(message, settings):
    allowed = {x.strip().lower() for x in settings.email_external_recipient_allowlist.split(",") if x.strip()}
    targets = getaddresses(message.get_all("To", []))
    if not settings.email_external_delivery_enabled or len(allowed) != 1:
        return False
    if len(targets) != 1 or message.get_all("Cc") or message.get_all("Bcc"):
        return False
    address = targets[0][1].lower()
    if address.rsplit("@",1)[-1] in {"example.com","example.org","example.net"}:
        return False
    return address in allowed

def queue_external_message(message, settings):
    if not permitted_external_message(message, settings):
        return False,"external_recipient_not_authorized"
    queue = Path(settings.email_bridge_queue_dir)
    if (queue.name != "reg3d2-" + settings.email_bridge_generation
            or not queue.is_dir() or queue.is_symlink() or len(settings.email_bridge_generation) != 32):
        return False,"bridge_generation_not_ready"
    marker = queue/"worker.alive"
    if not marker.is_file() or time.time()-marker.stat().st_mtime>3:
        return False,"bridge_worker_unavailable"
    key=uuid.uuid4().hex;pending=queue/(key+".request");result=queue/(key+".result");temporary=queue/(key+".tmp")
    deadline=time.time()+min(max(settings.smtp_timeout_seconds,5),20)
    data={"generation":settings.email_bridge_generation,"deadline":deadline,"message":base64.b64encode(message.as_bytes()).decode("ascii")}
    try:
        with temporary.open("x",encoding="utf-8") as f:json.dump(data,f)
        os.replace(temporary,pending)
        while time.time()<deadline:
            if result.is_file():
                reply=json.loads(result.read_text(encoding="utf-8"));result.unlink()
                return (True,None) if reply.get("sent") is True and reply.get("smtp_accepted") is True else (False,"bridge_delivery_failed")
            time.sleep(.1)
        # Never retry automatically after ambiguous SMTP acceptance.
        return False,"bridge_delivery_timeout"
    except Exception:
        return False,"bridge_transport_failed"
    finally:
        pending.unlink(missing_ok=True);temporary.unlink(missing_ok=True)
