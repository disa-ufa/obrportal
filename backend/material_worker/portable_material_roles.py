"""Entrypoint for separate isolated Linux scanner and processor roles.

Never run with live application mounts. Paths are fixed by the trusted launcher.
Scan and process are distinct invocations; processor receives the scan receipt
only from the trusted host after the scanner completed. No DB credentials.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path
import stat
import sys

INPUT = Path("/material-input/payload")
OUTPUT = Path("/output")
SIGNATURES = Path("/var/lib/clamav/db")
LIMIT = 65536


def need(ok):
    if not ok:
        raise ValueError("material_role_contract")


def read_only(path):
    return bool(os.statvfs(path).f_flag & os.ST_RDONLY)


def mounted(path):
    return str(path) in {line.split()[4] for line in Path("/proc/self/mountinfo").read_text().splitlines()}


def isolate(phase):
    need(os.geteuid() == 10001 and read_only("/") and
         {p.name for p in Path("/sys/class/net").iterdir()} == {"lo"})
    need(not any(os.path.lexists(path) for path in ("/var/run/docker.sock", "/storage-m4p9",
         "/publication-storage", "/publication-journal", "/publication-jobs")))
    need(not any(key in os.environ for key in ("DATABASE_URL", "SECRET_KEY", "REDIS_URL",
         "MINIO_ROOT_PASSWORD", "OBR_LOCAL_UNSCANNED_TEST")))
    need(mounted(INPUT.parent) and read_only(INPUT.parent) and read_only(INPUT) and INPUT.resolve(strict=True) == INPUT
         and stat.S_ISREG(INPUT.lstat().st_mode)
         and INPUT.lstat().st_nlink == 1 and INPUT.lstat().st_uid == os.geteuid()
         and not INPUT.lstat().st_mode & 0o077
         and INPUT.parent.resolve(strict=True) == INPUT.parent
         and INPUT.parent.stat().st_uid == os.geteuid()
         and not INPUT.parent.stat().st_mode & 0o077)
    if phase == "scan":
        need(mounted(SIGNATURES.parent) and read_only(SIGNATURES.parent) and read_only(SIGNATURES) and not os.path.lexists(OUTPUT))
    elif phase == "process":
        need(mounted(OUTPUT) and not read_only(OUTPUT) and OUTPUT.resolve(strict=True) == OUTPUT
             and OUTPUT.is_dir() and not list(OUTPUT.iterdir()))
    else:
        need(False)


def request(raw, phase):
    import portable_dispatch_core as core
    from app.services import competition_package_policy as policy
    need(0 < len(raw) <= LIMIT)
    req = json.loads(raw, object_pairs_hook=core.unique, parse_constant=core.reject_constant)
    need(type(req) is dict and set(req) == ({"job"} if phase == "scan" else {"job", "scan"}))
    job = req["job"]
    # Recompute the exact enabled contract without leaving a flag changed.
    need(policy.UPLOAD_ENABLED is False)
    policy.UPLOAD_ENABLED = True
    try:
        fingerprint = policy.policy_sha256()
    finally:
        policy.UPLOAD_ENABLED = False
    core.validate_job(job, job["operation_id"], policy, fingerprint)
    return req


def scan_job(job, *, source=INPUT, database=SIGNATURES):
    import malware_scan
    try:
        receipt = asdict(malware_scan.scan_file(source=source, expected_sha256=job["sha256"],
                                               database_root=database))
    except malware_scan.MalwareScanError as exc:
        if exc.code != "scanner.timeout":
            raise
        return {"code": "material.scan_timeout"}
    check_scan(job, receipt)
    return receipt


def check_scan(job, receipt):
    import re
    need(type(receipt) is dict and set(receipt) == {"engine", "engine_version", "source_sha256",
                                                   "source_size_bytes", "scan_clean"})
    need(receipt["engine"] == "ClamAV" and receipt["scan_clean"] is True
         and receipt["source_sha256"] == job["sha256"]
         and type(receipt["source_size_bytes"]) is int and receipt["source_size_bytes"] == job["size_bytes"]
         and type(receipt["engine_version"]) is str
         and re.fullmatch(r"[0-9A-Za-z.+~-]{1,64}", receipt["engine_version"]))


def process_job(job, receipt, *, source=INPUT, output=OUTPUT):
    # This function is internal. CLI runs isolate() first. Fixture tests call
    # directly with synthetic paths, never live files.
    check_scan(job, receipt)
    import package_processing as p
    from pdf_validation import PdfValidationError
    from app.services import competition_package_policy as policy
    need(p.PROCESSING_ENABLED is False and policy.UPLOAD_ENABLED is False and not list(output.iterdir()))
    plan = job["plan"]
    scope = p.preview.Scope(competition_id=plan["competition_id"], application_id=plan["application_id"],
                            material_id=plan["material_id"], version_id=plan["version_id"],
                            slot=job["slot"], source_sha256=job["sha256"])
    roots = {"stage_root": output / "stage", "object_root": output / "originals",
             "preview_root": output / "previews", "work_root": output / "work"}
    for root in roots.values():
        root.mkdir(mode=0o700)
        p.staging.private_root(root)
    p.PROCESSING_ENABLED = True
    try:
        with source.open("rb") as stream:
            with p.staging.stage_upload(root=roots["stage_root"], slot=job["slot"], filename=job["filename"],
                    declared_size=job["size_bytes"], declared_content_type=job["declared_content_type"],
                    expected_sha256=job["sha256"], chunks=iter(lambda: stream.read(65536), b"")) as staged:
                result = p.process_staged(staged=staged, scan=p.ScanEvidence(**receipt), scope=scope,
                                          operation_id=job["operation_id"],
                                          render_previews=job["slot"] == "video_profile", **roots)
    except PdfValidationError as exc:
        if job["slot"] not in p.PDF_SLOTS or exc.code != "pdf.structure_warning":
            raise
        result = {"code": "material.pdf_structure_warning", "scan": receipt}
    else:
        result = asdict(result)
    finally:
        p.PROCESSING_ENABLED = False
    need(not list(roots["stage_root"].iterdir()) and not list(roots["work_root"].iterdir()))
    return result


def main():
    try:
        need(len(sys.argv) == 2 and sys.argv[1] in ("scan", "process"))
        phase = sys.argv[1]
        isolate(phase)
        req = request(sys.stdin.buffer.read(LIMIT + 1), phase)
        result = scan_job(req["job"]) if phase == "scan" else process_job(req["job"], req["scan"])
        raw = json.dumps(result, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        need(len(raw) <= LIMIT)
        print(raw)
        return 0
    except Exception as exc:
        import re
        code = getattr(exc, "code", "")
        safe = code if type(code) is str and re.fullmatch(r"(?:scanner|staging|processing|package|preview)\.[a-z_]{1,90}", code) else type(exc).__name__
        print("MATERIAL_ROLE_FAILED=" + safe, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
