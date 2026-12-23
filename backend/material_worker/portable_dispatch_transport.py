"""Private one-turn controller/host protocol. Docker belongs to the trusted host.

Controller receives only the spool signing key. The host injects database
connections into fixed, authenticated role calls; they never reach the scan,
processor or controller. The launcher owns the role mounts, isolation, timeouts
and disposal of a fresh transfer/output volume for each turn.
"""
import base64
import hashlib
import hmac
import os
from pathlib import Path
import stat

import portable_dispatch_core as core
import portable_publication_adapter as a

MAX_FRAME = 1024 * 1024
MAX_REPLY = a.MAX_WIRE
PHASES = {"preflight", "scan", "process", "prepare", "commit", "observe", "verify"}
WRITER_SENTINEL = {"host": "broker", "port": 5432, "database": "broker",
                   "user": "writer", "password": "injected-by-host-writer"}
READER_SENTINEL = {**WRITER_SENTINEL, "user": "reader",
                   "password": "injected-by-host-reader"}
MARKER_SENTINEL = "injected-by-host"


class TransportError(RuntimeError):
    pass


class RolePaused(RuntimeError):
    """Launcher only: exact typed preflight rejection, no writer action."""


def need(ok, code):
    if not ok:
        raise TransportError(code)


def encode(data):
    need(type(data) is bytes and len(data) <= MAX_REPLY * 2, "transport_wire_size")
    return base64.b64encode(data).decode("ascii")


def decode(value, limit=MAX_REPLY):
    need(type(value) is str and len(value) <= (limit + 2) // 3 * 4 + 8,
         "transport_encoding_size")
    raw = base64.b64decode(value, validate=True)
    need(0 < len(raw) <= limit, "transport_wire_size")
    return raw


def send_frame(stream, message):
    data = core.canonical(message)
    need(0 < len(data) < MAX_FRAME, "transport_frame_size")
    stream.write(data + b"\n")
    stream.flush()


def read_frame(stream):
    raw = stream.readline(MAX_FRAME + 1)
    need(0 < len(raw) <= MAX_FRAME and raw.endswith(b"\n"),
         "transport_frame_incomplete")
    import json
    value = json.loads(raw, object_pairs_hook=core.unique,
                       parse_constant=core.reject_constant)
    need(type(value) is dict, "transport_frame_type")
    return value


class Client:
    def __init__(self, source, sink):
        self.source, self.sink = source, sink

    def call(self, phase, wire, journal=None):
        need(phase in PHASES and (journal is not None) == (phase == "commit"),
             "transport_phase")
        send_frame(self.sink, {"type": "role", "phase": phase,
                              "wire": encode(wire),
                              "journal": encode(journal) if journal is not None else None})
        reply = read_frame(self.source)
        if reply == {"type": "reply", "ok": False, "code": "intake_paused"}:
            need(phase == "preflight", "transport_pause_phase")
            raise a.IntakePaused()
        if reply == {"type": "reply", "ok": False, "code": "role_failed"}:
            raise TransportError("transport_role_failed")
        need(set(reply) == {"type", "ok", "wire"} and reply["type"] == "reply"
             and reply["ok"] is True, "transport_reply")
        return decode(reply["wire"])


def stage_snapshot(root, content, job):
    """Copy the core's verified descriptor, not a path supplied by a request."""
    with core.directory(None, os.fspath(root)) as parent:
        info = os.fstat(parent)
        need(info.st_uid == os.geteuid() and not info.st_mode & 0o077
             and not os.listdir(parent), "transport_private_transfer")
        fd = os.open("payload", os.O_WRONLY | os.O_CREAT | os.O_EXCL | core.FLAGS,
                     0o600, dir_fd=parent)
        size = 0
        digest = hashlib.sha256()
        with os.fdopen(fd, "wb") as stream:
            content.seek(0)
            for block in iter(lambda: content.read(1024 * 1024), b""):
                size += len(block)
                need(size <= job["size_bytes"], "transport_payload_size")
                digest.update(block)
                stream.write(block)
            need(size == job["size_bytes"] and digest.hexdigest() == job["sha256"],
                 "transport_payload_binding")
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(parent)


def run_controller(*, source, sink, spool, journal, staging, transfer, policy,
                   clock=None):
    """One bounded turn, no database, no network, no Docker API or socket."""
    start = read_frame(source)
    need(set(start) == {"type", "key"} and start["type"] == "start", "transport_start")
    key = decode(start["key"], 1024)
    need(len(key) >= 32, "transport_signing_key")
    need(policy.UPLOAD_ENABLED is False, "transport_policy_baseline")
    policy.UPLOAD_ENABLED = True
    try:
        fingerprint = policy.policy_sha256()
    finally:
        policy.UPLOAD_ENABLED = False
    client = Client(source, sink)

    def scan(wire, content):
        req = a.decode(wire)
        stage_snapshot(transfer, content, req["job"])
        return client.call("scan", wire)

    def process(wire, content):
        return client.call("process", wire)

    # Domain-separated deterministic key: stable across dispatcher restarts.
    # Rotation requires explicit journal migration; never discard old journals.
    journal_key = hmac.new(key, b"obrportal-portable-publication-journal-v1",
                           hashlib.sha256).digest()
    adapter = a.Adapter(
        journal_root=journal, journal_key=journal_key, policy=policy,
        policy_fingerprint=fingerprint, writer_connection=WRITER_SENTINEL,
        observer_connection=READER_SENTINEL, workspace_marker=MARKER_SENTINEL,
        process=a.MaterialPipeline(scan=scan, process=process),
        writer=client.call, prepare=lambda wire: client.call("prepare", wire),
        observe=lambda wire: client.call("observe", wire),
        verify=lambda wire: client.call("verify", wire), synthetic_fixture=True)
    kw = {} if clock is None else {"clock": clock}
    counts = core.run_once(spool, staging, key, policy, fingerprint, adapter,
                           max_active=1, **kw)
    send_frame(sink, {"type": "done", "counts": counts})
    return counts


class Broker:
    """Host-side role sequence and credential injection; no user-controlled commands.

    launch(phase, wire, journal) is supplied by the pinned Docker launcher.
    Its wire is the original qualified role wire; observer/verifier use base64.
    Only a successful typed preflight rejection may raise RolePaused.
    """
    def __init__(self, *, launch, writer, observer, workspace_marker):
        a.connections(writer, observer)
        need(callable(launch) and type(workspace_marker) is str and
             0 < len(workspace_marker) <= 1024, "broker_configuration")
        self.launch = launch
        self.writer, self.observer = dict(writer), dict(observer)
        self.marker = workspace_marker
        self.step = "start"
        self.operation = None
        self.preflight = None
        self.plan = None
        self.job = None
        self.scan = None
        self.processed = None
        self.prepared = None
        self.intent = None
        self.completed_commit = False
        self.calls = []

    def bind(self, operation):
        need(core.matches(core.UUID, operation), "broker_operation")
        if self.operation is None:
            self.operation = operation
        need(self.operation == operation, "broker_operation_changed")

    def request(self, phase, raw, journal):
        need(phase in PHASES and (journal is not None) == (phase == "commit"),
             "broker_phase")
        if phase in {"observe", "verify"}:
            req = a.decode(base64.b64decode(raw, validate=True))
        else:
            req = a.decode(raw)
        if phase in {"preflight", "commit"}:
            fields = {"job", "actor_id", "slug", "key", "expected_version",
                      "connection", "workspace_marker"}
            if phase == "commit":
                fields |= {"plan", "processed", "journal_sha256"}
            need(set(req) == fields and req["connection"] == WRITER_SENTINEL
                 and req["workspace_marker"] == MARKER_SENTINEL, "broker_writer_fields")
            self.bind(req["job"]["operation_id"])
            common = {k: req[k] for k in ("job","actor_id","slug","key","expected_version")}
            if phase == "preflight":
                need(self.step in {"start", "processed"}, "broker_preflight_order")
                if self.step == "processed":
                    need(common == self.preflight, "broker_preflight_changed")
                else:
                    self.preflight = common
                self.step = "preflight2" if self.step == "processed" else "preflight1"
            else:
                need(self.step == "prepared" and not self.completed_commit
                     and common == self.preflight and req["plan"] == self.plan
                     and req["processed"] == self.processed, "broker_commit_order")
                need(hashlib.sha256(journal).hexdigest() == req["journal_sha256"],
                     "broker_journal_digest")
                obj = a.decode(journal)
                need(obj["intent"] == self.intent and obj["evidence"] == self.prepared["evidence"]
                     and obj["processed"] == self.processed, "broker_journal_binding")
                self.completed_commit = True
                self.step = "committed"
            req["connection"] = self.writer
            req["workspace_marker"] = self.marker
            return a.json_bytes(req)
        if phase in {"scan", "process"}:
            need(set(req) == ({"job"} if phase == "scan" else {"job", "scan"}),
                 "broker_material_fields")
            job = req["job"]
            self.bind(job["operation_id"])
            common = {"job": a.scoped_job(job), **{k: job[k] for k in
                      ("actor_id","slug","key","expected_version")}}
            need(common == self.preflight and job["plan"] == self.plan,
                 "broker_material_binding")
            if phase == "scan":
                need(self.step == "authorized", "broker_scan_order")
                self.step, self.job = "scanned", job
            else:
                need(self.step == "scanned" and self.job == job and req["scan"] == self.scan,
                     "broker_process_order")
                self.step = "processed"
            return raw
        if phase == "prepare":
            need(self.step == "reauthorized" and set(req) ==
                 {"job","plan","processed","key","expected_version"}
                 and req["job"] == self.preflight["job"] and req["plan"] == self.plan
                 and req["processed"] == self.processed
                 and req["key"] == self.preflight["key"]
                 and req["expected_version"] == self.preflight["expected_version"],
                 "broker_prepare_order")
            self.step = "prepared"
            return raw
        if phase == "observe":
            need(self.step in {"start","committed"} and set(req) ==
                 {"schema","request_id","connection","intent","lock_timeout_ms"}
                 and req["schema"] == "obrportal-observer-request-v1"
                 and req["connection"] == READER_SENTINEL, "broker_observer_order")
            self.bind(req["intent"]["operation_id"])
            if self.intent is not None:
                need(self.intent == req["intent"], "broker_observer_binding")
            self.intent = req["intent"]
            self.step = "observed"
            req["connection"] = self.observer
            return base64.b64encode(a.json_bytes(req))
        need(phase == "verify" and self.step == "matching" and set(req) ==
             {"schema","request_id","intent"} and
             req["schema"] == "obrportal-storage-request-v1"
             and req["intent"] == self.intent, "broker_verify_order")
        self.step = "verified"
        return raw

    def accept(self, phase, reply):
        result = a.decode(reply)
        if phase == "preflight":
            # The expanded synthetic preflight is required, never a fallback
            # to the old unverified host transport.
            need(result.get("synthetic") is True
                 and set(result) == core.PLAN | {"synthetic","filename","declared_content_type","size_bytes"},
                 "broker_preflight_reply")
            plan = {k: result[k] for k in core.PLAN}
            need(plan["operation_id"] == self.operation, "broker_preflight_operation")
            if self.step == "preflight2":
                need(plan == self.plan, "broker_second_preflight_changed")
                self.step = "reauthorized"
            else:
                self.plan = plan
                self.step = "authorized"
        elif phase == "scan":
            self.scan = result
        elif phase == "process":
            self.processed = result
        elif phase == "prepare":
            need(set(result) == {"intent","evidence"}, "broker_prepared_reply")
            self.prepared = result
            self.intent = result["intent"]
            self.bind(self.intent["operation_id"])
        elif phase == "observe":
            if result.get("observation", {}).get("state") == "matching_record":
                self.step = "matching"
        return reply

    def dispatch(self, frame):
        need(set(frame) == {"type","phase","wire","journal"} and frame["type"] == "role",
             "broker_frame")
        phase = frame["phase"]
        raw = decode(frame["wire"], MAX_REPLY * 2)
        journal = None if frame["journal"] is None else decode(frame["journal"])
        try:
            wire = self.request(phase, raw, journal)
            self.calls.append(phase)
            reply = self.launch(phase, wire, journal)
            return {"type":"reply","ok":True,"wire":encode(self.accept(phase, reply))}
        except RolePaused:
            self.step = "failed"
            if phase == "preflight":
                return {"type":"reply","ok":False,"code":"intake_paused"}
            return {"type":"reply","ok":False,"code":"role_failed"}
        except Exception:
            self.step = "failed"
            return {"type":"reply","ok":False,"code":"role_failed"}

    def serve(self, source, sink, *, key):
        send_frame(sink, {"type":"start","key":encode(key)})
        for _ in range(12):  # one turn: eight phases plus bounded protocol slack
            frame = read_frame(source)
            if frame.get("type") == "done":
                counts = frame.get("counts")
                need(set(frame) == {"type","counts"} and type(counts) is dict
                     and all(k in core.TERMINAL | {"accepted","awaiting_confirmation",
                             "terminal","rejected","deferred"} and type(v) is int and v > 0
                             for k,v in counts.items()), "broker_done")
                need(sum(v for k,v in counts.items() if k not in
                         {"terminal","rejected","deferred"}) <= 1, "broker_turn_limit")
                return counts
            send_frame(sink, self.dispatch(frame))
        raise TransportError("broker_message_limit")
