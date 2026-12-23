"""Linux host spool boundary, not a publication executor or a runnable daemon.

An integration must supply the already-qualified processing/publication adapter.
Never use the present Windows queue with this core. No environment/DB access,
no commands, no credential acquisition, no automatic retry of uncertain writes.
"""
import contextlib
import fcntl
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import stat
import tempfile
import time
import uuid

LIMIT = 65536
RECHECK = 60
REQUEST = frozenset(("operation_id", "actor_id", "slug", "key", "expected_version",
                     "filename", "slot", "size_bytes", "sha256", "declared_content_type", "plan"))
PLAN = frozenset(("competition_id", "application_id", "material_id", "version_id",
                  "actor_id", "application_version", "operation_id", "slot", "max_bytes",
                  "policy_id", "policy_sha256"))
TERMINAL = frozenset(("published", "error", "review_required"))
STATES = TERMINAL | {"accepted", "processing", "awaiting_confirmation"}
HEX64 = re.compile(r"[0-9a-f]{64}")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
FLAGS = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


class BoundaryError(ValueError):
    """Fixed code only: no user data or secrets."""


def need(ok, code):
    if not ok:
        raise BoundaryError(code)


def canonical(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def unique(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, "duplicate_key")
        result[key] = value
    return result


def reject_constant(_):
    raise BoundaryError("invalid_constant")


def seal(payload, key):
    return {"payload": payload, "signature": hmac.new(
        key, canonical(payload), hashlib.sha256).hexdigest()}


def verified(raw, key):
    need(0 < len(raw) <= LIMIT, "record_size")
    try:
        envelope = json.loads(raw, object_pairs_hook=unique, parse_constant=reject_constant)
        need(isinstance(envelope, dict) and set(envelope) == {"payload", "signature"}, "envelope")
        payload, digest = envelope["payload"], envelope["signature"]
        need(isinstance(payload, dict) and isinstance(digest, str) and HEX64.fullmatch(digest),
             "signature_format")
        need(hmac.compare_digest(seal(payload, key)["signature"], digest), "signature")
        return payload
    except (ValueError, TypeError, RecursionError, UnicodeError) as exc:
        if isinstance(exc, BoundaryError):
            raise
        raise BoundaryError("record_invalid") from None


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def validate_job(job, operation, policy, policy_fingerprint):
    need(set(job) == REQUEST and isinstance(job["plan"], dict)
         and set(job["plan"]) == PLAN, "request_fields")
    plan = job["plan"]
    for field in ("competition_id", "application_id", "material_id", "version_id",
                  "actor_id", "operation_id"):
        need(matches(UUID, plan[field]), "plan_identity")
    need(job["operation_id"] == plan["operation_id"] == operation
         and job["actor_id"] == plan["actor_id"] and job["slug"] == policy.COMPETITION_SLUG
         and plan["policy_id"] == policy.POLICY_ID and job["slot"] == plan["slot"],
         "request_binding")
    need(isinstance(job["key"], str) and re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", job["key"]),
         "idempotency_key")
    derived = str(uuid.uuid5(uuid.NAMESPACE_URL, ":".join((
        policy.POLICY_ID, plan["competition_id"], plan["application_id"],
        job["actor_id"], job["key"]))))
    version = str(uuid.uuid5(uuid.NAMESPACE_URL, policy.POLICY_ID + ":version:" + operation))
    need(derived == operation and version == plan["version_id"], "derived_identity")
    need(type(job["expected_version"]) is int and job["expected_version"] >= 1
         and type(plan["application_version"]) is int
         and job["expected_version"] == plan["application_version"], "version")
    need(matches(HEX64, job["sha256"]) and plan["policy_sha256"] == policy_fingerprint, "digest")
    try:
        rule = policy.validate_upload_metadata(
            slot=job["slot"], filename=job["filename"], size_bytes=job["size_bytes"],
            declared_content_type=job["declared_content_type"])
        need(type(plan["max_bytes"]) is int and rule.max_bytes == plan["max_bytes"],
             "policy_limit")
    except (ValueError, TypeError):
        raise BoundaryError("metadata") from None
    # The caller binds the exact active policy fingerprint and redoes DB preflight.
    # This boundary never toggles the mutable UPLOAD_ENABLED flag.


@contextlib.contextmanager
def directory(parent, name):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | FLAGS, dir_fd=parent)
    try:
        info = os.fstat(fd)
        need(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o007, "directory_permissions")
        yield fd
    finally:
        os.close(fd)


@contextlib.contextmanager
def regular(parent, name):
    fd = os.open(name, os.O_RDONLY | FLAGS, dir_fd=parent)
    try:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "record_type")
        yield fd, info
    finally:
        os.close(fd)


def read(parent, name, key):
    with regular(parent, name) as (fd, info):
        need(0 < info.st_size <= LIMIT, "record_size")
        with os.fdopen(os.dup(fd), "rb") as stream:
            raw = stream.read(LIMIT + 1)
        need(len(raw) == info.st_size, "record_changed")
        return verified(raw, key)


def write(parent, name, payload, key):
    raw = canonical(seal(payload, key))
    need(0 < len(raw) <= LIMIT, "status_size")
    temp = ".dispatch-" + secrets.token_hex(16)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FLAGS, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    finally:
        try:
            os.unlink(temp, dir_fd=parent)
        except FileNotFoundError:
            pass


@contextlib.contextmanager
def exclusive(root):
    fd = os.open("dispatcher.lock", os.O_RDWR | os.O_CREAT | FLAGS, 0o600, dir_fd=root)
    try:
        st = os.fstat(fd)
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and not st.st_mode & 0o077,
             "lock_file")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def payload_copy(parent, job, staging_dir):
    """Snapshot the *same* verified descriptor into an unlinked temporary file."""
    with regular(parent, "payload") as (fd, info):
        need(info.st_size == job["size_bytes"], "payload_size")
        with tempfile.TemporaryFile(dir=staging_dir) as copy:
            digest, total = hashlib.sha256(), 0
            while True:
                block = os.read(fd, 1024 * 1024)
                if not block:
                    break
                total += len(block)
                need(total <= job["size_bytes"], "payload_size")
                digest.update(block)
                copy.write(block)
            need(total == job["size_bytes"] and digest.hexdigest() == job["sha256"],
                 "payload_digest")
            copy.flush()
            copy.seek(0)
            yield copy


def checked_result(value, phase):
    need(isinstance(value, dict) and value.get("state") in
         {"accepted", "published", "error", "awaiting_confirmation", "review_required"}, "adapter_state")
    state = value["state"]
    if state == "accepted":
        need(phase == "execute" and value == {"state": "accepted", "code": "material.intake_paused"},
             "adapter_pause")
    elif state == "published":
        need(set(value) == {"state", "result"} and isinstance(value["result"], dict)
             and bool(value["result"]), "adapter_receipt")
    elif state == "error":
        need(phase == "execute" and set(value) == {"state", "code"}
             and value["code"] in ("material.processing_failed", "material.pdf_structure_warning",
                                   "material.scan_timeout"),
             "adapter_error")
    else:
        need(set(value) == {"state"}, "adapter_fields")
    need(len(canonical(value)) <= LIMIT // 2, "adapter_result_size")
    return value


def validate_status(previous, operation, binding):
    need(previous.get("operation_id") == operation
         and previous.get("request_sha256") == binding and previous.get("state") in STATES,
         "status_binding")
    state = previous["state"]
    keys = set(previous) - {"operation_id", "request_sha256"}
    expected = {"state"}
    if state in {"accepted", "awaiting_confirmation"}:
        expected.add("next_check")
        if state == "accepted":
            expected.add("code")
            need(previous.get("code") == "material.intake_paused", "status_pause")
        tick = previous.get("next_check")
        need(type(tick) in (float, int) and math.isfinite(tick) and tick >= 0, "status_clock")
    elif state == "published":
        expected.add("result")
        need(isinstance(previous.get("result"), dict) and bool(previous["result"]), "status_result")
    elif state in {"error", "review_required"}:
        expected.add("code")
        need(previous.get("code") in ("material.processing_failed", "material.operation_incomplete",
                                      "material.pdf_structure_warning", "material.scan_timeout"),
             "status_code")
    need(keys == expected, "status_fields")


def handle(parent, operation, key, policy, policy_fingerprint, adapter, staging_dir, now):
    job = read(parent, "request.json", key)
    validate_job(job, operation, policy, policy_fingerprint)
    binding = hashlib.sha256(canonical(job)).hexdigest()

    def status(value):
        write(parent, "status.json", {**value, "operation_id": operation,
                                      "request_sha256": binding}, key)

    try:
        previous = read(parent, "status.json", key)
    except FileNotFoundError:
        previous = None
    phase = "execute"
    if previous is not None:
        validate_status(previous, operation, binding)
        state = previous["state"]
        if state in TERMINAL:
            return "terminal"
        if state == "processing":
            # Crash may have happened after commit: never replay a write.
            status({"state": "review_required", "code": "material.operation_incomplete"})
            return "review_required"
        if previous["next_check"] > now:
            return "deferred"
        # A known pre-promotion pause is retryable; an uncertain commit is not.
        phase = "execute" if state == "accepted" else "reconcile"

    try:
        if phase == "execute":
            with payload_copy(parent, job, staging_dir) as content:
                status({"state": "processing"})
                result = checked_result(adapter("execute", job, content), phase)
        else:
            # Reconciliation must be read-only; the future adapter must enforce it.
            # No payload is passed and no execute fallback is possible.
            result = checked_result(adapter("reconcile", job, None), phase)
        if result["state"] in {"accepted", "awaiting_confirmation"}:
            result = {**result, "next_check": now + RECHECK}
        elif result["state"] == "review_required":
            result = {**result, "code": "material.operation_incomplete"}
    except Exception:
        result = {"state": "review_required", "code": "material.operation_incomplete"}
    status(result)
    return result["state"]


def run_once(spool, staging_dir, key, policy, policy_fingerprint, adapter, *,
             clock=time.time, max_active=None):
    """Run one pass exclusively. Returns counters only; no identifying information.

    Caller must provision a separate private spool and private staging directory.
    The adapter is trusted code, NOT a user-controlled command. No CLI is provided.
    """
    need(isinstance(key, bytes) and len(key) >= 32, "signing_key")
    need(callable(adapter), "adapter_required")
    need(matches(HEX64, policy_fingerprint), "policy_fingerprint")
    need(max_active is None or (type(max_active) is int and max_active > 0),
         "active_limit")
    counters = {}
    active = 0
    with directory(None, os.fspath(spool)) as root, directory(None, os.fspath(staging_dir)) as staging:
        meta = os.fstat(staging)
        need(meta.st_uid == os.geteuid() and not meta.st_mode & 0o077
             and not os.path.samefile(spool, staging_dir), "private_staging")
        # A stable descriptor, not a potentially replaced staging pathname.
        private = f"/proc/self/fd/{staging}"
        with exclusive(root):
            for operation in sorted(os.listdir(root)):
                if not matches(UUID, operation):
                    continue
                try:
                    with directory(root, operation) as job_dir:
                        tick = clock()
                        need(type(tick) in (float, int) and math.isfinite(tick) and tick >= 0, "clock")
                        state = handle(job_dir, operation, key, policy, policy_fingerprint, adapter, private, tick)
                except (BoundaryError, OSError, ValueError, TypeError, RecursionError):
                    state = "rejected"
                counters[state] = counters.get(state, 0) + 1
                if state not in {"terminal", "deferred", "rejected"}:
                    active += 1
                    if max_active is not None and active >= max_active:
                        break
    return counters
