"""Portable host publication coordinator using the EXISTING worker phase protocols.

No SQL implementation, deployment, Docker access, or automatic writer replay.
Transport callables are trusted deployment adapters, not HTTP inputs.
The phase callbacks must return the actual bounded JSON reply bytes, or raise
after their transport contract has dealt with an uncertain process.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import stat
import uuid

import portable_dispatch_core as core

SCHEMA = "obrportal-host-publication-journal-v1"
INTENT = "obrportal-publication-intent-v1"
ORIGINAL_ONLY = "contest-original-only-v1"
PREVIEW = "contest-preview-bundle-v1"
EVENT = "package_material_upload_v1"
MAX_WIRE = 262144
SCOPE_FIELDS = ("competition_id", "application_id", "material_id", "version_id")
AWAIT = {"state": "awaiting_confirmation"}
REVIEW = {"state": "review_required"}
PAUSED = {"state": "accepted", "code": "material.intake_paused"}


class IntakePaused(RuntimeError):
    """Only raised by the trusted transport for an exact preflight denial."""


def need(ok, code):
    core.need(ok, code)


def exact(value, fields):
    need(type(value) is dict and set(value) == set(fields), "publication_fields")


def same(actual, expected):
    # JSON comparison is type-sensitive (True is not the integer 1).
    need(core.canonical(actual) == core.canonical(expected), "publication_binding")


def digest(value):
    return hashlib.sha256(core.canonical(value)).hexdigest()


def json_bytes(value):
    wire = core.canonical(value)
    need(0 < len(wire) <= MAX_WIRE, "publication_wire_limit")
    return wire


def decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX_WIRE, "publication_reply_limit")
    value = json.loads(raw, object_pairs_hook=core.unique, parse_constant=core.reject_constant)
    need(type(value) is dict, "publication_reply_type")
    return value


def valid_hash(value):
    return core.matches(core.HEX64, value)


def scoped_job(job):
    return {**{k: job["plan"][k] for k in SCOPE_FIELDS},
            **{k: job[k] for k in ("operation_id", "slot", "filename", "declared_content_type",
                                    "sha256", "size_bytes")}}


def scope(job):
    return {**{k: job["plan"][k] for k in SCOPE_FIELDS}, "slot": job["slot"],
            "source_sha256": job["sha256"]}


def original(job):
    p = job["plan"]
    return {"storage_key": "/".join(("competition-package-v1", p["competition_id"],
                                     p["application_id"], job["operation_id"] + ".bin")),
            "size_bytes": job["size_bytes"], "sha256": job["sha256"]}


def bind_preflight(job, reply, *, synthetic_fixture=False):
    """Match the restricted existing writer's expanded response without
    accepting unknown keys or discarding metadata before checking it.
    Canonical replies remain valid only for the canonical protocol.
    The local expanded protocol must explicitly assert synthetic scope.
    This is not an operational authorization or a synthetic-to-real conversion.
    """
    need(type(synthetic_fixture) is bool, "publication_preflight_scope")
    expected = dict(job["plan"])
    if synthetic_fixture:
        expected.update(synthetic=True, filename=job["filename"],
                        declared_content_type=job["declared_content_type"],
                        size_bytes=job["size_bytes"])
    same(reply, expected)
    return dict(job["plan"])


def check_original(value, job, *, has_reused=True):
    target = original(job)
    if has_reused:
        exact(value, (*target, "reused"))
        need(type(value["reused"]) is bool, "publication_reuse_flag")
        same({k: value[k] for k in target}, target)
    else:
        same(value, target)


def check_processed(job, record, policy):
    exact(record, ("scope", "operation_id", "filename", "detected_content_type", "validator_id",
                   "scan", "published", "previews"))
    same(record["scope"], scope(job))
    same(record["operation_id"], job["operation_id"])
    same(record["filename"], job["filename"])
    same(record["detected_content_type"], policy.expected_content_type(job["slot"], job["filename"]))
    need(type(record["validator_id"]) is str and 0 < len(record["validator_id"]) <= 128,
         "publication_validator")
    scan = record["scan"]
    exact(scan, ("engine", "engine_version", "source_sha256", "source_size_bytes", "scan_clean"))
    same({k: scan[k] for k in ("engine", "source_sha256", "source_size_bytes", "scan_clean")},
         {"engine": "ClamAV", "source_sha256": job["sha256"],
          "source_size_bytes": job["size_bytes"], "scan_clean": True})
    need(type(scan["engine_version"]) is str and
         re.fullmatch(r"[0-9A-Za-z.+~-]{1,64}", scan["engine_version"]), "publication_scanner_version")
    check_original(record["published"], job)
    bundle = record["previews"]
    if isinstance(bundle, dict) and bundle.get("schema") == ORIGINAL_ONLY:
        need(job["slot"] != "video_profile", "publication_video_preview")
        same(bundle, {"schema": ORIGINAL_ONLY, "version_id": job["plan"]["version_id"]})
        return {"schema": ORIGINAL_ONLY, **scope(job)}
    exact(bundle, ("version_id", "manifest_sha256", "page_count", "total_bytes"))
    same(bundle["version_id"], job["plan"]["version_id"])
    need(valid_hash(bundle["manifest_sha256"]) and type(bundle["page_count"]) is int
         and type(bundle["total_bytes"]) is int and 1 <= bundle["page_count"] <= 50
         and bundle["page_count"] <= bundle["total_bytes"] <= 64 * 1024 * 1024, "publication_preview")
    # The existing promote and writer revalidate per-slot limits and bytes.
    return {**scope(job), **{k: bundle[k] for k in ("manifest_sha256", "page_count", "total_bytes")}}


def request_fingerprint(job, evidence):
    # Exact current finalizer fingerprint, including original-only vs preview binding.
    preview = evidence["preview"]
    if preview.get("schema") == ORIGINAL_ONLY:
        binding = {"original_only": preview}
    else:
        binding = {"preview_manifest_sha256": preview["manifest_sha256"],
                   "preview_material_id": preview["material_id"],
                   "preview_version_id": preview["version_id"],
                   "preview_page_count": preview["page_count"],
                   "preview_total_bytes": preview["total_bytes"]}
    payload = {"application_id": job["plan"]["application_id"], "operation_id": job["operation_id"],
               "slot": job["slot"], "filename": job["filename"],
               "expected_version": job["expected_version"], "policy_sha256": job["plan"]["policy_sha256"],
               "content_type": evidence["detected_content_type"], "size_bytes": job["size_bytes"],
               "sha256": job["sha256"], **binding}
    raw = json.dumps({"kind": EVENT, "payload": payload}, ensure_ascii=False,
                     sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def check_prepared(job, processed, reply, policy):
    exact(reply, ("intent", "evidence"))
    intent, evidence = reply["intent"], reply["evidence"]
    preview = check_processed(job, processed, policy)
    exact(evidence, ("source_sha256", "detected_content_type", "published", "preview"))
    same(evidence["source_sha256"], job["sha256"])
    same(evidence["detected_content_type"], processed["detected_content_type"])
    check_original(evidence["published"], job)
    same(evidence["preview"], preview)
    validation = {"decision": "passed", "preview": {"schema": PREVIEW, **preview},
                  "policy": policy.POLICY_ID, "policy_sha256": job["plan"]["policy_sha256"],
                  "validated_sha256": job["sha256"], "scanner_engine": "ClamAV",
                  "scanned_sha256": job["sha256"], "scan_clean": True}
    expected = {"schema": INTENT, **{k: job["plan"][k] for k in SCOPE_FIELDS},
                "actor_id": job["actor_id"], "operation_id": job["operation_id"], "slot": job["slot"],
                "slot_key": "package_v1_" + job["slot"], "material_type": policy.MATERIAL_TYPE,
                "key": job["key"], "kind": EVENT, "expected_application_version": job["expected_version"] + 1,
                "request_sha256": request_fingerprint(job, evidence), **original(job),
                "filename": job["filename"], "declared_content_type": job["declared_content_type"],
                "detected_content_type": evidence["detected_content_type"], "validation_result": validation}
    same(intent, expected)


def check_observation(intent, observation):
    exact(observation, ("state", "operation_id", "version_id", "current", "response"))
    same(observation["state"], "matching_record")
    same(observation["operation_id"], intent["operation_id"])
    same(observation["version_id"], intent["version_id"])
    need(type(observation["current"]) is bool, "publication_current_flag")
    r = observation["response"]
    exact(r, ("slot", "material_id", "version_id", "version", "application_version", "replaced"))
    same({k: r[k] for k in ("slot", "material_id", "version_id")}, {k: intent[k] for k in ("slot", "material_id", "version_id")})
    same(r["application_version"], intent["expected_application_version"])
    need(type(r["version"]) is int and r["version"] >= 1 and type(r["replaced"]) is bool,
         "publication_response_version")
    return r


def check_verified(job, expected, actual):
    exact(actual, ("source_sha256", "detected_content_type", "published", "preview"))
    check_original(actual["published"], job, has_reused=False)
    same(actual, {**expected, "published": original(job)})


def connections(writer, reader):
    fields = ("host", "database", "user", "password", "port")
    for cfg in (writer, reader):
        exact(cfg, fields)
        need(type(cfg["port"]) is int and 1 <= cfg["port"] <= 65535, "publication_connection_port")
        for k in fields[:-1]:
            need(type(cfg[k]) is str and 0 < len(cfg[k]) <= 1024 and cfg[k].strip()
                 and "\x00" not in cfg[k], "publication_connection_value")
    same({k: writer[k] for k in ("host", "database", "port")},
         {k: reader[k] for k in ("host", "database", "port")})
    need(writer["user"] != reader["user"] and writer["password"] != reader["password"],
         "publication_observer_independent")


class MaterialPipeline:
    """Connect distinct scanner and processor transports; neither has DB rights.

    Each transport must mount a private verified snapshot read-only and use
    the fixed role entrypoint. A scan receipt is not accepted from the spool.
    """
    def __init__(self, *, scan, process):
        need(callable(scan) and callable(process) and scan is not process, "material_role_split")
        self.scan, self.process = scan, process

    def __call__(self, job, content):
        from portable_material_roles import check_scan
        content.seek(0)
        receipt = decode(self.scan(json_bytes({"job": job}), content))
        if receipt == {"code": "material.scan_timeout"}:
            return json_bytes(receipt)
        check_scan(job, receipt)
        content.seek(0)
        result = decode(self.process(json_bytes({"job": job, "scan": receipt}), content))
        same(result.get("scan"), receipt)
        return json_bytes(result)


class Adapter:
    def __init__(self, *, journal_root, journal_key, policy, policy_fingerprint, writer_connection,
                 observer_connection, workspace_marker, process, writer, prepare, observe, verify, synthetic_fixture=False):
        connections(writer_connection, observer_connection)
        need(type(journal_key) is bytes and len(journal_key) >= 32, "publication_journal_key")
        need(valid_hash(policy_fingerprint), "publication_policy")
        need(type(workspace_marker) is str and 0 < len(workspace_marker) <= 1024
             and "\x00" not in workspace_marker, "publication_marker")
        need(all(callable(f) for f in (process, writer, prepare, observe, verify)), "publication_roles")
        self.root, self.key, self.policy, self.fingerprint = journal_root, journal_key, policy, policy_fingerprint
        self.writer_connection, self.observer_connection = dict(writer_connection), dict(observer_connection)
        need(type(synthetic_fixture) is bool, "publication_preflight_scope")
        self.synthetic_fixture = synthetic_fixture
        self.marker = workspace_marker
        self.process, self.writer, self.prepare, self.observe, self.verify = process, writer, prepare, observe, verify

    def request(self, job):
        return {"job": scoped_job(job), "actor_id": job["actor_id"], "slug": job["slug"],
                "key": job["key"], "expected_version": job["expected_version"],
                "connection": self.writer_connection, "workspace_marker": self.marker}

    def save(self, parent, job, record, prepared):
        unsigned = {"schema": SCHEMA, "request_sha256": digest(job), "receipt_sha256": digest(record),
                    "intent": prepared["intent"], "evidence": prepared["evidence"], "processed": record}
        # Existing writer reads schema, intent, evidence, and exact file SHA;
        # private host signature additionally binds all saved receipt data.
        value = {**unsigned, "signature": core.seal(unsigned, self.key)["signature"]}
        raw = json_bytes(value)
        fd = os.open("publication-intent.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | core.FLAGS,
                     0o600, dir_fd=parent)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.fsync(parent)
        need(self.load(parent, job) == raw, "publication_journal_roundtrip")
        return raw

    def load(self, parent, job):
        with core.regular(parent, "publication-intent.json") as (fd, info):
            need(info.st_uid == os.geteuid() and not info.st_mode & 0o077
                 and 0 < info.st_size <= MAX_WIRE, "publication_journal_permissions")
            with os.fdopen(os.dup(fd), "rb") as stream:
                raw = stream.read(MAX_WIRE + 1)
        need(len(raw) == info.st_size, "publication_journal_size")
        value = decode(raw)
        exact(value, ("schema", "request_sha256", "receipt_sha256", "intent", "evidence",
                      "processed", "signature"))
        signature = value.pop("signature")
        need(valid_hash(signature) and hmac.compare_digest(signature, core.seal(value, self.key)["signature"]),
             "publication_journal_signature")
        same(value["schema"], SCHEMA)
        same(value["request_sha256"], digest(job))
        same(value["receipt_sha256"], digest(value["processed"]))
        check_prepared(job, value["processed"], {"intent": value["intent"], "evidence": value["evidence"]}, self.policy)
        return raw

    def confirm(self, job, journal):
        # Both remote roles receive only intent, independent connection for
        # observer, no writer credentials or workspace marker.
        obj = decode(journal)
        intent, evidence = obj["intent"], obj["evidence"]
        rid = str(uuid.uuid4())
        try:
            observed = decode(self.observe(base64.b64encode(json_bytes({
                "schema": "obrportal-observer-request-v1", "request_id": rid,
                "connection": self.observer_connection, "intent": intent, "lock_timeout_ms": 3000}))))
            exact(observed, ("schema", "request_id", "observation"))
            same(observed["schema"], "obrportal-observer-response-v1")
            same(observed["request_id"], rid)
            result = observed["observation"]
            if result == {"state": "absent"}:
                return dict(AWAIT)
            if isinstance(result, dict) and result.get("state") == "conflict":
                return dict(REVIEW)
            response = check_observation(intent, result)
            rid = str(uuid.uuid4())
            verified = decode(self.verify(base64.b64encode(json_bytes({
                "schema": "obrportal-storage-request-v1", "request_id": rid, "intent": intent}))))
            exact(verified, ("schema", "request_id", "evidence"))
            same(verified["schema"], "obrportal-storage-response-v1")
            same(verified["request_id"], rid)
            check_verified(job, evidence, verified["evidence"])
            return {"state": "published", "result": response}
        except Exception:
            # Unknown or inconsistent read-only evidence is never a success.
            return dict(REVIEW)

    def __call__(self, phase, job, content):
        core.validate_job(job, job["operation_id"], self.policy, self.fingerprint)
        op = job["operation_id"]
        with core.directory(None, os.fspath(self.root)) as root:
            info = os.fstat(root)
            need(info.st_uid == os.geteuid() and not info.st_mode & 0o077, "publication_private_root")
            with core.exclusive(root):
                if phase == "reconcile":
                    need(content is None, "publication_reconcile_payload")
                    with core.directory(root, op) as parent:
                        return self.confirm(job, self.load(parent, job))
                need(phase == "execute" and content is not None, "publication_phase")
                # A durable reservation from any earlier attempt always forbids replay.
                try:
                    os.stat(op, dir_fd=root, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise FileExistsError("publication_reservation_exists")
                req = self.request(job)
                try:
                    plan = bind_preflight(job, decode(self.writer("preflight", json_bytes(req), None)),
                                          synthetic_fixture=self.synthetic_fixture)
                except IntakePaused:
                    return dict(PAUSED)
                record = decode(self.process(job, content))
                if record == {"code": "material.scan_timeout"}:
                    return {"state": "error", "code": record["code"]}
                if set(record) == {"code", "scan"} and record["code"] == "material.pdf_structure_warning":
                    return {"state": "error", "code": record["code"]}
                check_processed(job, record, self.policy)
                # Re-authorize after potentially long processing and before promotion.
                # Scanner/processor transports must use disposable per-turn input/output.
                try:
                    fresh = bind_preflight(job, decode(self.writer("preflight", json_bytes(req), None)),
                                           synthetic_fixture=self.synthetic_fixture)
                except IntakePaused:
                    return dict(PAUSED)
                same(fresh, plan)
                # Reserve permanently BEFORE any shared storage promotion or writer.
                os.mkdir(op, 0o700, dir_fd=root)
                os.fsync(root)
                with core.directory(root, op) as parent:
                    prepared = decode(self.prepare(json_bytes({"job": scoped_job(job), "plan": plan,
                        "processed": record, "key": job["key"], "expected_version": job["expected_version"]})))
                    check_prepared(job, record, prepared, self.policy)
                    journal = self.save(parent, job, record, prepared)
                    try:
                        # Only one invocation, always after durable intent.
                        committed = decode(self.writer("commit", json_bytes({**req, "plan": plan,
                            "processed": record, "journal_sha256": hashlib.sha256(journal).hexdigest()}), journal))
                        same(committed, {"state": "committed", "operation_id": op})
                    except Exception:
                        return dict(AWAIT)
                    return self.confirm(job, journal)
