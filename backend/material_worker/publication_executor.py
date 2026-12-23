"""Local worker entry point. The host owns the durable journal and retry policy."""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from pydantic import SecretStr

import app.db.base  # Register models before opening a Workspace.
from app.core.config import settings
from app.services import competition_package_finalization_preview as finalizer
from app.services.competition_package_database_observer_cli import (
    reject_constant,
    unique_object,
)
from app.services.competition_package_reconciliation import build_intent
from app.services.competition_workspace import Workspace
import package_promotion

LIMIT = 262144
SOURCE_ROOT = Path("/publication-job")
STORAGE_ROOT = Path("/publication-storage")
JOURNAL = Path("/publication-intent.json")


def require(condition, code):
    if not condition:
        raise ValueError(code)


def make_receipt(job, plan, processed, evidence):
    return finalizer.VerifiedPublication(
        competition_id=plan["competition_id"],
        application_id=plan["application_id"],
        actor_id=plan["actor_id"],
        operation_id=plan["operation_id"],
        slot=job["slot"],
        filename=job["filename"],
        declared_content_type=job["declared_content_type"],
        detected_content_type=evidence["detected_content_type"],
        policy_id=plan["policy_id"],
        policy_sha256=plan["policy_sha256"],
        validated_sha256=evidence["source_sha256"],
        scanned_sha256=processed["scan"]["source_sha256"],
        scanner_engine=processed["scan"]["engine"],
        scan_clean=processed["scan"]["scan_clean"],
        published=finalizer.PublishedObject(**evidence["published"]),
        preview=(
            finalizer.OriginalOnlyBinding(**evidence["preview"])
            if evidence["preview"].get("schema") == finalizer.ORIGINAL_ONLY_SCHEMA
            else finalizer.PreviewBinding(**evidence["preview"])
        ),
    )


def prepare(request):
    job, plan, processed = (request[key] for key in ("job", "plan", "processed"))
    require(plan["application_version"] == request["expected_version"], "version")
    package_promotion.PROMOTION_ENABLED = True
    try:
        promoted = package_promotion.promote(
            source_root=SOURCE_ROOT,
            destination_root=STORAGE_ROOT,
            job=job,
            plan=plan,
            record=processed,
        )
    finally:
        package_promotion.PROMOTION_ENABLED = False
    evidence = promoted["evidence"]
    receipt = make_receipt(job, plan, processed, evidence)
    # The qualified policy fingerprint includes its upload flag. Use the same
    # process-local policy as preflight and writer when computing the intent.
    require(not finalizer.policy.UPLOAD_ENABLED, "activation")
    finalizer.policy.UPLOAD_ENABLED = True
    try:
        intent = build_intent(
            receipt=receipt, key=request["key"],
            expected_version=request["expected_version"],
        )
    finally:
        finalizer.policy.UPLOAD_ENABLED = False
    return {"intent": intent, "evidence": evidence}


async def writer_preflight(workspace, job, expected_version, key):
    """Expanded internal local reply; never modifies the canonical HTTP plan."""
    require(workspace.config.get("synthetic") is True
            and getattr(workspace, "_runtime_profile", None) == "full-local-v1",
            "local_fixture_scope")
    plan = await finalizer.preflight(
        workspace, slot=job["slot"], filename=job["filename"],
        size_bytes=job["size_bytes"], declared_content_type=job["declared_content_type"],
        expected_version=expected_version, key=key, defer_paused=True,
    )
    return {**plan, "synthetic": True, "filename": job["filename"],
            "declared_content_type": job["declared_content_type"],
            "size_bytes": job["size_bytes"]}


async def database_phase(phase, request):
    connection = request["connection"]
    # This activation lives in a short-lived internal CLI process only.
    require(
        settings.environment in {"local", "development", "test"}
        and settings.competition_workspace_enabled is True
        and not finalizer.FINALIZATION_ENABLED
        and not finalizer.policy.UPLOAD_ENABLED,
        "activation",
    )
    finalizer.FINALIZATION_ENABLED = finalizer.policy.UPLOAD_ENABLED = True
    settings.competition_workspace_marker = SecretStr(request["workspace_marker"])
    url = URL.create(
        "postgresql+asyncpg", username=connection["user"], password=connection["password"],
        host=connection["host"], port=connection["port"], database=connection["database"],
    )
    engine = create_async_engine(
        url, poolclass=NullPool,
        connect_args={"timeout": 5, "command_timeout": 30},
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False).begin() as session:
            identity = (await session.execute(
                text("SELECT current_database(), current_user")
            )).one()
            require(tuple(identity) == (connection["database"], connection["user"]), "database_identity")
            await session.execute(text("SET LOCAL lock_timeout = '3s'"))
            await session.execute(text("SET LOCAL statement_timeout = '30s'"))
            await session.execute(text(
                "SELECT pg_advisory_xact_lock(hashtext('obrportal.competition.full-local-v1'))"
            ))
            workspace = await Workspace(session, request["actor_id"], request["slug"]).open(write=True)
            job = request["job"]
            expected_version, key = request["expected_version"], request["key"]
            if phase == "preflight":
                return await writer_preflight(workspace, job, expected_version, key)

            require(os.statvfs(JOURNAL).f_flag & os.ST_RDONLY, "journal_read_only")
            with JOURNAL.open("rb") as stream:
                raw = stream.read(LIMIT + 1)
            require(0 < len(raw) <= LIMIT and sha256(raw).hexdigest() == request["journal_sha256"], "journal_digest")
            journal = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
            require(journal["schema"] == "obrportal-host-publication-journal-v1", "journal_schema")
            require(os.statvfs(STORAGE_ROOT).f_flag & os.ST_RDONLY, "writer_storage_read_only")
            plan, processed = request["plan"], request["processed"]
            require(plan["actor_id"] == request["actor_id"], "actor")
            # Verify the currently promoted bytes and rebuild the intent from
            # the same typed proof. The independent verifier still runs after commit.
            evidence = package_promotion.verify_publication(
                root=STORAGE_ROOT, job=job, plan=plan,
                record={**processed, "published": journal["evidence"]["published"]},
            )
            receipt = make_receipt(job, plan, processed, evidence)
            require(
                build_intent(receipt=receipt, key=key, expected_version=expected_version)
                == journal["intent"] and evidence == journal["evidence"],
                "journal_binding",
            )
            await finalizer.finalize(
                workspace, receipt=receipt, expected_version=expected_version, key=key,
            )
            await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        # Return only after SQLAlchemy's transaction context completed COMMIT.
        return {"state": "committed", "operation_id": job["operation_id"]}
    finally:
        finalizer.FINALIZATION_ENABLED = finalizer.policy.UPLOAD_ENABLED = False
        await engine.dispose()


def main():
    try:
        require(len(sys.argv) == 2, "phase")
        phase = sys.argv[1]
        require(phase in {"preflight", "prepare", "commit"}, "phase")
        require(os.geteuid() != 0 and os.statvfs("/").f_flag & os.ST_RDONLY, "isolation")
        raw = sys.stdin.buffer.read(LIMIT + 1)
        require(0 < len(raw) <= LIMIT, "request_size")
        request = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
        result = prepare(request) if phase == "prepare" else asyncio.run(database_phase(phase, request))
        encoded = json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        require(len(encoded) <= LIMIT, "response_size")
        print(encoded)
        return 0
    except Exception as exc:
        # Never echo exception messages, database URLs, SQL, or participant data.
        code = getattr(exc, "code", "")
        safe = code if isinstance(code, str) and re.fullmatch(r"(?:package|promotion)\.[a-z_]{1,90}", code) else type(exc).__name__
        print("PUBLICATION_EXECUTOR_ERROR=" + safe, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

